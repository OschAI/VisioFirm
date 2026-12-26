"""Calendar days in a person's time zone.

Times are stored in UTC, and a day is a person's own: it starts at their local
midnight and lasts 23, 24 or 25 hours. Everything that counts or filters by day
names its zone (an IANA name such as ``Europe/Paris``; UTC when left out) and
goes through here, or through :mod:`visiofirm.db.days` to group rows in SQL.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from zoneinfo import ZoneInfo

from visiofirm.errors import ValidationFailed

TZ_HELP = "IANA time zone the days are in, such as Europe/Paris; UTC when omitted."


def zone(name: str | None) -> tzinfo:
    """The time zone of that IANA name; UTC when none is given."""
    if not name or name == "UTC":
        return UTC
    try:
        return ZoneInfo(name)
    except (OSError, ValueError, KeyError):  # unknown names, and names that are paths
        raise ValidationFailed(
            "Unknown time zone; use an IANA name such as Europe/Paris", tz=name[:80]
        ) from None


def today(tz: tzinfo) -> date:
    return datetime.now(tz).date()


def day_start(day: date, tz: tzinfo) -> datetime:
    """The moment ``day`` begins in ``tz``, in UTC."""
    return datetime.combine(day, time.min, tzinfo=tz).astimezone(UTC)


@dataclass(frozen=True, slots=True)
class Period:
    """The days from ``first`` to ``last``, both in it, as they are in ``tz``."""

    first: date
    last: date
    tz: tzinfo

    @property
    def start(self) -> datetime:
        return day_start(self.first, self.tz)

    @property
    def end(self) -> datetime:
        """The moment after the last day."""
        return day_start(self.last + timedelta(days=1), self.tz)

    def days(self) -> list[date]:
        return [self.first + timedelta(days=n) for n in range((self.last - self.first).days + 1)]
