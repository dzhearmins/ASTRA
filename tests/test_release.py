"""Isolated original-site baseline and /astra/ prefix contract. No real proxy."""

import secrets
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.types import Receive, Scope, Send

from astra.api import BASE
from astra.settings import Settings
from astra.web import create_app


def test_prefix_regression(tmp_path: Path) -> None:
    cfg = Settings(data_root=tmp_path)
    secret = secrets.token_hex(16)
    cfg.provision(secret)
    site = FastAPI(openapi_url=None)

    @site.get("/")
    @site.get("/existing")
    @site.get("/astra-other")
    def original() -> dict[str, str]:
        return {"site": "unchanged"}

    with TestClient(site, base_url="http://127.0.0.1:18765") as client:
        paths = ["/", "/existing", "/astra-other", "/unknown"]
        before = [(r.status_code, r.content) for r in (client.get(path) for path in paths)]
        app = create_app(cfg)
        # Dispatch only the approved prefix, preserving ASGI path and browser headers.

    async def proxy(scope: Scope, receive: Receive, send: Send) -> None:
        destination = app if scope.get("path", "").startswith("/astra/") else site
        await destination(scope, receive, send)

    with TestClient(proxy, base_url="http://127.0.0.1:18765") as client:
        assert [(r.status_code, r.content) for r in (client.get(path) for path in paths)] == before
        assert client.get(BASE + "/stream").status_code == 401
        headers = {"Idempotency-Key": "login", "Origin": "http://127.0.0.1:18765"}
        assert (
            client.post(
                BASE + "/auth/login",
                headers={**headers, "Origin": "https://invalid.example"},
                json={"password": secret},
            ).status_code
            == 403
        )
        login = client.post(BASE + "/auth/login", headers=headers, json={"password": secret})
        assert login.status_code == 200
        assert "Path=/astra/" in login.headers["set-cookie"]
        assert "HttpOnly" in login.headers["set-cookie"]
        missing = client.get(BASE + "/unknown")
        assert missing.status_code == 404 and missing.headers["content-type"] == "application/json"
        assert missing.headers["cache-control"] == "no-store"
        for path in (
            "/astra/",
            "/astra/research/" + "a" * 32,
            "/astra/market",
            "/astra/chat",
            "/astra/memory",
            "/astra/trades",
            "/astra/portfolio",
            "/astra/development",
            "/astra/monitor",
            "/astra/settings",
        ):
            page = client.get(path)
            assert page.status_code == 200 and "/astra/assets/" in page.text
            assert "frame-ancestors" in page.headers["content-security-policy"]
