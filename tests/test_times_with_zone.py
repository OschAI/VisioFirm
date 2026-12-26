"""Every stored time comes back in UTC with its zone, on both databases, so that no reader takes it for its own."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from conftest import ensure_organisation
from sqlalchemy import func, insert, select

from visiofirm.db.engine import transaction
from visiofirm.db.tables import metadata, sign_in_attempt
from visiofirm.db.tables.base import Timestamp

NOON = datetime(2026, 12, 25, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    "sent",
    [NOON, NOON.replace(tzinfo=None), NOON.astimezone(timezone(timedelta(hours=5)))],
    ids=["utc", "no zone", "another zone"],
)
def test_a_time_is_stored_and_read_in_utc(sent: datetime) -> None:
    ensure_organisation()
    last = sign_in_attempt.c.last_at
    with transaction() as conn:
        conn.execute(insert(sign_in_attempt).values(key=f"zone-{sent}", failures=0.0, last_at=sent))
        mine = sign_in_attempt.c.key == f"zone-{sent}"
        [stored] = conn.execute(select(last).where(mine)).scalars()
        newest = conn.execute(select(func.max(last)).where(mine)).scalar_one()
        found = conn.execute(select(func.count()).where(mine, last >= sent, last == NOON)).scalar_one()
    assert stored.isoformat() == newest.isoformat() == "2026-12-25T12:00:00+00:00"
    assert found == 1


def test_every_time_column_is_of_that_type() -> None:
    others = [
        str(column)
        for table in metadata.sorted_tables
        for column in table.columns
        if "TIME" in str(column.type).upper() and column.type is not Timestamp
    ]
    assert others == []
