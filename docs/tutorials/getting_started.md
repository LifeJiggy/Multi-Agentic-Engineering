# Getting Started — Advanced Claude Engineering System

## Table of Contents

- [1. Prerequisites](#1-prerequisites)
- [2. Installation](#2-installation)
- [3. Configuration](#3-configuration)
- [4. First Prompt](#4-first-prompt)
- [5. First Agent](#5-first-agent)
- [6. First Loop](#6-first-loop)
- [7. First Graph](#7-first-graph)
- [8. First Evaluation](#8-first-evaluation)
- [9. Next Steps](#9-next-steps)
- [10. Troubleshooting](#10-troubleshooting)

---

## 1. Prerequisites

| Requirement | Version | Check Command |
|-------------|---------|---------------|
| Python | 3.11+ | `python --version` |
| pip | 23.0+ | `pip --version` |
| Git | 2.40+ | `git --version` |
| Docker (optional) | 24.0+ | `docker --version` |

**Optional:**

| Tool | Purpose | Install |
|------|---------|---------|
| PostgreSQL | Production storage | See [docs](https://www.postgresql.org/download/) |
| Redis | Caching layer | See [docs](https://redis.io/download) |
| Ollama | Local model inference | `curl -fsSL https://ollama.ai/install.sh \| sh` |

---

## 2. Installation

### 2.1 Clone and Install

```bash
# Clone the repository
git clone https://github.com/your-org/advanced-claude-engineering.git
cd advanced-claude-engineering

# Create virtual environment
python -m venv .venv
source .venv/bin/activate  # Linux/Mac
# .venv\Scripts\activate   # Windows

# Install with development dependencies
pip install -e ".[dev]"
```

### 2.2 Verify Installation

```bash
# Run the diagnostic
python -m src.core.config --check

# Expected output:
# [OK] Python 3.11.4
# [OK] Core modules loaded
# [OK] Configuration found
# [OK] Storage backends available
# [WARN] No model API keys configured (see Section 3)
```

### 2.3 Docker Setup (Alternative)

```bash
# Development environment
docker compose -f docker/docker-compose.yml up -d

# Production environment
docker compose -f docker/docker-compose.prod.yml up -d
```

---

## 3. Configuration

### 3.1 Create Configuration File

```bash
cp configs/models.example.yaml configs/models.yaml
```

### 3.2 Configure Model Providers

Edit `configs/models.yaml`:

```yaml
providers:
  anthropic:
    api_key: ${ANTHROPIC_API_KEY}
    default_model: claude-3.5-sonnet
    max_tokens: 8192

  openai:
    api_key: ${OPENAI_API_KEY}
    default_model: gpt-4o
    max_tokens: 4096

  google:
    api_key: ${GOOGLE_AI_API_KEY}
    default_model: gemini-pro
    max_tokens: 8192

  ollama:
    base_url: http://localhost:11434
    default_model: llama3
```

### 3.3 Set Environment Variables

```bash
# Create .env file
cp .env.example .env

# Edit .env with your API keys
ANTHROPIC_API_KEY=sk-ant-...
OPENAI_API_KEY=sk-...
GOOGLE_AI_API_KEY=AI...
```

### 3.4 Configure Defaults

Edit `configs/agents.yaml`:

```yaml
defaults:
  model: claude-3.5-sonnet
  max_iterations: 50
  token_budget: 100000
  timeout_seconds: 300

safety:
  injection_detection: true
  output_filtering: true
  jailbreak_prevention: true
```

### 3.5 Start the Server

```bash
# Development
uvicorn src.server.app:app --reload

# Production
uvicorn src.server.app:app --host 0.0.0.0 --port 8000 --workers 4
```

Verify the server is running:

```bash
curl http://localhost:8000/health
# {"status": "healthy", "version": "1.0.0"}
```

---

## 4. First Prompt

### 4.1 Create a Prompt via API

```bash
curl -X POST http://localhost:8000/api/v1/prompts \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "hello-world",
    "description": "My first prompt",
    "template": "You are a helpful assistant. Answer the following question concisely:\n\n{{question}}",
    "variables": ["question"],
    "model_family": "claude"
  }'
```

**Response:**

```json
{
  "success": true,
  "data": {
    "id": "prompt_001",
    "name": "hello-world",
    "version": 1
  }
}
```

### 4.2 Execute the Prompt

```bash
curl -X POST http://localhost:8000/api/v1/prompts/prompt_001/execute \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "variables": {
      "question": "What is the ReAct agent pattern?"
    },
    "model": "claude-3.5-sonnet"
  }'
```

**Response:**

```json
{
  "success": true,
  "data": {
    "completion": {
      "model": "claude-3.5-sonnet",
      "content": "The ReAct (Reasoning + Acting) pattern is an agent architecture that interleaves reasoning (thought) with action (tool calls) in a loop. At each step, the agent: (1) Thinks about what to do next, (2) Acts by calling a tool, (3) Observes the result, then repeats until the task is complete.",
      "usage": {
        "input_tokens": 42,
        "output_tokens": 68,
        "estimated_cost_usd": 0.0004
      }
    }
  }
}
```

### 4.3 Create a Prompt with Few-Shot Examples

```bash
curl -X POST http://localhost:8000/api/v1/prompts \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "code-review-few-shot",
    "template": "You are a code reviewer. Review the code and provide feedback.\n\n## Examples\n\n### Example 1\n**Code:**\n```python\ndef divide(a, b):\n    return a / b\n```\n**Review:** Division by zero not handled. Add a check: `if b == 0: raise ValueError(\"Division by zero\")`\n\n### Example 2\n**Code:**\n```python\ndef divide(a, b):\n    if b == 0:\n        raise ValueError(\"Division by zero\")\n    return a / b\n```\n**Review:** Good. Proper error handling for division by zero.\n\n## Your Task\n**Code:**\n```{{language}}\n{{code}}\n```\n**Review:**",
    "variables": ["code", "language"],
    "model_family": "claude"
  }'
```

---

## 5. First Agent

### 5.1 Create a ReAct Agent

```bash
curl -X POST http://localhost:8000/api/v1/agents \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "file-explorer",
    "pattern": "react",
    "config": {
      "model": "claude-3.5-sonnet",
      "tools": ["file_ops", "shell"],
      "budgets": {
        "max_iterations": 10,
        "token_budget": 50000,
        "time_budget_seconds": 120
      }
    }
  }'
```

### 5.2 Execute the Agent

```bash
curl -X POST http://localhost:8000/api/v1/agents/agent_file_explorer/execute \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "task": "Find all Python files in the src/ directory and count the total lines of code",
    "context": {
      "workspace": "/path/to/your/project"
    }
  }'
```

**Response:**

```json
{
  "success": true,
  "data": {
    "execution_id": "exec_001",
    "status": "completed",
    "result": {
      "summary": "Found 47 Python files with a total of 12,847 lines of code.",
      "details": {
        "file_count": 47,
        "total_lines": 12847,
        "largest_file": {"path": "src/agents/react.py", "lines": 456}
      }
    },
    "trace": [
      {
        "step": 1,
        "thought": "I need to find all Python files in src/ and count their lines. Let me use the shell to list them.",
        "action": {"tool": "shell", "command": "find src/ -name '*.py' -type f | wc -l"},
        "observation": "47"
      },
      {
        "step": 2,
        "thought": "Now I need to count total lines across all files.",
        "action": {"tool": "shell", "command": "find src/ -name '*.py' -type f -exec cat {} + | wc -l"},
        "observation": "12847"
      },
      {
        "step": 3,
        "thought": "Let me also find the largest file for completeness.",
        "action": {"tool": "shell", "command": "find src/ -name '*.py' -type f -exec wc -l {} + | sort -rn | head -5"},
        "observation": "456 src/agents/react.py\n312 src/graphs/engine.py\n..."
      }
    ],
    "usage": {
      "total_iterations": 3,
      "total_tokens": 2100,
      "total_tool_calls": 3
    }
  }
}
```

### 5.3 Stream Agent Execution

For real-time progress, use the WebSocket endpoint:

```javascript
const ws = new WebSocket('ws://localhost:8000/api/v1/agents/agent_file_explorer/stream');
ws.onopen = () => {
  ws.send(JSON.stringify({
    action: 'execute',
    task: 'Find all Python files in src/ and count total lines',
    context: { workspace: '/path/to/project' }
  }));
};
ws.onmessage = (event) => {
  const data = JSON.parse(event.data);
  console.log(`[${data.event}]`, data.data);
};
```

---

## 6. First Loop

### 6.1 Create a Research Loop

A loop wraps an agent in a state machine with checkpoints, retry policies, and cost tracking.

```python
from src.loops.engine import LoopEngine
from src.loops.state_machine import State
from src.agents.react import ReActAgent
from src.models.registry import ModelRegistry

# Initialize
registry = ModelRegistry()
model = registry.get("claude-3.5-sonnet")
agent = ReActAgent(model=model, tools=["web", "file_ops"])

# Configure loop
loop = LoopEngine(
    agent=agent,
    max_iterations=20,
    token_budget=200000,
    time_budget_seconds=600,
    checkpoint_interval=5,  # Checkpoint every 5 iterations
    retry_policy="exponential_backoff",
    circuit_breaker_threshold=3
)

# Run loop
result = await loop.run(
    initial_state={"task": "Research the latest advances in prompt engineering"},
    on_iteration=lambda state: print(f"Iteration {state.iteration}: {state.status}")
)

print(f"Completed in {result.iterations} iterations")
print(f"Total tokens: {result.total_tokens}")
print(f"Estimated cost: ${result.estimated_cost:.4f}")
```

### 6.2 Resume from Checkpoint

```python
# List checkpoints
checkpoints = await loop.list_checkpoints()

# Resume from latest checkpoint
latest = checkpoints[-1]
result = await loop.resume(latest.id)
```

### 6.3 Monitor Loop Progress

```bash
# Get loop status
curl http://localhost:8000/api/v1/loops/loop_001/status \
  -H "Authorization: Bearer YOUR_TOKEN"
```

---

## 7. First Graph

### 7.1 Define a Graph

Create `configs/graphs/code_review.yaml`:

```yaml
name: code-review-pipeline
description: Parallel code review with security and quality analysis

nodes:
  - id: parse
    type: tool
    tool: file_ops
    config:
      operation: read
      path: "{{ input.file_path }}"

  - id: security_review
    type: agent
    agent_id: agent_security
    inputs:
      code: "{{ parse.content }}"
      focus: "security vulnerabilities"

  - id: quality_review
    type: agent
    agent_id: agent_quality
    inputs:
      code: "{{ parse.content }}"
      focus: "code quality and best practices"

  - id: merge
    type: merge
    strategy: concat
    inputs:
      security: "{{ security_review.result }}"
      quality: "{{ quality_review.result }}"

  - id: synthesize
    type: agent
    agent_id: agent_synthesizer
    inputs:
      findings: "{{ merge.output }}"

  - id: report
    type: transform
    transform: "markdown_report"
    inputs:
      synthesis: "{{ synthesize.result }}"

edges:
  - from: parse
    to: security_review
  - from: parse
    to: quality_review
  - from: security_review
    to: merge
  - from: quality_review
    to: merge
  - from: merge
    to: synthesize
  - from: synthesize
    to: report

error_handling:
  security_review:
    fallback: skip
    retry: 2
  quality_review:
    fallback: skip
    retry: 2
```

### 7.2 Create and Execute the Graph

```bash
# Upload graph definition
curl -X POST http://localhost:8000/api/v1/graphs \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d @configs/graphs/code_review.yaml

# Execute graph
curl -X POST http://localhost:8000/api/v1/graphs/graph_code_review_pipeline/execute \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "inputs": {
      "file_path": "src/auth/login.py"
    }
  }'
```

### 7.3 Visualize the Graph

```bash
curl http://localhost:8000/api/v1/graphs/graph_code_review_pipeline/visualize?format=mermaid \
  -H "Authorization: Bearer YOUR_TOKEN"
```

Returns a Mermaid diagram you can render in any Mermaid-compatible viewer.

---

## 8. First Evaluation

### 8.1 Run a Prompt Evaluation

```bash
curl -X POST http://localhost:8000/api/v1/eval/run \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "target": "prompt",
    "target_id": "prompt_001",
    "benchmark": "standard",
    "metrics": ["relevance", "accuracy"],
    "models": ["claude-3.5-sonnet", "gpt-4o"],
    "sample_size": 20
  }'
```

### 8.2 Check Results

```bash
curl http://localhost:8000/api/v1/eval/eval_001 \
  -H "Authorization: Bearer YOUR_TOKEN"
```

### 8.3 Compare Prompt Versions

```bash
curl -X POST http://localhost:8000/api/v1/prompts/ab-test \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "prompt_a_id": "prompt_001",
    "prompt_b_id": "prompt_002",
    "test_cases": [
      {"variables": {"question": "What is ReAct?"}},
      {"variables": {"question": "Explain chain-of-thought"}}
    ],
    "metric": "accuracy"
  }'
```

---

## 9. Next Steps

| Topic | Description | Link |
|-------|-------------|------|
| Prompt Patterns | 20+ prompt engineering patterns | [Prompt Cookbook](../cookbook/README.md) |
| Agent Deep Dive | Build custom agent patterns | [Architecture](../architecture/overview.md#34-agent-framework-layer) |
| Graph Workflows | Complex multi-agent pipelines | [Graph Orchestration](../architecture/overview.md#36-graph-orchestration-layer) |
| API Reference | Complete endpoint documentation | [API Reference](../api/reference.md) |
| Worked Examples | 15+ complete examples | [Examples Index](../examples/README.md) |
| Architecture Decisions | Why we built it this way | [ADR](../adr/README.md) |
| Production Deploy | Docker, K8s, monitoring | [Production Skill](../../skills.md#s9-production-deployment-skill) |

---

## 10. Troubleshooting

### Common Issues

**Problem:** `ModuleNotFoundError: No module named 'src'`

```bash
# Ensure you're in the project root and the package is installed
cd advanced-claude-engineering
pip install -e ".[dev]"
```

**Problem:** `Connection refused` when calling the API

```bash
# Check if the server is running
curl http://localhost:8000/health

# If not, start it
uvicorn src.server.app:app --reload
```

**Problem:** `401 Unauthorized` on API calls

```bash
# Obtain a fresh token
curl -X POST http://localhost:8000/api/v1/auth/token \
  -H "Content-Type: application/json" \
  -d '{"client_id":"your-id","client_secret":"your-secret","grant_type":"client_credentials"}'
```

**Problem:** `502 Provider Error` from model API

```bash
# Check model health
curl http://localhost:8000/api/v1/models/claude-3.5-sonnet/health

# Verify API key
echo $ANTHROPIC_API_KEY | head -c 10
# Should print: sk-ant-ap01
```

**Problem:** Agent loop never terminates

```python
# Ensure budgets are set
agent = ReActAgent(
    model=model,
    tools=["file_ops"],
    max_iterations=20,      # Hard limit
    token_budget=100000,     # Token limit
    time_budget=300          # 5 minute timeout
)
```

### Getting Help

- Check the [API Reference](../api/reference.md) for endpoint details
- Review [Architecture](../architecture/overview.md) for system design
- Search [Examples](../examples/README.md) for similar use cases
- File issues at the project GitHub repository
