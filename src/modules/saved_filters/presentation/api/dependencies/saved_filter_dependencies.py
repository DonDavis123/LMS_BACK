from src.modules.saved_filters.application.use_cases.clear_filter import (
    ClearFilterUseCase,
)
from src.modules.saved_filters.application.use_cases.get_saved_filters import (
    GetSavedFiltersUseCase,
)
from src.modules.saved_filters.application.use_cases.save_filter import (
    SaveFilterUseCase,
)
from src.modules.saved_filters.infrastructure.persistence.django_saved_filter_repository import (
    DjangoSavedFilterRepository,
)
from src.modules.shared.application.tenant_context import TenantContext


def _repository(ctx: TenantContext) -> DjangoSavedFilterRepository:
    return DjangoSavedFilterRepository(company_id=ctx.company_id, user_id=ctx.user_id)


def get_saved_filters_use_case(ctx: TenantContext) -> GetSavedFiltersUseCase:
    return GetSavedFiltersUseCase(_repository(ctx))


def get_save_filter_use_case(ctx: TenantContext) -> SaveFilterUseCase:
    return SaveFilterUseCase(_repository(ctx))


def get_clear_filter_use_case(ctx: TenantContext) -> ClearFilterUseCase:
    return ClearFilterUseCase(_repository(ctx))
