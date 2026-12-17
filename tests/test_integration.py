import json
import os
import re
import secrets
import socket
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from astra import database, scheduler, worker
from astra.api import BASE
from astra.settings import Settings
from astra.web import create_app


def test_docs():
    root = database.ROOT
    paths = [
        root / name
        for name in ("AGENTS.md", "LEAD_AGENT_PROMPT.md", "README.md", "ROADMAP.md", "CHANGELOG.md")
    ]
    for n in range(21):
        (doc,) = (root / "docs").glob(f"{n:02}_*.md")
        paths.append(doc)
    for file in paths:
        text = file.read_text(encoding="utf-8")
        assert text.strip()
        for link in re.findall(r"\]\(([^)]+)\)", text):
            if "://" not in link:
                assert (file.parent / link.split("#")[0]).is_file(), link


def test_upgrade(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    with monkeypatch.context() as m:
        m.setattr(database, "MIGRATIONS", database.MIGRATIONS[:1])
        database.initialize(path)
        with closing(database.connect(path)) as db:
            key = scheduler.enqueue(db, "1", {"question": "测试"}, "trace")
    database.initialize(path)
    database.initialize(path)
    (copy,) = tmp_path.glob("*.bak")
    for p in (copy, path):
        with closing(database.connect(p)) as db:
            assert scheduler.get_task(db, key)["question"] == "测试"
            assert db.execute("pragma integrity_check").fetchone()[0] == "ok"
    with closing(database.connect(path)) as db:
        db.execute(
            "insert into schema_migrations(version,checksum) values (?,'future')",
            (len(database.MIGRATIONS) + 1,),
        )
    with pytest.raises(RuntimeError):
        database.initialize(path)


def setup_client(tmp_path):
    cfg = Settings(data_root=tmp_path)
    password = secrets.token_hex(16)
    cfg.provision(password)
    c = TestClient(create_app(cfg), base_url="http://127.0.0.1")
    return cfg, c, password


def login(c, pw):
    result = c.post(
        BASE + "/auth/login", json={"password": pw}, headers={"Idempotency-Key": uuid4().hex}
    )
    assert result.status_code == 200, result.text
    c.headers["X-CSRF-Token"] = result.json()["data"]["csrf"]


def post(c, route, body, key=None):
    return c.post(BASE + route, json=body, headers={"Idempotency-Key": key or uuid4().hex})


def test_auth(tmp_path):
    _cfg, c, pw = setup_client(tmp_path)
    with c:
        for route in ["/system/status", "/stream", "/research", "/openapi.json"]:
            assert c.get(BASE + route).status_code == 401
        assert post(c, "/auth/login", {"password": "wrong"}).status_code == 401
        login(c, pw)
        assert c.get(BASE + "/openapi.json").status_code == 200
        assert c.get(BASE + "/absent").status_code == 404
        assert c.get("/").status_code == 404
        assert post(c, "/research", {"question": " "}).status_code == 422
        assert post(c, "/research", {"question": "a", "as_of": "2024-02-01"}).status_code == 422
        assert (
            post(c, "/research", {"question": "a", "as_of": "2099-02-01T00:00Z"}).status_code == 422
        )
        csrf = c.headers.pop("X-CSRF-Token")
        assert post(c, "/research", {"question": "a"}).status_code == 403
        c.headers["X-CSRF-Token"] = csrf
        token = c.cookies.get("astra_offline")
        assert post(c, "/auth/logout", {}).status_code == 200
        c.cookies.set("astra_offline", token)
        assert c.get(BASE + "/auth/session").status_code == 401


def test_mid_run_pause(tmp_path, monkeypatch):
    cfg, c, pw = setup_client(tmp_path)
    with c:
        login(c, pw)
        key = post(c, "/research", {"question": "样本如何？"}).json()["data"]["task_id"]
        save = scheduler.save_checkpoint
        command = {"scope": "emergency", "expected_version": 0, "reason": "中途停止"}

        def interrupt(db, owner, task_id, checkpoint):
            accepted = save(db, owner, task_id, checkpoint)
            if checkpoint["stage"] == "tool_result":
                assert post(c, "/system/pause", command).status_code == 200
            return accepted

        with monkeypatch.context() as m:
            m.setattr(scheduler, "save_checkpoint", interrupt)
            assert worker.tick(cfg.path)
        assert post(c, "/system/pause", command).status_code == 409
    with TestClient(create_app(cfg), base_url="http://127.0.0.1") as c:
        login(c, pw)
        assert not worker.tick(cfg.path)
        item = c.get(BASE + "/tasks/" + key).json()["data"]
        assert item["status"] == "paused" and item["result"] is None
        assert item["checkpoint"]["stage"] == "tool_result"
        command["expected_version"] = 1
        assert post(c, "/system/resume", command).status_code == 401
        assert post(c, "/system/resume", {**command, "password": pw}).status_code == 200
        assert worker.tick(cfg.path)
        item = c.get(BASE + "/tasks/" + key).json()["data"]
        assert item["status"] == "completed"
        assert item["result"]["evidence"]


@contextmanager
def process(cfg, entry, *args):
    env = {
        **os.environ,
        "PYTHONPATH": str(database.ROOT / "backend"),
        "ASTRA_DATA_ROOT": str(cfg.data_root),
    }
    proc = subprocess.Popen([sys.executable, "-m", "astra." + entry, *args], env=env)
    try:
        yield proc
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def wait_web(client, proc):
    for _ in range(100):
        assert proc.poll() is None
        try:
            if client.get(BASE + "/auth/session").status_code in (401, 200):
                return
        except (httpx.ConnectError, httpx.ReadError, httpx.RemoteProtocolError):
            # The killed Web process can reset a pooled connection on Windows.
            # Retry only the read-only startup probe, never a business command.
            pass
        time.sleep(0.05)
    pytest.fail("Web did not start")


def test_worker_crash_and_manual_recovery(tmp_path, monkeypatch):
    from datetime import timedelta

    cfg, c, pw = setup_client(tmp_path)
    with c:
        login(c, pw)
        url = post(c, "/research", {"question": "崩溃恢复验证"}).json()["data"]["url"]
        # Exit a real worker process immediately after the first committed tool result.
        code = """
import os
from astra import scheduler,worker
from astra.settings import Settings
original=scheduler.save_checkpoint
def crash(db,owner,key,checkpoint):
    accepted=original(db,owner,key,checkpoint)
    if accepted and checkpoint['stage']=='tool_result':
        os._exit(71)
    return accepted
scheduler.save_checkpoint=crash
worker.tick(Settings().path)
"""
        child = subprocess.run(
            [sys.executable, "-c", code],
            env={
                **os.environ,
                "PYTHONPATH": str(database.ROOT / "backend"),
                "ASTRA_DATA_ROOT": str(tmp_path),
            },
            timeout=15,
            check=False,
        )
        assert child.returncode == 71
        interrupted = c.get(url).json()["data"]
        assert interrupted["status"] == "running"
        assert not worker.tick(cfg.path)
        later = scheduler._now() + timedelta(seconds=40)
        with monkeypatch.context() as patch:
            patch.setattr(scheduler, "_now", lambda: later)
            assert not worker.tick(cfg.path)
        item = c.get(url).json()["data"]
        assert item["status"] == "review_required"
        route = url.removeprefix(BASE) + "/review"
        body = {"expected_version": item["version"], "reason": "仅有本地只读查询", "password": pw}
        assert post(c, route, {**body, "password": "wrong"}).status_code == 401
        assert post(c, route, body, "recover").status_code == 202
        assert post(c, route, body, "recover").status_code == 202
        assert post(c, route, body).status_code == 409
        assert worker.tick(cfg.path)
        result = c.get(url).json()["data"]
        assert result["status"] == "completed"
        assert result["checkpoint"]["pages"][:1] == interrupted["checkpoint"]["pages"]
        assert len(result["checkpoint"]["pages"]) == 2
        assert result["checkpoint"]["calls"][0] == interrupted["checkpoint"]["calls"][0]
        assert not worker.tick(cfg.path)


def test_assignment_at_enqueue(tmp_path):
    cfg, c, pw = setup_client(tmp_path)
    with c:
        login(c, pw)
        first = post(c, "/research", {"question": "变更前"}).json()["data"]["url"]
        assert c.get(BASE + "/models").json()["data"]["version"] == 1
        change = {
            "model": "offline-research-compact",
            "cny_per_million": "2.50",
            "password": pw,
            "reason": "隔离验证",
            "expected_version": 1,
        }
        for rate in ["1e2", "NaN", "-1", "0.1234567", "10000", 1.2]:
            assert post(c, "/models", {**change, "cny_per_million": rate}).status_code == 422
        assert post(c, "/models", {**change, "model": "external"}).status_code == 422
        assert post(c, "/models", {**change, "password": "wrong"}).status_code == 401
        for _ in range(2):
            assert post(c, "/models", change, "set").json()["data"]["version"] == 2
        assert post(c, "/models", change).status_code == 409
        assert post(c, "/models", {**change, "cny_per_million": "5"}, "set").status_code == 409
        second = post(c, "/research", {"question": "变更后"}).json()["data"]["url"]
        database.initialize(cfg.path)
        for index, url in enumerate([first, second], 1):
            assert worker.tick(cfg.path)
            task = c.get(url).json()["data"]
            assert task["result"]["cost"]["price_version"] == f"simulation-v{index}"
            assert task["result"]["cost"]["cny_per_million"] == ["0.64", "2.50"][index - 1]
            assert task["checkpoint"]["assignment"]["context_limit"] == [8192, 4096][index - 1]
        with closing(database.connect(cfg.path)) as db:
            assert db.execute("SELECT count(*) FROM research_models").fetchone()[0] == 2
            assert (
                db.execute(
                    "SELECT count(*) FROM runtime_events WHERE type='models.updated'"
                ).fetchone()[0]
                == 1
            )
            assert pw not in "".join(db.iterdump())


def test_daily_history_visibility(tmp_path):
    _cfg, c, pw = setup_client(tmp_path)
    with c:
        login(c, pw)
        url = BASE + "/stocks/SIM-A-1/history"
        assert c.get(url, params={"as_of": "2024-03-05T07:01Z"}).json()["data"] == []
        params = {"as_of": "2024-04-03T07:02Z", "limit": 1}
        first = c.get(url, params=params).json()
        bar = first["data"][0]
        assert bar["close"] == "12.95" and bar["adjustment"] == "RAW"
        assert bar["volume_shares"] == 10000 and bar["turnover_rate"] == "0.001000"
        assert first["meta"]["next_cursor"] == "2024-04-03"
        second = c.get(url, params={**params, "cursor": first["meta"]["next_cursor"]}).json()
        assert (
            second["data"][0]["trade_date"] == "2024-03-05"
            and second["meta"]["next_cursor"] is None
        )
        assert c.get(url.replace("SIM-A-1", "missing"), params=params).status_code == 404


def test_oracle_view_and_research(tmp_path):
    cfg, c, pw = setup_client(tmp_path)
    route = BASE + "/market/overview"
    with c:
        assert c.get(route).status_code == 401
        login(c, pw)
        for invalid in ("2024-03-05T10:00", "2099-01-01T00:00Z", "bad"):
            assert c.get(route, params={"as_of": invalid}).status_code == 422
        for when, expected in [
            ("2024-02-20T01:00Z", None),
            ("2024-03-05T10:00+08:00", "100"),
            ("2024-04-01T23:59Z", "100"),
            ("2024-04-03T02:00Z", "80"),
        ]:
            view = c.get(route, params={"as_of": when}).json()["data"]
            rows = view["financials"]
            if expected is None:
                assert not rows
            else:
                assert rows[0]["cash_flow"] == expected and rows[0]["unit"] == "CNY"
                assert rows[2]["cash_flow"] is None and rows[2]["reason"] == "未披露"
                assert all(
                    row["published_at"] <= row["available_at"] <= view["as_of"]
                    and row["fetched_at"] <= row["available_at"]
                    for row in rows
                )
            url = post(c, "/research", {"question": "现金流", "as_of": when}).json()["data"]["url"]
            assert worker.tick(cfg.path)
            report = c.get(url).json()["data"]["result"]
            assert report["source_ids"] == [row["source_id"] for row in rows]
            assert [e["summary"] for e in report["evidence"]] == [row["summary"] for row in rows]
            assert report["as_of"] == view["as_of"]


def test_oracle_upgrade_and_late_revision(tmp_path, monkeypatch):
    from astra.agent import run
    from astra.oracle.financials import disclosures

    path = tmp_path / "legacy.db"
    cutoff = "2024-03-05T02:00:00.000000Z"
    legacy = [
        {
            "source_id": "SIM-A-v1",
            "available_at": "2024-03-02T00:00:00.000000Z",
            "summary": "模拟甲：上年经营现金流 100 元。",
        },
        {
            "source_id": "SIM-B-v1",
            "available_at": "2024-03-03T01:00:00.000000Z",
            "summary": "模拟乙：上年经营现金流 -20 元。",
        },
        {
            "source_id": "SIM-C-v1",
            "available_at": "2024-03-04T02:00:00.000000Z",
            "summary": "模拟丙：上年经营现金流未披露。",
        },
    ]
    with monkeypatch.context() as m:
        m.setattr(database, "MIGRATIONS", database.MIGRATIONS[:4])
        database.initialize(path)
        with closing(database.connect(path)) as db:
            key = scheduler.enqueue(db, "legacy", {"question": "旧任务", "as_of": cutoff}, "old")
            assert scheduler.claim(db, "owner")

            def save(checkpoint):
                assert scheduler.save_checkpoint(db, "owner", key, checkpoint)
                return checkpoint["stage"] != "tool_result"

            with pytest.raises(InterruptedError):
                run(key, "旧任务", cutoff, None, save, lambda: True, snapshot=lambda _: legacy)
            scheduler.control(db, "stop", "pause", "research", "迁移前", 0, "stop")
    database.initialize(path)
    with closing(database.connect(path)) as db:
        assert scheduler.status(db)["paused"]
        scheduler.control(db, "go", "resume", "research", "恢复", 1, "resume")
        assert worker.tick(path)
        assert scheduler.get_task(db, key)["result"]["evidence"] == legacy
        db.execute(
            "INSERT INTO sim_disclosures VALUES('SIM-A-v3','SIM-A','2023-12-31','CUMULATIVE',3,NULL,?,'77',NULL,'未知披露')",
            (cutoff,),
        )
        assert disclosures(db, cutoff, "SIM-A")[0]["revision"] == 1
        db.execute(
            "INSERT INTO sim_disclosures VALUES('SIM-A-v4','SIM-A','2023-12-31','CUMULATIVE',4,?,?,'75',NULL,'模拟甲：更正为 75 元。')",
            (cutoff, "2024-05-01T00:00:00.000000Z"),
        )
        assert disclosures(db, "2024-04-30T23:59Z", "SIM-A")[0]["revision"] == 2
        new = scheduler.enqueue(
            db, "new", {"question": "最新修订", "as_of": "2024-05-01T00:00Z"}, "new"
        )
        assert worker.tick(path)
        assert scheduler.get_task(db, new)["result"]["source_ids"][0] == "SIM-A-v4"
        assert scheduler.get_task(db, key)["result"]["evidence"] == legacy


def test_real_processes(tmp_path):
    cfg = Settings(data_root=tmp_path)
    pw = secrets.token_hex(16)
    cfg.provision(pw)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=10) as c:
        with process(cfg, "web", "--port", str(port)) as web:
            wait_web(c, web)
            login(c, pw)
            payload = {"question": "虚构样本经营现金流变化？"}
            response = post(c, "/research", payload, "stable")
            assert response.status_code == 202
            url = response.json()["data"]["url"]
            assert post(c, "/research", payload, "stable").json()["data"]["url"] == url
            assert post(c, "/research", {"question": "其他"}, "stable").status_code == 409
            assert len(c.get(BASE + "/research").json()["data"]) == 1
            cursor = c.get(BASE + "/system/status").json()["data"]["event_cursor"]
            with c.stream(
                "GET", BASE + "/stream?after=0", headers={"Last-Event-ID": str(cursor)}
            ) as stream:
                assert stream.status_code == 200
                with process(cfg, "worker"):
                    kinds = []
                    for line in stream.iter_lines():
                        if line.startswith("data:"):
                            event = json.loads(line[5:])
                            assert event["id"] > cursor and "question" not in event
                            cursor = event["id"]
                            kinds.append(event["type"])
                            if event["type"] == "research.completed":
                                break
                        if line == ": heartbeat":
                            pytest.fail("worker timeout")
                    assert kinds[:4] == [
                        "notice.major",
                        "event.created",
                        "event.source_added",
                        "event.created",
                    ]
                    assert kinds[4] == "research.running" and "research.checkpoint" in kinds
            snapshot = c.get(BASE + "/events", params={"as_of": "2024-03-05T02:00Z"}).json()["data"]
            assert len(snapshot["events"]) == 1 and len(snapshot["alerts"]) == 1
            assert len(snapshot["events"][0]["sources"]) == 2
            report = c.get(url).json()["data"]
            assert report["checkpoint"]["stage"] == "completed"
            assert report["result"]["tools"] and report["result"]["evidence"]
            assert report["result"]["cost"]["status"] in ("estimated", "unknown")
        with process(cfg, "web", "--port", str(port)) as web:
            wait_web(c, web)
            assert c.get(url).json()["data"] == report
