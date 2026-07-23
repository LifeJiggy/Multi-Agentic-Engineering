# Lifecycle Hooks Guide

## Agent Lifecycle Overview

```mermaid
sequenceDiagram
    participant User as User/Caller
    participant HM as HookManager
    participant Reg as HookRegistry
    participant Agent as Agent Runtime
    participant API as External API
    participant Tools as Tool System

    User->>HM: Execute task
    activate HM

    rect rgb(230, 240, 255)
        Note over HM,Agent: Session Start Phase
        HM->>Reg: execute_chain(ON_SESSION_START, before)
        Reg->>Reg: Run session hooks (tracking, config)
        Reg-->>HM: HookResult + data
    end

    rect rgb(255, 245, 230)
        Note over HM,Agent: Agent Start Phase
        HM->>Reg: execute_chain(ON_AGENT_START, before)
        Reg->>Reg: Init context, load memory, register tools
        Reg-->>HM: HookResult + agent_context
    end

    loop Agent Execution Loop
        rect rgb(230, 255, 230)
            Note over HM,API: Pre-Call Phase
            HM->>Reg: execute_chain(PRE_CALL, before)
            Reg->>Reg: Validate, auth, rate limit, filter
            Reg-->>HM: HookResult + request_data
        end

        alt Tool Invocation
            rect rgb(255, 230, 255)
                Note over HM,Tools: Tool Use Phase
                HM->>Reg: execute_chain(ON_TOOL_USE, before)
                Reg->>Reg: Validate tool, check sandbox
                Reg-->>HM: HookResult + tool_data
                
                Agent->>Tools: Execute tool
                Tools-->>Agent: tool_result
                
                HM->>Reg: execute_chain(ON_TOOL_RESULT, after)
                Reg->>Reg: Transform result, cache
                Reg-->>HM: HookResult + transformed_result
            end
        end

        rect rgb(255, 255, 230)
            Note over HM,API: API Call Phase
            Agent->>API: Make API call
            API-->>Agent: api_response
        end

        rect rgb(230, 255, 255)
            Note over HM,API: Post-Call Phase
            HM->>Reg: execute_chain(POST_CALL, after)
            Reg->>Reg: Validate, metrics, cache, transform
            Reg-->>HM: HookResult + response_data
        end

        alt Error Occurred
            rect rgb(255, 230, 230)
                Note over HM,Agent: Error Phase
                HM->>Reg: execute_chain(ON_ERROR, before)
                Reg->>Reg: Classify, retry, fallback, alert
                Reg-->>HM: HookResult + error_data
            end
        end
    end

    rect rgb(240, 230, 255)
        Note over HM,Agent: Agent Finish Phase
        HM->>Reg: execute_chain(ON_AGENT_FINISH, before)
        Reg->>Reg: Persist memory, record metrics, cleanup
        Reg-->>HM: HookResult + final_data
    end

    rect rgb(230, 230, 230)
        Note over HM,Agent: Session End Phase
        HM->>Reg: execute_chain(ON_SESSION_END, before)
        Reg->>Reg: Final cleanup, summary
        Reg-->>HM: HookResult
    end

    deactivate HM
    HM-->>User: final_result
```

## Pre-Call Hooks

Pre-call hooks execute before every API call and can modify the request, block it entirely, or abort the chain.

### Input Validation

```python
from src.hooks import InputValidationHook, HookPriority

hook = InputValidationHook(
    required_fields=["prompt", "model"],
    max_prompt_length=100000,
    max_field_length=50000,
    blocked_patterns=[...],
    sanitizers={"prompt": lambda p: p.strip()},
    priority=HookPriority.HIGH,
)
```

**Execution flow:**

```mermaid
flowchart TD
    A[InputValidationHook.before] --> B[Check required fields]
    B --> C{Missing fields?}
    C -->|Yes| D[Return fail with errors]
    C -->|No| E[Check field lengths]
    E --> F{Too long?}
    F -->|Yes| G[Return fail with length error]
    F -->|No| H[Check blocked patterns]
    H --> I{Pattern matched?}
    I -->|Yes| J[Return fail with pattern error]
    I -->|No| K[Apply sanitizers]
    K --> L[Return ok with sanitized data]
```

