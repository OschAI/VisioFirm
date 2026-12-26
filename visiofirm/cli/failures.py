"""How a command ends when something goes wrong: what it says, and with which code."""

from __future__ import annotations

import contextlib
import os
import signal
import sys
import traceback

from pydantic import TypeAdapter

from visiofirm.cli import console
from visiofirm.cli.arguments import UsedWrongly
from visiofirm.cli.whole import Ended
from visiofirm.errors import InvalidSettings, VisioFirmError
from visiofirm.schemas import SchemaImpact

FAILED, USED_WRONGLY = 1, 2
ENDED = 128  # and the number of the signal, as a shell says of a program: 130 is Ctrl-C
_IMPACT = TypeAdapter(list[SchemaImpact])


def explain(exc: BaseException) -> int:
    """Say on stderr what went wrong, without a traceback; returns the exit code."""
    match exc:
        case KeyboardInterrupt():
            console.error("Stopped")
            with contextlib.suppress(AttributeError):  # there only when something was noted
                for note in exc.__notes__:  # such as the id of the upload it was in
                    console.detail(f"  {note}")
            return ENDED + (exc.number if isinstance(exc, Ended) else signal.SIGINT)
        case BrokenPipeError():
            # What read the output has seen enough: `visiofirm runs | head`. Python writes what is left of
            # it when it exits, which would be an error again.
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        case EOFError():
            console.error("Nobody answered: give the values as options (see --help)")
            return USED_WRONGLY
        case UsedWrongly():
            _deliberate(exc)
            return USED_WRONGLY
        case InvalidSettings():
            for problem in exc.problems:
                console.error(problem)
            return USED_WRONGLY
        case VisioFirmError() if exc.context.get("requires_confirmation") is True:
            _unconfirmed(exc)
        case VisioFirmError():
            _deliberate(exc)
        case _:
            _unexpected(exc)
    return FAILED


def _deliberate(exc: VisioFirmError) -> None:
    console.error(exc.detail)
    for name, value in exc.context.items():
        console.detail(f"  {name}: {value}")


def _unconfirmed(exc: VisioFirmError) -> None:
    """A change of the project's document that answers would be lost by."""
    for change in _IMPACT.validate_python(exc.context.get("impact", [])):
        console.warn(change.message)
    console.error("Nothing was changed: add --confirm to go ahead")


def _unexpected(exc: BaseException) -> None:
    if os.environ.get("VISIOFIRM_LOG_LEVEL", "").upper() == "DEBUG":
        console.detail("".join(traceback.format_exception(exc)))
    if isinstance(exc, OSError):
        console.error(": ".join(str(part) for part in (exc.strerror or exc, exc.filename) if part))
        return
    first, *_ = [*str(exc).splitlines(), ""]
    console.error(f"{type(exc).__name__}: {first}" if first else type(exc).__name__)
    console.detail("  VISIOFIRM_LOG_LEVEL=DEBUG shows where it happened")
