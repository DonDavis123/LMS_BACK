from abc import ABC, abstractmethod
from collections.abc import Iterable
from uuid import UUID


class RecordNameLookup(ABC):
    """Names of leads / contacts / accounts of ONE company, in one query per
    record type."""

    @abstractmethod
    def names(self, refs: Iterable[tuple[str, UUID]]) -> dict[tuple[str, UUID], str]:
        """``refs`` are (record_type, record_id); unknown ones are left out."""
