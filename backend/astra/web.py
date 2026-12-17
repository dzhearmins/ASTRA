import argparse
from getpass import getpass

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from astra.api import BASE, register
from astra.database import ROOT, initialize
from astra.maintenance.recovery import startup_check
from astra.settings import Settings


def create_app(settings: Settings) -> FastAPI:
    initialize(settings.path)
    startup_check(settings.path)
    app = FastAPI(
        docs_url=None, redoc_url=None, openapi_url=BASE + "/openapi.json", redirect_slashes=False
    )
    register(app, settings)
    dist = ROOT / "frontend" / "dist"
    if (dist / "index.html").is_file():
        app.mount("/astra/assets", StaticFiles(directory=dist / "assets"))

        @app.get("/astra/", include_in_schema=False)
        @app.get("/astra/settings", include_in_schema=False)
        @app.get("/astra/chat", include_in_schema=False)
        @app.get("/astra/monitor", include_in_schema=False)
        @app.get("/astra/trades", include_in_schema=False)
        @app.get("/astra/portfolio", include_in_schema=False)
        @app.get("/astra/development", include_in_schema=False)
        @app.get("/astra/memory", include_in_schema=False)
        @app.get("/astra/market", include_in_schema=False)
        @app.get("/astra/research", include_in_schema=False)
        @app.get("/astra/research/{task_id}", include_in_schema=False)
        def index() -> FileResponse:
            return FileResponse(dist / "index.html")

    return app


if __name__ == "__main__":
    from astra.maintenance.safe_log import configure

    configure()
    args = argparse.ArgumentParser()
    args.add_argument("--init", action="store_true")
    args.add_argument("--port", type=int, default=8765)
    options = args.parse_args()
    config = Settings()
    if options.init:
        config.provision(getpass("创建本地口令（12–128 字符）: "))
    else:
        uvicorn.run(
            create_app(config),
            host="127.0.0.1",
            port=options.port,
            access_log=False,
            log_config=None,
            proxy_headers=False,
        )
