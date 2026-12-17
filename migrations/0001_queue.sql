CREATE TABLE tasks (
    seq INTEGER PRIMARY KEY,
    task_id TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    trace_id TEXT NOT NULL,
    question TEXT NOT NULL,
    as_of TEXT NOT NULL,
    related_ids TEXT NOT NULL,
    conversation_id TEXT,
    status TEXT NOT NULL CHECK (status IN ('ready','running','paused','review_required','completed','failed')),
    version INTEGER NOT NULL DEFAULT 1,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    lease_owner TEXT,
    lease_seconds INTEGER,
    lease_until TEXT,
    heartbeat_at TEXT,
    checkpoint TEXT,
    result TEXT,
    error TEXT,
    CHECK ((status = 'running') = (lease_owner IS NOT NULL)),
    CHECK ((status = 'running') = (lease_until IS NOT NULL)),
    CHECK ((status = 'completed') = (result IS NOT NULL)),
    CHECK ((status = 'failed') = (error IS NOT NULL))
);
CREATE INDEX tasks_fifo ON tasks(status, seq);
CREATE INDEX tasks_expiry ON tasks(lease_until) WHERE status = 'running';
CREATE TABLE queue_control (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    version INTEGER NOT NULL,
    research INTEGER NOT NULL CHECK (research IN (0,1)),
    emergency INTEGER NOT NULL CHECK (emergency IN (0,1))
);
INSERT INTO queue_control VALUES (1,0,0,0);
CREATE TABLE queue_commands (
    operation TEXT NOT NULL,
    command_key TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    response TEXT NOT NULL,
    PRIMARY KEY (operation, command_key)
);
CREATE TABLE runtime_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    at TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    summary TEXT NOT NULL,
    trace_id TEXT NOT NULL,
    UNIQUE (resource_id, version)
);
CREATE TABLE queue_control_audit (
    version INTEGER PRIMARY KEY,
    action TEXT NOT NULL,
    scope TEXT NOT NULL,
    reason TEXT NOT NULL,
    event_id INTEGER NOT NULL UNIQUE REFERENCES runtime_events(id)
);
