import os
import re
import asyncio
import secrets
import logging
from datetime import datetime, timezone

import asyncmy
from asyncmy.cursors import DictCursor
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove, LabeledPrice, InlineQueryResultArticle, InputTextMessageContent
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, PreCheckoutQueryHandler, MessageHandler, InlineQueryHandler, ChosenInlineResultHandler, ContextTypes, filters

BOT_TOKEN = os.environ["BOT_TOKEN"]
MYSQL_HOST = os.getenv("MYSQL_HOST", "localhost")
MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3306"))
MYSQL_USER = os.environ["MYSQL_USER"]
MYSQL_PASSWORD = os.environ["MYSQL_PASSWORD"]
MYSQL_DATABASE = os.environ["MYSQL_DATABASE"]
ADMIN_ID_LIST = [int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()]
ADMIN_IDS = set(ADMIN_ID_LIST)
OWNER_ID = int(os.getenv("OWNER_ID", "").strip() or (ADMIN_ID_LIST[0] if ADMIN_ID_LIST else 0))
if OWNER_ID:
    ADMIN_IDS.add(OWNER_ID)
BOT_USERNAME = os.getenv("BOT_USERNAME", "RAMUREBOT")
SPONSOR_CHANNEL = "@RAMURECHANNL"
CONTACT_PATTERN = re.compile(r"(?i)(?:https?://|www\.|t\.me/|telegram\.me/|tg://|(?<![\w.])@[a-z][a-z0-9_]{3,}|(?<![a-z0-9-])(?:[a-z0-9-]+\.)+(?:com|net|org|io|me|co|ir|ru|fr|app|dev|info|biz)\b|(?<!\d)\d{7,}(?!\d))")
CONTACT_BLOCK_STATES = {"anon_message","direct_message","set_alias","edit_alias","set_city","set_city_name","edit_city","edit_city_province","edit_city_name","set_bio","edit_bio","set_interests","edit_interests","edit_status","daily_answer","profile_lookup","compat_target"}

TON_WALLET_ADDRESS = os.getenv("TON_WALLET_ADDRESS", "").strip()
RIAL_CARD_NUMBER = os.getenv("RIAL_CARD_NUMBER", "").strip()
RIAL_CARD_HOLDER = os.getenv("RIAL_CARD_HOLDER", "").strip()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("RAMURE")
pool = None


def contains_external_contact(value):
    return bool(CONTACT_PATTERN.search(str(value or "")))


async def sponsor_member(bot, user_id):
    try:
        member = await bot.get_chat_member(chat_id=SPONSOR_CHANNEL, user_id=user_id)
        return member.status in ("member", "administrator", "creator") or (member.status == "restricted" and bool(getattr(member, "is_member", False)))
    except Exception:
        log.exception("Sponsor channel membership check failed for user %s", user_id)
        return False


async def show_sponsor_gate(update, context, pending_args=None):
    if pending_args is not None:
        context.user_data["pending_start_args"] = list(pending_args)
    await update.effective_message.reply_text(
        "🔒 برای استفاده از RAMURE، اول عضو کانال اسپانسر شو.\nبعد از عضویت، دکمه «عضو شدم» رو بزن تا دسترسی فعال بشه.",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("📢 عضویت در کانال RAMURE", url="https://t.me/RAMURECHANNL")], [InlineKeyboardButton("✅ عضو شدم", callback_data="sponsor_check")]])
    )


