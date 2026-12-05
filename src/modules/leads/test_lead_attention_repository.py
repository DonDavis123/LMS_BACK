from datetime import datetime, timedelta, timezone as dt_tz

from django.test import TestCase
from django.utils import timezone

from src.modules.calls.domain.enums.call_status import CallStatus
from src.modules.calls.infrastructure.persistence.models import DjangoCallModel
from src.modules.companies.infrastructure.persistence.django_company_model import (
    DjangoCompanyModel,
)
from src.modules.leads.infrastructure.persistence.django_lead_attention_repository import (
    DjangoLeadAttentionRepository,
)
from src.modules.leads.infrastructure.persistence.django_lead_model import (
    DjangoLeadModel,
)
from src.modules.picklists.infrastructure.persistence.django_picklist_option_model import (
    DjangoPicklistOptionModel,
)
from src.modules.shared.tests.tenancy.factories import default_test_company
from src.modules.tasks.infrastructure.persistence.models import DjangoTaskModel
from src.modules.timeline.infrastructure.persistence.models import (
    TimelineEvent,
    TimelineEventTarget,
)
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

    def _task(self, lead, due_date):
        return DjangoTaskModel.objects.create(
            company=self.company,
            subject="Follow up",
            owner=self.user,
            created_by=self.user,
            lead=lead,
            due_date=due_date,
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

    def _event(self, lead, event_type, metadata=None):
        event = TimelineEvent.objects.create(
            company=self.company,
            event_type=event_type,
            actor=self.user,
            message="event",
            metadata=metadata or {},
        )
        TimelineEventTarget.objects.create(
            event=event, entity_type="LEAD", entity_id=lead.id
        )
        return event

    def _status_options(self, flagged: dict[str, bool]):
        for order, (value, flag) in enumerate(flagged.items()):
            DjangoPicklistOptionModel.objects.create(
                company=self.company,
                module="leads",
                field="lead_status",
                value=value,
                sort_order=order,
                stops_inactivity_alerts=flag,
            )

    def test_new_lead_gets_created_plus_24h(self):
        lead = self._lead()
        self.assertEqual(self._due(lead), lead.created_at + timedelta(hours=24))

    def test_company_no_action_hours_is_honoured(self):
        lead = self._lead()
        DjangoCompanyModel.objects.filter(pk=self.company.id).update(
            lead_no_action_hours=48
        )
        self.assertEqual(self._due(lead), lead.created_at + timedelta(hours=48))

    def test_task_due_date_plus_one_day_at_nine(self):
        lead = self._lead()
        self._task(lead, datetime(2030, 3, 10).date())
        due = timezone.localtime(self._due(lead))
        self.assertEqual((due.year, due.month, due.day), (2030, 3, 11))
        self.assertEqual((due.hour, due.minute), (9, 0))

    def test_call_plus_one_day_and_earliest_wins(self):
        lead = self._lead()
        start = datetime(2030, 4, 1, 10, 0, tzinfo=dt_tz.utc)
        self._call(lead, start)
        self.assertEqual(self._due(lead), start + timedelta(hours=24))
        self._task(lead, datetime(2030, 3, 10).date())
        due = timezone.localtime(self._due(lead))
        self.assertEqual((due.year, due.month, due.day), (2030, 3, 11))
        self.assertEqual((due.hour, due.minute), (9, 0))

    def test_email_timeline_event_counts_as_action(self):
        lead = self._lead()
        self._event(lead, "EMAIL_COMPOSED")
        # An action with stale alerts off (the default) means no alert.
        self.assertIsNone(self._due(lead))

    def test_lead_updated_with_status_change_counts_as_action(self):
        lead = self._lead()
        self._event(lead, "LEAD_UPDATED", {"changes": {"phone": ["1", "2"]}})
        self.assertIsNotNone(self._due(lead))
        self._event(
            lead, "LEAD_UPDATED", {"changes": {"lead_status": ["New", "Contacted"]}}
        )
        self.assertIsNone(self._due(lead))

    def test_flagged_status_gives_none(self):
        self._status_options({"On Hold": True, "New Lead": False})
        held = self._lead(name="Held", lead_status=" on hold ")
        normal = self._lead(name="Normal", lead_status="New Lead")
        self.assertIsNone(self._due(held))
        self.assertIsNotNone(self._due(normal))

    def test_unseeded_company_falls_back_to_defaults(self):
        closed = self._lead(name="Closed one", lead_status="Closed")
        self.assertIsNone(self._due(closed))

    def test_get_due_respects_notified_for(self):
        lead = self._lead()
        self._due(lead)
        as_of = timezone.now() + timedelta(days=2)
        due = self.repo.get_due(as_of)
        self.assertEqual([item.lead_id for item in due], [lead.id])
        self.assertEqual(self.repo.mark_notified([(lead.id, due[0].due_at)]), 1)
        self.assertEqual(self.repo.get_due(as_of), [])
        # A moved deadline re-arms the alert.
        self._task(lead, datetime(2030, 3, 10).date())
        self.repo.recompute([lead.id])
        later = datetime(2031, 1, 1, tzinfo=dt_tz.utc)
        self.assertEqual([item.lead_id for item in self.repo.get_due(later)], [lead.id])
