CREATE TABLE predictions (
    prediction_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL UNIQUE REFERENCES research_projects(project_id),
    task_id TEXT NOT NULL UNIQUE REFERENCES tasks(task_id),
    event_key TEXT NOT NULL UNIQUE,
    model TEXT NOT NULL,
    model_version INTEGER NOT NULL REFERENCES research_models(version),
    project_version INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    rule TEXT NOT NULL CHECK(json_valid(rule)),
    p TEXT NOT NULL,
    q TEXT NOT NULL,
    benchmark TEXT NOT NULL
) STRICT;
CREATE TABLE prediction_links (
    project_id TEXT PRIMARY KEY REFERENCES research_projects(project_id),
    prediction_id TEXT NOT NULL REFERENCES predictions(prediction_id)
) STRICT;
CREATE TABLE prediction_revisions (
    prediction_id TEXT NOT NULL REFERENCES predictions(prediction_id),
    version INTEGER NOT NULL CHECK(version>=2),
    p TEXT NOT NULL,
    created_at TEXT NOT NULL,
    reason TEXT NOT NULL,
    command_key TEXT NOT NULL UNIQUE,
    PRIMARY KEY(prediction_id,version)
) STRICT;
CREATE TABLE prediction_results (
    prediction_id TEXT NOT NULL REFERENCES predictions(prediction_id),
    version INTEGER NOT NULL CHECK(version>=1),
    status TEXT NOT NULL CHECK(status IN ('verified','unverifiable')),
    y INTEGER,
    reason TEXT NOT NULL,
    refs TEXT NOT NULL CHECK(json_valid(refs)),
    as_of TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    CHECK((status='verified' AND y IS NOT NULL AND y IN (0,1)) OR (status='unverifiable' AND y IS NULL)),
    PRIMARY KEY(prediction_id,version)
) STRICT;
CREATE TRIGGER prediction_frozen BEFORE UPDATE ON predictions BEGIN SELECT RAISE(ABORT,'frozen prediction'); END;
CREATE TRIGGER prediction_kept BEFORE DELETE ON predictions BEGIN SELECT RAISE(ABORT,'frozen prediction'); END;
CREATE TRIGGER revision_frozen BEFORE UPDATE ON prediction_revisions BEGIN SELECT RAISE(ABORT,'frozen revision'); END;
CREATE TRIGGER revision_kept BEFORE DELETE ON prediction_revisions BEGIN SELECT RAISE(ABORT,'frozen revision'); END;
CREATE TRIGGER result_frozen BEFORE UPDATE ON prediction_results BEGIN SELECT RAISE(ABORT,'frozen result'); END;
CREATE TRIGGER result_kept BEFORE DELETE ON prediction_results BEGIN SELECT RAISE(ABORT,'frozen result'); END;
CREATE TRIGGER prediction_revision_gate BEFORE INSERT ON prediction_revisions BEGIN
    SELECT CASE WHEN EXISTS (SELECT 1 FROM prediction_results WHERE prediction_id=NEW.prediction_id)
      OR EXISTS (SELECT 1 FROM prediction_links l JOIN research_projects p USING(project_id)
                 WHERE l.prediction_id=NEW.prediction_id AND p.status!='waiting')
      OR NEW.version!=(SELECT coalesce(max(version),1)+1 FROM prediction_revisions WHERE prediction_id=NEW.prediction_id)
      THEN RAISE(ABORT,'closed or stale revision') END;
END;
