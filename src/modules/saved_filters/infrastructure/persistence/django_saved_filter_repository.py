from uuid import UUID

from src.modules.saved_filters.application.interfaces.saved_filter_repository import (
    SavedFilterRepository,
)
from src.modules.saved_filters.domain.entities.saved_filter import SavedFilter
from src.modules.saved_filters.infrastructure.persistence.django_saved_filter_model import (
    DjangoSavedFilterModel,
)


class DjangoSavedFilterRepository(SavedFilterRepository):
    def __init__(self, company_id: UUID, user_id: UUID):
        if company_id is None or user_id is None:
            raise ValueError("company_id and user_id are required.")
        self._company_id = company_id
        self._user_id = user_id

    def _queryset(self):
        # Pinned to this company AND this user: filters are personal.
        return DjangoSavedFilterModel.objects.filter(
            company_id=self._company_id, user_id=self._user_id
        )

    @staticmethod
    def _to_entity(model: DjangoSavedFilterModel) -> SavedFilter:
        return SavedFilter(
            scope=model.scope,
            filters=model.filters,
            updated_at=model.updated_at,
        )

    def list_all(self) -> list[SavedFilter]:
        return [self._to_entity(model) for model in self._queryset()]

    def get(self, scope: str) -> SavedFilter | None:
        model = self._queryset().filter(scope=scope).first()
        return self._to_entity(model) if model else None

    def count(self) -> int:
        return self._queryset().count()

    def save(self, saved_filter: SavedFilter) -> SavedFilter:
        model, _ = DjangoSavedFilterModel.objects.update_or_create(
            user_id=self._user_id,
            scope=saved_filter.scope,
            defaults={
                "company_id": self._company_id,
                "filters": saved_filter.filters,
            },
        )
        return self._to_entity(model)

    def delete(self, scope: str) -> None:
        self._queryset().filter(scope=scope).delete()
