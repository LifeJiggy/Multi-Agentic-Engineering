# SDK Architecture

> Detailed architecture documentation for the Multi-Agent Engineering System Python SDK

## Overview

The SDK follows a layered architecture pattern with clear separation of concerns:

```mermaid
graph TB
    subgraph "Application Layer"
        USER[User Application]
    end

    subgraph "Client Layer"
        SYNC[MultiAgentClient]
        ASYNC[AsyncMultiAgentClient]
    end

    subgraph "Namespace Layer"
        PROMPTS[_PromptsNamespace]
        AGENTS[_AgentsNamespace]
        GRAPHS[_GraphsNamespace]
        EVALS[_EvalsNamespace]
    end

    subgraph "Model Layer"
        PM[Prompt Models]
        AM[Agent Models]
        GM[Graph Models]
        EM[Eval Models]
        ERR[Error Models]
    end

    subgraph "Transport Layer"
        HTTPX[httpx Client]
        RETRY[Retry Logic]
        SERIAL[Serialization]
    end

    subgraph "External"
        API[Multi-Agent API]
    end

    USER --> SYNC
    USER --> ASYNC
    SYNC --> PROMPTS
    SYNC --> AGENTS
    SYNC --> GRAPHS
    SYNC --> EVALS
    ASYNC --> PROMPTS
    ASYNC --> AGENTS
    ASYNC --> GRAPHS
    ASYNC --> EVALS
    PROMPTS --> PM
    AGENTS --> AM
    GRAPHS --> GM
    EVALS --> EM
    PROMPTS --> ERR
    AGENTS --> ERR
    GRAPHS --> ERR
    EVALS --> ERR
    SYNC --> HTTPX
    ASYNC --> HTTPX
    HTTPX --> RETRY
    HTTPX --> SERIAL
    SERIAL --> API
```

## Layer Responsibilities

### 1. Application Layer

The application layer is the entry point for SDK consumers. It provides:

- Client initialization with configuration
- Resource namespace access
- Context manager support

### 2. Client Layer

Two client implementations share a common base:

```mermaid
classDiagram
    class _BaseClient {
        #str base_url
        #str api_key
        #float timeout
        #int max_retries
        #float retry_backoff
        #dict extra_headers
        +_PromptsNamespace prompts
        +_AgentsNamespace agents
        +_GraphsNamespace graphs
        +_EvalsNamespace evals
        +_default_headers dict
        +_params_to_dict(params) dict
        +_parse_paginated(data, type) PaginatedResponse
        +_request(method, path, **kwargs)* Any
        +_handle_response(response)* Any
    }

    class MultiAgentClient {
        -httpx.Client _http
        +__enter__() MultiAgentClient
        +__exit__(*args) None
        +close() None
        +_request(method, path, **kwargs) Any
        +_handle_response(response) Any
    }

    class AsyncMultiAgentClient {
        -httpx.AsyncClient _http
        +__aenter__() AsyncMultiAgentClient
        +__aexit__(*args) None
        +close() None
        +_request(method, path, **kwargs) Any
        +_handle_response(response) Any
        +execute_stream(request) AsyncIterator~StreamChunk~
    }

    _BaseClient <|-- MultiAgentClient
    _BaseClient <|-- AsyncMultiAgentClient
```

**Key Responsibilities:**

| Component | Responsibility |
|-----------|---------------|
| `_BaseClient` | Shared configuration, namespace initialization, response parsing |
| `MultiAgentClient` | Synchronous HTTP requests with httpx.Client |
| `AsyncMultiAgentClient` | Asynchronous HTTP requests with httpx.AsyncClient |

### 3. Namespace Layer

Namespaces organize API operations by resource type:

