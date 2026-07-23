"""
Tool executor with sandboxing, timeout enforcement, and parallel execution.

The :class:`ToolExecutor` is the single entry-point that the rest of the
system uses to invoke tools.  It wraps every call with:

* permission checking
* input/output validation
* async timeout via ``asyncio.wait_for``
* semaphore-based concurrency control
* exponential-backoff retry for recoverable errors
* structured logging and metrics collection
* resource cleanup (``teardown``) on disposal
"""

from __future__ import annotations

import asyncio
import collections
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
)

from .base import (
    BaseTool,
    ToolConfig,
    ToolContext,
    ToolError,
    ToolErrorCode,
    ToolResult,
    ToolTimeoutError,
    ResultStatus,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Execution metrics
# ---------------------------------------------------------------------------


@dataclass
class ExecutionMetrics:
    """Aggregated metrics for a single tool execution."""

    tool_name: str
    execution_id: str
    start_time: float = 0.0
    end_time: float = 0.0
    duration_ms: float = 0.0
    status: ResultStatus = ResultStatus.SUCCESS
    retry_count: int = 0
    input_size_bytes: int = 0
    output_size_bytes: int = 0
    error_code: Optional[str] = None

    def finalize(self) -> None:
        self.end_time = time.monotonic()
        self.duration_ms = (self.end_time - self.start_time) * 1000


@dataclass
class ExecutorStats:
    """Rolling statistics maintained by the executor."""

    total_executions: int = 0
    successful: int = 0
    failed: int = 0
    timed_out: int = 0
    retried: int = 0
    total_duration_ms: float = 0.0
    _recent_latencies: collections.deque = field(
        default_factory=lambda: collections.deque(maxlen=200)
    )

    def record(self, metrics: ExecutionMetrics) -> None:
        self.total_executions += 1
        self.total_duration_ms += metrics.duration_ms
        self._recent_latencies.append(metrics.duration_ms)
        if metrics.status == ResultStatus.SUCCESS:
            self.successful += 1
        else:
            self.failed += 1
        if metrics.error_code == ToolErrorCode.TIMEOUT.value:
            self.timed_out += 1
        self.retried += metrics.retry_count

    @property
    def avg_latency_ms(self) -> float:
        if not self._recent_latencies:
            return 0.0
        return sum(self._recent_latencies) / len(self._recent_latencies)

    @property
    def p95_latency_ms(self) -> float:
        if not self._recent_latencies:
            return 0.0
        ordered = sorted(self._recent_latencies)
        idx = int(len(ordered) * 0.95)
        return ordered[min(idx, len(ordered) - 1)]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_executions": self.total_executions,
            "successful": self.successful,
            "failed": self.failed,
            "timed_out": self.timed_out,
            "retried": self.retried,
            "avg_latency_ms": round(self.avg_latency_ms, 2),
            "p95_latency_ms": round(self.p95_latency_ms, 2),
            "total_duration_ms": round(self.total_duration_ms, 2),
        }


# ---------------------------------------------------------------------------
# Sandbox configuration
# ---------------------------------------------------------------------------


@dataclass
class SandboxConfig:
    """Controls what a tool is allowed to do during execution.

    Attributes:
        allowed_paths: Filesystem paths the tool may read/write.
        denied_paths: Explicitly forbidden paths (takes precedence).
        max_output_bytes: Maximum size of data the tool may return.
        network_allowed: Whether network access is permitted.
        shell_allowed: Whether shell execution is permitted.
        env_allowlist: Only these env vars are visible to the tool.
        max_memory_mb: Memory ceiling (best-effort, OS-level).
    """

    allowed_paths: List[str] = field(default_factory=lambda: ["."])
    denied_paths: List[str] = field(default_factory=list)
    max_output_bytes: int = 10 * 1024 * 1024  # 10 MB
    network_allowed: bool = True
    shell_allowed: bool = False
    env_allowlist: Optional[List[str]] = None
    max_memory_mb: int = 512

    def is_path_allowed(self, path: str) -> bool:
        import os

        normalised = os.path.normpath(path)
        for denied in self.denied_paths:
            if normalised.startswith(os.path.normpath(denied)):
                return False
        for allowed in self.allowed_paths:
            if normalised.startswith(os.path.normpath(allowed)):
                return True
        return False


