"""What the files that deploy VisioFirm say: the image's, Compose's and nginx's."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from visiofirm.config import Settings

ROOT = Path(__file__).resolve().parent.parent
# Of the server's address in its container, and the volume: the image sets them.
OF_THE_IMAGE = {"VISIOFIRM_HOST", "VISIOFIRM_PORT", "VISIOFIRM_CACHE_DIR"}


class Reader(yaml.SafeLoader):
    """Compose's own tag, in the overlays."""


Reader.add_constructor("!reset", lambda loader, node: [])


def _services(file: str) -> dict[str, dict]:
    return yaml.load((ROOT / file).read_text(encoding="utf-8"), Reader)["services"]


def _environment(service: dict) -> dict[str, str | None]:
    given = service.get("environment", {})
    if isinstance(given, dict):
        return given
    pairs = (line.partition("=") for line in given)
    return {name: value if equals else None for name, equals, value in pairs}


@pytest.mark.parametrize("overlay", [None, "docker-compose.postgres.yml", "docker-compose.queue.yml"])
def test_a_worker_has_the_settings_of_the_server(overlay: str | None) -> None:
    """Without the server's secret key, a worker could not sign a webhook: each one failed for good."""
    server, worker = (
        _environment(_services("docker-compose.yml")[name])
        | (_environment(_services(overlay).get(name, {})) if overlay else {})
        for name in ("visiofirm", "worker")
    )
    assert worker.pop("VISIOFIRM_JOB_BACKEND") == "redis"
    del server["VISIOFIRM_JOB_BACKEND"], server["FORWARDED_ALLOW_IPS"]
    assert worker == server


def test_compose_passes_every_setting_on() -> None:
    """One that is not in the list is ignored in silence, by the server and by its workers."""
    names = {field.alias or f"VISIOFIRM_{name.upper()}" for name, field in Settings.model_fields.items()}
    given = _environment(_services("docker-compose.yml")["visiofirm"])
    assert names - OF_THE_IMAGE - given.keys() == set()


def test_a_worker_waits_for_the_server_and_has_time_to_end_its_job() -> None:
    worker = _services("docker-compose.yml")["worker"]
    # The server moves the database to its version before it answers.
    assert worker["depends_on"]["visiofirm"] == {"condition": "service_healthy"}
    assert worker["stop_grace_period"] == "5m"
    assert worker["init"] is True  # else one stopped while it starts is killed only after those 5 minutes
    assert worker["healthcheck"] == {"disable": True}  # the image's asks for a web server


def test_the_image_without_a_target_is_the_platform_and_has_the_licence() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert re.findall(r"^FROM .* AS (\S+)$", dockerfile, re.M)[-1] == "platform"
    assert re.search(r"^COPY .*\bLICENSE\b.* \./$", dockerfile, re.M)
    assert "LICENSE" not in (ROOT / ".dockerignore").read_text(encoding="utf-8").split()


def test_the_image_starts_the_server_that_names_an_address_to_open() -> None:
    command = re.findall(r"^CMD (\[.*\])$", (ROOT / "Dockerfile").read_text(encoding="utf-8"), re.M)
    assert [json.loads(one) for one in command] == [
        ["visiofirm", "serve", "--no-browser", "--host", "0.0.0.0", "--port", "8000"]
    ]


@pytest.mark.parametrize("file", ["deploy/nginx.conf", "docs/deployment/nginx.md"])
def test_nginx_passes_the_port_on_too(file: str) -> None:
    """With ``$host``, a redirect left the port out: behind port 8080, sign-in led to port 80."""
    passed = re.findall(r"proxy_set_header Host +(\S+);", (ROOT / file).read_text(encoding="utf-8"))
    assert passed and set(passed) == {"$http_host"}


def test_servers_that_start_at_once_on_one_volume_have_one_key(tmp_path: Path) -> None:
    code = (
        "import sys, time; from pathlib import Path; from visiofirm.config import Settings\n"
        "print('ready', flush=True); sys.stdin.readline()\n"
        "print(Settings(cache_dir=Path(sys.argv[1])).resolve_secret_key())"
    )
    for turn in range(5):
        folder = str(tmp_path / str(turn))
        started = [
            subprocess.Popen(
                [sys.executable, "-c", code, folder], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
            )
            for _ in range(4)
        ]
        for one in started:
            assert one.stdout.readline() == "ready\n"
        for one in started:
            one.stdin.write("\n")
            one.stdin.flush()
        keys = {one.communicate(timeout=60)[0].strip() for one in started}
        assert len(keys) == 1 and len(keys.pop()) == 64


def test_a_key_file_left_empty_gets_a_key(tmp_path: Path) -> None:
    (tmp_path / "secret.key").touch()
    settings = Settings(cache_dir=tmp_path)
    assert len(settings.resolve_secret_key()) == 64 == len(settings.secret_key_file.read_text())