### Prompt Enrichment

```python
from src.hooks import PromptEnrichmentHook, HookPriority

hook = PromptEnrichmentHook(
    prefix="System: Be helpful and concise.",
    suffix="Respond in JSON format.",
    inject_metadata=True,
    inject_session_context=True,
    custom_enrichers=[add_user_preferences],
    priority=HookPriority.NORMAL,
)
```

### Rate Limiting

```mermaid
flowchart TD
    A[RateLimitingHook.before] --> B[Get rate limit key]
    B --> C[Get current state]
    C --> D[Clean old entries]
    D --> E{Burst limit check}
    E -->|Exceeded| F[Return fail - burst exceeded]
    E -->|OK| G{Per-minute limit}
    G -->|Exceeded| H[Return fail - rate exceeded]
    G -->|OK| I{Per-hour limit}
    I -->|Exceeded| J[Return fail - hourly exceeded]
    I -->|OK| K[Record timestamp]
    K --> L[Return ok]
```

### Content Filtering

The `ContentFilterHook` performs multiple security checks:

1. **Blocked pattern detection** - regex-based content blocking
2. **Prompt injection detection** - identifies common injection patterns
3. **Content replacement** - applies sanitization transforms
4. **Length enforcement** - prevents oversized prompts

### Authentication

```mermaid
flowchart TD
    A[AuthenticationHook.before] --> B{Token provider configured?}
    B -->|Yes| C[Get token from provider]
    C --> D{Token valid?}
    D -->|Yes| E[Inject Bearer token]
    D -->|No| F{API key available?}
    B -->|No| F
    F -->|Yes| G[Inject API key]
    F -->|No| H[Return fail - no credentials]
    E --> I[Return ok with auth headers]
    G --> I
```

## Post-Call Hooks

Post-call hooks execute after API calls and validate, transform, or record the response.

### Response Validation

```python
from src.hooks import ResponseValidationHook, HookPriority
import re

hook = ResponseValidationHook(
    required_fields=["content", "model"],
    max_response_length=1000000,
    min_response_length=1,
    validate_json=False,
    content_patterns=[
        ("has_code_block", re.compile(r"```")),
        ("has_explanation", re.compile(r"(because|therefore|however)", re.I)),
    ],
    priority=HookPriority.HIGH,
)
```

### Metrics Collection

```mermaid
flowchart TD
    A[MetricsCollectionHook.before] --> B[Extract usage from response]
    B --> C[Calculate cost estimate]
    C --> D[Compute throughput]
    D --> E[Build ResponseMetrics]
    E --> F[Append to history]
    F --> G[Invoke metrics callback]
    G --> H[Inject metrics into data]
    H --> I[Return ok with metrics]
```

### Response Caching

Cache keys are computed from request parameters (model, prompt prefix, temperature, max_tokens). The cache uses LRU eviction and configurable TTL.

### Cost Tracking

```mermaid
flowchart TD
    A[CostTrackingHook.before] --> B[Reset daily if needed]
    B --> C[Calculate call cost]
    C --> D[Update session total]
    D --> E[Update daily total]
    E --> F{Session budget check}
    F -->|Exceeded| G[Generate alert]
    F -->|Warning| H[Generate warning]
    F -->|OK| I[Continue]
    G --> J{Daily budget check}
    H --> J
    I --> J
    J --> K[Inject cost data]
    K --> L[Return ok]
```

## Error Hooks

Error hooks execute when errors occur and handle classification, retry, fallback, and alerting.

### Error Classification

```mermaid
flowchart TD
    A[ErrorClassificationHook.before] --> B[Apply custom classifiers]
    B --> C{Custom match?}
    C -->|Yes| D[Use custom category]
    C -->|No| E[Classify by Python type]
    E --> F{Known type?}
    F -->|Yes| G[Use type category]
    F -->|No| H[Classify by message]
    H --> I{Message pattern match?}
    I -->|Yes| J[Use message category]
    I -->|No| K[Use UNKNOWN]
    D --> L[Determine recoverability]
    G --> L
    J --> L
    K --> L
    L --> M[Build ErrorInfo]
    M --> N[Return ok with classification]
