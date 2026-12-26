"""The file ``visiofirm login`` keeps its tokens in: nobody else can read it at any moment."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from visiofirm.sdk.config import Credentials, ServerLogin

LOGIN = Credentials(servers={"http://vf.test": ServerLogin(token="vfp_secret")})


@pytest.fixture
def kept(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "visiofirm" / "credentials.json"
    monkeypatch.setenv("VISIOFIRM_CREDENTIALS", str(path))
    return path


def test_credentials_are_restricted_from_the_moment_they_are_made(kept, monkeypatch):
    """Not made for all to read and restricted after: without a chmod they are just as private."""
    monkeypatch.setattr(os, "chmod", lambda *_, **__: None)
    LOGIN.save()
    if os.name != "nt":  # Windows has no permission bits for group and others
        assert kept.stat().st_mode & 0o777 == 0o600
    assert Credentials.load() == LOGIN


def test_a_username_in_any_script_is_kept(kept):
    login = Credentials(servers={"http://vf.test": ServerLogin(token="vfp_secret", username="Łukasz 街")})
    login.save()
    assert "Łukasz 街" in kept.read_text(encoding="utf-8") and Credentials.load() == login


def test_a_token_is_not_written_into_a_file_someone_has_open(kept):
    kept.parent.mkdir()
    left_over = kept.with_suffix(".tmp")
    left_over.touch(mode=0o644)
    with left_over.open() as someone:
        LOGIN.save()
        assert "vfp_secret" not in someone.read()


def test_credentials_that_cannot_be_put_in_place_leave_the_old_ones_and_nothing_else(kept, monkeypatch):
    LOGIN.save()

    def refused(*_: object) -> None:
        raise OSError("in use")

    monkeypatch.setattr(Path, "replace", refused)
    with pytest.raises(OSError, match="in use"):
        Credentials().save()
    assert Credentials.load() == LOGIN
    assert list(kept.parent.iterdir()) == [kept]
