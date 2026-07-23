"""Checkpoint serialization for the loop module of the Multi-Agent Engineering System.

Provides CheckpointManager with JSON and SQLite backends, automatic
checkpointing, resume from any checkpoint, and checkpoint pruning.
Supports both synchronous and asynchronous checkpoint operations.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Set,
    Tuple,
    Union,
)

logger = logging.getLogger(__name__)


class CheckpointBackend(Enum):
    """Storage backend for checkpoints."""
    JSON = "json"
    SQLITE = "sqlite"


class CheckpointStatus(Enum):
    """Status of a checkpoint."""
    ACTIVE = "active"
    PRUNED = "pruned"
    CORRUPTED = "corrupted"


@dataclass
class CheckpointMetadata:
    """Metadata associated with a checkpoint."""
    checkpoint_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    loop_id: str = ""
    iteration: int = 0
    timestamp: datetime = field(default_factory=datetime.utcnow)
    status: CheckpointStatus = CheckpointStatus.ACTIVE
    size_bytes: int = 0
    tags: List[str] = field(default_factory=list)
    description: str = ""
    parent_checkpoint_id: Optional[str] = None
    state_hash: str = ""
    compression: str = "none"
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "checkpoint_id": self.checkpoint_id,
            "loop_id": self.loop_id,
            "iteration": self.iteration,
            "timestamp": self.timestamp.isoformat(),
            "status": self.status.value,
            "size_bytes": self.size_bytes,
            "tags": self.tags,
            "description": self.description,
            "parent_checkpoint_id": self.parent_checkpoint_id,
            "state_hash": self.state_hash,
            "compression": self.compression,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> CheckpointMetadata:
        ts = data.get("timestamp")
        if isinstance(ts, str):
            ts = datetime.fromisoformat(ts)
        elif ts is None:
            ts = datetime.utcnow()
        return cls(
            checkpoint_id=data.get("checkpoint_id", uuid.uuid4().hex[:16]),
            loop_id=data.get("loop_id", ""),
            iteration=data.get("iteration", 0),
            timestamp=ts,
            status=CheckpointStatus(data.get("status", "active")),
            size_bytes=data.get("size_bytes", 0),
            tags=data.get("tags", []),
            description=data.get("description", ""),
            parent_checkpoint_id=data.get("parent_checkpoint_id"),
            state_hash=data.get("state_hash", ""),
            compression=data.get("compression", "none"),
            metadata=data.get("metadata", {}),
        )


@dataclass
class Checkpoint:
    """A complete checkpoint with state data and metadata."""
    metadata: CheckpointMetadata
    state: Dict[str, Any] = field(default_factory=dict)
    loop_state: Dict[str, Any] = field(default_factory=dict)

    @property
    def checkpoint_id(self) -> str:
        return self.metadata.checkpoint_id

    @property
    def iteration(self) -> int:
        return self.metadata.iteration

    def to_dict(self) -> Dict[str, Any]:
        return {
            "metadata": self.metadata.to_dict(),
            "state": self.state,
            "loop_state": self.loop_state,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> Checkpoint:
        return cls(
            metadata=CheckpointMetadata.from_dict(data.get("metadata", {})),
            state=data.get("state", {}),
            loop_state=data.get("loop_state", {}),
        )


class CheckpointError(Exception):
    """Base exception for checkpoint operations."""
    pass


class CheckpointNotFoundError(CheckpointError):
    """Raised when a checkpoint is not found."""
    pass


class CheckpointCorruptionError(CheckpointError):
    """Raised when a checkpoint is corrupted."""
    pass


class CheckpointStorageError(CheckpointError):
    """Raised when a storage operation fails."""
    pass


class _JsonCheckpointBackend:
    """JSON file-based checkpoint storage."""

    def __init__(self, base_dir: str) -> None:
        self._base_dir = Path(base_dir)
        self._base_dir.mkdir(parents=True, exist_ok=True)
        self._index_file = self._base_dir / "_index.json"
        self._index: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._load_index()

    def _load_index(self) -> None:
        if self._index_file.exists():
            try:
                with open(self._index_file, "r", encoding="utf-8") as f:
                    self._index = json.load(f)
            except (json.JSONDecodeError, OSError):
                self._index = {}

    def _save_index(self) -> None:
        with open(self._index_file, "w", encoding="utf-8") as f:
            json.dump(self._index, f, indent=2, default=str)

    def _checkpoint_path(self, checkpoint_id: str) -> Path:
        return self._base_dir / f"{checkpoint_id}.json"

    def save(self, checkpoint: Checkpoint) -> None:
        with self._lock:
            path = self._checkpoint_path(checkpoint.checkpoint_id)
            data = checkpoint.to_dict()
            content = json.dumps(data, indent=2, default=str)
            checkpoint.metadata.size_bytes = len(content.encode("utf-8"))
            data["metadata"]["size_bytes"] = checkpoint.metadata.size_bytes
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(content)
                self._index[checkpoint.checkpoint_id] = {
                    "path": str(path),
                    "iteration": checkpoint.iteration,
                    "loop_id": checkpoint.metadata.loop_id,
                    "timestamp": checkpoint.metadata.timestamp.isoformat(),
                    "status": checkpoint.metadata.status.value,
                    "size_bytes": checkpoint.metadata.size_bytes,
                }
                self._save_index()
            except OSError as e:
                raise CheckpointStorageError(f"Failed to save checkpoint: {e}")

    def load(self, checkpoint_id: str) -> Checkpoint:
        path = self._checkpoint_path(checkpoint_id)
        if not path.exists():
            raise CheckpointNotFoundError(f"Checkpoint {checkpoint_id} not found")
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return Checkpoint.from_dict(data)
        except (json.JSONDecodeError, OSError) as e:
            raise CheckpointCorruptionError(f"Failed to load checkpoint {checkpoint_id}: {e}")

    def delete(self, checkpoint_id: str) -> bool:
        with self._lock:
            path = self._checkpoint_path(checkpoint_id)
            if path.exists():
                path.unlink()
            if checkpoint_id in self._index:
                del self._index[checkpoint_id]
                self._save_index()
                return True
            return False

    def list_checkpoints(
        self,
        loop_id: Optional[str] = None,
        status: Optional[CheckpointStatus] = None,
        limit: int = 100,
    ) -> List[CheckpointMetadata]:
        results: List[CheckpointMetadata] = []
        for cp_id, info in self._index.items():
            if loop_id and info.get("loop_id") != loop_id:
                continue
            if status and info.get("status") != status.value:
                continue
            results.append(CheckpointMetadata(
                checkpoint_id=cp_id,
                loop_id=info.get("loop_id", ""),
                iteration=info.get("iteration", 0),
                timestamp=datetime.fromisoformat(info["timestamp"]),
                status=CheckpointStatus(info.get("status", "active")),
                size_bytes=info.get("size_bytes", 0),
            ))
        results.sort(key=lambda r: r.timestamp, reverse=True)
        return results[:limit]

    def prune(self, keep_count: int = 10, loop_id: Optional[str] = None) -> int:
        """Prune old checkpoints, keeping the most recent ones. Returns count pruned."""
        with self._lock:
            all_cps = self.list_checkpoints(loop_id=loop_id, status=CheckpointStatus.ACTIVE)
            if len(all_cps) <= keep_count:
                return 0
            to_prune = all_cps[keep_count:]
            pruned_count = 0
            for cp in to_prune:
                path = self._checkpoint_path(cp.checkpoint_id)
                if path.exists():
                    path.unlink()
                if cp.checkpoint_id in self._index:
                    self._index[cp.checkpoint_id]["status"] = "pruned"
                    pruned_count += 1
            self._save_index()
            return pruned_count

    def get_latest(self, loop_id: Optional[str] = None) -> Optional[CheckpointMetadata]:
        all_cps = self.list_checkpoints(loop_id=loop_id, status=CheckpointStatus.ACTIVE)
        return all_cps[0] if all_cps else None

    def get_by_iteration(self, iteration: int, loop_id: Optional[str] = None) -> Optional[CheckpointMetadata]:
        all_cps = self.list_checkpoints(loop_id=loop_id, status=CheckpointStatus.ACTIVE)
        for cp in all_cps:
            if cp.iteration == iteration:
                return cp
        return None

    def count(self, loop_id: Optional[str] = None, status: Optional[CheckpointStatus] = None) -> int:
        return len(self.list_checkpoints(loop_id=loop_id, status=status))

    def total_size(self, loop_id: Optional[str] = None) -> int:
        return sum(cp.size_bytes for cp in self.list_checkpoints(loop_id=loop_id))


class _SqliteCheckpointBackend:
    """SQLite-based checkpoint storage."""

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._lock = threading.Lock()
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self) -> None:
        with self._get_conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS checkpoints (
                    checkpoint_id TEXT PRIMARY KEY,
                    loop_id TEXT NOT NULL,
                    iteration INTEGER NOT NULL,
                    timestamp TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    size_bytes INTEGER DEFAULT 0,
                    state_data TEXT NOT NULL,
                    loop_state_data TEXT DEFAULT '{}',
                    metadata TEXT DEFAULT '{}',
                    tags TEXT DEFAULT '[]',
                    description TEXT DEFAULT '',
                    parent_checkpoint_id TEXT,
                    state_hash TEXT DEFAULT '',
                    compression TEXT DEFAULT 'none'
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_checkpoints_loop_id
                ON checkpoints(loop_id)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_checkpoints_iteration
                ON checkpoints(loop_id, iteration)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_checkpoints_timestamp
                ON checkpoints(timestamp)
            """)

    def save(self, checkpoint: Checkpoint) -> None:
        state_json = json.dumps(checkpoint.state, default=str)
        loop_state_json = json.dumps(checkpoint.loop_state, default=str)
        metadata_json = json.dumps(checkpoint.metadata.metadata, default=str)
        tags_json = json.dumps(checkpoint.metadata.tags)
        size = len(state_json.encode("utf-8")) + len(loop_state_json.encode("utf-8"))
        checkpoint.metadata.size_bytes = size

        with self._lock:
            with self._get_conn() as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO checkpoints
                    (checkpoint_id, loop_id, iteration, timestamp, status,
                     size_bytes, state_data, loop_state_data, metadata,
                     tags, description, parent_checkpoint_id, state_hash, compression)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    checkpoint.checkpoint_id,
                    checkpoint.metadata.loop_id,
                    checkpoint.iteration,
                    checkpoint.metadata.timestamp.isoformat(),
                    checkpoint.metadata.status.value,
                    size,
                    state_json,
                    loop_state_json,
                    metadata_json,
                    tags_json,
                    checkpoint.metadata.description,
                    checkpoint.metadata.parent_checkpoint_id,
                    checkpoint.metadata.state_hash,
                    checkpoint.metadata.compression,
                ))

    def load(self, checkpoint_id: str) -> Checkpoint:
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT * FROM checkpoints WHERE checkpoint_id = ?",
                (checkpoint_id,),
            ).fetchone()
        if not row:
            raise CheckpointNotFoundError(f"Checkpoint {checkpoint_id} not found")
        return Checkpoint(
            metadata=CheckpointMetadata(
                checkpoint_id=row["checkpoint_id"],
                loop_id=row["loop_id"],
                iteration=row["iteration"],
                timestamp=datetime.fromisoformat(row["timestamp"]),
                status=CheckpointStatus(row["status"]),
                size_bytes=row["size_bytes"],
                tags=json.loads(row["tags"]),
                description=row["description"],
                parent_checkpoint_id=row["parent_checkpoint_id"],
                state_hash=row["state_hash"],
                compression=row["compression"],
                metadata=json.loads(row["metadata"]),
            ),
            state=json.loads(row["state_data"]),
            loop_state=json.loads(row["loop_state_data"]),
        )

    def delete(self, checkpoint_id: str) -> bool:
        with self._lock:
            with self._get_conn() as conn:
                cursor = conn.execute(
                    "DELETE FROM checkpoints WHERE checkpoint_id = ?",
                    (checkpoint_id,),
                )
                return cursor.rowcount > 0

    def list_checkpoints(
        self,
        loop_id: Optional[str] = None,
        status: Optional[CheckpointStatus] = None,
        limit: int = 100,
    ) -> List[CheckpointMetadata]:
        query = "SELECT * FROM checkpoints WHERE 1=1"
        params: List[Any] = []
        if loop_id:
            query += " AND loop_id = ?"
            params.append(loop_id)
        if status:
            query += " AND status = ?"
            params.append(status.value)
        query += " ORDER BY timestamp DESC LIMIT ?"
        params.append(limit)

        with self._get_conn() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            CheckpointMetadata(
                checkpoint_id=row["checkpoint_id"],
                loop_id=row["loop_id"],
                iteration=row["iteration"],
                timestamp=datetime.fromisoformat(row["timestamp"]),
                status=CheckpointStatus(row["status"]),
                size_bytes=row["size_bytes"],
                tags=json.loads(row["tags"]),
                description=row["description"],
                parent_checkpoint_id=row["parent_checkpoint_id"],
                state_hash=row["state_hash"],
                compression=row["compression"],
                metadata=json.loads(row["metadata"]),
            )
            for row in rows
        ]

    def prune(self, keep_count: int = 10, loop_id: Optional[str] = None) -> int:
        with self._lock:
            with self._get_conn() as conn:
                subquery = """
                    SELECT checkpoint_id FROM checkpoints
                    WHERE status = 'active'
                """
                sub_params: List[Any] = []
                if loop_id:
                    subquery += " AND loop_id = ?"
                    sub_params.append(loop_id)
                subquery += " ORDER BY timestamp DESC"
                subquery += f" LIMIT -1 OFFSET {keep_count}"

                rows = conn.execute(subquery, sub_params).fetchall()
                ids_to_prune = [row["checkpoint_id"] for row in rows]
                if not ids_to_prune:
                    return 0
                placeholders = ",".join("?" for _ in ids_to_prune)
                cursor = conn.execute(
                    f"UPDATE checkpoints SET status = 'pruned' WHERE checkpoint_id IN ({placeholders})",
                    ids_to_prune,
                )
                return cursor.rowcount

    def get_latest(self, loop_id: Optional[str] = None) -> Optional[CheckpointMetadata]:
        results = self.list_checkpoints(loop_id=loop_id, status=CheckpointStatus.ACTIVE, limit=1)
        return results[0] if results else None

    def get_by_iteration(self, iteration: int, loop_id: Optional[str] = None) -> Optional[CheckpointMetadata]:
        with self._get_conn() as conn:
            query = "SELECT * FROM checkpoints WHERE iteration = ? AND status = 'active'"
            params: List[Any] = [iteration]
            if loop_id:
                query += " AND loop_id = ?"
                params.append(loop_id)
            row = conn.execute(query, params).fetchone()
        if not row:
            return None
        return CheckpointMetadata(
            checkpoint_id=row["checkpoint_id"],
            loop_id=row["loop_id"],
            iteration=row["iteration"],
            timestamp=datetime.fromisoformat(row["timestamp"]),
            status=CheckpointStatus(row["status"]),
            size_bytes=row["size_bytes"],
            tags=json.loads(row["tags"]),
            description=row["description"],
            parent_checkpoint_id=row["parent_checkpoint_id"],
            state_hash=row["state_hash"],
            compression=row["compression"],
            metadata=json.loads(row["metadata"]),
        )

    def count(self, loop_id: Optional[str] = None, status: Optional[CheckpointStatus] = None) -> int:
        query = "SELECT COUNT(*) FROM checkpoints WHERE 1=1"
        params: List[Any] = []
        if loop_id:
            query += " AND loop_id = ?"
            params.append(loop_id)
        if status:
            query += " AND status = ?"
            params.append(status.value)
        with self._get_conn() as conn:
            row = conn.execute(query, params).fetchone()
            return row[0] if row else 0

    def total_size(self, loop_id: Optional[str] = None) -> int:
        query = "SELECT COALESCE(SUM(size_bytes), 0) FROM checkpoints WHERE status = 'active'"
        params: List[Any] = []
        if loop_id:
            query += " AND loop_id = ?"
            params.append(loop_id)
        with self._get_conn() as conn:
            row = conn.execute(query, params).fetchone()
            return row[0] if row else 0


