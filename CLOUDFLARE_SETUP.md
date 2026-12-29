# همراز روی Cloudflare (پلن رایگان)

این نسخه به‌جای Python polling از Telegram Webhook استفاده می‌کند و روی Cloudflare Workers + D1 اجرا می‌شود.

## ۱) ساخت دیتابیس D1
1. وارد https://dash.cloudflare.com/ شو و حساب رایگان بساز یا وارد شو.
2. از **Workers & Pages > D1 SQL Database** یک دیتابیس با نام `hmrraz-db` بساز.
3. دیتابیس را باز کن، وارد بخش Console شو و تمام محتوای فایل `schema.sql` را اجرا کن.
4. شناسهٔ دیتابیس (Database ID) را کپی کن.
5. در GitHub فایل `wrangler.toml` را باز کن، Edit بزن و مقدار `REPLACE_WITH_YOUR_D1_DATABASE_ID` را با شناسهٔ واقعی جایگزین و Commit کن.

## ۲) اتصال GitHub و Deploy
1. در Cloudflare برو به **Workers & Pages > Create application > Workers > Import a repository**.
2. GitHub را وصل کن و مخزن `avnastaran2-sudo/hmrrazbot` را انتخاب کن.
3. نام Worker را `hmrrazbot` بگذار. اگر تنظیمات Build خواست، Build command را خالی بگذار و Deploy command را `npx wrangler deploy` قرار بده.
4. Deploy را اجرا کن. اگر Cloudflare برای مجوز GitHub درخواست تأیید کرد، خودت تأیید کن.
5. پس از Deploy، در Worker بخش Settings > Variables and Secrets این موارد را اضافه کن:
   - `BOT_TOKEN` = توکن BotFather، حتماً از نوع Secret
   - `BOT_USERNAME` = `hmrrazbot` از نوع Text
   - `WEBHOOK_SECRET` = یک رشتهٔ تصادفی طولانی از نوع Secret؛ مثلاً خروجی `openssl rand -hex 32`
6. در Settings > Bindings بررسی کن D1 binding با نام متغیر `DB` به دیتابیس `hmrraz-db` وصل باشد. اگر نبود، اضافه‌اش کن.
7. پس از افزودن متغیرها یا Binding دوباره Deploy کن.
8. آدرس Worker را یادداشت کن؛ معمولاً شبیه `https://hmrrazbot.<account>.workers.dev` است.

## ۳) اتصال تلگرام به Worker
در Termux یا ترمینال دستور زیر را اجرا کن و مقادیر داخل <> را با مقدارهای واقعی جایگزین کن. توکن را در این چت نفرست:

```bash
curl -X POST "https://api.telegram.org/bot<BOT_TOKEN>/setWebhook" \
  -H "Content-Type: application/json" \
  -d '{"url":"https://<WORKER_URL>/telegram","secret_token":"<WEBHOOK_SECRET>","allowed_updates":["message","callback_query"]}'
```

موفقیت یعنی پاسخ JSON شامل `"ok":true` باشد. سپس `https://<WORKER_URL>/health` را باز کن؛ باید `Hamraz is alive` ببینی. بعد در تلگرام به `@hmrrazbot` پیام `/start` بده.

## محدودیت‌های پلن رایگان
- Workers Free: روزانه ۱۰۰٬۰۰۰ درخواست و ۱۰ میلی‌ثانیه CPU برای هر درخواست.
- D1 Free: حداکثر ۵۰۰ مگابایت برای هر دیتابیس، ۵ میلیون ردیف خوانده‌شده و ۱۰۰ هزار ردیف نوشته‌شده در روز.
- در صورت عبور از سهمیه‌های روزانه، پردازش ممکن است تا بازنشانی سهمیه متوقف شود؛ اطلاعات ذخیره‌شده حذف نمی‌شوند.

## امنیت و وضعیت
- توکن و WEBHOOK_SECRET فقط در Cloudflare Secrets قرار بگیرند؛ هرگز در GitHub Commit نشوند.
- Worker با Webhook اجرا می‌شود و نیازی به سرور همیشه روشن ندارد.
- کد نسخهٔ اولیه قابلیت‌های اصلی پروفایل، کشف، چت، لینک ناشناس، صندوق پیام، بلاک، گزارش و حذف حساب را دارد. فیلترهای پیشرفته و پنل مدیریت کامل هنوز پیاده نشده‌اند.
- این مخزن هنوز به حساب Cloudflare متصل و Deploy نشده است؛ اتصال حساب و تنظیم Secretها باید توسط صاحب حساب انجام شود.
