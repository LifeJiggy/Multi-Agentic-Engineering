# Migration Guide

Upgrade path from v0.1.x to v0.2.0 of the Multi-Agent Engineering System TypeScript SDK.

## Overview of Changes

```mermaid
flowchart TD
    subgraph "v0.1.x"
        A1[MultiAgentClient]
        A2[PromptsNamespace]
        A3[AgentsNamespace]
        A4[GraphsNamespace]
        A5[EvalsNamespace]
        A6[SDKError hierarchy in types.ts]
    end
    
    subgraph "v0.2.0"
        B1[MultiAgentClient]
        B2[18 Namespaces]
        B3[MultiAgentError hierarchy in errors.ts]
        B4[Auth Providers]
        B5[Config System]
        B6[BatchRunner]
        B7[StreamManager]
        B8[WebhookManager]
        B9[Paginator]
        B10[Utils]
    end
    
    A1 --> B1
    A2 --> B2
    A3 --> B2
    A4 --> B2
    A5 --> B2
    A6 --> B3
```

## Breaking Changes

### 1. Error Classes Moved to `errors.ts`

**v0.1.x:**
```typescript
import { SDKError, AuthenticationError, RateLimitError } from "@multi-agent/sdk";
```

**v0.2.0:**
```typescript
import { MultiAgentError, AuthenticationError, RateLimitError } from "@multi-agent/sdk";
```

The base class is now `MultiAgentError` (renamed from `SDKError`). All error classes are exported from `errors.ts` and re-exported from `index.ts`.

### 2. Error Class Hierarchy Expanded

**v0.1.x:**
```
SDKError
├── APIError
│   ├── AuthenticationError
│   ├── NotFoundError
│   ├── RateLimitError
│   ├── ValidationError
│   ├── ConflictError
│   └── InternalError
```

**v0.2.0:**
```
MultiAgentError
├── AuthenticationError
├── AuthorizationError
├── RateLimitError
├── ValidationError
├── NotFoundError
├── ConflictError
├── TimeoutError
├── CircuitBreakerError
├── NetworkError
├── ModelError
├── AgentError
├── ToolError
├── GraphError
├── EvalError
├── MemoryError
├── StorageError
├── HookError
├── SkillError
├── LoopError
├── ContextError
├── WebhookError
├── BatchError
└── InternalError
```

### 3. Error Properties Changed

**v0.1.x:**
```typescript
class SDKError {
  statusCode?: number;
  body?: unknown;
}
```

**v0.2.0:**
```typescript
class MultiAgentError {
  code: ErrorCode;       // NEW: structured error code
  statusCode?: number;
  body?: unknown;
  retryable: boolean;    // NEW: indicates if retry is safe
  timestamp: string;     // NEW: ISO timestamp
  metadata?: Record<string, unknown>;  // NEW: extra context
  toJSON(): Record<string, unknown>;   // NEW: serialization
}
```

### 4. Error Construction Changed

**v0.1.x:**
```typescript
throw new SDKError("message", { statusCode: 500, body: {...} });
```

**v0.2.0:**
```typescript
throw new MultiAgentError("message", {
  code: "INTERNAL",
  statusCode: 500,
  body: {...},
  retryable: true,
});
```

### 5. AgentCreate Type Added

The `agents.create()` method now requires an `AgentCreate` type instead of raw `AgentConfig`.

**v0.1.x:**
```typescript
await client.agents.create({
  id: "agent-001",  // ID was required
  name: "my-agent",
  status: "active",
  model: "gpt-4",
  // ... full AgentConfig required
});
```

**v0.2.0:**
```typescript
await client.agents.create({
  name: "my-agent",  // ID is auto-generated
  model: "gpt-4",
  // Only required fields needed
});
```

## New Features

### 14 New Namespaces

v0.2.0 adds 14 new namespaces beyond the original 4:

| Namespace | Module | Key Methods |
|-----------|--------|-------------|
| `memory` | memory | `create`, `search`, `export`, `import` |
| `tasks` | tasks | `create`, `getSubtasks`, `getTimeline` |
| `knowledge` | knowledge | `create`, `query`, `reindex` |
| `rules` | rules | `create`, `toggle`, `reorder` |
| `skills` | skills | `create`, `execute`, `install`, `uninstall` |
| `models` | models | `create`, `test`, `getUsage` |
| `tools` | tools | `create`, `execute`, `test` |
| `loops` | loops | `create`, `start`, `pause`, `stop` |
| `context` | context | `create`, `addMessage`, `compact` |
| `hooks` | hooks | `create`, `toggle`, `test` |
| `selfEvolution` | self_evolution | `propose`, `review`, `apply`, `revert` |
| `storage` | storage | `upload`, `getUrl` |
| `tokenOptimization` | token_optimization | `createBudget`, `getSuggestions` |
| `server` | server | `status`, `health`, `metrics` |

