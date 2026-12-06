from uuid import UUID

from src.modules.whatsapp.application.dto.inbox_dto import InboxFilters
from src.modules.whatsapp.application.services.keyword_filter import (
    KeywordFilterResolver,
)
from src.modules.whatsapp.infrastructure.provider.faigen_access import (
    company_may_use_keywords,
)

KEYWORD_NOT_AVAILABLE = "The keyword filter is not available for your company."


class KeywordNotAvailableError(ValueError):
    """A 400 through failure(): the message is not a 404 / 409 one."""

    def __init__(self):
        super().__init__(KEYWORD_NOT_AVAILABLE)


class CompanyKeywordGate:
    """Refuses a keyword filter from a company that may not use the faigen key.

    FAIGEN_COMPANY_ID set: any other company is refused BEFORE anything is
    loaded or called, so a hand-typed ?keyword=nri cannot be used. A request
    without a keyword always passes. Same ``apply`` as the resolver it wraps.
    """

    def __init__(self, resolver: KeywordFilterResolver, company_id: UUID):
        self.resolver = resolver
        self.company_id = company_id

    def apply(self, filters: InboxFilters) -> InboxFilters:
        if filters.keyword.strip() and not company_may_use_keywords(self.company_id):
            raise KeywordNotAvailableError()
        return self.resolver.apply(filters)
