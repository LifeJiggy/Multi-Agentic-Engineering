# Multi-Agent Engineering System Python SDK

> Production-ready Python client for the Multi-Agent Engineering System API

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://python.org)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![SDK Version](https://img.shields.io/badge/version-0.1.0-orange.svg)](pyproject.toml)

## Overview

The Multi-Agent Engineering System SDK provides a typed, production-ready Python client for building, orchestrating, and evaluating AI agent systems. It supports:

- **Prompts** -- Versioned prompt management with templates and variables
- **Agents** -- Execute and stream AI agent workflows
- **Graphs** -- Compose multi-agent DAG pipelines
- **Evals** -- Automated evaluation and benchmarking

## Architecture

```mermaid
graph TB
    subgraph "Your Application"
        APP[Python Application]
    end

    subgraph "SDK Layer"
        SYNC[MultiAgentClient]
        ASYNC[AsyncMultiAgentClient]
    end

    subgraph "Resource Namespaces"
        P[prompts]
        A[agents]
        G[graphs]
        E[evals]
    end

    subgraph "Models Layer"
        M[Pydantic Models]
        ERR[Error Hierarchy]
    end

    subgraph "Transport Layer"
        HTTP[httpx HTTP Client]
        RETRY[Retry Logic]
        STREAM[Streaming]
    end

    subgraph "Multi-Agent API"
        API[REST API Server]
    end

    APP --> SYNC
    APP --> ASYNC
    SYNC --> P
    SYNC --> A
    SYNC --> G
    SYNC --> E
    ASYNC --> P
    ASYNC --> A
    ASYNC --> G
    ASYNC --> E
    P --> M
    A --> M
    G --> M
    E --> M
    P --> ERR
    A --> ERR
    G --> ERR
    E --> ERR
    SYNC --> HTTP
    ASYNC --> HTTP
    HTTP --> RETRY
    HTTP --> STREAM
    HTTP --> API
```

## Data Flow

```mermaid
sequenceDiagram
    participant App as Application
    participant Client as MultiAgentClient
    participant NS as Namespace (prompts/agents/graphs/evals)
    participant HTTP as httpx
    participant API as Multi-Agent API

    App->>Client: client.prompts.create(PromptCreate(...))
    Client->>NS: Forward to _PromptsNamespace.create()
    NS->>NS: Validate payload with Pydantic
    NS->>HTTP: _request("POST", "/api/prompts", json=...)
    HTTP->>API: POST /api/prompts
    API-->>HTTP: 200 OK {prompt data}
    HTTP-->>NS: Parsed JSON response
    NS->>NS: Prompt.model_validate(data)
    NS-->>App: Prompt instance
```

## Class Hierarchy

```mermaid
classDiagram
    class _BaseClient {
        +str base_url
        +str api_key
        +float timeout
        +int max_retries
        +_PromptsNamespace prompts
        +_AgentsNamespace agents
        +_GraphsNamespace graphs
        +_EvalsNamespace evals
        +_request(method, path, **kwargs) Any
        +_handle_response(response) Any
        +_params_to_dict(params) dict
        +_parse_paginated(data, type) PaginatedResponse
    }

    class MultiAgentClient {
        +httpx.Client _http
        +__enter__() MultiAgentClient
        +__exit__(*args) None
        +close() None
        +_request(method, path, **kwargs) Any
    }

    class AsyncMultiAgentClient {
        +httpx.AsyncClient _http
        +__aenter__() AsyncMultiAgentClient
        +__aexit__(*args) None
        +close() None
        +_request(method, path, **kwargs) Any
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

    _BaseClient <|-- MultiAgentClient
    _BaseClient <|-- AsyncMultiAgentClient
    _BaseClient *-- _PromptsNamespace
    _BaseClient *-- _AgentsNamespace
    _BaseClient *-- _GraphsNamespace
    _BaseClient *-- _EvalsNamespace
```

## Quick Start

