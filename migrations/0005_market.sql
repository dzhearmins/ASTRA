CREATE TABLE sim_companies (
    company_id TEXT PRIMARY KEY CHECK(company_id LIKE 'SIM-%')
) STRICT;
CREATE TABLE sim_securities (
    security_id TEXT PRIMARY KEY CHECK(security_id LIKE 'SIM-%'),
    company_id TEXT NOT NULL REFERENCES sim_companies(company_id)
) STRICT;
CREATE TABLE sim_security_history (
    security_id TEXT NOT NULL REFERENCES sim_securities(security_id),
    effective_at TEXT NOT NULL,
    available_at TEXT NOT NULL,
    name TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('ACTIVE','SUSPENDED','DELISTED')),
    PRIMARY KEY(security_id,effective_at,available_at)
) STRICT;
CREATE TABLE sim_calendar (
    trade_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    is_open INTEGER NOT NULL CHECK(is_open IN (0,1)),
    PRIMARY KEY(trade_date,available_at)
) STRICT;
CREATE TABLE sim_sources (
    source_id TEXT PRIMARY KEY CHECK(source_id LIKE 'SIM-%'),
    external INTEGER NOT NULL CHECK(external IN (0,1)),
    enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
    CHECK(external=0 OR enabled=0)
) STRICT;
CREATE TABLE sim_source_status (
    source_id TEXT NOT NULL REFERENCES sim_sources(source_id),
    available_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('HEALTHY','STALE','PARTIAL','CONFLICT','UNAVAILABLE','DISABLED')),
    reason TEXT NOT NULL,
    PRIMARY KEY(source_id,available_at)
) STRICT;
CREATE TABLE sim_quotes (
    security_id TEXT NOT NULL REFERENCES sim_securities(security_id),
    source_id TEXT NOT NULL REFERENCES sim_sources(source_id),
    trade_date TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    published_at TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    available_at TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision>=1),
    price_fen INTEGER NOT NULL CHECK(price_fen>0),
    CHECK(observed_at<=published_at AND published_at<=fetched_at AND fetched_at<=available_at),
    PRIMARY KEY(security_id,source_id,observed_at,revision)
) STRICT;
CREATE TABLE sim_daily_unadjusted (
    security_id TEXT NOT NULL REFERENCES sim_securities(security_id),
    source_id TEXT NOT NULL REFERENCES sim_sources(source_id),
    trade_date TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    published_at TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    available_at TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision>=1),
    open_fen INTEGER NOT NULL,
    high_fen INTEGER NOT NULL,
    low_fen INTEGER NOT NULL CHECK(low_fen>0),
    close_fen INTEGER NOT NULL,
    previous_close_fen INTEGER NOT NULL CHECK(previous_close_fen>0),
    volume_shares INTEGER NOT NULL CHECK(volume_shares>=0),
    turnover_fen INTEGER NOT NULL CHECK(turnover_fen>=0),
    turnover_rate_ppm INTEGER NOT NULL CHECK(turnover_rate_ppm>=0),
    status TEXT NOT NULL CHECK(status IN ('ACTIVE','SUSPENDED','DELISTED')),
    action_version INTEGER NOT NULL CHECK(action_version>=0),
    CHECK(open_fen BETWEEN low_fen AND high_fen AND close_fen BETWEEN low_fen AND high_fen),
    CHECK(observed_at<=published_at AND published_at<=fetched_at AND fetched_at<=available_at),
    PRIMARY KEY(security_id,source_id,trade_date,revision)
) STRICT;
INSERT INTO sim_companies VALUES ('SIM-A'),('SIM-B'),('SIM-C');
INSERT INTO sim_securities VALUES ('SIM-A-1','SIM-A'),('SIM-B-1','SIM-B'),('SIM-C-1','SIM-C');
INSERT INTO sim_security_history VALUES
    ('SIM-A-1','2024-01-02T01:30:00.000000Z','2024-01-01T00:00:00.000000Z','模拟甲','ACTIVE'),
    ('SIM-B-1','2024-01-02T01:30:00.000000Z','2024-01-01T00:00:00.000000Z','模拟乙','ACTIVE'),
    ('SIM-C-1','2024-01-02T01:30:00.000000Z','2024-01-01T00:00:00.000000Z','模拟丙','ACTIVE'),
    ('SIM-B-1','2024-03-05T01:30:00.000000Z','2024-03-04T09:00:00.000000Z','模拟乙','SUSPENDED'),
    ('SIM-B-1','2024-03-06T01:30:00.000000Z','2024-03-05T09:00:00.000000Z','模拟乙','ACTIVE'),
    ('SIM-C-1','2024-04-01T01:30:00.000000Z','2024-03-29T09:00:00.000000Z','模拟丙','DELISTED'),
    ('SIM-A-1','2024-04-02T01:30:00.000000Z','2024-04-02T01:31:00.000000Z','模拟甲（更名）','ACTIVE');
