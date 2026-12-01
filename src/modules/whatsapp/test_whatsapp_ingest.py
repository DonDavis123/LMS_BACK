from datetime import datetime, timedelta, timezone
from unittest import mock

from cryptography.fernet import Fernet
from django.test import override_settings
from django.utils import timezone as dj_timezone
from rest_framework.test import APIClient, APITestCase

from src.modules.contacts.infrastructure.persistence.django_contact_model import (
    DjangoContactModel,
)
from src.modules.leads.application.dto.create_lead_dto import CreateLeadDTO
from src.modules.leads.application.dto.update_lead import UpdateLeadDTO
from src.modules.leads.application.use_cases.create_lead import CreateLeadUseCase
from src.modules.leads.application.use_cases.update_lead import UpdateLeadUseCase
from src.modules.leads.infrastructure.persistence.django_lead_model import (
    DjangoLeadModel,
)
from src.modules.leads.infrastructure.persistence.django_lead_repository import (
    DjangoLeadRepository,
)
from src.modules.shared.infrastructure.transactions.django_transaction_manager import (
    DjangoTransactionManager,
)
from src.modules.shared.tests.tenancy.factories import make_company, make_user
from src.modules.timeline.infrastructure.persistence.django_timeline_repository import (
    DjangoTimelineRepository,
)
from src.modules.timeline.infrastructure.timeline_recorder import DefaultTimelineRecorder
from src.modules.users.infrastructure.persistence.models import User
from src.modules.users.infrastructure.persistence.user_repository import (
    DjangoUserRepository,
)
from src.modules.whatsapp.application.interfaces.provider_client import (
    ProviderChat,
    ProviderError,
    ProviderPage,
    ProviderProbe,
    WhatsappProviderClient,
)
from src.modules.whatsapp.application.use_cases._common import ConflictError
from src.modules.whatsapp.application.use_cases.sync import (
    ConfirmFirstImportUseCase,
    GetFirstImportPreviewUseCase,
    IngestWhatsappChatsUseCase,
    SyncConnectionUseCase,
)
from src.modules.whatsapp.domain.entities.whatsapp_chat import ChatState
from src.modules.whatsapp.infrastructure.persistence.django_chat_repository import (
    DjangoWhatsappChatRepository,
)
from src.modules.whatsapp.infrastructure.persistence.django_connection_repository import (
    DjangoWhatsappConnectionRepository,
)
from src.modules.whatsapp.infrastructure.persistence.django_whatsapp_models import (
    DjangoWhatsappChatModel,
    DjangoWhatsappConnectionModel,
)
from src.modules.whatsapp.infrastructure.security.fernet_key_cipher import (
    FernetApiKeyCipher,
)
from src.modules.shared.infrastructure.persistence.django_contact_point_directory import (
    DjangoContactPointDirectory,
)

SECRET = Fernet.generate_key().decode()
CRON_SECRET = "cron-secret-for-tests"
KEY_A = "provider-key-AAAA-1111-secret"
KEY_B = "provider-key-BBBB-2222-secret"
CRON_URL = "/api/internal/whatsapp/sync/"
PHONE = "916585028139"  # the provider sends the number with its country code
T0 = datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc)


def chat(conversation_id="conv-1", phone=PHONE, last_at=T0, last="hello", first_at=T0):
    return ProviderChat(
        conversation_id=conversation_id,
        phone_full=phone,
        first_message="first hi",
        first_message_at=first_at,
        last_message=last,
        last_message_at=last_at,
    )


class FakeProvider(WhatsappProviderClient):
    """No network. Pages and failures are chosen per API key."""

    pages_by_key: dict = {}
    raise_provider_error: set = set()
    raise_unexpected: set = set()

    def probe(self, base_url, api_key):
        return ProviderProbe(True, 0, "Connection works.")

    def trigger_sync(self, base_url, api_key):
        if api_key in self.raise_unexpected:
            raise RuntimeError("boom")
        if api_key in self.raise_provider_error:
            raise ProviderError("The provider request failed.")

    def fetch_page(self, base_url, api_key, page):
        pages = self.pages_by_key.get(api_key, [[]])
        return ProviderPage(
            chats=pages[page - 1], invalid_rows=0, total=0, page=page, pages=len(pages)
        )


