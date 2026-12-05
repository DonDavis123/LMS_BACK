from dataclasses import dataclass
from uuid import UUID

from src.modules.tasks.domain.enums.task_status import TaskStatus


@dataclass
class ReopenTaskDTO:
    task_id: UUID
    status: TaskStatus = TaskStatus.IN_PROGRESS
