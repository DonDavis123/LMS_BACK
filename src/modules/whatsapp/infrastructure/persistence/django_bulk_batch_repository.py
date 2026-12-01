from datetime import datetime
from uuid import UUID

from src.modules.whatsapp.application.dto.inbox_dto import BulkBatch
from src.modules.whatsapp.application.interfaces.bulk_batch_repository import (
    WhatsappBulkBatchRepository,
)
from src.modules.whatsapp.infrastructure.persistence.django_whatsapp_models import (
    DjangoWhatsappBulkBatchModel,
)


class DjangoWhatsappBulkBatchRepository(WhatsappBulkBatchRepository):
    def __init__(self, *, company_id: UUID):
        if company_id is None:
            raise ValueError("company_id is required.")
        self._company_id = company_id

    def _queryset(self):
        # Every query is pinned to this company: that is the tenant boundary.
        return DjangoWhatsappBulkBatchModel.objects.filter(company_id=self._company_id)

    def create(self, *, actor_id: UUID, action: str, filter_snapshot: dict) -> BulkBatch:
        model = DjangoWhatsappBulkBatchModel.objects.create(
            # Always the repository's own company.
            company_id=self._company_id,
            actor_id=actor_id,
            action=action,
            filter_snapshot=filter_snapshot,
            counts={},
        )
        return self._to_domain(model)

    def get_for_update(self, batch_id: UUID) -> BulkBatch | None:
        model = self._queryset().select_for_update().filter(id=batch_id).first()
        return self._to_domain(model) if model else None

    def set_counts(self, batch_id: UUID, counts: dict) -> None:
        self._queryset().filter(id=batch_id).update(counts=counts)

    def mark_undone(self, batch_id: UUID, at: datetime) -> None:
        self._queryset().filter(id=batch_id).update(undone_at=at)

    @staticmethod
    def _to_domain(model: DjangoWhatsappBulkBatchModel) -> BulkBatch:
        return BulkBatch(
            id=model.id,
            action=model.action,
            actor_id=model.actor_id,
            created_at=model.created_at,
            filter_snapshot=model.filter_snapshot or {},
            counts=model.counts or {},
            undone_at=model.undone_at,
        )
