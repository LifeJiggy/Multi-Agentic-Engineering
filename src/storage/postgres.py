"""PostgreSQL storage backend.

Production-grade storage using asyncpg for high-throughput concurrent access.
Supports full CRUD, JSONB queries, full-text search, connection pooling,
and automatic reconnection. Ideal for multi-node deployments.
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

_DDL_SQL = """
CREATE TABLE IF NOT EXISTS records (
    key VARCHAR(512) PRIMARY KEY,
    value JSONB NOT NULL,
    version INTEGER DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ,
    metadata JSONB DEFAULT '{}',
    checksum VARCHAR(64)
);

CREATE INDEX IF NOT EXISTS idx_records_created_at ON records(created_at);
CREATE INDEX IF NOT EXISTS idx_records_updated_at ON records(updated_at);
CREATE INDEX IF NOT EXISTS idx_records_expires_at ON records(expires_at) WHERE expires_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_records_value_gin ON records USING GIN(value);
CREATE INDEX IF NOT EXISTS idx_records_metadata_gin ON records USING GIN(metadata);

CREATE TABLE IF NOT EXISTS record_versions (
    id SERIAL PRIMARY KEY,
    key VARCHAR(512) NOT NULL,
    value JSONB NOT NULL,
    version INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    FOREIGN KEY (key) REFERENCES records(key) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_versions_key ON record_versions(key);
"""


class PostgresStorage(BaseStorage):
    def __init__(
        self,
        config: Optional[StorageConfig] = None,
        enable_versioning: bool = True,
    ):
        if config is None:
            config = StorageConfig(
                storage_type=StorageType.RELATIONAL,
                backend="postgres",
                host="localhost",
                port=5432,
                database="multi_agent",
            )
        super().__init__(config)
        self._enable_versioning = enable_versioning
        self._pool = None
        self._init_done = False

    async def connect(self) -> None:
        try:
            import asyncpg
            self._pool = await asyncpg.create_pool(
                host=self._config.host,
                port=self._config.port,
                database=self._config.database,
                user=self._config.username,
                password=self._config.password,
                min_size=2,
                max_size=self._config.max_connections,
                timeout=self._config.timeout_seconds,
                command_timeout=self._config.timeout_seconds,
            )
            async with self._pool.acquire() as conn:
                await conn.execute(_DDL_SQL)
            self._connected = True
            self._init_done = True
            logger.info("PostgreSQL connected: %s:%d/%s", self._config.host, self._config.port, self._config.database)
        except ImportError:
            raise StorageError("asyncpg is required: pip install asyncpg", backend="postgres")
        except Exception as e:
            self._track_error(e)
            raise StorageConnectionError(f"PostgreSQL connection failed: {e}", backend="postgres", cause=e)

    async def disconnect(self) -> None:
        if self._pool:
            await self._pool.close()
            self._pool = None
        self._connected = False
        logger.info("PostgreSQL disconnected")

    async def health_check(self) -> StorageStatus:
        if not self._connected or self._pool is None:
            return StorageStatus.UNHEALTHY
        try:
            async with self._pool.acquire() as conn:
                await conn.fetchval("SELECT 1")
            return StorageStatus.HEALTHY
        except Exception:
            return StorageStatus.UNHEALTHY

    async def get(self, key: str) -> Optional[StorageRecord]:
        start = time.time()
        try:
            async with self._pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT * FROM records WHERE key = $1", key
                )
                if row is None:
                    return None
                record = self._row_to_record(row)
                if record.is_expired():
                    await self.delete(key)
                    return None
                self._notify_read(key)
                self._track_read(key, (time.time() - start) * 1000)
                return record
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"PostgreSQL get failed for '{key}': {e}", backend="postgres", cause=e)

    async def put(
        self,
        key: str,
        value: Any,
        ttl_seconds: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> StorageRecord:
        start = time.time()
        now = datetime.utcnow()
        expires_at = None
        if ttl_seconds is not None:
            expires_at = now + timedelta(seconds=ttl_seconds)
        try:
            async with self._pool.acquire() as conn:
                existing = await conn.fetchval(
                    "SELECT version FROM records WHERE key = $1", key
                )
                new_version = (existing + 1) if existing else 1
                if self._enable_versioning and existing:
                    await conn.execute(
                        "INSERT INTO record_versions (key, value, version, created_at) "
                        "SELECT key, value, version, updated_at FROM records WHERE key = $1",
                        key,
                    )
                await conn.execute(
                    "INSERT INTO records (key, value, version, created_at, updated_at, expires_at, metadata) "
                    "VALUES ($1, $2::jsonb, $3, $4, $4, $5, $6::jsonb) "
                    "ON CONFLICT (key) DO UPDATE SET "
                    "value = $2::jsonb, version = $3, updated_at = $4, expires_at = $5, metadata = $6::jsonb",
                    key,
                    json.dumps(value, default=str),
                    new_version,
                    now,
                    expires_at,
                    json.dumps(metadata or {}, default=str),
                )
                record = StorageRecord(
                    key=key,
                    value=value,
                    version=new_version,
                    created_at=now,
                    updated_at=now,
                    expires_at=expires_at,
                    metadata=metadata or {},
                )
                self._notify_write(key, value)
                self._track_write(key, (time.time() - start) * 1000)
                return record
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"PostgreSQL put failed for '{key}': {e}", backend="postgres", cause=e)

    async def delete(self, key: str) -> bool:
        start = time.time()
        try:
            async with self._pool.acquire() as conn:
                result = await conn.execute("DELETE FROM records WHERE key = $1", key)
                deleted = result == "DELETE 1"
                if deleted:
                    self._notify_delete(key)
                self._track_read(key, (time.time() - start) * 1000)
                return deleted
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"PostgreSQL delete failed for '{key}': {e}", backend="postgres", cause=e)

    async def exists(self, key: str) -> bool:
        try:
            async with self._pool.acquire() as conn:
                result = await conn.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM records WHERE key = $1)", key
                )
                return result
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
            async with self._pool.acquire() as conn:
                if prefix:
                    where = "WHERE key LIKE $1"
                    params: list = [f"{prefix}%"]
                else:
                    where = ""
                    params = []
                count_sql = f"SELECT COUNT(*) FROM records {where}"
                total = await conn.fetchval(count_sql, *params)
                if cursor:
                    if where:
                        where += f" AND key > ${len(params) + 1}"
                    else:
                        where = f"WHERE key > $1"
                    params.append(cursor)
                order = "ORDER BY key"
                limit_val = limit + 1
                sql = f"SELECT * FROM records {where} {order} LIMIT ${len(params) + 1}"
                params.append(limit_val)
                rows = await conn.fetch(sql, *params)
                has_more = len(rows) > limit
                records = [self._row_to_record(row) for row in rows[:limit]]
                next_cursor = records[-1].key if records and has_more else None
                return QueryResult(
                    records=records,
                    total_count=total,
                    has_more=has_more,
                    cursor=next_cursor,
                    query_time_ms=(time.time() - start) * 1000,
                )
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"PostgreSQL list_keys failed: {e}", backend="postgres", cause=e)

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
            async with self._pool.acquire() as conn:
                where_clauses = []
                params: list = []
                if filters:
                    for f in filters:
                        idx = len(params) + 1
                        if f.operator == "eq":
                            where_clauses.append(f"value->>'{f.field}' = ${idx}")
                            params.append(str(f.value))
                        elif f.operator == "contains":
                            where_clauses.append(f"value::text ILIKE ${idx}")
                            params.append(f"%{f.value}%")
                        elif f.operator == "gt":
                            where_clauses.append(f"(value->>'{f.field}')::float > ${idx}")
                            params.append(float(f.value))
                        elif f.operator == "lt":
                            where_clauses.append(f"(value->>'{f.field}')::float < ${idx}")
                            params.append(float(f.value))
                        elif f.operator == "in":
                            where_clauses.append(f"value->>'{f.field}' = ANY(${idx})")
                            params.append(f.value)
                where_sql = " WHERE " + " AND ".join(where_clauses) if where_clauses else ""
                count_sql = f"SELECT COUNT(*) FROM records{where_sql}"
                total = await conn.fetchval(count_sql, *params)
                order_sql = ""
                if order_by:
                    direction = "DESC" if order_desc else "ASC"
                    order_sql = f" ORDER BY {order_by} {direction}"
                else:
                    order_sql = " ORDER BY created_at DESC"
                idx = len(params) + 1
                sql = f"SELECT * FROM records{where_sql}{order_sql} LIMIT ${idx} OFFSET ${idx + 1}"
                params.extend([limit, offset])
                rows = await conn.fetch(sql, *params)
                records = [self._row_to_record(row) for row in rows]
                return QueryResult(
                    records=records,
                    total_count=total,
                    has_more=(offset + limit) < total,
                    query_time_ms=(time.time() - start) * 1000,
                )
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"PostgreSQL query failed: {e}", backend="postgres", cause=e)

    async def full_text_search(
        self,
        query: str,
        limit: int = 10,
    ) -> QueryResult:
        start = time.time()
        try:
            async with self._pool.acquire() as conn:
                ts_query = " & ".join(query.split())
                sql = """
                    SELECT *, ts_rank_cd(value::jsonb::tsvector, plainto_tsquery('english', $1)) as rank
                    FROM records
                    WHERE value::jsonb::tsvector @@ plainto_tsquery('english', $1)
                    ORDER BY rank DESC
                    LIMIT $2
                """
                rows = await conn.fetch(sql, ts_query, limit)
                records = [self._row_to_record(row) for row in rows]
                return QueryResult(
                    records=records,
                    total_count=len(records),
                    query_time_ms=(time.time() - start) * 1000,
                )
        except Exception as e:
            self._track_error(e)
            return QueryResult(records=[], query_time_ms=(time.time() - start) * 1000)

    async def get_versions(self, key: str) -> List[StorageRecord]:
        try:
            async with self._pool.acquire() as conn:
                rows = await conn.fetch(
                    "SELECT * FROM record_versions WHERE key = $1 ORDER BY version DESC",
                    key,
                )
                return [
                    StorageRecord(
                        key=row["key"],
                        value=json.loads(row["value"]),
                        version=row["version"],
                        created_at=row["created_at"],
                    )
                    for row in rows
                ]
        except Exception as e:
            self._track_error(e)
            return []

    def _row_to_record(self, row) -> StorageRecord:
        value = row["value"]
        if isinstance(value, str):
            value = json.loads(value)
        metadata = row["metadata"]
        if isinstance(metadata, str):
            metadata = json.loads(metadata)
        return StorageRecord(
            key=row["key"],
            value=value,
            version=row["version"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            expires_at=row["expires_at"],
            metadata=metadata or {},
            checksum=row["checksum"],
        )

    def __repr__(self) -> str:
        return (
            f"PostgresStorage(host={self._config.host!r}, "
            f"db={self._config.database!r}, connected={self._connected})"
        )
