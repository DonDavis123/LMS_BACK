from uuid import UUID

from src.modules.accounts.application.interfaces.account_repository import (
    AccountRepository,
)
from src.modules.contacts.application.interfaces.contact_repository import (
    ContactRepository,
)
from src.modules.leads.application.dto.conversion_check import (
    ConversionCheckDTO,
)
from src.modules.leads.application.interfaces.lead_repository import (
    LeadRepository,
)
from src.modules.leads.application.services.lead_task_gate import (
    ensure_tasks_cleared,
)
from src.modules.tasks.application.interfaces.task_repository import (
    TaskRepository,
)


class ConversionCheckUseCase:

    def __init__(
        self,
        lead_repository: LeadRepository,
        account_repository: AccountRepository,
        contact_repository: ContactRepository,
        task_repository: TaskRepository | None = None,
    ):
        self.lead_repository = lead_repository
        self.account_repository = account_repository
        self.contact_repository = contact_repository
        self.task_repository = task_repository

    def execute(
        self,
        lead_id: UUID,
    ) -> ConversionCheckDTO:

        lead = self.lead_repository.get_by_id(
            lead_id,
        )

        if lead is None:
            raise ValueError(
                "Lead not found."
            )

        if lead.is_deleted:
            raise ValueError(
                "Deleted lead cannot be converted."
            )

        if lead.is_converted:
            raise ValueError(
                "Lead is already converted."
            )

        # Fail early (before the user fills the conversion form) when the
        # lead still has unfinished or unverified tasks.
        ensure_tasks_cleared(self.task_repository, lead.id, "converted")

        # Account matching is meaningful only when the Lead has a
        # company name. A company-less Lead can be converted as a
        # Contact only, so do not perform an Account lookup with a
        # null/blank company name.
        if lead.company_name and lead.company_name.strip():
            account_matches = (
                self.account_repository.find_conversion_matches(
                    account_name=lead.company_name,
                    website=lead.website,
                    phone=lead.phone,
                )
            )
        else:
            account_matches = []

        contact_matches = (
            self.contact_repository.find_conversion_matches(
                name=lead.name,
                email=lead.email,
                phone=lead.phone,
                mobile=lead.mobile_number,
            )
        )

        return ConversionCheckDTO(
            lead_id=lead.id,
            account_matches=account_matches,
            contact_matches=contact_matches,
        )