"""The WhatsApp inbox keyword filter.

Tests that need neither the database nor the network use SimpleTestCase and
mocks. The repository and view tests need Postgres (see the TEST_DB_* settings).
Every key below is a made-up placeholder.
"""

from datetime import datetime, timezone
from unittest import mock
from uuid import uuid4

from cryptography.fernet import Fernet
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from rest_framework.test import APITestCase

from src.modules.shared.tests.tenancy.factories import (
    authenticated_client,
    make_company,
    make_user,
)
from src.modules.users.infrastructure.persistence.models import User
from src.modules.whatsapp.application.dto.inbox_dto import (
    BulkSelection,
    InboxFilters,
    InboxQuery,
)
from src.modules.whatsapp.application.interfaces.key_cipher import (
    EncryptionNotConfiguredError,
    KeyCannotBeDecryptedError,
)
from src.modules.whatsapp.application.interfaces.keyword_provider import (
    KeywordCatalogNotConfigured,
    KeywordOption,
    KeywordServiceAuthError,
)
from src.modules.whatsapp.application.interfaces.provider_client import (
    ProviderAuthError,
    ProviderError,
)
from src.modules.whatsapp.application.services.keyword_filter import (
    KeywordFilterResolver,
)
from src.modules.whatsapp.application.use_cases._common import (
    NOT_SET_UP,
    ConflictError,
)
from src.modules.whatsapp.domain.entities.whatsapp_chat import ChatState
from src.modules.whatsapp.domain.entities.whatsapp_connection import (
    WhatsappConnection,
)
from src.modules.whatsapp.infrastructure.persistence.django_chat_repository import (
    DjangoWhatsappChatRepository,
)
from src.modules.whatsapp.infrastructure.persistence.django_whatsapp_models import (
    DjangoWhatsappBulkBatchModel,
    DjangoWhatsappChatModel,
    DjangoWhatsappConnectionModel,
)
from src.modules.whatsapp.infrastructure.provider import http_provider_client
from src.modules.whatsapp.infrastructure.provider.company_keyword_gate import (
    KEYWORD_NOT_AVAILABLE,
    CompanyKeywordGate,
    KeywordNotAvailableError,
)
from src.modules.whatsapp.infrastructure.provider.faigen_keyword_catalog import (
    FaigenKeywordCatalog,
)
from src.modules.whatsapp.infrastructure.provider.http_provider_client import (
    HttpProviderClient,
)
from src.modules.whatsapp.infrastructure.provider.keyword_cache import (
    CachedConversationKeywordLookup,
    CachedKeywordCatalog,
)
from src.modules.whatsapp.infrastructure.security.fernet_key_cipher import (
    FernetApiKeyCipher,
)
from src.modules.whatsapp.presentation.api.views._common import failure
from src.modules.whatsapp.test_whatsapp_inbox import make_chat, make_connection

INBOX = "/api/whatsapp/inbox/"
KEYWORDS = INBOX + "keywords/"
PREVIEW = INBOX + "bulk/preview/"
EXECUTE = INBOX + "bulk/execute/"

FAIGEN_URL = "https://faigen.example.com"
FAIGEN_KEY = "faigen-test-placeholder"
COMPANY_KEY = "company-test-placeholder"
PROVIDER_URL = "https://provider.example.com"
SECRET = Fernet.generate_key().decode()

CATALOG_MODULE = (
    "src.modules.whatsapp.infrastructure.provider.faigen_keyword_catalog.requests.get"
)
TOO_MANY = "The provider has too many results for this keyword."
LOOKUP = "src.modules.whatsapp.infrastructure.provider.http_provider_client.requests"


def reply(status=200, body=None, not_json=False):
    """A stand-in for a requests.Response."""
    response = mock.Mock()
    response.status_code = status
    if not_json:
        response.json.side_effect = ValueError("not json")
    else:
        response.json.return_value = body
    return response


def lead_row(conversation_id, **extra):
    return {"conversation_id": conversation_id, "phone_full": "+919000000000", **extra}


def page(rows, number=1, pages=1):
    return reply(
        body={
            "success": True,
            "data": rows,
            "pagination": {"total": len(rows), "page": number, "pages": pages},
        }
    )


# ------------------------------------------------------------------ catalog


