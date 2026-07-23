"""SQLite storage backend.

Provides a lightweight, file-based storage backend using aiosqlite.
Suitable for development, testing, and single-node deployments. Supports
full CRUD, batch operations, querying with filters, TTL-based expiry,
and WAL mode for concurrent read performance.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from .base import (
    BaseStorage,
    BatchResult,
    QueryFilter,
    QueryResult,
    StorageConfig,
    StorageConnectionError,
    StorageError,
    StorageNotFound,
    StorageNotFoundError,
    StorageRecord,
    StorageStatus,
    StorageType,
)

logger = logging.getLogger(__name__)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS records (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    version INTEGER DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    expires_at TEXT,
    metadata TEXT DEFAULT '{}',
    checksum TEXT
);

CREATE INDEX IF NOT EXISTS idx_records_created_at ON records(created_at);
CREATE INDEX IF NOT EXISTS idx_records_updated_at ON records(updated_at);
CREATE INDEX IF NOT EXISTS idx_records_expires_at ON records(expires_at);
CREATE INDEX IF NOT EXISTS idx_records_metadata ON records(metadata);

CREATE TABLE IF NOT EXISTS record_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    version INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (key) REFERENCES records(key) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_versions_key ON record_versions(key);
"""


class SQLiteStorage(BaseStorage):
    def __init__(
        self,
        config: Optional[StorageConfig] = None,
        db_path: str = "./data/storage.db",
        enable_wal: bool = True,
        enable_versioning: bool = True,
    ):
        if config is None:
            config = StorageConfig(
                storage_type=StorageType.KEY_VALUE,
                backend="sqlite",
                database=db_path,
            )
        super().__init__(config)
        self._db_path = db_path
        self._enable_wal = enable_wal
        self._enable_versioning = enable_versioning
        self._conn: Optional[sqlite3.Connection] = None
        self._lock = asyncio.Lock()
        self._cleanup_task: Optional[asyncio.Task] = None

    async def connect(self) -> None:
        try:
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            if self._enable_wal:
                self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.executescript(_SCHEMA_SQL)
            self._conn.commit()
            self._connected = True
            self._cleanup_task = asyncio.create_task(self._periodic_cleanup())
            logger.info("SQLite storage connected: %s", self._db_path)
        except Exception as e:
            self._track_error(e)
            raise StorageConnectionError(
                f"Failed to connect to SQLite: {e}",
                backend="sqlite",
                cause=e,
            )

    async def disconnect(self) -> None:
        if self._cleanup_task:
            self._cleanup_task.cancel()
            try:
                await self._cleanup_task
            except asyncio.CancelledError:
                pass
        if self._conn:
            self._conn.close()
            self._conn = None
        self._connected = False
        logger.info("SQLite storage disconnected")

    async def health_check(self) -> StorageStatus:
        if not self._connected or self._conn is None:
            return StorageStatus.UNHEALTHY
        try:
            cursor = self._conn.execute("SELECT 1")
            cursor.fetchone()
            return StorageStatus.HEALTHY
        except Exception:
            return StorageStatus.UNHEALTHY

    async def get(self, key: str) -> Optional[StorageRecord]:
        start = time.time()
        try:
            async with self._lock:
                cursor = self._conn.execute(
                    "SELECT * FROM records WHERE key = ?",
                    (key,),
                )
                row = cursor.fetchone()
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
            raise StorageError(f"Failed to get key '{key}': {e}", backend="sqlite", cause=e)

    async def put(
        self,
        key: str,
        value: Any,
        ttl_seconds: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> StorageRecord:
        start = time.time()
        now = datetime.utcnow().isoformat()
        expires_at = None
        if ttl_seconds is not None:
            expires_at = (datetime.utcnow() + timedelta(seconds=ttl_seconds)).isoformat()
        value_json = json.dumps(value, default=str)
        metadata_json = json.dumps(metadata or {}, default=str)
        try:
            async with self._lock:
                existing = self._conn.execute(
                    "SELECT version FROM records WHERE key = ?",
                    (key,),
                ).fetchone()
                new_version = (existing["version"] + 1) if existing else 1
                if self._enable_versioning and existing:
                    self._conn.execute(
                        "INSERT INTO record_versions (key, value, version, created_at) "
                        "SELECT key, value, version, updated_at FROM records WHERE key = ?",
                        (key,),
                    )
                self._conn.execute(
                    "INSERT OR REPLACE INTO records "
                    "(key, value, version, created_at, updated_at, expires_at, metadata) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (key, value_json, new_version, now, now, expires_at, metadata_json),
                )
                self._conn.commit()
                record = StorageRecord(
                    key=key,
                    value=value,
                    version=new_version,
                    created_at=datetime.fromisoformat(now),
                    updated_at=datetime.fromisoformat(now),
                    expires_at=datetime.fromisoformat(expires_at) if expires_at else None,
                    metadata=metadata or {},
                )
                self._notify_write(key, value)
                self._track_write(key, (time.time() - start) * 1000)
                return record
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"Failed to put key '{key}': {e}", backend="sqlite", cause=e)

    async def delete(self, key: str) -> bool:
        start = time.time()
        try:
            async with self._lock:
                cursor = self._conn.execute(
                    "DELETE FROM records WHERE key = ?",
                    (key,),
                )
                self._conn.commit()
                deleted = cursor.rowcount > 0
                if deleted:
                    self._notify_delete(key)
                self._track_read(key, (time.time() - start) * 1000)
                return deleted
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"Failed to delete key '{key}': {e}", backend="sqlite", cause=e)

    async def exists(self, key: str) -> bool:
        try:
            async with self._lock:
                cursor = self._conn.execute(
                    "SELECT 1 FROM records WHERE key = ?",
                    (key,),
                )
                return cursor.fetchone() is not None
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
            async with self._lock:
                if prefix:
                    sql = "SELECT * FROM records WHERE key LIKE ? ORDER BY key"
                    params: tuple = (f"{prefix}%",)
                else:
                    sql = "SELECT * FROM records ORDER BY key"
                    params = ()
                count_sql = sql.replace("SELECT *", "SELECT COUNT(*)")
                total = self._conn.execute(count_sql, params).fetchone()[0]
                if cursor:
                    sql += " AND key > ?"
                    params = (*params, cursor)
                sql += " LIMIT ?"
                params = (*params, limit + 1)
                rows = self._conn.execute(sql, params).fetchall()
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
            raise StorageError(f"Failed to list keys: {e}", backend="sqlite", cause=e)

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
            async with self._lock:
                where_clauses = []
                params: list = []
                if filters:
                    for f in filters:
                        if f.operator == "eq":
                            where_clauses.append(f"json_extract(value, '$.{f.field}') = ?")
                            params.append(json.dumps(f.value, default=str))
                        elif f.operator == "contains":
                            where_clauses.append(f"value LIKE ?")
                            params.append(f"%{f.value}%")
                        elif f.operator == "gt":
                            where_clauses.append(f"json_extract(value, '$.{f.field}') > ?")
                            params.append(json.dumps(f.value, default=str))
                        elif f.operator == "lt":
                            where_clauses.append(f"json_extract(value, '$.{f.field}') < ?")
                            params.append(json.dumps(f.value, default=str))
                where_sql = " WHERE " + " AND ".join(where_clauses) if where_clauses else ""
                count_sql = f"SELECT COUNT(*) FROM records{where_sql}"
                total = self._conn.execute(count_sql, params).fetchone()[0]
                order_sql = ""
                if order_by:
                    direction = "DESC" if order_desc else "ASC"
                    order_sql = f" ORDER BY {order_by} {direction}"
                sql = f"SELECT * FROM records{where_sql}{order_sql} LIMIT ? OFFSET ?"
                params.extend([limit, offset])
                rows = self._conn.execute(sql, params).fetchall()
                records = [self._row_to_record(row) for row in rows]
                return QueryResult(
                    records=records,
                    total_count=total,
                    has_more=(offset + limit) < total,
                    query_time_ms=(time.time() - start) * 1000,
                )
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"Query failed: {e}", backend="sqlite", cause=e)

    async def get_versions(self, key: str) -> List[StorageRecord]:
        try:
            async with self._lock:
                rows = self._conn.execute(
                    "SELECT * FROM record_versions WHERE key = ? ORDER BY version DESC",
                    (key,),
                ).fetchall()
                return [
                    StorageRecord(
                        key=row["key"],
                        value=json.loads(row["value"]),
                        version=row["version"],
                        created_at=datetime.fromisoformat(row["created_at"]),
                    )
                    for row in rows
                ]
        except Exception as e:
            self._track_error(e)
            return []

    async def vacuum(self) -> None:
        try:
            async with self._lock:
                self._conn.execute("VACUUM")
                logger.info("SQLite vacuum completed")
        except Exception as e:
            logger.warning("SQLite vacuum failed: %s", e)

    async def _periodic_cleanup(self) -> None:
        while True:
            try:
                await asyncio.sleep(3600)
                async with self._lock:
                    now = datetime.utcnow().isoformat()
                    cursor = self._conn.execute(
                        "DELETE FROM records WHERE expires_at IS NOT NULL AND expires_at < ?",
                        (now,),
                    )
                    self._conn.commit()
                    if cursor.rowcount > 0:
                        logger.info("Cleaned up %d expired records", cursor.rowcount)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("Periodic cleanup error: %s", e)

    def _row_to_record(self, row: sqlite3.Row) -> StorageRecord:
        return StorageRecord(
            key=row["key"],
            value=json.loads(row["value"]),
            version=row["version"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            expires_at=(
                datetime.fromisoformat(row["expires_at"])
                if row["expires_at"]
                else None
            ),
            metadata=json.loads(row["metadata"]) if row["metadata"] else {},
            checksum=row["checksum"],
        )

    def __repr__(self) -> str:
        return f"SQLiteStorage(db_path={self._db_path!r}, connected={self._connected})"
