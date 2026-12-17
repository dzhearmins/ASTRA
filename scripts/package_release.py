"""Build or verify a canonical offline ZIP. SHA256SUMS is integrity, not a signature."""

import argparse
import hashlib
import io
import os
import re
import stat
import tempfile
from pathlib import Path
from zipfile import ZIP_STORED, BadZipFile, ZipFile, ZipInfo

_MANIFEST = "SHA256SUMS"
_FIXED = {"pyproject.toml", "uv.lock", "deploy/RUNBOOK.md", "frontend/dist/index.html"}
_REQUIRED = _FIXED | {"backend/astra/web.py", "backend/astra/worker.py"}
_TREES = ("backend/astra", "migrations", "frontend/dist/assets", "deploy/templates")
_ALLOWED = re.compile(
    r"backend/astra/(?:[A-Za-z_][A-Za-z_0-9]*/)*[A-Za-z_][A-Za-z_0-9]*\.py"
    r"|migrations/[0-9]{4}_[A-Za-z0-9_-]+\.sql"
    r"|frontend/dist/assets/[A-Za-z0-9_-]+\.(?:js|css)"
    r"|deploy/templates/[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\.(?:example|md)"
)
_RESERVED = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", re.IGNORECASE)
_PRIVATE = re.compile(
    r"(?:^|[./_-])(?:runtime|backups?|logs?|secrets?|credentials?|userdata|user_data|scrypt|sqlite3?|__pycache__)(?:[./_-]|$)",
    re.IGNORECASE,
)
# Defense in depth, not a replacement for source review. Never include matches in diagnostics.
_SENSITIVE = re.compile(
    rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|(?:https?|postgres(?:ql)?|mysql)://[^/\s]+@"
    rb"|\b(?:sk-|ghp_|github_pat_|xox[baprs]-)[A-Za-z0-9_-]{16,}"
    rb"|\bBearer\s+[A-Za-z0-9._~-]{12,}"
    rb"|\b(?:[a-z0-9_]+_)?(?:password|passwd|api[_-]?key|access_token|auth_token|secret|token)"
    rb"[\"']?\s*[:=]\s*[\"'][^\"'\r\n]+[\"']"
    rb"|^[ \t]*(?:export[ \t]+|Environment=)?(?-i:[A-Z0-9_]*(?:PASSWORD|SECRET|TOKEN|API_KEY))\s*=\s*[^\s#]+",
    re.IGNORECASE | re.MULTILINE,
)
_MAX_FILE = 8 * 1024**2
_TOTAL = 32 * 1024**2
_MAX_ZIP = _TOTAL + 2 * 1024**2
_MAX_FILES = 1024


def _allowed(name: str) -> bool:
    return (
        len(name) <= 220
        and (name in _FIXED or _ALLOWED.fullmatch(name) is not None)
        and (name == "backend/astra/maintenance/safe_log.py" or not _PRIVATE.search(name))
        and not any(_RESERVED.match(part) for part in name.split("/"))
    )


def _check_path(path: Path, *, create: bool = False) -> None:
    """Check before resolving: resolve() itself would follow a symlink or junction."""
    if ".." in path.parts:
        raise ValueError("parent traversal forbidden")
    absolute = path.absolute()
    if absolute.drive.startswith("\\\\") or any(":" in part for part in absolute.parts[1:]):
        raise ValueError("nonlocal path or alternate stream")
    for part in (*reversed(absolute.parents), absolute):
        try:
            info = part.lstat()
        except FileNotFoundError:
            if not create:
                raise
            part.mkdir()
            info = part.lstat()
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError("linked path forbidden")
        if (part != absolute or create) and not stat.S_ISDIR(info.st_mode):
            raise ValueError("invalid directory")


