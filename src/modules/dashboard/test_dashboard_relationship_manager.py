"""GET /api/dashboard/stats/ for the Relationship Manager role.

Admins keep the company-wide numbers; a Relationship Manager now gets the
dashboard too, but every number is limited to their own leads and to the
deals they own or that were created from one of their leads.
"""
from rest_framework import status
from rest_framework.test import APITestCase

from src.modules.deals.deal_factories import make_deal, make_lead
from src.modules.deals.domain.enums.deal_stage import DealStage
from src.modules.shared.tests.tenancy.factories import (
    authenticated_client,
    make_company,
    make_user,
)
from src.modules.users.infrastructure.persistence.models import User

URL = "/api/dashboard/stats/"


class DashboardStatsRelationshipManagerTests(APITestCase):

    def setUp(self):
        self.company = make_company("Company A", "company-a")
        self.admin = make_user(self.company, User.Role.ADMIN, "admin@a.example.com")
        self.rm = make_user(self.company, User.Role.RELATIONSHIP_MANAGER, "rm@a.example.com")
        self.other_rm = make_user(self.company, User.Role.RELATIONSHIP_MANAGER, "rm2@a.example.com")

        # RM: 2 open leads (one Pre-Qualified) + 1 converted. Other RM: 1 open. Admin: 1 open.
        make_lead(self.company, self.rm, "Mine 1", lead_status="Pre-Qualified", lead_source="Website")
        make_lead(self.company, self.rm, "Mine 2", lead_status="Contacted", lead_source="Cold Call")
        self.converted = make_lead(self.company, self.rm, "Mine converted", is_converted=True)
        make_lead(self.company, self.other_rm, "Theirs", lead_status="Contacted", lead_source="Website")
        make_lead(self.company, self.admin, "Admin lead", lead_status="Contacted")

        # Deals: one from the RM's lead (owned by admin), one the RM owns outright,
        # one from the other RM's lead, one unrelated.
        other_lead = make_lead(self.company, self.other_rm, "Theirs converted", is_converted=True)
        make_deal(self.company, self.admin, name="From RM lead", source_lead=self.converted)
        make_deal(self.company, self.rm, name="Owned by RM", stage=DealStage.WON.value)
        make_deal(self.company, self.admin, name="From other RM lead", source_lead=other_lead)
        make_deal(self.company, self.admin, name="Unrelated")

    def get_stats(self, user):
        return authenticated_client(user).get(URL, {"range": 30, "tz": "UTC"})

    def test_relationship_manager_is_allowed(self):
        response = self.get_stats(self.rm)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)

    def test_leads_are_limited_to_the_relationship_managers_own(self):
        leads = self.get_stats(self.rm).data["leads"]
        self.assertEqual(leads["total"], 2)
        self.assertEqual(leads["new_in_range"], 2)
        self.assertEqual(leads["converted"], 1)
        statuses = {row["status"]: row["count"] for row in leads["by_status"]}
        self.assertEqual(statuses, {"Pre-Qualified": 1, "Contacted": 1})
        sources = {row["source"]: row["count"] for row in leads["by_source"]}
        self.assertEqual(sources, {"Website": 1, "Cold Call": 1})
        self.assertEqual(sum(day["count"] for day in leads["created_per_day"]), 2)

    def test_deals_are_the_ones_owned_by_or_created_from_the_relationship_managers_leads(self):
        deals = self.get_stats(self.rm).data["deals"]
        self.assertEqual(deals["total"], 2)
        self.assertEqual(deals["new_in_range"], 2)
        self.assertEqual(deals["won"], 1)

    def test_another_relationship_manager_only_sees_their_own(self):
        data = self.get_stats(self.other_rm).data
        self.assertEqual(data["leads"]["total"], 1)
        self.assertEqual(data["deals"]["total"], 1)

    def test_admin_still_sees_the_whole_company(self):
        data = self.get_stats(self.admin).data
        self.assertEqual(data["leads"]["total"], 4)
        self.assertEqual(data["leads"]["converted"], 2)
        self.assertEqual(data["deals"]["total"], 4)

    def test_other_companies_are_never_counted(self):
        other_company = make_company("Company B", "company-b")
        outsider = make_user(other_company, User.Role.RELATIONSHIP_MANAGER, "rm@b.example.com")
        make_lead(other_company, outsider, "B lead")
        data = self.get_stats(outsider).data
        self.assertEqual(data["leads"]["total"], 1)
        self.assertEqual(data["deals"]["total"], 0)
