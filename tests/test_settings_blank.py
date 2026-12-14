"""Blank environment variables mean "not set", never "the working directory"."""

from pathlib import Path

from visiofirm.config import Settings, managed_config_file


def test_blank_cache_dir_is_the_default_not_the_working_directory(tmp_path, monkeypatch):
    # Only Linux reads XDG_CACHE_HOME; macOS and Windows keep their cache elsewhere.
    monkeypatch.setattr("platform.system", lambda: "Linux")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VISIOFIRM_CACHE_DIR", "  ")
    settings = Settings()
    assert settings.cache_dir == tmp_path / "xdg" / "visiofirm_cache"
    assert settings.cache_dir != Path(".") and settings.database_file.is_absolute()
    # Settings and the managed config file agree on where the install lives.
    assert managed_config_file().parent == settings.cache_dir


def test_set_cache_dir_is_used(tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOFIRM_CACHE_DIR", str(tmp_path / "mine"))
    assert Settings().cache_dir == tmp_path / "mine"
