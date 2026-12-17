import asyncio
import hashlib
import json
import secrets
import sqlite3
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import closing
from datetime import UTC, date, datetime
from typing import Any, Literal
from uuid import uuid4

from fastapi import FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, SecretStr
from starlette.exceptions import HTTPException

from astra import scheduler as q
from astra.agent import assignments
from astra.api.statement import Statement
from astra.atlas import memory, profile
from astra.database import capacity, connect, resources
from astra.guardian import service as guardian
from astra.hermes.events import timeline
from astra.integrations.feishu import classify
from astra.maintenance import pressure
from astra.monitoring.overview import build as build_overview
from astra.notifications import bridge, conversation
from astra.oracle import financials, market
from astra.oracle.history import history
from astra.portfolio import ledger
from astra.predictions import registry
from astra.research import development, projects
from astra.settings import Settings, derive

BASE = "/astra/api/v1"
COOKIE = "astra_offline"
Data = dict[str, Any]


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: SecretStr = Field(max_length=128)


class SimText(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=500)


class SimTransport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transport: Literal["online", "offline"]
    expected_version: int = Field(strict=True, ge=0)


class SimAck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    delivery_id: str = Field(pattern="^[0-9a-f]{32}$")
    expected_version: int = Field(strict=True, ge=1)


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=500)
    reply_to: str | None = Field(default=None, pattern="^[a-f0-9]{32}$")


class RiskCommand(Login):
    action: Literal[
        "CHECK",
        "DROP8",
        "DROP12",
        "DROP15",
        "RECOVER",
        "RESET",
        "EXPIRE",
        "ACK",
        "REJECT",
        "RECORD",
        "CANCELLED",
        "REJECTED",
        "UNKNOWN",
    ]
    expected_version: int = Field(strict=True, ge=0)
    expected_ledger_version: int = Field(strict=True, ge=0)
    reason: str = Field(min_length=1, max_length=200, pattern=r"\S")
    case_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    order_id: str | None = Field(default=None, pattern=r"^SIM-[A-Z0-9-]{1,44}$")


