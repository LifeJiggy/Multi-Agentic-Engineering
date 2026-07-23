"""Storage migration manager.

Handles schema migrations, data transfers between backends, versioning,
and rollback. Supports migrating data from one storage backend to another
with integrity checks and progress tracking.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

from .base import BaseStorage, StorageRecord, StorageError

logger = logging.getLogger(__name__)


class MigrationStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


class MigrationDirection(Enum):
    UP = "up"
    DOWN = "down"


@dataclass
class MigrationStep:
    step_id: str
    description: str
    direction: MigrationDirection
    up_fn: Optional[Callable] = None
    down_fn: Optional[Callable] = None
    batch_size: int = 100
    timeout_seconds: float = 300.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_id": self.step_id,
            "description": self.description,
            "direction": self.direction.value,
            "batch_size": self.batch_size,
        }


@dataclass
class MigrationRecord:
    migration_id: str
    version: str
    description: str
    status: MigrationStatus
    steps: List[MigrationStep]
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    error: Optional[str] = None
    records_migrated: int = 0
    records_total: int = 0
    duration_seconds: Optional[float] = None
    checksum_before: Optional[str] = None
    checksum_after: Optional[str] = None

    @property
    def progress(self) -> float:
        if self.records_total == 0:
            return 1.0
        return self.records_migrated / self.records_total

    def to_dict(self) -> Dict[str, Any]:
        return {
            "migration_id": self.migration_id,
            "version": self.version,
            "description": self.description,
            "status": self.status.value,
            "steps": [s.to_dict() for s in self.steps],
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "error": self.error,
            "records_migrated": self.records_migrated,
            "records_total": self.records_total,
            "duration_seconds": self.duration_seconds,
            "progress": self.progress,
        }


@dataclass
class MigrationPlan:
    plan_id: str
    source_backend: str
    target_backend: str
    migrations: List[MigrationRecord]
    created_at: datetime = field(default_factory=datetime.utcnow)
    total_records: int = 0
    estimated_duration_seconds: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "source_backend": self.source_backend,
            "target_backend": self.target_backend,
            "migrations": [m.to_dict() for m in self.migrations],
            "created_at": self.created_at.isoformat(),
            "total_records": self.total_records,
        }


class MigrationManager:
    def __init__(
        self,
        source: BaseStorage,
        target: BaseStorage,
        progress_callback: Optional[Callable[[MigrationRecord], None]] = None,
    ):
        self._source = source
        self._target = target
        self._progress_callback = progress_callback
        self._migration_history: List[MigrationRecord] = []
        self._current_migration: Optional[MigrationRecord] = None
        self._rollback_data: Dict[str, List[StorageRecord]] = {}

    @property
    def current_migration(self) -> Optional[MigrationRecord]:
        return self._current_migration

    @property
    def history(self) -> List[MigrationRecord]:
        return list(self._migration_history)

    async def migrate_all(
        self,
        batch_size: int = 100,
        transform_fn: Optional[Callable[[StorageRecord], StorageRecord]] = None,
        filter_fn: Optional[Callable[[StorageRecord], bool]] = None,
    ) -> MigrationRecord:
        import uuid
        migration = MigrationRecord(
            migration_id=str(uuid.uuid4()),
            version="1.0.0",
            description="Full data migration",
            status=MigrationStatus.RUNNING,
            steps=[],
            started_at=datetime.utcnow(),
        )
        self._current_migration = migration
        try:
            source_result = await self._source.list_keys(limit=0)
            total = source_result.total_count
            migration.records_total = total
            migrated = 0
            cursor = None
            while True:
                result = await self._source.list_keys(
                    limit=batch_size,
                    cursor=cursor,
                )
                if not result.records:
                    break
                for record in result.records:
                    if filter_fn and not filter_fn(record):
                        continue
                    target_record = record
                    if transform_fn:
                        target_record = transform_fn(record)
                    try:
                        await self._target.put(
                            key=target_record.key,
                            value=target_record.value,
                            metadata=target_record.metadata,
                        )
                        migrated += 1
                        migration.records_migrated = migrated
                    except Exception as e:
                        logger.warning("Failed to migrate key '%s': %s", record.key, e)
                if self._progress_callback:
                    self._progress_callback(migration)
                cursor = result.cursor
                if not result.has_more:
                    break
            migration.status = MigrationStatus.COMPLETED
            migration.completed_at = datetime.utcnow()
            migration.duration_seconds = (
                migration.completed_at - migration.started_at
            ).total_seconds()
            logger.info(
                "Migration completed: %d/%d records in %.1fs",
                migrated,
                total,
                migration.duration_seconds,
            )
        except Exception as e:
            migration.status = MigrationStatus.FAILED
            migration.error = str(e)
            migration.completed_at = datetime.utcnow()
            if migration.started_at:
                migration.duration_seconds = (
                    migration.completed_at - migration.started_at
                ).total_seconds()
            logger.error("Migration failed: %s", e)
        finally:
            self._migration_history.append(migration)
            self._current_migration = None
        return migration

    async def migrate_keys(
        self,
        keys: List[str],
        transform_fn: Optional[Callable[[StorageRecord], StorageRecord]] = None,
    ) -> MigrationRecord:
        import uuid
        migration = MigrationRecord(
            migration_id=str(uuid.uuid4()),
            version="1.0.0",
            description=f"Key migration ({len(keys)} keys)",
            status=MigrationStatus.RUNNING,
            steps=[],
            started_at=datetime.utcnow(),
            records_total=len(keys),
        )
        self._current_migration = migration
        try:
            migrated = 0
            for key in keys:
                record = await self._source.get(key)
                if record is None:
                    continue
                target_record = record
                if transform_fn:
                    target_record = transform_fn(record)
                try:
                    await self._target.put(
                        key=target_record.key,
                        value=target_record.value,
                        metadata=target_record.metadata,
                    )
                    migrated += 1
                    migration.records_migrated = migrated
                except Exception as e:
                    logger.warning("Failed to migrate key '%s': %s", key, e)
            migration.status = MigrationStatus.COMPLETED
            migration.completed_at = datetime.utcnow()
            migration.duration_seconds = (
                migration.completed_at - migration.started_at
            ).total_seconds()
        except Exception as e:
            migration.status = MigrationStatus.FAILED
            migration.error = str(e)
            migration.completed_at = datetime.utcnow()
        finally:
            self._migration_history.append(migration)
            self._current_migration = None
        return migration

    async def rollback(self, migration: MigrationRecord) -> bool:
        if migration.status != MigrationStatus.COMPLETED:
            return False
        migration.status = MigrationStatus.RUNNING
        try:
            keys_result = await self._target.list_keys(limit=0)
            total = keys_result.total_count
            migrated = 0
            cursor = None
            while True:
                result = await self._target.list_keys(limit=100, cursor=cursor)
                if not result.records:
                    break
                for record in result.records:
                    try:
                        await self._target.delete(record.key)
                        migrated += 1
                    except Exception as e:
                        logger.warning("Rollback delete failed for '%s': %s", record.key, e)
                cursor = result.cursor
                if not result.has_more:
                    break
            migration.status = MigrationStatus.ROLLED_BACK
            migration.completed_at = datetime.utcnow()
            logger.info("Rollback completed: %d records removed", migrated)
            return True
        except Exception as e:
            migration.status = MigrationStatus.FAILED
            migration.error = f"Rollback failed: {e}"
            return False

    async def verify(self, migration: MigrationRecord) -> Dict[str, Any]:
        source_keys = set()
        target_keys = set()
        cursor = None
        while True:
            result = await self._source.list_keys(limit=100, cursor=cursor)
            for r in result.records:
                source_keys.add(r.key)
            cursor = result.cursor
            if not result.has_more:
                break
        cursor = None
        while True:
            result = await self._target.list_keys(limit=100, cursor=cursor)
            for r in result.records:
                target_keys.add(r.key)
            cursor = result.cursor
            if not result.has_more:
                break
        missing = source_keys - target_keys
        extra = target_keys - source_keys
        common = source_keys & target_keys
        content_mismatches = 0
        for key in list(common)[:100]:
            source_record = await self._source.get(key)
            target_record = await self._target.get(key)
            if source_record and target_record:
                if json.dumps(source_record.value, default=str) != json.dumps(target_record.value, default=str):
                    content_mismatches += 1
        return {
            "source_count": len(source_keys),
            "target_count": len(target_keys),
            "common_count": len(common),
            "missing_count": len(missing),
            "missing_keys": list(missing)[:10],
            "extra_count": len(extra),
            "extra_keys": list(extra)[:10],
            "content_mismatches": content_mismatches,
            "verification_passed": len(missing) == 0 and content_mismatches == 0,
        }

    async def count_records(self, storage: BaseStorage) -> int:
        result = await storage.list_keys(limit=0)
        return result.total_count

    def create_plan(
        self,
        description: str = "Storage migration",
    ) -> MigrationPlan:
        import uuid
        return MigrationPlan(
            plan_id=str(uuid.uuid4()),
            source_backend=self._source.config.backend,
            target_backend=self._target.config.backend,
            migrations=[],
            created_at=datetime.utcnow(),
        )

    def __repr__(self) -> str:
        return (
            f"MigrationManager("
            f"source={self._source.config.backend!r}, "
            f"target={self._target.config.backend!r}, "
            f"history={len(self._migration_history)})"
        )
