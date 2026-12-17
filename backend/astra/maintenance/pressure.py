"""Host physical memory only; not process RSS, swap, or a container limit."""

import ctypes
import sys
from pathlib import Path
from typing import Any

_RESERVE = 300 * 1024**2


def policy(total_bytes: int | None, available_bytes: int | None) -> dict[str, Any]:
    """Gate new work only. Existing jobs and safety controls must remain recoverable."""
    if (
        type(total_bytes) is not int
        or type(available_bytes) is not int
        or total_bytes <= 0
        or not 0 <= available_bytes <= total_bytes
    ):
        return {
            "total_bytes": None,
            "available_bytes": None,
            "used_percent": None,
            "level": "unknown",
            "admit_research": True,
            "admit_heavy": False,
            "batch": 1,
        }
    # Floor only after multiplication: no floating-point rounding across thresholds.
    percent = (total_bytes - available_bytes) * 100 // total_bytes
    low = available_bytes < _RESERVE
    if percent >= 90 or (percent >= 85 and low):
        level, batch = "protect", 0
    elif percent >= 85:
        level, batch = "checkpoint", 1
    elif percent >= 75 or low:
        level, batch = "no_heavy", 2
    elif percent >= 60:
        level, batch = "reduced", 4
    else:
        level, batch = "normal", 8
    return {
        "total_bytes": total_bytes,
        "available_bytes": available_bytes,
        "used_percent": percent,
        "level": level,
        "admit_research": batch > 0,
        "admit_heavy": percent < 75 and not low,
        "batch": batch,
    }


def _linux(data: str) -> tuple[int, int]:
    # MemFree omits reclaimable memory and is not a substitute for MemAvailable.
    fields: dict[str, int] = {}
    for line in data.splitlines():
        name, _, raw = line.partition(":")
        if name in ("MemTotal", "MemAvailable"):
            value, unit = raw.split()
            if name in fields or unit != "kB" or not value.isdecimal():
                raise ValueError("invalid memory counters")
            fields[name] = int(value) * 1024
    return fields["MemTotal"], fields["MemAvailable"]


def _read() -> tuple[int, int] | None:
    if sys.platform == "linux":
        return _linux(Path("/proc/meminfo").read_text(encoding="ascii"))
    if sys.platform == "win32":

        class MemoryStatusEx(ctypes.Structure):
            _fields_ = [
                ("length", ctypes.c_uint32),
                ("load", ctypes.c_uint32),
                ("total_phys", ctypes.c_uint64),
                ("avail_phys", ctypes.c_uint64),
                ("page_file_and_virtual", ctypes.c_uint64 * 5),
            ]

        read = ctypes.WinDLL("kernel32").GlobalMemoryStatusEx
        read.argtypes = [ctypes.POINTER(MemoryStatusEx)]
        read.restype = ctypes.c_int
        info = MemoryStatusEx()
        info.length = ctypes.sizeof(info)
        if read(ctypes.byref(info)):
            return int(info.total_phys), int(info.avail_phys)
    return None


def sample() -> dict[str, Any]:
    """Read one snapshot without allocating workload or probing memory by pressure."""
    try:
        counters = _read()
    except (OSError, AttributeError, ValueError, KeyError, ctypes.ArgumentError):
        counters = None
    return policy(*counters) if counters is not None else policy(None, None)
