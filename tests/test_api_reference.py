"""docs/generate_api_reference.py builds the app on a throwaway install, never the configured one."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "docs" / "generate_api_reference.py"


def test_the_reference_never_touches_the_configured_install(tmp_path, monkeypatch) -> None:
    spec = importlib.util.spec_from_file_location("generate_api_reference", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    real = tmp_path / "real-install"
    real.mkdir()
    monkeypatch.setenv("VISIOFIRM_CACHE_DIR", str(real))
    monkeypatch.setenv("VISIOFIRM_DATABASE_URL", f"sqlite+pysqlite:///{real / 'visiofirm.db'}")

    import visiofirm.plugins

    # The script turns plugins off for itself; put them back for the other tests.
    monkeypatch.setattr(visiofirm.plugins, "entry_points", visiofirm.plugins.entry_points)
    document = script.openapi_document()

    assert "/api/v1/projects/{name}/queue" in document["paths"]
    assert list(real.iterdir()) == []  # no database, no layout: untouched
    assert os.environ["VISIOFIRM_CACHE_DIR"] == str(real)  # the environment is put back
