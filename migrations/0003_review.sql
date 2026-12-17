CREATE TABLE queue_review_audit (
    task_id TEXT NOT NULL REFERENCES tasks(task_id),
    version INTEGER NOT NULL,
    reason TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    command_key TEXT NOT NULL UNIQUE,
    PRIMARY KEY (task_id, version),
    FOREIGN KEY (task_id, version) REFERENCES runtime_events(resource_id, version)
);
