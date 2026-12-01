from typing import Callable
from uuid import UUID

from src.modules.companies.application.interfaces.company_repository import (
    CompanyRepository,
)
from src.modules.companies.application.interfaces.platform_audit_log_repository import (
    PlatformAuditLogRepository,
)
from src.modules.companies.application.use_cases._guards import require_platform_admin
from src.modules.companies.domain.entities.platform_audit_action import (
    PlatformAuditAction,
)
from src.modules.companies.domain.entities.platform_audit_log import PlatformAuditLog
from src.modules.picklists.application.interfaces.picklist_repository import (
    PicklistRepository,
)
from src.modules.shared.application.interfaces.transaction_manager import (
    TransactionManager,
)
from src.modules.users.domain.entities.user import User
from src.modules.whatsapp.application.dto.connection_dto import ConnectionDTO
from src.modules.whatsapp.application.interfaces.connection_repository import (
    KeyAlreadyLinkedError,
    WhatsappConnectionRepository,
)
from src.modules.whatsapp.application.interfaces.key_cipher import ApiKeyCipher
from src.modules.whatsapp.application.interfaces.provider_client import (
    ProviderProbe,
    WhatsappProviderClient,
)
from src.modules.whatsapp.application.use_cases._common import (
    ensure_lead_source_option,
    normalize_api_key,
    normalize_base_url,
    normalize_number,
    to_dto,
)
from src.modules.whatsapp.domain.entities.whatsapp_connection import (
    WhatsappConnection,
)

COMPANY_NOT_FOUND = "Company not found."
CONNECTION_MISSING = "WhatsApp is not set up for this company yet."

RepositoryFactory = Callable[[UUID], WhatsappConnectionRepository]
PicklistFactory = Callable[[UUID], PicklistRepository]


class _OperatorUseCase:
    def __init__(
        self,
        company_repository: CompanyRepository,
        connection_repository_factory: RepositoryFactory,
        platform_audit_log_repository: PlatformAuditLogRepository,
    ):
        self.company_repository = company_repository
        self.connection_repository_factory = connection_repository_factory
        self.platform_audit_log_repository = platform_audit_log_repository

    def _guard(self, current_user: User, company_id: UUID) -> WhatsappConnectionRepository:
        require_platform_admin(current_user)
        if self.company_repository.get_by_id(company_id) is None:
            raise ValueError(COMPANY_NOT_FOUND)
        return self.connection_repository_factory(company_id)

    def _audit(self, action, current_user, company_id, metadata) -> None:
        # Metadata never holds the key (or anything derived from it).
        self.platform_audit_log_repository.add(
            PlatformAuditLog.create(
                action=action,
                actor=current_user,
                company_id=company_id,
                metadata=metadata,
            )
        )

    @staticmethod
    def _link_key(
        repository: WhatsappConnectionRepository,
        cipher: ApiKeyCipher,
        connection: WhatsappConnection,
        plain_key: str,
    ) -> None:
        fingerprint = cipher.fingerprint(plain_key)
        if repository.fingerprint_used_by_other_company(fingerprint):
            raise KeyAlreadyLinkedError()
        connection.api_key_encrypted = cipher.encrypt(plain_key)
        connection.api_key_fingerprint = fingerprint


class GetOperatorConnectionUseCase(_OperatorUseCase):
    def execute(self, current_user: User, company_id: UUID) -> ConnectionDTO:
        repository = self._guard(current_user, company_id)
        connection = repository.get() or WhatsappConnection(company_id=company_id)
        return to_dto(connection)


