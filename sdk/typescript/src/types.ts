/**
 * Type definitions and Zod schemas for the Multi-Agent Engineering System API.
 *
 * Covers all 20 modules: core, memory, storage, token_optimization, hooks,
 * self_evolution, rules, knowledge, tasks, skills, models, prompts, agents,
 * loops, graphs, tools, context, eval, server, utils.
 *
 * All interfaces mirror the API's JSON schemas. Zod schemas are provided
 * for runtime validation and parsing of API responses.
 */

import { z } from "zod";

// ═══════════════════════════════════════════════════════════════════════════════
// Enums / Literal unions
// ═══════════════════════════════════════════════════════════════════════════════

export const messageRoleSchema = z.enum(["system", "user", "assistant", "tool"]);
export type MessageRole = z.infer<typeof messageRoleSchema>;

export const executionStatusSchema = z.enum(["pending", "running", "completed", "failed", "cancelled", "timed_out"]);
export type ExecutionStatus = z.infer<typeof executionStatusSchema>;

export const agentStatusSchema = z.enum(["active", "inactive", "draft"]);
export type AgentStatus = z.infer<typeof agentStatusSchema>;

export const graphStatusSchema = z.enum(["draft", "active", "archived"]);
export type GraphStatus = z.infer<typeof graphStatusSchema>;

export const evalStatusSchema = z.enum(["queued", "running", "completed", "failed"]);
export type EvalStatus = z.infer<typeof evalStatusSchema>;

export const sortOrderSchema = z.enum(["asc", "desc"]);
export type SortOrder = z.infer<typeof sortOrderSchema>;

export const memoryScopeSchema = z.enum(["global", "session", "agent", "task"]);
export type MemoryScope = z.infer<typeof memoryScopeSchema>;

export const memoryTypeSchema = z.enum(["semantic", "episodic", "procedural", "fact"]);
export type MemoryType = z.infer<typeof memoryTypeSchema>;

export const taskPrioritySchema = z.enum(["low", "medium", "high", "critical"]);
export type TaskPriority = z.infer<typeof taskPrioritySchema>;

export const taskStatusSchema = z.enum(["pending", "in_progress", "blocked", "completed", "abandoned"]);
export type TaskStatus = z.infer<typeof taskStatusSchema>;

export const skillStatusSchema = z.enum(["installed", "active", "disabled", "error"]);
export type SkillStatus = z.infer<typeof skillStatusSchema>;

export const modelProviderSchema = z.enum(["openai", "anthropic", "google", "local", "custom"]);
export type ModelProvider = z.infer<typeof modelProviderSchema>;

export const hookEventSchema = z.enum([
  "pre_execution", "post_execution", "pre_model_call", "post_model_call",
  "pre_tool_call", "post_tool_call", "on_error", "on_token_usage",
]);
export type HookEvent = z.infer<typeof hookEventSchema>;

export const ruleTypeSchema = z.enum(["constraint", "guideline", "safety", "format", "behavior"]);
export type RuleType = z.infer<typeof ruleTypeSchema>;

export const loopStatusSchema = z.enum(["idle", "running", "paused", "completed", "failed"]);
export type LoopStatus = z.infer<typeof loopStatusSchema>;

export const toolTypeSchema = z.enum(["function", "api", "webhook", "script"]);
export type ToolType = z.infer<typeof toolTypeSchema>;

export const knowledgeSourceTypeSchema = z.enum(["document", "url", "api", "database", "file"]);
export type KnowledgeSourceType = z.infer<typeof knowledgeSourceTypeSchema>;

export const selfEvolutionActionSchema = z.enum(["propose", "apply", "revert", "review"]);
export type SelfEvolutionAction = z.infer<typeof selfEvolutionActionSchema>;

export const evolutionStatusSchema = z.enum(["proposed", "approved", "applied", "rejected", "reverted"]);
export type EvolutionStatus = z.infer<typeof evolutionStatusSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Core types
// ═══════════════════════════════════════════════════════════════════════════════

