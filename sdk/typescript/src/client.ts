/**
 * Multi-Agent Engineering System API client.
 *
 * Typed client with namespaces covering all 20 modules:
 * prompts, agents, graphs, evals, memory, tasks, knowledge, rules,
 * skills, models, tools, loops, context, hooks, selfEvolution, storage,
 * tokenOptimization, server, utils.
 *
 * Provides automatic retries, streaming, comprehensive error handling,
 * and configurable authentication.
 *
 * @example
 * ```ts
 * import { MultiAgentClient } from "@multi-agent/sdk";
 *
 * const client = new MultiAgentClient({
 *   baseUrl: "http://localhost:8000",
 *   apiKey: "sk-...",
 * });
 *
 * const prompt = await client.prompts.create({
 *   name: "summarizer",
 *   template: "Summarize: {{text}}",
 * });
 *
 * await client.destroy();
 * ```
 */

import axios, { AxiosInstance, AxiosRequestConfig, AxiosResponse, AxiosError } from "axios";
import type {
  // Prompts
  Prompt, PromptCreate, PromptUpdate,
  // Agents
  AgentConfig, AgentCreate, AgentUpdate, ExecuteRequest, ExecuteResponse,
  // Graphs
  Graph, CreateGraphRequest, UpdateGraphRequest, GraphExecutionResult,
  // Evals
  EvalResult, CreateEvalRequest,
  // Memory
  MemoryEntry, MemoryCreate, MemoryUpdate, MemorySearch, MemorySearchResult,
  // Tasks
  Task, TaskCreate, TaskUpdate,
  // Knowledge
  KnowledgeSource, KnowledgeCreate, KnowledgeUpdate, KnowledgeQuery, KnowledgeQueryResult,
  // Rules
  Rule, RuleCreate, RuleUpdate,
  // Skills
  Skill, SkillCreate, SkillUpdate, SkillExecute, SkillExecuteResult,
  // Models
  Model, ModelCreate, ModelUpdate, ModelTest, ModelTestResult,
  // Tools
  Tool, ToolCreate, ToolUpdate, ToolExecuteInput, ToolExecuteResult,
  // Loops
  Loop, LoopCreate, LoopUpdate,
  // Context
  Context, ContextCreate, ContextUpdate, ContextAddMessage, ContextCompaction,
  // Hooks
  Hook, HookCreate, HookUpdate, HookExecution,
  // Self Evolution
  EvolutionProposal, EvolutionProposalCreate, EvolutionReview,
  // Storage
  StorageObject, StorageUpload,
  // Token Optimization
  TokenBudget, TokenUsageLog, OptimizationSuggestion,
  // Server
  ServerStatus, ServerConfig,
  // Core
  ListParams, PaginatedResponse, StreamChunk, ClientConfig,
} from "./types.js";
import { buildError, MultiAgentError, RateLimitError, InternalError, NetworkError } from "./errors.js";

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const DEFAULT_BASE_URL = "http://localhost:8000";
const DEFAULT_TIMEOUT = 30_000;
const DEFAULT_MAX_RETRIES = 3;
const DEFAULT_RETRY_BACKOFF = 500;
const MAX_RETRY_BACKOFF = 30_000;

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function paramsToQuery(params?: ListParams): Record<string, string> {
  if (!params) return {};
  const q: Record<string, string> = {};
  if (params.page !== undefined && params.page !== 1) q.page = String(params.page);
  if (params.pageSize !== undefined && params.pageSize !== 20) q.page_size = String(params.pageSize);
  if (params.sortBy) q.sort_by = params.sortBy;
  if (params.sortOrder) q.sort_order = params.sortOrder;
  if (params.search) q.search = params.search;
  if (params.tags?.length) q.tags = params.tags.join(",");
  return q;
}

function parsePaginated<T>(data: unknown, mapper: (item: unknown) => T): PaginatedResponse<T> {
  const obj = data as Record<string, unknown>;
  const itemsRaw = Array.isArray(obj.items) ? obj.items : (Array.isArray(data) ? data : []);
  const metaRaw = (obj.meta as Record<string, unknown>) ?? {};
  return {
    items: itemsRaw.map(mapper),
    meta: {
      total: (metaRaw.total as number) ?? itemsRaw.length,
      page: (metaRaw.page as number) ?? 1,
      pageSize: (metaRaw.page_size as number) ?? itemsRaw.length,
      totalPages: (metaRaw.total_pages as number) ?? 1,
    },
  };
}

// ---------------------------------------------------------------------------
// Namespace: Prompts
// ---------------------------------------------------------------------------

class PromptsNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async list(params?: ListParams): Promise<PaginatedResponse<Prompt>> {
    const client = await this.http();
    const response = await client.get("/api/prompts", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as Prompt);
  }

  async get(promptId: string): Promise<Prompt> {
    const client = await this.http();
    const response = await client.get(`/api/prompts/${promptId}`);
    return response.data as Prompt;
  }

  async create(payload: PromptCreate): Promise<Prompt> {
    const client = await this.http();
    const response = await client.post("/api/prompts", payload);
    return response.data as Prompt;
  }

  async update(promptId: string, payload: PromptUpdate): Promise<Prompt> {
    const client = await this.http();
    const response = await client.patch(`/api/prompts/${promptId}`, payload);
    return response.data as Prompt;
  }

  async delete(promptId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/prompts/${promptId}`);
  }

  async versions(promptId: string): Promise<Record<string, unknown>[]> {
    const client = await this.http();
    const response = await client.get(`/api/prompts/${promptId}/versions`);
    const data = response.data;
    return Array.isArray(data) ? data : ((data as Record<string, unknown>).items as Record<string, unknown>[]) ?? [];
  }

  async render(promptId: string, variables: Record<string, string>): Promise<string> {
    const client = await this.http();
    const response = await client.post(`/api/prompts/${promptId}/render`, { variables });
    return (response.data as { rendered: string }).rendered;
  }

  async clone(promptId: string, name?: string): Promise<Prompt> {
    const client = await this.http();
    const response = await client.post(`/api/prompts/${promptId}/clone`, { name });
    return response.data as Prompt;
  }
}

// ---------------------------------------------------------------------------
// Namespace: Agents
// ---------------------------------------------------------------------------

class AgentsNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async list(params?: ListParams): Promise<PaginatedResponse<AgentConfig>> {
    const client = await this.http();
    const response = await client.get("/api/agents", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as AgentConfig);
  }

  async get(agentId: string): Promise<AgentConfig> {
    const client = await this.http();
    const response = await client.get(`/api/agents/${agentId}`);
    return response.data as AgentConfig;
  }

  async create(payload: AgentCreate): Promise<AgentConfig> {
    const client = await this.http();
    const response = await client.post("/api/agents", payload);
    return response.data as AgentConfig;
  }

  async update(agentId: string, payload: AgentUpdate): Promise<AgentConfig> {
    const client = await this.http();
    const response = await client.patch(`/api/agents/${agentId}`, payload);
    return response.data as AgentConfig;
  }

  async delete(agentId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/agents/${agentId}`);
  }

  async execute(request: ExecuteRequest): Promise<ExecuteResponse> {
    const client = await this.http();
    const response = await client.post("/api/agents/execute", request);
    return response.data as ExecuteResponse;
  }

  async *executeStream(request: ExecuteRequest): AsyncGenerator<StreamChunk> {
    const client = await this.http();
    const response = await client.post("/api/agents/execute", { ...request, stream: true }, { responseType: "stream" });
    const stream = response.data as import("stream").Readable;
    let buffer = "";
    for await (const chunk of stream) {
      buffer += chunk.toString();
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      for (const line of lines) {
        if (!line.trim()) continue;
        try {
          const parsed = JSON.parse(line) as StreamChunk;
          yield parsed;
          if (parsed.finished) return;
        } catch { /* skip malformed */ }
      }
    }
    if (buffer.trim()) {
      try { yield JSON.parse(buffer) as StreamChunk; } catch { /* skip */ }
    }
  }

  async stop(executionId: string): Promise<void> {
    const client = await this.http();
    await client.post(`/api/agents/executions/${executionId}/stop`);
  }

  async getExecution(executionId: string): Promise<ExecuteResponse> {
    const client = await this.http();
    const response = await client.get(`/api/agents/executions/${executionId}`);
    return response.data as ExecuteResponse;
  }

  async listExecutions(agentId: string, params?: ListParams): Promise<PaginatedResponse<ExecuteResponse>> {
    const client = await this.http();
    const response = await client.get(`/api/agents/${agentId}/executions`, { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as ExecuteResponse);
  }
}

// ---------------------------------------------------------------------------
// Namespace: Graphs
// ---------------------------------------------------------------------------

class GraphsNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async list(params?: ListParams): Promise<PaginatedResponse<Graph>> {
    const client = await this.http();
    const response = await client.get("/api/graphs", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as Graph);
  }

  async get(graphId: string): Promise<Graph> {
    const client = await this.http();
    const response = await client.get(`/api/graphs/${graphId}`);
    return response.data as Graph;
  }

  async create(payload: CreateGraphRequest): Promise<Graph> {
    const client = await this.http();
    const response = await client.post("/api/graphs", payload);
    return response.data as Graph;
  }

  async update(graphId: string, payload: UpdateGraphRequest): Promise<Graph> {
    const client = await this.http();
    const response = await client.patch(`/api/graphs/${graphId}`, payload);
    return response.data as Graph;
  }

  async delete(graphId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/graphs/${graphId}`);
  }

  async execute(graphId: string, inputs?: Record<string, unknown>): Promise<GraphExecutionResult> {
    const client = await this.http();
    const response = await client.post(`/api/graphs/${graphId}/execute`, { inputs: inputs ?? {} });
    return response.data as GraphExecutionResult;
  }

  async getExecution(executionId: string): Promise<GraphExecutionResult> {
    const client = await this.http();
    const response = await client.get(`/api/graphs/executions/${executionId}`);
    return response.data as GraphExecutionResult;
  }

  async validate(graphId: string): Promise<{ valid: boolean; errors: string[] }> {
    const client = await this.http();
    const response = await client.post(`/api/graphs/${graphId}/validate`);
    return response.data as { valid: boolean; errors: string[] };
  }
}

// ---------------------------------------------------------------------------
// Namespace: Evals
// ---------------------------------------------------------------------------

class EvalsNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async list(params?: ListParams): Promise<PaginatedResponse<EvalResult>> {
    const client = await this.http();
    const response = await client.get("/api/evals", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as EvalResult);
  }

  async get(evalId: string): Promise<EvalResult> {
    const client = await this.http();
    const response = await client.get(`/api/evals/${evalId}`);
    return response.data as EvalResult;
  }

  async create(payload: CreateEvalRequest): Promise<EvalResult> {
    const client = await this.http();
    const response = await client.post("/api/evals", payload);
    return response.data as EvalResult;
  }

  async delete(evalId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/evals/${evalId}`);
  }

  async getReport(evalId: string): Promise<Record<string, unknown>> {
    const client = await this.http();
    const response = await client.get(`/api/evals/${evalId}/report`);
    return response.data as Record<string, unknown>;
  }

  async compare(evalIds: string[]): Promise<Record<string, unknown>> {
    const client = await this.http();
    const response = await client.post("/api/evals/compare", { evalIds });
    return response.data as Record<string, unknown>;
  }
}

// ---------------------------------------------------------------------------
// Namespace: Memory
// ---------------------------------------------------------------------------

class MemoryNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async list(params?: ListParams & { scope?: string; type?: string }): Promise<PaginatedResponse<MemoryEntry>> {
    const client = await this.http();
    const response = await client.get("/api/memory", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as MemoryEntry);
  }

  async get(memoryId: string): Promise<MemoryEntry> {
    const client = await this.http();
    const response = await client.get(`/api/memory/${memoryId}`);
    return response.data as MemoryEntry;
  }

  async create(payload: MemoryCreate): Promise<MemoryEntry> {
    const client = await this.http();
    const response = await client.post("/api/memory", payload);
    return response.data as MemoryEntry;
  }

  async update(memoryId: string, payload: MemoryUpdate): Promise<MemoryEntry> {
    const client = await this.http();
    const response = await client.patch(`/api/memory/${memoryId}`, payload);
    return response.data as MemoryEntry;
  }

  async delete(memoryId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/memory/${memoryId}`);
  }

  async search(params: MemorySearch): Promise<MemorySearchResult> {
    const client = await this.http();
    const response = await client.post("/api/memory/search", params);
    return response.data as MemorySearchResult;
  }

  async clear(scope?: string, scopeId?: string): Promise<void> {
    const client = await this.http();
    await client.post("/api/memory/clear", { scope, scopeId });
  }

  async export(scope?: string): Promise<MemoryEntry[]> {
    const client = await this.http();
    const response = await client.get("/api/memory/export", { params: scope ? { scope } : undefined });
    return response.data as MemoryEntry[];
  }

  async import(entries: MemoryCreate[]): Promise<{ imported: number }> {
    const client = await this.http();
    const response = await client.post("/api/memory/import", { entries });
    return response.data as { imported: number };
  }
}

// ---------------------------------------------------------------------------
// Namespace: Tasks
// ---------------------------------------------------------------------------

class TasksNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async list(params?: ListParams & { status?: string; priority?: string; assignedTo?: string }): Promise<PaginatedResponse<Task>> {
    const client = await this.http();
    const response = await client.get("/api/tasks", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as Task);
  }

  async get(taskId: string): Promise<Task> {
    const client = await this.http();
    const response = await client.get(`/api/tasks/${taskId}`);
    return response.data as Task;
  }

  async create(payload: TaskCreate): Promise<Task> {
    const client = await this.http();
    const response = await client.post("/api/tasks", payload);
    return response.data as Task;
  }

  async update(taskId: string, payload: TaskUpdate): Promise<Task> {
    const client = await this.http();
    const response = await client.patch(`/api/tasks/${taskId}`, payload);
    return response.data as Task;
  }

  async delete(taskId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/tasks/${taskId}`);
  }

  async getSubtasks(taskId: string): Promise<Task[]> {
    const client = await this.http();
    const response = await client.get(`/api/tasks/${taskId}/subtasks`);
    return response.data as Task[];
  }

  async getTimeline(taskId: string): Promise<Record<string, unknown>[]> {
    const client = await this.http();
    const response = await client.get(`/api/tasks/${taskId}/timeline`);
    return response.data as Record<string, unknown>[];
  }
}

