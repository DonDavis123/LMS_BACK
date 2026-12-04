from datetime import datetime

from django.utils import timezone

from src.modules.leads.application.interfaces.lead_attention_repository import (
    LeadAttentionRepository,
)


class ReconcileLeadAttentionUseCase:
    """Recomputes every lead's no-action deadline (backfill and daily safety net)."""

    def __init__(self, lead_attention_repository: LeadAttentionRepository):
        self.lead_attention_repository = lead_attention_repository

    def execute(self, silence_existing: bool = False, as_of: datetime | None = None) -> int:
        ids = self.lead_attention_repository.recompute_all()
        if silence_existing:
            self.lead_attention_repository.mark_overdue_as_notified(as_of or timezone.now())
        return len(ids)
