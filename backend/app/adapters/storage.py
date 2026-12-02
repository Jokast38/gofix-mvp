import base64
import hashlib
import os
import uuid
from abc import ABC, abstractmethod
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings

# Encrypted private file = MAGIC + 12-byte nonce + AES-256-GCM ciphertext (with its tag). Files written before
# encryption was switched on have no MAGIC and are read as they are (python -m app.scripts.encrypt_storage converts them).
MAGIC = b"GFXENC1\x00"


def _key(secret: str) -> bytes:
    """STORAGE_ENCRYPTION_KEY: 32 random bytes in base64 (recommended), or any long secret (hashed to 32 bytes)."""
    try:
        raw = base64.urlsafe_b64decode(secret + "=" * (-len(secret) % 4))
        if len(raw) == 32:
            return raw
    except (ValueError, TypeError):
        pass
    return hashlib.sha256(f"gofix-storage:{secret}".encode()).digest()


def encrypt_bytes(data: bytes, secret: str) -> bytes:
    nonce = os.urandom(12)
    return MAGIC + nonce + AESGCM(_key(secret)).encrypt(nonce, data, MAGIC)


def decrypt_bytes(data: bytes, secret: str) -> bytes:
    if not data.startswith(MAGIC):
        return data  # stored before encryption was enabled
    if not secret:
        raise RuntimeError("STORAGE_ENCRYPTION_KEY is missing: encrypted private files cannot be read")
    body = data[len(MAGIC):]
    return AESGCM(_key(secret)).decrypt(body[:12], body[12:], MAGIC)


def is_encrypted(data: bytes) -> bool:
    return data.startswith(MAGIC)


class StorageAdapter(ABC):
    @abstractmethod
    def save(self, data: bytes, ext: str, private: bool = False, folder: str = "misc") -> str: ...

    @abstractmethod
    def read(self, key: str, private: bool = False) -> bytes: ...

    @abstractmethod
    def delete(self, key: str, private: bool = False) -> None: ...

    @abstractmethod
    def write(self, key: str, data: bytes, private: bool = False, encrypt: bool = True) -> str:
        """Saves under a chosen key (e.g. vision_models/v3/model.onnx) instead of a random name. encrypt=False for
        private files that another container reads straight from the disk (VISION models: no personal data)."""


class LocalStorageAdapter(StorageAdapter):
    """public/ is served by Nginx; private/ (ID documents, VISION photos) is only readable through the API and, when
    STORAGE_ENCRYPTION_KEY is set, encrypted on disk (a copied disk or backup shows nothing)."""

    def __init__(self, root: str, secret: str = ""):
        self.root = Path(root)
        self.secret = secret
        for sub in ("public", "private"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)

    def _path(self, key: str, private: bool) -> Path:
        base = (self.root / ("private" if private else "public")).resolve()
        p = (base / key).resolve()
        if base not in p.parents:
            raise ValueError("invalid_key")
        return p

    def _put(self, p: Path, data: bytes, encrypt: bool):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(encrypt_bytes(data, self.secret) if encrypt and self.secret else data)

    def save(self, data, ext, private=False, folder="misc"):
        key = f"{folder}/{uuid.uuid4().hex}.{ext.lstrip('.')}"
        self._put(self._path(key, private), data, private)
        return key

    def read(self, key, private=False):
        data = self._path(key, private).read_bytes()
        return decrypt_bytes(data, self.secret) if private else data

    def delete(self, key, private=False):
        self._path(key, private).unlink(missing_ok=True)

    def write(self, key, data, private=False, encrypt=True):
        self._put(self._path(key, private), data, private and encrypt)
        return key


def get_storage() -> StorageAdapter:
    # "s3" (MinIO-compatible) implementation to plug here later.
    return LocalStorageAdapter(settings.storage_local_root, settings.storage_encryption_key)
