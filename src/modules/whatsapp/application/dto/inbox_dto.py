"""Plain data carried between the inbox views, use cases and repositories."""

from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

from src.modules.whatsapp.domain.entities.whatsapp_chat import ChatState, WhatsappChat

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100

# Lead records a chat can point at (see the contact point directory).
RECORD_TYPES = ("lead", "contact", "account")


@dataclass(frozen=True)
class InboxFilters:
    """Everything the inbox can filter on. ``state`` None = every state."""

    state: ChatState | None = None
    search: str = ""
    date_from: date | None = None
    date_to: date | None = None
    possible_duplicate: bool = False
    # The keyword the user picked. It is resolved to ``conversation_ids`` before
    # the repository runs (see KeywordFilterResolver).
    keyword: str = ""
    # None = no keyword filter. () = the keyword matched nothing, so the list is
    # empty. Never read from a request: only the resolver sets it.
    conversation_ids: tuple[str, ...] | None = None


@dataclass(frozen=True)
class InboxQuery:
    filters: InboxFilters = field(default_factory=InboxFilters)
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE


@dataclass(frozen=True)
class InboxItem:
    """A stored chat plus the names the repository joins in one query."""

    chat: WhatsappChat
    lead_name: str | None = None
    reviewed_by_name: str | None = None


@dataclass(frozen=True)
class InboxPage:
    items: list[InboxItem]
    page: int
    page_size: int
    total: int

    @property
    def total_pages(self) -> int:
        if self.total == 0:
            return 0
        return (self.total + self.page_size - 1) // self.page_size


@dataclass(frozen=True)
class InboxRowDTO:
    id: UUID
    phone: str
    first_message: str
    first_message_at: datetime | None
    last_message: str
    last_message_at: datetime | None
    temp_name: str
    number: int
    state: str
    possible_duplicate: bool
    matched_record: dict | None
    lead: dict | None
    reject_reason: str
    reject_note: str
    reviewed_by: dict | None
    reviewed_at: datetime | None
    batch_id: UUID | None


@dataclass(frozen=True)
class ApproveSettings:
    """What the reviewer chose for an approval. None = use the defaults."""

    name: str | None = None
    owner_id: UUID | None = None
    lead_status: str | None = None
    lead_source: str | None = None


@dataclass(frozen=True)
class BulkSelection:
    """Which chats a bulk action targets. The server resolves it from stored
    rows; ``select_all_matching`` always means PENDING chats only."""

    action: str  # "approve" | "reject"
    ids: tuple[UUID, ...] = ()
    select_all_matching: bool = False
    filters: InboxFilters = field(default_factory=InboxFilters)
    excluded_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True)
class BulkCandidate:
    id: UUID
    state: ChatState
    matched_record_type: str


@dataclass(frozen=True)
class BulkBatch:
    id: UUID
    action: str  # "APPROVE" | "REJECT"
    actor_id: UUID | None
    created_at: datetime
    filter_snapshot: dict
    counts: dict
    undone_at: datetime | None
