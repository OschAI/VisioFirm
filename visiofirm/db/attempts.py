"""Wrong passwords and codes, counted where every server sees them.

A counter forgets as time goes by: ``failures`` is what was left of it at
``last_at``, and each ``forget`` since then takes one away.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, select, update

from visiofirm.db.engine import insert_ignore, transaction
from visiofirm.db.tables import sign_in_attempt

_table = sign_in_attempt.c


@dataclass(frozen=True, slots=True)
class Rule:
    """How many wrong tries are free, how fast they are forgotten, and the longest wait."""

    free: int
    forget: timedelta
    longest: timedelta

    def wait(self, failures: float) -> timedelta:
        """After that many wrong tries: two seconds, then twice as long after each one more."""
        over = failures - self.free
        return min(self.longest, timedelta(seconds=2 ** min(over, 20.0))) if over > 0 else timedelta()

    def left(self, failures: float, since: timedelta) -> float:
        return max(0.0, failures - since / self.forget)


class _MustWait(Exception):
    """Undoes the transaction: a try that comes too soon leaves nothing behind."""


def take(rules: Mapping[str, Rule], now: datetime) -> tuple[dict[str, float], timedelta]:
    """Count a try on every key before its outcome is known, so that tries made at once cannot all pass.

    Returns each key's wrong tries with this one; or none of them and how long to wait, when one of the
    keys asks to. Nothing is counted then.
    """
    failures: dict[str, float] = {}
    longest = timedelta()
    with suppress(_MustWait), transaction() as conn:
        keys = sorted(rules)  # in one order: two tries never each hold what the other needs
        for key in keys:
            conn.execute(insert_ignore(conn, sign_in_attempt).values(key=key, failures=0.0, last_at=now))
        rows = conn.execute(
            select(sign_in_attempt).where(_table.key.in_(keys)).order_by(_table.key).with_for_update()
        ).all()
        for row in rows:
            rule, since = rules[row.key], max(now - row.last_at, timedelta())
            longest = max(longest, rule.wait(row.failures) - since)
            failures[row.key] = rule.left(row.failures, since) + 1
        if longest:
            raise _MustWait
        for key, counted in failures.items():
            conn.execute(
                update(sign_in_attempt).where(_table.key == key).values(failures=counted, last_at=now)
            )
    return ({} if longest else failures), longest


def give_back(keys: Collection[str]) -> None:
    """Take one try off each key: it was not a wrong one."""
    with transaction() as conn:
        for key in sorted(keys):
            conn.execute(
                update(sign_in_attempt)
                .where(_table.key == key, _table.failures >= 1)
                .values(failures=_table.failures - 1)
            )


def forget(keys: Collection[str]) -> None:
    """Start these keys afresh."""
    with transaction() as conn:
        for key in sorted(keys):
            conn.execute(delete(sign_in_attempt).where(_table.key == key))


def prune(*, older_than: datetime) -> None:
    """Drop what nobody has tried since."""
    with transaction() as conn:
        conn.execute(delete(sign_in_attempt).where(_table.last_at < older_than))
