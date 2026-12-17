"""Measure local OFFLINE Web + Worker including descendants. No business traffic leaves loopback."""

import argparse
import json
import math
import os
import secrets
import socket
import sqlite3
import statistics
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psutil
import requests

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, default=ROOT)
    parser.add_argument("--python", type=Path, default=ROOT / ".venv313/Scripts/python.exe")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output and args.output.exists():
        raise FileExistsError("report exists")
    python = args.python.absolute()
    app = args.app.absolute()
    with ExitStack() as stack:
        temp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        env = {
            **os.environ,
            "ASTRA_MODE": "OFFLINE",
            "ASTRA_DATA_ROOT": str(temp),
            "PYTHONPATH": str(app / "backend"),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        secret = secrets.token_hex(18)
        subprocess.run(
            [
                python,
                "-c",
                "import sys;from astra.settings import Settings;Settings().provision(sys.stdin.read())",
            ],
            input=secret,
            text=True,
            env=env,
            cwd=app,
            check=True,
        )
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        base = f"http://127.0.0.1:{port}/astra/api/v1"
        procs: dict[str, subprocess.Popen[bytes]] = {}
        samples: list[dict[str, Any]] = []
        done = threading.Event()

        def launch(name: str, *params: str) -> None:
            proc = subprocess.Popen([python, "-m", "astra." + name, *params], env=env, cwd=app)
            procs[name] = proc
            stack.callback(proc.wait, 10)
            stack.callback(proc.terminate)

        def measure() -> None:
            while not done.is_set():
                row: dict[str, Any] = {}
                for name, proc in list(procs.items()):
                    try:
                        parent = psutil.Process(proc.pid)
                        tree = [parent, *parent.children(recursive=True)]
                        row[name] = sum(p.memory_info().rss for p in tree)
                        row[name + "_cpu"] = sum(
                            p.cpu_times().user + p.cpu_times().system for p in tree
                        )
                    except psutil.Error:
                        continue
                size = 0
                for f in (temp / "offline").glob("*"):
                    try:
                        size += f.stat().st_size
                    except FileNotFoundError:
                        pass
                row["data"] = size
                samples.append(row)
                done.wait(0.05)

        started = time.monotonic()
        launch("web", "--port", str(port))
        sampler = threading.Thread(target=measure, daemon=True)
        sampler.start()
        stack.callback(sampler.join, 5)
        stack.callback(done.set)
        client = stack.enter_context(requests.Session())
        client.trust_env = False
        for _ in range(100):
            assert procs["web"].poll() is None
            try:
                if client.get(base + "/system/status", timeout=3).status_code == 401:
                    break
            except requests.ConnectionError:
                pass
            time.sleep(0.05)
        else:
            raise RuntimeError("web startup timeout")
        startup = time.monotonic() - started
        login = client.post(
            base + "/auth/login",
            headers={"Idempotency-Key": "login"},
            json={"password": secret},
            timeout=10,
        )
        client.headers["X-CSRF-Token"] = login.json()["data"]["csrf"]

        def post(path: str, key: str, data: dict[str, Any]) -> dict[str, Any]:
            response = client.post(
                base + path, headers={"Idempotency-Key": key}, json=data, timeout=20
            )
            response.raise_for_status()
            return dict(response.json()["data"])

        def submit(i: int) -> tuple[str, float]:
            begin = time.monotonic()
            with requests.Session() as local:
                local.trust_env = False
                local.cookies.update(client.cookies)
                local.headers.update(client.headers)
                response = local.post(
                    base + "/research",
                    headers={"Idempotency-Key": f"sample-{i}"},
                    json={"question": f"隔离财务样本 {i}"},
                    timeout=30,
                )
                assert response.status_code == 202, response.status_code
                return response.json()["data"]["task_id"], time.monotonic() - begin

        def event(after: int) -> dict[str, Any]:
            with client.get(
                base + "/stream", headers={"Last-Event-ID": str(after)}, stream=True, timeout=8
            ) as response:
                response.raise_for_status()
                for line in response.iter_lines(chunk_size=1):
                    if line.startswith(b"data:"):
                        return dict(json.loads(line[5:]))
            raise RuntimeError("missing SSE")

        def status() -> dict[str, Any]:
            return dict(client.get(base + "/system/status", timeout=10).json()["data"])

        pause = post(
            "/system/pause",
            "pause",
            {"scope": "research", "reason": "Worker 尚未启动", "expected_version": 0},
        )
        assert pause["paused"] and not status()["worker_online"]
        assert event(0)["type"] == "system.paused"
        launch("worker")
        for _ in range(80):
            if status()["worker_online"]:
                break
            time.sleep(0.1)
        assert status()["worker_online"] and status()["paused"]
        cursor = status()["event_cursor"]
        post(
            "/system/resume",
            "resume",
            {"scope": "research", "reason": "恢复实验", "expected_version": 1, "password": secret},
        )
        assert event(cursor)["type"] == "system.resumed"
        with ThreadPoolExecutor(3) as pool:
            submitted = list(pool.map(submit, [0, 0, 1, 2, 3, 4, 5, 6, 7]))
        ids = {r[0] for r in submitted}
        assert len(ids) == 8 and submitted[0][0] == submitted[1][0]
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            rows = client.get(base + "/research", timeout=10).json()["data"]
            if len(rows) == 8 and all(r["status"] == "completed" for r in rows):
                break
            assert all(proc.poll() is None for proc in procs.values())
            time.sleep(0.15)
        else:
            raise RuntimeError("research completion timeout")
        assert all(
            r["result"]["decision"] == "NO_ACTION" and r["result"]["source_ids"][0] == "SIM-A-v2"
            for r in rows
        )
        post(
            "/system/pause",
            "hold",
            {"scope": "maintenance", "reason": "结束采样", "expected_version": 2},
        )
        with closing(
            sqlite3.connect((temp / "offline/astra.sqlite3").as_uri() + "?mode=ro", uri=True)
        ) as db:
            assert (
                db.execute("pragma integrity_check").fetchone()[0] == "ok"
                and not db.execute("pragma foreign_key_check").fetchall()
            )
            timings = db.execute(
                """SELECT t.created_at,r.at,c.at FROM tasks t JOIN runtime_events r ON r.resource_id=t.task_id AND r.type='research.running' JOIN runtime_events c ON c.resource_id=t.task_id AND c.type='research.completed' """
            ).fetchall()
            assert (
                len(timings) == 8
                and db.execute("SELECT count(*) FROM atlas_memories").fetchone()[0] == 8
            )
        done.set()
        sampler.join(5)

        def summary(values: list[float]) -> dict[str, float]:
            return {
                "median_ms": round(statistics.median(values) * 1000, 2),
                "p95_ms": round(sorted(values)[math.ceil(0.95 * len(values)) - 1] * 1000, 2),
            }

        both = [s for s in samples if "web" in s and "worker" in s]
        assert both and not sampler.is_alive()
        report = {
            "mode": "OFFLINE",
            "utc": datetime.now(UTC).isoformat(),
            "seconds": round(time.monotonic() - started, 3),
            "startup_ms": round(startup * 1000, 2),
            "psutil": psutil.__version__,
            "samples": len(samples),
            "workers": 1,
            "clients": 3,
            "requests": 9,
            "unique": 8,
            "completed": 8,
            "sse_resume": True,
            "pause_without_worker": True,
            "integrity": "ok",
            "peak_bytes": {k: max(s.get(k, 0) for s in samples) for k in ("web", "worker", "data")},
            "combined_sampled_rss_bytes": max(s["web"] + s["worker"] for s in both),
            "cpu_seconds": {
                k: max(s.get(k + "_cpu", 0) for s in samples) for k in ("web", "worker")
            },
            "http": summary([r[1] for r in submitted]),
            "queue": summary(
                [
                    (datetime.fromisoformat(r) - datetime.fromisoformat(a)).total_seconds()
                    for a, r, _ in timings
                ]
            ),
            "completion": summary(
                [
                    (datetime.fromisoformat(c) - datetime.fromisoformat(a)).total_seconds()
                    for a, _, c in timings
                ]
            ),
        }
        raw = json.dumps(report, indent=2)
        if args.output:
            with args.output.open("x", encoding="utf-8") as file:
                file.write(raw + "\n")
        print(raw)


if __name__ == "__main__":
    main()
