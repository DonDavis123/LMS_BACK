"""Pull a company's provider chats into the holding table (Part 2).

Framework-free: repositories, the provider client, the cipher and the
transaction manager are injected. Nothing here logs or returns the API key.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import UUID

from src.modules.shared.application.dto.contact_point_match import RECORD_LEAD
from src.modules.shared.application.interfaces.contact_point_directory import (
    ContactPointDirectory,
)
from src.modules.shared.application.interfaces.transaction_manager import (
    TransactionManager,
)
from src.modules.shared.application.services.contact_field_rules import phone_error
from src.modules.whatsapp.application.interfaces.chat_repository import (
    ChatAlreadyExistsError,
    WhatsappChatRepository,
)
from src.modules.whatsapp.application.interfaces.connection_repository import (
    WhatsappConnectionRepository,
)
from src.modules.whatsapp.application.interfaces.key_cipher import ApiKeyCipher
from src.modules.whatsapp.application.interfaces.provider_client import (
    ProviderAuthError,
    ProviderChat,
    ProviderError,
    WhatsappProviderClient,
)
from src.modules.whatsapp.application.use_cases._common import (
    NOT_ENABLED,
    NOT_SET_UP,
    ConflictError,
)
from src.modules.whatsapp.domain.entities.whatsapp_chat import (
    ChatState,
    WhatsappChat,
)
from src.modules.whatsapp.domain.entities.whatsapp_connection import (
    WhatsappConnection,
)

logger = logging.getLogger(__name__)

MODE_AUTO = "auto"
MODE_FORCE_REAL = "force_real"
MAX_PAGES = 50

STATUS_SUCCESS = "SUCCESS"
STATUS_PARTIAL = "PARTIAL"
STATUS_FAILED = "FAILED"
STATUS_PREVIEW = "PREVIEW"

SYNC_RUNNING = "A sync is already running."
ALREADY_CONFIRMED = "The first import was already confirmed."

Clock = Callable[[], datetime]

# Told how many new leads a real sync just put in the inbox. It must never be
# able to fail a sync, so the use case calls it defensively.
NewLeadsNotifier = Callable[[int], None]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------- ingest


@dataclass(frozen=True)
class IngestResult:
    found: int = 0
    created: int = 0
    updated: int = 0
    skipped_clients: int = 0
    possible_merges: int = 0
    failed: int = 0
    would_create: int = 0

    def __add__(self, other: "IngestResult") -> "IngestResult":
        return IngestResult(
            found=self.found + other.found,
            created=self.created + other.created,
            updated=self.updated + other.updated,
            skipped_clients=self.skipped_clients + other.skipped_clients,
            possible_merges=self.possible_merges + other.possible_merges,
            failed=self.failed + other.failed,
            would_create=self.would_create + other.would_create,
        )


@dataclass
class _NewChat:
    chat: WhatsappChat
    is_client: bool


def _phone_e164(phone_full: str) -> str:
    # Never assume a country code: the provider's number already has one.
    return "+" + "".join(ch for ch in phone_full if ch.isdigit())


def _is_newer(incoming: datetime | None, stored: datetime | None) -> bool:
    if incoming is None:
        return False
    return stored is None or incoming > stored


class IngestWhatsappChatsUseCase:
    """Put ONE provider page into the holding table.

    Existing chats only get a newer last message. New chats are checked
    against the company's contacts/accounts/leads, numbered in one
    transaction, and stored. A dry run does the same work and writes nothing.
    """

    def __init__(
        self,
        chat_repository: WhatsappChatRepository,
        connection_repository: WhatsappConnectionRepository,
        directory: ContactPointDirectory,
        transaction_manager: TransactionManager,
    ):
        self.chat_repository = chat_repository
        self.connection_repository = connection_repository
        self.directory = directory
        self.transaction_manager = transaction_manager

    def execute(
        self,
        connection: WhatsappConnection,
        provider_page_chats: list[ProviderChat],
        dry_run: bool,
    ) -> IngestResult:
        return self.transaction_manager.execute(
            lambda: self._ingest(connection, provider_page_chats, dry_run)
        )

    # ------------------------------------------------------------------

    def _ingest(
        self,
        connection: WhatsappConnection,
        provider_chats: list[ProviderChat],
        dry_run: bool,
    ) -> IngestResult:
        found = len(provider_chats)
        failed = updated = skipped_clients = possible_merges = 0

        # The same conversation twice on one page is one chat.
        unique: dict[str, ProviderChat] = {}
        for chat in provider_chats:
            unique.setdefault(chat.conversation_id, chat)

        stored = self.chat_repository.get_by_conversation_ids(list(unique))

        # 1) classify (reads only)
        new_chats: list[_NewChat] = []
        for conversation_id, item in unique.items():
            phone = _phone_e164(item.phone_full)
            if phone_error(phone) is not None:
                failed += 1
                continue

            existing = stored.get(conversation_id)
            if existing is not None:
                updated += self._refresh(existing, item, dry_run)
                continue

            new_chats.append(self._classify(item, phone))

        # 2) number the non-client chats, first..first+n-1, in this transaction
        numbered = [entry for entry in new_chats if not entry.is_client]
        first = 0
        if numbered and not dry_run:
            first = self.connection_repository.allocate_lead_numbers(len(numbered))
        for offset, entry in enumerate(numbered):
            if dry_run:
                continue
            number = first + offset
            entry.chat.number = number
            entry.chat.temp_name = f"{connection.name_prefix} {number:04d}"

        # 3) store
        created = would_create = 0
        for entry in new_chats:
            if dry_run:
                if entry.is_client:
                    skipped_clients += 1
                else:
                    would_create += 1
                    if entry.chat.matched_record_type:
                        possible_merges += 1
                continue

            try:
                self.chat_repository.add(entry.chat, connection.id)
            except ChatAlreadyExistsError:
                # Stored meanwhile by another run: an existing chat now, so
                # it only gets the newer last message (its number is spent).
                updated += self._refresh_stored(entry.chat.conversation_id, unique)
                continue

            if entry.is_client:
                skipped_clients += 1
            else:
                created += 1
                if entry.chat.matched_record_type:
                    possible_merges += 1

        return IngestResult(
            found=found,
            created=created,
            updated=updated,
            skipped_clients=skipped_clients,
            possible_merges=possible_merges,
            failed=failed,
            would_create=would_create,
        )

    def _classify(self, item: ProviderChat, phone: str) -> _NewChat:
        chat = WhatsappChat(
            conversation_id=item.conversation_id,
            phone_e164=phone,
            first_message=item.first_message,
            first_message_at=item.first_message_at,
            last_message=item.last_message,
            last_message_at=item.last_message_at,
            state=ChatState.PENDING,
        )
        matches = self.directory.find_matches(emails=[], phones=[phone])

        # An existing contact or account wins over a lead.
        other = next((m for m in matches if m.record_type != RECORD_LEAD), None)
        if other is not None:
            chat.state = ChatState.CLIENT
            chat.matched_record_type = other.record_type
            chat.matched_record_id = other.record_id
            return _NewChat(chat, is_client=True)

        lead = next((m for m in matches if m.record_type == RECORD_LEAD), None)
        if lead is not None:
            chat.matched_record_type = RECORD_LEAD
            chat.matched_record_id = lead.record_id
        return _NewChat(chat, is_client=False)

    def _refresh(self, existing: WhatsappChat, item: ProviderChat, dry_run: bool) -> int:
        """Only last_message / last_message_at, only when the incoming one is
        newer. Returns 1 when something changed."""
        if not _is_newer(item.last_message_at, existing.last_message_at):
            return 0
        if not dry_run:
            self.chat_repository.update_last_message(
                existing.id, item.last_message, item.last_message_at
            )
        return 1

    def _refresh_stored(self, conversation_id: str, unique: dict[str, ProviderChat]) -> int:
        existing = self.chat_repository.get_by_conversation_ids([conversation_id]).get(
            conversation_id
        )
        if existing is None:
            return 0
        return self._refresh(existing, unique[conversation_id], dry_run=False)


# ----------------------------------------------------------------------- sync


class SyncConnectionUseCase:
    """One sync of ONE company: provider -> holding table, with a log.

    ``auto`` is a dry run until the first import is confirmed; ``force_real``
    always imports (used by the confirm step).
    """

    def __init__(
        self,
        connection_repository: WhatsappConnectionRepository,
        ingest: IngestWhatsappChatsUseCase,
        provider_client: WhatsappProviderClient,
        cipher_factory: Callable[[], ApiKeyCipher],
        clock: Clock = _utc_now,
        new_leads_notifier: NewLeadsNotifier | None = None,
    ):
        self.connection_repository = connection_repository
        self.ingest = ingest
        self.provider_client = provider_client
        self.cipher_factory = cipher_factory
        self.clock = clock
        self.new_leads_notifier = new_leads_notifier

    def execute(self, mode: str = MODE_AUTO) -> dict:
        if mode not in (MODE_AUTO, MODE_FORCE_REAL):
            raise ValueError("mode must be auto or force_real.")

        connection = self.connection_repository.get()
        if connection is None:
            raise ValueError(NOT_SET_UP)
        if not connection.is_running:
            raise ValueError(NOT_ENABLED)
        if not connection.has_key or not connection.provider_base_url:
            raise ValueError(NOT_SET_UP)

        if not self.connection_repository.try_acquire_sync_lease():
            raise ConflictError(SYNC_RUNNING)
        try:
            # Read again under the lease: this is the state the run uses.
            connection = self.connection_repository.get() or connection
            return self._run(connection, mode)
        finally:
            self.connection_repository.release_sync_lease()

    # ------------------------------------------------------------------

    def _run(self, connection: WhatsappConnection, mode: str) -> dict:
        dry_run = connection.first_import_confirmed_at is None and mode != MODE_FORCE_REAL
        started_at = self.clock()

        # The plain key lives only in this local variable.
        plain_key = self.cipher_factory().decrypt(connection.api_key_encrypted)

        totals = IngestResult()
        invalid_rows = 0
        error_message = ""
        try:
            self.provider_client.trigger_sync(connection.provider_base_url, plain_key)
            for page_number in range(1, MAX_PAGES + 1):
                page = self.provider_client.fetch_page(
                    connection.provider_base_url, plain_key, page_number
                )
                invalid_rows += page.invalid_rows
                totals = totals + self.ingest.execute(connection, page.chats, dry_run)
                if page.page >= page.pages:
                    break
        except ProviderAuthError:
            error_message = "The provider rejected the API key."
        except ProviderError as error:
            error_message = str(error) or "The provider request failed."

        finished_at = self.clock()
        # Rows the provider sent that cannot become chats count as failed.
        failed = totals.failed + invalid_rows
        found = totals.found + invalid_rows

        if error_message:
            status = STATUS_FAILED
        elif dry_run:
            status = STATUS_PREVIEW
        elif failed > 0:
            status = STATUS_PARTIAL
        else:
            status = STATUS_SUCCESS

        if dry_run:
            summary = {
                "found": found,
                "would_create": totals.would_create,
                "clients": totals.skipped_clients,
                "possible_merges": totals.possible_merges,
                "invalid": failed,
                "generated_at": finished_at.isoformat(),
            }
        else:
            summary = {
                "found": found,
                "created": totals.created,
                "updated": totals.updated,
                "clients": totals.skipped_clients,
                "possible_merges": totals.possible_merges,
                "failed": failed,
            }

        log = self.connection_repository.add_sync_log(
            status=status,
            found=found,
            created=totals.created,
            updated=totals.updated,
            skipped_clients=totals.skipped_clients,
            possible_merges=totals.possible_merges,
            failed=failed,
            error_message=error_message,
            started_at=started_at,
            finished_at=finished_at,
        )
        self.connection_repository.record_sync_result(status, summary, finished_at)

        # Chats stored before a later page failed are real, so a FAILED run
        # that still created some counts. A dry run stores nothing.
        if not dry_run and totals.created > 0:
            self._notify_new_leads(totals.created, connection)
        return log

    def _notify_new_leads(self, created: int, connection: WhatsappConnection) -> None:
        if self.new_leads_notifier is None:
            return
        try:
            self.new_leads_notifier(created)
        except Exception:
            # The sync and its log are already saved. Never the key: only the
            # connection id is logged.
            logger.exception(
                "WhatsApp new-leads notification failed for connection_id=%s",
                connection.id,
            )


class GetFirstImportPreviewUseCase:
    """What the first import would do, without importing anything."""

    PREVIEW_KEYS = ("found", "would_create", "clients", "possible_merges", "invalid", "generated_at")

    def __init__(
        self,
        connection_repository: WhatsappConnectionRepository,
        sync: SyncConnectionUseCase,
    ):
        self.connection_repository = connection_repository
        self.sync = sync

    def execute(self) -> dict:
        connection = self.connection_repository.get()
        if connection is None:
            raise ValueError(NOT_SET_UP)
        if connection.first_import_confirmed_at is not None:
            raise ConflictError(ALREADY_CONFIRMED)

        if connection.last_sync_status == STATUS_PREVIEW and connection.last_sync_summary:
            return self._preview(connection.last_sync_summary)

        log = self.sync.execute(MODE_AUTO)
        if log["status"] == STATUS_FAILED:
            raise ValueError(log["error_message"] or "The provider request failed.")

        connection = self.connection_repository.get()
        if (
            connection is None
            or connection.last_sync_status != STATUS_PREVIEW
            or connection.first_import_confirmed_at is not None
        ):
            raise ConflictError(ALREADY_CONFIRMED)
        return self._preview(connection.last_sync_summary)

    @classmethod
    def _preview(cls, summary: dict) -> dict:
        return {key: summary.get(key) for key in cls.PREVIEW_KEYS}


class ConfirmFirstImportUseCase:
    """Run the first real import, then mark it confirmed."""

    def __init__(
        self,
        connection_repository: WhatsappConnectionRepository,
        sync: SyncConnectionUseCase,
        clock: Clock = _utc_now,
    ):
        self.connection_repository = connection_repository
        self.sync = sync
        self.clock = clock

    def execute(self) -> dict:
        connection = self.connection_repository.get()
        if connection is None:
            raise ValueError(NOT_SET_UP)
        if connection.first_import_confirmed_at is not None:
            raise ConflictError(ALREADY_CONFIRMED)

        log = self.sync.execute(MODE_FORCE_REAL)
        if log["status"] != STATUS_FAILED:
            self.connection_repository.confirm_first_import(self.clock())
        return log


@dataclass(frozen=True)
class SyncAllResult:
    companies_synced: int = 0
    chats_created: int = 0
    chats_updated: int = 0
    failed_company_ids: list[UUID] = field(default_factory=list)

    @property
    def failures(self) -> int:
        return len(self.failed_company_ids)


class SyncAllConnectionsUseCase:
    """The cron: every active company with a running, confirmed connection."""

    def __init__(
        self,
        company_ids_provider: Callable[[], list[UUID]],
        connection_repository_factory: Callable[[UUID], WhatsappConnectionRepository],
        sync_factory: Callable[[UUID], SyncConnectionUseCase],
    ):
        self.company_ids_provider = company_ids_provider
        self.connection_repository_factory = connection_repository_factory
        self.sync_factory = sync_factory

    def execute(self) -> SyncAllResult:
        synced = created = updated = 0
        failed_company_ids: list[UUID] = []

        for company_id in self.company_ids_provider():
            try:
                connection = self.connection_repository_factory(company_id).get()
                if (
                    connection is None
                    or not connection.is_running
                    or not connection.has_key
                    or not connection.provider_base_url
                    # Unconfirmed companies are previewed only on demand.
                    or connection.first_import_confirmed_at is None
                ):
                    continue

                log = self.sync_factory(company_id).execute(MODE_AUTO)
            except ConflictError:
                # A run is already in progress for this company: not a failure.
                continue
            except Exception:
                # Never the key: only the company id is logged.
                logger.exception("WhatsApp sync failed for company_id=%s", company_id)
                failed_company_ids.append(company_id)
                continue

            if log["status"] == STATUS_FAILED:
                logger.warning("WhatsApp sync failed for company_id=%s", company_id)
                failed_company_ids.append(company_id)
                continue
            synced += 1
            created += log["created"]
            updated += log["updated"]

        return SyncAllResult(
            companies_synced=synced,
            chats_created=created,
            chats_updated=updated,
            failed_company_ids=failed_company_ids,
        )