```bash
# Install the SDK
pip install multi-agent-sdk

# Or install with dev dependencies
pip install multi-agent-sdk[dev]
```

```python
from multi_agent import MultiAgentClient, PromptCreate, ExecuteRequest

# Initialize the client
client = MultiAgentClient(
    base_url="http://localhost:8000",
    api_key="sk-your-api-key",
)

# Create a prompt
prompt = client.prompts.create(PromptCreate(
    name="code-reviewer",
    template="Review the following code and provide feedback:\n\n{{code}}",
    variables=["code"],
    tags=["code-quality", "review"],
))
print(f"Created prompt: {prompt.id}")

# Execute an agent
result = client.agents.execute(ExecuteRequest(
    agent_id="reviewer-001",
    inputs={"code": "def foo(): pass"},
))
print(f"Output: {result.output}")
print(f"Tokens used: {result.token_usage.total_tokens}")

# Clean up
client.close()
```

## Module Reference

### Prompts Module

```python
from multi_agent import MultiAgentClient, PromptCreate, PromptUpdate, ListParams

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

# List prompts with filtering
prompts = client.prompts.list(ListParams(
    page=1,
    page_size=10,
    search="summarize",
    tags=["nlp"],
))
for p in prompts.items:
    print(f"{p.name} (v{p.version.version_number})")

# Get a specific prompt
prompt = client.prompts.get("prompt-abc123")
print(prompt.template)

# Update a prompt (creates new version)
updated = client.prompts.update("prompt-abc123", PromptUpdate(
    template="Summarize concisely: {{text}}",
))
print(f"Updated to version {updated.version.version_number}")

# List prompt versions
versions = client.prompts.versions("prompt-abc123")
print(f"Total versions: {len(versions)}")

# Delete a prompt
client.prompts.delete("prompt-abc123")
```

### Agents Module

```python
from multi_agent import MultiAgentClient, ExecuteRequest

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

# Execute an agent
result = client.agents.execute(ExecuteRequest(
    agent_id="agent-001",
    inputs={"query": "What is Python?"},
    timeout_seconds=60.0,
))
print(result.output)

# Stream agent response
for chunk in client.agents.execute_stream(ExecuteRequest(
    agent_id="agent-001",
    inputs={"query": "Tell me a story"},
    stream=True,
)):
    if chunk.delta:
        print(chunk.delta, end="", flush=True)

# Stop a running execution
client.agents.stop("exec-abc123")

# Get execution result
execution = client.agents.get_execution("exec-abc123")
print(execution.status)
```

### Graphs Module

```python
from multi_agent import MultiAgentClient, CreateGraphRequest, GraphNode, GraphEdge

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

# Create a graph
graph = client.graphs.create(CreateGraphRequest(
    name="review-pipeline",
    description="Code review pipeline with analysis and formatting",
    nodes=[
        GraphNode(node_id="analyze", agent_id="agent-analyzer"),
        GraphNode(node_id="review", agent_id="agent-reviewer"),
        GraphNode(node_id="format", agent_id="agent-formatter"),
    ],
    edges=[
        GraphEdge(source_node="analyze", target_node="review"),
        GraphEdge(source_node="review", target_node="format"),
    ],
    entry_nodes=["analyze"],
))
print(f"Created graph: {graph.id}")

# Execute the graph
result = client.graphs.execute(graph.id, inputs={"code": "def foo(): pass"})
for node_id, node_result in result.node_results.items():
    print(f"{node_id}: {node_result.output[:100]}")

# Update graph status
from multi_agent import UpdateGraphRequest, GraphStatus
client.graphs.update(graph.id, UpdateGraphRequest(status=GraphStatus.ACTIVE))
```

### Evals Module