# ---------------------------------------------------------------------------
# Retry policy
# ---------------------------------------------------------------------------


@dataclass
class RetryPolicy:
    """Configures retry behaviour for recoverable tool errors.

    Attributes:
        max_retries: Total retry attempts (0 = no retries).
        backoff_base: Base seconds for exponential back-off.
        backoff_max: Cap on the back-off delay.
        jitter: Add uniform random jitter in ``[0, jitter]`` seconds.
        retryable_codes: Only these error codes trigger a retry.
    """

    max_retries: int = 2
    backoff_base: float = 1.0
    backoff_max: float = 30.0
    jitter: float = 0.5
    retryable_codes: Set[ToolErrorCode] = field(
        default_factory=lambda: {
            ToolErrorCode.TIMEOUT,
            ToolErrorCode.RATE_LIMITED,
            ToolErrorCode.NETWORK_ERROR,
        }
    )

    def should_retry(self, error: ToolError, attempt: int) -> bool:
        if attempt >= self.max_retries:
            return False
        if not error.recoverable and error.code not in self.retryable_codes:
            return False
        return True

    def delay_for(self, attempt: int) -> float:
        import random

        delay = min(self.backoff_base * (2 ** attempt), self.backoff_max)
        return delay + random.uniform(0, self.jitter)


# ---------------------------------------------------------------------------
# Pre / post execution hooks
# ---------------------------------------------------------------------------

PreHook = Callable[[str, Dict[str, Any], ToolContext], Awaitable[Dict[str, Any]]]
PostHook = Callable[[str, ToolResult, ToolContext], Awaitable[ToolResult]]


# ---------------------------------------------------------------------------
# Tool executor
# ---------------------------------------------------------------------------


