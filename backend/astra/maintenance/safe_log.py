"""Drop untrusted messages, headers, query strings and tracebacks at the process boundary."""

import logging
import sys
from types import TracebackType


class Minimal(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        level = "ERROR" if record.levelno >= logging.ERROR else "WARNING"
        source = record.name if record.name in {"uvicorn.error", "asyncio", "astra"} else "runtime"
        return f"{level} {source}: diagnostic details withheld"


def _uncaught(error: type[BaseException], value: BaseException, tb: TracebackType | None) -> None:
    if not issubclass(error, KeyboardInterrupt):
        logging.getLogger("astra").error("process failed")


def configure() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(Minimal())
    logging.basicConfig(level=logging.WARNING, handlers=[handler], force=True)
    sys.excepthook = _uncaught
