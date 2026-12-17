"""Typed fixture ingress. No arbitrary URLs, user-selected identities or raw content in storage."""

import hashlib
import json
import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

from astra.hermes.extract import extract
from astra.oracle.financials import utc
from astra.scheduler import Conflict, status


@dataclass(frozen=True)
class Document:
    source_id: str
    seq: int
    document_id: str
    company_id: str
    chain_id: str
    step: int
    published_at: str
    fetched_at: str
    raw: bytes
    major: bool = False
    revision: int = 1
    category: str = "业绩公告"

    def validate(self) -> None:
        if self.source_id not in ("SIM-ISSUER", "SIM-PRESS"):
            raise ValueError("source_disabled")
        if any(
            not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key)
            for key in (self.company_id, self.document_id, self.chain_id)
        ):
            raise ValueError("invalid_identifier")
        if any(
            type(i) is not int or not 0 < i < 2**63 for i in (self.seq, self.step, self.revision)
        ):
            raise ValueError("invalid_sequence")
        if type(self.major) is not bool or self.category not in ("业绩公告", "重大事项"):
            raise ValueError("invalid_metadata")
        if self.major and self.source_id != "SIM-ISSUER":
            raise ValueError("untrusted_issuer")
        if self.available > utc(datetime.now(UTC).isoformat()):
            raise ValueError("future_document")

    @property
    def available(self) -> str:
        return max(utc(self.published_at), utc(self.fetched_at))

    @property
    def event_id(self) -> str:
        return uuid5(
            NAMESPACE_URL, f"astra:hermes:{self.company_id}:{self.chain_id}:{self.step}"
        ).hex

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.raw).hexdigest()

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(
            json.dumps(
                [
                    self.source_id,
                    self.seq,
                    self.document_id,
                    self.revision,
                    self.event_id,
                    self.category,
                    self.major,
                    utc(self.published_at),
                    utc(self.fetched_at),
                    self.digest,
                ]
            ).encode()
        ).hexdigest()


def _emit(db: sqlite3.Connection, kind: str, resource: str, version: int) -> None:
    db.execute(
        "INSERT INTO runtime_events(type,at,resource_id,version,summary,trace_id) VALUES(?,?,?,?,?,?)",
        (
            kind,
            utc(datetime.now(UTC).isoformat()),
            resource,
            version,
            "离线事件资料更新",
            uuid4().hex,
        ),
    )


def _alert(db: sqlite3.Connection, doc: Document, held: frozenset[str]) -> None:
    # Independent of classification, priority, and successful parsing.
    if not doc.major or doc.company_id not in held:
        return
    key = uuid5(NAMESPACE_URL, f"astra:notice:{doc.source_id}:{doc.document_id}:{doc.revision}").hex
    row = db.execute("SELECT fingerprint FROM hermes_alerts WHERE alert_id=?", (key,)).fetchone()
    if row:
        if row[0] != doc.fingerprint:
            raise Conflict("notice_version_conflict")
        return
    db.execute(
        "INSERT INTO hermes_alerts VALUES(?,?,?,?,?,?)",
        (
            key,
            doc.company_id,
            doc.document_id,
            doc.available,
            "模拟持仓公司发布重大公告，请独立核对。",
            doc.fingerprint,
        ),
    )
    _emit(db, "notice.major", key, 1)


def _seen(db: sqlite3.Connection, doc: Document) -> bool:
    row = db.execute(
        "SELECT fingerprint FROM hermes_sources WHERE source_id=? AND document_id=? AND revision=?",
        (doc.source_id, doc.document_id, doc.revision),
    ).fetchone()
    if row and row[0] != doc.fingerprint:
        raise Conflict("document_version_conflict")
    if not row:
        last = db.execute(
            "SELECT seq FROM hermes_cursors WHERE source_id=?", (doc.source_id,)
        ).fetchone()
        if doc.seq != (last[0] + 1 if last else 1):
            raise Conflict("noncontiguous_cursor")
    return bool(row)


