"""``config set`` changes the lines of its keys in visiofirm.env, and no other."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from dotenv import dotenv_values

from tests.commands.conftest import Run

WRITTEN = """# our label server
export VISIOFIRM_HOST=0.0.0.0   # everybody

# VISIOFIRM_DEVICE=cuda
visiofirm_port = 9001 # behind nginx
OTHER="two
lines"
VISIOFIRM_BATCH_SIZE=4
"""


@pytest.fixture
def file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("VISIOFIRM_CACHE_DIR", str(tmp_path / "cache"))
    (tmp_path / "cache").mkdir()
    path = tmp_path / "cache" / "visiofirm.env"
    path.write_text(WRITTEN, encoding="utf-8")
    return path


def test_only_the_lines_of_its_keys_change(alone: Run, file: Path) -> None:
    assert alone("config", "set", "port=9002", "batch_size=", "device=cpu").code == 0
    expected = WRITTEN.replace("9001", "9002").replace("VISIOFIRM_BATCH_SIZE=4\n", "VISIOFIRM_DEVICE=cpu\n")
    assert file.read_text(encoding="utf-8") == expected


def test_a_key_that_stands_there_twice_is_one_after(alone: Run, file: Path) -> None:
    file.write_text("visiofirm_port=9001\nA=1\nVISIOFIRM_PORT=9002", encoding="utf-8")
    assert alone("config", "set", "port=9003", "device=cpu").code == 0
    assert file.read_text(encoding="utf-8") == "visiofirm_port=9003\nA=1\nVISIOFIRM_DEVICE=cpu\n"


@pytest.mark.parametrize(
    "value", ["abc #def", "it's", 'say "hi"', "back\\slash", "a'b\\'c #\"d", "ünï", "#x", "a=b"]
)
def test_what_is_stored_is_what_was_given(alone: Run, file: Path, value: str) -> None:
    assert alone("config", "set", f"secret_key={value}").code == 0
    assert alone("config", "set", "port=1").code == 0
    assert dotenv_values(file)["VISIOFIRM_SECRET_KEY"] == value


@pytest.mark.parametrize("value", ["x\nVISIOFIRM_PORT=1", "x\rVISIOFIRM_PORT=1", "pa${HOME}ss"])
def test_what_the_file_cannot_hold_is_refused(alone: Run, file: Path, value: str) -> None:
    ended = alone("config", "set", f"secret_key={value}")
    assert ended.code == 2 and "VISIOFIRM_SECRET_KEY" in ended.err and value not in ended.err
    assert file.read_text(encoding="utf-8") == WRITTEN


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs permissions that hold")
def test_a_file_that_is_read_only_stays(alone: Run, file: Path) -> None:
    file.chmod(0o400)
    ended = alone("config", "set", "port=9002")
    assert ended.code == 1 and str(file) in ended.err
    assert file.read_text(encoding="utf-8") == WRITTEN


def test_a_link_is_written_through(alone: Run, file: Path, tmp_path: Path) -> None:
    real = tmp_path / "real.env"
    file.rename(real)
    file.symlink_to(real)
    assert alone("config", "set", "port=9002").code == 0
    assert file.is_symlink() and "9002" in real.read_text(encoding="utf-8")


def test_a_file_that_is_not_text_is_named(alone: Run, file: Path) -> None:
    file.write_bytes(b"VISIOFIRM_HOST=\xff\xfe\n")
    ended = alone("config", "set", "port=9002")
    assert ended.code == 2 and "UTF-8" in ended.err and str(file) in ended.err
    assert file.read_bytes() == b"VISIOFIRM_HOST=\xff\xfe\n"


@pytest.mark.parametrize(
    "given",
    [
        "database_url=postgresql+psycopg://h/x?user=u&password=hunter2",
        "database_url=postgresql+psycopg://ada:hunter2@h/x",
        "redis_url=redis://h/0?password=hunter2",
        "trace_url=https://h/{trace_id}?token=hunter2&x=1",
    ],
)
def test_no_password_is_shown(alone: Run, file: Path, given: str) -> None:
    ended = alone("config", "set", given)
    assert ended.code == 0 and "hunter2" not in ended.out + ended.err
    assert given.partition("=")[2].partition("//")[0] + "//" in ended.out
