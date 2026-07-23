# Tools API Reference

Complete API reference for the tools module — base classes, executor, registry, and all supporting types.

## Class Diagram

```mermaid
classDiagram
    class BaseTool {
        <<abstract>>
        -_config: ToolConfig
        -_logger: Logger
        -_execution_count: int
        -_error_count: int
        -_total_duration_ms: float
        +execute(params, context) ToolResult
        +get_config() ToolConfig
        +get_capabilities() List~ToolCapability~
        +validate_input(params) dict
        +health_check() dict
        +setup() void
        +teardown() void
        #_execute(params, context)* ToolResult
        #get_schema()* dict
        #_default_config()* ToolConfig
    }

    class ToolConfig {
        <<dataclass>>
        +name: str
        +version: str
        +enabled: bool
        +timeout_seconds: float
        +max_retries: int
        +retry_backoff_base: float
        +permissions: Set~str~
        +tags: Set~str~
        +max_concurrent: int
        +sandbox_enabled: bool
        +config: dict
        +fingerprint() str
    }

    class ToolResult~T~ {
        <<dataclass>>
        +status: ResultStatus
        +data: Optional~T~
        +error: Optional~ToolError~
        +metadata: dict
        +execution_id: str
        +tool_name: str
        +duration_ms: float
        +created_at: float
        +success: bool
        +failed: bool
        +unwrap() T
        +to_dict() dict
        +fingerprint() str
    }

    class ToolContext {
        <<dataclass>>
        +caller_id: str
        +session_id: str
        +trace_id: str
        +workspace: str
        +permissions: Set~str~
        +extra: dict
        +has_permission(perm) bool
    }

    class ToolCapability {
        <<dataclass>>
        +name: str
        +description: str
        +input_schema: dict
        +output_schema: dict
        +tags: Set~str~
    }

    class ToolError {
        +code: ToolErrorCode
        +message: str
        +details: dict
        +recoverable: bool
        +to_dict() dict
    }

    class ToolErrorCode {
        <<enum>>
        VALIDATION_ERROR
        TIMEOUT
        PERMISSION_DENIED
        NOT_FOUND
        CONFLICT
        RATE_LIMITED
        RESOURCE_EXHAUSTED
        EXECUTION_ERROR
        NETWORK_ERROR
        CONFIGURATION_ERROR
        INTERNAL_ERROR
        SANDBOX_VIOLATION
        DEPENDENCY_MISSING
        UNSUPPORTED_OPERATION
    }

    class ResultStatus {
        <<enum>>
        SUCCESS
        PARTIAL
        FAILURE
        SKIPPED
        CANCELLED
    }

    class ToolExecutor {
        +__init__(default_timeout, max_concurrent, sandbox, retry)
        +register(tool) void
        +unregister(name) Optional~BaseTool~
        +get_tool(name) Optional~BaseTool~
        +list_tools() List~str~
        +add_pre_hook(hook) void
        +add_post_hook(hook) void
        +setup() void
        +teardown() void
        +run(tool_name, params, context, timeout) ToolResult
        +run_many(calls, context, timeout) List~ToolResult~
        +run_sequence(calls, context, timeout) List~ToolResult~
        +stats() ExecutorStats
        +active_count() int
        +health() dict
    }

    class ToolRegistry {
        +register(tool, tags) void
        +unregister(name, version) int
        +get(name, version) Optional~BaseTool~
        +get_config(name, version) Optional~ToolConfig~
        +has(name) bool
        +versions(name) List~str~
        +latest_version(name) Optional~str~
        +list_all() List~tuple~
        +discover(query) List~BaseTool~
        +discover_by_capability(cap) List~BaseTool~
        +discover_by_tag(tag) List~BaseTool~
        +health_check(force) dict
        +snapshot() dict
        +clear() void
    }

    class DiscoveryQuery {
        <<dataclass>>
        +name: Optional~str~
        +capability: Optional~str~
        +tags: Optional~Set~str~
        +version_min: Optional~str~
        +version_max: Optional~str~
        +enabled_only: bool
    }

    class SandboxConfig {
        <<dataclass>>
        +allowed_paths: List~str~
        +denied_paths: List~str~
        +max_output_bytes: int
        +network_allowed: bool
        +shell_allowed: bool
        +env_allowlist: Optional~List~str~
        +max_memory_mb: int
        +is_path_allowed(path) bool
    }

    class RetryPolicy {
        <<dataclass>>
        +max_retries: int
        +backoff_base: float
        +backoff_max: float
        +jitter: float
        +retryable_codes: Set~ToolErrorCode~
        +should_retry(error, attempt) bool
        +delay_for(attempt) float
    }

    class ExecutionMetrics {
        <<dataclass>>
        +tool_name: str
        +execution_id: str
        +start_time: float
        +end_time: float
        +duration_ms: float
        +status: ResultStatus
        +retry_count: int
        +input_size_bytes: int
        +output_size_bytes: int
        +error_code: Optional~str~
        +finalize() void
    }

    class ExecutorStats {
        <<dataclass>>
        +total_executions: int
        +successful: int
        +failed: int
        +timed_out: int
        +retried: int
        +total_duration_ms: float
        +avg_latency_ms: float
        +p95_latency_ms: float
        +to_dict() dict
    }
```

