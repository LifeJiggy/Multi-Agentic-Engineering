"""Task scheduling and prioritisation for the Multi-Agent Engineering System.

Provides :class:`TaskScheduler` (the concrete scheduler) and multiple
scheduling strategies.  The scheduler is dependency-aware, respects
resource constraints, and emits scheduling events for monitoring.
"""

from __future__ import annotations

import heapq
import logging
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Deque,
    Dict,
    FrozenSet,
    Iterator,
    List,
    Optional,
    Protocol,
    Set,
    Tuple,
    TypeAlias,
)

from .base import (
    DEFAULT_TASK_TIMEOUT,
    CriticalPath,
    DependencyGraph,
    GraphSnapshot,
    ParallelGroup,
    Task,
    TaskPriority,
    TaskStatus,
    _PriorityEntry,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Scheduling strategy interface
# ---------------------------------------------------------------------------


class SchedulingStrategy(Enum):
    FIFO = auto()
    PRIORITY = auto()
    DEADLINE = auto()
    ROUND_ROBIN = auto()
    SHORTEST_FIRST = auto()
    DEPENDENCY_AWARE = auto()


class SchedulePolicy(Protocol):
    """Defines how tasks are ordered for execution."""

    def order(self, tasks: List[Task]) -> List[Task]:
        """Return the tasks sorted by desired execution order."""
        ...


# ---------------------------------------------------------------------------
# Concrete policies
# ---------------------------------------------------------------------------


class FIFOPolicy:
    """First-in, first-out — tasks execute in creation order."""

    def order(self, tasks: List[Task]) -> List[Task]:
        return sorted(tasks, key=lambda t: t.created_at)


class PriorityPolicy:
    """Strict priority ordering — CRITICAL first, then HIGH, NORMAL, etc."""

    def order(self, tasks: List[Task]) -> List[Task]:
        return sorted(tasks, key=lambda t: (t.priority.value, t.created_at))


class DeadlinePolicy:
    """Earliest-deadline-first — tasks closest to their SLA fire first."""

    def order(self, tasks: List[Task]) -> List[Task]:
        def _deadline_key(t: Task) -> Tuple[int, datetime]:
            if t.sla_deadline:
                return (0, t.sla_deadline)
            return (1, t.created_at)
        return sorted(tasks, key=_deadline_key)


class RoundRobinPolicy:
    """Fair share across assignees — cycles through agents."""

    def __init__(self) -> None:
        self._counters: Dict[str, int] = defaultdict(int)

    def order(self, tasks: List[Task]) -> List[Task]:
        grouped: Dict[Optional[str], List[Task]] = defaultdict(list)
        for t in tasks:
            grouped[t.assigned_to].append(t)
        result: List[Task] = []
        agents = list(grouped.keys())
        for _ in range(len(tasks)):
            for agent in agents:
                if grouped[agent]:
                    result.append(grouped[agent].pop(0))
        return result


class ShortestFirstPolicy:
    """Estimate execution time from timeout; prefer shorter tasks first."""

    def order(self, tasks: List[Task]) -> List[Task]:
        return sorted(tasks, key=lambda t: (t.timeout_seconds, t.priority.value))


class DependencyAwarePolicy:
    """Topological + priority: unblock the most downstream tasks first."""

    def __init__(self) -> None:
        self._ready: List[Task] = []
        self._blocked: List[Task] = []

    def order(self, tasks: List[Task]) -> List[Task]:
        ready: List[Task] = []
        blocked: List[Task] = []
        completed_ids: Set[str] = set()
        for t in tasks:
            if t.status in (TaskStatus.COMPLETED, TaskStatus.CANCELLED):
                completed_ids.add(t.task_id)
        for t in tasks:
            if t.status in (TaskStatus.PENDING, TaskStatus.QUEUED):
                if t.dependencies.issubset(completed_ids):
                    ready.append(t)
                else:
                    blocked.append(t)
        ready.sort(key=lambda t: (t.priority.value, t.created_at))
        blocked.sort(key=lambda t: (t.priority.value, t.created_at))
        return ready + blocked


# ---------------------------------------------------------------------------
# Policy factory
# ---------------------------------------------------------------------------


def get_policy(strategy: SchedulingStrategy) -> SchedulePolicy:
    _map: Dict[SchedulingStrategy, type] = {
        SchedulingStrategy.FIFO: FIFOPolicy,
        SchedulingStrategy.PRIORITY: PriorityPolicy,
        SchedulingStrategy.DEADLINE: DeadlinePolicy,
        SchedulingStrategy.ROUND_ROBIN: RoundRobinPolicy,
        SchedulingStrategy.SHORTEST_FIRST: ShortestFirstPolicy,
        SchedulingStrategy.DEPENDENCY_AWARE: DependencyAwarePolicy,
    }
    cls = _map.get(strategy, PriorityPolicy)
    return cls()


# ---------------------------------------------------------------------------
# Resource pool
# ---------------------------------------------------------------------------


class ResourcePool:
    """Tracks available execution slots per resource type.

    A "resource" is an abstract label like ``"gpu"`` or ``"worker-cpu"``.
    Tasks declare their resource needs in ``task.metadata["resources"]`` as
    a ``Dict[str, int]`` mapping resource name to quantity consumed.
    """

    def __init__(self, capacities: Optional[Dict[str, int]] = None) -> None:
        self._capacities: Dict[str, int] = dict(capacities or {})
        self._allocated: Dict[str, int] = {k: 0 for k in self._capacities}
        self._lock = threading.Lock()

    @property
    def capacities(self) -> Dict[str, int]:
        with self._lock:
            return dict(self._capacities)

    def available(self, resource: str) -> int:
        with self._lock:
            cap = self._capacities.get(resource, 0)
            alloc = self._allocated.get(resource, 0)
            return cap - alloc

    def can_allocate(self, needs: Dict[str, int]) -> bool:
        with self._lock:
            for res, qty in needs.items():
                cap = self._capacities.get(res, 0)
                alloc = self._allocated.get(res, 0)
                if alloc + qty > cap:
                    return False
            return True

    def allocate(self, needs: Dict[str, int]) -> bool:
        with self._lock:
            if not self._can_allocate_locked(needs):
                return False
            for res, qty in needs.items():
                self._allocated[res] = self._allocated.get(res, 0) + qty
            return True

    def release(self, needs: Dict[str, int]) -> None:
        with self._lock:
            for res, qty in needs.items():
                self._allocated[res] = max(0, self._allocated.get(res, 0) - qty)

    def _can_allocate_locked(self, needs: Dict[str, int]) -> bool:
        for res, qty in needs.items():
            cap = self._capacities.get(res, 0)
            alloc = self._allocated.get(res, 0)
            if alloc + qty > cap:
                return False
        return True

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "capacities": dict(self._capacities),
                "allocated": dict(self._allocated),
                "available": {
                    k: self._capacities.get(k, 0) - self._allocated.get(k, 0)
                    for k in self._capacities
                },
            }


