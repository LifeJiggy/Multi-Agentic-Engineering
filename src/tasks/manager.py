"""Task lifecycle manager for the Multi-Agent Engineering System.

TaskManager owns the full lifecycle of task objects: creation, state
transitions, queries, bulk operations, and event notification.  It acts as
the single entry-point that other subsystems (scheduler, tracker, queue)
delegate to when they need to mutate task state.
"""

from __future__ import annotations

import asyncio
import collections
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    Iterable,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
)

from .base import (
    DEFAULT_BATCH_SIZE,
    Task,
    TaskBatch,
    TaskEvent,
    TaskEventType,
    TaskListener,
    TaskPriority,
    TaskResult,
    TaskStatus,
    TaskSummary,
    TaskValidationError,
    create_task,
    validate_task,
    validate_transition,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class ManagerError(Exception):
    """Base exception for manager operations."""


class TaskNotFoundError(ManagerError):
    """Raised when a task id does not match any stored task."""


class InvalidTransitionError(ManagerError):
    """Raised when a requested state transition is not allowed."""


class DuplicateTaskError(ManagerError):
    """Raised when attempting to create a task with a duplicate id."""


class DependencyNotSatisfiedError(ManagerError):
    """Raised when a task has unfinished dependencies."""


# ---------------------------------------------------------------------------
# In-memory store
# ---------------------------------------------------------------------------


class InMemoryTaskStore:
    """Thread-safe, dictionary-backed task store.

    Suitable for single-process deployments and testing.  For distributed
    use-cases, swap in a Redis/Postgres-backed implementation that satisfies
    the :class:`TaskStore` protocol.
    """

    def __init__(self) -> None:
        self._tasks: Dict[str, Task] = {}
        self._lock = threading.RLock()
        self._created_count = 0
        self._updated_count = 0
        self._deleted_count = 0

    # -- TaskStore protocol ------------------------------------------------

    def save(self, task: Task) -> None:
        with self._lock:
            is_update = task.task_id in self._tasks
            self._tasks[task.task_id] = task
            if is_update:
                self._updated_count += 1
            else:
                self._created_count += 1

    def get(self, task_id: str) -> Optional[Task]:
        with self._lock:
            task = self._tasks.get(task_id)
            return task if task is not None else None

    def delete(self, task_id: str) -> bool:
        with self._lock:
            removed = self._tasks.pop(task_id, None)
            if removed is not None:
                self._deleted_count += 1
                return True
            return False

    def list_all(self) -> List[Task]:
        with self._lock:
            return list(self._tasks.values())

    def list_by_status(self, status: TaskStatus) -> List[Task]:
        with self._lock:
            return [t for t in self._tasks.values() if t.status == status]

    def list_by_assignee(self, assignee: str) -> List[Task]:
        with self._lock:
            return [t for t in self._tasks.values() if t.assigned_to == assignee]

    def list_by_group(self, group_id: str) -> List[Task]:
        with self._lock:
            return [t for t in self._tasks.values() if t.group_id == group_id]

    def list_by_priority(self, priority: TaskPriority) -> List[Task]:
        with self._lock:
            return [t for t in self._tasks.values() if t.priority == priority]

    def list_by_tag(self, tag: str) -> List[Task]:
        with self._lock:
            return [t for t in self._tasks.values() if tag in t.tags]

    def count(self) -> int:
        with self._lock:
            return len(self._tasks)

    def count_by_status(self) -> Dict[TaskStatus, int]:
        with self._lock:
            counter: Dict[TaskStatus, int] = {}
            for task in self._tasks.values():
                counter[task.status] = counter.get(task.status, 0) + 1
            return counter

    def clear(self) -> int:
        with self._lock:
            n = len(self._tasks)
            self._tasks.clear()
            return n

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "total": len(self._tasks),
                "created": self._created_count,
                "updated": self._updated_count,
                "deleted": self._deleted_count,
                "by_status": self.count_by_status(),
            }


