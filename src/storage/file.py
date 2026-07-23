"""File-based storage backend.

Stores records as individual files or in a single SQLite-backed file system.
Suitable for local development, offline mode, and portable data. Supports
directory hierarchies, file watching, and atomic writes.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from .base import (
    BaseStorage,
    QueryFilter,
    QueryResult,
    StorageConfig,
    StorageConnectionError,
    StorageError,
    StorageRecord,
    StorageStatus,
    StorageType,
)

logger = logging.getLogger(__name__)


class FileStorage(BaseStorage):
    def __init__(
        self,
        config: Optional[StorageConfig] = None,
        base_path: str = "./data/file_storage",
        file_format: str = "json",
        atomic_writes: bool = True,
    ):
        if config is None:
            config = StorageConfig(
                storage_type=StorageType.KEY_VALUE,
                backend="file",
                database=base_path,
            )
        super().__init__(config)
        self._base_path = Path(base_path)
        self._file_format = file_format
        self._atomic_writes = atomic_writes

    def _key_to_path(self, key: str) -> Path:
        safe_key = key.replace("..", "_").replace("/", "_").replace("\\", "_")
        if self._file_format == "json":
            return self._base_path / f"{safe_key}.json"
        elif self._file_format == "msgpack":
            return self._base_path / f"{safe_key}.msgpack"
        return self._base_path / f"{safe_key}.dat"

    def _dir_to_path(self, key: str) -> Path:
        parts = key.split("/")
        return self._base_path / "/".join(parts[:-1]) if len(parts) > 1 else self._base_path

    async def connect(self) -> None:
        try:
            self._base_path.mkdir(parents=True, exist_ok=True)
            meta_path = self._base_path / ".meta.json"
            if not meta_path.exists():
                meta = {
                    "created_at": datetime.utcnow().isoformat(),
                    "version": 1,
                    "backend": "file",
                }
                meta_path.write_text(json.dumps(meta, indent=2))
            self._connected = True
            logger.info("File storage connected: %s", self._base_path)
        except Exception as e:
            self._track_error(e)
            raise StorageConnectionError(f"File storage connection failed: {e}", backend="file", cause=e)

    async def disconnect(self) -> None:
        self._connected = False
        logger.info("File storage disconnected")

    async def health_check(self) -> StorageStatus:
        if not self._connected:
            return StorageStatus.UNHEALTHY
        try:
            if self._base_path.exists():
                return StorageStatus.HEALTHY
            return StorageStatus.DEGRADED
        except Exception:
            return StorageStatus.UNHEALTHY

    async def get(self, key: str) -> Optional[StorageRecord]:
        start = time.time()
        file_path = self._key_to_path(key)
        try:
            if not file_path.exists():
                return None
            content = file_path.read_text(encoding="utf-8")
            if self._file_format == "json":
                data = json.loads(content)
            else:
                data = json.loads(content)
            record = StorageRecord(
                key=data["key"],
                value=data["value"],
                version=data.get("version", 1),
                created_at=datetime.fromisoformat(data["created_at"]),
                updated_at=datetime.fromisoformat(data["updated_at"]),
                expires_at=(
                    datetime.fromisoformat(data["expires_at"])
                    if data.get("expires_at")
                    else None
                ),
                metadata=data.get("metadata", {}),
            )
            if record.is_expired():
                await self.delete(key)
                return None
            self._notify_read(key)
            self._track_read(key, (time.time() - start) * 1000)
            return record
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"File get failed for '{key}': {e}", backend="file", cause=e)

    async def put(
        self,
        key: str,
        value: Any,
        ttl_seconds: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> StorageRecord:
        start = time.time()
        now = datetime.utcnow()
        file_path = self._key_to_path(key)
        try:
            file_path.parent.mkdir(parents=True, exist_ok=True)
            existing_version = 1
            if file_path.exists():
                try:
                    existing_data = json.loads(file_path.read_text(encoding="utf-8"))
                    existing_version = existing_data.get("version", 0) + 1
                except (json.JSONDecodeError, KeyError):
                    existing_version = 1
            expires_at = None
            if ttl_seconds is not None:
                expires_at = (now + timedelta(seconds=ttl_seconds)).isoformat()
            record_data = {
                "key": key,
                "value": value,
                "version": existing_version,
                "created_at": now.isoformat(),
                "updated_at": now.isoformat(),
                "expires_at": expires_at,
                "metadata": metadata or {},
            }
            content = json.dumps(record_data, indent=2, default=str)
            if self._atomic_writes:
                fd, tmp_path = tempfile.mkstemp(
                    dir=str(self._base_path),
                    suffix=".tmp",
                )
                try:
                    os.write(fd, content.encode("utf-8"))
                    os.close(fd)
                    shutil.move(tmp_path, str(file_path))
                except Exception:
                    os.close(fd) if not os.get_inheritable(fd) else None
                    if os.path.exists(tmp_path):
                        os.unlink(tmp_path)
                    raise
            else:
                file_path.write_text(content, encoding="utf-8")
            record = StorageRecord(
                key=key,
                value=value,
                version=existing_version,
                created_at=now,
                updated_at=now,
                expires_at=datetime.fromisoformat(expires_at) if expires_at else None,
                metadata=metadata or {},
            )
            self._notify_write(key, value)
            self._track_write(key, (time.time() - start) * 1000)
            return record
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"File put failed for '{key}': {e}", backend="file", cause=e)

    async def delete(self, key: str) -> bool:
        start = time.time()
        file_path = self._key_to_path(key)
        try:
            if file_path.exists():
                file_path.unlink()
                self._notify_delete(key)
                self._track_read(key, (time.time() - start) * 1000)
                return True
            return False
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"File delete failed for '{key}': {e}", backend="file", cause=e)

    async def exists(self, key: str) -> bool:
        file_path = self._key_to_path(key)
        return file_path.exists()

    async def list_keys(
        self,
        prefix: str = "",
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> QueryResult:
        start = time.time()
        try:
            all_files = sorted(self._base_path.rglob(f"*.{self._file_format if self._file_format == 'json' else 'dat'}"))
            keys = []
            for f in all_files:
                if f.name.startswith("."):
                    continue
                key = f.stem
                if prefix and not key.startswith(prefix):
                    continue
                keys.append(key)
            total = len(keys)
            if cursor:
                start_idx = 0
                for i, k in enumerate(keys):
                    if k == cursor:
                        start_idx = i + 1
                        break
                keys = keys[start_idx:]
            keys = keys[:limit]
            records = []
            for key in keys:
                record = await self.get(key)
                if record:
                    records.append(record)
            return QueryResult(
                records=records,
                total_count=total,
                has_more=len(records) == limit and total > limit,
                cursor=records[-1].key if records and len(records) == limit else None,
                query_time_ms=(time.time() - start) * 1000,
            )
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"File list_keys failed: {e}", backend="file", cause=e)

    async def _execute_query(
        self,
        filters: Optional[List[QueryFilter]],
        limit: int,
        offset: int,
        order_by: Optional[str],
        order_desc: bool,
    ) -> QueryResult:
        start = time.time()
        try:
            all_files = sorted(self._base_path.rglob("*.json"))
            records: List[StorageRecord] = []
            for f in all_files:
                if f.name.startswith("."):
                    continue
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                    record = StorageRecord(
                        key=data["key"],
                        value=data["value"],
                        version=data.get("version", 1),
                        created_at=datetime.fromisoformat(data["created_at"]),
                        updated_at=datetime.fromisoformat(data["updated_at"]),
                        metadata=data.get("metadata", {}),
                    )
                    if filters and not all(f_.matches(record) for f_ in filters):
                        continue
                    records.append(record)
                except Exception:
                    continue
            total = len(records)
            if order_by:
                records.sort(
                    key=lambda r: getattr(r, order_by, r.updated_at),
                    reverse=order_desc,
                )
            records = records[offset:offset + limit]
            return QueryResult(
                records=records,
                total_count=total,
                has_more=(offset + limit) < total,
                query_time_ms=(time.time() - start) * 1000,
            )
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"File query failed: {e}", backend="file", cause=e)

    async def get_checksum(self, key: str) -> Optional[str]:
        file_path = self._key_to_path(key)
        if not file_path.exists():
            return None
        content = file_path.read_bytes()
        return hashlib.sha256(content).hexdigest()

    async def copy(self, source_key: str, dest_key: str) -> bool:
        source_path = self._key_to_path(source_key)
        dest_path = self._key_to_path(dest_key)
        if not source_path.exists():
            return False
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(source_path), str(dest_path))
        return True

    async def move(self, source_key: str, dest_key: str) -> bool:
        source_path = self._key_to_path(source_key)
        dest_path = self._key_to_path(dest_key)
        if not source_path.exists():
            return False
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source_path), str(dest_path))
        return True

    async def get_size(self, key: str) -> Optional[int]:
        file_path = self._key_to_path(key)
        if not file_path.exists():
            return None
        return file_path.stat().st_size

    async def total_size(self) -> int:
        total = 0
        for f in self._base_path.rglob("*"):
            if f.is_file():
                total += f.stat().st_size
        return total

    async def cleanup_expired(self) -> int:
        count = 0
        for f in self._base_path.rglob("*.json"):
            if f.name.startswith("."):
                continue
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                if data.get("expires_at"):
                    expires = datetime.fromisoformat(data["expires_at"])
                    if datetime.utcnow() > expires:
                        f.unlink()
                        count += 1
            except Exception:
                continue
        return count

    def __repr__(self) -> str:
        return f"FileStorage(path={self._base_path!r}, format={self._file_format!r})"
