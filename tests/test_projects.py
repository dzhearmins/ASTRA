import secrets
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from astra import database, scheduler, worker
from astra.api import BASE
from astra.hermes.events import ingest
from astra.hermes.fixtures import documents
from astra.research import projects
from astra.settings import Settings
from astra.web import create_app


@pytest.mark.parametrize("source", ["HUMAN", "CURIOSITY"])
def test_project_roundtrip(tmp_path: Path, source: str) -> None:
    cfg = Settings(data_root=tmp_path)
    password = secrets.token_hex(16)
    cfg.provision(password)
    with (
        TestClient(create_app(cfg), base_url="http://127.0.0.1") as c,
        closing(database.connect(cfg.path)) as db,
    ):

        def post(route: str, body: dict[str, Any], key: str = "") -> Any:
            return c.post(BASE + route, json=body, headers={"Idempotency-Key": key or uuid4().hex})

        assert c.get(BASE + "/development-requests").status_code == 401
        c.headers["X-CSRF-Token"] = post("/auth/login", {"password": password}).json()["data"][
            "csrf"
        ]
        route = "/research-projects"
        assert post(route, {"source": "CURIOSITY", "question": "自行切换权限"}).status_code == 422
        assert post(route, {"source": "HUMAN"}).status_code == 422
        payload = {"source": source}
        if source == "HUMAN":
            payload["question"] = "首版能维持吗？"
        original, copy, progress = documents()
        ingest(db, original)
        res = post(route, payload, "create")
        assert res.status_code == 202
        key = res.json()["data"]["project_id"]
        assert post(route, payload, "create").json()["data"]["project_id"] == key
        assert post(route, payload).status_code == 409
        for _ in range(3):
            assert worker.tick(cfg.path)
        first = c.get(BASE + route).json()["data"][0]
        assert first["status"] == "waiting" and first["source"] == source
        assert first["plan"]["initial_value"] == "100"
        assert first["rounds"][0]["conclusion"] == "inconclusive"
        assert first["rounds"][0]["counterexample"] and first["plan"]["question"]
        assert "SIM-A-v2" not in str(first)
        assert db.execute("SELECT trigger FROM atlas_intentions").fetchone()[0] == "EVENT"
        scheduler.control(db, "pause", "pause", "research", "暂停", 0, "pause")
        clock = route + "/" + key + "/advance"
        advance = {"expected_version": first["version"]}
        assert post(clock, advance).status_code == 409
        scheduler.control(db, "resume", "resume", "research", "继续", 1, "resume")
        assert post(clock, advance, "advance").status_code == 202
        assert post(clock, advance, "advance").status_code == 202
        assert post(clock, advance).status_code == 409
        ingest(db, copy)
        assert not worker.tick(cfg.path)
        assert len(scheduler.list_tasks(db, 10, None)) == 1
        ingest(db, progress)
        database.initialize(cfg.path)
        for _ in range(3):
            assert worker.tick(cfg.path)
        assert not worker.tick(cfg.path)
        final = c.get(BASE + route).json()["data"][0]
        assert final["status"] == "rejected"
        assert final["plan"] == first["plan"] and final["rounds"][0] == first["rounds"][0]
        assert (
            final["rounds"][1]["decision"] == "NO_ACTION" and "80" in final["rounds"][1]["summary"]
        )
        assert not db.execute("SELECT 1 FROM atlas_intentions WHERE closed_at IS NULL").fetchall()
        assert len(scheduler.list_tasks(db, 10, None)) == 2
        request = c.get(BASE + "/development-requests").json()["data"][0]
        base = "/development-requests/" + request["request_id"]
        assert (
            post(
                base + "/review",
                {"expected_version": request["version"], "action": "accept", "reason": "有价值"},
            ).status_code
            == 200
        )
        md = c.get(BASE + base + "/markdown").json()["data"]["markdown"]
        assert first["rounds"][0]["task_id"] in md and "已接受" in md


def test_concurrent_planning_and_pause(tmp_path: Path) -> None:
    path = tmp_path / "sim.db"
    database.initialize(path)
    with closing(database.connect(path)) as db:
        ingest(db, documents()[0])
        projects.command(db, "c", "trace", source="CURIOSITY")
        scheduler.control(db, "s", "pause", "emergency", "stop", 0, "s")
        assert not projects.step(db)
        scheduler.control(db, "r", "resume", "emergency", "ok", 1, "r")

        def step(_: int) -> bool:
            with closing(database.connect(path)) as other:
                return projects.step(other)

        with ThreadPoolExecutor(2) as pool:
            assert sum(pool.map(step, range(2))) == 1
        assert len(scheduler.list_tasks(db, 10, None)) == 1
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
