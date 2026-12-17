CREATE TABLE hermes_events (
    event_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL REFERENCES sim_companies(company_id),
    chain_id TEXT NOT NULL,
    step INTEGER NOT NULL CHECK(step>0),
    previous_id TEXT REFERENCES hermes_events(event_id),
    available_at TEXT NOT NULL,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    fact TEXT NOT NULL,
    inference TEXT NOT NULL,
    uncertainty TEXT NOT NULL,
    priority TEXT NOT NULL CHECK(priority IN ('S','A','B','C','D')),
    UNIQUE(company_id,chain_id,step),
    CHECK((step=1)=(previous_id IS NULL))
) STRICT;
CREATE INDEX hermes_time ON hermes_events(available_at,event_id);
CREATE TABLE hermes_sources (
    source_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision>0),
    seq INTEGER NOT NULL,
    event_id TEXT NOT NULL REFERENCES hermes_events(event_id),
    url TEXT NOT NULL,
    published_at TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    available_at TEXT GENERATED ALWAYS AS (max(published_at,fetched_at)) STORED,
    sha256 TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    PRIMARY KEY(source_id,document_id,revision),
    UNIQUE(source_id,seq)
) STRICT;
CREATE INDEX hermes_event_sources ON hermes_sources(event_id,available_at);
CREATE TABLE hermes_alerts (
    alert_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL REFERENCES sim_companies(company_id),
    document_id TEXT NOT NULL,
    available_at TEXT NOT NULL,
    summary TEXT NOT NULL,
    fingerprint TEXT NOT NULL
) STRICT;
CREATE TABLE hermes_cursors (source_id TEXT PRIMARY KEY,seq INTEGER NOT NULL CHECK(seq>0)) STRICT;
CREATE TABLE hermes_failures (
    source_id TEXT NOT NULL,seq INTEGER NOT NULL,attempts INTEGER NOT NULL,reason TEXT NOT NULL,
    PRIMARY KEY(source_id,seq)
) STRICT;
