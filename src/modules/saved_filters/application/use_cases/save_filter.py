from src.modules.saved_filters.application.interfaces.saved_filter_repository import (
    SavedFilterRepository,
)
from src.modules.saved_filters.domain.entities.saved_filter import (
    MAX_SCOPES_PER_USER,
    SavedFilter,
)


class SaveFilterUseCase:
    def __init__(self, saved_filter_repository: SavedFilterRepository):
        self.saved_filter_repository = saved_filter_repository

    def execute(self, scope: str, filters: dict) -> SavedFilter:
        saved_filter = SavedFilter.create(scope, filters)

        is_new = self.saved_filter_repository.get(saved_filter.scope) is None
        if is_new and self.saved_filter_repository.count() >= MAX_SCOPES_PER_USER:
            raise ValueError("Too many saved filter screens.")

        return self.saved_filter_repository.save(saved_filter)
