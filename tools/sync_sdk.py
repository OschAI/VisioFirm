"""Write the blocking SDK from the asynchronous one, so each method is defined once.

``visiofirm/sdk/_async`` is the source: edit that, then run

    python tools/sync_sdk.py

which writes every module of it to ``visiofirm/sdk/_sync`` without ``async`` and ``await``, and with
``AsyncClient`` spelled ``Client``, in the descriptions too. ``tests/test_sdk_twins.py`` fails while they
differ.
"""

from __future__ import annotations

import io
import itertools
import re
import subprocess
import sys
import tokenize
from pathlib import Path

SDK = Path(__file__).resolve().parents[1] / "visiofirm" / "sdk"
SOURCE, TARGET = SDK / "_async", SDK / "_sync"

# Names with a blocking twin of their own; any other AsyncThing is Thing.
NAMES = {
    "AbstractAsyncContextManager": "AbstractContextManager",
    "asynccontextmanager": "contextmanager",
    "aclose": "close",
    "aread": "read",
    "aiter_bytes": "iter_bytes",
    "_async": "_sync",
    "__aenter__": "__enter__",
    "__aexit__": "__exit__",
}
# Said of the blocking client in one line.
PHRASES = {
    """in::

            with Client.sign_in(url, "ada", password) as me:
                me.create_token("CI")

""": """in: ``with Client.sign_in(url, "ada", password) as me: me.create_token("CI")``.
"""
}
HEADER = "# Written by tools/sync_sdk.py from {source}: edit that file, then run the script again.\n"


def _renamed(name: str) -> str:
    return NAMES.get(name) or re.sub(r"^Async(?=[A-Z])", "", name)


def _prose(text: str) -> str:
    """A docstring, string or comment for the blocking client."""
    text = re.sub(r"\b(?:async|await) ", "", text)
    text = re.sub(r"\b(?:Async[A-Z]|aclose|_async)\w*", lambda found: _renamed(found.group()), text)
    for awaited, said in PHRASES.items():
        text = text.replace(awaited, said)
    return text


def _is_prose(token: tokenize.TokenInfo) -> bool:
    """An f-string is one STRING token before Python 3.12, and its text parts are tokens of their own after."""
    return token.type in (tokenize.STRING, tokenize.COMMENT) or (
        tokenize.tok_name[token.type] == "FSTRING_MIDDLE"
    )


def blocking(source: str) -> str:
    """The same module without ``async`` and ``await``, not yet formatted."""
    starts = [0, *itertools.accumulate(len(line) for line in source.splitlines(keepends=True))]
    out: list[str] = []
    done = 0
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        start, end = (starts[row - 1] + column for row, column in (token.start, token.end))
        text = source[start:end]
        if token.type == tokenize.NAME:
            drop = text in ("async", "await")
            new = "" if drop else _renamed(text)
            end += drop  # the space after it
        elif _is_prose(token):
            new = _prose(text)
        else:
            continue
        out += (source[done:start], new)
        done = end
    return "".join(out) + source[done:]


def twins() -> dict[Path, str]:
    """Each blocking module and its text, not yet formatted."""
    return {
        TARGET / source.relative_to(SOURCE): HEADER.format(
            source=source.relative_to(SDK.parents[1]).as_posix()
        )
        + blocking(source.read_text(encoding="utf-8"))
        for source in sorted(SOURCE.rglob("*.py"))
    }


def main() -> int:
    written = twins()
    for gone in {*TARGET.rglob("*.py")} - written.keys():
        gone.unlink()
    for target, text in written.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    ruff = [sys.executable, "-m", "ruff"]
    files = [str(target) for target in written]
    subprocess.run([*ruff, "check", "--quiet", "--select", "I", "--fix", *files], check=True)
    return subprocess.run([*ruff, "format", *files], check=True).returncode


if __name__ == "__main__":
    raise SystemExit(main())