## BaseTool

### `BaseTool.__init__(config: Optional[ToolConfig] = None)`

Initialize the tool with optional configuration. If no config is provided, `_default_config()` is called.

### `BaseTool.execute(params: Dict[str, Any], context: Optional[ToolContext] = None) -> ToolResult`

**Public entry-point** — do not override. Validates input, calls `_execute()`, wraps errors, and records metrics. Returns a `ToolResult` regardless of outcome.

### `BaseTool._execute(params: Dict[str, Any], context: ToolContext) -> ToolResult` *(abstract)*

The actual work. Subclasses implement this method.

### `BaseTool.get_schema() -> Dict[str, Any]` *(abstract)*

Return a JSON-Schema dict describing accepted input parameters.

```json
{
  "type": "object",
  "properties": {
    "path": {"type": "string", "description": "File path"},
    "content": {"type": "string", "description": "File content"}
  },
  "required": ["path"]
}
```

### `BaseTool.validate_input(params: Dict[str, Any]) -> Dict[str, Any]`

Validate and normalize params. Default checks required fields and types from schema. Raises `ToolValidationError` on failure.

### `BaseTool.get_capabilities() -> List[ToolCapability]`

Return capabilities this tool provides. Default returns `[]`.

### `BaseTool.health_check() -> Dict[str, Any]`

Return health/status dict. Override to check external dependencies.

### `BaseTool.setup() -> None`

One-time initialization called by executor after construction.

### `BaseTool.teardown() -> None`

Graceful cleanup called by executor before disposal.

## ToolConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `name` | `str` | required | Unique tool name |
| `version` | `str` | `"0.1.0"` | Semver string |
| `enabled` | `bool` | `True` | Whether tool is active |
| `timeout_seconds` | `float` | `60.0` | Execution timeout |
| `max_retries` | `int` | `2` | Retry count for recoverable errors |
| `retry_backoff_base` | `float` | `1.0` | Exponential backoff base (seconds) |
| `permissions` | `Set[str]` | `set()` | Required permission strings |
| `tags` | `Set[str]` | `set()` | Labels for discovery/filtering |
| `max_concurrent` | `int` | `0` | Max parallel executions (0=unlimited) |
| `sandbox_enabled` | `bool` | `True` | Whether sandbox applies |
| `config` | `Dict[str, Any]` | `{}` | Tool-specific settings |

## ToolResult

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `status` | `ResultStatus` | required | Outcome status |
| `data` | `Optional[T]` | `None` | Tool payload |
| `error` | `Optional[ToolError]` | `None` | Error on failure |
| `metadata` | `Dict[str, Any]` | `{}` | Key-value pairs |
| `execution_id` | `str` | auto-generated | Unique execution ID |
| `tool_name` | `str` | `""` | Tool that produced this |
| `duration_ms` | `float` | `0.0` | Wall-clock time (ms) |
| `created_at` | `float` | auto-generated | Creation timestamp |

### `ToolResult.unwrap() -> T`

Return `data` or raise the stored `ToolError`.

### `ToolResult.to_dict() -> Dict[str, Any]`

JSON-serializable dict representation.

### `ToolResult.fingerprint() -> str`

Deterministic SHA-256 hash (12 chars) for deduplication.

## ToolContext

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `caller_id` | `str` | `""` | Agent/user identifier |
| `session_id` | `str` | `""` | Session identifier |
| `trace_id` | `str` | auto-generated | Distributed trace ID |
| `workspace` | `str` | `"."` | Root working directory |
| `permissions` | `Set[str]` | `set()` | Caller's permission set |
| `extra` | `Dict[str, Any]` | `{}` | Provider-specific data |

### `ToolContext.has_permission(perm: str) -> bool`

Check if context holds a permission. Wildcard `"*"` grants all permissions.

## ToolExecutor

### Constructor

```python
ToolExecutor(
    default_timeout: float = 60.0,
    max_concurrent: int = 16,
    sandbox: Optional[SandboxConfig] = None,
    retry: Optional[RetryPolicy] = None,
)
```

