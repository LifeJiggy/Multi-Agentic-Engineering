# Hooks API Reference

## Class Diagram

```mermaid
classDiagram
    class LifecycleEvent {
        <<enumeration>>
        PRE_CALL
        POST_CALL
        ON_ERROR
        ON_AGENT_START
        ON_AGENT_FINISH
        ON_TOOL_USE
        ON_TOOL_RESULT
        ON_MODEL_SWITCH
        ON_TOKEN_LIMIT
        ON_RATE_LIMIT
        ON_AUTH_FAILURE
        ON_SESSION_START
        ON_SESSION_END
        ON_MEMORY_LOAD
        ON_MEMORY_SAVE
        ON_BUDGET_EXCEEDED
        +from_string(value) LifecycleEvent
    }

    class HookPriority {
        <<enumeration>>
        CRITICAL = 0
        HIGH = 10
        NORMAL = 50
        LOW = 90
        BACKGROUND = 100
        +from_value(value) HookPriority
    }

    class HookResult {
        <<frozen dataclass>>
        +bool success
        +bool modified
        +Any data
        +Optional~String~ error
        +Dict metadata
        +float duration_ms
        +String hook_id
        +String hook_name
        +ok(data, modified, **metadata) HookResult$
        +fail(error, **metadata) HookResult$
        +skip(reason) HookResult$
        +to_dict() Dict
    }

    class HookContext {
        <<dataclass>>
        +LifecycleEvent event
        +String hook_id
        +String session_id
        +String agent_id
        +float timestamp
        +Dict data
        +bool abort
        +String abort_reason
        +set(key, value)
        +get(key, default) Any
        +abort_chain(reason)
    }

    class BaseHook~T~ {
        <<abstract>>
        +String id
        +String name
        +HookPriority priority
        +bool enabled
        +Set~String~ tags
        +LifecycleEvent event*
        +stats Dict
        +enable()
        +disable()
        +toggle() bool
        +add_tag(tag)
        +has_tag(tag) bool
        +reset_stats()
        +before(context, data) HookResult*
        +after(context, data, result) HookResult*
        +on_error(context, error) HookResult
    }

    class HookRegistry {
        +int max_hooks_per_event
        +bool enable_metrics
        +bool thread_safe
        +register(hook, tags) String
        +unregister(hook_id) bool
        +get_hook(hook_id) BaseHook
        +get_hooks_by_event(event, enabled_only) List~BaseHook~
        +get_hooks_by_tag(tag) List~BaseHook~
        +enable_hook(hook_id) bool
        +disable_hook(hook_id) bool
        +enable_all() int
        +disable_all() int
        +enable_by_tag(tag) int
        +disable_by_tag(tag) int
        +clear()
        +execute_chain(event, context, data, phase) Tuple
        +execute_chain_async(event, context, data, phase) Tuple
        +get_metrics() Dict
        +get_execution_history(event, limit) List
        +reset_metrics()
        +snapshot() Dict
    }

    class HookManager {
        +HookRegistry registry
        +register_hook(hook, tags) String
        +unregister_hook(hook_id) bool
        +add_pipeline(pipeline)
        +remove_pipeline(name) bool
        +get_pipeline(name) HookPipeline
        +execute_hooks(event, context, data, phase) Tuple
        +execute_hooks_async(event, context, data, phase) Tuple
        +execute_pipeline(pipeline_name, context, data) Tuple
        +get_stats() Dict
        +reset()
    }

    class HookRegistryBuilder {
        +add_hook(hook, tags) HookRegistryBuilder
        +add_hooks(hooks, tags) HookRegistryBuilder
        +with_max_hooks_per_event(max) HookRegistryBuilder
        +with_metrics(enabled) HookRegistryBuilder
        +with_thread_safety(enabled) HookRegistryBuilder
        +build() HookRegistry
    }

    class HookPipeline {
        +String name
        +LifecycleEvent event
        +add_hook(hook) HookPipeline
        +add_condition(hook_id, condition) HookPipeline
        +add_branch(name, hooks) HookPipeline
        +execute(context, data) Tuple
        +get_hooks() List~BaseHook~
    }

    class HookMiddleware {
        +execute(event, context, data, phase) Tuple
        +execute_async(event, context, data, phase) Tuple
        +get_execution_log(limit) List
        +middleware_stats Dict
    }

    LifecycleEvent ..> HookContext : triggers
    HookContext ..> BaseHook : passed to
    BaseHook ..> HookResult : returns
    HookRegistry o-- BaseHook : manages
    HookManager o-- HookRegistry : wraps
    HookManager o-- HookPipeline : contains
    HookRegistryBuilder ..> HookRegistry : builds
    HookMiddleware o-- HookRegistry : decorates
```

## BaseHook[T]

Abstract base class for all hooks. Generic over the data type `T`.

