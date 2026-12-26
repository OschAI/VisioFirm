"""Guards against shipping a wheel that is missing a subpackage.

An editable install resolves ``visiofirm.api`` through the source tree even
when the directory has no ``__init__.py``; a built wheel does not, so the
omission only surfaces at runtime in a container -- which is exactly how it was
found. ``setuptools.find_packages`` collects a directory only if it contains
``__init__.py``, so that file's presence is the thing to assert.

Deliberately implemented without importing setuptools: it is not part of a
default virtualenv on Python 3.12+, and a packaging guard that cannot run on
the newest interpreter is not much of a guard.
"""

from __future__ import annotations

import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "visiofirm"

REQUIRED = [
    "visiofirm",
    "visiofirm.accounts",
    "visiofirm.api",
    "visiofirm.api.v1",
    "visiofirm.core",
    "visiofirm.core.fields",
    "visiofirm.db",
    "visiofirm.domain",
    "visiofirm.inference",
    "visiofirm.services",
]


# Alembic loads its revision scripts off disk by filename; making that
# directory a package would turn __init__.py into an unparseable revision.
DATA_DIRECTORIES = {PACKAGE / "db" / "migrations" / "versions"}


def _directories_with_modules() -> list[pathlib.Path]:
    found = [PACKAGE]
    for directory in PACKAGE.rglob("*"):
        if not directory.is_dir() or "__pycache__" in directory.parts:
            continue
        if directory in DATA_DIRECTORIES:
            continue
        if any(child.suffix == ".py" for child in directory.iterdir()):
            found.append(directory)
    return found


def test_migration_scripts_are_shipped_as_data() -> None:
    """They are not importable modules, so something else must carry them."""
    versions = PACKAGE / "db" / "migrations" / "versions"
    assert list(versions.glob("*.py")), "no Alembic revisions found"
    manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
    assert "graft visiofirm/db/migrations" in manifest
    assert "db/migrations/versions/*.py" in (ROOT / "setup.py").read_text(encoding="utf-8")


def test_the_version_is_not_written_down_anywhere() -> None:
    """The git tag is the only source, so nothing may hard-code a version.

    A second copy is a second thing to forget: releases used to need an edit
    to `__init__.py` before tagging, and a mismatch failed the publish job
    after the tag had already been pushed.
    """
    init = (PACKAGE / "__init__.py").read_text(encoding="utf-8")
    version = (PACKAGE / "version.py").read_text(encoding="utf-8")
    assert '__version__ = "' not in init + version, "__version__ is hard-coded again"
    assert "_resolve_version" in version

    setup = (ROOT / "setup.py").read_text(encoding="utf-8")
    assert "version=" not in setup, "setup.py sets a version setuptools_scm should supply"

    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "[tool.setuptools_scm]" in project

    publish = (ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
    # Without the full history setuptools_scm cannot see the tag, and the job
    # would happily publish a development version under a release number.
    assert "fetch-depth: 0" in publish


def test_the_version_resolves_at_runtime() -> None:
    import visiofirm

    assert visiofirm.__version__
    assert visiofirm.__version__ != "0.0.0+unknown", "running from an uninstalled checkout"


def test_the_vendored_licences_ship_with_the_code_they_cover() -> None:
    """Apache 2.0 obliges it for DINOv2, and MIT for MoGe."""
    assert (PACKAGE / "inference" / "moge" / "vendor" / "LICENSE").is_file()
    assert (PACKAGE / "inference" / "moge" / "VENDOR.md").is_file()
    setup = (ROOT / "setup.py").read_text(encoding="utf-8")
    assert "inference/moge/vendor/LICENSE" in setup
    assert "include visiofirm/inference/moge/vendor/LICENSE" in (ROOT / "MANIFEST.in").read_text(
        encoding="utf-8"
    )


def test_every_directory_of_modules_is_a_package() -> None:
    missing = [
        str(d.relative_to(ROOT)) for d in _directories_with_modules() if not (d / "__init__.py").is_file()
    ]
    assert not missing, (
        f"these directories hold modules but no __init__.py, so setuptools will "
        f"omit them from the wheel: {missing}"
    )


@pytest.mark.parametrize("package", REQUIRED)
def test_core_packages_are_importable(package: str) -> None:
    import importlib

    assert importlib.import_module(package)


def test_lazy_exports_survive_repeated_access() -> None:
    """A lazily-exported name must not be replaced by its own submodule.

    ``visiofirm.create_app`` is both a module and the function inside it.
    Importing the module binds it onto the package, so without caching the
    resolved function the first access returned the function and every
    subsequent one returned the module -- callable exactly once per process.
    """
    import visiofirm

    first = visiofirm.create_app
    second = visiofirm.create_app
    assert callable(first) and callable(second)
    assert first is second


def test_python_dotenv_is_declared():
    """config.py reads .env files with it itself, and not only through pydantic-settings."""
    assert '"python-dotenv>=' in (ROOT / "setup.py").read_text(encoding="utf-8")
