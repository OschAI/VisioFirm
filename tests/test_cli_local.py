"""Local CLI commands that run without a server: ``config set`` and ``users add``."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest


def test_config_set_with_an_empty_value_removes_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from visiofirm.cli import main, settings_file

    monkeypatch.setenv("VISIOFIRM_CACHE_DIR", str(tmp_path))
    assert main(["config", "set", "PORT=9123", "HOST=127.0.0.1"]) == 0
    assert settings_file.read()["VISIOFIRM_PORT"] == "9123"
    # An empty port is not a valid port; removing it must not be judged as one.
    assert main(["config", "set", "PORT="]) == 0
    assert settings_file.read() == {"VISIOFIRM_HOST": "127.0.0.1"}


def test_users_add_without_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    from visiofirm.cli import console, main
    from visiofirm.db.users import get_account_store

    monkeypatch.setattr(console, "interactive", lambda: False)
    assert main(["users", "add", "--username", "nameless", "--password", "pw-long-enough"]) == 2
    created = [
        "users",
        "add",
        "--username",
        "nameless",
        "--email",
        "nameless@test.local",
        "--password",
        "pw-long-enough",
    ]
    assert main(created) == 0
    account = get_account_store().by_username("nameless")
    assert account is not None and (account.first_name, account.last_name) == ("Nameless", "")


def test_serve_refuses_a_port_in_use(capsys: pytest.CaptureFixture[str]) -> None:
    import socket

    from visiofirm.cli import main

    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        assert main(["serve", "--host", "127.0.0.1", "--port", str(port), "--no-browser"]) == 1
    assert f"Port {port} on 127.0.0.1 is already in use" in capsys.readouterr().err


def test_serve_accepts_a_port_left_in_time_wait_and_ipv6_hosts() -> None:
    import socket

    from visiofirm.cli.serve import _bindable

    with socket.socket() as server:  # a previous uvicorn, which sets SO_REUSEADDR
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        client = socket.create_connection(("127.0.0.1", port))
        accepted, _ = server.accept()
        accepted.close()  # the server side closes first, so its port sits in TIME_WAIT
        client.close()
    assert _bindable("127.0.0.1", port)
    if socket.has_ipv6:
        assert _bindable("::1", 0)


def test_config_show_hides_the_secret_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from visiofirm.cli import main, setup
    from visiofirm.config import Settings

    monkeypatch.setenv("VISIOFIRM_SECRET_KEY", "not-for-the-terminal")
    monkeypatch.setenv("VISIOFIRM_PORT", "9124")
    # The process-wide settings are cached; read the environment this test sets.
    monkeypatch.setattr(setup, "get_settings", Settings)
    assert main(["config", "show"]) == 0
    shown = capsys.readouterr().out
    assert "(set)" in shown and "not-for-the-terminal" not in shown and "9124" in shown


def test_status_names_the_files_that_no_project_has(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """What earlier versions left when they were stopped: it is named, and never deleted."""
    from conftest import ensure_organisation

    from visiofirm.cli import main
    from visiofirm.config import get_settings
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.domain import SetupType

    monkeypatch.chdir(tmp_path)
    projects = get_settings().projects_dir
    repo = ProjectRepository.create(
        projects / "Known", name="Known", setup_type=SetupType.BOUNDING_BOX, org_id=ensure_organisation()
    )
    repo.images_dir.mkdir()
    for name in ("recorded.png", "left.png"):
        (repo.images_dir / name).write_bytes(b"x")
    repo.images.add([(str((repo.images_dir / "recorded.png").resolve()), 1, 1)])
    unknown = projects / "Unknown"
    unknown.mkdir()
    try:
        for command in (["status"], ["db", "status"]):
            assert main(command) == 0
            said = capsys.readouterr().out
            assert str(repo.images_dir / "left.png") in said and str(unknown) in said
            assert "recorded.png" not in said
        assert (repo.images_dir / "left.png").is_file() and unknown.is_dir()
    finally:
        unknown.rmdir()
        shutil.rmtree(repo.root)
        repo.delete()
    assert main(["status"]) == 0
    assert str(projects / "Known") not in capsys.readouterr().out


def test_status_asks_for_a_project_where_there_is_no_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from visiofirm.cli import main, versions

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(versions, "_has_install", lambda: False)
    assert main(["status"]) != 0
    assert "--project" in capsys.readouterr().err