# ---------------------------------------------------------------------------
# Schedule event
# ---------------------------------------------------------------------------


class ScheduleEventType(Enum):
    ENQUEUED = "enqueued"
    DEQUEUED = "dequeued"
    BLOCKED = "blocked"
    UNBLOCKED = "unblocked"
    RESCHEDULED = "rescheduled"
    STRATEGY_CHANGED = "strategy_changed"
    RESOURCE_ALLOCATED = "resource_allocated"
    RESOURCE_RELEASED = "resource_released"


class ScheduleEvent:
    __slots__ = ("event_type", "task_id", "timestamp", "detail")

    def __init__(
        self,
        event_type: ScheduleEventType,
        task_id: str = "",
        detail: str = "",
    ) -> None:
        self.event_type = event_type
        self.task_id = task_id
        self.timestamp = datetime.now(timezone.utc)
        self.detail = detail

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_type": self.event_type.value,
            "task_id": self.task_id,
            "timestamp": self.timestamp.isoformat(),
            "detail": self.detail,
        }


# ---------------------------------------------------------------------------
# Main scheduler
# ---------------------------------------------------------------------------


class TaskScheduler:
    """Dependency-aware, priority-driven task scheduler.

    Manages a pool of tasks that are waiting to be scheduled, considers
    dependencies, resource constraints, and the active scheduling policy to
    decide which task should execute next.
    """

    def __init__(
        self,
        strategy: SchedulingStrategy = SchedulingStrategy.PRIORITY,
        resource_pool: Optional[ResourcePool] = None,
        max_concurrent: int = 8,
        on_schedule: Optional[Callable[[ScheduleEvent], None]] = None,
    ) -> None:
        self._strategy = strategy
        self._policy: SchedulePolicy = get_policy(strategy)
        self._resource_pool = resource_pool or ResourcePool()
        self._max_concurrent = max_concurrent
        self._on_schedule = on_schedule

        self._pending: Dict[str, Task] = {}
        self._running: Dict[str, Task] = {}
        self._completed_ids: Set[str] = set()
        self._blocked: Dict[str, Task] = {}
        self._dead_letter: Deque[Tuple[Task, str]] = deque(maxlen=500)

        self._event_log: List[ScheduleEvent] = []
        self._round_robin_index = 0
        self._lock = threading.Lock()
        self._scheduling_count: Dict[str, int] = defaultdict(int)

    # -- Configuration -----------------------------------------------------

    @property
    def strategy(self) -> SchedulingStrategy:
        return self._strategy

    def set_strategy(self, strategy: SchedulingStrategy) -> None:
        with self._lock:
            self._strategy = strategy
            self._policy = get_policy(strategy)
            self._emit(ScheduleEventType.STRATEGY_CHANGED, detail=strategy.name)

    @property
    def max_concurrent(self) -> int:
        return self._max_concurrent

    def set_max_concurrent(self, n: int) -> None:
        if n < 1:
            raise ValueError("max_concurrent must be >= 1")
        self._max_concurrent = n

    # -- Enqueue / dequeue -------------------------------------------------

    def enqueue(self, task: Task) -> None:
        """Add a task to the scheduling pool."""
        with self._lock:
            if task.task_id in self._running:
                logger.warning("Task %s already running; ignoring enqueue", task.task_id)
                return
            self._pending[task.task_id] = task
            self._emit(ScheduleEventType.ENQUEUED, task.task_id)
            logger.info("Enqueued task %s (%s)", task.task_id, task.name)

    def enqueue_many(self, tasks: List[Task]) -> int:
        """Bulk enqueue.  Returns number actually added."""
        count = 0
        for t in tasks:
            if t.task_id not in self._running:
                self.enqueue(t)
                count += 1
        return count

    def dequeue(self) -> Optional[Task]:
        """Pop the next ready task according to the active policy."""
        with self._lock:
            if len(self._running) >= self._max_concurrent:
                return None
            ready = self._get_ready_tasks()
            if not ready:
                return None
            ordered = self._policy.order(ready)
            task = ordered[0]
            deps_ok = all(d in self._completed_ids for d in task.dependencies)
            if not deps_ok:
                self._blocked[task.task_id] = self._pending.pop(task.task_id, task)
                self._emit(ScheduleEventType.BLOCKED, task.task_id)
                return None
            res_needs = task.metadata.get("resources", {})
            if res_needs and not self._resource_pool.can_allocate(res_needs):
                return None
            self._pending.pop(task.task_id, None)
            self._running[task.task_id] = task
            if res_needs:
                self._resource_pool.allocate(res_needs)
                self._emit(
                    ScheduleEventType.RESOURCE_ALLOCATED,
                    task.task_id, detail=str(res_needs),
                )
            self._scheduling_count[task.task_id] += 1
            self._emit(ScheduleEventType.DEQUEUED, task.task_id)
            return task

    def peek(self) -> Optional[Task]:
        """Look at the next task without dequeuing."""
        with self._lock:
            ready = self._get_ready_tasks()
            if not ready:
                return None
            ordered = self._policy.order(ready)
            return ordered[0] if ordered else None

    def mark_completed(self, task_id: str) -> None:
        """Notify the scheduler that a task has finished successfully."""
        with self._lock:
            task = self._running.pop(task_id, None)
            if task is None:
                return
            self._completed_ids.add(task_id)
            res_needs = task.metadata.get("resources", {})
            if res_needs:
                self._resource_pool.release(res_needs)
                self._emit(
                    ScheduleEventType.RESOURCE_RELEASED,
                    task_id, detail=str(res_needs),
                )
            self._unblock_dependents(task_id)

    def mark_failed(self, task_id: str, error: str = "") -> None:
        """Notify the scheduler that a task has failed (non-retryable)."""
        with self._lock:
            task = self._running.pop(task_id, None)
            if task is None:
                return
            res_needs = task.metadata.get("resources", {})
            if res_needs:
                self._resource_pool.release(res_needs)
            self._dead_letter.append((task, error))

    def remove(self, task_id: str) -> bool:
        """Remove a task from any queue."""
        with self._lock:
            for store in (self._pending, self._running, self._blocked):
                if task_id in store:
                    del store[task_id]
                    return True
            return False

    # -- Internals ---------------------------------------------------------

    def _get_ready_tasks(self) -> List[Task]:
        """Return pending tasks whose dependencies are satisfied."""
        ready: List[Task] = []
        for task in list(self._pending.values()):
            if task.task_id in self._blocked:
                continue
            deps_met = all(d in self._completed_ids for d in task.dependencies)
            if deps_met:
                ready.append(task)
            else:
                self._blocked[task.task_id] = task
        return ready

    def _unblock_dependents(self, completed_id: str) -> None:
        newly_ready: List[Task] = []
        for tid, task in list(self._blocked.items()):
            task.dependencies.discard(completed_id)
            if all(d in self._completed_ids for d in task.dependencies):
                self._blocked.pop(tid, None)
                self._pending[tid] = task
                newly_ready.append(task)
                self._emit(ScheduleEventType.UNBLOCKED, tid)
        return None

    # -- Status / queries --------------------------------------------------

    def size(self) -> int:
        with self._lock:
            return len(self._pending)

    def running_count(self) -> int:
        with self._lock:
            return len(self._running)

    def is_empty(self) -> bool:
        return self.size() == 0

    def has_capacity(self) -> bool:
        with self._lock:
            return len(self._running) < self._max_concurrent

    def pending_tasks(self) -> List[Task]:
        with self._lock:
            return list(self._pending.values())

    def running_tasks(self) -> List[Task]:
        with self._lock:
            return list(self._running.values())

    def blocked_tasks(self) -> List[Task]:
        with self._lock:
            return list(self._blocked.values())

    def dead_letter_tasks(self) -> List[Tuple[Task, str]]:
        with self._lock:
            return list(self._dead_letter)

    def completed_ids(self) -> FrozenSet[str]:
        with self._lock:
            return frozenset(self._completed_ids)

    def schedule_counts(self) -> Dict[str, int]:
        with self._lock:
            return dict(self._scheduling_count)

    # -- Resource info -----------------------------------------------------

    def resource_snapshot(self) -> Dict[str, Any]:
        return self._resource_pool.snapshot()

    # -- Graph snapshot ----------------------------------------------------

    def graph_snapshot(self) -> GraphSnapshot:
        """Build a :class:`GraphSnapshot` from the current scheduler state."""
        nodes: Dict[str, TaskStatus] = {}
        edges: List[Tuple[str, str]] = []
        for store, status in [
            (self._pending, TaskStatus.PENDING),
            (self._running, TaskStatus.RUNNING),
            (self._blocked, TaskStatus.BLOCKED),
        ]:
            for task in store.values():
                nodes[task.task_id] = status
                for dep in task.dependencies:
                    edges.append((task.task_id, dep))
        for tid in self._completed_ids:
            nodes[tid] = TaskStatus.COMPLETED
        return GraphSnapshot(
            nodes=nodes,
            edges=edges,
            has_cycle=False,
        )

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "strategy": self._strategy.name,
                "max_concurrent": self._max_concurrent,
                "pending": len(self._pending),
                "running": len(self._running),
                "blocked": len(self._blocked),
                "completed": len(self._completed_ids),
                "dead_letter": len(self._dead_letter),
                "resources": self._resource_pool.snapshot(),
            }

    # -- Events ------------------------------------------------------------

    def get_events(self, limit: int = 100) -> List[ScheduleEvent]:
        with self._lock:
            return list(self._event_log[-limit:])

    def _emit(
        self,
        event_type: ScheduleEventType,
        task_id: str = "",
        detail: str = "",
    ) -> None:
        event = ScheduleEvent(event_type, task_id, detail)
        self._event_log.append(event)
        if self._on_schedule:
            try:
                self._on_schedule(event)
            except Exception as exc:
                logger.warning("Schedule callback error: %s", exc)

    # -- Visualisation (ASCII) ---------------------------------------------

    def visualize(self, width: int = 80) -> str:
        """Return a plain-text representation of the scheduler state."""
        lines: List[str] = []
        sep = "-" * width
        lines.append(f"Scheduler [{self._strategy.name}]")
        lines.append(sep)
        lines.append(f"  Pending:  {len(self._pending):>4}")
        lines.append(f"  Running:  {len(self._running):>4} / {self._max_concurrent}")
        lines.append(f"  Blocked:  {len(self._blocked):>4}")
        lines.append(f"  Done:     {len(self._completed_ids):>4}")
        lines.append(sep)
        if self._running:
            lines.append("  RUNNING:")
            for tid, task in self._running.items():
                lines.append(f"    {task.name[:40]:<40} [{task.priority.name}]")
        if self._blocked:
            lines.append("  BLOCKED:")
            for tid, task in self._blocked.items():
                deps = ", ".join(task.dependencies - self._completed_ids)
                lines.append(f"    {task.name[:40]:<40} waiting_on={deps}")
        if self._pending:
            lines.append("  PENDING:")
            ordered = self._policy.order(list(self._pending.values()))
            for task in ordered[:10]:
                lines.append(f"    {task.name[:40]:<40} [{task.priority.name}]")
            if len(ordered) > 10:
                lines.append(f"    ... and {len(ordered) - 10} more")
        lines.append(sep)
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Scheduling loop (for long-running workers)
# ---------------------------------------------------------------------------