def _fact(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def _store(db: sqlite3.Connection, doc: Document, fields: dict[str, str]) -> None:
    previous = None
    if doc.step > 1:
        prior = db.execute(
            "SELECT event_id,available_at FROM hermes_events WHERE company_id=? AND chain_id=? AND step=?",
            (doc.company_id, doc.chain_id, doc.step - 1),
        ).fetchone()
        if prior is None or prior["available_at"] > doc.available:
            raise Conflict("missing_predecessor")
        previous = prior["event_id"]
    row = db.execute("SELECT * FROM hermes_events WHERE event_id=?", (doc.event_id,)).fetchone()
    if row:
        if _fact(row["fact"]) != _fact(fields["fact"]) or row["category"] != doc.category:
            raise Conflict("conflicting_fact")
        # Backdated metadata must never expose a later interpretation earlier.
        if doc.available < row["available_at"]:
            raise Conflict("out_of_order_source")
    else:
        db.execute(
            "INSERT INTO hermes_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                doc.event_id,
                doc.company_id,
                doc.chain_id,
                doc.step,
                previous,
                doc.available,
                doc.category,
                fields["title"],
                fields["fact"],
                fields["inference"],
                fields["uncertainty"],
                fields["priority"],
            ),
        )
    db.execute(
        """INSERT INTO hermes_sources(source_id,document_id,revision,seq,event_id,url,published_at,fetched_at,sha256,fingerprint) VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (
            doc.source_id,
            doc.document_id,
            doc.revision,
            doc.seq,
            doc.event_id,
            f"https://fixture.invalid/{doc.source_id}/{doc.document_id}/{doc.revision}",
            utc(doc.published_at),
            utc(doc.fetched_at),
            doc.digest,
            doc.fingerprint,
        ),
    )
    count = db.execute(
        "SELECT count(*) FROM hermes_sources WHERE event_id=?", (doc.event_id,)
    ).fetchone()[0]
    _emit(db, "event.source_added" if row else "event.created", doc.event_id, count)
    db.execute(
        "INSERT INTO hermes_cursors VALUES(?,?) ON CONFLICT(source_id) DO UPDATE SET seq=excluded.seq",
        (doc.source_id, doc.seq),
    )
    db.execute("DELETE FROM hermes_failures WHERE source_id=? AND seq=?", (doc.source_id, doc.seq))


def ingest(db: sqlite3.Connection, doc: Document, held: frozenset[str] = frozenset()) -> str:
    doc.validate()
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute(
            "SELECT 1 FROM sim_companies WHERE company_id=?", (doc.company_id,)
        ).fetchone():
            raise ValueError("unknown_company")
        if "emergency" in status(db)["scopes"]:
            raise Conflict("emergency")
        # A gap in the research feed must not delay an independent major notice.
        prior = db.execute(
            "SELECT fingerprint FROM hermes_sources WHERE source_id=? AND document_id=? AND revision=?",
            (doc.source_id, doc.document_id, doc.revision),
        ).fetchone()
        if prior:
            if prior[0] != doc.fingerprint:
                raise Conflict("document_version_conflict")
            return doc.event_id
        _alert(db, doc, held)
    try:
        fields = extract(doc.raw)
        with db:
            db.execute("BEGIN IMMEDIATE")
            if _seen(db, doc):
                return doc.event_id
            if "emergency" in status(db)["scopes"]:
                raise Conflict("emergency")
            _store(db, doc, fields)
    except ValueError:
        with db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute(
                "SELECT 1 FROM hermes_sources WHERE source_id=? AND seq=?", (doc.source_id, doc.seq)
            ).fetchone():
                db.execute(
                    "INSERT INTO hermes_failures VALUES(?,?,1,'needs_review') ON CONFLICT(source_id,seq) DO UPDATE SET attempts=attempts+1",
                    (doc.source_id, doc.seq),
                )
        raise
    return doc.event_id


def timeline(db: sqlite3.Connection, as_of: str) -> dict[str, Any]:
    cutoff = utc(as_of)
    events = []
    for row in db.execute(
        "SELECT * FROM hermes_events WHERE available_at<=? ORDER BY available_at DESC,step DESC,event_id LIMIT 50",
        (cutoff,),
    ):
        sources = db.execute(
            "SELECT source_id,document_id,revision,url,published_at,fetched_at,available_at,sha256 FROM hermes_sources WHERE event_id=? AND available_at<=? ORDER BY available_at,source_id",
            (row["event_id"], cutoff),
        )
        events.append({**dict(row), "sources": [dict(s) for s in sources]})
    alerts = db.execute(
        "SELECT alert_id,company_id,document_id,available_at,summary FROM hermes_alerts WHERE available_at<=? ORDER BY available_at DESC,alert_id LIMIT 50",
        (cutoff,),
    )
    return {"as_of": cutoff, "events": events, "alerts": [dict(a) for a in alerts]}