# ---------------------------------------------------------------------------
# Composite listener
# ---------------------------------------------------------------------------


class CompositeTaskListener:
    """Broadcasts task events to multiple registered listeners."""

    def __init__(self) -> None:
        self._listeners: List[TaskListener] = []
        self._lock = threading.Lock()

    def add(self, listener: TaskListener) -> None:
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def remove(self, listener: TaskListener) -> None:
        with self._lock:
            try:
                self._listeners.remove(listener)
            except ValueError:
                pass

    def notify_created(self, task: Task) -> None:
        self._safe_call("on_task_created", task)

    def notify_state_changed(
        self, task: Task, old_status: TaskStatus, new_status: TaskStatus
    ) -> None:
        self._safe_call("on_task_state_changed", task, old_status, new_status)

    def notify_completed(self, task: Task, result: TaskResult) -> None:
        self._safe_call("on_task_completed", task, result)

    def notify_failed(self, task: Task, error: str) -> None:
        self._safe_call("on_task_failed", task, error)

    def notify_cancelled(self, task: Task) -> None:
        self._safe_call("on_task_cancelled", task)

    def _safe_call(self, method_name: str, *args: Any) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                getattr(listener, method_name)(*args)
            except Exception as exc:
                logger.warning(
                    "Listener %s.%s raised %s", type(listener).__name__,
                    method_name, exc, exc_info=True,
                )


# ---------------------------------------------------------------------------
# TaskManager
# ---------------------------------------------------------------------------


