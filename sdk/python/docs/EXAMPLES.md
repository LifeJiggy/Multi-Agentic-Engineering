# Examples

> 20+ worked examples covering all SDK modules with sequence diagrams

## Table of Contents

1. [Basic Setup](#1-basic-setup)
2. [Create a Prompt](#2-create-a-prompt)
3. [List and Filter Prompts](#3-list-and-filter-prompts)
4. [Update a Prompt](#4-update-a-prompt)
5. [Execute an Agent](#5-execute-an-agent)
6. [Stream Agent Response](#6-stream-agent-response)
7. [Multi-Turn Conversation](#7-multi-turn-conversation)
8. [Create an Agent Graph](#8-create-an-agent-graph)
9. [Execute a Graph](#9-execute-a-graph)
10. [Conditional Graph Edges](#10-conditional-graph-edges)
11. [Run an Evaluation](#11-run-an-evaluation)
12. [Compare Prompt Versions](#12-compare-prompt-versions)
13. [Batch Agent Execution](#13-batch-agent-execution)
14. [Async Workflow](#14-async-workflow)
15. [Error Handling Patterns](#15-error-handling-patterns)
16. [Pagination Pattern](#16-pagination-pattern)
17. [Graph with Tool Calls](#17-graph-with-tool-calls)
18. [Evaluation Metrics](#18-evaluation-metrics)
19. [Prompt Templates](#19-prompt-templates)
20. [Agent Configuration](#20-agent-configuration)
21. [Graph with Overrides](#21-graph-with-overrides)
22. [Streaming with Tool Calls](#22-streaming-with-tool-calls)

---

## 1. Basic Setup

```mermaid
sequenceDiagram
    participant App as Application
    participant Client as MultiAgentClient

    App->>Client: MultiAgentClient(base_url, api_key)
    Client->>Client: Initialize httpx.Client
    Client-->>App: Client ready
    App->>Client: client.close()
```

```python
from multi_agent import MultiAgentClient

# Initialize with defaults
client = MultiAgentClient(
    base_url="http://localhost:8000",
    api_key="sk-your-api-key",
)

# Or use context manager for automatic cleanup
with MultiAgentClient(
    base_url="http://localhost:8000",
    api_key="sk-your-api-key",
) as client:
    result = client.prompts.list()
    print(f"Found {result.meta.total} prompts")
# Client automatically closed
```

---

## 2. Create a Prompt

```mermaid
sequenceDiagram
    participant App as Application
    participant NS as _PromptsNamespace
    participant HTTP as httpx
    participant API as API Server

    App->>NS: create(PromptCreate(...))
    NS->>NS: Validate with Pydantic
    NS->>HTTP: _request("POST", "/api/prompts", json=...)
    HTTP->>API: POST /api/prompts
    API-->>HTTP: 200 {prompt data}
    HTTP-->>NS: Response JSON
    NS->>NS: Prompt.model_validate(data)
    NS-->>App: Prompt instance
```

```python
from multi_agent import MultiAgentClient, PromptCreate, Message

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

# Simple prompt
prompt = client.prompts.create(PromptCreate(
    name="summarizer",
    template="Summarize the following text:\n\n{{text}}",
    variables=["text"],
    tags=["nlp", "summarization"],
))
print(f"Created prompt: {prompt.id}")

# Prompt with system message
prompt = client.prompts.create(PromptCreate(
    name="code-reviewer",
    template="Review this code:\n\n{{code}}",
    variables=["code"],
    tags=["code", "review"],
    messages=[
        Message(role="system", content="You are an expert code reviewer."),
    ],
))
```

---

## 3. List and Filter Prompts

```python
from multi_agent import MultiAgentClient, ListParams

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

# List all prompts
result = client.prompts.list()
for p in result.items:
    print(f"{p.name} (v{p.version.version_number})")

# Search and filter
result = client.prompts.list(ListParams(
    search="summarize",
    tags=["nlp"],
    page=1,
    page_size=10,
    sort_by="updated_at",
    sort_order="desc",
))

# Pagination
print(f"Page {result.meta.page} of {result.meta.total_pages}")
print(f"Total items: {result.meta.total}")
```

---

## 4. Update a Prompt

```python
from multi_agent import MultiAgentClient, PromptUpdate

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

# Update template
updated = client.prompts.update("prompt-abc123", PromptUpdate(
    template="Revised summarization:\n\n{{text}}",
))
print(f"Updated to version {updated.version.version_number}")

# Update tags
updated = client.prompts.update("prompt-abc123", PromptUpdate(
    tags=["nlp", "summarization", "v2"],
))
```

---

## 5. Execute an Agent

```mermaid
sequenceDiagram
    participant App as Application
    participant NS as _AgentsNamespace
    participant HTTP as httpx
    participant API as API Server

    App->>NS: execute(ExecuteRequest(...))
    NS->>NS: Validate with Pydantic
    NS->>HTTP: _request("POST", "/api/agents/execute", json=...)
    HTTP->>API: POST /api/agents/execute
    API-->>HTTP: 200 {execution result}
    HTTP-->>NS: Response JSON
    NS->>NS: ExecuteResponse.model_validate(data)
    NS-->>App: ExecuteResponse instance
```

```python
from multi_agent import MultiAgentClient, ExecuteRequest

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

# Simple execution
result = client.agents.execute(ExecuteRequest(
    agent_id="agent-001",
    inputs={"query": "What is Python?"},
))
print(f"Output: {result.output}")
print(f"Status: {result.status}")
print(f"Tokens: {result.token_usage.total_tokens}")

# With timeout and metadata
result = client.agents.execute(ExecuteRequest(
    agent_id="agent-001",
    inputs={"code": "def foo(): pass"},
    timeout_seconds=120.0,
    metadata={"user_id": "user-123"},
))
print(f"Execution ID: {result.execution_id}")
```

---

## 6. Stream Agent Response

```python
from multi_agent import MultiAgentClient, ExecuteRequest

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

for chunk in client.agents.execute_stream(ExecuteRequest(
    agent_id="agent-001",
    inputs={"query": "Tell me a story"},
)):
    if chunk.delta:
        print(chunk.delta, end="", flush=True)
    if chunk.finished:
        print("\n[Stream complete]")
```

---

## 7. Multi-Turn Conversation

```python
from multi_agent import MultiAgentClient, ExecuteRequest

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

# First turn
result1 = client.agents.execute(ExecuteRequest(
    agent_id="agent-001",
    inputs={"query": "What is Python?"},
    conversation_id="conv-abc",
))
print(f"Turn 1: {result1.output}")

# Second turn (continues conversation)
result2 = client.agents.execute(ExecuteRequest(
    agent_id="agent-001",
    inputs={"query": "Can you give me an example?"},
    conversation_id="conv-abc",
))
print(f"Turn 2: {result2.output}")
```

---

## 8. Create an Agent Graph

```mermaid
sequenceDiagram
    participant App as Application
    participant NS as _GraphsNamespace
    participant HTTP as httpx
    participant API as API Server

    App->>NS: create(CreateGraphRequest(...))
    NS->>NS: Validate with Pydantic
    NS->>HTTP: _request("POST", "/api/graphs", json=...)
    HTTP->>API: POST /api/graphs
    API-->>HTTP: 200 {graph data}
    HTTP-->>NS: Response JSON
    NS->>NS: Graph.model_validate(data)
    NS-->>App: Graph instance
```

```python
from multi_agent import MultiAgentClient, CreateGraphRequest, GraphNode, GraphEdge

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

graph = client.graphs.create(CreateGraphRequest(
    name="review-pipeline",
    description="Automated code review pipeline",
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
```

---

## 9. Execute a Graph

```python
from multi_agent import MultiAgentClient

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

result = client.graphs.execute("graph-abc", inputs={"input_code": "def foo(): pass"})

print(f"Status: {result.status}")
print(f"Duration: {result.duration_ms}ms")

for node_id, node_result in result.node_results.items():
    print(f"\n--- {node_id} ---")
    print(f"Output: {node_result.output[:200]}")
```

---

## 10. Conditional Graph Edges

```python
from multi_agent import MultiAgentClient, CreateGraphRequest, GraphNode, GraphEdge

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

graph = client.graphs.create(CreateGraphRequest(
    name="conditional-pipeline",
    nodes=[
        GraphNode(node_id="classify", agent_id="agent-classifier"),
        GraphNode(node_id="handle-bug", agent_id="agent-bug-handler"),
        GraphNode(node_id="handle-feature", agent_id="agent-feature-handler"),
    ],
    edges=[
        GraphEdge(
            source_node="classify",
            target_node="handle-bug",
            condition="category == 'bug'",
        ),
        GraphEdge(
            source_node="classify",
            target_node="handle-feature",
            condition="category == 'feature'",
        ),
    ],
    entry_nodes=["classify"],
))
```

---

## 11. Run an Evaluation

```mermaid
sequenceDiagram
    participant App as Application
    participant NS as _EvalsNamespace
    participant HTTP as httpx
    participant API as API Server

    App->>NS: create(CreateEvalRequest(...))
    NS->>NS: Validate with Pydantic
    NS->>HTTP: _request("POST", "/api/evals", json=...)
    HTTP->>API: POST /api/evals
    API-->>HTTP: 200 {eval result}
    HTTP-->>NS: Response JSON
    NS->>NS: EvalResult.model_validate(data)
    NS-->>App: EvalResult instance
```

```python
from multi_agent import MultiAgentClient, CreateEvalRequest, EvalMetric

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

eval_result = client.evals.create(CreateEvalRequest(
    name="accuracy-test-v1",
    agent_id="agent-001",
    test_cases=100,
    metrics=[
        EvalMetric(name="accuracy", metric_type="numeric", threshold=0.85),
        EvalMetric(name="latency_p99", metric_type="numeric", threshold=3000.0),
    ],
))
print(f"Evaluation started: {eval_result.id}")

result = client.evals.get(eval_result.id)
print(f"Status: {result.status}")
print(f"Score: {result.score}")
```

---

## 12. Compare Prompt Versions

```python
from multi_agent import MultiAgentClient, PromptUpdate

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

prompt = client.prompts.get("prompt-abc123")
versions = client.prompts.versions("prompt-abc123")

print(f"Current version: {prompt.version.version_number}")
print(f"Total versions: {len(versions)}")

for v in versions:
    print(f"Version {v['version_number']}: {v['created_at']}")

# Update to create new version
updated = client.prompts.update("prompt-abc123", PromptUpdate(
    template="Improved: {{text}}",
))
print(f"Updated to version {updated.version.version_number}")
```

---

## 13. Batch Agent Execution

```python
import asyncio
from multi_agent import AsyncMultiAgentClient, ExecuteRequest

async def main():
    async with AsyncMultiAgentClient(
        base_url="http://localhost:8000",
        api_key="sk-...",
    ) as client:
        tasks = [
            client.agents.execute(ExecuteRequest(
                agent_id="agent-001",
                inputs={"query": f"Question {i}"},
            ))
            for i in range(5)
        ]
        results = await asyncio.gather(*tasks)
        
        for i, result in enumerate(results):
            print(f"Agent {i}: {result.output[:100]}")

asyncio.run(main())
```

---

## 14. Async Workflow

```python
import asyncio
from multi_agent import AsyncMultiAgentClient, ExecuteRequest, PromptCreate

async def main():
    async with AsyncMultiAgentClient(
        base_url="http://localhost:8000",
        api_key="sk-...",
    ) as client:
        # Create prompts concurrently
        prompts = await asyncio.gather(
            client.prompts.create(PromptCreate(
                name="prompt-1",
                template="Hello {{name}}",
                variables=["name"],
            )),
            client.prompts.create(PromptCreate(
                name="prompt-2",
                template="Goodbye {{name}}",
                variables=["name"],
            )),
        )
        for p in prompts:
            print(f"Created: {p.name}")

asyncio.run(main())
```

---

## 15. Error Handling Patterns

```python
from multi_agent import (
    MultiAgentClient,
    SDKError,
    APIError,
    AuthenticationError,
    NotFoundError,
    RateLimitError,
    ValidationError,
    ExecuteRequest,
)

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

# Pattern 1: Specific error handling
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
    print(f"Rate limited. Retry after {e.retry_after}s")
except ValidationError as e:
    print(f"Invalid request: {e.message}")

# Pattern 2: Retry with backoff
import time

def execute_with_retry(client, request, max_attempts=3):
    for attempt in range(max_attempts):
        try:
            return client.agents.execute(request)
        except RateLimitError as e:
            wait = e.retry_after or (2 ** attempt)
            time.sleep(wait)
    raise Exception("Max retries exceeded")
```

---

## 16. Pagination Pattern

```python
from multi_agent import MultiAgentClient, ListParams

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

# Iterate all pages
def get_all_prompts(client):
    all_prompts = []
    page = 1
    while True:
        result = client.prompts.list(ListParams(page=page, page_size=20))
        all_prompts.extend(result.items)
        if page >= result.meta.total_pages:
            break
        page += 1
    return all_prompts

all_prompts = get_all_prompts(client)
print(f"Total: {len(all_prompts)} prompts")
```

---

## 17. Graph with Tool Calls

```python
from multi_agent import MultiAgentClient, CreateGraphRequest, GraphNode, GraphEdge

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

graph = client.graphs.create(CreateGraphRequest(
    name="tool-pipeline",
    nodes=[
        GraphNode(
            node_id="researcher",
            agent_id="agent-researcher",
            config_overrides={"tools": ["web_search", "calculator"]},
        ),
        GraphNode(node_id="writer", agent_id="agent-writer"),
    ],
    edges=[GraphEdge(source_node="researcher", target_node="writer")],
    entry_nodes=["researcher"],
))

result = client.graphs.execute(graph.id, inputs={"query": "Research Python frameworks"})
for node_id, node_result in result.node_results.items():
    for tool_call in node_result.tool_calls:
        print(f"Tool: {tool_call.tool_name}, Duration: {tool_call.duration_ms}ms")
```

---

## 18. Evaluation Metrics

```python
from multi_agent import MultiAgentClient, CreateEvalRequest, EvalMetric

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

eval_result = client.evals.create(CreateEvalRequest(
    name="comprehensive-test",
    agent_id="agent-001",
    test_cases=200,
    metrics=[
        EvalMetric(name="accuracy", metric_type="numeric", threshold=0.85),
        EvalMetric(name="follows_instructions", metric_type="boolean"),
        EvalMetric(name="tone", metric_type="categorical"),
    ],
))

result = client.evals.get(eval_result.id)
for metric in result.metrics:
    print(f"{metric.name}: {metric.value} (passed={metric.passed})")
```

---

## 19. Prompt Templates

```python
from multi_agent import MultiAgentClient, PromptCreate, Message

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

# Template with multiple variables
prompt = client.prompts.create(PromptCreate(
    name="email-writer",
    template="""Write a professional email:
Subject: {{subject}}
Recipient: {{recipient}}
Purpose: {{purpose}}""",
    variables=["subject", "recipient", "purpose"],
    tags=["email", "communication"],
    messages=[
        Message(role="system", content="You are a professional email writer."),
    ],
))
```

---

## 20. Agent Configuration

```python
from multi_agent import MultiAgentClient

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

result = client.agents.list()
for agent in result.items:
    print(f"Agent: {agent['name']}")
    print(f"  Model: {agent['model']}")
    print(f"  Temperature: {agent['temperature']}")
    print(f"  Tools: {agent['tools']}")
```

---

## 21. Graph with Overrides

```python
from multi_agent import MultiAgentClient, CreateGraphRequest, GraphNode, GraphEdge

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

graph = client.graphs.create(CreateGraphRequest(
    name="multi-model-pipeline",
    nodes=[
        GraphNode(
            node_id="fast-analyzer",
            agent_id="agent-analyzer",
            config_overrides={"temperature": 0.1, "max_tokens": 1000},
        ),
        GraphNode(
            node_id="creative-writer",
            agent_id="agent-writer",
            config_overrides={"temperature": 0.9, "max_tokens": 4000},
        ),
    ],
    edges=[GraphEdge(source_node="fast-analyzer", target_node="creative-writer")],
    entry_nodes=["fast-analyzer"],
))
```

---

## 22. Streaming with Tool Calls

```python
from multi_agent import MultiAgentClient, ExecuteRequest

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

for chunk in client.agents.execute_stream(ExecuteRequest(
    agent_id="agent-001",
    inputs={"query": "Search for Python frameworks and compare them"},
)):
    if chunk.delta:
        print(chunk.delta, end="", flush=True)
    if chunk.tool_call:
        print(f"\n[Tool: {chunk.tool_call.tool_name}]")
    if chunk.finished:
        print("\n[Complete]")
```