export const messageSchema = z.object({
  role: messageRoleSchema,
  content: z.string(),
  name: z.string().optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type Message = z.infer<typeof messageSchema>;

export const paginationMetaSchema = z.object({
  total: z.number(),
  page: z.number(),
  pageSize: z.number(),
  totalPages: z.number(),
});
export type PaginationMeta = z.infer<typeof paginationMetaSchema>;

export interface PaginatedResponse<T> {
  items: T[];
  meta: PaginationMeta;
}

export function paginatedResponseSchema<T extends z.ZodType>(itemSchema: T) {
  return z.object({ items: z.array(itemSchema), meta: paginationMetaSchema });
}

export const listParamsSchema = z.object({
  page: z.number().min(1).optional(),
  pageSize: z.number().min(1).max(100).optional(),
  sortBy: z.string().optional(),
  sortOrder: sortOrderSchema.optional(),
  search: z.string().optional(),
  tags: z.array(z.string()).optional(),
});
export type ListParams = z.infer<typeof listParamsSchema>;

export const streamChunkSchema = z.object({
  executionId: z.string(),
  delta: z.string().optional(),
  toolCall: z.object({ toolName: z.string(), arguments: z.record(z.unknown()), result: z.unknown().optional() }).optional(),
  finished: z.boolean(),
  error: z.string().optional(),
});
export type StreamChunk = z.infer<typeof streamChunkSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Token usage & Tool calls
// ═══════════════════════════════════════════════════════════════════════════════

export const tokenUsageSchema = z.object({
  promptTokens: z.number().default(0),
  completionTokens: z.number().default(0),
  totalTokens: z.number().default(0),
  estimatedCost: z.number().optional(),
});
export type TokenUsage = z.infer<typeof tokenUsageSchema>;

export const toolCallSchema = z.object({
  toolName: z.string(),
  arguments: z.record(z.unknown()),
  result: z.unknown().optional(),
  durationMs: z.number().optional(),
  status: z.enum(["success", "error", "timeout"]).optional(),
});
export type ToolCall = z.infer<typeof toolCallSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: prompts
// ═══════════════════════════════════════════════════════════════════════════════

export const promptVersionSchema = z.object({
  versionId: z.string(),
  versionNumber: z.number(),
  template: z.string(),
  variables: z.array(z.string()),
  createdAt: z.string(),
  createdBy: z.string().optional(),
});
export type PromptVersion = z.infer<typeof promptVersionSchema>;

export const promptSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string().optional(),
  template: z.string(),
  variables: z.array(z.string()),
  tags: z.array(z.string()),
  version: promptVersionSchema,
  versionsCount: z.number(),
  messages: z.array(messageSchema),
  metadata: z.record(z.unknown()),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type Prompt = z.infer<typeof promptSchema>;

export const promptCreateSchema = z.object({
  name: z.string().min(1).max(256),
  description: z.string().max(2048).optional(),
  template: z.string().min(1),
  variables: z.array(z.string()).optional(),
  tags: z.array(z.string()).optional(),
  messages: z.array(messageSchema).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type PromptCreate = z.infer<typeof promptCreateSchema>;

export const promptUpdateSchema = z.object({
  name: z.string().min(1).max(256).optional(),
  description: z.string().max(2048).optional(),
  template: z.string().min(1).optional(),
  variables: z.array(z.string()).optional(),
  tags: z.array(z.string()).optional(),
  messages: z.array(messageSchema).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type PromptUpdate = z.infer<typeof promptUpdateSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: agents
// ═══════════════════════════════════════════════════════════════════════════════

export const agentConfigSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string().optional(),
  status: agentStatusSchema,
  model: z.string(),
  systemPromptId: z.string().optional(),
  temperature: z.number().min(0).max(2).default(0.7),
  maxTokens: z.number().min(1).default(4096),
  tools: z.array(z.string()),
  rules: z.array(z.string()).optional(),
  skills: z.array(z.string()).optional(),
  hooks: z.array(z.string()).optional(),
  metadata: z.record(z.unknown()),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type AgentConfig = z.infer<typeof agentConfigSchema>;

export const agentCreateSchema = z.object({
  name: z.string().min(1).max(256),
  description: z.string().max(2048).optional(),
  model: z.string(),
  systemPromptId: z.string().optional(),
  temperature: z.number().min(0).max(2).optional(),
  maxTokens: z.number().min(1).optional(),
  tools: z.array(z.string()).optional(),
  rules: z.array(z.string()).optional(),
  skills: z.array(z.string()).optional(),
  hooks: z.array(z.string()).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type AgentCreate = z.infer<typeof agentCreateSchema>;

export const agentUpdateSchema = z.object({
  name: z.string().min(1).max(256).optional(),
  description: z.string().max(2048).optional(),
  status: agentStatusSchema.optional(),
  model: z.string().optional(),
  systemPromptId: z.string().optional(),
  temperature: z.number().min(0).max(2).optional(),
  maxTokens: z.number().min(1).optional(),
  tools: z.array(z.string()).optional(),
  rules: z.array(z.string()).optional(),
  skills: z.array(z.string()).optional(),
  hooks: z.array(z.string()).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type AgentUpdate = z.infer<typeof agentUpdateSchema>;

export const executeRequestSchema = z.object({
  agentId: z.string(),
  inputs: z.record(z.unknown()),
  stream: z.boolean().optional(),
  timeoutSeconds: z.number().min(1).max(300).optional(),
  conversationId: z.string().optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type ExecuteRequest = z.infer<typeof executeRequestSchema>;

export const executeResponseSchema = z.object({
  executionId: z.string(),
  agentId: z.string(),
  status: executionStatusSchema,
  output: z.string().optional(),
  messages: z.array(messageSchema),
  toolCalls: z.array(toolCallSchema),
  tokenUsage: tokenUsageSchema,
  durationMs: z.number(),
  error: z.string().optional(),
  metadata: z.record(z.unknown()),
  createdAt: z.string(),
  completedAt: z.string().optional(),
});
export type ExecuteResponse = z.infer<typeof executeResponseSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: graphs
// ═══════════════════════════════════════════════════════════════════════════════

export const graphNodeSchema = z.object({
  nodeId: z.string(),
  agentId: z.string(),
  name: z.string().optional(),
  inputsMapping: z.record(z.string()).optional(),
  configOverrides: z.record(z.unknown()).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type GraphNode = z.infer<typeof graphNodeSchema>;

export const graphEdgeSchema = z.object({
  sourceNode: z.string(),
  targetNode: z.string(),
  sourceOutput: z.string().optional(),
  targetInput: z.string().optional(),
  condition: z.string().optional(),
});
export type GraphEdge = z.infer<typeof graphEdgeSchema>;

export const graphSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string().optional(),
  status: graphStatusSchema,
  nodes: z.array(graphNodeSchema),
  edges: z.array(graphEdgeSchema),
  entryNodes: z.array(z.string()),
  metadata: z.record(z.unknown()),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type Graph = z.infer<typeof graphSchema>;

export const createGraphRequestSchema = z.object({
  name: z.string().min(1).max(256),
  description: z.string().max(2048).optional(),
  nodes: z.array(graphNodeSchema).min(1),
  edges: z.array(graphEdgeSchema).optional(),
  entryNodes: z.array(z.string()).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type CreateGraphRequest = z.infer<typeof createGraphRequestSchema>;

export const updateGraphRequestSchema = z.object({
  name: z.string().min(1).max(256).optional(),
  description: z.string().max(2048).optional(),
  nodes: z.array(graphNodeSchema).optional(),
  edges: z.array(graphEdgeSchema).optional(),
  entryNodes: z.array(z.string()).optional(),
  status: graphStatusSchema.optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type UpdateGraphRequest = z.infer<typeof updateGraphRequestSchema>;

export const graphExecutionResultSchema = z.object({
  graphExecutionId: z.string(),
  graphId: z.string(),
  status: executionStatusSchema,
  nodeResults: z.record(executeResponseSchema),
  durationMs: z.number(),
  error: z.string().optional(),
  createdAt: z.string(),
  completedAt: z.string().optional(),
});
export type GraphExecutionResult = z.infer<typeof graphExecutionResultSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: eval
// ═══════════════════════════════════════════════════════════════════════════════

export const evalMetricSchema = z.object({
  name: z.string(),
  metricType: z.string(),
  value: z.unknown().optional(),
  threshold: z.number().optional(),
  passed: z.boolean().optional(),
});
export type EvalMetric = z.infer<typeof evalMetricSchema>;

export const evalResultSchema = z.object({
  id: z.string(),
  name: z.string(),
  status: evalStatusSchema,
  agentId: z.string(),
  promptId: z.string().optional(),
  testCases: z.number(),
  passedCases: z.number().default(0),
  failedCases: z.number().default(0),
  metrics: z.array(evalMetricSchema),
  score: z.number().min(0).max(1).optional(),
  durationMs: z.number().optional(),
  error: z.string().optional(),
  metadata: z.record(z.unknown()),
  createdAt: z.string(),
  completedAt: z.string().optional(),
});
export type EvalResult = z.infer<typeof evalResultSchema>;

export const createEvalRequestSchema = z.object({
  name: z.string().min(1).max(256),
  agentId: z.string(),
  promptId: z.string().optional(),
  testCases: z.number().min(1),
  metrics: z.array(evalMetricSchema).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type CreateEvalRequest = z.infer<typeof createEvalRequestSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: memory
// ═══════════════════════════════════════════════════════════════════════════════

export const memoryEntrySchema = z.object({
  id: z.string(),
  key: z.string(),
  content: z.string(),
  scope: memoryScopeSchema,
  type: memoryTypeSchema,
  scopeId: z.string().optional(),
  embedding: z.array(z.number()).optional(),
  tags: z.array(z.string()),
  metadata: z.record(z.unknown()),
  score: z.number().optional(),
  createdAt: z.string(),
  updatedAt: z.string(),
  expiresAt: z.string().optional(),
});
export type MemoryEntry = z.infer<typeof memoryEntrySchema>;

export const memoryCreateSchema = z.object({
  key: z.string().min(1).max(256),
  content: z.string().min(1),
  scope: memoryScopeSchema.default("global"),
  type: memoryTypeSchema.default("semantic"),
  scopeId: z.string().optional(),
  tags: z.array(z.string()).optional(),
  metadata: z.record(z.unknown()).optional(),
  expiresAt: z.string().optional(),
});
export type MemoryCreate = z.infer<typeof memoryCreateSchema>;

export const memoryUpdateSchema = z.object({
  content: z.string().min(1).optional(),
  tags: z.array(z.string()).optional(),
  metadata: z.record(z.unknown()).optional(),
  expiresAt: z.string().optional(),
});
export type MemoryUpdate = z.infer<typeof memoryUpdateSchema>;

export const memorySearchSchema = z.object({
  query: z.string().min(1),
  scope: memoryScopeSchema.optional(),
  scopeId: z.string().optional(),
  type: memoryTypeSchema.optional(),
  tags: z.array(z.string()).optional(),
  limit: z.number().min(1).max(100).default(10),
  minScore: z.number().min(0).max(1).optional(),
});
export type MemorySearch = z.infer<typeof memorySearchSchema>;

export const memorySearchResultSchema = z.object({
  items: z.array(memoryEntrySchema),
  total: z.number(),
  query: z.string(),
});
export type MemorySearchResult = z.infer<typeof memorySearchResultSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: tasks
// ═══════════════════════════════════════════════════════════════════════════════

export const taskSchema = z.object({
  id: z.string(),
  summary: z.string(),
  description: z.string().optional(),
  status: taskStatusSchema,
  priority: taskPrioritySchema,
  parentId: z.string().optional(),
  assignedTo: z.string().optional(),
  tags: z.array(z.string()),
  metadata: z.record(z.unknown()),
  dependencies: z.array(z.string()),
  estimatedMs: z.number().optional(),
  actualMs: z.number().optional(),
  createdAt: z.string(),
  updatedAt: z.string(),
  completedAt: z.string().optional(),
});
export type Task = z.infer<typeof taskSchema>;

export const taskCreateSchema = z.object({
  summary: z.string().min(1).max(512),
  description: z.string().max(4096).optional(),
  priority: taskPrioritySchema.default("medium"),
  parentId: z.string().optional(),
  assignedTo: z.string().optional(),
  tags: z.array(z.string()).optional(),
  metadata: z.record(z.unknown()).optional(),
  dependencies: z.array(z.string()).optional(),
  estimatedMs: z.number().optional(),
});
export type TaskCreate = z.infer<typeof taskCreateSchema>;

export const taskUpdateSchema = z.object({
  summary: z.string().min(1).max(512).optional(),
  description: z.string().max(4096).optional(),
  status: taskStatusSchema.optional(),
  priority: taskPrioritySchema.optional(),
  assignedTo: z.string().optional(),
  tags: z.array(z.string()).optional(),
  metadata: z.record(z.unknown()).optional(),
  dependencies: z.array(z.string()).optional(),
  estimatedMs: z.number().optional(),
  actualMs: z.number().optional(),
});
export type TaskUpdate = z.infer<typeof taskUpdateSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: knowledge
// ═══════════════════════════════════════════════════════════════════════════════

export const knowledgeSourceSchema = z.object({
  id: z.string(),
  name: z.string(),
  type: knowledgeSourceTypeSchema,
  uri: z.string().optional(),
  content: z.string().optional(),
  embedding: z.array(z.number()).optional(),
  tags: z.array(z.string()),
  metadata: z.record(z.unknown()),
  chunkCount: z.number(),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type KnowledgeSource = z.infer<typeof knowledgeSourceSchema>;

export const knowledgeCreateSchema = z.object({
  name: z.string().min(1).max(256),
  type: knowledgeSourceTypeSchema,
  uri: z.string().url().optional(),
  content: z.string().optional(),
  tags: z.array(z.string()).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type KnowledgeCreate = z.infer<typeof knowledgeCreateSchema>;

export const knowledgeUpdateSchema = z.object({
  name: z.string().min(1).max(256).optional(),
  content: z.string().optional(),
  tags: z.array(z.string()).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type KnowledgeUpdate = z.infer<typeof knowledgeUpdateSchema>;

export const knowledgeQuerySchema = z.object({
  query: z.string().min(1),
  sourceIds: z.array(z.string()).optional(),
  tags: z.array(z.string()).optional(),
  limit: z.number().min(1).max(50).default(5),
  minScore: z.number().min(0).max(1).optional(),
});
export type KnowledgeQuery = z.infer<typeof knowledgeQuerySchema>;

export const knowledgeResultSchema = z.object({
  sourceId: z.string(),
  chunk: z.string(),
  score: z.number(),
  metadata: z.record(z.unknown()).optional(),
});
export type KnowledgeResult = z.infer<typeof knowledgeResultSchema>;

export const knowledgeQueryResultSchema = z.object({
  items: z.array(knowledgeResultSchema),
  total: z.number(),
  query: z.string(),
});
export type KnowledgeQueryResult = z.infer<typeof knowledgeQueryResultSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: rules
// ═══════════════════════════════════════════════════════════════════════════════

export const ruleSchema = z.object({
  id: z.string(),
  name: z.string(),
  type: ruleTypeSchema,
  content: z.string(),
  priority: z.number().min(0).max(1000),
  scope: z.string().optional(),
  active: z.boolean(),
  tags: z.array(z.string()),
  metadata: z.record(z.unknown()),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type Rule = z.infer<typeof ruleSchema>;

export const ruleCreateSchema = z.object({
  name: z.string().min(1).max(256),
  type: ruleTypeSchema,
  content: z.string().min(1),
  priority: z.number().min(0).max(1000).default(100),
  scope: z.string().optional(),
  tags: z.array(z.string()).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type RuleCreate = z.infer<typeof ruleCreateSchema>;

export const ruleUpdateSchema = z.object({
  name: z.string().min(1).max(256).optional(),
  type: ruleTypeSchema.optional(),
  content: z.string().min(1).optional(),
  priority: z.number().min(0).max(1000).optional(),
  scope: z.string().optional(),
  active: z.boolean().optional(),
  tags: z.array(z.string()).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type RuleUpdate = z.infer<typeof ruleUpdateSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: skills
// ═══════════════════════════════════════════════════════════════════════════════

export const skillSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string().optional(),
  status: skillStatusSchema,
  version: z.string(),
  author: z.string().optional(),
  triggers: z.array(z.string()),
  instructions: z.string(),
  tools: z.array(z.string()),
  dependencies: z.array(z.string()),
  tags: z.array(z.string()),
  metadata: z.record(z.unknown()),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type Skill = z.infer<typeof skillSchema>;

export const skillCreateSchema = z.object({
  name: z.string().min(1).max(256),
  description: z.string().max(4096).optional(),
  version: z.string().default("1.0.0"),
  author: z.string().optional(),
  triggers: z.array(z.string()),
  instructions: z.string().min(1),
  tools: z.array(z.string()).optional(),
  dependencies: z.array(z.string()).optional(),
  tags: z.array(z.string()).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type SkillCreate = z.infer<typeof skillCreateSchema>;

export const skillUpdateSchema = z.object({
  name: z.string().min(1).max(256).optional(),
  description: z.string().max(4096).optional(),
  status: skillStatusSchema.optional(),
  version: z.string().optional(),
  triggers: z.array(z.string()).optional(),
  instructions: z.string().min(1).optional(),
  tools: z.array(z.string()).optional(),
  dependencies: z.array(z.string()).optional(),
  tags: z.array(z.string()).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type SkillUpdate = z.infer<typeof skillUpdateSchema>;

export const skillExecuteSchema = z.object({
  input: z.record(z.unknown()),
  context: z.record(z.unknown()).optional(),
  timeoutMs: z.number().optional(),
});
export type SkillExecute = z.infer<typeof skillExecuteSchema>;

export const skillExecuteResultSchema = z.object({
  output: z.unknown(),
  durationMs: z.number(),
  toolsUsed: z.array(z.string()),
  metadata: z.record(z.unknown()).optional(),
});
export type SkillExecuteResult = z.infer<typeof skillExecuteResultSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: models
// ═══════════════════════════════════════════════════════════════════════════════

export const modelSchema = z.object({
  id: z.string(),
  name: z.string(),
  provider: modelProviderSchema,
  displayName: z.string().optional(),
  maxTokens: z.number(),
  contextWindow: z.number(),
  supportsStreaming: z.boolean(),
  supportsTools: z.boolean(),
  supportsImages: z.boolean(),
  costPerInputToken: z.number().optional(),
  costPerOutputToken: z.number().optional(),
  active: z.boolean(),
  metadata: z.record(z.unknown()),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type Model = z.infer<typeof modelSchema>;

export const modelCreateSchema = z.object({
  name: z.string().min(1).max(256),
  provider: modelProviderSchema,
  displayName: z.string().optional(),
  maxTokens: z.number().min(1),
  contextWindow: z.number().min(1),
  supportsStreaming: z.boolean().default(true),
  supportsTools: z.boolean().default(false),
  supportsImages: z.boolean().default(false),
  costPerInputToken: z.number().optional(),
  costPerOutputToken: z.number().optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type ModelCreate = z.infer<typeof modelCreateSchema>;

export const modelUpdateSchema = z.object({
  name: z.string().min(1).max(256).optional(),
  displayName: z.string().optional(),
  maxTokens: z.number().min(1).optional(),
  contextWindow: z.number().min(1).optional(),
  active: z.boolean().optional(),
  costPerInputToken: z.number().optional(),
  costPerOutputToken: z.number().optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type ModelUpdate = z.infer<typeof modelUpdateSchema>;

export const modelTestSchema = z.object({
  prompt: z.string().min(1),
  maxTokens: z.number().min(1).optional(),
  temperature: z.number().min(0).max(2).optional(),
});
export type ModelTest = z.infer<typeof modelTestSchema>;

export const modelTestResultSchema = z.object({
  output: z.string(),
  tokenUsage: tokenUsageSchema,
  durationMs: z.number(),
  latencyMs: z.number(),
});
export type ModelTestResult = z.infer<typeof modelTestResultSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: tools
// ═══════════════════════════════════════════════════════════════════════════════

export const toolDefinitionSchema = z.object({
  name: z.string(),
  description: z.string(),
  parameters: z.record(z.unknown()),
  required: z.array(z.string()),
});
export type ToolDefinition = z.infer<typeof toolDefinitionSchema>;

export const toolSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string(),
  type: toolTypeSchema,
  definition: toolDefinitionSchema,
  endpoint: z.string().optional(),
  script: z.string().optional(),
  active: z.boolean(),
  tags: z.array(z.string()),
  metadata: z.record(z.unknown()),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type Tool = z.infer<typeof toolSchema>;

export const toolCreateSchema = z.object({
  name: z.string().min(1).max(256),
  description: z.string().min(1),
  type: toolTypeSchema,
  definition: toolDefinitionSchema,
  endpoint: z.string().url().optional(),
  script: z.string().optional(),
  tags: z.array(z.string()).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type ToolCreate = z.infer<typeof toolCreateSchema>;

export const toolUpdateSchema = z.object({
  name: z.string().min(1).max(256).optional(),
  description: z.string().min(1).optional(),
  definition: toolDefinitionSchema.optional(),
  endpoint: z.string().url().optional(),
  script: z.string().optional(),
  active: z.boolean().optional(),
  tags: z.array(z.string()).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type ToolUpdate = z.infer<typeof toolUpdateSchema>;

export const toolExecuteSchema = z.object({
  arguments: z.record(z.unknown()),
  timeoutMs: z.number().optional(),
});
export type ToolExecuteInput = z.infer<typeof toolExecuteSchema>;

export const toolExecuteResultSchema = z.object({
  result: z.unknown(),
  durationMs: z.number(),
  error: z.string().optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type ToolExecuteResult = z.infer<typeof toolExecuteResultSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: loops
// ═══════════════════════════════════════════════════════════════════════════════

export const loopConfigSchema = z.object({
  agentId: z.string(),
  prompt: z.string().min(1),
  maxIterations: z.number().min(1).max(1000),
  breakCondition: z.string().optional(),
  delayMs: z.number().min(0).optional(),
  timeoutMs: z.number().min(1000).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type LoopConfig = z.infer<typeof loopConfigSchema>;

export const loopSchema = z.object({
  id: z.string(),
  name: z.string(),
  status: loopStatusSchema,
  config: loopConfigSchema,
  currentIteration: z.number(),
  maxIterations: z.number(),
  results: z.array(z.object({
    iteration: z.number(),
    output: z.string().optional(),
    tokenUsage: tokenUsageSchema.optional(),
    durationMs: z.number().optional(),
    error: z.string().optional(),
    timestamp: z.string(),
  })),
  totalDurationMs: z.number(),
  metadata: z.record(z.unknown()),
  createdAt: z.string(),
  updatedAt: z.string(),
  completedAt: z.string().optional(),
});
export type Loop = z.infer<typeof loopSchema>;

export const loopCreateSchema = z.object({
  name: z.string().min(1).max(256),
  config: loopConfigSchema,
  metadata: z.record(z.unknown()).optional(),
});
export type LoopCreate = z.infer<typeof loopCreateSchema>;

export const loopUpdateSchema = z.object({
  name: z.string().min(1).max(256).optional(),
  config: loopConfigSchema.partial().optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type LoopUpdate = z.infer<typeof loopUpdateSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: context
// ═══════════════════════════════════════════════════════════════════════════════

export const contextSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string().optional(),
  messages: z.array(messageSchema),
  systemPrompt: z.string().optional(),
  maxTokens: z.number(),
  tokenCount: z.number(),
  metadata: z.record(z.unknown()),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type Context = z.infer<typeof contextSchema>;

export const contextCreateSchema = z.object({
  name: z.string().min(1).max(256),
  description: z.string().max(4096).optional(),
  messages: z.array(messageSchema).optional(),
  systemPrompt: z.string().optional(),
  maxTokens: z.number().min(1).default(4096),
  metadata: z.record(z.unknown()).optional(),
});
export type ContextCreate = z.infer<typeof contextCreateSchema>;

export const contextUpdateSchema = z.object({
  name: z.string().min(1).max(256).optional(),
  description: z.string().max(4096).optional(),
  messages: z.array(messageSchema).optional(),
  systemPrompt: z.string().optional(),
  maxTokens: z.number().min(1).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type ContextUpdate = z.infer<typeof contextUpdateSchema>;

export const contextAddMessageSchema = z.object({
  role: messageRoleSchema,
  content: z.string().min(1),
  name: z.string().optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type ContextAddMessage = z.infer<typeof contextAddMessageSchema>;

export const contextCompactionSchema = z.object({
  strategy: z.enum(["summarize", "truncate", "sliding_window", "hybrid"]),
  targetTokens: z.number().min(1).optional(),
  preserveSystem: z.boolean().default(true),
  preserveRecent: z.number().min(0).default(5),
});
export type ContextCompaction = z.infer<typeof contextCompactionSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: hooks
// ═══════════════════════════════════════════════════════════════════════════════

export const hookSchema = z.object({
  id: z.string(),
  name: z.string(),
  event: hookEventSchema,
  active: z.boolean(),
  priority: z.number(),
  script: z.string(),
  filter: z.record(z.unknown()).optional(),
  metadata: z.record(z.unknown()),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type Hook = z.infer<typeof hookSchema>;

export const hookCreateSchema = z.object({
  name: z.string().min(1).max(256),
  event: hookEventSchema,
  priority: z.number().min(0).max(1000).default(100),
  script: z.string().min(1),
  filter: z.record(z.unknown()).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type HookCreate = z.infer<typeof hookCreateSchema>;

export const hookUpdateSchema = z.object({
  name: z.string().min(1).max(256).optional(),
  event: hookEventSchema.optional(),
  active: z.boolean().optional(),
  priority: z.number().min(0).max(1000).optional(),
  script: z.string().min(1).optional(),
  filter: z.record(z.unknown()).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type HookUpdate = z.infer<typeof hookUpdateSchema>;

export const hookExecutionSchema = z.object({
  hookId: z.string(),
  event: hookEventSchema,
  input: z.record(z.unknown()),
  output: z.record(z.unknown()).optional(),
  durationMs: z.number(),
  success: z.boolean(),
  error: z.string().optional(),
  timestamp: z.string(),
});
export type HookExecution = z.infer<typeof hookExecutionSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: self_evolution
// ═══════════════════════════════════════════════════════════════════════════════

export const evolutionProposalSchema = z.object({
  id: z.string(),
  status: evolutionStatusSchema,
  action: selfEvolutionActionSchema,
  targetType: z.string(),
  targetId: z.string(),
  description: z.string(),
  before: z.record(z.unknown()),
  after: z.record(z.unknown()),
  rationale: z.string().optional(),
  impact: z.enum(["low", "medium", "high"]).optional(),
  reviewedBy: z.string().optional(),
  reviewNotes: z.string().optional(),
  metadata: z.record(z.unknown()),
  createdAt: z.string(),
  updatedAt: z.string(),
  appliedAt: z.string().optional(),
});
export type EvolutionProposal = z.infer<typeof evolutionProposalSchema>;

export const evolutionProposalCreateSchema = z.object({
  action: selfEvolutionActionSchema,
  targetType: z.string().min(1),
  targetId: z.string().min(1),
  description: z.string().min(1),
  before: z.record(z.unknown()),
  after: z.record(z.unknown()),
  rationale: z.string().optional(),
  impact: z.enum(["low", "medium", "high"]).optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type EvolutionProposalCreate = z.infer<typeof evolutionProposalCreateSchema>;

export const evolutionReviewSchema = z.object({
  status: z.enum(["approved", "rejected"]),
  notes: z.string().optional(),
});
export type EvolutionReview = z.infer<typeof evolutionReviewSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: storage
// ═══════════════════════════════════════════════════════════════════════════════

export const storageObjectSchema = z.object({
  id: z.string(),
  key: z.string(),
  contentType: z.string(),
  size: z.number(),
  checksum: z.string(),
  metadata: z.record(z.unknown()),
  createdAt: z.string(),
  updatedAt: z.string(),
  expiresAt: z.string().optional(),
});
export type StorageObject = z.infer<typeof storageObjectSchema>;

export const storageUploadSchema = z.object({
  key: z.string().min(1),
  contentType: z.string().default("application/octet-stream"),
  metadata: z.record(z.unknown()).optional(),
  expiresAt: z.string().optional(),
});
export type StorageUpload = z.infer<typeof storageUploadSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: token_optimization
// ═══════════════════════════════════════════════════════════════════════════════

export const tokenBudgetSchema = z.object({
  id: z.string(),
  name: z.string(),
  maxTokens: z.number(),
  usedTokens: z.number(),
  period: z.enum(["hourly", "daily", "monthly"]),
  agentIds: z.array(z.string()).optional(),
  modelIds: z.array(z.string()).optional(),
  active: z.boolean(),
  metadata: z.record(z.unknown()),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type TokenBudget = z.infer<typeof tokenBudgetSchema>;

export const tokenUsageLogSchema = z.object({
  id: z.string(),
  agentId: z.string(),
  modelId: z.string(),
  executionId: z.string().optional(),
  promptTokens: z.number(),
  completionTokens: z.number(),
  totalTokens: z.number(),
  cost: z.number().optional(),
  durationMs: z.number(),
  timestamp: z.string(),
});
export type TokenUsageLog = z.infer<typeof tokenUsageLogSchema>;

export const optimizationSuggestionSchema = z.object({
  id: z.string(),
  type: z.enum(["prompt_compression", "model_downgrade", "caching", "batching", "context_trimming"]),
  description: z.string(),
  estimatedSaving: z.number(),
  estimatedSavingPercent: z.number(),
  targetAgentId: z.string().optional(),
  targetModelId: z.string().optional(),
  applied: z.boolean(),
  metadata: z.record(z.unknown()),
  createdAt: z.string(),
});
export type OptimizationSuggestion = z.infer<typeof optimizationSuggestionSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Module: server
// ═══════════════════════════════════════════════════════════════════════════════

export const serverStatusSchema = z.object({
  version: z.string(),
  uptime: z.number(),
  activeAgents: z.number(),
  activeGraphs: z.number(),
  queuedExecutions: z.number(),
  memoryUsage: z.object({ used: z.number(), total: z.number() }),
  cpuUsage: z.number(),
  modelProviders: z.array(z.object({ name: z.string(), status: z.enum(["connected", "disconnected", "error"]) })),
  features: z.record(z.boolean()),
});
export type ServerStatus = z.infer<typeof serverStatusSchema>;

export const serverConfigSchema = z.object({
  maxConcurrentExecutions: z.number(),
  defaultTimeoutSeconds: z.number(),
  logLevel: z.string(),
  features: z.record(z.boolean()),
  rateLimiting: z.object({ enabled: z.boolean(), maxRequestsPerMinute: z.number() }),
});
export type ServerConfig = z.infer<typeof serverConfigSchema>;

// ═══════════════════════════════════════════════════════════════════════════════
// Client config
// ═══════════════════════════════════════════════════════════════════════════════

export interface ClientConfig {
  baseUrl: string;
  apiKey?: string;
  timeout?: number;
  maxRetries?: number;
  retryBackoff?: number;
  headers?: Record<string, string>;
}
