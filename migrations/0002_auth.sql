CREATE TABLE sessions (
  token_hash TEXT PRIMARY KEY, csrf TEXT NOT NULL, expires INTEGER NOT NULL,
  credential_hash TEXT NOT NULL
);
CREATE TABLE access_audit (
  seq INTEGER PRIMARY KEY, at INTEGER NOT NULL, action TEXT NOT NULL, trace_id TEXT NOT NULL
);
CREATE TABLE worker_health (singleton INTEGER PRIMARY KEY CHECK(singleton=1), seen REAL NOT NULL);
