"""Fail on new browser-native UI in the templates and the TypeScript.

VisioFirm draws its own dialogs, selects, tooltips and number fields
(``visiofirm/static/ts/ui``); the browser's ``alert()``, an unstyled
``<select>``, a ``title=`` tooltip or a ``type="number"`` spinner look
foreign and behave differently in every browser. Every page uses the
components now, so any use fails; a line that must stay native says why, on
the line: ``native-ok: <reason>``.

    python tools/check_native_ui.py
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "visiofirm" / "templates"
SOURCES = ROOT / "visiofirm" / "static" / "ts"
VENDORED = SOURCES / "jslib"
OPT_OUT = re.compile(r"native-ok:\s*\S")
# Documentation that names what it replaces is not a use of it.
COMMENT = re.compile(r"^\s*(?://|/?\*|\{#|<!--)")


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: re.Pattern[str]
    fix: str


# Calls, not methods or our own helpers: `vfConfirm(` and `dialog.confirm(` pass.
POPUP = Rule(
    "alert/confirm/prompt",
    re.compile(r"(?<![\w.$])(?:window\.)?(?:alert|confirm|prompt)\("),
    "vfAlert, vfConfirm or vfPrompt (ui/dialog.ts)",
)
TEMPLATE_RULES = [
    POPUP,
    Rule("<select>", re.compile(r"<select\b(?![^>]*\bvf-select\b)"), 'class="vf-select" (ui/select.ts)'),
    Rule("title=", re.compile(r"\stitle=\""), 'data-tip="…" (ui/tooltip.ts)'),
    Rule(
        "native input",
        re.compile(r"\btype=\"(?:number|color|date)\""),
        "data-stepper (ui/stepper.ts), colourPicker or dateRange",
    ),
]
TS_RULES = [
    POPUP,
    Rule(
        "<select>",
        re.compile(r"(?:h\(|createElement\()'select'(?![^\n]*vf-select)"),
        "class 'vf-select' and enhanceSelect",
    ),
    Rule(
        "title=",
        re.compile(
            r"\.title\s*=(?!=)|(?<![\w-])title=\"|setAttribute\('title'|h\('\w+',\s*\{[^}\n]*\btitle:"
        ),
        "data-tip, or setTip() (ui/tooltip.ts)",
    ),
    Rule(
        "native input",
        re.compile(r"type(?::|\s*=)\s*'(?:number|color|date)'"),
        "enhanceStepper, colourPicker or dateRange",
    ),
]


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: Rule
    text: str


def _files() -> Iterator[tuple[Path, list[Rule]]]:
    for path in sorted(TEMPLATES.rglob("*.html")):
        yield path, TEMPLATE_RULES
    for path in sorted(SOURCES.rglob("*.ts")):
        if VENDORED not in path.parents:
            yield path, TS_RULES


def findings() -> list[Finding]:
    found = []
    for path, rules in _files():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if OPT_OUT.search(line) or COMMENT.match(line):
                continue
            for rule in rules:
                if rule.pattern.search(line):
                    found.append(Finding(path.relative_to(ROOT).as_posix(), number, rule, line.strip()))
    return found


def problems(found: list[Finding]) -> list[str]:
    return [f"{f.path}:{f.line}: {f.rule.name} -> use {f.rule.fix}\n      {f.text[:120]}" for f in found]


def main() -> int:
    found = problems(findings())
    for problem in found:
        print(problem)
    if found:
        print(
            "\nUse the VisioFirm components (visiofirm/static/ts/ui), or say why on the line: native-ok: <reason>"
        )
        return 1
    print("Native UI: none")
    return 0


if __name__ == "__main__":
    sys.exit(main())
