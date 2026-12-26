"""What a tool's call stores, as the database is told, and all that a project holds at one moment."""

from __future__ import annotations

from collections.abc import Collection, Iterator
from contextlib import contextmanager
from threading import local

import pytest
from sqlalchemy import event, select
from sqlalchemy.engine import Engine

from visiofirm.agent.tools import calling
from visiofirm.db.engine import connection
from visiofirm.db.tables import metadata
from visiofirm.services.jobs import JobBackend

# What is kept of every call, whatever it does: the conversation, the log, and what is sent on from there.
KEPT_OF_A_CALL = {"agent_session", "agent_message", "audit_event", "webhook_delivery"}
# Worked out from what is stored, whenever it is asked for.
WORKED_OUT = {("compare_annotations", "image")}
# What was proposed and who saved when: a history, to which an undo adds as well.
HISTORY = {"prediction_run", "run_prediction", "annotation_save"}
# Given anew to the rows an undo brings back.
OF_THE_ROW = {"annotation": {"id", "created_at", "updated_at"}, "image": {"updated_at"}}


@contextmanager
def noted(patch: pytest.MonkeyPatch) -> Iterator[dict[str, set[str]]]:
    """The tables each tool called meanwhile writes to; "job" stands for work it leaves to one."""
    found: dict[str, set[str]] = {}
    now = local()
    run, submit = calling._run, JobBackend.submit

    def running(ctx, name, *args):
        now.tool = name
        try:
            return run(ctx, name, *args)
        finally:
            now.tool = None

    def submitting(*args, **how):
        _note("job")
        return submit(*args, **how)

    def _note(what: str) -> None:
        tool = getattr(now, "tool", None)
        if tool and (tool, what) not in WORKED_OUT:
            found.setdefault(tool, set()).add(what)

    def told(_conn, statement, *_) -> None:
        if getattr(statement, "is_dml", False) and statement.table.name not in KEPT_OF_A_CALL:
            _note(statement.table.name)

    patch.setattr(calling, "_run", running)
    patch.setattr(JobBackend, "submit", submitting)
    event.listen(Engine, "before_execute", told)
    try:
        yield found
    finally:
        event.remove(Engine, "before_execute", told)


def everything() -> dict[str, list[str]]:
    """All rows by table, without the history and what a row is given anew."""
    held: dict[str, list[str]] = {}
    with connection() as conn:
        for name, table in metadata.tables.items():
            if name in KEPT_OF_A_CALL | HISTORY:
                continue
            columns = [c for c in table.columns if c.name not in OF_THE_ROW.get(name, ())]
            held[name] = sorted(repr(tuple(row)) for row in conn.execute(select(*columns)))
    return held


@contextmanager
def lost(patch: pytest.MonkeyPatch, names: Collection[str]) -> Iterator[dict[str, dict[str, list[str]]]]:
    """By tool, the rows that were stored before a call of one of ``names`` and are not after it."""
    found: dict[str, dict[str, list[str]]] = {}
    run = calling._run

    def running(ctx, name, *args):
        if name not in names:
            return run(ctx, name, *args)
        before = everything()
        answer = run(ctx, name, *args)
        after = everything()
        gone = {table: [row for row in rows if row not in after[table]] for table, rows in before.items()}
        if any(gone.values()):
            found.setdefault(name, {}).update({table: rows for table, rows in gone.items() if rows})
        return answer

    patch.setattr(calling, "_run", running)
    yield found