```python
from multi_agent import MultiAgentClient, CreateEvalRequest, EvalMetric

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

# Create an evaluation
eval_result = client.evals.create(CreateEvalRequest(
    name="accuracy-test",
    agent_id="agent-001",
    test_cases=100,
    metrics=[
        EvalMetric(name="accuracy", metric_type="numeric", threshold=0.85),
        EvalMetric(name="latency_p99", metric_type="numeric", threshold=5000.0),
    ],
))
print(f"Evaluation started: {eval_result.id}")

# Check evaluation status
result = client.evals.get(eval_result.id)
print(f"Status: {result.status}")
print(f"Score: {result.score}")

# List all evaluations
evals = client.evals.list()
for e in evals.items:
    print(f"{e.name}: {e.status} (score={e.score})")
```

## Async Usage

```python
import asyncio
from multi_agent import AsyncMultiAgentClient, ExecuteRequest

async def main():
    async with AsyncMultiAgentClient(
        base_url="http://localhost:8000",
        api_key="sk-...",
    ) as client:
        # Execute an agent
        result = await client.agents.execute(ExecuteRequest(
            agent_id="agent-001",
            inputs={"query": "Hello, world!"},
        ))
        print(result.output)

        # Stream response
        async for chunk in client.agents.execute_stream(ExecuteRequest(
            agent_id="agent-001",
            inputs={"query": "Tell me a story"},
        )):
            if chunk.delta:
                print(chunk.delta, end="", flush=True)

asyncio.run(main())
```

## Error Handling

The SDK provides a hierarchy of exceptions for different error scenarios:

```python
from multi_agent import (
    MultiAgentClient,
    SDKError,
    APIError,
    AuthenticationError,
    NotFoundError,
    RateLimitError,
    ValidationError,
)

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

try:
    result = client.agents.execute(ExecuteRequest(
        agent_id="nonexistent",
        inputs={"query": "Hello"},
    ))
except AuthenticationError as e:
    print(f"Auth failed: {e.message}")
except NotFoundError as e:
    print(f"Agent not found: {e.message}")
except RateLimitError as e:
    print(f"Rate limited, retry after {e.retry_after}s")
except ValidationError as e:
    print(f"Invalid request: {e.message}")
except APIError as e:
    print(f"API error ({e.status_code}): {e.message}")
except SDKError as e:
    print(f"SDK error: {e.message}")
```

## Configuration Options

```python
from multi_agent import MultiAgentClient

client = MultiAgentClient(
    base_url="http://localhost:8000",    # API server URL
    api_key="sk-your-key",              # Authentication key
    timeout=30.0,                        # Request timeout (seconds)
    max_retries=3,                       # Retry attempts for transient errors
    retry_backoff=0.5,                   # Initial backoff delay (seconds)
    headers={"X-Custom": "value"},       # Additional headers
)
```

## Installation

```bash
# From PyPI (when published)
pip install multi-agent-sdk

# From source
git clone https://github.com/multi-agent/engineering-system
cd sdk/python
pip install -e .

# With dev dependencies
pip install -e ".[dev]"
```

## Requirements

- Python 3.10+
- httpx >= 0.27
- pydantic >= 2.5

## Development

```bash
# Install development dependencies
pip install -e ".[dev]"

# Run tests
pytest

# Run tests with coverage
pytest --cov=multi_agent

# Run linting
ruff check src/

# Run type checking
mypy src/
```

## Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

## Support

- **Documentation**: [docs.multi-agent.dev](https://docs.multi-agent.dev)
- **GitHub Issues**: [github.com/multi-agent/engineering-system/issues](https://github.com/multi-agent/engineering-system/issues)
- **API Reference**: See [docs/API_REFERENCE.md](../docs/API_REFERENCE.md)

## Changelog

### 0.1.0 (Initial Release)

- Initial SDK release
- Prompts namespace with CRUD operations
- Agents namespace with execution and streaming
- Graphs namespace with DAG execution
- Evals namespace with metrics and scoring
- Pydantic v2 models with full type hints
- Automatic retries with exponential backoff
- Context manager support for sync and async clients

## License

MIT License - see [LICENSE](LICENSE) for details.
