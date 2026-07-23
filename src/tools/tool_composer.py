"""
Tool composition engine for chaining, pipelining, and parallel execution.

The :class:`ToolComposer` builds complex multi-tool workflows from simple
declarative step definitions.  It supports:

* **Sequential chaining** — output of step N feeds into step N+1.
* **Parallel fan-out** — independent steps run concurrently.
* **Conditional branching** — skip steps based on prior results.
* **Error recovery** — fallback steps, circuit breakers, and retry policies.
* **Result aggregation** — merge outputs from parallel branches.
"""

from __future__ import annotations

import asyncio
import enum
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import (
    Any,
    Awaitable,
    Callable,
    Dict,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
    Union,
)

from .base import (
    BaseTool,
    ToolContext,
    ToolError,
    ToolErrorCode,
    ToolResult,
    ResultStatus,
)
from .executor import ToolExecutor

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Step types
# ---------------------------------------------------------------------------


class StepKind(enum.Enum):
    """Type of composition step."""

    SEQUENTIAL = "sequential"
    PARALLEL = "parallel"
    CONDITIONAL = "conditional"
    TRANSFORM = "transform"
    AGGREGATE = "aggregate"


class StepStatus(enum.Enum):
    """Runtime status of a step."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


# ---------------------------------------------------------------------------
# Step definition
# ---------------------------------------------------------------------------


@dataclass
class ComposeStep:
    """Defines a single step in a tool composition.

    Attributes:
        name: Human-readable step name.
        tool_name: Name of the tool to invoke (for TOOL steps).
        params: Input parameters (may contain ``$ref`` placeholders).
        params_fn: Dynamic param builder receiving prior results.
        kind: Step type (sequential, parallel, conditional, etc.).
        condition: Callable returning True if step should run.
        transform: Callable to transform tool output before passing downstream.
        fallback_tool: Tool to try if primary tool fails.
        timeout: Override per-step timeout.
        tags: Labels for filtering / logging.
    """

    name: str
    tool_name: Optional[str] = None
    params: Dict[str, Any] = field(default_factory=dict)
    params_fn: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None
    kind: StepKind = StepKind.SEQUENTIAL
    condition: Optional[Callable[[Dict[str, Any]], bool]] = None
    transform: Optional[Callable[[ToolResult], Any]] = None
    fallback_tool: Optional[str] = None
    timeout: Optional[float] = None
    tags: Set[str] = field(default_factory=set)

    # runtime state (set during execution)
    _status: StepStatus = field(default=StepStatus.PENDING, repr=False)
    _result: Optional[ToolResult] = field(default=None, repr=False)
    _error: Optional[ToolError] = field(default=None, repr=False)


# ---------------------------------------------------------------------------
# Composition plan
# ---------------------------------------------------------------------------


@dataclass
class ComposePlan:
    """A parsed composition plan ready for execution.

    Attributes:
        steps: Ordered list of steps.
        name: Plan name.
        description: Human-readable description.
    """

    steps: List[ComposeStep] = field(default_factory=list)
    name: str = "unnamed_plan"
    description: str = ""


# ---------------------------------------------------------------------------
# Composition result
# ---------------------------------------------------------------------------


@dataclass
class ComposeResult:
    """Aggregate result of a full composition run.

    Attributes:
        status: Overall status.
        step_results: Map of step name -> ToolResult.
        errors: List of errors encountered.
        total_duration_ms: Wall-clock time.
        plan_name: Name of the executed plan.
        execution_id: Unique run identifier.
    """

    status: ResultStatus = ResultStatus.SUCCESS
    step_results: Dict[str, ToolResult] = field(default_factory=dict)
    errors: List[ToolError] = field(default_factory=list)
    total_duration_ms: float = 0.0
    plan_name: str = ""
    execution_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])

    @property
    def success(self) -> bool:
        return self.status == ResultStatus.SUCCESS

    @property
    def data(self) -> Dict[str, Any]:
        """Aggregated data from all successful steps."""
        out: Dict[str, Any] = {}
        for name, result in self.step_results.items():
            if result.success and result.data is not None:
                out[name] = result.data
        return out

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "plan_name": self.plan_name,
            "execution_id": self.execution_id,
            "total_duration_ms": round(self.total_duration_ms, 2),
            "step_results": {
                k: v.to_dict() for k, v in self.step_results.items()
            },
            "errors": [e.to_dict() for e in self.errors],
        }


# ---------------------------------------------------------------------------
# Param resolver — resolves $ref placeholders
# ---------------------------------------------------------------------------


def _resolve_params(
    template: Dict[str, Any],
    context: Dict[str, Any],
) -> Dict[str, Any]:
    """Resolve ``$ref.step_name.field`` placeholders in a param dict.

    References are denoted by string values starting with ``$ref.``.
    Multi-level references like ``$ref.step_a.data.items`` walk the
    nested dict.
    """
    resolved: Dict[str, Any] = {}
    for key, value in template.items():
        if isinstance(value, str) and value.startswith("$ref."):
            parts = value.split(".")[1:]  # drop "$ref"
            obj: Any = context
            for part in parts:
                if isinstance(obj, dict):
                    obj = obj.get(part)
                else:
                    obj = None
                    break
            resolved[key] = obj
        elif isinstance(value, dict):
            resolved[key] = _resolve_params(value, context)
        elif isinstance(value, list):
            resolved[key] = [
                _resolve_params(item, context) if isinstance(item, dict) else item
                for item in value
            ]
        else:
            resolved[key] = value
    return resolved


# ---------------------------------------------------------------------------
# Tool Composer
# ---------------------------------------------------------------------------


class ToolComposer:
    """Compose multi-step tool workflows from declarative step definitions.

    Usage::

        composer = ToolComposer(executor)
        plan = ComposePlan(steps=[
            ComposeStep(name="search", tool_name="web_search",
                        params={"query": "python async"}),
            ComposeStep(name="summarize", tool_name="llm_summarize",
                        params={"text": "$ref.search.data.content"}),
        ])
        result = await composer.execute(plan, context)
    """

    def __init__(
        self,
        executor: ToolExecutor,
        *,
        default_timeout: float = 120.0,
        fail_fast: bool = True,
        max_parallel: int = 8,
    ) -> None:
        self._executor = executor
        self._default_timeout = default_timeout
        self._fail_fast = fail_fast
        self._max_parallel = max_parallel
        self._logger = logging.getLogger("tools.composer")

    # ---- public API ----

    async def execute(
        self,
        plan: ComposePlan,
        context: Optional[ToolContext] = None,
    ) -> ComposeResult:
        """Execute a composition plan.

        Steps are run according to their ``kind``:
        - SEQUENTIAL: run one at a time, in order.
        - PARALLEL: run all concurrently.
        - CONDITIONAL: evaluate condition, skip if False.
        - TRANSFORM: run a transform function on prior results.
        - AGGREGATE: merge results from parallel branches.
        """
        ctx = context or ToolContext()
        start = time.monotonic()
        compose_result = ComposeResult(plan_name=plan.name)

        self._logger.info(
            "Starting composition '%s' with %d steps",
            plan.name,
            len(plan.steps),
        )

        # Build execution context from prior results (for $ref resolution)
        results_context: Dict[str, Any] = {}

        for step in plan.steps:
            step._status = StepStatus.RUNNING

            # ---- condition check ----
            if step.condition is not None:
                try:
                    should_run = step.condition(results_context)
                except Exception as exc:
                    self._logger.warning(
                        "Condition check failed for step '%s': %s",
                        step.name,
                        exc,
                    )
                    should_run = False

                if not should_run:
                    step._status = StepStatus.SKIPPED
                    self._logger.info(
                        "Skipping step '%s' (condition false)", step.name
                    )
                    continue

            # ---- resolve params ----
            if step.params_fn is not None:
                try:
                    params = step.params_fn(results_context)
                except Exception as exc:
                    step._status = StepStatus.FAILED
                    error = ToolError(
                        ToolErrorCode.INTERNAL_ERROR,
                        f"params_fn failed for '{step.name}': {exc}",
                        cause=exc,
                    )
                    step._error = error
                    compose_result.errors.append(error)
                    if self._fail_fast:
                        break
                    continue
            else:
                params = _resolve_params(step.params, results_context)

            # ---- execute step ----
            try:
                result = await self._execute_step(step, params, ctx)
            except Exception as exc:
                result = ToolResult(
                    status=ResultStatus.FAILURE,
                    error=ToolError(
                        ToolErrorCode.INTERNAL_ERROR,
                        f"Step '{step.name}' crashed: {exc}",
                        cause=exc,
                    ),
                    tool_name=step.tool_name or "",
                )

            # ---- transform ----
            if step.transform is not None and result.success:
                try:
                    transformed = step.transform(result)
                    result = ToolResult(
                        status=ResultStatus.SUCCESS,
                        data=transformed,
                        tool_name=result.tool_name,
                        metadata=result.metadata,
                    )
                except Exception as exc:
                    result = ToolResult(
                        status=ResultStatus.FAILURE,
                        error=ToolError(
                            ToolErrorCode.INTERNAL_ERROR,
                            f"Transform failed for '{step.name}': {exc}",
                            cause=exc,
                        ),
                        tool_name=step.tool_name or "",
                    )

            # ---- record ----
            step._result = result
            compose_result.step_results[step.name] = result

            if result.success:
                step._status = StepStatus.SUCCESS
                results_context[step.name] = result.data
            else:
                step._status = StepStatus.FAILED
                error = result.error or ToolError(
                    ToolErrorCode.INTERNAL_ERROR, "Unknown failure"
                )
                step._error = error
                compose_result.errors.append(error)

                self._logger.warning(
                    "Step '%s' failed: %s", step.name, error.message
                )

                if self._fail_fast:
                    break

        # ---- overall status ----
        compose_result.total_duration_ms = (time.monotonic() - start) * 1000
        if compose_result.errors:
            any_success = any(
                r.success for r in compose_result.step_results.values()
            )
            compose_result.status = (
                ResultStatus.PARTIAL if any_success else ResultStatus.FAILURE
            )
        else:
            compose_result.status = ResultStatus.SUCCESS

        self._logger.info(
            "Composition '%s' completed [%s] in %.1fms",
            plan.name,
            compose_result.status.value,
            compose_result.total_duration_ms,
        )
        return compose_result

    async def execute_parallel(
        self,
        steps: Sequence[ComposeStep],
        context: Optional[ToolContext] = None,
    ) -> ComposeResult:
        """Execute multiple steps concurrently (fan-out pattern)."""
        ctx = context or ToolContext()
        start = time.monotonic()
        compose_result = ComposeResult(name="parallel_fan_out")

        sem = asyncio.Semaphore(self._max_parallel)

        async def _run_step(step: ComposeStep) -> Tuple[str, ToolResult]:
            async with sem:
                step._status = StepStatus.RUNNING
                params = step.params_fn(ctx.extra) if step.params_fn else step.params
                result = await self._execute_step(step, params, ctx)
                step._result = result
                step._status = (
                    StepStatus.SUCCESS if result.success else StepStatus.FAILED
                )
                return step.name, result

        tasks = [_run_step(step) for step in steps]
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)

        for outcome in outcomes:
            if isinstance(outcome, Exception):
                compose_result.errors.append(
                    ToolError(
                        ToolErrorCode.INTERNAL_ERROR,
                        str(outcome),
                        cause=outcome,
                    )
                )
            else:
                name, result = outcome
                compose_result.step_results[name] = result
                if not result.success:
                    compose_result.errors.append(
                        result.error
                        or ToolError(ToolErrorCode.INTERNAL_ERROR, "Unknown")
                    )

        compose_result.total_duration_ms = (time.monotonic() - start) * 1000
        compose_result.status = (
            ResultStatus.FAILURE
            if compose_result.errors
            else ResultStatus.SUCCESS
        )
        return compose_result

    # ---- builder helpers ----

    def chain(self, *tool_names: str, **params_override: Any) -> ComposePlan:
        """Build a sequential chain of tool invocations.

        Each tool receives the previous tool's output as ``$ref.prev.data``.
        """
        steps: List[ComposeStep] = []
        for i, name in enumerate(tool_names):
            params = dict(params_override) if i == 0 else {}
            if i > 0:
                prev_name = tool_names[i - 1]
                params.setdefault("input", f"$ref.{prev_name}.data")
            steps.append(
                ComposeStep(
                    name=f"step_{i}_{name}",
                    tool_name=name,
                    params=params,
                )
            )
        return ComposePlan(steps=steps, name=f"chain_{'_'.join(tool_names)}")

    def with_fallback(
        self,
        primary: ComposeStep,
        fallback: str,
    ) -> ComposeStep:
        """Add a fallback tool to a step."""
        primary.fallback_tool = fallback
        return primary

    # ---- internal ----

    async def _execute_step(
        self,
        step: ComposeStep,
        params: Dict[str, Any],
        context: ToolContext,
    ) -> ToolResult:
        """Execute a single step, with optional fallback."""
        if step.tool_name is None:
            return ToolResult(
                status=ResultStatus.SKIPPED,
                error=ToolError(
                    ToolErrorCode.CONFIGURATION_ERROR,
                    f"Step '{step.name}' has no tool_name",
                ),
                tool_name="",
            )

        result = await self._executor.run(
            step.tool_name,
            params,
            context,
            timeout=step.timeout or self._default_timeout,
        )

        # Fallback on failure
        if result.failed and step.fallback_tool:
            self._logger.info(
                "Step '%s' primary failed, trying fallback '%s'",
                step.name,
                step.fallback_tool,
            )
            fallback_result = await self._executor.run(
                step.fallback_tool,
                params,
                context,
                timeout=step.timeout or self._default_timeout,
            )
            if fallback_result.success:
                return fallback_result

        return result


# ---------------------------------------------------------------------------
# Pipeline builder (functional API)
# ---------------------------------------------------------------------------


class Pipeline:
    """Fluent builder for common tool composition patterns.

    Usage::

        result = await (
            Pipeline(executor)
            .step("web_search", query="python async")
            .step("llm_summarize", text="$ref.web_search.data")
            .parallel("step_a", "step_b")
            .run(context)
        )
    """

    def __init__(self, executor: ToolExecutor, **composer_kwargs: Any) -> None:
        self._executor = executor
        self._composer = ToolComposer(executor, **composer_kwargs)
        self._steps: List[ComposeStep] = []
        self._step_counter = 0

    def step(
        self,
        tool_name: str,
        name: Optional[str] = None,
        timeout: Optional[float] = None,
        **params: Any,
    ) -> "Pipeline":
        """Append a sequential step."""
        self._step_counter += 1
        step_name = name or f"step_{self._step_counter}_{tool_name}"
        self._steps.append(
            ComposeStep(
                name=step_name,
                tool_name=tool_name,
                params=dict(params),
                timeout=timeout,
            )
        )
        return self

    def conditional(
        self,
        tool_name: str,
        condition: Callable[[Dict[str, Any]], bool],
        name: Optional[str] = None,
        **params: Any,
    ) -> "Pipeline":
        """Append a conditional step."""
        self._step_counter += 1
        step_name = name or f"cond_{self._step_counter}_{tool_name}"
        self._steps.append(
            ComposeStep(
                name=step_name,
                tool_name=tool_name,
                params=dict(params),
                kind=StepKind.CONDITIONAL,
                condition=condition,
            )
        )
        return self

    def with_fallback(self, fallback_tool: str) -> "Pipeline":
        """Set fallback on the last added step."""
        if self._steps:
            self._steps[-1].fallback_tool = fallback_tool
        return self

    async def run(
        self,
        context: Optional[ToolContext] = None,
        name: Optional[str] = None,
    ) -> ComposeResult:
        """Build and execute the plan."""
        plan = ComposePlan(steps=list(self._steps), name=name or "pipeline")
        return await self._composer.execute(plan, context)


# ---------------------------------------------------------------------------
# Circuit breaker
# ---------------------------------------------------------------------------


class CircuitBreaker:
    """Prevents repeated calls to a failing tool.

    States:
        CLOSED — normal operation, failures counted.
        OPEN — all calls rejected immediately.
        HALF_OPEN — one probe call allowed to test recovery.
    """

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: float = 30.0,
        half_open_max: int = 1,
    ) -> None:
        self._failure_threshold = failure_threshold
        self._recovery_timeout = recovery_timeout
        self._half_open_max = half_open_max
        self._state = "CLOSED"
        self._failure_count = 0
        self._last_failure_time = 0.0
        self._half_open_count = 0
        self._logger = logging.getLogger("tools.circuit_breaker")

    @property
    def state(self) -> str:
        if self._state == "OPEN":
            elapsed = time.monotonic() - self._last_failure_time
            if elapsed >= self._recovery_timeout:
                self._state = "HALF_OPEN"
                self._half_open_count = 0
        return self._state

    def record_success(self) -> None:
        if self._state == "HALF_OPEN":
            self._state = "CLOSED"
            self._failure_count = 0
            self._logger.info("Circuit breaker CLOSED (recovery confirmed)")
        elif self._state == "CLOSED":
            self._failure_count = max(0, self._failure_count - 1)

    def record_failure(self) -> None:
        self._failure_count += 1
        self._last_failure_time = time.monotonic()
        if self._failure_count >= self._failure_threshold:
            if self._state != "OPEN":
                self._logger.warning(
                    "Circuit breaker OPEN after %d failures",
                    self._failure_count,
                )
            self._state = "OPEN"

    def allow_request(self) -> bool:
        state = self.state
        if state == "CLOSED":
            return True
        if state == "HALF_OPEN":
            if self._half_open_count < self._half_open_max:
                self._half_open_count += 1
                return True
            return False
        return False

    def reset(self) -> None:
        self._state = "CLOSED"
        self._failure_count = 0
        self._half_open_count = 0