@override_settings(
    FAIGEN_API_KEY=FAIGEN_KEY,
    FAIGEN_API_BASE_URL=FAIGEN_URL + "/",
    FAIGEN_COMPANY_ID="",
)
class FaigenKeywordCatalogTests(SimpleTestCase):
    def list(self, response, company_id=None):
        with mock.patch(CATALOG_MODULE, return_value=response) as get:
            options = FaigenKeywordCatalog().list_keywords(company_id or uuid4())
        return options, get

    def test_sends_the_key_to_the_keywords_url(self):
        _, get = self.list(reply(body={"success": True, "data": []}))
        get.assert_called_once()
        self.assertEqual(
            get.call_args.args[0], FAIGEN_URL + "/api/v1/conversations/keywords"
        )
        kwargs = get.call_args.kwargs
        self.assertEqual(kwargs["headers"]["x-api-key"], FAIGEN_KEY)
        self.assertEqual(kwargs["timeout"], 10)
        self.assertIs(kwargs["allow_redirects"], False)

    def test_parses_options(self):
        body = {
            "success": True,
            "data": [
                {
                    "keyword": "nri",
                    "conversations": 11,
                    "lastMatchedAt": "2026-12-04T20:11:15.283Z",
                    "configured": True,
                }
            ],
        }
        options, _ = self.list(reply(body=body))
        self.assertEqual(
            options,
            [
                KeywordOption(
                    "nri", 11, datetime(2026, 12, 4, 20, 11, 15, 283000, timezone.utc)
                )
            ],
        )

    def test_skips_junk_duplicates_and_unconfigured_rows(self):
        body = {
            "success": True,
            "data": [
                {"keyword": "nri", "conversations": 3, "configured": True},
                {"keyword": "NRI", "conversations": 9, "configured": True},  # duplicate
                {"keyword": "  ", "conversations": 1},  # blank
                {"keyword": 7, "conversations": 1},  # not a string
                {"conversations": 1},  # no keyword
                "junk",
                {"keyword": "off", "conversations": 4, "configured": False},
                {"keyword": "plot", "conversations": "many", "lastMatchedAt": "bad"},
                {"keyword": "flag", "conversations": True},
            ],
        }
        options, _ = self.list(reply(body=body))
        self.assertEqual(
            [(o.keyword, o.conversations, o.last_matched_at) for o in options],
            [("nri", 3, None), ("plot", 0, None), ("flag", 0, None)],
        )

    @override_settings(FAIGEN_API_KEY="")
    def test_no_key_is_not_configured_and_nothing_is_called(self):
        with mock.patch(CATALOG_MODULE) as get:
            with self.assertRaises(KeywordCatalogNotConfigured) as caught:
                FaigenKeywordCatalog().list_keywords(uuid4())
        self.assertEqual(str(caught.exception), "The keyword filter is not configured.")
        get.assert_not_called()

    @override_settings(FAIGEN_API_BASE_URL="")
    def test_no_base_url_is_not_configured(self):
        with self.assertRaises(KeywordCatalogNotConfigured):
            self.list(reply(body={"success": True, "data": []}))

    def test_401_and_403_mean_the_service_rejected_its_key(self):
        for code in (401, 403):
            with self.assertRaises(KeywordServiceAuthError) as caught:
                self.list(reply(status=code))
            self.assertEqual(
                str(caught.exception), "The keyword service rejected its API key."
            )
            # Not the message about a company's leads connection key.
            self.assertNotIsInstance(caught.exception, ProviderAuthError)

    def test_other_failures_are_fixed_provider_errors(self):
        cases = [
            reply(status=500, body={"leak": FAIGEN_KEY}),
            reply(status=302),
            reply(not_json=True),
            reply(body=[]),  # wrong shape
            reply(body={"success": True}),  # no data
            reply(body={"success": True, "data": {}}),  # data is not a list
            reply(body={"success": False, "data": []}),
        ]
        for response in cases:
            with self.assertRaises(ProviderError) as caught:
                self.list(response)
            self.assertNotIn(FAIGEN_KEY, str(caught.exception))
            self.assertNotIn("leak", str(caught.exception))

    def test_network_errors_become_provider_errors(self):
        import requests

        for error in (requests.Timeout(), requests.ConnectionError(FAIGEN_KEY)):
            with mock.patch(CATALOG_MODULE, side_effect=error):
                with self.assertRaises(ProviderError) as caught:
                    FaigenKeywordCatalog().list_keywords(uuid4())
            self.assertNotIn(FAIGEN_KEY, str(caught.exception))

    def test_another_company_gets_nothing_and_the_service_is_not_called(self):
        allowed = uuid4()
        with override_settings(FAIGEN_COMPANY_ID=str(allowed)):
            options, get = self.list(reply(body={"success": True, "data": []}), uuid4())
        self.assertEqual(options, [])
        get.assert_not_called()

    def test_the_allowed_company_gets_the_options(self):
        allowed = uuid4()
        body = {"success": True, "data": [{"keyword": "nri", "conversations": 1}]}
        with override_settings(FAIGEN_COMPANY_ID=str(allowed).upper()):
            options, get = self.list(reply(body=body), allowed)
        self.assertEqual([o.keyword for o in options], ["nri"])
        get.assert_called_once()

    def test_an_invalid_company_setting_matches_nobody(self):
        with override_settings(FAIGEN_COMPANY_ID="not-a-uuid"):
            options, get = self.list(reply(body={"success": True, "data": []}))
        self.assertEqual(options, [])
        get.assert_not_called()


# ------------------------------------------------------------------- lookup


