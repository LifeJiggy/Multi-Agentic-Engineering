# Tools Architecture

This document describes the internal architecture of the Multi-Agent Engineering System's tool layer. The tool system provides a uniform interface for invoking external coding agents, built-in utilities, and custom tooling — with sandboxing, concurrency control, retry, and observability built in.

## System Overview

```mermaid
graph TB
    subgraph "Application Layer"
        Caller["Caller (Agent / Workflow)"]
    end

    subgraph "Orchestration Layer"
        Executor["ToolExecutor"]
        Registry["ToolRegistry"]
        Composer["ToolComposer"]
        Analytics["ToolAnalytics"]
        Cache["ToolCache"]
        Security["ToolSecurity"]
    end

    subgraph "Tool Layer"
        BaseTool["BaseTool (Abstract)"]
        BuiltinTools["Built-in Tools\nfile_ops / shell / web / db / api"]
        Adapters["15 Third-Party Adapters\nCursor / Copilot / Claude Code / ..."]
        CustomTools["Custom Tools"]
    end

    subgraph "Infrastructure"
        Sandbox["SandboxConfig"]
        Retry["RetryPolicy"]
        Hooks["Pre/Post Hooks"]
    end

    Caller --> Executor
    Executor --> Registry
    Executor --> Sandbox
    Executor --> Retry
    Executor --> Hooks
    Executor --> Analytics
    Executor --> Cache
    Executor --> Security
    Composer --> Executor
    Composer --> Cache
    Registry --> BaseTool
    BaseTool --> BuiltinTools
    BaseTool --> Adapters
    BaseTool --> CustomTools
    Cache --> BaseTool
    Security --> Executor
```

## Class Hierarchy

```mermaid
classDiagram
    class BaseTool {
        <<abstract>>
        +_config: ToolConfig
        +execute(params, context) ToolResult
        +_execute(params, context)* ToolResult
        +get_schema()* dict
        +validate_input(params) dict
        +get_capabilities() List~ToolCapability~
        +health_check() dict
        +setup() void
        +teardown() void
    }

    class ToolConfig {
        +name: str
        +version: str
        +enabled: bool
        +timeout_seconds: float
        +max_retries: int
        +permissions: Set~str~
        +tags: Set~str~
        +sandbox_enabled: bool
    }

    class ToolResult {
        +status: ResultStatus
        +data: T
        +error: ToolError
        +metadata: dict
        +execution_id: str
        +tool_name: str
        +duration_ms: float
        +unwrap() T
        +to_dict() dict
    }

    class ToolContext {
        +caller_id: str
        +session_id: str
        +trace_id: str
        +workspace: str
        +permissions: Set~str~
        +has_permission(perm) bool
    }

    class ToolExecutor {
        +register(tool) void
        +run(name, params, context) ToolResult
        +run_many(calls, context) List~ToolResult~
        +run_sequence(calls, context) List~ToolResult~
        +setup() void
        +teardown() void
        +health() dict
    }

    class ToolRegistry {
        +register(tool, tags) void
        +unregister(name) int
        +get(name, version) BaseTool
        +discover(query) List~BaseTool~
        +health_check() dict
        +snapshot() dict
    }

    class ToolComposer {
        +chain(steps) ToolComposer
        +parallel(steps) ToolComposer
        +with_cache(cache) ToolComposer
        +execute(context) ToolResult
    }

    class ToolAnalytics {
        +track_execution(name, result) void
        +get_stats(name) dict
        +get_report() dict
    }

    class ToolCache {
        +get(key) ToolResult
        +set(key, result, ttl) void
        +invalidate(pattern) int
        +warm(tool_names) void
    }

    class ToolSecurity {
        +check_permission(context, tool) bool
        +enforce_sandbox(tool, params) void
        +audit_log(event) void
    }

    BaseTool --> ToolConfig
    BaseTool --> ToolResult
    BaseTool --> ToolContext
    ToolExecutor --> BaseTool
    ToolExecutor --> ToolConfig
    ToolRegistry --> BaseTool
    ToolComposer --> ToolExecutor
    ToolComposer --> ToolCache
    ToolAnalytics --> ToolResult
    ToolCache --> ToolResult
    ToolSecurity --> ToolExecutor
```

## Data Flow: Tool Execution

```mermaid
sequenceDiagram
    participant Caller
    participant Executor as ToolExecutor
    participant Security as ToolSecurity
    participant Cache as ToolCache
    participant Hooks as Pre/Post Hooks
    participant Tool as BaseTool
    participant Analytics as ToolAnalytics

    Caller->>Executor: run(tool_name, params, context)
    Executor->>Security: check_permission(context, tool)
    alt Permission denied
        Security-->>Executor: ToolPermissionError
        Executor-->>Caller: FAILURE result
    end

    Executor->>Cache: get(cache_key)
    alt Cache hit
        Cache-->>Executor: cached ToolResult
        Executor->>Analytics: track_execution(name, result)
        Executor-->>Caller: ToolResult
    end

    Cache-->>Executor: cache miss
    Executor->>Hooks: pre_hook(name, params, context)
    Hooks-->>Executor: modified params

    loop Retry loop (max_retries)
        Executor->>Tool: execute(params, context)
        Tool->>Tool: validate_input(params)
        Tool->>Tool: _execute(validated, context)
        alt Success
            Tool-->>Executor: ToolResult
        else Recoverable error
            Tool-->>Executor: ToolError (retryable)
            Executor->>Executor: sleep(backoff)
        else Fatal error
            Tool-->>Executor: ToolError (fatal)
        end
    end

    Executor->>Hooks: post_hook(name, result, context)
    Hooks-->>Executor: modified result
    Executor->>Cache: set(cache_key, result, ttl)
    Executor->>Analytics: track_execution(name, result)
    Executor-->>Caller: ToolResult
```

