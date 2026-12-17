import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from astra.database import MIGRATIONS, ROOT, connect
from astra.hermes.events import ingest
from astra.hermes.fixtures import documents
from astra.predictions.verifier import freeze, verify

_START = "2024-03-05T02:00:00.000000Z"
_DUE = "2024-04-03T02:00:00.000000Z"


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    with closing(connect(tmp_path / "offline.db")) as conn:
        for name in MIGRATIONS[:7]:
            conn.executescript((ROOT / "migrations" / name).read_text(encoding="utf-8"))
        for doc in documents():
            ingest(conn, doc)
        yield conn


def test_read_only_and_no_lookahead(db: sqlite3.Connection) -> None:
    db.execute("PRAGMA query_only=ON")
    first, _, second = documents()
    rule = freeze(db, _START)
    assert rule["refs"] == ["SIM-A-v1", first.event_id]
    assert rule["initial_value"] == "100" and rule["due_at"] == _DUE
    assert "80" not in rule["question"]
    for cutoff in (_START, "2024-04-03T01:59:59.999999Z"):
        result = verify(db, rule, cutoff)
        assert result["status"] == "pending" and result["y"] is None
        assert result["refs"] == rule["refs"]
    outcome = verify(db, json.loads(json.dumps(rule)), _DUE)
    assert outcome["status"] == "verified" and outcome["y"] == 0
    assert outcome["refs"] == [*rule["refs"], "SIM-A-v2", second.event_id]
    assert verify(db, rule, "2025-01-01T00:00:00Z") == outcome
    assert rule == freeze(db, _START)


def test_invalid_rule_or_clock(db: sqlite3.Connection) -> None:
    rule = freeze(db, _START)
    for key in rule:
        with pytest.raises(ValueError, match="rule"):
            verify(db, {**rule, key: "changed"}, _DUE)
    for unknown in ({}, {**rule, "model_answer": 1}):
        with pytest.raises(ValueError):
            verify(db, unknown, _START)
    for date in (_DUE, "2024-03-05T02:00:00"):
        with pytest.raises(ValueError):
            freeze(db, date)
    with pytest.raises(ValueError):
        verify(db, rule, "2024-02-01T00:00Z")


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE hermes_sources SET source_id='SIM-PRESS-ONLY' WHERE revision=2",
        "UPDATE hermes_sources SET document_id='wrong' WHERE revision=2",
        "UPDATE hermes_sources SET fetched_at='2024-04-04T00:00:00.000000Z' WHERE revision=2",
        "UPDATE hermes_sources SET published_at='bad' WHERE revision=2",
        "UPDATE hermes_events SET previous_id=event_id WHERE step=2",
        "UPDATE hermes_events SET chain_id='other' WHERE step=2",
        "UPDATE hermes_events SET fact='模拟甲将经营现金流修订为 100 元。' WHERE step=2",
        "UPDATE hermes_events SET category='重大事项' WHERE step=2",
        "UPDATE hermes_events SET available_at='2024-04-04T00:00:00.000000Z' WHERE step=2",
        "UPDATE sim_disclosures SET fetched_at='2024-04-04T00:00:00.000000Z' WHERE revision=2",
        "UPDATE sim_disclosures SET published_at=NULL WHERE revision=2",
        "UPDATE sim_disclosures SET revision=3 WHERE revision=2",
        "UPDATE sim_disclosures SET source_id='wrong' WHERE revision=2",
        "UPDATE sim_disclosures SET basis='QUARTER' WHERE revision=2",
        "UPDATE sim_disclosures SET cash_flow=NULL,reason='missing' WHERE revision=2",
        "UPDATE sim_disclosures SET cash_flow='NaN' WHERE revision=2",
    ],
)
def test_broken_evidence_never_scored(db: sqlite3.Connection, change: str) -> None:
    rule = freeze(db, _START)
    # Inject corrupted fixture rows in this test database only.
    db.execute("DROP TRIGGER preserve_disclosure")
    db.execute(change)
    result = verify(db, rule, "2024-05-01T02:00Z")
    assert result["status"] == "unverifiable" and result["y"] is None
    assert result["reason"] and result["refs"] == rule["refs"]


@pytest.mark.parametrize(("amount", "y"), [("100.00", 1), ("100.01", 1), ("99.99", 0), ("-20", 0)])
def test_objective_comparison(db: sqlite3.Connection, amount: str, y: int) -> None:
    db.execute("DROP TRIGGER preserve_disclosure")
    db.execute("UPDATE sim_disclosures SET cash_flow=? WHERE revision=2", (amount,))
    db.execute(
        "UPDATE hermes_events SET fact=? WHERE step=2", (f"模拟甲将经营现金流修订为 {amount} 元。",)
    )
    assert verify(db, freeze(db, _START), _DUE)["y"] == y


def test_reprint_cannot_replace_official_source(db: sqlite3.Connection) -> None:
    rule = freeze(db, _START)
    db.execute("DELETE FROM hermes_sources WHERE source_id='SIM-ISSUER' AND revision=1")
    with pytest.raises(ValueError):
        freeze(db, _START)
    assert verify(db, rule, _DUE)["status"] == "unverifiable"


def test_already_visible_revision_cannot_be_predicted(db: sqlite3.Connection) -> None:
    db.execute("UPDATE hermes_events SET available_at=? WHERE step=2", (_START,))
    with pytest.raises(ValueError):
        freeze(db, _START)
