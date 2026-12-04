from django.utils import timezone

from src.modules.leads.infrastructure.persistence.django_lead_attention_repository import (
    DjangoLeadAttentionRepository,
)


def sync_lead_attention_for_status(company_id, status_value: str) -> None:
    """Re-evaluate the leads of a status after its "stops alerts" flag changed.

    Overdue leads are marked as notified so un-flagging a status never fires a
    flood of alerts at once.
    """
    repo = DjangoLeadAttentionRepository(company_id=company_id)
    ids = repo.recompute_for_statuses([status_value])
    repo.mark_overdue_as_notified(timezone.now(), ids)
