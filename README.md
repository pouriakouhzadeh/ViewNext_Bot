# Gold Market AI (Fundamental + Technical)

این پروژه هر ۱۵ دقیقه اخبار مرتبط با طلا (XAUUSD) را از منابع مختلف جمع‌آوری می‌کند، با کمک مدل محلی Ollama تحلیل می‌کند و دو خروجی ارائه می‌دهد:

1) **API /signal** (برای ربات معامله‌گر) – فرمت خروجی **بدون تغییر** حفظ شده است.
2) **داشبورد وب** (برای کاربر) – خلاصه‌ی فاندامنتال/تکنیکال + شاخص‌ها + تشخیص خبر مهم.

## 1) فایل منابع (sources.txt)
منابع در فایل `sources.txt` قرار دارند و به راحتی قابل ویرایش هستند.

فرمت هر خط:

```
CATEGORY|KIND|NAME|URL
```

- CATEGORY: `FUNDAMENTAL` یا `TECHNICAL`
- KIND:
  - `RSS` → لینک RSS/Atom
  - `SITE` → لینک وبسایت معمولی. برنامه **هم تلاش می‌کند سایت را باز کند** و اگر نشد در لاگ دلیل را می‌نویسد، اما برای دریافت خبر از **GDELT (دامنه)** استفاده می‌کند تا وابسته به اسکرپینگ شکننده نباشد.

> نکته: اگر سایت/فید باز نشود، خطای دقیق با نام سایت و URL در فایل لاگ ثبت می‌شود.

## 2) لاگ‌ها
فایل لاگ پیش‌فرض:

- `/opt/market_ai/logs/market_ai.log`

همزمان لاگ‌ها در `journalctl` هم موجود است.

## 3) اجرای پروژه روی لینوکس (Ubuntu Server)
### ساخت پوشه و کپی فایل‌ها
روی سرور:

```bash
sudo mkdir -p /opt/market_ai
sudo cp -r ./* /opt/market_ai/
sudo chown -R $USER:$USER /opt/market_ai
```

### نصب وابستگی‌ها
در محیط ویرچوال توصیه می‌شود:

```bash
cd /opt/market_ai
python3 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -r requirements.txt
```

### اجرای Ollama
حتماً Ollama روی سرور فعال باشد و یک مدل (پیشنهاد: llama3) pull شده باشد:

```bash
ollama serve
ollama pull llama3
```

### فعال‌سازی سرویس‌ها (systemd)
فایل‌های service/timer در همین پروژه موجود هستند. آن‌ها را به systemd کپی کنید:

```bash
sudo cp market-ai-api.service /etc/systemd/system/
sudo cp market-ai-job.service /etc/systemd/system/
sudo cp market-ai-job.timer /etc/systemd/system/

sudo systemctl daemon-reload
sudo systemctl enable --now market-ai-api.service
sudo systemctl enable --now market-ai-job.timer
```

### تست دستی
```bash
curl http://127.0.0.1:8000/signal
curl http://127.0.0.1:8000/dashboard
```

### مشاهده‌ی وضعیت و لاگ‌ها
```bash
sudo systemctl status market-ai-api.service
sudo systemctl status market-ai-job.timer
sudo journalctl -u market-ai-job.service -f
sudo tail -f /opt/market_ai/logs/market_ai.log
```

## 4) استفاده از داشبورد روی ویندوز (شبکه محلی)
اگر IP سرور `192.168.12.11` است:

- در مرورگر ویندوز باز کنید:

```
http://192.168.12.11:8000/
```

داشبورد هر ۶۰ ثانیه خودش آپدیت می‌شود (API `/dashboard` را صدا می‌زند).

> اگر فایروال Ubuntu فعال است، پورت 8000 را باز کنید.

## 5) اسکریپت کشف منابع جدید
برای پیدا کردن دامنه‌های جدید از روی اخبار اخیر (GDELT):

```bash
cd /opt/market_ai
source .venv/bin/activate
python discover_sources.py --timespan 7d --maxrecords 250 --top 60
```

فایل `discovered_sources.txt` تولید می‌شود و می‌توانید خطوط آن را به `sources.txt` اضافه کنید.

### اجرای مستقیم فایل HTML روی ویندوز (اختیاری)
اگر دوست دارید فایل را به صورت محلی (بدون سرویس‌دهی از سرور) اجرا کنید:

1) پوشه‌ی `webui` را روی ویندوز کپی کنید.
2) فایل `index.html` را با مرورگر باز کنید (Double click).
3) به صورت پیش‌فرض، صفحه به API این آدرس وصل می‌شود:

```
http://192.168.12.11:8000
```

اگر IP سرور فرق دارد، مقدار `DEFAULT_SERVER` را در فایل `webui/app.js` تغییر دهید.