def make_connection(company, key, **extra):
    cipher = FernetApiKeyCipher(SECRET)
    return DjangoWhatsappConnectionModel.objects.create(
        company=company,
        is_enabled=True,
        provider_base_url="https://provider.example.com",
        api_key_encrypted=cipher.encrypt(key),
        api_key_fingerprint=cipher.fingerprint(key),
        whatsapp_number="+919876543210",
        **extra,
    )


def build_sync(company):
    """The real use cases and repositories with the fake provider."""
    company_id = company.id
    connections = DjangoWhatsappConnectionRepository(company_id=company_id)
    ingest = IngestWhatsappChatsUseCase(
        DjangoWhatsappChatRepository(company_id=company_id),
        connections,
        DjangoContactPointDirectory(company_id=company_id),
        DjangoTransactionManager(),
    )
    sync = SyncConnectionUseCase(connections, ingest, FakeProvider(), FernetApiKeyCipher)
    return connections, ingest, sync


@override_settings(WHATSAPP_ENCRYPTION_KEY=SECRET, WHATSAPP_CRON_SECRET=CRON_SECRET)
class WhatsappIngestTests(APITestCase):
    def setUp(self):
        FakeProvider.pages_by_key = {}
        FakeProvider.raise_provider_error = set()
        FakeProvider.raise_unexpected = set()
        self.company_a = make_company("Ing A", "ing-a")
        self.company_b = make_company("Ing B", "ing-b")
        self.super_a = make_user(self.company_a, User.Role.SUPERADMIN, "ing-super-a@example.com")
        self.conn_a = make_connection(self.company_a, KEY_A)

    def chats(self, company):
        return DjangoWhatsappChatModel.objects.filter(company=company)

    def real_sync(self, company=None):
        company = company or self.company_a
        DjangoWhatsappConnectionModel.objects.filter(company=company).update(
            first_import_confirmed_at=dj_timezone.now()
        )
        return build_sync(company)[2].execute("auto")

    # 1. lead plumbing ---------------------------------------------------

    def test_lead_create_keeps_the_whatsapp_fields_and_a_rename_clears_name_pending(self):
        repository = DjangoLeadRepository(company_id=self.company_a.id)
        recorder = DefaultTimelineRecorder(DjangoTimelineRepository(company_id=self.company_a.id))
        users = DjangoUserRepository(company_id=self.company_a.id)
        manager = DjangoTransactionManager()

        created = CreateLeadUseCase(repository, users, recorder, manager).execute(
            CreateLeadDTO(
                name="WhatsApp Lead 0001", title=None, company_name=None, email=None,
                mobile_number=None, phone="+916585028139", lead_source="WhatsApp",
                lead_status=None, industry=None, rating=None, website=None,
                number_of_employees=None, annual_revenue=None, owner_id=None,
                address=None, city=None, state=None, country=None, postal_code=None,
                description=None,
                whatsapp_conversation_id="conv-1", first_contacted_at=T0, name_pending=True,
            ),
            self.super_a.id,
        )
        row = DjangoLeadModel.objects.get(id=created.id)
        self.assertEqual(row.whatsapp_conversation_id, "conv-1")
        self.assertEqual(row.first_contacted_at, T0)
        self.assertTrue(row.name_pending)

        update = UpdateLeadUseCase(repository, users, recorder, manager)
        # Same name: still pending.
        update.execute(UpdateLeadDTO(lead_id=created.id, name="WhatsApp Lead 0001"), self.super_a.id)
        self.assertTrue(DjangoLeadModel.objects.get(id=created.id).name_pending)
        # A real name clears it.
        update.execute(UpdateLeadDTO(lead_id=created.id, name="Asha Nair"), self.super_a.id)
        row.refresh_from_db()
        self.assertEqual(row.name, "Asha Nair")
        self.assertFalse(row.name_pending)
        self.assertEqual(row.whatsapp_conversation_id, "conv-1")

    # 2. new chat --------------------------------------------------------

    def test_a_new_chat_is_pending_with_number_one_and_a_full_phone(self):
        FakeProvider.pages_by_key[KEY_A] = [[chat()]]
        log = self.real_sync()

        self.assertEqual(log["status"], "SUCCESS")
        self.assertEqual((log["found"], log["created"]), (1, 1))
        stored = self.chats(self.company_a).get()
        self.assertEqual(stored.state, ChatState.PENDING.value)
        self.assertEqual(stored.number, 1)
        self.assertEqual(stored.temp_name, "WhatsApp Lead 0001")
        self.assertEqual(stored.phone_e164, "+916585028139")
        self.conn_a.refresh_from_db()
        self.assertEqual(self.conn_a.next_lead_number, 2)

    # 3. idempotence and ordering ----------------------------------------

    def test_the_same_chat_twice_is_not_duplicated_and_older_never_wins(self):
        FakeProvider.pages_by_key[KEY_A] = [[chat(last="newest", last_at=T0)]]
        self.real_sync()

        # Older message: nothing changes.
        FakeProvider.pages_by_key[KEY_A] = [
            [chat(last="stale", last_at=T0 - timedelta(hours=1))]
        ]
        log = build_sync(self.company_a)[2].execute("auto")
        self.assertEqual(log["updated"], 0)
        self.assertEqual(self.chats(self.company_a).count(), 1)
        self.assertEqual(self.chats(self.company_a).get().last_message, "newest")

        # Newer message: only the last message moves; state and number stay.
        FakeProvider.pages_by_key[KEY_A] = [
            [chat(last="later", last_at=T0 + timedelta(hours=1), first_at=T0 + timedelta(days=1))]
        ]
        log = build_sync(self.company_a)[2].execute("auto")
        self.assertEqual((log["created"], log["updated"]), (0, 1))
        stored = self.chats(self.company_a).get()
        self.assertEqual(stored.last_message, "later")
        self.assertEqual(stored.first_message_at, T0)
        self.assertEqual(stored.number, 1)
        self.conn_a.refresh_from_db()
        self.assertEqual(self.conn_a.next_lead_number, 2)  # nothing re-numbered

    # 4. clients and possible merges -------------------------------------

    def test_a_known_contact_becomes_client_and_a_known_lead_a_possible_merge(self):
        now = dj_timezone.now()
        contact = DjangoContactModel.objects.create(
            company=self.company_a, contact_owner=self.super_a, name="Known Client",
            mobile="+91 90000 11111", created_by=self.super_a, created_at=now,
            modified_by=self.super_a, updated_at=now,
        )
        lead = DjangoLeadModel.objects.create(
            company=self.company_a, owner=self.super_a, name="Known Lead",
            phone="+91 80000 22222",
        )
        FakeProvider.pages_by_key[KEY_A] = [[
            chat("c-client", phone="919000011111"),
            chat("c-lead", phone="918000022222"),
            chat("c-new", phone="917000033333"),
        ]]
        log = self.real_sync()

        self.assertEqual(
            (log["created"], log["skipped_clients"], log["possible_merges"]), (2, 1, 1)
        )
        by_id = {c.conversation_id: c for c in self.chats(self.company_a)}
        self.assertEqual(by_id["c-client"].state, ChatState.CLIENT.value)
        self.assertEqual(by_id["c-client"].matched_record_type, "contact")
        self.assertEqual(by_id["c-client"].matched_record_id, contact.id)
        self.assertEqual(by_id["c-lead"].state, ChatState.PENDING.value)
        self.assertEqual(by_id["c-lead"].matched_record_type, "lead")
        self.assertEqual(by_id["c-lead"].matched_record_id, lead.id)
        # The client consumed no number: the two pending chats got 1 and 2.
        self.assertEqual(sorted(c.number for c in by_id.values() if c.state == "PENDING"), [1, 2])
        self.assertEqual(by_id["c-client"].number, 0)
        self.conn_a.refresh_from_db()
        self.assertEqual(self.conn_a.next_lead_number, 3)

    # 5. dry run, then confirm -------------------------------------------

    def test_the_first_sync_is_a_dry_run_and_confirm_imports_for_real(self):
        FakeProvider.pages_by_key[KEY_A] = [[chat("c1"), chat("c2", phone="917000033333")]]
        connections, _, sync = build_sync(self.company_a)

        log = sync.execute("auto")
        self.assertEqual(log["status"], "PREVIEW")
        self.assertEqual((log["found"], log["created"]), (2, 0))
        self.assertEqual(self.chats(self.company_a).count(), 0)
        self.conn_a.refresh_from_db()
        self.assertEqual(self.conn_a.next_lead_number, 1)  # no number was spent
        self.assertIsNone(self.conn_a.first_import_confirmed_at)
        self.assertIsNone(self.conn_a.sync_started_at)  # lease released
        self.assertEqual(self.conn_a.last_sync_status, "PREVIEW")
        self.assertEqual(self.conn_a.last_sync_summary["would_create"], 2)

        preview = GetFirstImportPreviewUseCase(connections, sync).execute()
        self.assertEqual(
            (preview["found"], preview["would_create"], preview["clients"]), (2, 2, 0)
        )

        confirmed = ConfirmFirstImportUseCase(connections, sync).execute()
        self.assertEqual(confirmed["status"], "SUCCESS")
        self.assertEqual(confirmed["created"], 2)
        self.assertEqual(self.chats(self.company_a).count(), 2)
        self.conn_a.refresh_from_db()
        self.assertIsNotNone(self.conn_a.first_import_confirmed_at)

        with self.assertRaises(ConflictError):  # already confirmed (409 in the API)
            ConfirmFirstImportUseCase(connections, sync).execute()

    # 6. tenant isolation ------------------------------------------------

    def test_the_same_phone_in_two_companies_stays_isolated(self):
        conn_b = make_connection(self.company_b, KEY_B, name_prefix="B Chat")
        FakeProvider.pages_by_key[KEY_A] = [[chat("same-conv")]]
        FakeProvider.pages_by_key[KEY_B] = [[chat("same-conv")]]
        self.real_sync(self.company_a)
        self.real_sync(self.company_b)

        a = self.chats(self.company_a).get()
        b = self.chats(self.company_b).get()
        self.assertNotEqual(a.id, b.id)
        self.assertEqual((a.number, b.number), (1, 1))  # each company counts alone
        self.assertEqual((a.temp_name, b.temp_name), ("WhatsApp Lead 0001", "B Chat 0001"))
        self.assertEqual(a.connection_id, self.conn_a.id)
        self.assertEqual(b.connection_id, conn_b.id)

        # A's contact does not make B's chat a client.
        now = dj_timezone.now()
        DjangoContactModel.objects.create(
            company=self.company_a, contact_owner=self.super_a, name="A only",
            mobile="+91 70000 44444", created_by=self.super_a, created_at=now,
            modified_by=self.super_a, updated_at=now,
        )
        FakeProvider.pages_by_key[KEY_B] = [[chat("b-2", phone="917000044444")]]
        build_sync(self.company_b)[2].execute("auto")
        self.assertEqual(self.chats(self.company_b).get(conversation_id="b-2").state, "PENDING")

    # 7. cron ------------------------------------------------------------

    def test_cron_needs_the_secret_and_one_failing_company_does_not_stop_another(self):
        make_connection(self.company_b, KEY_B)
        now = dj_timezone.now()
        DjangoWhatsappConnectionModel.objects.update(first_import_confirmed_at=now)
        FakeProvider.pages_by_key[KEY_A] = [[chat("cron-1")]]
        FakeProvider.pages_by_key[KEY_B] = [[chat("cron-2")]]
        client = APIClient()

        self.assertEqual(client.post(CRON_URL).status_code, 401)
        self.assertEqual(client.post(CRON_URL, HTTP_X_CRON_SECRET="wrong").status_code, 401)
        self.assertEqual(client.get(CRON_URL, HTTP_X_CRON_SECRET=CRON_SECRET).status_code, 405)

        # B blows up unexpectedly; A is still synced and the scheduler sees a 500.
        FakeProvider.raise_unexpected = {KEY_B}
        with mock.patch(
            "src.modules.whatsapp.presentation.api.dependencies."
            "whatsapp_dependencies.HttpProviderClient",
            FakeProvider,
        ):
            response = client.post(CRON_URL, HTTP_X_CRON_SECRET=CRON_SECRET)
            self.assertEqual(response.status_code, 500)
            self.assertEqual(response.data["failed_companies"], 1)
            self.assertEqual(self.chats(self.company_a).count(), 1)
            self.assertEqual(self.chats(self.company_b).count(), 0)
            # The failed company released its lease.
            self.assertIsNone(
                DjangoWhatsappConnectionModel.objects.get(company=self.company_b).sync_started_at
            )

            # B recovers: everything is fine and the counts are returned.
            FakeProvider.raise_unexpected = set()
            response = client.post(CRON_URL, HTTP_X_CRON_SECRET=CRON_SECRET)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data["status"], "processed")
            self.assertEqual(response.data["companies_synced"], 2)
            self.assertEqual(response.data["chats_created"], 1)  # only B's chat is new
            self.assertEqual(response.data["failures"], 0)

        # The key never leaks into the response.
        self.assertNotIn(KEY_B, str(response.data))
