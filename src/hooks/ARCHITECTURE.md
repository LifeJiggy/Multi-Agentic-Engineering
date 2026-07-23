# Hooks Architecture

## Overview

The hooks module provides a lifecycle-aware middleware system for the Multi-Agent Engineering System. It intercepts, transforms, and validates data at critical points in the agent lifecycle using a priority-ordered chain pattern.

## Class Hierarchy

```mermaid
classDiagram
    class BaseHook~T~ {
        +String id
        +String name
        +HookPriority priority
        +Boolean enabled
        +Set~String~ tags
        +LifecycleEvent event*
        +before(context, data) HookResult
        +after(context, data, result) HookResult
        +on_error(context, error) HookResult
        +enable()
        +disable()
        +toggle() Boolean
        +stats Dict
    }

    class AsyncBaseHook~T~ {
        +async before(context, data) HookResult
        +async after(context, data, result) HookResult
        +async on_error(context, error) HookResult
        +async _execute_before(context, data) HookResult
        +async _execute_after(context, data, result) HookResult
    }

    class CompositeHook~T~ {
        +List~BaseHook~ _hooks
        +add_hook(hook)
        +remove_hook(hook_id) Boolean
        +child_count Int
        +get_child(hook_id) BaseHook
    }

    class ConditionalHook~T~ {
        +BaseHook~T~ _inner
        +Callable _condition
        +before(context, data) HookResult
        +after(context, data, result) HookResult
    }

    class TeeHook~T~ {
        +Callable on_before
        +Callable on_after
        +before(context, data) HookResult
        +after(context, data, result) HookResult
    }

    class ThrottleHook~T~ {
        +BaseHook~T~ _inner
        +Float interval_seconds
        +before(context, data) HookResult
        +after(context, data, result) HookResult
    }

    class TimeoutHook~T~ {
        +AsyncBaseHook~T~ _inner
        +Float timeout_seconds
        +async before(context, data) HookResult
        +async after(context, data, result) HookResult
    }

    class RetryHook~T~ {
        +BaseHook~T~ _inner
        +Int max_retries
        +Float backoff_factor
        +before(context, data) HookResult
        +after(context, data, result) HookResult
    }

    class HookRegistry {
        +Dict~String, BaseHook~ _hooks
        +Dict~LifecycleEvent, List~String~~ _event_hooks
        +register(hook, tags) String
        +unregister(hook_id) Boolean
        +execute_chain(event, context, data, phase) Tuple
        +execute_chain_async(event, context, data, phase) Tuple
        +get_hooks_by_event(event) List~BaseHook~
        +get_hooks_by_tag(tag) List~BaseHook~
        +enable_hook(hook_id) Boolean
        +disable_hook(hook_id) Boolean
        +get_metrics() Dict
        +snapshot() Dict
    }

    class HookManager {
        +HookRegistry _registry
        +Dict~String, HookPipeline~ _pipelines
        +register_hook(hook, tags) String
        +execute_hooks(event, context, data, phase) Tuple
        +async execute_hooks_async(event, context, data, phase) Tuple
        +add_pipeline(pipeline)
        +execute_pipeline(name, context, data) Tuple
        +get_stats() Dict
    }

    class HookPipeline {
        +String _name
        +LifecycleEvent _event
        +List~BaseHook~ _hooks
        +Dict~String, Callable~ _conditions
        +add_hook(hook) HookPipeline
        +add_condition(hook_id, condition) HookPipeline
        +execute(context, data) Tuple
    }

    class HookContext {
        +LifecycleEvent event
        +String hook_id
        +String session_id
        +String agent_id
        +Float timestamp
        +Dict data
        +Boolean abort
        +String abort_reason
        +set(key, value)
        +get(key, default) Any
        +abort_chain(reason)
    }

    class HookResult {
        +Boolean success
        +Boolean modified
        +Any data
        +String error
        +Dict metadata
        +Float duration_ms
        +String hook_id
        +String hook_name
        +ok(data, modified) HookResult$
        +fail(error) HookResult$
        +skip(reason) HookResult$
    }

    BaseHook <|-- AsyncBaseHook
    BaseHook <|-- CompositeHook
    BaseHook <|-- ConditionalHook
    BaseHook <|-- TeeHook
    BaseHook <|-- ThrottleHook
    BaseHook <|-- TimeoutHook
    BaseHook <|-- RetryHook
    HookRegistry o-- BaseHook : manages
    HookManager o-- HookRegistry : wraps
    HookManager o-- HookPipeline : contains
    HookPipeline o-- BaseHook : chains
    HookContext ..> BaseHook : receives
    BaseHook ..> HookResult : returns
```

## Data Flow

