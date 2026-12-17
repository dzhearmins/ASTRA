"""Read the append-only report index, never replay whole conversations."""

import json
import sqlite3
from datetime import datetime, timedelta
from typing import Any

from astra.oracle.financials import utc

type Record = dict[str, Any]


def _layer(formed: str, cutoff: str) -> str:
    age = datetime.fromisoformat(cutoff) - datetime.fromisoformat(formed)
    if age <= timedelta(days=7):
        return "SHORT"
    return "MEDIUM" if age <= timedelta(days=90) else "LONG"


def recall(db: sqlite3.Connection, as_of: str) -> Record:
    cutoff = utc(as_of)
    memories = []
    for row in db.execute(
        """SELECT task_id,as_of,formed_at,summary,next_step,refs FROM atlas_memories
        WHERE formed_at<=? AND as_of<=? ORDER BY formed_at DESC,event_cursor DESC LIMIT 20""",
        (cutoff, cutoff),
    ):
        memories.append(
            {
                **dict(row),
                "refs": json.loads(row["refs"]),
                "layer": _layer(row["formed_at"], cutoff),
            }
        )
    intentions = db.execute(
        """SELECT i.task_id,i.trigger,i.description,i.due_at FROM atlas_intentions i JOIN atlas_memories m USING(task_id)
        WHERE m.formed_at<=? AND m.as_of<=? AND (i.closed_at IS NULL OR i.closed_at>?)
        ORDER BY m.formed_at DESC,m.event_cursor DESC LIMIT 20""",
        (cutoff, cutoff, cutoff),
    )
    # Do not project a future checkpoint onto the earlier state of a task.
    pending = db.execute(
        """WITH visible AS (
        SELECT t.task_id,t.version,e.version AS seen_version,e.type,e.id,t.checkpoint,
          row_number() OVER (PARTITION BY t.task_id ORDER BY e.id DESC) AS rank
        FROM runtime_events e JOIN tasks t ON t.task_id=e.resource_id
        WHERE e.type LIKE 'research.%' AND e.at<=? AND t.created_at<=? AND t.as_of<=?
    ) SELECT task_id,CASE WHEN type='research.checkpoint' THEN 'running' ELSE substr(type,10) END AS status,
        CASE WHEN version=seen_version THEN json_extract(checkpoint,'$.stage') END AS stage
      FROM visible WHERE rank=1 AND type IN ('research.ready','research.running','research.checkpoint','research.paused','research.review_required')
      ORDER BY id DESC LIMIT 20""",
        (cutoff, cutoff, cutoff),
    )
    return {
        "as_of": cutoff,
        "memories": memories,
        "intentions": [dict(i) for i in intentions],
        "pending": [dict(p) for p in pending],
    }


def active(db: sqlite3.Connection, as_of: str, limit: int = 900) -> list[Record]:
    """Budget in JSON characters for the simulated model, not vendor tokens."""
    cutoff = utc(as_of)
    rows = db.execute(
        """SELECT m.task_id,m.refs,m.summary,m.formed_at,i.description FROM atlas_memories m
        LEFT JOIN atlas_intentions i ON m.task_id=i.task_id AND (i.closed_at IS NULL OR i.closed_at>?)
        WHERE m.formed_at<=? AND m.as_of<=? ORDER BY m.formed_at DESC,m.event_cursor DESC LIMIT 20""",
        (cutoff, cutoff, cutoff),
    )
    items: list[Record] = []
    for row in rows:
        if _layer(row["formed_at"], cutoff) == "LONG" and not row["description"]:
            continue
        entry = {
            "task_id": row["task_id"],
            "refs": json.loads(row["refs"]),
            "summary": row["summary"],
            "wait": row["description"],
        }
        # The task ID is a stable pointer even when the evidence list itself is large.
        for candidate in (
            entry,
            {"task_id": entry["task_id"], "refs": entry["refs"]},
            {"task_id": entry["task_id"]},
        ):
            if len(json.dumps([*items, candidate], ensure_ascii=False)) <= limit:
                items.append(candidate)
                break
        else:
            break
    return items
