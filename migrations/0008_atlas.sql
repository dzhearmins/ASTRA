CREATE TABLE atlas_memories (
    task_id TEXT PRIMARY KEY REFERENCES tasks(task_id),
    event_cursor INTEGER NOT NULL UNIQUE REFERENCES runtime_events(id),
    formed_at TEXT NOT NULL,
    as_of TEXT NOT NULL,
    summary TEXT NOT NULL,
    next_step TEXT NOT NULL,
    refs TEXT NOT NULL CHECK(json_valid(refs) AND json_type(refs)='array')
) STRICT;
CREATE INDEX atlas_recall ON atlas_memories(formed_at DESC,event_cursor DESC);
CREATE TABLE atlas_intentions (
    task_id TEXT PRIMARY KEY REFERENCES atlas_memories(task_id),
    trigger TEXT NOT NULL,
    description TEXT NOT NULL,
    due_at TEXT,
    closed_at TEXT
) STRICT;
CREATE VIEW atlas_archive_input AS
SELECT t.task_id,e.id AS event_cursor,e.at AS formed_at,t.as_of,
       json_extract(t.result,'$.summary') AS summary,
       json_extract(t.result,'$.next_step') AS next_step,
       json_extract(t.result,'$.source_ids') AS refs
FROM runtime_events e JOIN tasks t ON e.resource_id=t.task_id
WHERE e.type='research.completed' AND t.status='completed'
  AND json_extract(t.result,'$.mode')='OFFLINE';
CREATE TRIGGER atlas_wait AFTER INSERT ON atlas_memories WHEN length(NEW.next_step)>0 BEGIN
    INSERT INTO atlas_intentions(task_id,trigger,description) VALUES(NEW.task_id,'DATA',NEW.next_step);
END;
INSERT INTO atlas_memories SELECT * FROM atlas_archive_input;
CREATE TRIGGER atlas_archive AFTER INSERT ON runtime_events WHEN NEW.type='research.completed' BEGIN
    INSERT INTO atlas_memories SELECT * FROM atlas_archive_input WHERE event_cursor=NEW.id;
END;
CREATE TRIGGER immutable_memory BEFORE UPDATE ON atlas_memories BEGIN
    SELECT RAISE(ABORT,'immutable research record');
END;
CREATE TRIGGER keep_memory BEFORE DELETE ON atlas_memories BEGIN
    SELECT RAISE(ABORT,'immutable research record');
END;
CREATE INDEX research_event_history ON runtime_events(resource_id,at,id);
