"""The guards of the code rules (tools/guards): what counts as a breach, and lists that only shrink."""

import subprocess

import pytest

from tools.guards.__main__ import problems
from tools.guards.functions import functions
from tools.guards.lists import ROOT, compare
from tools.guards.modules import listed_modules, new_errors, override_problems
from tools.guards.source import count, python_files, rules
from tools.guards.suites import count as count_suite

reads_git = pytest.mark.skipif(not (ROOT / ".git").exists(), reason="the files are those that git lists")


@pytest.mark.parametrize(
    "source",
    [
        "x: Any",
        "x: typing.Any",
        "import typing as t\nx: t.Any",
        "x: 'Any'",
        "x: 'dict[str, t.Any]'",
        "def f(x: 'list[Any]'): ...",
        "def f() -> 'Any': ...",
        "Alias = list['Any']",
        "x = cast('Any', y)",
        "Alias: TypeAlias = 'dict[str, Any]'",
        "Alias: t.TypeAlias = 'Any'",
        "from typing import Any",
        "from typing import Any as Anything",
    ],
)
def test_any_is_counted_however_it_is_written(source) -> None:
    assert count(source)["any"] == 1


def test_a_renamed_any_is_counted_where_it_is_used() -> None:
    assert count("from typing import Any as A\nx: A\ny: 'list[A]'")["any"] == 3


@pytest.mark.parametrize(
    "source",
    ["x: Literal['Any']", "x = 'Any'", "x = broadcast('Any', y)", "# Any\nx: AnyStr", "def f():\n    'Any'"],
)
def test_any_as_a_plain_word_is_not_counted(source) -> None:
    assert count(source)["any"] == 0


@pytest.mark.parametrize("name", ["getattr", "setattr", "hasattr", "delattr"])
@pytest.mark.parametrize("source", ["{}(x, 'y')", "f = {}", "map({}, xs)", "builtins.{}(x, 'y')"])
def test_a_dynamic_attribute_function_is_counted_called_or_not(name, source) -> None:
    assert count(source.format(name))["dynamic"] == 1


@pytest.mark.parametrize(
    "source",
    [
        "object.__getattribute__(x, 'y')",
        "object.__setattr__(x, 'y', 1)",
        "from builtins import getattr as read",
        "class A:\n    def __getattr__(self, name): ...",
        "vars(x)",
        "x.__dict__",
        "operator.attrgetter('y')",
        "from operator import methodcaller",
        "inspect.getattr_static(x, 'y')",
        "@typing.no_type_check\ndef f(): ...",
        "from typing import no_type_check as plain",
        "importlib.import_module('a.b')",
        "from importlib import import_module as load",
        "__import__('a.b')",
        "exec('x = 1')",
        "run = eval",
        "import builtins as b\nb.eval('x')",
    ],
)
def test_the_other_ways_around_the_types_are_counted(source) -> None:
    assert count(source)["dynamic"] == 1


@pytest.mark.parametrize(
    "source",
    [
        "model.to('cpu').eval()",
        "entry_point.load()",
        "pkgutil.resolve_name('a.b:c')",
        "import importlib.util",
    ],
)
def test_a_model_put_in_eval_mode_and_a_plugin_loaded_by_name_are_not_counted(source) -> None:
    assert count(source)["dynamic"] == 0


def test_a_module_may_define_getattr() -> None:
    assert count("def __getattr__(name: str) -> object: ...")["dynamic"] == 0


@pytest.mark.parametrize(
    "comment",
    ["type: ignore", "type:ignore[arg-type] - why", "noqa", "NOQA: E402", "mypy: ignore-errors"]
    + ["ruff: noqa", "pragma: no cover", "fmt: skip", "isort: skip_file"],
)
def test_an_inline_exemption_is_counted(comment) -> None:
    assert count(f"x = 1  # {comment}")["inline"] == 1


def test_two_exemptions_on_a_line_count_twice() -> None:
    assert count("x = 1  # type: ignore  # noqa")["inline"] == 2


@pytest.mark.parametrize(
    "source", ["x = '# noqa'", 'x = """\n# type: ignore\n"""', "# the type: int, no pragma"]
)
def test_a_string_or_a_plain_comment_is_no_exemption(source) -> None:
    assert count(source)["inline"] == 0


def test_a_file_has_500_lines_at_most() -> None:
    assert count("x = 1\n" * 500)["lines"] == 0
    assert count("x = 1\n" * 501)["lines"] == 501


@pytest.mark.parametrize(
    "source",
    [
        "await page.waitForTimeout(300);",
        "await page.goto(url, { waitUntil: 'networkidle' });",
        "import { setTimeout as pause } from 'node:timers/promises';",
        "await new Promise((done) => setTimeout(done, 500));",
        "await new Promise((done) => { setTimeout(() => done(), 500); });",
    ],
)
def test_a_wait_for_time_in_a_browser_suite_is_counted(source) -> None:
    assert count_suite(source)["waits"] == 1


@pytest.mark.parametrize(
    "source",
    ["await settled(page);", "await nothingFor(500);", "setTimeout(() => { tool.hidden = false; }, 600);"],
)
def test_a_wait_for_the_page_and_a_timer_that_acts_are_not_counted(source) -> None:
    assert count_suite(source)["waits"] == 0


