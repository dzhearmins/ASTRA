"""Two-window offline investigation. Intentions wake on a visible linked revision only."""

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from astra import scheduler
from astra.hermes.events import timeline
from astra.oracle.financials import disclosures, utc
from astra.predictions import registry
from astra.research import development, explorer
from astra.scheduler import Conflict

FIRST = "2024-03-05T02:00:00.000000Z"
LATER = "2024-04-03T02:00:00.000000Z"
type Data = dict[str, Any]


def _now() -> str:
    return utc(datetime.now(UTC).isoformat())


def _emit(db: sqlite3.Connection, key: str) -> None:
    db.execute(
        """INSERT INTO runtime_events(type,at,resource_id,version,summary,trace_id)
      SELECT 'project.'||status,?,project_id,version,'离线研究项目更新',trace_id FROM research_projects WHERE project_id=?""",
        (_now(), key),
    )


def command(
    db: sqlite3.Connection,
    key: str,
    trace: str,
    *,
    source: str | None = None,
    question: str | None = None,
    project_id: str | None = None,
    expected: int | None = None,
) -> str:
    op = "project.advance" if project_id else "project.create"
    fingerprint = hashlib.sha256(
        json.dumps([source, question, project_id, expected]).encode()
    ).hexdigest()
    with db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute(
            "SELECT fingerprint,response FROM queue_commands WHERE operation=? AND command_key=?",
            (op, key),
        ).fetchone()
        if old:
            if old["fingerprint"] != fingerprint:
                raise Conflict("different command")
            return str(old["response"])
        if scheduler.status(db)["paused"]:
            raise Conflict("locked")
        if project_id is None:
            if source not in ("HUMAN", "CURIOSITY") or (source == "HUMAN") != bool(
                question and question.strip()
            ):
                raise ValueError("question_source")
            if (
                db.execute(
                    "SELECT count(*) FROM research_projects WHERE status NOT IN ('failed','completed','rejected')"
                ).fetchone()[0]
                >= 3
            ):
                raise Conflict("project_limit")
            if db.execute(
                "SELECT 1 FROM research_projects WHERE source=? AND question IS ? AND status NOT IN ('completed','failed','rejected')",
                (source, question),
            ).fetchone():
                raise Conflict("duplicate project")
            project_id = uuid4().hex
            db.execute(
                "INSERT INTO research_projects(project_id,source,question,status,as_of,created_at,trace_id) VALUES(?,?,?,'idea',?,?,?)",
                (project_id, source, question, FIRST, _now(), trace),
            )
        else:
            row = db.execute(
                "SELECT * FROM research_projects WHERE project_id=?", (project_id,)
            ).fetchone()
            if not row:
                raise KeyError(project_id)
            if row["version"] != expected or row["status"] != "waiting" or row["as_of"] != FIRST:
                raise Conflict("not waiting")
            db.execute(
                "UPDATE research_projects SET status='review',version=version+1,as_of=?,trace_id=? WHERE project_id=?",
                (LATER, trace, project_id),
            )
            registry.resolve(db, project_id)
        _emit(db, project_id)
        db.execute("INSERT INTO queue_commands VALUES(?,?,?,?)", (op, key, fingerprint, project_id))
        return project_id


def listing(db: sqlite3.Connection) -> list[Data]:
    items = []
    for row in db.execute(
        "SELECT project_id,source,question,status,version,as_of,plan,failure FROM research_projects ORDER BY created_at DESC LIMIT 50"
    ):
        item = dict(row)
        item["plan"] = json.loads(row["plan"]) if row["plan"] else None
        item["rounds"] = [
            {
                **json.loads(r["assessment"]),
                "task_id": r["task_id"],
                "as_of": r["as_of"],
                "event_id": r["event_id"],
            }
            for r in db.execute(
                """SELECT * FROM project_rounds JOIN tasks USING(task_id) WHERE project_id=? AND assessment IS NOT NULL ORDER BY phase""",
                (row["project_id"],),
            )
        ]
        items.append(item)
    return items