class ConversationIdsForKeywordTests(SimpleTestCase):
    def lookup(self, responses, keyword="nri"):
        with mock.patch(LOOKUP) as requests_module:
            requests_module.request.side_effect = responses
            requests_module.Timeout = Exception
            requests_module.ConnectionError = ConnectionError
            requests_module.RequestException = OSError
            ids = HttpProviderClient().conversation_ids_for_keyword(
                PROVIDER_URL + "/", COMPANY_KEY, keyword
            )
        return ids, requests_module.request

    def test_walks_every_page_with_keyword_and_page_params(self):
        ids, request = self.lookup(
            [
                page([lead_row("c1"), lead_row("c2")], 1, 3),
                page([lead_row("c3")], 2, 3),
                page([lead_row("c4")], 3, 3),
            ]
        )
        self.assertEqual(ids, frozenset({"c1", "c2", "c3", "c4"}))
        self.assertEqual(request.call_count, 3)
        for number, call in enumerate(request.call_args_list, start=1):
            self.assertEqual(call.args[0], "GET")
            self.assertEqual(
                call.args[1], PROVIDER_URL + "/api/external/whatsapp-leads/"
            )
            self.assertEqual(call.kwargs["params"], {"keyword": "nri", "page": number})
            self.assertEqual(call.kwargs["headers"]["x-api-key"], COMPANY_KEY)

    def test_no_match_is_an_empty_set(self):
        ids, request = self.lookup([page([], 1, 0)])
        self.assertEqual(ids, frozenset())
        self.assertEqual(request.call_count, 1)

    def test_a_missing_pagination_block_stops_after_one_page(self):
        ids, request = self.lookup([reply(body={"data": [lead_row("c1")]})])
        self.assertEqual(ids, frozenset({"c1"}))
        self.assertEqual(request.call_count, 1)

    def test_page_cap_raises_instead_of_returning_a_partial_set(self):
        responses = [page([lead_row(f"c{n}")], n, 9) for n in range(1, 10)]
        with mock.patch.object(http_provider_client, "MAX_KEYWORD_PAGES", 3):
            with self.assertRaises(ProviderError) as caught:
                self.lookup(responses)
        self.assertEqual(str(caught.exception), TOO_MANY)

    def test_exactly_the_cap_is_still_complete(self):
        responses = [page([lead_row(f"c{n}")], n, 3) for n in range(1, 4)]
        with mock.patch.object(http_provider_client, "MAX_KEYWORD_PAGES", 3):
            ids, _ = self.lookup(responses)
        self.assertEqual(ids, frozenset({"c1", "c2", "c3"}))

    def test_a_row_whose_keywords_lack_the_keyword_is_dropped(self):
        # A provider that ignores ?keyword= returns every chat.
        ids, _ = self.lookup(
            [
                page(
                    [
                        lead_row("yes", keywords=["Other", " NRI "]),
                        lead_row("no", keywords=["other"]),
                        lead_row("empty", keywords=[]),
                    ]
                )
            ]
        )
        self.assertEqual(ids, frozenset({"yes"}))

    def test_a_row_without_a_keywords_field_is_kept(self):
        ids, _ = self.lookup([page([lead_row("bare"), lead_row("no", keywords=["x"])])])
        self.assertEqual(ids, frozenset({"bare"}))

    def test_invalid_rows_are_ignored(self):
        ids, _ = self.lookup(
            [
                page(
                    [
                        "junk",
                        {"phone_full": "+91"},  # no conversation_id
                        {"conversation_id": "c9"},  # no phone_full
                        lead_row("ok"),
                    ]
                )
            ]
        )
        self.assertEqual(ids, frozenset({"ok"}))

    def test_provider_errors_are_not_swallowed(self):
        with self.assertRaises(ProviderError):
            self.lookup([reply(not_json=True)])
        with self.assertRaises(ProviderError):
            self.lookup([reply(body={"unexpected": True})])
        with self.assertRaises(ProviderAuthError):
            self.lookup([reply(status=401)])


# ----------------------------------------------------------------- resolver


class FakeConnections:
    def __init__(self, connection):
        self.connection = connection
        self.calls = 0

    def get(self):
        self.calls += 1
        return self.connection


class FakeCipher:
    decrypted = []

    def decrypt(self, token):
        FakeCipher.decrypted.append(token)
        return "plain-placeholder"


class FakeLookup:
    def __init__(self, ids=frozenset(), error=None):
        self.ids = ids
        self.error = error
        self.calls = []

    def conversation_ids_for_keyword(self, base_url, api_key, keyword):
        self.calls.append((base_url, api_key, keyword))
        if self.error:
            raise self.error
        return self.ids


def a_connection(**extra):
    values = dict(
        company_id=uuid4(), provider_base_url=PROVIDER_URL, api_key_encrypted="token"
    )
    values.update(extra)
    return WhatsappConnection(**values)


