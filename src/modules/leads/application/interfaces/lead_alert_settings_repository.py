from abc import ABC, abstractmethod

from src.modules.leads.application.dto.lead_alert_settings import LeadAlertSettings


class LeadAlertSettingsRepository(ABC):
    """Per-company timers of the lead no-action alerts."""

    @abstractmethod
    def get(self) -> LeadAlertSettings:
        pass

    @abstractmethod
    def save(self, settings: LeadAlertSettings) -> None:
        pass
