import secrets
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from astra import database, scheduler, worker
from astra.api import BASE
from astra.hermes.events import ingest
from astra.hermes.fixtures import documents, replay
from astra.predictions import registry
from astra.research import projects
from astra.settings import Settings
from astra.web import create_app


def start(path: Path, question: str) -> str:
    with closing(database.connect(path)) as db:
        key = projects.command(db, uuid4().hex, "start", source="HUMAN", question=question)
    for _ in range(3):
        assert worker.tick(path)
    return key


def test_frozen_and_revision(tmp_path: Path) -> None:
    cfg = Settings(data_root=tmp_path)
    password = secrets.token_hex(16)
    cfg.provision(password)
    with (
        TestClient(create_app(cfg), base_url="http://127.0.0.1") as c,
        closing(database.connect(cfg.path)) as db,
    ):
        assert c.get(BASE + "/predictions").status_code == 401
        c.headers["Idempotency-Key"] = "login"
        c.headers["X-CSRF-Token"] = c.post(
            BASE + "/auth/login", json={"password": password}
        ).json()["data"]["csrf"]
        assert c.get(BASE + "/calibration").json()["data"]["coverage"] is None
        assert replay(cfg.path)
        project = start(cfg.path, "现金流下修？")
        frozen = c.get(BASE + "/predictions").json()["data"][0]
        assert frozen["status"] == "pending" and frozen["y"] is None and frozen["can_revise"]
        assert frozen["rule"]["initial_value"] == "100" and "SIM-A-v2" not in str(frozen)
        route = BASE + "/predictions/" + frozen["prediction_id"] + "/revisions"
        body = {"expected_version": 1, "p": "0.2", "reason": "反证风险"}
        invalid: list[dict[str, object]] = [
            {"p": "1.1"},
            {"p": 0.2},
            {"p": "1e-3"},
            {"y": 1},
            {"reason": "  "},
            {"rule": "always"},
        ]
        for bad in invalid:
            assert c.post(route, json={**body, **bad}).status_code == 422
        c.headers["Idempotency-Key"] = "a"
        assert c.post(route, json=body).json()["data"]["version"] == 2
        assert c.post(route, json=body).json()["data"]["version"] == 2
        assert c.post(route, json={**body, "p": "0.1"}).status_code == 409
        c.headers["Idempotency-Key"] = "b"
        assert c.post(route, json=body).status_code == 409
        projects.command(db, "advance", "clock", project_id=project, expected=3)
        assert c.post(route, json={**body, "expected_version": 2}).status_code == 409
        database.initialize(cfg.path)
        final = c.get(BASE + "/predictions").json()["data"][0]
        assert final["status"] == "verified" and final["y"] == 0 and not final["can_revise"]
        assert final["rule"] == frozen["rule"] and final["p"] == "0.60"
        assert final["revisions"][0]["p"] == "0.2"
        scores = c.get(BASE + "/calibration").json()["data"]
        assert (scores["bs"], scores["bs_ref"], scores["bss"]) == ("0.36", "0.25", "-0.44")
        assert scores["revised"]["bs"] == "0.04" and scores["small_sample"]
        for table in ("predictions", "prediction_results", "prediction_revisions"):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(f"DELETE FROM {table}")
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(f"UPDATE {table} SET prediction_id=prediction_id")
        for _ in range(3):
            assert worker.tick(cfg.path)
        start(cfg.path, "另一项目同一事件")
        stats = registry.calibration(db)
        assert stats["linked"] == stats["projects"] == 2 and stats["overlap"] == 1
        assert stats["registered"] == stats["verified"] == 1 and stats["coverage"] == "1"
        assert stats["bs"] == scores["bs"]


def test_no_outcome_before_evidence_and_concurrent_revision(tmp_path: Path) -> None:
    path = tmp_path / "test.db"
    database.initialize(path)
    first, _, progress = documents()
    with closing(database.connect(path)) as db:
        ingest(db, first)
        project = start(path, "首报修订")
        pid = registry.listing(db)[0]["prediction_id"]

        def revise(key: str) -> bool:
            with closing(database.connect(path)) as other:
                try:
                    registry.revise(other, key, pid, "0.8", "上调", 1, "trace")
                except scheduler.Conflict:
                    return False
                return True

        with ThreadPoolExecutor(2) as pool:
            assert sum(pool.map(revise, ["a", "b"])) == 1
        projects.command(db, "clock", "t", project_id=project, expected=3)
        assert registry.calibration(db)["unverifiable"] == 1
        assert registry.calibration(db)["bs"] is None
        assert not worker.tick(path)
        ingest(db, progress)
        assert worker.tick(path)
        scores = registry.listing(db)[0]["results"]
        assert [r["status"] for r in scores] == ["unverifiable", "verified"]
        assert registry.calibration(db)["verified"] == 1
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
