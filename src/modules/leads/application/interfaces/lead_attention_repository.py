from abc import ABC, abstractmethod
from datetime import datetime
from typing import Iterable, Sequence
from uuid import UUID

from src.modules.leads.application.dto.lead_attention import DueLead


class LeadAttentionRepository(ABC):
    """Stored "no follow-up" deadline of each lead (``next_action_due_at``)."""

    @abstractmethod
    def recompute(self, lead_ids: Iterable[UUID]) -> int:
        """Recompute the deadline of the given leads. Returns rows changed."""

    @abstractmethod
    def recompute_all(self) -> int:
        """Recompute every open lead of the company. Returns rows changed."""

    @abstractmethod
    def get_due(self, as_of: datetime, limit: int = 500) -> list[DueLead]:
        """Open leads whose deadline passed and was not notified yet."""

    @abstractmethod
    def mark_notified(self, items: Sequence[tuple[UUID, datetime]]) -> int:
        """Record (lead_id, due_at) pairs as notified (compare-and-set)."""

    @abstractmethod
    def mark_overdue_as_notified(self, as_of: datetime) -> int:
        """Backfill silencer: treat every deadline <= as_of as already notified."""
