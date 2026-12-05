from datetime import datetime, timezone
from uuid import UUID

from src.modules.shared.application.services.duplicate_guard import DuplicateGuard
from src.modules.leads.application.dto.create_lead_dto import CreateLeadDTO
from src.modules.leads.application.interfaces.lead_repository import LeadRepository
from src.modules.leads.domain.entities.lead import Lead
from src.modules.leads.domain.entities.option_text import option_text
from src.modules.leads.domain.services.default_follow_up import default_follow_up_due_at
from src.modules.picklists.application.interfaces.picklist_repository import PicklistRepository
from src.modules.picklists.application.services.option_validation import (
    option_requires_due_date,
    resolve_option_value,
)
from src.modules.users.application.interfaces.user_repository import UserRepository
from src.modules.users.domain.entities.role import is_owner_role
from src.modules.shared.application.services.restricted_actor import is_restricted_actor
from src.modules.timeline.application.interfaces.timeline_recorder import TimelineRecorder
from src.modules.shared.application.interfaces.transaction_manager import TransactionManager


class CreateLeadUseCase:
    def __init__(
        self,
        lead_repository: LeadRepository,
        user_repository: UserRepository,
        timeline_recorder: TimelineRecorder,
        transaction_manager: TransactionManager,
        picklist_repository: PicklistRepository | None = None,
        duplicate_guard: DuplicateGuard | None = None,
    ):
        self.lead_repository = lead_repository
        self.user_repository = user_repository
        self.timeline_recorder = timeline_recorder
        self.transaction_manager = transaction_manager
        # The company's own dropdown options. When given, Lead Source /
        # Status / Industry / Rating must be one of them.
        self.picklist_repository = picklist_repository
        # An email / phone may only belong to one lead, contact or account.
        self.duplicate_guard = duplicate_guard

    def _option(self, field: str, value) -> str:
        value = option_text(value)
        if self.picklist_repository is None:
            return value or "None"
        return resolve_option_value(self.picklist_repository, "leads", field, value)

    def execute(
        self,
        data: CreateLeadDTO,
        current_user_id: UUID,
    ) -> Lead:
        # Use selected owner if provided.
        # Otherwise, use the currently authenticated user.
        owner_id = data.owner_id or current_user_id

        owner = self.user_repository.get_by_id(owner_id)

        if owner is None:
            raise ValueError("Selected owner does not exist.")

        if not owner.is_active:
            raise ValueError("Selected owner is inactive.")

        if not is_owner_role(owner.role):
            raise ValueError(
                "Selected owner must be an ADMIN, SUPERADMIN or RELATIONSHIP_MANAGER."
            )

        # A Relationship Manager can only create leads for themselves.
        if owner_id != current_user_id and is_restricted_actor(
            self.user_repository, current_user_id
        ):
            raise ValueError("You can only create leads that you own.")

        if self.duplicate_guard is not None:
            self.duplicate_guard.ensure_unique(
                emails=[data.email],
                phones=[data.phone, data.mobile_number],
            )

        lead_source = self._option("lead_source", data.lead_source)
        lead_status = self._option("lead_status", data.lead_status)
        industry = self._option("industry", data.industry)
        rating = self._option("rating", data.rating)

        lead = Lead.create(
            name=data.name,
            title=data.title,
            company_name=data.company_name,
            email=data.email,
            mobile_number=data.mobile_number,
            phone=data.phone,
            lead_source=lead_source,
            lead_status=lead_status,
            industry=industry,
            rating=rating,
            website=data.website,
            number_of_employees=data.number_of_employees,
            annual_revenue=data.annual_revenue,
            owner_id=owner_id,
            address=data.address,
            city=data.city,
            state=data.state,
            country=data.country,
            postal_code=data.postal_code,
            description=data.description,
            whatsapp_conversation_id=data.whatsapp_conversation_id,
            first_contacted_at=data.first_contacted_at,
            name_pending=data.name_pending,
        )

        def creation():
            saved = self.lead_repository.save(lead)
            # Created with a status that asks for a follow-up date, but nobody
            # was asked for one: it gets the default.
            if self.picklist_repository is not None and option_requires_due_date(
                self.picklist_repository, "leads", "lead_status", saved.lead_status
            ):
                now = datetime.now(timezone.utc)
                self.lead_repository.set_status_follow_up(
                    saved.id,
                    note=None,
                    due_at=default_follow_up_due_at(now),
                    set_at=now,
                )
            self.timeline_recorder.record(event_type="LEAD_CREATED", actor_id=current_user_id, message=f"Lead {saved.name} was created.", metadata={"lead_id": str(saved.id), "name": saved.name}, targets=[("LEAD", saved.id)])
            return saved
        return self.transaction_manager.execute(creation)