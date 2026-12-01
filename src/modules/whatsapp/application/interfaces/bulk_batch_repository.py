from abc import ABC, abstractmethod
from datetime import datetime
from uuid import UUID

from src.modules.whatsapp.application.dto.inbox_dto import BulkBatch


class WhatsappBulkBatchRepository(ABC):
    """The bulk batches of ONE company (the implementation is scoped)."""

    @abstractmethod
    def create(self, *, actor_id: UUID, action: str, filter_snapshot: dict) -> BulkBatch:
        ...

    @abstractmethod
    def get_for_update(self, batch_id: UUID) -> BulkBatch | None:
        """None for an unknown id or a batch of another company."""

    @abstractmethod
    def set_counts(self, batch_id: UUID, counts: dict) -> None:
        ...

    @abstractmethod
    def mark_undone(self, batch_id: UUID, at: datetime) -> None:
        ...
