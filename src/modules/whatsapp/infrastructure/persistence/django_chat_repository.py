from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from django.db import IntegrityError, transaction
from django.utils import timezone

from src.modules.whatsapp.application.interfaces.chat_repository import (
    ChatAlreadyExistsError,
    WhatsappChatRepository,
)
from src.modules.whatsapp.domain.entities.whatsapp_chat import (
    ChatState,
    WhatsappChat,
)
from src.modules.whatsapp.infrastructure.persistence.django_whatsapp_models import (
    DjangoWhatsappChatModel,
)


class DjangoWhatsappChatRepository(WhatsappChatRepository):
    def __init__(self, *, company_id: UUID):
        if company_id is None:
            raise ValueError("company_id is required.")
        self._company_id = company_id

    def _queryset(self):
        # Every query is pinned to this company: that is the tenant boundary.
        return DjangoWhatsappChatModel.objects.filter(company_id=self._company_id)

    def get_by_conversation_ids(
        self, conversation_ids: Sequence[str]
    ) -> dict[str, WhatsappChat]:
        ids = list(conversation_ids)
        if not ids:
            return {}
        return {
            model.conversation_id: self._to_domain(model)
            for model in self._queryset().filter(conversation_id__in=ids)
        }

    def add(self, chat: WhatsappChat, connection_id: UUID) -> WhatsappChat:
        try:
            # A savepoint, so a duplicate-conversation clash does not poison
            # the caller's transaction.
            with transaction.atomic():
                model = DjangoWhatsappChatModel.objects.create(
                    # Always the repository's company and the given
                    # connection, never the entity's.
                    company_id=self._company_id,
                    connection_id=connection_id,
                    conversation_id=chat.conversation_id,
                    phone_e164=chat.phone_e164,
                    first_message=chat.first_message,
                    first_message_at=chat.first_message_at,
                    last_message=chat.last_message,
                    last_message_at=chat.last_message_at,
                    temp_name=chat.temp_name,
                    number=chat.number,
                    state=chat.state.value,
                    matched_record_type=chat.matched_record_type,
                    matched_record_id=chat.matched_record_id,
                )
        except IntegrityError:
            if self._queryset().filter(conversation_id=chat.conversation_id).exists():
                raise ChatAlreadyExistsError() from None
            raise
        return self._to_domain(model)

    def update_last_message(
        self, chat_id: UUID, last_message: str, last_message_at: datetime | None
    ) -> None:
        self._queryset().filter(id=chat_id).update(
            last_message=last_message,
            last_message_at=last_message_at,
            updated_at=timezone.now(),
        )

    @staticmethod
    def _to_domain(model: DjangoWhatsappChatModel) -> WhatsappChat:
        return WhatsappChat(
            id=model.id,
            company_id=model.company_id,
            connection_id=model.connection_id,
            conversation_id=model.conversation_id,
            phone_e164=model.phone_e164,
            first_message=model.first_message,
            first_message_at=model.first_message_at,
            last_message=model.last_message,
            last_message_at=model.last_message_at,
            temp_name=model.temp_name,
            number=model.number,
            state=ChatState(model.state),
            reject_reason=model.reject_reason,
            reject_note=model.reject_note,
            matched_record_type=model.matched_record_type,
            matched_record_id=model.matched_record_id,
            lead_id=model.lead_id,
            reviewed_by_id=model.reviewed_by_id,
            reviewed_at=model.reviewed_at,
            batch_id=model.batch_id,
            created_at=model.created_at,
            updated_at=model.updated_at,
        )
