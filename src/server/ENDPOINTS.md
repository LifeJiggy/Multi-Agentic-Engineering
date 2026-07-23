# Endpoint Reference

## Endpoint Map

```mermaid
mindmap
  root((API))
    Auth
      POST /auth/token
      POST /auth/refresh
      DELETE /auth/revoke
    Prompts
      GET /prompts
      POST /prompts
      GET /prompts/{id}
      PUT /prompts/{id}
      DELETE /prompts/{id}
      POST /prompts/{id}/execute
    Graphs
      GET /graphs
      POST /graphs
      GET /graphs/{id}
      PUT /graphs/{id}
      DELETE /graphs/{id}
      POST /graphs/{id}/execute
      GET /graphs/{id}/status
    Agents
      GET /agents
      POST /agents
      GET /agents/{id}
      PUT /agents/{id}
      DELETE /agents/{id}
      POST /agents/{id}/execute
    Health
      GET /health
      GET /health/ready
      GET /health/live
      GET /metrics
    WebSocket
      WS /ws
      WS /ws/graph/{id}
      WS /ws/agent/{id}
```

## Prompts

### POST /v1/prompts - Create Prompt

**Request:**

```json
{
  "title": "Summarize article",
  "template": "Summarize the following: {{content}}",
  "variables": {
    "content": "Article text here"
  },
  "metadata": {
    "tags": ["summary", "nlp"],
    "version": "1.0"
  }
}
```

**Response (201):**

```json
{
  "status": "success",
  "data": {
    "id": "prompt_abc123",
    "title": "Summarize article",
    "template": "Summarize the following: {{content}}",
    "variables": {
      "content": "Article text here"
    },
    "metadata": {
      "tags": ["summary", "nlp"],
      "version": "1.0"
    },
    "created_at": "2026-07-21T10:00:00Z",
    "updated_at": "2026-07-21T10:00:00Z"
  }
}
```

### GET /v1/prompts - List Prompts

**Query Parameters:**

| Param | Type | Default | Description |
|-------|------|---------|-------------|
| `limit` | int | 20 | Results per page (max 100) |
| `cursor` | string | null | Pagination cursor |
| `tag` | string | null | Filter by tag |
| `search` | string | null | Full-text search |

**Response (200):**

```json
{
  "status": "success",
  "data": [
    {
      "id": "prompt_abc123",
      "title": "Summarize article",
      "created_at": "2026-07-21T10:00:00Z"
    }
  ],
  "pagination": {
    "limit": 20,
    "next_cursor": "eyJpZCI6MjB9",
    "has_more": true,
    "total": 45
  }
}
```

### POST /v1/prompts/{id}/execute - Execute Prompt

**Request:**

```json
{
  "variables": {
    "content": "New article content"
  },
  "options": {
    "model": "gpt-4",
    "temperature": 0.7,
    "max_tokens": 1000,
    "stream": false
  }
}
```

**Response (200):**

```json
{
  "status": "success",
  "data": {
    "execution_id": "exec_xyz789",
    "prompt_id": "prompt_abc123",
    "result": "This article discusses...",
    "usage": {
      "prompt_tokens": 150,
      "completion_tokens": 200,
      "total_tokens": 350
    },
    "model": "gpt-4",
    "latency_ms": 1250
  }
}
```

## Graphs

### POST /v1/graphs - Create Graph

**Request:**

```json
{
  "name": "Research Pipeline",
  "nodes": [
    {
      "id": "node_1",
      "type": "prompt",
      "data": {
        "prompt_id": "prompt_abc123"
      }
    },
    {
      "id": "node_2",
      "type": "transform",
      "data": {
        "transform": "summarize"
      }
    }
  ],
  "edges": [
    {
      "source": "node_1",
      "target": "node_2",
      "label": "output"
    }
  ]
}
```

**Response (201):**

```json
{
  "status": "success",
  "data": {
    "id": "graph_def456",
    "name": "Research Pipeline",
    "nodes": [...],
    "edges": [...],
    "status": "created",
    "created_at": "2026-07-21T10:00:00Z"
  }
}
```

### POST /v1/graphs/{id}/execute - Execute Graph

**Request:**

```json
{
  "inputs": {
    "node_1": {
      "content": "Input data for node 1"
    }
  },
  "options": {
    "model": "gpt-4",
    "timeout": 300
  }
}
```

**Response (202):**

```json
{
  "status": "accepted",
  "data": {
    "execution_id": "graph_exec_001",
    "graph_id": "graph_def456",
    "status": "running",
    "ws_url": "/ws/graph/graph_exec_001"
  }
}
```

### GET /v1/graphs/{id}/status - Graph Execution Status

**Response (200):**

