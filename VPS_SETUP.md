# راه‌اندازی همراز روی VPS لینوکس

این راهنما برای نسخهٔ Python (`main.py`) و PostgreSQL است؛ فایل `worker.js` فقط برای Cloudflare Workers است و روی VPS اجرا نمی‌شود.

## حداقل محیط پیشنهادی
- Ubuntu 22.04 یا 24.04
- Python 3.11 یا جدیدتر
- PostgreSQL 14 یا جدیدتر
- حداقل 1 GB RAM (برای شروع؛ 2 GB راحت‌تر است)
- دسترسی خروجی HTTPS به `api.telegram.org`

## 1) آماده‌سازی سیستم
```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip postgresql postgresql-contrib git
sudo adduser --system --group --home /opt/hamraz hamraz
sudo -u postgres psql
```

در کنسول PostgreSQL اجرا کن (رمز قوی انتخاب کن):
```sql
CREATE USER hamraz_user WITH PASSWORD 'REPLACE_WITH_A_LONG_RANDOM_PASSWORD';
CREATE DATABASE hamraz OWNER hamraz_user;
\\q
```

## 2) دریافت کد
```bash
sudo -u hamraz git clone https://github.com/avnastaran2-sudo/hmrrazbot.git /opt/hamraz
cd /opt/hamraz
sudo -u hamraz python3 -m venv .venv
sudo -u hamraz .venv/bin/pip install --upgrade pip
sudo -u hamraz .venv/bin/pip install -r requirements.txt
```

## 3) تنظیم متغیرهای محرمانه
```bash
sudo -u hamraz cp /opt/hamraz/.env.example /opt/hamraz/.env
sudo chmod 600 /opt/hamraz/.env
sudo nano /opt/hamraz/.env
```

مقادیر واقعی `BOT_TOKEN` و `DATABASE_URL` را فقط روی خود سرور وارد کن؛ هرگز در GitHub یا چت نفرست. نمونه اتصال محلی:
`DATABASE_URL=postgresql://hamraz_user:PASSWORD@127.0.0.1:5432/hamraz`

`ADMIN_IDS` شناسه عددی تلگرام مدیر است. برای چند مدیر، شناسه‌ها را با کاما جدا کن.

## 4) اجرای آزمایشی
```bash
sudo -u hamraz bash -c 'set -a; source /opt/hamraz/.env; set +a; cd /opt/hamraz; /opt/hamraz/.venv/bin/python main.py'
```

اگر ربات در تلگرام پاسخ داد، با `Ctrl+C` متوقفش کن و سرویس دائمی را نصب کن.

## 5) اجرای دائمی با systemd
```bash
sudo cp /opt/hamraz/hamraz.service.example /etc/systemd/system/hamraz.service
sudo systemctl daemon-reload
sudo systemctl enable --now hamraz
sudo systemctl status hamraz
```

دیدن لاگ‌ها:
```bash
sudo journalctl -u hamraz -f
```

## نکته‌های مهم
- این نسخه از long polling استفاده می‌کند؛ برای همین روی VPS نیازی به دامنه یا webhook نیست.
- دیتابیس PostgreSQL در اولین اجرای برنامه، جدول‌های لازم را ایجاد می‌کند.
- از دیتابیس به‌صورت منظم بکاپ بگیر.
- `BOT_TOKEN` و رمز دیتابیس را در فایل `.env` نگه دار و دسترسی فایل را محدود کن.
- قبل از استفاده عمومی، ثبت‌نام، چت، پیام ناشناس، بلاک و گزارش را با دو حساب آزمایش کن.
- فیلترهای پیشرفته، پنل مدیریت کامل، محدودیت نرخ پیشرفته و ابزارهای ضدسوءاستفاده هنوز در این نسخه کامل نیستند.
