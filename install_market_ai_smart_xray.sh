#!/usr/bin/env bash
set -euo pipefail

# ==========================================================
# Smart installer for Ubuntu Server (Jammy) with flaky network
# + XRAY auto-restart on timeouts/failures
#
# Features:
# - Waits for DNS + HTTP to be OK
# - Forces IPv4 for apt (common fix)
# - Tries multiple Ubuntu mirrors
# - Retries apt update/install many times
# - If apt/curl fails due to network, restarts XRAY:
#     sudo systemctl restart xray
# - Installs Ollama + model + Python venv + services
# ==========================================================

PROJECT_DIR="/opt/market_ai"
PORT="8000"
MODEL_NAME="${MODEL_NAME:-mistral:7b-instruct}"

log() { echo -e "\n\033[1;32m[INFO]\033[0m $*"; }
warn() { echo -e "\n\033[1;33m[WARN]\033[0m $*"; }
err() { echo -e "\n\033[1;31m[ERR]\033[0m $*"; }

need_cmd() {
  command -v "$1" >/dev/null 2>&1 || { err "Missing command: $1"; exit 1; }
}

as_root() {
  if [[ $EUID -ne 0 ]]; then
    sudo -E "$@"
  else
    "$@"
  fi
}

restart_xray() {
  warn "Restarting XRAY service: sudo systemctl restart xray"
  as_root systemctl restart xray || true
  sleep 2
}

retry() {
  # retry <tries> <delay_seconds> <command...>
  local tries="$1"; shift
  local delay="$1"; shift
  local n=1
  until "$@"; do
    if (( n >= tries )); then
      return 1
    fi
    warn "Command failed (attempt $n/$tries). Retrying in ${delay}s: $*"
    sleep "$delay"
    n=$((n+1))
  done
  return 0
}

retry_with_xray() {
  # retry_with_xray <tries> <delay_seconds> <command...>
  local tries="$1"; shift
  local delay="$1"; shift
  local n=1
  until "$@"; do
    warn "Command failed (attempt $n/$tries): $*"
    restart_xray
    if (( n >= tries )); then
      return 1
    fi
    warn "Retrying in ${delay}s..."
    sleep "$delay"
    n=$((n+1))
  done
  return 0
}

wait_for_network() {
  log "Checking network connectivity (DNS + HTTP)..."
  local ok=0
  for i in {1..90}; do
    if getent hosts archive.ubuntu.com >/dev/null 2>&1; then
      if curl -4 -I --max-time 8 http://archive.ubuntu.com/ubuntu/ >/dev/null 2>&1; then
        ok=1
        break
      fi
    fi
    warn "Network not ready yet (try $i/90). Restarting XRAY and waiting 2s..."
    restart_xray
    sleep 2
  done

  if [[ "$ok" -ne 1 ]]; then
    warn "Network still not stable. We'll continue but apt may fail; script will retry and switch mirrors."
  else
    log "Network looks OK."
  fi
}

force_ipv4_for_apt() {
  log "Forcing IPv4 for apt + increasing timeouts..."
  as_root bash -c 'cat >/etc/apt/apt.conf.d/99force-ipv4 <<EOF
Acquire::ForceIPv4 "true";
Acquire::http::Timeout "45";
Acquire::https::Timeout "45";
Acquire::Retries "5";
EOF'
}

set_mirror() {
  local mirror="$1"
  log "Switching Ubuntu mirror to: $mirror"
  as_root sed -i \
    -e "s|http://archive.ubuntu.com/ubuntu|$mirror|g" \
    -e "s|http://security.ubuntu.com/ubuntu|$mirror|g" \
    /etc/apt/sources.list
}

apt_update_safe() {
  log "Running apt update..."
  as_root apt-get update -y
}

apt_install_safe() {
  local pkgs=("$@")
  log "Installing packages: ${pkgs[*]}"
  as_root apt-get install -y --no-install-recommends "${pkgs[@]}"
}

