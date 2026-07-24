# Examples

Worked examples covering all 20 SDK modules with Mermaid sequence diagrams.

---

## 1. Prompt Management

```typescript
import { MultiAgentClient } from "@multi-agent/sdk";

const client = new MultiAgentClient({
  baseUrl: "http://localhost:8000",
  apiKey: "sk-...",
});

// Create a prompt
const prompt = await client.prompts.create({
  name: "summarizer",
  template: "Summarize the following in 3 bullet points:\n\n{{text}}",
  variables: ["text"],
  tags: ["summarization"],
});

// Render with variables
const rendered = await client.prompts.render(prompt.id, {
  text: "The Multi-Agent system enables autonomous task decomposition...",
});

// Version management
const versions = await client.prompts.versions(prompt.id);
console.log(`${versions.length} versions available`);

// Clone
const clone = await client.prompts.clone(prompt.id, "summarizer-v2");

await client.destroy();
```

---

## 2. Agent Execution

```mermaid
sequenceDiagram
    participant App
    participant Client
    participant API

    App->>Client: agents.execute({agentId, inputs})
    Client->>API: POST /api/agents/execute
    API-->>Client: ExecuteResponse
    Client-->>App: {status: "completed", output: "..."}
```

```typescript
// Synchronous execution
const result = await client.agents.execute({
  agentId: "agent-001",
  inputs: { query: "Explain quantum computing" },
  timeoutSeconds: 60,
});

console.log(result.output);
console.log(`Tokens: ${result.tokenUsage.totalTokens}`);

// Streaming execution
for await (const chunk of client.agents.executeStream({
  agentId: "agent-001",
  inputs: { query: "Write a haiku about TypeScript" },
})) {
  if (chunk.delta) process.stdout.write(chunk.delta);
  if (chunk.finished) console.log("\nDone!");
}
```

---

## 3. Agent Graphs

```mermaid
flowchart LR
    A[Research Agent] --> B[Analysis Agent]
    B --> C[Report Agent]
    B --> D[Fact-Check Agent]
    C --> E[Final Output]
    D --> E
```

```typescript
// Create a multi-agent graph
const graph = await client.graphs.create({
  name: "research-pipeline",
  nodes: [
    { nodeId: "research", agentId: "researcher-01" },
    { nodeId: "analysis", agentId: "analyst-01" },
    { nodeId: "report", agentId: "writer-01" },
  ],
  edges: [
    { sourceNode: "research", targetNode: "analysis" },
    { sourceNode: "analysis", targetNode: "report" },
  ],
  entryNodes: ["research"],
});

// Execute the graph
const graphResult = await client.graphs.execute(graph.id, {
  inputs: { topic: "TypeScript SDK patterns" },
});

for (const [nodeId, nodeResult] of Object.entries(graphResult.nodeResults)) {
  console.log(`${nodeId}: ${nodeResult.output?.slice(0, 100)}`);
}

// Validate graph structure
const validation = await client.graphs.validate(graph.id);
if (!validation.valid) {
  console.error("Graph errors:", validation.errors);
}
```

---

## 4. Evaluations

```typescript
// Create an evaluation
const evalResult = await client.evals.create({
  name: "accuracy-test-v2",
  agentId: "agent-001",
  testCases: 100,
  metrics: [
    { name: "accuracy", metricType: "exact_match", threshold: 0.9 },
    { name: "latency", metricType: "avg_duration_ms", threshold: 5000 },
  ],
});

console.log(`Evaluation ${evalResult.id}: ${evalResult.status}`);

// Compare evaluations
const comparison = await client.evals.compare(["eval-1", "eval-2", "eval-3"]);
console.log(comparison);
```

---

## 5. Memory System

```mermaid
sequenceDiagram
    participant App
    participant Memory
    participant VectorDB

    App->>Memory: create({key, content, scope})
    Memory->>VectorDB: Store + Embed
    VectorDB-->>Memory: Indexed
    Memory-->>App: MemoryEntry

    App->>Memory: search({query: "..."})
    Memory->>VectorDB: Semantic Search
    VectorDB-->>Memory: Results with scores
    Memory-->>App: MemorySearchResult
```

