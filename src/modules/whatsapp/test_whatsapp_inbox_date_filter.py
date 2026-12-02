from datetime import datetime

from django.utils import timezone as dj_timezone
from rest_framework.test import APITestCase

from src.modules.shared.tests.tenancy.factories import (
    authenticated_client,
    make_company,
    make_user,
)
from src.modules.users.infrastructure.persistence.models import User
from src.modules.whatsapp.infrastructure.persistence.django_whatsapp_models import (
    DjangoWhatsappChatModel,
)
from src.modules.whatsapp.test_whatsapp_inbox import make_chat, make_connection

INBOX = "/api/whatsapp/inbox/"


def at(day, hour=12, minute=0):
    """A moment on the given November 2026 day, in the project's time zone."""
    return dj_timezone.make_aware(datetime(2026, 11, day, hour, minute))


class WhatsappInboxDateFilterTests(APITestCase):
    """`date_from` / `date_to` are inclusive whole days on first_message_at."""

    def setUp(self):
        self.company = make_company("Dates A", "dates-a")
        self.owner = make_user(self.company, User.Role.ADMIN, "dt-admin@example.com")
        self.superadmin = make_user(self.company, User.Role.SUPERADMIN, "dt-super@example.com")
        self.connection = make_connection(self.company, self.owner)
        self.client_a = authenticated_client(self.superadmin)

        self.early = self.chat(at(1, 0, 0))  # first minute of the 1st
        self.mid = self.chat(at(5))
        self.late = self.chat(at(10, 23, 59))  # last minute of the 10th
        self.after = self.chat(at(11, 0, 0))  # first minute of the 11th
        self.undated = self.chat(None)
        # One chat in another tab, inside the range, to test the counts.
        self.rejected = self.chat(at(5, 15))
        DjangoWhatsappChatModel.objects.filter(id=self.rejected.id).update(state="REJECTED")

    def chat(self, first_message_at):
        return make_chat(
            self.company,
            self.connection,
            first_message_at=first_message_at,
            last_message_at=first_message_at,
        )

    def ids(self, **params):
        response = self.client_a.get(INBOX, {"state": "pending", **params})
        self.assertEqual(response.status_code, 200, response.data)
        return {row["id"] for row in response.data["results"]}, response

    def test_no_dates_returns_everything_in_the_tab(self):
        ids, _ = self.ids()
        self.assertEqual(len(ids), 5)

    def test_a_range_includes_both_end_days_whole(self):
        ids, response = self.ids(date_from="2026-11-01", date_to="2026-11-10")
        self.assertEqual(ids, {str(self.early.id), str(self.mid.id), str(self.late.id)})
        self.assertEqual(response.data["pagination"]["total"], 3)

    def test_same_day_range_returns_only_that_day(self):
        ids, _ = self.ids(date_from="2026-11-05", date_to="2026-11-05")
        self.assertEqual(ids, {str(self.mid.id)})

    def test_open_ended_ranges(self):
        from_only, _ = self.ids(date_from="2026-11-10")
        self.assertEqual(from_only, {str(self.late.id), str(self.after.id)})
        to_only, _ = self.ids(date_to="2026-11-01")
        self.assertEqual(to_only, {str(self.early.id)})

    def test_chats_without_a_first_message_time_drop_out_of_a_range(self):
        ids, _ = self.ids(date_from="2026-10-01", date_to="2026-12-31")
        self.assertNotIn(str(self.undated.id), ids)

    def test_tab_counts_follow_the_range(self):
        _, response = self.ids(date_from="2026-11-05", date_to="2026-11-05")
        counts = response.data["counts"]
        self.assertEqual((counts["pending"], counts["rejected"]), (1, 1))
        # Without a range, counts cover every chat.
        _, unfiltered = self.ids()
        self.assertEqual(unfiltered.data["counts"]["pending"], 5)

    def test_sidebar_summary_ignores_the_range(self):
        response = self.client_a.get(f"{INBOX}summary/", {"date_from": "2026-11-05"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["pending"], 5)

    def test_search_and_dates_combine(self):
        DjangoWhatsappChatModel.objects.filter(id=self.mid.id).update(first_message="needle here")
        ids, _ = self.ids(search="needle", date_from="2026-11-01", date_to="2026-11-10")
        self.assertEqual(ids, {str(self.mid.id)})
        ids, _ = self.ids(search="needle", date_from="2026-11-06")
        self.assertEqual(ids, set())

    def test_from_after_to_is_a_400(self):
        response = self.client_a.get(
            INBOX, {"state": "pending", "date_from": "2026-11-10", "date_to": "2026-11-01"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("date_from", response.data)

    def test_a_malformed_date_is_a_400(self):
        response = self.client_a.get(INBOX, {"state": "pending", "date_from": "05-11-2026"})
        self.assertEqual(response.status_code, 400)

    def test_bulk_select_all_matching_respects_the_range(self):
        selection = {
            "action": "reject",
            "select_all_matching": True,
            "filters": {"date_from": "2026-11-05", "date_to": "2026-11-10"},
            "excluded_ids": [],
        }
        preview = self.client_a.post(f"{INBOX}bulk/preview/", selection, format="json")
        self.assertEqual(preview.status_code, 200, preview.data)
        # mid + late are pending in range; the rejected chat is not pending.
        self.assertEqual(preview.data["total_matched"], 2)

    def test_bulk_filters_reject_an_inverted_range(self):
        selection = {
            "action": "reject",
            "select_all_matching": True,
            "filters": {"date_from": "2026-11-10", "date_to": "2026-11-05"},
        }
        response = self.client_a.post(f"{INBOX}bulk/preview/", selection, format="json")
        self.assertEqual(response.status_code, 400)
