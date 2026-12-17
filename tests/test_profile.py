import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from astra import database
from astra.atlas.profile import build
from astra.hermes.fixtures import documents, replay

MARCH = "2024-03-05T02:00:00.000000Z"
APRIL = "2024-04-03T02:00:00.000000Z"


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sqlite3.Connection]:
    monkeypatch.setattr(database, "MIGRATIONS", database.MIGRATIONS[:7])
    path = tmp_path / "profile.sqlite"
    database.initialize(path)
    assert replay(path)
    with closing(database.connect(path)) as connection:
        yield connection


def refs(profile: dict[str, Any]) -> set[str]:
    return {ref for section in profile["sections"] for ref in section["refs"]}


def study(db: sqlite3.Connection, task: str, source: str, formed: str = APRIL) -> None:
    report = {"summary": "历史研究结论", "evidence": [{"source_id": source}] * 2}
    db.execute(
        """INSERT INTO tasks(task_id,created_at,trace_id,question,as_of,related_ids,status,result)
           VALUES(?,?,'trace','研究模拟乙 SIM-B',?,'[]','completed',?)""",
        (task, MARCH, MARCH, json.dumps(report)),
    )
    db.execute(
        """INSERT INTO runtime_events(type,at,resource_id,version,summary,trace_id)
           VALUES('research.completed',?,?,1,'完成','trace')""",
        (formed, task),
    )


@pytest.mark.parametrize("level", [0, 1, 2, 3])
def test_point_in_time_and_refs(db: sqlite3.Connection, level: int) -> None:
    db.execute("PRAGMA query_only=ON")
    old = build(db, "SIM-A", "2024-03-05T10:00+08:00", level)
    assert old["name"] == "模拟甲" and old["as_of"] == MARCH
    assert {"SIM-A", "SIM-A-1", "SIM-A-v1"} <= refs(old)
    assert "SIM-A-v2" not in refs(old) and "80 元" not in str(old)
    assert "12.00 元/股" in str(old)
    current = build(db, "SIM-A", APRIL, level)
    assert current["name"] == "模拟甲（更名）" and "SIM-A-v2" in refs(current)
    assert ("SIM-A-v1" in refs(current)) == (level == 3)
    assert (documents()[0].event_id in refs(old)) == (level >= 1)
    assert (documents()[2].event_id in refs(current)) == (level >= 1)
    assert ("推论：" in str(current)) == (level >= 2)
    if level == 3:
        assert "历史披露（已修订）" in str(current)


def test_event_sources_individually_visible(db: sqlite3.Connection) -> None:
    early = build(db, "SIM-A", "2024-03-02T02:59Z", 3)
    assert "SIM-ISSUER:A-2023:v1" in refs(early) and "PRESS-A" not in str(early)
    assert "SIM-PRESS:PRESS-A:v1" in refs(build(db, "SIM-A", "2024-03-02T03:00Z", 3))
    assert documents()[2].event_id not in refs(build(db, "SIM-A", "2024-04-01T23:59Z", 3))


def test_research_uses_completion_time_and_original_source(db: sqlite3.Connection) -> None:
    study(db, "original", "SIM-A-v1")
    study(db, "anachronistic", "SIM-A-v2")
    assert "original" not in refs(build(db, "SIM-A", "2024-04-03T01:59:59Z", 2))
    assert "original" not in refs(build(db, "SIM-B", APRIL, 2))
    profile = build(db, "SIM-A", APRIL, 2)
    studies = [s for s in profile["sections"] if s["title"] == "历史研究"]
    assert len(studies) == 1 and studies[0]["refs"] == ["original", "SIM-A-v1"]
    assert "SIM-A-v2" in refs(profile)


def test_layer_bounds(db: sqlite3.Connection) -> None:
    for i in range(23):
        study(db, f"task-{i:02}", "SIM-A-v1")
    for level, cap in enumerate((0, 1, 5, 20)):
        profile = build(db, "SIM-A", APRIL, level)
        assert len([ref for ref in refs(profile) if ref.startswith("task-")]) == cap


def test_missing_and_delisting(db: sqlite3.Connection) -> None:
    feb = build(db, "SIM-A", "2024-02-29T00:00Z", 3)
    assert refs(feb) == {"SIM-A", "SIM-A-1"} and feb["missing"]
    c = build(db, "SIM-C", APRIL, 3)
    assert "未披露" in str(c["missing"]) and "退市" in str(c)
    assert "SIM-A" not in str(c)
    with pytest.raises(KeyError):
        build(db, "SIM-A", "2023-12-31T23:59Z", 0)
    with pytest.raises(KeyError):
        build(db, "模拟甲", APRIL, 1)
    for invalid in (-1, 4, True):
        with pytest.raises(ValueError):
            build(db, "SIM-A", APRIL, invalid)
