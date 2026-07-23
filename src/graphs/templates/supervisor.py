"""Supervisor graph pattern for the Multi-Agent Engineering System.

Implements a supervisor-worker pattern where a central supervisor
agent coordinates and delegates tasks to specialized worker agents.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set

logger = logging.getLogger(__name__)


class SupervisorState(Enum):
    """State of the supervisor."""

    IDLE = "idle"
    PLANNING = "planning"
    DELEGATING = "delegating"
    MONITORING = "monitoring"
    AGGREGATING = "aggregating"
    COMPLETED = "completed"
    ERROR = "error"


class WorkerStatus(Enum):
    """Status of a worker agent."""

    IDLE = "idle"
    ASSIGNED = "assigned"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMEOUT = "timeout"


@dataclass
class WorkerConfig:
    """Configuration for a worker agent."""

    worker_id: str
    name: str
    capabilities: List[str] = field(default_factory=list)
    max_concurrent_tasks: int = 1
    timeout_seconds: float = 120.0
    max_retries: int = 1
    priority: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class TaskAssignment:
    """A task assigned to a worker."""

    task_id: str
    worker_id: str
    task_data: Dict[str, Any] = field(default_factory=dict)
    status: WorkerStatus = WorkerStatus.IDLE
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    retry_count: int = 0

    @property
    def duration_ms(self) -> float:
        """Calculate task duration."""
        if self.start_time is None:
            return 0.0
        end = self.end_time or time.monotonic()
        return (end - self.start_time) * 1000

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the assignment."""
        return {
            "task_id": self.task_id,
            "worker_id": self.worker_id,
            "status": self.status.value,
            "duration_ms": self.duration_ms,
            "retry_count": self.retry_count,
            "error": self.error,
        }


@dataclass
class SupervisorConfig:
    """Configuration for the supervisor graph."""

    graph_id: str
    name: str
    description: str = ""
    max_workers: int = 8
    max_concurrent_tasks: int = 16
    planning_timeout: float = 30.0
    aggregation_timeout: float = 30.0
    global_timeout: float = 600.0
    auto_retry_failed: bool = True
    worker_selection: str = "round_robin"


