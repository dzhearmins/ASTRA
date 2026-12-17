"""Verify a trusted local build in a freshly extracted directory, using uv cache only."""

import argparse
import os
import secrets
import socket
import subprocess
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from zipfile import ZipFile

import httpx
from package_release import build, verify

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("--uv", default="uv")
    args = parser.parse_args()
    digest = verify(args.archive)
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        assert digest == build(ROOT, folder / "repeat.zip")
        print("PASS identical rebuild", digest)
        app = folder / "unpacked"
        with ZipFile(args.archive) as archive:
            archive.extractall(app)
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("ASTRA_", "UV_", "PYTHON", "VIRTUAL_ENV"))
        }
        env.update(
            PYTHONPATH=str(app / "backend"),
            ASTRA_MODE="OFFLINE",
            ASTRA_DATA_ROOT=str(folder / "data"),
            UV_PYTHON_INSTALL_DIR=str(ROOT / ".tools/python"),
            UV_OFFLINE="1",
        )
        subprocess.run(
            [args.uv, "sync", "--offline", "--locked", "--no-dev", "--python", "3.13"],
            cwd=app,
            env=env,
            check=True,
        )
        python = app / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        pw = secrets.token_hex(24)
        subprocess.run(
            [
                python,
                "-c",
                "import sys;from astra.settings import Settings;Settings().provision(sys.stdin.read())",
            ],
            input=pw,
            text=True,
            cwd=app,
            env=env,
            check=True,
        )
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]

        def launch(*params: str) -> subprocess.Popen[bytes]:
            proc = subprocess.Popen([python, "-m", *params], env=env, cwd=app)
            stack.callback(proc.wait, 10)
            stack.callback(proc.terminate)
            return proc

        web = launch("astra.web", "--port", str(port))
        client = stack.enter_context(
            httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False)
        )
        for _ in range(80):
            assert web.poll() is None
            try:
                page = client.get("/astra/")
                assert page.status_code == 200 and "/astra/assets/" in page.text
                break
            except httpx.ConnectError:
                time.sleep(0.1)
        else:
            raise RuntimeError("Web startup timeout")
        worker = launch("astra.worker")
        base = "/astra/api/v1"
        client.headers["Idempotency-Key"] = "login"
        client.headers["X-CSRF-Token"] = client.post(
            base + "/auth/login", json={"password": pw}
        ).json()["data"]["csrf"]
        client.headers["Idempotency-Key"] = "test"
        task = client.post(base + "/research", json={"question": "虚构现金流验证"})
        assert task.status_code == 202
        for _ in range(120):
            assert worker.poll() is None
            item = client.get(task.json()["data"]["url"]).json()["data"]
            if item["status"] == "completed":
                assert (
                    item["result"]["decision"] == "NO_ACTION"
                    and item["result"]["source_ids"][0] == "SIM-A-v2"
                )
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("Worker timeout")
        client.headers["Idempotency-Key"] = "hold"
        hold = client.post(
            base + "/system/pause",
            json={"scope": "maintenance", "expected_version": 0, "reason": "隔离发行验证"},
        )
        assert hold.json()["data"]["paused"]
        print("PASS isolated offline install, Web, Worker, test research, maintenance")


if __name__ == "__main__":
    main()
