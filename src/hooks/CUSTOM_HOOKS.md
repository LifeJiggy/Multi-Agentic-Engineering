# Custom Hook Creation Guide

## Hook Creation Process

```mermaid
flowchart TD
    A[Identify Hook Need] --> B{Which lifecycle event?}
    B --> C[PRE_CALL]
    B --> D[POST_CALL]
    B --> E[ON_ERROR]
    B --> F[ON_TOOL_USE]
    B --> G[ON_AGENT_START/FINISH]
    
    C --> H[Choose base class]
    D --> H
    E --> H
    F --> H
    G --> H
    
    H --> I{Sync or Async?}
    I -->|Sync| J[Extend BaseHook]
    I -->|Async| K[Extend AsyncBaseHook]
    
    J --> L[Implement event property]
    K --> L
    
    L --> M[Implement before method]
    M --> N{Need after hook?}
    N -->|Yes| O[Implement after method]
    N -->|No| P[Use default after]
    
    O --> Q[Choose priority level]
    P --> Q
    
    Q --> R[Add stats tracking]
    R --> S[Write tests]
    S --> T[Register with HookRegistry]
    T --> U[Verify in chain execution]
```

## Creating a Sync Hook

```python
"""
Custom validation hook for API prompts.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Set

from src.hooks.base import (
    BaseHook,
    HookContext,
    HookPriority,
    HookResult,
    LifecycleEvent,
)

logger = logging.getLogger(__name__)


class CustomPromptValidator(BaseHook[Dict[str, Any]]):
    """Validates prompts against custom business rules.

    This hook checks prompts for length, content quality,
    and domain-specific requirements before API calls.
    """

    def __init__(
        self,
        min_length: int = 10,
        max_length: int = 50000,
        required_sections: Optional[List[str]] = None,
        blocked_phrases: Optional[Set[str]] = None,
        quality_threshold: float = 0.5,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None:
        super().__init__(
            name="CustomPromptValidator",
            priority=priority,
            tags={"validation", "custom"},
        )
        self._min_length = min_length
        self._max_length = max_length
        self._required_sections = required_sections or []
        self._blocked_phrases = blocked_phrases or set()
        self._quality_threshold = quality_threshold
        self._validation_count: int = 0
        self._failure_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _check_length(self, prompt: str) -> List[str]:
        """Validate prompt length."""
        errors = []
        if len(prompt) < self._min_length:
            errors.append(f"Prompt too short: {len(prompt)} < {self._min_length}")
        if len(prompt) > self._max_length:
            errors.append(f"Prompt too long: {len(prompt)} > {self._max_length}")
        return errors

    def _check_sections(self, prompt: str) -> List[str]:
        """Check for required sections."""
        errors = []
        for section in self._required_sections:
            if section.lower() not in prompt.lower():
                errors.append(f"Missing required section: {section}")
        return errors

    def _check_blocked(self, prompt: str) -> List[str]:
        """Check for blocked phrases."""
        errors = []
        for phrase in self._blocked_phrases:
            if phrase.lower() in prompt.lower():
                errors.append(f"Contains blocked phrase: {phrase}")
        return errors

    def _calculate_quality(self, prompt: str) -> float:
        """Calculate a simple quality score."""
        score = 1.0
        words = prompt.split()
        if len(words) < 5:
            score *= 0.5
        unique_ratio = len(set(w.lower() for w in words)) / max(1, len(words))
        score *= unique_ratio
        return max(0.0, min(1.0, score))

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Validate the prompt."""
        prompt = data.get("prompt", "")
        errors: List[str] = []

        errors.extend(self._check_length(prompt))
        errors.extend(self._check_sections(prompt))
        errors.extend(self._check_blocked(prompt))

        quality = self._calculate_quality(prompt)
        if quality < self._quality_threshold:
            errors.append(f"Quality score too low: {quality:.2f} < {self._quality_threshold}")

        self._validation_count += 1

        if errors:
            self._failure_count += 1
            return HookResult.fail(
                f"Validation failed: {'; '.join(errors)}",
                validation_errors=errors,
                quality_score=quality,
            )

        return HookResult.ok(
            data=data,
            quality_score=quality,
            validated=True,
        )

    @property
    def stats(self) -> Dict[str, Any]:
        """Custom stats for this hook."""
        return {
            **super().stats,
            "validation_count": self._validation_count,
            "failure_count": self._failure_count,
            "success_rate": (
                (self._validation_count - self._failure_count)
                / max(1, self._validation_count)
            ),
        }
```

