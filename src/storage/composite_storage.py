"""Composite storage combining multiple backends.

Provides read/write routing across a primary backend and optional cache layer,
with configurable consistency modes, automatic failover, and health-aware
traffic distribution. Supports patterns like Redis-cache + PostgreSQL-primary.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

from .base import (
    BaseStorage,
    BatchResult,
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


class RoutingStrategy(Enum):
    READ_CACHE_WRITE_THROUGH = "read_cache_write_through"
    READ_CACHE_WRITE_BEHIND = "read_cache_write_around"
    READ_PRIMARY_WRITE_BOTH = "read_primary_write_both"
    READ_FASTEST_WRITE_PRIMARY = "read_fastest_write_primary"


class ConsistencyMode(Enum):
    STRONG = "strong"
    EVENTUAL = "eventual"
    CAUSAL = "causal"


class FailoverMode(Enum):
    DISABLED = "disabled"
    PRIMARY_TO_SECONDARY = "primary_to_secondary"
    ROUND_ROBIN = "round_robin"


@dataclass
class BackendHealth:
    backend_name: str
    status: StorageStatus = StorageStatus.UNKNOWN
    last_check: Optional[datetime] = None
    consecutive_failures: int = 0
    avg_latency_ms: float = 0.0
    is_primary: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "backend_name": self.backend_name,
            "status": self.status.value,
            "last_check": self.last_check.isoformat() if self.last_check else None,
            "consecutive_failures": self.consecutive_failures,
            "avg_latency_ms": round(self.avg_latency_ms, 3),
            "is_primary": self.is_primary,
        }


@dataclass
class CompositeStats:
    total_reads: int = 0
    total_writes: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    failovers: int = 0
    backend_errors: Dict[str, int] = field(default_factory=dict)
    avg_read_latency_ms: float = 0.0
    avg_write_latency_ms: float = 0.0

    @property
    def cache_hit_rate(self) -> float:
        total = self.cache_hits + self.cache_misses
        return self.cache_hits / total if total > 0 else 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_reads": self.total_reads,
            "total_writes": self.total_writes,
            "cache_hits": self.cache_hits,
            "cache_misses": self.cache_misses,
            "cache_hit_rate": round(self.cache_hit_rate, 4),
            "failovers": self.failovers,
            "backend_errors": dict(self.backend_errors),
            "avg_read_latency_ms": round(self.avg_read_latency_ms, 3),
            "avg_write_latency_ms": round(self.avg_write_latency_ms, 3),
        }


class CompositeStorage(BaseStorage):
    """Combines multiple storage backends with intelligent routing.

    Routes reads and writes across backends based on the configured strategy.
    Supports failover when the primary backend becomes unhealthy.

    Args:
        config: Optional storage configuration.
        backends: List of storage backends. First is primary.
        strategy: How to route reads and writes.
        consistency: Consistency guarantee level.
        failover: Failover behavior when primary is unhealthy.
        cache_ttl: TTL for cache entries when using cache strategy.
        health_check_interval: Seconds between health checks.
    """

    def __init__(
        self,
        config: Optional[StorageConfig] = None,
        backends: Optional[List[BaseStorage]] = None,
        strategy: RoutingStrategy = RoutingStrategy.READ_CACHE_WRITE_THROUGH,
        consistency: ConsistencyMode = ConsistencyMode.EVENTUAL,
        failover: FailoverMode = FailoverMode.PRIMARY_TO_SECONDARY,
        cache_ttl: float = 3600.0,
        health_check_interval: float = 30.0,
    ) -> None:
        if config is None:
            config = StorageConfig(
                storage_type=StorageType.KEY_VALUE,
                backend="composite",
            )
        super().__init__(config)
        self._backends: List[BaseStorage] = backends or []
        self._strategy = strategy
        self._consistency = consistency
        self._failover_mode = failover
        self._cache_ttl = cache_ttl
        self._health_check_interval = health_check_interval

        self._health_map: Dict[str, BackendHealth] = {}
        self._active_primary_idx = 0
        self._composite_stats = CompositeStats()
        self._health_task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()

    @property
    def primary(self) -> BaseStorage:
        if not self._backends:
            raise StorageError("No backends configured", backend="composite")
        return self._backends[self._active_primary_idx]

    @property
    def cache_backend(self) -> Optional[BaseStorage]:
        if len(self._backends) > 1 and self._strategy in (
            RoutingStrategy.READ_CACHE_WRITE_THROUGH,
            RoutingStrategy.READ_CACHE_WRITE_BEHIND,
        ):
            return self._backends[1]
        return None

    @property
    def composite_stats(self) -> CompositeStats:
        return self._composite_stats

    async def connect(self) -> None:
        for backend in self._backends:
            try:
                await backend.connect()
                self._health_map[backend.config.backend] = BackendHealth(
                    backend_name=backend.config.backend,
                    status=StorageStatus.HEALTHY,
                    last_check=datetime.utcnow(),
                    is_primary=backend is self.primary,
                )
            except Exception as e:
                logger.warning("Failed to connect backend '%s': %s", backend.config.backend, e)
                self._health_map[backend.config.backend] = BackendHealth(
                    backend_name=backend.config.backend,
                    status=StorageStatus.UNHEALTHY,
                    consecutive_failures=1,
                )
        self._connected = True
        self._health_task = asyncio.create_task(self._health_check_loop())
        logger.info(
            "CompositeStorage connected: %d backends, strategy=%s",
            len(self._backends), self._strategy.value,
        )

    async def disconnect(self) -> None:
        if self._health_task:
            self._health_task.cancel()
            try:
                await self._health_task
            except asyncio.CancelledError:
                pass
        for backend in self._backends:
            try:
                await backend.disconnect()
            except Exception as e:
                logger.warning("Error disconnecting backend '%s': %s", backend.config.backend, e)
        self._connected = False
        logger.info("CompositeStorage disconnected")

    async def health_check(self) -> StorageStatus:
        statuses = []
        for backend in self._backends:
            status = await backend.health_check()
            health = self._health_map.get(backend.config.backend)
            if health:
                health.status = status
                health.last_check = datetime.utcnow()
            statuses.append(status)
        if all(s == StorageStatus.HEALTHY for s in statuses):
            return StorageStatus.HEALTHY
        if any(s == StorageStatus.HEALTHY for s in statuses):
            return StorageStatus.DEGRADED
        return StorageStatus.UNHEALTHY

    async def get(self, key: str) -> Optional[StorageRecord]:
        start = time.monotonic()
        self._composite_stats.total_reads += 1

        if self._strategy in (
            RoutingStrategy.READ_CACHE_WRITE_THROUGH,
            RoutingStrategy.READ_CACHE_WRITE_BEHIND,
        ):
            cache = self.cache_backend
            if cache and self._is_healthy(cache):
                record = await cache.get(key)
                if record is not None:
                    self._composite_stats.cache_hits += 1
                    self._update_read_latency(start)
                    return record
                self._composite_stats.cache_misses += 1
            record = await self._read_from_primary(key)
            if record is not None and cache and self._is_healthy(cache):
                try:
                    await cache.put(key, record.value, ttl_seconds=self._cache_ttl)
                except Exception as e:
                    logger.warning("Cache populate failed for '%s': %s", key, e)
            self._update_read_latency(start)
            return record

        elif self._strategy == RoutingStrategy.READ_FASTEST_WRITE_PRIMARY:
            return await self._read_from_fastest(key, start)

        else:
            return await self._read_from_primary(key)

    async def put(
        self,
        key: str,
        value: Any,
        ttl_seconds: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> StorageRecord:
        start = time.monotonic()
        self._composite_stats.total_writes += 1

        if self._strategy == RoutingStrategy.READ_CACHE_WRITE_THROUGH:
            record = await self._write_to_all(key, value, ttl_seconds, metadata)
        elif self._strategy == RoutingStrategy.READ_CACHE_WRITE_BEHIND:
            cache = self.cache_backend
            if cache and self._is_healthy(cache):
                await cache.put(key, value, ttl_seconds=ttl_seconds)
            record = await self._write_to_primary(key, value, ttl_seconds, metadata)
        elif self._strategy == RoutingStrategy.READ_PRIMARY_WRITE_BOTH:
            record = await self._write_to_all(key, value, ttl_seconds, metadata)
        else:
            record = await self._write_to_primary(key, value, ttl_seconds, metadata)

        self._update_write_latency(start)
        self._notify_write(key, value)
        return record

    async def delete(self, key: str) -> bool:
        results = []
        for backend in self._backends:
            if self._is_healthy(backend):
                try:
                    result = await backend.delete(key)
                    results.append(result)
                except Exception as e:
                    logger.warning("Delete failed on '%s': %s", backend.config.backend, e)
                    self._record_backend_error(backend.config.backend)
        return any(results)

    async def exists(self, key: str) -> bool:
        cache = self.cache_backend
        if cache and self._is_healthy(cache):
            if await cache.exists(key):
                return True
        return await self.primary.exists(key)

    async def list_keys(
        self,
        prefix: str = "",
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> QueryResult:
        return await self.primary.list_keys(prefix=prefix, limit=limit, cursor=cursor)

    async def _execute_query(
        self,
        filters: Optional[List[QueryFilter]],
        limit: int,
        offset: int,
        order_by: Optional[str],
        order_desc: bool,
    ) -> QueryResult:
        return await self.primary.query(
            filters=filters, limit=limit, offset=offset,
            order_by=order_by, order_desc=order_desc,
        )

    async def failover(self) -> Optional[BaseStorage]:
        """Switch to the next healthy backend if primary is unhealthy.

        Returns:
            The new primary backend, or None if no healthy backend found.
        """
        if self._failover_mode == FailoverMode.DISABLED:
            return None
        for idx, backend in enumerate(self._backends):
            if idx == self._active_primary_idx:
                continue
            if self._is_healthy(backend):
                old_primary = self.primary
                self._active_primary_idx = idx
                self._composite_stats.failovers += 1
                logger.warning(
                    "Failover: switching from '%s' to '%s'",
                    old_primary.config.backend, backend.config.backend,
                )
                return backend
        logger.error("Failover: no healthy backends available")
        return None

    def set_primary(self, backend_name: str) -> None:
        for idx, backend in enumerate(self._backends):
            if backend.config.backend == backend_name:
                self._active_primary_idx = idx
                logger.info("Primary set to '%s'", backend_name)
                return
        raise StorageError(f"Backend '{backend_name}' not found", backend="composite")

    def add_backend(self, backend: BaseStorage, as_primary: bool = False) -> None:
        self._backends.append(backend)
        if as_primary:
            self._active_primary_idx = len(self._backends) - 1

    async def get_backend_stats(self) -> Dict[str, Dict[str, Any]]:
        stats = {}
        for backend in self._backends:
            health = self._health_map.get(backend.config.backend)
            stats[backend.config.backend] = {
                "health": health.to_dict() if health else {},
                "storage_stats": backend.stats.to_dict(),
                "is_primary": backend is self.primary,
            }
        return stats

    def get_stats(self) -> Dict[str, Any]:
        stats = self._composite_stats.to_dict()
        stats["strategy"] = self._strategy.value
        stats["consistency"] = self._consistency.value
        stats["failover_mode"] = self._failover_mode.value
        stats["backend_count"] = len(self._backends)
        stats["primary"] = self.primary.config.backend
        stats["health"] = {
            name: h.to_dict() for name, h in self._health_map.items()
        }
        return stats

    async def _read_from_primary(self, key: str) -> Optional[StorageRecord]:
        try:
            return await self.primary.get(key)
        except Exception as e:
            self._record_backend_error(self.primary.config.backend)
            logger.warning("Primary read failed for '%s': %s", key, e)
            if self._failover_mode != FailoverMode.DISABLED:
                new_primary = await self.failover()
                if new_primary:
                    return await new_primary.get(key)
            return None

    async def _read_from_fastest(
        self, key: str, start: float
    ) -> Optional[StorageRecord]:
        tasks = []
        for backend in self._backends:
            if self._is_healthy(backend):
                tasks.append(backend.get(key))
        if not tasks:
            return None
        done, pending = await asyncio.wait(
            [asyncio.create_task(t) for t in tasks],
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
        for task in done:
            result = task.result()
            if result is not None:
                return result
        return None

    async def _write_to_primary(
        self, key: str, value: Any, ttl: Optional[float], metadata: Optional[Dict]
    ) -> StorageRecord:
        try:
            return await self.primary.put(key, value, ttl_seconds=ttl, metadata=metadata)
        except Exception as e:
            self._record_backend_error(self.primary.config.backend)
            raise StorageError(
                f"Primary write failed: {e}", backend=self.primary.config.backend, cause=e
            )

    async def _write_to_all(
        self, key: str, value: Any, ttl: Optional[float], metadata: Optional[Dict]
    ) -> StorageRecord:
        record = await self._write_to_primary(key, value, ttl, metadata)
        for backend in self._backends[1:]:
            if self._is_healthy(backend):
                try:
                    await backend.put(key, value, ttl_seconds=ttl, metadata=metadata)
                except Exception as e:
                    logger.warning("Write to '%s' failed: %s", backend.config.backend, e)
        return record

    async def _health_check_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(self._health_check_interval)
                for backend in self._backends:
                    try:
                        status = await backend.health_check()
                        health = self._health_map.get(backend.config.backend)
                        if health:
                            health.status = status
                            health.last_check = datetime.utcnow()
                            if status == StorageStatus.HEALTHY:
                                health.consecutive_failures = 0
                            else:
                                health.consecutive_failures += 1
                    except Exception as e:
                        logger.warning(
                            "Health check failed for '%s': %s",
                            backend.config.backend, e,
                        )
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("Health check loop error: %s", e)

    def _is_healthy(self, backend: BaseStorage) -> bool:
        health = self._health_map.get(backend.config.backend)
        if health is None:
            return backend.is_connected
        return health.status in (StorageStatus.HEALTHY, StorageStatus.DEGRADED)

    def _record_backend_error(self, backend_name: str) -> None:
        self._composite_stats.backend_errors[backend_name] = (
            self._composite_stats.backend_errors.get(backend_name, 0) + 1
        )
        health = self._health_map.get(backend_name)
        if health:
            health.consecutive_failures += 1

    def _update_read_latency(self, start: float) -> None:
        latency = (time.monotonic() - start) * 1000
        n = self._composite_stats.total_reads
        self._composite_stats.avg_read_latency_ms = (
            (self._composite_stats.avg_read_latency_ms * (n - 1) + latency) / n
        )

    def _update_write_latency(self, start: float) -> None:
        latency = (time.monotonic() - start) * 1000
        n = self._composite_stats.total_writes
        self._composite_stats.avg_write_latency_ms = (
            (self._composite_stats.avg_write_latency_ms * (n - 1) + latency) / n
        )

    def __repr__(self) -> str:
        backends = [b.config.backend for b in self._backends]
        return (
            f"CompositeStorage(backends={backends}, "
            f"strategy={self._strategy.value}, "
            f"primary={self.primary.config.backend})"
        )
