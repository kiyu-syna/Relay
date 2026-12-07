CREATE TABLE IF NOT EXISTS devices (
  device_id TEXT PRIMARY KEY,
  secret_hash TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  last_seen INTEGER NOT NULL,
  chat_id TEXT,
  chat_name TEXT,
  linked_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_devices_chat ON devices(chat_id);

CREATE TABLE IF NOT EXISTS link_codes (
  code TEXT PRIMARY KEY,
  device_id TEXT NOT NULL,
  expires_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS remote_actions (
  request_id TEXT PRIMARY KEY,
  device_id TEXT NOT NULL,
  chat_id TEXT NOT NULL,
  actions TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  confirmed_at INTEGER,
  claim_expires_at INTEGER,
  results TEXT
);
CREATE INDEX IF NOT EXISTS idx_actions_device ON remote_actions(device_id, status);

CREATE TABLE IF NOT EXISTS captions (
  request_id TEXT PRIMARY KEY,
  device_id TEXT NOT NULL,
  chat_id TEXT NOT NULL,
  message_id INTEGER NOT NULL,
  status TEXT NOT NULL,
  default_caption TEXT NOT NULL DEFAULT '',
  caption TEXT NOT NULL DEFAULT '',
  pinned INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_captions_msg ON captions(chat_id, message_id);

CREATE TABLE IF NOT EXISTS rate_limits (
  bucket TEXT PRIMARY KEY,
  count INTEGER NOT NULL,
  expires_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS device_prefs (
  device_id TEXT PRIMARY KEY,
  muted INTEGER NOT NULL DEFAULT 0,
  updated_at INTEGER NOT NULL
);