## Sandbox Architecture

```mermaid
graph LR
    subgraph "SandboxConfig"
        Paths["Allowed Paths\n/workspace/**"]
        Denied["Denied Paths\n/tmp/**, /etc/**"]
        Network["Network: allowed"]
        Shell["Shell: denied"]
        Memory["Memory: 512 MB"]
        Output["Max Output: 10 MB"]
    end

    subgraph "Execution Guard"
        PathCheck["Path Validator"]
        NetCheck["Network Guard"]
        ShellCheck["Shell Guard"]
        MemCheck["Memory Guard"]
        OutCheck["Output Guard"]
    end

    subgraph "Tool Execution"
        Tool["Tool._execute()"]
        SysCall["System Calls"]
        NetAccess["Network Access"]
    end

    Paths --> PathCheck
    Denied --> PathCheck
    Network --> NetCheck
    Shell --> ShellCheck
    Memory --> MemCheck
    Output --> OutCheck

    Tool --> PathCheck
    Tool --> NetCheck
    Tool --> ShellCheck
    SysCall --> ShellCheck
    NetAccess --> NetCheck
```

### Path Validation Logic

```
1. Normalize the requested path (os.path.normpath)
2. Check against denied_paths — if prefix matches, DENY
3. Check against allowed_paths — if prefix matches, ALLOW
4. If neither matches, DENY (default-deny policy)
```

## Concurrency Model

```mermaid
graph TB
    subgraph "ToolExecutor"
        Semaphore["Semaphore(max_concurrent=16)"]
        Active["Active Tasks Dict"]
        Stats["ExecutorStats"]
    end

    subgraph "Task Queue"
        T1["Task 1"]
        T2["Task 2"]
        T3["Task 3"]
        T4["Task N"]
    end

    T1 --> Semaphore
    T2 --> Semaphore
    T3 --> Semaphore
    T4 --> Semaphore

    Semaphore --> Active
    Active --> Stats
```

- `run_many()` fans out all calls concurrently, gated by the semaphore.
- `run_sequence()` executes calls one-by-one, stopping on first failure.
- The semaphore defaults to 16 concurrent slots; configure via `max_concurrent`.

## Error Hierarchy

```mermaid
classDiagram
    class ToolError {
        +code: ToolErrorCode
        +message: str
        +details: dict
        +recoverable: bool
        +to_dict() dict
    }

    class ToolValidationError {
        +field_errors: dict
    }

    class ToolTimeoutError {
        +timeout_seconds: float
    }

    class ToolPermissionError {
        +required_permission: str
    }

    class ToolNotFoundError

    class ToolRateLimitError {
        +retry_after: float
    }

    class ToolSandboxViolation {
        +violation_type: str
    }

    ToolError <|-- ToolValidationError
    ToolError <|-- ToolTimeoutError
    ToolError <|-- ToolPermissionError
    ToolError <|-- ToolNotFoundError
    ToolError <|-- ToolRateLimitError
    ToolError <|-- ToolSandboxViolation
```

## Module Map

| Module | Purpose |
|--------|---------|
| `base.py` | Abstract `BaseTool`, `ToolResult`, `ToolConfig`, `ToolContext`, error hierarchy |
| `executor.py` | `ToolExecutor` — sandboxing, timeout, retry, hooks, concurrency |
| `registry.py` | `ToolRegistry` — versioned registration, capability discovery, health checks |
| `tool_composer.py` | `ToolComposer` — chaining, pipelines, parallel execution, error recovery |
| `tool_analytics.py` | `ToolAnalytics` — usage tracking, performance metrics, cost analysis |
| `tool_cache.py` | `ToolCache` — result caching, invalidation, cache warming, statistics |
| `tool_security.py` | `ToolSecurity` — permission checking, sandbox enforcement, audit logging |
| `builtins/` | Built-in tools: `file_ops`, `shell`, `web`, `db`, `api` |
| `adapters/` | 15 third-party coding agent adapters (Cursor, Copilot, Claude Code, etc.) |

## Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Registered: registry.register(tool)
    Registered --> Setup: executor.setup()
    Setup --> Ready: tool.setup() done
    Ready --> Executing: executor.run()
    Executing --> Validating: validate_input()
    Validating --> Running: schema check passed
    Running --> Success: _execute() success
    Running --> Failed: _execute() error
    Running --> Retrying: recoverable error
    Retrying --> Running: backoff elapsed
    Retrying --> Failed: max retries exceeded
    Success --> Teardown: executor.teardown()
    Failed --> Teardown: executor.teardown()
    Teardown --> [*]: tool.teardown() done
```
