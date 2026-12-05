import json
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


class LeadAttentionFilterApiTests(APITestCase):
    URL = "/api/leads/"

    def setUp(self):
        self.company = default_test_company()
        self.user = User.objects.create_user(
            company=self.company,
            email="attention-owner@example.com",
            password="attention-password",
            name="Attention Owner",
            role=User.Role.ADMIN,
        )
        self.client.force_authenticate(self.user)
        self.overdue = DjangoLeadModel.objects.create(
            company=self.company, owner=self.user, name="Overdue Olga"
        )
        self.planned = DjangoLeadModel.objects.create(
            company=self.company, owner=self.user, name="Planned Paul"
        )
        DjangoTaskModel.objects.create(
            company=self.company, subject="Plan", owner=self.user,
            created_by=self.user, lead=self.planned,
            due_date=timezone.localdate() + timedelta(days=5),
        )
        old = timezone.now() - timedelta(days=3)
        DjangoLeadModel.objects.filter(pk=self.overdue.pk).update(created_at=old)
        DjangoLeadAttentionRepository(company_id=self.company.id).recompute_all()

    def _names(self, filters):
        response = self.client.get(self.URL, {"filters": json.dumps(filters)})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        return sorted(item["name"] for item in response.data["results"])

    @staticmethod
    def _f(field, operator, value):
        return {"field": field, "operator": operator, "value": value}

    def test_needs_action_true(self):
        self.assertEqual(
            self._names([self._f("needs_action", "equals", True)]), ["Overdue Olga"]
        )

    def test_no_action_true(self):
        self.assertEqual(
            self._names([self._f("no_action", "equals", True)]), ["Overdue Olga"]
        )

    def test_no_action_excludes_leads_with_email_or_status_change(self):
        from src.modules.timeline.infrastructure.persistence.models import (
            TimelineEvent,
            TimelineEventTarget,
        )

        def lead_with_event(name, event_type, metadata=None):
            lead = DjangoLeadModel.objects.create(
                company=self.company, owner=self.user, name=name
            )
            event = TimelineEvent.objects.create(
                company=self.company,
                actor=self.user,
                event_type=event_type,
                message=event_type,
                metadata=metadata or {},
            )
            TimelineEventTarget.objects.create(
                event=event, entity_type="LEAD", entity_id=lead.pk
            )

        lead_with_event("Emailed Eve", "EMAIL_COMPOSED")
        lead_with_event("Status Sam", "LEAD_STATUS_CHANGED")
        lead_with_event(
            "Updated Uma", "LEAD_UPDATED", {"changes": {"lead_status": {}}}
        )
        lead_with_event("Renamed Rob", "LEAD_UPDATED", {"changes": {"name": {}}})

        names = self._names([self._f("no_action", "equals", True)])
        self.assertEqual(names, ["Overdue Olga", "Renamed Rob"])
        names = self._names([self._f("no_action", "equals", False)])
        self.assertEqual(names, ["Emailed Eve", "Planned Paul", "Status Sam", "Updated Uma"])

    def test_invalid_value_returns_400(self):
        response = self.client.get(
            self.URL,
            {"filters": json.dumps([self._f("needs_action", "equals", "yes")])},
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