class UpdateOperatorConnectionUseCase(_OperatorUseCase):
    def __init__(
        self,
        company_repository: CompanyRepository,
        connection_repository_factory: RepositoryFactory,
        picklist_repository_factory: PicklistFactory,
        cipher_factory: Callable[[], ApiKeyCipher],
        transaction_manager: TransactionManager,
        platform_audit_log_repository: PlatformAuditLogRepository,
    ):
        super().__init__(
            company_repository,
            connection_repository_factory,
            platform_audit_log_repository,
        )
        self.picklist_repository_factory = picklist_repository_factory
        self.cipher_factory = cipher_factory
        self.transaction_manager = transaction_manager

    def execute(self, current_user: User, company_id: UUID, changes: dict) -> ConnectionDTO:
        repository = self._guard(current_user, company_id)

        def run() -> ConnectionDTO:
            connection = repository.get_for_update() or WhatsappConnection(
                company_id=company_id
            )
            changed = self._apply(repository, connection, changes)

            if connection.is_enabled:
                missing = [
                    name
                    for name, value in (
                        ("provider_base_url", connection.provider_base_url),
                        ("api_key", connection.has_key),
                        ("whatsapp_number", connection.whatsapp_number),
                    )
                    if not value
                ]
                if missing:
                    raise ValueError(
                        "Cannot enable WhatsApp before setting: " + ", ".join(missing) + "."
                    )

            saved = repository.save(connection)

            if saved.is_enabled:
                ensure_lead_source_option(
                    self.picklist_repository_factory(company_id), saved.lead_source
                )

            self._audit(
                PlatformAuditAction.WHATSAPP_CONNECTION_UPDATED,
                current_user,
                company_id,
                {"changed": sorted(changed), "is_enabled": saved.is_enabled},
            )
            return to_dto(saved)

        return self.transaction_manager.execute(run)

    def _apply(
        self,
        repository: WhatsappConnectionRepository,
        connection: WhatsappConnection,
        changes: dict,
    ) -> set[str]:
        changed: set[str] = set()

        if "provider_base_url" in changes:
            connection.provider_base_url = normalize_base_url(changes["provider_base_url"])
            changed.add("provider_base_url")

        if "whatsapp_number" in changes:
            connection.whatsapp_number = normalize_number(changes["whatsapp_number"])
            changed.add("whatsapp_number")

        if "api_key" in changes:
            if connection.has_key:
                raise ValueError("A key is already set. Use rotate-key to replace it.")
            self._link_key(
                repository,
                self.cipher_factory(),
                connection,
                normalize_api_key(changes["api_key"]),
            )
            changed.add("api_key")

        if "is_enabled" in changes:
            if not isinstance(changes["is_enabled"], bool):
                raise ValueError("is_enabled must be true or false.")
            connection.is_enabled = changes["is_enabled"]
            changed.add("is_enabled")

        return changed


class RotateKeyUseCase(_OperatorUseCase):
    def __init__(
        self,
        company_repository: CompanyRepository,
        connection_repository_factory: RepositoryFactory,
        cipher_factory: Callable[[], ApiKeyCipher],
        transaction_manager: TransactionManager,
        platform_audit_log_repository: PlatformAuditLogRepository,
    ):
        super().__init__(
            company_repository,
            connection_repository_factory,
            platform_audit_log_repository,
        )
        self.cipher_factory = cipher_factory
        self.transaction_manager = transaction_manager

    def execute(self, current_user: User, company_id: UUID, new_key) -> ConnectionDTO:
        repository = self._guard(current_user, company_id)
        plain_key = normalize_api_key(new_key)

        def run() -> ConnectionDTO:
            connection = repository.get_for_update()
            if connection is None:
                raise ValueError(CONNECTION_MISSING)
            self._link_key(repository, self.cipher_factory(), connection, plain_key)
            saved = repository.save(connection)
            self._audit(
                PlatformAuditAction.WHATSAPP_KEY_ROTATED, current_user, company_id, {}
            )
            return to_dto(saved)

        return self.transaction_manager.execute(run)


class TestConnectionUseCase(_OperatorUseCase):
    # Not a test case for pytest/unittest collection.
    __test__ = False

    def __init__(
        self,
        company_repository: CompanyRepository,
        connection_repository_factory: RepositoryFactory,
        cipher_factory: Callable[[], ApiKeyCipher],
        provider_client: WhatsappProviderClient,
        platform_audit_log_repository: PlatformAuditLogRepository,
    ):
        super().__init__(
            company_repository,
            connection_repository_factory,
            platform_audit_log_repository,
        )
        self.cipher_factory = cipher_factory
        self.provider_client = provider_client

    def execute(self, current_user: User, company_id: UUID) -> ProviderProbe:
        repository = self._guard(current_user, company_id)
        connection = repository.get()
        if connection is None or not connection.provider_base_url or not connection.has_key:
            raise ValueError("Set the provider URL and API key first.")

        plain_key = self.cipher_factory().decrypt(connection.api_key_encrypted)
        # Plain key lives only in this local variable, for the one request.
        result = self.provider_client.probe(connection.provider_base_url, plain_key)

        self._audit(
            PlatformAuditAction.WHATSAPP_CONNECTION_TESTED,
            current_user,
            company_id,
            {"ok": result.ok},
        )
        return result
