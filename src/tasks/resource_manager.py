"""Resource management for task execution.

Provides :class:`ResourceManager` for controlling concurrency, managing
resource pools, tracking utilization, and enforcing resource constraints
across task execution.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    List,
    Optional,
    Set,
    Tuple,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums & types
# ---------------------------------------------------------------------------


class ResourceStatus(Enum):
    AVAILABLE = "available"
    ALLOCATED = "allocated"
    EXHAUSTED = "exhausted"


class AllocationResult(Enum):
    GRANTED = "granted"
    DENIED = "denied"
    WAITING = "waiting"
    ERROR = "error"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class ResourceSpec:
    """Specification of a resource type and its capacity."""

    name: str
    capacity: int
    description: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "capacity": self.capacity,
            "description": self.description,
        }


@dataclass
class ResourceAllocation:
    """Record of a single resource allocation to a task."""

    allocation_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    task_id: str = ""
    resource_name: str = ""
    quantity: int = 0
    allocated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    released_at: Optional[datetime] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_active(self) -> bool:
        return self.released_at is None

    @property
    def duration_seconds(self) -> float:
        end = self.released_at or datetime.now(timezone.utc)
        return (end - self.allocated_at).total_seconds()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "allocation_id": self.allocation_id,
            "task_id": self.task_id,
            "resource_name": self.resource_name,
            "quantity": self.quantity,
            "allocated_at": self.allocated_at.isoformat(),
            "released_at": self.released_at.isoformat() if self.released_at else None,
            "is_active": self.is_active,
            "duration_seconds": round(self.duration_seconds, 2),
        }


@dataclass
class ResourcePoolSnapshot:
    """Point-in-time snapshot of a resource pool."""

    name: str
    capacity: int
    allocated: int
    available: int
    utilization_pct: float
    active_allocations: int
    pending_requests: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "capacity": self.capacity,
            "allocated": self.allocated,
            "available": self.available,
            "utilization_pct": round(self.utilization_pct, 2),
            "active_allocations": self.active_allocations,
            "pending_requests": self.pending_requests,
        }


@dataclass
class WaitRequest:
    """A pending request waiting for resources."""

    request_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    task_id: str = ""
    needs: Dict[str, int] = field(default_factory=dict)
    requested_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    priority: int = 2  # lower = higher priority
    callback: Optional[Callable[[bool], None]] = None

    @property
    def wait_seconds(self) -> float:
        return (datetime.now(timezone.utc) - self.requested_at).total_seconds()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "request_id": self.request_id,
            "task_id": self.task_id,
            "needs": self.needs,
            "requested_at": self.requested_at.isoformat(),
            "priority": self.priority,
            "wait_seconds": round(self.wait_seconds, 2),
        }


@dataclass
class UtilizationReport:
    """Aggregate utilization report across all resource pools."""

    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    pools: List[ResourcePoolSnapshot] = field(default_factory=list)
    total_allocations: int = 0
    total_releases: int = 0
    active_allocations: int = 0
    pending_requests: int = 0
    avg_utilization: float = 0.0
    peak_utilization: float = 0.0
    allocation_history: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp.isoformat(),
            "pools": [p.to_dict() for p in self.pools],
            "total_allocations": self.total_allocations,
            "total_releases": self.total_releases,
            "active_allocations": self.active_allocations,
            "pending_requests": self.pending_requests,
            "avg_utilization": round(self.avg_utilization, 2),
            "peak_utilization": round(self.peak_utilization, 2),
        }


# ---------------------------------------------------------------------------
# ResourcePool
# ---------------------------------------------------------------------------


class ResourcePool:
    """Thread-safe resource pool for a single resource type.

    Tracks capacity, current allocations, and pending wait requests.
    Supports blocking and non-blocking allocation with priority ordering.
    """

    def __init__(self, spec: ResourceSpec) -> None:
        self._spec = spec
        self._allocated: Dict[str, int] = {}  # task_id -> quantity
        self._allocations: List[ResourceAllocation] = []
        self._wait_queue: List[WaitRequest] = []
        self._total_allocations = 0
        self._total_releases = 0
        self._peak_allocated = 0
        self._lock = threading.RLock()

    @property
    def name(self) -> str:
        return self._spec.name

    @property
    def capacity(self) -> int:
        return self._spec.capacity

    @property
    def allocated(self) -> int:
        with self._lock:
            return sum(self._allocated.values())

    @property
    def available(self) -> int:
        return self._spec.capacity - self.allocated

    @property
    def utilization_pct(self) -> float:
        if self._spec.capacity == 0:
            return 0.0
        return self.allocated / self._spec.capacity * 100

    def can_allocate(self, quantity: int) -> bool:
        """Check if the requested quantity can be allocated."""
        with self._lock:
            return self.available >= quantity

    def allocate(
        self,
        task_id: str,
        quantity: int,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Optional[ResourceAllocation]:
        """Attempt to allocate resources. Returns None if insufficient."""
        if quantity <= 0:
            return None
        with self._lock:
            if self.available < quantity:
                return None
            self._allocated[task_id] = self._allocated.get(task_id, 0) + quantity
            allocation = ResourceAllocation(
                task_id=task_id,
                resource_name=self._spec.name,
                quantity=quantity,
                metadata=metadata or {},
            )
            self._allocations.append(allocation)
            self._total_allocations += 1
            current = self.allocated
            if current > self._peak_allocated:
                self._peak_allocated = current
            logger.debug(
                "Allocated %d %s to task %s (available: %d)",
                quantity, self._spec.name, task_id, self.available,
            )
            return allocation

    def release(
        self,
        task_id: str,
        quantity: Optional[int] = None,
    ) -> int:
        """Release resources held by a task. Returns quantity released."""
        with self._lock:
            held = self._allocated.get(task_id, 0)
            if held <= 0:
                return 0
            to_release = quantity if quantity is not None else held
            to_release = min(to_release, held)
            self._allocated[task_id] = held - to_release
            if self._allocated[task_id] <= 0:
                del self._allocated[task_id]
            for alloc in reversed(self._allocations):
                if alloc.task_id == task_id and alloc.is_active:
                    alloc.released_at = datetime.now(timezone.utc)
                    break
            self._total_releases += 1
            self._process_wait_queue()
            logger.debug(
                "Released %d %s from task %s (available: %d)",
                to_release, self._spec.name, task_id, self.available,
            )
            return to_release

    def add_wait_request(self, request: WaitRequest) -> None:
        """Add a request to the wait queue."""
        with self._lock:
            self._wait_queue.append(request)
            self._wait_queue.sort(key=lambda r: (r.priority, r.requested_at))

    def _process_wait_queue(self) -> None:
        """Fulfill pending requests if resources are available."""
        fulfilled: List[WaitRequest] = []
        for request in list(self._wait_queue):
            total_needed = sum(request.needs.values())
            if self.available >= total_needed:
                fulfilled.append(request)
        for request in fulfilled:
            self._wait_queue.remove(request)
            total = sum(request.needs.values())
            self.allocate(request.task_id, total)
            if request.callback:
                try:
                    request.callback(True)
                except Exception as exc:
                    logger.warning("Wait callback error: %s", exc)

    def active_allocations(self) -> List[ResourceAllocation]:
        with self._lock:
            return [a for a in self._allocations if a.is_active]

    def all_allocations(self, limit: int = 100) -> List[ResourceAllocation]:
        with self._lock:
            return list(self._allocations[-limit:])

    def snapshot(self) -> ResourcePoolSnapshot:
        with self._lock:
            return ResourcePoolSnapshot(
                name=self._spec.name,
                capacity=self._spec.capacity,
                allocated=self.allocated,
                available=self.available,
                utilization_pct=self.utilization_pct,
                active_allocations=len(self.active_allocations()),
                pending_requests=len(self._wait_queue),
            )

    def to_dict(self) -> Dict[str, Any]:
        snap = self.snapshot()
        return {
            **snap.to_dict(),
            "total_allocations": self._total_allocations,
            "total_releases": self._total_releases,
            "peak_allocated": self._peak_allocated,
        }


# ---------------------------------------------------------------------------
# ResourceManager
# ---------------------------------------------------------------------------


class ResourceManager:
    """Manages multiple resource pools and enforces resource constraints
    for task execution.

    Provides a unified interface for resource acquisition, release,
    utilization tracking, and wait-queue management across all resource
    types.

    Example::

        rm = ResourceManager()
        rm.add_pool(ResourceSpec(name="cpu", capacity=16))
        rm.add_pool(ResourceSpec(name="gpu", capacity=4))

        granted = rm.acquire("task-1", {"cpu": 4, "gpu": 1})
        if granted:
            # execute task...
            rm.release("task-1")

        report = rm.utilization_report()
    """

    def __init__(self) -> None:
        self._pools: Dict[str, ResourcePool] = {}
        self._task_allocations: Dict[str, Dict[str, int]] = defaultdict(dict)
        self._lock = threading.RLock()
        self._events: List[Dict[str, Any]] = []
        self._max_concurrent_tasks: Optional[int] = None

    # -- Configuration -----------------------------------------------------

    def add_pool(self, spec: ResourceSpec) -> ResourcePool:
        """Add a new resource pool."""
        with self._lock:
            if spec.name in self._pools:
                logger.warning("Pool '%s' already exists; updating capacity", spec.name)
                self._pools[spec.name]._spec = spec
                return self._pools[spec.name]
            pool = ResourcePool(spec)
            self._pools[spec.name] = pool
            logger.info("Added resource pool '%s' (capacity=%d)", spec.name, spec.capacity)
            return pool

    def remove_pool(self, name: str) -> bool:
        """Remove a resource pool."""
        with self._lock:
            pool = self._pools.pop(name, None)
            if pool is None:
                return False
            logger.info("Removed resource pool '%s'", name)
            return True

    def get_pool(self, name: str) -> Optional[ResourcePool]:
        with self._lock:
            return self._pools.get(name)

    def list_pools(self) -> List[str]:
        with self._lock:
            return list(self._pools.keys())

    def set_max_concurrent(self, max_tasks: int) -> None:
        """Set a global concurrency limit across all tasks."""
        self._max_concurrent_tasks = max_tasks
        logger.info("Global max concurrent tasks set to %d", max_tasks)

    # -- Resource acquisition ----------------------------------------------

    def acquire(
        self,
        task_id: str,
        needs: Dict[str, int],
        wait: bool = False,
        timeout_seconds: float = 30.0,
        priority: int = 2,
    ) -> bool:
        """Attempt to acquire resources for a task.

        Args:
            task_id: The task requesting resources.
            needs: Mapping of resource_name -> quantity needed.
            wait: If True, block until resources are available or timeout.
            timeout_seconds: Maximum seconds to wait.
            priority: Wait-queue priority (lower = higher priority).

        Returns:
            True if resources were successfully allocated.
        """
        if not needs:
            return True

        if self._max_concurrent_tasks is not None:
            running = self._count_running_tasks()
            if running >= self._max_concurrent_tasks:
                if not wait:
                    return False
                return self._wait_for_slot(task_id, timeout_seconds)

        with self._lock:
            for res_name, qty in needs.items():
                pool = self._pools.get(res_name)
                if pool is None:
                    logger.warning("Unknown resource '%s'", res_name)
                    return False
                if not pool.can_allocate(qty):
                    if not wait:
                        return False
                    return self._wait_for_resources(
                        task_id, needs, timeout_seconds, priority
                    )

        with self._lock:
            for res_name, qty in needs.items():
                pool = self._pools[res_name]
                alloc = pool.allocate(task_id, qty)
                if alloc is None:
                    self._rollback_allocations(task_id, needs, res_name)
                    return False
            self._task_allocations[task_id].update(needs)

        self._emit_event("acquired", task_id, needs)
        return True

    def release(self, task_id: str) -> Dict[str, int]:
        """Release all resources held by a task.

        Returns:
            Mapping of resource_name -> quantity released.
        """
        with self._lock:
            held = self._task_allocations.pop(task_id, {})

        released: Dict[str, int] = {}
        for res_name, qty in held.items():
            pool = self._pools.get(res_name)
            if pool:
                r = pool.release(task_id, qty)
                released[res_name] = r

        self._emit_event("released", task_id, released)
        return released

    def release_partial(
        self,
        task_id: str,
        resources: Dict[str, int],
    ) -> Dict[str, int]:
        """Release specific resources held by a task."""
        with self._lock:
            held = self._task_allocations.get(task_id, {})

        released: Dict[str, int] = {}
        for res_name, qty in resources.items():
            pool = self._pools.get(res_name)
            if pool:
                r = pool.release(task_id, qty)
                released[res_name] = r
                if res_name in held:
                    held[res_name] = max(0, held[res_name] - qty)
                    if held[res_name] <= 0:
                        del held[res_name]

        return released

    # -- Queries -----------------------------------------------------------

    def can_acquire(self, needs: Dict[str, int]) -> bool:
        """Check if resources can be acquired without actually allocating."""
        with self._lock:
            for res_name, qty in needs.items():
                pool = self._pools.get(res_name)
                if pool is None:
                    return False
                if not pool.can_allocate(qty):
                    return False
        return True

    def available(self) -> Dict[str, int]:
        """Return available resources across all pools."""
        with self._lock:
            return {
                name: pool.available
                for name, pool in self._pools.items()
            }

    def allocated(self, task_id: Optional[str] = None) -> Dict[str, int]:
        """Return allocated resources, optionally filtered by task."""
        with self._lock:
            if task_id:
                return dict(self._task_allocations.get(task_id, {}))
            total: Dict[str, int] = defaultdict(int)
            for allocs in self._task_allocations.values():
                for res, qty in allocs.items():
                    total[res] += qty
            return dict(total)

    def task_resources(self, task_id: str) -> Dict[str, int]:
        """Return resources held by a specific task."""
        with self._lock:
            return dict(self._task_allocations.get(task_id, {}))

    def waiting_tasks(self) -> List[str]:
        """Return task ids that are waiting for resources."""
        waiting: List[str] = []
        for pool in self._pools.values():
            for req in pool._wait_queue:
                if req.task_id not in waiting:
                    waiting.append(req.task_id)
        return waiting

    def _count_running_tasks(self) -> int:
        with self._lock:
            return len(self._task_allocations)

    # -- Utilization -------------------------------------------------------

    def utilization(self) -> Dict[str, float]:
        """Return utilization percentage for each pool."""
        with self._lock:
            return {
                name: pool.utilization_pct
                for name, pool in self._pools.items()
            }

    def utilization_report(self) -> UtilizationReport:
        """Generate a comprehensive utilization report."""
        report = UtilizationReport()
        with self._lock:
            snapshots = []
            total_alloc = 0
            total_release = 0
            total_active = 0
            total_pending = 0

            for pool in self._pools.values():
                snap = pool.snapshot()
                snapshots.append(snap)
                total_alloc += pool._total_allocations
                total_release += pool._total_releases
                total_active += snap.active_allocations
                total_pending += snap.pending_requests

            report.pools = snapshots
            report.total_allocations = total_alloc
            report.total_releases = total_release
            report.active_allocations = total_active
            report.pending_requests = total_pending

            if snapshots:
                report.avg_utilization = sum(
                    s.utilization_pct for s in snapshots
                ) / len(snapshots)
                report.peak_utilization = max(
                    s.utilization_pct for s in snapshots
                )

        return report

    # -- Wait management ---------------------------------------------------

    def _wait_for_resources(
        self,
        task_id: str,
        needs: Dict[str, int],
        timeout: float,
        priority: int,
    ) -> bool:
        """Block until resources are available or timeout."""
        result_holder: List[bool] = [False]
        done_event = threading.Event()

        def on_available(success: bool) -> None:
            result_holder[0] = success
            done_event.set()

        request = WaitRequest(
            task_id=task_id,
            needs=dict(needs),
            priority=priority,
            callback=on_available,
        )

        with self._lock:
            for res_name, qty in needs.items():
                pool = self._pools.get(res_name)
                if pool:
                    pool.add_wait_request(request)

        success = done_event.wait(timeout=timeout)
        if not success:
            with self._lock:
                for pool in self._pools.values():
                    pool._wait_queue = [
                        r for r in pool._wait_queue
                        if r.request_id != request.request_id
                    ]
            return False
        return result_holder[0]

    def _wait_for_slot(
        self,
        task_id: str,
        timeout: float,
    ) -> bool:
        """Wait until a concurrency slot is available."""
        start = time.monotonic()
        while time.monotonic() - start < timeout:
            with self._lock:
                running = len(self._task_allocations)
                if self._max_concurrent_tasks is None or running < self._max_concurrent_tasks:
                    return True
            time.sleep(0.05)
        return False

    def _rollback_allocations(
        self,
        task_id: str,
        needs: Dict[str, int],
        failed_resource: str,
    ) -> None:
        """Rollback partially allocated resources on failure."""
        for res_name, qty in needs.items():
            if res_name == failed_resource:
                break
            pool = self._pools.get(res_name)
            if pool:
                pool.release(task_id, qty)
        self._task_allocations.pop(task_id, None)

    # -- Events ------------------------------------------------------------

    def _emit_event(
        self,
        event_type: str,
        task_id: str,
        detail: Any,
    ) -> None:
        event = {
            "event_type": event_type,
            "task_id": task_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "detail": detail,
        }
        with self._lock:
            self._events.append(event)

    def get_events(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._events[-limit:])

    # -- Snapshot ----------------------------------------------------------

    def snapshot(self) -> Dict[str, Any]:
        """Serialise full manager state."""
        with self._lock:
            return {
                "pools": {name: pool.to_dict() for name, pool in self._pools.items()},
                "task_allocations": {
                    tid: dict(allocs)
                    for tid, allocs in self._task_allocations.items()
                },
                "max_concurrent": self._max_concurrent_tasks,
                "total_events": len(self._events),
            }

    def clear(self) -> None:
        """Release all allocations and clear state."""
        with self._lock:
            for pool in self._pools.values():
                with pool._lock:
                    pool._allocated.clear()
                    pool._wait_queue.clear()
            self._task_allocations.clear()
            self._events.clear()


__all__ = [
    "ResourceManager",
    "ResourcePool",
    "ResourceSpec",
    "ResourceAllocation",
    "ResourcePoolSnapshot",
    "ResourceStatus",
    "AllocationResult",
    "WaitRequest",
    "UtilizationReport",
]
