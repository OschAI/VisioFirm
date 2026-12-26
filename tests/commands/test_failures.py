"""What a command says when something goes wrong: a line on stderr, never a traceback."""

from __future__ import annotations

import io
import os
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn

import pytest

from tests.commands.conftest import Run, pictures
from visiofirm import Client, Project
from visiofirm.cli import console, doctor, main, sign_in
from visiofirm.config import get_settings

BOX = {"label": "cat", "bbox": [5, 5, 30, 30]}


def test_a_reader_that_has_seen_enough_is_no_error(tmp_path: Path) -> None:
    """``visiofirm config show | head -1``."""
    shell = f'"{sys.executable}" -m visiofirm config show | head -1'
    environment = {**os.environ, "VISIOFIRM_CACHE_DIR": str(tmp_path)}
    ended = subprocess.run(shell, shell=True, env=environment, capture_output=True, text=True, timeout=60)
    assert ended.stderr == ""


@pytest.mark.parametrize("file", ["creds.json", ".visiofirm/config.json"])
def test_a_file_of_its_own_that_is_damaged_is_named(run: Run, tmp_path: Path, file: str) -> None:
    (tmp_path / file).parent.mkdir(exist_ok=True)
    (tmp_path / file).write_text("{", encoding="utf-8")
    ended = run("status", "--project", "Any")
    assert ended.code == 1 and str(Path(file)) in ended.err


