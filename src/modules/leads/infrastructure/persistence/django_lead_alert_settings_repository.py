from uuid import UUID

from src.modules.companies.infrastructure.persistence.django_company_model import (
    DjangoCompanyModel,
)
from src.modules.leads.application.dto.lead_alert_settings import LeadAlertSettings
from src.modules.leads.application.interfaces.lead_alert_settings_repository import (
    LeadAlertSettingsRepository,
)


class DjangoLeadAlertSettingsRepository(LeadAlertSettingsRepository):
    def __init__(self, *, company_id: UUID):
        if company_id is None:
            raise ValueError("company_id is required.")
        self._company_id = company_id

    def get(self) -> LeadAlertSettings:
        row = (
            DjangoCompanyModel.objects.filter(pk=self._company_id)
            .values("lead_no_action_hours", "lead_stale_days")
            .first()
        )
        if row is None:
            raise ValueError("Company not found.")
        return LeadAlertSettings(
            no_action_hours=row["lead_no_action_hours"],
            stale_days=row["lead_stale_days"],
        )

    def save(self, settings: LeadAlertSettings) -> None:
        DjangoCompanyModel.objects.filter(pk=self._company_id).update(
            lead_no_action_hours=settings.no_action_hours,
            lead_stale_days=settings.stale_days,
        )
