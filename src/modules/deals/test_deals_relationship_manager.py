"""Deals for the Relationship Manager role.

A Relationship Manager can read (never change) the deals they own, or that
are linked to one of their leads, contacts or accounts. Everything else in
the company stays hidden.
"""
from rest_framework import status
from rest_framework.test import APITestCase

from src.modules.deals.deal_factories import (
    URL,
    make_account,
    make_contact,
    make_deal,
    make_lead,
)
from src.modules.shared.tests.tenancy.factories import (
    authenticated_client,
    make_company,
    make_user,
)
from src.modules.users.infrastructure.persistence.models import User

BOARD = "/api/deals/board/"
FORECAST = "/api/deals/forecast/"


class DealRelationshipManagerTests(APITestCase):

    def setUp(self):
        self.company = make_company("Company A", "company-a")
        self.admin = make_user(self.company, User.Role.ADMIN, "admin@a.example.com")
        self.rm = make_user(self.company, User.Role.RELATIONSHIP_MANAGER, "rm@a.example.com")
        self.other_rm = make_user(self.company, User.Role.RELATIONSHIP_MANAGER, "rm2@a.example.com")
        self.client = authenticated_client(self.rm)

        # Records of the RM
        self.my_lead = make_lead(self.company, self.rm, "My lead")
        self.my_account = make_account(self.company, self.rm, "My account")
        self.my_contact = make_contact(self.company, self.rm, "My contact")
        # Records of somebody else
        self.their_lead = make_lead(self.company, self.other_rm, "Their lead")
        self.their_account = make_account(self.company, self.admin, "Their account")
        self.their_contact = make_contact(self.company, self.other_rm, "Their contact")
        # A company account that only one of the RM's contacts belongs to.
        self.shared_account = make_account(self.company, self.admin, "Shared account")
        self.contact_in_shared = make_contact(
            self.company, self.rm, "Contact in shared", account=self.shared_account
        )

        self.by_lead = make_deal(self.company, self.admin, name="By lead", source_lead=self.my_lead)
        self.by_contact = make_deal(self.company, self.admin, name="By contact", contact=self.my_contact)
        self.by_account = make_deal(self.company, self.admin, name="By owned account", account=self.my_account)
        self.by_contact_account = make_deal(
            self.company, self.admin, name="By contact account", account=self.shared_account
        )
        self.owned = make_deal(self.company, self.rm, name="Owned by RM")
        self.hidden = [
            make_deal(self.company, self.admin, name="Hidden 1", source_lead=self.their_lead),
            make_deal(self.company, self.admin, name="Hidden 2", contact=self.their_contact),
            make_deal(self.company, self.admin, name="Hidden 3", account=self.their_account),
            make_deal(self.company, self.admin, name="Hidden 4"),
        ]
        self.visible_names = {
            "By lead", "By contact", "By owned account", "By contact account", "Owned by RM",
        }

    def test_list_returns_only_related_deals(self):
        response = self.client.get(URL)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual({d["name"] for d in response.data["results"]}, self.visible_names)
        self.assertEqual(response.data["pagination"]["total"], len(self.visible_names))

    def test_board_returns_only_related_deals(self):
        response = self.client.get(BOARD)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        names = {d["name"] for column in response.data["stages"] for d in column["deals"]}
        self.assertEqual(names, self.visible_names)

    def test_forecast_counts_only_related_deals(self):
        response = self.client.get(FORECAST)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["open_deal_count"], len(self.visible_names))

    def test_detail_of_related_deal_is_readable(self):
        response = self.client.get(f"{URL}{self.by_lead.id}/")

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

    def test_detail_of_unrelated_deal_is_not_found(self):
        response = self.client.get(f"{URL}{self.hidden[0].id}/")

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_list_total_is_not_shared_with_other_users(self):
        self.client.get(URL)  # warms the cached total for the RM
        admin_response = authenticated_client(self.admin).get(URL)

        self.assertEqual(admin_response.data["pagination"]["total"], 9)

    def test_relationship_manager_cannot_change_deals(self):
        create = self.client.post(
            URL, {"name": "X", "amount": "1", "owner_id": str(self.rm.id)}, format="json"
        )
        update = self.client.patch(f"{URL}{self.by_lead.id}/", {"name": "Y"}, format="json")
        delete = self.client.delete(f"{URL}{self.by_lead.id}/")
        move = self.client.post(
            f"{URL}{self.by_lead.id}/move/", {"stage": "Negotiation"}, format="json"
        )

        for response in (create, update, delete, move):
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_still_sees_every_deal(self):
        response = authenticated_client(self.admin).get(URL)

        self.assertEqual(response.data["pagination"]["total"], 9)