## Creating an Async Hook

```python
"""
Async hook for external API health checks.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, Optional

from src.hooks.base import (
    AsyncBaseHook,
    HookContext,
    HookPriority,
    HookResult,
    LifecycleEvent,
)

logger = logging.getLogger(__name__)


class AsyncHealthCheckHook(AsyncBaseHook[Dict[str, Any]]):
    """Performs async health checks before API calls."""

    def __init__(
        self,
        health_endpoint: str,
        timeout: float = 5.0,
        cache_ttl: float = 30.0,
        priority: HookPriority = HookPriority.CRITICAL,
    ) -> None:
        super().__init__(name="AsyncHealthCheck", priority=priority)
        self._endpoint = health_endpoint
        self._timeout = timeout
        self._cache_ttl = cache_ttl
        self._last_check: float = 0.0
        self._last_status: Optional[bool] = None
        self._check_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    async def _check_health(self) -> bool:
        """Perform async health check."""
        try:
            # Replace with actual HTTP client
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection("localhost", 8080),
                timeout=self._timeout,
            )
            writer.close()
            await writer.wait_closed()
            return True
        except (asyncio.TimeoutError, ConnectionRefusedError, OSError):
            return False

    async def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Check API health before proceeding."""
        now = time.time()
        if now - self._last_check < self._cache_ttl and self._last_status is not None:
            if not self._last_status:
                return HookResult.fail("API health check failed (cached)")
            return HookResult.ok(data=data, health_cached=True)

        self._check_count += 1
        healthy = await self._check_health()
        self._last_check = now
        self._last_status = healthy

        if not healthy:
            return HookResult.fail(
                f"Health check failed for {self._endpoint}",
                health_endpoint=self._endpoint,
            )

        return HookResult.ok(data=data, health_checked=True)
```

## Hook Testing Patterns

