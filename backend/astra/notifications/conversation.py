"""Single OFFLINE conversation. Message text is research input, never a command."""

import sqlite3
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

from astra import scheduler

MAIN = uuid5(NAMESPACE_URL, "astra:conversation:main").hex


def send(
    db: sqlite3.Connection, key: str, text: str, reply_to: str | None, trace_id: str
) -> dict[str, str]:
    """Serialize retries with task creation. A replay never starts a new task."""
    db.execute("BEGIN IMMEDIATE")
    with db:
        return insert_message(db, key, text, reply_to, trace_id)


def insert_message(
    db: sqlite3.Connection,
    key: str,
    text: str,
    reply_to: str | None,
    trace_id: str,
    *,
    origin: str = "web",
) -> dict[str, str]:
    """Insert an authorized Web message within the caller's write transaction."""
    if not db.in_transaction:
        raise RuntimeError("message transaction required")
    if not key.strip() or not text.strip() or len(text) > 500 or "\x00" in text:
        raise ValueError("invalid message")
    if origin not in ("web", "feishu") or (origin == "web" and key.startswith("sim-feishu:")):
        raise ValueError("reserved message key")
    prior = db.execute(
        "SELECT task_id,message_id,text,reply_to FROM conversation_messages "
        "WHERE channel='web' AND command_key=?",
        (key,),
    ).fetchone()
    if prior is not None:
        if (prior["text"], prior["reply_to"]) != (text, reply_to):
            raise scheduler.Conflict("message key reused with different parameters")
        return {"task_id": prior["task_id"], "message_id": prior["message_id"]}
    related: list[str] = []
    if reply_to is not None:
        parent = db.execute(
            "SELECT task_id FROM conversation_messages WHERE conversation_id=? AND message_id=?",
            (MAIN, reply_to),
        ).fetchone()
        if parent is None:
            raise KeyError(reply_to)
        related.append(parent["task_id"])
    task_id = scheduler.insert_ready(
        db, {"question": text, "conversation_id": MAIN, "related_ids": related}, trace_id
    )
    message_id = uuid4().hex
    db.execute(
        """INSERT INTO conversation_messages
           (message_id,conversation_id,channel,text,at,task_id,reply_to,command_key,origin)
           SELECT ?,conversation_id,'web',question,created_at,task_id,?,?,? FROM tasks WHERE task_id=?""",
        (message_id, reply_to, key, origin, task_id),
    )
    return {"task_id": task_id, "message_id": message_id}


def listing(db: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return the latest 50 in insertion order, including current task status."""
    rows = db.execute(
        """SELECT m.message_id,m.conversation_id,CASE WHEN m.channel='web' THEN m.origin ELSE m.channel END AS channel,m.text,m.at,m.task_id,m.reply_to,t.status
           FROM (SELECT * FROM conversation_messages WHERE conversation_id=? ORDER BY seq DESC LIMIT 50) m
           JOIN tasks t ON t.task_id=m.task_id ORDER BY m.seq""",
        (MAIN,),
    )
    return [dict(row) for row in rows]
