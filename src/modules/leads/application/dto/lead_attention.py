from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class DueLead:
    lead_id: UUID
    owner_id: UUID
    name: str
    due_at: datetime
