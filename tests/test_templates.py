"""Static checks only. Do not call systemd, nginx or bind sockets."""

from pathlib import Path

import pytest

from astra.settings import Settings

TEMPLATES = Path(__file__).resolve().parents[1] / "deploy" / "templates"


def lines(name: str) -> list[str]:
    text = (TEMPLATES / name).read_text(encoding="utf-8")
    return [s.strip() for s in text.splitlines() if s.strip() and not s.lstrip().startswith("#")]


def test_examples_only_and_no_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    assert {p.name for p in TEMPLATES.iterdir()} == {
        "README.md",
        "astra.env.example",
        "astra-web.service.example",
        "astra-worker.service.example",
        "nginx-astra.conf.example",
    }
    assert all(p.is_file() and not p.is_symlink() for p in TEMPLATES.iterdir())
    entries = lines("astra.env.example")
    expected = {
        "ASTRA_MODE": "OFFLINE",
        "ASTRA_DATA_ROOT": "/var/lib/astra",
        "PYTHONPATH": "/opt/astra/current/backend",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONUNBUFFERED": "1",
    }
    assert sorted(entries) == sorted(f"{key}={value}" for key, value in expected.items())
    for key in ("ASTRA_MODE", "ASTRA_DATA_ROOT"):
        monkeypatch.setenv(key, expected[key])
    settings = Settings()
    assert settings.mode == "OFFLINE"
    assert settings.path == Path("/var/lib/astra/offline/astra.sqlite3")
    assert settings.credential == Path("/var/lib/astra/offline/owner.scrypt")


@pytest.mark.parametrize("entry", ["web", "worker"])
def test_non_privileged_entrypoint(entry: str) -> None:
    content = lines(f"astra-{entry}.service.example")
    assert [line for line in content if line.startswith("[")] == ["[Unit]", "[Service]"]
    position = content.index("[Service]")
    assert "ConditionPathExists=/var/lib/astra/offline/owner.scrypt" in content[:position]
    service = content[position + 1 :]
    keys = [line.partition("=")[0] for line in service]
    assert len(keys) == len(set(keys))
    assert {
        "User=astra",
        "Group=astra",
        "WorkingDirectory=/opt/astra/current",
        "EnvironmentFile=/etc/astra/astra.env",
        "UMask=0077",
        "NoNewPrivileges=yes",
        "CapabilityBoundingSet=",
        "ReadWritePaths=/var/lib/astra",
        "ProtectSystem=strict",
        "ProtectHome=yes",
        "PrivateTmp=yes",
        "PrivateDevices=yes",
        "IPAddressDeny=any",
        "Restart=no",
    }.issubset(service)
    command = f"ExecStart=/opt/astra/current/.venv/bin/python -m astra.{entry}"
    if entry == "web":
        command += " --port 8765"
        assert "IPAddressAllow=127.0.0.1/32" in service
        assert "RestrictAddressFamilies=AF_UNIX AF_INET" in service
    else:
        assert "IPAddressAllow" not in keys
        assert "PrivateNetwork=yes" in service and "RestrictAddressFamilies=AF_UNIX" in service
    assert [line for line in service if line.startswith("Exec")] == [command]


def test_loopback_location_preserves_origin_paths_and_stream() -> None:
    config = lines("nginx-astra.conf.example")
    assert config[0] == "location ~ ^/astra/ {" and config[-1] == "}"
    guards = [line for line in config if line.startswith("if ")]
    assert set(guards) == {
        "if ($server_addr != 127.0.0.1) { return 403; }",
        "if ($server_port != 18765) { return 403; }",
        "if ($scheme != http) { return 403; }",
        "if ($http_host != 127.0.0.1:18765) { return 403; }",
    }
    directives = [line for line in config[1:-1] if line not in guards]
    assert directives[:2] == ["allow 127.0.0.1;", "deny all;"]
    # Allowlist prevents extra routes, forwarding-header synthesis and SPA fallbacks.
    assert sorted(directives[2:]) == sorted(
        [
            "access_log off;",
            "proxy_http_version 1.1;",
            "proxy_set_header Host $http_host;",
            'proxy_set_header Connection "";',
            "proxy_pass_request_headers on;",
            "proxy_cache off;",
            "proxy_intercept_errors off;",
            "proxy_next_upstream off;",
            "proxy_redirect off;",
            "proxy_buffering off;",
            "proxy_read_timeout 60s;",
            "gzip off;",
            "proxy_pass http://127.0.0.1:8765;",
        ]
    )


def test_readme_documents_production_blocks() -> None:
    text = (TEMPLATES / "README.md").read_text(encoding="utf-8")
    for required in (
        "生产阻塞",
        "禁止公网",
        "proxy_headers=False",
        "Secure",
        "TLS",
        "http://127.0.0.1:18765/astra/",
        "Last-Event-ID",
        "原站",
        "恢复",
    ):
        assert required in text
