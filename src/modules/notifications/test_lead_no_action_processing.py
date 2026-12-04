from datetime import date, timedelta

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
from src.modules.notifications.application.use_cases.create_notification import (
    CreateNotificationUseCase,
)
from src.modules.notifications.application.use_cases.process_lead_no_action import (
    LEAD_NO_ACTION_DIGEST_THRESHOLD,
    ProcessLeadNoActionUseCase,
)
from src.modules.notifications.infrastructure.persistence.django_notification_repository import (
    DjangoNotificationRepository,
)
from src.modules.notifications.infrastructure.persistence.models.django_notification_model import (
    DjangoNotificationModel,
)
from src.modules.meetings.infrastructure.persistence.django_meeting_repository import (
    DjangoMeetingRepository,
)
from src.modules.reminders.infrastructure.persistence.django_reminder_repository import (
    DjangoReminderRepository,
)
from src.modules.shared.infrastructure.transactions.django_transaction_manager import (
    DjangoTransactionManager,
)
from src.modules.shared.tests.tenancy.factories import default_test_company
from src.modules.tasks.infrastructure.persistence.django_task_repository import (
    DjangoTaskRepository,
)
from src.modules.tasks.infrastructure.persistence.models import DjangoTaskModel
from src.modules.users.infrastructure.persistence.models import User
from src.modules.users.infrastructure.persistence.user_repository import (
    DjangoUserRepository,
)


class LeadNoActionProcessingTests(TestCase):
    def setUp(self):
        self.company = default_test_company()
        self.owner = User.objects.create_user(
            company=self.company,
            email="no-action-owner@example.com",
            password="no-action-password",
            name="No Action Owner",
            role=User.Role.ADMIN,
        )
        self.now = timezone.now()

    # ------------------------------------------------------------ helpers
    def _use_case(self):
        cid = self.company.id
        tm = DjangoTransactionManager()
        users = DjangoUserRepository(company_id=cid)
        create = CreateNotificationUseCase(
            DjangoNotificationRepository(company_id=cid),
            users,
            DjangoTaskRepository(company_id=cid),
            DjangoMeetingRepository(company_id=cid),
            DjangoReminderRepository(company_id=cid),
            tm,
        )
        return ProcessLeadNoActionUseCase(
            DjangoLeadAttentionRepository(company_id=cid), create, users, tm
        )

    def _lead(self, name="Lead", **extra):
        return DjangoLeadModel.objects.create(
            company=self.company, owner=self.owner, name=name, **extra
        )

    def _age(self, *leads, hours=48):
        created = self.now - timedelta(hours=hours)
        ids = [lead.pk for lead in leads]
        DjangoLeadModel.objects.filter(pk__in=ids).update(created_at=created)
        DjangoLeadAttentionRepository(company_id=self.company.id).recompute(ids)

    def _alerts(self, notification_type="LEAD_NO_ACTION"):
        return DjangoNotificationModel.objects.filter(notification_type=notification_type)

    # -------------------------------------------------------------- tests
    def test_overdue_untouched_lead_notifies_once(self):
        lead = self._lead("Stale Sam")
        self._age(lead)
        self.assertEqual(self._use_case().execute(self.now), (1, 0))
        self.assertEqual(self._alerts().count(), 1)
        self.assertEqual(self._alerts().first().lead_id, lead.pk)
        self.assertEqual(self._use_case().execute(self.now), (0, 0))
        self.assertEqual(self._alerts().count(), 1)

    def test_flagged_statuses_never_notify(self):
        closed = self._lead("Closed One", lead_status="Closed")
        junk = self._lead("Junk One", lead_status="Junk Lead")
        self._age(closed, junk)
        self.assertEqual(self._use_case().execute(self.now), (0, 0))
        self.assertEqual(self._alerts().count(), 0)

    def test_planned_task_pushes_deadline(self):
        lead = self._lead("Planned Pat")
        self._age(lead)
        due = timezone.localdate() + timedelta(days=3)
        DjangoTaskModel.objects.create(
            company=self.company, subject="Follow up", due_date=due,
            owner=self.owner, created_by=self.owner, lead=lead,
        )
        lead.refresh_from_db()
        self.assertGreater(lead.next_action_due_at, self.now + timedelta(days=3))
        self.assertEqual(self._use_case().execute(self.now), (0, 0))
        later = self.now + timedelta(days=5)
        self.assertEqual(self._use_case().execute(later), (1, 0))

    def test_planned_call_pushes_deadline(self):
        lead = self._lead("Call Cleo")
        self._age(lead)
        DjangoCallModel.objects.create(
            company=self.company, lead=lead, owner=self.owner, created_by=self.owner,
            status=CallStatus.PLANNED.value,
            call_start_time=self.now + timedelta(days=2),
        )
        self.assertEqual(self._use_case().execute(self.now + timedelta(days=1)), (0, 0))
        self.assertEqual(self._use_case().execute(self.now + timedelta(days=4)), (1, 0))

    def test_many_due_leads_give_one_digest(self):
        leads = [self._lead(f"Bulk {i}") for i in range(LEAD_NO_ACTION_DIGEST_THRESHOLD + 2)]
        self._age(*leads)
        self.assertEqual(self._use_case().execute(self.now), (1, 0))
        self.assertEqual(self._alerts("LEAD_NO_ACTION_DIGEST").count(), 1)
        self.assertEqual(self._alerts().count(), 0)
        self.assertEqual(self._use_case().execute(self.now), (0, 0))

    def test_moving_planned_date_rearms_alert(self):
        lead = self._lead("Rearm Rita")
        self._age(lead)
        task = DjangoTaskModel.objects.create(
            company=self.company, subject="Call back",
            due_date=timezone.localdate() - timedelta(days=3),
            owner=self.owner, created_by=self.owner, lead=lead,
        )
        self.assertEqual(self._use_case().execute(self.now), (1, 0))
        task.due_date = timezone.localdate() + timedelta(days=1)
        task.save()
        self.assertEqual(self._use_case().execute(self.now), (0, 0))
        task.due_date = timezone.localdate() + timedelta(days=2)
        task.save()
        self.assertEqual(self._use_case().execute(self.now + timedelta(days=5)), (1, 0))
        self.assertEqual(self._alerts().count(), 2)

    def test_inactive_owner_is_marked_notified_without_notification(self):
        lead = self._lead("Orphan Ollie")
        self._age(lead)
        User.objects.filter(pk=self.owner.pk).update(is_active=False)
        self.assertEqual(self._use_case().execute(self.now), (0, 0))
        self.assertEqual(self._alerts().count(), 0)
        lead.refresh_from_db()
        self.assertEqual(lead.next_action_notified_for, lead.next_action_due_at)
        self.assertEqual(self._use_case().execute(self.now), (0, 0))

    def test_stale_rule_alerts_after_stale_days(self):
        self.company.lead_stale_days = 7
        self.company.save(update_fields=["lead_stale_days"])
        lead = self._lead("Quiet Quinn")
        self._age(lead, hours=24 * 30)
        DjangoCallModel.objects.create(
            company=self.company, lead=lead, owner=self.owner, created_by=self.owner,
            status=CallStatus.COMPLETED.value,
            call_start_time=self.now,
        )
        self.assertEqual(self._use_case().execute(self.now + timedelta(days=6)), (0, 0))
        self.assertEqual(self._use_case().execute(self.now + timedelta(days=8)), (1, 0))
