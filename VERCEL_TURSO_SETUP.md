# راه‌اندازی همراز روی Vercel + Turso

این نسخه از همان منطق ربات و دیتابیس SQLite استفاده می‌کند؛ دیگر به Cloudflare Workers یا D1 نیاز نیست.

## ۱. ساخت دیتابیس رایگان در Turso
1. وارد https://turso.tech/ شو و حساب بساز.
2. یک دیتابیس با نام `hmrraz` ایجاد کن.
3. از بخش Connect، مقدار Database URL و Auth Token را بردار.

## ۲. ساخت پروژه Vercel از GitHub
1. وارد https://vercel.com/new شو.
2. مخزن `avnastaran2-sudo/hmrrazbot` را Import کن.
3. Framework Preset را روی Other بگذار.
4. Build Command را خالی بگذار؛ سپس Deploy را بزن.

## ۳. متغیرهای محیطی Vercel
در Project > Settings > Environment Variables این چهار مقدار را اضافه کن:
- `BOT_TOKEN`: توکن ربات از BotFather (نوع Secret)
- `BOT_USERNAME`: مقدار `hmrrazbot`
- `WEBHOOK_SECRET`: یک رشته تصادفی طولانی (Secret)
- `TURSO_DATABASE_URL`: آدرس دیتابیس Turso
- `TURSO_AUTH_TOKEN`: توکن اتصال Turso (Secret)

پس از ذخیره متغیرها، یک Redeploy انجام بده.

## ۴. تنظیم Webhook تلگرام
بعد از Deploy، دامنه پروژه را بردار و این درخواست را با مقادیر واقعی اجرا کن:
```bash
curl -X POST "https://api.telegram.org/bot<BOT_TOKEN>/setWebhook" \
  -H "Content-Type: application/json" \
  -d '{"url":"https://<VERCEL_DOMAIN>/api/telegram","secret_token":"<WEBHOOK_SECRET>","allowed_updates":["message","callback_query"]}'
```
پاسخ باید شامل `"ok":true` باشد. سپس در تلگرام به `@hmrrazbot` پیام `/start` بده.

## امنیت
توکن BotFather و توکن دیتابیس را در چت یا GitHub قرار نده. فقط در Environment Variables خود Vercel وارد کن.

## محدودیت‌ها
Vercel Functions و Turso پلن رایگان محدودیت مصرف و زمان اجرا دارند؛ رایگان بودن به معنی تضمین فعالیت نامحدود نیست. این تغییر فایل‌های استقرار را آماده می‌کند، اما Deploy و تنظیم Secretها در حساب‌های Vercel/Turso و ثبت Webhook تلگرام هنوز باید انجام شود.
