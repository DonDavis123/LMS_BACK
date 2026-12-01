from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings

from src.modules.whatsapp.application.interfaces.key_cipher import (
    ApiKeyCipher,
    EncryptionNotConfiguredError,
    KeyCannotBeDecryptedError,
)


class FernetApiKeyCipher(ApiKeyCipher):
    """Encrypts provider keys with env WHATSAPP_ENCRYPTION_KEY (Fernet)."""

    def __init__(self, secret: str | bytes | None = None):
        if secret is None:
            secret = getattr(settings, "WHATSAPP_ENCRYPTION_KEY", "")
        if isinstance(secret, str):
            secret = secret.strip().encode("utf-8")
        if not secret:
            raise EncryptionNotConfiguredError(
                "WhatsApp encryption is not configured on the server."
            )
        try:
            self._fernet = Fernet(secret)
        except (ValueError, TypeError):
            raise EncryptionNotConfiguredError(
                "WhatsApp encryption is not configured on the server."
            ) from None

    def encrypt(self, plain_key: str) -> str:
        return self._fernet.encrypt(plain_key.encode("utf-8")).decode("ascii")

    def decrypt(self, token: str) -> str:
        try:
            return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeError):
            raise KeyCannotBeDecryptedError(
                "The stored API key cannot be decrypted. Rotate the key."
            ) from None
