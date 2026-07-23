"""Base storage interface and core abstractions.

Defines the Storage protocol and abstract base classes for all storage backends.
Supports key-value, document, and vector storage patterns with transaction
support, batch operations, and health checking.
"""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, Generic, Iterator, List, Optional, Protocol, Set, TypeVar, Union, runtime_checkable

logger = logging.getLogger(__name__)

K = TypeVar("K")
V = TypeVar("V")


class StorageType(Enum):
    KEY_VALUE = "key_value"
    DOCUMENT = "document"
    VECTOR = "vector"
    RELATIONAL = "relational"
    CACHE = "cache"


class StorageStatus(Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


class TransactionIsolation(Enum):
    READ_UNCOMMITTED = "read_uncommitted"
    READ_COMMITTED = "read_committed"
    REPEATABLE_READ = "repeatable_read"
    SERIALIZABLE = "serializable"


@dataclass
class StorageConfig:
    storage_type: StorageType
    backend: str
    connection_string: Optional[str] = None
    host: str = "localhost"
    port: int = 5432
    database: str = "multi_agent"
    username: Optional[str] = None
    password: Optional[str] = None
    max_connections: int = 10
    timeout_seconds: float = 30.0
    retry_count: int = 3
    retry_delay_seconds: float = 1.0
    enable_ssl: bool = False
    ssl_ca_path: Optional[str] = None
    options: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "storage_type": self.storage_type.value,
            "backend": self.backend,
            "host": self.host,
            "port": self.port,
            "database": self.database,
            "max_connections": self.max_connections,
            "timeout_seconds": self.timeout_seconds,
            "retry_count": self.retry_count,
            "enable_ssl": self.enable_ssl,
        }


@dataclass
class StorageRecord:
    key: str
    value: Any
    version: int = 1
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)
    expires_at: Optional[datetime] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    checksum: Optional[str] = None

    def is_expired(self) -> bool:
        if self.expires_at is None:
            return False
        return datetime.utcnow() > self.expires_at

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "value": self.value,
            "version": self.version,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "metadata": self.metadata,
        }


@dataclass
class QueryFilter:
    field: str
    operator: str
    value: Any

    def matches(self, record: StorageRecord) -> bool:
        record_value = record.value
        if isinstance(record_value, dict) and self.field in record_value:
            record_value = record_value[self.field]
        elif self.field == "key":
            record_value = record.key
        elif self.field == "version":
            record_value = record.version
        elif self.field == "created_at":
            record_value = record.created_at
        elif self.field == "updated_at":
            record_value = record.updated_at
        else:
            return False
        if self.operator == "eq":
            return record_value == self.value
        elif self.operator == "ne":
            return record_value != self.value
        elif self.operator == "gt":
            return record_value > self.value
        elif self.operator == "gte":
            return record_value >= self.value
        elif self.operator == "lt":
            return record_value < self.value
        elif self.operator == "lte":
            return record_value <= self.value
        elif self.operator == "in":
            return record_value in self.value
        elif self.operator == "contains":
            return self.value in str(record_value)
        elif self.operator == "startswith":
            return str(record_value).startswith(str(self.value))
        elif self.operator == "endswith":
            return str(record_value).endswith(str(self.value))
        elif self.operator == "regex":
            import re
            return bool(re.search(str(self.value), str(record_value)))
        return False


@dataclass
class QueryResult:
    records: List[StorageRecord]
    total_count: int = 0
    has_more: bool = False
    cursor: Optional[str] = None
    query_time_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "records": [r.to_dict() for r in self.records],
            "total_count": self.total_count,
            "has_more": self.has_more,
            "cursor": self.cursor,
            "query_time_ms": self.query_time_ms,
        }


@dataclass
class BatchOperation:
    operation: str
    key: str
    value: Any = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class BatchResult:
    success_count: int = 0
    failure_count: int = 0
    errors: List[Dict[str, Any]] = field(default_factory=list)
    results: List[Any] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success_count": self.success_count,
            "failure_count": self.failure_count,
            "errors": self.errors,
        }


