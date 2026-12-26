"""Options stand before, between or after the arguments of a command, on every version of Python."""

from __future__ import annotations

import argparse
from collections.abc import Iterator

import pytest

from visiofirm.cli.command_line import build_parser

Words = tuple[str, ...]


def _commands(
    parser: argparse.ArgumentParser, path: Words = ()
) -> Iterator[tuple[Words, argparse.ArgumentParser]]:
    """Every command that does something itself, under the words that call it."""
    groups = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    if not groups:
        yield path, parser
    for group in groups:
        for name, command in group.choices.items():
            yield from _commands(command, (*path, name))


def _given(action: argparse.Action) -> list[str]:
    """Values for an argument or an option: two where it takes any number."""
    word = str([*action.choices][-1]) if action.choices else "7" if action.type is not None else "word"
    return [] if action.nargs == 0 else [word, word] if action.nargs in ("*", "+") else [word]


def _options(command: argparse.ArgumentParser) -> list[argparse.Action]:
    """Those that end by themselves: one that takes any number of values takes the arguments too."""
    return [a for a in command._get_optional_actions() if a.dest != "help" and a.nargs in (None, 0)]


COMMANDS = dict(_commands(build_parser()))
MIXED = [path for path, p in COMMANDS.items() if p._get_positional_actions() and _options(p)]


@pytest.mark.parametrize("path", MIXED, ids=" ".join)
def test_an_option_stands_anywhere(path: Words) -> None:
    arguments, option = COMMANDS[path]._get_positional_actions(), _options(COMMANDS[path])[0]
    words = [word for argument in arguments for word in _given(argument)]
    given = [option.option_strings[-1], *_given(option)]

    read = [
        vars(build_parser().parse_args([*path, *words[:at], *given, *words[at:]]))
        for at in range(len(words) + 1)
    ]

    assert all(found == read[0] for found in read)
    assert read[0][option.dest] not in (None, option.default)
    for argument in arguments:
        values = read[0][argument.dest]
        read_as = argument.type if callable(argument.type) else str
        assert (values if isinstance(values, list) else [values]) == [*map(read_as, _given(argument))]


def test_the_files_come_after_the_options() -> None:
    read = build_parser().parse_args(["create", "Cars", "--type", "OCR", "a.png", "--json", "b.png"])
    assert (read.name, read.files, read.type, read.json) == ("Cars", ["a.png", "b.png"], "OCR", True)


def test_a_file_whose_name_starts_with_a_dash_follows_two() -> None:
    read = build_parser().parse_args(["create", "Cars", "--type", "OCR", "--", "-a.png"])
    assert (read.name, read.files) == ("Cars", ["-a.png"])


@pytest.mark.parametrize("words", [["create"], ["create", "Cars", "--nonsense"], ["tracks", "3", "4"]])
def test_what_is_missing_or_unknown_is_refused(words: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as ended:
        build_parser().parse_args(words)
    assert ended.value.code == 2
    assert "usage: visiofirm" in capsys.readouterr().err
