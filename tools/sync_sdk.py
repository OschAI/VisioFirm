"""Write the blocking SDK from the asynchronous one, so each method is defined once.

``visiofirm/sdk/aio.py``, ``aio_records.py`` and ``aio_me.py`` are the source: edit those, then run

    python tools/sync_sdk.py

which writes ``client.py``, ``records.py`` and ``me.py`` without ``async`` and ``await``, and with
``AsyncClient`` spelled ``Client``. ``tests/test_sdk_parity.py`` fails while they differ.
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
PAIRS = {"aio.py": "client.py", "aio_records.py": "records.py", "aio_me.py": "me.py"}

# Names with a blocking twin of their own; any other AsyncThing is Thing.
NAMES = {
    "AsyncTransport": "SyncTransport",
    "AbstractAsyncContextManager": "AbstractContextManager",
    "aclose": "close",
    "aio": "client",
    "aio_records": "records",
    "aio_me": "me",
    "__aenter__": "__enter__",
    "__aexit__": "__exit__",
}
# An f-string is one STRING token before Python 3.12, and its text parts are tokens of their own after.
PROSE = {tokenize.STRING, tokenize.COMMENT, getattr(tokenize, "FSTRING_MIDDLE", tokenize.STRING)}
# Ends a line of the source that the blocking client has no use for.
ASYNC_ONLY = "# async only"
HEADER = "# Written by tools/sync_sdk.py from {source}: edit that file, then run the script again.\n"


def _renamed(name: str) -> str:
    return NAMES.get(name) or re.sub(r"^Async(?=[A-Z])", "", name)


def _prose(text: str) -> str:
    """A docstring, string or comment for the blocking client."""
    text = re.sub(r"\b(?:async|await) ", "", text)
    return re.sub(r"\b(?:Async[A-Z]|aclose|aio)\w*", lambda found: _renamed(found.group()), text)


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
        elif token.type in PROSE:
            new = _prose(text)
        else:
            continue
        out += (source[done:start], new)
        done = end
    return "".join(out) + source[done:]


def generated(source: str) -> str:
    _, *module = (
        (SDK / source).read_text(encoding="utf-8").splitlines(keepends=True)
    )  # the first says what this script does
    shared = "".join(line for line in module if not line.rstrip().endswith(ASYNC_ONLY))
    return HEADER.format(source=f"visiofirm/sdk/{source}") + blocking(shared)


def main() -> int:
    written = []
    for source, target in PAIRS.items():
        (SDK / target).write_text(generated(source), encoding="utf-8")
        written.append(str(SDK / target))
    ruff = [sys.executable, "-m", "ruff"]
    subprocess.run([*ruff, "check", "--quiet", "--select", "I", "--fix", *written], check=True)
    return subprocess.run([*ruff, "format", *written], check=True).returncode


if __name__ == "__main__":
    raise SystemExit(main())
