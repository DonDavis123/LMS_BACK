from abc import ABC, abstractmethod

from src.modules.saved_filters.domain.entities.saved_filter import SavedFilter


class SavedFilterRepository(ABC):
    """Saved filters of ONE user of ONE company (the implementation is scoped to them)."""

    @abstractmethod
    def list_all(self) -> list[SavedFilter]:
        ...

    @abstractmethod
    def get(self, scope: str) -> SavedFilter | None:
        ...

    @abstractmethod
    def count(self) -> int:
        ...

    @abstractmethod
    def save(self, saved_filter: SavedFilter) -> SavedFilter:
        """Create the scope's filters or replace the existing ones."""

    @abstractmethod
    def delete(self, scope: str) -> None:
        ...
