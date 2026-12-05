from datetime import datetime, timedelta, timezone as dt_timezone
from types import SimpleNamespace

from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from src.modules.leads.application.services.lead_import_pipeline import (
    DUPLICATE_UPDATE,
    READY,
    RowOutcome,
)
from src.modules.leads.application.services.lead_import_processor import _apply_outcomes
from src.modules.leads.domain.services.default_follow_up import (
    DEFAULT_FOLLOW_UP_DAYS,
    default_follow_up_due_at,
)
from src.modules.leads.infrastructure.lead_import_undo_store import DjangoUndoStore
from src.modules.leads.infrastructure.persistence.django_lead_import_job_model import (
    LeadImportJob,
)
from src.modules.leads.infrastructure.persistence.django_lead_model import (
    DjangoLeadModel,
)
from src.modules.leads.infrastructure.persistence.django_lead_repository import (
    DjangoLeadRepository,
)
from src.modules.picklists.infrastructure.persistence.django_picklist_option_model import (
    DjangoPicklistOptionModel,
)
from src.modules.picklists.infrastructure.persistence.django_picklist_repository import (
    DjangoPicklistRepository,
)
from src.modules.shared.tests.tenancy.factories import default_test_company
from src.modules.users.infrastructure.persistence.models import User

THREE_DAYS = timedelta(days=DEFAULT_FOLLOW_UP_DAYS)


class DefaultFollowUpDomainTests(APITestCase):
    def test_default_is_three_days_after_now(self):
        now = datetime(2026, 1, 1, 9, 0, tzinfo=dt_timezone.utc)
        self.assertEqual(default_follow_up_due_at(now), now + THREE_DAYS)
        self.assertEqual(DEFAULT_FOLLOW_UP_DAYS, 3)


class DefaultFollowUpTestCase(APITestCase):
    def setUp(self):
        self.company = default_test_company()
        self.user = User.objects.create_user(
            company=self.company,
            email="default-follow-up@example.com",
            password="follow-up-password",
            name="Default Follow Up",
            role=User.Role.ADMIN,
        )
        self.client.force_authenticate(self.user)
        self.repository = DjangoLeadRepository(company_id=self.company.id)
        # Seeds the company's status options (the flag lives on them).
        DjangoPicklistRepository(company_id=self.company.id).ensure_defaults("leads")

    def assert_about_three_days_away(self, value):
        self.assertIsNotNone(value)
        self.assertLess(abs(value - (timezone.now() + THREE_DAYS)), timedelta(minutes=2))

    def set_requires_due_date(self, status_value, flag):
        updated = DjangoPicklistOptionModel.objects.filter(
            company=self.company, module="leads", field="lead_status",
            value__iexact=status_value,
        ).update(requires_due_date=flag)
        self.assertEqual(updated, 1)

    def lead(self, **extra):
        return DjangoLeadModel.objects.create(
            company=self.company, owner=self.user, name="Default Dana", **extra
        )

    def fresh(self, lead):
        return DjangoLeadModel.objects.get(pk=lead.pk)