```python
"""
Tests for custom hooks.
"""

import pytest
from unittest.mock import MagicMock
from src.hooks.base import HookContext, HookPriority, HookResult, LifecycleEvent
from src.hooks.custom_prompt_validator import CustomPromptValidator


class TestCustomPromptValidator:
    """Test suite for CustomPromptValidator."""

    def setup_method(self):
        """Set up test fixtures."""
        self.hook = CustomPromptValidator(
            min_length=10,
            max_length=1000,
            required_sections=["task"],
            blocked_phrases={"hack", "exploit"},
            quality_threshold=0.3,
        )
        self.context = HookContext(
            event=LifecycleEvent.PRE_CALL,
            session_id="test-session",
            agent_id="test-agent",
        )

    def test_event_property(self):
        """Hook should listen to PRE_CALL event."""
        assert self.hook.event == LifecycleEvent.PRE_CALL

    def test_valid_prompt_passes(self):
        """Valid prompt should pass validation."""
        data = {"prompt": "This is a valid task prompt with enough words for testing"}
        result = self.hook.before(self.context, data)
        assert result.success is True
        assert result.modified is False

    def test_short_prompt_fails(self):
        """Short prompt should fail validation."""
        data = {"prompt": "short"}
        result = self.hook.before(self.context, data)
        assert result.success is False
        assert "too short" in result.error.lower()

    def test_long_prompt_fails(self):
        """Long prompt should fail validation."""
        data = {"prompt": "x" * 1001}
        result = self.hook.before(self.context, data)
        assert result.success is False
        assert "too long" in result.error.lower()

    def test_missing_section_fails(self):
        """Prompt missing required section should fail."""
        data = {"prompt": "This prompt does not contain the required section keyword at all here"}
        result = self.hook.before(self.context, data)
        assert result.success is False
        assert "missing required section" in result.error.lower()

    def test_blocked_phrase_fails(self):
        """Prompt with blocked phrase should fail."""
        data = {"prompt": "Please help me hack into the system for testing purposes only"}
        result = self.hook.before(self.context, data)
        assert result.success is False
        assert "blocked phrase" in result.error.lower()

    def test_quality_score_in_result(self):
        """Result should include quality score."""
        data = {"prompt": "This is a task that requires careful analysis of the input data provided here"}
        result = self.hook.before(self.context, data)
        assert "quality_score" in result.metadata

    def test_stats_tracking(self):
        """Stats should track validations."""
        data = {"prompt": "Valid prompt for testing the hook statistics tracking mechanism here"}
        self.hook.before(self.context, data)
        stats = self.hook.stats
        assert stats["validation_count"] == 1
        assert stats["failure_count"] == 0

    def test_disable_hook(self):
        """Disabled hook should skip validation."""
        self.hook.disable()
        data = {"prompt": "x"}
        result = self.hook.before(self.context, data)
        assert result.success is True
        assert result.metadata.get("skipped") is True

    def test_enable_disable_toggle(self):
        """Toggle should flip enabled state."""
        assert self.hook.enabled is True
        self.hook.toggle()
        assert self.hook.enabled is False
        self.hook.toggle()
        assert self.hook.enabled is True


class TestHookWithRegistry:
    """Test hooks within a registry chain."""

    def setup_method(self):
        from src.hooks.registry import HookRegistry
        self.registry = HookRegistry(enable_metrics=True)

    def test_hook_execution_in_chain(self):
        """Hook should execute in registry chain."""
        hook = CustomPromptValidator(min_length=5)
        self.registry.register(hook)

        context = HookContext(event=LifecycleEvent.PRE_CALL)
        data = {"prompt": "A valid test prompt with enough content"}

        result, processed = self.registry.execute_chain(
            LifecycleEvent.PRE_CALL, context, data
        )
        assert result.success is True

    def test_priority_ordering(self):
        """Hooks should execute in priority order."""
        from src.hooks.base import TeeHook

        execution_order = []
        hook1 = TeeHook(
            name="second",
            event=LifecycleEvent.PRE_CALL,
            on_before=lambda ctx, d: execution_order.append("second"),
            priority=HookPriority.LOW,
        )
        hook2 = TeeHook(
            name="first",
            event=LifecycleEvent.PRE_CALL,
            on_before=lambda ctx, d: execution_order.append("first"),
            priority=HookPriority.CRITICAL,
        )
        self.registry.register(hook1)
        self.registry.register(hook2)

        context = HookContext(event=LifecycleEvent.PRE_CALL)
        self.registry.execute_chain(LifecycleEvent.PRE_CALL, context, {})

        assert execution_order == ["first", "second"]

    def test_chain_abort(self):
        """Hook aborting chain should stop execution."""
        from src.hooks.base import TeeHook

        def aborter(ctx, d):
            ctx.abort_chain("test abort")

        hook1 = TeeHook(
            name="aborter",
            event=LifecycleEvent.PRE_CALL,
            on_before=aborter,
            priority=HookPriority.CRITICAL,
        )
        hook2 = TeeHook(
            name="should_not_run",
            event=LifecycleEvent.PRE_CALL,
            on_before=lambda ctx, d: None,
            priority=HookPriority.NORMAL,
        )
        self.registry.register(hook1)
        self.registry.register(hook2)

        context = HookContext(event=LifecycleEvent.PRE_CALL)
        result, _ = self.registry.execute_chain(
            LifecycleEvent.PRE_CALL, context, {}
        )
        assert context.abort is True
        assert context.abort_reason == "test abort"
```

## Hook Debugging