// ---------------------------------------------------------------------------
// Namespace: Knowledge
// ---------------------------------------------------------------------------

class KnowledgeNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async list(params?: ListParams & { type?: string }): Promise<PaginatedResponse<KnowledgeSource>> {
    const client = await this.http();
    const response = await client.get("/api/knowledge", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as KnowledgeSource);
  }

  async get(sourceId: string): Promise<KnowledgeSource> {
    const client = await this.http();
    const response = await client.get(`/api/knowledge/${sourceId}`);
    return response.data as KnowledgeSource;
  }

  async create(payload: KnowledgeCreate): Promise<KnowledgeSource> {
    const client = await this.http();
    const response = await client.post("/api/knowledge", payload);
    return response.data as KnowledgeSource;
  }

  async update(sourceId: string, payload: KnowledgeUpdate): Promise<KnowledgeSource> {
    const client = await this.http();
    const response = await client.patch(`/api/knowledge/${sourceId}`, payload);
    return response.data as KnowledgeSource;
  }

  async delete(sourceId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/knowledge/${sourceId}`);
  }

  async query(params: KnowledgeQuery): Promise<KnowledgeQueryResult> {
    const client = await this.http();
    const response = await client.post("/api/knowledge/query", params);
    return response.data as KnowledgeQueryResult;
  }

  async reindex(sourceId: string): Promise<{ status: string }> {
    const client = await this.http();
    const response = await client.post(`/api/knowledge/${sourceId}/reindex`);
    return response.data as { status: string };
  }
}

// ---------------------------------------------------------------------------
// Namespace: Rules
// ---------------------------------------------------------------------------

class RulesNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async list(params?: ListParams & { type?: string; active?: boolean }): Promise<PaginatedResponse<Rule>> {
    const client = await this.http();
    const response = await client.get("/api/rules", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as Rule);
  }

  async get(ruleId: string): Promise<Rule> {
    const client = await this.http();
    const response = await client.get(`/api/rules/${ruleId}`);
    return response.data as Rule;
  }

  async create(payload: RuleCreate): Promise<Rule> {
    const client = await this.http();
    const response = await client.post("/api/rules", payload);
    return response.data as Rule;
  }

  async update(ruleId: string, payload: RuleUpdate): Promise<Rule> {
    const client = await this.http();
    const response = await client.patch(`/api/rules/${ruleId}`, payload);
    return response.data as Rule;
  }

  async delete(ruleId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/rules/${ruleId}`);
  }

  async toggle(ruleId: string): Promise<Rule> {
    const client = await this.http();
    const response = await client.post(`/api/rules/${ruleId}/toggle`);
    return response.data as Rule;
  }

  async reorder(ruleIds: string[]): Promise<void> {
    const client = await this.http();
    await client.post("/api/rules/reorder", { ruleIds });
  }
}

// ---------------------------------------------------------------------------
// Namespace: Skills
// ---------------------------------------------------------------------------

class SkillsNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async list(params?: ListParams & { status?: string }): Promise<PaginatedResponse<Skill>> {
    const client = await this.http();
    const response = await client.get("/api/skills", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as Skill);
  }

  async get(skillId: string): Promise<Skill> {
    const client = await this.http();
    const response = await client.get(`/api/skills/${skillId}`);
    return response.data as Skill;
  }

  async create(payload: SkillCreate): Promise<Skill> {
    const client = await this.http();
    const response = await client.post("/api/skills", payload);
    return response.data as Skill;
  }

  async update(skillId: string, payload: SkillUpdate): Promise<Skill> {
    const client = await this.http();
    const response = await client.patch(`/api/skills/${skillId}`, payload);
    return response.data as Skill;
  }

  async delete(skillId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/skills/${skillId}`);
  }

  async execute(skillId: string, input: SkillExecute): Promise<SkillExecuteResult> {
    const client = await this.http();
    const response = await client.post(`/api/skills/${skillId}/execute`, input);
    return response.data as SkillExecuteResult;
  }

  async install(source: string): Promise<Skill> {
    const client = await this.http();
    const response = await client.post("/api/skills/install", { source });
    return response.data as Skill;
  }

  async uninstall(skillId: string): Promise<void> {
    const client = await this.http();
    await client.post(`/api/skills/${skillId}/uninstall`);
  }
}

// ---------------------------------------------------------------------------
// Namespace: Models
// ---------------------------------------------------------------------------

class ModelsNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async list(params?: ListParams & { provider?: string; active?: boolean }): Promise<PaginatedResponse<Model>> {
    const client = await this.http();
    const response = await client.get("/api/models", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as Model);
  }

  async get(modelId: string): Promise<Model> {
    const client = await this.http();
    const response = await client.get(`/api/models/${modelId}`);
    return response.data as Model;
  }

  async create(payload: ModelCreate): Promise<Model> {
    const client = await this.http();
    const response = await client.post("/api/models", payload);
    return response.data as Model;
  }

  async update(modelId: string, payload: ModelUpdate): Promise<Model> {
    const client = await this.http();
    const response = await client.patch(`/api/models/${modelId}`, payload);
    return response.data as Model;
  }

  async delete(modelId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/models/${modelId}`);
  }

  async test(modelId: string, input: ModelTest): Promise<ModelTestResult> {
    const client = await this.http();
    const response = await client.post(`/api/models/${modelId}/test`, input);
    return response.data as ModelTestResult;
  }

  async getUsage(modelId: string, params?: { from?: string; to?: string }): Promise<TokenUsageLog[]> {
    const client = await this.http();
    const response = await client.get(`/api/models/${modelId}/usage`, { params });
    return response.data as TokenUsageLog[];
  }
}

