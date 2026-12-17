"""Read-only OFFLINE quota accounting. Callers reserve concurrent peaks together."""

import os
import shutil
import stat
from pathlib import Path
from typing import Any

_MB = 1_000_000
_LIMIT = 5000 * _MB
_FREE_RESERVE = 100 * _MB
_THRESHOLDS = (
    (_LIMIT, "FULL"),
    (4600 * _MB, "ESSENTIAL"),
    (4300 * _MB, "NO_HISTORY"),
    (3800 * _MB, "CLEAN"),
    (3000 * _MB, "WATCH"),
    (0, "NORMAL"),
)
_STOPS = {"critical": _LIMIT, "research": 4600 * _MB, "history": 4300 * _MB}


def _level(used: int) -> str:
    return next(name for threshold, name in _THRESHOLDS if used >= threshold)


def _link(info: os.stat_result) -> bool:
    # Windows junctions and other reparse points are not necessarily S_IFLNK.
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _root(path: Path) -> Path:
    # resolve() would already have traversed a link. Check every component instead.
    path = path.absolute()
    if ".." in path.parts:
        raise ValueError("ambiguous root")
    for part in (*reversed(path.parents), path):
        if _link(part.lstat()):
            raise ValueError("linked root")
    return path


def inspect(roots: list[Path], write_root: Path) -> dict[str, Any]:
    """Sum logical file lengths once per device/inode, including WAL and hidden files.

    Links inside a tree do not expand its scope. Explicit roots must be real paths.
    A partial inventory remains useful for display, never for authorizing a write.
    """
    used = free = 0
    complete = bool(roots)
    seen: set[tuple[int, int]] = set()
    pending: list[Path] = []
    for root in roots:
        try:
            pending.append(_root(root))
        except (OSError, ValueError):
            complete = False
    while pending:
        path = pending.pop()
        try:
            info = path.lstat()
            if _link(info):
                continue
            identity = (info.st_dev, info.st_ino)
            if not info.st_ino or info.st_size < 0:
                complete = False
                continue
            if identity in seen:
                continue
            seen.add(identity)
            if stat.S_ISDIR(info.st_mode):
                pending.extend(path.iterdir())
            elif stat.S_ISREG(info.st_mode):
                used += info.st_size
            else:
                complete = False
        except (OSError, ValueError):
            complete = False
    try:
        target = _root(write_root)
        info = target.lstat()
        if not stat.S_ISDIR(info.st_mode) or (info.st_dev, info.st_ino) not in seen:
            complete = False
        else:
            free = shutil.disk_usage(target).free
    except (OSError, ValueError):
        complete = False
    return {
        "used_bytes": used,
        "free_bytes": free,
        "limit_bytes": _LIMIT,
        "level": _level(used),
        "complete": complete,
    }


def allow(snapshot: dict[str, Any], kind: str, peak: int) -> bool:
    """Check the projected level, not just the current level. Does not reserve space."""
    if snapshot.get("complete") is not True or kind not in _STOPS:
        return False
    used = snapshot.get("used_bytes")
    free = snapshot.get("free_bytes")
    limit = snapshot.get("limit_bytes")
    if (
        type(used) is not int
        or type(free) is not int
        or type(limit) is not int
        or type(peak) is not int
    ):
        return False
    if used < 0 or peak < 0 or limit != _LIMIT or snapshot.get("level") != _level(used):
        return False
    return free - peak >= _FREE_RESERVE and used + peak < _STOPS[kind]
