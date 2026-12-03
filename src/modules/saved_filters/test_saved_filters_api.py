from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from src.modules.saved_filters.domain.entities.saved_filter import (
    MAX_SCOPES_PER_USER,
)
from src.modules.saved_filters.infrastructure.persistence.django_saved_filter_model import (
    DjangoSavedFilterModel,
)
from src.modules.shared.tests.tenancy.factories import (
    authenticated_client,
    make_company,
    make_user,
)
from src.modules.users.infrastructure.persistence.models import User

BASE = "/api/saved-filters/"


def scope_url(scope):
    return f"{BASE}{scope}/"


class SavedFiltersApiTests(APITestCase):
    def setUp(self):
        self.company_a = make_company("Filters A", "flt-a")
        self.company_b = make_company("Filters B", "flt-b")

        self.admin_a = make_user(self.company_a, User.Role.ADMIN, "flt-admin-a@example.com")
        self.sales_a = make_user(self.company_a, User.Role.SALES_EXECUTIVE, "flt-sales-a@example.com")
        self.admin_b = make_user(self.company_b, User.Role.ADMIN, "flt-admin-b@example.com")

        self.adm = authenticated_client(self.admin_a)
        self.sales = authenticated_client(self.sales_a)
        self.other = authenticated_client(self.admin_b)

    def save(self, client, scope, filters):
        return client.put(scope_url(scope), {"filters": filters}, format="json")

    # 1. the basic promise: a filter applied once is still there later --------

    def test_a_saved_filter_is_still_there_when_the_screen_is_opened_again(self):
        filters = {"status": "NEW", "owner": "abc", "search": "acme"}

        response = self.save(self.adm, "leads", filters)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertEqual(response.data["filters"], filters)

        # A fresh client = a new tab / reload / next session.
        again = authenticated_client(self.admin_a)
        self.assertEqual(again.get(scope_url("leads")).data["filters"], filters)
        self.assertEqual(again.get(BASE).data["filters"], {"leads": filters})

    def test_saving_again_replaces_the_previous_filters(self):
        self.save(self.adm, "leads", {"status": "NEW"})
        self.save(self.adm, "leads", {"status": "WON"})

        self.assertEqual(self.adm.get(scope_url("leads")).data["filters"], {"status": "WON"})
        self.assertEqual(DjangoSavedFilterModel.objects.filter(user=self.admin_a).count(), 1)

    def test_each_screen_keeps_its_own_filters(self):
        self.save(self.adm, "leads", {"status": "NEW"})
        self.save(self.adm, "contacts", {"city": "Pune"})

        self.assertEqual(
            self.adm.get(BASE).data["filters"],
            {"leads": {"status": "NEW"}, "contacts": {"city": "Pune"}},
        )

    def test_a_screen_without_saved_filters_answers_empty(self):
        response = self.adm.get(scope_url("deals"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["filters"], {})
        self.assertEqual(self.adm.get(BASE).data["filters"], {})

    def test_clearing_forgets_only_that_screen(self):
        self.save(self.adm, "leads", {"status": "NEW"})
        self.save(self.adm, "contacts", {"city": "Pune"})

        response = self.adm.delete(scope_url("leads"))
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        self.assertEqual(self.adm.get(BASE).data["filters"], {"contacts": {"city": "Pune"}})
        # Clearing again is harmless.
        self.assertEqual(self.adm.delete(scope_url("leads")).status_code, 204)

    # 2. filters are personal and tenant-scoped -----------------------------

    def test_filters_belong_to_the_user_who_saved_them(self):
        self.save(self.adm, "leads", {"status": "NEW"})

        self.assertEqual(self.sales.get(scope_url("leads")).data["filters"], {})
        self.assertEqual(self.sales.get(BASE).data["filters"], {})

        self.save(self.sales, "leads", {"status": "LOST"})
        self.assertEqual(self.adm.get(scope_url("leads")).data["filters"], {"status": "NEW"})

        self.sales.delete(scope_url("leads"))
        self.assertEqual(self.adm.get(scope_url("leads")).data["filters"], {"status": "NEW"})

    def test_another_company_never_sees_them(self):
        self.save(self.adm, "leads", {"status": "NEW"})

        self.assertEqual(self.other.get(BASE).data["filters"], {})
        self.assertEqual(self.other.get(scope_url("leads")).data["filters"], {})

    def test_anonymous_requests_are_rejected(self):
        client = APIClient()
        self.assertIn(client.get(BASE).status_code, (401, 403))
        self.assertIn(
            client.put(scope_url("leads"), {"filters": {}}, format="json").status_code,
            (401, 403),
        )

    # 3. input rules ----------------------------------------------------------

    def test_a_bad_scope_is_rejected(self):
        for scope in ("Bad Scope", "a" * 51, "-lead", "le.ads"):
            response = self.save(self.adm, scope, {"a": 1})
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, scope)

    def test_filters_must_be_an_object(self):
        for body in ({"filters": ["a"]}, {"filters": "x"}, {}):
            response = self.adm.put(scope_url("leads"), body, format="json")
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, body)

    def test_oversized_filters_are_rejected(self):
        response = self.save(self.adm, "leads", {"search": "x" * 9000})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(DjangoSavedFilterModel.objects.count(), 0)

    def test_a_user_cannot_save_filters_for_unlimited_screens(self):
        for number in range(MAX_SCOPES_PER_USER):
            self.assertEqual(self.save(self.adm, f"screen-{number}", {"a": 1}).status_code, 200)

        self.assertEqual(self.save(self.adm, "one-too-many", {"a": 1}).status_code, 400)
        # Existing screens can still be updated.
        self.assertEqual(self.save(self.adm, "screen-0", {"a": 2}).status_code, 200)
