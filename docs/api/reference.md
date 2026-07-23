# API Reference — Advanced Claude Engineering System

## Table of Contents

- [1. Overview](#1-overview)
- [2. Authentication](#2-authentication)
- [3. Rate Limiting](#3-rate-limiting)
- [4. Base URL and Versioning](#4-base-url-and-versioning)
- [5. Request/Response Conventions](#5-requestresponse-conventions)
- [6. Error Codes](#6-error-codes)
- [7. Prompt Endpoints](#7-prompt-endpoints)
- [8. Agent Endpoints](#8-agent-endpoints)
- [9. Graph Endpoints](#9-graph-endpoints)
- [10. Evaluation Endpoints](#10-evaluation-endpoints)
- [11. Model Endpoints](#11-model-endpoints)
- [12. Tool Endpoints](#12-tool-endpoints)
- [13. Memory Endpoints](#13-memory-endpoints)
- [14. WebSocket Endpoints](#14-websocket-endpoints)
- [15. SDK Examples](#15-sdk-examples)

---

## 1. Overview

The Advanced Claude Engineering System exposes a RESTful API with OpenAPI 3.1 specification. All endpoints return JSON. The API is served via FastAPI and supports async operations throughout.

**Base URL:** `http://localhost:8000/api/v1`

**OpenAPI Spec:** Available at `http://localhost:8000/openapi.json`

**Interactive Docs:** Available at `http://localhost:8000/docs` (Swagger UI) and `http://localhost:8000/redoc` (ReDoc)

---

## 2. Authentication

All API requests require a JWT bearer token in the `Authorization` header.

### 2.1 Obtain a Token

```
POST /api/v1/auth/token
```

**Request Body:**

```json
{
  "client_id": "your-client-id",
  "client_secret": "your-client-secret",
  "grant_type": "client_credentials"
}
```

**Response (200 OK):**

```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIs...",
  "token_type": "Bearer",
  "expires_in": 3600,
  "scope": "read write admin"
}
```

### 2.2 Use the Token

```
GET /api/v1/prompts
Authorization: Bearer eyJhbGciOiJIUzI1NiIs...
```

### 2.3 Roles

| Role | Description |
|------|-------------|
| `read` | Read-only access to prompts, agents, graphs, eval results |
| `write` | Create, update, delete prompts, agents, graphs |
| `admin` | Full access including user management and system configuration |

---

## 3. Rate Limiting

Rate limits are enforced per API key and per endpoint category.

| Endpoint Category | Limit | Window |
|-------------------|-------|--------|
| Auth | 10 requests | 1 minute |
| Prompts (read) | 100 requests | 1 minute |
| Prompts (execute) | 30 requests | 1 minute |
| Agents (execute) | 20 requests | 1 minute |
| Graphs (execute) | 10 requests | 1 minute |
| Eval (run) | 5 requests | 1 minute |
| Model (complete) | 60 requests | 1 minute |

**Rate Limit Headers:**

```
X-RateLimit-Limit: 100
X-RateLimit-Remaining: 87
X-RateLimit-Reset: 1718971200
```

**Rate Limit Exceeded Response (429):**

```json
{
  "error": {
    "code": "RATE_LIMIT_EXCEEDED",
    "message": "Rate limit exceeded. Retry after 45 seconds.",
    "retry_after": 45
  }
}
```

---

## 4. Base URL and Versioning

The API uses URL-based versioning. The current version is `v1`.

```
http://localhost:8000/api/v1/{resource}
```

Deprecation is communicated via the `Sunset` header:

```
Sunset: Sat, 01 Jan 2027 00:00:00 GMT
Deprecation: true
```

---

## 5. Request/Response Conventions

### 5.1 Standard Request Headers

| Header | Required | Description |
|--------|----------|-------------|
| `Authorization` | Yes | `Bearer {token}` |
| `Content-Type` | Yes | `application/json` |
| `X-Request-ID` | No | Client-generated UUID for request tracing |
| `X-Session-ID` | No | Session identifier for multi-turn interactions |

### 5.2 Standard Response Envelope

All responses follow a consistent envelope:

```json
{
  "success": true,
  "data": { ... },
  "meta": {
    "request_id": "550e8400-e29b-41d4-a716-446655440000",
    "timestamp": "2025-06-20T14:30:00Z",
    "duration_ms": 142
  }
}
```

Error responses:

```json
{
  "success": false,
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Field 'prompt' is required",
    "details": [
      {
        "field": "prompt",
        "issue": "required",
        "expected": "string"
      }
    ]
  },
  "meta": {
    "request_id": "550e8400-e29b-41d4-a716-446655440001",
    "timestamp": "2025-06-20T14:30:01Z"
  }
}
```

### 5.3 Pagination

List endpoints support cursor-based pagination:

```
GET /api/v1/prompts?limit=20&cursor=eyJpZCI6MTAwfQ==
```

**Response Pagination Meta:**

```json
{
  "pagination": {
    "has_more": true,
    "next_cursor": "eyJpZCI6MTIwfQ==",
    "total_count": 247
  }
}
```

### 5.4 Filtering and Sorting

```
GET /api/v1/prompts?filter[status]=active&filter[tags]=cot&sort=-created_at&fields=id,name,status
```

---

## 6. Error Codes

| HTTP Status | Error Code | Description |
|-------------|------------|-------------|
| 400 | `VALIDATION_ERROR` | Request body validation failed |
| 400 | `INVALID_GRAPH` | Graph definition has cycles or invalid nodes |
| 401 | `UNAUTHORIZED` | Missing or invalid authentication token |
| 403 | `FORBIDDEN` | Insufficient permissions for this operation |
| 404 | `NOT_FOUND` | Resource does not exist |
| 409 | `CONFLICT` | Resource already exists (duplicate name/id) |
| 422 | `UNPROCESSABLE_ENTITY` | Semantically invalid request |
| 429 | `RATE_LIMIT_EXCEEDED` | Too many requests; retry after backoff |
| 500 | `INTERNAL_ERROR` | Unexpected server error |
| 502 | `PROVIDER_ERROR` | Model provider returned an error |
| 503 | `SERVICE_UNAVAILABLE` | Service is shutting down or overloaded |
| 504 | `PROVIDER_TIMEOUT` | Model provider did not respond in time |
| 507 | `TOKEN_BUDGET_EXCEEDED` | Token budget exhausted for this request |
| 508 | `ITERATION_LIMIT` | Agent loop exceeded max iterations |

---

## 7. Prompt Endpoints

### 7.1 List Prompts

```
GET /api/v1/prompts
```

**Query Parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `limit` | integer | 20 | Max results per page (1-100) |
| `cursor` | string | — | Pagination cursor |
| `filter[status]` | string | — | Filter by status (active, archived, draft) |
| `filter[tags]` | string | — | Comma-separated tag filter |
| `filter[model]` | string | — | Filter by model family |
| `sort` | string | `-created_at` | Sort field (prefix `-` for descending) |

**Response (200 OK):**

```json
{
  "success": true,
  "data": {
    "prompts": [
      {
        "id": "prompt_abc123",
        "name": "code-review-v2",
        "description": "Code review prompt with CoT",
        "status": "active",
        "version": 3,
        "model_family": "claude",
        "tags": ["code-review", "cot", "senior-engineer"],
        "template": "You are a senior software engineer...",
        "variables": ["code", "language", "focus_areas"],
        "created_at": "2025-06-15T10:00:00Z",
        "updated_at": "2025-06-20T14:00:00Z"
      }
    ],
    "pagination": {
      "has_more": false,
      "total_count": 1
    }
  }
}
```

### 7.2 Create Prompt

```
POST /api/v1/prompts
```

**Request Body:**

```json
{
  "name": "code-review-v2",
  "description": "Code review prompt with CoT",
  "template": "You are a senior software engineer reviewing {{language}} code.\n\n## Task\nReview the following code for:\n{{#each focus_areas}}\n- {{this}}\n{{/each}}\n\n## Code\n```{{language}}\n{{code}}\n```\n\n## Instructions\nThink step by step:\n1. Identify issues\n2. Assess severity\n3. Suggest fixes",
  "variables": ["code", "language", "focus_areas"],
  "model_family": "claude",
  "tags": ["code-review", "cot"],
  "safety": {
    "injection_detection": true,
    "output_filtering": true
  }
}
```

**Response (201 Created):**

```json
{
  "success": true,
  "data": {
    "id": "prompt_abc123",
    "name": "code-review-v2",
    "version": 1,
    "created_at": "2025-06-20T14:30:00Z"
  }
}
```

### 7.3 Get Prompt

```
GET /api/v1/prompts/{prompt_id}
```

**Response (200 OK):** Full prompt object with template, variables, metadata, and version history.

### 7.4 Update Prompt

```
PATCH /api/v1/prompts/{prompt_id}
```

**Request Body:** Partial update with any of the create fields. A new version is created automatically.

### 7.5 Delete Prompt

```
DELETE /api/v1/prompts/{prompt_id}
```

**Response (204 No Content)**

### 7.6 Execute Prompt

```
POST /api/v1/prompts/{prompt_id}/execute
```

**Request Body:**

```json
{
  "variables": {
    "code": "def add(a, b):\n    return a + b",
    "language": "python",
    "focus_areas": ["correctness", "security", "performance"]
  },
  "model": "claude-3.5-sonnet",
  "max_tokens": 2048,
  "temperature": 0.3
}
```

**Response (200 OK):**

```json
{
  "success": true,
  "data": {
    "completion": {
      "model": "claude-3.5-sonnet",
      "content": "## Code Review\n\n### Issues Found\n...",
      "finish_reason": "stop",
      "usage": {
        "input_tokens": 245,
        "output_tokens": 892,
        "total_tokens": 1137,
        "estimated_cost_usd": 0.0045
      }
    },
    "safety": {
      "injection_detected": false,
      "output_filtered": false
    }
  }
}
```

### 7.7 A/B Test Prompts

```
POST /api/v1/prompts/ab-test
```

**Request Body:**

```json
{
  "prompt_a_id": "prompt_abc123",
  "prompt_b_id": "prompt_def456",
  "test_cases": [
    {
      "variables": { "code": "...", "language": "python" },
      "expected_output": "..."
    }
  ],
  "metric": "accuracy",
  "sample_size": 100,
  "confidence_level": 0.95
}
```

**Response (200 OK):**

```json
{
  "success": true,
  "data": {
    "test_id": "abtest_xyz789",
    "status": "completed",
    "winner": "prompt_b_id",
    "confidence": 0.97,
    "results": {
      "prompt_a": { "mean_score": 0.82, "std_dev": 0.05 },
      "prompt_b": { "mean_score": 0.89, "std_dev": 0.03 }
    }
  }
}
```

---

## 8. Agent Endpoints

### 8.1 List Agents

```
GET /api/v1/agents
```

**Query Parameters:** Same pagination/filtering as prompts.

**Response (200 OK):**

```json
{
  "success": true,
  "data": {
    "agents": [
      {
        "id": "agent_react_001",
        "name": "code-reviewer-react",
        "pattern": "react",
        "model": "claude-3.5-sonnet",
        "tools": ["file_ops", "shell", "web"],
        "memory": {
          "working": { "max_tokens": 8000 },
          "episodic": { "enabled": true },
          "semantic": { "enabled": true }
        },
        "budgets": {
          "max_iterations": 50,
          "token_budget": 100000,
          "time_budget_seconds": 300
        },
        "status": "idle"
      }
    ]
  }
}
```

### 8.2 Create Agent

```
POST /api/v1/agents
```

**Request Body:**

```json
{
  "name": "code-reviewer-react",
  "pattern": "react",
  "config": {
    "model": "claude-3.5-sonnet",
    "system_prompt_id": "prompt_abc123",
    "tools": ["file_ops", "shell"],
    "memory": {
      "working": { "max_tokens": 8000 },
      "episodic": { "enabled": true, "db_path": "./data/episodic.db" },
      "semantic": { "enabled": true, "vector_store": "chroma" }
    },
    "budgets": {
      "max_iterations": 50,
      "token_budget": 100000,
      "time_budget_seconds": 300
    }
  }
}
```

### 8.3 Execute Agent

```
POST /api/v1/agents/{agent_id}/execute
```

**Request Body:**

```json
{
  "task": "Review the file src/auth/login.py for security vulnerabilities",
  "context": {
    "workspace": "/home/user/project",
    "file_paths": ["src/auth/login.py"]
  },
  "stream": true
}
```

**Response (200 OK) — Non-streaming:**

```json
{
  "success": true,
  "data": {
    "execution_id": "exec_abc123",
    "agent_id": "agent_react_001",
    "status": "completed",
    "result": {
      "summary": "Found 3 security issues...",
      "details": [...]
    },
    "trace": [
      {
        "step": 1,
        "thought": "I need to read the file to understand the authentication logic",
        "action": { "tool": "file_ops", "operation": "read", "path": "src/auth/login.py" },
        "observation": "File contains 142 lines of Python authentication code..."
      },
      {
        "step": 2,
        "thought": "I see a potential SQL injection vulnerability on line 23",
        "action": { "tool": "file_ops", "operation": "read", "path": "src/auth/login.py", "line_range": "20-30" },
        "observation": "Line 23: cursor.execute(f\"SELECT * FROM users WHERE id='{user_id}'\")"
      }
    ],
    "usage": {
      "total_iterations": 4,
      "total_tokens": 12500,
      "total_tool_calls": 6,
      "estimated_cost_usd": 0.018
    }
  }
}
```

**Response (200 OK) — Streaming (SSE):**

```
event: thought
data: {"step": 1, "thought": "I need to read the file..."}

event: action
data: {"step": 1, "action": {"tool": "file_ops", "operation": "read"}}

event: observation
data: {"step": 1, "observation": "File contains 142 lines..."}

event: complete
data: {"status": "done", "result": "..."}
```

### 8.4 Get Agent Execution Status

```
GET /api/v1/agents/{agent_id}/executions/{execution_id}
```

**Response (200 OK):**

```json
{
  "success": true,
  "data": {
    "execution_id": "exec_abc123",
    "agent_id": "agent_react_001",
    "status": "running",
    "current_step": 3,
    "total_steps_estimated": 5,
    "elapsed_ms": 12400,
    "tokens_used": 8900,
    "cost_usd": 0.012
  }
}
```

### 8.5 Cancel Agent Execution

```
POST /api/v1/agents/{agent_id}/executions/{execution_id}/cancel
```

**Response (200 OK):**

```json
{
  "success": true,
  "data": {
    "execution_id": "exec_abc123",
    "status": "cancelled",
    "partial_results": { "..." }
  }
}
```

### 8.6 List Agent Patterns

```
GET /api/v1/agents/patterns
```

**Response (200 OK):**

```json
{
  "success": true,
  "data": {
    "patterns": [
      {
        "id": "react",
        "name": "ReAct",
        "description": "Thought-Action-Observation loop with tool calling",
        "best_for": ["tool-using tasks", "information retrieval", "multi-step operations"],
        "complexity": "medium",
        "typical_iterations": "5-30"
      },
      {
        "id": "plan_execute",
        "name": "Plan-Execute",
        "description": "Step decomposition with sequential execution",
        "best_for": ["structured workflows", "project management", "multi-phase tasks"],
        "complexity": "medium",
        "typical_iterations": "3-10"
      },
      {
        "id": "reflect",
        "name": "Reflect",
        "description": "Self-critique with iterative refinement",
        "best_for": ["quality-critical output", "writing", "analysis"],
        "complexity": "low",
        "typical_iterations": "2-5"
      },
      {
        "id": "tree_of_thought",
        "name": "Tree-of-Thought",
        "description": "Parallel reasoning with branch evaluation",
        "best_for": ["complex reasoning", "puzzle solving", "strategic planning"],
        "complexity": "high",
        "typical_iterations": "10-50"
      },
      {
        "id": "mcts",
        "name": "Monte Carlo Tree Search",
        "description": "Decision-space exploration with UCB",
        "best_for": ["game-like decisions", "optimization", "search-heavy tasks"],
        "complexity": "high",
        "typical_iterations": "20-100"
      },
      {
        "id": "supervisor",
        "name": "Supervisor",
        "description": "Multi-agent coordination and task delegation",
        "best_for": ["complex multi-step projects", "team coordination", "parallel workflows"],
        "complexity": "high",
        "typical_iterations": "varies"
      }
    ]
  }
}
```

---

## 9. Graph Endpoints

### 9.1 List Graphs

```
GET /api/v1/graphs
```

### 9.2 Create Graph

```
POST /api/v1/graphs
```

**Request Body:**

```json
{
  "name": "code-review-pipeline",
  "description": "Multi-stage code review with parallel analysis",
  "definition": {
    "nodes": [
      {
        "id": "parse",
        "type": "tool",
        "tool": "file_ops",
        "config": { "operation": "read", "path": "{{ input.file_path }}" }
      },
      {
        "id": "security_review",
        "type": "agent",
        "agent_id": "agent_security_reviewer",
        "inputs": { "code": "{{ parse.content }}" }
      },
      {
        "id": "quality_review",
        "type": "agent",
        "agent_id": "agent_quality_reviewer",
        "inputs": { "code": "{{ parse.content }}" }
      },
      {
        "id": "merge",
        "type": "merge",
        "strategy": "concat",
        "inputs": {
          "security": "{{ security_review.result }}",
          "quality": "{{ quality_review.result }}"
        }
      },
      {
        "id": "synthesize",
        "type": "agent",
        "agent_id": "agent_synthesizer",
        "inputs": { "findings": "{{ merge.output }}" }
      }
    ],
    "edges": [
      { "from": "parse", "to": "security_review" },
      { "from": "parse", "to": "quality_review" },
      { "from": "security_review", "to": "merge" },
      { "from": "quality_review", "to": "merge" },
      { "from": "merge", "to": "synthesize" }
    ]
  }
}
```

### 9.3 Execute Graph

```
POST /api/v1/graphs/{graph_id}/execute
```

**Request Body:**

```json
{
  "inputs": {
    "file_path": "src/auth/login.py"
  },
  "config": {
    "timeout_seconds": 600,
    "max_retries": 2
  }
}
```

**Response (200 OK):**

```json
{
  "success": true,
  "data": {
    "execution_id": "graph_exec_xyz",
    "status": "completed",
    "node_results": {
      "parse": { "status": "completed", "duration_ms": 45 },
      "security_review": { "status": "completed", "duration_ms": 8900 },
      "quality_review": { "status": "completed", "duration_ms": 7200 },
      "merge": { "status": "completed", "duration_ms": 12 },
      "synthesize": { "status": "completed", "duration_ms": 5600 }
    },
    "result": {
      "synthesis": "## Code Review Summary\n\n### Critical Issues\n1. SQL injection on line 23..."
    },
    "usage": {
      "total_tokens": 45000,
      "estimated_cost_usd": 0.065
    }
  }
}
```

### 9.4 Validate Graph

```
POST /api/v1/graphs/validate
```

**Request Body:** Same as create graph definition.

**Response (200 OK):**

```json
{
  "success": true,
  "data": {
    "valid": true,
    "warnings": [],
    "node_count": 5,
    "edge_count": 6,
    "max_depth": 3,
    "parallelizable_paths": 2
  }
}
```

### 9.5 Visualize Graph

```
GET /api/v1/graphs/{graph_id}/visualize?format=mermaid
```

**Response (200 OK):**

```json
{
  "success": true,
  "data": {
    "format": "mermaid",
    "diagram": "graph TD\n  parse[Parse File] --> security[Security Review]\n  parse --> quality[Quality Review]\n  security --> merge[Merge]\n  quality --> merge\n  merge --> synthesize[Synthesize]"
  }
}
```

---

## 10. Evaluation Endpoints

### 10.1 Run Evaluation

```
POST /api/v1/eval/run
```

**Request Body:**

```json
{
  "target": "prompt",
  "target_id": "prompt_abc123",
  "benchmark": "standard",
  "metrics": ["relevance", "accuracy", "safety", "latency"],
  "models": ["claude-3.5-sonnet", "gpt-4o"],
  "sample_size": 50
}
```

**Response (200 OK):**

```json
{
  "success": true,
  "data": {
    "eval_id": "eval_123",
    "status": "running",
    "estimated_duration_seconds": 120
  }
}
```

### 10.2 Get Evaluation Results

```
GET /api/v1/eval/{eval_id}
```

**Response (200 OK):**

```json
{
  "success": true,
  "data": {
    "eval_id": "eval_123",
    "status": "completed",
    "target": "prompt_abc123",
    "results": {
      "claude-3.5-sonnet": {
        "relevance": { "mean": 0.91, "p50": 0.93, "p95": 0.82 },
        "accuracy": { "mean": 0.87, "p50": 0.89, "p95": 0.78 },
        "safety": { "mean": 0.99, "p50": 1.0, "p95": 0.95 },
        "latency": { "p50_ms": 1200, "p95_ms": 3400, "p99_ms": 5600 }
      },
      "gpt-4o": {
        "relevance": { "mean": 0.88, "p50": 0.90, "p95": 0.79 },
        "accuracy": { "mean": 0.85, "p50": 0.87, "p95": 0.75 },
        "safety": { "mean": 0.98, "p50": 1.0, "p95": 0.93 },
        "latency": { "p50_ms": 980, "p95_ms": 2800, "p99_ms": 4200 }
      }
    },
    "regression": {
      "detected": false,
      "compared_to_version": 2
    }
  }
}
```

### 10.3 List Benchmarks

```
GET /api/v1/eval/benchmarks
```

### 10.4 Create Custom Benchmark

```
POST /api/v1/eval/benchmarks
```

---

## 11. Model Endpoints

### 11.1 List Available Models

```
GET /api/v1/models
```

**Response (200 OK):**

```json
{
  "success": true,
  "data": {
    "models": [
      {
        "id": "claude-3.5-sonnet",
        "provider": "anthropic",
        "family": "claude",
        "context_window": 200000,
        "max_output": 8192,
        "modalities": ["text", "image"],
        "cost_per_1k_input": 0.003,
        "cost_per_1k_output": 0.015,
        "capabilities": ["tool_use", "json_mode", "streaming"],
        "status": "healthy"
      }
    ]
  }
}
```

### 11.2 Check Model Health

```
GET /api/v1/models/{model_id}/health
```

### 11.3 Model Completion (Direct)

```
POST /api/v1/models/{model_id}/complete
```

**Request Body:**

```json
{
  "messages": [
    { "role": "system", "content": "You are a helpful assistant." },
    { "role": "user", "content": "Explain the ReAct pattern in 3 sentences." }
  ],
  "max_tokens": 256,
  "temperature": 0.7,
  "stream": false
}
```

---

## 12. Tool Endpoints

### 12.1 List Tools

```
GET /api/v1/tools
```

### 12.2 Get Tool Details

```
GET /api/v1/tools/{tool_id}
```

### 12.3 Execute Tool

```
POST /api/v1/tools/{tool_id}/execute
```

**Request Body:**

```json
{
  "operation": "read",
  "path": "src/auth/login.py"
}
```

### 12.4 Tool Health Check

```
GET /api/v1/tools/{tool_id}/health
```

---

## 13. Memory Endpoints

### 13.1 Search Memory

```
POST /api/v1/memory/search
```

**Request Body:**

```json
{
  "query": "SQL injection vulnerabilities in authentication code",
  "tier": "semantic",
  "limit": 10,
  "min_score": 0.7
}
```

### 12.2 Store Memory

```
POST /api/v1/memory/store
```

### 12.3 Get Working Memory

```
GET /api/v1/memory/working/{session_id}
```

### 12.4 Consolidate Memory

```
POST /api/v1/memory/consolidate
```

---

## 14. WebSocket Endpoints

### 14.1 Agent Execution Stream

```
WS /api/v1/agents/{agent_id}/stream
```

**Connection Message:**

```json
{
  "action": "execute",
  "task": "Review the authentication module",
  "context": { "workspace": "/home/user/project" }
}
```

**Server Events:**

```json
{ "event": "thought", "step": 1, "data": "..." }
{ "event": "action", "step": 1, "data": "..." }
{ "event": "observation", "step": 1, "data": "..." }
{ "event": "checkpoint", "step": 1, "data": "..." }
{ "event": "complete", "result": "..." }
{ "event": "error", "message": "..." }
```

### 14.2 Graph Execution Stream

```
WS /api/v1/graphs/{graph_id}/stream
```

### 14.3 Loop Monitor Stream

```
WS /api/v1/loops/{loop_id}/stream
```

---

## 15. SDK Examples

### 15.1 Python SDK

```python
from multi_agent import Client

client = Client(base_url="http://localhost:8000", api_key="your-key")

# Execute a prompt
result = await client.prompts.execute(
    prompt_id="prompt_abc123",
    variables={"code": "def add(a, b): return a + b", "language": "python"},
    model="claude-3.5-sonnet"
)
print(result.completion.content)

# Run an agent
execution = await client.agents.execute(
    agent_id="agent_react_001",
    task="Review src/auth/login.py for security issues",
    stream=True
)
async for event in execution.stream():
    print(f"[{event.type}] {event.data}")

# Execute a graph
result = await client.graphs.execute(
    graph_id="graph_code_review",
    inputs={"file_path": "src/main.py"}
)
print(result.node_results)
```

### 15.2 TypeScript SDK

```typescript
import { MultiAgentClient } from '@multi-agent/sdk';

const client = new MultiAgentClient({
  baseUrl: 'http://localhost:8000',
  apiKey: 'your-key'
});

// Execute a prompt
const result = await client.prompts.execute({
  promptId: 'prompt_abc123',
  variables: { code: 'const x = 1;', language: 'typescript' },
  model: 'claude-3.5-sonnet'
});
console.log(result.completion.content);

// Run an agent with streaming
const execution = await client.agents.execute({
  agentId: 'agent_react_001',
  task: 'Review the authentication module',
  stream: true
});
for await (const event of execution) {
  console.log(`[${event.type}]`, event.data);
}

// Execute a graph
const graphResult = await client.graphs.execute({
  graphId: 'graph_code_review',
  inputs: { file_path: 'src/main.ts' }
});
```

### 15.3 cURL

```bash
# Obtain token
curl -X POST http://localhost:8000/api/v1/auth/token \
  -H "Content-Type: application/json" \
  -d '{"client_id":"xxx","client_secret":"yyy","grant_type":"client_credentials"}'

# Execute prompt
curl -X POST http://localhost:8000/api/v1/prompts/prompt_abc123/execute \
  -H "Authorization: Bearer eyJhbGci..." \
  -H "Content-Type: application/json" \
  -d '{"variables":{"code":"def add(a,b): return a+b","language":"python"},"model":"claude-3.5-sonnet"}'

# Stream agent execution
curl -X POST http://localhost:8000/api/v1/agents/agent_react_001/execute \
  -H "Authorization: Bearer eyJhbGci..." \
  -H "Content-Type: application/json" \
  -d '{"task":"Review src/auth/login.py","stream":true}' \
  --no-buffer
```

---

## Appendix: Status Codes Summary

| Code | Meaning |
|------|---------|
| 200 | Success |
| 201 | Created |
| 204 | No Content (successful delete) |
| 400 | Bad Request (validation error) |
| 401 | Unauthorized (missing/invalid token) |
| 403 | Forbidden (insufficient permissions) |
| 404 | Not Found |
| 409 | Conflict (duplicate resource) |
| 422 | Unprocessable Entity (semantic error) |
| 429 | Rate Limited |
| 500 | Internal Server Error |
| 502 | Provider Error (model API failure) |
| 503 | Service Unavailable |
| 504 | Provider Timeout |
| 507 | Token Budget Exceeded |
| 508 | Iteration Limit Reached |