def test_a_browser_suite_has_500_lines_at_most() -> None:
    assert count_suite("step();\n" * 500)["lines"] == 0
    assert count_suite("step();\n" * 501)["lines"] == 501


def test_a_breach_above_the_listed_number_fails() -> None:
    [problem] = compare({"a.py": {"any": 3}}, {"a.py": {"any": 2}}, "the list")
    assert "a.py" in problem and "3" in problem and "2" in problem
    assert compare({"a.py": {"dynamic": 1}}, {}, "the list")


def test_a_file_below_its_listed_number_fails_until_the_list_is_lowered() -> None:
    [problem] = compare({"a.py": {"any": 1}}, {"a.py": {"any": 2}}, "the list")
    assert "lower it to 1" in problem
    [problem] = compare({"a.py": {"any": 0}}, {"a.py": {"any": 2}}, "the list")
    assert "remove it" in problem
    [problem] = compare({}, {"gone.py": {"lines": 600}}, "the list")
    assert "remove it" in problem


def test_the_listed_numbers_pass() -> None:
    assert compare({"a.py": {"any": 2, "dynamic": 0, "lines": 0}}, {"a.py": {"any": 2}}, "the list") == []


def test_tests_keep_to_the_line_limit_only() -> None:
    assert rules("tests/test_a.py") == {"lines"}
    assert rules("tools/a.py") == {"any", "dynamic", "inline", "lines"}


def test_a_file_is_read_before_it_is_added(tmp_path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for name in (
        "visiofirm/sub/new.py",
        "visiofirm/ignored.py",
        "visiofirm/vendor/a.py",
        "setup.py",
        "other.py",
    ):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).touch()
    (tmp_path / ".gitignore").write_text("ignored.py\n", encoding="utf-8")
    assert python_files(tmp_path, ["visiofirm/vendor/"]) == ["setup.py", "visiofirm/sub/new.py"]


@reads_git
def test_the_scripts_outside_the_packages_are_read_too() -> None:
    assert {"setup.py", "run.py", "docs/generate_api_reference.py"} <= set(python_files(ROOT, []))


def test_long_and_complex_functions_are_counted_whatever_excuses_them(tmp_path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        "[tool.ruff.lint]\nmccabe.max-complexity = 12\nper-file-ignores = {'a.py' = ['C901']}\n",
        encoding="utf-8",
    )
    branches = "".join(f"    if x == {n}:\n        x = {n}\n" for n in range(30))
    (tmp_path / "a.py").write_text(f"def f(x):  # noqa: C901, PLR0915\n{branches}", encoding="utf-8")
    assert functions(tmp_path) == {"a.py": {"C901": 1, "PLR0915": 1}}


def test_only_the_exempt_files_may_be_excused_from_mypy_by_a_wildcard() -> None:
    exempt = ["visiofirm/inference/moge/vendor/", "visiofirm/_version.py"]
    excused = ["visiofirm.inference.moge.vendor.*", "visiofirm._version.*", "visiofirm.services.*"]
    overrides = [
        {"module": ["sam3.*"], "ignore_missing_imports": True},
        {"module": excused, "ignore_errors": True},
        {"module": "visiofirm.keys", "ignore_errors": True},
    ]
    assert listed_modules(overrides, exempt) == {"visiofirm.services.*", "visiofirm.keys"}


@pytest.mark.parametrize("key", ["follow_imports", "disallow_any_explicit", "disable_error_code"])
def test_a_mypy_override_may_only_excuse_a_listed_module_or_a_library(key) -> None:
    allowed = {"module": ["a.*"], "ignore_missing_imports": True, "ignore_errors": True}
    assert override_problems([allowed]) == []
    [problem] = override_problems([allowed, {"module": ["visiofirm.b"], key: "x"}])
    assert "visiofirm.b" in problem and key in problem


def test_an_error_in_a_module_not_listed_is_printed() -> None:
    assert new_errors({"visiofirm/a.py": ["a.py:1: wrong"]}, {}, set(), {}) == ["a.py:1: wrong"]


def test_a_listed_module_keeps_its_number_of_errors() -> None:
    found, listed = {"visiofirm/a/__init__.py": ["1", "2"]}, {"visiofirm.a"}
    counts = {"visiofirm/a/__init__.py": 2}
    assert new_errors(found, found, listed, counts) == []
    *lines, problem = new_errors(found, {"visiofirm/a/__init__.py": ["1", "2", "3"]}, listed, counts)
    assert lines == ["1", "2", "3"] and "mypy is 3, 2 allowed" in problem
    [problem] = new_errors(found, {"visiofirm/a/__init__.py": ["1"]}, listed, counts)
    assert "lower it to 1" in problem
    assert new_errors(found, {}, listed, {}) == []


def test_a_listed_module_that_passes_leaves_the_list() -> None:
    [problem] = new_errors({}, {}, {"visiofirm.a"}, {})
    assert "visiofirm.a: passes mypy" in problem


@reads_git
def test_the_repository_passes() -> None:
    found = problems()
    assert not found, "\n".join(found)
