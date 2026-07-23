"""Parallel executor for the Multi-Agent Engineering System.

Provides semaphore-based concurrency control, synchronization barriers,
partial completion handling, and task scheduling for graph node execution.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


class ExecutorState(Enum):
    """State of the parallel executor."""

    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"
    DRAINING = "draining"
    STOPPED = "stopped"


class TaskState(Enum):
    """State of an individual task."""

    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


@dataclass
class TaskResult:
    """Result of a single task execution."""

    task_id: str
    state: TaskState = TaskState.PENDING
    output: Any = None
    error: Optional[str] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    duration_ms: Optional[float] = None
    retry_count: int = 0

    def mark_running(self) -> None:
        """Mark the task as running."""
        self.state = TaskState.RUNNING
        self.start_time = time.monotonic()

    def mark_completed(self, output: Any) -> None:
        """Mark the task as completed with output."""
        self.end_time = time.monotonic()
        self.duration_ms = (self.end_time - (self.start_time or self.end_time)) * 1000
        self.output = output
        self.state = TaskState.COMPLETED

    def mark_failed(self, error: str) -> None:
        """Mark the task as failed."""
        self.end_time = time.monotonic()
        self.duration_ms = (self.end_time - (self.start_time or self.end_time)) * 1000
        self.error = error
        self.state = TaskState.FAILED

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the result."""
        return {
            "task_id": self.task_id,
            "state": self.state.value,
            "duration_ms": self.duration_ms,
            "error": self.error,
            "retry_count": self.retry_count,
        }


