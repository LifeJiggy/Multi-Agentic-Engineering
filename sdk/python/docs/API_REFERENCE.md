# API Reference

> Complete API reference for the Multi-Agent Engineering System Python SDK

## Class Diagram

```mermaid
classDiagram
    class MultiAgentClient {
        +str base_url
        +str api_key
        +float timeout
        +int max_retries
        +_PromptsNamespace prompts
        +_AgentsNamespace agents
        +_GraphsNamespace graphs
        +_EvalsNamespace evals
        +close() None
    }

    class AsyncMultiAgentClient {
        +close() None
        +execute_stream(request) AsyncIterator~StreamChunk~
    }

    class _PromptsNamespace {
        +list(params) PaginatedResponse~Prompt~
        +get(prompt_id) Prompt
        +create(payload) Prompt
        +update(prompt_id, payload) Prompt
        +delete(prompt_id) None
        +versions(prompt_id) list~dict~
    }

    class _AgentsNamespace {
        +list(params) PaginatedResponse
        +get(agent_id) dict
        +execute(request) ExecuteResponse
        +execute_stream(request) AsyncIterator~StreamChunk~
        +stop(execution_id) None
        +get_execution(execution_id) ExecuteResponse
    }

    class _GraphsNamespace {
        +list(params) PaginatedResponse~Graph~
        +get(graph_id) Graph
        +create(payload) Graph
        +update(graph_id, payload) Graph
        +delete(graph_id) None
        +execute(graph_id, inputs) GraphExecutionResult
    }

    class _EvalsNamespace {
        +list(params) PaginatedResponse~EvalResult~
        +get(eval_id) EvalResult
        +create(payload) EvalResult
        +delete(eval_id) None
    }
```

---

## Clients

### MultiAgentClient

```python
MultiAgentClient(
    base_url: str = "http://localhost:8000",
    api_key: str | None = None,
    timeout: float = 30.0,
    max_retries: int = 3,
    retry_backoff: float = 0.5,
    headers: dict[str, str] | None = None,
)
```

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `base_url` | `str` | `"http://localhost:8000"` | API server URL |
| `api_key` | `str \| None` | `None` | Authentication key |
| `timeout` | `float` | `30.0` | Request timeout in seconds |
| `max_retries` | `int` | `3` | Max retry attempts for 429/5xx errors |
| `retry_backoff` | `float` | `0.5` | Initial backoff delay (doubles each retry) |
| `headers` | `dict[str, str] \| None` | `None` | Additional HTTP headers |

**Methods:** `close()`, `__enter__()`, `__exit__()`

### AsyncMultiAgentClient

Same parameters as `MultiAgentClient`. Additional method:

| Method | Returns | Description |
|--------|---------|-------------|
| `execute_stream(request)` | `AsyncIterator[StreamChunk]` | Stream agent execution |

---

## Prompts Namespace

### list

```python
list(params: ListParams | None = None) -> PaginatedResponse[Prompt]
```

List prompts with optional filtering and pagination.

### get

```python
get(prompt_id: str) -> Prompt
```

Retrieve a prompt by ID. Raises `NotFoundError` if not found.

### create

```python
create(payload: PromptCreate) -> Prompt
```

Create a new prompt. Raises `ValidationError` if payload is invalid.

### update

```python
update(prompt_id: str, payload: PromptUpdate) -> Prompt
```

Update an existing prompt. Only provided fields are changed.

### delete

```python
delete(prompt_id: str) -> None
```

Delete a prompt. Raises `NotFoundError` if not found.

### versions

```python
versions(prompt_id: str) -> list[dict[str, Any]]
```

List all versions of a prompt.

---

## Agents Namespace

### list

```python
list(params: ListParams | None = None) -> PaginatedResponse[dict[str, Any]]
```

List registered agents.

### get

```python
get(agent_id: str) -> dict[str, Any]
```

Retrieve an agent by ID.

### execute

```python
execute(request: ExecuteRequest) -> ExecuteResponse
```

Execute an agent synchronously. Raises `APIError` if execution fails.

### execute_stream

```python
execute_stream(request: ExecuteRequest) -> AsyncIterator[StreamChunk]
```

Execute an agent and stream response chunks.

### stop

```python
stop(execution_id: str) -> None
```

Cancel a running execution.

### get_execution

```python
get_execution(execution_id: str) -> ExecuteResponse
```

Retrieve the result of a previous execution.

---

## Graphs Namespace

### list

```python
list(params: ListParams | None = None) -> PaginatedResponse[Graph]
```

List agent graphs.

### get

```python
get(graph_id: str) -> Graph
```

Retrieve a graph by ID. Raises `NotFoundError` if not found.

### create

```python
create(payload: CreateGraphRequest) -> Graph
```

Create a new agent graph.

### update

```python
update(graph_id: str, payload: UpdateGraphRequest) -> Graph
```

Update an existing graph.

### delete

```python
delete(graph_id: str) -> None
```

Delete a graph.

### execute

```python
execute(graph_id: str, inputs: dict[str, Any] | None = None) -> GraphExecutionResult
```

Execute a complete agent graph.

---

## Evals Namespace

### list

```python
list(params: ListParams | None = None) -> PaginatedResponse[EvalResult]
```

List evaluation runs.

### get

```python
get(eval_id: str) -> EvalResult
```

Retrieve an evaluation by ID. Raises `NotFoundError` if not found.

### create

```python
create(payload: CreateEvalRequest) -> EvalResult
```

Create and start a new evaluation run.

### delete

```python
delete(eval_id: str) -> None
```

Delete an evaluation.

---

## Models

### Prompt

