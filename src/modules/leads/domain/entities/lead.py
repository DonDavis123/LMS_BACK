from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from .option_text import option_text


@dataclass
class Lead:
    id: UUID
    name: str
    title: str | None
    company_name: str | None
    email: str | None
    mobile_number: str | None
    phone: str | None
    # Chosen from the company's own options (see the picklists module), so
    # these are plain text rather than fixed enums.
    lead_source: str
    lead_status: str
    industry: str
    rating: str
    website: str | None
    number_of_employees: int | None
    annual_revenue: int | None
    owner_id: UUID
    address: str | None
    city: str | None
    state: str | None
    country: str | None
    postal_code: str | None
    description: str | None
    is_deleted: bool
    is_converted: bool
    created_at: datetime
    updated_at: datetime
    # WhatsApp holding inbox fields (read-only through the lead API).
    whatsapp_conversation_id: str | None = None
    first_contacted_at: datetime | None = None
    name_pending: bool = False
    next_action_due_at: datetime | None = None
    # Note and due date chosen with the last status change (read-only here).
    status_follow_up_note: str | None = None
    status_follow_up_due_at: datetime | None = None
    status_follow_up_set_at: datetime | None = None

    def __post_init__(self) -> None:
        self.lead_source = option_text(self.lead_source)
        self.lead_status = option_text(self.lead_status)
        self.industry = option_text(self.industry)
        self.rating = option_text(self.rating)

    @classmethod
    def create(
        cls,
        name: str,
        title: str | None,
        company_name: str | None,
        email: str | None,
        mobile_number: str | None,
        phone: str | None,
        lead_source: str,
        lead_status: str,
        industry: str,
        rating: str,
        website: str | None,
        number_of_employees: int | None,
        annual_revenue: int | None,
        owner_id: UUID,
        address: str | None,
        city: str | None,
        state: str | None,
        country: str | None,
        postal_code: str | None,
        description: str | None,
        whatsapp_conversation_id: str | None = None,
        first_contacted_at: datetime | None = None,
        name_pending: bool = False,
    ) -> "Lead":
        now = datetime.utcnow()

        return cls(
            id=uuid4(),
            name=name,
            title=title,
            company_name=company_name,
            email=email,
            mobile_number=mobile_number,
            phone=phone,
            lead_source=lead_source,
            lead_status=lead_status,
            industry=industry,
            rating=rating,
            website=website,
            number_of_employees=number_of_employees,
            annual_revenue=annual_revenue,
            owner_id=owner_id,
            address=address,
            city=city,
            state=state,
            country=country,
            postal_code=postal_code,
            description=description,
            whatsapp_conversation_id=whatsapp_conversation_id,
            first_contacted_at=first_contacted_at,
            name_pending=name_pending,

            # Backend-controlled state
            is_deleted=False,
            is_converted=False,

            # Backend-controlled timestamps
            created_at=now,
            updated_at=now,
        )

    def soft_delete(self) -> None:
        if self.is_deleted:
            raise ValueError("Lead is already deleted.")

        if self.is_converted:
            raise ValueError("Converted lead cannot be deleted.")

        self.is_deleted = True

    def convert(self) -> None:
        if self.is_deleted:
            raise ValueError("Deleted lead cannot be converted.")

        if self.is_converted:
            raise ValueError("Lead is already converted.")

        self.is_converted = True