class TaskManager:
    """High-level façade for task lifecycle management.

    Typical usage::

        manager = TaskManager()
        task = manager.create_task("Build login page", priority=TaskPriority.HIGH)
        manager.start_task(task.task_id)
        manager.complete_task(task.task_id, TaskResult(data={"url": "/login"}))
    """

    def __init__(self, store: Optional[InMemoryTaskStore] = None) -> None:
        self._store = store or InMemoryTaskStore()
        self._listener = CompositeTaskListener()
        self._event_log: List[TaskEvent] = []
        self._lock = threading.RLock()
        self._transition_validators: Dict[
            Tuple[TaskStatus, TaskStatus], List[Callable[[Task, TaskStatus], bool]]
        ] = {}

    # -- Listener management -----------------------------------------------

    def add_listener(self, listener: TaskListener) -> None:
        self._listener.add(listener)

    def remove_listener(self, listener: TaskListener) -> None:
        self._listener.remove(listener)

    def add_transition_validator(
        self,
        from_status: TaskStatus,
        to_status: TaskStatus,
        validator: Callable[[Task, TaskStatus], bool],
    ) -> None:
        key = (from_status, to_status)
        self._transition_validators.setdefault(key, []).append(validator)

    # -- Task creation -----------------------------------------------------

    def create_task(
        self,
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
    ) -> Task:
        """Create a new task and persist it."""
        task = create_task(
            name,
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
        )
        errors = validate_task(task)
        if errors:
            raise TaskValidationError("; ".join(errors))
        self._store.save(task)
        self._emit_event(task, TaskEventType.CREATED)
        self._listener.notify_created(task)
        logger.info("Created task %s (%s)", task.task_id, name)
        return task

    def create_tasks_bulk(
        self, specs: List[Dict[str, Any]]
    ) -> List[Task]:
        """Create multiple tasks in one call.

        Each dict is forwarded as ``**kwargs`` to :meth:`create_task`.
        Errors are collected; valid tasks are still created.
        """
        tasks: List[Task] = []
        errors: List[Tuple[int, str]] = []
        for idx, spec in enumerate(specs):
            try:
                task = self.create_task(**spec)
                tasks.append(task)
            except Exception as exc:
                errors.append((idx, str(exc)))
        if errors:
            error_msgs = [f"  [{i}] {m}" for i, m in errors]
            logger.warning("Bulk create partial failure:\n%s", "\n".join(error_msgs))
        return tasks

    # -- Retrieval ---------------------------------------------------------

    def get_task(self, task_id: str) -> Task:
        task = self._store.get(task_id)
        if task is None:
            raise TaskNotFoundError(f"No task with id {task_id!r}")
        return task

    def get_tasks(self, task_ids: Sequence[str]) -> List[Task]:
        tasks: List[Task] = []
        for tid in task_ids:
            task = self._store.get(tid)
            if task is not None:
                tasks.append(task)
            else:
                logger.warning("Task %s not found during batch retrieval", tid)
        return tasks

    def task_exists(self, task_id: str) -> bool:
        return self._store.get(task_id) is not None

    # -- Queries -----------------------------------------------------------

    def list_tasks(self) -> List[Task]:
        return self._store.list_all()

    def list_by_status(self, *statuses: TaskStatus) -> List[Task]:
        if len(statuses) == 1:
            return self._store.list_by_status(statuses[0])
        result: List[Task] = []
        for status in statuses:
            result.extend(self._store.list_by_status(status))
        return result

    def list_by_assignee(self, assignee: str) -> List[Task]:
        return self._store.list_by_assignee(assignee)

    def list_by_priority(self, priority: TaskPriority) -> List[Task]:
        return self._store.list_by_priority(priority)

    def list_by_group(self, group_id: str) -> List[Task]:
        return self._store.list_by_group(group_id)

    def list_by_tag(self, tag: str) -> List[Task]:
        return self._store.list_by_tag(tag)

    def list_pending(self) -> List[Task]:
        return self._store.list_by_status(TaskStatus.PENDING)

    def list_running(self) -> List[Task]:
        return self._store.list_by_status(TaskStatus.RUNNING)

    def list_completed(self) -> List[Task]:
        return self._store.list_by_status(TaskStatus.COMPLETED)

    def list_failed(self) -> List[Task]:
        return self._store.list_by_status(TaskStatus.FAILED)

    def list_cancelled(self) -> List[Task]:
        return self._store.list_by_status(TaskStatus.CANCELLED)

    def search(
        self,
        *,
        name_contains: Optional[str] = None,
        statuses: Optional[List[TaskStatus]] = None,
        priorities: Optional[List[TaskPriority]] = None,
        assignees: Optional[List[str]] = None,
        tags: Optional[List[str]] = None,
        group_id: Optional[str] = None,
        created_after: Optional[datetime] = None,
        created_before: Optional[datetime] = None,
    ) -> List[Task]:
        """Multi-criteria search.  All filters are ANDed."""
        tasks = self._store.list_all()
        if statuses:
            status_set = set(statuses)
            tasks = [t for t in tasks if t.status in status_set]
        if priorities:
            prio_set = set(priorities)
            tasks = [t for t in tasks if t.priority in prio_set]
        if assignees:
            assignee_set = set(assignees)
            tasks = [t for t in tasks if t.assigned_to in assignee_set]
        if tags:
            tag_set = set(tags)
            tasks = [t for t in tasks if tag_set.issubset(t.tags)]
        if group_id:
            tasks = [t for t in tasks if t.group_id == group_id]
        if name_contains:
            needle = name_contains.lower()
            tasks = [
                t for t in tasks
                if needle in t.name.lower() or needle in t.description.lower()
            ]
        if created_after:
            tasks = [t for t in tasks if t.created_at >= created_after]
        if created_before:
            tasks = [t for t in tasks if t.created_at <= created_before]
        return tasks

    def summaries(self, task_ids: Optional[Sequence[str]] = None) -> List[TaskSummary]:
        """Build lightweight summaries for display."""
        tasks = self.get_tasks(task_ids) if task_ids else self.list_tasks()
        return [TaskSummary.from_task(t) for t in tasks]

    def count_by_status(self) -> Dict[TaskStatus, int]:
        return self._store.count_by_status()

    def stats(self) -> Dict[str, Any]:
        return self._store.stats()

    # -- State transitions -------------------------------------------------

    def _transition(self, task: Task, new_status: TaskStatus) -> None:
        """Internal: validate and apply a state transition."""
        old_status = task.status
        if not task.can_transition_to(new_status):
            raise InvalidTransitionError(
                f"Cannot transition {task.task_id} from "
                f"{old_status.value} to {new_status.value}"
            )
        key = (old_status, new_status)
        for validator in self._transition_validators.get(key, []):
            if not validator(task, new_status):
                raise InvalidTransitionError(
                    f"Custom validator rejected transition "
                    f"{old_status.value} -> {new_status.value} for {task.task_id}"
                )
        task.status = new_status
        task.updated_at = datetime.now(timezone.utc)
        self._store.save(task)
        self._emit_event(
            task, TaskEventType.PROGRESS_UPDATED,
            old_value=old_status.value, new_value=new_status.value,
        )
        self._listener.notify_state_changed(task, old_status, new_status)
        logger.info(
            "Task %s: %s -> %s", task.task_id, old_status.value, new_status.value,
        )

    def start_task(self, task_id: str) -> Task:
        """Transition PENDING/QUEUED -> RUNNING.

        If the task is still PENDING, it is first moved to QUEUED then RUNNING.
        """
        task = self.get_task(task_id)
        self._check_dependencies_met(task)
        if task.status == TaskStatus.PENDING:
            self._transition(task, TaskStatus.QUEUED)
        self._transition(task, TaskStatus.RUNNING)
        task.started_at = datetime.now(timezone.utc)
        self._store.save(task)
        return task

    def pause_task(self, task_id: str) -> Task:
        """Transition RUNNING -> PAUSED."""
        task = self.get_task(task_id)
        self._transition(task, TaskStatus.PAUSED)
        return task

    def resume_task(self, task_id: str) -> Task:
        """Transition PAUSED -> RUNNING."""
        task = self.get_task(task_id)
        self._transition(task, TaskStatus.RUNNING)
        return task

    def complete_task(self, task_id: str, result: Optional[TaskResult] = None) -> Task:
        """Transition RUNNING -> COMPLETED with optional result."""
        task = self.get_task(task_id)
        self._transition(task, TaskStatus.COMPLETED)
        task.result = result or TaskResult(success=True)
        task.completed_at = datetime.now(timezone.utc)
        self._store.save(task)
        self._listener.notify_completed(task, task.result)
        return task

    def fail_task(self, task_id: str, error: str) -> Task:
        """Transition RUNNING/PAUSED -> FAILED.

        If retries remain, the task is moved to PENDING instead so it can be
        re-queued.
        """
        task = self.get_task(task_id)
        task.error = error
        if task.retry_count < task.max_retries:
            task.retry_count += 1
            self._transition(task, TaskStatus.PENDING)
            self._emit_event(
                task, TaskEventType.RETRYING,
                new_value=str(task.retry_count),
            )
            logger.info(
                "Task %s retrying (%d/%d): %s",
                task.task_id, task.retry_count, task.max_retries, error,
            )
        else:
            self._transition(task, TaskStatus.FAILED)
            task.completed_at = datetime.now(timezone.utc)
            self._store.save(task)
            self._listener.notify_failed(task, error)
        return task

    def cancel_task(self, task_id: str) -> Task:
        """Cancel a task (non-terminal states -> CANCELLED)."""
        task = self.get_task(task_id)
        self._transition(task, TaskStatus.CANCELLED)
        task.completed_at = datetime.now(timezone.utc)
        self._store.save(task)
        self._listener.notify_cancelled(task)
        return task

    def queue_task(self, task_id: str) -> Task:
        """Transition PENDING/BLOCKED -> QUEUED."""
        task = self.get_task(task_id)
        self._transition(task, TaskStatus.QUEUED)
        return task

    def block_task(self, task_id: str) -> Task:
        """Transition PENDING/QUEUED/RUNNING -> BLOCKED."""
        task = self.get_task(task_id)
        self._transition(task, TaskStatus.BLOCKED)
        return task

    # -- Bulk operations ---------------------------------------------------

    def cancel_tasks(self, task_ids: Sequence[str]) -> List[Task]:
        """Cancel multiple tasks.  Returns successfully cancelled tasks."""
        cancelled: List[Task] = []
        for tid in task_ids:
            try:
                task = self.cancel_task(tid)
                cancelled.append(task)
            except (TaskNotFoundError, InvalidTransitionError) as exc:
                logger.warning("Cannot cancel task %s: %s", tid, exc)
        return cancelled

    def cancel_all(self) -> int:
        """Cancel every non-terminal task.  Returns count cancelled."""
        count = 0
        for task in self.list_tasks():
            if not task.is_terminal():
                try:
                    self.cancel_task(task.task_id)
                    count += 1
                except InvalidTransitionError:
                    pass
        return count

    def start_tasks(self, task_ids: Sequence[str]) -> List[Task]:
        """Start multiple tasks."""
        started: List[Task] = []
        for tid in task_ids:
            try:
                task = self.start_task(tid)
                started.append(task)
            except (TaskNotFoundError, InvalidTransitionError, DependencyNotSatisfiedError) as exc:
                logger.warning("Cannot start task %s: %s", tid, exc)
        return started

    def complete_tasks(
        self, task_ids: Sequence[str], result: Optional[TaskResult] = None
    ) -> List[Task]:
        """Complete multiple tasks with the same result."""
        completed: List[Task] = []
        for tid in task_ids:
            try:
                task = self.complete_task(tid, result)
                completed.append(task)
            except (TaskNotFoundError, InvalidTransitionError) as exc:
                logger.warning("Cannot complete task %s: %s", tid, exc)
        return completed

    def retry_all_failed(self) -> List[Task]:
        """Reset all FAILED tasks back to PENDING (if retries remain)."""
        reset: List[Task] = []
        for task in self.list_failed():
            if task.retry_count < task.max_retries:
                task.status = TaskStatus.PENDING
                task.updated_at = datetime.now(timezone.utc)
                self._store.save(task)
                reset.append(task)
                logger.info("Reset task %s to PENDING for retry", task.task_id)
        return reset

    # -- Dependency checks -------------------------------------------------

    def _check_dependencies_met(self, task: Task) -> None:
        for dep_id in task.dependencies:
            dep_task = self._store.get(dep_id)
            if dep_task is None:
                raise DependencyNotSatisfiedError(
                    f"Dependency {dep_id!r} does not exist"
                )
            if dep_task.status != TaskStatus.COMPLETED:
                raise DependencyNotSatisfiedError(
                    f"Dependency {dep_id!r} is not completed "
                    f"(status={dep_task.status.value})"
                )

    def get_unmet_dependencies(self, task_id: str) -> List[str]:
        """Return dependency ids that are not yet COMPLETED."""
        task = self.get_task(task_id)
        unmet: List[str] = []
        for dep_id in task.dependencies:
            dep_task = self._store.get(dep_id)
            if dep_task is None or dep_task.status != TaskStatus.COMPLETED:
                unmet.append(dep_id)
        return unmet

    def get_dependents(self, task_id: str) -> List[Task]:
        """Return all tasks that depend on the given task."""
        all_tasks = self._store.list_all()
        return [t for t in all_tasks if task_id in t.dependencies]

    # -- Assignment --------------------------------------------------------

    def assign_task(self, task_id: str, agent_id: str) -> Task:
        task = self.get_task(task_id)
        old_assignee = task.assigned_to
        task.assigned_to = agent_id
        task.updated_at = datetime.now(timezone.utc)
        self._store.save(task)
        self._emit_event(
            task, TaskEventType.ASSIGNED,
            old_value=old_assignee, new_value=agent_id,
        )
        return task

    def unassign_task(self, task_id: str) -> Task:
        task = self.get_task(task_id)
        old_assignee = task.assigned_to
        task.assigned_to = None
        task.updated_at = datetime.now(timezone.utc)
        self._store.save(task)
        self._emit_event(
            task, TaskEventType.UNASSIGNED,
            old_value=old_assignee, new_value=None,
        )
        return task

    def get_workload(self) -> Dict[str, int]:
        """Count running tasks per assignee."""
        running = self._store.list_by_status(TaskStatus.RUNNING)
        workload: Dict[str, int] = {}
        for task in running:
            agent = task.assigned_to or "__unassigned__"
            workload[agent] = workload.get(agent, 0) + 1
        return workload

    # -- Tagging -----------------------------------------------------------

    def add_tag(self, task_id: str, tag: str) -> Task:
        task = self.get_task(task_id)
        task.tags.add(tag)
        task.updated_at = datetime.now(timezone.utc)
        self._store.save(task)
        return task

    def remove_tag(self, task_id: str, tag: str) -> Task:
        task = self.get_task(task_id)
        task.tags.discard(tag)
        task.updated_at = datetime.now(timezone.utc)
        self._store.save(task)
        return task

    # -- Priority ----------------------------------------------------------

    def set_priority(self, task_id: str, priority: TaskPriority) -> Task:
        task = self.get_task(task_id)
        old = task.priority
        task.priority = priority
        task.updated_at = datetime.now(timezone.utc)
        self._store.save(task)
        self._emit_event(
            task, TaskEventType.PRIORITY_CHANGED,
            old_value=old.name, new_value=priority.name,
        )
        return task

    # -- Dependencies ------------------------------------------------------

    def add_dependency(self, task_id: str, dependency_id: str) -> Task:
        if task_id == dependency_id:
            raise TaskValidationError("A task cannot depend on itself")
        task = self.get_task(task_id)
        self.get_task(dependency_id)  # validate existence
        task.dependencies.add(dependency_id)
        task.updated_at = datetime.now(timezone.utc)
        self._store.save(task)
        self._emit_event(
            task, TaskEventType.DEPENDENCY_ADDED, new_value=dependency_id,
        )
        return task

    def remove_dependency(self, task_id: str, dependency_id: str) -> Task:
        task = self.get_task(task_id)
        task.dependencies.discard(dependency_id)
        task.updated_at = datetime.now(timezone.utc)
        self._store.save(task)
        self._emit_event(
            task, TaskEventType.DEPENDENCY_REMOVED, new_value=dependency_id,
        )
        return task

    # -- Metadata / extras -------------------------------------------------

    def set_metadata(self, task_id: str, key: str, value: Any) -> Task:
        task = self.get_task(task_id)
        task.metadata[key] = value
        task.updated_at = datetime.now(timezone.utc)
        self._store.save(task)
        return task

    def get_metadata(self, task_id: str, key: str, default: Any = None) -> Any:
        task = self.get_task(task_id)
        return task.metadata.get(key, default)

    # -- Deletion ----------------------------------------------------------

    def delete_task(self, task_id: str) -> bool:
        task = self.get_task(task_id)
        if not task.is_terminal():
            raise InvalidTransitionError(
                "Cannot delete a non-terminal task; cancel or complete it first"
            )
        removed = self._store.delete(task_id)
        if removed:
            logger.info("Deleted task %s", task_id)
        return removed

    def purge(self) -> int:
        """Delete all terminal tasks."""
        count = 0
        for task in self.list_tasks():
            if task.is_terminal():
                self._store.delete(task.task_id)
                count += 1
        return count

    # -- Event log ---------------------------------------------------------

    def get_events(
        self,
        task_id: Optional[str] = None,
        event_type: Optional[TaskEventType] = None,
        limit: int = 100,
    ) -> List[TaskEvent]:
        events = self._event_log
        if task_id:
            events = [e for e in events if e.task_id == task_id]
        if event_type:
            events = [e for e in events if e.event_type == event_type]
        return events[-limit:]

    def _emit_event(
        self,
        task: Task,
        event_type: TaskEventType,
        old_value: Optional[str] = None,
        new_value: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> TaskEvent:
        event = TaskEvent(
            task_id=task.task_id,
            event_type=event_type,
            old_value=old_value,
            new_value=new_value,
            metadata=metadata or {},
        )
        with self._lock:
            self._event_log.append(event)
        return event

    # -- Snapshot ----------------------------------------------------------

    def snapshot(self) -> Dict[str, Any]:
        """Return a full manager snapshot for debugging / persistence."""
        tasks = self._store.list_all()
        return {
            "task_count": len(tasks),
            "tasks": {t.task_id: t.to_dict() for t in tasks},
            "stats": self._store.stats(),
            "event_count": len(self._event_log),
        }


# ---------------------------------------------------------------------------
# Async wrapper
# ---------------------------------------------------------------------------


class AsyncTaskManager:
    """Thin async wrapper around :class:`TaskManager`.

    Runs the synchronous TaskManager in a thread pool so callers can use
    ``await`` syntax in async frameworks (FastAPI, asyncio, etc.).
    """

    def __init__(self, manager: Optional[TaskManager] = None) -> None:
        self._manager = manager or TaskManager()
        self._pool = ThreadPoolExecutor(max_workers=4)

    @property
    def sync(self) -> TaskManager:
        return self._manager

    async def create_task(self, name: str, **kwargs: Any) -> Task:
        return await asyncio.get_event_loop().run_in_executor(
            self._pool, lambda: self._manager.create_task(name, **kwargs)
        )

    async def get_task(self, task_id: str) -> Task:
        return await asyncio.get_event_loop().run_in_executor(
            self._pool, lambda: self._manager.get_task(task_id)
        )

    async def start_task(self, task_id: str) -> Task:
        return await asyncio.get_event_loop().run_in_executor(
            self._pool, lambda: self._manager.start_task(task_id)
        )

    async def complete_task(
        self, task_id: str, result: Optional[TaskResult] = None
    ) -> Task:
        return await asyncio.get_event_loop().run_in_executor(
            self._pool, lambda: self._manager.complete_task(task_id, result)
        )

    async def fail_task(self, task_id: str, error: str) -> Task:
        return await asyncio.get_event_loop().run_in_executor(
            self._pool, lambda: self._manager.fail_task(task_id, error)
        )

    async def cancel_task(self, task_id: str) -> Task:
        return await asyncio.get_event_loop().run_in_executor(
            self._pool, lambda: self._manager.cancel_task(task_id)
        )

    async def list_tasks(self) -> List[Task]:
        return await asyncio.get_event_loop().run_in_executor(
            self._pool, lambda: self._manager.list_tasks()
        )

    async def search(self, **kwargs: Any) -> List[Task]:
        return await asyncio.get_event_loop().run_in_executor(
            self._pool, lambda: self._manager.search(**kwargs)
        )

    async def cancel_all(self) -> int:
        return await asyncio.get_event_loop().run_in_executor(
            self._pool, lambda: self._manager.cancel_all()
        )

    async def stats(self) -> Dict[str, Any]:
        return await asyncio.get_event_loop().run_in_executor(
            self._pool, lambda: self._manager.stats()
        )

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False)


__all__ = [
    "TaskManager",
    "AsyncTaskManager",
    "InMemoryTaskStore",
    "CompositeTaskListener",
    "ManagerError",
    "TaskNotFoundError",
    "InvalidTransitionError",
    "DuplicateTaskError",
    "DependencyNotSatisfiedError",
]
