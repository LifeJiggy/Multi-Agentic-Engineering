"""
Base hook interface for the Multi-Agent Engineering System.

Defines the core abstractions for lifecycle hooks: protocols, enums,
result types, and the abstract base class that all hooks must implement.
"""

from __future__ import annotations

import abc
import asyncio
import enum
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import (
    Any,
    Callable,
    ClassVar,
    Dict,
    Generic,
    List,
    Optional,
    Protocol,
    Set,
    Tuple,
    Type,
    TypeVar,
    Union,
    runtime_checkable,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")
R = TypeVar("R")


class LifecycleEvent(enum.Enum):
    """All lifecycle events that can trigger hooks."""

    PRE_CALL = "pre_call"
    POST_CALL = "post_call"
    ON_ERROR = "on_error"
    ON_AGENT_START = "on_agent_start"
    ON_AGENT_FINISH = "on_agent_finish"
    ON_TOOL_USE = "on_tool_use"
    ON_TOOL_RESULT = "on_tool_result"
    ON_MODEL_SWITCH = "on_model_switch"
    ON_TOKEN_LIMIT = "on_token_limit"
    ON_RATE_LIMIT = "on_rate_limit"
    ON_AUTH_FAILURE = "on_auth_failure"
    ON_SESSION_START = "on_session_start"
    ON_SESSION_END = "on_session_end"
    ON_MEMORY_LOAD = "on_memory_load"
    ON_MEMORY_SAVE = "on_memory_save"
    ON_BUDGET_EXCEEDED = "on_budget_exceeded"

    @classmethod
    def from_string(cls, value: str) -> "LifecycleEvent":
        """Parse a lifecycle event from a string."""
        try:
            return cls(value)
        except ValueError:
            valid = ", ".join(e.value for e in cls)
            raise ValueError(f"Invalid event '{value}'. Valid events: {valid}")


class HookPriority(enum.IntEnum):
    """Hook execution priority. Lower values execute first."""

    CRITICAL = 0
    HIGH = 10
    NORMAL = 50
    LOW = 90
    BACKGROUND = 100

    @classmethod
    def from_value(cls, value: int) -> "HookPriority":
        """Find the closest priority level for a numeric value."""
        for priority in cls:
            if priority.value >= value:
                return priority
        return cls.BACKGROUND


@dataclass(frozen=True)
class HookResult:
    """Result returned by a hook invocation.

    Attributes:
        success: Whether the hook executed successfully.
        modified: Whether the hook modified the input/output data.
        data: The (possibly modified) data payload.
        error: Error message if the hook failed.
        metadata: Arbitrary metadata from the hook execution.
        duration_ms: Execution time in milliseconds.
        hook_id: Unique identifier of the hook that produced this result.
        hook_name: Human-readable name of the hook.
    """

    success: bool = True
    modified: bool = False
    data: Any = None
    error: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    duration_ms: float = 0.0
    hook_id: str = ""
    hook_name: str = ""

    @classmethod
    def ok(cls, data: Any = None, modified: bool = False, **metadata: Any) -> "HookResult":
        """Create a successful result."""
        return cls(success=True, modified=modified, data=data, metadata=metadata)

    @classmethod
    def fail(cls, error: str, **metadata: Any) -> "HookResult":
        """Create a failure result."""
        return cls(success=False, error=error, metadata=metadata)

    @classmethod
    def skip(cls, reason: str = "") -> "HookResult":
        """Create a skipped result (hook chose not to act)."""
        return cls(success=True, modified=False, metadata={"skipped": True, "reason": reason})

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dictionary."""
        return {
            "success": self.success,
            "modified": self.modified,
            "error": self.error,
            "metadata": self.metadata,
            "duration_ms": self.duration_ms,
            "hook_id": self.hook_id,
            "hook_name": self.hook_name,
        }


@dataclass
class HookContext:
    """Context passed to hooks during execution.

    Attributes:
        event: The lifecycle event triggering the hook.
        hook_id: Unique identifier for this hook invocation.
        session_id: Current session identifier.
        agent_id: Current agent identifier.
        timestamp: Unix timestamp when the context was created.
        data: Mutable data payload.
        abort: Set to True by a hook to abort the chain.
        abort_reason: Reason for aborting.
    """

    event: LifecycleEvent
    hook_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    session_id: str = ""
    agent_id: str = ""
    timestamp: float = field(default_factory=time.time)
    data: Dict[str, Any] = field(default_factory=dict)
    abort: bool = False
    abort_reason: str = ""
    _extra: Dict[str, Any] = field(default_factory=dict)

    def set(self, key: str, value: Any) -> None:
        """Set an extra context value."""
        self._extra[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        """Get an extra context value."""
        return self._extra.get(key, default)

    def abort_chain(self, reason: str) -> None:
        """Signal that the hook chain should be aborted."""
        self.abort = True
        self.abort_reason = reason
        logger.info("Hook chain aborted: %s", reason)


@runtime_checkable
class SyncHookProtocol(Protocol[T]):
    """Protocol for synchronous hooks."""

    @property
    def name(self) -> str:
        """Human-readable hook name."""
        ...

    @property
    def priority(self) -> HookPriority:
        """Execution priority."""
        ...

    @property
    def event(self) -> LifecycleEvent:
        """The lifecycle event this hook listens to."""
        ...

    @property
    def enabled(self) -> bool:
        """Whether the hook is currently active."""
        ...

    def before(self, context: HookContext, data: T) -> HookResult:
        """Called before the main operation."""
        ...

    def after(self, context: HookContext, data: T, result: Any) -> HookResult:
        """Called after the main operation."""
        ...


@runtime_checkable
class AsyncHookProtocol(Protocol[T]):
    """Protocol for asynchronous hooks."""

    @property
    def name(self) -> str:
        """Human-readable hook name."""
        ...

    @property
    def priority(self) -> HookPriority:
        """Execution priority."""
        ...

    @property
    def event(self) -> LifecycleEvent:
        """The lifecycle event this hook listens to."""
        ...

    @property
    def enabled(self) -> bool:
        """Whether the hook is currently active."""
        ...

    async def before(self, context: HookContext, data: T) -> HookResult:
        """Called before the main operation."""
        ...

    async def after(self, context: HookContext, data: T, result: Any) -> HookResult:
        """Called after the main operation."""
        ...


class BaseHook(abc.ABC, Generic[T]):
    """Abstract base class for all hooks.

    Subclasses must implement the event property and at least one of
    before/after. The class provides common infrastructure: ID generation,
    enable/disable, error wrapping, and timing.

    Type Parameters:
        T: The type of data this hook processes.
    """

    _hook_counter: ClassVar[int] = 0

    def __init__(
        self,
        name: Optional[str] = None,
        priority: HookPriority = HookPriority.NORMAL,
        enabled: bool = True,
        tags: Optional[Set[str]] = None,
    ) -> None:
        BaseHook._hook_counter += 1
        self._id: str = f"hook_{BaseHook._hook_counter}_{uuid.uuid4().hex[:8]}"
        self._name: str = name or self.__class__.__name__
        self._priority: HookPriority = priority
        self._enabled: bool = enabled
        self._tags: Set[str] = tags or set()
        self._execution_count: int = 0
        self._error_count: int = 0
        self._total_duration_ms: float = 0.0
        self._last_executed_at: Optional[float] = None
        self._logger = logging.getLogger(f"{__name__}.{self.__class__.__name__}")

    @property
    def id(self) -> str:
        """Unique hook identifier."""
        return self._id

    @property
    def name(self) -> str:
        """Human-readable hook name."""
        return self._name

    @name.setter
    def name(self, value: str) -> None:
        self._name = value

    @property
    def priority(self) -> HookPriority:
        """Execution priority."""
        return self._priority

    @priority.setter
    def priority(self, value: HookPriority) -> None:
        if isinstance(value, int):
            value = HookPriority.from_value(value)
        self._priority = value

    @property
    def enabled(self) -> bool:
        """Whether the hook is currently active."""
        return self._enabled

    def enable(self) -> None:
        """Enable this hook."""
        self._enabled = True
        self._logger.debug("Hook '%s' enabled", self._name)

    def disable(self) -> None:
        """Disable this hook."""
        self._enabled = False
        self._logger.debug("Hook '%s' disabled", self._name)

    def toggle(self) -> bool:
        """Toggle the enabled state. Returns new state."""
        self._enabled = not self._enabled
        return self._enabled

    @property
    def tags(self) -> Set[str]:
        """Tags associated with this hook."""
        return self._tags.copy()

    def add_tag(self, tag: str) -> None:
        """Add a tag to this hook."""
        self._tags.add(tag)

    def has_tag(self, tag: str) -> bool:
        """Check if this hook has a specific tag."""
        return tag in self._tags

    @property
    def stats(self) -> Dict[str, Any]:
        """Execution statistics for this hook."""
        avg_duration = (
            self._total_duration_ms / self._execution_count
            if self._execution_count > 0
            else 0.0
        )
        return {
            "id": self._id,
            "name": self._name,
            "priority": self._priority.value,
            "enabled": self._enabled,
            "tags": list(self._tags),
            "execution_count": self._execution_count,
            "error_count": self._error_count,
            "avg_duration_ms": round(avg_duration, 3),
            "total_duration_ms": round(self._total_duration_ms, 3),
            "last_executed_at": self._last_executed_at,
        }

    def reset_stats(self) -> None:
        """Reset execution statistics."""
        self._execution_count = 0
        self._error_count = 0
        self._total_duration_ms = 0.0
        self._last_executed_at = None

    @property
    @abc.abstractmethod
    def event(self) -> LifecycleEvent:
        """The lifecycle event this hook listens to."""
        ...

    def before(self, context: HookContext, data: T) -> HookResult:
        """Called before the main operation. Override in subclasses.

        Args:
            context: The hook execution context.
            data: The input data.

        Returns:
            HookResult indicating success/failure and any modifications.
        """
        return HookResult.ok(data=data)

    def after(self, context: HookContext, data: T, result: Any) -> HookResult:
        """Called after the main operation. Override in subclasses.

        Args:
            context: The hook execution context.
            data: The original input data.
            result: The result of the main operation.

        Returns:
            HookResult indicating success/failure and any modifications.
        """
        return HookResult.ok(data=result)

    def on_error(self, context: HookContext, error: Exception) -> HookResult:
        """Called when an error occurs during hook execution.

        Args:
            context: The hook execution context.
            error: The exception that occurred.

        Returns:
            HookResult for error handling.
        """
        return HookResult.fail(str(error))

    def _execute_before(self, context: HookContext, data: T) -> HookResult:
        """Internal wrapper for before execution with timing and error handling."""
        if not self._enabled:
            return HookResult.skip(reason="hook disabled")

        start = time.monotonic()
        try:
            result = self.before(context, data)
            duration = (time.monotonic() - start) * 1000
            self._execution_count += 1
            self._total_duration_ms += duration
            self._last_executed_at = time.time()
            result = HookResult(
                success=result.success,
                modified=result.modified,
                data=result.data,
                error=result.error,
                metadata=result.metadata,
                duration_ms=duration,
                hook_id=self._id,
                hook_name=self._name,
            )
            if not result.success:
                self._error_count += 1
                self._logger.warning(
                    "Hook '%s' before() failed: %s", self._name, result.error
                )
            return result
        except Exception as exc:
            duration = (time.monotonic() - start) * 1000
            self._execution_count += 1
            self._error_count += 1
            self._total_duration_ms += duration
            self._last_executed_at = time.time()
            self._logger.exception("Hook '%s' before() raised exception", self._name)
            try:
                error_result = self.on_error(context, exc)
                return HookResult(
                    success=error_result.success,
                    modified=False,
                    error=str(exc),
                    metadata={"error_handler_result": error_result.metadata},
                    duration_ms=duration,
                    hook_id=self._id,
                    hook_name=self._name,
                )
            except Exception:
                return HookResult.fail(
                    str(exc),
                    duration_ms=duration,
                    hook_id=self._id,
                    hook_name=self._name,
                )

    def _execute_after(self, context: HookContext, data: T, result: Any) -> HookResult:
        """Internal wrapper for after execution with timing and error handling."""
        if not self._enabled:
            return HookResult.skip(reason="hook disabled")

        start = time.monotonic()
        try:
            hook_result = self.after(context, data, result)
            duration = (time.monotonic() - start) * 1000
            self._execution_count += 1
            self._total_duration_ms += duration
            self._last_executed_at = time.time()
            hook_result = HookResult(
                success=hook_result.success,
                modified=hook_result.modified,
                data=hook_result.data,
                error=hook_result.error,
                metadata=hook_result.metadata,
                duration_ms=duration,
                hook_id=self._id,
                hook_name=self._name,
            )
            if not hook_result.success:
                self._error_count += 1
                self._logger.warning(
                    "Hook '%s' after() failed: %s", self._name, hook_result.error
                )
            return hook_result
        except Exception as exc:
            duration = (time.monotonic() - start) * 1000
            self._execution_count += 1
            self._error_count += 1
            self._total_duration_ms += duration
            self._last_executed_at = time.time()
            self._logger.exception("Hook '%s' after() raised exception", self._name)
            try:
                error_result = self.on_error(context, exc)
                return HookResult(
                    success=error_result.success,
                    modified=False,
                    error=str(exc),
                    metadata={"error_handler_result": error_result.metadata},
                    duration_ms=duration,
                    hook_id=self._id,
                    hook_name=self._name,
                )
            except Exception:
                return HookResult.fail(
                    str(exc),
                    duration_ms=duration,
                    hook_id=self._id,
                    hook_name=self._name,
                )

    def __repr__(self) -> str:
        return (
            f"<{self.__class__.__name__} id={self._id!r} name={self._name!r} "
            f"priority={self._priority.name} enabled={self._enabled}>"
        )

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, BaseHook):
            return NotImplemented
        return self._id == other._id

    def __hash__(self) -> int:
        return hash(self._id)


class AsyncBaseHook(BaseHook[T], abc.ABC):
    """Abstract base class for asynchronous hooks.

    Provides async versions of before/after with the same infrastructure
    as BaseHook.
    """

    async def before(self, context: HookContext, data: T) -> HookResult:
        """Async before hook. Override in subclasses."""
        return HookResult.ok(data=data)

    async def after(self, context: HookContext, data: T, result: Any) -> HookResult:
        """Async after hook. Override in subclasses."""
        return HookResult.ok(data=result)

    async def on_error(self, context: HookContext, error: Exception) -> HookResult:
        """Async error hook."""
        return HookResult.fail(str(error))

    async def _execute_before(self, context: HookContext, data: T) -> HookResult:
        """Internal async wrapper for before execution."""
        if not self._enabled:
            return HookResult.skip(reason="hook disabled")

        start = time.monotonic()
        try:
            result = await self.before(context, data)
            duration = (time.monotonic() - start) * 1000
            self._execution_count += 1
            self._total_duration_ms += duration
            self._last_executed_at = time.time()
            result = HookResult(
                success=result.success,
                modified=result.modified,
                data=result.data,
                error=result.error,
                metadata=result.metadata,
                duration_ms=duration,
                hook_id=self._id,
                hook_name=self._name,
            )
            if not result.success:
                self._error_count += 1
            return result
        except Exception as exc:
            duration = (time.monotonic() - start) * 1000
            self._execution_count += 1
            self._error_count += 1
            self._total_duration_ms += duration
            self._last_executed_at = time.time()
            self._logger.exception("Async hook '%s' before() raised", self._name)
            try:
                error_result = await self.on_error(context, exc)
                return HookResult(
                    success=error_result.success,
                    error=str(exc),
                    duration_ms=duration,
                    hook_id=self._id,
                    hook_name=self._name,
                )
            except Exception:
                return HookResult.fail(str(exc), duration_ms=duration)

    async def _execute_after(
        self, context: HookContext, data: T, result: Any
    ) -> HookResult:
        """Internal async wrapper for after execution."""
        if not self._enabled:
            return HookResult.skip(reason="hook disabled")

        start = time.monotonic()
        try:
            hook_result = await self.after(context, data, result)
            duration = (time.monotonic() - start) * 1000
            self._execution_count += 1
            self._total_duration_ms += duration
            self._last_executed_at = time.time()
            hook_result = HookResult(
                success=hook_result.success,
                modified=hook_result.modified,
                data=hook_result.data,
                error=hook_result.error,
                metadata=hook_result.metadata,
                duration_ms=duration,
                hook_id=self._id,
                hook_name=self._name,
            )
            if not hook_result.success:
                self._error_count += 1
            return hook_result
        except Exception as exc:
            duration = (time.monotonic() - start) * 1000
            self._execution_count += 1
            self._error_count += 1
            self._total_duration_ms += duration
            self._last_executed_at = time.time()
            self._logger.exception("Async hook '%s' after() raised", self._name)
            try:
                error_result = await self.on_error(context, exc)
                return HookResult(
                    success=error_result.success,
                    error=str(exc),
                    duration_ms=duration,
                    hook_id=self._id,
                    hook_name=self._name,
                )
            except Exception:
                return HookResult.fail(str(exc), duration_ms=duration)


class CompositeHook(BaseHook[T]):
    """A hook that delegates to a list of child hooks in priority order.

    Useful for grouping related hooks under a single registration.
    """

    def __init__(
        self,
        name: str,
        event: LifecycleEvent,
        hooks: Optional[List[BaseHook[T]]] = None,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None:
        super().__init__(name=name, priority=priority)
        self._event = event
        self._hooks: List[BaseHook[T]] = sorted(
            hooks or [], key=lambda h: h.priority.value
        )

    @property
    def event(self) -> LifecycleEvent:
        return self._event

    def add_hook(self, hook: BaseHook[T]) -> None:
        """Add a child hook and re-sort by priority."""
        self._hooks.append(hook)
        self._hooks.sort(key=lambda h: h.priority.value)

    def remove_hook(self, hook_id: str) -> bool:
        """Remove a child hook by ID. Returns True if found."""
        for i, h in enumerate(self._hooks):
            if h.id == hook_id:
                self._hooks.pop(i)
                return True
        return False

    def before(self, context: HookContext, data: T) -> HookResult:
        """Execute all child before hooks in priority order."""
        current_data = data
        last_result = HookResult.ok(data=current_data)
        for hook in self._hooks:
            result = hook._execute_before(context, current_data)
            if not result.success:
                return result
            if result.modified and result.data is not None:
                current_data = result.data
            last_result = result
        if current_data is not data:
            last_result = HookResult(ok=True, modified=True, data=current_data)
        return last_result

    def after(self, context: HookContext, data: T, result: Any) -> HookResult:
        """Execute all child after hooks in priority order."""
        current_result = result
        last_hook_result = HookResult.ok(data=current_result)
        for hook in self._hooks:
            hook_result = hook._execute_after(context, data, current_result)
            if not hook_result.success:
                return hook_result
            if hook_result.modified and hook_result.data is not None:
                current_result = hook_result.data
            last_hook_result = hook_result
        if current_result is not result:
            last_hook_result = HookResult(ok=True, modified=True, data=current_result)
        return last_hook_result

    @property
    def child_count(self) -> int:
        """Number of child hooks."""
        return len(self._hooks)

    def get_child(self, hook_id: str) -> Optional[BaseHook[T]]:
        """Get a child hook by ID."""
        for h in self._hooks:
            if h.id == hook_id:
                return h
        return None


class ConditionalHook(BaseHook[T]):
    """A hook that only executes when a condition is met.

    Wraps another hook and gates execution on a callable predicate.
    """

    def __init__(
        self,
        inner: BaseHook[T],
        condition: Callable[[HookContext, T], bool],
        name: Optional[str] = None,
    ) -> None:
        super().__init__(
            name=name or f"conditional({inner.name})",
            priority=inner.priority,
            enabled=inner.enabled,
        )
        self._inner = inner
        self._condition = condition

    @property
    def event(self) -> LifecycleEvent:
        return self._inner.event

    def before(self, context: HookContext, data: T) -> HookResult:
        if self._condition(context, data):
            return self._inner._execute_before(context, data)
        return HookResult.skip(reason="condition not met")

    def after(self, context: HookContext, data: T, result: Any) -> HookResult:
        if self._condition(context, data):
            return self._inner._execute_after(context, data, result)
        return HookResult.skip(reason="condition not met")


class TeeHook(BaseHook[T]):
    """A hook that observes data without modifying it.

    Useful for logging, metrics, and auditing where you need to see
    the data but shouldn't change it.
    """

    def __init__(
        self,
        name: str,
        event: LifecycleEvent,
        on_before: Optional[Callable[[HookContext, T], None]] = None,
        on_after: Optional[Callable[[HookContext, T, Any], None]] = None,
        priority: HookPriority = HookPriority.BACKGROUND,
    ) -> None:
        super().__init__(name=name, priority=priority)
        self._event = event
        self._on_before = on_before
        self._on_after = on_after

    @property
    def event(self) -> LifecycleEvent:
        return self._event

    def before(self, context: HookContext, data: T) -> HookResult:
        if self._on_before:
            try:
                self._on_before(context, data)
            except Exception as exc:
                self._logger.warning("TeeHook '%s' on_before error: %s", self._name, exc)
        return HookResult.ok(data=data)

    def after(self, context: HookContext, data: T, result: Any) -> HookResult:
        if self._on_after:
            try:
                self._on_after(context, data, result)
            except Exception as exc:
                self._logger.warning("TeeHook '%s' on_after error: %s", self._name, exc)
        return HookResult.ok(data=result)


class ThrottleHook(BaseHook[T]):
    """A hook that limits execution frequency.

    Wraps another hook and only allows it to execute at most once
    per specified interval.
    """

    def __init__(
        self,
        inner: BaseHook[T],
        interval_seconds: float = 1.0,
        name: Optional[str] = None,
    ) -> None:
        super().__init__(
            name=name or f"throttle({inner.name})",
            priority=inner.priority,
            enabled=inner.enabled,
        )
        self._inner = inner
        self._interval = interval_seconds
        self._last_execution: float = 0.0
        self._skip_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return self._inner.event

    def _should_execute(self) -> bool:
        now = time.monotonic()
        if now - self._last_execution >= self._interval:
            self._last_execution = now
            return True
        self._skip_count += 1
        return False

    def before(self, context: HookContext, data: T) -> HookResult:
        if self._should_execute():
            return self._inner._execute_before(context, data)
        return HookResult.skip(reason="throttled")

    def after(self, context: HookContext, data: T, result: Any) -> HookResult:
        if self._should_execute():
            return self._inner._execute_after(context, data, result)
        return HookResult.skip(reason="throttled")

    @property
    def throttle_stats(self) -> Dict[str, Any]:
        """Throttle-specific statistics."""
        return {
            "interval_seconds": self._interval,
            "skip_count": self._skip_count,
            "last_execution": self._last_execution,
        }


class TimeoutHook(BaseHook[T]):
    """A hook that enforces a timeout on execution.

    Wraps another hook and cancels it if it exceeds the time limit.
    Only works with async hooks.
    """

    def __init__(
        self,
        inner: AsyncBaseHook[T],
        timeout_seconds: float = 5.0,
        name: Optional[str] = None,
    ) -> None:
        super().__init__(
            name=name or f"timeout({inner.name})",
            priority=inner.priority,
            enabled=inner.enabled,
        )
        self._inner = inner
        self._timeout = timeout_seconds
        self._timeout_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return self._inner.event

    async def before(self, context: HookContext, data: T) -> HookResult:
        try:
            result = await asyncio.wait_for(
                self._inner._execute_before(context, data),
                timeout=self._timeout,
            )
            return result
        except asyncio.TimeoutError:
            self._timeout_count += 1
            self._logger.warning(
                "Hook '%s' timed out after %.1fs", self._inner.name, self._timeout
            )
            return HookResult.fail(
                f"Hook timed out after {self._timeout}s",
                timeout=True,
                timeout_seconds=self._timeout,
            )

    async def after(self, context: HookContext, data: T, result: Any) -> HookResult:
        try:
            hook_result = await asyncio.wait_for(
                self._inner._execute_after(context, data, result),
                timeout=self._timeout,
            )
            return hook_result
        except asyncio.TimeoutError:
            self._timeout_count += 1
            return HookResult.fail(
                f"Hook timed out after {self._timeout}s",
                timeout=True,
            )


class RetryHook(BaseHook[T]):
    """A hook that retries failed executions with configurable backoff."""

    def __init__(
        self,
        inner: BaseHook[T],
        max_retries: int = 3,
        backoff_factor: float = 1.0,
        name: Optional[str] = None,
    ) -> None:
        super().__init__(
            name=name or f"retry({inner.name})",
            priority=inner.priority,
            enabled=inner.enabled,
        )
        self._inner = inner
        self._max_retries = max_retries
        self._backoff_factor = backoff_factor
        self._retry_counts: Dict[str, int] = {}

    @property
    def event(self) -> LifecycleEvent:
        return self._inner.event

    def before(self, context: HookContext, data: T) -> HookResult:
        last_error: Optional[HookResult] = None
        for attempt in range(self._max_retries + 1):
            result = self._inner._execute_before(context, data)
            if result.success:
                if attempt > 0:
                    self._logger.info(
                        "Hook '%s' succeeded on attempt %d",
                        self._inner.name,
                        attempt + 1,
                    )
                return result
            last_error = result
            if attempt < self._max_retries:
                delay = self._backoff_factor * (2 ** attempt)
                time.sleep(delay)
        self._retry_counts[context.hook_id] = self._max_retries
        return last_error or HookResult.fail("All retries exhausted")

    def after(self, context: HookContext, data: T, result: Any) -> HookResult:
        last_error: Optional[HookResult] = None
        for attempt in range(self._max_retries + 1):
            hook_result = self._inner._execute_after(context, data, result)
            if hook_result.success:
                return hook_result
            last_error = hook_result
            if attempt < self._max_retries:
                delay = self._backoff_factor * (2 ** attempt)
                time.sleep(delay)
        return last_error or HookResult.fail("All retries exhausted")
