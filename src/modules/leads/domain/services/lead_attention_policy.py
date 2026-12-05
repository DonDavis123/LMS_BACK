"""When should an open lead alert its owner for having no follow-up?

Pure Python (no Django): the repository gathers the facts, this decides.
The result is stored on the lead as ``next_action_due_at``; ``None`` means
the lead never alerts.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Sequence

DEFAULT_NO_ACTION_HOURS = 24
# Fallback only, for a company whose Lead Status options are not seeded yet.
# Normally the excluded statuses come from the picklist flag
# ``stops_inactivity_alerts`` (casefolded).
DEFAULT_EXCLUDED_STATUSES = frozenset(
    {"junk lead", "lost lead", "not qualified", "closed"}
)


@dataclass(frozen=True)
class LeadAttentionInput:
    created_at: datetime
    lead_status: str | None
    is_deleted: bool
    is_converted: bool
    # Due dates of open (not Completed), non-deleted tasks. Tasks without a
    # due date are ignored: they give no deadline.
    open_task_due_dates: Sequence[date]
    # Start times of non-deleted calls that are Planned or Missed.
    pending_call_times: Sequence[datetime]
    # Latest action on the lead (completed call / task, email, status change).
    last_action_at: datetime | None
    # Due date chosen with the last status change; None when there is none or
    # a later call / task / email already satisfied it.
    status_follow_up_due_at: datetime | None = None


def compute_next_action_due_at(
    data: LeadAttentionInput,
    *,
    tz: tzinfo,
    excluded_statuses: frozenset[str],
    no_action_hours: int = DEFAULT_NO_ACTION_HOURS,
    stale_days: int | None = None,
    task_notify_hour: int = 9,
) -> datetime | None:
    if data.is_deleted or data.is_converted:
        return None
    status = (data.lead_status or "").strip().casefold()
    if status in excluded_statuses:
        return None

    candidates: list[datetime] = []
    for due_date in data.open_task_due_dates:
        if due_date is None:
            continue
        # The day after the due date, at the notify hour in local time.
        candidates.append(
            datetime.combine(
                due_date + timedelta(days=1), time(task_notify_hour), tzinfo=tz
            )
        )
    for call_time in data.pending_call_times:
        if call_time is None:
            continue
        candidates.append(call_time + timedelta(hours=24))

    if data.status_follow_up_due_at is not None:
        # The date picked with the status change, used as-is.
        candidates.append(data.status_follow_up_due_at)

    if candidates:
        # The earliest date wins: the owner is alerted as soon as the first
        # planned follow-up (task or call) goes unattended.
        return min(candidates)
    if data.last_action_at is not None:
        # Stale alerts are optional (off when stale_days is None).
        if stale_days is None:
            return None
        return data.last_action_at + timedelta(days=stale_days)
    return data.created_at + timedelta(hours=no_action_hours)
