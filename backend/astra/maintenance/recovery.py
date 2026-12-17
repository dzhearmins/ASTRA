"""Offline maintenance only. Never restores over a running or existing data root."""

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from astra import database
from astra.maintenance import vault
from astra.portfolio import ledger
from astra.settings import Settings


def checksum(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _readonly(path: Path, *, sealed: bool = False) -> sqlite3.Connection:
    if not path.is_file() or path.is_symlink():
        raise ValueError("regular database required")
    options = "?mode=ro" + ("&immutable=1" if sealed else "")
    db = sqlite3.connect(path.absolute().as_uri() + options, uri=True, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA query_only=ON")
    return db


def check_locks(db: sqlite3.Connection) -> None:
    guard = db.execute(
        "SELECT version,risk_lock,nav,at FROM sim_guardian WHERE singleton=1"
    ).fetchone()
    last = db.execute(
        "SELECT version,receipt FROM sim_guardian_audit ORDER BY version DESC LIMIT 1"
    ).fetchone()
    expected = (0, "NONE", "1.00", "2024-03-05T02:00:00.000000Z")
    if last:
        receipt = json.loads(last["receipt"])
        expected = (last["version"], receipt["lock"], receipt["nav"], receipt["at"])
        if receipt["version"] != last["version"]:
            raise ValueError("guardian replay mismatch")
    if not guard or tuple(guard) != expected:
        raise ValueError("guardian replay mismatch")
    current = db.execute("SELECT * FROM queue_control WHERE singleton=1").fetchone()
    if not current:
        raise ValueError("control replay mismatch")
    flags = {k: 0 for k in dict(current) if k not in ("version", "singleton")}
    version = 0
    for change in db.execute(
        "SELECT version,action,scope FROM queue_control_audit ORDER BY version"
    ):
        version += 1
        if (
            change["version"] != version
            or change["scope"] not in flags
            or change["action"] not in ("pause", "resume")
        ):
            raise ValueError("control replay mismatch")
        flags[change["scope"]] = int(change["action"] == "pause")
    if current["version"] != version or any(current[k] != v for k, v in flags.items()):
        raise ValueError("control replay mismatch")


def _check_book(db: sqlite3.Connection) -> dict[str, Any]:
    book = ledger.snapshot(db)
    projection = book["projection"]
    if projection:
        audit = db.execute(
            "SELECT projection,locked FROM ledger_audit WHERE version=?", (book["version"],)
        ).fetchone()
        if (
            not audit
            or json.loads(audit["projection"]) != projection
            or bool(audit["locked"]) != book["locked"]
        ):
            raise ValueError("ledger replay mismatch")
    if db.execute("SELECT count(*) FROM ledger_audit").fetchone()[0] != book["version"]:
        raise ValueError("ledger audit is incomplete")
    return book


def startup_check(path: Path) -> None:
    with closing(_readonly(path)) as db:
        db.execute("BEGIN")
        check_locks(db)
        _check_book(db)
        if (
            db.execute("PRAGMA quick_check").fetchone()[0] != "ok"
            or db.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise ValueError("startup integrity failure")


def _summary(db: sqlite3.Connection) -> dict[str, Any]:
    if db.execute("PRAGMA application_id").fetchone()[0] != database.APP_ID:
        raise ValueError("wrong database")
    versions = db.execute(
        "SELECT version,checksum,status FROM schema_migrations ORDER BY version"
    ).fetchall()
    if not 15 <= len(versions) <= len(database.MIGRATIONS):
        raise ValueError("unsupported offline version")
    for i, row in enumerate(versions, 1):
        script = database.ROOT / "migrations" / database.MIGRATIONS[i - 1]
        expected = hashlib.sha256(script.read_text(encoding="utf-8").encode()).hexdigest()
        if tuple(row) != (i, expected, "applied"):
            raise ValueError("migration history mismatch")
    if (
        db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
        or db.execute("PRAGMA foreign_key_check").fetchone()
    ):
        raise ValueError("integrity failure")
    controls = dict(db.execute("SELECT * FROM queue_control WHERE singleton=1").fetchone())
    if (
        not controls["maintenance"]
        or db.execute("SELECT 1 FROM tasks WHERE status='running'").fetchone()
    ):
        raise ValueError("maintenance and quiescent worker required")
    check_locks(db)
    book = _check_book(db)
    projection = book["projection"]
    tables = {}
    for name in (
        "sim_ledger",
        "ledger_audit",
        "queue_control",
        "sim_guardian",
        "sim_cases",
        "predictions",
        "prediction_revisions",
        "prediction_results",
        "research_models",
        "task_models",
        "tasks",
        "atlas_memories",
        "atlas_intentions",
        "runtime_events",
        "conversation_messages",
    ):
        digest = hashlib.sha256()
        count = 0
        # 0017 adds an origin column; compare only common columns across versions.
        columns = (
            "seq,message_id,conversation_id,channel,text,at,task_id,reply_to,command_key"
            if name == "conversation_messages"
            else "*"
        )
        for record in db.execute(f"SELECT {columns} FROM {name} ORDER BY rowid"):
            digest.update(json.dumps(tuple(record), separators=(",", ":")).encode())
            count += 1
        tables[name] = {"rows": count, "sha256": digest.hexdigest()}
    return {
        "schema": len(versions),
        "tables": tables,
        "ledger_version": book["version"],
        "cash": projection["cash"] if projection else None,
        "quantity": projection["quantity"] if projection else None,
        "locked": book["locked"],
        "maintenance": True,
        "partitions": [],
    }


def _manifest(path: Path) -> Path:
    return path.with_name(path.name + ".manifest.json")


def backup(path: Path) -> Path:
    with closing(_readonly(path)) as db:
        db.execute("BEGIN")
        _summary(db)
    copy = database.backup(path)
    copy.chmod(0o600)
    with closing(_readonly(copy, sealed=True)) as db:
        summary = _summary(db)
    manifest = _manifest(copy)
    with manifest.open("x", encoding="utf-8") as file:
        manifest.chmod(0o600)
        json.dump(
            {"format": "astra-offline-1", "sha256": checksum(copy), "summary": summary},
            file,
            sort_keys=True,
            indent=2,
        )
    verify(copy)
    return copy


def verify(path: Path) -> dict[str, Any]:
    manifest = _manifest(path)
    if (
        path.suffix != ".bak"
        or path.is_symlink()
        or manifest.is_symlink()
        or manifest.stat().st_size > 100000
    ):
        raise ValueError("unsupported backup")
    for suffix in ("-wal", "-shm", "-journal"):
        if path.with_name(path.name + suffix).exists():
            raise ValueError("not a sealed backup")
    expected = json.loads(manifest.read_text(encoding="utf-8"))
    if expected.get("format") != "astra-offline-1" or checksum(path) != expected.get("sha256"):
        raise ValueError("digest mismatch")
    with closing(_readonly(path, sealed=True)) as db:
        report = _summary(db)
    if report != expected["summary"]:
        raise ValueError("inventory mismatch")
    return report


def restore(path: Path, destination: Path, *, upgrade: bool = False) -> dict[str, Any]:
    before = verify(path)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("restore requires a new directory")
    destination.mkdir(mode=0o700)
    inventory = vault.inspect([database.ROOT, path.parent, destination], destination)
    if not vault.allow(inventory, "history", 3 * path.stat().st_size + 4_000_000):
        raise ValueError("insufficient restore capacity")
    target = destination / "offline" / "astra.sqlite3"
    target.parent.mkdir(mode=0o700)
    with path.open("rb") as src, target.open("xb") as dest:
        while block := src.read(1024 * 1024):
            dest.write(block)
    if (
        checksum(target) != checksum(path)
        or checksum(target) != json.loads(_manifest(path).read_text(encoding="utf-8"))["sha256"]
    ):
        raise ValueError("restore copy mismatch")
    with closing(database.connect(target)) as db:
        # Only the isolated copy is changed. Operator credentials are never packaged.
        db.execute("DELETE FROM sessions")
    if upgrade:
        database.initialize(target)
    with closing(_readonly(target)) as db:
        after = _summary(db)
    if after != {**before, "schema": len(database.MIGRATIONS) if upgrade else before["schema"]}:
        raise ValueError("restored inventory mismatch")
    return after


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("backup")
    sub.add_parser("verify").add_argument("file", type=Path)
    for name in ("restore", "rehearse"):
        mode = sub.add_parser(name)
        mode.add_argument("file", type=Path)
        mode.add_argument("destination", type=Path)
    args = parser.parse_args()
    settings = Settings()
    if args.action == "backup":
        print(backup(settings.path))
    else:
        result = (
            verify(args.file)
            if args.action == "verify"
            else restore(args.file, args.destination, upgrade=args.action == "rehearse")
        )
        print(
            f"OK schema={result['schema']} maintenance=true ledger_version={result['ledger_version']}"
        )


if __name__ == "__main__":
    main()
