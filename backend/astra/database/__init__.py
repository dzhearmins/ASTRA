"""Single-writer offline schema upgrades. Never adopt an unrelated database."""

import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any
from uuid import uuid4

from astra.maintenance import vault

ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS = (
    "0001_queue.sql",
    "0002_auth.sql",
    "0003_review.sql",
    "0004_models.sql",
    "0005_market.sql",
    "0006_financials.sql",
    "0007_events.sql",
    "0008_atlas.sql",
    "0009_projects.sql",
    "0010_development.sql",
    "0011_predictions.sql",
    "0012_ledger.sql",
    "0013_guardian.sql",
    "0014_conversation.sql",
    "0015_controls.sql",
    "0016_outbox.sql",
    "0017_bridge.sql",
)
APP_ID = 0x41535452


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, isolation_level=None, timeout=4)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def resources(path: Path) -> dict[str, Any]:
    return vault.inspect([ROOT, path.parent], path.parent)


def capacity(path: Path, kind: str, peak: int) -> bool:
    return vault.allow(resources(path), kind, peak)


def backup(path: Path) -> Path:
    size = path.stat().st_size
    wal = path.with_name(path.name + "-wal")
    if wal.exists():
        size += wal.stat().st_size
    retained = sum(p.stat().st_size for p in path.parent.glob("*.bak"))
    if retained + size > 400_000_000 or not capacity(path, "history", size + 2_000_000):
        raise RuntimeError("backup capacity unavailable")
    target = path.with_name(f"{path.name}.{uuid4().hex}.bak")
    with closing(connect(path)) as src, closing(connect(target)) as dest:
        src.backup(dest)
        if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("backup verification failed")
    return target


def initialize(path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    scripts = [(ROOT / "migrations" / name).read_text(encoding="utf-8") for name in MIGRATIONS]
    checksums = [hashlib.sha256(sql.encode()).hexdigest() for sql in scripts]
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        app_id = db.execute("PRAGMA application_id").fetchone()[0]
        if app_id != APP_ID:
            if app_id or db.execute("SELECT 1 FROM sqlite_master").fetchone():
                raise RuntimeError("not an ASTRA offline database")
            db.execute(f"PRAGMA application_id={APP_ID}")
            db.execute(
                "CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, checksum TEXT NOT NULL, applied_at TEXT DEFAULT CURRENT_TIMESTAMP, status TEXT DEFAULT 'applied')"
            )
        rows = db.execute(
            "SELECT version,checksum,status FROM schema_migrations ORDER BY version"
        ).fetchall()
        if [tuple(row) for row in rows] != [
            (i, value, "applied") for i, value in enumerate(checksums[: len(rows)], 1)
        ]:
            raise RuntimeError("unknown or modified migration")
        if rows and len(rows) < len(scripts):
            backup(path)
        for idx in range(len(rows), len(scripts)):
            statement = ""
            for char in scripts[idx]:
                statement += char
                if char == ";" and sqlite3.complete_statement(statement):
                    db.execute(statement)
                    statement = ""
            if statement.strip():
                raise RuntimeError("incomplete migration")
            db.execute(
                "INSERT INTO schema_migrations(version,checksum) VALUES (?,?)",
                (idx + 1, checksums[idx]),
            )
        db.commit()
        if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
            raise RuntimeError("WAL unavailable")
