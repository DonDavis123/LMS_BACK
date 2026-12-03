from src.modules.saved_filters.application.interfaces.saved_filter_repository import (
    SavedFilterRepository,
)
from src.modules.saved_filters.domain.entities.saved_filter import (
    SavedFilter,
    normalize_scope,
)


class GetSavedFiltersUseCase:
    def __init__(self, saved_filter_repository: SavedFilterRepository):
        self.saved_filter_repository = saved_filter_repository

    def execute_all(self) -> list[SavedFilter]:
        return self.saved_filter_repository.list_all()

    def execute_one(self, scope: str) -> SavedFilter | None:
        return self.saved_filter_repository.get(normalize_scope(scope))
