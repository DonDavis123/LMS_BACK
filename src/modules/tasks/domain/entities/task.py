from dataclasses import dataclass
from datetime import date, datetime, timezone
from uuid import UUID, uuid4

from ..enums.task_priority import TaskPriority
from ..enums.task_status import TaskStatus


@dataclass
class Task:
    id: UUID
    subject: str
    due_date: date | None
    priority: TaskPriority
    owner_id: UUID
    reminder_at: datetime | None
    lead_id: UUID | None
    contact_id: UUID | None
    account_id: UUID | None
    status: TaskStatus
    description: str | None
    created_by_id: UUID
    created_at: datetime
    updated_at: datetime
    is_deleted: bool
    assigned_to_id: UUID | None = None
    completed_at: datetime | None = None
    completed_by_id: UUID | None = None
    verified_at: datetime | None = None
    verified_by_id: UUID | None = None
    verification_note: str | None = None

    @property
    def is_verified(self) -> bool:
        """True once an admin has verified (closed) the completed task."""
        return self.verified_at is not None

    @property
    def verification_status(self) -> str:
        """``Not Completed`` / ``Pending`` (awaiting verification) / ``Verified``."""
        if self.status != TaskStatus.COMPLETED:
            return "Not Completed"
        return "Verified" if self.is_verified else "Pending"

    def mark_completed(self, by_id: UUID) -> None:
        """Record who completed the task and when.

        Call it when the task transitions into ``Completed``.
        """
        if self.status != TaskStatus.COMPLETED:
            raise ValueError("Only a completed task can be marked as completed.")

        self.completed_at = datetime.now(timezone.utc)
        self.completed_by_id = by_id

    def clear_completion(self) -> None:
        """Forget the completion (and any verification) when leaving Completed."""
        self.completed_at = None
        self.completed_by_id = None
        self._clear_verification()

    def verify(self, by_id: UUID, note: str | None = None) -> None:
        if self.is_deleted:
            raise ValueError("Deleted Task cannot be verified.")

        if self.status != TaskStatus.COMPLETED:
            raise ValueError("Only a completed task can be verified.")

        if self.is_verified:
            raise ValueError("Task is already verified.")

        self.verified_at = datetime.now(timezone.utc)
        self.verified_by_id = by_id
        self.verification_note = note

    def reopen_verified(
        self,
        new_status: TaskStatus = TaskStatus.IN_PROGRESS,
    ) -> None:
        if not self.is_verified:
            raise ValueError("Only a verified task can be reopened.")

        if new_status == TaskStatus.COMPLETED:
            raise ValueError("A reopened task cannot be Completed.")

        self.status = new_status
        self.clear_completion()

    def _clear_verification(self) -> None:
        self.verified_at = None
        self.verified_by_id = None
        self.verification_note = None

    def soft_delete(self) -> None:
        if self.is_deleted:
            raise ValueError("Task is already deleted.")

        self.is_deleted = True

    @classmethod
    def create(
        cls,
        subject: str,
        owner_id: UUID,
        created_by_id: UUID,
        due_date: date | None = None,
        priority: TaskPriority = TaskPriority.NORMAL,
        reminder_at: datetime | None = None,
        lead_id: UUID | None = None,
        contact_id: UUID | None = None,
        account_id: UUID | None = None,
        status: TaskStatus = TaskStatus.NOT_STARTED,
        description: str | None = None,
        assigned_to_id: UUID | None = None,
    ) -> "Task":
        now = datetime.utcnow()

        return cls(
            id=uuid4(),
            subject=subject,
            due_date=due_date,
            priority=priority,
            owner_id=owner_id,
            reminder_at=reminder_at,
            lead_id=lead_id,
            contact_id=contact_id,
            account_id=account_id,
            status=status,
            description=description,
            created_by_id=created_by_id,
            created_at=now,
            updated_at=now,
            is_deleted=False,
            assigned_to_id=assigned_to_id,
        )
