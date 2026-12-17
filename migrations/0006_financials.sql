CREATE TABLE sim_disclosures (
    source_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL REFERENCES sim_companies(company_id),
    report_period TEXT NOT NULL,
    basis TEXT NOT NULL CHECK(basis IN ('CUMULATIVE','QUARTER')),
    revision INTEGER NOT NULL CHECK(revision>=1),
    published_at TEXT,
    fetched_at TEXT NOT NULL,
    available_at TEXT GENERATED ALWAYS AS (max(published_at,fetched_at)) STORED,
    cash_flow TEXT,
    reason TEXT,
    summary TEXT NOT NULL,
    UNIQUE(company_id,report_period,basis,revision),
    CHECK((cash_flow IS NULL)=(reason IS NOT NULL))
);
CREATE INDEX sim_visible ON sim_disclosures(available_at,company_id,report_period,revision);
INSERT INTO sim_disclosures VALUES
('SIM-A-v1','SIM-A','2023-12-31','CUMULATIVE',1,'2024-03-01T00:00:00.000000Z','2024-03-02T00:00:00.000000Z','100',NULL,'模拟甲：上年经营现金流 100 元。'),
('SIM-A-v2','SIM-A','2023-12-31','CUMULATIVE',2,'2024-04-01T00:00:00.000000Z','2024-04-02T00:00:00.000000Z','80',NULL,'模拟甲：上年经营现金流修订为 80 元。'),
('SIM-B-v1','SIM-B','2023-12-31','CUMULATIVE',1,'2024-03-03T00:00:00.000000Z','2024-03-03T01:00:00.000000Z','-20',NULL,'模拟乙：上年经营现金流 -20 元。'),
('SIM-C-v1','SIM-C','2023-12-31','CUMULATIVE',1,'2024-03-04T00:00:00.000000Z','2024-03-04T02:00:00.000000Z',NULL,'未披露','模拟丙：上年经营现金流未披露。');
CREATE TRIGGER keep_disclosure BEFORE DELETE ON sim_disclosures BEGIN
    SELECT RAISE(ABORT,'append a revision');
END;
CREATE TRIGGER preserve_disclosure BEFORE UPDATE ON sim_disclosures BEGIN
    SELECT RAISE(ABORT,'append a revision');
END;
