from abc import ABC, abstractmethod
from datetime import datetime
from typing import Iterable, Sequence
from uuid import UUID

from src.modules.leads.application.dto.lead_attention import DueLead


class LeadAttentionRepository(ABC):
    """Stored "no follow-up" deadline of each lead (``next_action_due_at``)."""

    @abstractmethod
    def recompute(self, lead_ids: Iterable[UUID]) -> list[UUID]:
        """Recompute the given leads. Returns ids whose stored deadline changed."""

    @abstractmethod
    def recompute_all(self) -> list[UUID]:
        """Recompute every non-deleted, non-converted lead of the company."""

    @abstractmethod
    def recompute_for_statuses(self, statuses: Sequence[str]) -> list[UUID]:
        """Recompute the leads whose status matches (case-insensitive)."""

    @abstractmethod
    def get_due(self, as_of: datetime, limit: int = 500) -> list[DueLead]:
        """Open leads whose deadline passed and was not notified yet."""

    @abstractmethod
    def mark_notified(self, items: Sequence[tuple[UUID, datetime]]) -> int:
        """Record (lead_id, due_at) pairs as notified (compare-and-set)."""

    @abstractmethod
    def mark_overdue_as_notified(
        self, as_of: datetime, lead_ids: Iterable[UUID] | None = None
    ) -> int:
        """Treat every deadline <= as_of as already notified (optionally only lead_ids)."""
