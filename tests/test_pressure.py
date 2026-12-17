from pathlib import Path
from types import SimpleNamespace

import pytest

from astra.maintenance import pressure

MIB = 1024**2


@pytest.mark.parametrize(
    ("percent", "before", "level", "batch"),
    [
        (60, "normal", "reduced", 4),
        (75, "reduced", "no_heavy", 2),
        (85, "no_heavy", "checkpoint", 1),
        (90, "checkpoint", "protect", 0),
    ],
)
def test_thresholds(percent: int, before: str, level: str, batch: int) -> None:
    # Integers only; no test allocates any part of these simulated totals.
    total = 4000 * MIB
    remaining = total * (100 - percent) // 100
    assert pressure.policy(total, remaining + 1)["level"] == before
    for available in (remaining, remaining - 1):
        result = pressure.policy(total, available)
        assert result["used_percent"] == percent
        assert (result["level"], result["batch"]) == (level, batch)
        assert result["admit_research"] is (percent < 90)
        assert result["admit_heavy"] is (percent < 75)


def test_available_headroom_and_extremes() -> None:
    assert pressure.policy(2000 * MIB, 300 * MIB)["admit_research"]
    assert not pressure.policy(2000 * MIB, 300 * MIB - 1)["admit_research"]
    assert pressure.policy(1000 * MIB, 300 * MIB)["admit_heavy"]
    assert not pressure.policy(1000 * MIB, 300 * MIB - 1)["admit_heavy"]
    assert pressure.policy(2048 * MIB, 0)["level"] == "protect"
    assert pressure.policy(2048 * MIB, 2048 * MIB)["batch"] == 8


@pytest.mark.parametrize(
    ("total", "available"), [(None, None), (0, 0), (1, -1), (1, 2), (1, None), (True, 1)]
)
def test_unknown_policy(total: int | None, available: int | None) -> None:
    result = pressure.policy(total, available)
    assert result["level"] == "unknown" and result["used_percent"] is None
    assert result["available_bytes"] is None and result["total_bytes"] is None
    assert not result["admit_heavy"] and result["admit_research"] and result["batch"] == 1


def test_linux_available_not_free(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fixture = tmp_path / "meminfo"
    fixture.write_text(
        "MemTotal: 2097152 kB\nMemFree: 1 kB\nMemAvailable: 524288 kB\n", encoding="ascii"
    )
    monkeypatch.setattr(pressure, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(pressure, "Path", lambda _: fixture)
    assert pressure.sample() == pressure.policy(2048 * MIB, 512 * MIB)
    for bad in (
        "MemFree: 1 kB",
        "MemAvailable: 1 MB",
        "MemAvailable: NaN kB",
        "MemAvailable: 1 kB\nMemAvailable: 2 kB",
    ):
        fixture.write_text("MemTotal: 2097152 kB\n" + bad, encoding="ascii")
        assert pressure.sample()["level"] == "unknown"


def test_unavailable_system(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pressure, "sys", SimpleNamespace(platform="other"))
    assert pressure.sample() == pressure.policy(None, None)

    def denied() -> None:
        raise PermissionError

    monkeypatch.setattr(pressure, "_read", denied)
    assert pressure.sample() == pressure.policy(None, None)
