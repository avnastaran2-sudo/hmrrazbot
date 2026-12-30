import os
import re
import secrets
import logging
from datetime import datetime, timezone

import asyncmy
from asyncmy.cursors import DictCursor
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, ContextTypes, filters

BOT_TOKEN = os.environ["BOT_TOKEN"]
MYSQL_HOST = os.getenv("MYSQL_HOST", "localhost")
MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3306"))
MYSQL_USER = os.environ["MYSQL_USER"]
MYSQL_PASSWORD = os.environ["MYSQL_PASSWORD"]
MYSQL_DATABASE = os.environ["MYSQL_DATABASE"]
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}
BOT_USERNAME = os.getenv("BOT_USERNAME", "hmrrazbot")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("hamraz")
pool = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
 tg_id BIGINT PRIMARY KEY, alias VARCHAR(120), age INT, city VARCHAR(255), bio TEXT DEFAULT '',
 interests TEXT, gender VARCHAR(40) DEFAULT '', photo_id TEXT, state VARCHAR(80) DEFAULT '', state_data TEXT,
 link_token VARCHAR(80) UNIQUE, online_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 hidden TINYINT(1) DEFAULT 0, created_at DATETIME DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS requests (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, sender BIGINT, receiver BIGINT,
 status VARCHAR(30) DEFAULT 'pending', created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 UNIQUE KEY requests_sender_receiver (sender, receiver),
 FOREIGN KEY (sender) REFERENCES users(tg_id) ON DELETE CASCADE,
 FOREIGN KEY (receiver) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS chats (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, user1 BIGINT, user2 BIGINT,
 active TINYINT(1) DEFAULT 1, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY (user1) REFERENCES users(tg_id) ON DELETE CASCADE,
 FOREIGN KEY (user2) REFERENCES users(tg_id) ON DELETE CASCADE,
 INDEX chats_users_idx (user1, user2, active)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS blocks (
 blocker BIGINT, blocked BIGINT, PRIMARY KEY(blocker, blocked),
 FOREIGN KEY (blocker) REFERENCES users(tg_id) ON DELETE CASCADE,
 FOREIGN KEY (blocked) REFERENCES users(tg_id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS reports (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, reporter BIGINT, reported BIGINT, reason TEXT,
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS inbox (
 id BIGINT AUTO_INCREMENT PRIMARY KEY, owner BIGINT, sender BIGINT, body TEXT,
 status VARCHAR(30) DEFAULT 'new', created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY (owner) REFERENCES users(tg_id) ON DELETE CASCADE,
 FOREIGN KEY (sender) REFERENCES users(tg_id) ON DELETE CASCADE,
 INDEX inbox_owner_idx (owner, status)
) ENGINE=InnoDB;
"""

def kb(rows):
    return InlineKeyboardMarkup([[InlineKeyboardButton(t, callback_data=d) for t,d in row] for row in rows])

HOME = kb([[("👤 پروفایل من","profile"),("🔎 پیدا کردن آدم‌ها","discover")],
           [("💌 درخواست‌های چت","requests"),("📥 صندوق پیام","inbox")],
           [("🔗 لینک ناشناس من","mylink"),("⚙️ تنظیمات","settings")]])


class MariaPool:
    def __init__(self, raw):
        self.raw = raw

    def acquire(self):
        return self.raw.acquire()

    async def _query(self, query, args, kind):
        returning = "RETURNING id" in query.upper()
        query = query.replace(" RETURNING id", "")
        if re.search(r"ON CONFLICT\\s*\\(sender\\s*,\\s*receiver\\)", query, re.I):
            query = re.sub(r"ON CONFLICT\\s*\\(sender\\s*,\\s*receiver\\)\\s*DO UPDATE SET status='pending',created_at=now\\(\\)", "ON DUPLICATE KEY UPDATE status='pending',created_at=CURRENT_TIMESTAMP", query, flags=re.I)
        elif re.search(r"ON CONFLICT\\s*\\(tg_id\\)\\s*DO NOTHING", query, re.I):
            query = re.sub(r"ON CONFLICT\\s*\\(tg_id\\)\\s*DO NOTHING", "ON DUPLICATE KEY UPDATE tg_id=tg_id", query, flags=re.I)
        elif re.search(r"ON CONFLICT\\s+DO NOTHING", query, re.I):
            query = re.sub(r"ON CONFLICT\\s+DO NOTHING", "ON DUPLICATE KEY UPDATE blocker=blocker", query, flags=re.I)
        ordered = []
        def param(match):
            ordered.append(args[int(match.group(1))-1])
            return "%s"
        query = re.sub(r"\$(\d+)", param, query)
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
    return pool
        sender_id=None
        async with p.acquire() as conn:
            await conn.begin()
            try:
                async with conn.cursor(DictCursor) as cur:
                    await cur.execute("SELECT * FROM requests WHERE id=%s AND receiver=%s AND status='pending' FOR UPDATE", (rid,tg))
                    r=await cur.fetchone()
                    if r:
                        await cur.execute("SELECT EXISTS(SELECT 1 FROM chats WHERE active=1 AND (user1 IN (%s,%s) OR user2 IN (%s,%s))) AS v", (tg,r["sender"],tg,r["sender"]))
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

