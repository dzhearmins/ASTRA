import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NoReturn

import pytest

from astra.hermes.extract import extract


@pytest.fixture(autouse=True)
def isolated_temp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


def sample(**overrides: object) -> bytes:
    fields: dict[str, object] = {
        "title": "模拟甲公告",
        "fact": "模拟甲公布变更计划",
        "inference": "实施后可能影响成本",
        "uncertainty": "实施日期待定",
        "priority": "D",
    }
    fields.update(overrides)
    return json.dumps(fields, ensure_ascii=False).encode()


@pytest.mark.parametrize("priority", list("SABCD"))
def test_exact_limits_and_cleanup(tmp_path: Path, priority: str) -> None:
    raw = sample(
        title="甲" * 100,
        fact="乙" * 200,
        inference="丙" * 200,
        uncertainty="丁" * 120,
        priority=priority,
    )
    assert extract(raw.ljust(16384)) == json.loads(raw)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b" ",
        b"[]",
        b"{}",
        b"null",
        b"not-json",
        b"\xff",
        b"[" * 5000 + b"]" * 5000,
        sample().decode().encode("utf-16"),
        sample().ljust(16385),
        b'{"title":"duplicate",' + sample()[1:],
        sample(title=""),
        sample(fact=" \u3000"),
        sample(fact="a\tb"),
        sample(title="a\x7fb"),
        sample(inference="x\u202ey"),
        sample().replace(b'"D"', b'"\\ud800"'),
        sample(priority="X"),
        sample(priority="SS"),
        sample(priority=True),
        sample(inference=None),
        sample(fact=["x"]),
        sample(title="甲" * 101),
        sample(fact="甲" * 201),
        sample(inference="甲" * 201),
        sample(uncertainty="甲" * 121),
        sample(command="resume"),
    ],
)
def test_reject_and_cleanup(tmp_path: Path, raw: bytes, caplog: pytest.LogCaptureFixture) -> None:
    with pytest.raises(ValueError, match="^invalid_(payload|document)$") as error:
        extract(raw)
    assert error.value.__context__ is None
    assert not caplog.records and not list(tmp_path.iterdir())


def test_interrupted_parser(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupt(*args: object, **kwargs: object) -> NoReturn:
        raise KeyboardInterrupt

    monkeypatch.setattr(json, "loads", interrupt)
    with pytest.raises(KeyboardInterrupt):
        extract(sample())
    assert not list(tmp_path.iterdir())


def test_hard_exit_during_parse(tmp_path: Path) -> None:
    # Exit only after the child has written and read the real TemporaryFile.
    # No context manager, finally block, or atexit handler gets to clean it up.
    child = """
import json, os, sys, tempfile
from astra.hermes.extract import extract
tempfile.tempdir = sys.argv[1]
def crash(text, **kwargs):
    os._exit(37 if text == 'SIM-marker' else 38)
json.loads = crash
extract(b'SIM-marker')
"""
    result = subprocess.run(
        [sys.executable, "-c", child, str(tmp_path)],
        cwd=Path(__file__).resolve().parents[1] / "backend",
        timeout=15,
        check=False,
    )
    assert result.returncode == 37
    assert not list(tmp_path.iterdir())
