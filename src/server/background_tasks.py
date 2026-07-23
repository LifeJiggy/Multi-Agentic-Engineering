"""Background task management system.

Provides async task execution, scheduling, result storage,
and progress tracking for long-running operations.
"""

import asyncio
import logging
import time
import traceback
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")


class TaskStatus(str, Enum):
    """Task execution status."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    RETRYING = "retrying"


class TaskPriority(str, Enum):
    """Task priority levels."""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class TaskResult:
    """Result of a completed task."""

    value: Any = None
    error: str | None = None
    traceback: str | None = None
    duration_ms: float = 0.0

    @property
    def success(self) -> bool:
        return self.error is None


@dataclass
class TaskProgress:
    """Task progress information."""

    current: int = 0
    total: int = 100
    message: str = ""
    percentage: float = 0.0

    def update(self, current: int, total: int | None = None, message: str = "") -> None:
        """Update progress values.

        Args:
            current: Current progress value.
            total: Total expected value.
            message: Progress message.
        """
        self.current = current
        if total is not None:
            self.total = total
        self.message = message
        self.percentage = (self.current / self.total * 100) if self.total > 0 else 0.0


@dataclass
class TaskInfo:
    """Full task information and state."""

    task_id: str
    name: str
    status: TaskStatus = TaskStatus.PENDING
    priority: TaskPriority = TaskPriority.NORMAL
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    completed_at: float | None = None
    result: TaskResult | None = None
    progress: TaskProgress = field(default_factory=TaskProgress)
    retries: int = 0
    max_retries: int = 3
    timeout: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)
    _cancel_event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)

    @property
    def duration_ms(self) -> float | None:
        """Task duration in milliseconds."""
        if self.started_at is None:
            return None
        end = self.completed_at or time.time()
        return (end - self.started_at) * 1000

    @property
    def is_terminal(self) -> bool:
        """Whether task is in a final state."""
        return self.status in (
            TaskStatus.COMPLETED,
            TaskStatus.FAILED,
            TaskStatus.CANCELLED,
        )

    def cancel(self) -> None:
        """Signal task cancellation."""
        self._cancel_event.set()
        self.status = TaskStatus.CANCELLED

    def should_cancel(self) -> bool:
        """Check if cancellation was requested."""
        return self._cancel_event.is_set()

    def to_dict(self) -> dict[str, Any]:
        """Serialize task info."""
        return {
            "task_id": self.task_id,
            "name": self.name,
            "status": self.status.value,
            "priority": self.priority.value,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "duration_ms": self.duration_ms,
            "progress": {
                "current": self.progress.current,
                "total": self.progress.total,
                "percentage": self.progress.percentage,
                "message": self.progress.message,
            },
            "retries": self.retries,
            "max_retries": self.max_retries,
            "result": {
                "success": self.result.success,
                "error": self.result.error,
                "duration_ms": self.result.duration_ms,
            } if self.result else None,
            "metadata": self.metadata,
            "tags": self.tags,
        }


# Type alias for async task functions
TaskFunc = Callable[..., Coroutine[Any, Any, Any]]


@dataclass
class ScheduledTask:
    """A task scheduled to run on a cadence."""

    schedule_id: str
    task_name: str
    func: TaskFunc
    args: tuple[Any, ...] = ()
    kwargs: dict[str, Any] = field(default_factory=dict)
    interval_seconds: float = 60.0
    enabled: bool = True
    last_run: float | None = None
    next_run: float | None = None
    run_count: int = 0


class BackgroundTaskManager:
    """Manages background task execution, scheduling, and result storage."""

    def __init__(self, max_concurrent: int = 10) -> None:
        """Initialize task manager.

        Args:
            max_concurrent: Maximum concurrent tasks.
        """
        self._tasks: dict[str, TaskInfo] = {}
        self._results: dict[str, TaskResult] = {}
        self._running: dict[str, asyncio.Task[None]] = {}
        self._scheduled: dict[str, ScheduledTask] = {}
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._max_concurrent = max_concurrent
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._workers: list[asyncio.Task[None]] = []
        self._running_flag = False
        self._callbacks: dict[str, list[Callable[..., Any]]] = {}
        logger.info("BackgroundTaskManager initialized (max_concurrent=%d)", max_concurrent)

    @property
    def active_count(self) -> int:
        """Number of currently running tasks."""
        return len(self._running)

    @property
    def pending_count(self) -> int:
        """Number of tasks in queue."""
        return self._queue.qsize()

    @property
    def total_completed(self) -> int:
        """Total completed tasks."""
        return sum(
            1 for t in self._tasks.values()
            if t.status == TaskStatus.COMPLETED
        )

    @property
    def stats(self) -> dict[str, int]:
        """Task manager statistics."""
        return {
            "active": self.active_count,
            "pending": self.pending_count,
            "completed": self.total_completed,
            "failed": sum(1 for t in self._tasks.values() if t.status == TaskStatus.FAILED),
            "cancelled": sum(1 for t in self._tasks.values() if t.status == TaskStatus.CANCELLED),
            "total": len(self._tasks),
        }

    async def start(self, num_workers: int = 2) -> None:
        """Start worker tasks.

        Args:
            num_workers: Number of worker coroutines.
        """
        self._running_flag = True
        for i in range(num_workers):
            worker = asyncio.create_task(self._worker(f"worker-{i}"))
            self._workers.append(worker)
        logger.info("Started %d workers", num_workers)

    async def stop(self) -> None:
        """Stop all workers and cancel pending tasks."""
        self._running_flag = False
        for task in self._running.values():
            task.cancel()

        for task_info in self._tasks.values():
            if not task_info.is_terminal:
                task_info.cancel()

        for worker in self._workers:
            worker.cancel()
        self._workers.clear()
        logger.info("BackgroundTaskManager stopped")

    def submit(
        self,
        name: str,
        func: TaskFunc,
        args: tuple[Any, ...] = (),
        kwargs: dict[str, Any] | None = None,
        priority: TaskPriority = TaskPriority.NORMAL,
        timeout: float | None = None,
        max_retries: int = 3,
        metadata: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        depends_on: list[str] | None = None,
    ) -> str:
        """Submit a background task.

        Args:
            name: Task name.
            func: Async function to execute.
            args: Positional arguments.
            kwargs: Keyword arguments.
            priority: Task priority.
            timeout: Timeout in seconds.
            max_retries: Maximum retry count.
            metadata: Arbitrary metadata.
            tags: Categorization tags.
            depends_on: Task IDs this depends on.

        Returns:
            Task ID.
        """
        task_id = f"task_{uuid.uuid4().hex[:12]}"

        task_info = TaskInfo(
            task_id=task_id,
            name=name,
            priority=priority,
            timeout=timeout,
            max_retries=max_retries,
            metadata=metadata or {},
            tags=tags or [],
            depends_on=depends_on or [],
        )

        self._tasks[task_id] = task_info

        priority_order = {
            TaskPriority.CRITICAL: 0,
            TaskPriority.HIGH: 1,
            TaskPriority.NORMAL: 2,
            TaskPriority.LOW: 3,
        }

        self._queue.put_nowait(task_id)
        logger.info("Task submitted: %s (%s)", name, task_id)

        return task_id

    async def _worker(self, worker_name: str) -> None:
        """Worker coroutine that processes tasks from the queue."""
        logger.debug("Worker %s started", worker_name)
        while self._running_flag:
            try:
                task_id = await asyncio.wait_for(self._queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                continue

            task_info = self._tasks.get(task_id)
            if not task_info or task_info.is_terminal:
                self._queue.task_done()
                continue

            async with self._semaphore:
                await self._execute_task(task_info)
            self._queue.task_done()
        logger.debug("Worker %s stopped", worker_name)

    async def _execute_task(self, task_info: TaskInfo) -> None:
        """Execute a single task with retries and timeout."""
        if task_info.status == TaskStatus.CANCELLED:
            return

        for dep_id in task_info.depends_on:
            dep = self._tasks.get(dep_id)
            if dep and not dep.is_terminal:
                logger.debug("Waiting on dependency %s for %s", dep_id, task_info.task_id)
                return

        task_info.status = TaskStatus.RUNNING
        task_info.started_at = time.time()

        start_time = time.time()
        retries = 0
        last_error: Exception | None = None

        while retries <= task_info.max_retries:
            if task_info.should_cancel():
                task_info.status = TaskStatus.CANCELLED
                task_info.completed_at = time.time()
                return

            try:
                self._fire_callbacks("task_start", task_info)
                result = await asyncio.wait_for(
                    self._run_task_func(task_info),
                    timeout=task_info.timeout,
                )
                duration = (time.time() - start_time) * 1000
                task_info.result = TaskResult(value=result, duration_ms=duration)
                task_info.status = TaskStatus.COMPLETED
                task_info.completed_at = time.time()
                self._results[task_info.task_id] = task_info.result
                self._fire_callbacks("task_complete", task_info)
                logger.info(
                    "Task completed: %s (%.0fms)",
                    task_info.name, duration,
                )
                return

            except asyncio.CancelledError:
                task_info.status = TaskStatus.CANCELLED
                task_info.completed_at = time.time()
                return

            except Exception as e:
                last_error = e
                retries += 1
                task_info.retries = retries

                if retries <= task_info.max_retries:
                    task_info.status = TaskStatus.RETRYING
                    backoff = min(2 ** retries, 30)
                    logger.warning(
                        "Task %s failed (attempt %d/%d), retrying in %ds: %s",
                        task_info.name, retries, task_info.max_retries + 1,
                        backoff, e,
                    )
                    self._fire_callbacks("task_retry", task_info, e)
                    await asyncio.sleep(backoff)
                else:
                    break

        duration = (time.time() - start_time) * 1000
        tb_str = traceback.format_exc() if last_error else None
        task_info.result = TaskResult(
            error=str(last_error) if last_error else "Unknown error",
            traceback=tb_str,
            duration_ms=duration,
        )
        task_info.status = TaskStatus.FAILED
        task_info.completed_at = time.time()
        self._results[task_info.task_id] = task_info.result
        self._fire_callbacks("task_failed", task_info, last_error)
        logger.error("Task failed: %s after %d retries", task_info.name, retries)

    async def _run_task_func(self, task_info: TaskInfo) -> Any:
        """Run the actual task function.

        Override or extend to retrieve the function from a registry.
        """
        func = task_info.metadata.get("_func")
        if func is None:
            raise RuntimeError(f"No function registered for task {task_info.task_id}")
        return await func(task_info)

    def get_task(self, task_id: str) -> TaskInfo | None:
        """Get task info by ID.

        Args:
            task_id: Task identifier.

        Returns:
            TaskInfo if found, None otherwise.
        """
        return self._tasks.get(task_id)

    def get_result(self, task_id: str) -> TaskResult | None:
        """Get task result by ID.

        Args:
            task_id: Task identifier.

        Returns:
            TaskResult if available, None otherwise.
        """
        return self._results.get(task_id)

    async def wait_for(self, task_id: str, timeout: float | None = None) -> TaskInfo | None:
        """Wait for a task to reach a terminal state.

        Args:
            task_id: Task to wait for.
            timeout: Maximum wait time.

        Returns:
            TaskInfo at terminal state, or None on timeout.
        """
        start = time.time()
        while True:
            task_info = self._tasks.get(task_id)
            if not task_info:
                return None
            if task_info.is_terminal:
                return task_info
            if timeout and (time.time() - start) > timeout:
                return None
            await asyncio.sleep(0.1)

    def cancel_task(self, task_id: str) -> bool:
        """Request cancellation of a task.

        Args:
            task_id: Task to cancel.

        Returns:
            True if cancellation was requested.
        """
        task_info = self._tasks.get(task_id)
        if not task_info or task_info.is_terminal:
            return False
        task_info.cancel()
        self._fire_callbacks("task_cancelled", task_info)
        logger.info("Task cancellation requested: %s", task_id)
        return True

    def list_tasks(
        self,
        status: TaskStatus | None = None,
        tags: list[str] | None = None,
        limit: int = 50,
    ) -> list[TaskInfo]:
        """List tasks with optional filters.

        Args:
            status: Filter by status.
            tags: Filter by tags (AND logic).
            limit: Maximum results.

        Returns:
            List of matching tasks.
        """
        results = []
        for task in self._tasks.values():
            if status and task.status != status:
                continue
            if tags and not all(t in task.tags for t in tags):
                continue
            results.append(task)
            if len(results) >= limit:
                break
        return results

    def update_progress(
        self,
        task_id: str,
        current: int,
        total: int | None = None,
        message: str = "",
    ) -> None:
        """Update task progress.

        Args:
            task_id: Task to update.
            current: Current progress value.
            total: Total expected value.
            message: Progress message.
        """
        task_info = self._tasks.get(task_id)
        if task_info:
            task_info.progress.update(current, total, message)
            self._fire_callbacks("task_progress", task_info)

    def on(self, event: str, callback: Callable[..., Any]) -> None:
        """Register an event callback.

        Args:
            event: Event name.
            callback: Callback function.
        """
        if event not in self._callbacks:
            self._callbacks[event] = []
        self._callbacks[event].append(callback)

    def _fire_callbacks(self, event: str, *args: Any) -> None:
        """Fire registered callbacks for an event."""
        for cb in self._callbacks.get(event, []):
            try:
                asyncio.ensure_future(cb(*args))
            except Exception:
                logger.exception("Callback error for event %s", event)

    async def schedule(
        self,
        name: str,
        func: TaskFunc,
        interval_seconds: float,
        args: tuple[Any, ...] = (),
        kwargs: dict[str, Any] | None = None,
    ) -> str:
        """Schedule a recurring task.

        Args:
            name: Schedule name.
            func: Function to run.
            interval_seconds: Interval between runs.
            args: Function arguments.
            kwargs: Function keyword arguments.

        Returns:
            Schedule ID.
        """
        schedule_id = f"sched_{uuid.uuid4().hex[:8]}"
        scheduled = ScheduledTask(
            schedule_id=schedule_id,
            task_name=name,
            func=func,
            args=args,
            kwargs=kwargs or {},
            interval_seconds=interval_seconds,
            next_run=time.time() + interval_seconds,
        )
        self._scheduled[schedule_id] = scheduled
        logger.info("Scheduled task: %s every %.0fs", name, interval_seconds)
        return schedule_id

    def unschedule(self, schedule_id: str) -> bool:
        """Remove a scheduled task.

        Args:
            schedule_id: Schedule to remove.

        Returns:
            True if removed.
        """
        if schedule_id in self._scheduled:
            del self._scheduled[schedule_id]
            logger.info("Unscheduled task: %s", schedule_id)
            return True
        return False

    async def run_scheduled(self) -> None:
        """Run any scheduled tasks that are due."""
        now = time.time()
        for schedule in self._scheduled.values():
            if not schedule.enabled:
                continue
            if schedule.next_run and now >= schedule.next_run:
                task_id = self.submit(
                    name=f"scheduled_{schedule.task_name}",
                    func=schedule.func,
                    args=schedule.args,
                    kwargs=schedule.kwargs,
                )
                schedule.last_run = now
                schedule.next_run = now + schedule.interval_seconds
                schedule.run_count += 1
                logger.debug("Scheduled run triggered: %s", schedule.task_name)