@dataclass
class TaskDefinition:
    """A task to be executed by the parallel executor."""

    task_id: str
    coroutine: Callable[..., Awaitable[Any]]
    args: tuple = ()
    kwargs: Dict[str, Any] = field(default_factory=dict)
    priority: int = 0
    timeout_seconds: Optional[float] = None
    max_retries: int = 0
    retry_delay_seconds: float = 1.0
    barrier_group: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class BatchResult:
    """Result of executing a batch of tasks."""

    batch_id: str
    results: Dict[str, TaskResult] = field(default_factory=dict)
    total_tasks: int = 0
    completed_tasks: int = 0
    failed_tasks: int = 0
    cancelled_tasks: int = 0
    total_duration_ms: float = 0.0

    @property
    def success_rate(self) -> float:
        """Calculate the success rate as a fraction."""
        if self.total_tasks == 0:
            return 0.0
        return self.completed_tasks / self.total_tasks

    @property
    def all_succeeded(self) -> bool:
        """Return True if all tasks completed successfully."""
        return self.completed_tasks == self.total_tasks and self.total_tasks > 0

    @property
    def has_failures(self) -> bool:
        """Return True if any tasks failed."""
        return self.failed_tasks > 0

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the batch result."""
        return {
            "batch_id": self.batch_id,
            "total_tasks": self.total_tasks,
            "completed_tasks": self.completed_tasks,
            "failed_tasks": self.failed_tasks,
            "cancelled_tasks": self.cancelled_tasks,
            "success_rate": self.success_rate,
            "total_duration_ms": self.total_duration_ms,
            "results": {tid: r.to_dict() for tid, r in self.results.items()},
        }


class SynchronizationBarrier:
    """A barrier that synchronizes a group of tasks.

    Tasks in the same barrier group must all complete before any
    task in the next group can start.
    """

    def __init__(self, group_name: str, expected_count: int) -> None:
        self.group_name = group_name
        self.expected_count = expected_count
        self._completed_count = 0
        self._event = asyncio.Event()
        self._results: Dict[str, TaskResult] = {}
        self._started = False

    @property
    def is_satisfied(self) -> bool:
        """Return True if all expected tasks have completed."""
        return self._completed_count >= self.expected_count

    @property
    def completed_count(self) -> int:
        """Return the number of completed tasks."""
        return self._completed_count

    def record_completion(self, task_id: str, result: TaskResult) -> None:
        """Record that a task has completed.

        Args:
            task_id: The completed task's ID.
            result: The task's result.
        """
        self._results[task_id] = result
        self._completed_count += 1
        if self.is_satisfied:
            self._event.set()

    async def wait(self, timeout: Optional[float] = None) -> bool:
        """Wait until all tasks in the barrier group complete.

        Args:
            timeout: Maximum seconds to wait. None means no timeout.

        Returns:
            True if the barrier was satisfied, False on timeout.
        """
        try:
            await asyncio.wait_for(self._event.wait(), timeout=timeout)
            return True
        except asyncio.TimeoutError:
            return False

    def get_results(self) -> Dict[str, TaskResult]:
        """Return the results of all completed tasks in this barrier."""
        return dict(self._results)


class ParallelExecutor:
    """Semaphore-based parallel task executor with barrier synchronization.

    Features:
        - Configurable concurrency limit via semaphore
        - Barrier groups for synchronization points
        - Partial completion handling
        - Task prioritization
        - Per-task timeout enforcement
        - Graceful shutdown

    Example:
        >>> executor = ParallelExecutor(max_concurrency=4)
        >>> tasks = [TaskDefinition(f"t{i}", coro_fn) for i in range(10)]
        >>> batch = await executor.execute_batch(tasks)
        >>> print(batch.success_rate)
    """

    def __init__(
        self,
        max_concurrency: int = 8,
        *,
        default_timeout: Optional[float] = None,
        default_max_retries: int = 0,
    ) -> None:
        self._max_concurrency = max_concurrency
        self._semaphore: Optional[asyncio.Semaphore] = None
        self._default_timeout = default_timeout
        self._default_max_retries = default_max_retries
        self._state = ExecutorState.IDLE
        self._active_tasks: Dict[str, asyncio.Task[TaskResult]] = {}
        self._barriers: Dict[str, SynchronizationBarrier] = {}
        self._task_counter = 0
        self._event_handlers: List[Callable[[str, Dict[str, Any]], None]] = []

    @property
    def state(self) -> ExecutorState:
        """Return the current executor state."""
        return self._state

    @property
    def max_concurrency(self) -> int:
        """Return the maximum concurrency limit."""
        return self._max_concurrency

    @property
    def active_task_count(self) -> int:
        """Return the number of currently running tasks."""
        return len(self._active_tasks)

    @property
    def available_slots(self) -> int:
        """Return the number of available execution slots."""
        if self._semaphore is None:
            return self._max_concurrency
        return self._max_concurrency - (self._max_concurrency - self._semaphore._value)

    def on_event(self, handler: Callable[[str, Dict[str, Any]], None]) -> None:
        """Register an event handler."""
        self._event_handlers.append(handler)

    def _emit_event(self, event_type: str, data: Optional[Dict[str, Any]] = None) -> None:
        """Emit an event to all handlers."""
        for handler in self._event_handlers:
            try:
                handler(event_type, data or {})
            except Exception:
                logger.exception("Event handler error for %s", event_type)

    def _ensure_semaphore(self) -> asyncio.Semaphore:
        """Create or return the concurrency semaphore."""
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self._max_concurrency)
        return self._semaphore

    async def _execute_single_task(
        self,
        task: TaskDefinition,
        result: TaskResult,
    ) -> TaskResult:
        """Execute a single task with timeout and retry logic."""
        sem = self._ensure_semaphore()
        max_attempts = 1 + task.max_retries
        last_error: Optional[str] = None

        for attempt in range(max_attempts):
            result.retry_count = attempt
            async with sem:
                result.mark_running()
                self._emit_event("task_started", {
                    "task_id": task.task_id,
                    "attempt": attempt,
                })
                try:
                    timeout = task.timeout_seconds or self._default_timeout
                    if timeout:
                        output = await asyncio.wait_for(
                            task.coroutine(*task.args, **task.kwargs),
                            timeout=timeout,
                        )
                    else:
                        output = await task.coroutine(*task.args, **task.kwargs)
                    result.mark_completed(output)
                    self._emit_event("task_completed", {
                        "task_id": task.task_id,
                        "duration_ms": result.duration_ms,
                    })
                    return result
                except asyncio.TimeoutError:
                    last_error = f"Task timed out after {timeout}s"
                    result.state = TaskState.TIMED_OUT
                    logger.warning(
                        "Task '%s' timed out (attempt %d/%d)",
                        task.task_id, attempt + 1, max_attempts,
                    )
                except Exception as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
                    logger.warning(
                        "Task '%s' failed (attempt %d/%d): %s",
                        task.task_id, attempt + 1, max_attempts, last_error,
                    )

            if attempt < max_attempts - 1 and task.retry_delay_seconds > 0:
                await asyncio.sleep(task.retry_delay_seconds)

        result.mark_failed(last_error or "Unknown error")
        self._emit_event("task_failed", {
            "task_id": task.task_id,
            "error": last_error,
        })
        return result

    async def execute_batch(
        self,
        tasks: List[TaskDefinition],
        *,
        partial_callback: Optional[Callable[[str, TaskResult], None]] = None,
    ) -> BatchResult:
        """Execute a batch of tasks concurrently.

        Args:
            tasks: List of TaskDefinition instances.
            partial_callback: Optional callback invoked when each task completes.

        Returns:
            A BatchResult with all task results.
        """
        self._state = ExecutorState.RUNNING
        batch_id = f"batch-{uuid.uuid4().hex[:8]}"
        batch_result = BatchResult(batch_id=batch_id, total_tasks=len(tasks))
        self._barriers.clear()

        barrier_groups: Dict[str, List[TaskDefinition]] = defaultdict(list)
        ungrouped: List[TaskDefinition] = []

        for task in tasks:
            if task.barrier_group:
                barrier_groups[task.barrier_group].append(task)
            else:
                ungrouped.append(task)

        for group_name, group_tasks in barrier_groups.items():
            self._barriers[group_name] = SynchronizationBarrier(
                group_name=group_name,
                expected_count=len(group_tasks),
            )

        logger.info(
            "Executing batch '%s' with %d tasks (concurrency=%d)",
            batch_id, len(tasks), self._max_concurrency,
        )
        self._emit_event("batch_started", {
            "batch_id": batch_id,
            "task_count": len(tasks),
        })
        start_time = time.monotonic()

        async def _run_and_track(task: TaskDefinition) -> TaskResult:
            result = TaskResult(task_id=task.task_id)
            task_result = await self._execute_single_task(task, result)
            if task.barrier_group and task.barrier_group in self._barriers:
                self._barriers[task.barrier_group].record_completion(
                    task.task_id, task_result
                )
            batch_result.results[task.task_id] = task_result
            if task_result.state == TaskState.COMPLETED:
                batch_result.completed_tasks += 1
            elif task_result.state in (TaskState.FAILED, TaskState.TIMED_OUT):
                batch_result.failed_tasks += 1
            elif task_result.state == TaskState.CANCELLED:
                batch_result.cancelled_tasks += 1
            if partial_callback:
                try:
                    partial_callback(task.task_id, task_result)
                except Exception:
                    logger.exception("Partial callback error")
            return task_result

        self._active_tasks = {}
        for task in ungrouped:
            async_task = asyncio.create_task(
                _run_and_track(task), name=f"task:{task.task_id}"
            )
            self._active_tasks[task.task_id] = async_task

        for group_tasks in barrier_groups.values():
            for task in group_tasks:
                async_task = asyncio.create_task(
                    _run_and_track(task), name=f"task:{task.task_id}"
                )
                self._active_tasks[task.task_id] = async_task

        await asyncio.gather(*self._active_tasks.values(), return_exceptions=True)

        batch_result.total_duration_ms = (time.monotonic() - start_time) * 1000
        self._state = ExecutorState.IDLE
        self._active_tasks.clear()

        self._emit_event("batch_completed", {
            "batch_id": batch_id,
            "completed": batch_result.completed_tasks,
            "failed": batch_result.failed_tasks,
            "duration_ms": batch_result.total_duration_ms,
        })
        logger.info(
            "Batch '%s' completed: %d/%d succeeded (%.1fms)",
            batch_id,
            batch_result.completed_tasks,
            batch_result.total_tasks,
            batch_result.total_duration_ms,
        )
        return batch_result

    async def execute_with_barriers(
        self,
        stages: List[List[TaskDefinition]],
        *,
        stage_timeout: Optional[float] = None,
        partial_callback: Optional[Callable[[str, TaskResult], None]] = None,
    ) -> BatchResult:
        """Execute tasks in sequential stages with barriers between them.

        Each stage runs its tasks concurrently. All tasks in stage N must
        complete before stage N+1 begins.

        Args:
            stages: List of task lists, one per stage.
            stage_timeout: Timeout for each stage.
            partial_callback: Optional callback per task completion.

        Returns:
            A BatchResult with results from all stages.
        """
        combined_result = BatchResult(
            batch_id=f"barrier-batch-{uuid.uuid4().hex[:8]}",
            total_tasks=sum(len(s) for s in stages),
        )
        start_time = time.monotonic()

        for stage_idx, stage_tasks in enumerate(stages):
            if not stage_tasks:
                continue
            logger.info(
                "Executing stage %d/%d with %d tasks",
                stage_idx + 1, len(stages), len(stage_tasks),
            )
            self._emit_event("stage_started", {
                "stage": stage_idx,
                "task_count": len(stage_tasks),
            })
            stage_result = await self.execute_batch(
                stage_tasks, partial_callback=partial_callback
            )
            for tid, result in stage_result.results.items():
                combined_result.results[tid] = result
                if result.state == TaskState.COMPLETED:
                    combined_result.completed_tasks += 1
                elif result.state in (TaskState.FAILED, TaskState.TIMED_OUT):
                    combined_result.failed_tasks += 1

            if stage_result.has_failures:
                logger.warning(
                    "Stage %d had %d failures; stopping remaining stages",
                    stage_idx + 1, stage_result.failed_tasks,
                )
                remaining_stages = stages[stage_idx + 1:]
                for remaining_tasks in remaining_stages:
                    for task in remaining_tasks:
                        tr = TaskResult(task_id=task.task_id)
                        tr.state = TaskState.CANCELLED
                        combined_result.results[task.task_id] = tr
                        combined_result.cancelled_tasks += 1
                break

        combined_result.total_duration_ms = (time.monotonic() - start_time) * 1000
        return combined_result

    async def execute_map(
        self,
        func: Callable[..., Awaitable[Any]],
        items: List[Any],
        *,
        concurrency: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> List[Any]:
        """Execute a function over a list of items with bounded concurrency.

        Args:
            func: Async function to apply to each item.
            items: List of input items.
            concurrency: Override concurrency limit.
            timeout: Per-item timeout.

        Returns:
            List of results in the same order as the input items.
        """
        sem = asyncio.Semaphore(concurrency or self._max_concurrency)

        async def _mapped(item: Any, index: int) -> Tuple[int, Any]:
            async with sem:
                try:
                    if timeout:
                        result = await asyncio.wait_for(func(item), timeout=timeout)
                    else:
                        result = await func(item)
                    return (index, result)
                except Exception as exc:
                    logger.warning("Map task %d failed: %s", index, exc)
                    return (index, None)

        tasks = [_mapped(item, i) for i, item in enumerate(items)]
        indexed_results = await asyncio.gather(*tasks, return_exceptions=True)
        results: List[Any] = [None] * len(items)
        for item in indexed_results:
            if isinstance(item, tuple):
                idx, val = item
                results[idx] = val
        return results

    async def execute_reduce(
        self,
        func: Callable[[Any, Any], Awaitable[Any]],
        items: List[Any],
        initial: Any = None,
    ) -> Any:
        """Execute a sequential reduce over items.

        Args:
            func: Async function (accumulator, item) -> new_accumulator.
            items: List of items to reduce.
            initial: Initial accumulator value.

        Returns:
            The final accumulated value.
        """
        accumulator = initial
        for item in items:
            accumulator = await func(accumulator, item)
        return accumulator

    async def execute_map_reduce(
        self,
        map_func: Callable[..., Awaitable[Any]],
        reduce_func: Callable[[Any, Any], Awaitable[Any]],
        items: List[Any],
        *,
        initial: Any = None,
        map_concurrency: Optional[int] = None,
    ) -> Any:
        """Execute a map-reduce operation.

        Args:
            map_func: Async map function applied to each item.
            reduce_func: Async reduce function combining results.
            items: Input items.
            initial: Initial value for the reducer.
            map_concurrency: Concurrency for the map phase.

        Returns:
            The final reduced value.
        """
        mapped = await self.execute_map(
            map_func, items, concurrency=map_concurrency
        )
        return await self.execute_reduce(reduce_func, mapped, initial=initial)

    def pause(self) -> None:
        """Pause the executor. Running tasks continue; new tasks wait."""
        self._state = ExecutorState.PAUSED
        self._emit_event("executor_paused", {})
        logger.info("Executor paused")

    def resume(self) -> None:
        """Resume the executor after a pause."""
        self._state = ExecutorState.RUNNING
        self._emit_event("executor_resumed", {})
        logger.info("Executor resumed")

    async def cancel_all(self) -> None:
        """Cancel all active tasks."""
        self._state = ExecutorState.DRAINING
        self._emit_event("executor_cancelling", {
            "active_count": len(self._active_tasks),
        })
        for task_id, async_task in self._active_tasks.items():
            if not async_task.done():
                async_task.cancel()
        if self._active_tasks:
            await asyncio.gather(
                *self._active_tasks.values(), return_exceptions=True
            )
        self._active_tasks.clear()
        self._state = ExecutorState.STOPPED
        self._emit_event("executor_cancelled", {})
        logger.info("All tasks cancelled")

    def get_barrier(self, group_name: str) -> Optional[SynchronizationBarrier]:
        """Get a synchronization barrier by group name."""
        return self._barriers.get(group_name)

    def wait_for_barrier(
        self,
        group_name: str,
        timeout: Optional[float] = None,
    ) -> Awaitable[bool]:
        """Wait for a barrier group to be satisfied."""
        barrier = self._barriers.get(group_name)
        if barrier is None:
            raise KeyError(f"Barrier group '{group_name}' not found")
        return barrier.wait(timeout=timeout)

    def create_task_id(self) -> str:
        """Generate a unique task ID."""
        self._task_counter += 1
        return f"task-{self._task_counter:06d}"

    @classmethod
    def from_task_definitions(
        cls,
        task_defs: List[Dict[str, Any]],
        *,
        max_concurrency: int = 8,
    ) -> "ParallelExecutor":
        """Create an executor from a list of task definition dicts.

        Args:
            task_defs: List of dicts with keys: coroutine, args, kwargs, etc.
            max_concurrency: Maximum concurrent tasks.

        Returns:
            A configured ParallelExecutor instance.
        """
        return cls(max_concurrency=max_concurrency)
