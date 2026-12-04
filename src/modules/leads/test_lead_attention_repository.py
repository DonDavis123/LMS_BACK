from datetime import datetime, timedelta, timezone as dt_tz

from django.test import TestCase
from django.utils import timezone

from src.modules.calls.domain.enums.call_status import CallStatus
from src.modules.calls.infrastructure.persistence.models import DjangoCallModel
from src.modules.leads.infrastructure.persistence.django_lead_attention_repository import (
    DjangoLeadAttentionRepository,
)
from src.modules.leads.infrastructure.persistence.django_lead_model import (
    DjangoLeadModel,
)
from src.modules.shared.tests.tenancy.factories import default_test_company
from src.modules.tasks.infrastructure.persistence.models import DjangoTaskModel
from src.modules.users.infrastructure.persistence.models import User


class LeadAttentionRepositoryTests(TestCase):
    def setUp(self):
        self.company = default_test_company()
        self.user = User.objects.create_user(
            company=self.company,
            email="attention-owner@example.com",
            password="attention-password",
            name="Attention Owner",
            role=User.Role.ADMIN,
        )
        self.repo = DjangoLeadAttentionRepository(company_id=self.company.id)

    def _lead(self, name="Lead", **extra) -> DjangoLeadModel:
        return DjangoLeadModel.objects.create(
            company=self.company, name=name, owner=self.user, **extra
        )

    def _due(self, lead) -> datetime | None:
        self.repo.recompute([lead.id])
        return DjangoLeadModel.objects.get(pk=lead.id).next_action_due_at

    def _task(self, lead, due_date, **extra):
        return DjangoTaskModel.objects.create(
            company=self.company,
            subject="Follow up",
            owner=self.user,
            created_by=self.user,
            lead=lead,
            due_date=due_date,
            **extra,
        )

    def _call(self, lead, start, status=CallStatus.PLANNED.value):
        return DjangoCallModel.objects.create(
            company=self.company,
            owner=self.user,
            created_by=self.user,
            lead=lead,
            call_start_time=start,
            status=status,
        )

    def test_new_lead_gets_created_plus_24h(self):
        lead = self._lead()
        self.assertEqual(self._due(lead), lead.created_at + timedelta(hours=24))

    def test_task_due_date_plus_one_day_at_nine(self):
        lead = self._lead()
        self._task(lead, datetime(2030, 3, 10).date())
        due = timezone.localtime(self._due(lead))
        self.assertEqual((due.year, due.month, due.day), (2030, 3, 11))
        self.assertEqual((due.hour, due.minute), (9, 0))

    def test_call_plus_one_day(self):
        lead = self._lead()
        start = datetime(2030, 3, 10, 10, 0, tzinfo=dt_tz.utc)
        self._call(lead, start)
        self.assertEqual(self._due(lead), start + timedelta(hours=24))

    def test_latest_of_task_and_call_wins(self):
        lead = self._lead()
        self._task(lead, datetime(2030, 3, 10).date())
        start = datetime(2030, 4, 1, 10, 0, tzinfo=dt_tz.utc)
        self._call(lead, start)
        self.assertEqual(self._due(lead), start + timedelta(hours=24))

    def test_closed_status_clears_deadline(self):
        lead = self._lead()
        self.assertIsNotNone(self._due(lead))
        DjangoLeadModel.objects.filter(pk=lead.id).update(lead_status=" closed ")
        self.assertIsNone(self._due(lead))

    def test_get_due_respects_notified_for(self):
        lead = self._lead()
        self._due(lead)
        as_of = timezone.now() + timedelta(days=2)
        due = self.repo.get_due(as_of)
        self.assertEqual([item.lead_id for item in due], [lead.id])
        self.repo.mark_notified([(lead.id, due[0].due_at)])
        self.assertEqual(self.repo.get_due(as_of), [])
        # A moved deadline re-arms the alert.
        self._task(lead, datetime(2030, 3, 10).date())
        self.repo.recompute([lead.id])
        self.assertEqual(
            [item.lead_id for item in self.repo.get_due(datetime(2031, 1, 1, tzinfo=dt_tz.utc))],
            [lead.id],
        )

    def test_mark_notified_is_compare_and_set(self):
        lead = self._lead()
        due_at = self._due(lead)
        stale = due_at - timedelta(hours=1)
        self.assertEqual(self.repo.mark_notified([(lead.id, stale)]), 0)
        self.assertIsNone(
            DjangoLeadModel.objects.get(pk=lead.id).next_action_notified_for
        )
        self.assertEqual(self.repo.mark_notified([(lead.id, due_at)]), 1)
        self.assertEqual(
            DjangoLeadModel.objects.get(pk=lead.id).next_action_notified_for, due_at
        )