```python
class BaseHook(abc.ABC, Generic[T]):
    def __init__(
        self,
        name: Optional[str] = None,
        priority: HookPriority = HookPriority.NORMAL,
        enabled: bool = True,
        tags: Optional[Set[str]] = None,
    ) -> None: ...

    @property
    def id(self) -> str: ...

    @property
    def name(self) -> str: ...

    @name.setter
    def name(self, value: str) -> None: ...

    @property
    def priority(self) -> HookPriority: ...

    @priority.setter
    def priority(self, value: HookPriority) -> None: ...

    @property
    def enabled(self) -> bool: ...

    def enable(self) -> None: ...

    def disable(self) -> None: ...

    def toggle(self) -> bool: ...

    @property
    def tags(self) -> Set[str]: ...

    def add_tag(self, tag: str) -> None: ...

    def has_tag(self, tag: str) -> bool: ...

    @property
    @abc.abstractmethod
    def event(self) -> LifecycleEvent: ...

    def before(self, context: HookContext, data: T) -> HookResult: ...

    def after(self, context: HookContext, data: T, result: Any) -> HookResult: ...

    def on_error(self, context: HookContext, error: Exception) -> HookResult: ...

    @property
    def stats(self) -> Dict[str, Any]: ...

    def reset_stats(self) -> None: ...
```

## AsyncBaseHook[T]

```python
class AsyncBaseHook(BaseHook[T], abc.ABC):
    async def before(self, context: HookContext, data: T) -> HookResult: ...
    async def after(self, context: HookContext, data: T, result: Any) -> HookResult: ...
    async def on_error(self, context: HookContext, error: Exception) -> HookResult: ...
    async def _execute_before(self, context: HookContext, data: T) -> HookResult: ...
    async def _execute_after(self, context: HookContext, data: T, result: Any) -> HookResult: ...
```

## Decorator Hooks

### ConditionalHook

```python
class ConditionalHook(BaseHook[T]):
    def __init__(
        self,
        inner: BaseHook[T],
        condition: Callable[[HookContext, T], bool],
        name: Optional[str] = None,
    ) -> None: ...
```

### CompositeHook

```python
class CompositeHook(BaseHook[T]):
    def __init__(
        self,
        name: str,
        event: LifecycleEvent,
        hooks: Optional[List[BaseHook[T]]] = None,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None: ...

    def add_hook(self, hook: BaseHook[T]) -> None: ...
    def remove_hook(self, hook_id: str) -> bool: ...
    def get_child(self, hook_id: str) -> Optional[BaseHook[T]]: ...
    @property
    def child_count(self) -> int: ...
```

### TeeHook

```python
class TeeHook(BaseHook[T]):
    def __init__(
        self,
        name: str,
        event: LifecycleEvent,
        on_before: Optional[Callable[[HookContext, T], None]] = None,
        on_after: Optional[Callable[[HookContext, T, Any], None]] = None,
        priority: HookPriority = HookPriority.BACKGROUND,
    ) -> None: ...
```

### ThrottleHook

```python
class ThrottleHook(BaseHook[T]):
    def __init__(
        self,
        inner: BaseHook[T],
        interval_seconds: float = 1.0,
        name: Optional[str] = None,
    ) -> None: ...

    @property
    def throttle_stats(self) -> Dict[str, Any]: ...
```

### TimeoutHook

```python
class TimeoutHook(BaseHook[T]):
    def __init__(
        self,
        inner: AsyncBaseHook[T],
        timeout_seconds: float = 5.0,
        name: Optional[str] = None,
    ) -> None: ...
```

### RetryHook

```python
class RetryHook(BaseHook[T]):
    def __init__(
        self,
        inner: BaseHook[T],
        max_retries: int = 3,
        backoff_factor: float = 1.0,
        name: Optional[str] = None,
    ) -> None: ...
```

## HookRegistry

```python
class HookRegistry:
    def __init__(
        self,
        max_hooks_per_event: int = 100,
        enable_metrics: bool = True,
        thread_safe: bool = True,
    ) -> None: ...

    def register(self, hook: BaseHook, tags: Optional[Set[str]] = None) -> str: ...
    def unregister(self, hook_id: str) -> bool: ...
    def get_hook(self, hook_id: str) -> Optional[BaseHook]: ...
    def get_hooks_by_event(self, event: LifecycleEvent, enabled_only: bool = True) -> List[BaseHook]: ...
    def get_hooks_by_tag(self, tag: str) -> List[BaseHook]: ...
    def enable_hook(self, hook_id: str) -> bool: ...
    def disable_hook(self, hook_id: str) -> bool: ...
    def enable_all(self) -> int: ...
    def disable_all(self) -> int: ...
    def enable_by_tag(self, tag: str) -> int: ...
    def disable_by_tag(self, tag: str) -> int: ...
    def clear(self) -> None: ...
    def execute_chain(
        self,
        event: LifecycleEvent,
        context: HookContext,
        data: Dict[str, Any],
        phase: str = "before",
    ) -> Tuple[HookResult, Dict[str, Any]]: ...
    async def execute_chain_async(
        self,
        event: LifecycleEvent,
        context: HookContext,
        data: Dict[str, Any],
        phase: str = "before",
    ) -> Tuple[HookResult, Dict[str, Any]]: ...
    def get_metrics(self) -> Dict[str, Any]: ...
    def get_execution_history(
        self, event: Optional[LifecycleEvent] = None, limit: int = 100
    ) -> List[HookChainMetrics]: ...
    def reset_metrics(self) -> None: ...
    def snapshot(self) -> Dict[str, Any]: ...
```

