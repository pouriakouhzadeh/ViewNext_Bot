این پچ مشکل زیر را رفع می‌کند:
ValueError: invalid literal for int() with base 10: '25.0'

علت: در config.py مقدار MARKET_AI_VPN_VERIFY_TIMEOUT_SEC به صورت '25.0' (float) خوانده می‌شد ولی با int() پارس می‌شد.
راه‌حل: پارسر امن _env_int اضافه شد تا مقادیر '25' یا '25.0' را درست بخواند.

فایل‌های داخل این ZIP:
- config.py
- README_MANUALFIX_V3.txt
