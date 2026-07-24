# API Reference

## MultiAgentClient

The main entry point for the SDK. Provides typed access to all 20 API modules.

```mermaid
classDiagram
    class MultiAgentClient {
        +prompts: PromptsNamespace
        +agents: AgentsNamespace
        +graphs: GraphsNamespace
        +evals: EvalsNamespace
        +memory: MemoryNamespace
        +tasks: TasksNamespace
        +knowledge: KnowledgeNamespace
        +rules: RulesNamespace
        +skills: SkillsNamespace
        +models: ModelsNamespace
        +tools: ToolsNamespace
        +loops: LoopsNamespace
        +context: ContextNamespace
        +hooks: HooksNamespace
        +selfEvolution: SelfEvolutionNamespace
        +storage: StorageNamespace
        +tokenOptimization: TokenOptimizationNamespace
        +server: ServerNamespace
        +request~T~(method, path, config) Promise~T~
        +destroy() Promise~void~
    }
```

### Constructor

```typescript
new MultiAgentClient(config: ClientConfig)
```

**ClientConfig:**
| Property | Type | Default | Description |
|----------|------|---------|-------------|
| `baseUrl` | `string` | `http://localhost:8000` | API base URL |
| `apiKey` | `string?` | — | API key for Bearer auth |
| `timeout` | `number` | `30000` | Request timeout in ms |
| `maxRetries` | `number` | `3` | Maximum retry attempts |
| `retryBackoff` | `number` | `500` | Initial retry backoff in ms |
| `headers` | `Record<string, string>` | — | Custom headers |

---

## PromptsNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `list` | `(params?: ListParams) => Promise<PaginatedResponse<Prompt>>` | List prompts |
| `get` | `(id: string) => Promise<Prompt>` | Get prompt by ID |
| `create` | `(payload: PromptCreate) => Promise<Prompt>` | Create prompt |
| `update` | `(id: string, payload: PromptUpdate) => Promise<Prompt>` | Update prompt |
| `delete` | `(id: string) => Promise<void>` | Delete prompt |
| `versions` | `(id: string) => Promise<PromptVersion[]>` | List prompt versions |
| `render` | `(id: string, variables: Record<string, string>) => Promise<string>` | Render template |
| `clone` | `(id: string, name?: string) => Promise<Prompt>` | Clone prompt |

---

## AgentsNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `list` | `(params?: ListParams) => Promise<PaginatedResponse<AgentConfig>>` | List agents |
| `get` | `(id: string) => Promise<AgentConfig>` | Get agent by ID |
| `create` | `(payload: AgentCreate) => Promise<AgentConfig>` | Create agent |
| `update` | `(id: string, payload: AgentUpdate) => Promise<AgentConfig>` | Update agent |
| `delete` | `(id: string) => Promise<void>` | Delete agent |
| `execute` | `(request: ExecuteRequest) => Promise<ExecuteResponse>` | Execute agent sync |
| `executeStream` | `(request: ExecuteRequest) => AsyncGenerator<StreamChunk>` | Execute agent streaming |
| `stop` | `(executionId: string) => Promise<void>` | Cancel execution |
| `getExecution` | `(executionId: string) => Promise<ExecuteResponse>` | Get execution result |
| `listExecutions` | `(agentId: string, params?: ListParams) => Promise<PaginatedResponse<ExecuteResponse>>` | List agent executions |

---

## GraphsNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `list` | `(params?: ListParams) => Promise<PaginatedResponse<Graph>>` | List graphs |
| `get` | `(id: string) => Promise<Graph>` | Get graph by ID |
| `create` | `(payload: CreateGraphRequest) => Promise<Graph>` | Create graph |
| `update` | `(id: string, payload: UpdateGraphRequest) => Promise<Graph>` | Update graph |
| `delete` | `(id: string) => Promise<void>` | Delete graph |
| `execute` | `(id: string, inputs?: Record<string, unknown>) => Promise<GraphExecutionResult>` | Execute graph |
| `getExecution` | `(executionId: string) => Promise<GraphExecutionResult>` | Get graph execution |
| `validate` | `(id: string) => Promise<{ valid: boolean; errors: string[] }>` | Validate graph |

---

## EvalsNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `list` | `(params?: ListParams) => Promise<PaginatedResponse<EvalResult>>` | List evaluations |
| `get` | `(id: string) => Promise<EvalResult>` | Get evaluation |
| `create` | `(payload: CreateEvalRequest) => Promise<EvalResult>` | Create evaluation |
| `delete` | `(id: string) => Promise<void>` | Delete evaluation |
| `getReport` | `(id: string) => Promise<Record<string, unknown>>` | Get evaluation report |
| `compare` | `(evalIds: string[]) => Promise<Record<string, unknown>>` | Compare evaluations |

---

## MemoryNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `list` | `(params?) => Promise<PaginatedResponse<MemoryEntry>>` | List memories |
| `get` | `(id: string) => Promise<MemoryEntry>` | Get memory entry |
| `create` | `(payload: MemoryCreate) => Promise<MemoryEntry>` | Create memory |
| `update` | `(id: string, payload: MemoryUpdate) => Promise<MemoryEntry>` | Update memory |
| `delete` | `(id: string) => Promise<void>` | Delete memory |
| `search` | `(params: MemorySearch) => Promise<MemorySearchResult>` | Semantic search |
| `clear` | `(scope?, scopeId?) => Promise<void>` | Clear memories |
| `export` | `(scope?) => Promise<MemoryEntry[]>` | Export memories |
| `import` | `(entries: MemoryCreate[]) => Promise<{ imported: number }>` | Import memories |

---

## TasksNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `list` | `(params?) => Promise<PaginatedResponse<Task>>` | List tasks |
| `get` | `(id: string) => Promise<Task>` | Get task |
| `create` | `(payload: TaskCreate) => Promise<Task>` | Create task |
| `update` | `(id: string, payload: TaskUpdate) => Promise<Task>` | Update task |
| `delete` | `(id: string) => Promise<void>` | Delete task |
| `getSubtasks` | `(id: string) => Promise<Task[]>` | Get subtasks |
| `getTimeline` | `(id: string) => Promise<Record<string, unknown>[]>` | Get task timeline |

---

## KnowledgeNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `list` | `(params?) => Promise<PaginatedResponse<KnowledgeSource>>` | List knowledge sources |
| `get` | `(id: string) => Promise<KnowledgeSource>` | Get knowledge source |
| `create` | `(payload: KnowledgeCreate) => Promise<KnowledgeSource>` | Create knowledge source |
| `update` | `(id: string, payload: KnowledgeUpdate) => Promise<KnowledgeSource>` | Update knowledge source |
| `delete` | `(id: string) => Promise<void>` | Delete knowledge source |
| `query` | `(params: KnowledgeQuery) => Promise<KnowledgeQueryResult>` | Query knowledge |
| `reindex` | `(id: string) => Promise<{ status: string }>` | Reindex knowledge source |

---

## RulesNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `list` | `(params?) => Promise<PaginatedResponse<Rule>>` | List rules |
| `get` | `(id: string) => Promise<Rule>` | Get rule |
| `create` | `(payload: RuleCreate) => Promise<Rule>` | Create rule |
| `update` | `(id: string, payload: RuleUpdate) => Promise<Rule>` | Update rule |
| `delete` | `(id: string) => Promise<void>` | Delete rule |
| `toggle` | `(id: string) => Promise<Rule>` | Toggle rule active state |
| `reorder` | `(ruleIds: string[]) => Promise<void>` | Reorder rules |

---

## SkillsNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `list` | `(params?) => Promise<PaginatedResponse<Skill>>` | List skills |
| `get` | `(id: string) => Promise<Skill>` | Get skill |
| `create` | `(payload: SkillCreate) => Promise<Skill>` | Create skill |
| `update` | `(id: string, payload: SkillUpdate) => Promise<Skill>` | Update skill |
| `delete` | `(id: string) => Promise<void>` | Delete skill |
| `execute` | `(id: string, input: SkillExecute) => Promise<SkillExecuteResult>` | Execute skill |
| `install` | `(source: string) => Promise<Skill>` | Install skill from source |
| `uninstall` | `(id: string) => Promise<void>` | Uninstall skill |

---

## ModelsNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `list` | `(params?) => Promise<PaginatedResponse<Model>>` | List models |
| `get` | `(id: string) => Promise<Model>` | Get model |
| `create` | `(payload: ModelCreate) => Promise<Model>` | Register model |
| `update` | `(id: string, payload: ModelUpdate) => Promise<Model>` | Update model |
| `delete` | `(id: string) => Promise<void>` | Delete model |
| `test` | `(id: string, input: ModelTest) => Promise<ModelTestResult>` | Test model |
| `getUsage` | `(id: string, params?) => Promise<TokenUsageLog[]>` | Get model usage |

---

## ToolsNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `list` | `(params?) => Promise<PaginatedResponse<Tool>>` | List tools |
| `get` | `(id: string) => Promise<Tool>` | Get tool |
| `create` | `(payload: ToolCreate) => Promise<Tool>` | Create tool |
| `update` | `(id: string, payload: ToolUpdate) => Promise<Tool>` | Update tool |
| `delete` | `(id: string) => Promise<void>` | Delete tool |
| `execute` | `(id: string, input: ToolExecuteInput) => Promise<ToolExecuteResult>` | Execute tool |
| `test` | `(id: string) => Promise<{ ok: boolean; error?: string }>` | Test tool |

---

## LoopsNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `list` | `(params?) => Promise<PaginatedResponse<Loop>>` | List loops |
| `get` | `(id: string) => Promise<Loop>` | Get loop |
| `create` | `(payload: LoopCreate) => Promise<Loop>` | Create loop |
| `update` | `(id: string, payload: LoopUpdate) => Promise<Loop>` | Update loop |
| `delete` | `(id: string) => Promise<void>` | Delete loop |
| `start` | `(id: string, context?) => Promise<Loop>` | Start loop |
| `pause` | `(id: string) => Promise<Loop>` | Pause loop |
| `stop` | `(id: string) => Promise<Loop>` | Stop loop |

