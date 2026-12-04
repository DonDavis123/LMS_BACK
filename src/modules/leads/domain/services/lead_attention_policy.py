"""When should an open lead alert its owner for having no follow-up?

Pure Python (no Django): the repository gathers the facts, this decides.
The result is stored on the lead as ``next_action_due_at``; ``None`` means
the lead never alerts.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Sequence

# Statuses where chasing the lead no longer makes sense. Compared after
# strip + casefold because statuses are company-defined free text.
EXCLUDED_STATUSES = frozenset({"junk lead", "lost lead", "not qualified", "closed"})


@dataclass(frozen=True)
class LeadAttentionInput:
    created_at: datetime
    lead_status: str | None
    is_deleted: bool
    is_converted: bool
    # Due dates of open (not Completed), non-deleted tasks. Tasks without a
    # due date are filtered out by the caller: they give no deadline.
    open_task_due_dates: Sequence[date]
    # Start times of non-deleted calls that are Planned or Missed.
    pending_call_times: Sequence[datetime]
    # Any Completed call or Completed task.
    has_completed_action: bool


def compute_next_action_due_at(
    data: LeadAttentionInput,
    *,
    tz: tzinfo,
    default_hours: int = 24,
    task_notify_hour: int = 9,
) -> datetime | None:
    if data.is_deleted or data.is_converted:
        return None
    status = (data.lead_status or "").strip().casefold()
    if status in EXCLUDED_STATUSES:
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

    if candidates:
        # The longest date wins: the owner is not nagged while a later
        # follow-up is still planned.
        return max(candidates)
    if data.has_completed_action:
        return None
    return data.created_at + timedelta(hours=default_hours)
