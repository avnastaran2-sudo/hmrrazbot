CREATE TABLE IF NOT EXISTS users (
  tg_id INTEGER PRIMARY KEY,
  alias TEXT,
  age INTEGER,
  city TEXT,
  bio TEXT DEFAULT '',
  interests TEXT DEFAULT '',
  gender TEXT DEFAULT '',
  photo_id TEXT,
  state TEXT DEFAULT '',
  state_data TEXT DEFAULT '',
  link_token TEXT UNIQUE NOT NULL,
  online_at INTEGER DEFAULT 0,
  hidden INTEGER DEFAULT 0,
  created_at INTEGER DEFAULT (unixepoch() * 1000)
);
CREATE TABLE IF NOT EXISTS requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sender INTEGER NOT NULL,
  receiver INTEGER NOT NULL,
  status TEXT DEFAULT 'pending',
  created_at INTEGER NOT NULL,
  UNIQUE(sender,receiver),
  FOREIGN KEY(sender) REFERENCES users(tg_id) ON DELETE CASCADE,
  FOREIGN KEY(receiver) REFERENCES users(tg_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS chats (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user1 INTEGER NOT NULL,
  user2 INTEGER NOT NULL,
  active INTEGER DEFAULT 1,
  created_at INTEGER NOT NULL,
  FOREIGN KEY(user1) REFERENCES users(tg_id) ON DELETE CASCADE,
  FOREIGN KEY(user2) REFERENCES users(tg_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS blocks (
  blocker INTEGER NOT NULL,
  blocked INTEGER NOT NULL,
  PRIMARY KEY(blocker,blocked),
  FOREIGN KEY(blocker) REFERENCES users(tg_id) ON DELETE CASCADE,
  FOREIGN KEY(blocked) REFERENCES users(tg_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  reporter INTEGER NOT NULL,
  reported INTEGER NOT NULL,
  reason TEXT,
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS inbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  owner INTEGER NOT NULL,
  sender INTEGER NOT NULL,
  body TEXT,
  status TEXT DEFAULT 'new',
  created_at INTEGER NOT NULL,
  FOREIGN KEY(owner) REFERENCES users(tg_id) ON DELETE CASCADE,
  FOREIGN KEY(sender) REFERENCES users(tg_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS users_discover_idx ON users(hidden,online_at);
CREATE INDEX IF NOT EXISTS requests_receiver_idx ON requests(receiver,status,created_at);
CREATE INDEX IF NOT EXISTS chats_active_idx ON chats(active,user1,user2);
CREATE INDEX IF NOT EXISTS inbox_owner_idx ON inbox(owner,id);
CREATE INDEX IF NOT EXISTS blocks_lookup_idx ON blocks(blocker,blocked);
