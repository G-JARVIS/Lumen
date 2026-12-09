"""Per-user calendar-day helpers shared by services (alert cap, daily analytics).

Stored timestamps are UTC. A user's "day" is their local calendar day in ``users.timezone``.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from lumen_api.domain.entities import DEFAULT_USER_TIMEZONE

logger = logging.getLogger(__name__)


def resolve_timezone(name: str | None) -> tzinfo:
    """IANA name → tzinfo; unknown or missing names fall back to DEFAULT_USER_TIMEZONE."""
    try:
        return ZoneInfo(name or DEFAULT_USER_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        logger.warning("Unknown timezone %r; using %s.", name, DEFAULT_USER_TIMEZONE)
        return ZoneInfo(DEFAULT_USER_TIMEZONE)


def as_utc(dt: datetime) -> datetime:
    """Naive datetimes (e.g. read back from SQLite) are treated as UTC."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def local_date(dt: datetime, tz: tzinfo) -> date:
    """The calendar day of ``dt`` in ``tz``."""
    return as_utc(dt).astimezone(tz).date()


def local_days_window_utc(first_day: date, last_day: date, tz: tzinfo) -> tuple[datetime, datetime]:
    """UTC [start, end) covering local days first_day..last_day inclusive (DST-safe)."""
    start = datetime.combine(first_day, time.min, tzinfo=tz)
    end = datetime.combine(last_day + timedelta(days=1), time.min, tzinfo=tz)
    return start.astimezone(UTC), end.astimezone(UTC)


def event_day_window_utc(occurred_at: datetime, tz: tzinfo) -> tuple[datetime, datetime]:
    """Return the UTC [start, end) bounds of occurred_at's calendar day in ``tz``.

    Naive datetimes (e.g. read back from SQLite) are treated as UTC. Bounds are computed from
    local midnights, so DST days of 23/25 hours are handled.
    """
    day = local_date(occurred_at, tz)
    return local_days_window_utc(day, day, tz)