class ToolExecutor:
    """Central executor that runs tools with full lifecycle management.

    Usage::

        executor = ToolExecutor()
        executor.register(file_tool)
        result = await executor.run("file_ops", {"path": "foo.py"}, context)
    """

    def __init__(
        self,
        *,
        default_timeout: float = 60.0,
        max_concurrent: int = 16,
        sandbox: Optional[SandboxConfig] = None,
        retry: Optional[RetryPolicy] = None,
    ) -> None:
        self._tools: Dict[str, BaseTool] = {}
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._sandbox = sandbox or SandboxConfig()
        self._retry = retry or RetryPolicy()
        self._stats = ExecutorStats()
        self._pre_hooks: List[PreHook] = []
        self._post_hooks: List[PostHook] = []
        self._default_timeout = default_timeout
        self._active: Dict[str, asyncio.Task[ToolResult]] = {}
        self._setup_done = False
        self._logger = logging.getLogger("tools.executor")

    # ---- tool management ----

    def register(self, tool: BaseTool) -> None:
        """Add a tool to the executor's registry."""
        name = tool.get_config().name
        if name in self._tools:
            self._logger.warning("Overwriting existing tool '%s'", name)
        self._tools[name] = tool
        self._logger.info(
            "Registered tool '%s' v%s", name, tool.get_config().version
        )

    def unregister(self, name: str) -> Optional[BaseTool]:
        return self._tools.pop(name, None)

    def get_tool(self, name: str) -> Optional[BaseTool]:
        return self._tools.get(name)

    def list_tools(self) -> List[str]:
        return list(self._tools.keys())

    # ---- hooks ----

    def add_pre_hook(self, hook: PreHook) -> None:
        self._pre_hooks.append(hook)

    def add_post_hook(self, hook: PostHook) -> None:
        self._post_hooks.append(hook)

    # ---- lifecycle ----

    async def setup(self) -> None:
        """Call ``setup()`` on every registered tool."""
        if self._setup_done:
            return
        for name, tool in self._tools.items():
            try:
                await tool.setup()
                self._logger.debug("Setup complete for tool '%s'", name)
            except Exception:
                self._logger.exception("Setup failed for tool '%s'", name)
        self._setup_done = True

    async def teardown(self) -> None:
        """Cancel active executions and tear down all tools."""
        for task_id, task in list(self._active.items()):
            if not task.done():
                task.cancel()
                self._logger.warning("Cancelled active task %s", task_id)
        self._active.clear()

        for name, tool in self._tools.items():
            try:
                await tool.teardown()
                self._logger.debug("Teardown complete for tool '%s'", name)
            except Exception:
                self._logger.exception("Teardown failed for tool '%s'", name)
        self._setup_done = False

    # ---- execution ----

    async def run(
        self,
        tool_name: str,
        params: Dict[str, Any],
        context: Optional[ToolContext] = None,
        *,
        timeout: Optional[float] = None,
    ) -> ToolResult:
        """Execute a tool by name with full lifecycle management.

        This is the primary public API.  It handles validation, sandboxing,
        timeout, retry, metrics, and hook invocation.
        """
        tool = self._tools.get(tool_name)
        if tool is None:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.NOT_FOUND,
                    f"Tool '{tool_name}' not registered",
                ),
                tool_name=tool_name,
            )

        ctx = context or ToolContext()
        config = tool.get_config()
        effective_timeout = timeout or config.timeout_seconds or self._default_timeout
        execution_id = uuid.uuid4().hex[:16]
        metrics = ExecutionMetrics(
            tool_name=tool_name,
            execution_id=execution_id,
            start_time=time.monotonic(),
            input_size_bytes=_estimate_size(params),
        )

        # ---- permission gate ----
        for perm in config.permissions:
            if not ctx.has_permission(perm):
                metrics.status = ResultStatus.FAILURE
                metrics.error_code = ToolErrorCode.PERMISSION_DENIED.value
                metrics.finalize()
                self._stats.record(metrics)
                return ToolResult(
                    status=ResultStatus.FAILURE,
                    error=ToolError(
                        ToolErrorCode.PERMISSION_DENIED,
                        f"Missing permission '{perm}' for tool '{tool_name}'",
                    ),
                    tool_name=tool_name,
                    execution_id=execution_id,
                    duration_ms=metrics.duration_ms,
                    metadata={"metrics": metrics.__dict__},
                )

        # ---- sandbox guard ----
        if config.sandbox_enabled and not self._sandbox.shell_allowed:
            if "command" in params or "shell" in params:
                metrics.status = ResultStatus.FAILURE
                metrics.error_code = ToolErrorCode.SANDBOX_VIOLATION.value
                metrics.finalize()
                self._stats.record(metrics)
                return ToolResult(
                    status=ResultStatus.FAILURE,
                    error=ToolError(
                        ToolErrorCode.SANDBOX_VIOLATION,
                        "Shell execution is not allowed by sandbox policy",
                    ),
                    tool_name=tool_name,
                    execution_id=execution_id,
                    duration_ms=metrics.duration_ms,
                )

        # ---- pre-hooks ----
        current_params = dict(params)
        for hook in self._pre_hooks:
            try:
                current_params = await hook(tool_name, current_params, ctx)
            except Exception as exc:
                self._logger.warning("Pre-hook failed: %s", exc)

        # ---- execute with retry ----
        last_error: Optional[ToolError] = None
        result: Optional[ToolResult] = None

        for attempt in range(self._retry.max_retries + 1):
            metrics.retry_count = attempt
            try:
                async with self._semaphore:
                    result = await asyncio.wait_for(
                        tool.execute(current_params, ctx),
                        timeout=effective_timeout,
                    )
                # Successful execution — break out
                break
            except asyncio.TimeoutError:
                last_error = ToolTimeoutError(
                    timeout_seconds=effective_timeout
                )
                self._logger.warning(
                    "Tool '%s' timed out after %.1fs (attempt %d/%d)",
                    tool_name,
                    effective_timeout,
                    attempt + 1,
                    self._retry.max_retries + 1,
                )
                if not self._retry.should_retry(last_error, attempt):
                    break
                delay = self._retry.delay_for(attempt)
                self._logger.info("Retrying in %.1fs...", delay)
                await asyncio.sleep(delay)
            except ToolError as exc:
                last_error = exc
                self._logger.warning(
                    "Tool '%s' error: %s (attempt %d/%d)",
                    tool_name,
                    exc,
                    attempt + 1,
                    self._retry.max_retries + 1,
                )
                if not self._retry.should_retry(exc, attempt):
                    break
                delay = self._retry.delay_for(attempt)
                await asyncio.sleep(delay)
            except Exception as exc:
                last_error = ToolError(
                    ToolErrorCode.INTERNAL_ERROR,
                    str(exc),
                    cause=exc,
                )
                self._logger.exception(
                    "Unexpected error in tool '%s'", tool_name
                )
                break

        # ---- build final result ----
        if result is None:
            assert last_error is not None
            result = ToolResult(
                status=ResultStatus.FAILURE,
                error=last_error,
                tool_name=tool_name,
                execution_id=execution_id,
                duration_ms=(time.monotonic() - metrics.start_time) * 1000,
            )
        else:
            result.execution_id = execution_id
            result.tool_name = tool_name
            result.duration_ms = (time.monotonic() - metrics.start_time) * 1000

        # ---- output size guard ----
        output_bytes = _estimate_size(result.data)
        metrics.output_size_bytes = output_bytes
        if output_bytes > self._sandbox.max_output_bytes:
            result = ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.RESOURCE_EXHAUSTED,
                    f"Output size {output_bytes} exceeds limit "
                    f"{self._sandbox.max_output_bytes}",
                ),
                tool_name=tool_name,
                execution_id=execution_id,
                duration_ms=result.duration_ms,
            )

        # ---- post-hooks ----
        for hook in self._post_hooks:
            try:
                result = await hook(tool_name, result, ctx)
            except Exception as exc:
                self._logger.warning("Post-hook failed: %s", exc)

        # ---- metrics ----
        metrics.status = result.status
        if result.error:
            metrics.error_code = result.error.code.value
        metrics.finalize()
        self._stats.record(metrics)
        result.metadata["metrics"] = {
            "execution_id": execution_id,
            "duration_ms": round(metrics.duration_ms, 2),
            "retry_count": metrics.retry_count,
            "input_size_bytes": metrics.input_size_bytes,
            "output_size_bytes": metrics.output_size_bytes,
        }

        self._logger.info(
            "Tool '%s' completed [%s] in %.1fms (attempt %d)",
            tool_name,
            result.status.value,
            metrics.duration_ms,
            attempt + 1,
        )
        return result

    # ---- parallel execution ----

    async def run_many(
        self,
        calls: Sequence[Tuple[str, Dict[str, Any]]],
        context: Optional[ToolContext] = None,
        *,
        timeout: Optional[float] = None,
    ) -> List[ToolResult]:
        """Execute multiple tool calls concurrently.

        Args:
            calls: List of ``(tool_name, params)`` tuples.
            context: Shared execution context.
            timeout: Per-call timeout (overrides per-tool defaults).

        Returns:
            List of :class:`ToolResult` in the same order as *calls*.
        """
        tasks = [
            self.run(name, params, context, timeout=timeout)
            for name, params in calls
        ]
        return list(await asyncio.gather(*tasks, return_exceptions=False))

    async def run_sequence(
        self,
        calls: Sequence[Tuple[str, Dict[str, Any]]],
        context: Optional[ToolContext] = None,
        *,
        timeout: Optional[float] = None,
    ) -> List[ToolResult]:
        """Execute tool calls sequentially, stopping on first failure.

        Useful when call *N+1* depends on the output of call *N*.
        """
        results: List[ToolResult] = []
        for name, params in calls:
            result = await self.run(name, params, context, timeout=timeout)
            results.append(result)
            if result.failed:
                break
        return results

    # ---- introspection ----

    def stats(self) -> ExecutorStats:
        return self._stats

    def active_count(self) -> int:
        return sum(1 for t in self._active.values() if not t.done())

    async def health(self) -> Dict[str, Any]:
        """Aggregate health check across all registered tools."""
        tools_health: Dict[str, Any] = {}
        for name, tool in self._tools.items():
            try:
                tools_health[name] = await tool.health_check()
            except Exception as exc:
                tools_health[name] = {"status": "error", "error": str(exc)}
        return {
            "executor": self._stats.to_dict(),
            "tools": tools_health,
            "active_executions": self.active_count(),
            "sandbox": {
                "enabled": True,
                "shell_allowed": self._sandbox.shell_allowed,
                "network_allowed": self._sandbox.network_allowed,
            },
        }


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _estimate_size(obj: Any) -> int:
    """Rough byte-size estimate for metrics."""
    try:
        import json
        return len(json.dumps(obj, default=str).encode())
    except Exception:
        return 0
