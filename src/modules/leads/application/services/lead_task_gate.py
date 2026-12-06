"""Rule: a lead with unfinished or unverified tasks cannot be converted or
closed.

A task "clears" the lead only when it is Completed AND verified by an admin.
Every other active task linked to the lead (Not Started, In Progress,
Deferred, Waiting for Input, or Completed but still awaiting verification)
blocks the lead from being converted or moved to the Closed status.
"""

from __future__ import annotations

from uuid import UUID

from src.modules.leads.domain.entities.lead_status import LeadStatus
from src.modules.leads.domain.entities.option_text import option_text
from src.modules.tasks.application.interfaces.task_repository import TaskRepository


def is_closed_status(status) -> bool:
    return option_text(status).strip().casefold() == LeadStatus.CLOSED.value.casefold()


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def blocking_message(action: str, unfinished: int, awaiting: int) -> str | None:
    """The user-facing reason, or ``None`` when nothing blocks."""
    parts = []
    if unfinished:
        parts.append(f"{_plural(unfinished, 'unfinished task')}")
    if awaiting:
        parts.append(f"{_plural(awaiting, 'completed task')} not yet verified")
    if not parts:
        return None
    return (
        f"This lead cannot be {action} because it has "
        + " and ".join(parts)
        + ". Complete and verify all of its tasks first."
    )


def ensure_tasks_cleared(
    task_repository: TaskRepository | None,
    lead_id: UUID,
    action: str,
) -> None:
    """Raise ``ValueError`` when the lead still has unfinished or unverified
    tasks. ``action`` is ``"converted"`` or ``"closed"``."""
    if task_repository is None:
        return
    unfinished, awaiting = task_repository.count_blocking_for_lead(lead_id)
    message = blocking_message(action, unfinished, awaiting)
    if message:
        raise ValueError(message)