INSERT INTO sim_calendar VALUES
    ('2024-03-05','2024-01-01T00:00:00.000000Z',1),
    ('2024-04-03','2024-01-01T00:00:00.000000Z',1),
    ('2024-04-04','2024-01-01T00:00:00.000000Z',0);
INSERT INTO sim_sources VALUES
    ('SIM-QUOTES',0,1),('SIM-EMPTY',0,1),('SIM-CONFLICT',0,1),('SIM-EXTERNAL',1,0);
INSERT INTO sim_source_status VALUES
    ('SIM-EMPTY','2024-03-05T01:50:00.000000Z','UNAVAILABLE','模拟空响应，未获得报价'),
    ('SIM-CONFLICT','2024-03-05T01:50:00.000000Z','CONFLICT','模拟来源数值冲突，已隔离'),
    ('SIM-QUOTES','2024-03-05T01:59:50.000000Z','HEALTHY','模拟报价正常'),
    ('SIM-QUOTES','2024-04-03T01:59:50.000000Z','HEALTHY','模拟报价正常');
INSERT INTO sim_quotes VALUES
    ('SIM-A-1','SIM-QUOTES','2024-03-05','2024-03-05T01:59:40.000000Z','2024-03-05T01:59:41.000000Z','2024-03-05T01:59:50.000000Z','2024-03-05T01:59:50.000000Z',1,1200),
    ('SIM-C-1','SIM-QUOTES','2024-03-05','2024-03-05T01:59:40.000000Z','2024-03-05T01:59:41.000000Z','2024-03-05T01:59:50.000000Z','2024-03-05T01:59:50.000000Z',1,805),
    ('SIM-A-1','SIM-QUOTES','2024-04-03','2024-04-03T01:59:40.000000Z','2024-04-03T01:59:41.000000Z','2024-04-03T01:59:50.000000Z','2024-04-03T01:59:50.000000Z',1,1275),
    ('SIM-B-1','SIM-QUOTES','2024-04-03','2024-04-03T01:59:40.000000Z','2024-04-03T01:59:41.000000Z','2024-04-03T01:59:50.000000Z','2024-04-03T01:59:50.000000Z',1,900),
    ('SIM-B-1','SIM-QUOTES','2024-04-03','2024-04-03T01:59:40.000000Z','2024-04-03T02:00:05.000000Z','2024-04-03T02:00:10.000000Z','2024-04-03T02:00:10.000000Z',2,901);
INSERT INTO sim_daily_unadjusted VALUES
    ('SIM-A-1','SIM-QUOTES','2024-03-05','2024-03-05T07:00:00.000000Z','2024-03-05T07:01:00.000000Z','2024-03-05T07:02:00.000000Z','2024-03-05T07:02:00.000000Z',1,1190,1220,1180,1210,1185,20000,24000000,2000,'ACTIVE',0),
    ('SIM-A-1','SIM-QUOTES','2024-04-03','2024-04-03T07:00:00.000000Z','2024-04-03T07:01:00.000000Z','2024-04-03T07:02:00.000000Z','2024-04-03T07:02:00.000000Z',1,1260,1300,1250,1295,1255,10000,12750000,1000,'ACTIVE',0);