@dataclass
class StorageStats:
    total_records: int = 0
    total_size_bytes: int = 0
    total_reads: int = 0
    total_writes: int = 0
    total_deletes: int = 0
    total_queries: int = 0
    avg_read_latency_ms: float = 0.0
    avg_write_latency_ms: float = 0.0
    avg_query_latency_ms: float = 0.0
    error_count: int = 0
    last_error: Optional[str] = None
    last_error_time: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_records": self.total_records,
            "total_size_bytes": self.total_size_bytes,
            "total_reads": self.total_reads,
            "total_writes": self.total_writes,
            "total_deletes": self.total_deletes,
            "total_queries": self.total_queries,
            "avg_read_latency_ms": self.avg_read_latency_ms,
            "avg_write_latency_ms": self.avg_write_latency_ms,
            "avg_query_latency_ms": self.avg_query_latency_ms,
            "error_count": self.error_count,
        }


class StorageError(Exception):
    def __init__(self, message: str, backend: str = "", cause: Optional[Exception] = None):
        super().__init__(message)
        self.backend = backend
        self.cause = cause


class StorageConnectionError(StorageError):
    pass


class StorageTimeoutError(StorageError):
    pass


class StorageNotFoundError(StorageError):
    pass


class StorageConflictError(StorageError):
    pass


@runtime_checkable
class StorageObserver(Protocol):
    def on_write(self, key: str, value: Any) -> None: ...
    def on_read(self, key: str) -> None: ...
    def on_delete(self, key: str) -> None: ...
    def on_error(self, error: Exception) -> None: ...