class SchedulingLoop:
    """Periodically dequeues ready tasks and invokes a callback.

    Intended to run inside a background thread or asyncio task.
    """

    def __init__(
        self,
        scheduler: TaskScheduler,
        callback: Callable[[Task], Any],
        interval_seconds: float = 1.0,
        auto_start: bool = False,
    ) -> None:
        self._scheduler = scheduler
        self._callback = callback
        self._interval = interval_seconds
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

        if auto_start:
            self.start()

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        logger.info("SchedulingLoop started (interval=%.2fs)", self._interval)

    def stop(self, timeout: float = 5.0) -> None:
        self._running = False
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        logger.info("SchedulingLoop stopped")

    def _run(self) -> None:
        while self._running:
            try:
                task = self._scheduler.dequeue()
                if task is not None:
                    try:
                        self._callback(task)
                    except Exception as exc:
                        logger.error(
                            "SchedulingLoop callback failed for %s: %s",
                            task.task_id, exc, exc_info=True,
                        )
                        self._scheduler.mark_failed(task.task_id, str(exc))
            except Exception as exc:
                logger.error("SchedulingLoop error: %s", exc, exc_info=True)
            self._stop_event.wait(timeout=self._interval)


__all__ = [
    "TaskScheduler",
    "SchedulingLoop",
    "ResourcePool",
    "ScheduleEvent",
    "ScheduleEventType",
    "SchedulingStrategy",
    "SchedulePolicy",
    "FIFOPolicy",
    "PriorityPolicy",
    "DeadlinePolicy",
    "RoundRobinPolicy",
    "ShortestFirstPolicy",
    "DependencyAwarePolicy",
    "get_policy",
]
