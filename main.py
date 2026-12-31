import os
import re
import asyncio
import secrets
import logging
from datetime import datetime, timezone

import re
import asyncmy
from asyncmy.cursors import DictCursor
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove, LabeledPrice
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, PreCheckoutQueryHandler, MessageHandler, ContextTypes, filters

BOT_TOKEN = os.environ["BOT_TOKEN"]
MYSQL_HOST = os.getenv("MYSQL_HOST", "localhost")
MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3306"))
MYSQL_USER = os.environ["MYSQL_USER"]
MYSQL_PASSWORD = os.environ["MYSQL_PASSWORD"]
MYSQL_DATABASE = os.environ["MYSQL_DATABASE"]
ADMIN_ID_LIST = [int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()]
ADMIN_IDS = set(ADMIN_ID_LIST)
OWNER_ID = int(os.getenv("OWNER_ID", "").strip() or (ADMIN_ID_LIST[0] if ADMIN_ID_LIST else 0))
BOT_USERNAME = os.getenv("BOT_USERNAME", "RAMUREBOT")
TON_WALLET_ADDRESS = os.getenv("TON_WALLET_ADDRESS", "").strip()
RIAL_CARD_NUMBER = os.getenv("RIAL_CARD_NUMBER", "").strip()
RIAL_CARD_HOLDER = os.getenv("RIAL_CARD_HOLDER", "").strip()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("RAMURE")
pool = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
 tg_id BIGINT PRIMARY KEY, alias VARCHAR(120), public_id VARCHAR(16) UNIQUE, age INT, city VARCHAR(255), latitude DOUBLE NULL, longitude DOUBLE NULL,
 bio TEXT DEFAULT '', interests TEXT DEFAULT '', gender VARCHAR(40) DEFAULT '', photo_id TEXT,
 state VARCHAR(80) DEFAULT '', state_data TEXT DEFAULT '', link_token VARCHAR(80) UNIQUE,
 online_at DATETIME DEFAULT CURRENT_TIMESTAMP, hidden TINYINT(1) DEFAULT 0, profile_scope VARCHAR(16) DEFAULT 'public', verified TINYINT(1) DEFAULT 0, status_text VARCHAR(120) DEFAULT '', diamonds BIGINT NOT NULL DEFAULT 0,
 referral_token VARCHAR(32) NULL UNIQUE,
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS requests (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, sender BIGINT NOT NULL, receiver BIGINT NOT NULL,
 status VARCHAR(30) DEFAULT 'pending', created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 UNIQUE KEY requests_sender_receiver (sender, receiver),
 FOREIGN KEY (sender) REFERENCES users(tg_id) ON DELETE CASCADE,
 FOREIGN KEY (receiver) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS chats (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, user1 BIGINT NOT NULL, user2 BIGINT NOT NULL,
 active TINYINT(1) DEFAULT 1, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 INDEX chats_users_idx (user1, user2, active),
 FOREIGN KEY (user1) REFERENCES users(tg_id) ON DELETE CASCADE,
 FOREIGN KEY (user2) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS blocks (
 blocker BIGINT NOT NULL, blocked BIGINT NOT NULL, PRIMARY KEY(blocker, blocked),
 FOREIGN KEY (blocker) REFERENCES users(tg_id) ON DELETE CASCADE,
 FOREIGN KEY (blocked) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS likes (
 liker BIGINT NOT NULL, liked BIGINT NOT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(liker, liked),
 FOREIGN KEY (liker) REFERENCES users(tg_id) ON DELETE CASCADE,
 FOREIGN KEY (liked) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS reports (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, reporter BIGINT, reported BIGINT, reason TEXT,
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS inbox (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, owner BIGINT NOT NULL, sender BIGINT NOT NULL,
 body TEXT, kind VARCHAR(20) DEFAULT 'anonymous', status VARCHAR(30) DEFAULT 'new', created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 INDEX inbox_owner_idx (owner, status),
 FOREIGN KEY (owner) REFERENCES users(tg_id) ON DELETE CASCADE,
 FOREIGN KEY (sender) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS chat_messages (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, chat_id BIGINT NOT NULL, sender BIGINT NOT NULL,
 content_type VARCHAR(30) NOT NULL, body TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 INDEX chat_history_idx (chat_id,id)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS friends (
 user1 BIGINT NOT NULL, user2 BIGINT NOT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(user1,user2)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS friend_requests (
 sender BIGINT NOT NULL, receiver BIGINT NOT NULL, status VARCHAR(20) DEFAULT 'pending',
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(sender,receiver),
 FOREIGN KEY(sender) REFERENCES users(tg_id) ON DELETE CASCADE,
 FOREIGN KEY(receiver) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS random_queue (
 tg_id BIGINT PRIMARY KEY, created_at DATETIME DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS daily_answers (
 user_id BIGINT NOT NULL, question_day DATE NOT NULL, answer TEXT,
 PRIMARY KEY(user_id,question_day)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS verification_requests (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, user_id BIGINT NOT NULL, status VARCHAR(20) DEFAULT 'pending',
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP, UNIQUE KEY verify_user_once (user_id,status)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS social_posts (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, author BIGINT NOT NULL, category VARCHAR(40) NOT NULL, body TEXT NOT NULL,
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP, INDEX social_category_idx(category,created_at),
 FOREIGN KEY (author) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS social_post_likes (
 post_id BIGINT NOT NULL, user_id BIGINT NOT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(post_id,user_id), FOREIGN KEY(post_id) REFERENCES social_posts(id) ON DELETE CASCADE,
 FOREIGN KEY(user_id) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS social_post_reports (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, post_id BIGINT NOT NULL, reporter BIGINT NOT NULL, reason TEXT,
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS profile_views (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, viewer BIGINT NOT NULL, viewed BIGINT NOT NULL,
 viewed_at DATETIME DEFAULT CURRENT_TIMESTAMP, INDEX profile_views_owner(viewed,viewed_at)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS time_capsules (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, user_id BIGINT NOT NULL, body TEXT NOT NULL, deliver_at DATETIME NOT NULL,
 delivered TINYINT(1) DEFAULT 0, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 INDEX capsule_due(user_id,delivered,deliver_at), FOREIGN KEY(user_id) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS daily_missions (
 user_id BIGINT NOT NULL, mission_day DATE NOT NULL, mission_key VARCHAR(40) NOT NULL,
 reward INT NOT NULL DEFAULT 0, claimed TINYINT(1) DEFAULT 0, PRIMARY KEY(user_id,mission_day,mission_key),
 FOREIGN KEY(user_id) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS pending_diamond_actions (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, action_type VARCHAR(16) NOT NULL, sender BIGINT NOT NULL,
 receiver BIGINT NOT NULL, body TEXT NULL, status VARCHAR(16) NOT NULL DEFAULT 'pending',
 reference_key VARCHAR(120) NOT NULL UNIQUE, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 INDEX pending_diamond_sender_idx(sender,status),
 FOREIGN KEY(sender) REFERENCES users(tg_id) ON DELETE CASCADE,
 FOREIGN KEY(receiver) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS diamond_transactions (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, user_id BIGINT NOT NULL, amount BIGINT NOT NULL,
 kind VARCHAR(40) NOT NULL, reference_key VARCHAR(120) NOT NULL UNIQUE, note VARCHAR(500) DEFAULT '',
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP, INDEX diamond_tx_user_idx(user_id,created_at),
 FOREIGN KEY(user_id) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS diamond_referrals (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, referrer_id BIGINT NOT NULL, referred_id BIGINT NOT NULL UNIQUE,
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(referrer_id) REFERENCES users(tg_id) ON DELETE CASCADE,
 FOREIGN KEY(referred_id) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS support_tickets (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, user_id BIGINT NOT NULL, status VARCHAR(20) NOT NULL DEFAULT 'open',
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 INDEX support_user_idx(user_id,updated_at), FOREIGN KEY(user_id) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS support_ticket_messages (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, ticket_id BIGINT NOT NULL, sender_id BIGINT NOT NULL,
 sender_role VARCHAR(12) NOT NULL, body TEXT NOT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 INDEX support_messages_idx(ticket_id,id), FOREIGN KEY(ticket_id) REFERENCES support_tickets(id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS telegram_star_topups (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, user_id BIGINT NOT NULL, payload VARCHAR(128) NOT NULL UNIQUE,
 amount_diamonds BIGINT NOT NULL, amount_stars BIGINT NOT NULL, status VARCHAR(16) NOT NULL DEFAULT 'pending',
 telegram_charge_id VARCHAR(255) NULL UNIQUE, created_at DATETIME DEFAULT CURRENT_TIMESTAMP, paid_at DATETIME NULL,
 INDEX star_topups_user_idx(user_id,created_at),
 FOREIGN KEY(user_id) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS diamond_topups (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, user_id BIGINT NOT NULL, public_id VARCHAR(16), method VARCHAR(10) NOT NULL,
 amount_diamonds BIGINT NOT NULL, amount_ton DECIMAL(20,8) NULL, amount_rial BIGINT NULL,
 receipt_file_id TEXT NOT NULL, receipt_type VARCHAR(12) NOT NULL, status VARCHAR(16) NOT NULL DEFAULT 'pending',
 admin_id BIGINT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP, reviewed_at DATETIME NULL,
 INDEX diamond_topups_status_idx(status,created_at), FOREIGN KEY(user_id) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
"""


def kb(rows):
    return InlineKeyboardMarkup([[InlineKeyboardButton(t, callback_data=d) for t,d in row] for row in rows])

HOME = ReplyKeyboardMarkup([
    [KeyboardButton("💎 موجودی"), KeyboardButton("💌 پیام ناشناس")],
    [KeyboardButton("🌐 RAMUREgram"), KeyboardButton("👤 پروفایل من")],
    [KeyboardButton("⚙️ تنظیمات"), KeyboardButton("🎫 پشتیبانی")]
], resize_keyboard=True, is_persistent=True)
ACTIVE_HOME = ReplyKeyboardMarkup([
    [KeyboardButton("💎 موجودی"), KeyboardButton("💌 پیام ناشناس")],
    [KeyboardButton("🌐 RAMUREgram"), KeyboardButton("👤 پروفایل من")],
    [KeyboardButton("⚙️ تنظیمات"), KeyboardButton("🎫 پشتیبانی")],
    [KeyboardButton("🛑 قطع مکالمه")]
], resize_keyboard=True, is_persistent=True)

SECTION_HOME = ReplyKeyboardMarkup([
    [KeyboardButton("ℹ️ توضیحات"), KeyboardButton("🏠 منوی اصلی")]
], resize_keyboard=True, is_persistent=True)
RAMUREGRAM_MENU = kb([
    [("🔎 پیدا کردن آدم‌ها","discover")],
    [("💬 دایرکت","directinbox"),("💌 درخواست‌های چت","requests")],
    [("📜 تاریخچه چت","history"),("👥 دوستان","friends")],
    [("❓ سؤال روز","daily"),("🎲 چت تصادفی","random")],
    [("💡 شروع مکالمه","starter"),("📝 دیوار اجتماعی","socialhub")],
    [("🖤 رازخانه","confession"),("🏆 امتیازها","leaderboard")],
    [("🎭 بازی‌ها","gameshub"),("💞 سازگاری","compat")],
    [("🕵️ ردپا","footprint"),("⏳ پیام محوشونده","disappear")],
    [("🕰 نامه آینده","capsule")], [("🏠 منوی اصلی","home")]
])
AGE_KB = ReplyKeyboardMarkup([[str(n) for n in range(i, min(i+5, 100))] for i in range(1, 100, 5)], resize_keyboard=True, is_persistent=True)
GENDER_KB = ReplyKeyboardMarkup([[KeyboardButton("👩"), KeyboardButton("👨")]], resize_keyboard=True, one_time_keyboard=True)
LOC_KB = ReplyKeyboardMarkup([[KeyboardButton("📍 ارسال موقعیت", request_location=True)], [KeyboardButton("رد")]], resize_keyboard=True, one_time_keyboard=True)

class MariaPool:
    def __init__(self, raw):
        self.raw = raw

    def acquire(self):
        return self.raw.acquire()

    async def _query(self, query, args, kind):
        returning = bool(re.search(r"\s+RETURNING\s+id\s*$", query, re.I))
        query = re.sub(r"\s+RETURNING\s+id\s*$", "", query, flags=re.I)
        query = re.sub(
            r"ON CONFLICT\s*\(sender\s*,\s*receiver\)\s*DO UPDATE SET status='pending',\s*created_at=now\(\)",
            "ON DUPLICATE KEY UPDATE status='pending', created_at=CURRENT_TIMESTAMP",
            query, flags=re.I
        )
        query = re.sub(
            r"ON CONFLICT\s*\(tg_id\)\s*DO NOTHING",
            "ON DUPLICATE KEY UPDATE tg_id=tg_id",
            query, flags=re.I
        )
        query = re.sub(
            r"ON CONFLICT\s+DO NOTHING",
            "ON DUPLICATE KEY UPDATE blocker=blocker",
            query, flags=re.I
        )
        ordered = []
        def replace_param(match):
            index = int(match.group(1)) - 1
            if index < 0 or index >= len(args):
                raise ValueError("SQL parameter index out of range")
            ordered.append(args[index])
            return "%s"
        query = re.sub(r"\$(\d+)", replace_param, query)
        async with self.raw.acquire() as conn:
            async with conn.cursor(DictCursor) as cur:
                await cur.execute(query, tuple(ordered))
                if returning:
                    return {"id": cur.lastrowid}
                if kind == "one":
                    return await cur.fetchone()
                if kind == "all":
                    return await cur.fetchall()
                if kind == "value":
                    row = await cur.fetchone()
                    return next(iter(row.values())) if row else None
                return cur.rowcount

    async def fetchrow(self, query, *args):
        return await self._query(query, args, "one")

    async def fetch(self, query, *args):
        return await self._query(query, args, "all")

    async def fetchval(self, query, *args):
        return await self._query(query, args, "value")

    async def execute(self, query, *args):
        return await self._query(query, args, "exec")


async def charge_one_diamond(user_id, reference_key, note):
    p = await db()
    async with p.acquire() as conn:
        await conn.begin()
        try:
            async with conn.cursor(DictCursor) as cur:
                await cur.execute("SELECT diamonds FROM users WHERE tg_id=%s FOR UPDATE", (user_id,))
                user = await cur.fetchone()
                if not user or int(user["diamonds"] or 0) < 1:
                    await conn.rollback()
                    return False, False
                await cur.execute("SELECT id FROM diamond_transactions WHERE reference_key=%s FOR UPDATE", (reference_key,))
                if await cur.fetchone():
                    await conn.commit()
                    return True, True
                await cur.execute("UPDATE users SET diamonds=diamonds-1 WHERE tg_id=%s AND diamonds>=1", (user_id,))
                if cur.rowcount != 1:
                    await conn.rollback()
                    return False, False
                await cur.execute("INSERT INTO diamond_transactions(user_id,amount,kind,reference_key,note) VALUES(%s,-1,'ramuregram',%s,%s)", (user_id, reference_key, note))
            await conn.commit()
            return True, False
        except Exception:
            await conn.rollback()
            raise


async def create_diamond_action(action_type, sender, receiver, body=""):
    p = await db()
    ref = secrets.token_urlsafe(18)
    row = await p.fetchrow("INSERT INTO pending_diamond_actions(action_type,sender,receiver,body,reference_key) VALUES($1,$2,$3,$4,$5) RETURNING id", action_type, sender, receiver, body, ref)
    return row["id"]


async def deliver_paid_action(context, action):
    p = await db()
    sender = await get_user(action["sender"])
    if action["action_type"] == "dm":
        item = await p.fetchrow("INSERT INTO inbox(owner,sender,body,kind) VALUES($1,$2,$3,'direct') RETURNING id", action["receiver"], action["sender"], action["body"] or "")
        await context.bot.send_message(action["receiver"], f"✉️ دایرکت جدید از @{esc(sender['public_id'])}:\n\n{esc(action['body'] or '')}", parse_mode=ParseMode.HTML, reply_markup=kb([[("↩️ پاسخ", "replyin:"+str(item["id"]))]]))
        await context.bot.send_message(action["sender"], "پیامت با موفقیت ارسال شد؛ یک الماس مصرف شد.", reply_markup=HOME)
    else:
        ref = "request:" + secrets.token_urlsafe(18)
        charged, _ = await charge_one_diamond(other, ref, "هزینه دریافت درخواست چت در RAMUREgram")
        if charged:
            await deliver_paid_action(context, {"action_type":"request","sender":tg,"receiver":other,"body":""})
        else:
            aid = await create_diamond_action("request", tg, other, "")
            await q.message.reply_text("این کاربر الماس کافی نداره. برای فرستادن درخواست چت می‌تونی ۱ الماس از موجودی خودت پرداخت کنی.", reply_markup=kb([[("💎 پرداخت ۱ الماس و ارسال","diamondpay:"+str(aid)),("لغو","diamondcancel:"+str(aid))]]))
    elif data.startswith("diamondpay:"):
        try:
            aid = int(data.split(":",1)[1])
        except ValueError:
            await q.answer("درخواست نامعتبره.", show_alert=True); return
        async with p.acquire() as conn:
            await conn.begin()
            try:
                async with conn.cursor(DictCursor) as cur:
                    await cur.execute("SELECT * FROM pending_diamond_actions WHERE id=%s AND sender=%s AND status='pending' FOR UPDATE", (aid,tg))
                    action = await cur.fetchone()
                    if not action:
                        await conn.rollback()
                        await q.answer("این درخواست منقضی یا قبلاً پردازش شده.", show_alert=True); return
                    await cur.execute("SELECT diamonds FROM users WHERE tg_id=%s FOR UPDATE", (tg,))
                    payer = await cur.fetchone()
                    if not payer or int(payer["diamonds"] or 0) < 1:
                        await conn.rollback()
                        await q.answer("موجودی الماس کافی نیست.", show_alert=True); return
                    await cur.execute("UPDATE users SET diamonds=diamonds-1 WHERE tg_id=%s AND diamonds>=1", (tg,))
                    if cur.rowcount != 1:
                        await conn.rollback()
                        await q.answer("موجودی الماس کافی نیست.", show_alert=True); return
                    await cur.execute("INSERT INTO diamond_transactions(user_id,amount,kind,reference_key,note) VALUES(%s,-1,'ramuregram',%s,%s)", (tg, action["reference_key"], "پرداخت فرستنده برای "+("دایرکت" if action["action_type"]=="dm" else "درخواست چت")))
                    await cur.execute("UPDATE pending_diamond_actions SET status='paid' WHERE id=%s AND status='pending'", (aid,))
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
        await q.answer("یک الماس پرداخت شد.")
        await q.edit_message_text("پرداخت انجام شد؛ در حال ارسال...")
        try:
            await deliver_paid_action(context, action)
        except Exception:
            log.exception("Paid RAMUREgram action delivery failed: %s", aid)
            await context.bot.send_message(tg, "پرداخت ثبت شد، اما ارسال با خطا روبه‌رو شد. لطفاً با پشتیبانی تماس بگیر.")
    elif data.startswith("diamondcancel:"):
        try:
            aid = int(data.split(":",1)[1])
        except ValueError:
            await q.answer("درخواست نامعتبره.", show_alert=True); return
        changed = await p.execute("UPDATE pending_diamond_actions SET status='cancelled' WHERE id=$1 AND sender=$2 AND status='pending'", aid, tg)
        if changed:
            await q.answer("لغو شد.")
            await q.edit_message_text("ارسال لغو شد؛ الماسی کسر نشد.")
        else:
            await q.answer("این درخواست قبلاً پردازش شده.", show_alert=True)
    elif data.startswith("accept:"):
        try:
            rid=int(data.split(":")[1])
        except (ValueError, IndexError):
            await q.message.reply_text("این درخواست معتبر نیست."); return
        sender_id=None
        r=None
        async with p.acquire() as conn:
            await conn.begin()
            try:
                async with conn.cursor(DictCursor) as cur:
                    await cur.execute("SELECT * FROM requests WHERE id=%s AND receiver=%s AND status='pending' FOR UPDATE", (rid,tg))
                    r=await cur.fetchone()
                    if r:
                        await cur.execute("SELECT EXISTS(SELECT 1 FROM chats WHERE active=1 AND ((user1=%s AND user2=%s) OR (user1=%s AND user2=%s))) AS v", (tg,r["sender"],r["sender"],tg))
                        active=bool((await cur.fetchone())["v"])
                        await cur.execute("SELECT EXISTS(SELECT 1 FROM blocks WHERE (blocker=%s AND blocked=%s) OR (blocker=%s AND blocked=%s)) AS v", (tg,r["sender"],r["sender"],tg))
                        blocked=bool((await cur.fetchone())["v"])
                        if active or blocked:
                            await cur.execute("UPDATE requests SET status='declined' WHERE id=%s", (rid,))
                            r=None
                        else:
                            await cur.execute("UPDATE requests SET status='accepted' WHERE id=%s", (rid,))
                            await cur.execute("INSERT INTO chats(user1,user2) VALUES(%s,%s)", (r["sender"],tg))
                            sender_id=r["sender"]
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
        if not r:
            await q.message.reply_text("درخواست معتبر نیست یا یکی از شما در چت دیگری است."); return
        a=await get_user(sender_id); b=await get_user(tg)
        await q.message.reply_text("چت ناشناس شروع شد. پیام‌هات از طریق RAMURE ردوبدل می‌شن.")
        for uid in (tg, sender_id):
            try:
                await context.bot.send_message(uid,"🌙 درخواست پذیرفته شد. الان به‌صورت ناشناس متصل شدی. پیام بفرست؛ برای پایان از دکمه «🛑 قطع گفتگو» استفاده کن.",reply_markup=HOME)
            except Exception:
                log.warning("Could not notify chat participant %s", uid)
    elif data.startswith("decline:"):
        rid=int(data.split(":")[1]); await p.execute("UPDATE requests SET status='declined' WHERE id=$1 AND receiver=$2",rid,tg)
        await q.message.reply_text("درخواست رد شد.")
    elif data.startswith("replyin:"):
        iid=int(data.split(":")[1]); item=await p.fetchrow("SELECT * FROM inbox WHERE id=$1 AND owner=$2",iid,tg)
        if item: await set_state(tg,"reply_inbox:"+str(iid)); await q.message.reply_text("پاسخت رو بنویس؛ برای فرستنده ناشناس می‌مونی.")
    elif data.startswith("blockin:"):
        iid=int(data.split(":")[1]); item=await p.fetchrow("SELECT * FROM inbox WHERE id=$1 AND owner=$2",iid,tg)
        if item:
            await p.execute("INSERT INTO blocks(blocker,blocked) VALUES($1,$2) ON CONFLICT DO NOTHING",tg,item["sender"])
            await q.message.reply_text("فرستنده بلاک شد.")
    elif data.startswith("report:"):
        person = await resolve_user_ref(data.split(":",1)[1])
        if not person or person["tg_id"] == tg:
            await q.message.reply_text("پروفایل برای گزارش پیدا نشد.")
        else:
            await set_state(tg, "report:" + str(person["tg_id"]))
            await q.message.reply_text("دلیل گزارش رو کوتاه بنویس.")
    elif data.startswith("block:"):
        person = await resolve_user_ref(data.split(":",1)[1])
        other = person["tg_id"] if person else 0
        if not other or other == tg:
            await q.message.reply_text("این آیدی معتبر نیست.")
        else:
            await p.execute("INSERT INTO blocks(blocker,blocked) VALUES($1,$2) ON CONFLICT DO NOTHING",tg,other)
            await q.message.reply_text("کاربر بلاک شد.")
    elif data == "socialhub": await social_hub(update,context)
    elif data == "gameshub": await games_hub(update,context)
    elif data == "leaderboard": await leaderboard(update,context)
    elif data == "footprint": await footprint(update,context)
    elif data == "compat": await compatibility_start(update,context)
    elif data == "capsule": await capsule_start(update,context)
    elif data == "disappear": await disappearing_menu(update,context)
    elif data == "missions": await missions_menu(update,context)
    elif data.startswith("postnew:"):
        category=data.split(":",1)[1]
        await set_state(tg,"social_"+category)
        labels={"confession":"اعتراف ناشناس","quote":"جمله یا نقل‌قول","music":"نام آهنگ و خواننده","room:film":"بحث فیلم و سریال","room:music":"بحث موسیقی","room:psychology":"بحث روان‌شناسی","room:free":"بحث آزاد"}
        await q.message.reply_text(f"{labels.get(category,'متن')} رو بنویس؛ حداکثر ۱۰۰۰ کاراکتر.",reply_markup=ReplyKeyboardRemove())
    elif data.startswith("board:"):
        await social_board(update,context,data.split(":",1)[1])
    elif data.startswith("postlike:"):
        pid=int(data.split(":")[1])
        exists=await p.fetchval("SELECT EXISTS(SELECT 1 FROM social_post_likes WHERE post_id=$1 AND user_id=$2)",pid,tg)
        if exists:
            await p.execute("DELETE FROM social_post_likes WHERE post_id=$1 AND user_id=$2",pid,tg)
            await q.answer("پسند برداشته شد.")
        else:
            await p.execute("INSERT INTO social_post_likes(post_id,user_id) VALUES($1,$2) ON DUPLICATE KEY UPDATE user_id=user_id",pid,tg)
            await q.answer("پسند ثبت شد ❤️")
    elif data.startswith("postreport:"):
        pid=int(data.split(":")[1])
        await p.execute("INSERT INTO social_post_reports(post_id,reporter,reason) VALUES($1,$2,'گزارش از داخل دیوار')",pid,tg)
        await q.answer("گزارش ثبت شد؛ ممنون.",show_alert=True)
    elif data == "truth" or data == "dare":
        prompt=secrets.choice(TRUTH_PROMPTS if data=="truth" else DARE_PROMPTS)
        context.user_data["tod_prompt"]=prompt
        await q.message.reply_text(("🧠 حقیقت:\n" if data=="truth" else "🔥 جرئت:\n")+prompt,reply_markup=kb([[("برای هم‌صحبتم بفرست","todsend")],[( "یکی دیگه",data )]]))
    elif data == "todsend":
        chat=await p.fetchrow("SELECT * FROM chats WHERE active=1 AND (user1=$1 OR user2=$1) ORDER BY id DESC LIMIT 1",tg)
        if not chat: await q.message.reply_text("برای ارسال، اول وارد یک چت فعال شو.")
        else:
            other=chat["user2"] if chat["user1"]==tg else chat["user1"]
            await context.bot.send_message(other,"🎭 چالش از طرف هم‌صحبتت:\n"+context.user_data.get("tod_prompt","یک سؤال بپرسید!"))
            await q.answer("فرستاده شد.")
    elif data == "guesswho":
        target=await p.fetchrow("SELECT * FROM users WHERE tg_id<>$1 AND alias IS NOT NULL AND hidden=0 ORDER BY RAND() LIMIT 1",tg)
        if not target: await q.message.reply_text("فعلاً کسی برای بازی پیدا نشد.")
        else:
            clue=f"سن: {target['age'] or 'نامشخص'}\nشهر: {esc(target['city'] or 'نامشخص')}\nجنسیت: {esc(target['gender'] or 'نامشخص')}\nعلایق: {esc(target['interests'] or 'نامشخص')}"
            await q.message.reply_text("🕵️ حدس بزن کیه!\n"+clue,parse_mode=ParseMode.HTML,reply_markup=kb([[("آشکار کردن هویت","guessreveal:"+str(target["tg_id"]))]]))
    elif data.startswith("guessreveal:"):
        target=await get_user(int(data.split(":")[1]))
        if target and not target["hidden"]:
            await q.message.reply_text(f"🎭 این پروفایل متعلق به {esc(target['alias'])} (@{esc(target['public_id'])}) بود.",parse_mode=ParseMode.HTML)
    elif data == "psy_start":
        context.user_data["psy_score"]=0
        await personality_question(update,context,0)
    elif data.startswith("psy:"):
        _,idx,score=data.split(":")
        total=int(context.user_data.get("psy_score",0))+int(score)
        if int(idx)>=2:
            result="ماجراجو" if total>=4 else ("تحلیل‌گر" if total>=2 else "آرام و عمیق")
            await p.execute("UPDATE users SET personality=$2,points=points+3 WHERE tg_id=$1",tg,result)
            await q.message.reply_text(f"🎭 تیپ شخصیتی تو: {result}\n۳ امتیاز گرفتی.",reply_markup=HOME)
        else:
            context.user_data["psy_score"]=total
            await personality_question(update,context,int(idx)+1)
    elif data.startswith("capsuledays:"):
        days=max(1,min(365,int(data.split(":")[1])))
        await set_state(tg,"capsule_write:"+str(days))
        await q.message.reply_text("نامه‌ای برای خودِ آینده‌ات بنویس؛ این نامه فقط برای خودت ذخیره می‌شه.",reply_markup=ReplyKeyboardRemove())
    elif data.startswith("disappear:"):
        seconds=int(data.split(":")[1])
        chat=await p.fetchrow("SELECT id FROM chats WHERE active=1 AND (user1=$1 OR user2=$1) ORDER BY id DESC LIMIT 1",tg)
        if chat:
            await p.execute("UPDATE chats SET disappear_seconds=$2 WHERE id=$1",chat["id"],seconds)
            await q.message.reply_text("⏳ حالت پیام محوشونده "+("خاموش شد." if seconds==0 else f"روی {seconds//60} دقیقه تنظیم شد."),reply_markup=HOME)
        else: await q.message.reply_text("برای این تنظیم باید چت فعالی داشته باشی.")
    elif data.startswith("mission:"):
        await claim_mission(update,context,data.split(":")[1])
    else:
        await q.message.reply_text("این گزینه فعلاً در دسترس نیست.")

async def relay(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data.pop("skip_relay", False):
        return
    message=update.effective_message
    if not message or not update.effective_user:
        return
    tg=update.effective_user.id; u=await get_user(tg)
    if not u or not u["alias"] or u["state"]:
        return
    p=await db()
    chat=await p.fetchrow("SELECT * FROM chats WHERE active=true AND (user1=$1 OR user2=$1) ORDER BY id DESC LIMIT 1",tg)
    if not chat:
        navigation = {"💎 موجودی","💌 پیام ناشناس","🌐 RAMUREgram","👤 پروفایل من","⚙️ تنظیمات","🎫 پشتیبانی","ℹ️ توضیحات","🏠 منوی اصلی","🔎 پیدا کردن آدم‌ها","🆔 جستجوی آیدی","💌 درخواست‌های چت","📥 صندوق پیام","🔗 لینک ناشناس من","👥 دوستان","💚 درخواست‌های دوستی","📜 تاریخچه چت","🎲 چت تصادفی","❓ سؤال روز","💡 شروع مکالمه","🖤 رازخانه","📝 دیوار اجتماعی","🎭 بازی‌ها","🏆 امتیازها","🕵️ ردپا","💞 سازگاری","🕰 نامه آینده","⏳ پیام محوشونده","🛑 قطع گفتگو","🛑 قطع مکالمه"}
        if (message.text or "").strip() in navigation:
            return
        await message.reply_text("برای شروع گفتگو، از بخش ارتباط یک کاربر رو انتخاب کن یا چت تصادفی رو شروع کن.", reply_markup=HOME)
        return
    other=chat["user2"] if chat["user1"]==tg else chat["user1"]
    blocked=await p.fetchval("SELECT EXISTS(SELECT 1 FROM blocks WHERE (blocker=$1 AND blocked=$2) OR (blocker=$2 AND blocked=$1))",tg,other)
    if blocked:
        await p.execute("UPDATE chats SET active=false WHERE id=$1",chat["id"])
        await message.reply_text("این گفتگو در دسترس نیست.")
        return
    now_ts=datetime.now(timezone.utc).timestamp()
    last_ts=context.user_data.get("last_relay_at",0)
    if now_ts-last_ts < 0.8:
        return
    context.user_data["last_relay_at"]=now_ts
    try:
        content_type="text" if message.text else ("photo" if message.photo else ("voice" if message.voice else ("video" if message.video else ("sticker" if message.sticker else ("document" if message.document else ("audio" if message.audio else ("animation" if message.animation else ("video_note" if message.video_note else "other"))))))))
        body=(message.text or message.caption or "")[:1000]
        if content_type not in ("text","photo","voice","video","sticker","document","audio","animation","video_note"):
            await message.reply_text("این نوع پیام فعلاً پشتیبانی نمی‌شه."); return
        if not chat.get("disappear_seconds"):
            await p.execute("INSERT INTO chat_messages(chat_id,sender,content_type,body) VALUES($1,$2,$3,$4)",chat["id"],tg,content_type,body)
        copied=await message.copy(chat_id=other)
        if chat.get("disappear_seconds"):
            asyncio.create_task(delete_after(context.bot,other,copied.message_id,int(chat["disappear_seconds"])))
    except Exception:
        log.exception("Relay failed from user %s to %s",tg,other)
        await message.reply_text("ارسال پیام انجام نشد؛ ممکنه طرف مقابل ربات رو متوقف کرده باشه.")

async def end_chat(update, context):
    tg=update.effective_user.id; p=await db()
    await p.execute("DELETE FROM random_queue WHERE tg_id=$1",tg)
    chat=await p.fetchrow("SELECT * FROM chats WHERE active=true AND (user1=$1 OR user2=$1) ORDER BY id DESC LIMIT 1",tg)
    if not chat: await update.message.reply_text("چت فعالی نداری.",reply_markup=HOME); return
    other=chat["user2"] if chat["user1"]==tg else chat["user1"]
    await p.execute("UPDATE chats SET active=false WHERE id=$1",chat["id"])
    await update.message.reply_text("گفتگو پایان یافت.",reply_markup=HOME)
    try: await context.bot.send_message(other,"گفتگو توسط طرف مقابل پایان یافت.",reply_markup=HOME)
    except Exception: pass

async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(f"آیدی عددی تلگرامت:\n<code>{update.effective_user.id}</code>", parse_mode=ParseMode.HTML)


TRUTH_PROMPTS = ["آخرین باری که دلت برای کسی تنگ شد کی بود؟","بزرگ‌ترین ترست در رابطه با آدم‌ها چیه؟","تا حالا از کسی خوشت اومده ولی نگفتی؟","چه چیزی باعث می‌شه سریع به یک نفر اعتماد کنی؟","یک راز بی‌خطر درباره خودت بگو."]
DARE_PROMPTS = ["به یک نفر یک تعریف واقعی و محترمانه بگو.","سه آهنگ موردعلاقه‌ات رو معرفی کن.","یک خاطره خنده‌دار تعریف کن.","تا یک ساعت فقط با ایموجی جواب بده.","از یک منظره یا شیء اطرافت عکس بفرست؛ نه اطلاعات شخصی."]
async def social_hub(update,context):
    await update.effective_message.reply_text("📝 دیوار اجتماعی؛ یکی از بخش‌ها رو انتخاب کن.",reply_markup=kb([[("جمله‌ها و نقل‌قول‌ها","board:quote"),("موسیقی کاربران","board:music")],[("اتاق فیلم و سریال","board:room:film"),("اتاق موسیقی","board:room:music")],[("اتاق روان‌شناسی","board:room:psychology"),("بحث آزاد","board:room:free")]]))
async def confession_board(update,context):
    await update.effective_message.reply_text("🖤 رازخانه؛ اعتراف‌ها ناشناس منتشر می‌شن.",reply_markup=kb([[("دیدن اعتراف‌ها","board:confession"),("ثبت اعتراف","postnew:confession")]]))
async def social_board(update,context,category):
    p=await db()
    rows=await p.fetch("SELECT s.id,s.body,(SELECT COUNT(*) FROM social_post_likes l WHERE l.post_id=s.id) likes FROM social_posts s WHERE s.category=$1 ORDER BY s.id DESC LIMIT 12",category)
    title={"confession":"اعتراف‌های ناشناس","quote":"دیوار جمله‌ها","music":"پیشنهادهای موسیقی","room:film":"اتاق فیلم و سریال","room:music":"اتاق موسیقی","room:psychology":"اتاق روان‌شناسی","room:free":"بحث آزاد"}.get(category,"دیوار")
    for x in rows:
        author="ناشناس" if category=="confession" else "عضو RAMURE"
        await update.effective_message.reply_text(f"#{x['id']} · {author}\n\n{esc(x['body'])}\n\n❤️ {x['likes']}",parse_mode=ParseMode.HTML,reply_markup=kb([[("❤️ پسند","postlike:"+str(x["id"])),("🚩 گزارش","postreport:"+str(x["id"]))]]))
    labels={"confession":"ثبت اعتراف","quote":"نوشتن جمله","music":"معرفی آهنگ","room:film":"ارسال به اتاق","room:music":"ارسال به اتاق","room:psychology":"ارسال به اتاق","room:free":"ارسال به اتاق"}
    await update.effective_message.reply_text("📝 "+title,reply_markup=kb([[(labels.get(category,"ارسال"),"postnew:"+category)],[("بازگشت","socialhub")]]))
async def games_hub(update,context):
    await update.effective_message.reply_text("🎭 بازی‌ها",reply_markup=kb([[("حقیقت","truth"),("جرئت","dare")],[("حدس بزن کیه","guesswho")],[("تست شخصیت","psy_start")]]))
async def personality_question(update,context,index):
    qs=[("وقتی با مسئله‌ای روبه‌رو می‌شی؟","با تحلیل حلش می‌کنم",2,"با حس و تجربه جلو می‌رم",1),("در جمع جدید؟","زود ارتباط می‌گیرم",2,"اول فضا رو می‌سنجم",1),("تعطیلی ایده‌آل؟","ماجراجویی و تجربه تازه",2,"آرامش و خلوت",0)]
    q,a,sa,b,sb=qs[index]
    await update.effective_message.reply_text("🎭 "+q,reply_markup=kb([[(a,f"psy:{index}:{sa}")],[(b,f"psy:{index}:{sb}")]]))
async def compatibility_start(update,context):
    await set_state(update.effective_user.id,"compat_target")
    await update.effective_message.reply_text("شناسه عمومی طرف مقابل رو وارد کن (مثلاً HR12AB34).",reply_markup=ReplyKeyboardRemove())
async def capsule_start(update,context):
    await update.effective_message.reply_text("نامه برای آینده‌ات؛ زمان تحویل رو انتخاب کن.",reply_markup=kb([[("فردا","capsuledays:1"),("۷ روز دیگه","capsuledays:7")],[("۳۰ روز دیگه","capsuledays:30")]]))
async def deliver_capsules(tg,context):
    p=await db()
    rows=await p.fetch("SELECT id,body FROM time_capsules WHERE user_id=$1 AND delivered=0 AND deliver_at<=NOW() ORDER BY id LIMIT 10",tg)
    for row in rows:
        try:
            await context.bot.send_message(tg,"🕰 نامه‌ای از گذشته برای تو:\n\n"+esc(row["body"]),parse_mode=ParseMode.HTML)
            await p.execute("UPDATE time_capsules SET delivered=1 WHERE id=$1",row["id"])
        except Exception:
            log.warning("Could not deliver time capsule %s to %s",row["id"],tg)
            break
async def footprint(update,context):
    tg=update.effective_user.id; p=await db()
    views=await p.fetchval("SELECT COUNT(*) FROM profile_views WHERE viewed=$1",tg)
    visitors=await p.fetchval("SELECT COUNT(DISTINCT viewer) FROM profile_views WHERE viewed=$1",tg)
    likes=await p.fetchval("SELECT COUNT(*) FROM likes WHERE liked=$1",tg)
    await update.effective_message.reply_text(f"🕵️ <b>آمار و ردپای پروفایل</b>\n\n👁 بازدیدها: {views}\n👥 بازدیدکننده‌های متفاوت: {visitors}\n❤️ پسندها: {likes}\n\nهویت بازدیدکننده‌ها نمایش داده نمی‌شه.",parse_mode=ParseMode.HTML,reply_markup=kb([[("🏠 منوی اصلی","home")]]))
async def leaderboard(update,context):
    p=await db(); rows=await p.fetch("SELECT alias,public_id,points FROM users WHERE alias IS NOT NULL AND hidden=0 ORDER BY points DESC,online_at DESC LIMIT 10")
    lines=[f"{i+1}. {esc(x['alias'])} · @{esc(x['public_id'])} — {x['points']} امتیاز" for i,x in enumerate(rows)]
    await update.effective_message.reply_text("🏆 برترین اعضای RAMURE\n\n"+("\n".join(lines) if lines else "هنوز امتیازی ثبت نشده."),parse_mode=ParseMode.HTML,reply_markup=kb([[("🎯 مأموریت‌های روزانه","missions")],[("🏠 منو","home")]]))
async def missions_menu(update,context):
    tg=update.effective_user.id; p=await db()
    checks=[("answer","پاسخ به سؤال روز","SELECT COUNT(*) FROM daily_answers WHERE user_id=$1 AND question_day=CURDATE()",1),("post","انتشار یک مطلب","SELECT COUNT(*) FROM social_posts WHERE author=$1 AND DATE(created_at)=CURDATE()",2),("views","دیدن سه پروفایل","SELECT COUNT(DISTINCT viewed) FROM profile_views WHERE viewer=$1 AND DATE(viewed_at)=CURDATE()",2)]
    lines=[]
    for key,label,sql,reward in checks:
        count=await p.fetchval(sql,tg)
        claimed=await p.fetchval("SELECT EXISTS(SELECT 1 FROM daily_missions WHERE user_id=$1 AND mission_day=CURDATE() AND mission_key=$2 AND claimed=1)",tg,key)
        lines.append(("🏅 " if claimed else ("✅ " if count and (key!="views" or count>=3) else "⬜ "))+label+f" (+{reward})")
    await update.effective_message.reply_text("🎯 مأموریت‌های روزانه\n\n"+"\n".join(lines),reply_markup=kb([[("جایزه سؤال","mission:answer"),("جایزه انتشار","mission:post")],[("جایزه بازدید","mission:views")]]))
async def claim_mission(update,context,key):
    tg=update.effective_user.id; p=await db()
    configs={"answer":("SELECT COUNT(*) FROM daily_answers WHERE user_id=$1 AND question_day=CURDATE()",1,1),"post":("SELECT COUNT(*) FROM social_posts WHERE author=$1 AND DATE(created_at)=CURDATE()",2,1),"views":("SELECT COUNT(DISTINCT viewed) FROM profile_views WHERE viewer=$1 AND DATE(viewed_at)=CURDATE()",2,3)}
    if key not in configs: await update.effective_message.reply_text("این مأموریت معتبر نیست."); return
    sql,reward,needed=configs[key]; done=await p.fetchval(sql,tg)
    if done<needed: await update.effective_message.reply_text("هنوز این مأموریت رو کامل نکردی."); return
    exists=await p.fetchval("SELECT EXISTS(SELECT 1 FROM daily_missions WHERE user_id=$1 AND mission_day=CURDATE() AND mission_key=$2 AND claimed=1)",tg,key)
    if exists: await update.effective_message.reply_text("جایزه امروز این مأموریت رو قبلاً گرفتی."); return
    await p.execute("INSERT INTO daily_missions(user_id,mission_day,mission_key,reward,claimed) VALUES($1,CURDATE(),$2,$3,1) ON DUPLICATE KEY UPDATE claimed=1",tg,key,reward)
    await p.execute("UPDATE users SET points=points+$2 WHERE tg_id=$1",tg,reward)
    await update.effective_message.reply_text(f"🏅 {reward} امتیاز به حسابت اضافه شد!",reply_markup=HOME)
async def disappearing_menu(update,context):
    await update.effective_message.reply_text("⏳ مدت ماندگاری پیام‌های چت فعال رو انتخاب کن. پیام‌های این حالت در تاریخچه هم ذخیره نمی‌شن.",reply_markup=kb([[("خاموش","disappear:0"),("۱ دقیقه","disappear:60")],[("۵ دقیقه","disappear:300"),("۱ ساعت","disappear:3600")]]))
async def delete_after(bot,chat_id,message_id,seconds):
    await asyncio.sleep(seconds)
    try: await bot.delete_message(chat_id=chat_id,message_id=message_id)
    except Exception: log.info("Ephemeral message already unavailable")

async def admin_reports(update, context):
    tg=update.effective_user.id
    if tg not in ADMIN_IDS: return
    p=await db()
    rows=await p.fetch("SELECT * FROM reports ORDER BY id DESC LIMIT 20")
    post_rows=await p.fetch("SELECT * FROM social_post_reports ORDER BY id DESC LIMIT 20")


async def _ramure_post_init(application: Application):
    # Initialize MariaDB schema and migrations before polling starts.
    await db()
    log.info("RAMURE bot initialized; polling is starting")


def main():
    application = Application.builder().token(BOT_TOKEN).post_init(_ramure_post_init).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("myid", myid))
    application.add_handler(CommandHandler("profile", profile))
    application.add_handler(CallbackQueryHandler(callback))
    application.add_handler(PreCheckoutQueryHandler(handle_pre_checkout))
    application.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, handle_successful_star_payment), group=0)
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text), group=0)
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, relay), group=1)
    application.add_handler(MessageHandler(filters.LOCATION, on_location), group=0)
    application.add_handler(MessageHandler(filters.PHOTO, on_photo), group=0)
    application.add_handler(MessageHandler(filters.PHOTO, relay), group=1)
    application.add_handler(MessageHandler(filters.Document.ALL, on_document), group=0)
    application.add_handler(MessageHandler(filters.Document.ALL, relay), group=1)
    application.add_handler(MessageHandler(filters.VOICE | filters.VIDEO | filters.AUDIO | filters.Sticker.ALL, relay), group=1)
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