def _read(path: Path, limit: int) -> bytes:
    _check_path(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
        raise ValueError("unsafe file or size")
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError("file changed during packaging")
        data = stream.read(limit + 1)
    if len(data) != info.st_size:
        raise ValueError("file size changed")
    return data


def _collect(root: Path) -> dict[str, bytes]:
    paths = set(_FIXED)
    pending = [root / tree for tree in _TREES]
    while pending:
        folder = pending.pop()
        _check_path(folder)
        for item in folder.iterdir():
            _check_path(item)
            name = item.relative_to(root).as_posix()
            if item.is_dir():
                if (
                    name.startswith("backend/astra/")
                    and (
                        name == "backend/astra/maintenance/safe_log.py" or not _PRIVATE.search(name)
                    )
                    and not item.name.startswith(".")
                ):
                    pending.append(item)
            elif _allowed(name):
                paths.add(name)
    files = {}
    remaining = _TOTAL
    for name in sorted(paths):
        data = _read(root / name, min(remaining, _MAX_FILE))
        files[name] = data
        remaining -= len(data)
    return files


def _archive(files: dict[str, bytes]) -> bytes:
    if not _REQUIRED.issubset(files) or len(files) > _MAX_FILES:
        raise ValueError("invalid release file set")
    for prefix, suffix in (
        ("migrations/", ".sql"),
        ("frontend/dist/assets/", ".js"),
        ("frontend/dist/assets/", ".css"),
        ("deploy/templates/", ""),
    ):
        if not any(name.startswith(prefix) and name.endswith(suffix) for name in files):
            raise ValueError("incomplete release")
    if len({name.casefold() for name in files}) != len(files):
        raise ValueError("ambiguous member names")
    output = io.BytesIO()
    hashes = []
    with ZipFile(output, "w", allowZip64=False) as archive:
        for name in sorted(files):
            data = files[name]
            if not _allowed(name) or b"\0" in data or _SENSITIVE.search(data):
                raise ValueError("unsafe release member")
            data.decode("utf-8")
            if not data.strip() and not name.endswith("/__init__.py"):
                raise ValueError("empty release member")
            hashes.append(f"{hashlib.sha256(data).hexdigest()}  {name}\n")
            _add(archive, name, data)
        _add(archive, _MANIFEST, "".join(hashes).encode("ascii"))
    return output.getvalue()


def _add(archive: ZipFile, name: str, data: bytes) -> None:
    entry = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
    entry.create_system = 3
    entry.external_attr = (stat.S_IFREG | 0o644) << 16
    archive.writestr(entry, data, compress_type=ZIP_STORED)


def build(root: Path, output: Path) -> str:
    if output.suffix != ".zip":
        raise ValueError("expected .zip output")
    if ":" in output.name or _RESERVED.match(output.name):
        raise ValueError("unsafe output name")
    _check_path(output.parent, create=True)
    if output.exists() or output.is_symlink():
        raise FileExistsError("output already exists")
    raw = _archive(_collect(root))
    # Publish atomically without replacing an existing file, including concurrent builds.
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp) / "release.zip"
        staged.write_bytes(raw)
        os.link(staged, output)
    return hashlib.sha256(raw).hexdigest()


def verify(path: Path) -> str:
    raw = _read(path, _MAX_ZIP)
    try:
        with ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len(entries) > _MAX_FILES + 1 or len({i.filename for i in entries}) != len(entries):
                raise ValueError("duplicate or excessive members")
            files = {}
            remaining = _TOTAL
            for entry in entries:
                name = entry.filename
                if (
                    entry.orig_filename != name
                    or entry.compress_type != ZIP_STORED
                    or entry.flag_bits
                    or entry.file_size != entry.compress_size
                    or entry.file_size > _MAX_FILE
                    or not stat.S_ISREG(entry.external_attr >> 16)
                ):
                    raise ValueError("unsafe zip metadata")
                if name == _MANIFEST:
                    continue
                if not _allowed(name) or entry.file_size > remaining:
                    raise ValueError("unexpected zip member")
                files[name] = archive.read(entry)
                remaining -= entry.file_size
    except (BadZipFile, NotImplementedError) as exc:
        raise ValueError("invalid archive") from exc
    # Comparing the canonical encoding verifies SHA256SUMS, ordering, local and
    # central headers, permissions and the absence of hidden/trailing payloads.
    if _archive(files) != raw:
        raise ValueError("noncanonical archive or checksum mismatch")
    return hashlib.sha256(raw).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path)
    mode.add_argument("--verify", type=Path)
    args = parser.parse_args()
    try:
        digest = (
            verify(args.verify)
            if args.verify
            else build(Path(__file__).absolute().parents[1], args.output)
        )
    except (ValueError, OSError):
        parser.error("release rejected: check input files, safety rules, checksums and destination")
    print(f"SHA256 {digest}")


if __name__ == "__main__":
    main()
