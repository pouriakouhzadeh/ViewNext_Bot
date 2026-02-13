#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/opt/market_ai"
BUNDLE_ZIP="./wheels_bundle.zip"

if [[ ! -f "$BUNDLE_ZIP" ]]; then
  echo "ERROR: wheels_bundle.zip not found in current folder."
  exit 1
fi

sudo apt update || true
sudo apt install -y python3 python3-venv python3-pip unzip || true

sudo mkdir -p "$PROJECT_DIR"
sudo chown -R "$USER":"$USER" "$PROJECT_DIR"

mkdir -p wheels_offline
unzip -o "$BUNDLE_ZIP" -d wheels_offline

cd "$PROJECT_DIR"
python3 -m venv venv
source venv/bin/activate
python -m pip install -U pip

pip install --no-index --find-links "$(pwd)/../wheels_offline" \
  fastapi uvicorn requests feedparser beautifulsoup4 lxml python-dateutil pydantic gdeltdoc

echo "Offline Python deps installed successfully."
