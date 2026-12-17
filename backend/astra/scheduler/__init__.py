"""Persistent OFFLINE research queue. One SQLite connection per caller.

Each claim requires a fresh owner token. No transaction spans agent execution.
The append-only runtime_events table doubles as the replayable SSE outbox.
"""

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

type Record = dict[str, Any]


class Conflict(ValueError):
    """The command conflicts with persisted state or an earlier request."""


def _now() -> datetime:
    return datetime.now(UTC)


def _stamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("timezone required")
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _json(value: object) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
    )


@contextmanager
def _write(db: sqlite3.Connection) -> Iterator[None]:
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def _command(db: sqlite3.Connection, op: str, key: str, body: Record) -> tuple[str, Record | None]:
    if not key.strip():
        raise ValueError("missing command key")
    digest = hashlib.sha256(_json(body).encode()).hexdigest()
    row = db.execute(
        "SELECT fingerprint,response FROM queue_commands WHERE operation=? AND command_key=?",
        (op, key),
    ).fetchone()
    if row is None:
        return digest, None
    if row["fingerprint"] != digest:
        raise Conflict("idempotency key reused with different parameters")
    return digest, json.loads(row["response"])


def _remember(db: sqlite3.Connection, op: str, key: str, digest: str, response: Record) -> None:
    db.execute("INSERT INTO queue_commands VALUES (?,?,?,?)", (op, key, digest, _json(response)))


_SCOPES = ("research", "emergency", "gpt", "deepseek", "paid", "proposals", "maintenance")
_RESEARCH_LOCKS = {"research", "emergency", "gpt", "maintenance"}


def status(db: sqlite3.Connection) -> Record:
    # Control version and event cursor must come from a single read snapshot.
    row = db.execute(
        "SELECT *, (SELECT coalesce(max(id),0) FROM runtime_events) AS cursor "
        "FROM queue_control WHERE singleton=1"
    ).fetchone()
    if row is None:
        raise RuntimeError("missing control state")
    flags = dict(row)
    scopes = [name for name in _SCOPES if flags.get(name)]
    return {
        "paused": bool(_RESEARCH_LOCKS.intersection(scopes)),
        "scopes": scopes,
        "version": row["version"],
        "event_cursor": row["cursor"],
    }


def _emit(db: sqlite3.Connection, row: sqlite3.Row, kind: str, trace_id: str | None = None) -> None:
    db.execute(
        "INSERT INTO runtime_events(type,at,resource_id,version,summary,trace_id) "
        "VALUES (?,?,?,?,?,?)",
        (
            "research." + kind,
            _stamp(_now()),
            row["task_id"],
            row["version"],
            kind,
            trace_id or row["trace_id"],
        ),
    )


def events(db: sqlite3.Connection, after: int, limit: int) -> list[Record]:
    if after < 0 or limit <= 0:
        raise ValueError("invalid cursor or limit")
    first, last = db.execute(
        "SELECT coalesce((SELECT min(id) FROM runtime_events),0), "
        "coalesce(max(id),0) FROM runtime_events"
    ).fetchone()
    if after < first - 1 or after > last:
        return [
            {
                "id": last,
                "type": "resync",
                "at": _stamp(_now()),
                "resource_id": "system",
                "version": 0,
                "summary": "resync",
                "trace_id": uuid4().hex,
            }
        ]
    return [
        dict(r)
        for r in db.execute(
            "SELECT * FROM runtime_events WHERE id>? ORDER BY id LIMIT ?", (after, limit)
        )
    ]


def enqueue(db: sqlite3.Connection, key: str, payload: Record, trace_id: str) -> str:
    with _write(db):
        digest, prior = _command(db, "enqueue", key, payload)
        if prior is not None:
            return str(prior["task_id"])
        if status(db)["paused"]:
            raise Conflict("research is paused")
        task_id = insert_ready(db, payload, trace_id)
        _remember(db, "enqueue", key, digest, {"task_id": task_id})
        return task_id


def insert_ready(db: sqlite3.Connection, payload: Record, trace_id: str) -> str:
    """Only for callers with their own transactional deduplication guard."""
    if not db.in_transaction or status(db)["paused"]:
        raise Conflict("active unlocked transaction required")
    now = _now()
    as_of = datetime.fromisoformat(payload["as_of"]) if payload.get("as_of") is not None else now
    task_id = uuid4().hex
    row = db.execute(
        """INSERT INTO tasks(task_id,created_at,trace_id,question,as_of,
                     related_ids,conversation_id,status) VALUES (?,?,?,?,?,?,?,'ready')
                     RETURNING task_id,version,trace_id""",
        (
            task_id,
            _stamp(now),
            trace_id,
            payload["question"],
            _stamp(as_of),
            _json(payload.get("related_ids", [])),
            payload.get("conversation_id"),
        ),
    ).fetchone()
    _emit(db, row, "ready")
    return task_id


