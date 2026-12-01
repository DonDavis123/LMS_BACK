from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from uuid import UUID


class ChatState(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    MERGED = "MERGED"
    CLIENT = "CLIENT"


class RejectReason(str, Enum):
    JOB_APPLICANT = "JOB_APPLICANT"
    SPAM = "SPAM"
    NOT_INTERESTED = "NOT_INTERESTED"
    OTHER = "OTHER"


@dataclass
class WhatsappChat:
    """A provider chat waiting in the holding inbox.

    ``company_id`` / ``connection_id`` are filled when reading. When saving,
    the repository uses its own company and the connection it is given, never
    these fields.
    """

    conversation_id: str
    phone_e164: str
    id: UUID | None = None
    company_id: UUID | None = None
    connection_id: UUID | None = None
    first_message: str = ""
    first_message_at: datetime | None = None
    last_message: str = ""
    last_message_at: datetime | None = None
    temp_name: str = ""
    number: int = 0
    state: ChatState = ChatState.PENDING
    reject_reason: str = ""
    reject_note: str = ""
    matched_record_type: str = ""
    matched_record_id: UUID | None = None
    lead_id: UUID | None = None
    reviewed_by_id: UUID | None = None
    reviewed_at: datetime | None = None
    batch_id: UUID | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