## HookRegistryBuilder

```python
class HookRegistryBuilder:
    def add_hook(self, hook: BaseHook, tags: Optional[Set[str]] = None) -> "HookRegistryBuilder": ...
    def add_hooks(self, hooks: List[BaseHook], tags: Optional[Set[str]] = None) -> "HookRegistryBuilder": ...
    def with_max_hooks_per_event(self, max_hooks: int) -> "HookRegistryBuilder": ...
    def with_metrics(self, enabled: bool = True) -> "HookRegistryBuilder": ...
    def with_thread_safety(self, enabled: bool = True) -> "HookRegistryBuilder": ...
    def build(self) -> HookRegistry: ...
```

## HookPipeline

```python
class HookPipeline:
    def __init__(
        self,
        name: str,
        event: LifecycleEvent,
        hooks: Optional[List[BaseHook]] = None,
    ) -> None: ...

    def add_hook(self, hook: BaseHook) -> "HookPipeline": ...
    def add_condition(self, hook_id: str, condition: Callable[[Dict[str, Any]], bool]) -> "HookPipeline": ...
    def add_branch(self, name: str, hooks: List[BaseHook]) -> "HookPipeline": ...
    def execute(self, context: HookContext, data: Dict[str, Any]) -> Tuple[HookResult, Dict[str, Any]]: ...
    def get_hooks(self) -> List[BaseHook]: ...
```

## HookManager

```python
class HookManager:
    def __init__(
        self,
        registry: Optional[HookRegistry] = None,
        auto_setup_defaults: bool = True,
    ) -> None: ...

    @property
    def registry(self) -> HookRegistry: ...
    def register_hook(self, hook: BaseHook, tags: Optional[Set[str]] = None) -> str: ...
    def unregister_hook(self, hook_id: str) -> bool: ...
    def add_pipeline(self, pipeline: HookPipeline) -> None: ...
    def remove_pipeline(self, name: str) -> bool: ...
    def get_pipeline(self, name: str) -> Optional[HookPipeline]: ...
    def execute_hooks(
        self, event: LifecycleEvent, context: HookContext, data: Dict[str, Any], phase: str = "before"
    ) -> Tuple[HookResult, Dict[str, Any]]: ...
    async def execute_hooks_async(
        self, event: LifecycleEvent, context: HookContext, data: Dict[str, Any], phase: str = "before"
    ) -> Tuple[HookResult, Dict[str, Any]]: ...
    def execute_pipeline(
        self, pipeline_name: str, context: HookContext, data: Dict[str, Any]
    ) -> Tuple[HookResult, Dict[str, Any]]: ...
    def get_stats(self) -> Dict[str, Any]: ...
    def reset(self) -> None: ...
```

## Registration Patterns

### Direct Registration

```python
from src.hooks import HookRegistry, InputValidationHook, HookPriority

registry = HookRegistry()
hook = InputValidationHook(required_fields=["prompt"], priority=HookPriority.HIGH)
hook_id = registry.register(hook, tags={"validation", "security"})
```

### Builder Pattern

```python
from src.hooks import HookRegistryBuilder, InputValidationHook, RateLimitingHook

registry = (
    HookRegistryBuilder()
    .add_hook(InputValidationHook(required_fields=["prompt"]), tags={"validation"})
    .add_hook(RateLimitingHook(max_requests_per_minute=60), tags={"rate_limit"})
    .with_metrics(True)
    .with_thread_safety(True)
    .build()
)
```

### Tag-Based Management

```python
# Enable/disable by tag
registry.disable_by_tag("logging")     # Disable all logging hooks
registry.enable_by_tag("security")     # Enable all security hooks

# Query by tag
security_hooks = registry.get_hooks_by_tag("security")
```

### Pipeline Registration

```python
from src.hooks import HookPipeline, LifecycleEvent

pipeline = HookPipeline("auth_pipeline", LifecycleEvent.PRE_CALL)
pipeline.add_hook(auth_hook)
pipeline.add_hook(rate_limit_hook)
pipeline.add_condition(rate_limit_hook.id, lambda data: data.get("model") != "local")

manager = HookManager(registry=registry)
manager.add_pipeline(pipeline)
```

## Filter Syntax

Hooks can be filtered by:

- **Event**: `get_hooks_by_event(LifecycleEvent.PRE_CALL)`
- **Tag**: `get_hooks_by_tag("security")`
- **Enabled state**: `get_hooks_by_event(event, enabled_only=True)`
- **Priority**: Sort hooks by priority value (lower = earlier)
- **ID**: `get_hook(hook_id)` for exact lookup
