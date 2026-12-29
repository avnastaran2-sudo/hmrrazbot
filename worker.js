const API = (token, method) => \`https://api.telegram.org/bot\${token}/\${method}\`;
const esc = (s = "") => String(s).replace(/[&<>"']/g, c => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" }[c]));
const token = () => crypto.randomUUID().replace(/-/g, "");
const kb = rows => ({ inline_keyboard: rows.map(row => row.map(([text, callback_data]) => ({ text, callback_data }))) });
const HOME = kb([
  [{text:"👤 پروفایل من",callback_data:"profile"},{text:"🔎 پیدا کردن آدم‌ها",callback_data:"discover"}],
  [{text:"💌 درخواست‌های چت",callback_data:"requests"},{text:"📥 صندوق پیام",callback_data:"inbox"}],
  [{text:"🔗 لینک ناشناس من",callback_data:"mylink"},{text:"⚙️ تنظیمات",callback_data:"settings"}]
]);

async function tg(env, method, body) {
  const r = await fetch(API(env.BOT_TOKEN, method), {
    method:"POST", headers:{"content-type":"application/json"}, body:JSON.stringify(body)
  });
  const data = await r.json();
  if (!data.ok) console.error("Telegram API error", method, data.description);
  return data;
}
const send = (env, chat_id, text, extra={}) => tg(env,"sendMessage",{chat_id,text, ...extra});
const answer = (env, callback_query_id, text) => tg(env,"answerCallbackQuery",{callback_query_id,text});
const user = (env,id) => env.DB.prepare("SELECT * FROM users WHERE tg_id=?").bind(id).first();
async function ensure(env,id) {
  await env.DB.prepare("INSERT OR IGNORE INTO users(tg_id,link_token,online_at) VALUES(?,?,?)").bind(id,token(),Date.now()).run();
  await env.DB.prepare("UPDATE users SET online_at=? WHERE tg_id=?").bind(Date.now(),id).run();
  return user(env,id);
}
const setState = (env,id,state,data="") => env.DB.prepare("UPDATE users SET state=?,state_data=? WHERE tg_id=?").bind(state,data,id).run();
const profileText = u => u?.alias
  ? \`👤 <b>\${esc(u.alias)}</b>\\n🎂 سن: \${u.age || "ثبت نشده"}\\n📍 شهر: \${esc(u.city || "ثبت نشده")}\\n📝 درباره من: \${esc(u.bio || "—")}\\n✨ علایق: \${esc(u.interests || "—")}\\n👥 جنسیت: \${esc(u.gender || "نمایش داده نمی‌شود")}\`
  : "هنوز پروفایلت کامل نیست.";

async function start(env, chatId, from, arg) {
  const u = await ensure(env,from.id);
  if (arg) {
    const owner = await env.DB.prepare("SELECT tg_id FROM users WHERE link_token=? AND hidden=0").bind(arg).first();
    if (owner && owner.tg_id !== from.id) {
      const blocked = await env.DB.prepare("SELECT 1 FROM blocks WHERE (blocker=? AND blocked=?) OR (blocker=? AND blocked=?)")
        .bind(from.id,owner.tg_id,owner.tg_id,from.id).first();
      if (blocked) return send(env,chatId,"امکان ارسال پیام به این کاربر وجود نداره.");
      await setState(env,from.id,"anon_message",String(owner.tg_id));
      return send(env,chatId,"پیامت رو بنویس؛ هویت تلگرامی تو برای صاحب لینک نمایش داده نمی‌شه.");
    }
  }
  if (!u.alias) {
    await setState(env,from.id,"set_alias");
    return send(env,chatId,"به همراز خوش اومدی 🌙\\nبرای شروع، یه اسم مستعار انتخاب کن. نام واقعی یا آیدی تلگرامت نمایش داده نمی‌شه.");
  }
  return send(env,chatId,"به همراز خوش برگشتی 🌙", {reply_markup:HOME});
}

async function discover(env,chatId,fromId) {
  const rows = await env.DB.prepare(\`SELECT u.* FROM users u WHERE u.tg_id<>? AND u.alias IS NOT NULL AND u.hidden=0
    AND NOT EXISTS(SELECT 1 FROM blocks b WHERE (b.blocker=? AND b.blocked=u.tg_id) OR (b.blocker=u.tg_id AND b.blocked=?))
    AND NOT EXISTS(SELECT 1 FROM chats c WHERE c.active=1 AND ((c.user1=? AND c.user2=u.tg_id) OR (c.user2=? AND c.user1=u.tg_id)))
    ORDER BY u.online_at DESC LIMIT 10\`).bind(fromId,fromId,fromId,fromId,fromId).all();
  if (!rows.results.length) return send(env,chatId,"فعلاً کسی برای آشنایی پیدا نشد. بعداً دوباره سر بزن.",{reply_markup:HOME});
  for (const u of rows.results) {
    const caption = \`👤 <b>\${esc(u.alias)}</b>\\nسن: \${u.age || "—"} | شهر: \${esc(u.city || "—")}\\n\${esc(u.bio || "")}\\n✨ \${esc(u.interests || "")}\`;
    const markup = kb([[["💬 درخواست چت",\`request:\${u.tg_id}\`],["🚩 گزارش",\`report:\${u.tg_id}\`]]]);
    if (u.photo_id) await tg(env,"sendPhoto",{chat_id:chatId,photo:u.photo_id,caption,parse_mode:"HTML",reply_markup:markup});
    else await send(env,chatId,caption,{parse_mode:"HTML",reply_markup:markup});
  }
}

async function showRequests(env,chatId,id) {
  const rows = await env.DB.prepare("SELECT r.id,u.alias,u.age,u.city FROM requests r JOIN users u ON u.tg_id=r.sender WHERE r.receiver=? AND r.status='pending' ORDER BY r.created_at DESC LIMIT 20").bind(id).all();
  if (!rows.results.length) return send(env,chatId,"درخواست چت جدیدی نداری.",{reply_markup:HOME});
  for (const r of rows.results) await send(env,chatId,\`💬 درخواست از \${esc(r.alias)} | \${r.age || "—"} | \${esc(r.city || "—")}\`,{parse_mode:"HTML",reply_markup:kb([[["قبول",\`accept:\${r.id}\`],["رد",\`decline:\${r.id}\`]]])});
}

async function showInbox(env,chatId,id) {
  const rows = await env.DB.prepare("SELECT id,body,status FROM inbox WHERE owner=? ORDER BY id DESC LIMIT 15").bind(id).all();
  if (!rows.results.length) return send(env,chatId,"صندوقت خالیه.",{reply_markup:HOME});
  for (const r of rows.results) await send(env,chatId,\`💌 \${esc((r.body||"").slice(0,700))}\\nوضعیت: \${r.status}\`,{parse_mode:"HTML",reply_markup:kb([[["پاسخ",\`replyin:\${r.id}\`],["بلاک فرستنده",\`blockin:\${r.id}\`]]])});
}

async function sendAnon(env,owner,sender,body) {
  const r = await env.DB.prepare("INSERT INTO inbox(owner,sender,body,status,created_at) VALUES(?,?,?,'new',?)").bind(owner,sender,body,Date.now()).run();
  await send(env,owner,\`💌 پیام ناشناس جدید برای تو:\\n\\n\${esc(body.slice(0,3000))}\`,{parse_mode:"HTML",reply_markup:kb([[["↩️ پاسخ دادن",\`replyin:\${r.meta.last_row_id}\`],["🚫 بلاک فرستنده",\`blockin:\${r.meta.last_row_id}\`]]])});
}

async function onMessage(env,m) {
  const id=m.from.id, chatId=m.chat.id, u=await ensure(env,id);
  const text=m.text || "";
  if (text.startsWith("/start")) return start(env,chatId,m.from,text.split(/\s+/)[1]);
  if (text==="/help") return send(env,chatId,"برای آشنایی «پیدا کردن آدم‌ها» رو بزن. برای پایان چت /end و برای دیدن پروفایل /profile.",{reply_markup:HOME});
  if (text==="/profile") return send(env,chatId,profileText(u),{parse_mode:"HTML",reply_markup:kb([[["✏️ ویرایش پروفایل","editprofile"]]])});
  if (text==="/end") return endChat(env,chatId,id);
  if (m.photo && u.state==="edit_photo") {
    await env.DB.prepare("UPDATE users SET photo_id=?,state='',state_data='' WHERE tg_id=?").bind(m.photo[m.photo.length-1].file_id,id).run();
    return send(env,chatId,"عکس پروفایلت ذخیره شد.",{reply_markup:HOME});
  }
  if (!text) {
    if (u.state==="anon_message" || u.state.startsWith("reply_inbox:")) return send(env,chatId,"فعلاً این مرحله پیام متنی می‌پذیره.");
    return relay(env,m,u);
  }
  const state=u.state || "";
  if (state==="set_alias" || state==="edit_alias") {
    if (text.length>30) return send(env,chatId,"اسم مستعار حداکثر ۳۰ کاراکتر باشه.");
    await env.DB.prepare("UPDATE users SET alias=?,state=?,state_data='' WHERE tg_id=?").bind(text,state==="set_alias"?"set_age":"",id).run();
    return send(env,chatId,state==="set_alias"?"چند سالته؟ فقط عدد بین ۰ تا ۹۹ بفرست؛ ۰ یعنی نمایش داده نشه.":"اسم مستعارت تغییر کرد.",{reply_markup:state==="edit_alias"?HOME:undefined});
  }
  if (state==="set_age") {
    if (!/^\d{1,2}$/.test(text) || Number(text)>99) return send(env,chatId,"سن رو به‌صورت عدد بین ۰ تا ۹۹ بفرست.");
    await env.DB.prepare("UPDATE users SET age=?,state='set_city' WHERE tg_id=?").bind(Number(text)||null,id).run();
    return send(env,chatId,"اسم شهر یا «رد» رو بفرست.");
  }
  if (state==="set_city" || state==="edit_city") {
    await env.DB.prepare("UPDATE users SET city=?,state=?,state_data='' WHERE tg_id=?").bind(text==="رد"?"":text.slice(0,60),state==="set_city"?"set_bio":"",id).run();
    return send(env,chatId,state==="set_city"?"یه بیوی کوتاه بنویس یا «رد» بفرست.":"شهرت به‌روزرسانی شد.",{reply_markup:state==="edit_city"?HOME:undefined});
  }
  if (state==="set_bio" || state==="edit_bio") {
    await env.DB.prepare("UPDATE users SET bio=?,state=?,state_data='' WHERE tg_id=?").bind(text==="رد"?"":text.slice(0,250),state==="set_bio"?"set_interests":"",id).run();
    return send(env,chatId,state==="set_bio"?"علایقت رو با کاما جدا کن یا «رد» بفرست.":"بیوت به‌روزرسانی شد.",{reply_markup:state==="edit_bio"?HOME:undefined});
  }
  if (state==="set_interests" || state==="edit_interests") {
    await env.DB.prepare("UPDATE users SET interests=?,state='',state_data='' WHERE tg_id=?").bind(text==="رد"?"":text.slice(0,200),id).run();
    return send(env,chatId,state==="set_interests"?"پروفایلت ساخته شد 🌙":"علایقت به‌روزرسانی شد.",{reply_markup:HOME});
  }
  if (state==="anon_message") {
    const owner=Number(u.state_data);
    const blocked=await env.DB.prepare("SELECT 1 FROM blocks WHERE (blocker=? AND blocked=?) OR (blocker=? AND blocked=?)").bind(id,owner,owner,id).first();
    await env.DB.prepare("UPDATE users SET state='',state_data='' WHERE tg_id=?").bind(id).run();
    if (blocked) return send(env,chatId,"امکان ارسال پیام وجود نداره.",{reply_markup:HOME});
    await sendAnon(env,owner,id,text.slice(0,3000));
    return send(env,chatId,"پیامت ناشناس فرستاده شد 🌙",{reply_markup:HOME});
  }
  if (state.startsWith("reply_inbox:")) {
    const inboxId=Number(state.split(":")[1]);
    const item=await env.DB.prepare("SELECT * FROM inbox WHERE id=? AND owner=?").bind(inboxId,id).first();
    await env.DB.prepare("UPDATE users SET state='',state_data='' WHERE tg_id=?").bind(id).run();
    if (!item) return send(env,chatId,"این پیام دیگه در دسترس نیست.",{reply_markup:HOME});
    await env.DB.prepare("UPDATE inbox SET status='replied' WHERE id=?").bind(inboxId).run();
    await send(env,item.sender,\`✉️ پاسخ ناشناس:\\n\\n\${esc(text.slice(0,3000))}\`,{parse_mode:"HTML"});
    return send(env,chatId,"پاسخت به‌صورت ناشناس فرستاده شد.",{reply_markup:HOME});
  }
  if (state.startsWith("report:")) {
    await env.DB.prepare("INSERT INTO reports(reporter,reported,reason,created_at) VALUES(?,?,?,?)").bind(id,Number(state.split(":")[1]),text.slice(0,500),Date.now()).run();
    await env.DB.prepare("UPDATE users SET state='' WHERE tg_id=?").bind(id).run();
    return send(env,chatId,"گزارشت ثبت شد. ممنون که کمک می‌کنی همراز امن بمونه.",{reply_markup:HOME});
  }
  return relay(env,m,u);
}

async function relay(env,m,u) {
  const chat=await env.DB.prepare("SELECT * FROM chats WHERE active=1 AND (user1=? OR user2=?) ORDER BY id DESC LIMIT 1").bind(m.from.id,m.from.id).first();
  if (!chat) return send(env,m.chat.id,"هنوز وارد چتی نشدی. از منوی همراز «پیدا کردن آدم‌ها» رو انتخاب کن.",{reply_markup:HOME});
  const other=chat.user1===m.from.id?chat.user2:chat.user1;
  const blocked=await env.DB.prepare("SELECT 1 FROM blocks WHERE (blocker=? AND blocked=?) OR (blocker=? AND blocked=?)").bind(m.from.id,other,other,m.from.id).first();
  if (blocked) {
    await env.DB.prepare("UPDATE chats SET active=0 WHERE id=?").bind(chat.id).run();
    return send(env,m.chat.id,"این گفتگو در دسترس نیست.");
  }
  if (m.text) return send(env,other,\`💬 <b>\${esc(u.alias)}:</b> \${esc(m.text.slice(0,3000))}\`,{parse_mode:"HTML"});
  if (m.photo) return tg(env,"sendPhoto",{chat_id:other,photo:m.photo[m.photo.length-1].file_id,caption:\`از طرف \${esc(u.alias)}\`});
  if (m.voice) return tg(env,"sendVoice",{chat_id:other,voice:m.voice.file_id});
  if (m.video) return tg(env,"sendVideo",{chat_id:other,video:m.video.file_id});
  return send(env,m.chat.id,"این نوع پیام فعلاً پشتیبانی نمی‌شه.");
}

async function endChat(env,chatId,id) {
  const chat=await env.DB.prepare("SELECT * FROM chats WHERE active=1 AND (user1=? OR user2=?) ORDER BY id DESC LIMIT 1").bind(id,id).first();
  if (!chat) return send(env,chatId,"چت فعالی نداری.",{reply_markup:HOME});
  const other=chat.user1===id?chat.user2:chat.user1;
  await env.DB.prepare("UPDATE chats SET active=0 WHERE id=?").bind(chat.id).run();
  await send(env,chatId,"گفتگو پایان یافت.",{reply_markup:HOME});
  await send(env,other,"گفتگو توسط طرف مقابل پایان یافت.",{reply_markup:HOME});
}

async function onCallback(env,q) {
  const id=q.from.id, chatId=q.message.chat.id, data=q.data;
  await answer(env,q.id);
  const u=await ensure(env,id);
  if (data==="home") return send(env,chatId,"منوی اصلی همراز 🌙",{reply_markup:HOME});
  if (data==="profile") return send(env,chatId,profileText(u),{parse_mode:"HTML",reply_markup:kb([[["✏️ ویرایش","editprofile"]]])});
  if (data==="editprofile") return send(env,chatId,"کدوم بخش رو تغییر بدیم؟",{reply_markup:kb([[["اسم","edit:alias"],["شهر","edit:city"]],[["بیو","edit:bio"],["علایق","edit:interests"]],[["عکس پروفایل","edit:photo"]]])});
  if (data.startsWith("edit:")) {
    const f=data.split(":")[1];
    await setState(env,id,f==="photo"?"edit_photo":"edit_"+f);
    return send(env,chatId,f==="photo"?"عکس جدیدت رو بفرست.":"مقدار جدید رو بفرست.");
  }
  if (data==="discover") return discover(env,chatId,id);
  if (data==="requests") return showRequests(env,chatId,id);
  if (data==="inbox") return showInbox(env,chatId,id);
  if (data==="mylink") return send(env,chatId,\`🔗 لینک ناشناس تو:\\nhttps://t.me/\${env.BOT_USERNAME}?start=\${u.link_token}\\n\\nهرکس بازش کنه می‌تونه بدون نمایش هویتش برات پیام بذاره.\`);
  if (data==="settings") return send(env,chatId,"⚙️ تنظیمات حریم خصوصی",{reply_markup:kb([[["🙈 مخفی/نمایان کردن پروفایل","togglehidden"]],[["🚫 کاربران بلاک‌شده","blocked"],["🗑 حذف حساب","deleteconfirm"]],[["🏠 منو","home"]]])});
  if (data==="togglehidden") {
    await env.DB.prepare("UPDATE users SET hidden=1-hidden WHERE tg_id=?").bind(id).run();
    const fresh=await user(env,id);
    return send(env,chatId,fresh.hidden?"پروفایلت مخفی شد.":"پروفایلت دوباره نمایان شد.",{reply_markup:HOME});
  }
  if (data==="deleteconfirm") return send(env,chatId,"حذف کامل پروفایل، پیام‌ها و ارتباط‌ها برگشت‌پذیر نیست.",{reply_markup:kb([[["بله، حذف کن","deleteyes"],["انصراف","settings"]]])});
  if (data==="deleteyes") {
    await env.DB.prepare("DELETE FROM users WHERE tg_id=?").bind(id).run();
    return send(env,chatId,"حسابت حذف شد. برای شروع دوباره /start رو بزن.");
  }
  if (data==="blocked") {
    const rows=await env.DB.prepare("SELECT u.tg_id,u.alias FROM blocks b JOIN users u ON u.tg_id=b.blocked WHERE b.blocker=?").bind(id).all();
    if (!rows.results.length) return send(env,chatId,"لیست بلاک خالیه.");
    for (const b of rows.results) await send(env,chatId,esc(b.alias||"کاربر"),{parse_mode:"HTML",reply_markup:kb([[["رفع بلاک",\`unblock:\${b.tg_id}\`]]])});
    return;
  }
  if (data.startsWith("unblock:")) {
    await env.DB.prepare("DELETE FROM blocks WHERE blocker=? AND blocked=?").bind(id,Number(data.split(":")[1])).run();
    return send(env,chatId,"رفع بلاک انجام شد.");
  }
  if (data.startsWith("request:")) {
    const other=Number(data.split(":")[1]);
    const blocked=await env.DB.prepare("SELECT 1 FROM blocks WHERE (blocker=? AND blocked=?) OR (blocker=? AND blocked=?)").bind(id,other,other,id).first();
    if (blocked) return send(env,chatId,"امکان ارسال درخواست به این کاربر وجود نداره.");
    const pending=await env.DB.prepare("SELECT id FROM requests WHERE sender=? AND receiver=? AND status='pending'").bind(id,other).first();
    if (pending) return send(env,chatId,"درخواستت قبلاً فرستاده شده.");
    await env.DB.prepare("INSERT INTO requests(sender,receiver,status,created_at) VALUES(?,?,'pending',?) ON CONFLICT(sender,receiver) DO UPDATE SET status='pending',created_at=excluded.created_at").bind(id,other,Date.now()).run();
    await send(env,chatId,"درخواست چت فرستاده شد 🌙");
    return send(env,other,"💬 یک درخواست چت ناشناس داری.",{reply_markup:kb([[["مشاهده درخواست‌ها","requests"]]])});
  }
  if (data.startsWith("accept:")) {
    const rid=Number(data.split(":")[1]);
    const r=await env.DB.prepare("SELECT * FROM requests WHERE id=? AND receiver=? AND status='pending'").bind(rid,id).first();
    if (!r) return send(env,chatId,"درخواست معتبر نیست.");
    const active=await env.DB.prepare("SELECT id FROM chats WHERE active=1 AND (user1=? OR user2=? OR user1=? OR user2=?)").bind(id,id,r.sender,r.sender).first();
    if (active) return send(env,chatId,"یکی از شما در حال حاضر چت فعالی داره. اول اون گفتگو رو تموم کن.");
    await env.DB.prepare("UPDATE requests SET status='accepted' WHERE id=?").bind(rid).run();
    await env.DB.prepare("INSERT INTO chats(user1,user2,active,created_at) VALUES(?,?,1,?)").bind(r.sender,id,Date.now()).run();
    const a=await user(env,r.sender), b=await user(env,id);
    await send(env,chatId,\`چت شروع شد. الان با «\${esc(a.alias)}» در ارتباطی. پیام بفرست؛ برای پایان /end رو بزن.\`,{parse_mode:"HTML"});
    return send(env,r.sender,\`درخواست پذیرفته شد. الان با «\${esc(b.alias)}» در ارتباطی. پیام بفرست؛ برای پایان /end رو بزن.\`,{parse_mode:"HTML"});
  }
  if (data.startsWith("decline:")) {
    await env.DB.prepare("UPDATE requests SET status='declined' WHERE id=? AND receiver=?").bind(Number(data.split(":")[1]),id).run();
    return send(env,chatId,"درخواست رد شد.");
  }
  if (data.startsWith("replyin:")) {
    const iid=Number(data.split(":")[1]);
    const item=await env.DB.prepare("SELECT id FROM inbox WHERE id=? AND owner=?").bind(iid,id).first();
    if (item) { await setState(env,id,"reply_inbox:"+iid); return send(env,chatId,"پاسخت رو بنویس؛ برای فرستنده ناشناس می‌مونی."); }
    return send(env,chatId,"این پیام در دسترس نیست.");
  }
  if (data.startsWith("blockin:")) {
    const item=await env.DB.prepare("SELECT sender FROM inbox WHERE id=? AND owner=?").bind(Number(data.split(":")[1]),id).first();
    if (item) {
      await env.DB.prepare("INSERT OR IGNORE INTO blocks(blocker,blocked) VALUES(?,?)").bind(id,item.sender).run();
      return send(env,chatId,"فرستنده بلاک شد.");
    }
  }
  if (data.startsWith("report:")) {
    await setState(env,id,"report:"+data.split(":")[1]);
    return send(env,chatId,"دلیل گزارش رو کوتاه بنویس.");
  }
}

export default {
  async fetch(request,env) {
    const url=new URL(request.url);
    if (url.pathname==="/health") return new Response("Hamraz is alive");
    if (url.pathname!=="/telegram" || request.method!=="POST") return new Response("Not found",{status:404});
    if (request.headers.get("X-Telegram-Bot-Api-Secret-Token")!==env.WEBHOOK_SECRET) return new Response("Unauthorized",{status:401});
    let update;
    try { update=await request.json(); } catch { return new Response("Bad JSON",{status:400}); }
    try {
      if (update.message) await onMessage(env,update.message);
      if (update.callback_query) await onCallback(env,update.callback_query);
    } catch (e) {
      console.error("Update failed",e?.stack||String(e));
    }
    return new Response("ok");
  }
};
