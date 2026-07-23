"""Persistent loop state for long-running loop support and crash recovery.

Provides LoopPersistence for saving, loading, and recovering loop state
across process restarts. Supports periodic auto-save, state versioning,
migration, and integrity checks. Designed for loops that run for hours
or days.

Usage::

    persistence = LoopPersistence(storage_dir="./loop_state")
    await persistence.save(loop_id="long-job", state=loop_state, iteration=500)

    # After crash recovery
    saved = await persistence.load_latest("long-job")
    if saved:
        engine = LoopEngine(...)
        result = await engine.run_from_checkpoint(step_fn, saved)
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import shutil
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

from .checkpoint import Checkpoint, CheckpointBackend, CheckpointManager, CheckpointMetadata

logger = logging.getLogger(__name__)


class PersistenceBackend(Enum):
    """Storage backend for loop persistence."""
    JSON = "json"
    SQLITE = "sqlite"
    AUTO = "auto"


class StateVersion(Enum):
    """State format versions for migration."""
    V1 = "v1"
    V2 = "v2"
    CURRENT = "v2"


@dataclass
class LoopSnapshot:
    """A complete snapshot of loop state for persistence."""
    snapshot_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    loop_id: str = ""
    iteration: int = 0
    state: Dict[str, Any] = field(default_factory=dict)
    engine_config: Dict[str, Any] = field(default_factory=dict)
    state_machine_state: str = "idle"
    state_machine_history: List[Dict[str, Any]] = field(default_factory=list)
    cost_tracker_snapshot: Dict[str, Any] = field(default_factory=dict)
    observer_summary: Dict[str, Any] = field(default_factory=dict)
    step_outcomes: List[Dict[str, Any]] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    checkpoints_created: int = 0
    version: str = StateVersion.CURRENT.value
    timestamp: datetime = field(default_factory=datetime.utcnow)
    checksum: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def compute_checksum(self) -> str:
        """Compute SHA-256 checksum of critical fields."""
        data = json.dumps({
            "loop_id": self.loop_id,
            "iteration": self.iteration,
            "state": self.state,
            "version": self.version,
        }, sort_keys=True, default=str)
        return hashlib.sha256(data.encode()).hexdigest()[:16]

    def validate_checksum(self) -> bool:
        """Validate the stored checksum matches."""
        return self.checksum == self.compute_checksum()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "snapshot_id": self.snapshot_id,
            "loop_id": self.loop_id,
            "iteration": self.iteration,
            "state": self.state,
            "engine_config": self.engine_config,
            "state_machine_state": self.state_machine_state,
            "state_machine_history": self.state_machine_history,
            "cost_tracker_snapshot": self.cost_tracker_snapshot,
            "observer_summary": self.observer_summary,
            "step_outcomes": self.step_outcomes,
            "errors": self.errors,
            "checkpoints_created": self.checkpoints_created,
            "version": self.version,
            "timestamp": self.timestamp.isoformat(),
            "checksum": self.checksum or self.compute_checksum(),
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> LoopSnapshot:
        ts = data.get("timestamp")
        if isinstance(ts, str):
            ts = datetime.fromisoformat(ts)
        elif ts is None:
            ts = datetime.utcnow()
        return cls(
            snapshot_id=data.get("snapshot_id", uuid.uuid4().hex[:16]),
            loop_id=data.get("loop_id", ""),
            iteration=data.get("iteration", 0),
            state=data.get("state", {}),
            engine_config=data.get("engine_config", {}),
            state_machine_state=data.get("state_machine_state", "idle"),
            state_machine_history=data.get("state_machine_history", []),
            cost_tracker_snapshot=data.get("cost_tracker_snapshot", {}),
            observer_summary=data.get("observer_summary", {}),
            step_outcomes=data.get("step_outcomes", []),
            errors=data.get("errors", []),
            checkpoints_created=data.get("checkpoints_created", 0),
            version=data.get("version", StateVersion.CURRENT.value),
            timestamp=ts,
            checksum=data.get("checksum", ""),
            metadata=data.get("metadata", {}),
        )


@dataclass
class PersistenceConfig:
    """Configuration for LoopPersistence."""
    storage_dir: str = "./loop_persistence"
    backend: PersistenceBackend = PersistenceBackend.AUTO
    auto_save_interval_seconds: float = 30.0
    max_snapshots_per_loop: int = 20
    enable_checksum: bool = True
    enable_compression: bool = False
    state_version: str = StateVersion.CURRENT.value


class PersistenceError(Exception):
    """Base exception for persistence operations."""
    pass


class SnapshotNotFoundError(PersistenceError):
    """Raised when a snapshot is not found."""
    pass


class SnapshotCorruptionError(PersistenceError):
    """Raised when a snapshot fails integrity check."""
    pass


class MigrationError(PersistenceError):
    """Raised when state migration fails."""
    pass


class LoopPersistence:
    """Manages persistent loop state for long-running loops.

    Provides auto-save, crash recovery, state versioning, and
    integrity validation. Integrates with the checkpoint system
    for durable state management.

    Usage::

        persistence = LoopPersistence(storage_dir="./state")

        # Save state
        await persistence.save(
            loop_id="long-job",
            iteration=500,
            state={"counter": 500, "results": [...]},
        )

        # Load latest state
        snapshot = await persistence.load_latest("long-job")
        if snapshot:
            print(f"Resuming from iteration {snapshot.iteration}")

        # Auto-save setup
        persistence.start_auto_save(loop_id="long-job", get_state_fn=get_state)
    """

    def __init__(self, config: Optional[PersistenceConfig] = None) -> None:
        self._config = config or PersistenceConfig()
        self._storage_dir = Path(self._config.storage_dir)
        self._storage_dir.mkdir(parents=True, exist_ok=True)

        self._index_file = self._storage_dir / "_index.json"
        self._index: Dict[str, Dict[str, Any]] = {}
        self._auto_save_tasks: Dict[str, asyncio.Task] = {}
        self._auto_save_running: bool = False
        self._callbacks: List[Callable[[LoopSnapshot], None]] = []
        self._async_callbacks: List[Callable[[LoopSnapshot], Any]] = []
        self._lock = threading.Lock()
        self._migration_registry: Dict[str, Callable[[Dict], Dict]] = {}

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

    def _snapshot_path(self, loop_id: str, snapshot_id: str) -> Path:
        loop_dir = self._storage_dir / loop_id
        loop_dir.mkdir(parents=True, exist_ok=True)
        return loop_dir / f"{snapshot_id}.json"

    async def save(
        self,
        loop_id: str,
        iteration: int,
        state: Dict[str, Any],
        engine_config: Optional[Dict[str, Any]] = None,
        state_machine_state: str = "idle",
        state_machine_history: Optional[List[Dict[str, Any]]] = None,
        cost_tracker_snapshot: Optional[Dict[str, Any]] = None,
        observer_summary: Optional[Dict[str, Any]] = None,
        step_outcomes: Optional[List[Dict[str, Any]]] = None,
        errors: Optional[List[str]] = None,
        checkpoints_created: int = 0,
        metadata: Optional[Dict[str, Any]] = None,
        parent_snapshot_id: Optional[str] = None,
    ) -> LoopSnapshot:
        """Save a complete loop state snapshot.

        Args:
            loop_id: Identifier for the loop.
            iteration: Current iteration number.
            state: The loop's working state.
            engine_config: Engine configuration snapshot.
            state_machine_state: Current state machine state.
            state_machine_history: State machine transition history.
            cost_tracker_snapshot: Cost tracker state.
            observer_summary: Observer summary data.
            step_outcomes: List of step outcome dicts.
            errors: List of error messages.
            checkpoints_created: Number of checkpoints created.
            metadata: Additional metadata.
            parent_snapshot_id: ID of the previous snapshot.

        Returns:
            The saved LoopSnapshot.
        """
        snapshot = LoopSnapshot(
            loop_id=loop_id,
            iteration=iteration,
            state=state,
            engine_config=engine_config or {},
            state_machine_state=state_machine_state,
            state_machine_history=state_machine_history or [],
            cost_tracker_snapshot=cost_tracker_snapshot or {},
            observer_summary=observer_summary or {},
            step_outcomes=step_outcomes or [],
            errors=errors or [],
            checkpoints_created=checkpoints_created,
            version=self._config.state_version,
            metadata=metadata or {},
        )

        if self._config.enable_checksum:
            snapshot.checksum = snapshot.compute_checksum()

        data = snapshot.to_dict()
        content = json.dumps(data, indent=2, default=str)

        with self._lock:
            path = self._snapshot_path(loop_id, snapshot.snapshot_id)
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(content)
            except OSError as e:
                raise PersistenceError(f"Failed to save snapshot: {e}")

            if loop_id not in self._index:
                self._index[loop_id] = {"snapshots": [], "latest": None}

            self._index[loop_id]["snapshots"].append({
                "snapshot_id": snapshot.snapshot_id,
                "iteration": iteration,
                "timestamp": snapshot.timestamp.isoformat(),
                "checksum": snapshot.checksum,
                "parent": parent_snapshot_id,
            })
            self._index[loop_id]["latest"] = snapshot.snapshot_id
            self._save_index()

        logger.info("Snapshot %s saved for loop %s (iter=%d, %.1fKB)",
                     snapshot.snapshot_id, loop_id, iteration,
                     len(content.encode()) / 1024)

        self._prune_old_snapshots(loop_id)

        for cb in self._callbacks:
            try:
                cb(snapshot)
            except Exception as e:
                logger.error("Save callback error: %s", e)
        for cb in self._async_callbacks:
            try:
                await cb(snapshot)
            except Exception as e:
                logger.error("Async save callback error: %s", e)

        return snapshot

    async def load(self, snapshot_id: str) -> LoopSnapshot:
        """Load a snapshot by ID.

        Args:
            snapshot_id: The snapshot identifier.

        Returns:
            The loaded LoopSnapshot.

        Raises:
            SnapshotNotFoundError: If not found.
            SnapshotCorruptionError: If integrity check fails.
        """
        snapshot_file = None
        for loop_dir in self._storage_dir.iterdir():
            if loop_dir.is_dir():
                candidate = loop_dir / f"{snapshot_id}.json"
                if candidate.exists():
                    snapshot_file = candidate
                    break

        if snapshot_file is None:
            raise SnapshotNotFoundError(f"Snapshot {snapshot_id} not found")

        try:
            with open(snapshot_file, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            raise SnapshotCorruptionError(f"Failed to read snapshot: {e}")

        snapshot = LoopSnapshot.from_dict(data)

        if self._config.enable_checksum and not snapshot.validate_checksum():
            raise SnapshotCorruptionError(
                f"Checksum mismatch for snapshot {snapshot_id}"
            )

        migrated = self._migrate_snapshot(snapshot)
        return migrated

    async def load_latest(self, loop_id: str) -> Optional[LoopSnapshot]:
        """Load the most recent snapshot for a loop.

        Args:
            loop_id: The loop identifier.

        Returns:
            The latest LoopSnapshot, or None if no snapshots exist.
        """
        with self._lock:
            loop_index = self._index.get(loop_id)
            if not loop_index or not loop_index.get("latest"):
                return None
            latest_id = loop_index["latest"]

        try:
            return await self.load(latest_id)
        except (SnapshotNotFoundError, SnapshotCorruptionError) as e:
            logger.warning("Failed to load latest snapshot for %s: %s", loop_id, e)
            return None

    async def load_iteration(self, loop_id: str, iteration: int) -> Optional[LoopSnapshot]:
        """Load the snapshot closest to (but not exceeding) the given iteration.

        Args:
            loop_id: The loop identifier.
            iteration: Target iteration.

        Returns:
            The closest LoopSnapshot, or None.
        """
        with self._lock:
            loop_index = self._index.get(loop_id)
            if not loop_index:
                return None

            candidates = [
                s for s in loop_index.get("snapshots", [])
                if s["iteration"] <= iteration
            ]
            if not candidates:
                return None

            best = max(candidates, key=lambda s: s["iteration"])

        try:
            return await self.load(best["snapshot_id"])
        except (SnapshotNotFoundError, SnapshotCorruptionError):
            return None

    async def load_all(self, loop_id: str) -> List[LoopSnapshot]:
        """Load all snapshots for a loop, ordered by iteration.

        Args:
            loop_id: The loop identifier.

        Returns:
            List of LoopSnapshots.
        """
        with self._lock:
            loop_index = self._index.get(loop_id)
            if not loop_index:
                return []

            snapshot_ids = [
                s["snapshot_id"]
                for s in sorted(
                    loop_index.get("snapshots", []),
                    key=lambda x: x["iteration"]
                )
            ]

        snapshots = []
        for sid in snapshot_ids:
            try:
                snapshots.append(await self.load(sid))
            except (SnapshotNotFoundError, SnapshotCorruptionError):
                continue
        return snapshots

    async def delete(self, snapshot_id: str) -> bool:
        """Delete a snapshot.

        Args:
            snapshot_id: The snapshot to delete.

        Returns:
            True if deleted, False if not found.
        """
        with self._lock:
            for loop_id, loop_index in self._index.items():
                snapshots = loop_index.get("snapshots", [])
                for s in snapshots:
                    if s["snapshot_id"] == snapshot_id:
                        snapshots.remove(s)
                        if loop_index.get("latest") == snapshot_id:
                            if snapshots:
                                loop_index["latest"] = snapshots[-1]["snapshot_id"]
                            else:
                                loop_index["latest"] = None
                        self._save_index()

                        path = self._storage_dir / loop_id / f"{snapshot_id}.json"
                        if path.exists():
                            path.unlink()
                        return True
        return False

    async def delete_loop(self, loop_id: str) -> int:
        """Delete all snapshots for a loop.

        Returns:
            Number of snapshots deleted.
        """
        count = 0
        with self._lock:
            loop_index = self._index.pop(loop_id, None)
            if loop_index:
                count = len(loop_index.get("snapshots", []))
                self._save_index()

        loop_dir = self._storage_dir / loop_id
        if loop_dir.exists():
            shutil.rmtree(loop_dir, ignore_errors=True)

        logger.info("Deleted %d snapshots for loop %s", count, loop_id)
        return count

    def list_loops(self) -> List[Dict[str, Any]]:
        """List all loops with snapshot counts."""
        result = []
        with self._lock:
            for loop_id, loop_index in self._index.items():
                snapshots = loop_index.get("snapshots", [])
                result.append({
                    "loop_id": loop_id,
                    "snapshot_count": len(snapshots),
                    "latest_id": loop_index.get("latest"),
                    "latest_iteration": snapshots[-1]["iteration"] if snapshots else 0,
                    "latest_timestamp": snapshots[-1]["timestamp"] if snapshots else None,
                })
        return result

    def list_snapshots(
        self,
        loop_id: str,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """List snapshots for a loop."""
        with self._lock:
            loop_index = self._index.get(loop_id, {})
            snapshots = loop_index.get("snapshots", [])
        return snapshots[-limit:]

    def _prune_old_snapshots(self, loop_id: str) -> None:
        """Remove old snapshots beyond the configured limit."""
        with self._lock:
            loop_index = self._index.get(loop_id)
            if not loop_index:
                return

            snapshots = loop_index.get("snapshots", [])
            if len(snapshots) <= self._config.max_snapshots_per_loop:
                return

            to_remove = snapshots[:len(snapshots) - self._config.max_snapshots_per_loop]
            for s in to_remove:
                path = self._storage_dir / loop_id / f"{s['snapshot_id']}.json"
                if path.exists():
                    path.unlink()
                snapshots.remove(s)

            if loop_index.get("latest") in [s["snapshot_id"] for s in to_remove]:
                if snapshots:
                    loop_index["latest"] = snapshots[-1]["snapshot_id"]

            self._save_index()
            logger.info("Pruned %d old snapshots for loop %s", len(to_remove), loop_id)

    def _migrate_snapshot(self, snapshot: LoopSnapshot) -> LoopSnapshot:
        """Migrate a snapshot to the current version if needed."""
        if snapshot.version == self._config.state_version:
            return snapshot

        migration_key = f"{snapshot.version}->{self._config.state_version}"
        migrator = self._migration_registry.get(migration_key)

        if migrator:
            try:
                data = snapshot.to_dict()
                migrated_data = migrator(data)
                snapshot = LoopSnapshot.from_dict(migrated_data)
                snapshot.version = self._config.state_version
                logger.info("Migrated snapshot %s from %s to %s",
                           snapshot.snapshot_id, snapshot.version,
                           self._config.state_version)
            except Exception as e:
                logger.error("Migration failed: %s", e)
                raise MigrationError(f"Failed to migrate snapshot: {e}")

        return snapshot

    def register_migration(
        self,
        from_version: str,
        to_version: str,
        migrator: Callable[[Dict[str, Any]], Dict[str, Any]],
    ) -> None:
        """Register a state migration function.

        Args:
            from_version: Source version string.
            to_version: Target version string.
            migrator: Function that transforms snapshot dict.
        """
        key = f"{from_version}->{to_version}"
        self._migration_registry[key] = migrator
        logger.info("Registered migration: %s", key)

    def on_save(self, callback: Callable[[LoopSnapshot], None]) -> None:
        """Register a sync callback for saves."""
        self._callbacks.append(callback)

    def on_save_async(self, callback: Callable[[LoopSnapshot], Any]) -> None:
        """Register an async callback for saves."""
        self._async_callbacks.append(callback)

    def start_auto_save(
        self,
        loop_id: str,
        get_state_fn: Callable[[], Dict[str, Any]],
        get_iteration_fn: Optional[Callable[[], int]] = None,
        interval_seconds: Optional[float] = None,
    ) -> None:
        """Start periodic auto-save for a loop.

        Args:
            loop_id: The loop to auto-save.
            get_state_fn: Callable returning the current state dict.
            get_iteration_fn: Callable returning the current iteration.
            interval_seconds: Override default interval.
        """
        interval = interval_seconds or self._config.auto_save_interval_seconds

        async def _auto_save_task() -> None:
            while self._auto_save_running:
                try:
                    state = get_state_fn()
                    iteration = get_iteration_fn() if get_iteration_fn else 0
                    await self.save(loop_id=loop_id, iteration=iteration, state=state)
                except Exception as e:
                    logger.error("Auto-save error for %s: %s", loop_id, e)
                await asyncio.sleep(interval)

        self._auto_save_running = True
        task = asyncio.ensure_future(_auto_save_task())
        self._auto_save_tasks[loop_id] = task
        logger.info("Auto-save started for %s (interval=%.1fs)", loop_id, interval)

    def stop_auto_save(self, loop_id: Optional[str] = None) -> None:
        """Stop auto-save for one or all loops."""
        if loop_id:
            task = self._auto_save_tasks.pop(loop_id, None)
            if task and not task.done():
                task.cancel()
            if not self._auto_save_tasks:
                self._auto_save_running = False
        else:
            for task in self._auto_save_tasks.values():
                if not task.done():
                    task.cancel()
            self._auto_save_tasks.clear()
            self._auto_save_running = False

    def get_statistics(self, loop_id: Optional[str] = None) -> Dict[str, Any]:
        """Get persistence statistics."""
        with self._lock:
            if loop_id:
                loop_index = self._index.get(loop_id, {})
                snapshots = loop_index.get("snapshots", [])
                return {
                    "loop_id": loop_id,
                    "snapshot_count": len(snapshots),
                    "latest_iteration": snapshots[-1]["iteration"] if snapshots else 0,
                    "total_size_bytes": self._get_loop_size(loop_id),
                }

            total_snapshots = sum(
                len(idx.get("snapshots", []))
                for idx in self._index.values()
            )
            return {
                "total_loops": len(self._index),
                "total_snapshots": total_snapshots,
                "total_size_bytes": self._get_total_size(),
                "auto_save_active": self._auto_save_running,
            }

    def _get_loop_size(self, loop_id: str) -> int:
        """Get total size of snapshots for a loop."""
        loop_dir = self._storage_dir / loop_id
        if not loop_dir.exists():
            return 0
        return sum(f.stat().st_size for f in loop_dir.glob("*.json"))

    def _get_total_size(self) -> int:
        """Get total size of all persistence data."""
        if not self._storage_dir.exists():
            return 0
        return sum(f.stat().st_size for f in self._storage_dir.rglob("*.json"))

    async def verify_integrity(self, loop_id: Optional[str] = None) -> Dict[str, Any]:
        """Verify integrity of stored snapshots.

        Returns:
            Dict with verification results.
        """
        loops = [loop_id] if loop_id else list(self._index.keys())
        results: Dict[str, Any] = {}

        for lid in loops:
            snapshots = await self.load_all(lid)
            valid = 0
            invalid = 0
            missing = 0

            with self._lock:
                expected = len(self._index.get(lid, {}).get("snapshots", []))

            for s in snapshots:
                if self._config.enable_checksum and not s.validate_checksum():
                    invalid += 1
                else:
                    valid += 1

            missing = expected - len(snapshots)
            results[lid] = {
                "total_expected": expected,
                "valid": valid,
                "invalid": invalid,
                "missing": missing,
            }

        return results

    async def export_loop(self, loop_id: str) -> str:
        """Export all snapshots for a loop as a JSON string."""
        snapshots = await self.load_all(loop_id)
        data = [s.to_dict() for s in snapshots]
        return json.dumps(data, indent=2, default=str)

    async def import_loop(self, json_str: str) -> int:
        """Import snapshots from a JSON string.

        Returns:
            Number of snapshots imported.
        """
        data = json.loads(json_str)
        count = 0
        for item in data:
            snapshot = LoopSnapshot.from_dict(item)
            with self._lock:
                path = self._snapshot_path(snapshot.loop_id, snapshot.snapshot_id)
                content = json.dumps(item, indent=2, default=str)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(content)

                if snapshot.loop_id not in self._index:
                    self._index[snapshot.loop_id] = {"snapshots": [], "latest": None}

                self._index[snapshot.loop_id]["snapshots"].append({
                    "snapshot_id": snapshot.snapshot_id,
                    "iteration": snapshot.iteration,
                    "timestamp": snapshot.timestamp.isoformat(),
                    "checksum": snapshot.checksum,
                })
                self._index[snapshot.loop_id]["latest"] = snapshot.snapshot_id
                self._save_index()
                count += 1

        logger.info("Imported %d snapshots", count)
        return count

    def clear(self) -> None:
        """Clear all persistence data."""
        with self._lock:
            self._index.clear()
            self._save_index()
        if self._storage_dir.exists():
            shutil.rmtree(self._storage_dir)
            self._storage_dir.mkdir(parents=True, exist_ok=True)
        logger.info("Persistence data cleared")
