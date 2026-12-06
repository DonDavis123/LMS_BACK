from uuid import UUID

from django.conf import settings as django_settings

from src.modules.companies.infrastructure.persistence.active_companies import (
    get_active_company_ids,
)
from src.modules.companies.infrastructure.persistence.django_company_repository import (
    DjangoCompanyRepository,
)
from src.modules.companies.infrastructure.persistence.django_platform_audit_log_repository import (
    DjangoPlatformAuditLogRepository,
)
from src.modules.leads.infrastructure.persistence.django_lead_repository import (
    DjangoLeadRepository,
)
from src.modules.leads.presentation.api.dependencies.lead_dependencies import (
    get_create_lead_use_case,
    get_delete_lead_use_case,
    get_update_lead_use_case,
    recorder,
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
from src.modules.whatsapp.application.services.keyword_filter import (
    KeywordFilterResolver,
)
from src.modules.whatsapp.application.services.owner_assigner import OwnerAssigner
from src.modules.whatsapp.infrastructure.notifications.new_leads_notifier import (
    SuperadminNewLeadsNotifier,
)
from src.modules.whatsapp.application.use_cases.approve_chat import ApproveChatUseCase
from src.modules.whatsapp.application.use_cases.bulk_inbox import (
    BulkExecuteUseCase,
    BulkPreviewUseCase,
    UndoBulkBatchUseCase,
)
from src.modules.whatsapp.application.use_cases.company_connection import (
    GetCompanyConnectionUseCase,
    ListSyncLogsUseCase,
    UpdateCompanyConnectionUseCase,
)
from src.modules.whatsapp.application.use_cases.inbox import (
    GetInboxChatUseCase,
    InboxRowBuilder,
    InboxSummaryUseCase,
    ListInboxUseCase,
)
from src.modules.whatsapp.application.use_cases.operator_connection import (
    GetOperatorConnectionUseCase,
    RotateKeyUseCase,
    TestConnectionUseCase,
    UpdateOperatorConnectionUseCase,
)
from src.modules.whatsapp.application.use_cases.review_chat import (
    MergeChatUseCase,
    RejectChatUseCase,
    RestoreChatUseCase,
)
from src.modules.whatsapp.application.use_cases.sync import (
    ConfirmFirstImportUseCase,
    GetFirstImportPreviewUseCase,
    IngestWhatsappChatsUseCase,
    SyncAllConnectionsUseCase,
    SyncConnectionUseCase,
)
from src.modules.whatsapp.infrastructure.persistence.django_bulk_batch_repository import (
    DjangoWhatsappBulkBatchRepository,
)
from src.modules.whatsapp.infrastructure.persistence.django_chat_repository import (
    DjangoWhatsappChatRepository,
)
from src.modules.whatsapp.infrastructure.persistence.django_connection_repository import (
    DjangoWhatsappConnectionRepository,
)
from src.modules.whatsapp.infrastructure.persistence.django_record_name_lookup import (
    DjangoRecordNameLookup,
)
from src.modules.whatsapp.infrastructure.provider.company_keyword_gate import (
    CompanyKeywordGate,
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
        new_leads_notifier=SuperadminNewLeadsNotifier(company_id),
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


# -------------------------------------------------------------------- inbox
# Always built for ONE company, from the TenantContext of the reviewing
# SUPERADMIN. The context is also the actor of the leads and timeline events.


def _chat_repository(ctx: TenantContext) -> DjangoWhatsappChatRepository:
    return DjangoWhatsappChatRepository(company_id=ctx.company_id)


def _row_builder(ctx: TenantContext) -> InboxRowBuilder:
    return InboxRowBuilder(DjangoRecordNameLookup(company_id=ctx.company_id))


def get_list_inbox_use_case(ctx: TenantContext) -> ListInboxUseCase:
    return ListInboxUseCase(_chat_repository(ctx), _row_builder(ctx))


def get_keyword_filter_resolver(ctx: TenantContext) -> CompanyKeywordGate:
    """Resolves the inbox "keyword" filter for ONE company.

    The gate refuses a company that may not use the faigen key (400), then the
    resolver asks the company's own leads provider, through a short cache so the
    list and the bulk calls see the same ids.
    """
    lookup = CachedConversationKeywordLookup(
        HttpProviderClient(),
        ctx.company_id,
        ttl=django_settings.KEYWORD_IDS_CACHE_SECONDS,
    )
    resolver = KeywordFilterResolver(
        _connection_repository(ctx.company_id), FernetApiKeyCipher, lookup
    )
    return CompanyKeywordGate(resolver, ctx.company_id)


def get_keyword_catalog() -> CachedKeywordCatalog:
    """The inbox keyword chips (faigen, one global key), cached per company."""
    return CachedKeywordCatalog(
        FaigenKeywordCatalog(), ttl=django_settings.KEYWORD_CATALOG_CACHE_SECONDS
    )


def get_inbox_summary_use_case(ctx: TenantContext) -> InboxSummaryUseCase:
    return InboxSummaryUseCase(_chat_repository(ctx))


def get_inbox_chat_use_case(ctx: TenantContext) -> GetInboxChatUseCase:
    return GetInboxChatUseCase(_chat_repository(ctx), _row_builder(ctx))


def _owner_assigner(ctx: TenantContext) -> OwnerAssigner:
    return OwnerAssigner(DjangoUserRepository(company_id=ctx.company_id))


def get_approve_chat_use_case(ctx: TenantContext) -> ApproveChatUseCase:
    return ApproveChatUseCase(
        _chat_repository(ctx),
        _connection_repository(ctx.company_id),
        DjangoContactPointDirectory(company_id=ctx.company_id),
        _owner_assigner(ctx),
        get_create_lead_use_case,
        recorder,
        DjangoTransactionManager(),
    )


def get_reject_chat_use_case(ctx: TenantContext) -> RejectChatUseCase:
    return RejectChatUseCase(_chat_repository(ctx), DjangoTransactionManager())


def get_restore_chat_use_case(ctx: TenantContext) -> RestoreChatUseCase:
    return RestoreChatUseCase(_chat_repository(ctx), DjangoTransactionManager())


def get_merge_chat_use_case(ctx: TenantContext) -> MergeChatUseCase:
    return MergeChatUseCase(
        _chat_repository(ctx),
        DjangoLeadRepository(company_id=ctx.company_id),
        get_update_lead_use_case,
        recorder,
        DjangoTransactionManager(),
    )


def _bulk_cap() -> int:
    # Read per request, so a changed setting applies without a restart.
    return int(django_settings.WHATSAPP_BULK_MAX_ACTION)


def get_bulk_preview_use_case(ctx: TenantContext) -> BulkPreviewUseCase:
    return BulkPreviewUseCase(_chat_repository(ctx), _bulk_cap())


def get_bulk_execute_use_case(ctx: TenantContext) -> BulkExecuteUseCase:
    return BulkExecuteUseCase(
        DjangoWhatsappBulkBatchRepository(company_id=ctx.company_id),
        _chat_repository(ctx),
        _connection_repository(ctx.company_id),
        _owner_assigner(ctx),
        get_approve_chat_use_case(ctx),
        get_reject_chat_use_case(ctx),
        _bulk_cap(),
    )


def get_undo_bulk_use_case(ctx: TenantContext) -> UndoBulkBatchUseCase:
    return UndoBulkBatchUseCase(
        DjangoWhatsappBulkBatchRepository(company_id=ctx.company_id),
        _chat_repository(ctx),
        DjangoLeadRepository(company_id=ctx.company_id),
        get_restore_chat_use_case(ctx),
        get_delete_lead_use_case,
        DjangoTransactionManager(),
    )
