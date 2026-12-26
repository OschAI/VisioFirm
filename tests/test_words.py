"""One word for one thing, as docs/DESIGN.md sets them: what a person reads in the app is held to it here.

What an object is, is its class; what a model proposes is a suggestion, accepted or rejected; Approve is said of a
whole image or video. Names in the API, the SDK, the files and the code are not read here: they stay as they are.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from html.parser import HTMLParser
from pathlib import Path

import pytest

from visiofirm import shortcuts
from visiofirm.core.keys import label

PACKAGE = Path(__file__).resolve().parents[1] / "visiofirm"

#: What each word is instead.
REFUSED = {
    r"predict(ion|ions|ed)\b": "suggestion",
    r"propos(al|als|e|es|ed)\b": "suggestion, suggest",
    r"pre-?annotations\b": "suggestions",
    r"pre-?annotated\b": "suggestions",
    r"labels?\b(?! (map|maps|studio)\b)": "class, annotation or annotate",
    r"categor(y|ies)\b": "class",
    r"blind trust": "accept",
    r"approve and save": "approve",
    r"organi[sz]ations?\b": "workspace",
}

#: Said of something else: what an issue is about.
ALLOWED = ("Issue category",)


class _Read(HTMLParser):
    """What a page says: its text, and the attributes that are read out or shown."""

    SAID = frozenset({"aria-label", "data-tip", "placeholder", "alt", "title"})

    def __init__(self) -> None:
        super().__init__()
        self.said: list[str] = []
        self.within: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style"):
            self.within.append(tag)
        self.said += [value for name, value in attrs if name in self.SAID and value]

    def handle_endtag(self, tag: str) -> None:
        if tag in self.within:
            self.within.remove(tag)

    def handle_data(self, data: str) -> None:
        if not self.within:
            self.said.append(data)


def said_by_template(text: str) -> list[str]:
    # What Jinja does is not read; what it writes may be.
    text = re.sub(r"\{#.*?#\}|\{%.*?%\}", " ", text, flags=re.DOTALL)
    text = re.sub(
        r"\{\{(.*?)\}\}", lambda m: " ".join(re.findall(r"'([^'<>\"]*)'", m[1])), text, flags=re.DOTALL
    )
    reader = _Read()
    reader.feed(text)
    return [" ".join(part.split()) for part in reader.said if part.strip()]


_TOKEN = re.compile(
    r"""//[^\n]*|/\*.*?\*/"""  # comments
    r"""|(?<=[(=,:\[!&|?{};])\s*/(?![/*])(?:\\.|\[(?:\\.|[^\]\n])*\]|[^/\\\n])+/"""  # regular expressions
    r"""|'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|`(?:\\.|[^`\\])*`""",
    re.DOTALL,
)


def said_by_script(text: str) -> Iterator[str]:
    """The strings of a script that read as words: a sentence, or one with a capital."""
    for found in _TOKEN.finditer(text):
        token = found[0].strip()
        if token[0] not in "'\"`":
            continue
        # Code within a template string is not read, but its own strings are.
        inner = re.sub(r"\$\{[^{}]*\}", " … ", token[1:-1]).split("${")[0]
        # An address of the server, or a selector.
        if re.match(r"( … )?/|\S*\[[\w-]+[\^*$]?=", inner):
            continue
        if " " in inner.strip() or inner[:1].isupper():
            yield inner


def faults(said: str) -> list[str]:
    for allowed in ALLOWED:
        said = said.replace(allowed, "")
    return [
        f"{word!r} is {better}"
        for word, better in REFUSED.items()
        if re.search(rf"\b{word}", said, re.IGNORECASE)
    ]


def _pages() -> Iterator[tuple[str, str]]:
    for path in sorted((PACKAGE / "templates").rglob("*.html")):
        for said in said_by_template(path.read_text(encoding="utf-8")):
            yield str(path.relative_to(PACKAGE)), said


def _scripts() -> Iterator[tuple[str, str]]:
    for path in sorted((PACKAGE / "static" / "ts").rglob("*.ts")):
        for said in said_by_script(path.read_text(encoding="utf-8")):
            yield str(path.relative_to(PACKAGE)), said


def _keys() -> Iterator[tuple[str, str]]:
    for action in shortcuts.ACTIONS:
        yield action.id, f"{action.label} {action.needs} {action.help}"


@pytest.mark.parametrize("read", [_pages, _scripts, _keys])
def test_the_app_says_one_word_for_one_thing(read) -> None:
    wrong = [f"{where}: {said!r}: {fault}" for where, said in read() for fault in faults(said)]
    assert not wrong, "\n".join(wrong)


def test_the_check_reads_what_is_shown_and_not_the_code() -> None:
    page = """{# predictions #}<p data-tip="Your labels" class="label">Text {{ 'Proposals' if x else y }}</p><script>'labels'</script>"""
    assert said_by_template(page) == ["Your labels", "Text Proposals"]
    script = "// labels\nconst a = 'label'; b(/'labels /, `${labels.length} predictions of it`, 'Save');"
    assert list(said_by_script(script)) == [" …  predictions of it", "Save"]
    assert faults("Search labels") and not faults("Draft, label map")


GUIDES = Path(__file__).resolve().parents[1] / "docs" / "guides"
#: A button or an action and its keys, as a guide writes them: *Save* (<kbd>Ctrl</kbd>+<kbd>S</kbd>...
_NAMED_KEY = re.compile(
    r"(?:\*\*?([A-Z][^*|]*?)\*\*?,? \(?(?:or )?|^\| ([A-Z][^|]*?) \| )((?:<kbd>[^<]+</kbd>\+?)+|Ctrl\+[\w+]+)",
    re.M,
)
#: What the approve button of a review no longer says, and the one that sends back.
_OLD_BUTTONS = re.compile(r"\*\*(Accepts?|Accept & next|Rejects)\*\*|\*Tracked\* bin")


def wrong_keys(text: str) -> list[str]:
    known: dict[str, set[str]] = {}
    for action in shortcuts.ACTIONS:
        known.setdefault(action.label, set()).update(label(key).lower() for key in action.keys)
    # As a guide may also call them.
    known["Approve"] = known["Approve the image"]
    known["Approve the image and save"] = known["Approve the image"]
    wrong = []
    for bold, row, keys in _NAMED_KEY.findall(text):
        name, said = bold or row, re.sub(r"</?kbd>", "", keys).lower()
        if known.get(name) and said not in known[name]:
            wrong.append(f"{name}: {said} is {' or '.join(sorted(known[name]))}")
    return wrong


@pytest.mark.parametrize("path", sorted(GUIDES.glob("*.md")), ids=lambda path: path.stem)
def test_a_guide_gives_the_keys_and_the_buttons_of_the_app(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert not wrong_keys(text)
    assert not [found[0] for found in _OLD_BUTTONS.finditer(text)]


def test_the_check_of_the_guides_knows_a_wrong_key() -> None:
    assert not wrong_keys("*Save* (<kbd>Ctrl</kbd>+<kbd>S</kbd>) and **Polyline** (<kbd>L</kbd>)")
    assert wrong_keys("Only **Approve** (Ctrl+S)") == ["Approve: ctrl+s is ctrl+shift+s"]
    assert wrong_keys("| Fill an area | <kbd>G</kbd> | fills |") == ["Fill an area: g is f"]