class CheckpointManager:
    """Manages loop checkpoints with pluggable storage backends.

    Provides automatic checkpointing, resume from any checkpoint,
    checkpoint pruning, and full lifecycle management.

    Usage::

        mgr = CheckpointManager(backend=CheckpointBackend.JSON, base_dir="./checkpoints")
        cp = await mgr.save(loop_id="loop-1", iteration=5, state={...})
        restored = await mgr.load(cp.checkpoint_id)
    """

    def __init__(
        self,
        backend: CheckpointBackend = CheckpointBackend.JSON,
        base_dir: Optional[str] = None,
        db_path: Optional[str] = None,
        auto_prune: bool = True,
        max_checkpoints: int = 50,
        auto_checkpoint_interval: int = 0,
    ) -> None:
        self._backend_type = backend
        self._auto_prune = auto_prune
        self._max_checkpoints = max_checkpoints
        self._auto_checkpoint_interval = auto_checkpoint_interval
        self._last_checkpoint_iteration = 0
        self._callbacks: List[Callable[[Checkpoint], None]] = []
        self._async_callbacks: List[Callable[[Checkpoint], Any]] = []

        if backend == CheckpointBackend.SQLITE:
            self._backend: Any = _SqliteCheckpointBackend(db_path or "checkpoints.db")
        else:
            self._backend = _JsonCheckpointBackend(base_dir or "./checkpoints")

    @property
    def backend_type(self) -> CheckpointBackend:
        return self._backend_type

    def on_checkpoint(self, callback: Callable[[Checkpoint], None]) -> None:
        """Register a synchronous callback for new checkpoints."""
        self._callbacks.append(callback)

    def on_checkpoint_async(self, callback: Callable[[Checkpoint], Any]) -> None:
        """Register an async callback for new checkpoints."""
        self._async_callbacks.append(callback)

    async def save(
        self,
        loop_id: str,
        iteration: int,
        state: Dict[str, Any],
        loop_state: Optional[Dict[str, Any]] = None,
        tags: Optional[List[str]] = None,
        description: str = "",
        parent_checkpoint_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Checkpoint:
        """Save a checkpoint.

        Args:
            loop_id: Identifier for the loop.
            iteration: Current iteration number.
            state: State dict to checkpoint.
            loop_state: Optional loop-level state (config, etc.).
            tags: Optional tags for categorization.
            description: Human-readable description.
            parent_checkpoint_id: ID of the parent checkpoint.
            metadata: Additional metadata.

        Returns:
            The saved Checkpoint object.
        """
        cp_metadata = CheckpointMetadata(
            loop_id=loop_id,
            iteration=iteration,
            tags=tags or [],
            description=description,
            parent_checkpoint_id=parent_checkpoint_id,
            metadata=metadata or {},
        )

        checkpoint = Checkpoint(
            metadata=cp_metadata,
            state=state,
            loop_state=loop_state or {},
        )

        try:
            if hasattr(self._backend, "save"):
                result = self._backend.save(checkpoint)
                if asyncio.iscoroutine(result):
                    await result
        except Exception as e:
            raise CheckpointStorageError(f"Failed to save checkpoint: {e}")

        logger.info("Checkpoint %s saved (loop=%s, iter=%d, %.1fKB)",
                     checkpoint.checkpoint_id, loop_id, iteration,
                     checkpoint.metadata.size_bytes / 1024)

        self._last_checkpoint_iteration = iteration

        for cb in self._callbacks:
            try:
                cb(checkpoint)
            except Exception as e:
                logger.error("Checkpoint callback error: %s", e)
        for cb in self._async_callbacks:
            try:
                await cb(checkpoint)
            except Exception as e:
                logger.error("Async checkpoint callback error: %s", e)

        if self._auto_prune:
            self.prune(self._max_checkpoints, loop_id=loop_id)

        return checkpoint

    async def load(self, checkpoint_id: str) -> Checkpoint:
        """Load a checkpoint by ID.

        Args:
            checkpoint_id: The checkpoint identifier.

        Returns:
            The loaded Checkpoint object.

        Raises:
            CheckpointNotFoundError: If the checkpoint doesn't exist.
            CheckpointCorruptionError: If the checkpoint data is invalid.
        """
        try:
            result = self._backend.load(checkpoint_id)
            if asyncio.iscoroutine(result):
                return await result
            return result
        except (CheckpointNotFoundError, CheckpointCorruptionError):
            raise
        except Exception as e:
            raise CheckpointStorageError(f"Failed to load checkpoint {checkpoint_id}: {e}")

    async def delete(self, checkpoint_id: str) -> bool:
        """Delete a checkpoint."""
        try:
            result = self._backend.delete(checkpoint_id)
            if asyncio.iscoroutine(result):
                return await result
            return result
        except Exception as e:
            logger.error("Failed to delete checkpoint %s: %s", checkpoint_id, e)
            return False

    async def list_checkpoints(
        self,
        loop_id: Optional[str] = None,
        status: Optional[CheckpointStatus] = None,
        limit: int = 100,
    ) -> List[CheckpointMetadata]:
        """List checkpoints with optional filters."""
        try:
            result = self._backend.list_checkpoints(loop_id, status, limit)
            if asyncio.iscoroutine(result):
                return await result
            return result
        except Exception as e:
            logger.error("Failed to list checkpoints: %s", e)
            return []

    async def get_latest(self, loop_id: Optional[str] = None) -> Optional[Checkpoint]:
        """Get the most recent checkpoint for a loop."""
        meta = self._backend.get_latest(loop_id)
        if asyncio.iscoroutine(meta):
            meta = await meta
        if meta is None:
            return None
        return await self.load(meta.checkpoint_id)

    async def get_by_iteration(
        self,
        iteration: int,
        loop_id: Optional[str] = None,
    ) -> Optional[Checkpoint]:
        """Get a checkpoint by iteration number."""
        meta = self._backend.get_by_iteration(iteration, loop_id)
        if asyncio.iscoroutine(meta):
            meta = await meta
        if meta is None:
            return None
        return await self.load(meta.checkpoint_id)

    def prune(self, keep_count: int = 10, loop_id: Optional[str] = None) -> int:
        """Prune old checkpoints, keeping the most recent ones.

        Args:
            keep_count: Number of active checkpoints to keep.
            loop_id: Optional loop ID to prune within.

        Returns:
            Number of checkpoints pruned.
        """
        try:
            result = self._backend.prune(keep_count, loop_id)
            if asyncio.iscoroutine(result):
                return 0  # Can't await in sync method
            pruned = result
            if pruned > 0:
                logger.info("Pruned %d checkpoints (keeping %d)", pruned, keep_count)
            return pruned
        except Exception as e:
            logger.error("Prune failed: %s", e)
            return 0

    async def restore(self, checkpoint: Union[Checkpoint, str, Any]) -> Dict[str, Any]:
        """Restore state from a checkpoint object, ID, or raw dict.

        Args:
            checkpoint: A Checkpoint object, checkpoint ID string, or dict.

        Returns:
            The restored state dict.
        """
        if isinstance(checkpoint, str):
            cp = await self.load(checkpoint)
        elif isinstance(checkpoint, Checkpoint):
            cp = checkpoint
        elif isinstance(checkpoint, dict):
            cp = Checkpoint.from_dict(checkpoint)
        else:
            raise ValueError(f"Cannot restore from {type(checkpoint).__name__}")

        logger.info("Restored from checkpoint %s (iter=%d)",
                     cp.checkpoint_id, cp.iteration)
        return cp.state

    async def should_checkpoint(self, iteration: int, interval: int) -> bool:
        """Determine if a checkpoint should be created at this iteration."""
        if interval <= 0:
            return False
        return iteration % interval == 0

    async def count(self, loop_id: Optional[str] = None) -> int:
        """Count total checkpoints for a loop."""
        result = self._backend.count(loop_id=loop_id)
        if asyncio.iscoroutine(result):
            return await result
        return result

    async def total_size(self, loop_id: Optional[str] = None) -> int:
        """Get total size in bytes of all active checkpoints."""
        result = self._backend.total_size(loop_id)
        if asyncio.iscoroutine(result):
            return await result
        return result

    async def get_statistics(self, loop_id: Optional[str] = None) -> Dict[str, Any]:
        """Get checkpoint statistics."""
        active = self._backend.count(loop_id, CheckpointStatus.ACTIVE)
        if asyncio.iscoroutine(active):
            active = await active
        pruned = self._backend.count(loop_id, CheckpointStatus.PRUNED)
        if asyncio.iscoroutine(pruned):
            pruned = await pruned
        size = self._backend.total_size(loop_id)
        if asyncio.iscoroutine(size):
            size = await size
        return {
            "active_checkpoints": active,
            "pruned_checkpoints": pruned,
            "total_size_bytes": size,
            "total_size_mb": round(size / (1024 * 1024), 2),
            "backend": self._backend_type.value,
        }

    async def export_checkpoint(self, checkpoint_id: str) -> str:
        """Export a checkpoint as a JSON string."""
        cp = await self.load(checkpoint_id)
        return json.dumps(cp.to_dict(), indent=2, default=str)

    async def import_checkpoint(self, json_str: str) -> Checkpoint:
        """Import a checkpoint from a JSON string."""
        data = json.loads(json_str)
        cp = Checkpoint.from_dict(data)
        try:
            result = self._backend.save(cp)
            if asyncio.iscoroutine(result):
                await result
        except Exception as e:
            raise CheckpointStorageError(f"Failed to import checkpoint: {e}")
        return cp
