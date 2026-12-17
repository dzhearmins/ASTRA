"""Local-only, append-only operator assignments. Never called by the model."""

import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime
from typing import Any

from astra.agent.model import Assignment
from astra.scheduler import Conflict

CAPACITY = {"offline-research-v1": 8192, "offline-research-compact": 4096}
RATE = r"^(0|[1-9][0-9]{0,3})(\.[0-9]{1,6})?$"
FIELDS = "version,model,cny_per_million,price_version,effective_at"


def current(db: sqlite3.Connection) -> dict[str, Any]:
    return dict(
        db.execute(f"SELECT {FIELDS} FROM research_models ORDER BY version DESC LIMIT 1").fetchone()
    )


def frozen(db: sqlite3.Connection, task_id: str) -> Assignment:
    row = db.execute(
        "SELECT m.* FROM research_models m JOIN task_models t USING(version) WHERE t.task_id=?",
        (task_id,),
    ).fetchone()
    if (
        row is None
        or row["model"] not in CAPACITY
        or not re.fullmatch(RATE, row["cny_per_million"])
    ):
        raise ValueError("invalid_assignment")
    return Assignment(
        model=row["model"],
        price_version=row["price_version"],
        cny_per_million=row["cny_per_million"],
        context_limit=CAPACITY[row["model"]],
    )


def configure(
    db: sqlite3.Connection, key: str, model: str, rate: str, reason: str, expected: int, trace: str
) -> dict[str, Any]:
    if model not in CAPACITY or not re.fullmatch(RATE, rate) or not reason.strip():
        raise ValueError("invalid_assignment")
    fingerprint = hashlib.sha256(json.dumps([model, rate, reason, expected]).encode()).hexdigest()
    with db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute(
            "SELECT fingerprint,response FROM queue_commands WHERE operation='configure' AND command_key=?",
            (key,),
        ).fetchone()
        if old:
            if old["fingerprint"] != fingerprint:
                raise Conflict("reused key")
            return dict(json.loads(old["response"]))
        if current(db)["version"] != expected:
            raise Conflict("stale version")
        version = expected + 1
        now = datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
        db.execute(
            "INSERT INTO research_models VALUES (?,?,?,?,?,?,?)",
            (version, model, rate, f"simulation-v{version}", reason, trace, now),
        )
        db.execute(
            "INSERT INTO runtime_events(type,at,resource_id,version,summary,trace_id) VALUES ('models.updated',?,'models',?,'研究模型配置已更新',?)",
            (now, version, trace),
        )
        result = current(db)
        db.execute(
            "INSERT INTO queue_commands VALUES ('configure',?,?,?)",
            (key, fingerprint, json.dumps(result)),
        )
        return result