class KeywordFilterResolverTests(SimpleTestCase):
    def resolver(self, connection=None, lookup=None):
        self.connections = FakeConnections(connection)
        self.lookup = lookup or FakeLookup()
        return KeywordFilterResolver(self.connections, FakeCipher, self.lookup)

    def test_no_keyword_changes_nothing_and_calls_nothing(self):
        resolver = self.resolver(a_connection())
        filters = InboxFilters(search="x", keyword="   ")
        self.assertIs(resolver.apply(filters), filters)
        self.assertIsNone(filters.conversation_ids)
        self.assertEqual(self.connections.calls, 0)
        self.assertEqual(self.lookup.calls, [])

    def test_keyword_resolves_to_sorted_ids(self):
        FakeCipher.decrypted = []
        resolver = self.resolver(
            a_connection(), FakeLookup(frozenset({"b", "c", "a"}))
        )
        result = resolver.apply(InboxFilters(search="x", keyword=" nri "))
        self.assertEqual(result.conversation_ids, ("a", "b", "c"))
        self.assertEqual(result.keyword, "nri")
        self.assertEqual(result.search, "x")  # everything else is kept
        self.assertEqual(
            self.lookup.calls, [(PROVIDER_URL, "plain-placeholder", "nri")]
        )
        self.assertEqual(FakeCipher.decrypted, ["token"])

    def test_a_keyword_that_matches_nothing_gives_an_empty_tuple(self):
        result = self.resolver(a_connection()).apply(InboxFilters(keyword="nri"))
        self.assertEqual(result.conversation_ids, ())

    def test_no_usable_connection_is_not_set_up(self):
        broken = [
            None,
            a_connection(api_key_encrypted=""),
            a_connection(provider_base_url=""),
        ]
        for connection in broken:
            resolver = self.resolver(connection)
            with self.assertRaises(ValueError) as caught:
                resolver.apply(InboxFilters(keyword="nri"))
            self.assertEqual(str(caught.exception), NOT_SET_UP)
            self.assertEqual(self.lookup.calls, [])

    def test_lookup_and_cipher_errors_pass_through(self):
        failing = FakeLookup(error=ProviderError("The provider request failed."))
        with self.assertRaises(ProviderError):
            self.resolver(a_connection(), failing).apply(InboxFilters(keyword="nri"))

        class BrokenCipher:
            def decrypt(self, token):
                raise KeyCannotBeDecryptedError("x")

        resolver = KeywordFilterResolver(
            FakeConnections(a_connection()), BrokenCipher, FakeLookup()
        )
        with self.assertRaises(KeyCannotBeDecryptedError):
            resolver.apply(InboxFilters(keyword="nri"))


# --------------------------------------------------------------------- gate


class CompanyKeywordGateTests(SimpleTestCase):
    def setUp(self):
        self.resolver = mock.Mock()
        self.resolver.apply.side_effect = lambda filters: filters
        self.allowed, self.other = uuid4(), uuid4()

    def gate(self, company_id):
        return CompanyKeywordGate(self.resolver, company_id)

    def test_another_company_is_refused_before_anything_is_resolved(self):
        with override_settings(FAIGEN_COMPANY_ID=str(self.allowed)):
            with self.assertRaises(KeywordNotAvailableError) as caught:
                self.gate(self.other).apply(InboxFilters(keyword="nri"))
        self.assertEqual(str(caught.exception), KEYWORD_NOT_AVAILABLE)
        self.assertIsInstance(caught.exception, ValueError)
        self.resolver.apply.assert_not_called()

    def test_the_allowed_company_and_requests_without_a_keyword_pass(self):
        with override_settings(FAIGEN_COMPANY_ID=str(self.allowed)):
            self.gate(self.allowed).apply(InboxFilters(keyword="nri"))
            self.gate(self.other).apply(InboxFilters(search="only a search"))
        self.assertEqual(self.resolver.apply.call_count, 2)

    @override_settings(FAIGEN_COMPANY_ID="")
    def test_with_no_company_set_everyone_may_use_the_filter(self):
        self.gate(self.other).apply(InboxFilters(keyword="nri"))
        self.resolver.apply.assert_called_once()


# -------------------------------------------------------------------- cache


class KeywordCacheTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.company = uuid4()

    def wrapper(self, inner, ttl=45, company=None):
        return CachedConversationKeywordLookup(inner, company or self.company, ttl)

    def inner(self, *results):
        inner = mock.Mock()
        inner.conversation_ids_for_keyword.side_effect = list(results)
        return inner

    def test_a_second_call_within_the_ttl_makes_no_provider_request(self):
        inner = self.inner(frozenset({"a", "b"}))
        lookup = self.wrapper(inner)
        first = lookup.conversation_ids_for_keyword(PROVIDER_URL, "k", "NRI")
        second = lookup.conversation_ids_for_keyword(PROVIDER_URL, "k", " nri ")
        self.assertEqual(first, frozenset({"a", "b"}))
        self.assertEqual(second, first)
        self.assertIsInstance(second, frozenset)
        inner.conversation_ids_for_keyword.assert_called_once()

    def test_an_empty_result_is_cached_too(self):
        inner = self.inner(frozenset())
        lookup = self.wrapper(inner)
        lookup.conversation_ids_for_keyword(PROVIDER_URL, "k", "nri")
        self.assertEqual(
            lookup.conversation_ids_for_keyword(PROVIDER_URL, "k", "nri"), frozenset()
        )
        inner.conversation_ids_for_keyword.assert_called_once()

    def test_failures_are_never_cached(self):
        inner = self.inner(ProviderError("down"), frozenset({"a"}))
        lookup = self.wrapper(inner)
        with self.assertRaises(ProviderError):
            lookup.conversation_ids_for_keyword(PROVIDER_URL, "k", "nri")
        self.assertEqual(
            lookup.conversation_ids_for_keyword(PROVIDER_URL, "k", "nri"),
            frozenset({"a"}),
        )
        # ... and the success is cached.
        lookup.conversation_ids_for_keyword(PROVIDER_URL, "k", "nri")
        self.assertEqual(inner.conversation_ids_for_keyword.call_count, 2)

    def test_companies_and_keywords_do_not_share_entries(self):
        inner = self.inner(frozenset({"1"}), frozenset({"2"}), frozenset({"3"}))
        mine = self.wrapper(inner)
        other = self.wrapper(inner, company=uuid4())
        self.assertEqual(
            mine.conversation_ids_for_keyword(PROVIDER_URL, "k", "nri"), {"1"}
        )
        self.assertEqual(
            other.conversation_ids_for_keyword(PROVIDER_URL, "k", "nri"), {"2"}
        )
        self.assertEqual(
            mine.conversation_ids_for_keyword(PROVIDER_URL, "k", "other word"), {"3"}
        )

    def test_a_ttl_of_zero_turns_the_cache_off(self):
        inner = self.inner(frozenset({"a"}), frozenset({"a"}))
        lookup = self.wrapper(inner, ttl=0)
        lookup.conversation_ids_for_keyword(PROVIDER_URL, "k", "nri")
        lookup.conversation_ids_for_keyword(PROVIDER_URL, "k", "nri")
        self.assertEqual(inner.conversation_ids_for_keyword.call_count, 2)

    def test_a_broken_cache_backend_behaves_as_a_miss(self):
        inner = self.inner(frozenset({"a"}))
        with mock.patch(
            "src.modules.whatsapp.infrastructure.provider.keyword_cache.cache"
        ) as broken:
            broken.get.side_effect = ConnectionError("redis down")
            broken.set.side_effect = ConnectionError("redis down")
            ids = self.wrapper(inner).conversation_ids_for_keyword(
                PROVIDER_URL, "k", "nri"
            )
        self.assertEqual(ids, frozenset({"a"}))

    def test_the_catalog_is_cached_per_company_and_failures_are_not(self):
        options = [KeywordOption("nri", 3, None)]
        inner = mock.Mock()
        inner.list_keywords.side_effect = [ProviderError("down"), options, []]
        catalog = CachedKeywordCatalog(inner, ttl=300)
        with self.assertRaises(ProviderError):
            catalog.list_keywords(self.company)
        self.assertEqual(catalog.list_keywords(self.company), options)
        self.assertEqual(catalog.list_keywords(self.company), options)  # cached
        self.assertEqual(catalog.list_keywords(uuid4()), [])  # another company
        self.assertEqual(inner.list_keywords.call_count, 3)


# ----------------------------------------------------------- failure() map


class FailureMappingTests(SimpleTestCase):
    def check(self, error, code, detail=None):
        response = failure(error)
        self.assertEqual(response.status_code, code)
        self.assertEqual(response.data["detail"], detail or str(error))

    def test_keyword_errors(self):
        self.check(KeywordCatalogNotConfigured(), 503)
        self.check(EncryptionNotConfiguredError("not configured"), 503)
        self.check(KeywordServiceAuthError(), 502)
        self.check(ProviderAuthError(), 502)
        self.check(ProviderError("The provider has too many results."), 502)
        self.check(KeywordNotAvailableError(), 400, KEYWORD_NOT_AVAILABLE)
        self.check(ValueError(NOT_SET_UP), 400)

    def test_the_existing_mappings_are_unchanged(self):
        self.check(KeyCannotBeDecryptedError("x"), 409)
        self.check(ConflictError("x"), 409)
        self.check(ValueError("Company not found."), 404)
        self.check(ValueError("anything else"), 400)


# --------------------------------------------------------------- DB tests


def stored_connection(company, owner):
    """A connection that can reach a provider: URL plus an encrypted key."""
    connection = make_connection(company, owner)
    DjangoWhatsappConnectionModel.objects.filter(id=connection.id).update(
        provider_base_url=PROVIDER_URL,
        api_key_encrypted=FernetApiKeyCipher(SECRET).encrypt(COMPANY_KEY),
    )
    return connection


