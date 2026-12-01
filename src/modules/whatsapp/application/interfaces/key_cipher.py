from abc import ABC, abstractmethod


class EncryptionNotConfiguredError(RuntimeError):
    """WHATSAPP_ENCRYPTION_KEY is missing or invalid."""


class KeyCannotBeDecryptedError(RuntimeError):
    """The stored token was made with another encryption key."""


class ApiKeyCipher(ABC):
    @abstractmethod
    def encrypt(self, plain_key: str) -> str:
        ...

    @abstractmethod
    def decrypt(self, token: str) -> str:
        ...

    @staticmethod
    def fingerprint(plain_key: str) -> str:
        import hashlib

        return hashlib.sha256(plain_key.encode("utf-8")).hexdigest()