### New Utility Modules

| Module | Purpose | Key Exports |
|--------|---------|-------------|
| `auth` | Authentication | `APIKeyAuth`, `JWTAuth`, `NoAuth` |
| `config` | Configuration | `loadConfig`, `validateConfig`, `mergeConfig` |
| `pagination` | Pagination | `Paginator`, `CursorPaginator`, `autoPaginate` |
| `streaming` | Streaming | `StreamManager`, `parseNDJSONStream`, `collectStream` |
| `webhooks` | Webhooks | `WebhookManager`, `verifyWebhookSignature` |
| `batch` | Batch operations | `BatchRunner` |
| `utils` | Utilities | `sleep`, `retry`, `deepMerge`, `generateId`, etc. |

### Expanded Prompt Namespace

New methods added:

```typescript
// v0.2.0 only
await client.prompts.render(id, { variable: "value" });
await client.prompts.clone(id, "new-name");
```

### Expanded Agent Namespace

New methods added:

```typescript
// v0.2.0 only
await client.agents.listExecutions(agentId, { page: 1 });
```

### Expanded Graph Namespace

New methods added:

```typescript
// v0.2.0 only
const validation = await client.graphs.validate(graphId);
const execution = await client.graphs.getExecution(executionId);
```

## Migration Steps

### Step 1: Update Import Statements

```diff
- import { SDKError } from "@multi-agent/sdk";
+ import { MultiAgentError } from "@multi-agent/sdk";
```

### Step 2: Update Error Handling

```diff
  try {
    await client.agents.execute(request);
  } catch (err) {
-   if (err instanceof SDKError) {
-     console.log(err.statusCode, err.message);
+   if (err instanceof MultiAgentError) {
+     console.log(err.code, err.statusCode, err.message, err.retryable);
    }
  }
```

### Step 3: Update Agent Creation

```diff
  await client.agents.create({
-   id: "agent-001",
    name: "my-agent",
-   status: "active",
    model: "gpt-4",
    // Remove fields not in AgentCreate schema
  });
```

### Step 4: Update Error Construction (if extending SDK)

```diff
- throw new SDKError("Something failed", { statusCode: 500 });
+ throw new MultiAgentError("Something failed", {
+   code: "INTERNAL",
+   statusCode: 500,
+   retryable: true,
+ });
```

### Step 5: Adopt New Features (Optional)

```typescript
// Authentication
import { APIKeyAuth, JWTAuth } from "@multi-agent/sdk";
const auth = new APIKeyAuth("sk-my-key");

// Configuration
import { loadConfig } from "@multi-agent/sdk";
const config = loadConfig({ baseUrl: "https://api.example.com" });

// Pagination
import { Paginator } from "@multi-agent/sdk";
const paginator = new Paginator(fetcher, { pageSize: 50 });

// Batch operations
import { BatchRunner } from "@multi-agent/sdk";
const runner = new BatchRunner(client, { maxConcurrency: 5 });

// Streaming
import { StreamManager } from "@multi-agent/sdk";
const stream = new StreamManager(url, { method: "POST" });
```

## Type Changes Summary

| Type | v0.1.x | v0.2.0 | Change |
|------|--------|--------|--------|
| Base error class | `SDKError` | `MultiAgentError` | Renamed |
| Error code | — | `ErrorCode` | New field |
| Error retryable | — | `boolean` | New field |
| Error timestamp | — | `string` | New field |
| Agent creation | `AgentConfig` | `AgentCreate` | Simplified |
| Agent update | — | `AgentUpdate` | New type |
| Memory types | — | `MemoryEntry`, `MemoryCreate`, etc. | New module |
| Task types | — | `Task`, `TaskCreate`, `TaskUpdate` | New module |
| Knowledge types | — | `KnowledgeSource`, etc. | New module |
| Rule types | — | `Rule`, `RuleCreate`, `RuleUpdate` | New module |
| Skill types | — | `Skill`, `SkillCreate`, etc. | New module |
| Model types | — | `Model`, `ModelCreate`, etc. | New module |
| Tool types | — | `Tool`, `ToolCreate`, etc. | New module |
| Loop types | — | `Loop`, `LoopCreate`, `LoopUpdate` | New module |
| Context types | — | `Context`, `ContextCreate`, etc. | New module |
| Hook types | — | `Hook`, `HookCreate`, etc. | New module |
| Evolution types | — | `EvolutionProposal`, etc. | New module |
| Storage types | — | `StorageObject`, `StorageUpload` | New module |
| Token types | — | `TokenBudget`, `TokenUsageLog` | New module |
| Server types | — | `ServerStatus`, `ServerConfig` | New module |
| ClientConfig | Same | Same | No change |
