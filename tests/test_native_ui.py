"""The native-UI guard (tools/check_native_ui.py): no new alert(), unstyled select, title= or number field."""

import importlib.util
import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parent.parent / "tools" / "check_native_ui.py"


@pytest.fixture(scope="module")
def guard():
    spec = importlib.util.spec_from_file_location("check_native_ui", TOOL)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


def test_no_native_ui(guard) -> None:
    problems = guard.problems(guard.findings())
    assert not problems, "\n".join(problems)


def _scan(guard, tmp_path, monkeypatch, name: str, text: str) -> list[str]:
    (tmp_path / "templates").mkdir()
    (tmp_path / "ts").mkdir()
    (tmp_path / name).write_text(text, encoding="utf-8")
    monkeypatch.setattr(guard, "ROOT", tmp_path)
    monkeypatch.setattr(guard, "TEMPLATES", tmp_path / "templates")
    monkeypatch.setattr(guard, "SOURCES", tmp_path / "ts")
    monkeypatch.setattr(guard, "VENDORED", tmp_path / "ts" / "jslib")
    return [f.rule.name for f in guard.findings()]


@pytest.mark.parametrize(
    ("name", "text", "expected"),
    [
        ("templates/a.html", '<button title="Save">', ["title="]),
        ("templates/a.html", '<select id="x">', ["<select>"]),
        ("templates/a.html", '<select class="vf-select" id="x">', []),
        ("templates/a.html", '<input type="number" min="0">', ["native input"]),
        ("templates/a.html", '<button data-tip="Save">', []),
        ("templates/a.html", '<button title="Save"> {# native-ok: read by an old browser extension #}', []),
        ("ts/a.ts", "if (!confirm('Delete?')) return;", ["alert/confirm/prompt"]),
        ("ts/a.ts", "if (!(await vfConfirm({ title: 'Delete?' }))) return;", []),
        ("ts/a.ts", "button.title = 'Save';", ["title="]),
        ("ts/a.ts", "h('select', { class: 'vf-input' })", ["<select>"]),
        ("ts/a.ts", "// replaces alert() on a failed save", []),
    ],
)
def test_what_the_guard_counts(guard, tmp_path, monkeypatch, name, text, expected) -> None:
    assert _scan(guard, tmp_path, monkeypatch, name, text) == expected
