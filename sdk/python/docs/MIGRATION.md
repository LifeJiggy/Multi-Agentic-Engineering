# Migration Guide

> Version migration guide with before/after examples

## Overview

This guide covers migration between SDK versions. Each section shows the old way (before) and the new way (after) with clear explanations of what changed and why.

## Version Compatibility

| SDK Version | Python Version | API Version | Status |
|-------------|----------------|-------------|--------|
| 0.1.x | 3.10+ | v1 | Current |

## Table of Contents

1. [Installation Changes](#1-installation-changes)
2. [Client Initialization](#2-client-initialization)
3. [Prompt Operations](#3-prompt-operations)
4. [Agent Execution](#4-agent-execution)
5. [Graph Operations](#5-graph-operations)
6. [Evaluation Operations](#6-evaluation-operations)
7. [Error Handling](#7-error-handling)
8. [Async Usage](#8-async-usage)
9. [Type Changes](#9-type-changes)
10. [Deprecation Notices](#10-deprecation-notices)

---

## 1. Installation Changes

### Before (hypothetical earlier version)

```bash
pip install multi-agent-sdk
```

### After (current version)

```bash
# Install from PyPI
pip install multi-agent-sdk

# Or install from source with dev dependencies
pip install -e ".[dev]"
```

**Changes:**
- Added `pyproject.toml` for modern Python packaging
- Dev dependencies now available via `[dev]` extra
- Requires Python 3.10+

---

## 2. Client Initialization

### Before

```python
from multi_agent_sdk import Client

client = Client(
    host="localhost",
    port=8000,
    api_key="sk-...",
    timeout=30,
    retries=3,
)
```

### After

```python
from multi_agent import MultiAgentClient

client = MultiAgentClient(
    base_url="http://localhost:8000",
    api_key="sk-...",
    timeout=30.0,
    max_retries=3,
    retry_backoff=0.5,
)
```

**Changes:**
- `Client` renamed to `MultiAgentClient`
- `host` and `port` combined into `base_url`
- `retries` renamed to `max_retries`
- Added `retry_backoff` parameter
- Added `headers` parameter for custom headers

### Context Manager Support

```python
# Before
client = Client(host="localhost", port=8000, api_key="sk-...")
try:
    # use client
finally:
    client.close()

# After
with MultiAgentClient(
    base_url="http://localhost:8000",
    api_key="sk-...",
) as client:
    # use client
# Automatically closed
```

---

## 3. Prompt Operations

### Create Prompt

**Before:**

```python
prompt = client.create_prompt(
    name="summarizer",
    template="Summarize: {{text}}",
    variables=["text"],
    tags=["nlp"],
)
```

**After:**

```python
from multi_agent import PromptCreate

prompt = client.prompts.create(PromptCreate(
    name="summarizer",
    template="Summarize: {{text}}",
    variables=["text"],
    tags=["nlp"],
))
```

**Changes:**
- Prompts accessed via `client.prompts` namespace
- Payload wrapped in `PromptCreate` model
- Type-safe with Pydantic validation

---

### Get Prompt

**Before:**

```python
prompt = client.get_prompt("prompt-abc123")
```

**After:**

```python
prompt = client.prompts.get("prompt-abc123")
```

---

### List Prompts

**Before:**

```python
prompts = client.list_prompts(
    page=1,
    limit=10,
    search="summarize",
    tags=["nlp"],
)
for p in prompts:
    print(p["name"])
```

**After:**

```python
from multi_agent import ListParams

result = client.prompts.list(ListParams(
    page=1,
    page_size=10,
    search="summarize",
    tags=["nlp"],
))
for p in result.items:
    print(p.name)

# Pagination metadata
print(f"Page {result.meta.page} of {result.meta.total_pages}")
```

**Changes:**
- Parameters wrapped in `ListParams` model
- `limit` renamed to `page_size`
- Response wrapped in `PaginatedResponse` with typed items
- Pagination metadata in `result.meta`

---

### Update Prompt

**Before:**

```python
prompt = client.update_prompt(
    "prompt-abc123",
    template="New template: {{text}}",
    tags=["nlp", "v2"],
)
```

**After:**

```python
from multi_agent import PromptUpdate

prompt = client.prompts.update("prompt-abc123", PromptUpdate(
    template="New template: {{text}}",
    tags=["nlp", "v2"],
))
```

**Changes:**
- Update payload wrapped in `PromptUpdate` model
- Only provided fields are changed (unchanged behavior)

---

### Delete Prompt

**Before:**

```python
client.delete_prompt("prompt-abc123")
```

**After:**

```python
client.prompts.delete("prompt-abc123")
```

---

### List Prompt Versions

**Before:**

```python
versions = client.get_prompt_versions("prompt-abc123")
```

**After:**

```python
versions = client.prompts.versions("prompt-abc123")
```

---

## 4. Agent Execution

### Execute Agent

**Before:**

```python
result = client.execute_agent(
    agent_id="agent-001",
    inputs={"query": "Hello"},
    timeout=60,
)
print(result["output"])
```

**After:**

```python
from multi_agent import ExecuteRequest

result = client.agents.execute(ExecuteRequest(
    agent_id="agent-001",
    inputs={"query": "Hello"},
    timeout_seconds=60.0,
))
print(result.output)
```

**Changes:**
- Agents accessed via `client.agents` namespace
- Request wrapped in `ExecuteRequest` model
- `timeout` renamed to `timeout_seconds`
- Response is typed `ExecuteResponse` instance (not dict)

---

### Stream Agent Response

**Before:**

```python
for chunk in client.stream_agent(
    agent_id="agent-001",
    inputs={"query": "Hello"},
):
    print(chunk["delta"], end="")
```

**After:**

```python
for chunk in client.agents.execute_stream(ExecuteRequest(
    agent_id="agent-001",
    inputs={"query": "Hello"},
)):
    if chunk.delta:
        print(chunk.delta, end="")
    if chunk.finished:
        print("\n[Complete]")
```

**Changes:**
- Streaming via `execute_stream` method
- Chunk fields accessed as attributes (not dict keys)
- Added `finished` flag for stream completion

---

### Stop Execution

**Before:**

```python
client.cancel_execution("exec-abc123")
```

**After:**

```python
client.agents.stop("exec-abc123")
```

---

### Get Execution Result

**Before:**

```python
result = client.get_execution("exec-abc123")
```

**After:**

```python
result = client.agents.get_execution("exec-abc123")
```

---

## 5. Graph Operations

### Create Graph

**Before:**

```python
graph = client.create_graph(
    name="pipeline",
    nodes=[
        {"id": "a", "agent_id": "agent-1"},
        {"id": "b", "agent_id": "agent-2"},
    ],
    edges=[
        {"source": "a", "target": "b"},
    ],
    entry_nodes=["a"],
)
```

**After:**

```python
from multi_agent import CreateGraphRequest, GraphNode, GraphEdge

graph = client.graphs.create(CreateGraphRequest(
    name="pipeline",
    nodes=[
        GraphNode(node_id="a", agent_id="agent-1"),
        GraphNode(node_id="b", agent_id="agent-2"),
    ],
    edges=[
        GraphEdge(source_node="a", target_node="b"),
    ],
    entry_nodes=["a"],
))
```

**Changes:**
- Graphs accessed via `client.graphs` namespace
- Request wrapped in `CreateGraphRequest` model
- Nodes wrapped in `GraphNode` instances
- Edges wrapped in `GraphEdge` instances
- `id` renamed to `node_id`
- `source`/`target` renamed to `source_node`/`target_node`

---

### Execute Graph

**Before:**

```python
result = client.execute_graph(
    "graph-abc",
    inputs={"query": "Hello"},
)
```

**After:**

```python
result = client.graphs.execute("graph-abc", inputs={"query": "Hello"})
```

**Changes:**
- Execution via `execute` method on graphs namespace
- Input parameter name unchanged

---

### Update Graph

**Before:**

```python
graph = client.update_graph(
    "graph-abc",
    name="new-name",
    status="active",
)
```

**After:**

```python
from multi_agent import UpdateGraphRequest, GraphStatus

graph = client.graphs.update("graph-abc", UpdateGraphRequest(
    name="new-name",
    status=GraphStatus.ACTIVE,
))
```

**Changes:**
- Update payload wrapped in `UpdateGraphRequest` model
- Status uses `GraphStatus` enum instead of string

---

## 6. Evaluation Operations

### Create Evaluation

**Before:**

```python
eval_result = client.create_evaluation(
    name="accuracy-test",
    agent_id="agent-001",
    test_cases=100,
    metrics=[
        {"name": "accuracy", "type": "numeric", "threshold": 0.85},
    ],
)
```

**After:**

```python
from multi_agent import CreateEvalRequest, EvalMetric

eval_result = client.evals.create(CreateEvalRequest(
    name="accuracy-test",
    agent_id="agent-001",
    test_cases=100,
    metrics=[
        EvalMetric(name="accuracy", metric_type="numeric", threshold=0.85),
    ],
))
```

**Changes:**
- Evals accessed via `client.evals` namespace
- Request wrapped in `CreateEvalRequest` model
- Metrics wrapped in `EvalMetric` instances
- `type` renamed to `metric_type`

---

### Get Evaluation

**Before:**

```python
result = client.get_evaluation("eval-xyz")
```

**After:**

```python
result = client.evals.get("eval-xyz")
```

---

### List Evaluations

**Before:**

```python
evals = client.list_evaluations(page=1, limit=10)
```

**After:**

```python
from multi_agent import ListParams

result = client.evals.list(ListParams(page=1, page_size=10))
for e in result.items:
    print(f"{e.name}: {e.status}")
```

---

## 7. Error Handling

### Before

```python
from multi_agent_sdk import Client, SDKError, APIError

client = Client(host="localhost", port=8000, api_key="sk-...")

try:
    result = client.execute_agent(agent_id="bad", inputs={})
except APIError as e:
    print(f"API error: {e.message} (status {e.status_code})")
except SDKError as e:
    print(f"SDK error: {e.message}")
```

### After

```python
from multi_agent import (
    MultiAgentClient,
    ExecuteRequest,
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
        agent_id="bad",
        inputs={},
    ))
except AuthenticationError as e:
    print(f"Auth failed: {e.message}")
except NotFoundError as e:
    print(f"Not found: {e.message}")
except RateLimitError as e:
    print(f"Rate limited, retry after {e.retry_after}s")
except ValidationError as e:
    print(f"Invalid request: {e.message}")
except APIError as e:
    print(f"API error ({e.status_code}): {e.message}")
except SDKError as e:
    print(f"SDK error: {e.message}")
```

**Changes:**
- More specific error types available
- `RateLimitError` includes `retry_after` attribute
- Error hierarchy: `SDKError` > `APIError` > specific errors

---

## 8. Async Usage

### Before

```python
import asyncio
from multi_agent_sdk import AsyncClient

async def main():
    client = AsyncClient(host="localhost", port=8000, api_key="sk-...")
    try:
        result = await client.execute_agent(
            agent_id="agent-001",
            inputs={"query": "Hello"},
        )
        print(result["output"])
    finally:
        await client.close()

asyncio.run(main())
```

### After

```python
import asyncio
from multi_agent import AsyncMultiAgentClient, ExecuteRequest

async def main():
    async with AsyncMultiAgentClient(
        base_url="http://localhost:8000",
        api_key="sk-...",
    ) as client:
        result = await client.agents.execute(ExecuteRequest(
            agent_id="agent-001",
            inputs={"query": "Hello"},
        ))
        print(result.output)

asyncio.run(main())
```

**Changes:**
- `AsyncClient` renamed to `AsyncMultiAgentClient`
- Context manager support (`async with`)
- Same namespace pattern as sync client

---

## 9. Type Changes

### Response Types

**Before:**

```python
# All responses were dicts
result = client.execute_agent(agent_id="agent-001", inputs={})
print(result["output"])  # Dict access
print(result["token_usage"]["total_tokens"])  # Nested dict
```

**After:**

```python
from multi_agent import ExecuteRequest

result = client.agents.execute(ExecuteRequest(
    agent_id="agent-001",
    inputs={},
))
print(result.output)  # Attribute access
print(result.token_usage.total_tokens)  # Typed nested access
```

**Changes:**
- All responses are Pydantic model instances
- Attribute access instead of dict access
- Full type hints for IDE support
- Runtime validation of response data

---

### Model Classes

| Before | After |
|--------|-------|
| `dict` | `Prompt`, `Graph`, `EvalResult`, etc. |
| `dict` | `ExecuteResponse`, `GraphExecutionResult` |
| `dict` | `TokenUsage`, `ToolCall`, `StreamChunk` |
| `list[dict]` | `PaginatedResponse[T]` |
| `dict` | `PaginationMeta` |

---

### Enum Types

| Before | After |
|--------|-------|
| `str` ("active") | `AgentStatus.ACTIVE` |
| `str` ("completed") | `ExecutionStatus.COMPLETED` |
| `str` ("asc") | `SortOrder.ASC` |

---

## 10. Deprecation Notices

### Deprecated Patterns

The following patterns are deprecated and will be removed in future versions:

```python
# DEPRECATED: Direct dict access on responses
result = client.agents.execute(request)
output = result["output"]  # Use result.output instead

# DEPRECATED: String status values
status = "active"  # Use AgentStatus.ACTIVE instead

# DEPRECATED: Manual pagination
page = 1
while True:
    items = client.prompts.list({"page": page})  # Use ListParams
```

### Migration Checklist

When upgrading, verify:

- [ ] Client initialization uses `base_url` instead of `host`/`port`
- [ ] All resource operations use namespace pattern (`client.prompts`, etc.)
- [ ] Request payloads use typed models (`PromptCreate`, `ExecuteRequest`, etc.)
- [ ] Response handling uses attribute access, not dict access
- [ ] Error handling catches specific exception types
- [ ] Async code uses `AsyncMultiAgentClient` with context manager
- [ ] Status values use enum types instead of strings
- [ ] Pagination uses `ListParams` and `PaginatedResponse`

---

## Getting Help

If you encounter issues during migration:

1. Check the [API Reference](API_REFERENCE.md) for current method signatures
2. Review [Examples](EXAMPLES.md) for working code samples
3. Refer to [Architecture](ARCHITECTURE.md) for design context
4. Open an issue on GitHub for bugs or feature requests
