import json

from rest_framework import status
from rest_framework.test import APITestCase

from src.modules.contacts.test_tenant_isolation_api import make_contact
from src.modules.shared.tests.tenancy.factories import (
    authenticated_client,
    make_company,
    make_user,
)
from src.modules.users.infrastructure.persistence.models import User


class ContactPhoneFilterTests(APITestCase):
    """The `phone` filter compares digits only, so formatting never hides a match."""

    def setUp(self):
        self.company = make_company("Phone A", "phone-a")
        self.other_company = make_company("Phone B", "phone-b")
        self.admin = make_user(self.company, User.Role.ADMIN, "ph-admin-a@example.com")
        self.other_admin = make_user(self.other_company, User.Role.ADMIN, "ph-admin-b@example.com")
        self.client_a = authenticated_client(self.admin)

        self.plain = make_contact(self.company, self.admin, "Plain", phone="9876543210")
        self.spaced = make_contact(self.company, self.admin, "Spaced", phone="98765 43211")
        self.intl = make_contact(self.company, self.admin, "Intl", phone="+91 (98765) 43-212")
        self.other = make_contact(self.company, self.admin, "Other", phone="5550001")
        self.no_phone = make_contact(self.company, self.admin, "NoPhone", phone=None)
        self.mobile_only = make_contact(
            self.company, self.admin, "MobileOnly", phone=None, mobile="9000011111"
        )
        # Same digits in another company must never leak in.
        make_contact(self.other_company, self.other_admin, "Foreign", phone="9876543210")

    def names(self, operator, value, field="phone"):
        response = self.client_a.get("/api/contacts/", {
            "page_size": 50,
            "filters": json.dumps([{"field": field, "operator": operator, "value": value}]),
        })
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        return {row["name"] for row in response.data["results"]}

    def test_contains_ignores_spaces_dashes_and_brackets(self):
        self.assertEqual(self.names("contains", "98765"), {"Plain", "Spaced", "Intl"})
        # Typed with formatting, stored without (and the other way round).
        self.assertEqual(self.names("contains", "98765 4321"), {"Plain", "Spaced", "Intl"})
        self.assertEqual(self.names("contains", "(98765) 43-212"), {"Intl"})

    def test_equals_compares_whole_digit_strings(self):
        self.assertEqual(self.names("equals", "98765-43210"), {"Plain"})
        self.assertEqual(self.names("equals", "98765"), set())

    def test_starts_with_and_ends_with(self):
        self.assertEqual(self.names("starts_with", "555"), {"Other"})
        self.assertEqual(self.names("ends_with", "3211"), {"Spaced"})
        # "+91" counts as digits: the stored number starts with 9198765...
        self.assertEqual(self.names("starts_with", "+91"), {"Intl"})

    def test_not_contains_keeps_contacts_without_a_phone(self):
        self.assertEqual(
            self.names("not_contains", "98765"), {"Other", "NoPhone", "MobileOnly"}
        )

    def test_not_equals(self):
        result = self.names("not_equals", "9876543210")
        self.assertNotIn("Plain", result)
        self.assertTrue({"Spaced", "Intl", "Other", "NoPhone"} <= result)

    def test_only_the_phone_column_is_searched(self):
        self.assertEqual(self.names("contains", "9000011111"), set())
        self.assertEqual(self.names("contains", "9000011111", field="mobile"), {"MobileOnly"})

    def test_a_value_without_digits_falls_back_to_plain_text(self):
        self.assertEqual(self.names("contains", "abc"), set())

    def test_an_unsupported_operator_is_a_400(self):
        response = self.client_a.get("/api/contacts/", {
            "filters": json.dumps([{"field": "phone", "operator": "between", "value": "1"}]),
        })
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_two_phone_filters_can_be_combined(self):
        response = self.client_a.get("/api/contacts/", {
            "page_size": 50,
            "filters": json.dumps([
                {"field": "phone", "operator": "contains", "value": "98765"},
                {"field": "phone", "operator": "not_contains", "value": "43212"},
            ]),
        })
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual({r["name"] for r in response.data["results"]}, {"Plain", "Spaced"})