```typescript
// Store knowledge
await client.memory.create({
  key: "api-rate-limits",
  content: "Default rate limit: 100 req/min per API key. Burst: 500 req/min.",
  scope: "global",
  type: "fact",
  tags: ["api", "limits"],
});

// Semantic search
const results = await client.memory.search({
  query: "rate limiting",
  scope: "global",
  limit: 5,
  minScore: 0.7,
});

// Export and import
const allMemory = await client.memory.export("global");
await client.memory.import(allMemory.map(m => ({
  key: m.key,
  content: m.content,
  scope: m.scope,
  type: m.type,
})));
```

---

## 6. Tasks

```typescript
// Create a task
const task = await client.tasks.create({
  summary: "Implement OAuth2 flow",
  description: "Add OAuth2 authentication with refresh tokens",
  priority: "high",
  tags: ["auth", "backend"],
  estimatedMs: 14400000, // 4 hours
});

// Update task status
await client.tasks.update(task.id, {
  status: "in_progress",
  assignedTo: "developer-01",
});

// Get subtasks
const subtasks = await client.tasks.getSubtasks(task.id);
```

---

## 7. Knowledge Base

```typescript
// Add a document
const source = await client.knowledge.create({
  name: "API Documentation",
  type: "url",
  uri: "https://docs.example.com/api",
  tags: ["api", "docs"],
});

// Query knowledge
const results = await client.knowledge.query({
  query: "How do I authenticate?",
  sourceIds: [source.id],
  limit: 3,
});

for (const result of results.items) {
  console.log(`Score: ${result.score} - ${result.chunk.slice(0, 200)}`);
}
```

---

## 8. Rules

```typescript
// Create safety rules
await client.rules.create({
  name: "no-harmful-content",
  type: "safety",
  content: "Never generate content that could cause physical harm.",
  priority: 1000,
});

// Create format rules
await client.rules.create({
  name: "json-output",
  type: "format",
  content: "Always respond in valid JSON format.",
  priority: 500,
  scope: "agent:json-agent",
});

// Toggle rules
await client.rules.toggle("rule-123");

// Reorder by priority
await client.rules.reorder(["rule-1000", "rule-500", "rule-100"]);
```

---

## 9. Skills

```mermaid
sequenceDiagram
    participant App
    participant Skills
    participant Agent

    App->>Skills: get("code-review")
    Skills-->>App: Skill config

    App->>Skills: execute("code-review", {input: {code: "..."}})
    Skills->>Agent: Execute with skill instructions
    Agent-->>Skills: Result
    Skills-->>App: SkillExecuteResult
```

```typescript
// Install a skill
const skill = await client.skills.install("github:org/code-review-skill");

// Execute a skill
const result = await client.skills.execute(skill.id, {
  input: { code: "function add(a,b){return a+b}" },
  context: { language: "typescript" },
});

console.log(`Tools used: ${result.toolsUsed}`);
console.log(`Duration: ${result.durationMs}ms`);
```

---

## 10. Models

```typescript
// List available models
const models = await client.models.list({ provider: "openai", active: true });
for (const model of models.items) {
  console.log(`${model.name}: ${model.contextWindow} tokens, streaming: ${model.supportsStreaming}`);
}

// Test a model
const testResult = await client.models.test("model-001", {
  prompt: "Say hello in 5 words",
  maxTokens: 50,
  temperature: 0.5,
});

console.log(`Response: ${testResult.output}`);
console.log(`Latency: ${testResult.latencyMs}ms`);
```

---

## 11. Tools

```typescript
// Create a custom tool
const tool = await client.tools.create({
  name: "weather-api",
  description: "Get current weather for a location",
  type: "api",
  definition: {
    name: "get_weather",
    description: "Fetches current weather",
    parameters: {
      location: { type: "string", description: "City name" },
      units: { type: "string", enum: ["metric", "imperial"] },
    },
    required: ["location"],
  },
  endpoint: "https://api.weather.example.com/current",
});

// Test the tool
const test = await client.tools.test(tool.id);
console.log(`Tool healthy: ${test.ok}`);

// Execute the tool
const weather = await client.tools.execute(tool.id, {
  arguments: { location: "San Francisco", units: "metric" },
});
```

---

## 12. Loops

