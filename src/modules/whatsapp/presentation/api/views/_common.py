from rest_framework import status
from rest_framework.response import Response

from src.modules.whatsapp.application.interfaces.key_cipher import (
    EncryptionNotConfiguredError,
    KeyCannotBeDecryptedError,
)
from src.modules.whatsapp.application.interfaces.keyword_provider import (
    KeywordCatalogNotConfigured,
)
from src.modules.whatsapp.application.interfaces.provider_client import ProviderError
from src.modules.whatsapp.application.use_cases._common import ConflictError
from src.modules.whatsapp.application.use_cases.chat_errors import (
    BATCH_NOT_FOUND,
    CHAT_NOT_FOUND,
    InboxConflict,
)

# What the keyword filter can raise: ValueError (not set up, refused, 400/404),
# ProviderError (502, or 503 when the catalog is not configured) and the cipher
# errors (503 / 409).
KEYWORD_ERRORS = (
    ValueError,
    ProviderError,
    EncryptionNotConfiguredError,
    KeyCannotBeDecryptedError,
)


def failure(error: Exception) -> Response:
    """Map a use-case error to a response. Messages never contain the key."""
    message = str(error)
    if isinstance(error, InboxConflict):
        # 409 with a machine-readable code (and e.g. the matched record).
        return Response(
            {"detail": message, **error.payload()}, status=status.HTTP_409_CONFLICT
        )
    if isinstance(error, (EncryptionNotConfiguredError, KeywordCatalogNotConfigured)):
        code = status.HTTP_503_SERVICE_UNAVAILABLE
    elif isinstance(error, ProviderError):
        # Only the keyword views can get here (see KEYWORD_ERRORS): no other
        # view catches a ProviderError, so no existing status code changes.
        code = status.HTTP_502_BAD_GATEWAY
    elif isinstance(error, (KeyCannotBeDecryptedError, ConflictError)):
        code = status.HTTP_409_CONFLICT
    elif message in ("Company not found.", CHAT_NOT_FOUND, BATCH_NOT_FOUND):
        code = status.HTTP_404_NOT_FOUND
    else:
        code = status.HTTP_400_BAD_REQUEST
    return Response({"detail": message}, status=code)


def sent_fields(serializer, names) -> dict:
    """Only what the client sent; the rest stays untouched."""
    data = serializer.validated_data
    return {name: data[name] for name in names if name in data}