_WORK = """SELECT p.* FROM research_projects p WHERE p.status='idea' OR
(p.status='review' AND EXISTS (SELECT 1 FROM hermes_events e JOIN project_rounds r ON r.event_id=e.previous_id
 WHERE r.project_id=p.project_id AND r.phase=1 AND e.company_id='SIM-A' AND e.available_at<=p.as_of)) OR
(p.status='running' AND EXISTS (SELECT 1 FROM project_rounds r JOIN tasks t USING(task_id) WHERE r.project_id=p.project_id AND r.assessment IS NULL AND t.status IN ('completed','failed')))
ORDER BY p.created_at LIMIT 1"""


def needs_work(db: sqlite3.Connection) -> bool:
    return db.execute(_WORK).fetchone() is not None


def _process(db: sqlite3.Connection, row: sqlite3.Row) -> None:
    cutoff = row["as_of"]
    key = row["project_id"]
    data = disclosures(db, cutoff, "SIM-A")
    events = [e for e in timeline(db, cutoff)["events"] if e["company_id"] == "SIM-A"]
    if row["status"] == "idea":
        plan = explorer.plan(row["source"], row["question"], cutoff, data, events)
        db.execute(
            "UPDATE research_projects SET plan=? WHERE project_id=?",
            (json.dumps(plan, ensure_ascii=False), key),
        )
    else:
        plan = json.loads(row["plan"])
    if row["status"] == "running":
        task = db.execute(
            """SELECT r.phase,t.* FROM project_rounds r JOIN tasks t USING(task_id) WHERE project_id=? AND assessment IS NULL""",
            (key,),
        ).fetchone()
        if task["status"] != "completed":
            raise ValueError("task_failed")
        report = json.loads(task["result"])
        assessment = explorer.evaluate(plan, cutoff, data, events, report)
        target = assessment["status"]
        if (task["phase"] == 1 and target != "waiting") or (
            task["phase"] == 2 and target not in ("completed", "rejected")
        ):
            raise ValueError("invalid_progress")
        db.execute(
            "UPDATE project_rounds SET assessment=? WHERE task_id=?",
            (json.dumps(assessment, ensure_ascii=False), task["task_id"]),
        )
        if task["phase"] == 1:
            development.propose(db, task["task_id"])
            registry.register(db, key, task["task_id"])
    else:
        phase = 1 if row["status"] == "idea" else 2
        event_id = plan["event_id"]
        if phase == 2:
            linked = [
                e
                for e in events
                if e["previous_id"] == event_id and e["chain_id"] == plan["chain_id"]
            ]
            if len(linked) != 1:
                raise ValueError("ambiguous_revision")
            registry.resolve(db, key)
            event_id = linked[0]["event_id"]
            db.execute(
                "UPDATE atlas_intentions SET closed_at=? WHERE task_id=(SELECT task_id FROM project_rounds WHERE project_id=? AND phase=1)",
                (_now(), key),
            )
        task_id = scheduler.insert_ready(
            db,
            {"question": plan["question"], "as_of": cutoff, "related_ids": [key, event_id]},
            row["trace_id"],
        )
        db.execute(
            "INSERT INTO project_rounds(project_id,phase,task_id,event_id) VALUES(?,?,?,?)",
            (key, phase, task_id, event_id),
        )
        target = "running"
    db.execute(
        "UPDATE research_projects SET status=?,version=version+1 WHERE project_id=?", (target, key)
    )
    _emit(db, key)


def step(db: sqlite3.Connection) -> bool:
    # All work here is bounded local data processing; no model or network I/O.
    with db:
        db.execute("BEGIN IMMEDIATE")
        if scheduler.status(db)["paused"]:
            return False
        row = db.execute(_WORK).fetchone()
        if row is None:
            return False
        db.execute("SAVEPOINT project")
        try:
            _process(db, row)
        except ValueError:
            db.execute("ROLLBACK TO project")
            db.execute(
                "UPDATE research_projects SET status='failed',failure='invalid_evidence_or_task',version=version+1 WHERE project_id=?",
                (row["project_id"],),
            )
            _emit(db, row["project_id"])
        db.execute("RELEASE project")
        return True
