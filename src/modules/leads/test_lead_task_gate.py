from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock
from uuid import uuid4

from src.modules.leads.application.dto.convert_lead import ConvertLeadDTO
from src.modules.leads.application.dto.update_lead import UpdateLeadDTO
from src.modules.leads.application.services.lead_task_gate import (
    blocking_message,
    ensure_tasks_cleared,
    is_closed_status,
)
from src.modules.leads.application.use_cases.convert_lead import ConvertLeadUseCase
from src.modules.leads.application.use_cases.update_lead import UpdateLeadUseCase


class LeadTaskGateServiceTests(TestCase):
    def test_no_tasks_does_not_block(self):
        repo = Mock()
        repo.count_blocking_for_lead.return_value = (0, 0)
        ensure_tasks_cleared(repo, uuid4(), "closed")

    def test_unfinished_tasks_block(self):
        repo = Mock()
        repo.count_blocking_for_lead.return_value = (2, 0)
        with self.assertRaises(ValueError) as raised:
            ensure_tasks_cleared(repo, uuid4(), "converted")
        self.assertIn("2 unfinished tasks", str(raised.exception))
        self.assertIn("converted", str(raised.exception))

    def test_unverified_tasks_block(self):
        repo = Mock()
        repo.count_blocking_for_lead.return_value = (0, 1)
        with self.assertRaises(ValueError) as raised:
            ensure_tasks_cleared(repo, uuid4(), "closed")
        self.assertIn("1 completed task not yet verified", str(raised.exception))

    def test_message_mentions_both(self):
        message = blocking_message("closed", 1, 3)
        self.assertIn("1 unfinished task", message)
        self.assertIn("3 completed tasks not yet verified", message)

    def test_missing_repository_is_a_no_op(self):
        ensure_tasks_cleared(None, uuid4(), "closed")

    def test_is_closed_status(self):
        self.assertTrue(is_closed_status("Closed"))
        self.assertTrue(is_closed_status(" closed "))
        self.assertFalse(is_closed_status("Contacted"))
        self.assertFalse(is_closed_status(None))


class ConvertLeadTaskGateTests(TestCase):
    def test_conversion_blocked_by_open_tasks(self):
        lead = SimpleNamespace(id=uuid4(), is_deleted=False, is_converted=False)
        lead_repo = Mock()
        lead_repo.get_by_id.return_value = lead
        task_repo = Mock()
        task_repo.count_blocking_for_lead.return_value = (1, 0)
        tx = Mock()
        use_case = ConvertLeadUseCase(
            lead_repository=lead_repo,
            account_repository=Mock(),
            contact_repository=Mock(),
            user_repository=Mock(),
            transaction_manager=tx,
            timeline_recorder=Mock(),
            task_repository=task_repo,
        )
        dto = ConvertLeadDTO(
            lead_id=lead.id,
            account_action="skip",
            account_id=None,
            account=None,
            contact_action="create_new",
            contact_id=None,
            contact=None,
            deal=None,
        )
        with self.assertRaises(ValueError) as raised:
            use_case.execute(dto, uuid4())
        self.assertIn("unfinished task", str(raised.exception))
        tx.execute.assert_not_called()


class UpdateLeadTaskGateTests(TestCase):
    def _use_case(self, current_status, blocking):
        lead = SimpleNamespace(
            id=uuid4(), is_converted=False, lead_status=current_status
        )
        lead_repo = Mock()
        lead_repo.get_by_id.return_value = lead
        task_repo = Mock()
        task_repo.count_blocking_for_lead.return_value = blocking
        tx = Mock()
        use_case = UpdateLeadUseCase(
            lead_repository=lead_repo,
            user_repository=Mock(),
            timeline_recorder=Mock(),
            transaction_manager=tx,
            task_repository=task_repo,
        )
        return use_case, lead, tx

    def test_closing_blocked_by_unverified_tasks(self):
        use_case, lead, tx = self._use_case("Contacted", (0, 2))
        with self.assertRaises(ValueError) as raised:
            use_case.execute(UpdateLeadDTO(lead_id=lead.id, lead_status="Closed"))
        self.assertIn("closed", str(raised.exception))
        tx.execute.assert_not_called()

    def test_other_status_changes_are_not_blocked(self):
        use_case, lead, tx = self._use_case("Contacted", (5, 5))
        use_case.execute(UpdateLeadDTO(lead_id=lead.id, lead_status="Not Contacted"))
        tx.execute.assert_called_once()
