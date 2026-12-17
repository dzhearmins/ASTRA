CREATE TABLE research_models (
    version INTEGER PRIMARY KEY,
    model TEXT NOT NULL CHECK(model IN ('offline-research-v1','offline-research-compact')),
    cny_per_million TEXT NOT NULL,
    price_version TEXT NOT NULL UNIQUE,
    reason TEXT NOT NULL,
    trace_id TEXT NOT NULL,
    effective_at TEXT NOT NULL
);
INSERT INTO research_models VALUES(1,'offline-research-v1','0.64','simulation-v1','initial','migration-4',strftime('%Y-%m-%dT%H:%M:%f000Z','now'));
CREATE TABLE task_models (
    task_id TEXT PRIMARY KEY REFERENCES tasks(task_id),
    version INTEGER NOT NULL REFERENCES research_models(version)
);
INSERT INTO task_models SELECT task_id,1 FROM tasks;
CREATE TRIGGER bind_research_model AFTER INSERT ON tasks BEGIN
    INSERT INTO task_models VALUES(NEW.task_id,(SELECT max(version) FROM research_models));
END;
CREATE TRIGGER immutable_research_models BEFORE UPDATE ON research_models BEGIN
    SELECT RAISE(ABORT,'immutable model');
END;
CREATE TRIGGER immutable_task_models BEFORE UPDATE ON task_models BEGIN
    SELECT RAISE(ABORT,'immutable binding');
END;
CREATE TRIGGER keep_research_models BEFORE DELETE ON research_models BEGIN
    SELECT RAISE(ABORT,'immutable model');
END;
CREATE TRIGGER keep_task_models BEFORE DELETE ON task_models BEGIN
    SELECT RAISE(ABORT,'immutable binding');
END;