---

## ContextNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `list` | `(params?) => Promise<PaginatedResponse<Context>>` | List contexts |
| `get` | `(id: string) => Promise<Context>` | Get context |
| `create` | `(payload: ContextCreate) => Promise<Context>` | Create context |
| `update` | `(id: string, payload: ContextUpdate) => Promise<Context>` | Update context |
| `delete` | `(id: string) => Promise<void>` | Delete context |
| `addMessage` | `(id: string, message: ContextAddMessage) => Promise<Context>` | Add message |
| `compact` | `(id: string, strategy: ContextCompaction) => Promise<Context>` | Compact context |
| `getTokenCount` | `(id: string) => Promise<{ tokenCount: number }>` | Get token count |

---

## HooksNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `list` | `(params?) => Promise<PaginatedResponse<Hook>>` | List hooks |
| `get` | `(id: string) => Promise<Hook>` | Get hook |
| `create` | `(payload: HookCreate) => Promise<Hook>` | Create hook |
| `update` | `(id: string, payload: HookUpdate) => Promise<Hook>` | Update hook |
| `delete` | `(id: string) => Promise<void>` | Delete hook |
| `toggle` | `(id: string) => Promise<Hook>` | Toggle hook |
| `executions` | `(id: string, params?) => Promise<PaginatedResponse<HookExecution>>` | List executions |
| `test` | `(id: string, input) => Promise<HookExecution>` | Test hook |

---

## SelfEvolutionNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `list` | `(params?) => Promise<PaginatedResponse<EvolutionProposal>>` | List proposals |
| `get` | `(id: string) => Promise<EvolutionProposal>` | Get proposal |
| `propose` | `(payload: EvolutionProposalCreate) => Promise<EvolutionProposal>` | Create proposal |
| `review` | `(id: string, review: EvolutionReview) => Promise<EvolutionProposal>` | Review proposal |
| `apply` | `(id: string) => Promise<EvolutionProposal>` | Apply proposal |
| `revert` | `(id: string) => Promise<EvolutionProposal>` | Revert proposal |
| `history` | `(targetType: string, targetId: string) => Promise<EvolutionProposal[]>` | Get history |

---

## StorageNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `list` | `(params?) => Promise<PaginatedResponse<StorageObject>>` | List objects |
| `get` | `(id: string) => Promise<StorageObject>` | Get object |
| `upload` | `(payload: StorageUpload, data: Buffer) => Promise<StorageObject>` | Upload object |
| `delete` | `(id: string) => Promise<void>` | Delete object |
| `getUrl` | `(id: string, opts?) => Promise<{ url: string }>` | Get download URL |

---

## TokenOptimizationNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `listBudgets` | `(params?) => Promise<PaginatedResponse<TokenBudget>>` | List budgets |
| `getBudget` | `(id: string) => Promise<TokenBudget>` | Get budget |
| `createBudget` | `(payload) => Promise<TokenBudget>` | Create budget |
| `deleteBudget` | `(id: string) => Promise<void>` | Delete budget |
| `getUsageLogs` | `(params?) => Promise<TokenUsageLog[]>` | Get usage logs |
| `getSuggestions` | `() => Promise<OptimizationSuggestion[]>` | Get suggestions |
| `applySuggestion` | `(id: string) => Promise<OptimizationSuggestion>` | Apply suggestion |
| `getSummary` | `(period?) => Promise<Record<string, unknown>>` | Get usage summary |

---

## ServerNamespace

| Method | Signature | Description |
|--------|-----------|-------------|
| `status` | `() => Promise<ServerStatus>` | Get server status |
| `config` | `() => Promise<ServerConfig>` | Get server config |
| `updateConfig` | `(payload) => Promise<ServerConfig>` | Update server config |
| `health` | `() => Promise<{ status: string; latencyMs: number }>` | Health check |
| `metrics` | `() => Promise<Record<string, unknown>>` | Get metrics |
| `logs` | `(params?) => Promise<Record<string, unknown>[]>` | Get logs |
| `restart` | `() => Promise<{ status: string }>` | Restart server |

---

## Utility Classes

### Paginator

```typescript
const paginator = new Paginator(fetcher, { pageSize: 50, maxItems: 1000 });
for await (const item of paginator) { ... }
const all = await paginator.all();
const stats = await paginator.stats();
```

### CursorPaginator

```typescript
const cursor = new CursorPaginator(fetcher, { pageSize: 100 });
for await (const item of cursor) { ... }
```

### StreamManager

```typescript
const stream = new StreamManager(url, { method: "POST", body, maxReconnects: 3 });
for await (const event of stream) { ... }
stream.abort();
```

### BatchRunner

```typescript
const runner = new BatchRunner(client, { maxConcurrency: 5, continueOnError: true });
const results = await runner.run(operations);
```

### WebhookManager

```typescript
const webhooks = new WebhookManager(client);
const wh = await webhooks.create({ url, events: ["agent.completed"] });
const valid = await webhooks.verifySignature(body, sig, wh.secret);
```