try_apt_with_mirrors() {
  local pkgs=("$@")

  force_ipv4_for_apt

  local mirrors=(
    "http://archive.ubuntu.com/ubuntu"
    "http://security.ubuntu.com/ubuntu"
    "http://mirrors.edge.kernel.org/ubuntu"
    "http://mirror.arizona.edu/ubuntu"
    "http://ftp.ubuntu.com/ubuntu"
  )

  for m in "${mirrors[@]}"; do
    warn "Trying mirror: $m"
    set_mirror "$m"

    if retry_with_xray 6 6 apt_update_safe; then
      if retry_with_xray 6 6 apt_install_safe "${pkgs[@]}"; then
        log "Packages installed successfully using mirror: $m"
        return 0
      else
        warn "Install failed with mirror: $m"
      fi
    else
      warn "apt update failed with mirror: $m"
    fi
  done

  err "All mirrors failed. Please check XRAY config and DNS."
  return 1
}

install_ollama() {
  log "Installing Ollama..."
  if command -v ollama >/dev/null 2>&1; then
    log "Ollama already installed."
    return 0
  fi
  retry_with_xray 6 6 bash -c 'curl -4 -fsSL https://ollama.com/install.sh | sh'
}

enable_ollama() {
  log "Enabling Ollama service..."
  as_root systemctl enable --now ollama.service
  as_root systemctl status ollama.service --no-pager || true
}

pull_model() {
  log "Pulling model: $MODEL_NAME"
  retry_with_xray 6 10 ollama pull "$MODEL_NAME" || true
}

setup_project_dir() {
  log "Creating project directory: $PROJECT_DIR"
  as_root mkdir -p "$PROJECT_DIR"
  as_root chown -R "$USER":"$USER" "$PROJECT_DIR"

  log "Copying project files into $PROJECT_DIR"
  cp -r ./* "$PROJECT_DIR"/
}

setup_python_env() {
  log "Creating Python venv + installing Python requirements..."
  cd "$PROJECT_DIR"
  python3 -m venv venv
  # shellcheck disable=SC1091
  source venv/bin/activate

  python -m pip install -U pip

  retry_with_xray 6 6 pip install fastapi uvicorn requests feedparser beautifulsoup4 lxml python-dateutil pydantic gdeltdoc
}

set_model_in_config() {
  log "Setting MODEL_NAME in config.py to: $MODEL_NAME"
  python3 - <<PY
import pathlib, re, os
cfg_path = pathlib.Path("/opt/market_ai/config.py")
cfg = cfg_path.read_text(encoding="utf-8")
model = os.environ.get("MODEL_NAME","mistral:7b-instruct")
cfg2 = re.sub(r'MODEL_NAME\\s*=\\s*".*?"', f'MODEL_NAME = "{model}"', cfg)
cfg_path.write_text(cfg2, encoding="utf-8")
print("MODEL_NAME set to:", model)
PY
}

install_systemd_units() {
  log "Installing systemd units..."
  as_root cp "$PROJECT_DIR/systemd/market-ai-api.service" /etc/systemd/system/market-ai-api.service
  as_root cp "$PROJECT_DIR/systemd/market-ai-job.service" /etc/systemd/system/market-ai-job.service
  as_root cp "$PROJECT_DIR/systemd/market-ai-job.timer" /etc/systemd/system/market-ai-job.timer

  as_root systemctl daemon-reload

  log "Enabling API service..."
  as_root systemctl enable --now market-ai-api.service

  log "Enabling 15-minute timer..."
  as_root systemctl enable --now market-ai-job.timer
}

print_final_instructions() {
  log "DONE."
  echo ""
  echo "Test:"
  echo "  curl -s http://localhost:${PORT}/signal | jq"
  echo "  curl -s -X POST http://localhost:${PORT}/run | jq"
  echo ""
  echo "Logs:"
  echo "  journalctl -u market-ai-api.service -n 200 --no-pager"
  echo "  journalctl -u market-ai-job.service -n 200 --no-pager"
}

need_cmd bash
need_cmd curl
need_cmd sed
need_cmd getent

wait_for_network

# IMPORTANT: correct package name is libxml2-dev (NOT lxml2-dev)
PKGS=(
  python3 python3-venv python3-pip git curl jq
  build-essential
  libxml2-dev libxslt1-dev zlib1g-dev
  ca-certificates
)

try_apt_with_mirrors "${PKGS[@]}"

install_ollama
enable_ollama

setup_project_dir
setup_python_env
set_model_in_config
pull_model
install_systemd_units

print_final_instructions
