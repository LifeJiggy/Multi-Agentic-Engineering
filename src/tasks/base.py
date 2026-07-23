"""Base task types and interfaces for the task management subsystem.

Defines the core data structures used across the entire tasks module:
Task, TaskResult, TaskStatus, TaskPriority, dependency graph types,
and protocol interfaces that concrete implementations must satisfy.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import time
import uuid
from collections import deque
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum, IntEnum
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    Iterator,
    List,
    Optional,
    Protocol,
    Sequence,
    Set,
    Tuple,
    TypeAlias,
    Union,
    runtime_checkable,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class TaskStatus(Enum):
    """Lifecycle states for a task instance.

    Valid transitions::

        PENDING   -> QUEUED, CANCELLED, BLOCKED
        QUEUED    -> RUNNING, CANCELLED, BLOCKED
        RUNNING   -> PAUSED, COMPLETED, FAILED, CANCELLED
        PAUSED    -> RUNNING, CANCELLED, BLOCKED
        BLOCKED   -> QUEUED, CANCELLED
        COMPLETED -> (terminal)
        FAILED    -> (terminal)
        CANCELLED -> (terminal)
    """

    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    BLOCKED = "blocked"

    def is_terminal(self) -> bool:
        return self in _TERMINAL_STATES

    def can_transition_to(self, target: "TaskStatus") -> bool:
        return target in _VALID_TRANSITIONS.get(self, frozenset())


_TERMINAL_STATES: FrozenSet[TaskStatus] = frozenset({
    TaskStatus.COMPLETED,
    TaskStatus.FAILED,
    TaskStatus.CANCELLED,
})

_VALID_TRANSITIONS: Dict[TaskStatus, FrozenSet[TaskStatus]] = {
    TaskStatus.PENDING: frozenset({
        TaskStatus.QUEUED, TaskStatus.CANCELLED, TaskStatus.BLOCKED,
    }),
    TaskStatus.QUEUED: frozenset({
        TaskStatus.RUNNING, TaskStatus.CANCELLED, TaskStatus.BLOCKED,
    }),
    TaskStatus.RUNNING: frozenset({
        TaskStatus.PAUSED, TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED,
    }),
    TaskStatus.PAUSED: frozenset({
        TaskStatus.RUNNING, TaskStatus.CANCELLED, TaskStatus.BLOCKED,
    }),
    TaskStatus.BLOCKED: frozenset({
        TaskStatus.QUEUED, TaskStatus.CANCELLED,
    }),
}


class TaskPriority(IntEnum):
    """Numeric task priority — lower value means higher priority.

    Using IntEnum lets us sort directly without a custom comparator.
    """

    CRITICAL = 0
    HIGH = 1
    NORMAL = 2
    LOW = 3
    BACKGROUND = 4


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class TaskResult:
    """Outcome produced by a completed (or failed) task.

    Attributes:
        success: Whether the task finished without error.
        data: Arbitrary structured output produced by the task.
        error: Error message when ``success`` is ``False``.
        metrics: Numeric metrics collected during execution.
        artifacts: Paths or references to produced artefacts.
        duration_seconds: Wall-clock seconds the execution consumed.
        token_usage: Token consumption summary if applicable.
    """

    success: bool = True
    data: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    metrics: Dict[str, float] = field(default_factory=dict)
    artifacts: List[str] = field(default_factory=list)
    duration_seconds: float = 0.0
    token_usage: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "data": self.data,
            "error": self.error,
            "metrics": self.metrics,
            "artifacts": self.artifacts,
            "duration_seconds": self.duration_seconds,
            "token_usage": self.token_usage,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TaskResult":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class Task:
    """Core task entity.

    A task represents a discrete unit of work within the multi-agent system.
    Tasks have lifecycle states, priorities, dependencies on other tasks, and
    optional assignment to a specific agent or worker.

    Attributes:
        task_id: Globally unique identifier.
        name: Human-readable short name.
        description: Longer description of what the task does.
        status: Current lifecycle state.
        priority: Scheduling priority.
        dependencies: Set of task_ids that must complete before this task can run.
        assigned_to: Agent or worker id that owns execution.
        created_at: UTC timestamp of creation.
        updated_at: UTC timestamp of last state change.
        started_at: UTC timestamp when the task entered RUNNING.
        completed_at: UTC timestamp when the task reached a terminal state.
        result: Outcome after completion or failure.
        error: Latest error message if any.
        retry_count: How many times execution has been attempted.
        max_retries: Maximum allowed retries before declaring failure.
        timeout_seconds: Per-attempt wall-clock limit.
        tags: Freeform labels for filtering.
        metadata: Arbitrary extra data.
        group_id: Optional grouping for batch operations.
        parent_task_id: Optional parent for sub-task hierarchies.
        sla_deadline: Optional deadline by which the task must complete.
    """

    task_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    description: str = ""
    status: TaskStatus = TaskStatus.PENDING
    priority: TaskPriority = TaskPriority.NORMAL
    dependencies: Set[str] = field(default_factory=set)
    assigned_to: Optional[str] = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    result: Optional[TaskResult] = None
    error: Optional[str] = None
    retry_count: int = 0
    max_retries: int = 3
    timeout_seconds: float = 300.0
    tags: Set[str] = field(default_factory=set)
    metadata: Dict[str, Any] = field(default_factory=dict)
    group_id: Optional[str] = None
    parent_task_id: Optional[str] = None
    sla_deadline: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        """Serialise to a plain dictionary (JSON-safe with ``default=str``)."""
        d = asdict(self)
        d["status"] = self.status.value
        d["priority"] = self.priority.value
        d["created_at"] = self.created_at.isoformat()
        d["updated_at"] = self.updated_at.isoformat()
        d["started_at"] = self.started_at.isoformat() if self.started_at else None
        d["completed_at"] = self.completed_at.isoformat() if self.completed_at else None
        d["sla_deadline"] = self.sla_deadline.isoformat() if self.sla_deadline else None
        d["dependencies"] = sorted(self.dependencies)
        d["tags"] = sorted(self.tags)
        if self.result is not None:
            d["result"] = self.result.to_dict()
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Task":
        """Deserialise from a plain dictionary."""
        d = dict(data)
        d["status"] = TaskStatus(d["status"])
        d["priority"] = TaskPriority(d["priority"])
        d["created_at"] = datetime.fromisoformat(d["created_at"])
        d["updated_at"] = datetime.fromisoformat(d["updated_at"])
        d["started_at"] = (
            datetime.fromisoformat(d["started_at"]) if d.get("started_at") else None
        )
        d["completed_at"] = (
            datetime.fromisoformat(d["completed_at"]) if d.get("completed_at") else None
        )
        d["sla_deadline"] = (
            datetime.fromisoformat(d["sla_deadline"]) if d.get("sla_deadline") else None
        )
        d["dependencies"] = set(d.get("dependencies", []))
        d["tags"] = set(d.get("tags", []))
        if d.get("result") is not None:
            d["result"] = TaskResult.from_dict(d["result"])
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in d.items() if k in known})

    def fingerprint(self) -> str:
        """Deterministic hash of the task for change detection."""
        raw = json.dumps(self.to_dict(), sort_keys=True, default=str)
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def is_terminal(self) -> bool:
        return self.status.is_terminal()

    def can_transition_to(self, target: TaskStatus) -> bool:
        return self.status.can_transition_to(target)

    def elapsed_seconds(self) -> Optional[float]:
        """Wall-clock time since the task started running, or total duration if completed."""
        if self.started_at is None:
            return None
        end = self.completed_at or datetime.now(timezone.utc)
        return (end - self.started_at).total_seconds()

    def __repr__(self) -> str:
        return (
            f"Task(id={self.task_id!r}, name={self.name!r}, "
            f"status={self.status.value}, priority={self.priority.name})"
        )


# ---------------------------------------------------------------------------
# Dependency-graph types
# ---------------------------------------------------------------------------

# Adjacency list: task_id -> set of dependency ids
DependencyGraph: TypeAlias = Dict[str, Set[str]]

# Edge representation
DependencyEdge: TypeAlias = Tuple[str, str]  # (task_id, dependency_id)

# Topological order
ExecutionOrder: TypeAlias = List[str]

# Parallel group: tasks that can run concurrently
ParallelGroup: TypeAlias = List[Set[str]]

# Critical path: ordered list of task ids on the longest path
CriticalPath: TypeAlias = List[str]


@dataclass
class GraphSnapshot:
    """Point-in-time snapshot of a dependency graph with computed properties.

    Useful for visualisation, debugging, and scheduling decisions.
    """

    nodes: Dict[str, TaskStatus] = field(default_factory=dict)
    edges: List[DependencyEdge] = field(default_factory=list)
    topological_order: ExecutionOrder = field(default_factory=list)
    parallel_groups: ParallelGroup = field(default_factory=list)
    critical_path: CriticalPath = field(default_factory=list)
    has_cycle: bool = False
    cycle_nodes: Set[str] = field(default_factory=set)
    computed_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "nodes": {k: v.value for k, v in self.nodes.items()},
            "edges": self.edges,
            "topological_order": self.topological_order,
            "parallel_groups": [sorted(g) for g in self.parallel_groups],
            "critical_path": self.critical_path,
            "has_cycle": self.has_cycle,
            "cycle_nodes": sorted(self.cycle_nodes),
            "computed_at": self.computed_at.isoformat(),
        }


# ---------------------------------------------------------------------------
# Protocol interfaces
# ---------------------------------------------------------------------------


@runtime_checkable
class TaskStore(Protocol):
    """Persistence backend for tasks."""

    async def save(self, task: Task) -> None:
        """Persist a task (insert or update)."""
        ...

    async def get(self, task_id: str) -> Optional[Task]:
        """Retrieve a task by id."""
        ...

    async def delete(self, task_id: str) -> bool:
        """Delete a task. Returns True if it existed."""
        ...

    async def list_all(self) -> List[Task]:
        """Return every stored task."""
        ...

    async def list_by_status(self, status: TaskStatus) -> List[Task]:
        """Return tasks with the given status."""
        ...

    async def list_by_assignee(self, assignee: str) -> List[Task]:
        """Return tasks assigned to the given worker."""
        ...

    async def list_by_group(self, group_id: str) -> List[Task]:
        """Return tasks belonging to a group."""
        ...

    async def count(self) -> int:
        """Total number of stored tasks."""
        ...

    async def clear(self) -> int:
        """Remove all tasks. Returns number removed."""
        ...


@runtime_checkable
class TaskListener(Protocol):
    """Observer notified on task state changes."""

    def on_task_created(self, task: Task) -> None:
        ...

    def on_task_state_changed(
        self, task: Task, old_status: TaskStatus, new_status: TaskStatus
    ) -> None:
        ...

    def on_task_completed(self, task: Task, result: TaskResult) -> None:
        ...

    def on_task_failed(self, task: Task, error: str) -> None:
        ...

    def on_task_cancelled(self, task: Task) -> None:
        ...


@runtime_checkable
class TaskScheduler(Protocol):
    """Scheduler that decides execution order."""

    def enqueue(self, task: Task) -> None:
        """Add a task to the scheduling pool."""
        ...

    def dequeue(self) -> Optional[Task]:
        """Pop the next task to execute (highest priority, ready dependencies)."""
        ...

    def peek(self) -> Optional[Task]:
        """Look at the next task without removing it."""
        ...

    def size(self) -> int:
        """Number of tasks awaiting scheduling."""
        ...

    def is_empty(self) -> bool:
        ...


@runtime_checkable
class TaskExecutor(Protocol):
    """Callable that performs the actual work of a task."""

    async def execute(self, task: Task) -> TaskResult:
        """Run the task and return its result."""
        ...

    def can_execute(self, task: Task) -> bool:
        """Check if this executor is capable of running the given task."""
        ...


# ---------------------------------------------------------------------------
# Builder helpers
# ---------------------------------------------------------------------------


def create_task(
    name: str,
    *,
    description: str = "",
    priority: TaskPriority = TaskPriority.NORMAL,
    dependencies: Optional[Set[str]] = None,
    assigned_to: Optional[str] = None,
    timeout_seconds: float = 300.0,
    max_retries: int = 3,
    tags: Optional[Set[str]] = None,
    metadata: Optional[Dict[str, Any]] = None,
    group_id: Optional[str] = None,
    parent_task_id: Optional[str] = None,
    sla_deadline: Optional[datetime] = None,
) -> Task:
    """Convenience factory that builds a :class:`Task` with sane defaults."""
    return Task(
        name=name,
        description=description,
        priority=priority,
        dependencies=dependencies or set(),
        assigned_to=assigned_to,
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
        tags=tags or set(),
        metadata=metadata or {},
        group_id=group_id,
        parent_task_id=parent_task_id,
        sla_deadline=sla_deadline,
    )


def clone_task(task: Task) -> Task:
    """Return a deep copy of a task with a fresh id and PENDING status."""
    cloned = copy.deepcopy(task)
    cloned.task_id = str(uuid.uuid4())
    cloned.status = TaskStatus.PENDING
    cloned.created_at = datetime.now(timezone.utc)
    cloned.updated_at = datetime.now(timezone.utc)
    cloned.started_at = None
    cloned.completed_at = None
    cloned.result = None
    cloned.error = None
    cloned.retry_count = 0
    return cloned


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


class TaskValidationError(Exception):
    """Raised when a task fails structural or transition validation."""


def validate_task(task: Task) -> List[str]:
    """Return a list of validation error strings (empty = valid)."""
    errors: List[str] = []
    if not task.name and not task.description:
        errors.append("Task must have a name or description")
    if task.max_retries < 0:
        errors.append("max_retries must be >= 0")
    if task.timeout_seconds <= 0:
        errors.append("timeout_seconds must be > 0")
    if task.task_id in task.dependencies:
        errors.append(f"Task {task.task_id} cannot depend on itself")
    if task.task_id == task.parent_task_id:
        errors.append(f"Task {task.task_id} cannot be its own parent")
    return errors


def validate_transition(task: Task, new_status: TaskStatus) -> None:
    """Raise :class:`TaskValidationError` if the transition is invalid."""
    if not task.can_transition_to(new_status):
        raise TaskValidationError(
            f"Cannot transition task {task.task_id!r} "
            f"from {task.status.value!r} to {new_status.value!r}"
        )


# ---------------------------------------------------------------------------
# Event types
# ---------------------------------------------------------------------------


class TaskEventType(Enum):
    CREATED = "created"
    QUEUED = "queued"
    STARTED = "started"
    PAUSED = "paused"
    RESUMED = "resumed"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    RETRYING = "retrying"
    ASSIGNED = "assigned"
    UNASSIGNED = "unassigned"
    DEPENDENCY_ADDED = "dependency_added"
    DEPENDENCY_REMOVED = "dependency_removed"
    PRIORITY_CHANGED = "priority_changed"
    PROGRESS_UPDATED = "progress_updated"
    SLA_WARNING = "sla_warning"
    SLA_BREACHED = "sla_breached"


@dataclass
class TaskEvent:
    """Immutable record of a task lifecycle event."""

    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    task_id: str = ""
    event_type: TaskEventType = TaskEventType.CREATED
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    old_value: Optional[str] = None
    new_value: Optional[str] = None
    actor: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "task_id": self.task_id,
            "event_type": self.event_type.value,
            "timestamp": self.timestamp.isoformat(),
            "old_value": self.old_value,
            "new_value": self.new_value,
            "actor": self.actor,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TaskEvent":
        d = dict(data)
        d["event_type"] = TaskEventType(d["event_type"])
        d["timestamp"] = datetime.fromisoformat(d["timestamp"])
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in d.items() if k in known})


# ---------------------------------------------------------------------------
# Batch / group types
# ---------------------------------------------------------------------------


@dataclass
class TaskBatch:
    """Collection of tasks that share a common group id and lifecycle."""

    batch_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    group_id: str = ""
    task_ids: List[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "group_id": self.group_id,
            "task_ids": self.task_ids,
            "created_at": self.created_at.isoformat(),
            "metadata": self.metadata,
        }


@dataclass
class TaskSummary:
    """Lightweight summary view of a task for dashboards and reports."""

    task_id: str = ""
    name: str = ""
    status: TaskStatus = TaskStatus.PENDING
    priority: TaskPriority = TaskPriority.NORMAL
    assigned_to: Optional[str] = None
    progress_pct: float = 0.0
    elapsed_seconds: Optional[float] = None
    sla_remaining_seconds: Optional[float] = None
    retry_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "name": self.name,
            "status": self.status.value,
            "priority": self.priority.name,
            "assigned_to": self.assigned_to,
            "progress_pct": self.progress_pct,
            "elapsed_seconds": self.elapsed_seconds,
            "sla_remaining_seconds": self.sla_remaining_seconds,
            "retry_count": self.retry_count,
        }

    @classmethod
    def from_task(cls, task: Task, progress_pct: float = 0.0) -> "TaskSummary":
        sla_remaining: Optional[float] = None
        if task.sla_deadline:
            sla_remaining = max(
                0.0,
                (task.sla_deadline - datetime.now(timezone.utc)).total_seconds(),
            )
        return cls(
            task_id=task.task_id,
            name=task.name,
            status=task.status,
            priority=task.priority,
            assigned_to=task.assigned_to,
            progress_pct=progress_pct,
            elapsed_seconds=task.elapsed_seconds(),
            sla_remaining_seconds=sla_remaining,
            retry_count=task.retry_count,
        )


# ---------------------------------------------------------------------------
# Priority queue helpers (used by scheduler)
# ---------------------------------------------------------------------------


class _PriorityEntry:
    """Comparable wrapper so tasks sort correctly in a heap."""

    __slots__ = ("priority", "created_at", "task")

    def __init__(self, task: Task) -> None:
        self.priority = task.priority.value
        self.created_at = task.created_at
        self.task = task

    def __lt__(self, other: "_PriorityEntry") -> bool:
        if self.priority != other.priority:
            return self.priority < other.priority
        return self.created_at < other.created_at

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, _PriorityEntry):
            return NotImplemented
        return self.task.task_id == other.task.task_id


class PriorityDeque:
    """Double-ended priority queue backed by a sorted list.

    O(log n) insert, O(1) peek, O(n) arbitrary removal — fine for the
    task counts we expect (hundreds, not millions).
    """

    def __init__(self) -> None:
        self._heap: List[_PriorityEntry] = []
        self._index: Dict[str, _PriorityEntry] = {}

    def push(self, task: Task) -> None:
        entry = _PriorityEntry(task)
        self._heap.append(entry)
        self._heap.sort()
        self._index[task.task_id] = entry

    def pop(self) -> Optional[Task]:
        if not self._heap:
            return None
        entry = self._heap.pop(0)
        self._index.pop(entry.task.task_id, None)
        return entry.task

    def peek(self) -> Optional[Task]:
        return self._heap[0].task if self._heap else None

    def remove(self, task_id: str) -> Optional[Task]:
        entry = self._index.pop(task_id, None)
        if entry is None:
            return None
        self._heap.remove(entry)
        return entry.task

    def contains(self, task_id: str) -> bool:
        return task_id in self._index

    def __len__(self) -> int:
        return len(self._heap)

    def __bool__(self) -> bool:
        return bool(self._heap)

    def __iter__(self) -> Iterator[Task]:
        return iter(e.task for e in self._heap)

    def clear(self) -> None:
        self._heap.clear()
        self._index.clear()


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_TASK_TIMEOUT = 300.0
DEFAULT_MAX_RETRIES = 3
DEFAULT_BATCH_SIZE = 50
MAX_DEPENDENCY_DEPTH = 100

__all__ = [
    "TaskStatus",
    "TaskPriority",
    "TaskResult",
    "Task",
    "TaskEvent",
    "TaskEventType",
    "TaskBatch",
    "TaskSummary",
    "TaskValidationError",
    "GraphSnapshot",
    "PriorityDeque",
    "TaskStore",
    "TaskListener",
    "TaskScheduler",
    "TaskExecutor",
    "create_task",
    "clone_task",
    "validate_task",
    "validate_transition",
    "DependencyGraph",
    "DependencyEdge",
    "ExecutionOrder",
    "ParallelGroup",
    "CriticalPath",
    "DEFAULT_TASK_TIMEOUT",
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_BATCH_SIZE",
    "MAX_DEPENDENCY_DEPTH",
]
