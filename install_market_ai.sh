#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/opt/market_ai"
PORT="8000"
MODEL_NAME="${MODEL_NAME:-mistral:7b-instruct}"  # override: MODEL_NAME=llama3.1:8b-instruct ./install.sh

echo "[1/8] Installing OS packages..."
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git curl jq build-essential \
  lxml2-dev libxslt1-dev zlib1g-dev

echo "[2/8] Installing Ollama..."
if ! command -v ollama >/dev/null 2>&1; then
  curl -fsSL https://ollama.com/install.sh | sh
else
  echo "Ollama already installed."
fi

echo "[3/8] Ensuring Ollama service is running..."
sudo systemctl enable --now ollama.service

echo "[4/8] Creating project directory at $PROJECT_DIR ..."
sudo mkdir -p "$PROJECT_DIR"
sudo chown -R "$USER":"$USER" "$PROJECT_DIR"

echo "[5/8] Copying project files into $PROJECT_DIR ..."
# Run this script from the extracted project folder.
cp -r ./* "$PROJECT_DIR"/

echo "[6/8] Creating Python virtualenv + installing libs..."
cd "$PROJECT_DIR"
python3 -m venv venv
source venv/bin/activate
pip install -U pip
pip install fastapi uvicorn requests feedparser beautifulsoup4 lxml python-dateutil pydantic gdeltdoc

echo "[7/8] Pulling LLM model: $MODEL_NAME ..."
ollama pull "$MODEL_NAME" || true

echo "[7.1/8] Setting MODEL_NAME in config.py ..."
python3 - <<'PY'
import pathlib, re, os
cfg_path = pathlib.Path("/opt/market_ai/config.py")
cfg = cfg_path.read_text(encoding="utf-8")
model = os.environ.get("MODEL_NAME","mistral:7b-instruct")
cfg2 = re.sub(r'MODEL_NAME\\s*=\\s*".*?"', f'MODEL_NAME = "{model}"', cfg)
cfg_path.write_text(cfg2, encoding="utf-8")
print("MODEL_NAME set to:", model)
PY

echo "[8/8] Installing systemd units..."
sudo cp "$PROJECT_DIR/systemd/market-ai-api.service" /etc/systemd/system/market-ai-api.service
sudo cp "$PROJECT_DIR/systemd/market-ai-job.service" /etc/systemd/system/market-ai-job.service
sudo cp "$PROJECT_DIR/systemd/market-ai-job.timer" /etc/systemd/system/market-ai-job.timer
sudo systemctl daemon-reload

echo "Enabling API service..."
sudo systemctl enable --now market-ai-api.service

echo "Enabling 15-minute timer..."
sudo systemctl enable --now market-ai-job.timer

echo ""
echo "DONE."
echo "Test:"
echo "  curl -s http://localhost:${PORT}/signal | jq"
echo "  curl -s -X POST http://localhost:${PORT}/run | jq"
echo ""
echo "Logs:"
echo "  journalctl -u market-ai-api.service -n 200 --no-pager"
echo "  journalctl -u market-ai-job.service -n 200 --no-pager"
