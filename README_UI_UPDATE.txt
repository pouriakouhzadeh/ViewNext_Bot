UI Update Notes
--------------
This build includes the "Dark Finance" responsive dashboard UI.

If you already have the backend running and only want to fix the UI:
  1) Copy the webui folder into /opt/market_ai/ (overwrite existing):
       sudo cp -r ./webui /opt/market_ai/
  2) Restart API:
       sudo systemctl restart market-ai-api.service
  3) Hard refresh browser (Ctrl+F5).
