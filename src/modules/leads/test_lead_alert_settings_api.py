from datetime import timedelta

from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from src.modules.leads.infrastructure.persistence.django_lead_model import (
    DjangoLeadModel,
)
from src.modules.shared.tests.tenancy.factories import (
    authenticated_client,
    make_company,
    make_user,
)
from src.modules.users.infrastructure.persistence.models import User

URL = "/api/settings/lead-alerts/"


class LeadAlertSettingsApiTests(APITestCase):
    def setUp(self):
        self.company = make_company("Alerts Co", "alerts-co")
        self.admin = make_user(self.company, User.Role.ADMIN, "alerts-admin@example.com")
        self.rm = make_user(
            self.company, User.Role.RELATIONSHIP_MANAGER, "alerts-rm@example.com"
        )
        self.admin_client = authenticated_client(self.admin)
        self.rm_client = authenticated_client(self.rm)

    def test_get_returns_defaults_for_any_user(self):
        response = self.rm_client.get(URL)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {"no_action_hours": 24, "stale_days": None})

    def test_admin_patch_updates_and_recomputes(self):
        lead = DjangoLeadModel.objects.create(
            company=self.company, owner=self.admin, name="Timer Tim"
        )
        DjangoLeadModel.objects.filter(pk=lead.pk).update(
            created_at=timezone.now() - timedelta(hours=10)
        )
        response = self.admin_client.patch(
            URL, {"no_action_hours": 2, "stale_days": 14}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertEqual(response.data, {"no_action_hours": 2, "stale_days": 14})
        self.company.refresh_from_db()
        self.assertEqual(self.company.lead_no_action_hours, 2)
        self.assertEqual(self.company.lead_stale_days, 14)
        lead.refresh_from_db()
        # Recomputed with the new timer, and the overdue lead is silenced.
        self.assertLess(lead.next_action_due_at, timezone.now())
        self.assertEqual(lead.next_action_notified_for, lead.next_action_due_at)

    def test_non_admin_patch_is_forbidden(self):
        response = self.rm_client.patch(URL, {"no_action_hours": 5}, format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_invalid_values_return_400(self):
        for body in (
            {"no_action_hours": 0},
            {"no_action_hours": 721},
            {"no_action_hours": True},
            {"no_action_hours": 1.5},
            {"stale_days": 0},
            {"stale_days": 366},
            {"stale_days": "7"},
        ):
            response = self.admin_client.patch(URL, body, format="json")
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, body)
