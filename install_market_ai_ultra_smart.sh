#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/opt/market_ai"
PORT="8000"
MODEL_NAME="${MODEL_NAME:-mistral:7b-instruct}"

log() { echo -e "\n\033[1;32m[INFO]\033[0m $*"; }
warn() { echo -e "\n\033[1;33m[WARN]\033[0m $*"; }
err() { echo -e "\n\033[1;31m[ERR]\033[0m $*"; }

as_root() { if [[ $EUID -ne 0 ]]; then sudo -E "$@"; else "$@"; fi; }

xray_on()  { as_root systemctl enable --now xray >/dev/null 2>&1 || true; }
xray_off() { as_root systemctl stop xray >/dev/null 2>&1 || true; }

force_ipv4_for_apt() {
  as_root bash -c 'cat >/etc/apt/apt.conf.d/99force-ipv4 <<EOF
Acquire::ForceIPv4 "true";
Acquire::http::Timeout "60";
Acquire::https::Timeout "60";
Acquire::Retries "10";
EOF'
}

apt_clean_fix() {
  warn "Cleaning apt cache + fixing lists..."
  as_root rm -rf /var/lib/apt/lists/*
  as_root apt-get clean || true
}

set_sources_list() {
  local base="$1"
  log "Writing /etc/apt/sources.list using base mirror: $base"
  as_root bash -c "cat >/etc/apt/sources.list <<EOF
deb $base jammy main restricted universe multiverse
deb $base jammy-updates main restricted universe multiverse
deb $base jammy-security main restricted universe multiverse
deb $base jammy-backports main restricted universe multiverse
EOF"
}

apt_update() { log "apt-get update..."; as_root apt-get update -y; }
apt_install() { log "apt-get install packages..."; as_root apt-get install -y --no-install-recommends "$@"; }

try_install_with_mirror_mode() {
  local mode="$1"
  local mirror="$2"
  shift 2
  local pkgs=("$@")

  log "=== MODE=$mode MIRROR=$mirror ==="

  if [[ "$mode" == "IR" ]]; then
    log "Turning XRAY OFF for Iran mirror..."
    xray_off
  else
    log "Turning XRAY ON for global mirror..."
    xray_on
  fi

  force_ipv4_for_apt
  set_sources_list "$mirror"

  for attempt in {1..6}; do
    log "Attempt $attempt/6 with $mirror"
    apt_clean_fix
    if apt_update; then
      if apt_install "${pkgs[@]}"; then
        log "SUCCESS installing packages via $mirror"
        return 0
      fi
    fi
    warn "Failed attempt $attempt with $mirror. Sleeping 5s..."
    sleep 5
  done

  warn "Mirror failed: $mirror"
  return 1
}

install_core_packages_forever() {
  local pkgs=("$@")

  IR_MIRRORS=(
    "http://ir.ubuntu.sindad.cloud/ubuntu"
    "http://ubuntu.mirrors.pardisco.co/ubuntu"
    "http://mirror.faraso.org/ubuntu"
  )

  GLOBAL_MIRRORS=(
    "http://archive.ubuntu.com/ubuntu"
    "http://ftp.ubuntu.com/ubuntu"
    "http://mirrors.edge.kernel.org/ubuntu"
    "http://mirror.arizona.edu/ubuntu"
  )

  while true; do
    for m in "${IR_MIRRORS[@]}"; do
      if try_install_with_mirror_mode "IR" "$m" "${pkgs[@]}"; then
        return 0
      fi
    done

    for m in "${GLOBAL_MIRRORS[@]}"; do
      if try_install_with_mirror_mode "GLOBAL" "$m" "${pkgs[@]}"; then
        return 0
      fi
    done

    warn "All mirrors failed in this round. Restarting XRAY and retrying after 15s..."
    xray_on
    sleep 15
  done
}

install_ollama() {
  log "Installing Ollama..."
  if command -v ollama >/dev/null 2>&1; then
    log "Ollama already installed."
    return 0
  fi

  xray_on
  for i in {1..8}; do
    if curl -4 -fsSL https://ollama.com/install.sh | sh; then
      return 0
    fi
    warn "Ollama install failed (try $i/8). Restarting XRAY and waiting..."
    as_root systemctl restart xray || true
    sleep 6
  done
  err "Failed to install Ollama."
  exit 1
}

enable_ollama() { log "Enabling Ollama..."; as_root systemctl enable --now ollama.service; }

setup_project_dir() {
  log "Creating project dir: $PROJECT_DIR"
  as_root mkdir -p "$PROJECT_DIR"
  as_root chown -R "$USER":"$USER" "$PROJECT_DIR"
  cp -r ./* "$PROJECT_DIR"/
}

setup_python_env() {
  log "Creating venv + installing Python deps..."
  cd "$PROJECT_DIR"
  python3 -m venv venv
  source venv/bin/activate
  python -m pip install -U pip

  xray_on
  for i in {1..8}; do
    if pip install fastapi uvicorn requests feedparser beautifulsoup4 lxml python-dateutil pydantic gdeltdoc; then
      return 0
    fi
    warn "pip install failed (try $i/8). Restarting XRAY..."
    as_root systemctl restart xray || true
    sleep 6
  done

  err "pip install failed after many retries."
  exit 1
}

set_model_in_config() {
  log "Setting MODEL_NAME=$MODEL_NAME in config.py"
  python3 - <<PY
import pathlib, re, os
p = pathlib.Path("/opt/market_ai/config.py")
txt = p.read_text(encoding="utf-8")
model = os.environ.get("MODEL_NAME","mistral:7b-instruct")
txt2 = re.sub(r'MODEL_NAME\\s*=\\s*".*?"', f'MODEL_NAME = "{model}"', txt)
p.write_text(txt2, encoding="utf-8")
print("MODEL_NAME set to:", model)
PY
}

pull_model() {
  log "Pulling Ollama model: $MODEL_NAME"
  xray_on
  for i in {1..8}; do
    if ollama pull "$MODEL_NAME"; then
      return 0
    fi
    warn "ollama pull failed (try $i/8). Restarting XRAY..."
    as_root systemctl restart xray || true
    sleep 8
  done
  warn "Model pull still failing, continuing."
  return 0
}

install_systemd_units() {
  log "Installing systemd units..."
  as_root cp "$PROJECT_DIR/systemd/market-ai-api.service" /etc/systemd/system/market-ai-api.service
  as_root cp "$PROJECT_DIR/systemd/market-ai-job.service" /etc/systemd/system/market-ai-job.service
  as_root cp "$PROJECT_DIR/systemd/market-ai-job.timer" /etc/systemd/system/market-ai-job.timer
  as_root systemctl daemon-reload
  as_root systemctl enable --now market-ai-api.service
  as_root systemctl enable --now market-ai-job.timer
}

final_msg() {
  log "DONE."
  echo "Test:"
  echo "  curl -s http://localhost:${PORT}/signal | jq"
  echo "  curl -s -X POST http://localhost:${PORT}/run | jq"
}

PKGS=(
  python3 python3-venv python3-pip git curl jq
  build-essential
  libxml2-dev libxslt1-dev zlib1g-dev
  ca-certificates
)

install_core_packages_forever "${PKGS[@]}"
install_ollama
enable_ollama
setup_project_dir
setup_python_env
set_model_in_config
pull_model
install_systemd_units
final_msg
