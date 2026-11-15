"""Consistent UTC datetime helpers and timezone-aware SQLAlchemy TypeDecorator."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import DateTime
from sqlalchemy.types import TypeDecorator


def utc_now() -> datetime:
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def parse_utc_datetime(value: datetime | str | None) -> datetime | None:
    """Parse a datetime or timestamp string into a timezone-aware UTC datetime."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        if raw.endswith(" UTC"):
            raw = raw[:-4].strip() + "+00:00"
        elif raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    raise TypeError(f"Unsupported timestamp value type: {type(value)!r}")


def format_utc_iso(value: datetime | str | None) -> str | None:
    """Format a datetime or timestamp string as canonical ISO-8601 UTC (trailing Z)."""
    dt = parse_utc_datetime(value)
    if dt is None:
        return None
    return dt.isoformat().replace("+00:00", "Z")


def format_utc_display(value: datetime | str | None) -> str | None:
    """Format a datetime or timestamp string as 'YYYY-MM-DD HH:MM:SS UTC'."""
    dt = parse_utc_datetime(value)
    if dt is None:
        return None
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")


class UTCDateTime(TypeDecorator):
    """Timezone-aware DateTime column that normalizes to UTC on both PostgreSQL and SQLite."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Any) -> datetime | None:
        if value is None:
            return None
        return parse_utc_datetime(value)

    def process_result_value(self, value: Any, dialect: Any) -> datetime | None:
        if value is None:
            return None
        return parse_utc_datetime(value)
