"""Redis storage backend.

High-performance cache and key-value storage using aioredis.
Supports TTL, pub/sub, streams, and cluster mode. Ideal for session caching,
rate limiting, real-time features, and distributed locks.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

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


class RedisStorage(BaseStorage):
    def __init__(
        self,
        config: Optional[StorageConfig] = None,
        key_prefix: str = "mae:",
        enable_json: bool = True,
    ):
        if config is None:
            config = StorageConfig(
                storage_type=StorageType.CACHE,
                backend="redis",
                host="localhost",
                port=6379,
            )
        super().__init__(config)
        self._key_prefix = key_prefix
        self._enable_json = enable_json
        self._redis = None

    def _prefixed_key(self, key: str) -> str:
        return f"{self._key_prefix}{key}"

    def _unprefixed_key(self, prefixed: str) -> str:
        if prefixed.startswith(self._key_prefix):
            return prefixed[len(self._key_prefix):]
        return prefixed

    async def connect(self) -> None:
        try:
            import aioredis
            url = self._config.connection_string
            if not url:
                scheme = "rediss" if self._config.enable_ssl else "redis"
                auth = ""
                if self._config.username and self._config.password:
                    auth = f"{self._config.username}:{self._config.password}@"
                elif self._config.password:
                    auth = f":{self._config.password}@"
                url = f"{scheme}://{auth}{self._config.host}:{self._config.port}/{self._config.database}"
            self._redis = aioredis.from_url(
                url,
                encoding="utf-8",
                decode_responses=True,
                socket_timeout=self._config.timeout_seconds,
                socket_connect_timeout=self._config.timeout_seconds,
                retry_on_timeout=True,
                max_connections=self._config.max_connections,
            )
            await self._redis.ping()
            self._connected = True
            logger.info("Redis connected: %s:%d", self._config.host, self._config.port)
        except ImportError:
            raise StorageError("aioredis is required: pip install aioredis", backend="redis")
        except Exception as e:
            self._track_error(e)
            raise StorageConnectionError(f"Redis connection failed: {e}", backend="redis", cause=e)

    async def disconnect(self) -> None:
        if self._redis:
            await self._redis.close()
            self._redis = None
        self._connected = False
        logger.info("Redis disconnected")

    async def health_check(self) -> StorageStatus:
        if not self._connected or self._redis is None:
            return StorageStatus.UNHEALTHY
        try:
            await self._redis.ping()
            return StorageStatus.HEALTHY
        except Exception:
            return StorageStatus.DEGRADED

    async def get(self, key: str) -> Optional[StorageRecord]:
        start = time.time()
        try:
            prefixed = self._prefixed_key(key)
            data = await self._redis.get(prefixed)
            if data is None:
                return None
            record_data = json.loads(data)
            record = StorageRecord(
                key=key,
                value=record_data["value"],
                version=record_data.get("version", 1),
                created_at=datetime.fromisoformat(record_data["created_at"]),
                updated_at=datetime.fromisoformat(record_data["updated_at"]),
                expires_at=(
                    datetime.fromisoformat(record_data["expires_at"])
                    if record_data.get("expires_at")
                    else None
                ),
                metadata=record_data.get("metadata", {}),
            )
            if record.is_expired():
                await self.delete(key)
                return None
            self._notify_read(key)
            self._track_read(key, (time.time() - start) * 1000)
            return record
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"Redis get failed for '{key}': {e}", backend="redis", cause=e)

    async def put(
        self,
        key: str,
        value: Any,
        ttl_seconds: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> StorageRecord:
        start = time.time()
        now = datetime.utcnow()
        try:
            prefixed = self._prefixed_key(key)
            existing = await self._redis.get(prefixed)
            new_version = 1
            if existing:
                try:
                    old_data = json.loads(existing)
                    new_version = old_data.get("version", 0) + 1
                except (json.JSONDecodeError, KeyError):
                    new_version = 1
            expires_at = None
            if ttl_seconds is not None:
                expires_at = (now + timedelta(seconds=ttl_seconds)).isoformat()
            record_data = {
                "key": key,
                "value": value,
                "version": new_version,
                "created_at": now.isoformat(),
                "updated_at": now.isoformat(),
                "expires_at": expires_at,
                "metadata": metadata or {},
            }
            serialized = json.dumps(record_data, default=str)
            if ttl_seconds is not None:
                await self._redis.setex(prefixed, int(ttl_seconds), serialized)
            else:
                await self._redis.set(prefixed, serialized)
            record = StorageRecord(
                key=key,
                value=value,
                version=new_version,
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
            raise StorageError(f"Redis put failed for '{key}': {e}", backend="redis", cause=e)

    async def delete(self, key: str) -> bool:
        start = time.time()
        try:
            prefixed = self._prefixed_key(key)
            result = await self._redis.delete(prefixed)
            deleted = result > 0
            if deleted:
                self._notify_delete(key)
            self._track_read(key, (time.time() - start) * 1000)
            return deleted
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"Redis delete failed for '{key}': {e}", backend="redis", cause=e)

    async def exists(self, key: str) -> bool:
        try:
            prefixed = self._prefixed_key(key)
            return await self._redis.exists(prefixed) > 0
        except Exception as e:
            self._track_error(e)
            return False

    async def list_keys(
        self,
        prefix: str = "",
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> QueryResult:
        start = time.time()
        try:
            pattern = self._prefixed_key(f"{prefix}*")
            count = 0
            keys = []
            scan_cursor = 0
            while True:
                scan_cursor, batch = await self._redis.scan(
                    cursor=scan_cursor, match=pattern, count=min(limit, 100)
                )
                keys.extend(batch)
                if len(keys) >= limit or scan_cursor == 0:
                    break
            keys = keys[:limit]
            records = []
            for prefixed_key in keys:
                data = await self._redis.get(prefixed_key)
                if data:
                    try:
                        record_data = json.loads(data)
                        records.append(StorageRecord(
                            key=self._unprefixed_key(prefixed_key),
                            value=record_data["value"],
                            version=record_data.get("version", 1),
                            created_at=datetime.fromisoformat(record_data["created_at"]),
                            updated_at=datetime.fromisoformat(record_data["updated_at"]),
                            metadata=record_data.get("metadata", {}),
                        ))
                    except (json.JSONDecodeError, KeyError):
                        continue
            total_pattern = self._prefixed_key(f"{prefix}*")
            total = 0
            sc = 0
            while True:
                sc, batch = await self._redis.scan(cursor=sc, match=total_pattern, count=100)
                total += len(batch)
                if sc == 0:
                    break
            return QueryResult(
                records=records,
                total_count=total,
                has_more=False,
                query_time_ms=(time.time() - start) * 1000,
            )
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"Redis list_keys failed: {e}", backend="redis", cause=e)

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
            all_records: List[StorageRecord] = []
            pattern = self._key_prefix + "*"
            sc = 0
            while True:
                sc, batch = await self._redis.scan(cursor=sc, match=pattern, count=200)
                for prefixed_key in batch:
                    data = await self._redis.get(prefixed_key)
                    if data:
                        try:
                            record_data = json.loads(data)
                            record = StorageRecord(
                                key=self._unprefixed_key(prefixed_key),
                                value=record_data["value"],
                                version=record_data.get("version", 1),
                                created_at=datetime.fromisoformat(record_data["created_at"]),
                                updated_at=datetime.fromisoformat(record_data["updated_at"]),
                                metadata=record_data.get("metadata", {}),
                            )
                            all_records.append(record)
                        except (json.JSONDecodeError, KeyError):
                            continue
                if sc == 0:
                    break
            filtered = all_records
            if filters:
                filtered = [r for r in filtered if all(f.matches(r) for f in filters)]
            total = len(filtered)
            filtered.sort(
                key=lambda r: getattr(r, order_by, r.updated_at) if order_by else r.updated_at,
                reverse=order_desc,
            )
            paginated = filtered[offset:offset + limit]
            return QueryResult(
                records=paginated,
                total_count=total,
                has_more=(offset + limit) < total,
                query_time_ms=(time.time() - start) * 1000,
            )
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"Redis query failed: {e}", backend="redis", cause=e)

    async def set_hash(self, key: str, field: str, value: Any) -> None:
        prefixed = self._prefixed_key(key)
        await self._redis.hset(prefixed, field, json.dumps(value, default=str))

    async def get_hash(self, key: str, field: str) -> Optional[Any]:
        prefixed = self._prefixed_key(key)
        data = await self._redis.hget(prefixed, field)
        if data is None:
            return None
        return json.loads(data)

    async def get_all_hash(self, key: str) -> Dict[str, Any]:
        prefixed = self._prefixed_key(key)
        data = await self._redis.hgetall(prefixed)
        return {k: json.loads(v) for k, v in data.items()}

    async def publish(self, channel: str, message: Any) -> None:
        prefixed = self._prefixed_key(f"pub:{channel}")
        await self._redis.publish(prefixed, json.dumps(message, default=str))

    async def increment(self, key: str, amount: int = 1) -> int:
        prefixed = self._prefixed_key(key)
        return await self._redis.incrby(prefixed, amount)

    async def set_nx(self, key: str, value: Any, ttl_seconds: int = 60) -> bool:
        prefixed = self._prefixed_key(key)
        serialized = json.dumps({"value": value}, default=str)
        return await self._redis.setnx(prefixed, serialized, ex=ttl_seconds)

    async def acquire_lock(self, lock_name: str, timeout: int = 10) -> Optional[str]:
        import uuid
        lock_key = self._prefixed_key(f"lock:{lock_name}")
        lock_value = str(uuid.uuid4())
        acquired = await self._redis.set(lock_key, lock_value, nx=True, ex=timeout)
        return lock_value if acquired else None

    async def release_lock(self, lock_name: str, lock_value: str) -> bool:
        lock_key = self._prefixed_key(f"lock:{lock_name}")
        script = """
        if redis.call("get", KEYS[1]) == ARGV[1] then
            return redis.call("del", KEYS[1])
        else
            return 0
        end
        """
        result = await self._redis.eval(script, 1, lock_key, lock_value)
        return result == 1

    def __repr__(self) -> str:
        return f"RedisStorage(host={self._config.host!r}, port={self._config.port}, connected={self._connected})"
