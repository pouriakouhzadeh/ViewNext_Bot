# Market AI – Fix pack (Ollama + Technical news + 5min timer)

## 1) Fix permissions (SQLite readonly / venv permission)
Run on server:

```bash
sudo systemctl stop market-ai-api.service market-ai-job.timer market-ai-job.service || true

# Make sure project folder is owned by your user (replace 'pouria' if needed)
sudo chown -R pouria:pouria /opt/market_ai
sudo chmod -R u+rwX,g+rwX /opt/market_ai

# If you run services as a dedicated user (recommended), chown to that user instead.
```

## 2) Ensure Ollama is installed and running
### Check
```bash
curl -s http://127.0.0.1:11434/api/tags | head
```

If the command prints nothing / hangs / connection refused:

### Install (official)
```bash
curl -fsSL https://ollama.com/install.sh | sh
```

### Start service
On most Ubuntu installs, Ollama ships with a systemd unit:
```bash
sudo systemctl enable --now ollama
sudo systemctl status ollama --no-pager
```

If you don't have the service, run it manually:
```bash
ollama serve
```

### Pull a model (example)
```bash
ollama pull llama3
curl -s http://127.0.0.1:11434/api/tags | head
```

## 3) Apply this patch pack
Copy files over your project:

```bash
sudo systemctl stop market-ai-api.service market-ai-job.timer market-ai-job.service || true

cp -f runner.py /opt/market_ai/runner.py
cp -f dashboard_analyzer.py /opt/market_ai/dashboard_analyzer.py
cp -f sources.txt /opt/market_ai/sources.txt
sudo cp -f market-ai-job.timer /etc/systemd/system/market-ai-job.timer

sudo systemctl daemon-reload
sudo systemctl enable --now market-ai-api.service
sudo systemctl enable --now market-ai-job.timer
sudo systemctl start market-ai-job.service
```

## 4) Verify technical section
Run once:
```bash
cd /opt/market_ai
source venv/bin/activate
python3 runner.py
```

Then open:
- http://SERVER_IP:8000/ui/
