"""A WhatsApp sync that finds new leads notifies the company's superadmins."""

from unittest import mock

from cryptography.fernet import Fernet
from django.test import override_settings
from django.utils import timezone as dj_timezone
from rest_framework.test import APIClient, APITestCase

from src.modules.notifications.infrastructure.persistence.models import (
    DjangoNotificationModel,
)
from src.modules.shared.tests.tenancy.factories import (
    authenticated_client,
    make_company,
    make_user,
)
from src.modules.users.infrastructure.persistence.models import User
from src.modules.whatsapp.application.use_cases.sync import SyncConnectionUseCase
from src.modules.whatsapp.infrastructure.notifications.new_leads_notifier import (
    SuperadminNewLeadsNotifier,
)
from src.modules.whatsapp.infrastructure.persistence.django_whatsapp_models import (
    DjangoWhatsappConnectionModel,
)
from src.modules.whatsapp.infrastructure.security.fernet_key_cipher import (
    FernetApiKeyCipher,
)
from src.modules.whatsapp.test_whatsapp_ingest import (
    CRON_SECRET,
    CRON_URL,
    KEY_A,
    KEY_B,
    FakeProvider,
    build_sync,
    chat,
    make_connection,
)

SECRET = Fernet.generate_key().decode()
TYPE = "WHATSAPP_NEW_LEADS"


