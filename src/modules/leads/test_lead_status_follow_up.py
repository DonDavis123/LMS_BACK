from datetime import timedelta

from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from src.modules.leads.infrastructure.persistence.django_lead_attention_repository import (
    DjangoLeadAttentionRepository,
)
from src.modules.leads.infrastructure.persistence.django_lead_model import (
    DjangoLeadModel,
)
from src.modules.shared.tests.tenancy.factories import default_test_company
from src.modules.tasks.infrastructure.persistence.models import DjangoTaskModel
from src.modules.users.infrastructure.persistence.models import User


class LeadStatusFollowUpApiTests(APITestCase):
    """A note + next due date chosen with a status drive the lead's overdue time."""

    def setUp(self):
        self.company = default_test_company()
        self.user = User.objects.create_user(
            company=self.company,
            email="follow-up-owner@example.com",
            password="follow-up-password",
            name="Follow Up Owner",
            role=User.Role.ADMIN,
        )
        self.client.force_authenticate(self.user)
        self.lead = DjangoLeadModel.objects.create(
            company=self.company, owner=self.user, name="Follow Up Fiona"
        )

    def _patch(self, **payload):
        return self.client.patch(
            f"/api/leads/{self.lead.id}/update/", payload, format="json"
        )

    def _lead(self) -> DjangoLeadModel:
        return DjangoLeadModel.objects.get(pk=self.lead.pk)

    def test_status_change_with_due_date_sets_overdue_to_that_date(self):
        due = timezone.now() + timedelta(days=5)
        response = self._patch(
            lead_status="Contacted",
            status_note="Call back after the demo",
            next_due_date=due.isoformat(),
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        lead = self._lead()
        self.assertEqual(lead.status_follow_up_note, "Call back after the demo")
        self.assertEqual(lead.next_action_due_at, due)

    def test_date_only_value_means_end_of_that_day(self):
        day = (timezone.localdate() + timedelta(days=3)).isoformat()
        response = self._patch(lead_status="Contacted", next_due_date=day)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        due = timezone.localtime(self._lead().next_action_due_at)
        self.assertEqual(due.date().isoformat(), day)
        self.assertEqual((due.hour, due.minute), (23, 59))

    def test_past_due_date_is_rejected(self):
        response = self._patch(
            lead_status="Contacted",
            next_due_date=(timezone.now() - timedelta(days=1)).isoformat(),
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIsNone(self._lead().status_follow_up_due_at)

    def test_follow_up_requires_a_status(self):
        response = self._patch(status_note="no status sent")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_next_status_change_clears_the_old_follow_up(self):
        due = timezone.now() + timedelta(days=5)
        self._patch(lead_status="Contacted", next_due_date=due.isoformat())
        self._patch(lead_status="Pre-Qualified")
        lead = self._lead()
        self.assertIsNone(lead.status_follow_up_due_at)
        self.assertIsNone(lead.status_follow_up_note)
        # A status change is an action: no 24h alert, and none from the old date.
        self.assertIsNone(lead.next_action_due_at)

    def test_unchanged_status_can_update_the_follow_up(self):
        self._patch(lead_status="Contacted")
        due = timezone.now() + timedelta(days=2)
        response = self._patch(
            lead_status="Contacted",
            status_note="Moved up",
            next_due_date=due.isoformat(),
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        lead = self._lead()
        self.assertEqual(lead.status_follow_up_note, "Moved up")
        self.assertEqual(lead.next_action_due_at, due)

    def test_earlier_task_still_wins(self):
        DjangoTaskModel.objects.create(
            company=self.company, subject="Plan", owner=self.user,
            created_by=self.user, lead=self.lead,
            due_date=timezone.localdate() + timedelta(days=1),
        )
        due = timezone.now() + timedelta(days=10)
        self._patch(lead_status="Contacted", next_due_date=due.isoformat())
        self.assertLess(self._lead().next_action_due_at, due)

    def test_follow_up_is_satisfied_by_a_later_completed_task(self):
        due = timezone.now() + timedelta(days=5)
        self._patch(lead_status="Contacted", next_due_date=due.isoformat())
        self.assertEqual(self._lead().next_action_due_at, due)
        DjangoTaskModel.objects.create(
            company=self.company, subject="Done", owner=self.user,
            created_by=self.user, lead=self.lead,
            due_date=timezone.localdate(), status="Completed",
        )
        DjangoLeadAttentionRepository(company_id=self.company.id).recompute(
            [self.lead.id]
        )
        self.assertIsNone(self._lead().next_action_due_at)

    def test_detail_returns_the_follow_up(self):
        due = timezone.now() + timedelta(days=4)
        self._patch(
            lead_status="Contacted", status_note="Ring Monday",
            next_due_date=due.isoformat(),
        )
        response = self.client.get(f"/api/leads/{self.lead.id}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertEqual(response.data["status_follow_up_note"], "Ring Monday")
        self.assertIsNotNone(response.data["status_follow_up_due_at"])
