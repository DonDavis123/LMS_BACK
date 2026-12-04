from src.modules.picklists.application.use_cases.update_option import (
    UpdatePicklistOptionUseCase,
)
from src.modules.picklists.infrastructure.persistence.django_picklist_repository import (
    DjangoPicklistRepository,
)
from src.modules.picklists.infrastructure.persistence.django_picklist_usage_gateway import (
    DjangoPicklistUsageGateway,
)
from src.modules.picklists.test_picklists_api import PicklistTestCase
from src.modules.shared.infrastructure.transactions.django_transaction_manager import (
    DjangoTransactionManager,
)


class StopsInactivityFlagCallbackTests(PicklistTestCase):
    def _use_case(self, calls):
        company_id = self.company_a.id
        return UpdatePicklistOptionUseCase(
            DjangoPicklistRepository(company_id=company_id),
            DjangoPicklistUsageGateway(company_id=company_id),
            DjangoTransactionManager(),
            on_alert_flag_changed=calls.append,
        )

    def test_toggling_the_flag_triggers_the_callback(self):
        option_id = self.option_id(self.sa, "lead_status", "Contacted")
        calls = []
        self._use_case(calls).execute(option_id, stops_inactivity_alerts=True)
        self.assertEqual(calls, ["Contacted"])

    def test_other_fields_do_not_trigger_it(self):
        option_id = self.option_id(self.sa, "lead_status", "Contacted")
        calls = []
        self._use_case(calls).execute(option_id, color="#112233")
        self._use_case(calls).execute(option_id, stops_inactivity_alerts=False)
        self.assertEqual(calls, [])