```json
{
  "status": "success",
  "data": {
    "execution_id": "graph_exec_001",
    "graph_id": "graph_def456",
    "status": "completed",
    "progress": 100,
    "nodes_executed": 2,
    "total_nodes": 2,
    "results": {
      "node_1": {
        "status": "completed",
        "output": "..."
      },
      "node_2": {
        "status": "completed",
        "output": "Summary..."
      }
    },
    "started_at": "2026-07-21T10:00:00Z",
    "completed_at": "2026-07-21T10:02:30Z"
  }
}
```

## Agents

### POST /v1/agents - Create Agent

**Request:**

```json
{
  "name": "Research Agent",
  "type": "autonomous",
  "config": {
    "model": "gpt-4",
    "tools": ["web_search", "file_read", "calculator"],
    "system_prompt": "You are a research assistant...",
    "max_iterations": 10
  }
}
```

### POST /v1/agents/{id}/execute - Execute Agent

**Request:**

```json
{
  "task": "Research the latest advances in quantum computing",
  "context": {
    "domain": "physics",
    "depth": "detailed"
  },
  "stream": true
}
```

## Health Checks

### GET /v1/health - Full Health Check

```json
{
  "status": "healthy",
  "version": "1.0.0",
  "uptime_seconds": 86400,
  "checks": {
    "database": "ok",
    "redis": "ok",
    "queue": "ok",
    "external_apis": "ok"
  },
  "metrics": {
    "requests_per_minute": 45,
    "active_websockets": 12,
    "pending_tasks": 3
  }
}
```

### GET /v1/health/ready - Readiness Probe

**Response (200):** `{"status": "ready"}`
**Response (503):** `{"status": "not ready", "reason": "database unreachable"}`

### GET /v1/health/live - Liveness Probe

**Response (200):** `{"status": "alive"}`

## Status Codes

| Code | Meaning |
|------|---------|
| 200 | Success |
| 201 | Created |
| 202 | Accepted (async operation started) |
| 204 | No Content (delete successful) |
| 400 | Bad Request |
| 401 | Unauthorized (missing/invalid token) |
| 403 | Forbidden (insufficient permissions) |
| 404 | Not Found |
| 409 | Conflict (duplicate resource) |
| 422 | Validation Error |
| 429 | Rate Limited |
| 500 | Internal Server Error |
| 503 | Service Unavailable |

## Endpoint Flow Diagram

```mermaid
flowchart TD
    subgraph "Authentication"
        Token[POST /auth/token]
        Refresh[POST /auth/refresh]
        Revoke[DELETE /auth/revoke]
    end

    subgraph "Prompts CRUD"
        CreateP[POST /prompts]
        ListP[GET /prompts]
        GetP[GET /prompts/{id}]
        UpdateP[PUT /prompts/{id}]
        DeleteP[DELETE /prompts/{id}]
        ExecP[POST /prompts/{id}/execute]
    end

    subgraph "Graphs CRUD"
        CreateG[POST /graphs]
        ListG[GET /graphs]
        GetG[GET /graphs/{id}]
        UpdateG[PUT /graphs/{id}]
        DeleteG[DELETE /graphs/{id}]
        ExecG[POST /graphs/{id}/execute]
        StatusG[GET /graphs/{id}/status]
    end

    subgraph "Agents CRUD"
        CreateA[POST /agents]
        ListA[GET /agents]
        GetA[GET /agents/{id}]
        UpdateA[PUT /agents/{id}]
        DeleteA[DELETE /agents/{id}]
        ExecA[POST /agents/{id}/execute]
    end

    subgraph "Health"
        Health[GET /health]
        Ready[GET /health/ready]
        Live[GET /health/live]
        Metrics[GET /metrics]
    end

    Token --> Refresh
    CreateP --> ExecP
    CreateG --> ExecG
    ExecG --> StatusG
    CreateA --> ExecA
```

## WebSocket Endpoints

### WS /v1/ws - General Stream

Connection requires `token` query parameter. Supports subscribing to channels.

### WS /v1/ws/graph/{execution_id} - Graph Execution Stream

Streams real-time graph execution progress.

**Messages:**

```json
{
  "type": "graph_update",
  "data": {
    "execution_id": "graph_exec_001",
    "node_id": "node_1",
    "status": "completed",
    "progress": 50,
    "output_preview": "First 100 chars..."
  }
}
```

### WS /v1/ws/agent/{execution_id} - Agent Execution Stream

Streams agent reasoning and tool calls.

**Messages:**

```json
{
  "type": "agent_update",
  "data": {
    "execution_id": "agent_exec_001",
    "step": 3,
    "type": "tool_call",
    "tool": "web_search",
    "input": "quantum computing 2026",
    "output_preview": "Search results..."
  }
}
```
