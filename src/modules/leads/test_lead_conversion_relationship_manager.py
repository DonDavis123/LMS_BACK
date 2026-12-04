"""Lead conversion and company access for the Relationship Manager role.

A Relationship Manager converts their own leads, can pick any company of the
company while doing so, and can view every company (read-only) together with
its timeline.
"""
from rest_framework import status
from rest_framework.test import APITestCase

from src.modules.accounts.infrastructure.persistence.django_account_model import (
    DjangoAccountModel,
)
from src.modules.deals.deal_factories import make_account, make_lead
from src.modules.deals.infrastructure.persistence.models import DjangoDealModel
from src.modules.shared.tests.tenancy.factories import (
    authenticated_client,
    make_company,
    make_user,
)
from src.modules.users.infrastructure.persistence.models import User


class RelationshipManagerConversionTests(APITestCase):

    def setUp(self):
        self.company = make_company("Company A", "company-a")
        self.admin = make_user(self.company, User.Role.ADMIN, "admin@a.example.com")
        self.rm = make_user(self.company, User.Role.RELATIONSHIP_MANAGER, "rm@a.example.com")
        self.other_rm = make_user(self.company, User.Role.RELATIONSHIP_MANAGER, "rm2@a.example.com")
        self.client = authenticated_client(self.rm)

        self.lead = make_lead(
            self.company, self.rm, "Ravi",
            company_name="Ravi's shop", email="ravi@example.com",
        )
        self.admin_account = make_account(self.company, self.admin, "Admin Corp")

    def convert(self, lead, **payload):
        payload.setdefault("account_action", "create_new")
        payload.setdefault("contact_action", "create_new")
        return self.client.post(f"/api/leads/{lead.id}/convert/", payload, format="json")

    def test_converts_own_lead_with_a_new_company(self):
        response = self.convert(self.lead)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.lead.refresh_from_db()
        self.assertTrue(self.lead.is_converted)

    def test_converts_own_lead_into_a_company_owned_by_someone_else(self):
        response = self.convert(
            self.lead, account_action="use_existing", account_id=str(self.admin_account.id)
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

    def test_conversion_can_create_a_deal_that_the_rm_then_sees(self):
        response = self.convert(
            self.lead,
            deal={"name": "Ravi deal", "amount": "500.00", "stage": "New"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        deal_id = response.data["deal_id"]
        self.assertTrue(DjangoDealModel.objects.filter(id=deal_id, owner=self.rm).exists())
        self.assertEqual(
            self.client.get(f"/api/deals/{deal_id}/").status_code, status.HTTP_200_OK
        )

    def test_cannot_convert_a_lead_owned_by_someone_else(self):
        other_lead = make_lead(self.company, self.other_rm, "Theirs", company_name="X Ltd")

        response = self.convert(other_lead)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        other_lead.refresh_from_db()
        self.assertFalse(other_lead.is_converted)

    def test_lists_every_company(self):
        response = self.client.get("/api/accounts/")

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(
            response.data["pagination"]["total"],
            DjangoAccountModel.objects.filter(company=self.company).count(),
        )

    def test_views_a_company_it_does_not_own_and_its_timeline(self):
        detail = self.client.get(f"/api/accounts/{self.admin_account.id}/")
        timeline = self.client.get(f"/api/timeline/accounts/{self.admin_account.id}/")

        self.assertEqual(detail.status_code, status.HTTP_200_OK, detail.data)
        self.assertEqual(timeline.status_code, status.HTTP_200_OK, timeline.data)

    def test_cannot_change_a_company(self):
        response = self.client.patch(
            f"/api/accounts/{self.admin_account.id}/update",
            {"account_name": "Hijacked"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
