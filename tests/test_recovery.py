import json
import logging
from contextlib import closing
from pathlib import Path

import pytest

from astra import database, scheduler
from astra.maintenance import recovery
from astra.maintenance.safe_log import Minimal
from astra.portfolio import ledger


def prepare(path: Path) -> None:
    database.initialize(path)
    with closing(database.connect(path)) as db:
        ledger.apply(
            db,
            "first",
            {
                "kind": "OPEN",
                "at": "2024-03-05T02:00Z",
                "expected_version": 0,
                "cash": "100",
                "frozen": "0",
                "quantity": 0,
                "sellable": 0,
                "cost": "0",
                "reference": "SIM-OPEN",
            },
            "trace",
        )
        scheduler.enqueue(db, "task", {"question": "模拟研究"}, "trace")
        scheduler.control(db, "maintenance", "pause", "maintenance", "核查", 0, "trace")
        db.execute("INSERT INTO sessions VALUES('old','token',9999999999,'fixture')")


def test_wal_backup_and_restore(tmp_path: Path) -> None:
    path = tmp_path / "sim.db"
    prepare(path)
    with closing(database.connect(path)) as db:
        db.execute("PRAGMA wal_autocheckpoint=0")
        ledger.apply(
            db,
            "div",
            {
                "kind": "DIVIDEND",
                "at": "2024-03-05T02:01Z",
                "expected_version": 1,
                "amount": "0.01",
                "reference": "SIM-D",
            },
            "trace",
        )
        assert path.with_name("sim.db-wal").stat().st_size > 0
        copy = recovery.backup(path)
        assert recovery.verify(copy)["cash"] == "100.01"
        with pytest.raises(FileExistsError):
            recovery.restore(copy, tmp_path)
        report = recovery.restore(copy, tmp_path / "fresh")
        assert report["ledger_version"] == 2
        with closing(database.connect(tmp_path / "fresh/offline/astra.sqlite3")) as restored:
            assert scheduler.status(restored)["scopes"] == ["maintenance"]
            assert not restored.execute("SELECT * FROM sessions").fetchall()
            assert ledger.snapshot(restored)["projection"]["cash"] == "100.01"
        assert db.execute("SELECT count(*) FROM sessions").fetchone()[0] == 1


def test_rollback_to_matching_schema(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "old.db"
    with monkeypatch.context() as m:
        m.setattr(database, "MIGRATIONS", database.MIGRATIONS[:15])
        prepare(path)
        with closing(database.connect(path)) as db:
            db.execute(
                "INSERT INTO conversation_messages(message_id,conversation_id,channel,text,at,task_id,command_key) SELECT 'msg','sim','web','模拟',created_at,task_id,'offline' FROM tasks"
            )
        copy = recovery.backup(path)
    upgraded = recovery.restore(copy, tmp_path / "upgrade", upgrade=True)
    rollback = recovery.restore(copy, tmp_path / "rollback")
    assert upgraded["schema"] == len(database.MIGRATIONS) and rollback["schema"] == 15
    assert (
        upgraded["tables"] == rollback["tables"]
        and upgraded["cash"] == rollback["cash"] == "100.00"
    )
    with closing(database.connect(path)) as db:
        assert db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == 15


def test_damage_and_gate(tmp_path: Path) -> None:
    path = tmp_path / "source.db"
    database.initialize(path)
    with pytest.raises(ValueError, match="maintenance"):
        recovery.backup(path)
    prepare(path)
    copy = recovery.backup(path)
    manifest = recovery._manifest(copy)
    summary = json.loads(manifest.read_text(encoding="utf-8"))
    summary["summary"]["cash"] = "0"
    manifest.write_text(json.dumps(summary), encoding="utf-8")
    with pytest.raises(ValueError, match="inventory"):
        recovery.verify(copy)
    with copy.open("ab") as stream:
        stream.write(b"corrupt")
    with pytest.raises(ValueError, match="digest"):
        recovery.restore(copy, tmp_path / "nope")
    assert not (tmp_path / "nope").exists()
    with closing(database.connect(path)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_redaction() -> None:
    record = logging.LogRecord(
        "uvicorn.error",
        logging.ERROR,
        "private",
        1,
        "Authorization: %s",
        ("sensitive-marker",),
        None,
    )
    record.exc_text = "secret traceback"
    assert Minimal().format(record) == "ERROR uvicorn.error: diagnostic details withheld"
