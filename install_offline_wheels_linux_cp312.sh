#!/usr/bin/env bash
set -euo pipefail

# ==========================================================
# Offline install on Ubuntu Server (Python 3.12)
# Input: wheels_linux_cp312.zip (copied from Windows)
# - No apt required
# - Uses python zipfile to extract
# ==========================================================

PROJECT_DIR="/opt/market_ai"
BUNDLE_ZIP="./wheels_linux_cp312.zip"
WHEEL_DIR="./wheels_linux_cp312"

if [[ ! -f "$BUNDLE_ZIP" ]]; then
  echo "ERROR: wheels_linux_cp312.zip not found in current folder."
  exit 1
fi

mkdir -p "$WHEEL_DIR"

echo "[1/4] Extracting zip with python..."
python3 - <<PY
import zipfile
with zipfile.ZipFile(r"$BUNDLE_ZIP","r") as z:
    z.extractall(r"$WHEEL_DIR")
print("Extracted to:", r"$WHEEL_DIR")
PY

echo "[2/4] Ensuring project dir exists..."
sudo mkdir -p "$PROJECT_DIR"
sudo chown -R "$USER":"$USER" "$PROJECT_DIR"

cd "$PROJECT_DIR"

echo "[3/4] Creating/using venv..."
python3 -m venv venv
source venv/bin/activate
python -m pip install -U pip

echo "[4/4] Installing packages offline from wheels..."
pip install --no-index --find-links "$(pwd)/../$(basename "$WHEEL_DIR")" \
  fastapi uvicorn requests feedparser beautifulsoup4 lxml python-dateutil pydantic gdeltdoc

echo "OK: Offline Python deps installed successfully."
