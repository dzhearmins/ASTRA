import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from astra import scheduler
from astra.database import connect, initialize
from astra.hermes import events
from astra.hermes.fixtures import documents, replay

APRIL = "2024-04-03T10:00+08:00"
HELD = frozenset({"SIM-A"})


@pytest.fixture
def database(tmp_path: Path) -> Path:
    path = tmp_path / "isolated.db"
    initialize(path)
    return path


def test_concurrent_replay_timeline(database: Path) -> None:
    with ThreadPoolExecutor(2) as pool:
        assert all(pool.map(replay, [database, database]))
    with closing(connect(database)) as db:
        assert events.timeline(db, "2024-03-01T23:59Z")["events"] == []
        first = events.timeline(db, "2024-03-02T02:59Z")
        assert len(first["events"][0]["sources"]) == 1
        march = events.timeline(db, "2024-03-02T03:00Z")
        assert len(march["events"]) == len(march["alerts"]) == 1
        original = march["events"][0]
        assert len(original["sources"]) == 2 and original["priority"] == "D"
        assert original["inference"] == "单期回款可能无法持续。"
        update, initial = events.timeline(db, APRIL)["events"]
        assert initial == original and update["previous_id"] == initial["event_id"]
        assert "80" in update["fact"] and "100" in initial["fact"]
        assert len(scheduler.events(db, 0, 50)) == 4
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert "转载并非独立验证" not in "".join(db.iterdump())


def test_failure_does_not_suppress_alert(database: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    doc = documents()[0]
    with closing(connect(database)) as db:
        with monkeypatch.context() as m:

            def reject(raw: bytes) -> dict[str, str]:
                raise ValueError("invalid_document")

            m.setattr(events, "extract", reject)
            with pytest.raises(ValueError):
                events.ingest(db, doc, HELD)
        view = events.timeline(db, APRIL)
        assert len(view["alerts"]) == 1 and not view["events"]
        assert not db.execute("SELECT * FROM hermes_cursors").fetchall()
        assert db.execute("SELECT attempts FROM hermes_failures").fetchone()[0] == 1
        events.ingest(db, doc, HELD)
        assert events.timeline(db, APRIL)["alerts"] == view["alerts"]
        assert db.execute("SELECT seq FROM hermes_cursors").fetchone()[0] == 1
        assert not db.execute("SELECT * FROM hermes_failures").fetchall()


def test_trusted_identity_and_chain(database: Path) -> None:
    original, copy, progress = documents()
    with closing(connect(database)) as db:
        for invalid in [
            replace(original, source_id="REAL"),
            replace(original, company_id="SIM-Z"),
            replace(copy, major=True),
            progress,
        ]:
            with pytest.raises(ValueError):
                events.ingest(db, invalid, HELD)
        events.ingest(db, original, HELD)
        with pytest.raises(scheduler.Conflict):
            events.ingest(db, replace(original, raw=b"changed"), HELD)
        with pytest.raises(scheduler.Conflict):
            events.ingest(db, replace(copy, raw=progress.raw), HELD)
        with pytest.raises(scheduler.Conflict):
            events.ingest(db, replace(progress, company_id="SIM-B"), HELD)
        # Even identical headlines must not cross company IDs.
        events.ingest(db, replace(copy, company_id="SIM-B", raw=original.raw), HELD)
        rows = events.timeline(db, APRIL)["events"]
        assert len(rows) == 2 and rows[0]["title"] == rows[1]["title"]
        assert rows[0]["company_id"] != rows[1]["company_id"]
        assert rows[0]["event_id"] != rows[1]["event_id"]


def test_notice_bypasses_feed_gap(database: Path) -> None:
    original, _, progress = documents()
    later = replace(progress, major=True)
    with closing(connect(database)) as db:
        with pytest.raises(scheduler.Conflict, match="noncontiguous"):
            events.ingest(db, later, HELD)
        assert len(events.timeline(db, APRIL)["alerts"]) == 1
        assert not events.timeline(db, APRIL)["events"]
        events.ingest(db, original, HELD)
        events.ingest(db, later, HELD)
        assert len(events.timeline(db, APRIL)["alerts"]) == 2
        assert not db.execute("SELECT * FROM hermes_failures").fetchall()


def test_rollback_and_stop(database: Path) -> None:
    with closing(connect(database)) as db:
        scheduler.control(db, "pause", "pause", "emergency", "停", 0, "stop")
        assert not replay(database)
        assert events.timeline(db, APRIL)["alerts"] == []
        scheduler.control(db, "resume", "resume", "emergency", "恢复", 1, "go")
        db.execute(
            "CREATE TEMP TRIGGER broken BEFORE INSERT ON hermes_cursors BEGIN SELECT RAISE(ABORT,'failed'); END"
        )
        with pytest.raises(sqlite3.IntegrityError):
            events.ingest(db, documents()[0], HELD)
        assert not events.timeline(db, APRIL)["events"]
        assert not db.execute("SELECT * FROM hermes_sources").fetchall()
        assert not db.execute("SELECT * FROM runtime_events WHERE type='event.created'").fetchall()
        db.execute("DROP TRIGGER temp.broken")
        assert replay(database)
        assert len(events.timeline(db, APRIL)["alerts"]) == 1
