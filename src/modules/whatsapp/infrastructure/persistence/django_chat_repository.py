from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q
from django.utils import timezone

from src.modules.whatsapp.application.dto.inbox_dto import (
    BulkCandidate,
    BulkSelection,
    InboxFilters,
    InboxItem,
    InboxPage,
    InboxQuery,
)
from src.modules.whatsapp.application.interfaces.chat_repository import (
    ChatAlreadyExistsError,
    WhatsappChatRepository,
)
from src.modules.whatsapp.application.interfaces.keyword_provider import (
    KEYWORD_NOT_RESOLVED,
)
from src.modules.whatsapp.domain.entities.whatsapp_chat import (
    ChatState,
    WhatsappChat,
)
from src.modules.whatsapp.infrastructure.persistence.django_whatsapp_models import (
    DjangoWhatsappChatModel,
)


def _within_dates(queryset, date_from: date | None, date_to: date | None):
    """Inclusive calendar days on first_message_at, in the current time zone.
    An empty end leaves the range open on that side."""
    if date_from is not None:
        start = timezone.make_aware(datetime.combine(date_from, time.min))
        queryset = queryset.filter(first_message_at__gte=start)
    if date_to is not None:
        end = timezone.make_aware(datetime.combine(date_to + timedelta(days=1), time.min))
        queryset = queryset.filter(first_message_at__lt=end)
    return queryset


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

    # ----------------------------------------------------------- inbox (Part 3)

    def get(self, chat_id: UUID) -> WhatsappChat | None:
        model = self._queryset().filter(id=chat_id).first()
        return self._to_domain(model) if model else None

    def get_for_update(self, chat_id: UUID) -> WhatsappChat | None:
        model = self._queryset().select_for_update().filter(id=chat_id).first()
        return self._to_domain(model) if model else None

    def get_item(self, chat_id: UUID) -> InboxItem | None:
        model = (
            self._queryset()
            .select_related("lead", "reviewed_by")
            .filter(id=chat_id)
            .first()
        )
        return self._to_item(model) if model else None

    def save(self, chat: WhatsappChat) -> WhatsappChat:
        # Review fields only: the sync-owned columns are never overwritten.
        rows = self._queryset().filter(id=chat.id).update(
            state=chat.state.value,
            reject_reason=chat.reject_reason,
            reject_note=chat.reject_note,
            matched_record_type=chat.matched_record_type,
            matched_record_id=chat.matched_record_id,
            lead_id=chat.lead_id,
            reviewed_by_id=chat.reviewed_by_id,
            reviewed_at=chat.reviewed_at,
            batch_id=chat.batch_id,
            updated_at=timezone.now(),
        )
        if rows != 1:
            raise ValueError("Chat not found.")
        return self.get(chat.id)

    def list_inbox(self, query: InboxQuery) -> InboxPage:
        queryset = self._apply_filters(self._queryset(), query.filters)
        total = queryset.count()
        start = (query.page - 1) * query.page_size
        models = (
            queryset.select_related("lead", "reviewed_by")
            .order_by(F("first_message_at").desc(nulls_last=True), "id")[
                start : start + query.page_size
            ]
        )
        return InboxPage(
            items=[self._to_item(model) for model in models],
            page=query.page,
            page_size=query.page_size,
            total=total,
        )

    def counts_by_state(
        self,
        date_from: date | None = None,
        date_to: date | None = None,
        conversation_ids: Sequence[str] | None = None,
    ) -> dict[ChatState, int]:
        queryset = _within_dates(self._queryset(), date_from, date_to)
        if conversation_ids is not None:
            queryset = queryset.filter(conversation_id__in=list(conversation_ids))
        rows = queryset.values("state").annotate(total=Count("id"))
        counts = {state: 0 for state in ChatState}
        for row in rows:
            counts[ChatState(row["state"])] = row["total"]
        return counts

    def select_for_bulk(self, selection: BulkSelection) -> list[BulkCandidate]:
        if selection.select_all_matching:
            # Always PENDING, whatever the filters say.
            filters = InboxFilters(
                state=ChatState.PENDING,
                search=selection.filters.search,
                date_from=selection.filters.date_from,
                date_to=selection.filters.date_to,
                possible_duplicate=selection.filters.possible_duplicate,
                # Without these a bulk action would touch chats the user
                # cannot see under the keyword they picked.
                keyword=selection.filters.keyword,
                conversation_ids=selection.filters.conversation_ids,
            )
            queryset = self._apply_filters(self._queryset(), filters)
            if selection.excluded_ids:
                queryset = queryset.exclude(id__in=list(selection.excluded_ids))
        else:
            queryset = self._queryset().filter(id__in=list(selection.ids))
        rows = queryset.order_by(
            F("first_message_at").asc(nulls_last=True), "id"
        ).values_list("id", "state", "matched_record_type")
        return [
            BulkCandidate(id=row[0], state=ChatState(row[1]), matched_record_type=row[2])
            for row in rows
        ]

    def list_by_batch(self, batch_id: UUID, state: ChatState) -> list[WhatsappChat]:
        models = (
            self._queryset()
            .select_for_update()
            .filter(batch_id=batch_id, state=state.value)
            .order_by(F("first_message_at").asc(nulls_last=True), "id")
        )
        return [self._to_domain(model) for model in models]

    @staticmethod
    def _apply_filters(queryset, filters: InboxFilters):
        if filters.state is not None:
            queryset = queryset.filter(state=filters.state.value)
        search = filters.search.strip()
        if search:
            queryset = queryset.filter(
                Q(phone_e164__icontains=search)
                | Q(temp_name__icontains=search)
                | Q(first_message__icontains=search)
            )
        queryset = _within_dates(queryset, filters.date_from, filters.date_to)
        if filters.possible_duplicate:
            queryset = queryset.filter(matched_record_type="lead")
        if filters.conversation_ids is not None:
            queryset = queryset.filter(
                conversation_id__in=list(filters.conversation_ids)
            )
        elif filters.keyword.strip():
            # A keyword that was never resolved must not silently match every
            # chat (a bulk "select all matching" would then act on all of them).
            raise ValueError(KEYWORD_NOT_RESOLVED)
        return queryset

    @classmethod
    def _to_item(cls, model: DjangoWhatsappChatModel) -> InboxItem:
        return InboxItem(
            chat=cls._to_domain(model),
            lead_name=model.lead.name if model.lead_id else None,
            reviewed_by_name=model.reviewed_by.name if model.reviewed_by_id else None,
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
