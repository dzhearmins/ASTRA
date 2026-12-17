import hashlib
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pytest
from scripts import package_release as package

_MEMBERS = {
    "pyproject.toml": "[project]\nname='sim'",
    "uv.lock": "version = 1",
    "deploy/RUNBOOK.md": "# 离线测试手册",
    "deploy/templates/astra.service.example": "[Service]\nUser=astra",
    "deploy/templates/README.md": "# 测试模板",
    "frontend/dist/index.html": "<script src='/astra/assets/main-1.js'></script>",
    "frontend/dist/assets/main-1.js": "console.log(1)",
    "frontend/dist/assets/view_A.css": "h1{}",
    "backend/astra/web.py": "print('sample')",
    "backend/astra/worker.py": "print('worker')",
    "backend/astra/deep/module/__init__.py": "",
    "migrations/0001_init.sql": "CREATE TABLE demo(id INTEGER);",
}


def put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())


@pytest.fixture
def root(tmp_path: Path) -> Path:
    source = tmp_path / "source"
    for name, text in _MEMBERS.items():
        put(source / name, text)
    return source


def test_canonical_release_and_manifest(tmp_path: Path, root: Path) -> None:
    for path in [
        "runtime/offline/astra.sqlite3",
        "runtime/offline/owner.scrypt",
        "backend/astra/owner.scrypt",
        "backend/astra/runtime/local.py",
        "backend/astra/__pycache__/foo.pyc",
        "backend/astra/.env",
        "frontend/dist/assets/file.js.map",
        "frontend/dist/assets/creds.json",
        "deploy/templates/live.env",
        "migrations/old.bak",
        "tests/test_data.py",
    ]:
        put(root / path, "private fixture")
    a = tmp_path / "release" / "one.zip"
    b = tmp_path / "two.zip"
    checksum = package.build(root, a)
    os.utime(root / "uv.lock", (1_500_000_000, 1_500_000_000))
    assert (
        package.build(root, b)
        == package.verify(a)
        == checksum
        == hashlib.sha256(a.read_bytes()).hexdigest()
    )
    assert a.read_bytes() == b.read_bytes()
    with ZipFile(a) as z:
        assert z.namelist() == [*sorted(_MEMBERS), "SHA256SUMS"]
        assert all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in z.infolist())
        assert (
            z.read("SHA256SUMS")
            == "".join(
                f"{hashlib.sha256(_MEMBERS[k].encode()).hexdigest()}  {k}\n"
                for k in sorted(_MEMBERS)
            ).encode()
        )
    assert b"private fixture" not in a.read_bytes()
    with pytest.raises(FileExistsError):
        package.build(root, a)
    assert package.verify(a) == checksum


@pytest.mark.parametrize(
    "data",
    [
        b"x\0y",
        b"\xff",
        b"SQLite format 3\0",
        b"password = 'not-a-real-password'",
        b"ASTRA_API_KEY=fixture",
        b"-----BEGIN PRIVATE KEY-----",
        b"https://user:test@fixture.invalid",
        b"Authorization: Bearer exampleexampleexample",
    ],
)
def test_reject_unsafe_content(tmp_path: Path, root: Path, data: bytes) -> None:
    path = tmp_path / "bad.zip"
    (root / "backend/astra/web.py").write_bytes(data)
    with pytest.raises(ValueError):
        package.build(root, path)
    assert not path.exists()


def test_hardlinked_file_rejected(tmp_path: Path, root: Path) -> None:
    os.link(root / "uv.lock", tmp_path / "other")
    with pytest.raises(ValueError):
        package.build(root, tmp_path / "test.zip")


def test_symlink_or_reparse_point(
    tmp_path: Path, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = root / "backend/astra/linked.py"
    try:
        link.symlink_to(root / "backend/astra/web.py")
    except OSError:
        # Windows without symlink privilege: simulate lstat's reparse flag only.
        put(link, "synthetic")
        original = Path.lstat

        def fake(path: Path) -> os.stat_result:
            result = original(path)
            if path == link:
                return os.stat_result(
                    tuple(result), {"st_file_attributes": stat.FILE_ATTRIBUTE_REPARSE_POINT}
                )
            return result

        monkeypatch.setattr(Path, "lstat", fake)
    with pytest.raises(ValueError, match="linked path"):
        package.build(root, tmp_path / "bad.zip")


@pytest.mark.parametrize(
    "name",
    [
        "../bad.py",
        "/bad.py",
        "backend/astra/../evil.py",
        r"backend\astra\bad.py",
        "runtime/db.sqlite",
        "frontend/dist/assets/main.js.map",
        "backend/astra/NUL.py",
        "backend/astra/evil.py:stream",
    ],
)
def test_forbidden_members(tmp_path: Path, root: Path, name: str) -> None:
    path = tmp_path / "bad.zip"
    package.build(root, path)
    with ZipFile(path, "a") as z:
        entry = ZipInfo(name)
        entry.create_system = 3
        entry.external_attr = (stat.S_IFREG | 0o644) << 16
        z.writestr(entry, b"payload")
    with pytest.raises(ValueError):
        package.verify(path)


def test_bad_hash_or_hidden_data(tmp_path: Path, root: Path) -> None:
    path = tmp_path / "tampered.zip"
    package.build(root, path)
    raw = path.read_bytes()
    for corrupt in (
        raw + b"hidden",
        raw[:-10],
        raw.replace(b"sample", b"change"),
        raw.replace(b"SHA256SUMS", b"BADMANIFES"),
    ):
        path.write_bytes(corrupt)
        with pytest.raises(ValueError):
            package.verify(path)


def test_modified_content_with_valid_crc(tmp_path: Path, root: Path) -> None:
    path = tmp_path / "test.zip"
    edited = tmp_path / "edited.zip"
    package.build(root, path)
    with ZipFile(path) as src, ZipFile(edited, "w") as dst:
        for entry in src.infolist():
            dst.writestr(entry, b"changed" if entry.filename == "uv.lock" else src.read(entry))
    with pytest.raises(ValueError, match="checksum"):
        package.verify(edited)


@pytest.mark.parametrize("name", ["NUL.zip", "file:stream.zip", "../outside.zip", "bad.txt"])
def test_output_path_validation(tmp_path: Path, root: Path, name: str) -> None:
    with pytest.raises(ValueError):
        package.build(root, tmp_path / name)


def test_incomplete_release_is_not_published(tmp_path: Path, root: Path) -> None:
    put(root / "frontend/dist/index.html", "")
    with pytest.raises(ValueError):
        package.build(root, tmp_path / "missing.zip")
    assert not (tmp_path / "missing.zip").exists()


def test_cli_synthetic_only(root: Path) -> None:
    scripts = root / "scripts"
    scripts.mkdir()
    script = scripts / "package_release.py"
    shutil.copyfile(package.__file__, script)
    path = Path("release/astra-offline.zip")
    for mode in ("--output", "--verify"):
        subprocess.run(
            [sys.executable, str(script), mode, str(path)], cwd=root, check=True, timeout=10
        )
    assert package.verify(root / path)
