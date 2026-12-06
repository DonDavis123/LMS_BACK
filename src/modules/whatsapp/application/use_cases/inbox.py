"""Read side of the WhatsApp inbox (Part 3)."""

from uuid import UUID

from src.modules.whatsapp.application.dto.inbox_dto import (
    RECORD_TYPES,
    InboxItem,
    InboxQuery,
    InboxRowDTO,
)
from src.modules.whatsapp.application.interfaces.chat_repository import (
    WhatsappChatRepository,
)
from src.modules.whatsapp.application.interfaces.record_name_lookup import (
    RecordNameLookup,
)
from src.modules.whatsapp.application.use_cases.chat_errors import CHAT_NOT_FOUND
from src.modules.whatsapp.domain.entities.whatsapp_chat import ChatState


def counts_to_dict(counts: dict[ChatState, int]) -> dict[str, int]:
    return {state.value.lower(): counts.get(state, 0) for state in ChatState}


class InboxRowBuilder:
    """Turns stored chats into rows, resolving matched-record names in at
    most one query per record type for the whole page."""

    def __init__(self, name_lookup: RecordNameLookup):
        self.name_lookup = name_lookup

    def build(self, items: list[InboxItem]) -> list[InboxRowDTO]:
        refs = [
            (item.chat.matched_record_type, item.chat.matched_record_id)
            for item in items
            if item.chat.matched_record_type in RECORD_TYPES
            and item.chat.matched_record_id is not None
        ]
        names = self.name_lookup.names(refs) if refs else {}
        return [self._row(item, names) for item in items]

    @staticmethod
    def _row(item: InboxItem, names: dict) -> InboxRowDTO:
        chat = item.chat
        matched = None
        if chat.matched_record_type in RECORD_TYPES and chat.matched_record_id is not None:
            matched = {
                "type": chat.matched_record_type,
                "id": chat.matched_record_id,
                "name": names.get((chat.matched_record_type, chat.matched_record_id)),
            }
        return InboxRowDTO(
            id=chat.id,
            phone=chat.phone_e164,
            first_message=chat.first_message,
            first_message_at=chat.first_message_at,
            last_message=chat.last_message,
            last_message_at=chat.last_message_at,
            temp_name=chat.temp_name,
            number=chat.number,
            state=chat.state.value.lower(),
            possible_duplicate=chat.matched_record_type == "lead",
            matched_record=matched,
            lead=(
                {"id": chat.lead_id, "name": item.lead_name}
                if chat.lead_id is not None
                else None
            ),
            reject_reason=chat.reject_reason,
            reject_note=chat.reject_note,
            reviewed_by=(
                {"id": chat.reviewed_by_id, "name": item.reviewed_by_name}
                if chat.reviewed_by_id is not None
                else None
            ),
            reviewed_at=chat.reviewed_at,
            batch_id=chat.batch_id,
        )


class ListInboxUseCase:
    def __init__(self, chat_repository: WhatsappChatRepository, row_builder: InboxRowBuilder):
        self.chat_repository = chat_repository
        self.row_builder = row_builder

    def execute(self, query: InboxQuery) -> dict:
        page = self.chat_repository.list_inbox(query)
        return {
            "results": self.row_builder.build(page.items),
            "pagination": {
                "page": page.page,
                "page_size": page.page_size,
                "total": page.total,
                "total_pages": page.total_pages,
            },
            # Tab counts follow the date range and the keyword so they match
            # the list; the sidebar badge (InboxSummaryUseCase) stays unfiltered.
            "counts": counts_to_dict(
                self.chat_repository.counts_by_state(
                    date_from=query.filters.date_from,
                    date_to=query.filters.date_to,
                    conversation_ids=query.filters.conversation_ids,
                )
            ),
        }


class InboxSummaryUseCase:
    def __init__(self, chat_repository: WhatsappChatRepository):
        self.chat_repository = chat_repository

    def execute(self) -> dict[str, int]:
        return counts_to_dict(self.chat_repository.counts_by_state())


class GetInboxChatUseCase:
    def __init__(self, chat_repository: WhatsappChatRepository, row_builder: InboxRowBuilder):
        self.chat_repository = chat_repository
        self.row_builder = row_builder

    def execute(self, chat_id: UUID) -> InboxRowDTO:
        item = self.chat_repository.get_item(chat_id)
        if item is None:
            raise ValueError(CHAT_NOT_FOUND)
        return self.row_builder.build([item])[0]