```mermaid
classDiagram
    class _PromptsNamespace {
        -_BaseClient _client
        +list(params) PaginatedResponse~Prompt~
        +get(prompt_id) Prompt
        +create(payload) Prompt
        +update(prompt_id, payload) Prompt
        +delete(prompt_id) None
        +versions(prompt_id) list
    }

    class _AgentsNamespace {
        -_BaseClient _client
        +list(params) PaginatedResponse
        +get(agent_id) dict
        +execute(request) ExecuteResponse
        +execute_stream(request) AsyncIterator~StreamChunk~
        +stop(execution_id) None
        +get_execution(execution_id) ExecuteResponse
    }

    class _GraphsNamespace {
        -_BaseClient _client
        +list(params) PaginatedResponse~Graph~
        +get(graph_id) Graph
        +create(payload) Graph
        +update(graph_id, payload) Graph
        +delete(graph_id) None
        +execute(graph_id, inputs) GraphExecutionResult
    }

    class _EvalsNamespace {
        -_BaseClient _client
        +list(params) PaginatedResponse~EvalResult~
        +get(eval_id) EvalResult
        +create(payload) EvalResult
        +delete(eval_id) None
    }

    _BaseClient *-- _PromptsNamespace
    _BaseClient *-- _AgentsNamespace
    _BaseClient *-- _GraphsNamespace
    _BaseClient *-- _EvalsNamespace
```

**Namespace Design Pattern:**

```python
class _PromptsNamespace:
    def __init__(self, client: _BaseClient) -> None:
        self._client = client  # Reference to shared client

    def create(self, payload: PromptCreate) -> Prompt:
        # 1. Delegate HTTP to client
        data = self._client._request("POST", "/api/prompts", json=payload.model_dump())
        # 2. Parse with Pydantic
        return Prompt.model_validate(data)
```

### 4. Model Layer

Pydantic v2 models provide type safety and validation:

```mermaid
classDiagram
    class _BaseModel {
        <<Pydantic BaseModel>>
        +model_config ConfigDict
    }

    class _ReadOnlyModel {
        <<Pydantic BaseModel>>
        +model_config ConfigDict
    }

    class Prompt {
        +str id
        +str name
        +str template
        +list~str~ variables
        +list~str~ tags
        +PromptVersion version
        +int versions_count
        +datetime created_at
        +datetime updated_at
    }

    class PromptCreate {
        +str name
        +str template
        +list~str~ variables
        +list~str~ tags
    }

    class PromptUpdate {
        +str? name
        +str? template
        +list~str~? variables
    }

    class ExecuteRequest {
        +str agent_id
        +dict inputs
        +bool stream
        +float timeout_seconds
        +str? conversation_id
    }

    class ExecuteResponse {
        +str execution_id
        +str agent_id
        +ExecutionStatus status
        +str? output
        +list~Message~ messages
        +TokenUsage token_usage
        +int duration_ms
    }

    class Graph {
        +str id
        +str name
        +GraphStatus status
        +list~GraphNode~ nodes
        +list~GraphEdge~ edges
        +list~str~ entry_nodes
    }

    class GraphNode {
        +str node_id
        +str agent_id
        +dict inputs_mapping
        +dict config_overrides
    }

    class GraphEdge {
        +str source_node
        +str target_node
        +str? source_output
        +str? target_input
        +str? condition
    }

    class EvalResult {
        +str id
        +str name
        +EvalStatus status
        +str agent_id
        +int test_cases
        +int passed_cases
        +float? score
        +list~EvalMetric~ metrics
    }

    class EvalMetric {
        +str name
        +str metric_type
        +Any? value
        +float? threshold
        +bool? passed
    }

    class TokenUsage {
        +int prompt_tokens
        +int completion_tokens
        +int total_tokens
    }

    _BaseModel <|-- PromptCreate
    _BaseModel <|-- PromptUpdate
    _BaseModel <|-- ExecuteRequest
    _BaseModel <|-- GraphNode
    _BaseModel <|-- GraphEdge
    _BaseModel <|-- EvalMetric
    _ReadOnlyModel <|-- Prompt
    _ReadOnlyModel <|-- ExecuteResponse
    _ReadOnlyModel <|-- Graph
    _ReadOnlyModel <|-- EvalResult
    _ReadOnlyModel <|-- TokenUsage
```

