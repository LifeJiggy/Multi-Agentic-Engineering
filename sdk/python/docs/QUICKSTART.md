# Quick Start Guide

> Get up and running with the Multi-Agent Engineering System Python SDK in minutes

## Prerequisites

- Python 3.10 or higher
- Access to a Multi-Agent Engineering System API server
- An API key for authentication

## Installation

```bash
# Install from PyPI
pip install multi-agent-sdk

# Or install from source
git clone https://github.com/multi-agent/engineering-system
cd sdk/python
pip install -e .

# Install with development dependencies
pip install -e ".[dev]"
```

## Setup Workflow

```mermaid
flowchart LR
    A[Install SDK] --> B[Configure Client]
    B --> C[Create Prompt]
    C --> D[Execute Agent]
    D --> E[Stream Response]
    E --> F[Build Graph]
    F --> G[Run Evaluation]
```

## Step 1: Initialize the Client

```python
from multi_agent import MultiAgentClient

# Basic initialization
client = MultiAgentClient(
    base_url="http://localhost:8000",
    api_key="sk-your-api-key",
)

# With full configuration
client = MultiAgentClient(
    base_url="http://localhost:8000",
    api_key="sk-your-api-key",
    timeout=60.0,              # Request timeout in seconds
    max_retries=3,             # Max retry attempts
    retry_backoff=1.0,         # Initial backoff delay
    headers={"X-Custom": "value"},  # Additional headers
)
```

## Step 2: Create a Prompt

```python
from multi_agent import PromptCreate

# Create a simple prompt
prompt = client.prompts.create(PromptCreate(
    name="summarizer",
    template="Summarize the following text:\n\n{{text}}",
    variables=["text"],
    tags=["nlp", "summarization"],
))
print(f"Created prompt: {prompt.id}")

# Create a system prompt
system_prompt = client.prompts.create(PromptCreate(
    name="code-reviewer",
    template="You are a code reviewer. Review the following code:\n\n{{code}}\n\nProvide specific, actionable feedback.",
    variables=["code"],
    tags=["code", "review"],
    messages=[
        {"role": "system", "content": "You are an expert code reviewer."},
    ],
))
```

## Step 3: Execute an Agent

```python
from multi_agent import ExecuteRequest

# Simple execution
result = client.agents.execute(ExecuteRequest(
    agent_id="agent-001",
    inputs={"query": "What is Python?"},
))
print(result.output)

# With timeout and metadata
result = client.agents.execute(ExecuteRequest(
    agent_id="agent-001",
    inputs={"code": "def foo(): pass"},
    timeout_seconds=120.0,
    metadata={"user_id": "user-123", "session": "abc"},
))
print(f"Execution ID: {result.execution_id}")
print(f"Status: {result.status}")
print(f"Tokens: {result.token_usage.total_tokens}")
```

## Step 4: Stream Responses

```python
# Synchronous streaming
for chunk in client.agents.execute_stream(ExecuteRequest(
    agent_id="agent-001",
    inputs={"query": "Tell me a story"},
    stream=True,
)):
    if chunk.delta:
        print(chunk.delta, end="", flush=True)
    if chunk.finished:
        print("\n[Stream complete]")
```

## Step 5: Build Agent Graphs

```python
from multi_agent import CreateGraphRequest, GraphNode, GraphEdge

# Create a multi-agent pipeline
graph = client.graphs.create(CreateGraphRequest(
    name="review-pipeline",
    description="Automated code review pipeline",
    nodes=[
        GraphNode(
            node_id="analyzer",
            agent_id="agent-analyzer",
            inputs_mapping={"code": "input_code"},
        ),
        GraphNode(
            node_id="reviewer",
            agent_id="agent-reviewer",
        ),
        GraphNode(
            node_id="formatter",
            agent_id="agent-formatter",
            config_overrides={"temperature": 0.3},
        ),
    ],
    edges=[
        GraphEdge(
            source_node="analyzer",
            target_node="reviewer",
            source_output="analysis",
            target_input="code_analysis",
        ),
        GraphEdge(
            source_node="reviewer",
            target_node="formatter",
        ),
    ],
    entry_nodes=["analyzer"],
))
print(f"Created graph: {graph.id}")

# Execute the graph
result = client.graphs.execute(graph.id, inputs={"input_code": "def foo(): pass"})
for node_id, node_result in result.node_results.items():
    print(f"\n--- {node_id} ---")
    print(node_result.output[:200])
```

