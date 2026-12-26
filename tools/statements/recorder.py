"""Hear every statement on an engine and write it down so that two runs, and two machines, agree.

One statement a line. A transaction is a block from ``transaction`` to ``commit`` or ``rollback``;
a connection that only read has no block. What varies between runs is left out: values, the names
of parameters, and generated ids, which are only ever values.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import Connection, Engine, Table, event

_CAST = r"(?:::(?:DOUBLE PRECISION|TIMESTAMP(?: WITH(?:OUT)? TIME ZONE)?|[A-Z]+)(?:\(\d+(?:, ?\d+)?\))?(?:\[\])?)?"
_NAMED = re.compile(r"%\([^)]+\)s" + _CAST)
_LIST = re.compile(r"IN \((\?(?:, \?)+)\)")
_ROW = re.compile(r"\((?:\?, )*\?\)")
_ROWS = re.compile(r"VALUES (\([^()]*\))((?:, \1)*)")
# How SQLAlchemy inserts several rows on PostgreSQL when it wants their ids back in order.
_NUMBERED = re.compile(r"SELECT p0\S* .*?FROM \(VALUES (.*)\) AS imp_sen\([^)]*\) ORDER BY sen_counter")
_ALIAS = re.compile(r"(?:FROM|JOIN|,) (\w+) AS (\w+)")
_OWNER = re.compile(r"\b(\w+)\.")
_WRITES = ("INSERT", "UPDATE", "DELETE", "BEGIN")
_LOCKS = re.compile(r" FOR (?:NO KEY )?UPDATE")


@dataclass(slots=True, eq=False)
class _Unit:
    """What one connection did between its begin and its end."""

    conn: Connection
    writes: bool = False
    statements: int = 0


@dataclass(slots=True)
class _Event:
    kind: Literal["begin", "statement", "savepoint", "release", "undo", "commit", "rollback"]
    unit: _Unit
    text: str = ""


class Recorder:
    def __init__(self, engine: Engine, tables: list[Table]) -> None:
        quote = engine.dialect.identifier_preparer.quote
        self._columns = {table.name: [quote(column.name) for column in table.columns] for table in tables}
        self._open: dict[int, _Unit] = {}
        self._heard: list[_Event] = []
        event.listen(engine, "begin", lambda conn: self._unit(conn))
        event.listen(engine, "commit", lambda conn: self._end(conn, "commit"))
        event.listen(engine, "rollback", lambda conn: self._end(conn, "rollback"))
        event.listen(engine, "savepoint", lambda conn, name: self._add(conn, "savepoint"))
        event.listen(engine, "release_savepoint", lambda conn, name, context: self._add(conn, "release"))
        event.listen(engine, "rollback_savepoint", lambda conn, name, context: self._add(conn, "undo"))
        event.listen(engine, "before_cursor_execute", self._statement)

    @contextmanager
    def step(self) -> Iterator[list[str]]:
        """The lines of what the block asks, complete when it ends."""
        self._heard.clear()
        lines: list[str] = []
        yield lines
        lines += _written(self._heard)

    def _unit(self, conn: Connection) -> _Unit:
        unit = self._open.get(id(conn))
        if unit is None:
            unit = self._open[id(conn)] = _Unit(conn)
            self._heard.append(_Event("begin", unit))
        return unit

    def _add(self, conn: Connection, kind: Literal["savepoint", "release", "undo"]) -> None:
        self._heard.append(_Event(kind, self._unit(conn)))

    def _end(self, conn: Connection, kind: Literal["commit", "rollback"]) -> None:
        unit = self._open.pop(id(conn), None)
        if unit is not None:
            self._heard.append(_Event(kind, unit))
            unit.writes = unit.writes or kind == "commit"

    def _statement(
        self, conn: Connection, cursor: object, sql: str, parameters: object, context: object, many: bool
    ) -> None:
        if sql.startswith(("SAVEPOINT", "RELEASE", "ROLLBACK")):
            return  # heard as events of their own
        text = self._plain(sql)
        if many and isinstance(parameters, (list, tuple)):
            text += f"  [{len(parameters)} rows]"
        unit = self._unit(conn)
        unit.statements += 1
        if _LOCKS.search(text):
            text = f"LOCK {text}"
            unit.writes = True
        unit.writes = unit.writes or text.startswith(_WRITES)
        self._heard.append(_Event("statement", unit, text))

    def _plain(self, sql: str) -> str:
        text = " ".join(_NAMED.sub("?", sql).replace("%%", "%").split())
        text = _LIST.sub(lambda found: f"IN ({found[1].count('?')} values)", text)
        text = _NUMBERED.sub(lambda found: f"VALUES (…), numbered  [{found[1].count('(')} rows]", text)
        text = _ROWS.sub(_rows, text)
        names = {(table, table) for table in self._columns} | set(_ALIAS.findall(text))
        for table, alias in sorted(names):
            every = ", ".join(f"{alias}.{column}" for column in self._columns.get(table, []))
            if every:
                text = text.replace(every, f"{alias}.*")
        spoken = set(_OWNER.findall(text)) & {alias for _, alias in names}
        return re.sub(rf"\b{spoken.pop()}\.", "", text) if len(spoken) == 1 else text


def _rows(found: re.Match[str]) -> str:
    row = "(…)" if _ROW.fullmatch(found[1]) else found[1]
    more = found[2].count(found[1])
    return f"VALUES {row}" + (f"  [{more + 1} rows]" if more else "")


def _written(heard: list[_Event]) -> Iterator[str]:
    blocks: dict[int, int] = {}  # the units shown as a block, and how deep they are
    for item in heard:
        unit = item.unit
        if not unit.writes or not unit.statements:
            if item.kind == "statement":
                yield ("(other connection) " if blocks else "") + item.text
        elif item.kind == "begin":
            yield "transaction" if not blocks else "(other connection) transaction"
            blocks[id(unit)] = 1
        elif item.kind in ("commit", "rollback"):
            yield item.kind
            blocks.pop(id(unit), None)
        else:
            depth = blocks.get(id(unit), 1)
            if item.kind in ("release", "undo"):
                depth -= 1
            yield "  " * depth + (item.text or _MARKS[item.kind])
            blocks[id(unit)] = depth + (item.kind == "savepoint")


_MARKS = {"savepoint": "savepoint", "release": "release savepoint", "undo": "roll back to savepoint"}
