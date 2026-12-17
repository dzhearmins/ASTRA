"""OFFLINE predictions: one first forecast per event, never backfit to old reports."""

import json
import re
import sqlite3
from datetime import UTC, datetime
from decimal import Decimal, localcontext
from typing import Any
from uuid import uuid4

from astra.oracle.financials import utc
from astra.predictions import metrics, verifier
from astra.scheduler import Conflict, status

EVENT = "SIM-A:2023-12-31:CUMULATIVE:cash-flow:v2>=v1"
PROBABILITY = r"^(?:0(?:\.[0-9]{1,6})?|1(?:\.0{1,6})?)$"
type Data = dict[str, Any]


def now() -> str:
    return utc(datetime.now(UTC).isoformat())


def _emit(db: sqlite3.Connection, pid: str, kind: str, trace: str) -> None:
    db.execute(
        """INSERT INTO runtime_events(type,at,resource_id,version,summary,trace_id)
        SELECT ?,?,?,coalesce(max(version),0)+1,?,? FROM runtime_events WHERE resource_id=?""",
        ("prediction." + kind, now(), pid, "模拟预测记录更新", trace, pid),
    )


def register(db: sqlite3.Connection, project_id: str, task_id: str) -> None:
    if not db.in_transaction:
        raise RuntimeError("project transaction required")
    origin = db.execute(
        """SELECT p.as_of,p.version,p.trace_id,m.model,m.version AS model_version
        FROM research_projects p JOIN project_rounds r USING(project_id) JOIN task_models t USING(task_id)
        JOIN research_models m ON t.version=m.version
        WHERE p.project_id=? AND p.status='running' AND r.phase=1 AND r.task_id=? AND r.assessment IS NOT NULL""",
        (project_id, task_id),
    ).fetchone()
    if not origin:
        raise ValueError("invalid_prediction_origin")
    prior = db.execute(
        "SELECT prediction_id FROM predictions WHERE event_key=?", (EVENT,)
    ).fetchone()
    if prior:
        pid = prior[0]
    else:
        # A previously advanced replay (including pre-migration projects) cannot
        # be presented as an unseen outcome. Do not manufacture a forecast.
        if db.execute(
            "SELECT 1 FROM research_projects WHERE as_of>? LIMIT 1", (origin["as_of"],)
        ).fetchone():
            return
        rule = verifier.freeze(db, origin["as_of"])
        pid = uuid4().hex
        db.execute(
            """INSERT INTO predictions VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                pid,
                project_id,
                task_id,
                EVENT,
                origin["model"],
                origin["model_version"],
                origin["version"] + 1,
                now(),
                json.dumps(rule, ensure_ascii=False),
                "0.60",
                "0.50",
                "fixed-neutral-v1",
            ),
        )
        _emit(db, pid, "registered", origin["trace_id"])
    db.execute("INSERT INTO prediction_links VALUES(?,?)", (project_id, pid))


def resolve(db: sqlite3.Connection, project_id: str) -> None:
    if not db.in_transaction:
        raise RuntimeError("project transaction required")
    row = db.execute(
        """SELECT p.prediction_id,p.rule,r.as_of,r.trace_id FROM prediction_links l
        JOIN predictions p USING(prediction_id) JOIN research_projects r ON r.project_id=l.project_id
        WHERE l.project_id=? AND r.status='review' """,
        (project_id,),
    ).fetchone()
    if row is None:
        return
    pid = row["prediction_id"]
    last = db.execute(
        "SELECT * FROM prediction_results WHERE prediction_id=? ORDER BY version DESC LIMIT 1",
        (pid,),
    ).fetchone()
    if last and last["status"] == "verified":
        return
    outcome = verifier.verify(db, json.loads(row["rule"]), row["as_of"])
    if outcome["status"] == "pending" or (
        last and last["status"] == outcome["status"] and last["reason"] == outcome["reason"]
    ):
        return
    version = last["version"] + 1 if last else 1
    db.execute(
        "INSERT INTO prediction_results VALUES(?,?,?,?,?,?,?,?)",
        (
            pid,
            version,
            outcome["status"],
            outcome["y"],
            outcome["reason"],
            json.dumps(outcome["refs"]),
            row["as_of"],
            now(),
        ),
    )
    _emit(db, pid, outcome["status"], row["trace_id"])


def _open(db: sqlite3.Connection, pid: str) -> bool:
    return (
        not status(db)["paused"]
        and not db.execute(
            """SELECT 1 FROM prediction_links l JOIN research_projects r USING(project_id)
        WHERE l.prediction_id=? AND r.status!='waiting' """,
            (pid,),
        ).fetchone()
        and not db.execute(
            "SELECT 1 FROM prediction_results WHERE prediction_id=?", (pid,)
        ).fetchone()
    )


def revise(
    db: sqlite3.Connection, key: str, pid: str, p: str, reason: str, expected: int, trace: str
) -> Data:
    if (
        not re.fullmatch(PROBABILITY, p)
        or not reason.strip()
        or len(reason) > 200
        or not key.strip()
    ):
        raise ValueError("invalid_revision")
    with db:
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute(
            "SELECT * FROM prediction_revisions WHERE command_key=?", (key,)
        ).fetchone()
        if prior:
            if (prior["prediction_id"], prior["p"], prior["reason"], prior["version"]) != (
                pid,
                p,
                reason,
                expected + 1,
            ):
                raise Conflict("changed revision")
            return {"version": prior["version"], "p": p}
        if not db.execute("SELECT 1 FROM predictions WHERE prediction_id=?", (pid,)).fetchone():
            raise KeyError(pid)
        version = db.execute(
            "SELECT coalesce(max(version),1) FROM prediction_revisions WHERE prediction_id=?",
            (pid,),
        ).fetchone()[0]
        if version != expected or not _open(db, pid):
            raise Conflict("closed or stale")
        db.execute(
            "INSERT INTO prediction_revisions VALUES(?,?,?,?,?,?)",
            (pid, version + 1, p, now(), reason, key),
        )
        _emit(db, pid, "revised", trace)
        return {"version": version + 1, "p": p}


def listing(db: sqlite3.Connection) -> list[Data]:
    items = []
    for row in db.execute("SELECT * FROM predictions ORDER BY created_at DESC"):
        pid = row["prediction_id"]
        revisions = [
            dict(r)
            for r in db.execute(
                "SELECT version,p,created_at,reason FROM prediction_revisions WHERE prediction_id=? ORDER BY version",
                (pid,),
            )
        ]
        results = [
            {**dict(r), "refs": json.loads(r["refs"])}
            for r in db.execute(
                "SELECT * FROM prediction_results WHERE prediction_id=? ORDER BY version", (pid,)
            )
        ]
        latest = (
            results[-1]
            if results
            else {"status": "pending", "y": None, "reason": "等待模拟验证时点", "refs": []}
        )
        items.append(
            {
                **dict(row),
                "rule": json.loads(row["rule"]),
                "version": len(revisions) + 1,
                "revisions": revisions,
                "results": results,
                "can_revise": _open(db, pid),
                **{k: latest[k] for k in ("status", "y", "reason", "refs")},
            }
        )
    return items


def calibration(db: sqlite3.Connection) -> Data:
    items = listing(db)
    original = metrics.calculate(items)
    revised = metrics.calculate(
        [{**r, "p": r["revisions"][-1]["p"]} for r in items if r["revisions"]]
    )
    total = db.execute(
        "SELECT count(*) FROM project_rounds WHERE phase=1 AND assessment IS NOT NULL"
    ).fetchone()[0]
    linked = db.execute("SELECT count(*) FROM prediction_links").fetchone()[0]
    with localcontext() as ctx:
        ctx.prec = 16
        coverage = str(Decimal(linked) / total) if total else None
    return {
        **original,
        "revised": revised,
        "projects": total,
        "linked": linked,
        "coverage": coverage,
        "overlap": linked - len(items),
        "small_sample": original["verified"] < 30,
    }
