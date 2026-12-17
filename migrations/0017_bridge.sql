CREATE TABLE sim_transport (singleton INTEGER PRIMARY KEY CHECK(singleton=1),transport TEXT NOT NULL CHECK(transport IN ('online','offline')),version INTEGER NOT NULL) STRICT;
INSERT INTO sim_transport VALUES(1,'online',0);
CREATE TABLE sim_inbox (
 event_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, receipt TEXT NOT NULL CHECK(json_valid(receipt)),
 task_id TEXT UNIQUE REFERENCES tasks(task_id), received_at TEXT NOT NULL
) STRICT;
ALTER TABLE conversation_messages ADD COLUMN origin TEXT NOT NULL DEFAULT 'web' CHECK(origin IN ('web','feishu'));
CREATE TABLE sim_pending_cards (
 seq INTEGER PRIMARY KEY,kind TEXT NOT NULL,resource_id TEXT NOT NULL, created_at TEXT NOT NULL,
 delivery_id TEXT UNIQUE REFERENCES notification_outbox(delivery_id), UNIQUE(kind,resource_id)
) STRICT;
CREATE INDEX pending_delivery ON sim_pending_cards(seq) WHERE delivery_id IS NULL;
CREATE TRIGGER sim_reply_stage AFTER INSERT ON conversation_messages
WHEN NEW.channel='astra' AND EXISTS(SELECT 1 FROM sim_inbox WHERE task_id=NEW.task_id) BEGIN
 INSERT INTO sim_pending_cards(kind,resource_id,created_at) VALUES('result',NEW.task_id,NEW.at);
END;
CREATE TRIGGER sim_risk_stage AFTER INSERT ON sim_cases WHEN NEW.proposal='TEST_READY' BEGIN
 INSERT INTO sim_pending_cards(kind,resource_id,created_at) VALUES('proposal',NEW.case_id,strftime('%Y-%m-%dT%H:%M:%f000Z','now'));
END;
CREATE TRIGGER sim_notice_stage AFTER INSERT ON hermes_alerts BEGIN
 INSERT INTO sim_pending_cards(kind,resource_id,created_at) VALUES('notice',NEW.alert_id,strftime('%Y-%m-%dT%H:%M:%f000Z','now'));
END;
CREATE TABLE sim_bridge_commands (
 operation TEXT NOT NULL,command_key TEXT NOT NULL,fingerprint TEXT NOT NULL,receipt TEXT NOT NULL,PRIMARY KEY(operation,command_key)
) STRICT;