class CreateLeadDefaultFollowUpTests(DefaultFollowUpTestCase):
    def _create(self, **extra):
        response = self.client.post(
            "/api/leads/create/",
            {"name": "Created Cleo", "owner_id": str(self.user.id), **extra},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        return DjangoLeadModel.objects.get(name="Created Cleo")

    def test_status_that_requires_a_date_gets_the_default(self):
        lead = self._create(lead_status="Contacted")
        self.assert_about_three_days_away(lead.status_follow_up_due_at)
        self.assertEqual(lead.next_action_due_at, lead.status_follow_up_due_at)

    def test_closing_status_gets_no_follow_up(self):
        lead = self._create(lead_status="Closed")
        self.assertIsNone(lead.status_follow_up_due_at)

    def test_no_status_gets_no_follow_up(self):
        lead = self._create()
        self.assertIsNone(lead.status_follow_up_due_at)

    def test_turning_the_setting_off_removes_the_default(self):
        self.set_requires_due_date("Contacted", False)
        lead = self._create(lead_status="Contacted")
        self.assertIsNone(lead.status_follow_up_due_at)


class BulkFollowUpRepositoryTests(DefaultFollowUpTestCase):
    def test_sets_and_clears_in_bulk(self):
        first, second = self.lead(), self.lead()
        now = timezone.now()
        due = now + THREE_DAYS

        touched = self.repository.bulk_set_status_follow_up(
            {first.id: due, second.id: due}, set_at=now
        )
        self.assertEqual(touched, 2)
        self.assertEqual(self.fresh(first).status_follow_up_due_at, due)
        self.assertEqual(self.fresh(second).next_action_due_at, due)

        self.repository.bulk_set_status_follow_up({first.id: None}, set_at=now)
        cleared = self.fresh(first)
        self.assertIsNone(cleared.status_follow_up_due_at)
        self.assertIsNone(cleared.status_follow_up_set_at)
        self.assertEqual(self.fresh(second).status_follow_up_due_at, due)


class ImportDefaultFollowUpTests(DefaultFollowUpTestCase):
    def _run(self, outcomes, job):
        runtime = SimpleNamespace(
            lead_repository=self.repository,
            picklist_repository=DjangoPicklistRepository(company_id=self.company.id),
        )
        context = SimpleNamespace(
            plan=SimpleNamespace(change_owner_on_update=False),
            eligible_owners=[self.user],
        )
        job_view = SimpleNamespace(id=job.id, update_snapshots={}, problems=[])
        return _apply_outcomes(job_view, outcomes, context, runtime)

    def _job(self):
        return LeadImportJob.objects.create(
            company=self.company, created_by=self.user, file_name="leads.csv"
        )

    def test_new_leads_with_a_requiring_status_get_the_default(self):
        job = self._job()
        outcomes = [
            RowOutcome(2, READY, {"name": "Row A", "lead_status": "Contacted"}, str(self.user.id)),
            RowOutcome(3, READY, {"name": "Row B", "lead_status": "Closed"}, str(self.user.id)),
            RowOutcome(4, READY, {"name": "Row C"}, str(self.user.id)),
        ]
        self._run(outcomes, job)

        by_name = {lead.name: lead for lead in DjangoLeadModel.objects.filter(import_job_id=job.id)}
        self.assert_about_three_days_away(by_name["Row A"].status_follow_up_due_at)
        self.assertEqual(by_name["Row A"].next_action_due_at, by_name["Row A"].status_follow_up_due_at)
        self.assertIsNone(by_name["Row B"].status_follow_up_due_at)
        self.assertIsNone(by_name["Row C"].status_follow_up_due_at)

    def test_updated_lead_that_changes_status_gets_a_fresh_follow_up(self):
        lead = self.lead(lead_status="Pre-Qualified")
        old_due = timezone.now() + timedelta(days=20)
        self.repository.set_status_follow_up(
            lead.id, note="old", due_at=old_due, set_at=timezone.now()
        )
        outcome = RowOutcome(
            2, DUPLICATE_UPDATE, {"lead_status": "Contacted"}, str(self.user.id),
            matched_lead_id=str(lead.id),
        )
        self._run([outcome], self._job())

        saved = self.fresh(lead)
        self.assertEqual(saved.lead_status, "Contacted")
        self.assertIsNone(saved.status_follow_up_note)
        self.assert_about_three_days_away(saved.status_follow_up_due_at)

    def test_updated_lead_moved_to_a_closing_status_loses_its_follow_up(self):
        lead = self.lead(lead_status="Contacted")
        self.repository.set_status_follow_up(
            lead.id, note=None, due_at=timezone.now() + timedelta(days=5),
            set_at=timezone.now(),
        )
        outcome = RowOutcome(
            2, DUPLICATE_UPDATE, {"lead_status": "Closed"}, str(self.user.id),
            matched_lead_id=str(lead.id),
        )
        self._run([outcome], self._job())
        self.assertIsNone(self.fresh(lead).status_follow_up_due_at)

    def test_update_that_leaves_the_status_alone_keeps_the_follow_up(self):
        lead = self.lead(lead_status="Contacted")
        due = timezone.now() + timedelta(days=5)
        self.repository.set_status_follow_up(
            lead.id, note=None, due_at=due, set_at=timezone.now()
        )
        outcome = RowOutcome(
            2, DUPLICATE_UPDATE, {"title": "Director"}, str(self.user.id),
            matched_lead_id=str(lead.id),
        )
        self._run([outcome], self._job())
        self.assertEqual(self.fresh(lead).status_follow_up_due_at, due)

    def test_undoing_a_status_change_clears_the_follow_up(self):
        job = self._job()
        lead = self.lead(lead_status="Contacted")
        self.repository.set_status_follow_up(
            lead.id, note=None, due_at=timezone.now() + timedelta(days=3),
            set_at=timezone.now(),
        )
        store = DjangoUndoStore(company_id=self.company.id, job_id=job.id)
        store.restore_lead_fields({lead.id: {"lead_status": "None"}}, timezone.now())

        restored = self.fresh(lead)
        self.assertEqual(restored.lead_status, "None")
        self.assertIsNone(restored.status_follow_up_due_at)
