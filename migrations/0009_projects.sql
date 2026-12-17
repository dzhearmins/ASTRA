CREATE TABLE research_projects (
    project_id TEXT PRIMARY KEY,
    source TEXT NOT NULL CHECK(source IN ('HUMAN','CURIOSITY')),
    question TEXT,
    plan TEXT CHECK(plan IS NULL OR json_valid(plan)),
    status TEXT NOT NULL CHECK(status IN ('idea','running','waiting','review','completed','rejected','failed')),
    version INTEGER NOT NULL DEFAULT 1,
    as_of TEXT NOT NULL,
    created_at TEXT NOT NULL,
    trace_id TEXT NOT NULL,
    failure TEXT
) STRICT;
CREATE TABLE project_rounds (
    project_id TEXT NOT NULL REFERENCES research_projects(project_id),
    phase INTEGER NOT NULL CHECK(phase IN (1,2)),
    task_id TEXT NOT NULL UNIQUE REFERENCES tasks(task_id),
    event_id TEXT NOT NULL REFERENCES hermes_events(event_id),
    assessment TEXT CHECK(assessment IS NULL OR json_valid(assessment)),
    PRIMARY KEY(project_id,phase), UNIQUE(project_id,event_id)
) STRICT;
CREATE TRIGGER preserve_assessment BEFORE UPDATE ON project_rounds WHEN OLD.assessment IS NOT NULL BEGIN
    SELECT RAISE(ABORT,'assessment frozen');
END;
CREATE TRIGGER preserve_plan BEFORE UPDATE OF plan ON research_projects WHEN OLD.plan IS NOT NULL BEGIN
    SELECT RAISE(ABORT,'hypothesis frozen');
END;
CREATE INDEX project_status ON research_projects(status,created_at);
DROP TRIGGER atlas_wait;
CREATE TRIGGER atlas_wait AFTER INSERT ON atlas_memories WHEN length(NEW.next_step)>0 BEGIN
    INSERT INTO atlas_intentions(task_id,trigger,description)
    SELECT NEW.task_id,CASE WHEN r.phase=1 THEN 'EVENT' ELSE 'DATA' END,
        CASE WHEN r.phase=1 THEN '等待同链公告与同口径财报修订，不据单期样本行动。' ELSE NEW.next_step END
    FROM (SELECT NEW.task_id AS task_id) AS m LEFT JOIN project_rounds r USING(task_id)
    WHERE r.phase IS NULL OR r.phase=1;
END;
