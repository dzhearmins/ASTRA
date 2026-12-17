CREATE TABLE sim_guardian (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    version INTEGER NOT NULL,
    at TEXT NOT NULL,
    nav TEXT NOT NULL,
    risk_lock TEXT NOT NULL CHECK(risk_lock IN ('NONE','REVIEW','TIGHTEN','FREEZE','HALT')),
    last_check TEXT
) STRICT;
INSERT INTO sim_guardian VALUES(1,0,'2024-03-05T02:00:00.000000Z','1.00','NONE',NULL);
CREATE TABLE sim_cases (
    case_id TEXT PRIMARY KEY,
    version INTEGER NOT NULL UNIQUE,
    ledger_version INTEGER NOT NULL,
    control_version INTEGER NOT NULL,
    proposal TEXT NOT NULL CHECK(proposal IN ('BLOCKED','TEST_READY','ACKNOWLEDGED','REJECTED','EXPIRED','LINKED_TO_ORDER')),
    manual TEXT CHECK(manual IN ('SUBMITTED','CANCELLED','REJECTED','UNKNOWN')),
    order_id TEXT UNIQUE,
    expires_at TEXT NOT NULL,
    inputs TEXT NOT NULL CHECK(json_valid(inputs)),
    assessment TEXT NOT NULL CHECK(json_valid(assessment)),
    reason TEXT NOT NULL,
    CHECK((order_id IS NOT NULL)=(manual IS NOT NULL)),
    CHECK((manual IS NOT NULL)=(proposal='LINKED_TO_ORDER'))
) STRICT;
CREATE TABLE sim_guardian_audit (
    version INTEGER PRIMARY KEY,
    command_key TEXT NOT NULL UNIQUE,
    fingerprint TEXT NOT NULL,
    action TEXT NOT NULL,
    reason TEXT NOT NULL,
    case_id TEXT REFERENCES sim_cases(case_id),
    event_id INTEGER NOT NULL UNIQUE REFERENCES runtime_events(id),
    evidence TEXT NOT NULL CHECK(json_valid(evidence)),
    receipt TEXT NOT NULL CHECK(json_valid(receipt))
) STRICT;
CREATE TRIGGER guardian_keep BEFORE DELETE ON sim_guardian_audit BEGIN SELECT RAISE(ABORT,'immutable audit'); END;
CREATE TRIGGER guardian_freeze BEFORE UPDATE ON sim_guardian_audit BEGIN SELECT RAISE(ABORT,'immutable audit'); END;
CREATE TRIGGER case_freeze BEFORE UPDATE OF inputs,assessment,control_version,ledger_version,expires_at,version,reason ON sim_cases BEGIN SELECT RAISE(ABORT,'frozen case'); END;
CREATE TRIGGER case_keep BEFORE DELETE ON sim_cases BEGIN SELECT RAISE(ABORT,'frozen case'); END;
CREATE TRIGGER expire_case_on_quote AFTER INSERT ON sim_quotes WHEN NEW.security_id='SIM-A-1' AND NEW.available_at<=(SELECT at FROM sim_guardian) BEGIN
    UPDATE sim_cases SET proposal='EXPIRED' WHERE proposal IN ('TEST_READY','ACKNOWLEDGED');
END;
CREATE TRIGGER expire_case_on_source AFTER INSERT ON sim_source_status WHEN NEW.source_id='SIM-QUOTES' AND NEW.available_at<=(SELECT at FROM sim_guardian) BEGIN
    UPDATE sim_cases SET proposal='EXPIRED' WHERE proposal IN ('TEST_READY','ACKNOWLEDGED');
END;
CREATE TRIGGER expire_case_on_notice AFTER INSERT ON hermes_alerts WHEN NEW.company_id='SIM-A' AND NEW.available_at<=(SELECT at FROM sim_guardian) BEGIN
    UPDATE sim_cases SET proposal='EXPIRED' WHERE proposal IN ('TEST_READY','ACKNOWLEDGED');
END;