def _task(row: sqlite3.Row) -> Record:
    data = {k: row[k] for k in ("task_id", "question", "as_of", "status", "version", "error")}
    for k in ("checkpoint", "result"):
        data[k] = json.loads(row[k]) if row[k] is not None else None
    return data


def get_task(db: sqlite3.Connection, task_id: str) -> Record:
    row = db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
    if row is None:
        raise KeyError(task_id)
    return _task(row)


def list_tasks(db: sqlite3.Connection, limit: int, before: str | None) -> list[Record]:
    if limit <= 0:
        raise ValueError("invalid limit")
    if before is None:
        rows = db.execute("SELECT * FROM tasks ORDER BY seq DESC LIMIT ?", (limit,))
    else:
        cursor = db.execute("SELECT seq FROM tasks WHERE task_id=?", (before,)).fetchone()
        if cursor is None:
            raise KeyError(before)
        rows = db.execute(
            "SELECT * FROM tasks WHERE seq<? ORDER BY seq DESC LIMIT ?", (cursor["seq"], limit)
        )
    return [_task(row) for row in rows]


def _transition(
    db: sqlite3.Connection,
    source: str,
    target: str,
    *,
    expired_at: str | None = None,
    trace_id: str | None = None,
) -> None:
    rows = db.execute(
        """UPDATE tasks SET status=?, version=version+1, lease_owner=NULL,
                       lease_until=NULL, lease_seconds=NULL WHERE status=?
                       AND (? IS NULL OR lease_until<=?) RETURNING task_id,version,trace_id""",
        (target, source, expired_at, expired_at),
    )
    for row in rows:
        _emit(db, row, target, trace_id)


def _expire(db: sqlite3.Connection, now: datetime) -> None:
    _transition(db, "running", "review_required", expired_at=_stamp(now))


def claim(
    db: sqlite3.Connection, owner: str, lease_seconds: int = 30, *, admit: bool = True
) -> Record | None:
    if not owner or lease_seconds <= 0:
        raise ValueError("invalid lease")
    with _write(db):
        now = _now()
        _expire(db, now)
        if not admit or status(db)["paused"]:
            return None
        row = db.execute(
            """UPDATE tasks SET status='running', version=version+1,
                         attempt_count=attempt_count+1, lease_owner=?, lease_seconds=?,
                         lease_until=?, heartbeat_at=? WHERE seq=(SELECT seq FROM tasks
                         WHERE status='ready' ORDER BY seq LIMIT 1) RETURNING *""",
            (owner, lease_seconds, _stamp(now + timedelta(seconds=lease_seconds)), _stamp(now)),
        ).fetchone()
        if row is None:
            return None
        _emit(db, row, "running")
        return _task(row)


def _lease(db: sqlite3.Connection, owner: str, task_id: str, now: datetime) -> int | None:
    _expire(db, now)
    row = db.execute(
        "SELECT status,lease_owner,lease_seconds FROM tasks WHERE task_id=?", (task_id,)
    ).fetchone()
    if row is None:
        raise KeyError(task_id)
    if row["status"] != "running" or row["lease_owner"] != owner or status(db)["paused"]:
        return None
    return int(row["lease_seconds"])


def heartbeat(db: sqlite3.Connection, owner: str, task_id: str) -> bool:
    with _write(db):
        now = _now()
        seconds = _lease(db, owner, task_id, now)
        if seconds is None:
            return False
        db.execute(
            "UPDATE tasks SET heartbeat_at=?,lease_until=? WHERE task_id=?",
            (_stamp(now), _stamp(now + timedelta(seconds=seconds)), task_id),
        )
        return True


def save_checkpoint(db: sqlite3.Connection, owner: str, task_id: str, checkpoint: Record) -> bool:
    with _write(db):
        if _lease(db, owner, task_id, _now()) is None:
            return False
        row = db.execute(
            "UPDATE tasks SET checkpoint=?,version=version+1 WHERE task_id=? "
            "RETURNING task_id,version,trace_id",
            (_json(checkpoint), task_id),
        ).fetchone()
        _emit(db, row, "checkpoint")
        return True