### Methods

| Method | Signature | Description |
|--------|-----------|-------------|
| `register` | `(tool: BaseTool) -> None` | Add tool to executor |
| `unregister` | `(name: str) -> Optional[BaseTool]` | Remove tool by name |
| `get_tool` | `(name: str) -> Optional[BaseTool]` | Retrieve tool by name |
| `list_tools` | `() -> List[str]` | List registered tool names |
| `add_pre_hook` | `(hook: PreHook) -> None` | Add pre-execution hook |
| `add_post_hook` | `(hook: PostHook) -> None` | Add post-execution hook |
| `setup` | `() -> None` | Initialize all registered tools |
| `teardown` | `() -> None` | Cancel active tasks, clean up all tools |
| `run` | `(tool_name, params, context, timeout) -> ToolResult` | Execute single tool |
| `run_many` | `(calls, context, timeout) -> List[ToolResult]` | Concurrent execution |
| `run_sequence` | `(calls, context, timeout) -> List[ToolResult]` | Sequential execution |
| `stats` | `() -> ExecutorStats` | Rolling statistics |
| `active_count` | `() -> int` | Number of active executions |
| `health` | `() -> Dict[str, Any]` | Aggregate health check |

### Hook Types

```python
PreHook = Callable[[str, Dict[str, Any], ToolContext], Awaitable[Dict[str, Any]]]
PostHook = Callable[[str, ToolResult, ToolContext], Awaitable[ToolResult]]
```

Pre-hooks receive and return modified params. Post-hooks receive and return modified results.

## ToolRegistry

### Methods

| Method | Signature | Description |
|--------|-----------|-------------|
| `register` | `(tool: BaseTool, tags: Optional[Set[str]]) -> None` | Register with indexing |
| `unregister` | `(name: str, version: Optional[str]) -> int` | Remove entries |
| `get` | `(name: str, version: Optional[str]) -> Optional[BaseTool]` | Lookup tool |
| `get_config` | `(name: str, version: Optional[str]) -> Optional[ToolConfig]` | Lookup config |
| `has` | `(name: str) -> bool` | Check existence |
| `versions` | `(name: str) -> List[str]` | List versions |
| `latest_version` | `(name: str) -> Optional[str]` | Latest version string |
| `list_all` | `() -> List[Tuple[str, str]]` | All (name, version) pairs |
| `discover` | `(query: DiscoveryQuery) -> List[BaseTool]` | Filtered search |
| `discover_by_capability` | `(cap: str) -> List[BaseTool]` | Shortcut by capability |
| `discover_by_tag` | `(tag: str) -> List[BaseTool]` | Shortcut by tag |
| `health_check` | `(force: bool) -> Dict` | Sweep health checks |
| `snapshot` | `() -> Dict[str, Any]` | Serializable state |
| `clear` | `() -> None` | Remove all entries |

## Error Classes

```mermaid
graph TB
    ToolError["ToolError(code, message, details, recoverable)"]
    Validation["ToolValidationError(message, field_errors)"]
    Timeout["ToolTimeoutError(message, timeout_seconds)"]
    Permission["ToolPermissionError(message, required_permission)"]
    NotFound["ToolNotFoundError(message)"]
    RateLimit["ToolRateLimitError(message, retry_after)"]
    Sandbox["ToolSandboxViolation(message, violation_type)"]

    ToolError --> Validation
    ToolError --> Timeout
    ToolError --> Permission
    ToolError --> NotFound
    ToolError --> RateLimit
    ToolError --> Sandbox
```

All error classes inherit from `ToolError` and implement `to_dict()` for structured serialization.

## Executor Configuration

### SandboxConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `allowed_paths` | `List[str]` | `["."]` | Filesystem paths allowed |
| `denied_paths` | `List[str]` | `[]` | Explicitly forbidden paths |
| `max_output_bytes` | `int` | `10485760` | Max output size (10 MB) |
| `network_allowed` | `bool` | `True` | Network access |
| `shell_allowed` | `bool` | `False` | Shell execution |
| `env_allowlist` | `Optional[List[str]]` | `None` | Allowed env vars |
| `max_memory_mb` | `int` | `512` | Memory ceiling |

### RetryPolicy

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `max_retries` | `int` | `2` | Total retry attempts |
| `backoff_base` | `float` | `1.0` | Base for exponential backoff |
| `backoff_max` | `float` | `30.0` | Cap on backoff delay |
| `jitter` | `float` | `0.5` | Random jitter range |
| `retryable_codes` | `Set[ToolErrorCode]` | timeout, rate_limited, network_error | Codes that trigger retry |
