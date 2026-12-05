from dataclasses import dataclass
from uuid import UUID


@dataclass
class BulkVerifyTasksDTO:
    task_ids: list[UUID]
    note: str | None = None