// ---------------------------------------------------------------------------
// Namespace: Tools
// ---------------------------------------------------------------------------

class ToolsNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async list(params?: ListParams & { type?: string; active?: boolean }): Promise<PaginatedResponse<Tool>> {
    const client = await this.http();
    const response = await client.get("/api/tools", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as Tool);
  }

  async get(toolId: string): Promise<Tool> {
    const client = await this.http();
    const response = await client.get(`/api/tools/${toolId}`);
    return response.data as Tool;
  }

  async create(payload: ToolCreate): Promise<Tool> {
    const client = await this.http();
    const response = await client.post("/api/tools", payload);
    return response.data as Tool;
  }

  async update(toolId: string, payload: ToolUpdate): Promise<Tool> {
    const client = await this.http();
    const response = await client.patch(`/api/tools/${toolId}`, payload);
    return response.data as Tool;
  }

  async delete(toolId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/tools/${toolId}`);
  }

  async execute(toolId: string, input: ToolExecuteInput): Promise<ToolExecuteResult> {
    const client = await this.http();
    const response = await client.post(`/api/tools/${toolId}/execute`, input);
    return response.data as ToolExecuteResult;
  }

  async test(toolId: string): Promise<{ ok: boolean; error?: string }> {
    const client = await this.http();
    const response = await client.post(`/api/tools/${toolId}/test`);
    return response.data as { ok: boolean; error?: string };
  }
}

// ---------------------------------------------------------------------------
// Namespace: Loops
// ---------------------------------------------------------------------------

class LoopsNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async list(params?: ListParams & { status?: string }): Promise<PaginatedResponse<Loop>> {
    const client = await this.http();
    const response = await client.get("/api/loops", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as Loop);
  }

  async get(loopId: string): Promise<Loop> {
    const client = await this.http();
    const response = await client.get(`/api/loops/${loopId}`);
    return response.data as Loop;
  }

  async create(payload: LoopCreate): Promise<Loop> {
    const client = await this.http();
    const response = await client.post("/api/loops", payload);
    return response.data as Loop;
  }

  async update(loopId: string, payload: LoopUpdate): Promise<Loop> {
    const client = await this.http();
    const response = await client.patch(`/api/loops/${loopId}`, payload);
    return response.data as Loop;
  }

  async delete(loopId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/loops/${loopId}`);
  }

  async start(loopId: string, context?: Record<string, unknown>): Promise<Loop> {
    const client = await this.http();
    const response = await client.post(`/api/loops/${loopId}/start`, { context });
    return response.data as Loop;
  }

  async pause(loopId: string): Promise<Loop> {
    const client = await this.http();
    const response = await client.post(`/api/loops/${loopId}/pause`);
    return response.data as Loop;
  }

  async stop(loopId: string): Promise<Loop> {
    const client = await this.http();
    const response = await client.post(`/api/loops/${loopId}/stop`);
    return response.data as Loop;
  }
}

// ---------------------------------------------------------------------------
// Namespace: Context
// ---------------------------------------------------------------------------

class ContextNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async list(params?: ListParams): Promise<PaginatedResponse<Context>> {
    const client = await this.http();
    const response = await client.get("/api/context", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as Context);
  }

  async get(contextId: string): Promise<Context> {
    const client = await this.http();
    const response = await client.get(`/api/context/${contextId}`);
    return response.data as Context;
  }

  async create(payload: ContextCreate): Promise<Context> {
    const client = await this.http();
    const response = await client.post("/api/context", payload);
    return response.data as Context;
  }

  async update(contextId: string, payload: ContextUpdate): Promise<Context> {
    const client = await this.http();
    const response = await client.patch(`/api/context/${contextId}`, payload);
    return response.data as Context;
  }

  async delete(contextId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/context/${contextId}`);
  }

  async addMessage(contextId: string, message: ContextAddMessage): Promise<Context> {
    const client = await this.http();
    const response = await client.post(`/api/context/${contextId}/messages`, message);
    return response.data as Context;
  }

  async compact(contextId: string, strategy: ContextCompaction): Promise<Context> {
    const client = await this.http();
    const response = await client.post(`/api/context/${contextId}/compact`, strategy);
    return response.data as Context;
  }

  async getTokenCount(contextId: string): Promise<{ tokenCount: number }> {
    const client = await this.http();
    const response = await client.get(`/api/context/${contextId}/tokens`);
    return response.data as { tokenCount: number };
  }
}

// ---------------------------------------------------------------------------
// Namespace: Hooks
// ---------------------------------------------------------------------------

class HooksNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async list(params?: ListParams & { event?: string; active?: boolean }): Promise<PaginatedResponse<Hook>> {
    const client = await this.http();
    const response = await client.get("/api/hooks", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as Hook);
  }

  async get(hookId: string): Promise<Hook> {
    const client = await this.http();
    const response = await client.get(`/api/hooks/${hookId}`);
    return response.data as Hook;
  }

  async create(payload: HookCreate): Promise<Hook> {
    const client = await this.http();
    const response = await client.post("/api/hooks", payload);
    return response.data as Hook;
  }

  async update(hookId: string, payload: HookUpdate): Promise<Hook> {
    const client = await this.http();
    const response = await client.patch(`/api/hooks/${hookId}`, payload);
    return response.data as Hook;
  }

  async delete(hookId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/hooks/${hookId}`);
  }

  async toggle(hookId: string): Promise<Hook> {
    const client = await this.http();
    const response = await client.post(`/api/hooks/${hookId}/toggle`);
    return response.data as Hook;
  }

  async executions(hookId: string, params?: ListParams): Promise<PaginatedResponse<HookExecution>> {
    const client = await this.http();
    const response = await client.get(`/api/hooks/${hookId}/executions`, { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as HookExecution);
  }

  async test(hookId: string, input: Record<string, unknown>): Promise<HookExecution> {
    const client = await this.http();
    const response = await client.post(`/api/hooks/${hookId}/test`, { input });
    return response.data as HookExecution;
  }
}

// ---------------------------------------------------------------------------
// Namespace: Self Evolution
// ---------------------------------------------------------------------------

class SelfEvolutionNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async list(params?: ListParams & { status?: string; action?: string }): Promise<PaginatedResponse<EvolutionProposal>> {
    const client = await this.http();
    const response = await client.get("/api/self-evolution", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as EvolutionProposal);
  }

  async get(proposalId: string): Promise<EvolutionProposal> {
    const client = await this.http();
    const response = await client.get(`/api/self-evolution/${proposalId}`);
    return response.data as EvolutionProposal;
  }

  async propose(payload: EvolutionProposalCreate): Promise<EvolutionProposal> {
    const client = await this.http();
    const response = await client.post("/api/self-evolution", payload);
    return response.data as EvolutionProposal;
  }

  async review(proposalId: string, review: EvolutionReview): Promise<EvolutionProposal> {
    const client = await this.http();
    const response = await client.post(`/api/self-evolution/${proposalId}/review`, review);
    return response.data as EvolutionProposal;
  }

  async apply(proposalId: string): Promise<EvolutionProposal> {
    const client = await this.http();
    const response = await client.post(`/api/self-evolution/${proposalId}/apply`);
    return response.data as EvolutionProposal;
  }

  async revert(proposalId: string): Promise<EvolutionProposal> {
    const client = await this.http();
    const response = await client.post(`/api/self-evolution/${proposalId}/revert`);
    return response.data as EvolutionProposal;
  }

  async history(targetType: string, targetId: string): Promise<EvolutionProposal[]> {
    const client = await this.http();
    const response = await client.get(`/api/self-evolution/history`, { params: { target_type: targetType, target_id: targetId } });
    return response.data as EvolutionProposal[];
  }
}

// ---------------------------------------------------------------------------
// Namespace: Storage
// ---------------------------------------------------------------------------

class StorageNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async list(params?: ListParams): Promise<PaginatedResponse<StorageObject>> {
    const client = await this.http();
    const response = await client.get("/api/storage", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as StorageObject);
  }

  async get(objectId: string): Promise<StorageObject> {
    const client = await this.http();
    const response = await client.get(`/api/storage/${objectId}`);
    return response.data as StorageObject;
  }

  async upload(payload: StorageUpload, data: Buffer | Uint8Array | string): Promise<StorageObject> {
    const client = await this.http();
    const response = await client.post("/api/storage", data, {
      headers: { "Content-Type": payload.contentType, "X-Storage-Key": payload.key, ...payload.metadata ? { "X-Storage-Metadata": JSON.stringify(payload.metadata) } : {} },
    });
    return response.data as StorageObject;
  }

  async delete(objectId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/storage/${objectId}`);
  }

  async getUrl(objectId: string, opts?: { expiresIn?: number }): Promise<{ url: string; expiresAt?: string }> {
    const client = await this.http();
    const response = await client.post(`/api/storage/${objectId}/url`, opts);
    return response.data as { url: string; expiresAt?: string };
  }
}

// ---------------------------------------------------------------------------
// Namespace: Token Optimization
// ---------------------------------------------------------------------------

class TokenOptimizationNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async listBudgets(params?: ListParams): Promise<PaginatedResponse<TokenBudget>> {
    const client = await this.http();
    const response = await client.get("/api/token-optimization/budgets", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as TokenBudget);
  }

  async getBudget(budgetId: string): Promise<TokenBudget> {
    const client = await this.http();
    const response = await client.get(`/api/token-optimization/budgets/${budgetId}`);
    return response.data as TokenBudget;
  }

  async createBudget(payload: Omit<TokenBudget, "id" | "usedTokens" | "createdAt" | "updatedAt">): Promise<TokenBudget> {
    const client = await this.http();
    const response = await client.post("/api/token-optimization/budgets", payload);
    return response.data as TokenBudget;
  }

  async deleteBudget(budgetId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/token-optimization/budgets/${budgetId}`);
  }

  async getUsageLogs(params?: { agentId?: string; modelId?: string; from?: string; to?: string }): Promise<TokenUsageLog[]> {
    const client = await this.http();
    const response = await client.get("/api/token-optimization/usage", { params });
    return response.data as TokenUsageLog[];
  }

  async getSuggestions(): Promise<OptimizationSuggestion[]> {
    const client = await this.http();
    const response = await client.get("/api/token-optimization/suggestions");
    return response.data as OptimizationSuggestion[];
  }

  async applySuggestion(suggestionId: string): Promise<OptimizationSuggestion> {
    const client = await this.http();
    const response = await client.post(`/api/token-optimization/suggestions/${suggestionId}/apply`);
    return response.data as OptimizationSuggestion;
  }

  async getSummary(period?: string): Promise<Record<string, unknown>> {
    const client = await this.http();
    const response = await client.get("/api/token-optimization/summary", { params: period ? { period } : undefined });
    return response.data as Record<string, unknown>;
  }
}

// ---------------------------------------------------------------------------
// Namespace: Server
// ---------------------------------------------------------------------------

class ServerNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  async status(): Promise<ServerStatus> {
    const client = await this.http();
    const response = await client.get("/api/server/status");
    return response.data as ServerStatus;
  }

  async config(): Promise<ServerConfig> {
    const client = await this.http();
    const response = await client.get("/api/server/config");
    return response.data as ServerConfig;
  }

  async updateConfig(payload: Partial<ServerConfig>): Promise<ServerConfig> {
    const client = await this.http();
    const response = await client.patch("/api/server/config", payload);
    return response.data as ServerConfig;
  }

  async health(): Promise<{ status: string; latencyMs: number }> {
    const client = await this.http();
    const response = await client.get("/api/server/health");
    return response.data as { status: string; latencyMs: number };
  }

  async metrics(): Promise<Record<string, unknown>> {
    const client = await this.http();
    const response = await client.get("/api/server/metrics");
    return response.data as Record<string, unknown>;
  }

  async logs(params?: { level?: string; limit?: number }): Promise<Record<string, unknown>[]> {
    const client = await this.http();
    const response = await client.get("/api/server/logs", { params });
    return response.data as Record<string, unknown>[];
  }

  async restart(): Promise<{ status: string }> {
    const client = await this.http();
    const response = await client.post("/api/server/restart");
    return response.data as { status: string };
  }
}

// ---------------------------------------------------------------------------
// Main client
// ---------------------------------------------------------------------------

/**
 * Multi-Agent Engineering System API client.
 *
 * Provides typed access to all 20 API modules through dedicated namespaces.
 * Supports automatic retries, streaming, and comprehensive error handling.
 *
 * @example
 * ```ts
 * const client = new MultiAgentClient({
 *   baseUrl: "http://localhost:8000",
 *   apiKey: "sk-my-key",
 * });
 *
 * // List prompts
 * const prompts = await client.prompts.list();
 *
 * // Execute an agent
 * const result = await client.agents.execute({
 *   agentId: "agent-001",
 *   inputs: { query: "Hello" },
 * });
 *
 * await client.destroy();
 * ```
 */
export class MultiAgentClient {
  private readonly config: Required<Pick<ClientConfig, "baseUrl" | "timeout" | "maxRetries" | "retryBackoff">> & Pick<ClientConfig, "apiKey" | "headers">;
  private axiosInstance: AxiosInstance | null = null;

  public readonly prompts: PromptsNamespace;
  public readonly agents: AgentsNamespace;
  public readonly graphs: GraphsNamespace;
  public readonly evals: EvalsNamespace;
  public readonly memory: MemoryNamespace;
  public readonly tasks: TasksNamespace;
  public readonly knowledge: KnowledgeNamespace;
  public readonly rules: RulesNamespace;
  public readonly skills: SkillsNamespace;
  public readonly models: ModelsNamespace;
  public readonly tools: ToolsNamespace;
  public readonly loops: LoopsNamespace;
  public readonly context: ContextNamespace;
  public readonly hooks: HooksNamespace;
  public readonly selfEvolution: SelfEvolutionNamespace;
  public readonly storage: StorageNamespace;
  public readonly tokenOptimization: TokenOptimizationNamespace;
  public readonly server: ServerNamespace;