def test_what_nobody_foresaw_is_a_line(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> None:
        raise RuntimeError("Nobody thought of this\nor of the second line")

    monkeypatch.setattr(doctor, "get_settings", broken)
    ended = run("doctor")
    assert ended.code == 1 and "RuntimeError: Nobody thought of this" in ended.err
    assert "Traceback" not in ended.err and "VISIOFIRM_LOG_LEVEL=DEBUG" in ended.err
    monkeypatch.setenv("VISIOFIRM_LOG_LEVEL", "debug")
    assert "Traceback" in run("doctor").err


def test_a_file_that_may_not_be_written_is_named(run: Run, tmp_path: Path) -> None:
    (tmp_path / "file").write_text("", encoding="utf-8")
    ended = run("support-bundle", "-o", "file/bundle.zip")
    assert ended.code == 1 and "file" in ended.err and "Traceback" not in ended.err


def test_a_question_that_nobody_answers(alone: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sign_in.console, "interactive", lambda: True)
    ended = alone("login", "http://127.0.0.1:9")
    assert ended.code == 2 and "option" in ended.err


def test_a_document_that_loses_answers_says_what_and_how_to_go_ahead(
    run: Run, sdk: Client, tmp_path: Path
) -> None:
    project = sdk.create_project(
        "Lossy", setup_type="Bounding Box", classes=["cat"], files=[pictures(tmp_path / "in", 1)]
    )
    project.fields.add({"key": "weather", "type": "text"})
    project.respond(project.images()[0].id, values={"weather": "Wet"})
    lossy = project.schema().model_copy(update={"fields": []}).model_dump_json()
    (tmp_path / "lossy.json").write_text(lossy, encoding="utf-8")
    ended = run("document", "--apply", "lossy.json", "--project", "Lossy")
    assert ended.code == 1 and "--confirm" in ended.err and "impact" not in ended.err
    assert "weather" in ended.err
    assert run("document", "--apply", "lossy.json", "--confirm", "--project", "Lossy").code == 0


def test_main_gives_back_what_the_command_ended_with(alone: Run) -> None:
    assert main(["config", "path"]) == 0
    assert get_settings().config_file.name in alone("config", "path").out


@pytest.mark.parametrize("given", ["²", "12345678901234567890123"])
def test_an_id_that_cannot_be_is_not_sent(run: Run, given: str) -> None:
    ended = run("comments", "resolve", given, "--project", "None")
    assert ended.code == 2 and "needs an id" in ended.err


@pytest.mark.parametrize("url", ["http://127.0.0.1:port", "http://127.0.0.1:99999", "http://ada:hunter2@[h"])
def test_an_address_that_is_none_is_said(alone: Run, monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    for argv in (("login", url, "--token", "x"), ("whoami", "--server", url)):
        monkeypatch.setenv("VISIOFIRM_API_KEY", "x")
        ended = alone(*argv)
        assert ended.code == 2 and "not a server's address" in ended.err and "hunter2" not in ended.err
    with_password = ("login", url, "--username", "ada", "--password-stdin")
    assert alone(*with_password, stdin="hunter2\n").code == 2


def test_a_key_that_cannot_be_sent_is_not_shown(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VISIOFIRM_API_KEY", "vf_clé")
    ended = run("whoami")
    assert ended.code == 2 and "letters without accents" in ended.err and "clé" not in ended.err


def test_a_bundle_that_is_there_is_not_replaced(alone: Run, tmp_path: Path) -> None:
    there = tmp_path / "bundle.zip"
    there.write_text("mine", encoding="utf-8")
    ended = alone("support-bundle", "-o", "bundle.zip")
    assert ended.code == 1 and "--force" in ended.err and there.read_text(encoding="utf-8") == "mine"
    assert alone("support-bundle", "-o", "bundle.zip", "--force").code == 0
    assert there.read_bytes()[:2] == b"PK"
    (tmp_path / "few").mkdir()
    ended = alone("support-bundle", "-o", "few", "--force")
    assert ended.code == 2 and "few is a folder" in ended.err and [*(tmp_path / "few").iterdir()] == []


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs permissions that hold")
def test_the_file_that_cannot_be_written_is_the_one_that_was_named(alone: Run, tmp_path: Path) -> None:
    (tmp_path / "closed").mkdir(mode=0o500)
    ended = alone("support-bundle", "-o", "closed/bundle.zip")
    assert ended.code == 1 and "closed/bundle.zip" in ended.err and "partial" not in ended.err


def test_db_status_changes_nothing(tmp_path: Path) -> None:
    def said(*argv: str) -> str:
        environment = {**os.environ, "VISIOFIRM_CACHE_DIR": str(tmp_path), "VISIOFIRM_DATABASE_URL": ""}
        ended = subprocess.run(
            [sys.executable, "-m", "visiofirm", *argv],
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert ended.returncode == 0, ended.stderr
        return ended.stdout

    assert "no — run `visiofirm db upgrade`" in said("db", "status")
    assert not [*tmp_path.glob("*.db*")]
    said("db", "upgrade")
    assert "Up to date       yes" in said("db", "status")
    [file] = tmp_path.glob("*.db")
    with sqlite3.connect(file) as database:
        database.execute("UPDATE alembic_version SET version_num = '0030_x'")
    database.close()
    before = file.read_bytes()
    assert "0030_x" in said("db", "status") and "no — run" in said("db", "status")
    assert file.read_bytes() == before


class _Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.mark.parametrize("no_colour", ["", "1"])
def test_colour_is_for_the_stream_that_is_a_terminal(monkeypatch: pytest.MonkeyPatch, no_colour: str) -> None:
    monkeypatch.setenv("NO_COLOR", no_colour)
    out, err = _Terminal(), io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    monkeypatch.setattr("sys.stderr", err)
    console.success("done")
    console.error("not done")
    console.detail("because")
    assert "\033" not in err.getvalue() and ("\033" in out.getvalue()) == (no_colour == "")


def test_a_push_that_is_stopped_says_how_many_arrived(
    run: Run, sdk: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sdk.create_project("Pushed", setup_type="Bounding Box", classes=["cat"])
    upload = Project.upload

    def cut(project: Project, path: str, *, progress: Callable[[int, int], None]) -> NoReturn:
        upload(project, path, batch_size=2, progress=progress)
        raise KeyboardInterrupt

    monkeypatch.setattr(Project, "upload", cut)
    ended = run("push", pictures(tmp_path / "photos"), "--project", "Pushed")
    assert ended.code == 130 and "3 image(s) were sent" in ended.err