**Model Categories:**

| Type | Purpose | Mutability |
|------|---------|-----------|
| `_ReadOnlyModel` | Server-generated responses | Frozen (immutable) |
| `_BaseModel` | Request payloads and input data | Mutable |
| `Prompt` / `Graph` | Full resource representations | Frozen |
| `PromptCreate` / `CreateGraphRequest` | Creation payloads | Mutable |
| `PromptUpdate` / `UpdateGraphRequest` | Partial update payloads | Mutable |

### 5. Error Hierarchy

```mermaid
classDiagram
    class Exception {
        <<Base>>
    }

    class SDKError {
        +str message
        +int? status_code
        +Any? body
        +__repr__() str
    }

    class APIError {
        <<SDKError>>
    }

    class AuthenticationError {
        <<APIError>>
    }

    class NotFoundError {
        <<APIError>>
    }

    class RateLimitError {
        <<APIError>>
        +float? retry_after
    }

    class ValidationError {
        <<APIError>>
    }

    class ConflictError {
        <<APIError>>
    }

    class InternalError {
        <<APIError>>
    }

    Exception <|-- SDKError
    SDKError <|-- APIError
    APIError <|-- AuthenticationError
    APIError <|-- NotFoundError
    APIError <|-- RateLimitError
    APIError <|-- ValidationError
    APIError <|-- ConflictError
    APIError <|-- InternalError
```

**Error Mapping:**

| HTTP Status | Exception Class | Description |
|-------------|----------------|-------------|
| 401, 403 | `AuthenticationError` | Invalid or missing API key |
| 404 | `NotFoundError` | Resource does not exist |
| 409 | `ConflictError` | Resource state conflict |
| 422 | `ValidationError` | Invalid request payload |
| 429 | `RateLimitError` | Too many requests |
| 5xx | `InternalError` | Server-side error |

### 6. Transport Layer

```mermaid
sequenceDiagram
    participant App as Application
    participant NS as Namespace
    participant Client as _BaseClient
    participant HTTP as httpx
    participant Retry as Retry Logic
    participant API as Multi-Agent API

    App->>NS: method(payload)
    NS->>NS: Validate payload (Pydantic)
    NS->>Client: _request("POST", "/api/...", json=...)
    
    loop Retry Loop (max_retries)
        Client->>HTTP: httpx.request(method, path, **kwargs)
        HTTP->>API: HTTP Request
        
        alt Success (2xx)
            API-->>HTTP: 200 OK + JSON
            HTTP-->>Client: Response
            Client->>Client: _handle_response()
            Client-->>NS: Parsed data
        else Rate Limit (429)
            API-->>HTTP: 429 Too Many Requests
            HTTP-->>Client: RateLimitError
            Client->>Retry: Calculate backoff
            Retry-->>Client: Wait time
            Client->>Client: time.sleep(wait)
        else Server Error (5xx)
            API-->>HTTP: 500 Internal Server Error
            HTTP-->>Client: InternalError
            Client->>Retry: Calculate backoff
            Retry-->>Client: Wait time
            Client->>Client: time.sleep(wait)
        else Client Error (4xx)
            API-->>HTTP: 4xx Error
            HTTP-->>Client: APIError subclass
            Client-->>NS: Raise exception
        end
    end
    
    NS->>NS: Model.model_validate(data)
    NS-->>App: Typed model instance
```

## Module Responsibilities