class KeywordRepositoryTests(APITestCase):
    def setUp(self):
        self.company = make_company("Kw Repo", "kw-repo")
        self.other_company = make_company("Kw Repo Other", "kw-repo-other")
        owner = make_user(self.company, User.Role.ADMIN, "kw-repo-admin@example.com")
        other_owner = make_user(
            self.other_company, User.Role.ADMIN, "kw-repo-other@example.com"
        )
        connection = make_connection(self.company, owner)
        self.pending = make_chat(self.company, connection, conversation_id="kw-1")
        self.second = make_chat(self.company, connection, conversation_id="kw-2")
        self.rejected = make_chat(
            self.company, connection, conversation_id="kw-3", state="REJECTED"
        )
        self.unmatched = make_chat(self.company, connection, conversation_id="kw-4")
        # Same conversation id, another company: never visible.
        make_chat(
            self.other_company,
            make_connection(self.other_company, other_owner),
            conversation_id="kw-1",
        )
        self.repo = DjangoWhatsappChatRepository(company_id=self.company.id)

    def listed(self, **filters):
        page = self.repo.list_inbox(
            InboxQuery(filters=InboxFilters(**filters), page_size=100)
        )
        return {item.chat.conversation_id for item in page.items}, page.total

    def test_empty_conversation_ids_return_nothing(self):
        self.assertEqual(self.listed(conversation_ids=()), (set(), 0))

    def test_none_returns_everything(self):
        ids, total = self.listed(conversation_ids=None)
        self.assertEqual(ids, {"kw-1", "kw-2", "kw-3", "kw-4"})
        self.assertEqual(total, 4)

    def test_conversation_ids_narrow_the_list(self):
        ids, total = self.listed(conversation_ids=("kw-1", "kw-3", "missing"))
        self.assertEqual((ids, total), ({"kw-1", "kw-3"}, 2))

    def test_counts_by_state_respects_conversation_ids(self):
        everything = self.repo.counts_by_state()
        self.assertEqual(everything[ChatState.PENDING], 3)
        self.assertEqual(everything[ChatState.REJECTED], 1)

        narrowed = self.repo.counts_by_state(conversation_ids=["kw-1", "kw-3"])
        self.assertEqual(narrowed[ChatState.PENDING], 1)
        self.assertEqual(narrowed[ChatState.REJECTED], 1)

        none = self.repo.counts_by_state(conversation_ids=[])
        self.assertEqual(sum(none.values()), 0)
        self.assertEqual(self.repo.counts_by_state(conversation_ids=None), everything)

    def test_an_unresolved_keyword_never_matches_everything(self):
        with self.assertRaises(ValueError):
            self.repo.list_inbox(InboxQuery(filters=InboxFilters(keyword="nri")))
        with self.assertRaises(ValueError):
            self.repo.select_for_bulk(
                BulkSelection(
                    action="reject",
                    select_all_matching=True,
                    filters=InboxFilters(keyword="nri"),
                )
            )

    def test_select_all_matching_honours_the_keyword_ids(self):
        selection = BulkSelection(
            action="reject",
            select_all_matching=True,
            filters=InboxFilters(
                keyword="nri",
                # kw-3 is rejected, so select_all_matching (PENDING) skips it.
                conversation_ids=("kw-1", "kw-3"),
            ),
        )
        chosen = self.repo.select_for_bulk(selection)
        self.assertEqual([c.id for c in chosen], [self.pending.id])
        nothing = BulkSelection(
            action="reject",
            select_all_matching=True,
            filters=InboxFilters(keyword="nri", conversation_ids=()),
        )
        self.assertEqual(self.repo.select_for_bulk(nothing), [])