```mermaid
flowchart TD
    A[Agent Event Triggered] --> B[HookManager.execute_hooks]
    B --> C[HookRegistry.execute_chain]
    C --> D{Get hooks for event}
    D --> E[Sort by priority]
    E --> F[Create HookContext]
    F --> G{Phase?}

    G -->|before| H[For each hook in chain]
    G -->|after| I[For each hook in reverse chain]

    H --> J{Hook enabled?}
    J -->|No| K[Skip - HookResult.skip]
    J -->|Yes| L[hook._execute_before]
    L --> M[Record start time]
    M --> N[hook.before context data]
    N --> O{before succeeded?}
    O -->|Yes| P[Wrap in HookResult with timing]
    O -->|Exception| Q[hook.on_error]
    Q --> R[Wrap error in HookResult]
    P --> S{HookResult.modified?}
    S -->|Yes| T[Update current_data]
    S -->|No| U[Keep current_data]
    T --> V{context.abort?}
    U --> V
    K --> V
    V -->|Yes| W[Break chain - return]
    V -->|No| H

    I --> X{Hook enabled?}
    X -->|No| Y[Skip]
    X -->|Yes| Z[hook._execute_after]
    Z --> AA[Record timing]
    AA --> AB[hook.after context data result]
    AB --> AC[Wrap in HookResult]
    AC --> AD{modified?}
    AD -->|Yes| AE[Update result data]
    AD -->|No| AF[Keep result]
    AE --> AG{Next hook?}
    AF --> AG

    W --> AH[Return HookResult + data]
    AG --> AH

    AH --> AI[Update registry metrics]
    AI --> AJ[Record execution history]
    AJ --> AK[Return to caller]
```

## Hook Priority Ordering

```mermaid
flowchart LR
    subgraph "Priority Levels"
        CRITICAL["CRITICAL (0)"]
        HIGH["HIGH (10)"]
        NORMAL["NORMAL (50)"]
        LOW["LOW (90)"]
        BACKGROUND["BACKGROUND (100)"]
    end

    CRITICAL --> HIGH --> NORMAL --> LOW --> BACKGROUND

    style CRITICAL fill:#ff4444,color:#fff
    style HIGH fill:#ff8800,color:#fff
    style NORMAL fill:#4488ff,color:#fff
    style LOW fill:#88aa44,color:#fff
    style BACKGROUND fill:#888888,color:#fff
```

Hooks with **lower numeric priority values execute first**. The default priority is `NORMAL (50)`. Critical hooks (rate limiting, authentication, circuit breakers) should be registered at `CRITICAL` or `HIGH` priority to ensure they run before business logic hooks.

## Lifecycle Events

| Event | When It Fires | Typical Hooks |
|-------|--------------|---------------|
| `ON_SESSION_START` | New session created | Session tracking, config loading |
| `ON_AGENT_START` | Agent begins execution | Context init, memory loading, tool registration |
| `PRE_CALL` | Before API call | Validation, auth, rate limiting, content filtering |
| `ON_TOOL_USE` | Before tool execution | Tool validation, sandboxing, logging |
| `ON_TOOL_RESULT` | After tool execution | Result transformation, caching |
| `ON_MODEL_SWITCH` | Model changed | Model warmup, configuration reload |
| `ON_TOKEN_LIMIT` | Token limit approached | Token budget management |
| `ON_RATE_LIMIT` | Rate limit hit | Backoff, retry scheduling |
| `ON_AUTH_FAILURE` | Authentication failed | Token refresh, credential rotation |
| `POST_CALL` | After API call | Metrics, caching, response validation |
| `ON_ERROR` | Error occurred | Classification, retry, fallback, alerting |
| `ON_AGENT_FINISH` | Agent execution complete | Memory persistence, metrics recording, cleanup |
| `ON_SESSION_END` | Session terminated | Final cleanup, session summary |
| `ON_MEMORY_LOAD` | Memory loaded | Memory validation, transformation |
| `ON_MEMORY_SAVE` | Memory saved | Persistence verification |
| `ON_BUDGET_EXCEEDED` | Budget exceeded | Alert, fallback model selection |

## Thread Safety

The `HookRegistry` supports thread-safe operation via an optional `RLock`. When `thread_safe=True` (default), all registration, unregistration, and execution operations acquire the lock to prevent concurrent modification.

```mermaid
sequenceDiagram
    participant T1 as Thread 1
    participant L as RLock
    participant R as HookRegistry
    participant T2 as Thread 2

    T1->>L: acquire()
    T1->>R: register(hook_a)
    Note right of R: hook_a added
    T2->>L: acquire() BLOCKED
    T1->>L: release()
    T2->>L: acquired
    T2->>R: register(hook_b)
    Note right of R: hook_b added
    T2->>L: release()
```

## Error Handling Strategy

```mermaid
flowchart TD
    A[Hook Execution] --> B{Hook raised exception?}
    B -->|No| C[Return HookResult]
    B -->|Yes| D[Call hook.on_error]
    D --> E{on_error succeeded?}
    E -->|Yes| F[Return error HookResult with metadata]
    E -->|No| G[Return generic HookResult.fail]
    
    H[Chain-level error] --> I{First failure stops chain?}
    I -->|Yes| J[Break and return failure]
    I -->|No| K[Continue with next hook]
    
    F --> L[Registry error counter +1]
    G --> L
    L --> M[Log warning/error]
    M --> N[Record in execution history]
```

## Key Design Decisions

1. **Frozen `HookResult`**: Results are immutable dataclasses to prevent accidental mutation in chains.
2. **Composite pattern**: `CompositeHook` groups related hooks under a single registration, reducing registry clutter.
3. **Decorator hooks**: `ConditionalHook`, `ThrottleHook`, `TimeoutHook`, and `RetryHook` wrap inner hooks to add cross-cutting behavior without subclassing.
4. **TeeHook for observability**: Read-only observation hook that never modifies data, safe for logging and metrics.
5. **Pipeline abstraction**: `HookPipeline` supports conditional branching and ordered execution outside the registry.
