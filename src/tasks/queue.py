"""Task queue implementations for the Multi-Agent Engineering System.

Provides :class:`TaskQueue` (in-memory, configurable ordering) and
:class:`RedisTaskQueue` (Redis-backed, distributed) along with a
dead-letter queue, delayed-scheduled tasks, and queue metrics.
"""

from __future__ import annotations

import collections
import hashlib
import heapq
import json
import logging
import pickle
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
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
    Task,
    TaskPriority,
    TaskStatus,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums & types
# ---------------------------------------------------------------------------


class QueueOrdering(Enum):
    FIFO = auto()
    LIFO = auto()
    PRIORITY = auto()
    DEADLINE = auto()


class QueueEventType(Enum):
    ENQUEUED = "enqueued"
    DEQUEUED = "dequeued"
    EXPIRED = "expired"
    DEAD_LETTERED = "dead_lettered"
    RETRIED = "retried"
    DELAYED = "delayed"
    PURGED = "purged"


@dataclass
class QueueEvent:
    event_type: QueueEventType
    task_id: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_type": self.event_type.value,
            "task_id": self.task_id,
            "timestamp": self.timestamp.isoformat(),
            "detail": self.detail,
        }


@dataclass
class QueueMetrics:
    """Snapshot of queue statistics."""

    total_enqueued: int = 0
    total_dequeued: int = 0
    total_expired: int = 0
    total_dead_lettered: int = 0
    total_retried: int = 0
    current_size: int = 0
    dead_letter_size: int = 0
    delayed_size: int = 0
    avg_wait_seconds: float = 0.0
    max_wait_seconds: float = 0.0
    avg_processing_seconds: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_enqueued": self.total_enqueued,
            "total_dequeued": self.total_dequeued,
            "total_expired": self.total_expired,
            "total_dead_lettered": self.total_dead_lettered,
            "total_retried": self.total_retried,
            "current_size": self.current_size,
            "dead_letter_size": self.dead_letter_size,
            "delayed_size": self.delayed_size,
            "avg_wait_seconds": round(self.avg_wait_seconds, 2),
            "max_wait_seconds": round(self.max_wait_seconds, 2),
            "avg_processing_seconds": round(self.avg_processing_seconds, 2),
        }


@dataclass
class QueueEntry:
    """Internal wrapper for a queued task with timing metadata."""

    task: Task
    enqueued_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    dequeued_at: Optional[datetime] = None
    retry_count: int = 0

    @property
    def wait_seconds(self) -> float:
        ref = self.dequeued_at or datetime.now(timezone.utc)
        return (ref - self.enqueued_at).total_seconds()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task.task_id,
            "task_name": self.task.name,
            "enqueued_at": self.enqueued_at.isoformat(),
            "dequeued_at": self.dequeued_at.isoformat() if self.dequeued_at else None,
            "wait_seconds": self.wait_seconds,
            "retry_count": self.retry_count,
        }


# ---------------------------------------------------------------------------
# Delayed entry
# ---------------------------------------------------------------------------


@dataclass
class DelayedEntry:
    """A task scheduled for future enqueue."""

    task: Task
    execute_after: datetime
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


# ---------------------------------------------------------------------------
# Callback protocol
# ---------------------------------------------------------------------------


class QueueListener(Protocol):
    def on_enqueued(self, task: Task, queue_size: int) -> None: ...
    def on_dequeued(self, task: Task, wait_seconds: float) -> None: ...
    def on_dead_lettered(self, task: Task, reason: str) -> None: ...


# ---------------------------------------------------------------------------
# In-memory TaskQueue
# ---------------------------------------------------------------------------