```typescript
// Create an iterative loop
const loop = await client.loops.create({
  name: "optimization-loop",
  config: {
    agentId: "optimizer-01",
    prompt: "Improve the following solution: {{current}}",
    maxIterations: 10,
    breakCondition: "score >= 0.95",
    delayMs: 1000,
  },
});

// Start the loop
const runningLoop = await client.loops.start(loop.id, {
  context: { current: "initial solution" },
});

// Monitor progress
const updated = await client.loops.get(runningLoop.id);
console.log(`Iteration ${updated.currentIteration}/${updated.maxIterations}`);

// Pause if needed
await client.loops.pause(loop.id);
```

---

## 13. Context Management

```typescript
// Create a conversation context
const ctx = await client.context.create({
  name: "support-chat",
  systemPrompt: "You are a helpful support agent.",
  maxTokens: 8192,
});

// Add messages
await client.context.addMessage(ctx.id, {
  role: "user",
  content: "How do I reset my password?",
});

await client.context.addMessage(ctx.id, {
  role: "assistant",
  content: "Go to Settings > Security > Reset Password.",
});

// Check token usage
const tokenCount = await client.context.getTokenCount(ctx.id);
console.log(`Tokens used: ${tokenCount.tokenCount}`);

// Compact when near limit
if (tokenCount.tokenCount > 7000) {
  const compacted = await client.context.compact(ctx.id, {
    strategy: "summarize",
    targetTokens: 4000,
    preserveSystem: true,
    preserveRecent: 3,
  });
  console.log(`Compacted to ${compacted.tokenCount} tokens`);
}
```

---

## 14. Hooks

```typescript
// Create a logging hook
const hook = await client.hooks.create({
  name: "execution-logger",
  event: "post_execution",
  priority: 10,
  script: `
    console.log("Execution completed:", context.executionId);
    console.log("Duration:", context.durationMs, "ms");
    console.log("Tokens:", context.tokenUsage.totalTokens);
  `,
});

// Test the hook
const testResult = await client.hooks.test(hook.id, {
  executionId: "test-123",
  durationMs: 1500,
  tokenUsage: { totalTokens: 500 },
});
```

---

## 15. Self Evolution

```mermaid
sequenceDiagram
    participant System
    participant Evolution
    participant Reviewer

    System->>Evolution: propose(changes)
    Evolution-->>System: Proposal created

    Reviewer->>Evolution: review(proposalId, {status: "approved"})
    Evolution-->>Reviewer: Approved

    Reviewer->>Evolution: apply(proposalId)
    Evolution-->>Reviewer: Changes applied
```

```typescript
// System proposes a change
const proposal = await client.selfEvolution.propose({
  action: "propose",
  targetType: "agent",
  targetId: "agent-001",
  description: "Increase temperature from 0.7 to 0.8 for more creative output",
  before: { temperature: 0.7 },
  after: { temperature: 0.8 },
  rationale: "Recent evals show output is too rigid",
  impact: "medium",
});

// Review and approve
await client.selfEvolution.review(proposal.id, {
  status: "approved",
  notes: "Makes sense for creative tasks",
});

// Apply the change
await client.selfEvolution.apply(proposal.id);

// View history
const history = await client.selfEvolution.history("agent", "agent-001");
```

---

## 16. Storage

```typescript
// Upload a file
const obj = await client.storage.upload(
  { key: "documents/report.pdf", contentType: "application/pdf" },
  fileBuffer,
);

// Get a signed URL
const { url, expiresAt } = await client.storage.getUrl(obj.id, {
  expiresIn: 3600,
});
console.log(`Download URL (expires ${expiresAt}): ${url}`);
```

---

## 17. Token Optimization

```typescript
// Create a budget
const budget = await client.tokenOptimization.createBudget({
  name: "team-monthly",
  maxTokens: 1_000_000,
  period: "monthly",
  active: true,
});

// Get optimization suggestions
const suggestions = await client.tokenOptimization.getSuggestions();
for (const s of suggestions) {
  console.log(`${s.type}: ${s.description} (save ~${s.estimatedSavingPercent}%)`);
}

// Apply a suggestion
await client.tokenOptimization.applySuggestion(suggestions[0].id);

// Get usage summary
const summary = await client.tokenOptimization.getSummary("monthly");
console.log(summary);
```

---

## 18. Server Management

```typescript
// Health check
const health = await client.server.health();
console.log(`Server: ${health.status} (${health.latencyMs}ms)`);

// Get status
const status = await client.server.status();
console.log(`Active agents: ${status.activeAgents}`);
console.log(`Memory: ${status.memoryUsage.used}/${status.memoryUsage.total}`);

// Update config
await client.server.updateConfig({
  maxConcurrentExecutions: 20,
  logLevel: "info",
});
```

