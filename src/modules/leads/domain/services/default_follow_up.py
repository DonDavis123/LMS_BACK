"""The follow-up date a lead gets when nobody chose one.

Used where a status is set without a person picking a date: CSV imports and
leads created with a status already chosen. A person changing a status in the
app is asked for a date instead (see the "requires due date" status setting).

Pure Python (no Django).
"""

from datetime import datetime, timedelta, timezone

DEFAULT_FOLLOW_UP_DAYS = 3


def default_follow_up_due_at(now: datetime | None = None) -> datetime:
    """``DEFAULT_FOLLOW_UP_DAYS`` days from ``now`` (UTC when not given)."""
    base = now or datetime.now(timezone.utc)
    return base + timedelta(days=DEFAULT_FOLLOW_UP_DAYS)
