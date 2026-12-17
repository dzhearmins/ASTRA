CREATE TABLE development_requests (
    request_id TEXT PRIMARY KEY NOT NULL,
    topic TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    value TEXT NOT NULL,
    acceptance TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','accepted','rejected')),
    version INTEGER NOT NULL CHECK (version >= 1)
);
CREATE TABLE development_occurrences (
    task_id TEXT PRIMARY KEY NOT NULL REFERENCES tasks(task_id),
    request_id TEXT NOT NULL REFERENCES development_requests(request_id),
    version INTEGER NOT NULL,
    UNIQUE (request_id, version),
    FOREIGN KEY (request_id, version) REFERENCES runtime_events(resource_id, version)
);
CREATE TABLE development_reviews (
    command_key TEXT PRIMARY KEY NOT NULL,
    request_id TEXT NOT NULL UNIQUE REFERENCES development_requests(request_id),
    action TEXT NOT NULL CHECK (action IN ('accept','reject')),
    reason TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    version INTEGER NOT NULL,
    response TEXT NOT NULL,
    FOREIGN KEY (request_id, version) REFERENCES runtime_events(resource_id, version)
);
