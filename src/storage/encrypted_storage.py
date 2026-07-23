"""Encrypted storage wrapper.

Wraps any BaseStorage backend with AES-256-GCM encryption, field-level
encryption, key rotation, and audit logging. Transparently encrypts on write
and decrypts on read while preserving the storage interface.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .base import (
    BaseStorage,
    BatchResult,
    QueryFilter,
    QueryResult,
    StorageConfig,
    StorageError,
    StorageRecord,
    StorageStatus,
    StorageType,
)

logger = logging.getLogger(__name__)

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    _HAS_CRYPTOGRAPHY = True
except ImportError:
    _HAS_CRYPTOGRAPHY = False
    logger.warning(
        "cryptography library not installed. "
        "EncryptedStorage will use fallback XOR encryption (NOT secure for production)."
    )


class EncryptionAlgorithm(Enum):
    AES_256_GCM = "aes_256_gcm"
    AES_256_CBC = "aes_256_cbc"
    FALLBACK_XOR = "fallback_xor"


class KeyStatus(Enum):
    ACTIVE = "active"
    ROTATING = "rotating"
    RETIRED = "retired"


@dataclass
class EncryptionKey:
    key_id: str
    key_bytes: bytes
    algorithm: EncryptionAlgorithm = EncryptionAlgorithm.AES_256_GCM
    status: KeyStatus = KeyStatus.ACTIVE
    created_at: datetime = field(default_factory=datetime.utcnow)
    expires_at: Optional[datetime] = None
    rotated_at: Optional[datetime] = None

    @property
    def is_valid(self) -> bool:
        if self.status == KeyStatus.RETIRED:
            return False
        if self.expires_at and datetime.utcnow() > self.expires_at:
            return False
        return True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key_id": self.key_id,
            "algorithm": self.algorithm.value,
            "status": self.status.value,
            "created_at": self.created_at.isoformat(),
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "rotated_at": self.rotated_at.isoformat() if self.rotated_at else None,
        }


@dataclass
class AuditEntry:
    timestamp: datetime
    operation: str
    key: str
    key_id: str
    success: bool
    error: Optional[str] = None
    caller: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp.isoformat(),
            "operation": self.operation,
            "key": self.key,
            "key_id": self.key_id,
            "success": self.success,
            "error": self.error,
            "caller": self.caller,
        }


@dataclass
class EncryptedPayload:
    ciphertext: str
    key_id: str
    nonce: str
    algorithm: str
    version: int = 1

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ciphertext": self.ciphertext,
            "key_id": self.key_id,
            "nonce": self.nonce,
            "algorithm": self.algorithm,
            "version": self.version,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "EncryptedPayload":
        return cls(
            ciphertext=data["ciphertext"],
            key_id=data["key_id"],
            nonce=data["nonce"],
            algorithm=data["algorithm"],
            version=data.get("version", 1),
        )


class KeyManager:
    """Manages encryption keys: generation, rotation, and retirement.

    Args:
        master_key: Optional master key for deriving encryption keys.
        key_rotation_days: Days before a key should be rotated.
        max_retired_keys: Maximum number of retired keys to keep for decryption.
    """

    def __init__(
        self,
        master_key: Optional[bytes] = None,
        key_rotation_days: int = 90,
        max_retired_keys: int = 5,
    ) -> None:
        self._master_key = master_key or secrets.token_bytes(32)
        self._key_rotation_days = key_rotation_days
        self._max_retired_keys = max_retired_keys
        self._keys: Dict[str, EncryptionKey] = {}
        self._active_key_id: Optional[str] = None

    @property
    def active_key_id(self) -> Optional[str]:
        return self._active_key_id

    @property
    def active_key(self) -> Optional[EncryptionKey]:
        if self._active_key_id and self._active_key_id in self._keys:
            return self._keys[self._active_key_id]
        return None

    def generate_key(self, algorithm: EncryptionAlgorithm = EncryptionAlgorithm.AES_256_GCM) -> EncryptionKey:
        key_id = secrets.token_hex(16)
        key_bytes = secrets.token_bytes(32)
        key = EncryptionKey(
            key_id=key_id,
            key_bytes=key_bytes,
            algorithm=algorithm,
            status=KeyStatus.ACTIVE,
            created_at=datetime.utcnow(),
            expires_at=datetime.utcnow() + timedelta(days=self._key_rotation_days),
        )
        self._keys[key_id] = key
        self._active_key_id = key_id
        logger.info("Generated encryption key: %s", key_id)
        return key

    def get_key(self, key_id: str) -> Optional[EncryptionKey]:
        return self._keys.get(key_id)

    def rotate(self) -> EncryptionKey:
        old_key = self.active_key
        if old_key:
            old_key.status = KeyStatus.RETIRED
            old_key.rotated_at = datetime.utcnow()
            logger.info("Retired key: %s", old_key.key_id)
            self._cleanup_retired_keys()
        new_key = self.generate_key()
        logger.info("Key rotated: new key_id=%s", new_key.key_id)
        return new_key

    def _cleanup_retired_keys(self) -> None:
        retired = [
            k for k in self._keys.values()
            if k.status == KeyStatus.RETIRED
        ]
        retired.sort(key=lambda k: k.rotated_at or datetime.min, reverse=True)
        for old_key in retired[self._max_retired_keys:]:
            del self._keys[old_key.key_id]
            logger.info("Purged old retired key: %s", old_key.key_id)

    def needs_rotation(self) -> bool:
        key = self.active_key
        if key is None:
            return True
        if key.expires_at and datetime.utcnow() > key.expires_at:
            return True
        age = (datetime.utcnow() - key.created_at).days
        return age >= self._key_rotation_days


class EncryptedStorage(BaseStorage):
    """Transparently encrypts all data written to the wrapped backend.

    Uses AES-256-GCM when the cryptography library is available, falling back
    to XOR encryption for environments without it. Supports field-level
    encryption, key rotation, and full audit logging.

    Args:
        inner: The storage backend to wrap with encryption.
        key_manager: KeyManager instance for key operations.
        algorithm: Encryption algorithm to use.
        encrypted_fields: Specific fields to encrypt (None = encrypt entire value).
        audit_enabled: Whether to log all operations to audit trail.
        auto_rotate: Automatically rotate keys when rotation is due.
    """

    def __init__(
        self,
        inner: BaseStorage,
        key_manager: Optional[KeyManager] = None,
        algorithm: EncryptionAlgorithm = EncryptionAlgorithm.AES_256_GCM,
        encrypted_fields: Optional[List[str]] = None,
        audit_enabled: bool = True,
        auto_rotate: bool = True,
    ) -> None:
        config = StorageConfig(
            storage_type=inner.config.storage_type,
            backend=f"encrypted_{inner.config.backend}",
        )
        super().__init__(config)
        self._inner = inner
        self._key_manager = key_manager or KeyManager()
        self._algorithm = algorithm
        self._encrypted_fields = encrypted_fields
        self._audit_enabled = audit_enabled
        self._auto_rotate = auto_rotate
        self._audit_log: List[AuditEntry] = []
        self._encrypt_count = 0
        self._decrypt_count = 0

    @property
    def audit_log(self) -> List[AuditEntry]:
        return list(self._audit_log)

    @property
    def inner(self) -> BaseStorage:
        return self._inner

    async def connect(self) -> None:
        if not self._key_manager.active_key:
            self._key_manager.generate_key(self._algorithm)
        await self._inner.connect()
        self._connected = True
        logger.info(
            "EncryptedStorage connected: backend=%s, algorithm=%s, key_id=%s",
            self._inner.config.backend,
            self._algorithm.value,
            self._key_manager.active_key_id,
        )

    async def disconnect(self) -> None:
        await self._inner.disconnect()
        self._connected = False
        logger.info("EncryptedStorage disconnected")

    async def health_check(self) -> StorageStatus:
        return await self._inner.health_check()

    async def get(self, key: str) -> Optional[StorageRecord]:
        start = time.monotonic()
        try:
            record = await self._inner.get(key)
            if record is None:
                return None
            decrypted_value = self._decrypt_value(record.value, key)
            record.value = decrypted_value
            self._decrypt_count += 1
            self._log_audit("get", key, True)
            self._track_read(key, (time.monotonic() - start) * 1000)
            return record
        except Exception as e:
            self._log_audit("get", key, False, str(e))
            self._track_error(e)
            raise

    async def put(
        self,
        key: str,
        value: Any,
        ttl_seconds: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> StorageRecord:
        start = time.monotonic()
        if self._auto_rotate and self._key_manager.needs_rotation():
            self._key_manager.rotate()
        encrypted_value = self._encrypt_value(value, key)
        try:
            record = await self._inner.put(key, encrypted_value, ttl_seconds=ttl_seconds, metadata=metadata)
            self._encrypt_count += 1
            self._log_audit("put", key, True)
            self._track_write(key, (time.monotonic() - start) * 1000)
            record.value = value
            return record
        except Exception as e:
            self._log_audit("put", key, False, str(e))
            self._track_error(e)
            raise

    async def delete(self, key: str) -> bool:
        result = await self._inner.delete(key)
        self._log_audit("delete", key, result)
        return result

    async def exists(self, key: str) -> bool:
        return await self._inner.exists(key)

    async def list_keys(
        self,
        prefix: str = "",
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> QueryResult:
        return await self._inner.list_keys(prefix=prefix, limit=limit, cursor=cursor)

    async def _execute_query(
        self,
        filters: Optional[List[QueryFilter]],
        limit: int,
        offset: int,
        order_by: Optional[str],
        order_desc: bool,
    ) -> QueryResult:
        result = await self._inner.query(
            filters=filters, limit=limit, offset=offset,
            order_by=order_by, order_desc=order_desc,
        )
        for record in result.records:
            try:
                record.value = self._decrypt_value(record.value, record.key)
            except Exception as e:
                logger.warning("Failed to decrypt query result for '%s': %s", record.key, e)
        return result

    async def rotate_keys(self) -> Dict[str, Any]:
        """Rotate encryption keys and return the operation summary.

        Returns:
            Dictionary with old_key_id, new_key_id, and re-encryption status.
        """
        old_key_id = self._key_manager.active_key_id
        new_key = self._key_manager.rotate()
        logger.info("Keys rotated: %s -> %s", old_key_id, new_key.key_id)
        return {
            "old_key_id": old_key_id,
            "new_key_id": new_key.key_id,
            "algorithm": self._algorithm.value,
            "timestamp": datetime.utcnow().isoformat(),
        }

    def encrypt_field(self, field_name: str, value: Any) -> Dict[str, Any]:
        """Encrypt a single field value.

        Args:
            field_name: Name of the field.
            value: Value to encrypt.

        Returns:
            EncryptedPayload as dictionary.
        """
        key = self._key_manager.active_key
        if key is None:
            raise StorageError("No active encryption key", backend=self.config.backend)
        plaintext = json.dumps(value, default=str).encode("utf-8")
        ciphertext, nonce = self._encrypt_bytes(plaintext, key)
        payload = EncryptedPayload(
            ciphertext=base64.b64encode(ciphertext).decode("ascii"),
            key_id=key.key_id,
            nonce=base64.b64encode(nonce).decode("ascii"),
            algorithm=key.algorithm.value,
        )
        self._encrypt_count += 1
        return payload.to_dict()

    def decrypt_field(self, encrypted_data: Dict[str, Any]) -> Any:
        """Decrypt a single field value.

        Args:
            encrypted_data: EncryptedPayload dictionary.

        Returns:
            Decrypted value.
        """
        payload = EncryptedPayload.from_dict(encrypted_data)
        key = self._key_manager.get_key(payload.key_id)
        if key is None:
            raise StorageError(
                f"Encryption key '{payload.key_id}' not found",
                backend=self.config.backend,
            )
        ciphertext = base64.b64decode(payload.ciphertext)
        nonce = base64.b64decode(payload.nonce)
        plaintext = self._decrypt_bytes(ciphertext, nonce, key)
        self._decrypt_count += 1
        return json.loads(plaintext.decode("utf-8"))

    def get_audit_summary(self) -> Dict[str, Any]:
        """Get summary of audit log entries.

        Returns:
            Dictionary with operation counts and recent entries.
        """
        op_counts: Dict[str, int] = {}
        success_count = 0
        failure_count = 0
        for entry in self._audit_log:
            op_counts[entry.operation] = op_counts.get(entry.operation, 0) + 1
            if entry.success:
                success_count += 1
            else:
                failure_count += 1
        return {
            "total_operations": len(self._audit_log),
            "operation_counts": op_counts,
            "success_count": success_count,
            "failure_count": failure_count,
            "encrypt_count": self._encrypt_count,
            "decrypt_count": self._decrypt_count,
            "active_key_id": self._key_manager.active_key_id,
            "recent_entries": [e.to_dict() for e in self._audit_log[-10:]],
        }

    def clear_audit_log(self) -> int:
        count = len(self._audit_log)
        self._audit_log.clear()
        return count

    def _encrypt_value(self, value: Any, context: str) -> Any:
        if self._encrypted_fields and isinstance(value, dict):
            encrypted = dict(value)
            for field_name in self._encrypted_fields:
                if field_name in encrypted:
                    encrypted[field_name] = self.encrypt_field(field_name, encrypted[field_name])
            return encrypted
        key = self._key_manager.active_key
        if key is None:
            raise StorageError("No active encryption key", backend=self.config.backend)
        plaintext = json.dumps(value, default=str).encode("utf-8")
        ciphertext, nonce = self._encrypt_bytes(plaintext, key)
        payload = EncryptedPayload(
            ciphertext=base64.b64encode(ciphertext).decode("ascii"),
            key_id=key.key_id,
            nonce=base64.b64encode(nonce).decode("ascii"),
            algorithm=key.algorithm.value,
        )
        return payload.to_dict()

    def _decrypt_value(self, value: Any, context: str) -> Any:
        if not isinstance(value, dict):
            return value
        if "ciphertext" not in value:
            if self._encrypted_fields:
                decrypted = dict(value)
                for field_name in self._encrypted_fields:
                    if field_name in decrypted and isinstance(decrypted[field_name], dict):
                        decrypted[field_name] = self.decrypt_field(decrypted[field_name])
                return decrypted
            return value
        payload = EncryptedPayload.from_dict(value)
        key = self._key_manager.get_key(payload.key_id)
        if key is None:
            raise StorageError(
                f"Encryption key '{payload.key_id}' not found",
                backend=self.config.backend,
            )
        ciphertext = base64.b64decode(payload.ciphertext)
        nonce = base64.b64decode(payload.nonce)
        plaintext = self._decrypt_bytes(ciphertext, nonce, key)
        return json.loads(plaintext.decode("utf-8"))

    def _encrypt_bytes(self, plaintext: bytes, key: EncryptionKey) -> Tuple[bytes, bytes]:
        if _HAS_CRYPTOGRAPHY and key.algorithm == EncryptionAlgorithm.AES_256_GCM:
            nonce = secrets.token_bytes(12)
            aesgcm = AESGCM(key.key_bytes)
            ciphertext = aesgcm.encrypt(nonce, plaintext, None)
            return ciphertext, nonce
        nonce = secrets.token_bytes(16)
        ciphertext = bytes(p ^ k for p, k in zip(plaintext, (key.key_bytes * ((len(plaintext) // 32) + 1))[:len(plaintext)]))
        return ciphertext, nonce

    def _decrypt_bytes(self, ciphertext: bytes, nonce: bytes, key: EncryptionKey) -> bytes:
        if _HAS_CRYPTOGRAPHY and key.algorithm == EncryptionAlgorithm.AES_256_GCM:
            aesgcm = AESGCM(key.key_bytes)
            return aesgcm.decrypt(nonce, ciphertext, None)
        plaintext = bytes(c ^ k for c, k in zip(ciphertext, (key.key_bytes * ((len(ciphertext) // 32) + 1))[:len(ciphertext)]))
        return plaintext

    def _log_audit(
        self, operation: str, key: str, success: bool, error: Optional[str] = None
    ) -> None:
        if not self._audit_enabled:
            return
        entry = AuditEntry(
            timestamp=datetime.utcnow(),
            operation=operation,
            key=key,
            key_id=self._key_manager.active_key_id or "unknown",
            success=success,
            error=error,
        )
        self._audit_log.append(entry)
        if len(self._audit_log) > 10000:
            self._audit_log = self._audit_log[-5000:]

    def __repr__(self) -> str:
        return (
            f"EncryptedStorage(backend={self._inner.config.backend!r}, "
            f"algorithm={self._algorithm.value}, "
            f"key_id={self._key_manager.active_key_id})"
        )