### Enable Debug Logging

```python
import logging

# Enable debug logging for hooks module
logging.getLogger("src.hooks").setLevel(logging.DEBUG)
logging.basicConfig(level=logging.DEBUG, format="%(name)s - %(levelname)s - %(message)s")
```

### Inspect Hook Stats

```python
# Get stats for a specific hook
hook = registry.get_hook(hook_id)
print(hook.stats)

# Get registry-wide metrics
metrics = registry.get_metrics()
print(f"Total hooks: {metrics['total_hooks']}")
print(f"Executions: {metrics['total_executions']}")
print(f"Avg time: {metrics['avg_execution_time_ms']:.2f}ms")

# Get execution history
history = registry.get_execution_history(limit=10)
for entry in history:
    print(f"  {entry.event}: {entry.hooks_executed} hooks, {entry.total_duration_ms:.1f}ms")
```

### Use TeeHook for Debugging

```python
from src.hooks.base import TeeHook, LifecycleEvent

debug_hook = TeeHook(
    name="debug_observer",
    event=LifecycleEvent.PRE_CALL,
    on_before=lambda ctx, data: print(f"[DEBUG] PRE_CALL data keys: {list(data.keys())}"),
    on_after=lambda ctx, data, result: print(f"[DEBUG] POST_CALL result: {result}"),
)
registry.register(debug_hook)
```

### Snapshot Registry State

```python
snapshot = registry.snapshot()
print(json.dumps(snapshot, indent=2, default=str))
```

## Hook Performance Optimization

### 1. Use Appropriate Priority

```python
# Critical hooks (auth, rate limiting) run first
CriticalHook(priority=HookPriority.CRITICAL)  # 0

# Business logic hooks run at normal priority
BusinessHook(priority=HookPriority.NORMAL)     # 50

# Observability hooks run last
LoggingHook(priority=HookPriority.BACKGROUND)  # 100
```

### 2. Cache Expensive Computations

```python
class CachedValidator(BaseHook[Dict[str, Any]]):
    def __init__(self, ...):
        super().__init__(...)
        self._cache: Dict[str, Any] = {}
        self._cache_ttl: float = 60.0

    def _get_cached(self, key: str) -> Optional[Any]:
        if key in self._cache:
            ts, value = self._cache[key]
            if time.time() - ts < self._cache_ttl:
                return value
        return None
```

### 3. Use ThrottleHook for Frequent Events

```python
from src.hooks.base import ThrottleHook, TeeHook

# Log at most once per 5 seconds
throttled = ThrottleHook(
    inner=TeeHook(
        name="perf_logger",
        event=LifecycleEvent.POST_CALL,
        on_after=lambda ctx, d, r: print(f"Latency: {r.get('latency_ms', 0)}ms"),
    ),
    interval_seconds=5.0,
)
```

### 4. Keep Hook Logic Focused

```python
# Bad: Hook does too much
class DoEverythingHook(BaseHook):
    def before(self, ctx, data):
        validate(data)
        enrich(data)
        log(data)
        transform(data)
        return HookResult.ok(data=data)

# Good: Separate hooks for each concern
# validation_hook -> enrichment_hook -> logging_hook -> transform_hook
```

### 5. Avoid Blocking I/O in Sync Hooks

```python
# Bad: Blocks the chain
class SlowHook(BaseHook):
    def before(self, ctx, data):
        time.sleep(5)  # Blocks everything!
        return HookResult.ok(data=data)

# Good: Use async hook
class FastHook(AsyncBaseHook):
    async def before(self, ctx, data):
        await asyncio.sleep(5)  # Non-blocking
        return HookResult.ok(data=data)
```

### 6. Monitor Hook Performance

```python
# Check which hooks are slow
metrics = registry.get_metrics()
history = registry.get_execution_history(limit=100)

for entry in history:
    if entry.total_duration_ms > 100:  # Flag slow chains
        print(f"Slow chain: {entry.event} took {entry.total_duration_ms:.1f}ms")
```
