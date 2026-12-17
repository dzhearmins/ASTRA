"""Transactional OFFLINE notifications; no network transport or actionable cards."""

import re
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from astra.scheduler import Conflict

_LINK = re.compile(r"/astra/(?:trades|research/[0-9a-f]{32})?")
_MAX_ATTEMPTS = 3


def _stamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _clock(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or _stamp(parsed) != value:
        raise ValueError("expected UTC timestamp with six fractional digits and Z")
    return parsed


def enqueue(
    db: sqlite3.Connection,
    key: str,
    kind: str,
    text: str,
    link: str,
    expires_at: str | None,
) -> str:
    """Append once inside the caller's domain transaction, never send on enqueue."""
    if not db.in_transaction:
        raise RuntimeError("enqueue requires a transaction")
    prior = db.execute(
        "SELECT delivery_id,kind,text,link,expires_at FROM notification_outbox WHERE command_key=?",
        (key,),
    ).fetchone()
    if prior is not None:
        if tuple(prior)[1:] != (kind, text, link, expires_at):
            raise Conflict("notification key reused with different parameters")
        return str(prior["delivery_id"])
    if not key.strip() or not text.strip() or "\x00" in text or not _LINK.fullmatch(link):
        raise ValueError("invalid notification")
    if kind not in ("receipt", "result", "notice", "proposal"):
        raise ValueError("invalid notification kind")
    if expires_at is not None:
        _clock(expires_at)
    elif kind == "proposal":
        raise ValueError("proposal requires an expiry")
    delivery_id = uuid4().hex
    db.execute(
        "INSERT INTO notification_outbox(delivery_id,command_key,kind,text,link,expires_at) "
        "VALUES (?,?,?,?,?,?)",
        (delivery_id, key, kind, text, link, expires_at),
    )
    return delivery_id


def pump(
    db: sqlite3.Connection,
    now: str,
    transport: str = "online",
    *,
    valid: Callable[[str], bool] | None = None,
    connected: Callable[[], bool] | None = None,
) -> bool:
    """Process at most one item. True means a state transition, not confirmed receipt.

    Fake transport outcomes and state changes are atomic under a SQLite write lock.
    A real transport cannot inherit that assumption and is intentionally unsupported.
    """
    clock = _clock(now)
    if transport not in ("online", "offline", "error", "unknown"):
        raise ValueError("unsupported simulation mode")
    db.execute("BEGIN IMMEDIATE")
    with db:
        # Expiry takes precedence even while disconnected or waiting for a retry.
        row = db.execute(
            """SELECT delivery_id FROM notification_outbox WHERE expires_at<=?
               AND status IN ('queued','sent','acknowledged') ORDER BY expires_at,seq LIMIT 1""",
            (now,),
        ).fetchone()
        if row is not None:
            _update(db, row["delivery_id"], "expired")
            return True
        if transport == "offline" or (connected is not None and not connected()):
            return False
        row = db.execute(
            """SELECT delivery_id,kind,attempts FROM notification_outbox
               WHERE status='queued' AND (next_at IS NULL OR next_at<=?) ORDER BY seq LIMIT 1""",
            (now,),
        ).fetchone()
        if row is None:
            return False
        delivery_id = row["delivery_id"]
        if row["kind"] == "proposal" and valid is not None and not valid(delivery_id):
            _update(db, delivery_id, "expired")
            return True
        next_at = None
        if transport == "error":
            attempts = row["attempts"] + 1
            if attempts < _MAX_ATTEMPTS:
                status = "queued"
                next_at = _stamp(clock + timedelta(seconds=2 ** (attempts - 1)))
            else:
                status = "failed"
        else:
            status = "sent" if transport == "online" else "unknown"
        _update(db, delivery_id, status, attempted=True, next_at=next_at)
        return True


def _update(
    db: sqlite3.Connection,
    delivery_id: str,
    status: str,
    *,
    attempted: bool = False,
    next_at: str | None = None,
) -> None:
    db.execute(
        "UPDATE notification_outbox SET status=?,version=version+1,attempts=attempts+?,next_at=? "
        "WHERE delivery_id=?",
        (status, int(attempted), next_at, delivery_id),
    )


def listing(db: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = db.execute(
        """SELECT delivery_id,kind,text,link,status,version,expires_at,attempts
           FROM notification_outbox ORDER BY seq DESC LIMIT 50"""
    )
    return [dict(row) for row in rows]


def ack(db: sqlite3.Connection, delivery_id: str, expected_version: int, now: str) -> None:
    """Record a local acknowledgment, never a trading instruction or proof of reading."""
    if not db.in_transaction:
        raise RuntimeError("ack requires a transaction")
    _clock(now)
    row = db.execute(
        "SELECT status,version,expires_at FROM notification_outbox WHERE delivery_id=?",
        (delivery_id,),
    ).fetchone()
    if row is None:
        raise KeyError(delivery_id)
    if (
        row["status"] != "sent"
        or type(expected_version) is not int
        or row["version"] != expected_version
        or (row["expires_at"] is not None and now >= row["expires_at"])
    ):
        raise Conflict("delivery is stale, expired or not sent")
    _update(db, delivery_id, "acknowledged")