class TaskQueue:
    """Configurable, in-memory task queue with dead-letter and delayed support.

    Ordering modes:

    * ``FIFO``    – oldest first
    * ``LIFO``    – newest first
    * ``PRIORITY``– highest priority first (ties broken by enqueue time)
    * ``DEADLINE``– earliest SLA deadline first

    Example::

        q = TaskQueue(ordering=QueueOrdering.PRIORITY)
        q.enqueue(task)
        ready = q.dequeue()  # highest-priority ready task
    """

    def __init__(
        self,
        ordering: QueueOrdering = QueueOrdering.FIFO,
        max_retries: int = 3,
        max_size: int = 10000,
        ttl_seconds: Optional[float] = None,
        on_event: Optional[Callable[[QueueEvent], None]] = None,
    ) -> None:
        self._ordering = ordering
        self._max_retries = max_retries
        self._max_size = max_size
        self._ttl_seconds = ttl_seconds
        self._on_event = on_event

        self._queue: Deque[QueueEntry] = deque()
        self._priority_heap: List[Tuple[int, float, str]] = []
        self._index: Dict[str, QueueEntry] = {}
        self._dead_letter: Deque[Tuple[QueueEntry, str]] = deque(maxlen=5000)
        self._delayed: List[DelayedEntry] = []

        self._total_enqueued = 0
        self._total_dequeued = 0
        self._total_expired = 0
        self._total_dead_lettered = 0
        self._total_retried = 0
        self._wait_samples: List[float] = []
        self._event_log: List[QueueEvent] = []
        self._lock = threading.RLock()

    # -- Configuration -----------------------------------------------------

    @property
    def ordering(self) -> QueueOrdering:
        return self._ordering

    def set_ordering(self, ordering: QueueOrdering) -> None:
        with self._lock:
            self._rebuild(ordering)

    # -- Enqueue / dequeue -------------------------------------------------

    def enqueue(self, task: Task) -> bool:
        """Add a task to the queue.  Returns False if the queue is full."""
        with self._lock:
            if task.task_id in self._index:
                logger.debug("Task %s already in queue; skipping", task.task_id)
                return False
            if len(self._index) >= self._max_size:
                logger.warning("Queue full; rejecting task %s", task.task_id)
                return False
            entry = QueueEntry(task=task)
            self._index[task.task_id] = entry
            self._insert(entry)
            self._total_enqueued += 1
            self._emit(QueueEventType.ENQUEUED, task.task_id)
            return True

    def enqueue_many(self, tasks: List[Task]) -> int:
        count = 0
        for t in tasks:
            if self.enqueue(t):
                count += 1
        return count

    def dequeue(self) -> Optional[Task]:
        """Pop the next ready task.  Returns None if the queue is empty."""
        with self._lock:
            self._process_delayed()
            self._expire_stale()
            if not self._index:
                return None
            entry = self._pop()
            if entry is None:
                return None
            entry.dequeued_at = datetime.now(timezone.utc)
            self._total_dequeued += 1
            self._wait_samples.append(entry.wait_seconds)
            if len(self._wait_samples) > 1000:
                self._wait_samples = self._wait_samples[-500:]
            self._emit(QueueEventType.DEQUEUED, entry.task.task_id)
            return entry.task

    def peek(self) -> Optional[Task]:
        with self._lock:
            if not self._index:
                return None
            entry = self._peek_entry()
            return entry.task if entry else None

    def complete(self, task_id: str) -> bool:
        """Mark a dequeued task as completed (removes tracking metadata)."""
        with self._lock:
            entry = self._index.pop(task_id, None)
            return entry is not None

    def requeue(self, task_id: str) -> bool:
        """Put a dequeued task back at the front of the queue."""
        with self._lock:
            entry = self._index.get(task_id)
            if entry is None:
                return False
            entry.enqueued_at = datetime.now(timezone.utc)
            entry.dequeued_at = None
            self._insert(entry)
            self._emit(QueueEventType.RETRIED, task_id)
            return True

    def dead_letter(self, task_id: str, reason: str = "") -> bool:
        """Move a task to the dead-letter queue."""
        with self._lock:
            entry = self._index.pop(task_id, None)
            if entry is None:
                return False
            self._dead_letter.append((entry, reason))
            self._total_dead_lettered += 1
            self._emit(QueueEventType.DEAD_LETTERED, task_id, reason)
            return True

    def retry_dead_letter(self, task_id: str) -> Optional[Task]:
        """Move a task from the dead-letter queue back to the main queue."""
        with self._lock:
            for i, (entry, _reason) in enumerate(self._dead_letter):
                if entry.task.task_id == task_id:
                    self._dead_letter.remove((entry, _reason))
                    entry.retry_count += 1
                    if entry.retry_count > self._max_retries:
                        self._dead_letter.append((entry, "max retries exceeded"))
                        return None
                    entry.enqueued_at = datetime.now(timezone.utc)
                    entry.dequeued_at = None
                    self._index[task_id] = entry
                    self._insert(entry)
                    return entry.task
            return None

    # -- Delayed / scheduled -----------------------------------------------

    def enqueue_delayed(self, task: Task, delay_seconds: float) -> None:
        """Schedule a task for future enqueue."""
        execute_after = datetime.now(timezone.utc) + timedelta(seconds=delay_seconds)
        with self._lock:
            self._delayed.append(DelayedEntry(task=task, execute_after=execute_after))
            self._emit(QueueEventType.DELAYED, task.task_id, str(delay_seconds))

    def process_delayed(self) -> List[Task]:
        """Move any due delayed tasks into the main queue.  Returns moved tasks."""
        with self._lock:
            return self._process_delayed()

    def _process_delayed(self) -> List[Task]:
        now = datetime.now(timezone.utc)
        moved: List[Task] = []
        remaining: List[DelayedEntry] = []
        for entry in self._delayed:
            if now >= entry.execute_after:
                self.enqueue(entry.task)
                moved.append(entry.task)
            else:
                remaining.append(entry)
        self._delayed = remaining
        return moved

    # -- TTL expiry --------------------------------------------------------

    def _expire_stale(self) -> None:
        if self._ttl_seconds is None:
            return
        now = datetime.now(timezone.utc)
        expired_ids: List[str] = []
        for tid, entry in self._index.items():
            if entry.dequeued_at is not None:
                age = (now - entry.dequeued_at).total_seconds()
                if age > self._ttl_seconds:
                    expired_ids.append(tid)
        for tid in expired_ids:
            entry = self._index.pop(tid, None)
            if entry:
                self._total_expired += 1
                self._emit(QueueEventType.EXPIRED, tid)

    # -- Internal helpers --------------------------------------------------

    def _insert(self, entry: QueueEntry) -> None:
        if self._ordering == QueueOrdering.FIFO:
            self._queue.append(entry)
        elif self._ordering == QueueOrdering.LIFO:
            self._queue.appendleft(entry)
        elif self._ordering == QueueOrdering.PRIORITY:
            prio = entry.task.priority.value
            heapq.heappush(self._priority_heap, (prio, entry.enqueued_at.timestamp(), entry.task.task_id))
        elif self._ordering == QueueOrdering.DEADLINE:
            if entry.task.sla_deadline:
                ts = entry.task.sla_deadline.timestamp()
            else:
                ts = entry.task.created_at.timestamp() + 1e12
            heapq.heappush(self._priority_heap, (ts, entry.task.priority.value, entry.task.task_id))

    def _pop(self) -> Optional[QueueEntry]:
        if self._ordering in (QueueOrdering.FIFO, QueueOrdering.LIFO):
            if self._queue:
                entry = self._queue.popleft() if self._ordering == QueueOrdering.FIFO else self._queue.popleft()
                self._index.pop(entry.task.task_id, None)
                return entry
            return None
        while self._priority_heap:
            _p1, _p2, tid = heapq.heappop(self._priority_heap)
            entry = self._index.pop(tid, None)
            if entry is not None:
                return entry
        return None

    def _peek_entry(self) -> Optional[QueueEntry]:
        if self._ordering in (QueueOrdering.FIFO, QueueOrdering.LIFO):
            return self._queue[0] if self._queue else None
        for _p1, _p2, tid in self._priority_heap:
            entry = self._index.get(tid)
            if entry:
                return entry
        return None

    def _rebuild(self, new_ordering: QueueOrdering) -> None:
        entries = list(self._index.values())
        self._queue.clear()
        self._priority_heap.clear()
        self._ordering = new_ordering
        for entry in entries:
            self._insert(entry)

    # -- Size / queries ----------------------------------------------------

    def size(self) -> int:
        with self._lock:
            return len(self._index)

    def is_empty(self) -> bool:
        return self.size() == 0

    def contains(self, task_id: str) -> bool:
        with self._lock:
            return task_id in self._index

    def pending_task_ids(self) -> List[str]:
        with self._lock:
            return list(self._index.keys())

    def dead_letter_size(self) -> int:
        with self._lock:
            return len(self._dead_letter)

    def delayed_size(self) -> int:
        with self._lock:
            return len(self._delayed)

    def dead_letter_tasks(self) -> List[Tuple[Task, str]]:
        with self._lock:
            return [(entry.task, reason) for entry, reason in self._dead_letter]

    # -- Metrics -----------------------------------------------------------

    def metrics(self) -> QueueMetrics:
        with self._lock:
            avg_wait = (
                sum(self._wait_samples) / len(self._wait_samples)
                if self._wait_samples else 0.0
            )
            max_wait = max(self._wait_samples) if self._wait_samples else 0.0
            return QueueMetrics(
                total_enqueued=self._total_enqueued,
                total_dequeued=self._total_dequeued,
                total_expired=self._total_expired,
                total_dead_lettered=self._total_dead_lettered,
                total_retried=self._total_retried,
                current_size=len(self._index),
                dead_letter_size=len(self._dead_letter),
                delayed_size=len(self._delayed),
                avg_wait_seconds=avg_wait,
                max_wait_seconds=max_wait,
            )

    def get_events(self, limit: int = 100) -> List[QueueEvent]:
        with self._lock:
            return list(self._event_log[-limit:])

    # -- Purge / clear -----------------------------------------------------

    def purge(self) -> int:
        """Remove all tasks.  Returns count removed."""
        with self._lock:
            count = len(self._index)
            self._index.clear()
            self._queue.clear()
            self._priority_heap.clear()
            self._emit(QueueEventType.PURGED, "", str(count))
            return count

    def purge_delayed(self) -> int:
        with self._lock:
            count = len(self._delayed)
            self._delayed.clear()
            return count

    def clear_dead_letter(self) -> int:
        with self._lock:
            count = len(self._dead_letter)
            self._dead_letter.clear()
            return count

    # -- Visualisation (ASCII) ---------------------------------------------

    def visualize(self, width: int = 80) -> str:
        lines: List[str] = []
        sep = "-" * width
        lines.append(f"TaskQueue [{self._ordering.name}]")
        lines.append(sep)
        lines.append(f"  Main queue:  {len(self._index):>6}")
        lines.append(f"  Delayed:     {len(self._delayed):>6}")
        lines.append(f"  Dead letter: {len(self._dead_letter):>6}")
        lines.append(sep)
        m = self.metrics()
        lines.append(f"  Total enqueued:  {m.total_enqueued}")
        lines.append(f"  Total dequeued:  {m.total_dequeued}")
        lines.append(f"  Avg wait:        {m.avg_wait_seconds:.1f}s")
        lines.append(sep)
        tasks = sorted(
            self._index.values(),
            key=lambda e: e.task.priority.value,
        )
        for entry in tasks[:10]:
            t = entry.task
            lines.append(
                f"    {t.name[:35]:<35} [{t.priority.name}] "
                f"wait={entry.wait_seconds:.0f}s"
            )
        if len(self._index) > 10:
            lines.append(f"    ... and {len(self._index) - 10} more")
        lines.append(sep)
        return "\n".join(lines)

    # -- Events ------------------------------------------------------------

    def _emit(
        self,
        event_type: QueueEventType,
        task_id: str,
        detail: str = "",
    ) -> None:
        event = QueueEvent(event_type, task_id, detail=detail)
        self._event_log.append(event)
        if self._on_event:
            try:
                self._on_event(event)
            except Exception as exc:
                logger.warning("Queue event callback error: %s", exc)