class BaseStorage(ABC):
    def __init__(self, config: StorageConfig) -> None:
        self._config = config
        self._stats = StorageStats()
        self._observers: List[StorageObserver] = []
        self._connected = False

    @property
    def config(self) -> StorageConfig:
        return self._config

    @property
    def stats(self) -> StorageStats:
        return self._stats

    @property
    def is_connected(self) -> bool:
        return self._connected

    def add_observer(self, observer: StorageObserver) -> None:
        self._observers.append(observer)

    @abstractmethod
    async def connect(self) -> None:
        pass

    @abstractmethod
    async def disconnect(self) -> None:
        pass

    @abstractmethod
    async def health_check(self) -> StorageStatus:
        pass

    @abstractmethod
    async def get(self, key: str) -> Optional[StorageRecord]:
        pass

    @abstractmethod
    async def put(
        self,
        key: str,
        value: Any,
        ttl_seconds: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> StorageRecord:
        pass

    @abstractmethod
    async def delete(self, key: str) -> bool:
        pass

    @abstractmethod
    async def exists(self, key: str) -> bool:
        pass

    @abstractmethod
    async def list_keys(
        self,
        prefix: str = "",
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> QueryResult:
        pass

    async def get_many(self, keys: List[str]) -> List[Optional[StorageRecord]]:
        results = []
        for key in keys:
            try:
                record = await self.get(key)
                results.append(record)
            except Exception as e:
                logger.warning("Failed to get key %s: %s", key, e)
                results.append(None)
        return results

    async def put_many(
        self,
        items: Dict[str, Any],
        ttl_seconds: Optional[float] = None,
    ) -> BatchResult:
        result = BatchResult()
        for key, value in items.items():
            try:
                await self.put(key, value, ttl_seconds=ttl_seconds)
                result.success_count += 1
                result.results.append(True)
            except Exception as e:
                result.failure_count += 1
                result.errors.append({"key": key, "error": str(e)})
                result.results.append(False)
        return result

    async def delete_many(self, keys: List[str]) -> BatchResult:
        result = BatchResult()
        for key in keys:
            try:
                await self.delete(key)
                result.success_count += 1
                result.results.append(True)
            except Exception as e:
                result.failure_count += 1
                result.errors.append({"key": key, "error": str(e)})
                result.results.append(False)
        return result

    async def query(
        self,
        filters: Optional[List[QueryFilter]] = None,
        limit: int = 100,
        offset: int = 0,
        order_by: Optional[str] = None,
        order_desc: bool = False,
    ) -> QueryResult:
        start = time.time()
        result = await self._execute_query(filters, limit, offset, order_by, order_desc)
        result.query_time_ms = (time.time() - start) * 1000
        self._stats.total_queries += 1
        return result

    @abstractmethod
    async def _execute_query(
        self,
        filters: Optional[List[QueryFilter]],
        limit: int,
        offset: int,
        order_by: Optional[str],
        order_desc: bool,
    ) -> QueryResult:
        pass

    async def count(self, filters: Optional[List[QueryFilter]] = None) -> int:
        result = await self.query(filters=filters, limit=0)
        return result.total_count

    async def transaction(self) -> "StorageTransaction":
        return StorageTransaction(self)

    def _track_read(self, key: str, latency_ms: float) -> None:
        self._stats.total_reads += 1
        n = self._stats.total_reads
        self._stats.avg_read_latency_ms = (
            (self._stats.avg_read_latency_ms * (n - 1) + latency_ms) / n
        )

    def _track_write(self, key: str, latency_ms: float) -> None:
        self._stats.total_writes += 1
        n = self._stats.total_writes
        self._stats.avg_write_latency_ms = (
            (self._stats.avg_write_latency_ms * (n - 1) + latency_ms) / n
        )

    def _track_error(self, error: Exception) -> None:
        self._stats.error_count += 1
        self._stats.last_error = str(error)
        self._stats.last_error_time = datetime.utcnow()
        for observer in self._observers:
            try:
                observer.on_error(error)
            except Exception:
                pass

    def _notify_write(self, key: str, value: Any) -> None:
        for observer in self._observers:
            try:
                observer.on_write(key, value)
            except Exception:
                pass

    def _notify_read(self, key: str) -> None:
        for observer in self._observers:
            try:
                observer.on_read(key)
            except Exception:
                pass

    def _notify_delete(self, key: str) -> None:
        for observer in self._observers:
            try:
                observer.on_delete(key)
            except Exception:
                pass


class StorageTransaction:
    def __init__(self, storage: BaseStorage) -> None:
        self._storage = storage
        self._operations: List[BatchOperation] = []
        self._committed = False
        self._rolled_back = False

    async def get(self, key: str) -> Optional[StorageRecord]:
        return await self._storage.get(key)

    async def put(
        self,
        key: str,
        value: Any,
        ttl_seconds: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        self._operations.append(BatchOperation(
            operation="put",
            key=key,
            value=value,
            metadata={"ttl_seconds": ttl_seconds, **(metadata or {})},
        ))

    async def delete(self, key: str) -> None:
        self._operations.append(BatchOperation(
            operation="delete",
            key=key,
        ))

    async def commit(self) -> BatchResult:
        if self._committed:
            raise StorageError("Transaction already committed")
        result = BatchResult()
        for op in self._operations:
            try:
                if op.operation == "put":
                    ttl = op.metadata.get("ttl_seconds")
                    await self._storage.put(op.key, op.value, ttl_seconds=ttl)
                    result.success_count += 1
                elif op.operation == "delete":
                    await self._storage.delete(op.key)
                    result.success_count += 1
            except Exception as e:
                result.failure_count += 1
                result.errors.append({"key": op.key, "error": str(e)})
        self._committed = True
        return result

    async def rollback(self) -> None:
        if self._committed:
            raise StorageError("Cannot rollback committed transaction")
        self._operations.clear()
        self._rolled_back = True

    @property
    def is_active(self) -> bool:
        return not self._committed and not self._rolled_back

    @property
    def operation_count(self) -> int:
        return len(self._operations)