@override_settings(
    WHATSAPP_ENCRYPTION_KEY=SECRET,
    FAIGEN_API_KEY=FAIGEN_KEY,
    FAIGEN_API_BASE_URL=FAIGEN_URL,
    FAIGEN_COMPANY_ID="",
)
class KeywordViewTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.company_a = make_company("Kw A", "kw-a")
        self.company_b = make_company("Kw B", "kw-b")
        self.super_a = make_user(
            self.company_a, User.Role.SUPERADMIN, "kw-a@example.com"
        )
        self.super_b = make_user(
            self.company_b, User.Role.SUPERADMIN, "kw-b@example.com"
        )
        self.conn_a = stored_connection(self.company_a, self.super_a)
        self.conn_b = stored_connection(self.company_b, self.super_b)
        self.sa = authenticated_client(self.super_a)
        self.sb = authenticated_client(self.super_b)

        self.m1 = make_chat(self.company_a, self.conn_a, conversation_id="kw-1")
        self.m2 = make_chat(
            self.company_a, self.conn_a, conversation_id="kw-2", state="REJECTED"
        )
        self.m3 = make_chat(self.company_a, self.conn_a, conversation_id="kw-3")
        self.other = make_chat(self.company_a, self.conn_a, conversation_id="other-1")
        self.b_chat = make_chat(self.company_b, self.conn_b, conversation_id="kw-1")

    def lookup(self, ids=("kw-1", "kw-2", "kw-3"), error=None):
        patcher = mock.patch.object(
            HttpProviderClient,
            "conversation_ids_for_keyword",
            side_effect=error,
            return_value=frozenset(ids),
            autospec=True,
        )
        self.addCleanup(patcher.stop)
        return patcher.start()

    def state_of(self, chat):
        return DjangoWhatsappChatModel.objects.get(id=chat.id).state

    # -- /inbox/keywords/ ------------------------------------------------

    def catalog_body(self):
        return {
            "success": True,
            "data": [
                {
                    "keyword": "nri",
                    "conversations": 11,
                    "lastMatchedAt": "2026-12-04T20:11:15.283Z",
                    "configured": True,
                },
                {"keyword": "off", "conversations": 2, "configured": False},
            ],
        }

    def test_keywords_returns_the_options(self):
        body = self.catalog_body()
        with mock.patch(CATALOG_MODULE, return_value=reply(body=body)) as get:
            response = self.sa.get(KEYWORDS)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(len(response.data["results"]), 1)
        row = response.data["results"][0]
        self.assertEqual((row["keyword"], row["conversations"]), ("nri", 11))
        self.assertTrue(row["last_matched_at"])
        self.assertEqual(set(row), {"keyword", "conversations", "last_matched_at"})
        self.assertEqual(get.call_args.kwargs["headers"]["x-api-key"], FAIGEN_KEY)

    @override_settings(FAIGEN_API_KEY="")
    def test_keywords_is_503_without_a_key(self):
        with mock.patch(CATALOG_MODULE) as get:
            response = self.sa.get(KEYWORDS)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.data["detail"], "The keyword filter is not configured."
        )
        get.assert_not_called()

    def test_keywords_is_502_on_a_provider_error(self):
        with mock.patch(CATALOG_MODULE, return_value=reply(status=500, body={})):
            response = self.sa.get(KEYWORDS)
        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.data["detail"], "The keyword service answered with HTTP 500."
        )

    def test_keywords_says_so_when_the_service_rejects_its_key(self):
        with mock.patch(CATALOG_MODULE, return_value=reply(status=401)):
            response = self.sa.get(KEYWORDS)
        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.data["detail"], "The keyword service rejected its API key."
        )

    def test_keywords_is_cached_and_a_failure_is_not(self):
        with mock.patch(
            CATALOG_MODULE,
            side_effect=[reply(status=500), reply(body=self.catalog_body())],
        ) as get:
            self.assertEqual(self.sa.get(KEYWORDS).status_code, 502)
            self.assertEqual(self.sa.get(KEYWORDS).status_code, 200)
            self.assertEqual(self.sa.get(KEYWORDS).status_code, 200)
        self.assertEqual(get.call_count, 2)

    def test_keywords_needs_the_same_permissions_as_the_inbox(self):
        sales = make_user(
            self.company_a, User.Role.SALES_EXECUTIVE, "kw-sales@example.com"
        )
        self.assertEqual(authenticated_client(sales).get(KEYWORDS).status_code, 403)
        self.assertIn(self.client.get(KEYWORDS).status_code, (401, 403))

    def test_only_the_faigen_company_gets_options(self):
        with override_settings(FAIGEN_COMPANY_ID=str(self.company_a.id)):
            with mock.patch(
                CATALOG_MODULE, return_value=reply(body=self.catalog_body())
            ) as get:
                other = self.sb.get(KEYWORDS)
                self.assertEqual(other.status_code, 200)
                self.assertEqual(other.data, {"results": []})
                get.assert_not_called()

                allowed = self.sa.get(KEYWORDS)
                self.assertEqual(allowed.status_code, 200)
                self.assertEqual(len(allowed.data["results"]), 1)
                get.assert_called_once()

    # -- /inbox/?keyword= ------------------------------------------------

    def test_inbox_keyword_filters_rows_and_counts(self):
        lookup = self.lookup(["kw-1", "kw-2", "kw-3"])
        response = self.sa.get(INBOX, {"keyword": "nri"})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            {row["id"] for row in response.data["results"]},
            {str(self.m1.id), str(self.m2.id), str(self.m3.id)},
        )
        self.assertEqual(response.data["pagination"]["total"], 3)
        self.assertEqual(response.data["counts"]["pending"], 2)
        self.assertEqual(response.data["counts"]["rejected"], 1)
        self.assertEqual(lookup.call_args.args[1:], (PROVIDER_URL, COMPANY_KEY, "nri"))

        # The unfiltered sidebar summary is unchanged.
        summary = self.sa.get(INBOX + "summary/").data
        self.assertEqual(summary["pending"], 3)

        tab = self.sa.get(INBOX, {"keyword": "nri", "state": "pending"})
        self.assertEqual(tab.data["pagination"]["total"], 2)

    def test_a_keyword_that_matches_nothing_gives_an_empty_list(self):
        self.lookup([])
        response = self.sa.get(INBOX, {"keyword": "nobody"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["results"], [])
        self.assertEqual(response.data["pagination"]["total"], 0)
        self.assertEqual(sum(response.data["counts"].values()), 0)

    def test_without_a_keyword_the_provider_is_never_asked(self):
        lookup = self.lookup()
        response = self.sa.get(INBOX, {"keyword": "", "search": "hello"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["pagination"]["total"], 4)
        lookup.assert_not_called()

    def test_a_failed_lookup_is_an_error_not_an_unfiltered_list(self):
        self.lookup(error=ProviderError(TOO_MANY))
        response = self.sa.get(INBOX, {"keyword": "nri"})
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("results", response.data)

    def test_a_company_without_a_connection_key_gets_a_400(self):
        DjangoWhatsappConnectionModel.objects.filter(id=self.conn_a.id).update(
            api_key_encrypted=""
        )
        self.lookup()
        response = self.sa.get(INBOX, {"keyword": "nri"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["detail"], NOT_SET_UP)

    def test_without_the_encryption_key_the_filter_is_503(self):
        self.lookup()
        with override_settings(WHATSAPP_ENCRYPTION_KEY=""):
            response = self.sa.get(INBOX, {"keyword": "nri"})
        self.assertEqual(response.status_code, 503)

    def test_a_keyword_that_is_too_long_is_a_validation_error(self):
        self.lookup()
        self.assertEqual(self.sa.get(INBOX, {"keyword": "x" * 101}).status_code, 400)

    def test_the_ids_are_cached_between_calls(self):
        lookup = self.lookup(["kw-1"])
        self.assertEqual(self.sa.get(INBOX, {"keyword": "nri"}).status_code, 200)
        self.assertEqual(self.sa.get(INBOX, {"keyword": "NRI"}).status_code, 200)
        lookup.assert_called_once()

    # -- tenant refusal --------------------------------------------------

    def test_another_companys_keyword_is_refused_on_inbox_and_bulk(self):
        lookup = self.lookup()
        selection = {
            "action": "reject",
            "select_all_matching": True,
            "filters": {"keyword": "nri"},
        }
        with override_settings(FAIGEN_COMPANY_ID=str(self.company_a.id)):
            refused = self.sb.get(INBOX, {"keyword": "nri"})
            preview = self.sb.post(PREVIEW, selection, format="json")
            execute = self.sb.post(
                EXECUTE,
                {**selection, "reason": "SPAM", "confirm_count": 1},
                format="json",
            )
            allowed = self.sa.get(INBOX, {"keyword": "nri"})
            no_keyword = self.sb.get(INBOX)
        for response in (refused, preview, execute):
            self.assertEqual(response.status_code, 400, response.data)
            self.assertEqual(response.data["detail"], KEYWORD_NOT_AVAILABLE)
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(no_keyword.status_code, 200)
        # Only the allowed company's request reached the provider.
        lookup.assert_called_once()
        self.assertEqual(self.state_of(self.b_chat), "PENDING")

    # -- bulk ------------------------------------------------------------

    def select_all(self, **extra):
        return {
            "action": "reject",
            "select_all_matching": True,
            "filters": {"keyword": "nri"},
            **extra,
        }

    def test_bulk_preview_and_execute_only_touch_matching_chats(self):
        self.lookup(["kw-1", "kw-2", "kw-3"])
        preview = self.sa.post(PREVIEW, self.select_all(), format="json")
        self.assertEqual(preview.status_code, 200, preview.data)
        # select_all_matching is PENDING only, so the rejected kw-2 is not in it.
        self.assertEqual(preview.data["total_matched"], 2)
        self.assertEqual(preview.data["actionable"], 2)

        execute = self.sa.post(
            EXECUTE,
            self.select_all(reason="SPAM", confirm_count=preview.data["actionable"]),
            format="json",
        )
        self.assertEqual(execute.status_code, 200, execute.data)
        self.assertEqual(execute.data["rejected"], 2)
        self.assertEqual(self.state_of(self.m1), "REJECTED")
        self.assertEqual(self.state_of(self.m3), "REJECTED")
        self.assertEqual(self.state_of(self.other), "PENDING")  # no keyword
        self.assertEqual(self.state_of(self.b_chat), "PENDING")  # other company

        batch = DjangoWhatsappBulkBatchModel.objects.get()
        self.assertEqual(batch.filter_snapshot["filters"]["keyword"], "nri")
        self.assertNotIn("conversation_ids", batch.filter_snapshot["filters"])

    def test_a_keyword_that_matches_nothing_selects_nothing(self):
        self.lookup([])
        preview = self.sa.post(PREVIEW, self.select_all(), format="json")
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.data["total_matched"], 0)
        execute = self.sa.post(
            EXECUTE, self.select_all(reason="SPAM", confirm_count=0), format="json"
        )
        self.assertEqual(execute.status_code, 400)  # nothing to do
        self.assertEqual(self.state_of(self.other), "PENDING")

    def test_bulk_refuses_when_the_lookup_fails(self):
        self.lookup(error=ProviderError(TOO_MANY))
        preview = self.sa.post(PREVIEW, self.select_all(), format="json")
        execute = self.sa.post(
            EXECUTE, self.select_all(reason="SPAM", confirm_count=3), format="json"
        )
        for response in (preview, execute):
            self.assertEqual(response.status_code, 502, response.data)
            self.assertEqual(response.data["detail"], TOO_MANY)
        # Nothing ran, not even partially.
        self.assertEqual(DjangoWhatsappBulkBatchModel.objects.count(), 0)
        for chat in (self.m1, self.m3, self.other):
            self.assertEqual(self.state_of(chat), "PENDING")

    def test_preview_and_execute_see_the_same_ids_despite_provider_drift(self):
        lookup = self.lookup(["kw-1", "kw-3"])
        preview = self.sa.post(PREVIEW, self.select_all(), format="json")
        self.assertEqual(preview.data["actionable"], 2)

        # The provider's data changes between the two calls...
        lookup.return_value = frozenset({"kw-1"})
        execute = self.sa.post(
            EXECUTE, self.select_all(reason="SPAM", confirm_count=2), format="json"
        )
        # ... but the cached ids keep COUNT_CHANGED from firing.
        self.assertEqual(execute.status_code, 200, execute.data)
        self.assertEqual(execute.data["rejected"], 2)
        lookup.assert_called_once()

    def test_a_selection_by_ids_does_not_ask_the_provider(self):
        lookup = self.lookup()
        body = {
            "action": "reject",
            "ids": [str(self.other.id)],
            "filters": {"keyword": "nri"},
        }
        preview = self.sa.post(PREVIEW, body, format="json")
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertEqual(preview.data["total_matched"], 1)
        lookup.assert_not_called()
