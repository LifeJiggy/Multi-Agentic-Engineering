"""
Hook registry for the Multi-Agent Engineering System.

Provides the central registry for managing, discovering, and executing
hooks across all lifecycle events.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import (
    Any,
    Callable,
    Dict,
    Generator,
    Iterator,
    List,
    Optional,
    Set,
    Tuple,
    Type,
    Union,
)

from .base import (
    AsyncBaseHook,
    BaseHook,
    CompositeHook,
    HookContext,
    HookPriority,
    HookResult,
    LifecycleEvent,
)

logger = logging.getLogger(__name__)


@dataclass
class HookChainMetrics:
    """Metrics for a single hook chain execution."""

    event: str
    hooks_executed: int = 0
    hooks_succeeded: int = 0
    hooks_failed: int = 0
    hooks_skipped: int = 0
    total_duration_ms: float = 0.0
    data_modified: bool = False
    chain_aborted: bool = False
    abort_reason: str = ""
    timestamp: float = field(default_factory=time.time)


@dataclass
class RegistryMetrics:
    """Aggregate metrics for the hook registry."""

    total_registrations: int = 0
    total_executions: int = 0
    total_hook_executions: int = 0
    total_errors: int = 0
    avg_execution_time_ms: float = 0.0
    executions_by_event: Dict[str, int] = field(default_factory=lambda: defaultdict(int))
    errors_by_event: Dict[str, int] = field(default_factory=lambda: defaultdict(int))


class HookRegistry:
    """Central registry for managing and executing hooks.

    Provides methods to register, unregister, enable, disable, and
    execute hooks. Supports priority-based ordering, event filtering,
    and comprehensive metrics collection.
    """

    def __init__(
        self,
        max_hooks_per_event: int = 100,
        enable_metrics: bool = True,
        thread_safe: bool = True,
    ) -> None:
        self._max_hooks_per_event = max_hooks_per_event
        self._enable_metrics = enable_metrics
        self._thread_safe = thread_safe

        self._hooks: Dict[str, BaseHook] = {}
        self._event_hooks: Dict[LifecycleEvent, List[str]] = defaultdict(list)
        self._hook_tags: Dict[str, Set[str]] = defaultdict(set)
        self._disabled_hooks: Set[str] = set()

        self._metrics = RegistryMetrics()
        self._execution_history: List[HookChainMetrics] = []
        self._max_history = 10000

        self._lock = threading.RLock() if thread_safe else None

    def _acquire_lock(self) -> None:
        """Acquire the thread lock if thread safety is enabled."""
        if self._lock:
            self._lock.acquire()

    def _release_lock(self) -> None:
        """Release the thread lock if thread safety is enabled."""
        if self._lock:
            self._lock.release()

    def register(
        self,
        hook: BaseHook,
        tags: Optional[Set[str]] = None,
    ) -> str:
        """Register a hook with the registry.

        Args:
            hook: The hook instance to register.
            tags: Optional tags for the hook.

        Returns:
            The hook's unique ID.
        """
        self._acquire_lock()
        try:
            if hook.id in self._hooks:
                raise ValueError(f"Hook '{hook.id}' is already registered")

            event = hook.event
            if len(self._event_hooks[event]) >= self._max_hooks_per_event:
                raise ValueError(
                    f"Max hooks ({self._max_hooks_per_event}) reached for event {event.value}"
                )

            self._hooks[hook.id] = hook
            self._event_hooks[event].append(hook.id)
            self._sort_hooks_for_event(event)

            if tags:
                self._hook_tags[hook.id] = tags
                hook._tags.update(tags)

            self._metrics.total_registrations += 1
            logger.debug(
                "Hook registered: id=%s name=%s event=%s priority=%s",
                hook.id,
                hook.name,
                event.value,
                hook.priority.name,
            )
            return hook.id
        finally:
            self._release_lock()

    def unregister(self, hook_id: str) -> bool:
        """Unregister a hook by ID.

        Args:
            hook_id: The unique ID of the hook to remove.

        Returns:
            True if the hook was found and removed.
        """
        self._acquire_lock()
        try:
            hook = self._hooks.pop(hook_id, None)
            if not hook:
                return False

            event = hook.event
            self._event_hooks[event] = [
                hid for hid in self._event_hooks[event] if hid != hook_id
            ]
            self._hook_tags.pop(hook_id, None)
            self._disabled_hooks.discard(hook_id)

            logger.debug("Hook unregistered: id=%s name=%s", hook_id, hook.name)
            return True
        finally:
            self._release_lock()

    def get_hook(self, hook_id: str) -> Optional[BaseHook]:
        """Get a hook by ID."""
        return self._hooks.get(hook_id)

    def get_hooks_by_event(
        self, event: LifecycleEvent, enabled_only: bool = True
    ) -> List[BaseHook]:
        """Get all hooks for a specific event.

        Args:
            event: The lifecycle event to filter by.
            enabled_only: If True, only return enabled hooks.

        Returns:
            List of hooks sorted by priority.
        """
        hook_ids = self._event_hooks.get(event, [])
        hooks = []
        for hid in hook_ids:
            hook = self._hooks.get(hid)
            if hook and (not enabled_only or (hook.enabled and hid not in self._disabled_hooks)):
                hooks.append(hook)
        return hooks

    def get_hooks_by_tag(self, tag: str) -> List[BaseHook]:
        """Get all hooks with a specific tag."""
        hook_ids = [
            hid for hid, tags in self._hook_tags.items() if tag in tags
        ]
        return [self._hooks[hid] for hid in hook_ids if hid in self._hooks]

    def enable_hook(self, hook_id: str) -> bool:
        """Enable a hook.

        Args:
            hook_id: The hook ID to enable.

        Returns:
            True if the hook was found and enabled.
        """
        hook = self._hooks.get(hook_id)
        if not hook:
            return False

        hook.enable()
        self._disabled_hooks.discard(hook_id)
        logger.debug("Hook enabled: %s", hook_id)
        return True

    def disable_hook(self, hook_id: str) -> bool:
        """Disable a hook.

        Args:
            hook_id: The hook ID to disable.

        Returns:
            True if the hook was found and disabled.
        """
        hook = self._hooks.get(hook_id)
        if not hook:
            return False

        hook.disable()
        self._disabled_hooks.add(hook_id)
        logger.debug("Hook disabled: %s", hook_id)
        return True

    def enable_all(self) -> int:
        """Enable all hooks. Returns count of hooks enabled."""
        count = 0
        with self._lock or threading.RLock():
            for hook_id in list(self._hooks.keys()):
                if self.enable_hook(hook_id):
                    count += 1
        return count

    def disable_all(self) -> int:
        """Disable all hooks. Returns count of hooks disabled."""
        count = 0
        with self._lock or threading.RLock():
            for hook_id in list(self._hooks.keys()):
                if self.disable_hook(hook_id):
                    count += 1
        return count

    def enable_by_tag(self, tag: str) -> int:
        """Enable all hooks with a specific tag."""
        count = 0
        for hook in self.get_hooks_by_tag(tag):
            if self.enable_hook(hook.id):
                count += 1
        return count

    def disable_by_tag(self, tag: str) -> int:
        """Disable all hooks with a specific tag."""
        count = 0
        for hook in self.get_hooks_by_tag(tag):
            if self.disable_hook(hook.id):
                count += 1
        return count

    def clear(self) -> None:
        """Remove all hooks from the registry."""
        self._acquire_lock()
        try:
            self._hooks.clear()
            self._event_hooks.clear()
            self._hook_tags.clear()
            self._disabled_hooks.clear()
            logger.debug("Registry cleared")
        finally:
            self._release_lock()

    def _sort_hooks_for_event(self, event: LifecycleEvent) -> None:
        """Sort hooks for an event by priority."""
        hook_ids = self._event_hooks[event]
        self._event_hooks[event] = sorted(
            hook_ids,
            key=lambda hid: self._hooks[hid].priority.value if hid in self._hooks else 999,
        )

    def _sort_all_events(self) -> None:
        """Re-sort hooks for all events."""
        for event in self._event_hooks:
            self._sort_hooks_for_event(event)

    def execute_chain(
        self,
        event: LifecycleEvent,
        context: HookContext,
        data: Dict[str, Any],
        phase: str = "before",
    ) -> Tuple[HookResult, Dict[str, Any]]:
        """Execute the hook chain for an event.

        Runs all hooks for the given event in priority order, passing
        data through each hook and collecting results.

        Args:
            event: The lifecycle event.
            context: The hook execution context.
            data: The data to process through the chain.
            phase: Either "before" or "after".

        Returns:
            Tuple of (final HookResult, processed data).
        """
        start_time = time.monotonic()
        chain_metrics = HookChainMetrics(event=event.value)

        hooks = self.get_hooks_by_event(event, enabled_only=True)
        current_data = dict(data)
        last_result = HookResult.ok(data=current_data)

        for hook in hooks:
            if context.abort:
                chain_metrics.chain_aborted = True
                chain_metrics.abort_reason = context.abort_reason
                break

            try:
                if phase == "before":
                    result = hook._execute_before(context, current_data)
                else:
                    result = hook._execute_after(context, current_data, current_data)

                chain_metrics.hooks_executed += 1

                if result.success:
                    chain_metrics.hooks_succeeded += 1
                    if result.modified and result.data is not None:
                        current_data = result.data if isinstance(result.data, dict) else current_data
                        chain_metrics.data_modified = True
                else:
                    chain_metrics.hooks_failed += 1
                    last_result = result
                    if not result.modified:
                        break

                if result.metadata.get("skipped"):
                    chain_metrics.hooks_skipped += 1

            except Exception as exc:
                chain_metrics.hooks_failed += 1
                self._metrics.total_errors += 1
                self._metrics.errors_by_event[event.value] += 1
                logger.exception(
                    "Hook '%s' raised exception during %s", hook.name, phase
                )
                last_result = HookResult.fail(str(exc))

        chain_metrics.total_duration_ms = (time.monotonic() - start_time) * 1000
        self._metrics.total_executions += 1
        self._metrics.total_hook_executions += chain_metrics.hooks_executed
        self._metrics.executions_by_event[event.value] += 1

        if self._enable_metrics:
            self._execution_history.append(chain_metrics)
            if len(self._execution_history) > self._max_history:
                self._execution_history = self._execution_history[-self._max_history // 2 :]

        return last_result, current_data

    async def execute_chain_async(
        self,
        event: LifecycleEvent,
        context: HookContext,
        data: Dict[str, Any],
        phase: str = "before",
    ) -> Tuple[HookResult, Dict[str, Any]]:
        """Execute the hook chain asynchronously.

        Runs async hooks for the given event, awaiting each one
        before proceeding to the next.

        Args:
            event: The lifecycle event.
            context: The hook execution context.
            data: The data to process through the chain.
            phase: Either "before" or "after".

        Returns:
            Tuple of (final HookResult, processed data).
        """
        start_time = time.monotonic()
        chain_metrics = HookChainMetrics(event=event.value)

        hooks = self.get_hooks_by_event(event, enabled_only=True)
        current_data = dict(data)
        last_result = HookResult.ok(data=current_data)

        for hook in hooks:
            if context.abort:
                chain_metrics.chain_aborted = True
                chain_metrics.abort_reason = context.abort_reason
                break

            try:
                if isinstance(hook, AsyncBaseHook):
                    if phase == "before":
                        result = await hook._execute_before(context, current_data)
                    else:
                        result = await hook._execute_after(context, current_data, current_data)
                else:
                    if phase == "before":
                        result = hook._execute_before(context, current_data)
                    else:
                        result = hook._execute_after(context, current_data, current_data)

                chain_metrics.hooks_executed += 1

                if result.success:
                    chain_metrics.hooks_succeeded += 1
                    if result.modified and result.data is not None:
                        current_data = result.data if isinstance(result.data, dict) else current_data
                        chain_metrics.data_modified = True
                else:
                    chain_metrics.hooks_failed += 1
                    last_result = result
                    if not result.modified:
                        break

            except Exception as exc:
                chain_metrics.hooks_failed += 1
                self._metrics.total_errors += 1
                logger.exception(
                    "Async hook '%s' raised exception during %s", hook.name, phase
                )
                last_result = HookResult.fail(str(exc))

        chain_metrics.total_duration_ms = (time.monotonic() - start_time) * 1000
        self._metrics.total_executions += 1
        self._metrics.total_hook_executions += chain_metrics.hooks_executed

        if self._enable_metrics:
            self._execution_history.append(chain_metrics)

        return last_result, current_data

    def get_metrics(self) -> Dict[str, Any]:
        """Get registry metrics."""
        avg_time = 0.0
        if self._execution_history:
            total_time = sum(m.total_duration_ms for m in self._execution_history)
            avg_time = total_time / len(self._execution_history)

        return {
            "total_hooks": len(self._hooks),
            "hooks_by_event": {
                event.value: len(hids)
                for event, hids in self._event_hooks.items()
            },
            "enabled_hooks": len(self._hooks) - len(self._disabled_hooks),
            "disabled_hooks": len(self._disabled_hooks),
            "total_registrations": self._metrics.total_registrations,
            "total_executions": self._metrics.total_executions,
            "total_hook_executions": self._metrics.total_hook_executions,
            "total_errors": self._metrics.total_errors,
            "avg_execution_time_ms": round(avg_time, 3),
            "executions_by_event": dict(self._metrics.executions_by_event),
            "errors_by_event": dict(self._metrics.errors_by_event),
        }

    def get_execution_history(
        self, event: Optional[LifecycleEvent] = None, limit: int = 100
    ) -> List[HookChainMetrics]:
        """Get execution history."""
        history = self._execution_history
        if event:
            history = [m for m in history if m.event == event.value]
        return history[-limit:]

    def reset_metrics(self) -> None:
        """Reset all metrics."""
        self._metrics = RegistryMetrics()
        self._execution_history.clear()

    def snapshot(self) -> Dict[str, Any]:
        """Create a snapshot of the registry state."""
        return {
            "hooks": {
                hid: {
                    "name": hook.name,
                    "event": hook.event.value,
                    "priority": hook.priority.value,
                    "enabled": hook.enabled,
                    "tags": list(hook.tags),
                }
                for hid, hook in self._hooks.items()
            },
            "event_hooks": {
                event.value: list(hids)
                for event, hids in self._event_hooks.items()
            },
            "metrics": self.get_metrics(),
        }

    def __len__(self) -> int:
        """Get the number of registered hooks."""
        return len(self._hooks)

    def __contains__(self, hook_id: str) -> bool:
        """Check if a hook is registered."""
        return hook_id in self._hooks

    def __iter__(self) -> Iterator[BaseHook]:
        """Iterate over all registered hooks."""
        return iter(self._hooks.values())

    def __repr__(self) -> str:
        return (
            f"<HookRegistry hooks={len(self._hooks)} "
            f"events={len(self._event_hooks)}>"
        )


class HookRegistryBuilder:
    """Builder for constructing a HookRegistry with a fluent API.

    Simplifies the process of setting up a registry with multiple
    hooks and configuration.
    """

    def __init__(self) -> None:
        self._registry = HookRegistry()
        self._hooks: List[Tuple[BaseHook, Optional[Set[str]]]] = []

    def add_hook(
        self, hook: BaseHook, tags: Optional[Set[str]] = None
    ) -> "HookRegistryBuilder":
        """Add a hook to be registered."""
        self._hooks.append((hook, tags))
        return self

    def add_hooks(
        self, hooks: List[BaseHook], tags: Optional[Set[str]] = None
    ) -> "HookRegistryBuilder":
        """Add multiple hooks to be registered."""
        for hook in hooks:
            self._hooks.append((hook, tags))
        return self

    def with_max_hooks_per_event(self, max_hooks: int) -> "HookRegistryBuilder":
        """Set the maximum hooks per event."""
        self._registry._max_hooks_per_event = max_hooks
        return self

    def with_metrics(self, enabled: bool = True) -> "HookRegistryBuilder":
        """Enable or disable metrics collection."""
        self._registry._enable_metrics = enabled
        return self

    def with_thread_safety(self, enabled: bool = True) -> "HookRegistryBuilder":
        """Enable or disable thread safety."""
        self._registry._thread_safe = enabled
        if enabled and not self._registry._lock:
            self._registry._lock = threading.RLock()
        elif not enabled:
            self._registry._lock = None
        return self

    def build(self) -> HookRegistry:
        """Build and return the configured registry."""
        for hook, tags in self._hooks:
            self._registry.register(hook, tags=tags)
        return self._registry


class HookPipeline:
    """A pipeline that chains multiple hooks for complex processing.

    Provides a composable way to build hook processing pipelines
    with branching and conditional execution.
    """

    def __init__(
        self,
        name: str,
        event: LifecycleEvent,
        hooks: Optional[List[BaseHook]] = None,
    ) -> None:
        self._name = name
        self._event = event
        self._hooks: List[BaseHook] = sorted(
            hooks or [], key=lambda h: h.priority.value
        )
        self._conditions: Dict[str, Callable[[Dict[str, Any]], bool]] = {}
        self._branches: Dict[str, List[BaseHook]] = {}

    @property
    def name(self) -> str:
        """Pipeline name."""
        return self._name

    @property
    def event(self) -> LifecycleEvent:
        """Pipeline event."""
        return self._event

    def add_hook(self, hook: BaseHook) -> "HookPipeline":
        """Add a hook to the pipeline."""
        self._hooks.append(hook)
        self._hooks.sort(key=lambda h: h.priority.value)
        return self

    def add_condition(
        self, hook_id: str, condition: Callable[[Dict[str, Any]], bool]
    ) -> "HookPipeline":
        """Add a condition to a hook."""
        self._conditions[hook_id] = condition
        return self

    def add_branch(
        self, name: str, hooks: List[BaseHook]
    ) -> "HookPipeline":
        """Add a named branch of hooks."""
        self._branches[name] = sorted(hooks, key=lambda h: h.priority.value)
        return self

    def execute(
        self, context: HookContext, data: Dict[str, Any]
    ) -> Tuple[HookResult, Dict[str, Any]]:
        """Execute the pipeline."""
        current_data = dict(data)
        last_result = HookResult.ok(data=current_data)

        for hook in self._hooks:
            condition = self._conditions.get(hook.id)
            if condition and not condition(current_data):
                continue

            result = hook._execute_before(context, current_data)
            if not result.success:
                return result, current_data

            if result.modified and result.data is not None:
                current_data = result.data if isinstance(result.data, dict) else current_data

            last_result = result

        return last_result, current_data

    def get_hooks(self) -> List[BaseHook]:
        """Get all hooks in the pipeline."""
        return list(self._hooks)

    def __len__(self) -> int:
        return len(self._hooks)

    def __repr__(self) -> str:
        return f"<HookPipeline name={self._name!r} hooks={len(self._hooks)}>"


class HookManager:
    """High-level manager for the hook system.

    Provides convenience methods for common hook operations and
    manages the lifecycle of the hook registry.
    """

    def __init__(
        self,
        registry: Optional[HookRegistry] = None,
        auto_setup_defaults: bool = True,
    ) -> None:
        self._registry = registry or HookRegistry()
        self._pipelines: Dict[str, HookPipeline] = {}
        self._setup_complete = False

        if auto_setup_defaults:
            self._setup_default_hooks()

    @property
    def registry(self) -> HookRegistry:
        """The underlying hook registry."""
        return self._registry

    def _setup_default_hooks(self) -> None:
        """Set up default hooks for the system."""
        self._setup_complete = True

    def register_hook(
        self,
        hook: BaseHook,
        tags: Optional[Set[str]] = None,
    ) -> str:
        """Register a hook with the manager."""
        return self._registry.register(hook, tags=tags)

    def unregister_hook(self, hook_id: str) -> bool:
        """Unregister a hook."""
        return self._registry.unregister(hook_id)

    def add_pipeline(self, pipeline: HookPipeline) -> None:
        """Add a processing pipeline."""
        self._pipelines[pipeline.name] = pipeline

    def remove_pipeline(self, name: str) -> bool:
        """Remove a processing pipeline."""
        return self._pipelines.pop(name, None) is not None

    def get_pipeline(self, name: str) -> Optional[HookPipeline]:
        """Get a pipeline by name."""
        return self._pipelines.get(name)

    def execute_hooks(
        self,
        event: LifecycleEvent,
        context: HookContext,
        data: Dict[str, Any],
        phase: str = "before",
    ) -> Tuple[HookResult, Dict[str, Any]]:
        """Execute hooks for an event."""
        return self._registry.execute_chain(event, context, data, phase)

    async def execute_hooks_async(
        self,
        event: LifecycleEvent,
        context: HookContext,
        data: Dict[str, Any],
        phase: str = "before",
    ) -> Tuple[HookResult, Dict[str, Any]]:
        """Execute hooks for an event asynchronously."""
        return await self._registry.execute_chain_async(event, context, data, phase)

    def execute_pipeline(
        self,
        pipeline_name: str,
        context: HookContext,
        data: Dict[str, Any],
    ) -> Tuple[HookResult, Dict[str, Any]]:
        """Execute a named pipeline."""
        pipeline = self._pipelines.get(pipeline_name)
        if not pipeline:
            raise ValueError(f"Pipeline '{pipeline_name}' not found")
        return pipeline.execute(context, data)

    def get_stats(self) -> Dict[str, Any]:
        """Get comprehensive statistics."""
        return {
            "registry": self._registry.get_metrics(),
            "pipelines": {
                name: {"hook_count": len(p)}
                for name, p in self._pipelines.items()
            },
        }

    def reset(self) -> None:
        """Reset the entire hook system."""
        self._registry.clear()
        self._pipelines.clear()
        self._setup_complete = False


def create_default_registry(
    pre_call_hooks: Optional[List[BaseHook]] = None,
    post_call_hooks: Optional[List[BaseHook]] = None,
    error_hooks: Optional[List[BaseHook]] = None,
    agent_start_hooks: Optional[List[BaseHook]] = None,
    agent_finish_hooks: Optional[List[BaseHook]] = None,
    tool_hooks: Optional[List[BaseHook]] = None,
) -> HookRegistry:
    """Create a hook registry with default hooks.

    Convenience function to set up a registry with standard hooks
    for each lifecycle event.

    Args:
        pre_call_hooks: Hooks for pre-API-call events.
        post_call_hooks: Hooks for post-API-call events.
        error_hooks: Hooks for error events.
        agent_start_hooks: Hooks for agent start events.
        agent_finish_hooks: Hooks for agent finish events.
        tool_hooks: Hooks for tool usage events.

    Returns:
        A configured HookRegistry instance.
    """
    registry = HookRegistry()

    all_hooks: List[Tuple[BaseHook, LifecycleEvent]] = []

    if pre_call_hooks:
        all_hooks.extend((h, LifecycleEvent.PRE_CALL) for h in pre_call_hooks)
    if post_call_hooks:
        all_hooks.extend((h, LifecycleEvent.POST_CALL) for h in post_call_hooks)
    if error_hooks:
        all_hooks.extend((h, LifecycleEvent.ON_ERROR) for h in error_hooks)
    if agent_start_hooks:
        all_hooks.extend((h, LifecycleEvent.ON_AGENT_START) for h in agent_start_hooks)
    if agent_finish_hooks:
        all_hooks.extend((h, LifecycleEvent.ON_AGENT_FINISH) for h in agent_finish_hooks)
    if tool_hooks:
        all_hooks.extend((h, LifecycleEvent.ON_TOOL_USE) for h in tool_hooks)

    for hook, _ in all_hooks:
        registry.register(hook)

    logger.info(
        "Default registry created with %d hooks across %d events",
        len(all_hooks),
        len(set(event for _, event in all_hooks)),
    )

    return registry


class HookMiddleware:
    """Middleware that wraps hook execution with cross-cutting concerns.

    Adds logging, timing, error handling, and other middleware-like
    behavior around hook execution.
    """

    def __init__(
        self,
        registry: HookRegistry,
        enable_logging: bool = True,
        enable_timing: bool = True,
        error_handler: Optional[Callable[[Exception, HookContext], None]] = None,
    ) -> None:
        self._registry = registry
        self._enable_logging = enable_logging
        self._enable_timing = enable_timing
        self._error_handler = error_handler
        self._execution_log: List[Dict[str, Any]] = []
        self._max_log_size = 10000

    def _log_execution(
        self,
        event: LifecycleEvent,
        context: HookContext,
        duration_ms: float,
        success: bool,
    ) -> None:
        """Log hook execution details."""
        if not self._enable_logging:
            return

        entry = {
            "event": event.value,
            "hook_id": context.hook_id,
            "session_id": context.session_id,
            "duration_ms": round(duration_ms, 3),
            "success": success,
            "timestamp": time.time(),
        }
        self._execution_log.append(entry)

        if len(self._execution_log) > self._max_log_size:
            self._execution_log = self._execution_log[-self._max_log_size // 2 :]

        logger.debug(
            "Hook execution: event=%s duration=%.3fms success=%s",
            event.value,
            duration_ms,
            success,
        )

    def execute(
        self,
        event: LifecycleEvent,
        context: HookContext,
        data: Dict[str, Any],
        phase: str = "before",
    ) -> Tuple[HookResult, Dict[str, Any]]:
        """Execute hooks with middleware."""
        start_time = time.monotonic()

        try:
            result, processed_data = self._registry.execute_chain(
                event, context, data, phase
            )
        except Exception as exc:
            duration_ms = (time.monotonic() - start_time) * 1000
            if self._error_handler:
                try:
                    self._error_handler(exc, context)
                except Exception:
                    pass
            self._log_execution(event, context, duration_ms, False)
            return HookResult.fail(str(exc)), data

        duration_ms = (time.monotonic() - start_time) * 1000
        self._log_execution(event, context, duration_ms, result.success)

        return result, processed_data

    async def execute_async(
        self,
        event: LifecycleEvent,
        context: HookContext,
        data: Dict[str, Any],
        phase: str = "before",
    ) -> Tuple[HookResult, Dict[str, Any]]:
        """Execute hooks asynchronously with middleware."""
        start_time = time.monotonic()

        try:
            result, processed_data = await self._registry.execute_chain_async(
                event, context, data, phase
            )
        except Exception as exc:
            duration_ms = (time.monotonic() - start_time) * 1000
            if self._error_handler:
                try:
                    self._error_handler(exc, context)
                except Exception:
                    pass
            self._log_execution(event, context, duration_ms, False)
            return HookResult.fail(str(exc)), data

        duration_ms = (time.monotonic() - start_time) * 1000
        self._log_execution(event, context, duration_ms, result.success)

        return result, processed_data

    def get_execution_log(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Get recent execution log entries."""
        return self._execution_log[-limit:]

    @property
    def middleware_stats(self) -> Dict[str, Any]:
        """Middleware statistics."""
        return {
            "total_executions": len(self._execution_log),
            "avg_duration_ms": (
                sum(e["duration_ms"] for e in self._execution_log)
                / max(1, len(self._execution_log))
            ),
        }
