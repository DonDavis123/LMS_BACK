"""Turns the keyword of an inbox filter into the conversation ids that carry it.

Framework-free: the connection, the key cipher and the lookup are injected.
"""

import dataclasses
from collections.abc import Callable

from src.modules.whatsapp.application.dto.inbox_dto import InboxFilters
from src.modules.whatsapp.application.interfaces.connection_repository import (
    WhatsappConnectionRepository,
)
from src.modules.whatsapp.application.interfaces.key_cipher import ApiKeyCipher
from src.modules.whatsapp.application.interfaces.keyword_provider import (
    ConversationKeywordLookup,
)
from src.modules.whatsapp.application.use_cases._common import NOT_SET_UP


class KeywordFilterResolver:
    def __init__(
        self,
        connection_repository: WhatsappConnectionRepository,
        cipher_factory: Callable[[], ApiKeyCipher],
        lookup: ConversationKeywordLookup,
    ):
        self.connection_repository = connection_repository
        self.cipher_factory = cipher_factory
        self.lookup = lookup

    def apply(self, filters: InboxFilters) -> InboxFilters:
        """The filters with ``conversation_ids`` set for their keyword.

        No keyword: the filters come back unchanged and nothing is called.
        Raises ValueError(NOT_SET_UP) without a usable connection, and lets
        ProviderError / the cipher errors through: a failed lookup must never
        turn into a partial or an unfiltered list.
        """
        keyword = filters.keyword.strip()
        if not keyword:
            return filters

        connection = self.connection_repository.get()
        if (
            connection is None
            or not connection.api_key_encrypted
            or not connection.provider_base_url
        ):
            raise ValueError(NOT_SET_UP)

        # The plain key lives only in this local variable.
        plain_key = self.cipher_factory().decrypt(connection.api_key_encrypted)
        try:
            ids = self.lookup.conversation_ids_for_keyword(
                connection.provider_base_url, plain_key, keyword
            )
        finally:
            del plain_key
        return dataclasses.replace(
            filters, keyword=keyword, conversation_ids=tuple(sorted(ids))
        )
