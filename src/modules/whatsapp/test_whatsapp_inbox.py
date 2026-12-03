from datetime import datetime, timedelta, timezone

from django.db.models import F
from django.test import override_settings
from django.utils import timezone as dj_timezone
from rest_framework import status
from rest_framework.test import APITestCase

from src.modules.contacts.infrastructure.persistence.django_contact_model import (
    DjangoContactModel,
)
from src.modules.leads.infrastructure.persistence.django_lead_model import (
    DjangoLeadModel,
)
from src.modules.picklists.infrastructure.persistence.django_picklist_repository import (
    DjangoPicklistRepository,
)
from src.modules.shared.tests.tenancy.factories import (
    authenticated_client,
    make_company,
    make_user,
)
from src.modules.timeline.infrastructure.persistence.models.timeline_event import (
    TimelineEvent,
)
from src.modules.users.infrastructure.persistence.models import User
from src.modules.whatsapp.application.use_cases._common import (
    NOT_ENABLED,
    ensure_lead_source_option,
)
from src.modules.whatsapp.infrastructure.persistence.django_whatsapp_models import (
    DjangoWhatsappBulkBatchModel,
    DjangoWhatsappChatModel,
    DjangoWhatsappConnectionModel,
    DjangoWhatsappRotationOwnerModel,
)

INBOX = "/api/whatsapp/inbox/"
T0 = datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc)
_phones = iter(range(7_000_000_000, 8_000_000_000))


def next_phone():
    return f"+91{next(_phones)}"


def make_connection(company, owner, enabled=True, key="k"):
    connection = DjangoWhatsappConnectionModel.objects.create(
        company=company,
        is_enabled=enabled,
        provider_base_url="https://provider.example.com",
        api_key_fingerprint=f"fp-{company.slug}-{key}",
        single_owner=owner,
    )
    # The lead source must be a valid option of the company's picklist.
    ensure_lead_source_option(DjangoPicklistRepository(company_id=company.id), "WhatsApp")
    return connection


_numbers = iter(range(1, 100_000))


def make_chat(company, connection, **extra):
    number = next(_numbers)
    values = dict(
        company=company,
        connection=connection,
        conversation_id=f"conv-{number}",
        phone_e164=next_phone(),
        first_message=f"hello from {number}",
        first_message_at=T0 + timedelta(minutes=number),
        last_message="last",
        last_message_at=T0 + timedelta(minutes=number),
        temp_name=f"WhatsApp Lead {number:04d}",
        number=number,
    )
    values.update(extra)
    return DjangoWhatsappChatModel.objects.create(**values)


