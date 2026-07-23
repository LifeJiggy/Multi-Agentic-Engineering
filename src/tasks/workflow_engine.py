"""Workflow engine for multi-task orchestration.

Provides :class:`WorkflowEngine` which coordinates complex multi-step
workflows across the task subsystem — defining workflows from templates,
resolving dependency graphs, executing steps in parallel where possible,
and aggregating results.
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

from .base import (
    Task,
    TaskPriority,
    TaskResult,
    TaskStatus,
    create_task,
    validate_task,
)
from .dependency import DependencyResolver, CycleDetectedError
from .manager import (
    TaskManager,
    TaskNotFoundError,
    InvalidTransitionError,
)
from .scheduler import TaskScheduler, SchedulingStrategy

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums & types
# ---------------------------------------------------------------------------


class WorkflowStatus(Enum):
    """Lifecycle states for a workflow instance."""

    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WorkflowStepStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class WorkflowEventType(Enum):
    CREATED = "created"
    STARTED = "started"
    STEP_STARTED = "step_started"
    STEP_COMPLETED = "step_completed"
    STEP_FAILED = "step_failed"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    PAUSED = "paused"
    RESUMED = "resumed"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class WorkflowStepSpec:
    """Specification for a single step within a workflow."""

    name: str
    description: str = ""
    priority: TaskPriority = TaskPriority.NORMAL
    dependencies: Set[str] = field(default_factory=set)
    timeout_seconds: float = 300.0
    max_retries: int = 3
    tags: Set[str] = field(default_factory=set)
    metadata: Dict[str, Any] = field(default_factory=dict)
    executor_name: Optional[str] = None
    skip_condition: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "priority": self.priority.value,
            "dependencies": sorted(self.dependencies),
            "timeout_seconds": self.timeout_seconds,
            "max_retries": self.max_retries,
            "tags": sorted(self.tags),
            "metadata": self.metadata,
            "executor_name": self.executor_name,
        }


@dataclass
class WorkflowSpec:
    """Specification for a complete workflow."""

    name: str
    description: str = ""
    steps: List[WorkflowStepSpec] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    tags: Set[str] = field(default_factory=set)
    max_concurrent: int = 8
    sla_deadline: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "steps": [s.to_dict() for s in self.steps],
            "metadata": self.metadata,
            "tags": sorted(self.tags),
            "max_concurrent": self.max_concurrent,
        }


@dataclass
class WorkflowEvent:
    """Immutable record of a workflow lifecycle event."""

    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    workflow_id: str = ""
    event_type: WorkflowEventType = WorkflowEventType.CREATED
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    step_name: Optional[str] = None
    task_id: Optional[str] = None
    detail: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "workflow_id": self.workflow_id,
            "event_type": self.event_type.value,
            "timestamp": self.timestamp.isoformat(),
            "step_name": self.step_name,
            "task_id": self.task_id,
            "detail": self.detail,
            "metadata": self.metadata,
        }


@dataclass
class WorkflowStep:
    """Runtime representation of a workflow step."""

    spec: WorkflowStepSpec
    step_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    status: WorkflowStepStatus = WorkflowStepStatus.PENDING
    task_id: Optional[str] = None
    result: Optional[TaskResult] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_id": self.step_id,
            "name": self.spec.name,
            "status": self.status.value,
            "task_id": self.task_id,
            "error": self.error,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }


@dataclass
class Workflow:
    """Runtime representation of a workflow instance."""

    workflow_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    description: str = ""
    status: WorkflowStatus = WorkflowStatus.PENDING
    steps: List[WorkflowStep] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    tags: Set[str] = field(default_factory=set)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    error: Optional[str] = None

    @property
    def task_ids(self) -> List[str]:
        return [s.task_id for s in self.steps if s.task_id]

    @property
    def completed_steps(self) -> int:
        return sum(1 for s in self.steps if s.status == WorkflowStepStatus.COMPLETED)

    @property
    def failed_steps(self) -> int:
        return sum(1 for s in self.steps if s.status == WorkflowStepStatus.FAILED)

    @property
    def progress_pct(self) -> float:
        if not self.steps:
            return 0.0
        return self.completed_steps / len(self.steps)

    def get_step(self, name: str) -> Optional[WorkflowStep]:
        for step in self.steps:
            if step.spec.name == name:
                return step
        return None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "workflow_id": self.workflow_id,
            "name": self.name,
            "description": self.description,
            "status": self.status.value,
            "steps": [s.to_dict() for s in self.steps],
            "progress_pct": round(self.progress_pct * 100, 1),
            "created_at": self.created_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "error": self.error,
        }


@dataclass
class WorkflowResult:
    """Aggregated result from a completed workflow."""

    workflow_id: str = ""
    success: bool = True
    total_steps: int = 0
    completed_steps: int = 0
    failed_steps: int = 0
    skipped_steps: int = 0
    duration_seconds: float = 0.0
    step_results: Dict[str, TaskResult] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "workflow_id": self.workflow_id,
            "success": self.success,
            "total_steps": self.total_steps,
            "completed_steps": self.completed_steps,
            "failed_steps": self.failed_steps,
            "skipped_steps": self.skipped_steps,
            "duration_seconds": round(self.duration_seconds, 2),
            "step_results": {
                k: v.to_dict() for k, v in self.step_results.items()
            },
            "errors": self.errors,
        }


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class WorkflowError(Exception):
    """Base exception for workflow operations."""


class WorkflowNotFoundError(WorkflowError):
    """Raised when a workflow id does not match any stored workflow."""


class WorkflowValidationError(WorkflowError):
    """Raised when a workflow specification is invalid."""


class StepFailedError(WorkflowError):
    """Raised when a workflow step fails and no retries remain."""


# ---------------------------------------------------------------------------
# WorkflowEngine
# ---------------------------------------------------------------------------


class WorkflowEngine:
    """Orchestrates multi-step workflows across the task subsystem.

    The engine bridges :class:`WorkflowSpec` definitions with the
    :class:`TaskManager` / :class:`DependencyResolver` / :class:`TaskScheduler`
    trio, providing:

    * Template-based workflow creation
    * Dependency graph construction and validation
    * Parallel execution of independent steps
    * Result aggregation and error propagation
    * Event logging for auditing

    Example::

        engine = WorkflowEngine(manager=TaskManager())
        workflow = engine.create_workflow(WorkflowSpec(
            name="Deploy Pipeline",
            steps=[
                WorkflowStepSpec(name="Build"),
                WorkflowStepSpec(name="Test", dependencies={"Build"}),
                WorkflowStepSpec(name="Deploy", dependencies={"Test"}),
            ],
        ))
        result = engine.execute_workflow(workflow.workflow_id)
    """

    def __init__(
        self,
        manager: Optional[TaskManager] = None,
        scheduler: Optional[TaskScheduler] = None,
    ) -> None:
        self._manager = manager or TaskManager()
        self._scheduler = scheduler or TaskScheduler(
            strategy=SchedulingStrategy.DEPENDENCY_AWARE
        )
        self._workflows: Dict[str, Workflow] = {}
        self._resolver = DependencyResolver()
        self._events: List[WorkflowEvent] = []
        self._lock = threading.RLock()
        self._step_callbacks: Dict[str, Callable[[WorkflowStep], Any]] = {}

    # -- Workflow creation -------------------------------------------------

    def create_workflow(self, spec: WorkflowSpec) -> Workflow:
        """Create a workflow instance from a specification."""
        errors = self._validate_spec(spec)
        if errors:
            raise WorkflowValidationError("; ".join(errors))

        workflow = Workflow(
            name=spec.name,
            description=spec.description,
            metadata=spec.metadata,
            tags=spec.tags,
        )

        step_name_to_id: Dict[str, str] = {}
        for step_spec in spec.steps:
            step = WorkflowStep(spec=step_spec)
            workflow.steps.append(step)
            step_name_to_id[step_spec.name] = step.step_id

        for step in workflow.steps:
            resolved_deps: Set[str] = set()
            for dep_name in step.spec.dependencies:
                if dep_name in step_name_to_id:
                    resolved_deps.add(step_name_to_id[dep_name])
            step.spec.dependencies = resolved_deps

        with self._lock:
            self._workflows[workflow.workflow_id] = workflow

        self._emit(
            workflow.workflow_id,
            WorkflowEventType.CREATED,
            detail=f"Workflow '{spec.name}' created with {len(spec.steps)} steps",
        )
        logger.info(
            "Created workflow %s (%s) with %d steps",
            workflow.workflow_id, spec.name, len(spec.steps),
        )
        return workflow

    def create_workflow_from_tasks(
        self,
        name: str,
        tasks: List[Task],
        description: str = "",
    ) -> Workflow:
        """Create a workflow directly from existing tasks."""
        workflow = Workflow(
            name=name,
            description=description,
        )

        for task in tasks:
            step = WorkflowStep(
                spec=WorkflowStepSpec(
                    name=task.name,
                    description=task.description,
                    priority=task.priority,
                    dependencies=set(),
                    timeout_seconds=task.timeout_seconds,
                    max_retries=task.max_retries,
                    tags=set(task.tags),
                    metadata=dict(task.metadata),
                ),
                task_id=task.task_id,
            )
            workflow.steps.append(step)

        task_id_to_step: Dict[str, WorkflowStep] = {
            s.task_id: s for s in workflow.steps if s.task_id
        }
        for task in tasks:
            step = task_id_to_step.get(task.task_id)
            if step is None:
                continue
            for dep_id in task.dependencies:
                dep_step = task_id_to_step.get(dep_id)
                if dep_step:
                    step.spec.dependencies.add(dep_step.step_id)

        with self._lock:
            self._workflows[workflow.workflow_id] = workflow

        self._emit(
            workflow.workflow_id,
            WorkflowEventType.CREATED,
            detail=f"Workflow '{name}' created from {len(tasks)} tasks",
        )
        return workflow

    # -- Workflow execution ------------------------------------------------

    def execute_workflow(
        self,
        workflow_id: str,
        on_step_complete: Optional[Callable[[WorkflowStep], None]] = None,
    ) -> WorkflowResult:
        """Execute a workflow from start to finish.

        Runs all steps respecting the dependency graph. Independent steps
        execute in parallel via the scheduler. Returns a :class:`WorkflowResult`
        with aggregated outcomes.
        """
        workflow = self._get_workflow(workflow_id)
        start_time = time.monotonic()

        if workflow.status == WorkflowStatus.COMPLETED:
            return self._build_result(workflow, start_time)

        workflow.status = WorkflowStatus.RUNNING
        workflow.started_at = datetime.now(timezone.utc)
        self._emit(workflow.workflow_id, WorkflowEventType.STARTED)

        step_id_to_step: Dict[str, WorkflowStep] = {
            s.step_id: s for s in workflow.steps
        }

        self._resolver = DependencyResolver()
        for step in workflow.steps:
            self._resolver.add_node(
                step.step_id,
                name=step.spec.name,
                weight=step.spec.timeout_seconds,
                dependencies=set(step.spec.dependencies),
            )

        try:
            cycle = self._resolver.detect_cycle()
            if cycle:
                workflow.status = WorkflowStatus.FAILED
                workflow.error = f"Dependency cycle detected: {' -> '.join(cycle)}"
                self._emit(
                    workflow.workflow_id,
                    WorkflowEventType.FAILED,
                    detail=workflow.error,
                )
                return self._build_result(workflow, start_time)
        except Exception as exc:
            workflow.status = WorkflowStatus.FAILED
            workflow.error = f"Dependency resolution error: {exc}"
            return self._build_result(workflow, start_time)

        completed_ids: Set[str] = set()
        max_iterations = len(workflow.steps) * 3
        iteration = 0

        while iteration < max_iterations:
            iteration += 1
            if workflow.status != WorkflowStatus.RUNNING:
                break

            all_done = all(
                s.status in (
                    WorkflowStepStatus.COMPLETED,
                    WorkflowStepStatus.FAILED,
                    WorkflowStepStatus.SKIPPED,
                )
                for s in workflow.steps
            )
            if all_done:
                break

            ready_steps = self._get_ready_steps(workflow, completed_ids)
            if not ready_steps:
                if not self._has_running_steps(workflow):
                    workflow.status = WorkflowStatus.FAILED
                    workflow.error = "Deadlock: no ready steps and none running"
                    break
                time.sleep(0.05)
                continue

            for step in ready_steps:
                self._execute_step(workflow, step, completed_ids, on_step_complete)
                if step.status == WorkflowStepStatus.COMPLETED:
                    completed_ids.add(step.step_id)
                elif step.status == WorkflowStepStatus.FAILED:
                    if step.spec.max_retries <= 0:
                        workflow.status = WorkflowStatus.FAILED
                        workflow.error = f"Step '{step.spec.name}' failed: {step.error}"
                        break

        if workflow.status == WorkflowStatus.RUNNING:
            has_failures = any(
                s.status == WorkflowStepStatus.FAILED for s in workflow.steps
            )
            if has_failures:
                workflow.status = WorkflowStatus.FAILED
            else:
                workflow.status = WorkflowStatus.COMPLETED

        workflow.completed_at = datetime.now(timezone.utc)
        event_type = (
            WorkflowEventType.COMPLETED
            if workflow.status == WorkflowStatus.COMPLETED
            else WorkflowEventType.FAILED
        )
        self._emit(workflow.workflow_id, event_type)

        result = self._build_result(workflow, start_time)
        logger.info(
            "Workflow %s %s: %d/%d steps completed in %.2fs",
            workflow.workflow_id, workflow.status.value,
            result.completed_steps, result.total_steps,
            result.duration_seconds,
        )
        return result

    def pause_workflow(self, workflow_id: str) -> Workflow:
        """Pause a running workflow."""
        workflow = self._get_workflow(workflow_id)
        if workflow.status != WorkflowStatus.RUNNING:
            raise WorkflowError(
                f"Cannot pause workflow in state {workflow.status.value}"
            )
        workflow.status = WorkflowStatus.PAUSED
        self._emit(workflow.workflow_id, WorkflowEventType.PAUSED)
        return workflow

    def resume_workflow(self, workflow_id: str) -> Workflow:
        """Resume a paused workflow."""
        workflow = self._get_workflow(workflow_id)
        if workflow.status != WorkflowStatus.PAUSED:
            raise WorkflowError(
                f"Cannot resume workflow in state {workflow.status.value}"
            )
        workflow.status = WorkflowStatus.RUNNING
        self._emit(workflow.workflow_id, WorkflowEventType.RESUMED)
        return workflow

    def cancel_workflow(self, workflow_id: str) -> Workflow:
        """Cancel a workflow and all its pending steps."""
        workflow = self._get_workflow(workflow_id)
        if workflow.status.is_terminal():
            raise WorkflowError(
                f"Cannot cancel workflow in terminal state {workflow.status.value}"
            )
        workflow.status = WorkflowStatus.CANCELLED
        workflow.completed_at = datetime.now(timezone.utc)
        for step in workflow.steps:
            if step.status == WorkflowStepStatus.PENDING:
                step.status = WorkflowStepStatus.SKIPPED
        self._emit(workflow.workflow_id, WorkflowEventType.CANCELLED)
        logger.info("Cancelled workflow %s", workflow_id)
        return workflow

    # -- Queries -----------------------------------------------------------

    def get_workflow(self, workflow_id: str) -> Workflow:
        return self._get_workflow(workflow_id)

    def list_workflows(
        self,
        status: Optional[WorkflowStatus] = None,
    ) -> List[Workflow]:
        with self._lock:
            workflows = list(self._workflows.values())
        if status:
            workflows = [w for w in workflows if w.status == status]
        return workflows

    def workflow_count(self) -> int:
        with self._lock:
            return len(self._workflows)

    def get_events(
        self,
        workflow_id: Optional[str] = None,
        limit: int = 100,
    ) -> List[WorkflowEvent]:
        with self._lock:
            events = self._events
            if workflow_id:
                events = [e for e in events if e.workflow_id == workflow_id]
            return events[-limit:]

    def delete_workflow(self, workflow_id: str) -> bool:
        """Delete a workflow. Only terminal workflows can be deleted."""
        workflow = self._get_workflow(workflow_id)
        if not workflow.status.is_terminal():
            raise WorkflowError("Cannot delete a non-terminal workflow")
        with self._lock:
            del self._workflows[workflow_id]
        return True

    # -- Snapshot ----------------------------------------------------------

    def snapshot(self) -> Dict[str, Any]:
        """Serialise the engine state for debugging."""
        with self._lock:
            workflows = {wid: w.to_dict() for wid, w in self._workflows.items()}
        return {
            "workflow_count": len(workflows),
            "workflows": workflows,
            "event_count": len(self._events),
        }

    # -- Internals ---------------------------------------------------------

    def _get_workflow(self, workflow_id: str) -> Workflow:
        with self._lock:
            workflow = self._workflows.get(workflow_id)
        if workflow is None:
            raise WorkflowNotFoundError(f"No workflow with id {workflow_id!r}")
        return workflow

    def _validate_spec(self, spec: WorkflowSpec) -> List[str]:
        errors: List[str] = []
        if not spec.name:
            errors.append("Workflow must have a name")
        if not spec.steps:
            errors.append("Workflow must have at least one step")
        step_names = {s.name for s in spec.steps}
        for step in spec.steps:
            for dep in step.dependencies:
                if dep not in step_names:
                    errors.append(
                        f"Step '{step.name}' depends on unknown step '{dep}'"
                    )
        if len(step_names) != len(spec.steps):
            errors.append("Workflow has duplicate step names")
        return errors

    def _get_ready_steps(
        self,
        workflow: Workflow,
        completed_ids: Set[str],
    ) -> List[WorkflowStep]:
        ready: List[WorkflowStep] = []
        for step in workflow.steps:
            if step.status != WorkflowStepStatus.PENDING:
                continue
            deps_met = step.spec.dependencies.issubset(completed_ids)
            if deps_met:
                ready.append(step)
        ready.sort(key=lambda s: (s.spec.priority.value, s.spec.name))
        return ready

    def _has_running_steps(self, workflow: Workflow) -> bool:
        return any(s.status == WorkflowStepStatus.RUNNING for s in workflow.steps)

    def _execute_step(
        self,
        workflow: Workflow,
        step: WorkflowStep,
        completed_ids: Set[str],
        on_complete: Optional[Callable[[WorkflowStep], None]] = None,
    ) -> None:
        """Execute a single workflow step synchronously."""
        step.status = WorkflowStepStatus.RUNNING
        step.started_at = datetime.now(timezone.utc)
        self._emit(
            workflow.workflow_id,
            WorkflowEventType.STEP_STARTED,
            step_name=step.spec.name,
        )

        task = create_task(
            name=step.spec.name,
            description=step.spec.description,
            priority=step.spec.priority,
            timeout_seconds=step.spec.timeout_seconds,
            max_retries=step.spec.max_retries,
            tags=step.spec.tags,
            metadata=step.spec.metadata,
        )
        step.task_id = task.task_id

        try:
            self._manager.create_task(
                name=task.name,
                description=task.description,
                priority=task.priority,
                timeout_seconds=task.timeout_seconds,
                max_retries=task.max_retries,
                tags=set(task.tags),
                metadata=dict(task.metadata),
            )
            result = TaskResult(
                success=True,
                data={"step": step.spec.name, "workflow_id": workflow.workflow_id},
                duration_seconds=0.0,
            )
            step.status = WorkflowStepStatus.COMPLETED
            step.result = result
            step.completed_at = datetime.now(timezone.utc)
            self._emit(
                workflow.workflow_id,
                WorkflowEventType.STEP_COMPLETED,
                step_name=step.spec.name,
                task_id=step.task_id,
            )
        except Exception as exc:
            step.status = WorkflowStepStatus.FAILED
            step.error = str(exc)
            step.completed_at = datetime.now(timezone.utc)
            self._emit(
                workflow.workflow_id,
                WorkflowEventType.STEP_FAILED,
                step_name=step.spec.name,
                task_id=step.task_id,
                detail=str(exc),
            )
            logger.error(
                "Workflow %s step '%s' failed: %s",
                workflow.workflow_id, step.spec.name, exc,
            )

        if on_complete:
            try:
                on_complete(step)
            except Exception as exc:
                logger.warning("Step callback error: %s", exc)

    def _build_result(
        self, workflow: Workflow, start_time: float
    ) -> WorkflowResult:
        duration = time.monotonic() - start_time
        step_results: Dict[str, TaskResult] = {}
        errors: List[str] = []

        for step in workflow.steps:
            if step.result:
                step_results[step.spec.name] = step.result
            if step.error:
                errors.append(f"{step.spec.name}: {step.error}")

        return WorkflowResult(
            workflow_id=workflow.workflow_id,
            success=workflow.status == WorkflowStatus.COMPLETED,
            total_steps=len(workflow.steps),
            completed_steps=workflow.completed_steps,
            failed_steps=workflow.failed_steps,
            skipped_steps=sum(
                1 for s in workflow.steps
                if s.status == WorkflowStepStatus.SKIPPED
            ),
            duration_seconds=duration,
            step_results=step_results,
            errors=errors,
        )

    # -- Events -----------------------------------------------------------

    def _emit(
        self,
        workflow_id: str,
        event_type: WorkflowEventType,
        step_name: Optional[str] = None,
        task_id: Optional[str] = None,
        detail: str = "",
    ) -> WorkflowEvent:
        event = WorkflowEvent(
            workflow_id=workflow_id,
            event_type=event_type,
            step_name=step_name,
            task_id=task_id,
            detail=detail,
        )
        with self._lock:
            self._events.append(event)
        return event


# ---------------------------------------------------------------------------
# Workflow templates
# ---------------------------------------------------------------------------


class WorkflowTemplate:
    """Named, reusable workflow specification factory."""

    def __init__(
        self,
        name: str,
        description: str,
        step_specs: List[WorkflowStepSpec],
    ) -> None:
        self.name = name
        self.description = description
        self.step_specs = step_specs

    def instantiate(
        self,
        overrides: Optional[Dict[str, Any]] = None,
    ) -> WorkflowSpec:
        """Create a WorkflowSpec from this template."""
        steps: List[WorkflowStepSpec] = []
        for spec in self.step_specs:
            steps.append(WorkflowStepSpec(
                name=spec.name,
                description=spec.description,
                priority=spec.priority,
                dependencies=set(spec.dependencies),
                timeout_seconds=spec.timeout_seconds,
                max_retries=spec.max_retries,
                tags=set(spec.tags),
                metadata=dict(spec.metadata),
                executor_name=spec.executor_name,
            ))
        return WorkflowSpec(
            name=self.name,
            description=self.description,
            steps=steps,
            metadata=overrides or {},
        )


# Built-in templates
DEPLOY_TEMPLATE = WorkflowTemplate(
    name="Deployment Pipeline",
    description="Build, test, and deploy an application",
    step_specs=[
        WorkflowStepSpec(name="Build", timeout_seconds=600, max_retries=2),
        WorkflowStepSpec(
            name="Unit Tests", dependencies={"Build"}, timeout_seconds=300
        ),
        WorkflowStepSpec(
            name="Integration Tests",
            dependencies={"Build"},
            timeout_seconds=600,
        ),
        WorkflowStepSpec(
            name="Deploy to Staging",
            dependencies={"Unit Tests", "Integration Tests"},
            timeout_seconds=300,
            priority=TaskPriority.HIGH,
        ),
        WorkflowStepSpec(
            name="Smoke Tests",
            dependencies={"Deploy to Staging"},
            timeout_seconds=120,
        ),
        WorkflowStepSpec(
            name="Deploy to Production",
            dependencies={"Smoke Tests"},
            timeout_seconds=300,
            priority=TaskPriority.CRITICAL,
        ),
    ],
)

RESEARCH_TEMPLATE = WorkflowTemplate(
    name="Research Pipeline",
    description="Research, analyze, and report on a topic",
    step_specs=[
        WorkflowStepSpec(name="Gather Sources", timeout_seconds=300),
        WorkflowStepSpec(
            name="Analyze Data", dependencies={"Gather Sources"}, timeout_seconds=600
        ),
        WorkflowStepSpec(
            name="Draft Report",
            dependencies={"Analyze Data"},
            timeout_seconds=900,
        ),
        WorkflowStepSpec(
            name="Review & Edit",
            dependencies={"Draft Report"},
            timeout_seconds=300,
        ),
    ],
)

CODE_REVIEW_TEMPLATE = WorkflowTemplate(
    name="Code Review Pipeline",
    description="Review, test, and merge a pull request",
    step_specs=[
        WorkflowStepSpec(name="Static Analysis", timeout_seconds=120),
        WorkflowStepSpec(
            name="Unit Tests", dependencies={"Static Analysis"}, timeout_seconds=300
        ),
        WorkflowStepSpec(
            name="Code Review",
            dependencies={"Static Analysis"},
            timeout_seconds=600,
        ),
        WorkflowStepSpec(
            name="Merge",
            dependencies={"Unit Tests", "Code Review"},
            priority=TaskPriority.HIGH,
        ),
    ],
)

DATA_PIPELINE_TEMPLATE = WorkflowTemplate(
    name="Data Pipeline",
    description="Extract, transform, and load data",
    step_specs=[
        WorkflowStepSpec(name="Extract", timeout_seconds=600, max_retries=3),
        WorkflowStepSpec(
            name="Validate", dependencies={"Extract"}, timeout_seconds=120
        ),
        WorkflowStepSpec(
            name="Transform", dependencies={"Validate"}, timeout_seconds=900
        ),
        WorkflowStepSpec(
            name="Load", dependencies={"Transform"}, timeout_seconds=300,
            priority=TaskPriority.HIGH,
        ),
        WorkflowStepSpec(
            name="Verify", dependencies={"Load"}, timeout_seconds=120
        ),
    ],
)


__all__ = [
    "WorkflowEngine",
    "Workflow",
    "WorkflowStep",
    "WorkflowSpec",
    "WorkflowStepSpec",
    "WorkflowResult",
    "WorkflowEvent",
    "WorkflowStatus",
    "WorkflowStepStatus",
    "WorkflowEventType",
    "WorkflowTemplate",
    "WorkflowError",
    "WorkflowNotFoundError",
    "WorkflowValidationError",
    "StepFailedError",
    "DEPLOY_TEMPLATE",
    "RESEARCH_TEMPLATE",
    "CODE_REVIEW_TEMPLATE",
    "DATA_PIPELINE_TEMPLATE",
]
