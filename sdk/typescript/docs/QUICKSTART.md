# Quickstart Guide

## Installation

```bash
npm install @multi-agent/sdk
# or
yarn add @multi-agent/sdk
# or
pnpm add @multi-agent/sdk
```

## Basic Setup

```typescript
import { MultiAgentClient } from "@multi-agent/sdk";

const client = new MultiAgentClient({
  baseUrl: "http://localhost:8000",
  apiKey: "sk-your-api-key",
});
```

## First Steps Workflow

```mermaid
flowchart LR
    A[Create Client] --> B[Create Prompt]
    B --> C[Create Agent]
    C --> D[Execute Agent]
    D --> E[Get Results]
    E --> F[Cleanup]
```

## Step 1: Create a Prompt

```typescript
const prompt = await client.prompts.create({
  name: "code-reviewer",
  description: "Reviews code for bugs and improvements",
  template: "Review the following code and provide feedback:\n\n{{code}}",
  variables: ["code"],
  tags: ["review", "code-quality"],
});

console.log(`Created prompt: ${prompt.id}`);
```

## Step 2: Create an Agent

```typescript
const agent = await client.agents.create({
  name: "senior-reviewer",
  model: "gpt-4",
  systemPromptId: prompt.id,
  temperature: 0.3,
  maxTokens: 4096,
  tools: ["search-docs", "lint-check"],
});

console.log(`Created agent: ${agent.id}`);
```

## Step 3: Execute the Agent

```typescript
const result = await client.agents.execute({
  agentId: agent.id,
  inputs: {
    code: `function add(a, b) { return a + b; }`,
  },
});

console.log(`Status: ${result.status}`);
console.log(`Output: ${result.output}`);
console.log(`Tokens used: ${result.tokenUsage.totalTokens}`);
```

## Step 4: Stream Responses

```typescript
for await (const chunk of client.agents.executeStream({
  agentId: agent.id,
  inputs: { code: "function divide(a, b) { return a / b; }" },
})) {
  if (chunk.delta) {
    process.stdout.write(chunk.delta);
  }
  if (chunk.toolCall) {
    console.log(`\nTool called: ${chunk.toolCall.toolName}`);
  }
}
```

## Step 5: Use Memory

```typescript
// Store a fact
await client.memory.create({
  key: "api-conventions",
  content: "All API endpoints use REST conventions with /api/ prefix",
  scope: "global",
  type: "fact",
  tags: ["api", "conventions"],
});

// Search memory
const results = await client.memory.search({
  query: "API conventions",
  limit: 5,
});

for (const entry of results.items) {
  console.log(`${entry.key}: ${entry.content}`);
}
```

## Authentication Options

```mermaid
flowchart TD
    subgraph "Option 1: API Key"
        A1[apiKey: 'sk-...']
    end
    
    subgraph "Option 2: JWT Token"
        B1[accessToken: 'eyJ...']
        B2[refreshToken: 'refresh-...']
        B3[autoRefresh: true]
    end
    
    subgraph "Option 3: No Auth"
        C1[Local development]
    end
```

### API Key Authentication

```typescript
const client = new MultiAgentClient({
  baseUrl: "http://localhost:8000",
  apiKey: "sk-my-api-key",
});
```

### JWT Authentication with Auto-Refresh

```typescript
import { MultiAgentClient, JWTAuth } from "@multi-agent/sdk";

const auth = new JWTAuth({
  accessToken: "eyJhbGciOiJIUzI1NiIs...",
  refreshToken: "refresh-token-value",
  tokenEndpoint: "https://auth.example.com/token",
  autoRefresh: true,
});

const client = new MultiAgentClient({
  baseUrl: "http://localhost:8000",
  headers: await auth.getHeaders(),
});
```

### Environment-Based Configuration

```typescript
import { MultiAgentClient, loadConfig } from "@multi-agent/sdk";

// Reads from: MULTI_AGENT_BASE_URL, MULTI_AGENT_API_KEY, etc.
const config = loadConfig();
const client = new MultiAgentClient(config);
```

## Pagination

```typescript
import { Paginator } from "@multi-agent/sdk";

const paginator = new Paginator(
  (page, pageSize) => client.prompts.list({ page, pageSize }),
  { pageSize: 50 },
);

// Async iterator
for await (const prompt of paginator) {
  console.log(prompt.name);
}

// Collect all
const allPrompts = await paginator.all();
```

## Batch Operations

```typescript
import { BatchRunner } from "@multi-agent/sdk";

const runner = new BatchRunner(client, { maxConcurrency: 5 });

const results = await runner.run([
  { operation: "create", type: "prompt", data: { name: "p1", template: "Hi {{name}}" } },
  { operation: "create", type: "prompt", data: { name: "p2", template: "Hello {{name}}" } },
  { operation: "create", type: "agent", data: { name: "a1", model: "gpt-4" } },
]);

console.log(`${results.succeeded} succeeded, ${results.failed} failed`);
```

## Error Handling

```typescript
import {
  MultiAgentClient,
  MultiAgentError,
  RateLimitError,
  NotFoundError,
  ValidationError,
} from "@multi-agent/sdk";

try {
  await client.agents.execute({ agentId: "nonexistent", inputs: {} });
} catch (err) {
  if (err instanceof RateLimitError) {
    console.log(`Rate limited. Retry after ${err.retryAfter}ms`);
  } else if (err instanceof NotFoundError) {
    console.log(`Agent not found: ${err.resourceId}`);
  } else if (err instanceof ValidationError) {
    console.log(`Validation failed:`, err.fields);
  } else if (err instanceof MultiAgentError) {
    console.log(`SDK error [${err.code}]: ${err.message}`);
  }
}
```

## Webhook Setup

```typescript
import { WebhookManager } from "@multi-agent/sdk";

const webhooks = new WebhookManager(client);

// Register a webhook
const webhook = await webhooks.create({
  url: "https://myapp.com/webhooks/agent",
  events: ["agent.completed", "eval.completed"],
  secret: "whsec_my_secret",
});

// Verify incoming webhooks
const isValid = await webhooks.verifySignature(
  rawBody,
  signatureHeader,
  webhook.secret,
);
```

## Cleanup

```typescript
// Always destroy the client when done to prevent connection leaks
await client.destroy();
```

## Next Steps

- Read the [API Reference](./API_REFERENCE.md) for complete method signatures
- See [Examples](./EXAMPLES.md) for 20+ worked examples
- Check [Architecture](./ARCHITECTURE.md) for design details