@dataclass
class SupervisorResult:
    """Result of a supervisor execution."""

    graph_id: str = ""
    success: bool = True
    final_output: Dict[str, Any] = field(default_factory=dict)
    task_assignments: List[TaskAssignment] = field(default_factory=list)
    total_duration_ms: float = 0.0
    tasks_assigned: int = 0
    tasks_completed: int = 0
    tasks_failed: int = 0
    errors: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the result."""
        return {
            "graph_id": self.graph_id,
            "success": self.success,
            "tasks_assigned": self.tasks_assigned,
            "tasks_completed": self.tasks_completed,
            "tasks_failed": self.tasks_failed,
            "total_duration_ms": self.total_duration_ms,
        }


class SupervisorGraph:
    """Supervisor-worker pattern for coordinated multi-agent execution.

    A central supervisor decomposes a task into subtasks, assigns them
    to specialized workers, monitors progress, and aggregates results.

    Example:
        >>> supervisor = SupervisorGraph.create("code-review", name="Code Reviewer")
        >>> supervisor.add_worker(WorkerConfig(
        ...     worker_id="reviewer-security",
        ...     name="Security Reviewer",
        ...     capabilities=["security", "vulnerability"],
        ... ))
        >>> result = await supervisor.execute({"task": "Review this code"})
    """

    def __init__(self, config: Optional[SupervisorConfig] = None) -> None:
        self._config = config or SupervisorConfig(
            graph_id=f"supervisor-{uuid.uuid4().hex[:8]}",
            name="Unnamed Supervisor",
        )
        self._workers: Dict[str, WorkerConfig] = {}
        self._worker_executors: Dict[str, Callable[..., Any]] = {}
        self._planner: Optional[Callable[[Dict[str, Any]], List[Dict[str, Any]]]] = None
        self._aggregator: Optional[Callable[[List[Dict[str, Any]]], Dict[str, Any]]] = None
        self._task_decomposer: Optional[Callable[[Dict[str, Any]], List[Dict[str, Any]]]] = None
        self._state = SupervisorState.IDLE
        self._execution_count = 0
        self._last_result: Optional[SupervisorResult] = None
        self._event_handlers: List[Callable[[str, Dict[str, Any]], None]] = []

    @property
    def graph_id(self) -> str:
        """Return the graph identifier."""
        return self._config.graph_id

    @property
    def name(self) -> str:
        """Return the supervisor name."""
        return self._config.name

    @property
    def state(self) -> SupervisorState:
        """Return the current state."""
        return self._state

    @property
    def worker_count(self) -> int:
        """Return the number of registered workers."""
        return len(self._workers)

    @property
    def worker_ids(self) -> List[str]:
        """Return all worker IDs."""
        return list(self._workers.keys())

    def on_event(self, handler: Callable[[str, Dict[str, Any]], None]) -> None:
        """Register an event handler."""
        self._event_handlers.append(handler)

    def _emit_event(self, event_type: str, data: Optional[Dict[str, Any]] = None) -> None:
        """Emit an event."""
        for handler in self._event_handlers:
            try:
                handler(event_type, data or {})
            except Exception:
                logger.exception("Event handler error for %s", event_type)

    def add_worker(
        self,
        config: WorkerConfig,
        *,
        executor: Optional[Callable[..., Any]] = None,
    ) -> None:
        """Register a worker agent.

        Args:
            config: Worker configuration.
            executor: Optional callable that executes tasks for this worker.
        """
        self._workers[config.worker_id] = config
        if executor:
            self._worker_executors[config.worker_id] = executor
        logger.debug("Added worker '%s' (%s)", config.worker_id, config.name)

    def remove_worker(self, worker_id: str) -> bool:
        """Remove a worker."""
        if worker_id in self._workers:
            del self._workers[worker_id]
            self._worker_executors.pop(worker_id, None)
            return True
        return False

    def set_planner(
        self, planner: Callable[[Dict[str, Any]], List[Dict[str, Any]]]
    ) -> None:
        """Set the task planner function.

        The planner receives the input task and returns a list of
        subtask dictionaries.
        """
        self._planner = planner

    def set_task_decomposer(
        self, decomposer: Callable[[Dict[str, Any]], List[Dict[str, Any]]]
    ) -> None:
        """Set an alternative task decomposer."""
        self._task_decomposer = decomposer

    def set_aggregator(
        self, aggregator: Callable[[List[Dict[str, Any]]], Dict[str, Any]]
    ) -> None:
        """Set the result aggregator function.

        The aggregator receives a list of task results and returns
        the combined output.
        """
        self._aggregator = aggregator

    def set_worker_executor(
        self, worker_id: str, executor: Callable[..., Any]
    ) -> None:
        """Set or update the executor for a specific worker."""
        self._worker_executors[worker_id] = executor

    def _select_worker(self, task: Dict[str, Any]) -> Optional[str]:
        """Select the best worker for a task."""
        task_capabilities = set(task.get("capabilities", []))
        available_workers: List[WorkerConfig] = []

        for wid, wconfig in self._workers.items():
            if task_capabilities and not task_capabilities.intersection(set(wconfig.capabilities)):
                continue
            available_workers.append(wconfig)

        if not available_workers:
            available_workers = list(self._workers.values())

        if not available_workers:
            return None

        if self._config.worker_selection == "round_robin":
            available_workers.sort(key=lambda w: w.worker_id)
            return available_workers[0].worker_id
        elif self._config.worker_selection == "priority":
            available_workers.sort(key=lambda w: -w.priority)
            return available_workers[0].worker_id
        elif self._config.worker_selection == "least_loaded":
            return available_workers[0].worker_id
        return available_workers[0].worker_id

    def _default_planner(self, task: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Default planner: creates a single subtask from the input."""
        return [{"task_id": str(uuid.uuid4())[:8], "data": task}]

    def _default_aggregator(self, results: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Default aggregator: merges all results into a single dict."""
        combined: Dict[str, Any] = {}
        for result in results:
            if isinstance(result, dict):
                combined.update(result)
        return combined

    async def _execute_worker_task(
        self,
        worker_id: str,
        task: Dict[str, Any],
        timeout: float,
    ) -> Dict[str, Any]:
        """Execute a task on a specific worker."""
        executor = self._worker_executors.get(worker_id)
        if executor is None:
            raise RuntimeError(f"No executor registered for worker '{worker_id}'")
        if asyncio.iscoroutinefunction(executor):
            return await asyncio.wait_for(executor(task), timeout=timeout)
        else:
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, executor, task)

    async def _plan_tasks(self, input_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Plan the decomposition of input into subtasks."""
        decomposer = self._task_decomposer or self._planner or self._default_planner
        try:
            if asyncio.iscoroutinefunction(decomposer):
                tasks = await asyncio.wait_for(
                    decomposer(input_data), timeout=self._config.planning_timeout
                )
            else:
                tasks = decomposer(input_data)
            return tasks
        except Exception as exc:
            logger.error("Task planning failed: %s", exc)
            return [{"task_id": str(uuid.uuid4())[:8], "data": input_data}]

    async def _aggregate_results(
        self, assignments: List[TaskAssignment]
    ) -> Dict[str, Any]:
        """Aggregate results from completed tasks."""
        aggregator = self._aggregator or self._default_aggregator
        successful_results = [
            a.result for a in assignments if a.status == WorkerStatus.COMPLETED and a.result
        ]
        try:
            if asyncio.iscoroutinefunction(aggregator):
                return await asyncio.wait_for(
                    aggregator(successful_results), timeout=self._config.aggregation_timeout
                )
            else:
                return aggregator(successful_results)
        except Exception as exc:
            logger.error("Aggregation failed: %s", exc)
            return {"results": successful_results}

    async def execute(
        self, input_data: Optional[Dict[str, Any]] = None
    ) -> SupervisorResult:
        """Execute the full supervisor workflow.

        Args:
            input_data: Initial task input.

        Returns:
            SupervisorResult with aggregated output and task details.
        """
        result = SupervisorResult(graph_id=self._config.graph_id)
        start_time = time.monotonic()
        input_data = input_data or {}

        self._state = SupervisorState.PLANNING
        self._emit_event("planning_started", {"input_keys": list(input_data.keys())})

        subtasks = await self._plan_tasks(input_data)
        self._emit_event("planning_completed", {"task_count": len(subtasks)})

        self._state = SupervisorState.DELEGATING
        assignments: List[TaskAssignment] = []
        for subtask in subtasks:
            worker_id = self._select_worker(subtask)
            if worker_id is None:
                result.errors.append(f"No worker available for task {subtask.get('task_id')}")
                continue
            assignment = TaskAssignment(
                task_id=subtask.get("task_id", str(uuid.uuid4())[:8]),
                worker_id=worker_id,
                task_data=subtask,
            )
            assignments.append(assignment)
            result.tasks_assigned += 1

        self._emit_event("delegation_completed", {"assignments": len(assignments)})

        self._state = SupervisorState.MONITORING
        sem = asyncio.Semaphore(self._config.max_concurrent_tasks)

        async def _run_assignment(assignment: TaskAssignment) -> None:
            async with sem:
                assignment.status = WorkerStatus.RUNNING
                assignment.start_time = time.monotonic()
                worker_config = self._workers.get(assignment.worker_id)
                timeout = worker_config.timeout_seconds if worker_config else 60.0

                try:
                    output = await self._execute_worker_task(
                        assignment.worker_id, assignment.task_data, timeout
                    )
                    assignment.result = output
                    assignment.status = WorkerStatus.COMPLETED
                    result.tasks_completed += 1
                except asyncio.TimeoutError:
                    assignment.status = WorkerStatus.TIMEOUT
                    assignment.error = f"Worker timed out after {timeout}s"
                    result.tasks_failed += 1
                except Exception as exc:
                    assignment.status = WorkerStatus.FAILED
                    assignment.error = str(exc)
                    result.tasks_failed += 1
                    logger.warning("Worker '%s' failed: %s", assignment.worker_id, exc)
                finally:
                    assignment.end_time = time.monotonic()

        tasks = [_run_assignment(a) for a in assignments]
        await asyncio.gather(*tasks, return_exceptions=True)

        self._state = SupervisorState.AGGREGATING
        self._emit_event("aggregation_started", {
            "completed": result.tasks_completed,
            "failed": result.tasks_failed,
        })

        result.final_output = await self._aggregate_results(assignments)
        result.task_assignments = assignments

        result.total_duration_ms = (time.monotonic() - start_time) * 1000
        result.success = result.tasks_failed == 0
        self._state = SupervisorState.COMPLETED if result.success else SupervisorState.ERROR

        self._emit_event("execution_completed", result.to_dict())
        self._execution_count += 1
        self._last_result = result

        logger.info(
            "Supervisor '%s' completed: %d/%d tasks succeeded (%.1fms)",
            self.graph_id, result.tasks_completed, result.tasks_assigned,
            result.total_duration_ms,
        )
        return result

    def get_worker_stats(self) -> Dict[str, Dict[str, Any]]:
        """Get statistics for each worker."""
        stats: Dict[str, Dict[str, Any]] = {}
        for wid, wconfig in self._workers.items():
            stats[wid] = {
                "name": wconfig.name,
                "capabilities": wconfig.capabilities,
                "priority": wconfig.priority,
                "has_executor": wid in self._worker_executors,
            }
        return stats

    def get_stats(self) -> Dict[str, Any]:
        """Return supervisor statistics."""
        return {
            "graph_id": self.graph_id,
            "name": self.name,
            "state": self._state.value,
            "worker_count": self.worker_count,
            "execution_count": self._execution_count,
        }

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the configuration."""
        return {
            "graph_id": self.graph_id,
            "name": self._config.name,
            "description": self._config.description,
            "workers": {
                wid: {
                    "name": wc.name,
                    "capabilities": wc.capabilities,
                    "priority": wc.priority,
                }
                for wid, wc in self._workers.items()
            },
            "max_workers": self._config.max_workers,
            "max_concurrent_tasks": self._config.max_concurrent_tasks,
        }

    @classmethod
    def create(
        cls,
        graph_id: Optional[str] = None,
        *,
        name: str = "Unnamed Supervisor",
        **kwargs: Any,
    ) -> "SupervisorGraph":
        """Factory method to create a SupervisorGraph."""
        config = SupervisorConfig(
            graph_id=graph_id or f"supervisor-{uuid.uuid4().hex[:8]}",
            name=name,
            **kwargs,
        )
        return cls(config)

    def __repr__(self) -> str:
        return (
            f"SupervisorGraph(id={self.graph_id!r}, name={self.name!r}, "
            f"workers={self.worker_count})"
        )