  constructor(config: ClientConfig) {
    this.config = {
      baseUrl: config.baseUrl.replace(/\/$/, ""),
      apiKey: config.apiKey,
      timeout: config.timeout ?? DEFAULT_TIMEOUT,
      maxRetries: config.maxRetries ?? DEFAULT_MAX_RETRIES,
      retryBackoff: config.retryBackoff ?? DEFAULT_RETRY_BACKOFF,
      headers: config.headers,
    };

    const httpFactory = () => this.getHttpClient();
    this.prompts = new PromptsNamespace(httpFactory);
    this.agents = new AgentsNamespace(httpFactory);
    this.graphs = new GraphsNamespace(httpFactory);
    this.evals = new EvalsNamespace(httpFactory);
    this.memory = new MemoryNamespace(httpFactory);
    this.tasks = new TasksNamespace(httpFactory);
    this.knowledge = new KnowledgeNamespace(httpFactory);
    this.rules = new RulesNamespace(httpFactory);
    this.skills = new SkillsNamespace(httpFactory);
    this.models = new ModelsNamespace(httpFactory);
    this.tools = new ToolsNamespace(httpFactory);
    this.loops = new LoopsNamespace(httpFactory);
    this.context = new ContextNamespace(httpFactory);
    this.hooks = new HooksNamespace(httpFactory);
    this.selfEvolution = new SelfEvolutionNamespace(httpFactory);
    this.storage = new StorageNamespace(httpFactory);
    this.tokenOptimization = new TokenOptimizationNamespace(httpFactory);
    this.server = new ServerNamespace(httpFactory);
  }

  private getHttpClient(): AxiosInstance {
    if (!this.axiosInstance) {
      const headers: Record<string, string> = {
        Accept: "application/json",
        "Content-Type": "application/json",
        "User-Agent": "multi-agent-sdk-typescript/0.2.0",
      };
      if (this.config.apiKey) {
        headers.Authorization = `Bearer ${this.config.apiKey}`;
      }
      if (this.config.headers) {
        Object.assign(headers, this.config.headers);
      }

      this.axiosInstance = axios.create({
        baseURL: this.config.baseUrl,
        timeout: this.config.timeout,
        headers,
      });

      this.axiosInstance.interceptors.response.use(
        (response) => response,
        async (error: AxiosError) => {
          throw this.handleError(error);
        },
      );
    }
    return this.axiosInstance;
  }

  private handleError(error: AxiosError): MultiAgentError {
    if (!error.response) {
      return new NetworkError(`Request failed: ${error.message}`, { cause: error as unknown as Error });
    }
    const { status, data, headers } = error.response;
    const headerMap: Record<string, string> = {};
    if (headers) {
      for (const [key, value] of Object.entries(headers)) {
        if (typeof value === "string") headerMap[key] = value;
      }
    }
    return buildError(status ?? 0, data, headerMap);
  }

  /**
   * Make an HTTP request with automatic retries for transient errors.
   */
  async request<T = unknown>(
    method: "GET" | "POST" | "PATCH" | "DELETE" | "PUT",
    path: string,
    config?: AxiosRequestConfig,
  ): Promise<T> {
    const client = await this.getHttpClient();
    let lastError: MultiAgentError | null = null;

    for (let attempt = 0; attempt <= this.config.maxRetries; attempt++) {
      try {
        const response: AxiosResponse<T> = await client.request({ method, url: path, ...config });
        return response.data;
      } catch (error) {
        if (error instanceof MultiAgentError) {
          lastError = error;
          if (error.retryable && attempt < this.config.maxRetries) {
            const retryAfter = error instanceof RateLimitError ? error.retryAfter : undefined;
            const delay = Math.min(retryAfter ?? this.config.retryBackoff * Math.pow(2, attempt), MAX_RETRY_BACKOFF);
            await new Promise((resolve) => setTimeout(resolve, delay));
            continue;
          }
          throw error;
        }
        lastError = new NetworkError(
          `Request failed: ${error instanceof Error ? error.message : String(error)}`,
          { cause: error instanceof Error ? error : undefined },
        );
        if (attempt < this.config.maxRetries) {
          const delay = Math.min(this.config.retryBackoff * Math.pow(2, attempt), MAX_RETRY_BACKOFF);
          await new Promise((resolve) => setTimeout(resolve, delay));
          continue;
        }
      }
    }

    throw lastError ?? new NetworkError("Request failed after all retries");
  }

  /**
   * Destroy the client and release resources.
   */
  async destroy(): Promise<void> {
    if (this.axiosInstance) {
      this.axiosInstance.interceptors.response.clear();
      this.axiosInstance = null;
    }
  }
}
