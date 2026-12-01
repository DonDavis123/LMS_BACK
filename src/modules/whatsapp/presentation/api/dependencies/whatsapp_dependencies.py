from uuid import UUID

from src.modules.companies.infrastructure.persistence.active_companies import (
    get_active_company_ids,
)
from src.modules.companies.infrastructure.persistence.django_company_repository import (
    DjangoCompanyRepository,
)
from src.modules.companies.infrastructure.persistence.django_platform_audit_log_repository import (
    DjangoPlatformAuditLogRepository,
)
from src.modules.picklists.infrastructure.persistence.django_picklist_repository import (
    DjangoPicklistRepository,
)
from src.modules.shared.application.tenant_context import TenantContext
from src.modules.shared.infrastructure.persistence.django_contact_point_directory import (
    DjangoContactPointDirectory,
)
from src.modules.shared.infrastructure.transactions.django_transaction_manager import (
    DjangoTransactionManager,
)
from src.modules.users.infrastructure.persistence.user_repository import (
    DjangoUserRepository,
)
from src.modules.whatsapp.application.use_cases.company_connection import (
    GetCompanyConnectionUseCase,
    ListSyncLogsUseCase,
    UpdateCompanyConnectionUseCase,
)
from src.modules.whatsapp.application.use_cases.operator_connection import (
    GetOperatorConnectionUseCase,
    RotateKeyUseCase,
    TestConnectionUseCase,
    UpdateOperatorConnectionUseCase,
)
from src.modules.whatsapp.application.use_cases.sync import (
    ConfirmFirstImportUseCase,
    GetFirstImportPreviewUseCase,
    IngestWhatsappChatsUseCase,
    SyncAllConnectionsUseCase,
    SyncConnectionUseCase,
)
from src.modules.whatsapp.infrastructure.persistence.django_chat_repository import (
    DjangoWhatsappChatRepository,
)
from src.modules.whatsapp.infrastructure.persistence.django_connection_repository import (
    DjangoWhatsappConnectionRepository,
)
from src.modules.whatsapp.infrastructure.provider.http_provider_client import (
    HttpProviderClient,
)
from src.modules.whatsapp.infrastructure.security.fernet_key_cipher import (
    FernetApiKeyCipher,
)


def _connection_repository(company_id: UUID) -> DjangoWhatsappConnectionRepository:
    return DjangoWhatsappConnectionRepository(company_id=company_id)


def _picklist_repository(company_id: UUID) -> DjangoPicklistRepository:
    return DjangoPicklistRepository(company_id=company_id)


# ----------------------------------------------------------------- operator
# The company comes from the URL, and the use case checks that it exists.


def get_operator_connection_use_case() -> GetOperatorConnectionUseCase:
    return GetOperatorConnectionUseCase(
        DjangoCompanyRepository(),
        _connection_repository,
        DjangoPlatformAuditLogRepository(),
    )


def get_update_operator_connection_use_case() -> UpdateOperatorConnectionUseCase:
    return UpdateOperatorConnectionUseCase(
        DjangoCompanyRepository(),
        _connection_repository,
        _picklist_repository,
        FernetApiKeyCipher,
        DjangoTransactionManager(),
        DjangoPlatformAuditLogRepository(),
    )


def get_rotate_key_use_case() -> RotateKeyUseCase:
    return RotateKeyUseCase(
        DjangoCompanyRepository(),
        _connection_repository,
        FernetApiKeyCipher,
        DjangoTransactionManager(),
        DjangoPlatformAuditLogRepository(),
    )


def get_test_connection_use_case() -> TestConnectionUseCase:
    return TestConnectionUseCase(
        DjangoCompanyRepository(),
        _connection_repository,
        FernetApiKeyCipher,
        HttpProviderClient(),
        DjangoPlatformAuditLogRepository(),
    )


# ------------------------------------------------------------------ company
# The company always comes from the TenantContext (the authenticated user).


def get_company_connection_use_case(ctx: TenantContext) -> GetCompanyConnectionUseCase:
    return GetCompanyConnectionUseCase(_connection_repository(ctx.company_id), ctx.company_id)


def get_update_company_connection_use_case(
    ctx: TenantContext,
) -> UpdateCompanyConnectionUseCase:
    return UpdateCompanyConnectionUseCase(
        _connection_repository(ctx.company_id),
        DjangoUserRepository(company_id=ctx.company_id),
        _picklist_repository(ctx.company_id),
        DjangoTransactionManager(),
    )


def get_list_sync_logs_use_case(ctx: TenantContext) -> ListSyncLogsUseCase:
    return ListSyncLogsUseCase(_connection_repository(ctx.company_id))


# --------------------------------------------------------------------- sync
# Always built for ONE company: from the TenantContext, or from the cron's
# own list of active companies. Never from a request body.


def get_sync_connection_use_case(company_id: UUID) -> SyncConnectionUseCase:
    connection_repository = _connection_repository(company_id)
    return SyncConnectionUseCase(
        connection_repository,
        IngestWhatsappChatsUseCase(
            DjangoWhatsappChatRepository(company_id=company_id),
            connection_repository,
            DjangoContactPointDirectory(company_id=company_id),
            DjangoTransactionManager(),
        ),
        HttpProviderClient(),
        FernetApiKeyCipher,
    )


def get_first_import_preview_use_case(ctx: TenantContext) -> GetFirstImportPreviewUseCase:
    return GetFirstImportPreviewUseCase(
        _connection_repository(ctx.company_id),
        get_sync_connection_use_case(ctx.company_id),
    )


def get_confirm_first_import_use_case(ctx: TenantContext) -> ConfirmFirstImportUseCase:
    return ConfirmFirstImportUseCase(
        _connection_repository(ctx.company_id),
        get_sync_connection_use_case(ctx.company_id),
    )


def get_sync_all_connections_use_case() -> SyncAllConnectionsUseCase:
    return SyncAllConnectionsUseCase(
        get_active_company_ids,
        _connection_repository,
        get_sync_connection_use_case,
    )