class WhatsappInboxTests(APITestCase):
    def setUp(self):
        self.company_a = make_company("Inbox A", "inbox-a")
        self.company_b = make_company("Inbox B", "inbox-b")
        self.company_c = make_company("Inbox C", "inbox-c")
        self.super_a = make_user(self.company_a, User.Role.SUPERADMIN, "in-super-a@example.com")
        self.admin_a = make_user(self.company_a, User.Role.ADMIN, "in-admin-a@example.com")
        self.admin_a2 = make_user(self.company_a, User.Role.ADMIN, "in-admin-a2@example.com")
        self.sales_a = make_user(self.company_a, User.Role.SALES_EXECUTIVE, "in-sales-a@example.com")
        self.super_b = make_user(self.company_b, User.Role.SUPERADMIN, "in-super-b@example.com")
        self.super_c = make_user(self.company_c, User.Role.SUPERADMIN, "in-super-c@example.com")

        self.conn_a = make_connection(self.company_a, self.admin_a)
        self.conn_b = make_connection(self.company_b, self.super_b)
        self.conn_c = make_connection(self.company_c, self.super_c, enabled=False)

        self.sa = authenticated_client(self.super_a)
        self.sb = authenticated_client(self.super_b)

    def chat(self, **extra):
        return make_chat(self.company_a, self.conn_a, **extra)

    def approve(self, chat, **body):
        return self.sa.post(f"{INBOX}{chat.id}/approve/", body, format="json")

    def execute(self, **body):
        return self.sa.post(f"{INBOX}bulk/execute/", body, format="json")

    # 1. who may use it --------------------------------------------------

    def test_only_an_admin_or_superadmin_of_an_enabled_company_gets_in(self):
        chat = self.chat()
        sales = authenticated_client(self.sales_a)
        self.assertEqual(sales.get(INBOX).status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(sales.get(f"{INBOX}summary/").status_code, 403)
        self.assertEqual(sales.post(f"{INBOX}{chat.id}/restore/").status_code, 403)
        self.assertEqual(
            sales.post(f"{INBOX}bulk/preview/", {"action": "reject", "ids": [str(chat.id)]},
                       format="json").status_code,
            403,
        )

        admin = authenticated_client(self.admin_a)
        self.assertEqual(admin.get(INBOX).status_code, status.HTTP_200_OK)
        self.assertEqual(admin.get(f"{INBOX}summary/").status_code, 200)

        response = self.sa.get(INBOX)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["counts"]["pending"], 1)
        self.assertEqual(response.data["results"][0]["phone"], chat.phone_e164)
        self.assertEqual(response.data["pagination"]["total"], 1)

        # Switched off by the platform operator: 403 with the usual message.
        disabled = authenticated_client(self.super_c)
        response = disabled.get(INBOX)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["detail"], NOT_ENABLED)

    # 2. tenant isolation ------------------------------------------------

    def test_another_companys_chat_batch_and_lead_look_unknown(self):
        other = make_chat(self.company_b, self.conn_b)
        other_lead = DjangoLeadModel.objects.create(
            company=self.company_b, owner=self.super_b, name="B lead", phone=next_phone()
        )
        batch = DjangoWhatsappBulkBatchModel.objects.create(
            company=self.company_b, action="REJECT", actor=self.super_b
        )
        mine = self.chat()

        self.assertEqual(self.sa.get(f"{INBOX}{other.id}/").status_code, 404)
        for suffix in ("approve/", "reject/", "restore/"):
            response = self.sa.post(f"{INBOX}{other.id}/{suffix}", {"reason": "SPAM"}, format="json")
            self.assertEqual(response.status_code, 404, suffix)
            self.assertEqual(response.data["detail"], "Chat not found.")
        merge = self.sa.post(f"{INBOX}{other.id}/merge/", {"lead_id": str(other_lead.id)},
                             format="json")
        self.assertEqual(merge.status_code, 404)

        # A's own chat cannot be merged into B's lead either.
        merge = self.sa.post(f"{INBOX}{mine.id}/merge/", {"lead_id": str(other_lead.id)},
                             format="json")
        self.assertEqual(merge.status_code, 400)

        # Bulk: B's id matches nothing, and nothing of B changes.
        selection = {"action": "reject", "ids": [str(other.id)]}
        preview = self.sa.post(f"{INBOX}bulk/preview/", selection, format="json")
        self.assertEqual(preview.data["total_matched"], 0)
        response = self.execute(**selection, reason="SPAM", confirm_count=0)
        self.assertEqual(response.status_code, 400)

        self.assertEqual(
            self.sa.post(f"{INBOX}bulk/{batch.id}/undo/").status_code, 404
        )
        other.refresh_from_db()
        self.assertEqual(other.state, "PENDING")
        self.assertEqual([row["id"] for row in self.sa.get(INBOX).data["results"]],
                         [str(mine.id)])

    # 3. approve ---------------------------------------------------------

    def test_approve_creates_a_linked_lead_and_rotation_moves_only_on_success(self):
        chat = self.chat()
        response = self.approve(chat)
        self.assertEqual(response.status_code, 200, response.data)

        lead = DjangoLeadModel.objects.get(id=response.data["lead"]["id"])
        self.assertEqual(lead.phone, chat.phone_e164)
        self.assertEqual(lead.name, chat.temp_name)
        self.assertTrue(lead.name_pending)
        self.assertEqual(lead.lead_source, "WhatsApp")
        self.assertEqual(lead.owner_id, self.admin_a.id)  # the connection's single owner
        self.assertEqual(lead.whatsapp_conversation_id, chat.conversation_id)
        self.assertEqual(lead.first_contacted_at, chat.first_message_at)
        self.assertEqual(lead.description, chat.first_message)

        chat.refresh_from_db()
        self.assertEqual((chat.state, chat.lead_id), ("APPROVED", lead.id))
        self.assertEqual((chat.reviewed_by_id, chat.reviewed_at is not None),
                         (self.super_a.id, True))
        self.assertEqual(response.data["chat"]["state"], "approved")
        self.assertEqual(response.data["chat"]["lead"]["id"], str(lead.id))
        event = TimelineEvent.objects.get(event_type="LEAD_CREATED_FROM_WHATSAPP")
        self.assertEqual(event.actor_id, self.super_a.id)  # the reviewer

        # Approving again is refused.
        self.assertEqual(self.approve(chat).status_code, 400)

        # A real name clears name_pending; rotation hands out owners in order.
        DjangoWhatsappRotationOwnerModel.objects.create(
            connection=self.conn_a, user=self.admin_a, position=0)
        DjangoWhatsappRotationOwnerModel.objects.create(
            connection=self.conn_a, user=self.admin_a2, position=1)
        DjangoWhatsappConnectionModel.objects.filter(id=self.conn_a.id).update(
            assignment_mode="ROTATION")
        first, second = self.approve(self.chat(), name="Real Person"), self.approve(self.chat())
        owners = [DjangoLeadModel.objects.get(id=r.data["lead"]["id"]).owner_id
                  for r in (first, second)]
        self.assertEqual(owners, [self.admin_a.id, self.admin_a2.id])
        self.assertFalse(DjangoLeadModel.objects.get(id=first.data["lead"]["id"]).name_pending)
        self.conn_a.refresh_from_db()
        self.assertEqual(self.conn_a.last_assigned_position, 1)

        # An explicit owner wins and leaves the pointer alone.
        third = self.approve(self.chat(), owner_id=str(self.admin_a.id))
        self.assertEqual(
            DjangoLeadModel.objects.get(id=third.data["lead"]["id"]).owner_id, self.admin_a.id)
        self.conn_a.refresh_from_db()
        self.assertEqual(self.conn_a.last_assigned_position, 1)
        # ... and an owner of another company is refused.
        self.assertEqual(self.approve(self.chat(), owner_id=str(self.super_b.id)).status_code, 400)

    # 4. approve conflicts -----------------------------------------------

    def test_approve_conflicts_with_a_contact_or_lead(self):
        chat = self.chat()
        now = dj_timezone.now()
        contact = DjangoContactModel.objects.create(
            company=self.company_a, contact_owner=self.super_a, name="Old Client",
            mobile=chat.phone_e164, created_by=self.super_a, created_at=now,
            modified_by=self.super_a, updated_at=now,
        )
        response = self.approve(chat)
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(response.data["code"], "CLIENT_EXISTS")
        self.assertEqual(response.data["matched_record"]["type"], "contact")
        self.assertEqual(response.data["matched_record"]["id"], contact.id)
        self.assertEqual(response.data["matched_record"]["name"], "Old Client")
        chat.refresh_from_db()  # the CLIENT flag was committed despite the 409
        self.assertEqual((chat.state, chat.matched_record_id), ("CLIENT", contact.id))
        self.assertFalse(DjangoLeadModel.objects.filter(company=self.company_a).exists())
        self.assertEqual(self.sa.get(f"{INBOX}{chat.id}/").data["matched_record"]["name"],
                         "Old Client")
        # A client chat is read-only.
        self.assertEqual(self.approve(chat).status_code, 400)

        phone = next_phone()
        lead = DjangoLeadModel.objects.create(
            company=self.company_a, owner=self.super_a, name="Known Lead", phone=phone)
        other = self.chat(phone_e164=phone, matched_record_type="lead", matched_record_id=lead.id)
        response = self.approve(other)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "LEAD_EXISTS")
        other.refresh_from_db()
        self.assertEqual(other.state, "PENDING")  # no change
        self.assertTrue(self.sa.get(f"{INBOX}{other.id}/").data["possible_duplicate"])

    # 5. merge -----------------------------------------------------------

    def test_merge_only_appends_to_the_description(self):
        lead = DjangoLeadModel.objects.create(
            company=self.company_a, owner=self.admin_a2, name="Existing",
            phone=next_phone(), description="old notes", lead_status="None",
        )
        chat = self.chat(first_message="Do you ship to Pune?")
        response = self.sa.post(f"{INBOX}{chat.id}/merge/", {"lead_id": str(lead.id)},
                                format="json")
        self.assertEqual(response.status_code, 200, response.data)

        lead.refresh_from_db()
        self.assertTrue(lead.description.startswith("old notes\n\n--- "))
        self.assertTrue(lead.description.endswith(" ---\nDo you ship to Pune?"))
        self.assertEqual((lead.owner_id, lead.lead_status, lead.name),
                         (self.admin_a2.id, "None", "Existing"))
        chat.refresh_from_db()
        self.assertEqual((chat.state, chat.lead_id), ("MERGED", lead.id))
        self.assertTrue(TimelineEvent.objects.filter(event_type="LEAD_WHATSAPP_MERGED").exists())

        # Only pending chats merge; a deleted or converted lead is refused.
        self.assertEqual(
            self.sa.post(f"{INBOX}{chat.id}/merge/", {"lead_id": str(lead.id)},
                         format="json").status_code, 400)
        DjangoLeadModel.objects.filter(id=lead.id).update(is_deleted=True)
        self.assertEqual(
            self.sa.post(f"{INBOX}{self.chat().id}/merge/", {"lead_id": str(lead.id)},
                         format="json").status_code, 400)

    # 6. bulk selection ----------------------------------------------------

    def test_select_all_matching_goes_beyond_one_page_and_skips_possible_duplicates(self):
        chats = [self.chat(first_message=f"bulkmsg {i}") for i in range(30)]
        duplicates = chats[:2]
        for chat in duplicates:
            DjangoWhatsappChatModel.objects.filter(id=chat.id).update(
                matched_record_type="lead", matched_record_id=chats[5].id)
        rejected = chats[2]
        DjangoWhatsappChatModel.objects.filter(id=rejected.id).update(state="REJECTED")
        excluded = chats[3]

        selection = {
            "action": "approve",
            "select_all_matching": True,
            "filters": {"search": "bulkmsg"},
            "excluded_ids": [str(excluded.id)],
        }
        preview = self.sa.post(f"{INBOX}bulk/preview/", selection, format="json").data
        # 30 - 1 rejected (select_all forces PENDING) - 1 excluded = 28 matched.
        self.assertEqual(preview["total_matched"], 28)
        self.assertEqual(preview["possible_duplicates_skipped"], 2)
        self.assertEqual((preview["actionable"], preview["will_create"]), (26, 26))
        self.assertEqual((preview["over_cap"], preview["cap"]), (False, 500))

        response = self.execute(**selection, use_default_assignment=True, confirm_count=26)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["created"], 26)  # more than the 25 of a page
        self.assertEqual(response.data["possible_duplicates_skipped"], 2)
        self.assertEqual((response.data["failed"], response.data["failures"]), (0, []))
        self.assertEqual(DjangoLeadModel.objects.filter(company=self.company_a).count(), 26)

        states = {c.id: DjangoWhatsappChatModel.objects.get(id=c.id).state for c in chats}
        self.assertEqual(states[rejected.id], "REJECTED")
        self.assertEqual(states[excluded.id], "PENDING")
        self.assertTrue(all(states[c.id] == "PENDING" for c in duplicates))
        batch = DjangoWhatsappBulkBatchModel.objects.get(id=response.data["batch_id"])
        self.assertEqual((batch.action, batch.actor_id, batch.counts["created"]),
                         ("APPROVE", self.super_a.id, 26))

    # 7. safeguards ---------------------------------------------------------

    def test_count_mismatch_is_409_and_the_cap_is_400(self):
        chats = [self.chat() for _ in range(3)]
        body = {"action": "reject", "ids": [str(c.id) for c in chats], "reason": "SPAM"}

        response = self.execute(**body, confirm_count=2)
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual((response.data["code"], response.data["actionable"]),
                         ("COUNT_CHANGED", 3))
        self.assertFalse(DjangoWhatsappBulkBatchModel.objects.exists())

        with override_settings(WHATSAPP_BULK_MAX_ACTION=2):
            preview = self.sa.post(f"{INBOX}bulk/preview/", body, format="json").data
            self.assertEqual((preview["over_cap"], preview["cap"]), (True, 2))
            response = self.execute(**body, confirm_count=3)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["detail"], "Too many chats. Narrow the filter.")
        self.assertFalse(DjangoWhatsappBulkBatchModel.objects.exists())
        self.assertEqual(
            DjangoWhatsappChatModel.objects.filter(company=self.company_a, state="PENDING").count(), 3)

        # OTHER needs a note.
        self.assertEqual(self.execute(**body | {"reason": "OTHER"}, confirm_count=3).status_code, 400)

    # 8. undo ------------------------------------------------------------------

    def test_undo_a_reject_batch_and_an_approve_batch(self):
        chats = [self.chat() for _ in range(3)]
        ids = [str(c.id) for c in chats]
        response = self.execute(action="reject", ids=ids, reason="SPAM", note="x", confirm_count=3)
        self.assertEqual((response.status_code, response.data["rejected"]), (200, 3))
        self.assertEqual(self.sa.get(f"{INBOX}{ids[0]}/").data["reject_reason"], "SPAM")

        undo = self.sa.post(f"{INBOX}bulk/{response.data['batch_id']}/undo/")
        self.assertEqual(undo.status_code, 200, undo.data)
        self.assertEqual((undo.data["undone"], undo.data["not_undone"]), (3, []))
        for chat in chats:
            chat.refresh_from_db()
            self.assertEqual((chat.state, chat.reject_reason, chat.batch_id), ("PENDING", "", None))
        again = self.sa.post(f"{INBOX}bulk/{response.data['batch_id']}/undo/")
        self.assertEqual(again.status_code, status.HTTP_409_CONFLICT)

        # Approve batch: one lead is "edited later" (its created_at is moved
        # back, as the 5 second window is too short to wait for in a test).
        response = self.execute(action="approve", ids=ids[:2], use_default_assignment=True,
                                confirm_count=2)
        self.assertEqual(response.data["created"], 2)
        first, second = (DjangoWhatsappChatModel.objects.get(id=i) for i in ids[:2])
        DjangoLeadModel.objects.filter(id=second.lead_id).update(
            created_at=F("created_at") - timedelta(minutes=5))

        undo = self.sa.post(f"{INBOX}bulk/{response.data['batch_id']}/undo/")
        self.assertEqual(undo.status_code, 200, undo.data)
        self.assertEqual(undo.data["undone"], 1)
        self.assertEqual(
            [(r["lead_id"], r["chat_id"]) for r in undo.data["not_undone"]],
            [(second.lead_id, second.id)],
        )
        untouched_lead = DjangoLeadModel.objects.get(id=first.lead_id)
        self.assertTrue(untouched_lead.is_deleted)
        self.assertFalse(DjangoLeadModel.objects.get(id=second.lead_id).is_deleted)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.state, first.lead_id), ("PENDING", None))
        self.assertEqual((second.state, second.lead_id is not None), ("APPROVED", True))
