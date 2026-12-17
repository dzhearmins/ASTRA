CREATE TABLE notification_outbox (
    seq INTEGER PRIMARY KEY,
    delivery_id TEXT NOT NULL UNIQUE,
    command_key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('receipt','result','notice','proposal')),
    text TEXT NOT NULL CHECK (length(text)>0),
    link TEXT NOT NULL,
    expires_at TEXT,
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','sent','acknowledged','failed','unknown','expired')),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version>0),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 3),
    next_at TEXT,
    CHECK (kind!='proposal' OR expires_at IS NOT NULL),
    CHECK (status!='queued' OR attempts<3)
) STRICT;
CREATE INDEX notification_queue ON notification_outbox(status,seq);
CREATE INDEX notification_deadline ON notification_outbox(expires_at) WHERE expires_at IS NOT NULL;
