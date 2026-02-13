Patch v4 (Fix ImportError: get_logger)

این پچ فقط فایل logging_setup.py را به‌روزرسانی می‌کند تا تابع get_logger() اضافه شود.
این خطا باعث می‌شد اجرای دستی runner.py و همچنین market-ai-job.service با خطای زیر متوقف شود:
ImportError: cannot import name 'get_logger' from 'logging_setup'

نحوه اعمال پچ:
1) داخل مسیر پروژه:
   cd /opt/market_ai

2) بکاپ از فایل فعلی:
   cp -av logging_setup.py logging_setup.py.bak.$(date +%F_%H%M%S)

3) فایل پچ را جایگزین کنید (پس از دانلود و استخراج zip):
   cp -av logging_setup.py /opt/market_ai/logging_setup.py

4) (اختیاری ولی پیشنهاد می‌شود) env را برای اجرای دستی لود کنید:
   set -a
   source /opt/market_ai/market_ai.env
   set +a

5) تست اجرای دستی:
   /opt/market_ai/venv/bin/python /opt/market_ai/runner.py

6) ریستارت سرویس‌ها:
   sudo systemctl daemon-reload
   sudo systemctl restart market-ai-api.service
   sudo systemctl restart market-ai-job.service

7) مشاهده لاگ:
   journalctl -u market-ai-job.service -n 200 --no-pager
