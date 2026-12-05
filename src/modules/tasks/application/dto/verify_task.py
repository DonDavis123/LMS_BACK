from dataclasses import dataclass
from uuid import UUID


@dataclass
class VerifyTaskDTO:
    task_id: UUID
    note: str | None = None
