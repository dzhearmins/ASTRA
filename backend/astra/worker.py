import asyncio
import time
from contextlib import closing
from pathlib import Path
from typing import Any
from uuid import uuid4

from astra import scheduler as queue
from astra.agent import run
from astra.agent.assignments import frozen
from astra.atlas.memory import active
from astra.database import capacity, connect, initialize
from astra.hermes.fixtures import replay
from astra.maintenance import pressure, recovery
from astra.notifications.bridge import dispatch
from astra.oracle.financials import evidence
from astra.research import projects
from astra.settings import Settings


def tick(path: Path) -> bool:
    owner = uuid4().hex
    with closing(connect(path)) as db:
        db.execute("INSERT OR REPLACE INTO worker_health VALUES (1,?)", (time.time(),))
        if not pressure.sample()["admit_research"]:
            queue.claim(db, owner, admit=False)
            return False
        if (
            not queue.status(db)["paused"]
            and projects.needs_work(db)
            and capacity(path, "research", 2_000_000)
            and projects.step(db)
        ):
            return True
        ready = db.execute("SELECT 1 FROM tasks WHERE status='ready' LIMIT 1").fetchone()
        admit = (
            ready is not None
            and not queue.status(db)["paused"]
            and capacity(path, "research", 2_000_000)
        )
        task = queue.claim(db, owner, admit=admit)
        if task is None:
            return False
        key = task["task_id"]

        def guard() -> bool:
            return queue.heartbeat(db, owner, key)

        def save(data: dict[str, Any]) -> bool:
            return queue.save_checkpoint(db, owner, key, data)

        try:
            result = run(
                key,
                task["question"],
                task["as_of"],
                task["checkpoint"],
                save,
                guard,
                assignment=frozen(db, key),
                prior=active(db, task["as_of"]) if task["checkpoint"] is None else None,
                snapshot=lambda cutoff: evidence(db, cutoff),
            )
        except InterruptedError:
            return True
        except ValueError:
            queue.finish(db, owner, key, None, "invalid_agent_response")
        except (KeyError, TypeError, ArithmeticError, RuntimeError):
            queue.finish(db, owner, key, None, "research_failed")
        else:
            queue.finish(db, owner, key, result, None)
        return True


async def main() -> None:
    path = Settings().path
    initialize(path)
    recovery.startup_check(path)
    replayed = False
    while True:
        policy = pressure.sample()
        if not replayed and policy["admit_research"]:
            replayed = await asyncio.to_thread(replay, path)
        if policy["batch"]:
            await asyncio.to_thread(dispatch, path, policy["batch"])
        if not await asyncio.to_thread(tick, path):
            await asyncio.sleep(1)


if __name__ == "__main__":
    from astra.maintenance.safe_log import configure

    configure()
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