```

### Circuit Breaker Pattern

```mermaid
stateDiagram-v2
    [*] --> CLOSED
    CLOSED --> OPEN : failure_count >= threshold
    OPEN --> HALF_OPEN : recovery_timeout elapsed
    HALF_OPEN --> CLOSED : success_count >= threshold
    HALF_OPEN --> OPEN : failure in half_open
    OPEN --> OPEN : operation blocked
    
    note right of CLOSED : Normal operation\nfailures counted
    note right of OPEN : All operations blocked\nwaiting for recovery
    note right of HALF_OPEN : Limited probes\nallowed
```

### Retry with Backoff

```mermaid
flowchart TD
    A[RetryWithBackoffHook.before] --> B{ErrorInfo present?}
    B -->|No| C[Return ok - no retry needed]
    B -->|Yes| D{Current retry < max?}
    D -->|No| E[Return ok - retries exhausted]
    D -->|Yes| F{Error recoverable?}
    F -->|No| G[Return ok - not retryable]
    F -->|Yes| H{Category retryable?}
    H -->|No| G
    H -->|Yes| I[Calculate delay with backoff]
    I --> J[Apply jitter]
    J --> K[Sleep for delay]
    K --> L[Increment retry count]
    L --> M[Invoke retry callback]
    M --> N[Return ok - should_retry]
```

## Agent Start Hooks

These hooks run once when an agent begins execution.

### Context Initialization

Creates the `AgentContext` with:
- Agent and session IDs
- Environment metadata (Python version, platform, PID)
- Timestamps
- Custom initializers

### Memory Loading

Loads short-term (session) and long-term (persistent) memory, applies relevance filtering and transformations.

### Tool Registration

Auto-discovers available tools, applies per-tool configurations, and registers with the tool registry.

### Budget Initialization

Resolves budget configuration from defaults, overrides, parent budget inheritance, or runtime parameters.

## Agent Finish Hooks

These hooks run once when an agent completes execution.

### Memory Persistence

```mermaid
flowchart TD
    A[MemoryPersistenceHook.before] --> B[Persist short-term memory]
    B --> C[Persist long-term memory]
    C --> D[Extract session learnings]
    D --> E[Persist learnings]
    E --> F[Build persistence summary]
    F --> G[Return ok]
```

### Metrics Recording

Captures token usage, timing data, tool usage statistics, cost, and error counts.

### Session Summary

Generates a comprehensive `SessionSummary` with duration, tokens, cost, tools used, and error counts.

## Hook Composition Patterns

### Sequential Pipeline

```python
registry = HookRegistry()
registry.register(validation_hook)      # Priority: CRITICAL (0)
registry.register(auth_hook)            # Priority: CRITICAL (0)
registry.register(rate_limit_hook)      # Priority: HIGH (10)
registry.register(enrichment_hook)      # Priority: NORMAL (50)
registry.register(logging_hook)         # Priority: BACKGROUND (100)

# Execution order: validation -> auth -> rate_limit -> enrichment -> logging
```

### Conditional Execution

```python
from src.hooks import ConditionalHook

hook = ConditionalHook(
    inner=expensive_validation_hook,
    condition=lambda ctx, data: data.get("model", "").startswith("gpt-4"),
    name="gpt4_only_validation",
)
```

### Composite Grouping

```python
from src.hooks import CompositeHook, LifecycleEvent

security_group = CompositeHook(
    name="security_pipeline",
    event=LifecycleEvent.PRE_CALL,
    hooks=[
        auth_hook,
        rate_limit_hook,
        content_filter_hook,
    ],
)
registry.register(security_group)
```

### Throttled Observation

```python
from src.hooks import ThrottleHook, TeeHook

# Log at most once per 5 seconds
throttled_logger = ThrottleHook(
    inner=TeeHook(
        name="perf_observer",
        event=LifecycleEvent.POST_CALL,
        on_after=lambda ctx, data, result: print(f"Latency: {result.get('latency_ms', 0)}ms"),
    ),
    interval_seconds=5.0,
)
```
