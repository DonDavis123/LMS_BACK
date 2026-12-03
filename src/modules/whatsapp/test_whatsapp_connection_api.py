from cryptography.fernet import Fernet
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from src.modules.companies.infrastructure.persistence.platform_audit_log_model import (
    PlatformAuditLogModel,
)
from src.modules.picklists.infrastructure.persistence.django_picklist_option_model import (
    DjangoPicklistOptionModel,
)
from src.modules.shared.tests.tenancy.factories import (
    authenticated_client,
    make_company,
    make_user,
)
from src.modules.users.infrastructure.persistence.models import User
from src.modules.whatsapp.infrastructure.persistence.django_whatsapp_models import (
    DjangoWhatsappConnectionModel,
)
from src.modules.whatsapp.infrastructure.security.fernet_key_cipher import (
    FernetApiKeyCipher,
)

SECRET = Fernet.generate_key().decode()
PLAIN_KEY = "provider-key-AAAA-1111-secret"
OTHER_KEY = "provider-key-BBBB-2222-secret"
COMPANY_URL = "/api/whatsapp/connection/"


def platform_url(company, suffix=""):
    return f"/api/platform/companies/{company.id}/whatsapp/{suffix}"


@override_settings(WHATSAPP_ENCRYPTION_KEY=SECRET)
class WhatsappConnectionTests(APITestCase):
    def setUp(self):
        self.company_a = make_company("WA A", "wa-a")
        self.company_b = make_company("WA B", "wa-b")
        self.super_a = make_user(self.company_a, User.Role.SUPERADMIN, "wa-super-a@example.com")
        self.admin_a = make_user(self.company_a, User.Role.ADMIN, "wa-admin-a@example.com")
        self.sales_a = make_user(self.company_a, User.Role.SALES_EXECUTIVE, "wa-sales-a@example.com")
        self.super_b = make_user(self.company_b, User.Role.SUPERADMIN, "wa-super-b@example.com")
        self.platform = make_user(None, User.Role.PLATFORM_SUPERADMIN, "wa-platform@example.com")

        self.op = authenticated_client(self.platform)
        self.sa = authenticated_client(self.super_a)
        self.sb = authenticated_client(self.super_b)

    def setup_connection(self, company, key=PLAIN_KEY, enabled=True):
        return self.op.put(
            platform_url(company),
            {
                "provider_base_url": "https://provider.example.com",
                "api_key": key,
                "whatsapp_number": "+919876543210",
                "is_enabled": enabled,
            },
            format="json",
        )

    # 1. role permission -------------------------------------------------

    def test_only_the_right_role_reaches_each_endpoint(self):
        self.setup_connection(self.company_a)

        client = authenticated_client(self.sales_a)
        self.assertEqual(client.get(COMPANY_URL).status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(client.put(COMPANY_URL, {}, format="json").status_code, 403)
        self.assertEqual(client.get("/api/whatsapp/sync-logs/").status_code, 403)

        for client in (self.sa, authenticated_client(self.admin_a)):
            self.assertEqual(client.get(COMPANY_URL).status_code, status.HTTP_200_OK)
            self.assertEqual(client.get("/api/whatsapp/sync-logs/").status_code, 200)

        # Company superadmins cannot use operator endpoints; the platform
        # admin has no company, so it cannot use the company ones.
        self.assertEqual(self.sa.get(platform_url(self.company_a)).status_code, 403)
        self.assertEqual(self.sa.post(platform_url(self.company_a, "test/")).status_code, 403)
        self.assertEqual(self.op.get(COMPANY_URL).status_code, 403)

    # 2. tenant isolation -----------------------------------------------

    def test_company_only_sees_and_changes_its_own_connection(self):
        self.setup_connection(self.company_a)
        self.setup_connection(self.company_b, key=OTHER_KEY)

        response = self.sa.put(
            COMPANY_URL,
            {
                "company_id": str(self.company_b.id),  # ignored: never read from body
                "name_prefix": "A Chat",
                "single_owner_id": str(self.super_a.id),
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["name_prefix"], "A Chat")

        b = DjangoWhatsappConnectionModel.objects.get(company=self.company_b)
        self.assertEqual(b.name_prefix, "WhatsApp Lead")
        self.assertEqual(self.sb.get(COMPANY_URL).data["name_prefix"], "WhatsApp Lead")

        # An owner of another company is not eligible, and looks "unknown".
        response = self.sa.put(
            COMPANY_URL, {"single_owner_id": str(self.super_b.id)}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    # 3. key uniqueness -------------------------------------------------

    def test_a_provider_key_links_to_one_company_only(self):
        self.assertEqual(self.setup_connection(self.company_a).status_code, 200)

        response = self.setup_connection(self.company_b)  # same key
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertNotIn(PLAIN_KEY, str(response.data))
        self.assertNotIn(self.company_a.name, str(response.data))

        # Rotating B onto A's key is refused too.
        self.setup_connection(self.company_b, key=OTHER_KEY)
        response = self.op.post(
            platform_url(self.company_b, "rotate-key/"),
            {"api_key": PLAIN_KEY},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    # 4. the key is never returned or logged -----------------------------

    def test_key_is_never_returned_or_written_to_the_audit_log(self):
        responses = [
            self.setup_connection(self.company_a),
            self.op.get(platform_url(self.company_a)),
            self.sa.get(COMPANY_URL),
            self.op.post(
                platform_url(self.company_a, "rotate-key/"),
                {"api_key": OTHER_KEY},
                format="json",
            ),
        ]
        for response in responses:
            self.assertEqual(response.status_code, 200)
            body = response.content.decode()
            for secret in (PLAIN_KEY, OTHER_KEY):
                self.assertNotIn(secret, body)
            self.assertNotIn("api_key_encrypted", body)
            self.assertNotIn("fingerprint", body)

        self.assertTrue(self.op.get(platform_url(self.company_a)).data["has_key"])

        audit = str(list(PlatformAuditLogModel.objects.values_list("metadata", flat=True)))
        self.assertNotIn(PLAIN_KEY, audit)
        self.assertNotIn(OTHER_KEY, audit)
        actions = set(PlatformAuditLogModel.objects.values_list("action", flat=True))
        self.assertIn("WHATSAPP_CONNECTION_UPDATED", actions)
        self.assertIn("WHATSAPP_KEY_ROTATED", actions)

    # 5. encryption round trip ------------------------------------------

    def test_key_is_stored_encrypted_and_decrypts_back(self):
        self.setup_connection(self.company_a)
        row = DjangoWhatsappConnectionModel.objects.get(company=self.company_a)

        self.assertNotIn(PLAIN_KEY, row.api_key_encrypted)
        self.assertEqual(
            FernetApiKeyCipher().decrypt(row.api_key_encrypted), PLAIN_KEY
        )
        self.assertEqual(row.api_key_fingerprint, FernetApiKeyCipher.fingerprint(PLAIN_KEY))

    # 6. enabling creates the lead source option (idempotently) ----------

    def test_enabling_adds_the_lead_source_option_once(self):
        self.setup_connection(self.company_a)
        # Saving again must not duplicate the option.
        self.op.put(platform_url(self.company_a), {"is_enabled": True}, format="json")

        options = DjangoPicklistOptionModel.objects.filter(
            company=self.company_a, module="leads", field="lead_source", value="WhatsApp"
        )
        self.assertEqual(options.count(), 1)
        self.assertFalse(
            DjangoPicklistOptionModel.objects.filter(
                company=self.company_b, value="WhatsApp"
            ).exists()
        )
