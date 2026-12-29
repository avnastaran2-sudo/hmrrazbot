# همراز روی Cloudflare (رایگان)

این نسخه به‌جای Python polling از Telegram Webhook استفاده می‌کند و روی Cloudflare Workers + D1 اجرا می‌شود.

## ۱) ساخت دیتابیس
1. وارد https://dash.cloudflare.com/ شو و حساب رایگان بساز/وارد شو.
2. از Workers & Pages > D1 SQL Database یک دیتابیس با نام \`hmrraz-db\` بساز.
3. بخش Console دیتابیس را باز کن و تمام محتوای فایل \`schema.sql\` را اجرا کن.
4. Database ID را از صفحه دیتابیس کپی کن.

## ۲) ساخت Worker
1. Workers & Pages > Create > Worker را بزن و اسم را \`hmrrazbot\` بگذار.
2. وارد Edit code شو و محتوای \`worker.js\` را جایگزین کن و Deploy بزن.
3. در Settings > Bindings یک D1 Database Binding اضافه کن:
   - Variable name: \`DB\`
   - Database: \`hmrraz-db\`
4. در Settings > Variables and Secrets سه مقدار اضافه کن:
   - \`BOT_TOKEN\` = توکن BotFather (Secret)
   - \`BOT_USERNAME\` = \`hmrrazbot\` (Text)
   - \`WEBHOOK_SECRET\` = یک رشته تصادفی طولانی شامل حروف و عدد (Secret)
5. پس از تغییر Binding یا Secretها دوباره Deploy کن.
6. آدرس Worker را یادداشت کن؛ معمولاً شبیه \`https://hmrrazbot.<account>.workers.dev\` است.

## ۳) وصل کردن تلگرام به Worker
روی کامپیوتر/Termux دستور زیر را اجرا کن؛ جای مقادیر داخل <> را با مقدارهای خودت عوض کن. توکن را در این چت نفرست:

\`\`\`bash
curl -X POST "https://api.telegram.org/bot<BOT_TOKEN>/setWebhook" \\
  -H "Content-Type: application/json" \\
  -d '{"url":"https://<WORKER_URL>/telegram","secret_token":"<WEBHOOK_SECRET>","allowed_updates":["message","callback_query"]}'
\`\`\`

موفقیت یعنی پاسخ JSON شامل \`"ok":true\` باشد. بعد آدرس \`https://<WORKER_URL>/health\` را باز کن؛ باید \`Hamraz is alive\` ببینی.

## نکات
- توکن ربات و WEBHOOK_SECRET را فقط به‌صورت Secret در Cloudflare ذخیره کن.
- ربات به سرور روشن ۲۴ساعته نیاز ندارد؛ webhook با رسیدن هر پیام Worker را اجرا می‌کند.
- سقف رایگان Cloudflare محدود است؛ با عبور از سهمیهٔ روزانه، پردازش تا بازنشانی سهمیه ممکن است متوقف شود.
- این نسخه امکانات اصلی ثبت‌نام، پروفایل، کشف، درخواست/قبول چت، چت ناشناس، لینک اختصاصی، صندوق پیام، بلاک، گزارش و حذف حساب را دارد. فیلترهای پیشرفته و پنل مدیریت کامل هنوز در این نسخه پیاده نشده‌اند.