# ---------------------------------------------------------------------------
# Redis-backed TaskQueue (optional dependency)
# ---------------------------------------------------------------------------


class RedisTaskQueue:
    """Redis-backed distributed task queue.

    Requires ``redis`` package (``pip install redis``).  Falls back gracefully
    if redis is unavailable.
    """

    PREFIX = "mae:tasks:"
    QUEUE_KEY = f"{PREFIX}queue"
    INDEX_KEY = f"{PREFIX}index"
    DLQ_KEY = f"{PREFIX}dead_letter"
    DELAYED_KEY = f"{PREFIX}delayed"
    METRICS_KEY = f"{PREFIX}metrics"

    def __init__(
        self,
        redis_url: str = "redis://localhost:6379/0",
        ordering: QueueOrdering = QueueOrdering.FIFO,
        max_retries: int = 3,
        max_size: int = 10000,
        ttl_seconds: Optional[float] = None,
    ) -> None:
        try:
            import redis as redis_mod
            self._redis = redis_mod.Redis.from_url(redis_url, decode_responses=True)
            self._redis.ping()
            self._available = True
        except Exception as exc:
            logger.warning("Redis unavailable, falling back to None: %s", exc)
            self._redis = None
            self._available = False

        self._ordering = ordering
        self._max_retries = max_retries
        self._max_size = max_size
        self._ttl_seconds = ttl_seconds
        self._local_fallback = TaskQueue(ordering=ordering, max_retries=max_retries)
        self._lock = threading.Lock()

    @property
    def is_distributed(self) -> bool:
        return self._available

    def enqueue(self, task: Task) -> bool:
        if not self._available:
            return self._local_fallback.enqueue(task)
        try:
            data = json.dumps(task.to_dict())
            pipe = self._redis.pipeline()
            pipe.hset(self.INDEX_KEY, task.task_id, data)
            if self._ordering == QueueOrdering.PRIORITY:
                score = task.priority.value * 1e9 + task.created_at.timestamp()
                pipe.zadd(self.QUEUE_KEY, {task.task_id: score})
            elif self._ordering == QueueOrdering.DEADLINE:
                if task.sla_deadline:
                    score = task.sla_deadline.timestamp()
                else:
                    score = task.created_at.timestamp() + 1e12
                pipe.zadd(self.QUEUE_KEY, {task.task_id: score})
            else:
                score = time.time()
                pipe.zadd(self.QUEUE_KEY, {task.task_id: score})
            pipe.hincrby(self.METRICS_KEY, "total_enqueued", 1)
            pipe.execute()
            return True
        except Exception as exc:
            logger.error("Redis enqueue failed: %s", exc)
            return self._local_fallback.enqueue(task)

    def dequeue(self) -> Optional[Task]:
        if not self._available:
            return self._local_fallback.dequeue()
        try:
            if self._ordering in (QueueOrdering.PRIORITY, QueueOrdering.DEADLINE):
                results = self._redis.zpopmin(self.QUEUE_KEY, count=1)
            else:
                results = self._redis.zpopmin(self.QUEUE_KEY, count=1)
            if not results:
                return None
            task_id, _score = results[0]
            data = self._redis.hget(self.INDEX_KEY, task_id)
            if data is None:
                return None
            self._redis.hdel(self.INDEX_KEY, task_id)
            self._redis.hincrby(self.METRICS_KEY, "total_dequeued", 1)
            return Task.from_dict(json.loads(data))
        except Exception as exc:
            logger.error("Redis dequeue failed: %s", exc)
            return self._local_fallback.dequeue()

    def size(self) -> int:
        if not self._available:
            return self._local_fallback.size()
        try:
            return self._redis.zcard(self.QUEUE_KEY)
        except Exception:
            return 0

    def is_empty(self) -> bool:
        return self.size() == 0

    def contains(self, task_id: str) -> bool:
        if not self._available:
            return self._local_fallback.contains(task_id)
        try:
            return self._redis.zscore(self.QUEUE_KEY, task_id) is not None
        except Exception:
            return False

    def dead_letter(self, task_id: str, reason: str = "") -> bool:
        if not self._available:
            return self._local_fallback.dead_letter(task_id, reason)
        try:
            data = self._redis.hget(self.INDEX_KEY, task_id)
            if data:
                entry = {"task": json.loads(data), "reason": reason, "timestamp": time.time()}
                self._redis.lpush(self.DLQ_KEY, json.dumps(entry))
                self._redis.hdel(self.INDEX_KEY, task_id)
                self._redis.zrem(self.QUEUE_KEY, task_id)
                self._redis.hincrby(self.METRICS_KEY, "total_dead_lettered", 1)
                return True
            return False
        except Exception as exc:
            logger.error("Redis dead_letter failed: %s", exc)
            return False

    def metrics(self) -> QueueMetrics:
        if not self._available:
            return self._local_fallback.metrics()
        try:
            raw = self._redis.hgetall(self.METRICS_KEY)
            return QueueMetrics(
                total_enqueued=int(raw.get("total_enqueued", 0)),
                total_dequeued=int(raw.get("total_dequeued", 0)),
                total_dead_lettered=int(raw.get("total_dead_lettered", 0)),
                current_size=self._redis.zcard(self.QUEUE_KEY),
            )
        except Exception:
            return QueueMetrics()

    def purge(self) -> int:
        if not self._available:
            return self._local_fallback.purge()
        try:
            count = self._redis.zcard(self.QUEUE_KEY)
            pipe = self._redis.pipeline()
            pipe.delete(self.QUEUE_KEY, self.INDEX_KEY, self.DLQ_KEY, self.DELAYED_KEY)
            pipe.execute()
            return count
        except Exception:
            return 0

    def close(self) -> None:
        if self._available and self._redis:
            try:
                self._redis.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Queue factory
# ---------------------------------------------------------------------------


def create_task_queue(
    backend: str = "memory",
    **kwargs: Any,
) -> Any:
    """Factory that returns either an in-memory or Redis queue."""
    if backend == "redis":
        return RedisTaskQueue(**kwargs)
    return TaskQueue(**kwargs)


__all__ = [
    "TaskQueue",
    "RedisTaskQueue",
    "QueueOrdering",
    "QueueEvent",
    "QueueEventType",
    "QueueMetrics",
    "QueueEntry",
    "QueueListener",
    "DelayedEntry",
    "create_task_queue",
]