---

## 19. Batch Operations

```mermaid
sequenceDiagram
    participant App
    participant Batch
    participant API

    App->>Batch: run(operations)
    loop For each batch
        Batch->>API: Execute (parallel, max 5)
        API-->>Batch: Result
        Batch->>App: onProgress(completed, total)
    end
    Batch-->>App: BatchResults
```

```typescript
const runner = new BatchRunner(client, {
  maxConcurrency: 5,
  continueOnError: true,
  onProgress: (completed, total, result) => {
    console.log(`[${completed}/${total}] ${result.operation.type}: ${result.success ? "OK" : "FAIL"}`);
  },
});

const results = await runner.run([
  { operation: "create", type: "prompt", data: { name: "p1", template: "Hello {{name}}" } },
  { operation: "create", type: "prompt", data: { name: "p2", template: "Hi {{name}}" } },
  { operation: "create", type: "agent", data: { name: "a1", model: "gpt-4" } },
  { operation: "create", type: "rule", data: { name: "r1", type: "safety", content: "Be safe", priority: 100 } },
]);

console.log(`\n${results.succeeded} succeeded, ${results.failed} failed in ${results.durationMs}ms`);
```

---

## 20. Pagination

```typescript
import { Paginator, CursorPaginator } from "@multi-agent/sdk";

// Offset-based pagination
const paginator = new Paginator(
  (page, pageSize) => client.prompts.list({ page, pageSize }),
  { pageSize: 50, maxItems: 200 },
);

const allPrompts = await paginator.all();

// With stats
const stats = await paginator.stats();
console.log(`Loaded ${stats.itemsLoaded} items in ${stats.pagesLoaded} pages (${stats.durationMs}ms)`);

// Cursor-based pagination
const cursor = new CursorPaginator(
  (nextCursor) => client.memory.list({ cursor: nextCursor, pageSize: 100 }),
  { pageSize: 100 },
);

for await (const entry of cursor) {
  console.log(entry.key);
}
```

---

## 21. Webhook Integration

```typescript
import { WebhookManager } from "@multi-agent/sdk";

const webhooks = new WebhookManager(client);

// Register
const wh = await webhooks.create({
  url: "https://myapp.com/webhooks",
  events: ["agent.completed", "eval.completed"],
  secret: "whsec_...",
  retryPolicy: { maxRetries: 3, backoffMs: 1000 },
});

// Test delivery
await webhooks.test(wh.id, "agent.completed");

// Check deliveries
const deliveries = await webhooks.deliveries(wh.id, { status: "failed" });
for (const d of deliveries) {
  console.log(`Delivery ${d.id}: ${d.status} (${d.attempts} attempts)`);
}
```

---

## 22. Error Handling Patterns

```typescript
import {
  MultiAgentClient,
  MultiAgentError,
  RateLimitError,
  NotFoundError,
  ValidationError,
  AuthenticationError,
  TimeoutError,
  CircuitBreakerError,
} from "@multi-agent/sdk";

try {
  await client.agents.execute({ agentId: "x", inputs: {} });
} catch (err) {
  if (err instanceof RateLimitError) {
    console.log(`Rate limited. Retry after ${err.retryAfter}ms`);
    console.log(`Limit: ${err.limit}, Remaining: ${err.remaining}`);
  } else if (err instanceof NotFoundError) {
    console.log(`Not found: ${err.resourceType} ${err.resourceId}`);
  } else if (err instanceof ValidationError) {
    for (const field of err.fields ?? []) {
      console.log(`Field ${field.field}: ${field.message}`);
    }
  } else if (err instanceof AuthenticationError) {
    console.log("Check your API key or JWT token");
  } else if (err instanceof TimeoutError) {
    console.log(`Request timed out after ${err.timeoutMs}ms`);
  } else if (err instanceof CircuitBreakerError) {
    console.log(`Circuit breaker ${err.state}. Reset at ${err.resetAt}`);
  } else if (err instanceof MultiAgentError) {
    console.log(`Error [${err.code}]: ${err.message}`);
    console.log(`Retryable: ${err.retryable}`);
  }
}
```
