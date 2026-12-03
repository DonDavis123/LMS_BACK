from src.modules.saved_filters.application.interfaces.saved_filter_repository import (
    SavedFilterRepository,
)
from src.modules.saved_filters.domain.entities.saved_filter import normalize_scope


class ClearFilterUseCase:
    """Forget the saved filters of one screen. Clearing nothing is not an error."""

    def __init__(self, saved_filter_repository: SavedFilterRepository):
        self.saved_filter_repository = saved_filter_repository

    def execute(self, scope: str) -> None:
        self.saved_filter_repository.delete(normalize_scope(scope))