class Control(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: Literal["research", "emergency", "gpt", "deepseek", "paid", "proposals", "maintenance"]
    reason: str = Field(min_length=1, max_length=200, pattern=r"\S")
    expected_version: int = Field(ge=0, strict=True)
    password: SecretStr | None = Field(default=None, max_length=128)


class Review(Login):
    reason: str = Field(min_length=1, max_length=200, pattern=r"\S")
    expected_version: int = Field(ge=1, strict=True)


class ModelChange(Review):
    model: Literal["offline-research-v1", "offline-research-compact"]
    cny_per_million: str = Field(pattern=assignments.RATE)


class Idea(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source: Literal["HUMAN", "CURIOSITY"]
    question: str | None = Field(default=None, min_length=1, max_length=300)


class Advance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(strict=True, ge=1)


class Revision(Advance):
    p: str = Field(pattern=registry.PROBABILITY)
    reason: str = Field(min_length=1, max_length=200, pattern=r"\S")


class Verdict(Advance):
    action: Literal["accept", "reject"]
    reason: str = Field(min_length=1, max_length=200, pattern=r"\S")


class Research(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=500)
    as_of: AwareDatetime | None = None
    related_ids: list[str] = Field(default_factory=list, max_length=20)
    conversation_id: str | None = Field(default=None, max_length=64)


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def ok(r: Request, data: Any, **meta: Any) -> Data:
    return {"trace_id": r.state.trace, "data": data, "meta": {"mode": "OFFLINE", **meta}}


def fail(r: Request, code: int) -> JSONResponse:
    messages = {
        401: "请重新登录",
        403: "无权执行此操作",
        404: "记录不存在",
        405: "请求方法不支持",
        409: "状态或请求冲突，请刷新",
        422: "请检查输入和请求标识",
        429: "尝试过于频繁",
        503: "服务暂不可用",
    }
    return JSONResponse(
        {
            "trace_id": r.state.trace,
            "error": {
                "code": f"ASTRA_{code}",
                "message": messages.get(code, "请求失败"),
                "retryable": code in (429, 503),
                "fields": {},
            },
        },
        status_code=code,
    )


def register(app: FastAPI, settings: Settings) -> None:
    path = settings.path
    credential = settings.credential.read_bytes()
    if len(credential) != 80:
        raise RuntimeError("invalid local credential")

    def session(db: sqlite3.Connection, r: Request) -> sqlite3.Row | None:
        token = digest(r.cookies.get(COOKIE, "").encode())
        row: sqlite3.Row | None = db.execute(
            "SELECT * FROM sessions WHERE token_hash=? AND expires>? AND credential_hash=?",
            (token, time.time(), digest(credential)),
        ).fetchone()
        return row

    def verify(db: sqlite3.Connection, password: SecretStr | None, r: Request) -> None:
        now = int(time.time())
        if (
            db.execute(
                "SELECT count(*) FROM access_audit WHERE action='denied' AND at>?", (now - 60,)
            ).fetchone()[0]
            >= 6
        ):
            raise HTTPException(429)
        valid = password is not None and secrets.compare_digest(
            derive(password.get_secret_value(), credential[:16]), credential[16:]
        )
        db.execute(
            "INSERT INTO access_audit(at,action,trace_id) VALUES(?,?,?)",
            (now, "verified" if valid else "denied", r.state.trace),
        )
        if not valid:
            raise HTTPException(401)

    @app.middleware("http")
    async def boundary(r: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        r.state.trace = uuid4().hex
        try:
            if r.url.hostname not in ("localhost", "127.0.0.1"):
                response: Response = fail(r, 403)
            elif r.url.path.startswith(BASE):
                await asyncio.to_thread(authorize, r)
                response = await call_next(r)
            else:
                response = await call_next(r)
        except HTTPException as exc:
            response = fail(r, exc.status_code)
        except sqlite3.Error:
            response = fail(r, 503)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Trace-Id": r.state.trace,
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
            }
        )
        return response

    def authorize(r: Request) -> None:
        write = r.method != "GET"
        if write:
            key = r.headers.get("Idempotency-Key", "")
            if not key.strip() or len(key) > 128 or not key.isprintable():
                raise HTTPException(422)
            r.state.key = key
            if (
                r.headers.get("origin", str(r.base_url).rstrip("/")) != str(r.base_url).rstrip("/")
                or r.headers.get("sec-fetch-site") == "cross-site"
            ):
                raise HTTPException(403)
        if r.url.path == BASE + "/auth/login" and write:
            return
        with closing(connect(path)) as db:
            row = session(db, r)
            if row is None:
                raise HTTPException(401)
            r.state.csrf = row["csrf"]
            if write and not secrets.compare_digest(
                r.headers.get("X-CSRF-Token", "").encode(), row["csrf"].encode()
            ):
                raise HTTPException(403)

    @app.exception_handler(HTTPException)
    async def http_error(r: Request, exc: HTTPException) -> Response:
        return fail(r, exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid(r: Request, exc: RequestValidationError) -> Response:
        return fail(r, 422)

    @app.exception_handler(q.Conflict)
    async def conflict(r: Request, exc: q.Conflict) -> Response:
        return fail(r, 409)

    @app.exception_handler(KeyError)
    async def missing(r: Request, exc: KeyError) -> Response:
        return fail(r, 404)

    @app.post(BASE + "/auth/login")
    def login(r: Request, body: Login, response: Response) -> Data:
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with closing(connect(path)) as db:
            verify(db, body.password, r)
            db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
            db.execute(
                "INSERT INTO sessions VALUES(?,?,?,?)",
                (digest(token.encode()), csrf, int(time.time()) + 28800, digest(credential)),
            )
        response.set_cookie(
            COOKIE,
            token,
            httponly=True,
            samesite="strict",
            path="/astra/",
            secure=r.url.scheme == "https",
        )
        return ok(r, {"csrf": csrf})

    @app.get(BASE + "/auth/session")
    def current(r: Request) -> Data:
        return ok(r, {"csrf": r.state.csrf})

    @app.post(BASE + "/auth/logout")
    def logout(r: Request, response: Response) -> Data:
        with closing(connect(path)) as db:
            db.execute(
                "DELETE FROM sessions WHERE token_hash=?", (digest(r.cookies[COOKIE].encode()),)
            )
        response.delete_cookie(COOKIE, path="/astra/")
        return ok(r, {})

    @app.get(BASE + "/system/overview")
    def dashboard(r: Request) -> Data:
        with closing(connect(path)) as db, db:
            db.execute("BEGIN")
            return ok(r, {**build_overview(db), "memory_pressure": pressure.sample()})

    @app.get(BASE + "/sim-feishu")
    def local_cards(r: Request) -> Data:
        with closing(connect(path)) as db, db:
            db.execute("BEGIN")
            return ok(r, bridge.snapshot(db))

    @app.post(BASE + "/sim-feishu/events")
    def simulate(r: Request, body: SimText) -> Data:
        with closing(connect(path)) as db:
            event = bridge.fixture(r.state.key, body.text)
            try:
                kind = classify(event)["kind"]
                if (
                    kind == "research"
                    and not db.execute(
                        "SELECT 1 FROM sim_inbox WHERE event_id=?", (event["event_id"],)
                    ).fetchone()
                    and not capacity(path, "research", 2_000_000)
                ):
                    raise HTTPException(503)
                return ok(
                    r,
                    bridge.receive(db, event, resources(path) if body.text == "/storage" else None),
                )
            except q.Conflict:
                raise
            except ValueError:
                raise HTTPException(422) from None
            except PermissionError:
                raise HTTPException(403) from None

    @app.post(BASE + "/sim-feishu/transport")
    def transport(r: Request, body: SimTransport) -> Data:
        with closing(connect(path)) as db:
            return ok(r, bridge.change(db, r.state.key, "transport", body.model_dump()))

    @app.post(BASE + "/sim-feishu/ack")
    def acknowledge(r: Request, body: SimAck) -> Data:
        with closing(connect(path)) as db:
            return ok(r, bridge.change(db, r.state.key, "ack", body.model_dump()))

    @app.get(BASE + "/conversations/main")
    def messages(r: Request) -> Data:
        with closing(connect(path)) as db:
            return ok(r, conversation.listing(db))

    @app.post(BASE + "/messages", status_code=202)
    def send(r: Request, body: Message) -> Data:
        with closing(connect(path)) as db:
            if not capacity(path, "research", 2_000_000):
                raise HTTPException(503)
            try:
                return ok(
                    r, conversation.send(db, r.state.key, body.text, body.reply_to, r.state.trace)
                )
            except q.Conflict:
                raise
            except ValueError:
                raise HTTPException(422) from None

    @app.get(BASE + "/system/status")
    def status(r: Request) -> Data:
        with closing(connect(path)) as db:
            seen = db.execute("SELECT seen FROM worker_health").fetchone()
            return ok(
                r,
                {
                    **q.status(db),
                    "worker_online": seen is not None and 0 <= time.time() - seen[0] < 10,
                },
            )

    @app.post(BASE + "/system/{action}")
    def control(r: Request, action: Literal["pause", "resume"], body: Control) -> Data:
        with closing(connect(path)) as db:
            if action == "resume":
                verify(db, body.password, r)
            return ok(
                r,
                q.control(
                    db,
                    r.state.key,
                    action,
                    body.scope,
                    body.reason,
                    body.expected_version,
                    r.state.trace,
                ),
            )

    @app.post(BASE + "/research/{key}/review", status_code=202)
    def review(r: Request, key: str, body: Review) -> Data:
        with closing(connect(path)) as db:
            verify(db, body.password, r)
            return ok(
                r, q.review(db, r.state.key, key, body.reason, body.expected_version, r.state.trace)
            )

    @app.get(BASE + "/stocks/{security_id}/history")
    def daily(
        r: Request,
        security_id: str,
        as_of: AwareDatetime,
        cursor: date | None = None,
        limit: int = Query(20, ge=1, le=100),
    ) -> Data:
        if as_of > datetime.now(UTC):
            raise HTTPException(422)
        try:
            cutoff = financials.utc(as_of.isoformat())
        except OverflowError:
            raise HTTPException(422) from None
        with closing(connect(path)) as db:
            rows = history(
                db, security_id, cutoff, limit + 1, cursor.isoformat() if cursor else None
            )
            return ok(
                r,
                rows[:limit],
                as_of=cutoff,
                freshness="offline_fixture",
                next_cursor=rows[limit - 1]["trade_date"] if len(rows) > limit else None,
            )

    @app.get(BASE + "/events")
    def events(r: Request, as_of: AwareDatetime) -> Data:
        if as_of > datetime.now(UTC):
            raise HTTPException(422)
        try:
            cutoff = financials.utc(as_of.isoformat())
        except OverflowError:
            raise HTTPException(422) from None
        with closing(connect(path)) as db, db:
            db.execute("BEGIN")
            return ok(r, timeline(db, cutoff), as_of=cutoff, freshness="offline_fixture")

    def resolve_cutoff(as_of: AwareDatetime | None) -> str:
        now = datetime.now(UTC)
        if as_of is not None and as_of > now:
            raise HTTPException(422)
        try:
            return financials.utc((as_of or now).isoformat())
        except OverflowError:
            raise HTTPException(422) from None

    @app.get(BASE + "/system/resources")
    def usage(r: Request) -> Data:
        return ok(r, resources(path))

    @app.get(BASE + "/memory")
    def memories(r: Request, as_of: AwareDatetime | None = None) -> Data:
        cutoff = resolve_cutoff(as_of)
        with closing(connect(path)) as db, db:
            db.execute("BEGIN")
            return ok(r, memory.recall(db, cutoff), as_of=cutoff)

    @app.get(BASE + "/companies/{company_id}/profile")
    def company(
        r: Request,
        company_id: str,
        level: int = Query(1, ge=0, le=3),
        as_of: AwareDatetime | None = None,
    ) -> Data:
        cutoff = resolve_cutoff(as_of)
        with closing(connect(path)) as db, db:
            db.execute("BEGIN")
            return ok(r, profile.build(db, company_id, cutoff, level), as_of=cutoff)

    @app.get(BASE + "/market/overview")
    def overview(r: Request, as_of: AwareDatetime) -> Data:
        if as_of > datetime.now(UTC):
            raise HTTPException(422)
        try:
            cutoff = financials.utc(as_of.isoformat())
            with closing(connect(path)) as db, db:
                db.execute("BEGIN")
                data = market.overview(db, cutoff)
                data["financials"] = financials.disclosures(db, cutoff)
                return ok(r, data, as_of=cutoff, freshness="offline_fixture")
        except (OverflowError, ValueError):
            raise HTTPException(422) from None

    @app.get(BASE + "/models")
    def models(r: Request) -> Data:
        with closing(connect(path)) as db:
            return ok(r, assignments.current(db))

    @app.post(BASE + "/models")
    def configure(r: Request, body: ModelChange) -> Data:
        with closing(connect(path)) as db:
            verify(db, body.password, r)
            return ok(
                r,
                assignments.configure(
                    db,
                    r.state.key,
                    body.model,
                    body.cny_per_million,
                    body.reason,
                    body.expected_version,
                    r.state.trace,
                ),
            )

    @app.get(BASE + "/risk-lab")
    def risk_lab(r: Request) -> Data:
        with closing(connect(path)) as db:
            return ok(r, guardian.snapshot(db))

    @app.post(BASE + "/risk-lab")
    def risk_action(r: Request, body: RiskCommand) -> Data:
        with closing(connect(path)) as db:
            verify(db, body.password, r)
            if not capacity(path, "critical", 2_000_000):
                raise HTTPException(503)
            try:
                cmd = body.model_dump(exclude={"password"}, exclude_none=True)
                return ok(r, guardian.apply(db, r.state.key, cmd, r.state.trace))
            except q.Conflict:
                raise
            except ValueError:
                raise HTTPException(422) from None

    @app.get(BASE + "/portfolio")
    def statement(r: Request, as_of: str | None = None) -> Data:
        with closing(connect(path)) as db:
            try:
                return ok(r, ledger.snapshot(db, as_of))
            except ValueError:
                raise HTTPException(422) from None

    @app.post(BASE + "/portfolio/records")
    def record(r: Request, body: Statement) -> Data:
        with closing(connect(path)) as db:
            verify(db, body.password, r)
            if not capacity(path, "critical", 2_000_000):
                raise HTTPException(503)
            try:
                data = ledger.apply(
                    db, r.state.key, body.model_dump(exclude={"password"}), r.state.trace
                )
            except q.Conflict:
                raise
            except ValueError:
                raise HTTPException(422) from None
            return ok(r, data)

    @app.get(BASE + "/predictions")
    def predictions(r: Request) -> Data:
        with closing(connect(path)) as db, db:
            db.execute("BEGIN")
            return ok(r, registry.listing(db))

    @app.get(BASE + "/calibration")
    def calibration(r: Request) -> Data:
        with closing(connect(path)) as db, db:
            db.execute("BEGIN")
            return ok(r, registry.calibration(db))

    @app.post(BASE + "/predictions/{key}/revisions")
    def revision(r: Request, key: str, body: Revision) -> Data:
        with closing(connect(path)) as db:
            return ok(
                r,
                registry.revise(
                    db, r.state.key, key, body.p, body.reason, body.expected_version, r.state.trace
                ),
            )

    @app.get(BASE + "/research-projects")
    def project_list(r: Request) -> Data:
        with closing(connect(path)) as db, db:
            db.execute("BEGIN")
            return ok(r, projects.listing(db))

    @app.post(BASE + "/research-projects", status_code=202)
    def launch(r: Request, body: Idea) -> Data:
        if (body.source == "HUMAN") != (body.question is not None):
            raise HTTPException(422)
        with closing(connect(path)) as db:
            if not db.execute(
                "SELECT 1 FROM queue_commands WHERE operation='project.create' AND command_key=?",
                (r.state.key,),
            ).fetchone() and not capacity(path, "research", 2_000_000):
                raise HTTPException(503)
            return ok(
                r,
                {
                    "project_id": projects.command(
                        db, r.state.key, r.state.trace, source=body.source, question=body.question
                    )
                },
            )

    @app.post(BASE + "/research-projects/{key}/advance", status_code=202)
    def advance(r: Request, key: str, body: Advance) -> Data:
        with closing(connect(path)) as db:
            return ok(
                r,
                {
                    "project_id": projects.command(
                        db,
                        r.state.key,
                        r.state.trace,
                        project_id=key,
                        expected=body.expected_version,
                    )
                },
            )

    @app.get(BASE + "/development-requests")
    def requests(r: Request) -> Data:
        with closing(connect(path)) as db:
            return ok(r, development.listing(db))

    @app.post(BASE + "/development-requests/{key}/review")
    def decide(r: Request, key: str, body: Verdict) -> Data:
        with closing(connect(path)) as db:
            return ok(
                r,
                development.review(
                    db,
                    r.state.key,
                    key,
                    body.action,
                    body.reason,
                    body.expected_version,
                    r.state.trace,
                ),
            )

    @app.get(BASE + "/development-requests/{key}/markdown")
    def export(r: Request, key: str) -> Data:
        with closing(connect(path)) as db:
            return ok(r, {"markdown": development.markdown(db, key)})

    @app.post(BASE + "/research", status_code=202)
    def create(r: Request, body: Research) -> Data:
        payload = body.model_dump()
        if any(not 1 <= len(i) <= 64 for i in body.related_ids):
            raise HTTPException(422)
        if body.as_of:
            if body.as_of > datetime.now(UTC):
                raise HTTPException(422)
            payload["as_of"] = (
                body.as_of.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
            )
        with closing(connect(path)) as db:
            replay = db.execute(
                "SELECT 1 FROM queue_commands WHERE operation='enqueue' AND command_key=?",
                (r.state.key,),
            ).fetchone()
            if not replay and not capacity(path, "research", 2_000_000):
                raise HTTPException(503)
            key = q.enqueue(db, r.state.key, payload, r.state.trace)
            return ok(r, {"task_id": key, "url": BASE + "/research/" + key})

    @app.get(BASE + "/research")
    def listing(r: Request, limit: int = Query(20, ge=1, le=50), cursor: str | None = None) -> Data:
        with closing(connect(path)) as db:
            values = q.list_tasks(db, limit + 1, cursor)
            return ok(
                r,
                values[:limit],
                next_cursor=values[limit - 1]["task_id"] if len(values) > limit else None,
            )

    @app.get(BASE + "/research/{key}")
    @app.get(BASE + "/tasks/{key}")
    def detail(r: Request, key: str) -> Data:
        with closing(connect(path)) as db:
            return ok(r, q.get_task(db, key))

    def poll(r: Request, cursor: int) -> list[Data] | None:
        with closing(connect(path)) as db:
            if session(db, r) is None:
                return None
            return q.events(db, cursor, 100)

    @app.get(BASE + "/stream")
    async def stream(r: Request, after: int = 0) -> StreamingResponse:
        try:
            start = int(r.headers.get("last-event-id", str(after)))
            if not 0 <= start < 2**63:
                raise ValueError
        except ValueError:
            raise HTTPException(422) from None

        async def generate() -> AsyncIterator[str]:
            cursor = start
            last = time.monotonic()
            yield ": connected\n\n"
            while not await r.is_disconnected():
                batch = await asyncio.to_thread(poll, r, cursor)
                if batch is None:
                    break
                for event in batch:
                    cursor = event["id"]
                    yield f"id: {cursor}\ndata: {json.dumps(event)}\n\n"
                if time.monotonic() - last >= 15:
                    yield ": heartbeat\n\n"
                    last = time.monotonic()
                await asyncio.sleep(0.5)

        return StreamingResponse(
            generate(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
        )