@override_settings(WHATSAPP_ENCRYPTION_KEY=SECRET, WHATSAPP_CRON_SECRET=CRON_SECRET)
class WhatsappNewLeadsNotificationTests(APITestCase):
    def setUp(self):
        FakeProvider.pages_by_key = {}
        FakeProvider.raise_provider_error = set()
        FakeProvider.raise_unexpected = set()
        # The helpers in test_whatsapp_ingest encrypt with their own key.
        from src.modules.whatsapp.test_whatsapp_ingest import SECRET as INGEST_SECRET

        self._ingest_secret = override_settings(WHATSAPP_ENCRYPTION_KEY=INGEST_SECRET)
        self._ingest_secret.enable()
        self.addCleanup(self._ingest_secret.disable)

        self.company = make_company("Notify A", "notify-a")
        self.other_company = make_company("Notify B", "notify-b")
        self.super_one = make_user(self.company, User.Role.SUPERADMIN, "n-super1@example.com")
        self.super_two = make_user(self.company, User.Role.SUPERADMIN, "n-super2@example.com")
        self.admin = make_user(self.company, User.Role.ADMIN, "n-admin@example.com")
        self.inactive_super = make_user(
            self.company, User.Role.SUPERADMIN, "n-off@example.com", is_active=False
        )
        self.other_super = make_user(
            self.other_company, User.Role.SUPERADMIN, "n-other@example.com"
        )
        self.connection = make_connection(self.company, KEY_A)

    # helpers -------------------------------------------------------------

    def confirmed_sync(self, notifier="default"):
        DjangoWhatsappConnectionModel.objects.filter(company=self.company).update(
            first_import_confirmed_at=dj_timezone.now()
        )
        connections, ingest, sync = build_sync(self.company)
        if notifier == "default":
            notifier = SuperadminNewLeadsNotifier(self.company.id)
        sync.new_leads_notifier = notifier
        return sync

    def notifications(self, **filters):
        return DjangoNotificationModel.objects.filter(notification_type=TYPE, **filters)

    # tests ---------------------------------------------------------------

    def test_new_leads_notify_each_active_admin_and_superadmin_of_that_company_only(self):
        FakeProvider.pages_by_key[KEY_A] = [[chat("c1"), chat("c2", phone="917000033333")]]

        log = self.confirmed_sync().execute("auto")

        self.assertEqual((log["status"], log["created"]), ("SUCCESS", 2))
        recipients = set(self.notifications().values_list("user__email", flat=True))
        self.assertEqual(recipients, {"n-super1@example.com", "n-super2@example.com", "n-admin@example.com"})

        note = self.notifications(user=self.super_one).get()
        self.assertEqual(note.title, "New WhatsApp leads")
        self.assertIn("2 new WhatsApp leads", note.message)
        self.assertFalse(note.is_read)
        self.assertEqual(note.company_id, self.company.id)

    def test_one_new_lead_reads_in_the_singular(self):
        FakeProvider.pages_by_key[KEY_A] = [[chat("only-one")]]

        self.confirmed_sync().execute("auto")

        message = self.notifications(user=self.super_one).get().message
        self.assertIn("1 new WhatsApp lead found", message)
        self.assertNotIn("leads found", message)

    def test_a_dry_run_notifies_nobody(self):
        FakeProvider.pages_by_key[KEY_A] = [[chat("c1")]]
        _, _, sync = build_sync(self.company)  # first import not confirmed yet
        sync.new_leads_notifier = SuperadminNewLeadsNotifier(self.company.id)

        log = sync.execute("auto")

        self.assertEqual(log["status"], "PREVIEW")
        self.assertEqual(self.notifications().count(), 0)

    def test_a_sync_without_new_leads_notifies_nobody_and_a_later_one_does(self):
        FakeProvider.pages_by_key[KEY_A] = [[chat("c1")]]
        sync = self.confirmed_sync()
        sync.execute("auto")
        self.assertEqual(self.notifications(user=self.super_one).count(), 1)

        sync.execute("auto")  # same chat again: nothing new
        self.assertEqual(self.notifications(user=self.super_one).count(), 1)

        FakeProvider.pages_by_key[KEY_A] = [[chat("c1"), chat("c3", phone="917000044444")]]
        sync.execute("auto")  # one genuinely new chat
        self.assertEqual(self.notifications(user=self.super_one).count(), 2)

    def test_a_failing_notifier_never_fails_the_sync(self):
        FakeProvider.pages_by_key[KEY_A] = [[chat("c1")]]
        boom = mock.Mock(side_effect=RuntimeError("notification store down"))

        with self.assertLogs(
            "src.modules.whatsapp.application.use_cases.sync", level="ERROR"
        ):
            log = self.confirmed_sync(notifier=boom).execute("auto")

        boom.assert_called_once_with(1)
        self.assertEqual((log["status"], log["created"]), ("SUCCESS", 1))
        # The lease was still released.
        self.connection.refresh_from_db()
        self.assertIsNone(self.connection.sync_started_at)

    def test_one_failing_recipient_does_not_stop_the_others(self):
        FakeProvider.pages_by_key[KEY_A] = [[chat("c1")]]
        from src.modules.notifications.application.use_cases import (
            create_notification as module,
        )

        real = module.CreateNotificationUseCase.execute

        def flaky(this, data):
            if data.user_id == self.super_one.id:
                raise ValueError("boom")
            return real(this, data)

        with mock.patch.object(module.CreateNotificationUseCase, "execute", flaky):
            with self.assertLogs(
                "src.modules.whatsapp.infrastructure.notifications.new_leads_notifier",
                level="ERROR",
            ):
                self.confirmed_sync().execute("auto")

        self.assertEqual(self.notifications(user=self.super_one).count(), 0)
        self.assertEqual(self.notifications(user=self.super_two).count(), 1)

    def test_the_cron_notifies_and_the_bell_endpoint_returns_it(self):
        make_connection(self.other_company, KEY_B)
        DjangoWhatsappConnectionModel.objects.update(
            first_import_confirmed_at=dj_timezone.now()
        )
        FakeProvider.pages_by_key[KEY_A] = [[chat("cron-1")]]
        FakeProvider.pages_by_key[KEY_B] = [[chat("cron-2"), chat("cron-3", phone="917000055555")]]

        with mock.patch(
            "src.modules.whatsapp.presentation.api.dependencies."
            "whatsapp_dependencies.HttpProviderClient",
            FakeProvider,
        ):
            response = APIClient().post(CRON_URL, HTTP_X_CRON_SECRET=CRON_SECRET)
        self.assertEqual(response.status_code, 200)

        # Each company's superadmin hears about that company's own count.
        mine = self.notifications(user=self.super_one).get()
        theirs = self.notifications(user=self.other_super).get()
        self.assertIn("1 new WhatsApp lead", mine.message)
        self.assertIn("2 new WhatsApp leads", theirs.message)
        self.assertEqual(self.notifications(user=self.admin).count(), 0)

        # This is exactly what the frontend bell polls.
        listed = authenticated_client(self.super_one).get("/api/notifications/")
        self.assertEqual(listed.status_code, 200)
        items = [n for n in listed.data if n["notification_type"] == TYPE]
        self.assertEqual(len(items), 1)
        self.assertFalse(items[0]["is_read"])
        self.assertEqual(items[0]["title"], "New WhatsApp leads")

    def test_the_api_sends_the_plain_type_value_for_every_type(self):
        # Regression: str() of the enum used to leak out as
        # "NotificationType.REMINDER", which no client can match against.
        DjangoNotificationModel.objects.create(
            notification_type="REMINDER",
            title="Call back",
            message="m",
            user=self.super_one,
            company=self.company,
            scheduled_for=dj_timezone.now(),
            expires_at=dj_timezone.now() + dj_timezone.timedelta(days=1),
        )
        FakeProvider.pages_by_key[KEY_A] = [[chat("c1")]]
        self.confirmed_sync().execute("auto")

        listed = authenticated_client(self.super_one).get("/api/notifications/")
        self.assertEqual(
            sorted(n["notification_type"] for n in listed.data),
            ["REMINDER", "WHATSAPP_NEW_LEADS"],
        )