```python
class Prompt(_ReadOnlyModel):
    id: str
    name: str
    description: str | None
    template: str
    variables: list[str]
    tags: list[str]
    version: PromptVersion
    versions_count: int
    messages: list[Message]
    metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime
```

### PromptCreate

```python
class PromptCreate(_BaseModel):
    name: str              # min_length=1, max_length=256
    description: str | None  # max_length=2048
    template: str          # min_length=1
    variables: list[str]   # default=[]
    tags: list[str]        # default=[]
    messages: list[Message]  # default=[]
    metadata: dict[str, Any]  # default={}
```

### PromptUpdate

```python
class PromptUpdate(_BaseModel):
    name: str | None
    description: str | None
    template: str | None
    variables: list[str] | None
    tags: list[str] | None
    messages: list[Message] | None
    metadata: dict[str, Any] | None
```

### ExecuteRequest

```python
class ExecuteRequest(_BaseModel):
    agent_id: str
    inputs: dict[str, Any]
    stream: bool = False
    timeout_seconds: float = 30.0  # ge=1.0, le=300.0
    conversation_id: str | None
    metadata: dict[str, Any]  # default={}
```

### ExecuteResponse

```python
class ExecuteResponse(_ReadOnlyModel):
    execution_id: str
    agent_id: str
    status: ExecutionStatus
    output: str | None
    messages: list[Message]
    tool_calls: list[ToolCall]
    token_usage: TokenUsage
    duration_ms: int
    error: str | None
    metadata: dict[str, Any]
    created_at: datetime
    completed_at: datetime | None
```

### Graph

```python
class Graph(_ReadOnlyModel):
    id: str
    name: str
    description: str | None
    status: GraphStatus
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    entry_nodes: list[str]
    metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime
```

### GraphNode

```python
class GraphNode(_BaseModel):
    node_id: str
    agent_id: str
    name: str | None
    inputs_mapping: dict[str, str]  # default={}
    config_overrides: dict[str, Any]  # default={}
    metadata: dict[str, Any]  # default={}
```

### GraphEdge

```python
class GraphEdge(_BaseModel):
    source_node: str
    target_node: str
    source_output: str | None
    target_input: str | None
    condition: str | None  # Jinja2 expression
```

### EvalResult

```python
class EvalResult(_ReadOnlyModel):
    id: str
    name: str
    status: EvalStatus
    agent_id: str
    prompt_id: str | None
    test_cases: int
    passed_cases: int
    failed_cases: int
    metrics: list[EvalMetric]
    score: float | None  # ge=0.0, le=1.0
    duration_ms: int | None
    error: str | None
    metadata: dict[str, Any]
    created_at: datetime
    completed_at: datetime | None
```

### EvalMetric

```python
class EvalMetric(_BaseModel):
    name: str
    metric_type: str  # 'numeric', 'boolean', 'categorical', 'text'
    value: Any | None
    threshold: float | None
    passed: bool | None
```

### TokenUsage

```python
class TokenUsage(_ReadOnlyModel):
    prompt_tokens: int  # default=0
    completion_tokens: int  # default=0
    total_tokens: int  # default=0
```

### StreamChunk

```python
class StreamChunk(BaseModel):
    execution_id: str
    delta: str | None
    tool_call: ToolCall | None
    finished: bool  # default=False
    error: str | None
```

### ListParams

```python
class ListParams(BaseModel):
    page: int = 1  # ge=1
    page_size: int = 20  # ge=1, le=100
    sort_by: str | None
    sort_order: SortOrder  # default=SortOrder.DESC
    search: str | None
    tags: list[str] | None
```

### PaginatedResponse

```python
class PaginatedResponse(_ReadOnlyModel, Generic[T]):
    items: list[T]
    meta: PaginationMeta
```

### PaginationMeta

```python
class PaginationMeta(_ReadOnlyModel):
    total: int
    page: int
    page_size: int
    total_pages: int
```

---

## Enums

| Enum | Values |
|------|--------|
| `ExecutionStatus` | `pending`, `running`, `completed`, `failed`, `cancelled`, `timed_out` |
| `AgentStatus` | `active`, `inactive`, `draft` |
| `GraphStatus` | `draft`, `active`, `archived` |
| `EvalStatus` | `queued`, `running`, `completed`, `failed` |
| `SortOrder` | `asc`, `desc` |
| `MessageRole` | `system`, `user`, `assistant`, `tool` |

---

## Errors

| Exception | HTTP Status | Description |
|-----------|-------------|-------------|
| `SDKError` | - | Base exception for all SDK errors |
| `APIError` | - | Error returned by the remote API |
| `AuthenticationError` | 401, 403 | Invalid or missing API key |
| `NotFoundError` | 404 | Resource does not exist |
| `RateLimitError` | 429 | Too many requests (has `retry_after` attribute) |
| `ValidationError` | 422 | Invalid request payload |
| `ConflictError` | 409 | Resource state conflict |
| `InternalError` | 5xx | Server-side error |

---

## Type Hierarchy

```mermaid
classDiagram
    class Exception {
        <<Base>>
    }

    class SDKError {
        +str message
        +int? status_code
        +Any? body
    }

    class APIError
    class AuthenticationError
    class NotFoundError
    class RateLimitError {
        +float? retry_after
    }
    class ValidationError
    class ConflictError
    class InternalError

    Exception <|-- SDKError
    SDKError <|-- APIError
    APIError <|-- AuthenticationError
    APIError <|-- NotFoundError
    APIError <|-- RateLimitError
    APIError <|-- ValidationError
    APIError <|-- ConflictError
    APIError <|-- InternalError
```