## Step 6: Run Evaluations

```python
from multi_agent import CreateEvalRequest, EvalMetric

# Create an evaluation
eval_result = client.evals.create(CreateEvalRequest(
    name="accuracy-test-v1",
    agent_id="agent-001",
    test_cases=50,
    metrics=[
        EvalMetric(name="accuracy", metric_type="numeric", threshold=0.85),
        EvalMetric(name="latency_p99", metric_type="numeric", threshold=3000.0),
        EvalMetric(name="relevance", metric_type="numeric", threshold=0.80),
    ],
    metadata={"test_suite": "production"},
))
print(f"Evaluation started: {eval_result.id}")

# Check results
result = client.evals.get(eval_result.id)
print(f"Status: {result.status}")
print(f"Score: {result.score}")
for metric in result.metrics:
    status = "PASS" if metric.passed else "FAIL"
    print(f"  {metric.name}: {metric.value} [{status}]")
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

        # Create multiple prompts concurrently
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

## Error Handling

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

try:
    result = client.agents.execute(ExecuteRequest(
        agent_id="nonexistent",
        inputs={"query": "Hello"},
    ))
except AuthenticationError as e:
    print(f"Authentication failed: {e.message}")
    # Check your API key
except NotFoundError as e:
    print(f"Resource not found: {e.message}")
    # Verify the agent ID
except RateLimitError as e:
    print(f"Rate limited. Retry after {e.retry_after} seconds")
    # Wait and retry
except ValidationError as e:
    print(f"Invalid request: {e.message}")
    # Check your payload
except APIError as e:
    print(f"API error ({e.status_code}): {e.message}")
    # Handle other API errors
except SDKError as e:
    print(f"SDK error: {e.message}")
    # Handle SDK-level errors
finally:
    client.close()
```

## Pagination

```python
from multi_agent import ListParams

# List with pagination
page1 = client.prompts.list(ListParams(page=1, page_size=10))
for p in page1.items:
    print(p.name)

print(f"Page {page1.meta.page} of {page1.meta.total_pages}")
print(f"Total items: {page1.meta.total_pages * page1.meta.page_size}")

# Iterate through all pages
all_prompts = []
page = 1
while True:
    result = client.prompts.list(ListParams(page=page, page_size=20))
    all_prompts.extend(result.items)
    if page >= result.meta.total_pages:
        break
    page += 1

print(f"Fetched {len(all_prompts)} prompts")
```

## Context Manager Usage

```python
# Synchronous context manager
with MultiAgentClient(
    base_url="http://localhost:8000",
    api_key="sk-...",
) as client:
    result = client.agents.execute(ExecuteRequest(
        agent_id="agent-001",
        inputs={"query": "Hello"},
    ))
    print(result.output)
# Client is automatically closed

# Asynchronous context manager
async with AsyncMultiAgentClient(
    base_url="http://localhost:8000",
    api_key="sk-...",
) as client:
    result = await client.agents.execute(ExecuteRequest(
        agent_id="agent-001",
        inputs={"query": "Hello"},
    ))
    print(result.output)
# Client is automatically closed
```

## Configuration Reference

| Parameter | Default | Description |
|-----------|---------|-------------|
| `base_url` | `http://localhost:8000` | API server URL |
| `api_key` | `None` | Authentication key |
| `timeout` | `30.0` | Request timeout in seconds |
| `max_retries` | `3` | Max retry attempts for transient errors |
| `retry_backoff` | `0.5` | Initial backoff delay in seconds |
| `headers` | `{}` | Additional HTTP headers |

