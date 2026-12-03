from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from src.modules.saved_filters.presentation.api.dependencies.saved_filter_dependencies import (
    get_clear_filter_use_case,
    get_save_filter_use_case,
    get_saved_filters_use_case,
)
from src.modules.shared.presentation.permissions import IsCompanyUser
from src.modules.shared.presentation.tenant import get_tenant_context

from ..serializers.saved_filter import SavedFilterSerializer, SaveFilterSerializer


def _error(error: ValueError) -> Response:
    return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)


class SavedFiltersListView(APIView):
    """Every screen's saved filters of the signed-in user, in one call.

    The app reads this once after sign-in, so a filter applied on any screen
    is still there after switching to another tab / feature and coming back
    (and after a reload or a new session).
    """

    permission_classes = [IsAuthenticated, IsCompanyUser]

    def get(self, request):
        saved = get_saved_filters_use_case(get_tenant_context(request)).execute_all()
        return Response(
            {"filters": {item.scope: item.filters for item in saved}},
            status=status.HTTP_200_OK,
        )


class SavedFilterDetailView(APIView):
    permission_classes = [IsAuthenticated, IsCompanyUser]

    def get(self, request, scope: str):
        ctx = get_tenant_context(request)
        try:
            saved = get_saved_filters_use_case(ctx).execute_one(scope)
        except ValueError as error:
            return _error(error)

        if saved is None:
            # Nothing saved yet: the screen simply starts with no filters.
            return Response(
                {"scope": scope.strip().lower(), "filters": {}, "updated_at": None},
                status=status.HTTP_200_OK,
            )
        return Response(SavedFilterSerializer(saved).data, status=status.HTTP_200_OK)

    def put(self, request, scope: str):
        serializer = SaveFilterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            saved = get_save_filter_use_case(get_tenant_context(request)).execute(
                scope=scope,
                filters=serializer.validated_data["filters"],
            )
        except ValueError as error:
            return _error(error)

        return Response(SavedFilterSerializer(saved).data, status=status.HTTP_200_OK)

    def delete(self, request, scope: str):
        try:
            get_clear_filter_use_case(get_tenant_context(request)).execute(scope)
        except ValueError as error:
            return _error(error)

        return Response(status=status.HTTP_204_NO_CONTENT)
