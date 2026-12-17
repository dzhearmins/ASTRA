import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from astra.maintenance import vault


@pytest.mark.parametrize(
    ("threshold", "before", "at"),
    [
        (3_000_000_000, "NORMAL", "WATCH"),
        (3_800_000_000, "WATCH", "CLEAN"),
        (4_300_000_000, "CLEAN", "NO_HISTORY"),
        (4_600_000_000, "NO_HISTORY", "ESSENTIAL"),
        (5_000_000_000, "ESSENTIAL", "FULL"),
    ],
)
def test_levels_without_large_files(threshold: int, before: str, at: str) -> None:
    assert vault._level(threshold - 1) == before
    assert vault._level(threshold) == at
    assert vault._level(threshold + 1) == at


def snapshot(used: int = 0, free: int = 10_000_000_000) -> dict[str, Any]:
    return {
        "used_bytes": used,
        "limit_bytes": 5_000_000_000,
        "free_bytes": free,
        "complete": True,
        "level": vault._level(used),
    }


@pytest.mark.parametrize(
    ("kind", "stop"),
    [("history", 4_300_000_000), ("research", 4_600_000_000), ("critical", 5_000_000_000)],
)
def test_peak_and_free_reserve(kind: str, stop: int) -> None:
    assert vault.allow(snapshot(stop - 2), kind, 1)
    assert not vault.allow(snapshot(stop - 2), kind, 2)
    assert not vault.allow(snapshot(stop), kind, 0)
    assert vault.allow(snapshot(free=100_000_010), kind, 10)
    assert not vault.allow(snapshot(free=100_000_009), kind, 10)


def test_inconsistent_or_unknown_denied() -> None:
    assert not vault.allow({}, "critical", 0)
    assert not vault.allow(snapshot(), "other", 1)
    assert not vault.allow(snapshot(), "history", -1)
    assert not vault.allow(snapshot(), "critical", True)
    invalid: list[dict[str, object]] = [
        {"used_bytes": -1},
        {"used_bytes": True},
        {"free_bytes": "unknown"},
        {"complete": 1},
        {"level": "FULL"},
        {"limit_bytes": 6_000_000_000},
    ]
    for change in invalid:
        assert not vault.allow({**snapshot(), **change}, "critical", 0)


def test_real_hard_links_wal_and_write_volume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "db"
    target.mkdir()
    original = target / "test.db"
    original.write_bytes(b"sample")
    (tmp_path / "alias").hardlink_to(original)
    wal = target / "test.db-wal"
    wal.write_bytes(b"wal")
    (tmp_path / ".hidden").write_bytes(b"ab")
    calls: list[Path] = []

    def usage(path: Path) -> SimpleNamespace:
        calls.append(path)
        return SimpleNamespace(free=125_000_000)

    monkeypatch.setattr(shutil, "disk_usage", usage)
    roots = [tmp_path, target, original, tmp_path]
    assert vault.inspect(roots, target) == snapshot(11, 125_000_000)
    assert calls == [target]
    wal.write_bytes(b"larger")
    assert vault.inspect(roots, target) == snapshot(14, 125_000_000)
    assert original.read_bytes() == b"sample"


def test_linked_directory_not_followed(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "ignored").write_bytes(b"external")
    link = project / "redirect"
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(outside), str(link))
    else:
        link.symlink_to(outside, target_is_directory=True)
    result = vault.inspect([project], project)
    assert result["complete"] and result["used_bytes"] == 0
    assert not vault.inspect([link / "ignored", project], project)["complete"]
    assert not vault.inspect([project, outside], link)["complete"]


def test_incomplete_inventory_denies_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "subdir"
    directory.mkdir()
    missing = tmp_path / "absent"
    for roots, target in [
        ([], tmp_path),
        ([directory], tmp_path),
        ([tmp_path], missing),
        ([missing, tmp_path], tmp_path),
    ]:
        assert not vault.inspect(roots, target)["complete"]

    def no_space(path: Path) -> None:
        raise PermissionError

    monkeypatch.setattr(shutil, "disk_usage", no_space)
    result = vault.inspect([tmp_path], directory)
    assert not result["complete"] and not vault.allow(result, "critical", 0)
    assert not missing.exists()
