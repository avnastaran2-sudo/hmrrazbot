import worker from "../worker.js";
import { createClient } from "@libsql/client/web";

const schema = `
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (tg_id INTEGER PRIMARY KEY, alias TEXT, age INTEGER, city TEXT, bio TEXT DEFAULT '', interests TEXT DEFAULT '', gender TEXT DEFAULT '', photo_id TEXT, state TEXT DEFAULT '', state_data TEXT DEFAULT '', link_token TEXT UNIQUE NOT NULL, online_at INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0, created_at INTEGER DEFAULT (unixepoch() * 1000));
CREATE TABLE IF NOT EXISTS requests (id INTEGER PRIMARY KEY AUTOINCREMENT, sender INTEGER NOT NULL, receiver INTEGER NOT NULL, status TEXT DEFAULT 'pending', created_at INTEGER NOT NULL, UNIQUE(sender,receiver), FOREIGN KEY(sender) REFERENCES users(tg_id) ON DELETE CASCADE, FOREIGN KEY(receiver) REFERENCES users(tg_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS chats (id INTEGER PRIMARY KEY AUTOINCREMENT, user1 INTEGER NOT NULL, user2 INTEGER NOT NULL, active INTEGER DEFAULT 1, created_at INTEGER NOT NULL, FOREIGN KEY(user1) REFERENCES users(tg_id) ON DELETE CASCADE, FOREIGN KEY(user2) REFERENCES users(tg_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS blocks (blocker INTEGER NOT NULL, blocked INTEGER NOT NULL, PRIMARY KEY(blocker,blocked), FOREIGN KEY(blocker) REFERENCES users(tg_id) ON DELETE CASCADE, FOREIGN KEY(blocked) REFERENCES users(tg_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS reports (id INTEGER PRIMARY KEY AUTOINCREMENT, reporter INTEGER NOT NULL, reported INTEGER NOT NULL, reason TEXT, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS inbox (id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER NOT NULL, sender INTEGER NOT NULL, body TEXT, status TEXT DEFAULT 'new', created_at INTEGER NOT NULL, FOREIGN KEY(owner) REFERENCES users(tg_id) ON DELETE CASCADE, FOREIGN KEY(sender) REFERENCES users(tg_id) ON DELETE CASCADE);
CREATE INDEX IF NOT EXISTS users_discover_idx ON users(hidden,online_at);
CREATE INDEX IF NOT EXISTS requests_receiver_idx ON requests(receiver,status,created_at);
CREATE INDEX IF NOT EXISTS chats_active_idx ON chats(active,user1,user2);
CREATE INDEX IF NOT EXISTS inbox_owner_idx ON inbox(owner,id);
CREATE INDEX IF NOT EXISTS blocks_lookup_idx ON blocks(blocker,blocked);
`;

function d1Compat(client) {
  return {
    prepare(sql) {
      let args = [];
      const statement = {
        bind(...values) { args = values; return statement; },
        async first() {
          const r = await client.execute({ sql, args });
          return r.rows[0] ? { ...r.rows[0] } : null;
        },
        async all() {
          const r = await client.execute({ sql, args });
          return { results: r.rows.map(row => ({ ...row })) };
        },
        async run() {
          const r = await client.execute({ sql, args });
          return { success: true, meta: { changes: Number(r.rowsAffected || 0), last_row_id: Number(r.lastInsertRowid || 0) } };
        }
      };
      return statement;
    }
  };
}

let schemaReady;
export default async function handler(req, res) {
  if (req.method === "GET" && req.url === "/api/telegram") {
    res.status(200).send("Hamraz webhook is ready");
    return;
  }
  if (req.method !== "POST") { res.status(405).send("Method not allowed"); return; }
  const env = {
    BOT_TOKEN: process.env.BOT_TOKEN,
    BOT_USERNAME: process.env.BOT_USERNAME || "hmrrazbot",
    WEBHOOK_SECRET: process.env.WEBHOOK_SECRET
  };
  if (!env.BOT_TOKEN || !env.WEBHOOK_SECRET || !process.env.TURSO_DATABASE_URL || !process.env.TURSO_AUTH_TOKEN) {
    res.status(500).send("Missing server configuration");
    return;
  }
  if (req.headers["x-telegram-bot-api-secret-token"] !== env.WEBHOOK_SECRET) {
    res.status(401).send("Unauthorized");
    return;
  }
  const client = createClient({ url: process.env.TURSO_DATABASE_URL, authToken: process.env.TURSO_AUTH_TOKEN });
  try {
    schemaReady ||= client.executeMultiple(schema);
    await schemaReady;
    env.DB = d1Compat(client);
    const body = typeof req.body === "string" ? req.body : JSON.stringify(req.body || {});
    const request = new Request("https://local/telegram", {
      method: "POST",
      headers: { "content-type": "application/json", "X-Telegram-Bot-Api-Secret-Token": env.WEBHOOK_SECRET },
      body
    });
    const response = await worker.fetch(request, env);
    res.status(response.status).send(await response.text());
  } catch (error) {
    console.error("Hamraz handler error", error);
    res.status(500).send("Internal error");
  } finally {
    client.close();
  }
}