## Environment Variables

You can configure the SDK using environment variables:

```python
import os
from multi_agent import MultiAgentClient

client = MultiAgentClient(
    base_url=os.environ.get("MULTI_AGENT_URL", "http://localhost:8000"),
    api_key=os.environ.get("MULTI_AGENT_API_KEY"),
)
```

Set these in your shell or `.env` file:

```bash
export MULTI_AGENT_URL="http://localhost:8000"
export MULTI_AGENT_API_KEY="sk-your-api-key"
```

## Complete Workflow Example

This example demonstrates a complete workflow: create a prompt, execute an agent, and run an evaluation.

```python
from multi_agent import (
    MultiAgentClient,
    PromptCreate,
    ExecuteRequest,
    CreateEvalRequest,
    EvalMetric,
    ListParams,
)

# Initialize client
client = MultiAgentClient(
    base_url="http://localhost:8000",
    api_key="sk-...",
)

# Step 1: Create a prompt
prompt = client.prompts.create(PromptCreate(
    name="code-reviewer",
    template="Review this code and provide feedback:\n\n{{code}}",
    variables=["code"],
    tags=["code", "review"],
))
print(f"Created prompt: {prompt.id}")

# Step 2: Execute an agent with the prompt
result = client.agents.execute(ExecuteRequest(
    agent_id="agent-reviewer",
    inputs={"code": "def add(a, b): return a + b"},
))
print(f"Agent output: {result.output}")

# Step 3: Run an evaluation
eval_result = client.evals.create(CreateEvalRequest(
    name="code-review-accuracy",
    agent_id="agent-reviewer",
    test_cases=50,
    metrics=[
        EvalMetric(name="accuracy", metric_type="numeric", threshold=0.85),
    ],
))
print(f"Evaluation started: {eval_result.id}")

# Step 4: Check evaluation results
result = client.evals.get(eval_result.id)
print(f"Score: {result.score}")

# Step 5: Clean up
client.prompts.delete(prompt.id)
client.evals.delete(eval_result.id)
client.close()
```

## Best Practices

1. **Use context managers** for automatic resource cleanup
2. **Handle errors** with specific exception types
3. **Use pagination** for large result sets
4. **Set appropriate timeouts** for long-running operations
5. **Use streaming** for real-time feedback
6. **Cache prompts** to avoid redundant API calls

## Troubleshooting

### Common Issues

**Authentication Error (401/403)**
```python
# Check your API key
client = MultiAgentClient(
    base_url="http://localhost:8000",
    api_key="sk-your-correct-key",  # Verify this is correct
)
```

**Connection Error**
```python
# Verify the server is running
import httpx
response = httpx.get("http://localhost:8000/health")
print(response.status_code)
```

**Timeout Error**
```python
# Increase timeout for long-running operations
result = client.agents.execute(ExecuteRequest(
    agent_id="agent-001",
    inputs={"query": "Complex task"},
    timeout_seconds=300.0,  # 5 minutes
))
```

**Rate Limit Error (429)**
```python
import time
from multi_agent import MultiAgentClient, ExecuteRequest, RateLimitError

client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

try:
    result = client.agents.execute(ExecuteRequest(
        agent_id="agent-001",
        inputs={"query": "Hello"},
    ))
except RateLimitError as e:
    print(f"Rate limited. Waiting {e.retry_after} seconds...")
    time.sleep(e.retry_after)
    # Retry the request
```

## Next Steps

- Read the [API Reference](API_REFERENCE.md) for complete method documentation
- Explore [Examples](EXAMPLES.md) for real-world use cases
- Check [Architecture](ARCHITECTURE.md) for design details
- See [Migration Guide](MIGRATION.md) for upgrade instructions
