from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from .owner_response import OwnerResponseDTO


@dataclass
class LeadResponseDTO:
    id: UUID
    name: str
    company_name: str | None
    email: str | None
    phone: str | None
    mobile_number: str
    lead_source: str
    owner: OwnerResponseDTO
    lead_status:str
    created_at: datetime
    updated_at: datetime
    # Read-only: True while the lead has a temporary WhatsApp name.
    name_pending: bool = False
    # When the lead needs follow-up (read-only, computed by the backend).
    next_action_due_at: datetime | None = None