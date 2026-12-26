"""A setting that cannot be: a line that names it, for commands and servers alike, and a way to put it right."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SECRET = "hunter2-hunter2"
UTF_8 = {"PYTHONIOENCODING": "utf-8"}  # Windows writes to a file in the code page of the system
ENVIRONMENT = "(read from the environment)"


def _python(folder: Path, *argv: str, **settings: str) -> subprocess.CompletedProcess[str]:
    kept = {name: value for name, value in os.environ.items() if not name.startswith("VISIOFIRM_")}
    return subprocess.run(
        [sys.executable, "-m", *argv],
        env={
            **kept,
            "PYTHONPATH": os.pathsep.join(sys.path),
            "VISIOFIRM_CACHE_DIR": str(folder),
            **UTF_8,
            **settings,
        },
        cwd=folder,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        timeout=100,
    )


@pytest.mark.parametrize("command", ["config show", "status --project P", "users list", "serve", "doctor"])
def test_every_command_names_it_in_a_line(tmp_path: Path, command: str) -> None:
    ended = _python(tmp_path, "visiofirm", *command.split(), VISIOFIRM_PORT="eighty")
    assert ended.returncode == 2 and ended.stdout == ""
    [line] = ended.stderr.splitlines()
    assert line.startswith("✗ VISIOFIRM_PORT: Input should be a valid integer") and line.endswith(ENVIRONMENT)


@pytest.mark.parametrize("name", ["visiofirm.env", ".env"])
def test_the_file_it_was_read_from_is_named(tmp_path: Path, name: str) -> None:
    (tmp_path / name).write_text("VISIOFIRM_DEVICE=abacus\n", encoding="utf-8")
    ended = _python(tmp_path, "visiofirm", "config", "show")
    assert ended.returncode == 2 and "VISIOFIRM_DEVICE: Input should be 'auto'" in ended.stderr
    assert f"(read from {tmp_path / name})" in ended.stderr and "abacus" not in ended.stderr


def test_config_set_puts_it_right(tmp_path: Path) -> None:
    """One at a time when there are two, by a value or by taking it away."""
    file = tmp_path / "visiofirm.env"
    file.write_text("VISIOFIRM_DEVICE=abacus\nVISIOFIRM_PORT=eighty\n", encoding="utf-8")
    first = _python(tmp_path, "visiofirm", "config", "set", "port=9000")
    assert first.returncode == 0 and "VISIOFIRM_DEVICE" in first.stderr  # the one that is still wrong
    assert _python(tmp_path, "visiofirm", "config", "show").returncode == 2
    second = _python(tmp_path, "visiofirm", "config", "set", "device=")
    assert second.returncode == 0 and second.stderr == ""
    assert _python(tmp_path, "visiofirm", "config", "show").returncode == 0
    refused = _python(tmp_path, "visiofirm", "config", "set", "port=ninety")
    assert refused.returncode == 2 and "VISIOFIRM_PORT=9000" in file.read_text(encoding="utf-8")


def test_config_set_works_while_the_environment_is_wrong_and_says_so(tmp_path: Path) -> None:
    ended = _python(tmp_path, "visiofirm", "config", "set", "port=9000", VISIOFIRM_PORT="eighty")
    assert ended.returncode == 0 and ENVIRONMENT in ended.stderr
    assert "VISIOFIRM_PORT=9000" in (tmp_path / "visiofirm.env").read_text(encoding="utf-8")


def test_a_server_started_another_way_refuses_with_the_same_line(tmp_path: Path) -> None:
    server = ("uvicorn", "visiofirm:create_app", "--factory", "--port", "9921")
    wrong = {"VISIOFIRM_TOKEN_TTL_DAYS": "0", "VISIOFIRM_SECRET_KEY": SECRET}
    ended = _python(tmp_path, *server, **wrong)
    assert (
        ended.returncode != 0 and "VISIOFIRM_TOKEN_TTL_DAYS: Input should be greater than 0" in ended.stderr
    )
    assert ENVIRONMENT in ended.stderr.splitlines()[-1] and SECRET not in ended.stderr
    assert "input_value" not in ended.stderr


@pytest.mark.parametrize(
    ("key", "value"),
    [("VISIOFIRM_DATABASE_URL", SECRET), ("VISIOFIRM_PUBLIC_URL", f"https://ada:{SECRET}")],
)
def test_no_secret_is_printed_when_it_is_wrong(tmp_path: Path, key: str, value: str) -> None:
    for argv, settings in (
        (("users", "list"), {key: value}),
        (("config", "set", f"{key}={value}"), {}),
    ):
        ended = _python(tmp_path, "visiofirm", *argv, **settings)
        assert ended.returncode == 2 and f"{key}: " in ended.stderr
        assert SECRET not in ended.stdout + ended.stderr


def test_no_secret_is_printed_when_it_is_right(tmp_path: Path) -> None:
    given = (
        f"database_url=postgresql+psycopg://ada:{SECRET}@db/labels",
        f"redis_url=redis://:{SECRET}@queue:6379/0",
        f"secret_key={SECRET}",
        f"sentry_dsn=https://{SECRET}@sentry.test/1",
    )
    done = _python(tmp_path, "visiofirm", "config", "set", *given)
    shown = _python(tmp_path, "visiofirm", "config", "show")
    assert done.returncode == shown.returncode == 0
    assert SECRET not in done.stdout + done.stderr + shown.stdout + shown.stderr
    assert "@db/labels" in done.stdout and "@db/labels" in shown.stdout


def test_the_folders_are_still_imported_from_config(tmp_path: Path) -> None:
    (tmp_path / "script.py").write_text(
        "from visiofirm.config import PROJECTS_FOLDER, TMP_FOLDER, WEIGHTS_FOLDER\n"
        "print(PROJECTS_FOLDER, TMP_FOLDER, WEIGHTS_FOLDER)\n",
        encoding="utf-8",
    )
    ended = _python(tmp_path, "script")
    assert ended.stdout.split() == [str(tmp_path / name) for name in ("projects", "tmp", "weights")]


@pytest.mark.parametrize("asked", ["--help", "-h", "--version", "-V", "config --help", "commit --help"])
def test_help_and_version_are_there_all_the_same(tmp_path: Path, asked: str) -> None:
    ended = _python(tmp_path, "visiofirm", *asked.split(), VISIOFIRM_PORT="eighty")
    assert ended.returncode == 0 and ("usage: visiofirm" in ended.stdout or "VisioFirm v" in ended.stdout)
    [line] = ended.stderr.splitlines()
    assert line.startswith("! VISIOFIRM_PORT: ") and line.endswith(ENVIRONMENT)