| Module | Files | Responsibility |
|--------|-------|----------------|
| `core` | `client.py` | Client initialization, HTTP transport, retry logic |
| `prompts` | `client.py` (_PromptsNamespace) | CRUD operations for prompts |
| `agents` | `client.py` (_AgentsNamespace) | Agent execution and streaming |
| `graphs` | `client.py` (_GraphsNamespace) | Graph CRUD and execution |
| `evals` | `client.py` (_EvalsNamespace) | Evaluation management |
| `models` | `models.py` | Pydantic models for all resources |
| `errors` | `models.py` | Exception hierarchy |

## Request/Response Flow

### Synchronous Request

```mermaid
sequenceDiagram
    participant App as Application
    participant Client as MultiAgentClient
    participant HTTP as httpx.Client
    participant API as API Server

    App->>Client: client.prompts.create(payload)
    Client->>Client: Validate with Pydantic
    Client->>HTTP: httpx.Client.request("POST", ...)
    HTTP->>API: POST /api/prompts
    API-->>HTTP: 200 {prompt data}
    HTTP-->>Client: httpx.Response
    Client->>Client: response.json()
    Client->>Client: Prompt.model_validate(data)
    Client-->>App: Prompt instance
```

### Asynchronous Request

```mermaid
sequenceDiagram
    participant App as Application
    participant Client as AsyncMultiAgentClient
    participant HTTP as httpx.AsyncClient
    participant API as API Server

    App->>Client: await client.prompts.create(payload)
    Client->>Client: Validate with Pydantic
    Client->>HTTP: await httpx.AsyncClient.request("POST", ...)
    HTTP->>API: POST /api/prompts
    API-->>HTTP: 200 {prompt data}
    HTTP-->>Client: httpx.Response
    Client->>Client: response.json()
    Client->>Client: Prompt.model_validate(data)
    Client-->>App: Prompt instance
```

### Streaming Response

```mermaid
sequenceDiagram
    participant App as Application
    participant Client as AsyncMultiAgentClient
    participant HTTP as httpx.AsyncClient
    participant API as API Server

    App->>Client: async for chunk in client.execute_stream(request)
    Client->>HTTP: httpx.AsyncClient.stream("POST", ...)
    HTTP->>API: POST /api/agents/execute (stream=true)
    
    loop Stream Chunks
        API-->>HTTP: SSE chunk
        HTTP-->>Client: line
        Client->>Client: StreamChunk.model_validate_json(line)
        Client-->>App: yield StreamChunk
    end
    
    API-->>HTTP: [DONE]
    HTTP-->>Client: Stream complete
    Client-->>App: Stop iteration
```

## Error Handling Strategy

```mermaid
flowchart TD
    A[HTTP Request] --> B{Status Code}
    B -->|2xx| C[Parse Response]
    B -->|401/403| D[AuthenticationError]
    B -->|404| E[NotFoundError]
    B -->|409| F[ConflictError]
    B -->|422| G[ValidationError]
    B -->|429| H[RateLimitError]
    B -->|5xx| I[InternalError]
    B -->|Other 4xx| J[APIError]
    
    C --> K[Return Typed Model]
    
    H --> L{Retries Left?}
    I --> L
    L -->|Yes| M[Calculate Backoff]
    L -->|No| N[Raise Error]
    M --> O[Sleep]
    O --> A
    
    D --> N
    E --> N
    F --> N
    G --> N
    J --> N
```

## Type Safety

The SDK uses Pydantic v2 for runtime type validation:

```python
# Input validation
client.prompts.create(PromptCreate(
    name="",  # ValidationError: min_length=1
))

# Response typing
prompt: Prompt = client.prompts.get("prompt-123")
# prompt.template is str, prompt.version.version_number is int

# Generic pagination
result: PaginatedResponse[Prompt] = client.prompts.list()
for p in result.items:  # p is Prompt
    print(p.name)
```

## Thread Safety

- `MultiAgentClient` uses `httpx.Client` which is thread-safe
- `AsyncMultiAgentClient` uses `httpx.AsyncClient` which is async-safe
- Resource namespaces are stateless and share the client's connection pool
- Configuration is immutable after initialization
