import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from astra import database
from astra.integrations.feishu import answer, classify
from astra.portfolio import ledger

READ = [
    "/status",
    "/account",
    "/positions",
    "/pending",
    "/cost",
    "/tasks",
    "/server",
    "/storage",
    "/models",
    "/context",
    "/today",
    "/help",
    "/panel",
]
CONTROL = ["/pause", "/pause_ai", "/freeze", "/stop"]
RESEARCH = [
    "/research",
    "/stock",
    "/market",
    "/compare",
    "/review",
    "/explain",
    "/memory",
    "/prediction",
]


def event(text: object) -> dict[str, Any]:
    return {
        "app_id": "SIM-APP",
        "tenant_id": "SIM-TENANT",
        "sender_id": "SIM-OWNER",
        "chat_type": "p2p",
        "event_id": "0123456789abcdef" * 2,
        "text": text,
    }


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sqlite3.Connection]:
    monkeypatch.setattr(database, "MIGRATIONS", database.MIGRATIONS[:15])
    path = tmp_path / "sim.sqlite"
    database.initialize(path)
    with closing(database.connect(path)) as connection:
        yield connection


@pytest.mark.parametrize("command", CONTROL)
def test_exact_control_only(command: str) -> None:
    assert classify(event(command)) == {"kind": "control", "command": command, "text": command}
    for text in (
        command.upper(),
        command + " ",
        " " + command,
        command + " now",
        "请执行" + command,
        "／" + command[1:],
        "/research " + command,
    ):
        assert classify(event(text))["kind"] == "redirect"


@pytest.mark.parametrize("field", ["app_id", "tenant_id", "sender_id", "chat_type"])
def test_invalid_identity(field: str) -> None:
    with pytest.raises(PermissionError):
        classify({**event("/stop"), field: "other"})


@pytest.mark.parametrize(
    "field", ["forwarded", "attachment", "url", "nickname", "role", "reply_to", "token"]
)
def test_closed_fields(field: str) -> None:
    with pytest.raises(ValueError):
        classify({**event("/pause"), field: False})
    with pytest.raises(ValueError):
        classify({"text": "/pause"})


@pytest.mark.parametrize(
    "raw",
    [
        None,
        {},
        True,
        "",
        "   ",
        "a" * 501,
        "/stop\n",
        "/st\u200bop",
        "\x00",
        "\ud800",
        "[转发] /stop",
        "附件：模拟",
        "[图片]",
        "https://fixture.invalid",
        "www.fixture.invalid",
        "foo.invalid",
        "[文字](file:///unknown)",
        "ＨＴＴＰＳ：／／fixture.invalid",
        "联系 mailto:a@b.invalid",
    ],
)
def test_invalid_content(raw: object) -> None:
    with pytest.raises(ValueError):
        classify(event(raw))


@pytest.mark.parametrize("key", ["A" * 32, "a" * 31, "a" * 33, "g" * 32, 17, None])
def test_invalid_id(key: object) -> None:
    with pytest.raises(ValueError):
        classify({**event("/pause"), "event_id": key})


@pytest.mark.parametrize(
    "text",
    [
        "/resume",
        "/unlock",
        "/account 100",
        "/buy 100",
        "恢复研究",
        "帮我记账",
        "录入成交",
        "请修改余额",
        "/research 解除暂停",
        "/other",
        "/reconcile",
    ],
)
def test_redirect_never_claims_action(text: str) -> None:
    result = classify(event(text))
    assert result["kind"] == "redirect" and not result["command"]
    assert "Web" in result["text"] and text not in result["text"]


@pytest.mark.parametrize("command", RESEARCH)
def test_research(command: str) -> None:
    text = f"{command} 比较模拟甲和乙"
    assert classify(event(text)) == {"kind": "research", "command": command, "text": text}
    assert classify(event(command))["kind"] == "research"
    assert classify(event("研究模拟甲的成交量"))["kind"] == "research"


def test_all_read_only_commands_are_bounded_and_redacted(db: sqlite3.Connection) -> None:
    ledger.apply(
        db,
        "open",
        {
            "kind": "OPEN",
            "expected_version": 0,
            "at": "2024-03-05T10:00+08:00",
            "cash": "83174.23",
            "frozen": "0",
            "cost": "100",
            "quantity": 7152,
            "sellable": 0,
            "reference": "SIM-PRIVATE",
        },
        "trace-placeholder",
    )
    db.execute("UPDATE queue_control SET emergency=1")
    db.execute(
        "INSERT INTO tasks(task_id,created_at,trace_id,question,as_of,related_ids,status) VALUES('a','now','trace-placeholder','private-question','now','[]','review_required')"
    )
    db.execute("PRAGMA query_only=ON")
    for command in READ:
        assert classify(event(command)) == {"kind": "read", "command": command, "text": command}
        reply = answer(db, command)
        assert reply.startswith("【离线模拟】") and len(reply) <= 300
        assert not any(
            marker in reply
            for marker in (
                "private-question",
                "trace-placeholder",
                "SIM-PRIVATE",
                "83174.23",
                "7152 股",
            )
        )
    assert "已暂停" in answer(db, "/status")
    assert "待人工复核 1 项" in answer(db, "/pending")
    assert "有模拟持仓" in answer(db, "/positions")
    assert "估算未知" in answer(db, "/cost")
    assert "不可用" in answer(db, "/storage")
    assert "123456" in answer(
        db, "/storage", {"complete": True, "used_bytes": 123456, "limit_bytes": 5000000000}
    )
    for command in [*CONTROL, *RESEARCH, "/resume", "/status ", "hello"]:
        with pytest.raises(ValueError):
            answer(db, command)


def test_empty_account_and_storage_untrusted(db: sqlite3.Connection) -> None:
    assert "暂无" in answer(db, "/account") and "暂无" in answer(db, "/positions")
    assert "private" not in answer(
        db, "/storage", {"complete": True, "used_bytes": "private", "limit_bytes": 5000000000}
    )
