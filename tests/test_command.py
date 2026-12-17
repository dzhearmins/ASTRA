import secrets
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from astra import database, scheduler, worker
from astra.api import BASE
from astra.settings import Settings
from astra.web import create_app


def test_control_isolation(tmp_path: Path) -> None:
    path = tmp_path / "controls.db"
    database.initialize(path)
    with closing(database.connect(path)) as db:

        def change(action: str, scope: str) -> None:
            scheduler.control(
                db, uuid4().hex, action, scope, "测试", scheduler.status(db)["version"], "trace"
            )

        task = scheduler.enqueue(db, "key", {"question": "隔离控制"}, "trace")
        assert scheduler.claim(db, "test")
        for scope in ("paid", "deepseek", "proposals"):
            change("pause", scope)
            assert scheduler.heartbeat(db, "test", task)
        change("pause", "gpt")
        assert not scheduler.heartbeat(db, "test", task)
        change("pause", "maintenance")
        change("resume", "gpt")
        assert scheduler.get_task(db, task)["status"] == "paused"
        database.initialize(path)
        with closing(database.connect(path)) as other:
            assert scheduler.status(other)["paused"]
        change("resume", "maintenance")
        assert scheduler.get_task(db, task)["status"] == "ready"
        assert not scheduler.status(db)["paused"]
        assert set(scheduler.status(db)["scopes"]) == {"paid", "deepseek", "proposals"}
        assert db.execute("SELECT count(*) FROM queue_control_audit").fetchone()[0] == 7


def test_command_center(tmp_path: Path) -> None:
    cfg = Settings(data_root=tmp_path)
    password = secrets.token_hex(16)
    cfg.provision(password)
    with TestClient(create_app(cfg), base_url="http://127.0.0.1") as c:
        for url in ["/system/overview", "/conversations/main"]:
            assert c.get(BASE + url).status_code == 401
        c.headers["Idempotency-Key"] = "login"
        c.headers["X-CSRF-Token"] = c.post(
            BASE + "/auth/login", json={"password": password}
        ).json()["data"]["csrf"]
        initial = c.get(BASE + "/system/overview").json()["data"]
        assert initial["account"]["equity"] is None and initial["worker_at"] is None
        c.headers["Idempotency-Key"] = "maintenance"
        assert (
            c.post(
                BASE + "/system/pause",
                json={"scope": "maintenance", "reason": "演练", "expected_version": 0},
            ).status_code
            == 200
        )
        assert c.post(BASE + "/messages", json={"text": "不能入队"}).status_code == 409
        assert c.get(BASE + "/conversations/main").json()["data"] == []
        c.headers["Idempotency-Key"] = "resume"
        assert (
            c.post(
                BASE + "/system/resume",
                json={
                    "scope": "maintenance",
                    "reason": "已复核",
                    "expected_version": 1,
                    "password": password,
                },
            ).status_code
            == 200
        )
        c.headers["Idempotency-Key"] = "chat"
        response = c.post(BASE + "/messages", json={"text": "/stop"})
        assert response.status_code == 202
        assert (
            c.post(BASE + "/messages", json={"text": "/stop"}).json()["data"]
            == response.json()["data"]
        )
        assert c.post(BASE + "/messages", json={"text": "另一消息"}).status_code == 409
        assert not c.get(BASE + "/system/status").json()["data"]["paused"]
        assert worker.tick(cfg.path)
        first, reply = c.get(BASE + "/conversations/main").json()["data"]
        assert reply["reply_to"] == first["message_id"] and reply["status"] == "completed"
        assert first["task_id"] == response.json()["data"]["task_id"] == reply["task_id"]
        final = c.get(BASE + "/system/overview").json()["data"]
        assert final["cost"]["calls"] == 3 and final["queue"] == {"completed": 1}
        assert password not in str(final) and "/stop" not in str(final)
