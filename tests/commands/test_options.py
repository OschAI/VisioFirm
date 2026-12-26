"""Every command, with its options, defaults and help texts, is what it was: scripts name them."""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from pathlib import Path

from tests.formats.golden import compare
from visiofirm.cli.command_line import build_parser

GOLDEN = Path(__file__).parent / "golden"


def _option(action: argparse.Action) -> str:
    """One option or argument on a line, with what is not argparse's own default."""
    type_name = action.type.__name__ if isinstance(action.type, type) else action.type
    facts = {
        "takes": type(action).__name__,
        "dest": action.dest,
        "nargs": action.nargs,
        "type": type_name,
        "default": action.default,
        "const": action.const,
        "choices": [*action.choices] if action.choices is not None else None,
        "metavar": action.metavar,
        # Before Python 3.12 argparse says so of an argument that may be left out, too.
        "required": (action.required and action.nargs != "*") or None,
        "help": action.help,
    }
    said = [f"{name}={value!r}" for name, value in facts.items() if value is not None]
    return f"  {' '.join(action.option_strings) or '(argument)'}  {' '.join(said)}"


def _described(name: str, help_text: str | None, parser: argparse.ArgumentParser) -> Iterator[str]:
    yield f"==== {name}"
    yield f"help: {help_text}"
    yield f"description: {parser.description}"
    yield f"epilog: {parser.epilog}"
    commands = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    yield from (_option(action) for action in parser._actions if action not in commands)
    for group in parser._mutually_exclusive_groups:
        yield f"  one of: {', '.join(action.dest for action in group._group_actions)}"
    for action in commands:
        yield f"  commands: dest={action.dest} metavar={action.metavar} required={action.required}"
        texts = {choice.dest: choice.help for choice in action._choices_actions}
        for command in sorted(action.choices):
            yield ""
            yield from _described(f"{name} {command}", texts[command], action.choices[command])


def test_every_command_takes_what_it_took() -> None:
    parser = build_parser()
    compare("options", "\n".join([*_described("visiofirm", None, parser), ""]), root=GOLDEN)
