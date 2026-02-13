# Patch: رفع خطای اجرای دستی + مقاوم‌سازی ArticleParser

این پچ 3 مشکل اصلی لاگ شما را برطرف می‌کند:

1) `ImportError: cannot import name 'INDICATOR_SAFETY_MIN_BARS' from config`
2) `ImportError: cannot import name 'ArticleParser' from article_parser`
3) خطاهای مربوط به نبودن `bs4` (BeautifulSoup) — در این پچ وجود `bs4` اختیاری شده است.

## فایل‌های داخل پچ
- `config.py`
- `article_parser.py`
- `runner.py`
- `market-ai-job.timer`
- `market-ai-job.service`
- `vpn_manager.py`

## نصب پچ
1) وارد مسیر پروژه شوید:

```bash
cd /opt/market_ai
```

2) از فایل‌های فعلی بکاپ بگیرید:

```bash
cp -av config.py config.py.bak.$(date +%F_%H%M%S)
cp -av article_parser.py article_parser.py.bak.$(date +%F_%H%M%S)
cp -av runner.py runner.py.bak.$(date +%F_%H%M%S)
```

3) فایل زیپ پچ را دانلود کرده و در همان مسیر پروژه unzip کنید (جایگزینی فایل‌ها):

```bash
unzip -o market_ai_patch_manualfix_xvpn_v2.zip -d /opt/market_ai
```

## اجرای دستی (تست)
حتماً با پایتون venv اجرا کنید:

```bash
/opt/market_ai/venv/bin/python /opt/market_ai/runner.py
```

## رفع خطای sudoers
شما فایل `/etc/sudoers.d/market-ai` را با کامای انتهای خط ذخیره کرده‌اید و همین باعث خطای syntax شده است.

1) اول فایل خراب را حذف کنید:

```bash
sudo rm -f /etc/sudoers.d/market-ai
```

2) سپس فایل صحیح را با `visudo` بسازید:

```bash
sudo visudo -f /etc/sudoers.d/market-ai
```

و دقیقاً این یک خط را داخل فایل قرار دهید (بدون کامای انتهای خط):

```
pouria ALL=(root) NOPASSWD: /usr/bin/systemctl start xvpn.service, /usr/bin/systemctl stop xvpn.service, /usr/bin/systemctl restart xvpn.service, /usr/bin/systemctl is-active xvpn.service, /usr/bin/systemctl status xvpn.service
```

## راه‌اندازی سرویس‌ها و تایمرها
بعد از جایگزینی فایل‌ها:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now market-ai-api.service
sudo systemctl enable --now market-ai-job.timer
sudo systemctl enable --now market-ai-sources.timer
```

## بررسی وضعیت و لاگ

```bash
systemctl status market-ai-job.timer market-ai-api.service xvpn.service
journalctl -u market-ai-job.service -n 200 --no-pager
```