async def require_sponsor(update, context):
    if await sponsor_member(context.bot, update.effective_user.id):
        return True
    await show_sponsor_gate(update, context)
    return False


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
CREATE TABLE IF NOT EXISTS owner_archive (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, record_type VARCHAR(32) NOT NULL,
 user_id BIGINT NOT NULL, public_id VARCHAR(16) NULL, reference_id BIGINT NULL,
 details TEXT NOT NULL, file_id TEXT NULL, file_type VARCHAR(16) NULL,
 source_key VARCHAR(190) NULL UNIQUE,
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 INDEX owner_archive_type_idx(record_type,id), INDEX owner_archive_user_idx(user_id,id)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS owner_broadcasts (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, source_chat_id BIGINT NOT NULL, source_message_id BIGINT NOT NULL,
 scheduled_at BIGINT NULL, status VARCHAR(16) NOT NULL DEFAULT 'draft', sent_count INT NOT NULL DEFAULT 0,
 failed_count INT NOT NULL DEFAULT 0, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 INDEX owner_broadcast_due_idx(status,scheduled_at)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS whisper_queue (
 token CHAR(32) PRIMARY KEY, sender_id BIGINT NOT NULL, target_id BIGINT NOT NULL, body TEXT NOT NULL,
 status VARCHAR(16) NOT NULL DEFAULT 'pending', created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 INDEX whisper_created_idx(created_at), INDEX whisper_target_idx(target_id,status)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS vip_orders (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, user_id BIGINT NOT NULL, public_id VARCHAR(16), plan_code VARCHAR(12) NOT NULL,
 months INT NOT NULL, amount_rial BIGINT NOT NULL, amount_stars INT NOT NULL, amount_ton DECIMAL(20,8) NOT NULL,
 method VARCHAR(10) NOT NULL, payload VARCHAR(128) NULL UNIQUE, receipt_file_id TEXT NULL, receipt_type VARCHAR(12) NULL,
 status VARCHAR(16) NOT NULL DEFAULT 'pending', telegram_charge_id VARCHAR(255) NULL UNIQUE,
 admin_id BIGINT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP, paid_at DATETIME NULL, reviewed_at DATETIME NULL,
 INDEX vip_orders_status_idx(status,created_at), FOREIGN KEY(user_id) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
"""


def kb(rows):
    return InlineKeyboardMarkup([[InlineKeyboardButton(t, callback_data=d) for t,d in row] for row in rows])

HOME = ReplyKeyboardMarkup([
    [KeyboardButton("💎 موجودی"), KeyboardButton("💌 پیام ناشناس")],
    [KeyboardButton("🌐 RAMUREgram"), KeyboardButton("👤 پروفایل من")],
    [KeyboardButton("⚙️ تنظیمات"), KeyboardButton("🎫 پشتیبانی")]
], resize_keyboard=True, is_persistent=True)
OWNER_HOME = ReplyKeyboardMarkup([
    [KeyboardButton("💎 موجودی"), KeyboardButton("💌 پیام ناشناس")],
    [KeyboardButton("🌐 RAMUREgram"), KeyboardButton("👤 پروفایل من")],
    [KeyboardButton("⚙️ تنظیمات"), KeyboardButton("🎫 پشتیبانی")],
    [KeyboardButton("👑 پنل مالک")]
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


async def db():
    global pool
    if pool is None:
        raw = await asyncmy.create_pool(
            host=MYSQL_HOST, port=MYSQL_PORT, user=MYSQL_USER,
            password=MYSQL_PASSWORD, db=MYSQL_DATABASE,
            minsize=1, maxsize=5, autocommit=True,
            connect_timeout=15, charset="utf8mb4"
        )
        pool = MariaPool(raw)
        async with raw.acquire() as conn:
            async with conn.cursor() as cur:
                for statement in [x.strip() for x in SCHEMA.split(";") if x.strip()]:
                    await cur.execute(statement)
                for migration in [
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS public_id VARCHAR(16) NULL UNIQUE",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS latitude DOUBLE NULL",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS longitude DOUBLE NULL",
                    "ALTER TABLE inbox ADD COLUMN IF NOT EXISTS kind VARCHAR(20) DEFAULT 'anonymous'",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS verified TINYINT(1) DEFAULT 0",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS status_text VARCHAR(120) DEFAULT ''",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS points INT NOT NULL DEFAULT 0",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_scope VARCHAR(16) DEFAULT 'public'",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS personality VARCHAR(80) DEFAULT ''",
                    "ALTER TABLE chats ADD COLUMN IF NOT EXISTS disappear_seconds INT NOT NULL DEFAULT 0",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS diamonds BIGINT NOT NULL DEFAULT 0",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS referral_token VARCHAR(32) NULL UNIQUE",
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS vip_until DATETIME NULL",
                    "ALTER TABLE owner_archive ADD COLUMN IF NOT EXISTS source_key VARCHAR(190) NULL UNIQUE"
                ]:
                    await cur.execute(migration)
                # Backfill historical receipts and tickets exactly once.
                await cur.execute("""
                    INSERT IGNORE INTO owner_archive(record_type,user_id,public_id,reference_id,details,file_id,file_type,source_key,created_at)
                    SELECT 'diamond_receipt',d.user_id,d.public_id,d.id,
                           CONCAT('شارژ الماس · روش: ',d.method,' · تعداد: ',d.amount_diamonds,
                                  ' · ریال: ',COALESCE(d.amount_rial,''),' · TON: ',COALESCE(d.amount_ton,'')),
                           d.receipt_file_id,d.receipt_type,CONCAT('legacy-diamond:',d.id),d.created_at
                    FROM diamond_topups d
                """)
                await cur.execute("""
                    INSERT IGNORE INTO owner_archive(record_type,user_id,public_id,reference_id,details,file_id,file_type,source_key,created_at)
                    SELECT 'vip_receipt',v.user_id,v.public_id,v.id,
                           CONCAT('رسید VIP · روش: ',v.method,' · پلن: ',v.plan_code,
                                  ' · مبلغ ریالی: ',v.amount_rial,' · Stars: ',v.amount_stars,' · TON: ',v.amount_ton),
                           v.receipt_file_id,v.receipt_type,CONCAT('legacy-vip:',v.id),v.created_at
                    FROM vip_orders v WHERE v.receipt_file_id IS NOT NULL
                """)
                await cur.execute("""
                    INSERT IGNORE INTO owner_archive(record_type,user_id,public_id,reference_id,details,source_key,created_at)
                    SELECT CASE WHEN m.sender_role='admin' THEN 'ticket_reply' ELSE 'ticket_message' END,
                           t.user_id,u.public_id,m.ticket_id,
                           CONCAT(CASE WHEN m.sender_role='admin' THEN 'پاسخ مدیر: ' ELSE 'پیام تیکت: ' END,m.body),
                           CONCAT('legacy-ticket-message:',m.id),m.created_at
                    FROM support_ticket_messages m
                    JOIN support_tickets t ON t.id=m.ticket_id
                    LEFT JOIN users u ON u.tg_id=t.user_id
                """)
                await cur.execute("""
                    INSERT IGNORE INTO owner_archive(record_type,user_id,public_id,reference_id,details,source_key,created_at)
                    SELECT 'stars_payment',s.user_id,u.public_id,s.id,
                           CONCAT('شارژ Stars · الماس: ',s.amount_diamonds,' · Stars: ',s.amount_stars,' · charge: ',s.telegram_charge_id),
                           CONCAT('diamond-stars:',s.telegram_charge_id),COALESCE(s.paid_at,s.created_at)
                    FROM telegram_star_topups s LEFT JOIN users u ON u.tg_id=s.user_id
                    WHERE s.status='paid' AND s.telegram_charge_id IS NOT NULL
                """)
                await cur.execute("""
                    INSERT IGNORE INTO owner_archive(record_type,user_id,public_id,reference_id,details,source_key,created_at)
                    SELECT 'stars_payment',v.user_id,v.public_id,v.id,
                           CONCAT('پرداخت Stars برای VIP · پلن: ',v.plan_code,' · Stars: ',v.amount_stars,' · charge: ',v.telegram_charge_id),
                           CONCAT('vip-stars:',v.telegram_charge_id),COALESCE(v.paid_at,v.created_at)
                    FROM vip_orders v
                    WHERE v.status='paid' AND v.method='stars' AND v.telegram_charge_id IS NOT NULL
                """)
    return pool

async def get_user(tg):
    p = await db()
    return await p.fetchrow("SELECT * FROM users WHERE tg_id=$1", tg)



def rial_price(diamonds):
    if diamonds < 30:
        raise ValueError("حداقل خرید ۳۰ الماس است.")
    return 420000 + (diamonds - 30) * 14000


def ton_price(diamonds):
    from decimal import Decimal
    if diamonds < 30:
        raise ValueError("حداقل خرید ۳۰ الماس است.")
    return Decimal(diamonds) / Decimal(160)


def fmt_ton(value):
    return format(value.normalize(), "f")


VIP_PLANS = {
    "m1": {"title": "۱ ماهه", "months": 1, "rial": 1990000, "stars": 47, "ton": "0.97"},
    "m3": {"title": "۳ ماهه", "months": 3, "rial": 5390000, "stars": 127, "ton": "2.62"},
    "m6": {"title": "۶ ماهه", "months": 6, "rial": 9590000, "stars": 225, "ton": "4.66"},
    "m10": {"title": "۱۰ ماهه", "months": 10, "rial": 13930000, "stars": 327, "ton": "6.78"},
    "y1": {"title": "۱ ساله", "months": 12, "rial": 15520000, "stars": 364, "ton": "7.55"},
}


def vip_until_text(value):
    if not value:
        return "فعال نیست"
    if isinstance(value, str):
        return value
    return value.strftime("%Y/%m/%d %H:%M")


async def vip_menu(update, context):
    tg = update.effective_user.id
    p = await db()
    row = await p.fetchrow("SELECT vip_until FROM users WHERE tg_id=$1", tg)
    active = bool(row and row.get("vip_until") and row["vip_until"] > datetime.now())
    status = "فعال تا: " + vip_until_text(row["vip_until"]) if active else "وضعیت: غیرفعال"
    rows = [[("💎 ۱ ماهه", "vipplan:m1"), ("💎 ۳ ماهه", "vipplan:m3")],
            [("💎 ۶ ماهه", "vipplan:m6"), ("💎 ۱۰ ماهه", "vipplan:m10")],
            [("👑 ۱ ساله", "vipplan:y1")],
            [("↩️ بازگشت به موجودی", "diamonds")]]
    await update.effective_message.reply_text(
        "👑 RAMURE VIP\n\n" + status +
        "\n\nبا خرید VIP در مدت اعتبار اشتراک، تمام امکانات الماسی رامور بدون کسر الماس در دسترس تو قرار می‌گیره.\n\nمدت‌های اشتراک رو انتخاب کن:",
        reply_markup=kb(rows)
    )


async def owner_archive(record_type, user_id, public_id=None, reference_id=None, details="", file_id=None, file_type=None, source_key=None):
    if not OWNER_ID:
        return
    p = await db()
    try:
        await p.execute(
            "INSERT IGNORE INTO owner_archive(record_type,user_id,public_id,reference_id,details,file_id,file_type,source_key) VALUES($1,$2,$3,$4,$5,$6,$7,$8)",
            record_type, int(user_id), public_id, reference_id, str(details)[:6000], file_id, file_type, source_key
        )
    except Exception:
        # The primary payment/ticket tables remain authoritative; startup backfill retries this archive.
        log.exception("Owner archive write failed for %s / user %s", record_type, user_id)


async def charge_one_diamond(user_id, reference_key, note):
    p = await db()
    async with p.raw.acquire() as conn:
        await conn.begin()
        try:
            async with conn.cursor(DictCursor) as cur:
                await cur.execute("SELECT diamonds,vip_until FROM users WHERE tg_id=%s FOR UPDATE", (user_id,))
                user = await cur.fetchone()
                if not user:
                    await conn.rollback()
                    return False, False
                if OWNER_ID and int(user_id) == int(OWNER_ID):
                    await conn.commit()
                    return True, True
                if user.get("vip_until") and user["vip_until"] > datetime.now():
                    await conn.commit()
                    return True, True
                await cur.execute("SELECT id FROM diamond_transactions WHERE reference_key=%s FOR UPDATE", (reference_key,))
                if await cur.fetchone():
                    await conn.commit()
                    return True, False
                if int(user.get("diamonds") or 0) < 1:
                    await conn.rollback()
                    return False, False
                await cur.execute("UPDATE users SET diamonds=diamonds-1 WHERE tg_id=%s AND diamonds>=1", (user_id,))
                if cur.rowcount != 1:
                    await conn.rollback()
                    return False, False
                await cur.execute("INSERT INTO diamond_transactions(user_id,amount,kind,reference_key,note) VALUES(%s,-1,'ramuregram',%s,%s)", (user_id, reference_key, note[:500]))
            await conn.commit()
            return True, False
        except Exception:
            await conn.rollback()
            raise


async def create_vip_order(tg, plan_code, method):
    if plan_code not in VIP_PLANS or method not in ("rial", "ton", "stars"):
        raise ValueError("پلن یا روش پرداخت نامعتبر است.")
    plan = VIP_PLANS[plan_code]
    payload = "ramure-vip-" + secrets.token_urlsafe(24) if method == "stars" else None
    p = await db()
    order = await p.fetchrow(
        "INSERT INTO vip_orders(user_id,public_id,plan_code,months,amount_rial,amount_stars,amount_ton,method,payload) "
        "SELECT tg_id,public_id,$2,$3,$4,$5,$6,$7,$8 FROM users WHERE tg_id=$1 RETURNING id",
        tg, plan_code, plan["months"], plan["rial"], plan["stars"], plan["ton"], method, payload
    )
    if not order:
        raise ValueError("حساب کاربر پیدا نشد.")
    return order["id"], payload


async def save_vip_receipt(update, context, receipt_file_id, receipt_type):
    tg = update.effective_user.id
    u = await get_user(tg)
    if not u or not (u.get("state") or "").startswith("vip_receipt:"):
        return False
    try:
        order_id = int(u["state"].split(":", 1)[1])
    except (ValueError, IndexError):
        await update.effective_message.reply_text("شناسه سفارش VIP معتبر نیست؛ دوباره از بخش اشتراک اقدام کن.")
        return True
    p = await db()
    order = await p.fetchrow("SELECT * FROM vip_orders WHERE id=$1 AND user_id=$2 AND status='pending'", order_id, tg)
    if not order:
        await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
        await update.effective_message.reply_text("این سفارش VIP پیدا نشد یا قبلاً بررسی شده.", reply_markup=HOME)
        return True
    await p.execute("UPDATE vip_orders SET receipt_file_id=$2,receipt_type=$3 WHERE id=$1", order_id, receipt_file_id, receipt_type)
    await owner_archive("vip_receipt", tg, u.get("public_id"), order_id,
                        "رسید VIP · روش: "+str(order.get("method"))+" · پلن: "+str(order.get("plan_code"))+
                        " · مبلغ ریالی: "+str(order.get("amount_rial"))+" · Stars: "+str(order.get("amount_stars"))+
                        " · TON: "+str(order.get("amount_ton")), receipt_file_id, receipt_type, "legacy-vip:"+str(order_id))
    await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
    plan = VIP_PLANS[order["plan_code"]]
    amount = format(int(order["amount_rial"]), ",") + " ریال" if order["method"] == "rial" else str(order["amount_ton"]) + " TON"
    caption = ("👑 سفارش RAMURE VIP #"+str(order_id)+"\nکاربر: "+str(tg)+"\nشناسه: /"+str(order["public_id"] or "—")+
               "\nپلن: "+plan["title"]+"\nمبلغ: "+amount+"\nوضعیت: در انتظار تأیید رسید")
    markup = kb([[("✅ تأیید و فعال‌سازی VIP", "vipapprove:"+str(order_id)), ("❌ رد", "vipreject:"+str(order_id))]])
    if OWNER_ID:
        if receipt_type == "photo":
            await context.bot.send_photo(OWNER_ID, receipt_file_id, caption=caption, reply_markup=markup)
        else:
            await context.bot.send_document(OWNER_ID, receipt_file_id, caption=caption, reply_markup=markup)
    await update.effective_message.reply_text("رسید پرداخت VIP ثبت شد. بعد از بررسی مالک، اشتراکت فعال می‌شه.", reply_markup=HOME)
    return True


async def review_vip_order(order_id, admin_id, approve):
    if not OWNER_ID or admin_id != OWNER_ID:
        return None
    p = await db()
    async with p.raw.acquire() as conn:
        await conn.begin()
        try:
            async with conn.cursor(DictCursor) as cur:
                await cur.execute("SELECT * FROM vip_orders WHERE id=%s FOR UPDATE", (order_id,))
                order = await cur.fetchone()
                if not order or order["status"] != "pending" or not order["receipt_file_id"]:
                    await conn.rollback()
                    return None
                status = "approved" if approve else "rejected"
                await cur.execute("UPDATE vip_orders SET status=%s,admin_id=%s,reviewed_at=NOW() WHERE id=%s AND status='pending'", (status, admin_id, order_id))
                if cur.rowcount != 1:
                    await conn.rollback()
                    return None
                if approve:
                    await cur.execute("UPDATE users SET vip_until=DATE_ADD(GREATEST(COALESCE(vip_until,NOW()),NOW()), INTERVAL %s MONTH) WHERE tg_id=%s", (order["months"], order["user_id"]))
            await conn.commit()
            return order
        except Exception:
            await conn.rollback()
            raise


async def handle_pre_checkout(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.pre_checkout_query
    try:
        p = await db()
        vip_order = await p.fetchrow("SELECT user_id,amount_stars,status FROM vip_orders WHERE payload=$1", query.invoice_payload)
        if vip_order:
            valid_vip = (int(vip_order["user_id"]) == int(query.from_user.id)
                         and vip_order["status"] == "pending" and query.currency == "XTR"
                         and int(query.total_amount) == int(vip_order["amount_stars"]))
            await query.answer(ok=valid_vip, error_message=None if valid_vip else "فاکتور VIP معتبر نیست؛ دوباره از بخش اشتراک اقدام کن.")
            return
        order = await p.fetchrow(
            "SELECT user_id,amount_diamonds,amount_stars,status FROM telegram_star_topups WHERE payload=$1",
            query.invoice_payload
        )
        valid = (
            order and int(order["user_id"]) == int(query.from_user.id)
            and order["status"] == "pending" and query.currency == "XTR"
            and int(query.total_amount) == int(order["amount_stars"])
            and int(order["amount_diamonds"]) >= 30
            and int(order["amount_stars"]) == int(order["amount_diamonds"])
        )
        if valid:
            await query.answer(ok=True)
        else:
            await query.answer(ok=False, error_message="این فاکتور معتبر یا قابل پرداخت نیست. دوباره از بخش موجودی اقدام کن.")
    except Exception:
        log.exception("Stars pre-checkout validation failed")
        await query.answer(ok=False, error_message="فعلاً امکان بررسی پرداخت وجود نداره؛ کمی بعد دوباره تلاش کن.")


async def handle_successful_star_payment(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    payment = message.successful_payment
    tg = update.effective_user.id
    if payment.currency != "XTR":
        await message.reply_text("پرداخت با ارز نامعتبر دریافت شد؛ با پشتیبانی تماس بگیر.")
        return
    p = await db()
    vip_order = await p.fetchrow("SELECT * FROM vip_orders WHERE payload=$1", payment.invoice_payload)
    if vip_order:
        async with p.raw.acquire() as conn:
            await conn.begin()
            try:
                async with conn.cursor(DictCursor) as cur:
                    await cur.execute("SELECT * FROM vip_orders WHERE payload=%s FOR UPDATE", (payment.invoice_payload,))
                    order = await cur.fetchone()
                    if not order or int(order["user_id"]) != int(tg):
                        await conn.rollback()
                        await message.reply_text("فاکتور VIP پیدا نشد یا متعلق به این حساب نیست؛ با پشتیبانی تماس بگیر.")
                        return
                    if order["status"] == "paid":
                        await conn.commit()
                        await message.reply_text("این اشتراک قبلاً ثبت شده؛ مدت آن دوباره اضافه نمی‌شود.")
                        return
                    if order["status"] != "pending" or int(order["amount_stars"]) != int(payment.total_amount):
                        await conn.rollback()
                        await message.reply_text("مبلغ پرداخت با سفارش VIP مطابقت ندارد؛ با پشتیبانی تماس بگیر.")
                        return
                    await cur.execute("UPDATE users SET vip_until=DATE_ADD(GREATEST(COALESCE(vip_until,NOW()),NOW()), INTERVAL %s MONTH) WHERE tg_id=%s", (order["months"], tg))
                    await cur.execute("UPDATE vip_orders SET status='paid',telegram_charge_id=%s,paid_at=NOW() WHERE id=%s AND status='pending'", (payment.telegram_payment_charge_id, order["id"]))
                await conn.commit()
            except Exception:
                await conn.rollback()
                log.exception("VIP Stars payment fulfillment failed for user %s", tg)
                await message.reply_text("پرداخت دریافت شد، اما فعال‌سازی VIP با خطا روبه‌رو شد؛ رسید پرداخت محفوظ است و با پشتیبانی تماس بگیر.")
                return
        await owner_archive("stars_payment", tg, (await get_user(tg) or {}).get("public_id"), vip_order["id"],
                             "پرداخت Stars برای VIP · مقدار: "+str(payment.total_amount)+" · charge: "+str(payment.telegram_payment_charge_id),
                             source_key="vip-stars:"+str(payment.telegram_payment_charge_id))
        await message.reply_text("👑 اشتراک RAMURE VIP با موفقیت فعال شد.\nتمام امکانات الماسی تا پایان اعتبار اشتراک بدون کسر الماس در دسترس توست.", reply_markup=HOME)
        return
    async with p.raw.acquire() as conn:
        await conn.begin()
        try:
            async with conn.cursor(DictCursor) as cur:
                await cur.execute(
                    "SELECT * FROM telegram_star_topups WHERE payload=%s FOR UPDATE",
                    (payment.invoice_payload,)
                )
                order = await cur.fetchone()
                if not order or int(order["user_id"]) != int(tg):
                    await conn.rollback()
                    await message.reply_text("فاکتور پیدا نشد یا متعلق به این حساب نیست؛ با پشتیبانی تماس بگیر.")
                    return
                if order["status"] == "paid":
                    await conn.commit()
                    await message.reply_text("این پرداخت قبلاً ثبت شده؛ موجودی دوباره شارژ نمی‌شه.")
                    return
                if (order["status"] != "pending"
                    or int(order["amount_stars"]) != int(payment.total_amount)
                    or int(order["amount_diamonds"]) != int(payment.total_amount)):
                    await conn.rollback()
                    await message.reply_text("اطلاعات پرداخت با سفارش مطابقت نداره؛ با پشتیبانی تماس بگیر.")
                    return
                charge_id = payment.telegram_payment_charge_id
                await cur.execute(
                    "INSERT IGNORE INTO diamond_transactions(user_id,amount,kind,reference_key,note) VALUES(%s,%s,'topup_stars',%s,%s)",
                    (tg, order["amount_diamonds"], "stars:"+charge_id, "شارژ با Telegram Stars")
                )
                if cur.rowcount == 1:
                    await cur.execute(
                        "UPDATE users SET diamonds=diamonds+%s WHERE tg_id=%s",
                        (order["amount_diamonds"], tg)
                    )
                await cur.execute(
                    "UPDATE telegram_star_topups SET status='paid',telegram_charge_id=%s,paid_at=NOW() WHERE id=%s AND status='pending'",
                    (charge_id, order["id"])
                )
            await conn.commit()
            await owner_archive("stars_payment", tg, (await get_user(tg) or {}).get("public_id"), order["id"],
                                "شارژ Stars · الماس: "+str(order["amount_diamonds"])+" · Stars: "+str(order["amount_stars"])+" · charge: "+str(charge_id), source_key="diamond-stars:"+str(charge_id))
            await message.reply_text(
                "✅ پرداخت استارز با موفقیت ثبت شد.\n"
                +str(order["amount_diamonds"])+" الماس به موجودی‌ات اضافه شد.",
                reply_markup=HOME
            )
        except Exception:
            await conn.rollback()
            log.exception("Stars payment fulfillment failed for user %s", tg)
            await message.reply_text("پرداخت دریافت شد، اما ثبت شارژ با خطا روبه‌رو شد. رسید پرداختت محفوظ است؛ با پشتیبانی تماس بگیر.")


async def add_diamonds(tg, amount, kind, reference_key, note=""):
    if amount <= 0:
        raise ValueError("مقدار الماس باید مثبت باشد.")
    p = await db()
    async with p.raw.acquire() as conn:
        await conn.begin()
        try:
            async with conn.cursor() as cur:
                await cur.execute(
                    "INSERT IGNORE INTO diamond_transactions(user_id,amount,kind,reference_key,note) VALUES(%s,%s,%s,%s,%s)",
                    (tg, amount, kind, reference_key, note[:500])
                )
                inserted = cur.rowcount == 1
                if inserted:
                    await cur.execute("UPDATE users SET diamonds=diamonds+%s WHERE tg_id=%s", (amount, tg))
            await conn.commit()
            return inserted
        except Exception:
            await conn.rollback()
            raise


async def apply_referral(new_user_id, referral_token):
    if not referral_token:
        return False
    p = await db()
    async with p.raw.acquire() as conn:
        await conn.begin()
        try:
            async with conn.cursor(DictCursor) as cur:
                await cur.execute("SELECT tg_id FROM users WHERE referral_token=%s LIMIT 1", (referral_token,))
                ref = await cur.fetchone()
                if not ref or int(ref["tg_id"]) == int(new_user_id):
                    await conn.rollback()
                    return False
                referrer_id = int(ref["tg_id"])
                await cur.execute(
                    "INSERT IGNORE INTO diamond_referrals(referrer_id,referred_id) VALUES(%s,%s)",
                    (referrer_id, new_user_id)
                )
                if cur.rowcount != 1:
                    await conn.rollback()
                    return False
                for uid, suffix in ((referrer_id, "referrer"), (new_user_id, "referred")):
                    await cur.execute(
                        "INSERT IGNORE INTO diamond_transactions(user_id,amount,kind,reference_key,note) VALUES(%s,1,'referral',%s,'پاداش دعوت دوست')",
                        (uid, "referral:"+str(new_user_id)+":"+suffix)
                    )
                    if cur.rowcount == 1:
                        await cur.execute("UPDATE users SET diamonds=diamonds+1 WHERE tg_id=%s", (uid,))
            await conn.commit()
            return True
        except Exception:
            await conn.rollback()
            raise


async def review_diamond_topup(order_id, admin_id, approve):
    if not OWNER_ID or admin_id != OWNER_ID:
        return None
    p = await db()
    async with p.raw.acquire() as conn:
        await conn.begin()
        try:
            async with conn.cursor(DictCursor) as cur:
                await cur.execute("SELECT * FROM diamond_topups WHERE id=%s FOR UPDATE", (order_id,))
                order = await cur.fetchone()
                if not order or order["status"] != "pending":
                    await conn.rollback()
                    return None
                status = "approved" if approve else "rejected"
                await cur.execute(
                    "UPDATE diamond_topups SET status=%s,admin_id=%s,reviewed_at=NOW() WHERE id=%s AND status='pending'",
                    (status, admin_id, order_id)
                )
                if cur.rowcount != 1:
                    await conn.rollback()
                    return None
                if approve:
                    await cur.execute(
                        "INSERT IGNORE INTO diamond_transactions(user_id,amount,kind,reference_key,note) VALUES(%s,%s,'topup',%s,%s)",
                        (order["user_id"], order["amount_diamonds"], "topup:"+str(order_id), "شارژ از طریق "+order["method"])
                    )
                    if cur.rowcount == 1:
                        await cur.execute("UPDATE users SET diamonds=diamonds+%s WHERE tg_id=%s",
                                          (order["amount_diamonds"], order["user_id"]))
            await conn.commit()
            return order
        except Exception:
            await conn.rollback()
            raise


async def diamonds_menu(update, context):
    tg = update.effective_user.id
    p = await db()
    user = await p.fetchrow("SELECT diamonds,vip_until FROM users WHERE tg_id=$1", tg)
    balance = int((user or {}).get("diamonds") or 0)
    vip_active = bool(user and user.get("vip_until") and user["vip_until"] > datetime.now())
    vip_status = "\n👑 VIP: فعال تا " + vip_until_text(user["vip_until"]) if vip_active else "\n👑 VIP: غیرفعال"
    rows = [[("➕ افزایش موجودی", "diamond_add"), ("👥 دعوت از دوستان", "diamond_referral")],
            [("👑 خرید اشتراک VIP", "vip")]]
    if OWNER_ID and tg == OWNER_ID:
        rows.append([("💎 انتقال موجودی", "diamond_transfer")])
        rows.append([("👑 پنل اختصاصی مالک", "owner_panel")])
    rows.append([("🏠 منوی اصلی", "home")])
    await update.effective_message.reply_text("💎 موجودی الماس تو: "+str(balance)+vip_status,
                                               reply_markup=kb(rows))


async def diamond_add_menu(update, context):
    await update.effective_message.reply_text(
        "➕ افزایش موجودی\n\nروش پرداخت رو انتخاب کن. مبلغ بر اساس تعداد الماس محاسبه می‌شه و بعد از پرداخت، رسید برای بررسی ارسال می‌شه.",
        reply_markup=kb([[("💠 پرداخت با TON", "topup:ton")],
                         [("💳 پرداخت ریالی", "topup:rial")],
                         [("⭐ پرداخت با استارز", "topup:stars")],
                         [("❌ لغو عملیات شارژ", "topup_cancel")],
                         [("↩️ بازگشت به کیف الماس", "diamonds")],
                         [("🏠 منوی اصلی", "home")]])
    )


async def diamond_referral_menu(update, context):
    tg = update.effective_user.id
    p = await db()
    token = await p.fetchval("SELECT referral_token FROM users WHERE tg_id=$1", tg)
    link = "https://t.me/"+BOT_USERNAME+"?start=ref_"+str(token)
    await update.effective_message.reply_text(
        "👥 لینک دعوت اختصاصی تو:\n"+link+
        "\n\nبا ورود عضو جدید از لینک تو، هر دو ۱ الماس هدیه می‌گیرید. دعوت خودت یا حسابی که قبلاً عضو بوده پاداش ندارد.",
        reply_markup=kb([[("💎 بازگشت به موجودی", "diamonds")]])
    )


async def save_topup_receipt(update, context, receipt_file_id, receipt_type):
    tg = update.effective_user.id
    u = await get_user(tg)
    if not u or not (u.get("state") or "").startswith("diamond_receipt:"):
        return False
    try:
        _, method, amount_s = u["state"].split(":", 2)
        amount = int(amount_s)
    except Exception:
        await update.effective_message.reply_text("اطلاعات درخواست ناقصه؛ دوباره از بخش موجودی شروع کن.")
        return True
    if amount < 30 or method not in ("ton", "rial"):
        await update.effective_message.reply_text("درخواست معتبر نیست؛ دوباره از بخش موجودی شروع کن.")
        return True
    rial = rial_price(amount) if method == "rial" else None
    ton = ton_price(amount) if method == "ton" else None
    p = await db()
    order = await p.fetchrow(
        "INSERT INTO diamond_topups(user_id,public_id,method,amount_diamonds,amount_ton,amount_rial,receipt_file_id,receipt_type) VALUES($1,$2,$3,$4,$5,$6,$7,$8) RETURNING id",
        tg, u.get("public_id"), method, amount, ton, rial, receipt_file_id, receipt_type
    )
    await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
    await owner_archive("diamond_receipt", tg, u.get("public_id"), order["id"],
                        "شارژ الماس · روش: "+method+" · تعداد: "+str(amount)+
                        " · ریال: "+str(rial)+" · TON: "+str(ton), receipt_file_id, receipt_type, "legacy-diamond:"+str(order["id"]))
    expected = format(rial, ",")+" ریال" if method == "rial" else fmt_ton(ton)+" TON"
    await update.effective_message.reply_text(
        "رسیدت ثبت شد.\nدرخواست #"+str(order["id"])+
        "\nتعداد: "+str(amount)+" الماس\nمبلغ مورد انتظار: "+expected+
        "\nبعد از بررسی مالک نتیجه اعلام می‌شه.",
        reply_markup=HOME
    )
    caption = (
        "💎 درخواست شارژ الماس #"+str(order["id"])+"\n"+
        "روش: "+("ریالی" if method == "rial" else "TON")+"\n"+
        "کاربر عددی: "+str(tg)+"\nشناسه RAMURE: /"+str(u.get("public_id") or "—")+
        "\nتعداد: "+str(amount)+" الماس\nمبلغ محاسبه‌شده: "+expected+
        "\nوضعیت: در انتظار بررسی رسید"
    )
    if OWNER_ID:
        markup = kb([[("✅ تأیید و شارژ", "topupapprove:"+str(order["id"])),
                      ("❌ رد", "topupreject:"+str(order["id"]))]])
        if receipt_type == "photo":
            await context.bot.send_photo(OWNER_ID, receipt_file_id, caption=caption, reply_markup=markup)
        else:
            await context.bot.send_document(OWNER_ID, receipt_file_id, caption=caption, reply_markup=markup)
    return True


async def ensure_user(tg):
    p = await db()
    created = await p.execute("INSERT INTO users(tg_id,link_token,referral_token) VALUES($1,$2,$3) ON CONFLICT(tg_id) DO NOTHING",
                    tg, secrets.token_urlsafe(9), secrets.token_urlsafe(12))
    await p.execute("UPDATE users SET online_at=now(), public_id=COALESCE(public_id,$2), referral_token=COALESCE(referral_token,$3) WHERE tg_id=$1", tg, "HR"+secrets.token_hex(5).upper(), secrets.token_urlsafe(12))
    await add_diamonds(tg, 20, "welcome", "welcome:"+str(tg), "هدیه یک‌باره ورود")
    return bool(created)

async def send_home(update, text="🌙 <b>خوش برگشتی به RAMURE</b>\n\n🖤 دوباره اینجایی؛ آماده‌ای برای کشف آدم‌های جدید، گفت‌وگو و تجربه‌های تازه؟\n\n✨ از منوی اصلی، بخش موردنظرت رو انتخاب کن و ادامه بده."):
    target = update.effective_message
    await target.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=OWNER_HOME if update.effective_user and update.effective_user.id == OWNER_ID and OWNER_ID else HOME)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await sponsor_member(context.bot, update.effective_user.id):
        await show_sponsor_gate(update, context, context.args)
        return
    await start_after_sponsor(update, context, context.args)


async def start_after_sponsor(update: Update, context: ContextTypes.DEFAULT_TYPE, args=None):
    tg = update.effective_user.id
    is_new_user = await ensure_user(tg)
    await deliver_capsules(tg, context)
    if tg not in ADMIN_IDS and ADMIN_IDS:
        person = update.effective_user
        uname = f"@{person.username}" if person.username else "ندارد"
        display = " ".join(x for x in [person.first_name, person.last_name] if x) or "بدون نام"
        for admin_id in ADMIN_IDS:
            try:
                await context.bot.send_message(admin_id, f"🟢 کاربر جدید/فعال ربات را استارت کرد.\\nنام تلگرامی: {esc(display)}\\nآیدی عددی: <code>{tg}</code>\\nیوزرنیم: {esc(uname)}", parse_mode=ParseMode.HTML)
            except Exception:
                log.warning("Could not notify admin %s about /start", admin_id)
    args = list(args or [])
    if args:
        token = args[0]
        if token.startswith("ref_") and is_new_user:
            await apply_referral(tg, token[4:])
        p = await db()
        owner = await p.fetchrow("SELECT tg_id,alias FROM users WHERE link_token=$1 AND hidden=false", token)
        if owner and owner["tg_id"] != tg:
            blocked = await p.fetchval("SELECT EXISTS(SELECT 1 FROM blocks WHERE (blocker=$1 AND blocked=$2) OR (blocker=$2 AND blocked=$1))", tg, owner["tg_id"])
            if blocked:
                await update.effective_message.reply_text("امکان ارسال پیام به این کاربر وجود نداره.")
                return
            await p.execute("UPDATE users SET state='anon_message',state_data=$2 WHERE tg_id=$1", tg, str(owner["tg_id"]))
            await update.effective_message.reply_text("پیامت رو بنویس؛ هویت تلگرامی تو برای صاحب لینک نمایش داده نمی‌شه. ارسال آیدی و لینک در پیام‌ها مجاز نیست.")
            return
    u = await get_user(tg)
    if not u["alias"]:
        await update.effective_message.reply_text("🌙 <b>به RAMURE خوش اومدی</b>\n\n🖤 اینجا فضایی برای آشنایی، گفت‌وگو و سرگرمیه؛ جایی برای شناخت آدم‌ها فراتر از اسم و ظاهر.\n\n🛡 <b>حریم خصوصی</b>\nبرای ارتباط لازم نیست آیدی یا اطلاعات شخصی تلگرامت رو در اختیار دیگران بذاری.\n\n✨ <b>شروع پروفایل</b>\nبرای شروع، یک اسم مستعار انتخاب کن.", parse_mode=ParseMode.HTML)
        p = await db()
        await p.execute("UPDATE users SET state='set_alias' WHERE tg_id=$1", tg)
        return
    await send_home(update)

async def profile_text(tg):
    u = await get_user(tg)
    if not u or not u["alias"]:
        return "هنوز پروفایلت کامل نیست."
    return (f"👤 <b>{esc(u['alias'])}</b>\n"
            f"🆔 شناسه RAMURE: <code>/{esc(u.get('public_id') or 'در حال ساخت')}</code>\n"
            f"🎂 سن: {u['age'] or 'ثبت نشده'}\n"
            f"📍 شهر: {esc(u['city'] or 'ثبت نشده')}\n"
            f"📝 درباره من: {esc(u['bio'] or '—')}\n"
            f"✨ علایق: {esc(u['interests'] or '—')}\n"
            f"👥 جنسیت: {esc(u['gender'] or 'نمایش داده نمی‌شود')}\n"
            f"✨ وضعیت: {esc(u.get('status_text') or '—')}\n"
            f"🎭 شخصیت: {esc(u.get('personality') or 'هنوز انجام ندادی')}\n"
            f"🏅 امتیاز: {u.get('points') or 0}\n"
            f"🏅 نشان: {'☑️ تأییدشده' if u.get('verified') else '🌱 عضو RAMURE'}")
async def resolve_user_ref(value):
    """Resolve a public RAMURE ID; numeric IDs remain supported for old buttons."""
    value = str(value or "").strip().lstrip("@/").strip()
    if value.isdigit():
        return await get_user(int(value))
    if not re.fullmatch(r"(?i)HR[A-Z0-9]{4,14}", value):
        return None
    p = await db()
    return await p.fetchrow("SELECT * FROM users WHERE UPPER(public_id)=UPPER($1)", value)


async def send_profile_card(bot, chat_id, viewer_id, person):
    if not person or not person.get("alias"):
        await bot.send_message(chat_id, "این آیدی پیدا نشد یا پروفایل در دسترس نیست.")
        return
    target = person["tg_id"]
    p = await db()
    blocked = await p.fetchval("SELECT EXISTS(SELECT 1 FROM blocks WHERE (blocker=$1 AND blocked=$2) OR (blocker=$2 AND blocked=$1))", viewer_id, target)
    friends = await p.fetchval("SELECT EXISTS(SELECT 1 FROM friends WHERE (user1=$1 AND user2=$2) OR (user1=$2 AND user2=$1))", viewer_id, target)
    if target == viewer_id or person["hidden"] or blocked or (person.get("profile_scope") == "friends" and not friends):
        await bot.send_message(chat_id, "این پروفایل در دسترس نیست.")
        return
    await p.execute("INSERT INTO profile_views(viewer,viewed) VALUES($1,$2)", viewer_id, target)
    likes = await p.fetchval("SELECT COUNT(*) FROM likes WHERE liked=$1", target)
    caption = await profile_text(target) + f"\n❤️ لایک‌ها: {likes}"
    public_id = person.get("public_id") or ""
    markup = kb([
        [("✉️ دایرکت", f"dm:{public_id}"), ("❤️ لایک", f"like:{public_id}")],
        [("💚 افزودن به دوستان", f"friendadd:{public_id}"), ("💬 درخواست چت", f"request:{public_id}")],
        [("🚩 گزارش", f"report:{public_id}"), ("🚫 بلاک", f"block:{public_id}")]
    ])
    if person.get("photo_id"):
        await bot.send_photo(chat_id=chat_id, photo=person["photo_id"], caption=caption, parse_mode=ParseMode.HTML, reply_markup=markup)
    else:
        await bot.send_message(chat_id=chat_id, text=caption, parse_mode=ParseMode.HTML, reply_markup=markup)


async def lookup_profile(update, context):
    tg = update.effective_user.id
    await set_state(tg, "profile_lookup")
    await update.effective_message.reply_text("آیدی عمومی کاربر رو وارد کن؛ مثلاً HR12AB34.", reply_markup=ReplyKeyboardRemove())


def esc(s):
    from html import escape
    return escape(str(s or ""))

async def profile(update, context):
    if not await require_sponsor(update, context):
        return
    u = await get_user(update.effective_user.id)
    if not u or not u["alias"]:
        await update.effective_message.reply_text("اول با /start پروفایلت رو بساز.")
        return
    caption = await profile_text(update.effective_user.id)
    markup = kb([[("✏️ ویرایش پروفایل","editprofile")],[("🏠 منو","home")]])
    if u.get("photo_id"):
        await context.bot.send_photo(chat_id=update.effective_chat.id, photo=u["photo_id"],
            caption=caption, parse_mode=ParseMode.HTML, reply_markup=markup)
    else:
        await update.effective_message.reply_text(caption, parse_mode=ParseMode.HTML, reply_markup=markup)

async def set_state(tg, state, data=""):
    p = await db()
    await p.execute("UPDATE users SET state=$2,state_data=$3 WHERE tg_id=$1", tg, state, data)

async def reset_section_state(tg):
    p = await db()
    await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)


async def section_description(update, context):
    section = context.user_data.get("current_section", "general")
    descriptions = {
        "anonymous": (
            "💌 <b>پیام ناشناس</b>\n\n"
            "🔗 <b>لینک اختصاصی تو</b>\n"
            "از این بخش لینک مخصوص خودت رو می‌گیری و می‌تونی اون رو با دیگران به اشتراک بذاری. "
            "هرکس از طریق لینک وارد بشه، می‌تونه بدون نمایش نام و آیدی تلگرامش برات پیام بفرسته.\n\n"
            "📥 <b>صندوق پیام</b>\n"
            "پیام‌های دریافتی اینجا نمایش داده می‌شن. می‌تونی پیام رو بخونی و در صورت تمایل، "
            "به‌صورت ناشناس پاسخ بدی.\n\n"
            "🛡 <b>حریم خصوصی</b>\n"
            "ارسال آیدی، نام کاربری تلگرام، شماره تماس و لینک در پیام‌ها مجاز نیست."
        ),
        "gram": (
            "🌐 <b>راهنمای RAMUREgram</b>\n\n"
            "🔎 <b>پیدا کردن آدم‌ها</b>\n"
            "می‌تونی کاربران آنلاین، افراد نزدیک، هم‌سن‌ها، دخترها یا پسرها و همشهری‌هات رو پیدا کنی. "
            "نتایج بر اساس فیلتر انتخابی نمایش داده می‌شن.\n\n"
            "👤 <b>پروفایل و ارتباط</b>\n"
            "با باز کردن پروفایل هر کاربر می‌تونی اطلاعات نمایشی، علایق و شناسه RAMURE اون رو ببینی؛ "
            "بعدش امکان لایک، افزودن به دوستان، ارسال دایرکت یا درخواست چت رو داری.\n\n"
            "💬 <b>چت و درخواست‌ها</b>\n"
            "درخواست‌های چت و دوستی از بخش مربوط به خودشون قابل بررسی هستن. "
            "با پذیرفتن درخواست چت، گفت‌وگوی ناشناس شروع می‌شه و هر دو نفر می‌تونن هر زمان مکالمه رو قطع کنن.\n\n"
            "✉️ <b>دایرکت و دوستان</b>\n"
            "پیام‌های مستقیم در صندوق دایرکت ذخیره می‌شن. فهرست دوستان و درخواست‌های دوستی رو هم "
            "می‌تونی جداگانه مدیریت کنی.\n\n"
            "📜 <b>تاریخچه چت</b>\n"
            "پیام‌های ذخیره‌شده‌ی گفت‌وگوهای قبلی رو از این قسمت ببین. پیام‌هایی که حالت محوشونده دارن "
            "در تاریخچه نگهداری نمی‌شن.\n\n"
            "🎲 <b>چت تصادفی</b>\n"
            "وارد صف شو تا RAMURE یک هم‌صحبت برات پیدا کنه. بعد از اتصال، دکمه «🛑 قطع مکالمه» "
            "برای پایان‌دادن به گفت‌وگو در دسترسته.\n\n"
            "❓ <b>سؤال روز و شروع مکالمه</b>\n"
            "به سؤال روز جواب بده یا از پیشنهادهای شروع مکالمه برای بازکردن سر صحبت استفاده کن. "
            "اگر چت فعالی داشته باشی، پاسخ سؤال روز می‌تونه به‌صورت ناشناس برای هم‌صحبتت فرستاده بشه.\n\n"
            "📝 <b>دیوار اجتماعی و رازخانه</b>\n"
            "در دیوار اجتماعی می‌تونی جمله، موسیقی و محتوای اتاق‌های موضوعی رو ببینی یا منتشر کنی. "
            "در رازخانه هم اعتراف‌ها به‌صورت ناشناس نمایش داده می‌شن.\n\n"
            "🎭 <b>بازی‌ها و سازگاری</b>\n"
            "بازی حقیقت و جرئت، حدس بزن کیه، آزمون شخصیت و سنجش سازگاری برای سرگرمی و آشنایی بیشتر طراحی شدن.\n\n"
            "🏆 <b>امتیازها و مأموریت‌ها</b>\n"
            "با فعالیت در بخش‌های مختلف امتیاز می‌گیری و می‌تونی وضعیتت رو در جدول امتیازها و مأموریت‌های روزانه ببینی.\n\n"
            "🕵️ <b>ردپای پروفایل</b>\n"
            "تعداد بازدیدها و پسندهای پروفایلت رو می‌بینی؛ هویت بازدیدکننده‌ها نمایش داده نمی‌شه.\n\n"
            "⏳ <b>پیام محوشونده</b>\n"
            "برای چت فعال، زمان ماندگاری پیام‌ها رو انتخاب کن. پیام‌ها بعد از زمان تعیین‌شده حذف می‌شن "
            "و در تاریخچه ذخیره نمی‌شن.\n\n"
            "🕰 <b>نامه آینده</b>\n"
            "برای خودت نامه بنویس و زمان تحویلش رو انتخاب کن. نامه در موعد مقرر، هنگام بازگشتت به RAMURE "
            "بهت نمایش داده می‌شه.\n\n"
            "💎 <b>هزینه استفاده</b>\n"
            "جست‌وجو رایگانه؛ ارسال درخواست چت و دایرکت هرکدوم ۱ الماس هزینه دارن. "
            "دارندگان VIP در مدت اعتبار اشتراک از کسر الماس معاف هستن.\n\n"
            "🛡 <b>قوانین ارتباط</b>\n"
            "برای حفظ حریم خصوصی، ردوبدل‌کردن آیدی، نام کاربری تلگرام، شماره تماس و لینک در پیام‌ها و پروفایل‌ها مجاز نیست."
        ),
        "profile": (
            "👤 <b>راهنمای پروفایل</b>\n\n"
            "🪪 <b>مشخصات شخصی</b>\n"
            "اسم مستعار، سن، شهر و اطلاعاتی رو که دوست داری دیگران ببینن ثبت یا ویرایش کن.\n\n"
            "📝 <b>معرفی و علایق</b>\n"
            "متن معرفی، علایق و وضعیت کوتاهت رو بنویس تا دیگران شناخت بهتری ازت پیدا کنن.\n\n"
            "📷 <b>تصویر پروفایل</b>\n"
            "می‌تونی برای پروفایلت عکس انتخاب کنی یا هر زمان خواستی اون رو تغییر بدی.\n\n"
            "🆔 <b>شناسه RAMURE</b>\n"
            "شناسه عمومی تو با علامت / نمایش داده می‌شه؛ مثل <code>/HR12AB34</code>. "
            "برای حفظ حریم خصوصی، آیدی تلگرام و لینک شخصی در پروفایل نمایش داده نمی‌شن.\n\n"
            "✏️ <b>ویرایش اطلاعات</b>\n"
            "از گزینه ویرایش پروفایل، هر بخش رو جداگانه تغییر بده. فقط اطلاعاتی رو ثبت کن که با نمایش اون‌ها راحتی."
        ),
        "settings": (
            "⚙️ <b>راهنمای تنظیمات و حریم خصوصی</b>\n\n"
            "👁 <b>نمایش پروفایل</b>\n"
            "مشخص کن چه کسانی اجازه دیدن پروفایلت رو داشته باشن؛ همه کاربران یا فقط دوستانت.\n\n"
            "🙈 <b>مخفی‌کردن پروفایل</b>\n"
            "در صورت نیاز، پروفایلت رو از دسترس جست‌وجو و نمایش عمومی خارج کن و هر زمان خواستی دوباره فعالش کن.\n\n"
            "📍 <b>موقعیت مکانی</b>\n"
            "موقعیت ذخیره‌شده رو پاک کن. موقعیت دقیق تو به کاربران دیگه نمایش داده نمی‌شه.\n\n"
            "🚫 <b>فهرست بلاک</b>\n"
            "کاربرانی رو که مسدود کردی ببین و در صورت تمایل، محدودیتشون رو بردار.\n\n"
            "🗑 <b>حذف حساب</b>\n"
            "حذف حساب و اطلاعات مرتبط برگشت‌پذیر نیست؛ قبل از تأیید، پیام هشدار رو با دقت بخون."
        ),
        "support": (
            "🎫 <b>راهنمای پشتیبانی</b>\n\n"
            "💬 <b>ثبت درخواست</b>\n"
            "اگر با مشکلی روبه‌رو شدی، سؤال یا پیشنهادی داری، از همین بخش یک پیام برای پشتیبانی بفرست.\n\n"
            "📨 <b>پیگیری تیکت</b>\n"
            "پیام‌ها و پاسخ‌های مربوط به هر درخواست در همان گفت‌وگوی پشتیبانی نگهداری می‌شن. "
            "برای ادامه پیگیری، وارد تیکت مربوطه شو.\n\n"
            "🔐 <b>حفظ حریم خصوصی</b>\n"
            "اطلاعات شناسایی حساب فقط برای بررسی داخلی مدیران استفاده می‌شه و هویت مدیر هنگام پاسخ‌گویی نمایش داده نمی‌شه."
        ),
        "diamonds": (
            "💎 <b>راهنمای موجودی و الماس</b>\n\n"
            "💰 <b>موجودی حساب</b>\n"
            "تعداد الماس‌های فعلی حسابت رو از همین بخش مشاهده کن.\n\n"
            "➕ <b>افزایش موجودی</b>\n"
            "تعداد الماس موردنظرت رو انتخاب کن و روش پرداخت رو مشخص کن. پرداخت می‌تونه از طریق ریال، "
            "TON یا Telegram Stars انجام بشه.\n\n"
            "🧾 <b>ثبت رسید</b>\n"
            "برای پرداخت ریالی و TON، رسید رو ارسال کن. شارژ بعد از بررسی و تأیید مالک به موجودی اضافه می‌شه. "
            "پرداخت Stars پس از تأیید تلگرام به‌صورت خودکار ثبت می‌شه.\n\n"
            "👥 <b>دعوت از دوستان</b>\n"
            "لینک دعوت اختصاصی خودت رو بفرست. با ورود عضو جدید از طریق لینک، طبق قوانین دعوت به تو و دوستت "
            "الماس هدیه داده می‌شه.\n\n"
            "👑 <b>اشتراک RAMURE VIP</b>\n"
            "با خرید اشتراک ۱، ۳، ۶، ۱۰ یا ۱۲ ماهه، در مدت اعتبار VIP از قابلیت‌های الماسی بدون کسر الماس استفاده کن.\n\n"
            "✨ <b>قابلیت‌های دارای هزینه</b>\n"
            "جست‌وجوی کاربران رایگانه؛ ارسال درخواست چت و ارسال دایرکت هرکدوم ۱ الماس هزینه دارن. "
            "دارندگان VIP در مدت اعتبار اشتراک از این کسرها معاف هستن."
        ),
    }
    description = descriptions.get(section)
    if not description:
        return
    await update.effective_message.reply_text(
        description,
        parse_mode=ParseMode.HTML,
        reply_markup=SECTION_HOME
    )

async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    tg = update.effective_user.id
    if not await require_sponsor(update, context):
        context.user_data["skip_relay"] = True
        return
    await ensure_user(tg)
    await deliver_capsules(tg, context)
    u = await get_user(tg)
    state = u["state"]
    context.user_data["skip_relay"] = bool(state)
    value = (update.message.text or "").strip()
    if not value:
        return
    if context.user_data.pop("skip_broadcast_capture", False):
        return
    if state == "owner_broadcast_time" and tg == OWNER_ID and OWNER_ID:
        if value in ("لغو","انصراف"):
            await reset_section_state(tg)
            await update.message.reply_text("زمان‌بندی لغو شد.",reply_markup=HOME); return
        try:
            from zoneinfo import ZoneInfo
            local_dt=datetime.strptime(value,"%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo("Asia/Tehran"))
            epoch=int(local_dt.timestamp())
            if epoch <= int(datetime.now(timezone.utc).timestamp()): raise ValueError("past")
        except Exception:
            await update.message.reply_text("فرمت زمان اشتباهه یا زمان گذشته. نمونه: 1405-10-12 18:30"); return
        job_id=int(u.get("state_data") or 0)
        p = await db()
        await p.execute("UPDATE owner_broadcasts SET scheduled_at=$2,status='scheduled' WHERE id=$1 AND status='scheduled'",job_id,epoch)
        await reset_section_state(tg)
        await update.message.reply_text("⏰ زمان ارسال برای "+local_dt.strftime("%Y-%m-%d %H:%M")+" به وقت ایران تنظیم شد.",reply_markup=HOME)
        return
    if value in ("🛑 قطع مکالمه", "🛑 قطع گفتگو"):
        await reset_section_state(tg)
        context.user_data["skip_relay"] = True
        await end_chat(update, context)
        return
    if tg != OWNER_ID and (state in CONTACT_BLOCK_STATES or state.startswith("social_") or state.startswith("reply_inbox:") or state.startswith("capsule_write:")) and contains_external_contact(value):
        context.user_data["skip_relay"] = True
        await update.message.reply_text("🚫 ارسال آیدی، نام کاربری تلگرام، شماره تماس یا لینک در این بخش مجاز نیست. متن رو بدون اطلاعات تماس بفرست.")
        return
    section_by_button = {
        "💌 پیام ناشناس": "anonymous", "🌐 RAMUREgram": "gram",
        "👤 پروفایل من": "profile", "⚙️ تنظیمات": "settings",
        "🎫 پشتیبانی": "support", "💎 موجودی": "diamonds",
        "🔎 پیدا کردن آدم‌ها": "gram"
    }
    if value in section_by_button:
        context.user_data["current_section"] = section_by_button[value]
    if value == "👑 پنل مالک":
        context.user_data["skip_relay"] = True
        if tg == OWNER_ID and OWNER_ID:
            await owner_panel(update, context)
        else:
            await update.message.reply_text("این گزینه در دسترس نیست.", reply_markup=HOME)
        return
    if value == "🏠 منوی اصلی":
        await reset_section_state(tg)
        context.user_data["current_section"] = "general"
        context.user_data["skip_relay"] = True
        await send_home(update)
        return
    if value == "ℹ️ توضیحات":
        context.user_data["skip_relay"] = True
        await section_description(update, context)
        return
    # A pending owner-transfer prompt must not hijack unrelated menu messages.
    if state in ("owner_transfer_public", "owner_transfer_amount") and value in {
        "💌 پیام ناشناس", "🌐 RAMUREgram", "👤 پروفایل من", "⚙️ تنظیمات",
        "🎫 پشتیبانی", "💎 موجودی", "🔎 پیدا کردن آدم‌ها"
    }:
        await reset_section_state(tg)
        state = ""
        context.user_data["skip_relay"] = False
    if not state:
        menu = {
            "👤 پروفایل من": profile, "🔎 پیدا کردن آدم‌ها": discover,
            "🆔 جستجوی آیدی": lookup_profile, "💌 درخواست‌های چت": requests_menu,
            "📥 صندوق پیام": inbox_menu, "🔗 لینک ناشناس من": mylink,
            "⚙️ تنظیمات": settings, "👥 دوستان": friends_menu,
            "💚 درخواست‌های دوستی": friend_requests_menu, "📜 تاریخچه چت": history_menu,
            "🎲 چت تصادفی": random_chat, "❓ سؤال روز": daily_question,
            "💡 شروع مکالمه": conversation_starter, "🖤 رازخانه": confession_board,
            "📝 دیوار اجتماعی": social_hub, "🎭 بازی‌ها": games_hub,
            "🏆 امتیازها": leaderboard, "🕵️ ردپا": footprint,
            "💞 سازگاری": compatibility_start, "🕰 نامه آینده": capsule_start,
            "⏳ پیام محوشونده": disappearing_menu, "💎 موجودی": diamonds_menu,
            "🛑 قطع گفتگو": end_chat
        }
        if value == "🌐 RAMUREgram":
            context.user_data["current_section"] = "gram"
            context.user_data["skip_relay"] = True
            await update.effective_message.reply_text(
                "🌐 <b>RAMUREgram</b>\n\n🔎 <b>کشف و آشنایی</b>\nافراد آنلاین، نزدیک و همشهری‌هات رو پیدا کن.\n\n💬 <b>ارتباط</b>\nپروفایل‌ها رو ببین، دایرکت یا درخواست چت بفرست و دوستانت رو مدیریت کن.\n\n🎭 <b>سرگرمی</b>\nاز سؤال روز، چت تصادفی، بازی‌ها، دیوار اجتماعی و بقیه قابلیت‌ها استفاده کن.\n\nبرای توضیح کامل هر بخش، دکمه «ℹ️ توضیحات» رو بزن.",
                reply_markup=RAMUREGRAM_MENU
            )
            await update.effective_message.reply_text("راهنمای این بخش و بازگشت به صفحه اول:", reply_markup=SECTION_HOME)
            return
        if value == "💌 پیام ناشناس":
            context.user_data["current_section"] = "anonymous"
            context.user_data["skip_relay"] = True
            await mylink(update, context)
            await update.effective_message.reply_text("راهنمای این بخش و بازگشت به صفحه اول:", reply_markup=SECTION_HOME)
            return
        if value == "🎫 پشتیبانی":
            context.user_data["current_section"] = "support"
            context.user_data["skip_relay"] = True
            await support_menu(update, context)
            await update.effective_message.reply_text("راهنمای این بخش و بازگشت به صفحه اول:", reply_markup=SECTION_HOME)
            return
        if value in menu:
            sections = {
                "👤 پروفایل من": "profile", "⚙️ تنظیمات": "settings",
                "💎 موجودی": "diamonds", "🔎 پیدا کردن آدم‌ها": "gram",
                "🆔 جستجوی آیدی": "gram", "💌 درخواست‌های چت": "gram",
                "📥 صندوق پیام": "anonymous", "🔗 لینک ناشناس من": "anonymous",
                "👥 دوستان": "gram", "💚 درخواست‌های دوستی": "gram",
                "📜 تاریخچه چت": "gram", "🎲 چت تصادفی": "gram",
                "❓ سؤال روز": "gram", "💡 شروع مکالمه": "gram",
                "🖤 رازخانه": "gram", "📝 دیوار اجتماعی": "gram",
                "🎭 بازی‌ها": "gram", "🏆 امتیازها": "gram",
                "🕵️ ردپا": "profile", "💞 سازگاری": "gram",
                "🕰 نامه آینده": "gram", "⏳ پیام محوشونده": "gram"
            }
            context.user_data["current_section"] = sections.get(value, "general")
            context.user_data["skip_relay"] = True
            await menu[value](update, context)
            await update.effective_message.reply_text("راهنمای این بخش و بازگشت به صفحه اول:", reply_markup=SECTION_HOME)
            return
        if value == "🛑 قطع مکالمه":
            context.user_data["skip_relay"] = True
            await end_chat(update, context)
            return
    p = await db()
    if value.strip().lower() in ("لغو", "انصراف", "/cancel") and state.startswith(("diamond_amount_", "diamond_receipt:")):
        await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
        await update.message.reply_text("❌ عملیات شارژ لغو شد؛ هیچ مبلغ یا الماسی ثبت نشد.", reply_markup=HOME)
        return
    if state == "diamond_amount_stars":
        if not value.isdigit() or int(value) < 30:
            await update.message.reply_text("تعداد باید عدد صحیح و حداقل ۳۰ الماس باشه.")
            return
        amount = int(value)
        payload = "ramure-stars-"+secrets.token_urlsafe(24)
        await p.execute(
            "INSERT INTO telegram_star_topups(user_id,payload,amount_diamonds,amount_stars) VALUES($1,$2,$3,$4)",
            tg, payload, amount, amount
        )
        await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
        try:
            await context.bot.send_invoice(
                chat_id=tg,
                title="شارژ الماس RAMURE",
                description=str(amount)+" الماس برای موجودی RAMURE",
                payload=payload,
                provider_token="",
                currency="XTR",
                prices=[LabeledPrice(label=str(amount)+" الماس", amount=amount)]
            )
        except Exception:
            log.exception("Could not create Telegram Stars invoice for user %s", tg)
            await p.execute("UPDATE telegram_star_topups SET status='failed' WHERE payload=$1 AND status='pending'", payload)
            await update.message.reply_text("ساخت فاکتور استارز ناموفق بود؛ کمی بعد دوباره تلاش کن.", reply_markup=HOME)
    elif state in ("diamond_amount_ton", "diamond_amount_rial"):
        if not value.isdigit() or int(value) < 30 :
            await update.message.reply_text("تعداد باید عدد صحیح و حداقل ۳۰ الماس باشه.")
            return
        amount = int(value)
        method = "ton" if state.endswith("_ton") else "rial"
        await p.execute("UPDATE users SET state=$2,state_data='' WHERE tg_id=$1", tg, "diamond_receipt:"+method+":"+str(amount))
        expected = format(rial_price(amount), ",")+" ریال" if method == "rial" else fmt_ton(ton_price(amount))+" TON"
        if method == "rial":
            destination = "شماره کارت: "+(RIAL_CARD_NUMBER or "در تنظیمات هاست ثبت نشده")+"\nبه نام: "+(RIAL_CARD_HOLDER or "—")
        else:
            destination = "آدرس کیف پول TON:\n"+(TON_WALLET_ADDRESS or "در تنظیمات هاست ثبت نشده")
        await update.message.reply_text(
            "💎 تعداد: "+str(amount)+" الماس\nمبلغ دقیق: "+expected+"\n\n"+destination+
            "\n\nبعد از پرداخت، تصویر یا فایل رسید رو همین‌جا بفرست.",
            reply_markup=kb([[("❌ لغو درخواست شارژ", "topup_cancel")]])
        )
    elif state in ("owner_post_text", "owner_post_buttons"):
        if tg != OWNER_ID or not OWNER_ID:
            await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
            await update.message.reply_text("دسترسی مالک لازم است.", reply_markup=HOME)
            return
        if value.strip().lower() in ("/cancel", "لغو", "انصراف"):
            await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
            await update.message.reply_text("ساخت پست لغو شد.", reply_markup=HOME)
            return
        if state == "owner_post_text":
            if not value.strip() or len(value) > 4096:
                await update.message.reply_text("متن پست باید بین ۱ تا ۴۰۹۶ کاراکتر باشه.")
                return
            await p.execute("UPDATE users SET state='owner_post_buttons',state_data=$2 WHERE tg_id=$1", tg, value.strip())
            await update.message.reply_text("حالا دکمه‌های شیشه‌ای رو وارد کن؛ هر دکمه در یک خط با این قالب:\nعنوان دکمه | https://t.me/RAMUREBOT?start=discover\n\nبرای چند دکمه، هرکدوم رو در یک خط بنویس. حداکثر ۸ دکمه.\nاگر دکمه نمی‌خوای بنویس: بدون دکمه\nبرای لغو: «لغو»")
            return
        post_text = (u.get("state_data") or "").strip()
        buttons = []
        if value.strip().lower() not in ("بدون دکمه", "بدون دکمه.", "no buttons"):
            for raw_line in value.splitlines():
                if not raw_line.strip():
                    continue
                title, sep, url = raw_line.partition("|")
                title, url = title.strip(), url.strip()
                if not sep or not title or len(title) > 64 or not re.match(r"^https?://", url, re.I):
                    await update.message.reply_text("قالب یکی از دکمه‌ها اشتباهه. هر خط باید به شکل «عنوان دکمه | https://... » باشه. دوباره بفرست یا «بدون دکمه» رو وارد کن.")
                    return
                buttons.append(InlineKeyboardButton(title, url=url))
                if len(buttons) > 8:
                    await update.message.reply_text("حداکثر ۸ دکمه می‌تونی برای هر پست بذاری.")
                    return
        markup = InlineKeyboardMarkup([[button] for button in buttons]) if buttons else None
        try:
            sent = await context.bot.send_message(chat_id=SPONSOR_CHANNEL, text=post_text, reply_markup=markup)
        except Exception:
            log.exception("Owner channel post publish failed")
            await update.message.reply_text("انتشار پست ناموفق بود. مطمئن شو ربات در کانال RAMURE ادمین و مجاز به ارسال پیامه؛ بعد دوباره تلاش کن.", reply_markup=kb([[("↩️ پنل مالک","owner_panel")]]))
            return
        await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
        await update.message.reply_text("✅ پست با موفقیت در کانال RAMURE منتشر شد.\nشناسه پیام: "+str(sent.message_id), reply_markup=kb([[("↩️ پنل مالک","owner_panel")]]))
    elif state == "owner_transfer_public":
        if tg != OWNER_ID:
            await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
            await update.message.reply_text("دسترسی مالک لازم است.", reply_markup=HOME)
            return
        target = await resolve_user_ref(value)
        if not target:
            await update.message.reply_text("شناسه حروفی RAMURE یا آیدی عددی تلگرام کاربر رو وارد کن.")
            return
        await p.execute("UPDATE users SET state='owner_transfer_amount',state_data=$2 WHERE tg_id=$1", tg, str(target["tg_id"]))
        await update.message.reply_text("کاربر انتخاب شد.\nآیدی عددی: "+str(target["tg_id"])+"\nشناسه RAMURE: /"+str(target.get("public_id") or "—")+"\nحالا تعداد الماس رو وارد کن.")
    elif state == "owner_transfer_amount":
        if tg != OWNER_ID:
            await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
            await update.message.reply_text("دسترسی مالک لازم است.", reply_markup=HOME)
            return
        if not value.isdigit() or int(value) < 1:
            await update.message.reply_text("تعداد باید عدد صحیح و بیشتر از صفر باشه.")
            return
        try:
            target_id = int(u["state_data"])
        except (TypeError, ValueError):
            await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
            await update.message.reply_text("انتخاب کاربر معتبر نیست؛ انتقال رو از اول شروع کن.", reply_markup=HOME)
            return
        amount = int(value)
        target = await get_user(target_id)
        if not target:
            await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
            await update.message.reply_text("این کاربر دیگه وجود نداره؛ انتقال لغو شد.", reply_markup=HOME)
            return
        current_balance = int(target.get("diamonds") or 0)
        if amount > 9223372036854775807 - current_balance:
            await update.message.reply_text("این مقدار از ظرفیت موجودی دیتابیس بیشتره. مقدار کمتری وارد کن.")
            return
        await p.execute("UPDATE users SET state='owner_transfer_confirm',state_data=$2 WHERE tg_id=$1",
                        tg, str(target_id)+":"+str(amount))
        await update.message.reply_text(
            "🔎 تأیید انتقال موجودی\n\nگیرنده: /"+str(target.get("public_id") or "—")+
            "\nآیدی عددی: "+str(target_id)+"\nمقدار انتقال: "+str(amount)+" الماس\n\nانتقال انجام بشه؟",
            reply_markup=kb([[("✅ انتقال","owner_transfer_confirm")],[("لغو","owner_transfer_cancel")]])
        )
    elif state == "set_alias":
        if len(value) > 30:
            await update.message.reply_text("اسم مستعار حداکثر ۳۰ کاراکتر باشه.")
            return
        await p.execute("UPDATE users SET alias=$2,state='set_age' WHERE tg_id=$1", tg, value)
        await update.message.reply_text("چند سالته؟ از دکمه‌های پایین انتخاب کن (۱ تا ۹۹).", reply_markup=AGE_KB)
    elif state == "set_age":
        if not value.isdigit() or not 1 <= int(value) <= 99:
            await update.message.reply_text("سن رو با دکمه‌های ۱ تا ۹۹ انتخاب کن.", reply_markup=AGE_KB)
            return
        await p.execute("UPDATE users SET age=$2,state='set_city' WHERE tg_id=$1", tg, int(value))
        await update.message.reply_text("اسم شهرت رو بنویس؛ اگر نمی‌خوای ثبت کنی، «رد» رو بفرست.", reply_markup=ReplyKeyboardRemove())
    elif state in ("set_city", "set_city_name"):
        if value == "رد":
            await p.execute("UPDATE users SET city='',state='set_gender',state_data='' WHERE tg_id=$1", tg)
        else:
            await p.execute("UPDATE users SET city=$2,state='set_gender',state_data='' WHERE tg_id=$1", tg, value[:255])
        await update.message.reply_text("جنسیتت رو انتخاب کن.", reply_markup=GENDER_KB)
    elif state == "set_gender":
        if value not in ("👩", "👨"):
            await update.message.reply_text("یکی از دو گزینه 👩 یا 👨 رو انتخاب کن.", reply_markup=GENDER_KB)
            return
        await p.execute("UPDATE users SET gender=$2,state='set_location' WHERE tg_id=$1", tg, value)
        await update.message.reply_text("برای پیدا کردن افراد نزدیک، موقعیتت رو بفرست. موقعیت دقیق به دیگران نمایش داده نمی‌شه؛ می‌تونی رد کنی.", reply_markup=LOC_KB)
    elif state == "set_location":
        if value == "رد":
            await p.execute("UPDATE users SET state='set_bio' WHERE tg_id=$1", tg)
            await update.message.reply_text("یه بیوی کوتاه بنویس یا «رد» بفرست.")
        else:
            await update.message.reply_text("از دکمه «📍 ارسال موقعیت» استفاده کن یا «رد» رو بزن.", reply_markup=LOC_KB)
    elif state == "set_bio":
        await p.execute("UPDATE users SET bio=$2,state='set_interests' WHERE tg_id=$1", tg, "" if value=="رد" else value[:250])
        await update.message.reply_text("علایقت رو با کاما جدا کن یا «رد» بفرست.")
    elif state == "set_interests":
        await p.execute("UPDATE users SET interests=$2,state='set_photo' WHERE tg_id=$1", tg, "" if value=="رد" else value[:200])
        await update.message.reply_text("اگه دوست داری عکس پروفایلت رو بفرست 📷\nبرای رد کردن این مرحله، «رد» رو بفرست.")
    elif state == "set_photo":
        if value in ("رد", "رد کردن", "بعداً"):
            await p.execute("UPDATE users SET state='' WHERE tg_id=$1", tg)
            await update.message.reply_text("پروفایلت ساخته شد 🌙", reply_markup=HOME)
        else:
            await update.message.reply_text("لطفاً عکس بفرست یا برای رد کردن، «رد» رو بنویس.")
    elif state == "edit_alias":
        await p.execute("UPDATE users SET alias=$2,state='' WHERE tg_id=$1", tg, value[:30])
        await update.message.reply_text("اسم مستعارت تغییر کرد.", reply_markup=HOME)
    elif state == "edit_location":
        if value == "رد":
            await p.execute("UPDATE users SET state='' WHERE tg_id=$1", tg)
            await update.message.reply_text("موقعیت بدون تغییر موند.", reply_markup=HOME)
        else:
            await update.message.reply_text("موقعیت رو با دکمه ارسال موقعیت بفرست یا «رد» کن.", reply_markup=LOC_KB)
    elif state == "edit_gender":
        if value not in ("👩", "👨"):
            await update.message.reply_text("یکی از گزینه‌های 👩 یا 👨 رو انتخاب کن.", reply_markup=GENDER_KB)
            return
        await p.execute("UPDATE users SET gender=$2,state='' WHERE tg_id=$1", tg, value)
        await update.message.reply_text("جنسیت به‌روزرسانی شد.", reply_markup=HOME)
    elif state in ("edit_city", "edit_city_province", "edit_city_name"):
        if value == "رد":
            await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
            await update.message.reply_text("شهر بدون تغییر موند.", reply_markup=HOME)
        else:
            await p.execute("UPDATE users SET city=$2,state='',state_data='' WHERE tg_id=$1", tg, value[:255])
            await update.message.reply_text("شهرت به‌روزرسانی شد.", reply_markup=HOME)
    elif state == "profile_lookup":
        await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
        await update.message.reply_text("جست‌وجوی پروفایل با آیدی غیرفعاله؛ از بخش «پیدا کردن آدم‌ها» استفاده کن.", reply_markup=HOME)
    elif state == "direct_message":
        target = int(u["state_data"])
        blocked = await p.fetchval("SELECT EXISTS(SELECT 1 FROM blocks WHERE (blocker=$1 AND blocked=$2) OR (blocker=$2 AND blocked=$1))", tg, target)
        await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
        if blocked:
            await update.message.reply_text("امکان ارسال پیام به این کاربر وجود نداره.", reply_markup=HOME)
        else:
            charged, vip_free = await charge_one_diamond(tg, "dm:"+secrets.token_urlsafe(18), "هزینه ارسال دایرکت در RAMUREgram")
            if not charged:
                await update.message.reply_text("برای ارسال دایرکت به ۱ الماس نیاز داری. از بخش «💎 موجودی» می‌تونی موجودی‌ات رو افزایش بدی یا VIP بخری.", reply_markup=HOME)
                return
            direct_item = await p.fetchrow("INSERT INTO inbox(owner,sender,body,kind) VALUES($1,$2,$3,'direct') RETURNING id", target, tg, value[:3000])
            await update.message.reply_text("پیامت به‌صورت مستقیم ارسال شد."+(" با اشتراک VIP الماسی کسر نشد." if vip_free else " ۱ الماس مصرف شد."), reply_markup=HOME)
            try:
                await context.bot.send_message(target, f"✉️ دایرکت جدید:\n\n{esc(value[:3000])}", parse_mode=ParseMode.HTML,
                    reply_markup=kb([[("↩️ پاسخ", "replyin:"+str(direct_item["id"]))]]))
            except Exception:
                log.warning("Could not deliver direct message to %s", target)
    elif state == "edit_status":
        await p.execute("UPDATE users SET status_text=$2,state='' WHERE tg_id=$1",tg,value[:120])
        await update.message.reply_text("وضعیتت به‌روزرسانی شد.",reply_markup=HOME)
    elif state == "edit_bio":
        await p.execute("UPDATE users SET bio=$2,state='' WHERE tg_id=$1", tg, value[:250])
        await update.message.reply_text("بیوت به‌روزرسانی شد.", reply_markup=HOME)
    elif state.startswith("capsule_write:"):
        days=max(1,min(365,int(state.split(":",1)[1])))
        await p.execute("INSERT INTO time_capsules(user_id,body,deliver_at) VALUES($1,$2,DATE_ADD(NOW(), INTERVAL $3 DAY))",tg,value[:2000],days)
        await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1",tg)
        await update.message.reply_text(f"نامه‌ات ثبت شد و حدود {days} روز دیگه، وقتی به RAMURE برگردی بهت تحویل داده می‌شه. 🕰",reply_markup=HOME)
    elif state == "compat_target":
        target=await p.fetchrow("SELECT * FROM users WHERE UPPER(public_id)=UPPER($1) AND alias IS NOT NULL AND hidden=0",value.strip().lstrip("@/")[:16])
        await p.execute("UPDATE users SET state='' WHERE tg_id=$1",tg)
        if target and await p.fetchval("SELECT EXISTS(SELECT 1 FROM blocks WHERE (blocker=$1 AND blocked=$2) OR (blocker=$2 AND blocked=$1))",tg,target["tg_id"]): target=None
        if not target or target["tg_id"]==tg:
            await update.message.reply_text("شناسه پیدا نشد؛ شناسه عمومی مثل HR12AB34 رو وارد کن.",reply_markup=HOME)
        else:
            me=await get_user(tg)
            mine={x.strip().casefold() for x in (me.get("interests") or "").split(",") if x.strip()}
            theirs={x.strip().casefold() for x in (target.get("interests") or "").split(",") if x.strip()}
            shared=sorted(mine & theirs)
            score=min(90,30+min(50,len(shared)*15)+(20 if me.get("city") and me.get("city")==target.get("city") else 0))
            await update.message.reply_text(f"💞 سازگاری با {esc(target['alias'])}: {score}%\nعلایق مشترک: {esc(', '.join(shared) if shared else 'هنوز مورد مشترکی ثبت نشده')}\nاین فقط یک بازی سرگرمی بر اساس اطلاعات پروفایله.",parse_mode=ParseMode.HTML,reply_markup=HOME)
    elif state.startswith("social_"):
        category=state[7:]
        if category not in ("confession","quote","music","room:film","room:music","room:psychology","room:free"):
            await p.execute("UPDATE users SET state='' WHERE tg_id=$1",tg)
            await update.message.reply_text("این بخش معتبر نیست.",reply_markup=HOME)
        else:
            await p.execute("INSERT INTO social_posts(author,category,body) VALUES($1,$2,$3)",tg,category,value[:1000])
            await p.execute("UPDATE users SET points=points+2,state='' WHERE tg_id=$1",tg)
            await update.message.reply_text("منتشر شد! ۲ امتیاز گرفتی. ✨",reply_markup=HOME)
    elif state == "daily_answer":
        await p.execute("INSERT INTO daily_answers(user_id,question_day,answer) VALUES($1,CURDATE(),$2) ON DUPLICATE KEY UPDATE answer=VALUES(answer)", tg, value[:700])
        await p.execute("UPDATE users SET state='' WHERE tg_id=$1", tg)
        chat = await p.fetchrow("SELECT * FROM chats WHERE active=true AND (user1=$1 OR user2=$1) ORDER BY id DESC LIMIT 1", tg)
        await update.message.reply_text("جوابت برای سؤال امروز ثبت شد 🌙", reply_markup=HOME)
        if chat:
            other = chat["user2"] if chat["user1"] == tg else chat["user1"]
            try: await context.bot.send_message(other, f"❓ جواب ناشناس هم‌صحبتت به سؤال امروز:\n{esc(value[:700])}", parse_mode=ParseMode.HTML)
            except Exception: pass
    elif state == "edit_interests":
        await p.execute("UPDATE users SET interests=$2,state='' WHERE tg_id=$1", tg, value[:200])
        await update.message.reply_text("علایقت به‌روزرسانی شد.", reply_markup=HOME)
    elif state == "anon_message":
        owner = int(u["state_data"])
        blocked = await p.fetchval("SELECT EXISTS(SELECT 1 FROM blocks WHERE (blocker=$1 AND blocked=$2) OR (blocker=$2 AND blocked=$1))", tg, owner)
        if blocked:
            await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
            await update.message.reply_text("امکان ارسال پیام وجود نداره.", reply_markup=HOME)
            return
        rec = await p.fetchrow("INSERT INTO inbox(owner,sender,body) VALUES($1,$2,$3) RETURNING id", owner, tg, value[:3000])
        await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
        await update.message.reply_text("پیامت ناشناس فرستاده شد. 🌙", reply_markup=HOME)
        owner_u = await get_user(owner)
        try:
            await context.bot.send_message(owner, f"💌 پیام ناشناس جدید برای تو:\n\n{esc(value[:3000])}",
                parse_mode=ParseMode.HTML, reply_markup=kb([[("↩️ پاسخ دادن",f"replyin:{rec['id']}"),("🚫 بلاک فرستنده",f"blockin:{rec['id']}")]]))
        except Exception:
            pass
    elif state.startswith("reply_inbox:"):
        inbox_id = int(state.split(":")[1])
        item = await p.fetchrow("SELECT * FROM inbox WHERE id=$1 AND owner=$2", inbox_id, tg)
        if not item:
            await update.message.reply_text("این پیام دیگه در دسترس نیست.", reply_markup=HOME)
        else:
            await p.execute("UPDATE inbox SET status='replied' WHERE id=$1", inbox_id)
            await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
            if item.get("kind") == "direct":
                responder = await get_user(tg)
                await context.bot.send_message(item["sender"], f"✉️ پاسخ دایرکت:\n\n{esc(value[:3000])}", parse_mode=ParseMode.HTML)
                await update.message.reply_text("پاسخت در دایرکت ارسال شد.", reply_markup=HOME)
            else:
                await context.bot.send_message(item["sender"], f"💌 پاسخ ناشناس:\n\n{esc(value[:3000])}", parse_mode=ParseMode.HTML)
                await update.message.reply_text("پاسخت به‌صورت ناشناس فرستاده شد.", reply_markup=HOME)
    elif state == "support_new":
        ticket=await p.fetchrow("INSERT INTO support_tickets(user_id) VALUES($1) RETURNING id",tg)
        ticket_message = await p.fetchrow("INSERT INTO support_ticket_messages(ticket_id,sender_id,sender_role,body) VALUES($1,$2,'user',$3) RETURNING id",ticket["id"],tg,value[:3000])
        await owner_archive("ticket_message", tg, u.get("public_id"), ticket["id"], "تیکت جدید · "+value[:3000], source_key="legacy-ticket-message:"+str(ticket_message["id"]))
        await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1",tg)
        me=await get_user(tg)
        await update.message.reply_text("تیکت پشتیبانی #"+str(ticket["id"])+" ثبت شد؛ پاسخ‌ها در همین بخش می‌مونن.",reply_markup=HOME)
        for aid in ADMIN_IDS:
            try:
                await context.bot.send_message(aid,f"🎫 تیکت جدید #{ticket['id']}\nآیدی عددی: {tg}\nشناسه RAMURE: /{esc(me.get('public_id') or '—')}\n\n{esc(value[:3000])}",parse_mode=ParseMode.HTML,reply_markup=kb([[("↩️ پاسخ به تیکت","supportreply:"+str(ticket["id"]))]]))
            except Exception:
                log.warning("support notify failed for %s",aid)
    elif state.startswith("support_admin_reply:"):
        tid=int(state.split(":")[1])
        if tg not in ADMIN_IDS:
            await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1",tg)
            await update.message.reply_text("دسترسی مدیر لازم است.",reply_markup=HOME); return
        ticket=await p.fetchrow("SELECT * FROM support_tickets WHERE id=$1",tid)
        if ticket:
            ticket_message = await p.fetchrow("INSERT INTO support_ticket_messages(ticket_id,sender_id,sender_role,body) VALUES($1,$2,'admin',$3) RETURNING id",tid,tg,value[:3000])
            ticket_user = await get_user(ticket["user_id"])
            await owner_archive("ticket_reply", ticket["user_id"], (ticket_user or {}).get("public_id"), tid, "پاسخ مدیر: "+value[:3000], source_key="legacy-ticket-message:"+str(ticket_message["id"]))
            await p.execute("UPDATE support_tickets SET status='answered' WHERE id=$1",tid)
            await context.bot.send_message(ticket["user_id"],f"🎫 پاسخ پشتیبانی تیکت #{tid}:\n\n{esc(value[:3000])}",parse_mode=ParseMode.HTML,reply_markup=kb([[("↩️ ادامه تیکت","supportuser:"+str(tid))]]))
            await update.message.reply_text("پاسخ برای کاربر ارسال شد؛ هویت مدیر نمایش داده نشد.",reply_markup=HOME)
    elif state.startswith("support_user_reply:"):
        tid=int(state.split(":")[1])
        ticket=await p.fetchrow("SELECT * FROM support_tickets WHERE id=$1 AND user_id=$2",tid,tg)
        if ticket:
            ticket_message = await p.fetchrow("INSERT INTO support_ticket_messages(ticket_id,sender_id,sender_role,body) VALUES($1,$2,'user',$3) RETURNING id",tid,tg,value[:3000])
            me = await get_user(tg)
            await owner_archive("ticket_message", tg, (me or {}).get("public_id"), tid, "ادامه تیکت: "+value[:3000], source_key="legacy-ticket-message:"+str(ticket_message["id"]))
            await p.execute("UPDATE support_tickets SET status='open' WHERE id=$1",tid)
            me=await get_user(tg)
            for aid in ADMIN_IDS:
                try:
                    await context.bot.send_message(aid,f"🎫 پیام جدید تیکت #{tid}\nآیدی عددی: {tg}\nشناسه RAMURE: /{esc(me.get('public_id') or '—')}\n\n{esc(value[:3000])}",parse_mode=ParseMode.HTML,reply_markup=kb([[("↩️ پاسخ به تیکت","supportreply:"+str(tid))]]))
                except Exception:
                    pass
        await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1",tg)
        await update.message.reply_text("پیامت به پشتیبانی رسید.",reply_markup=HOME)
    elif state.startswith("report:"):
        reported = int(state.split(":")[1])
        await p.execute("INSERT INTO reports(reporter,reported,reason) VALUES($1,$2,$3)", tg, reported, value[:500])
        await p.execute("UPDATE users SET state='' WHERE tg_id=$1", tg)
        await update.message.reply_text("گزارشت ثبت شد. ممنون که کمک می‌کنی RAMURE امن بمونه.", reply_markup=HOME)
        for admin_id in ADMIN_IDS:
            try:
                await context.bot.send_message(admin_id, f"🚩 گزارش جدید\nگزارش‌دهنده: <code>{tg}</code>\nکاربر گزارش‌شده: <code>{reported}</code>\nدلیل: {esc(value[:500])}", parse_mode=ParseMode.HTML)
            except Exception:
                log.warning("Could not notify admin %s about report", admin_id)
    elif state:
        await update.message.reply_text("از دستور خواسته‌شده پیروی کن یا /start رو بزن.", reply_markup=HOME)

async def on_location(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["skip_relay"] = True
    tg = update.effective_user.id
    if not await require_sponsor(update, context):
        return
    await ensure_user(tg)
    u = await get_user(tg)
    if not u or u["state"] not in ("set_location", "edit_location"):
        await update.message.reply_text("برای ثبت موقعیت، از تکمیل یا ویرایش پروفایل اقدام کن.", reply_markup=HOME)
        return
    loc = update.message.location
    p = await db()
    next_state = "set_bio" if u["state"] == "set_location" else ""
    await p.execute("UPDATE users SET latitude=$2,longitude=$3,state=$4 WHERE tg_id=$1", tg, loc.latitude, loc.longitude, next_state)
    await update.message.reply_text("موقعیتت ذخیره شد؛ مختصات دقیق به بقیه نمایش داده نمی‌شه." + (" حالا بیو رو بنویس یا «رد» کن." if next_state else ""), reply_markup=HOME if not next_state else ReplyKeyboardRemove())

async def on_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    tg = update.effective_user.id
    if not await require_sponsor(update, context):
        context.user_data["skip_relay"] = True
        return
    await ensure_user(tg)
    u = await get_user(tg)
    if u and (u.get("state") or "").startswith("vip_receipt:"):
        context.user_data["skip_relay"] = True
        await save_vip_receipt(update, context, update.message.photo[-1].file_id, "photo")
        return
    if u and (u.get("state") or "").startswith("diamond_receipt:"):
        context.user_data["skip_relay"] = True
        await save_topup_receipt(update, context, update.message.photo[-1].file_id, "photo")
        return
    if u and u["state"] in ("edit_photo", "set_photo"):
        context.user_data["skip_relay"] = True
        p = await db()
        await p.execute("UPDATE users SET photo_id=$2,state='' WHERE tg_id=$1", tg, update.message.photo[-1].file_id)
        await update.message.reply_text("عکس پروفایلت ذخیره شد. 🌙", reply_markup=HOME)

async def on_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    tg = update.effective_user.id
    if not await require_sponsor(update, context):
        context.user_data["skip_relay"] = True
        return
    await ensure_user(tg)
    u = await get_user(tg)
    if u and (u.get("state") or "").startswith("vip_receipt:"):
        context.user_data["skip_relay"] = True
        await save_vip_receipt(update, context, update.message.document.file_id, "document")
    elif u and (u.get("state") or "").startswith("diamond_receipt:"):
        context.user_data["skip_relay"] = True
        await save_topup_receipt(update, context, update.message.document.file_id, "document")
    else:
        return


async def discover(update, context):
    tg = update.effective_user.id
    p = await db()
    mode = context.user_data.get("discover_filter", "online")
    filters = kb([[("🟢 آنلاین‌ها","filter:online"),("📍 نزدیک من","filter:nearby")],
                  [("👨 پسرها","filter:boy"),("👩 دخترها","filter:girl")],
                  [("🎂 هم‌سن‌ها","filter:same_age"),("🏙 همشهری‌ها","filter:city")],
                  [("🏠 منوی اصلی","home")]])
    await update.effective_message.reply_text("چه افرادی رو می‌خوای ببینی؟ فقط کاربران فعال در ۵ دقیقه اخیر نمایش داده می‌شن.", reply_markup=filters)
    rows = await p.fetch("""SELECT u.*, (SELECT COUNT(*) FROM likes l WHERE l.liked=u.tg_id) AS likes_count FROM users u WHERE u.tg_id<>$1 AND u.alias IS NOT NULL AND u.hidden=false
      AND u.online_at >= NOW() - INTERVAL 5 MINUTE
      AND (u.profile_scope='public' OR (u.profile_scope='friends' AND EXISTS(SELECT 1 FROM friends f WHERE (f.user1=$1 AND f.user2=u.tg_id) OR (f.user2=$1 AND f.user1=u.tg_id))))
      AND ($2 <> 'boy' OR LOWER(TRIM(u.gender)) IN ('👨','مرد','پسر','male'))
      AND ($2 <> 'girl' OR LOWER(TRIM(u.gender)) IN ('👩','زن','دختر','female'))
      AND ($2 <> 'city' OR u.city=(SELECT city FROM users WHERE tg_id=$1))
      AND ($2 <> 'same_age' OR (u.age IS NOT NULL AND u.age=(SELECT age FROM users WHERE tg_id=$1)))
      AND ($2 <> 'nearby' OR (u.latitude IS NOT NULL AND u.longitude IS NOT NULL AND (6371 * ACOS(GREATEST(-1,LEAST(1,COS(RADIANS((SELECT latitude FROM users WHERE tg_id=$1))) * COS(RADIANS(u.latitude)) * COS(RADIANS(u.longitude) - RADIANS((SELECT longitude FROM users WHERE tg_id=$1))) + SIN(RADIANS((SELECT latitude FROM users WHERE tg_id=$1))) * SIN(RADIANS(u.latitude))))) <= 50))
      AND NOT EXISTS(SELECT 1 FROM blocks b WHERE (b.blocker=$1 AND b.blocked=u.tg_id) OR (b.blocker=u.tg_id AND b.blocked=$1))
      AND NOT EXISTS(SELECT 1 FROM chats c WHERE c.active=true AND (c.user1=$1 AND c.user2=u.tg_id OR c.user2=$1 AND c.user1=u.tg_id))
      ORDER BY u.online_at DESC LIMIT 10""", tg, mode)
    if not rows:
        await update.effective_message.reply_text("فعلاً کاربر فعالی با این فیلتر پیدا نشد.", reply_markup=kb([[("🏠 منوی اصلی","home")]]))
        return
    for u in rows:
        text = f"👤 <b>{esc(u['alias'])}</b>\nسن: {u['age'] or '—'} | شهر: {esc(u['city'] or '—')}\n{esc(u['bio'] or '')}\n✨ {esc(u['interests'] or '')}\n❤️ لایک‌ها: {u['likes_count']}"
        markup = kb([[("👤 دیدن پروفایل",f"view:{u['public_id']}"),("✉️ دایرکت",f"dm:{u['public_id']}")],[("❤️ لایک",f"like:{u['public_id']}"),("💬 درخواست چت",f"request:{u['public_id']}")],[("💚 افزودن به دوستان",f"friendadd:{u['public_id']}")],[("🚩 گزارش",f"report:{u['public_id']}"),("🚫 بلاک",f"block:{u['public_id']}")]])
        if u["photo_id"]:
            await context.bot.send_photo(tg, u["photo_id"], caption=text, parse_mode=ParseMode.HTML, reply_markup=markup)
        else:
            await context.bot.send_message(tg, text, parse_mode=ParseMode.HTML, reply_markup=markup)

async def requests_menu(update, context):
    tg = update.effective_user.id
    p = await db()
    rows = await p.fetch("""SELECT r.id,r.sender,u.alias,u.public_id,u.age,u.city FROM requests r JOIN users u ON u.tg_id=r.sender
      WHERE r.receiver=$1 AND r.status='pending' ORDER BY r.created_at DESC LIMIT 20""", tg)
    if not rows:
        await update.effective_message.reply_text("درخواست چت جدیدی نداری.", reply_markup=kb([[("🏠 منوی اصلی","home")]])); return
    for r in rows:
        await update.effective_message.reply_text(f"💬 درخواست از {esc(r['alias'])} | {r['age'] or '—'} | {esc(r['city'] or '—')}",
          parse_mode=ParseMode.HTML, reply_markup=kb([[("👤 دیدن پروفایل", "view:"+r['public_id'])],[("قبول","accept:"+str(r['id'])),("رد","decline:"+str(r['id']))]]))
    await update.effective_message.reply_text("پایان فهرست درخواست‌ها.",reply_markup=kb([[("🏠 منوی اصلی","home")]]))

async def inbox_menu(update, context):
    tg=update.effective_user.id; p=await db()
    rows=await p.fetch("SELECT id,body,status,created_at FROM inbox WHERE owner=$1 AND kind='anonymous' ORDER BY id DESC LIMIT 30",tg)
    if not rows:
        await update.effective_message.reply_text("صندوقت خالیه.",reply_markup=kb([[("🏠 منوی اصلی","home")]])); return
    for r in rows:
        await update.effective_message.reply_text(f"💌 {esc(r['body'][:700])}\nوضعیت: {r['status']}",parse_mode=ParseMode.HTML,
            reply_markup=kb([[("پاسخ","replyin:"+str(r['id']))]]))
    await update.effective_message.reply_text("پایان صندوق پیام.",reply_markup=kb([[("🏠 منوی اصلی","home")]]))

async def direct_inbox_menu(update, context):
    tg=update.effective_user.id; p=await db()
    rows=await p.fetch("SELECT i.id,i.body,i.status,u.public_id FROM inbox i JOIN users u ON u.tg_id=i.sender WHERE i.owner=$1 AND i.kind='direct' ORDER BY i.id DESC LIMIT 30",tg)
    if not rows:
        await update.effective_message.reply_text("دایرکتت خالیه؛ پیام‌های مستقیم اینجا ذخیره می‌شن.",reply_markup=kb([[("↩️ بازگشت به RAMUREgram","ramuregram")],[("🏠 منوی اصلی","home")]])); return
    for r in rows:
        await update.effective_message.reply_text(f"✉️ پیام مستقیم:\n{esc(r['body'][:700])}\nوضعیت: {esc(r['status'])}",parse_mode=ParseMode.HTML,reply_markup=kb([[("↩️ پاسخ","replyin:"+str(r['id']))]]))
    await update.effective_message.reply_text("پایان دایرکت‌ها.",reply_markup=kb([[("↩️ بازگشت به RAMUREgram","ramuregram")],[("🏠 منوی اصلی","home")]]))

async def mylink(update, context):
    tg=update.effective_user.id; u=await get_user(tg)
    if not u["alias"]:
        await update.effective_message.reply_text("برای ساخت لینک ناشناس، اول پروفایلت رو از بخش «👤 پروفایل من» کامل کن.", reply_markup=HOME); return
    link=f"https://t.me/{BOT_USERNAME}?start={u['link_token']}"
    await update.effective_message.reply_text(
        "🔗 لینک اختصاصی پیام ناشناس تو\n\n"+link+
        "\n\nاین لینک رو برای دیگران بفرست. هرکس واردش بشه می‌تونه بدون نمایش نام و آیدی تلگرامش برات پیام بفرسته. "
        "پاسخ‌هات هم از همین مسیر قابل ارسالن.\n\n🔒 هویت فرستنده برای گیرنده نمایش داده نمی‌شه.",
        reply_markup=kb([[("🔄 نمایش دوباره لینک","mylink")],[("🏠 منوی اصلی","home")]])
    )

async def support_menu(update, context):
    tg=update.effective_user.id; p=await db()
    rows=await p.fetch("SELECT id,status FROM support_tickets WHERE user_id=$1 ORDER BY id DESC LIMIT 10",tg)
    buttons=[[("✉️ ارسال تیکت جدید","support_new")]]
    for r in rows:
        buttons.append([("تیکت #"+str(r["id"])+" · "+("پاسخ داده شد" if r["status"]=="answered" else "در انتظار پاسخ"),"supportuser:"+str(r["id"]))])
    buttons.append([("🏠 منوی اصلی","home")])
    await update.effective_message.reply_text(
        "🎫 پشتیبانی RAMURE\n\nاز این بخش برای گزارش مشکل، پرسیدن سؤال یا ارسال پیشنهاد استفاده کن. "
        "برای هر پیام یک تیکت ساخته می‌شه و پاسخ مدیر رو می‌تونی همین‌جا پیگیری کنی.\n\n"
        "وضعیت تیکت‌ها: «پاسخ داده شد» یعنی مدیر جواب داده؛ «در انتظار پاسخ» یعنی هنوز بررسی نشده.",
        reply_markup=kb(buttons)
    )

async def bot_description(update, context):
    text=(
        "🌙 راهنمای کامل RAMURE\n"
        "فضایی برای آشنایی، گفت‌وگو و ارتباط با حفظ حریم خصوصی؛ با یک شناسه عمومی و بدون نیاز به نمایش اطلاعات شخصی.\n\n"
        "💎 موجودی الماس\nمشاهده موجودی، دریافت هدیه شروع، دعوت دوستان و ثبت درخواست افزایش موجودی از روش‌های TON یا پرداخت ریالی. شارژ پس از بررسی رسید تأیید می‌شود.\n\n"
        "💌 پیام ناشناس\nلینک اختصاصی خودت را بساز و به اشتراک بگذار. دیگران می‌توانند بدون نمایش هویت تلگرامی‌شان برایت پیام بفرستند.\n\n"
        "🌐 RAMUREgram\nمرکز ارتباط و سرگرمی: کشف کاربران، جست‌وجوی شناسه، دایرکت، صندوق پیام، درخواست‌های چت و دوستی، فهرست دوستان، تاریخچه، چت تصادفی، سؤال روز، پیشنهاد شروع مکالمه، دیوار اجتماعی، رازخانه، بازی‌ها، سازگاری، ردپا، پیام محوشونده و نامه آینده.\n\n"
        "👤 پروفایل من\nمشاهده و تکمیل اطلاعات عمومی، ویرایش مشخصات و مدیریت معرفی خودت. فقط اطلاعاتی که برای نمایش انتخاب شده‌اند در دسترس دیگران قرار می‌گیرند.\n\n"
        "⚙️ تنظیمات\nمدیریت دیده‌شدن پروفایل، سطح حریم خصوصی، موقعیت مکانی، درخواست تأیید، کاربران مسدودشده و حذف حساب.\n\n"
        "🎫 پشتیبانی\nثبت تیکت، گزارش مشکل و پیگیری پاسخ مدیر.\n\n"
        "🔒 احترام به حریم خصوصی\nاز انتشار اطلاعات حساس خودداری کن و در صورت مشاهده رفتار نامناسب، کاربر را مسدود یا گزارش کن."
    )
    await update.effective_message.reply_text(text,reply_markup=HOME)

async def settings(update, context):
    await update.effective_message.reply_text(
      "⚙️ تنظیمات و حریم خصوصی\n\n"
      "از این قسمت مشخص می‌کنی چه کسانی بتوانند پروفایلت را ببینند و چه اطلاعاتی در RAMURE نمایش داده شود. "
      "هر زمان خواستی می‌توانی تنظیمات را تغییر بدهی.\n\n"
      "🙈 مخفی/نمایان کردن پروفایل: پروفایلت را از فهرست کشف کاربران پنهان یا دوباره قابل مشاهده می‌کند.\n"
      "🔐 سطح نمایش پروفایل: میزان دسترسی دیگران به اطلاعات پروفایلت را مدیریت می‌کند.\n"
      "📍 پاک کردن موقعیت: موقعیت ذخیره‌شده را حذف می‌کند.\n"
      "☑️ درخواست تأیید: درخواست بررسی و تأیید پروفایل را ثبت می‌کند.\n"
      "🚫 کاربران بلاک‌شده: فهرست افرادی را می‌بینی که مسدود کرده‌ای.\n"
      "🗑 حذف حساب: فرایند حذف حساب را آغاز می‌کند؛ پیش از تأیید نهایی، پیام هشدار را با دقت بخوان.",
      reply_markup=kb([
      [("🙈 مخفی/نمایان کردن پروفایل","togglehidden")],
      [("🔐 سطح نمایش پروفایل","privacy")],
      [("📍 پاک کردن موقعیت","clear_location"),("☑️ درخواست تأیید","verifyme")],
      [("🚫 کاربران بلاک‌شده","blocked"),("🗑 حذف حساب","deleteconfirm")],
      [("🏠 منوی اصلی","home")]]))

async def conversation_starter(update, context):
    prompts=["اگه می‌تونستی همین الان هرجای دنیا باشی، کجا بودی؟","چه چیزی سریع حالت رو خوب می‌کنه؟","آخرین چیزی که واقعاً ذوقت رو زیاد کرد چی بود؟","آدم‌ها معمولاً چه چیزی رو درباره‌ات اشتباه حدس می‌زنن؟","ترجیح می‌دی شب‌گردی یا صبح زود؟","چه آهنگی این روزها زیاد گوش می‌دی؟"]
    await update.effective_message.reply_text(
        "💡 شروع مکالمه\n\nیکی از سؤال‌های زیر می‌تونه شروع یک گفت‌وگوی راحت باشه. "
        "اگر سؤال به دلت ننشست، «یکی دیگه» رو بزن.\n\n"+secrets.choice(prompts),
        reply_markup=kb([[("🎲 سؤال بعدی","starter")],[("↩️ بازگشت به RAMUREgram","ramuregram")],[("🏠 منوی اصلی","home")]])
    )

async def friends_menu(update, context):
    tg=update.effective_user.id; p=await db()
    rows=await p.fetch("SELECT u.alias,u.public_id,u.age,u.city FROM friends f JOIN users u ON u.tg_id=IF(f.user1=$1,f.user2,f.user1) WHERE f.user1=$1 OR f.user2=$1 ORDER BY f.created_at DESC LIMIT 50",tg)
    if not rows:
        await update.effective_message.reply_text("هنوز دوستی ثبت‌شده‌ای نداری؛ لایک دوطرفه اینجا ذخیره می‌شه.",reply_markup=kb([[("🏠 منوی اصلی","home")]])); return
    for x in rows:
        await update.effective_message.reply_text(f"💚 {esc(x['alias'])}\n{x['age'] or '—'} سال | {esc(x['city'] or '—')}",parse_mode=ParseMode.HTML, reply_markup=kb([[("👤 دیدن پروفایل", "view:"+x['public_id'])]]))
    await update.effective_message.reply_text("پایان فهرست دوستان.",reply_markup=kb([[("🏠 منوی اصلی","home")]]))

async def friend_requests_menu(update, context):
    tg = update.effective_user.id
    p = await db()
    rows = await p.fetch("""SELECT fr.sender,u.alias,u.public_id,u.age,u.city
        FROM friend_requests fr JOIN users u ON u.tg_id=fr.sender
        WHERE fr.receiver=$1 AND fr.status='pending'
        ORDER BY fr.created_at DESC LIMIT 30""", tg)
    if not rows:
        await update.effective_message.reply_text("درخواست دوستی جدیدی نداری.", reply_markup=kb([[("🏠 منوی اصلی","home")]]))
        return
    for r in rows:
        pid = r.get("public_id") or ""
        await update.effective_message.reply_text(
            f"💚 درخواست دوستی از {esc(r['alias'])} | @{esc(pid)}\n{r['age'] or '—'} سال | {esc(r['city'] or '—')}",
            parse_mode=ParseMode.HTML,
            reply_markup=kb([[("👤 دیدن پروفایل", f"view:{pid}")],
                             [("قبول", f"friendaccept:{pid}"), ("رد", f"frienddecline:{pid}")]])
        )
    await update.effective_message.reply_text("پایان درخواست‌های دوستی.",reply_markup=kb([[("🏠 منوی اصلی","home")]]))


async def history_menu(update, context):
    tg=update.effective_user.id; p=await db()
    rows=await p.fetch("SELECT m.sender,m.content_type,m.body FROM chat_messages m JOIN chats c ON c.id=m.chat_id WHERE c.user1=$1 OR c.user2=$1 ORDER BY m.id DESC LIMIT 25",tg)
    if not rows:
        await update.effective_message.reply_text("هنوز سابقه‌ای از چت‌هات ثبت نشده.",reply_markup=HOME); return
    lines=[]
    for r in reversed(rows):
        who="تو" if r["sender"]==tg else "طرف مقابل"
        lines.append(f"{who}: {esc(r['body'] or '['+r['content_type']+']')[:180]}")
    await update.effective_message.reply_text("📜 <b>آخرین پیام‌های ذخیره‌شده</b>\n\n"+"\n".join(lines),parse_mode=ParseMode.HTML,reply_markup=kb([[("🏠 منوی اصلی","home")]]))

def daily_question_text():
    prompts=["اگه می‌تونستی یک خاطره رو دوباره زندگی کنی، کدوم بود؟","چه ویژگی‌ای باعث می‌شه به یک نفر اعتماد کنی؟","یک چیز کوچیک که روزت رو می‌سازه چیه؟","ترجیح می‌دی عشق آروم داشته باشی یا هیجان‌انگیز؟","اگه یک روز کاملاً آزاد داشته باشی، چطور می‌گذرونیش؟","چه چیزی رو دوست داری آدم‌ها بیشتر درباره‌ات بدونن؟","بهترین تعریفی که تا حالا شنیدی چی بوده؟"]
    return prompts[datetime.now(timezone.utc).timetuple().tm_yday % len(prompts)]

async def daily_question(update, context):
    tg=update.effective_user.id; p=await db(); question=daily_question_text()
    old=await p.fetchrow("SELECT answer FROM daily_answers WHERE user_id=$1 AND question_day=CURDATE()",tg)
    if old:
        await update.effective_message.reply_text(f"❓ سؤال امروز:\n{question}\n\nجواب تو: {esc(old['answer'])}",parse_mode=ParseMode.HTML,reply_markup=HOME); return
    await set_state(tg,"daily_answer")
    await update.effective_message.reply_text(f"❓ سؤال امروز:\n{question}\n\nجوابت رو بنویس تا ثبتش کنم؛ اگر چت فعالی داشته باشی، ناشناس برای هم‌صحبتت هم فرستاده می‌شه.",reply_markup=ReplyKeyboardRemove())

async def random_chat(update, context):
    tg=update.effective_user.id; p=await db()
    active=await p.fetchrow("SELECT id FROM chats WHERE active=1 AND (user1=$1 OR user2=$1) LIMIT 1",tg)
    if active:
        await update.effective_message.reply_text("الان یک گفتگوی فعال داری؛ اول اون رو تموم کن.",reply_markup=HOME); return
    await p.execute("DELETE FROM random_queue WHERE tg_id=$1",tg)
    peer=await p.fetchrow("SELECT q.tg_id,u.public_id FROM random_queue q JOIN users u ON u.tg_id=q.tg_id WHERE q.tg_id<>$1 AND u.hidden=0 AND u.alias IS NOT NULL AND u.online_at>=NOW()-INTERVAL 5 MINUTE AND NOT EXISTS(SELECT 1 FROM blocks b WHERE (b.blocker=$1 AND b.blocked=q.tg_id) OR (b.blocker=q.tg_id AND b.blocked=$1)) ORDER BY q.created_at LIMIT 1",tg)
    if peer:
        other=peer["tg_id"]; await p.execute("DELETE FROM random_queue WHERE tg_id IN ($1,$2)",tg,other)
        await p.execute("INSERT INTO chats(user1,user2) VALUES($1,$2)",tg,other)
        for uid in (tg,other):
            other_user = await get_user(other if uid == tg else tg)
            peer_id = other_user.get("public_id") or "—"
            try:
                await context.bot.send_message(
                    uid,
                    "🎲 یک هم‌صحبت پیدا شد! چت شروع شد.\nبرای پایان چت، دکمه «🛑 قطع مکالمه» پایین صفحه رو بزن.",
                    reply_markup=ACTIVE_HOME
                )
                await context.bot.send_message(
                    uid,
                    "برای دیدن پروفایل هم‌صحبت:",
                    reply_markup=kb([[("👤 دیدن پروفایل هم‌صحبت", f"view:{peer_id}")]])
                )
            except Exception:
                log.warning("Could not notify random chat participant %s", uid)
    else:
        await p.execute("INSERT INTO random_queue(tg_id) VALUES($1) ON DUPLICATE KEY UPDATE created_at=CURRENT_TIMESTAMP",tg)
        await update.effective_message.reply_text("⏳ وارد صف شدی؛ به محض پیدا شدن یک نفر وصل می‌شی.",reply_markup=kb([[("❌ خروج از صف","random_cancel")]]))

async def owner_panel(update, context):
    if not await require_sponsor(update, context):
        return
    tg=update.effective_user.id
    if not OWNER_ID or tg != OWNER_ID:
        await update.effective_message.reply_text("این بخش فقط برای مالک اصلیه."); return
    p=await db()
    users=int(await p.fetchval("SELECT COUNT(*) FROM users") or 0)
    topups=int(await p.fetchval("SELECT COUNT(*) FROM diamond_topups WHERE status='pending'") or 0)
    vip=int(await p.fetchval("SELECT COUNT(*) FROM vip_orders WHERE status='pending'") or 0)
    tickets=int(await p.fetchval("SELECT COUNT(*) FROM owner_archive WHERE record_type IN ('ticket_message','ticket_reply')") or 0)
    receipts=int(await p.fetchval("SELECT COUNT(*) FROM owner_archive WHERE record_type IN ('diamond_receipt','vip_receipt','stars_payment','topup_review','vip_review','diamond_transfer')") or 0)
    await update.effective_message.reply_text(
        "👑 پنل اختصاصی مالک RAMURE\n\n👤 کاربران: "+str(users)+
        "\n💳 شارژهای در انتظار: "+str(topups)+"\n👑 سفارش‌های VIP در انتظار: "+str(vip)+
        "\n🎫 پیام‌های تیکت ذخیره‌شده: "+str(tickets)+"\n🗂 رسیدها و پرداخت‌ها: "+str(receipts),
        reply_markup=kb([[("🗂 آرشیو رسیدها","owner_receipts")],[("🎫 آرشیو تیکت‌ها","owner_tickets")],
                         [("💳 بررسی شارژها","diamond_topups")],[("👑 بررسی VIP","owner_vip_orders")],
                         [("💎 انتقال الماس","diamond_transfer")],[("📢 ساخت پست کانال","owner_post_start")],[("📨 ارسال همگانی","owner_broadcast_start")],[("🛠 پنل مدیریت","adminpanel")],[("🏠 منوی اصلی","home")]])
    )


async def admin_panel(update, context):
    tg=update.effective_user.id
    if tg not in ADMIN_IDS: return
    p=await db()
    users=await p.fetchval("SELECT COUNT(*) FROM users")
    active=await p.fetchval("SELECT COUNT(*) FROM users WHERE online_at>=NOW()-INTERVAL 5 MINUTE")
    chats=await p.fetchval("SELECT COUNT(*) FROM chats WHERE active=1")
    reports=await p.fetchval("SELECT COUNT(*) FROM reports")
    pending=await p.fetch("SELECT v.id,u.public_id,u.alias FROM verification_requests v JOIN users u ON u.tg_id=v.user_id WHERE v.status='pending' ORDER BY v.id DESC LIMIT 10")
    buttons = [[("درخواست‌های تأیید","admin_verifications")]]
    if tg == OWNER_ID:
        buttons.append([("💎 درخواست‌های شارژ","diamond_topups"),("💎 انتقال موجودی","diamond_transfer")])
        buttons.append([("🗂 آرشیو رسیدها و پرداخت‌ها","owner_receipts"),("🎫 آرشیو همه تیکت‌ها","owner_tickets")])
    await update.effective_message.reply_text(f"🛠 پنل مدیریت RAMURE\n👤 کاربران: {users}\n🟢 فعال در ۵ دقیقه اخیر: {active}\n💬 چت‌های فعال: {chats}\n🚩 گزارش‌ها: {reports}",reply_markup=kb(buttons))
    for v in pending:
        await update.effective_message.reply_text(f"☑️ {esc(v['alias'])} | /{esc(v['public_id'])}",parse_mode=ParseMode.HTML,reply_markup=kb([[("تأیید","verifyok:"+str(v["id"]))]]))

async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q=update.callback_query; await q.answer()
    tg=q.from_user.id; data=q.data
    if data == "sponsor_check":
        if not await sponsor_member(context.bot, tg):
            await q.message.reply_text("هنوز عضویتت در کانال تأیید نشده. بعد از عضویت دوباره بزن.")
            return
        args = context.user_data.pop("pending_start_args", [])
        await start_after_sponsor(update, context, args)
        return
    if not await require_sponsor(update, context):
        return
    await ensure_user(tg)
    # Leave an unfinished owner-transfer flow when the user chooses another inline menu.
    if data not in ("diamond_transfer", "owner_transfer_confirm", "owner_transfer_cancel"):
        await (await db()).execute(
            "UPDATE users SET state='',state_data='' WHERE tg_id=$1 AND state IN ('owner_transfer_public','owner_transfer_amount','owner_transfer_confirm')",
            tg
        )
    if data == "home":
        context.user_data["current_section"] = "general"
    elif data in ("discover", "lookup", "directinbox", "requests", "friends", "friendrequests", "history", "random", "daily", "starter", "socialhub", "confession", "gameshub", "compat", "leaderboard", "footprint", "disappear", "capsule"):
        context.user_data["current_section"] = "gram"
    elif data in ("mylink",):
        context.user_data["current_section"] = "anonymous"
    elif data in ("settings", "privacy", "togglehidden", "blocked", "clear_location", "verifyme", "deleteconfirm"):
        context.user_data["current_section"] = "settings"
    elif data in ("diamonds", "diamond_add", "diamond_referral", "diamond_transfer", "vip") or data.startswith(("vipplan:", "vipmethod:", "vipapprove:", "vipreject:")):
        context.user_data["current_section"] = "diamonds"
    if data in ("home","diamonds","vip","discover","lookup","directinbox","requests","friends","friendrequests","history","random","daily","starter","socialhub","confession","gameshub","compat","leaderboard","footprint","disappear","capsule","mylink","settings","privacy","support_menu","ramuregram","profile","inbox"):
        await q.message.reply_text("راهنمای این بخش و بازگشت به صفحه اول:", reply_markup=SECTION_HOME)
    p=await db()
    if data == "diamonds":
        await diamonds_menu(update, context)
    elif data == "vip":
        await vip_menu(update, context)
    elif data.startswith("vipplan:"):
        plan_code = data.split(":", 1)[1]
        if plan_code not in VIP_PLANS:
            await q.answer("پلن اشتراک معتبر نیست.", show_alert=True)
            return
        plan = VIP_PLANS[plan_code]
        await q.message.reply_text("👑 RAMURE VIP · "+plan["title"]+"\n\nریالی: "+format(plan["rial"], ",")+" ریال\nStars: "+str(plan["stars"])+" ⭐\nTON: "+plan["ton"]+"\n\nروش پرداخت رو انتخاب کن:",
            reply_markup=kb([[("💳 پرداخت ریالی", "vipmethod:"+plan_code+":rial")], [("⭐ پرداخت با Stars", "vipmethod:"+plan_code+":stars")], [("💠 پرداخت با TON", "vipmethod:"+plan_code+":ton")], [("↩️ بازگشت", "vip")]]))
    elif data.startswith("vipmethod:"):
        parts = data.split(":")
        if len(parts) != 3 or parts[1] not in VIP_PLANS or parts[2] not in ("rial", "ton", "stars"):
            await q.answer("درخواست پرداخت معتبر نیست.", show_alert=True)
            return
        plan_code, method = parts[1], parts[2]
        plan = VIP_PLANS[plan_code]
        order_id, payload = await create_vip_order(tg, plan_code, method)
        if method == "stars":
            try:
                await context.bot.send_invoice(chat_id=tg, title="اشتراک RAMURE VIP - "+plan["title"], description="دسترسی بدون کسر الماس به تمام امکانات RAMURE برای "+plan["title"], payload=payload, provider_token="", currency="XTR", prices=[LabeledPrice(label="RAMURE VIP "+plan["title"], amount=plan["stars"])])
            except Exception:
                log.exception("Could not create VIP Stars invoice for user %s", tg)
                await p.execute("UPDATE vip_orders SET status='failed' WHERE id=$1 AND status='pending'", order_id)
                await q.message.reply_text("ساخت فاکتور Stars ناموفق بود؛ کمی بعد دوباره تلاش کن.")
        else:
            await set_state(tg, "vip_receipt:"+str(order_id))
            if method == "rial":
                amount_text = format(plan["rial"], ",")+" ریال\nشماره کارت: "+(RIAL_CARD_NUMBER or "در تنظیمات هاست ثبت نشده")+"\nبه نام: "+(RIAL_CARD_HOLDER or "—")
            else:
                amount_text = plan["ton"]+" TON\nآدرس کیف پول: "+(TON_WALLET_ADDRESS or "در تنظیمات هاست ثبت نشده")
            await q.message.reply_text("👑 سفارش VIP #"+str(order_id)+" · "+plan["title"]+"\nمبلغ: "+amount_text+"\n\nبعد از پرداخت، تصویر یا فایل رسید رو همین‌جا بفرست.", reply_markup=ReplyKeyboardRemove())
    elif data.startswith("vipapprove:") or data.startswith("vipreject:"):
        if tg != OWNER_ID:
            await q.answer("فقط مالک اجازه بررسی پرداخت VIP داره.", show_alert=True)
            return
        order_id = int(data.split(":", 1)[1])
        approve = data.startswith("vipapprove:")
        order = await review_vip_order(order_id, tg, approve)
        if not order:
            await q.message.reply_text("این سفارش قبلاً بررسی شده یا رسید آن ثبت نشده.")
            return
        status_text = "اشتراک RAMURE VIP فعال شد." if approve else "رسید پرداخت VIP رد شد و اشتراک فعال نشد."
        await owner_archive("vip_review", order["user_id"], order.get("public_id"), order_id,
            ("تأیید شد" if approve else "رد شد")+" · سفارش VIP · پلن: "+str(order.get("plan_code"))+" · روش: "+str(order.get("method"))+
            " · ریال: "+str(order.get("amount_rial"))+" · Stars: "+str(order.get("amount_stars"))+" · TON: "+str(order.get("amount_ton")),
            None, None, "vip-review:"+str(order_id))
        await q.message.reply_text(status_text)
        try:
            await context.bot.send_message(order["user_id"], "👑 "+status_text+("\nتمام امکانات الماسی تا پایان اشتراک بدون کسر الماس در دسترس توست." if approve else ""), reply_markup=HOME)
        except Exception:
            log.exception("Could not notify VIP buyer %s", order["user_id"])
    elif data == "diamond_add":
        await diamond_add_menu(update, context)
    elif data == "diamond_referral":
        await diamond_referral_menu(update, context)
    elif data == "topup_cancel":
        current = await get_user(tg)
        current_state = (current or {}).get("state") or ""
        if current_state.startswith(("diamond_amount_", "diamond_receipt:")):
            await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
            await q.answer("درخواست شارژ لغو شد.")
            await q.message.reply_text("❌ عملیات شارژ لغو شد؛ هیچ مبلغ یا الماسی ثبت نشد.", reply_markup=HOME)
        else:
            await q.answer("درخواست فعالی برای لغو وجود نداره.", show_alert=True)
    elif data == "topup:ton":
        await set_state(tg, "diamond_amount_ton")
        await q.message.reply_text("تعداد الماس موردنظرت رو وارد کن (حداقل ۳۰). مبلغ TON خودکار محاسبه می‌شه.", reply_markup=kb([[("❌ لغو", "topup_cancel")]]))
    elif data == "topup:rial":
        await set_state(tg, "diamond_amount_rial")
        await q.message.reply_text("تعداد الماس موردنظرت رو وارد کن (حداقل ۳۰). مبلغ ریالی خودکار محاسبه می‌شه.", reply_markup=kb([[("❌ لغو", "topup_cancel")]]))
    elif data == "topup:stars":
        await set_state(tg, "diamond_amount_stars")
        await q.message.reply_text("تعداد الماس موردنظرت رو وارد کن (حداقل ۳۰). هر الماس = ۱ استارز؛ فاکتور پرداخت تلگرام برات ارسال می‌شه.", reply_markup=kb([[("❌ لغو", "topup_cancel")]]))
    elif data == "owner_panel":
        if not OWNER_ID or tg != OWNER_ID:
            await q.answer("این بخش فقط برای مالک اصلیه.", show_alert=True); return
        await owner_panel(update, context)
    elif data == "owner_broadcast_start":
        if not OWNER_ID or tg != OWNER_ID:
            await q.answer("فقط مالک اجازه ارسال همگانی دارد.", show_alert=True); return
        await set_state(tg, "owner_broadcast_content")
        await q.message.reply_text("📨 پیام موردنظرت رو همین‌جا بفرست یا فوروارد کن؛ متن، عکس، ویدئو، فایل و صدا پشتیبانی می‌شن. برای لغو «لغو» بفرست.")
    elif data.startswith("owner_broadcast_cancel:"):
        if not OWNER_ID or tg != OWNER_ID:
            await q.answer("فقط مالک اجازه لغو دارد.", show_alert=True); return
        job_id=int(data.split(":",1)[1])
        changed=await p.execute("UPDATE owner_broadcasts SET status='cancelled' WHERE id=$1 AND status='draft'",job_id)
        await q.message.reply_text("پیش‌نویس لغو شد." if changed else "این پیش‌نویس قابل لغو نیست.")
    elif data.startswith("owner_broadcast_now:") or data.startswith("owner_broadcast_schedule:"):
        if not OWNER_ID or tg != OWNER_ID:
            await q.answer("فقط مالک اجازه این کار رو دارد.", show_alert=True); return
        job_id=int(data.split(":",1)[1])
        job=await p.fetchrow("SELECT * FROM owner_broadcasts WHERE id=$1 AND status='draft'",job_id)
        if not job:
            await q.message.reply_text("این پیش‌نویس پیدا نشد یا قبلاً استفاده شده."); return
        if data.startswith("owner_broadcast_now:"):
            await p.execute("UPDATE owner_broadcasts SET status='queued',scheduled_at=$2 WHERE id=$1 AND status='draft'",job_id,int(datetime.now(timezone.utc).timestamp()))
            await q.message.reply_text("✅ ارسال همگانی در صف قرار گرفت.")
        else:
            await p.execute("UPDATE owner_broadcasts SET status='scheduled' WHERE id=$1 AND status='draft'",job_id)
            await set_state(tg,"owner_broadcast_time",str(job_id))
            await q.message.reply_text("⏰ زمان ارسال رو به وقت ایران بفرست؛ قالب: 1405-10-12 18:30")
    elif data == "owner_post_start":
        if not OWNER_ID or tg != OWNER_ID:
            await q.answer("فقط مالک اجازه انتشار پست دارد.", show_alert=True); return
        await set_state(tg, "owner_post_text")
        await q.message.reply_text("📢 متن پست کانال RAMURE رو بفرست.\n\nبعدش می‌تونی برای پست دکمه شیشه‌ای تعریف کنی. برای لغو، «لغو» رو بفرست.", reply_markup=ReplyKeyboardRemove())
    elif data == "owner_receipts" or data.startswith("owner_receipts:"):
        if not OWNER_ID or tg != OWNER_ID:
            await q.answer("فقط مالک اجازه دسترسی دارد.", show_alert=True); return
        offset = max(0, int(data.split(":",1)[1])) if ":" in data and data.split(":",1)[1].isdigit() else 0
        total = int(await p.fetchval("SELECT COUNT(*) FROM owner_archive WHERE record_type IN ('diamond_receipt','vip_receipt','stars_payment','topup_review','vip_review','diamond_transfer')") or 0)
        rows = await p.fetch("SELECT * FROM owner_archive WHERE record_type IN ('diamond_receipt','vip_receipt','stars_payment','topup_review','vip_review','diamond_transfer') ORDER BY id DESC LIMIT 5 OFFSET $1", offset)
        if not rows:
            await q.message.reply_text("در این صفحه رسید یا پرداختی ثبت نشده.", reply_markup=kb([[("↩️ پنل مالک","owner_panel")]])); return
        for row_index, row in enumerate(rows):
            if row_index:
                await asyncio.sleep(1.05)
            caption = "🗂 رکورد #"+str(row["id"])+" · "+row["record_type"]+"\nآیدی عددی: "+str(row["user_id"])+"\nآیدی RAMURE: /"+str(row["public_id"] or "—")+"\nمرجع: "+str(row["reference_id"] or "—")+"\n"+row["details"]+"\nثبت: "+str(row["created_at"])
            if row.get("file_id"):
                if row.get("file_type") == "photo":
                    await context.bot.send_photo(tg, row["file_id"], caption=caption[:1000])
                else:
                    await context.bot.send_document(tg, row["file_id"], caption=caption[:1000])
            else:
                await context.bot.send_message(tg, caption)
        nav=[]
        if offset>0: nav.append(("⬅️ قبلی","owner_receipts:"+str(max(0,offset-5))))
        if offset+5<total: nav.append(("بعدی ➡️","owner_receipts:"+str(offset+5)))
        nav.append(("↩️ پنل مالک","owner_panel"))
        await asyncio.sleep(1.05)
        await q.message.reply_text("آرشیو رسیدها · "+str(offset+1)+" تا "+str(min(offset+5,total))+" از "+str(total),reply_markup=kb([nav]))
    elif data == "owner_tickets" or data.startswith("owner_tickets:"):
        if not OWNER_ID or tg != OWNER_ID:
            await q.answer("فقط مالک اجازه دسترسی دارد.", show_alert=True); return
        offset=max(0,int(data.split(":",1)[1])) if ":" in data and data.split(":",1)[1].isdigit() else 0
        total=int(await p.fetchval("SELECT COUNT(*) FROM owner_archive WHERE record_type IN ('ticket_message','ticket_reply')") or 0)
        rows=await p.fetch("SELECT a.*,t.status AS ticket_status FROM owner_archive a LEFT JOIN support_tickets t ON t.id=a.reference_id WHERE a.record_type IN ('ticket_message','ticket_reply') ORDER BY a.id DESC LIMIT 5 OFFSET $1",offset)
        if not rows:
            await q.message.reply_text("در این صفحه تیکتی ثبت نشده.",reply_markup=kb([[("↩️ پنل مالک","owner_panel")]])); return
        for row_index, row in enumerate(rows):
            if row_index:
                await asyncio.sleep(1.05)
            await q.message.reply_text("🎫 آرشیو #"+str(row["id"])+" · تیکت #"+str(row["reference_id"])+"\nآیدی عددی: "+str(row["user_id"])+"\nآیدی RAMURE: /"+str(row["public_id"] or "—")+"\nوضعیت: "+str(row.get("ticket_status") or "حذف‌شده")+"\n"+row["details"]+"\nزمان: "+str(row["created_at"]))
        nav=[]
        if offset>0: nav.append(("⬅️ قبلی","owner_tickets:"+str(max(0,offset-5))))
        if offset+5<total: nav.append(("بعدی ➡️","owner_tickets:"+str(offset+5)))
        nav.append(("↩️ پنل مالک","owner_panel"))
        await asyncio.sleep(1.05)
        await q.message.reply_text("آرشیو تیکت‌ها · "+str(offset+1)+" تا "+str(min(offset+5,total))+" از "+str(total),reply_markup=kb([nav]))
    elif data == "owner_vip_orders" or data.startswith("owner_vip_orders:"):
        if not OWNER_ID or tg != OWNER_ID:
            await q.answer("فقط مالک اجازه دسترسی دارد.",show_alert=True); return
        offset=max(0,int(data.split(":",1)[1])) if ":" in data and data.split(":",1)[1].isdigit() else 0
        total=int(await p.fetchval("SELECT COUNT(*) FROM vip_orders WHERE status='pending'") or 0)
        rows=await p.fetch("SELECT id,user_id,public_id,plan_code,method,amount_rial,amount_stars,amount_ton FROM vip_orders WHERE status='pending' ORDER BY id DESC LIMIT 5 OFFSET $1",offset)
        if not rows:
            await q.message.reply_text("سفارش VIP در این صفحه وجود ندارد.",reply_markup=kb([[("↩️ پنل مالک","owner_panel")]])); return
        for row_index,row in enumerate(rows):
            if row_index: await asyncio.sleep(1.05)
            await q.message.reply_text("👑 سفارش VIP #"+str(row["id"])+"\nآیدی عددی: "+str(row["user_id"])+"\nآیدی RAMURE: /"+str(row["public_id"] or "—")+"\nپلن: "+str(row["plan_code"])+" · روش: "+str(row["method"])+"\nریال: "+str(row["amount_rial"])+" · Stars: "+str(row["amount_stars"])+" · TON: "+str(row["amount_ton"]),
                reply_markup=kb([[("تأیید","vipapprove:"+str(row["id"])),("رد","vipreject:"+str(row["id"]))]]))
        nav=[]
        if offset>0: nav.append(("⬅️ قبلی","owner_vip_orders:"+str(max(0,offset-5))))
        if offset+5<total: nav.append(("بعدی ➡️","owner_vip_orders:"+str(offset+5)))
        nav.append(("↩️ پنل مالک","owner_panel"))
        await asyncio.sleep(1.05)
        await q.message.reply_text("سفارش‌های VIP · "+str(offset+1)+" تا "+str(min(offset+5,total))+" از "+str(total),reply_markup=kb([nav]))
    elif data == "diamond_transfer":
        if tg != OWNER_ID:
            await q.message.reply_text("فقط مالک اجازه انتقال موجودی داره.")
            return
        await set_state(tg, "owner_transfer_public")
        await q.message.reply_text("شناسه حروفی RAMURE یا آیدی عددی تلگرام کاربر رو وارد کن.", reply_markup=ReplyKeyboardRemove())
    elif data == "owner_transfer_cancel":
        if tg != OWNER_ID:
            await q.answer("فقط مالک اجازه دسترسی دارد.", show_alert=True); return
        await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
        await q.message.reply_text("انتقال لغو شد؛ موجودی تغییری نکرد.", reply_markup=HOME)
    elif data == "owner_transfer_confirm":
        if tg != OWNER_ID:
            await q.answer("فقط مالک اجازه دسترسی دارد.", show_alert=True); return
        pending = await p.fetchrow("SELECT state,state_data FROM users WHERE tg_id=$1", tg)
        try:
            if not pending or pending["state"] != "owner_transfer_confirm":
                raise ValueError("missing confirmation")
            target_part, amount_part = str(pending["state_data"] or "").split(":", 1)
            target_id, amount = int(target_part), int(amount_part)
            if target_id < 1 or amount < 1:
                raise ValueError("invalid values")
        except (TypeError, ValueError):
            await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
            await q.message.reply_text("اطلاعات انتقال معتبر نیست؛ دوباره از اول شروع کن.", reply_markup=HOME)
            return
        target = await get_user(target_id)
        if not target:
            await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
            await q.message.reply_text("کاربر پیدا نشد؛ انتقال انجام نشد.", reply_markup=HOME)
            return
        current_balance = int(target.get("diamonds") or 0)
        if amount > 9223372036854775807 - current_balance:
            await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
            await q.message.reply_text("موجودی مقصد به سقف مجاز رسیده؛ انتقال انجام نشد.", reply_markup=HOME)
            return
        transfer_ref = "owner:"+str(tg)+":"+secrets.token_hex(8)
        await add_diamonds(target_id, amount, "owner_transfer", transfer_ref, "انتقال مستقیم توسط مالک")
        await p.execute("UPDATE users SET state='',state_data='' WHERE tg_id=$1", tg)
        target = await get_user(target_id)
        balance = await p.fetchval("SELECT diamonds FROM users WHERE tg_id=$1", target_id)
        await owner_archive("diamond_transfer", target_id, target.get("public_id"), None,
            "انتقال الماس توسط مالک · مالک عددی: "+str(tg)+" · گیرنده عددی: "+str(target_id)+
            " · شناسه RAMURE گیرنده: /"+str(target.get("public_id") or "—")+
            " · تعداد: "+str(amount)+" · موجودی پس از انتقال: "+str(balance),
            source_key="owner-transfer:"+transfer_ref)
        await q.message.reply_text(str(amount)+" الماس به موجودی کاربر اضافه شد.\nآیدی عددی: "+str(target_id)+
            "\nشناسه RAMURE: /"+str(target.get("public_id") or "—")+"\nموجودی فعلی: "+str(balance), reply_markup=HOME)
        try:
            await context.bot.send_message(target_id, "💎 "+str(amount)+" الماس از طرف مالک به حسابت اضافه شد.")
        except Exception:
            pass
    elif data == "diamond_topups" or data.startswith("diamond_topups:"):
        if not OWNER_ID or tg != OWNER_ID:
            await q.message.reply_text("فقط مالک اجازه بررسی پرداخت داره."); return
        offset=max(0,int(data.split(":",1)[1])) if ":" in data and data.split(":",1)[1].isdigit() else 0
        total=int(await p.fetchval("SELECT COUNT(*) FROM diamond_topups WHERE status='pending'") or 0)
        rows=await p.fetch("SELECT id,user_id,public_id,method,amount_diamonds,amount_ton,amount_rial FROM diamond_topups WHERE status='pending' ORDER BY id DESC LIMIT 5 OFFSET $1",offset)
        if not rows:
            await q.message.reply_text("درخواست شارژ در این صفحه وجود نداره.",reply_markup=kb([[("↩️ پنل مالک","owner_panel")]])); return
        for row_index,row in enumerate(rows):
            if row_index: await asyncio.sleep(1.05)
            expected=format(row["amount_rial"],",")+" ریال" if row["method"]=="rial" else fmt_ton(row["amount_ton"])+" TON"
            await q.message.reply_text(
                "درخواست #"+str(row["id"])+"\nآیدی عددی: "+str(row["user_id"])+
                "\nشناسه RAMURE: /"+str(row["public_id"] or "—")+"\nتعداد: "+str(row["amount_diamonds"])+
                " الماس\nمبلغ محاسبه‌شده: "+expected+
                "\nرسید در آرشیو رسیدها یا پیام ارسال‌شده به مالک قابل مشاهده است.",
                reply_markup=kb([[("تأیید","topupapprove:"+str(row["id"])),("رد","topupreject:"+str(row["id"]))]])
            )
        nav=[]
        if offset>0: nav.append(("⬅️ قبلی","diamond_topups:"+str(max(0,offset-5))))
        if offset+5<total: nav.append(("بعدی ➡️","diamond_topups:"+str(offset+5)))
        nav.append(("↩️ پنل مالک","owner_panel"))
        await asyncio.sleep(1.05)
        await q.message.reply_text("شارژهای در انتظار · "+str(offset+1)+" تا "+str(min(offset+5,total))+" از "+str(total),reply_markup=kb([nav]))
    elif data.startswith("topupapprove:") or data.startswith("topupreject:"):
        if tg != OWNER_ID:
            await q.answer("فقط مالک اجازه بررسی پرداخت داره.", show_alert=True)
            return
        order_id = int(data.split(":")[1])
        approve = data.startswith("topupapprove:")
        order = await review_diamond_topup(order_id, tg, approve)
        if not order:
            await q.message.reply_text("این درخواست قبلاً بررسی شده یا وجود نداره.")
            return
        result_text = "پرداخت تأیید شد و الماس‌ها شارژ شدند." if approve else "درخواست پرداخت رد شد؛ موجودی تغییری نکرد."
        await owner_archive("topup_review", order["user_id"], order.get("public_id"), order_id,
            result_text+" · روش: "+str(order.get("method"))+" · الماس: "+str(order.get("amount_diamonds"))+
            " · ریال: "+str(order.get("amount_rial"))+" · TON: "+str(order.get("amount_ton")),
            None, None, "diamond-review:"+str(order_id))
        await q.message.reply_text(result_text)
        try:
            await context.bot.send_message(order["user_id"], "💎 درخواست شارژ #"+str(order_id)+": "+result_text)
        except Exception:
            pass
    elif data=="home":
        await q.message.reply_text("منوی اصلی RAMURE 🌙",reply_markup=HOME)
    elif data=="ramuregram":
        await q.message.reply_text("🌐 <b>RAMUREgram</b>\n\nبخش ارتباط و سرگرمی؛ یکی از قابلیت‌ها رو انتخاب کن.",parse_mode=ParseMode.HTML,reply_markup=RAMUREGRAM_MENU)
    elif data=="profile":
        caption = await profile_text(tg)
        markup = kb([[("✏️ ویرایش","editprofile")], [("🏠 منو","home")]])
        me = await get_user(tg)
        if me and me.get("photo_id"):
            await context.bot.send_photo(chat_id=q.message.chat_id, photo=me["photo_id"],
                caption=caption, parse_mode=ParseMode.HTML, reply_markup=markup)
        else:
            await q.message.reply_text(caption,parse_mode=ParseMode.HTML,reply_markup=markup)
    elif data.startswith("view:"):
        person = await resolve_user_ref(data.split(":",1)[1])
        await send_profile_card(context.bot, q.message.chat_id, tg, person)
    elif data.startswith("dm:"):
        person = await resolve_user_ref(data.split(":",1)[1])
        target = person["tg_id"] if person else 0
        if not target:
            await q.message.reply_text("آیدی این کاربر پیدا نشد."); return
        if target == tg:
            await q.message.reply_text("نمی‌تونی به خودت پیام بدی."); return
        await set_state(tg, "direct_message", str(target))
        await q.message.reply_text("پیامت رو بنویس؛ آیدی حروفی تو همراه پیام برای گیرنده نمایش داده می‌شه.", reply_markup=ReplyKeyboardRemove())
    elif data=="friends": await friends_menu(update,context)
    elif data=="history": await history_menu(update,context)
    elif data=="random": await random_chat(update,context)
    elif data=="random_cancel":
        await p.execute("DELETE FROM random_queue WHERE tg_id=$1",tg)
        await q.message.reply_text("از صف چت تصادفی خارج شدی.",reply_markup=HOME)
    elif data=="daily": await daily_question(update,context)
    elif data=="starter":
        prompts=["اگه می‌تونستی همین الان هرجای دنیا باشی، کجا بودی؟","چه چیزی سریع حالت رو خوب می‌کنه؟","آخرین چیزی که واقعاً ذوقت رو زیاد کرد چی بود؟","آدم‌ها معمولاً چه چیزی رو درباره‌ات اشتباه حدس می‌زنن؟","ترجیح می‌دی شب‌گردی یا صبح زود؟"]
        await q.message.reply_text("💬 شروع‌کننده مکالمه:\n"+secrets.choice(prompts),reply_markup=kb([[ ("یکی دیگه 🎲","starter") ]]))
    elif data=="verifyme":
        await p.execute("INSERT INTO verification_requests(user_id,status) VALUES($1,'pending') ON DUPLICATE KEY UPDATE created_at=CURRENT_TIMESTAMP",tg)
        await q.message.reply_text("درخواست نشان تأییدت ثبت شد؛ بعد از بررسی مدیر نتیجه اعلام می‌شه.",reply_markup=HOME)
        for admin_id in ADMIN_IDS:
            try: await context.bot.send_message(admin_id,f"🔎 درخواست تأیید از کاربر <code>{tg}</code>",parse_mode=ParseMode.HTML)
            except Exception: pass
    elif data.startswith("verifyok:"):
        if tg not in ADMIN_IDS: await q.answer("دسترسی مدیر لازم است.",show_alert=True); return
        vid=int(data.split(":")[1]); req=await p.fetchrow("SELECT user_id FROM verification_requests WHERE id=$1 AND status='pending'",vid)
        if req:
            await p.execute("UPDATE users SET verified=1 WHERE tg_id=$1",req["user_id"])
            await p.execute("UPDATE verification_requests SET status='approved' WHERE id=$1",vid)
            await context.bot.send_message(req["user_id"],"☑️ پروفایلت تأیید شد.")
            await q.message.reply_text("نشان تأیید فعال شد.")
    elif data=="adminpanel": await admin_panel(update,context)
    elif data=="editprofile":
        await q.message.reply_text("کدوم بخش رو تغییر بدیم؟",reply_markup=kb([[("اسم","edit:alias"),("شهر","edit:city")],[("بیو","edit:bio"),("علایق","edit:interests")],[("جنسیت","edit:gender"),("موقعیت","edit:location")],[("عکس پروفایل","edit:photo"),("وضعیت","edit:status")]]))
    elif data.startswith("edit:"):
        field=data.split(":")[1]
        if field=="status":
            await set_state(tg,"edit_status"); await q.message.reply_text("وضعیت کوتاهت رو بنویس (حداکثر ۱۲۰ کاراکتر).")
        elif field=="photo":
            await set_state(tg,"edit_photo"); await q.message.reply_text("عکس جدیدت رو بفرست.")
        elif field=="gender":
            await set_state(tg,"edit_gender"); await q.message.reply_text("جنسیتت رو انتخاب کن.", reply_markup=GENDER_KB)
        elif field=="location":
            await set_state(tg,"edit_location"); await q.message.reply_text("موقعیتت رو بفرست.", reply_markup=LOC_KB)
        elif field=="city":
            await set_state(tg,"edit_city"); await q.message.reply_text("اسم شهر جدیدت رو بنویس؛ برای لغو «رد» رو بفرست.", reply_markup=ReplyKeyboardRemove())
        else:
            await set_state(tg,"edit_"+field); await q.message.reply_text("مقدار جدید رو بفرست.")
    elif data=="lookup":
        await lookup_profile(update,context)
    elif data=="discover":
        context.user_data["discover_filter"] = "online"
        await discover(update,context)
    elif data.startswith("filter:"):
        mode = data.split(":",1)[1]
        context.user_data["discover_filter"] = mode
        me = await get_user(tg)
        if mode == "nearby" and (me["latitude"] is None or me["longitude"] is None):
            await q.message.reply_text("اول موقعیتت رو از ویرایش پروفایل ثبت کن."); return
        if mode == "city" and not me["city"]:
            await q.message.reply_text("اول شهرت رو در پروفایلت ثبت کن."); return
        if mode == "same_age" and not me["age"]:
            await q.message.reply_text("🎂 اول سنت رو در پروفایل ثبت کن تا افراد هم‌سن رو پیدا کنم."); return
        await discover(update,context)
    elif data=="requests":
        await requests_menu(update,context)
    elif data=="inbox":
        await inbox_menu(update,context)
    elif data=="directinbox":
        await direct_inbox_menu(update,context)
    elif data=="confession":
        await confession_board(update,context)
    elif data=="support_menu":
        await support_menu(update,context)
    elif data=="home":
        await q.message.reply_text("منوی اصلی RAMURE",reply_markup=HOME)
    elif data=="support_new":
        await set_state(tg,"support_new")
        await q.message.reply_text("پیامت رو برای پشتیبانی بنویس. آیدی عددی و شناسه RAMURE فقط برای مدیران نمایش داده می‌شه.",reply_markup=ReplyKeyboardRemove())
    elif data.startswith("supportreply:"):
        if tg not in ADMIN_IDS:
            await q.answer("دسترسی مدیر لازم است.",show_alert=True); return
        tid=int(data.split(":")[1])
        await set_state(tg,"support_admin_reply:"+str(tid))
        await q.message.reply_text("پاسخ تیکت رو بنویس.")
    elif data.startswith("supportuser:"):
        tid=int(data.split(":")[1])
        ticket=await p.fetchrow("SELECT id FROM support_tickets WHERE id=$1 AND user_id=$2",tid,tg)
        if ticket:
            await set_state(tg,"support_user_reply:"+str(tid))
            await q.message.reply_text("پیامت رو برای ادامه همین تیکت بنویس.")

    elif data=="mylink":
        await mylink(update,context)
    elif data=="settings":
        await settings(update,context)
    elif data=="privacy":
        await q.message.reply_text("چه کسانی پروفایلت رو ببینن؟",reply_markup=kb([[("همه کاربران","privacy:public"),("فقط دوستان","privacy:friends")]]))
    elif data.startswith("privacy:"):
        scope=data.split(":",1)[1]
        if scope not in ("public","friends"): await q.answer("گزینه معتبر نیست.",show_alert=True); return
        await p.execute("UPDATE users SET profile_scope=$2 WHERE tg_id=$1",tg,scope)
        await q.message.reply_text("سطح نمایش پروفایلت تغییر کرد.",reply_markup=HOME)
    elif data=="togglehidden":
        await p.execute("UPDATE users SET hidden=NOT hidden WHERE tg_id=$1",tg)
        u=await get_user(tg); await q.message.reply_text("پروفایلت "+("مخفی شد." if u["hidden"] else "دوباره نمایان شد."),reply_markup=HOME)
    elif data=="clear_location":
        await p.execute("UPDATE users SET latitude=NULL,longitude=NULL WHERE tg_id=$1",tg)
        await q.message.reply_text("موقعیت ذخیره‌شده پاک شد.",reply_markup=HOME)
    elif data=="deleteconfirm":
        await q.message.reply_text("حذف کامل پروفایل، پیام‌ها و ارتباط‌ها برگشت‌پذیر نیست.",reply_markup=kb([[("بله، حذف کن","deleteyes"),("انصراف","settings")]]))
    elif data=="deleteyes":
        await p.execute("DELETE FROM users WHERE tg_id=$1",tg)
        await q.message.reply_text("حسابت حذف شد. برای شروع دوباره /start رو بزن.")
    elif data=="admin_verifications":
        if tg not in ADMIN_IDS: await q.answer("دسترسی مدیر لازم است.",show_alert=True); return
        await admin_panel(update,context)
    elif data=="blocked":
        rows=await p.fetch("SELECT u.tg_id,u.alias FROM blocks b JOIN users u ON u.tg_id=b.blocked WHERE b.blocker=$1",tg)
        if not rows: await q.message.reply_text("لیست بلاک خالیه.")
        for x in rows: await q.message.reply_text(esc(x["alias"] or "کاربر"),parse_mode=ParseMode.HTML,reply_markup=kb([[("رفع بلاک","unblock:"+str(x["tg_id"]))]]))
    elif data.startswith("unblock:"):
        await p.execute("DELETE FROM blocks WHERE blocker=$1 AND blocked=$2",tg,int(data.split(":")[1]))
        await q.message.reply_text("رفع بلاک انجام شد.")
    elif data.startswith("like:"):
        person = await resolve_user_ref(data.split(":",1)[1])
        other = person["tg_id"] if person else 0
        if not other:
            await q.message.reply_text("این آیدی معتبر نیست یا پیدا نشد."); return
        if other == tg:
            await q.answer("نمی‌تونی خودت رو لایک کنی.", show_alert=True); return
        target = await p.fetchrow("SELECT tg_id FROM users WHERE tg_id=$1 AND alias IS NOT NULL AND hidden=false", other)
        if not target:
            await q.answer("این پروفایل دیگه در دسترس نیست.", show_alert=True); return
        blocked = await p.fetchval("SELECT EXISTS(SELECT 1 FROM blocks WHERE (blocker=$1 AND blocked=$2) OR (blocker=$2 AND blocked=$1))", tg, other)
        if blocked:
            await q.answer("امکان لایک کردن این کاربر وجود نداره.", show_alert=True); return
        exists = await p.fetchval("SELECT EXISTS(SELECT 1 FROM likes WHERE liker=$1 AND liked=$2)", tg, other)
        if exists:
            await p.execute("DELETE FROM likes WHERE liker=$1 AND liked=$2", tg, other)
            await q.answer("لایکت برداشته شد.")
        else:
            await p.execute("INSERT INTO likes(liker,liked) VALUES($1,$2) ON DUPLICATE KEY UPDATE liker=liker", tg, other)
            mutual=await p.fetchval("SELECT EXISTS(SELECT 1 FROM likes WHERE liker=$1 AND liked=$2)",other,tg)
            if mutual:
                await q.message.reply_text("💚 لایک دوطرفه شد! برای اضافه‌شدن به دوستان، از دکمه «افزودن به دوستان» درخواست بفرست.")
                try: await context.bot.send_message(other,"💚 لایک شما دوطرفه شد؛ اگر مایلید از پروفایل هم درخواست دوستی بفرستید.")
                except Exception: pass
            try: await context.bot.send_message(other,"🖤 یک نفر به پروفایلت علاقه نشون داده. هویتش تا وقتی علاقه دوطرفه نشه مخفی می‌مونه. برای دیدن آمار، بخش «ردپا» رو باز کن.")
            except Exception: pass
            await q.answer("لایک ثبت شد ❤️")
    elif data == "friendrequests":
        await friend_requests_menu(update, context)
    elif data.startswith("friendadd:"):
        person = await resolve_user_ref(data.split(":",1)[1])
        other = person["tg_id"] if person else 0
        if not other or other == tg:
            await q.message.reply_text("این آیدی معتبر نیست.")
        else:
            blocked = await p.fetchval("SELECT EXISTS(SELECT 1 FROM blocks WHERE (blocker=$1 AND blocked=$2) OR (blocker=$2 AND blocked=$1))", tg, other)
            already = await p.fetchval("SELECT EXISTS(SELECT 1 FROM friends WHERE (user1=$1 AND user2=$2) OR (user1=$2 AND user2=$1))", tg, other)
            pending = await p.fetchval("SELECT EXISTS(SELECT 1 FROM friend_requests WHERE sender=$1 AND receiver=$2 AND status='pending')", tg, other)
            reverse = await p.fetchval("SELECT EXISTS(SELECT 1 FROM friend_requests WHERE sender=$1 AND receiver=$2 AND status='pending')", other, tg)
            if blocked:
                await q.message.reply_text("امکان ارسال درخواست دوستی به این کاربر وجود نداره.")
            elif already:
                await q.message.reply_text("این کاربر از قبل در فهرست دوستانته.")
            elif reverse:
                a,b=sorted((tg,other))
                await p.execute("INSERT INTO friends(user1,user2) VALUES($1,$2) ON DUPLICATE KEY UPDATE user1=user1",a,b)
                await p.execute("UPDATE friend_requests SET status='accepted' WHERE sender=$1 AND receiver=$2",other,tg)
                await q.message.reply_text("💚 درخواست دوستی متقابل بود؛ هر دو به فهرست دوستان اضافه شدید.")
                try: await context.bot.send_message(other,"💚 درخواست دوستی‌ات پذیرفته شد؛ این کاربر به فهرست دوستانت اضافه شد.")
                except Exception: pass
            elif pending:
                await q.message.reply_text("درخواست دوستی قبلاً فرستاده شده.")
            else:
                await p.execute("INSERT INTO friend_requests(sender,receiver,status) VALUES($1,$2,'pending') ON DUPLICATE KEY UPDATE status='pending',created_at=CURRENT_TIMESTAMP",tg,other)
                me = await get_user(tg)
                pid = me.get("public_id") or ""
                await q.message.reply_text("💚 درخواست دوستی فرستاده شد.")
                try:
                    await context.bot.send_message(
                        other,
                        f"💚 درخواست دوستی از @{esc(pid)} دریافت کردی.",
                        parse_mode=ParseMode.HTML,
                        reply_markup=kb([[("👤 دیدن پروفایل",f"view:{pid}")],
                                         [("قبول درخواست","friendaccept:"+pid),("رد درخواست","frienddecline:"+pid)],
                                         [("💚 درخواست‌های دوستی","friendrequests")]])
                    )
                except Exception:
                    log.warning("Could not notify friend request recipient %s", other)
    elif data.startswith("friendaccept:"):
        person = await resolve_user_ref(data.split(":",1)[1])
        other = person["tg_id"] if person else 0
        pending = await p.fetchval("SELECT EXISTS(SELECT 1 FROM friend_requests WHERE sender=$1 AND receiver=$2 AND status='pending')",other,tg) if other else False
        if not pending:
            await q.message.reply_text("درخواست دوستی معتبر یا در انتظار نیست.")
        else:
            blocked = await p.fetchval("SELECT EXISTS(SELECT 1 FROM blocks WHERE (blocker=$1 AND blocked=$2) OR (blocker=$2 AND blocked=$1))",tg,other)
            if blocked:
                await p.execute("UPDATE friend_requests SET status='declined' WHERE sender=$1 AND receiver=$2",other,tg)
                await q.message.reply_text("به‌دلیل مسدودبودن ارتباط، درخواست پذیرفته نشد.")
            else:
                a,b=sorted((tg,other))
                await p.execute("INSERT INTO friends(user1,user2) VALUES($1,$2) ON DUPLICATE KEY UPDATE user1=user1",a,b)
                await p.execute("UPDATE friend_requests SET status='accepted' WHERE sender=$1 AND receiver=$2",other,tg)
                await q.message.reply_text("💚 درخواست پذیرفته شد؛ این کاربر به فهرست دوستانت اضافه شد.")
                try: await context.bot.send_message(other,"💚 درخواست دوستی‌ات پذیرفته شد؛ هر دو در فهرست دوستان RAMURE هستید.")
                except Exception: pass
    elif data.startswith("frienddecline:"):
        person = await resolve_user_ref(data.split(":",1)[1])
        other = person["tg_id"] if person else 0
        if other:
            await p.execute("UPDATE friend_requests SET status='declined' WHERE sender=$1 AND receiver=$2 AND status='pending'",other,tg)
        await q.message.reply_text("درخواست دوستی رد شد.")
    elif data.startswith("request:"):
        person = await resolve_user_ref(data.split(":",1)[1])
        other = person["tg_id"] if person else 0
        if not other:
            await q.message.reply_text("این آیدی معتبر نیست یا پیدا نشد."); return
        if other == tg:
            await q.message.reply_text("نمی‌تونی برای خودت درخواست بفرستی."); return
        target=await p.fetchrow("SELECT tg_id FROM users WHERE tg_id=$1 AND alias IS NOT NULL AND hidden=false",other)
        if not target:
            await q.message.reply_text("این پروفایل دیگه در دسترس نیست."); return
        blocked=await p.fetchval("SELECT EXISTS(SELECT 1 FROM blocks WHERE (blocker=$1 AND blocked=$2) OR (blocker=$2 AND blocked=$1))",tg,other)
        if blocked:
            await q.message.reply_text("امکان ارسال درخواست به این کاربر وجود نداره."); return
        active=await p.fetchval("SELECT EXISTS(SELECT 1 FROM chats WHERE active=true AND ((user1=$1 AND user2=$2) OR (user1=$2 AND user2=$1)))",tg,other)
        if active:
            await q.message.reply_text("شما در حال حاضر با هم چت فعالی دارید."); return
        exists=await p.fetchval("SELECT EXISTS(SELECT 1 FROM requests WHERE sender=$1 AND receiver=$2 AND status='pending')",tg,other)
        if exists:
            await q.message.reply_text("درخواستت قبلاً فرستاده شده."); return
        charged, vip_free = await charge_one_diamond(tg, "request:"+secrets.token_urlsafe(18), "هزینه ارسال درخواست چت در RAMUREgram")
        if not charged:
            await q.message.reply_text("برای ارسال درخواست چت به ۱ الماس نیاز داری. از بخش «💎 موجودی» می‌تونی موجودی‌ات رو افزایش بدی یا VIP بخری.")
            return
        await p.execute("INSERT INTO requests(sender,receiver) VALUES($1,$2) ON CONFLICT(sender,receiver) DO UPDATE SET status='pending',created_at=now()",tg,other)
        await q.message.reply_text("درخواست چت فرستاده شد 🌙"+(" با اشتراک VIP الماسی کسر نشد." if vip_free and tg != OWNER_ID else " هزینه‌ای از الماس کسر نشد." if tg == OWNER_ID else " ۱ الماس مصرف شد."))
        try:
            await context.bot.send_message(other,"💬 یک درخواست چت ناشناس داری.",reply_markup=kb([[("مشاهده درخواست‌ها","requests")]]))
        except Exception:
            log.warning("Could not notify request recipient %s", other)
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
                await context.bot.send_message(uid,"🌙 درخواست پذیرفته شد. الان به‌صورت ناشناس متصل شدی. پیام بفرست؛ برای پایان چت، دکمه «🛑 قطع مکالمه» پایین صفحه رو بزن.",reply_markup=ACTIVE_HOME)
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
            await q.message.reply_text(f"🎭 این پروفایل متعلق به {esc(target['alias'])} بود.",parse_mode=ParseMode.HTML)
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
    if not await require_sponsor(update, context):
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
    if tg != OWNER_ID and message.text and contains_external_contact(message.text):
        await message.reply_text("🚫 ارسال آیدی، نام کاربری تلگرام، شماره تماس یا لینک در چت مجاز نیست.")
        return
    if tg != OWNER_ID and message.caption and contains_external_contact(message.caption):
        await message.reply_text("🚫 ارسال آیدی، نام کاربری تلگرام، شماره تماس یا لینک در چت مجاز نیست.")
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
    if not await require_sponsor(update, context):
        return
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
    lines=[f"{i+1}. {esc(x['alias'])} — {x['points']} امتیاز" for i,x in enumerate(rows)]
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


async def whisper_inline(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Inline-mode whisper: works in groups where RAMURE is not a member."""
    query = update.inline_query
    if not query:
        return
    match = re.fullmatch(r"(?s)(.{1,500}?)\s+@(\d{5,20})", (query.query or "").strip())
    if not match:
        hint = InlineQueryResultArticle(
            id="whisper-help",
            title="نجوا با RAMURE",
            description="بنویس: متن پیام @آیدی‌عددی",
            input_message_content=InputTextMessageContent("🔒 برای ارسال نجوا، در حالت نوشتن پیام عبارت @RAMUREBOT متن پیام @آیدی‌عددی را وارد کن.")
        )
        await query.answer([hint], cache_time=1, is_personal=True)
        return
    body = match.group(1).strip()
    target_id = int(match.group(2))
    sender_id = int(query.from_user.id)
    if not body or len(body) > 500 or (sender_id != OWNER_ID and contains_external_contact(body)):
        await query.answer([], cache_time=1, is_personal=True)
        return
    if sender_id == target_id:
        await query.answer([], cache_time=1, is_personal=True)
        return
    if not await sponsor_member(context.bot, sender_id):
        result = InlineQueryResultArticle(
            id="whisper-sponsor",
            title="ابتدا عضو کانال RAMURE شو",
            description="برای استفاده از نجوا، عضویت در کانال اسپانسر لازمه.",
            input_message_content=InputTextMessageContent("🔒 برای استفاده از نجوا، ابتدا در کانال RAMURE عضو شو و دوباره تلاش کن.")
        )
        await query.answer([result], cache_time=1, is_personal=True)
        return
    p = await db()
    sender = await get_user(sender_id)
    target = await get_user(target_id)
    if not sender or not sender.get("alias"):
        result = InlineQueryResultArticle(
            id="whisper-start",
            title="ابتدا ربات RAMURE را Start کن",
            description="حساب و پروفایل RAMURE باید ساخته شده باشد.",
            input_message_content=InputTextMessageContent("برای استفاده از نجوا، ابتدا ربات RAMURE را Start کن.")
        )
        await query.answer([result], cache_time=1, is_personal=True)
        return
    if not target or not target.get("alias") or target.get("hidden"):
        await query.answer([], cache_time=1, is_personal=True)
        return
    blocked = await p.fetchval(
        "SELECT EXISTS(SELECT 1 FROM blocks WHERE (blocker=$1 AND blocked=$2) OR (blocker=$2 AND blocked=$1))",
        sender_id, target_id
    )
    if blocked:
        await query.answer([], cache_time=1, is_personal=True)
        return
    await p.execute("DELETE FROM whisper_queue WHERE created_at < DATE_SUB(NOW(), INTERVAL 1 DAY)")
    token = secrets.token_hex(16)
    await p.execute(
        "INSERT INTO whisper_queue(token,sender_id,target_id,body) VALUES($1,$2,$3,$4)",
        token, sender_id, target_id, body
    )
    result = InlineQueryResultArticle(
        id=token,
        title="🔒 ارسال نجوا به‌صورت خصوصی",
        description="متن پیام در گروه نمایش داده نمی‌شود؛ فقط به دایرکت گیرنده می‌رود.",
        input_message_content=InputTextMessageContent("🔒")
    )
    await query.answer([result], cache_time=0, is_personal=True)


async def whisper_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chosen = update.chosen_inline_result
    if not chosen or not re.fullmatch(r"[0-9a-f]{32}", chosen.result_id or ""):
        return
    sender_id = int(chosen.from_user.id)
    p = await db()
    row = await p.fetchrow(
        "SELECT * FROM whisper_queue WHERE token=$1 AND sender_id=$2 AND status='pending'",
        chosen.result_id, sender_id
    )
    if not row:
        return
    claimed = await p.execute("UPDATE whisper_queue SET status='sending' WHERE token=$1 AND status='pending'", chosen.result_id)
    if claimed != 1:
        return
    try:
        if not await sponsor_member(context.bot, int(row["target_id"])):
            await context.bot.send_message(sender_id, "نجوا ارسال نشد؛ گیرنده باید عضو کانال RAMURE باشد.")
            await p.execute("UPDATE whisper_queue SET status='failed' WHERE token=$1", chosen.result_id)
            return
        await context.bot.send_message(
            chat_id=int(row["target_id"]),
            text="💬 <b>یک نجوا از طریق RAMURE</b>\n\n" + esc(row["body"]),
            parse_mode=ParseMode.HTML
        )
        await p.execute("UPDATE whisper_queue SET status='sent',body='' WHERE token=$1", chosen.result_id)
        try:
            await context.bot.send_message(sender_id, "✅ نجوا به‌صورت خصوصی ارسال شد.")
        except Exception:
            pass
    except Exception:
        log.exception("Whisper delivery failed for sender %s / target %s", sender_id, row["target_id"])
        await p.execute("UPDATE whisper_queue SET status='failed',body='' WHERE token=$1", chosen.result_id)
        try:
            await context.bot.send_message(sender_id, "نجوا ارسال نشد. گیرنده باید قبلاً ربات RAMURE را Start کرده باشد و امکان دریافت پیام خصوصی از ربات را داشته باشد.")
        except Exception:
            pass


async def capture_owner_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message=update.effective_message; user=update.effective_user
    if not message or not user or user.id != OWNER_ID or not OWNER_ID: return
    u=await get_user(user.id)
    if not u or u.get("state") != "owner_broadcast_content": return
    context.user_data["skip_broadcast_capture"]=True
    context.user_data["skip_relay"]=True
    if message.text and message.text.strip() in ("لغو","انصراف"):
        await reset_section_state(user.id); await message.reply_text("ارسال همگانی لغو شد.",reply_markup=HOME); return
    p=await db()
    row=await p.fetchrow("INSERT INTO owner_broadcasts(source_chat_id,source_message_id,status) VALUES($1,$2,'draft') RETURNING id",message.chat_id,message.message_id)
    await reset_section_state(user.id)
    job_id=row["id"]
    await message.reply_text("محتوا دریافت شد. روش ارسال رو انتخاب کن:",reply_markup=kb([[("🚀 ارسال فوری","owner_broadcast_now:"+str(job_id))],[("⏰ زمان‌بندی","owner_broadcast_schedule:"+str(job_id))],[("❌ لغو","owner_broadcast_cancel:"+str(job_id))]]))

async def owner_broadcast_worker(application: Application):
    while True:
        try:
            p=await db(); now=int(datetime.now(timezone.utc).timestamp())
            due=await p.fetch("SELECT * FROM owner_broadcasts WHERE status IN ('queued','scheduled') AND scheduled_at IS NOT NULL AND scheduled_at<=$1 ORDER BY scheduled_at,id LIMIT 3",now)
            for job in due:
                claimed=await p.execute("UPDATE owner_broadcasts SET status='sending' WHERE id=$1 AND status IN ('queued','scheduled')",job["id"])
                if not claimed: continue
                users=await p.fetch("SELECT tg_id FROM users ORDER BY tg_id"); sent=failed=0
                for target in users:
                    try:
                        await application.bot.copy_message(chat_id=target["tg_id"],from_chat_id=job["source_chat_id"],message_id=job["source_message_id"]); sent+=1
                    except Exception as exc:
                        failed+=1; log.info("Broadcast %s failed for %s: %s",job["id"],target["tg_id"],exc)
                    await asyncio.sleep(0.05)
                await p.execute("UPDATE owner_broadcasts SET status='done',sent_count=$2,failed_count=$3 WHERE id=$1",job["id"],sent,failed)
                await application.bot.send_message(OWNER_ID,"📨 گزارش ارسال همگانی #"+str(job["id"])+"\n✅ موفق: "+str(sent)+"\n⚠️ ناموفق: "+str(failed))
        except Exception: log.exception("Owner broadcast worker iteration failed")
        await asyncio.sleep(5)

async def _ramure_post_init(application: Application):
    # Initialize MariaDB schema and migrations before polling starts.
    await db()
    application.create_task(owner_broadcast_worker(application), name="owner-broadcast-worker")
    log.info("RAMURE bot initialized; polling is starting")


def main():
    application = Application.builder().token(BOT_TOKEN).post_init(_ramure_post_init).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(InlineQueryHandler(whisper_inline))
    application.add_handler(ChosenInlineResultHandler(whisper_chosen))
    application.add_handler(CommandHandler("myid", myid))
    application.add_handler(CommandHandler("owner", owner_panel))
    application.add_handler(CommandHandler("profile", profile))
    application.add_handler(MessageHandler(filters.ALL, capture_owner_broadcast), group=-1)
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
