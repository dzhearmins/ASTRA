CREATE TABLE sim_ledger (
 version INTEGER PRIMARY KEY CHECK(version>0),
 record_id TEXT UNIQUE NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('OPEN','BUY','SELL','DIVIDEND','REVERSE','RECONCILE')),
 at TEXT NOT NULL,
 trade_date TEXT NOT NULL,
 payload TEXT NOT NULL CHECK(json_valid(payload)),
 execution_id TEXT UNIQUE,
 reference TEXT UNIQUE,
 target_id TEXT UNIQUE REFERENCES sim_ledger(record_id),
 trace_id TEXT NOT NULL,
 recorded_at TEXT NOT NULL,
 CHECK ((kind IN ('BUY','SELL'))=(execution_id IS NOT NULL)),
 CHECK ((kind='REVERSE')=(target_id IS NOT NULL)),
 CHECK ((kind='OPEN')=(version=1))
) STRICT;
CREATE TABLE ledger_commands (
 command_key TEXT PRIMARY KEY,
 fingerprint TEXT NOT NULL,
 version INTEGER NOT NULL REFERENCES sim_ledger(version)
) STRICT;
CREATE TABLE ledger_audit (
 version INTEGER PRIMARY KEY REFERENCES sim_ledger(version),
 projection TEXT NOT NULL CHECK(json_valid(projection)),
 differences TEXT NOT NULL CHECK(json_valid(differences)),
 locked INTEGER NOT NULL CHECK(locked IN (0,1)),
 event_id INTEGER NOT NULL UNIQUE REFERENCES runtime_events(id)
) STRICT;
CREATE TRIGGER ledger_keep BEFORE DELETE ON sim_ledger BEGIN SELECT RAISE(ABORT,'append reversal'); END;
CREATE TRIGGER ledger_freeze BEFORE UPDATE ON sim_ledger BEGIN SELECT RAISE(ABORT,'append reversal'); END;
CREATE TRIGGER ledger_audit_keep BEFORE DELETE ON ledger_audit BEGIN SELECT RAISE(ABORT,'immutable audit'); END;
CREATE TRIGGER ledger_audit_freeze BEFORE UPDATE ON ledger_audit BEGIN SELECT RAISE(ABORT,'immutable audit'); END;
CREATE TRIGGER ledger_commands_keep BEFORE DELETE ON ledger_commands BEGIN SELECT RAISE(ABORT,'immutable command'); END;
CREATE TRIGGER ledger_commands_freeze BEFORE UPDATE ON ledger_commands BEGIN SELECT RAISE(ABORT,'immutable command'); END;