def finish(
    db: sqlite3.Connection, owner: str, task_id: str, result: Record | None, error: str | None
) -> bool:
    with _write(db):
        if _lease(db, owner, task_id, _now()) is None:
            return False
        if (result is None) == (error is None):
            raise ValueError("expected either result or error")
        target = "completed" if result is not None else "failed"
        row = db.execute(
            """UPDATE tasks SET status=?, result=?, error=?, version=version+1,
                         lease_owner=NULL, lease_until=NULL, lease_seconds=NULL WHERE task_id=?
                         RETURNING task_id,version,trace_id""",
            (target, _json(result) if result is not None else None, error, task_id),
        ).fetchone()
        _emit(db, row, target)
        return True


def review(
    db: sqlite3.Connection,
    key: str,
    task_id: str,
    reason: str,
    expected_version: int,
    trace_id: str,
) -> Record:
    """Release a manually verified OFFLINE read-only task without discarding its checkpoint."""
    if not reason.strip():
        raise ValueError("review reason required")
    body = {"task_id": task_id, "reason": reason, "expected_version": expected_version}
    with _write(db):
        digest, prior = _command(db, "review", key, body)
        if prior is not None:
            return prior
        if status(db)["paused"]:
            raise Conflict("research is paused")
        row = db.execute(
            "UPDATE tasks SET status='ready',version=version+1 "
            "WHERE task_id=? AND version=? AND status='review_required' "
            "RETURNING task_id,status,version,trace_id",
            (task_id, expected_version),
        ).fetchone()
        if row is None:
            if not db.execute("SELECT 1 FROM tasks WHERE task_id=?", (task_id,)).fetchone():
                raise KeyError(task_id)
            raise Conflict("stale task version or review not required")
        _emit(db, row, "ready", trace_id)
        db.execute(
            "INSERT INTO queue_review_audit(task_id,version,reason,command_key) VALUES (?,?,?,?)",
            (task_id, row["version"], reason, key),
        )
        response = {"task_id": task_id, "status": "ready", "version": row["version"]}
        _remember(db, "review", key, digest, response)
        return response


def control(
    db: sqlite3.Connection,
    key: str,
    action: str,
    scope: str,
    reason: str,
    expected_version: int,
    trace_id: str,
) -> Record:
    if action not in ("pause", "resume") or scope not in _SCOPES or not reason.strip():
        raise ValueError("invalid control command")
    body = {"scope": scope, "reason": reason, "expected_version": expected_version}
    with _write(db):
        digest, prior = _command(db, action, key, body)
        if prior is not None:
            return prior
        state = status(db)
        if expected_version != state["version"]:
            raise Conflict("stale control version")
        _change(db, state, action, scope, reason, expected_version, trace_id)
        response = status(db)
        _remember(db, action, key, digest, response)
        return response


def pause_in_transaction(db: sqlite3.Connection, scope: str, trace_id: str) -> None:
    if scope not in _SCOPES or not db.in_transaction:
        raise ValueError("invalid_pause")
    state = status(db)
    if scope not in state["scopes"]:
        _change(
            db, state, "pause", scope, "OFFLINE SIM private control", state["version"], trace_id
        )


def _change(
    db: sqlite3.Connection,
    state: Record,
    action: str,
    scope: str,
    reason: str,
    expected_version: int,
    trace_id: str,
) -> None:
    if scope not in _SCOPES:
        raise ValueError("invalid_scope")
    scopes = set(state["scopes"])
    _expire(db, _now())  # Never turn expired work into resumable paused work.
    if action == "pause":
        scopes.add(scope)
        if scope in _RESEARCH_LOCKS:
            _transition(db, "running", "paused", trace_id=trace_id)
    else:
        scopes.discard(scope)
        if scope in _RESEARCH_LOCKS and not _RESEARCH_LOCKS.intersection(scopes):
            _transition(db, "paused", "ready", trace_id=trace_id)
    version = expected_version + 1
    db.execute(
        f"UPDATE queue_control SET version=?, {scope}=? WHERE singleton=1",
        (version, scope in scopes),
    )
    event = db.execute(
        "INSERT INTO runtime_events(type,at,resource_id,version,summary,trace_id) "
        "VALUES (?,?,?,?,?,?)",
        ("system." + action + "d", _stamp(_now()), "system", version, scope, trace_id),
    )
    db.execute(
        "INSERT INTO queue_control_audit VALUES (?,?,?,?,?)",
        (version, action, scope, reason, event.lastrowid),
    )
