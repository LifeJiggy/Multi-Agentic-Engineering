/**
 * Type definitions and Zod schemas for the Multi-Agent Engineering System API.
 *
 * All interfaces mirror the API's JSON schemas. Zod schemas are provided
 * for runtime validation and parsing of API responses.
 *
 * @example
 * ```ts
 * import { promptSchema, executeRequestSchema } from "@multi-agent/sdk";
 *
 * // Validate an API response
 * const prompt = promptSchema.parse(rawJson);
 *
 * // Validate a request before sending
 * executeRequestSchema.parse({ agentId: "a1", inputs: { q: "hi" } });
 * ```
 */

import { z } from "zod";

// ---------------------------------------------------------------------------
// Enums / literal unions
// ---------------------------------------------------------------------------

export const messageRoleSchema = z.enum(["system", "user", "assistant", "tool"]);
export type MessageRole = z.infer<typeof messageRoleSchema>;

export const executionStatusSchema = z.enum([
  "pending",
  "running",
  "completed",
  "failed",
  "cancelled",
  "timed_out",
]);
export type ExecutionStatus = z.infer<typeof executionStatusSchema>;

export const agentStatusSchema = z.enum(["active", "inactive", "draft"]);
export type AgentStatus = z.infer<typeof agentStatusSchema>;

export const graphStatusSchema = z.enum(["draft", "active", "archived"]);
export type GraphStatus = z.infer<typeof graphStatusSchema>;

export const evalStatusSchema = z.enum(["queued", "running", "completed", "failed"]);
export type EvalStatus = z.infer<typeof evalStatusSchema>;

export const sortOrderSchema = z.enum(["asc", "desc"]);
export type SortOrder = z.infer<typeof sortOrderSchema>;

// ---------------------------------------------------------------------------
// Message
// ---------------------------------------------------------------------------

export const messageSchema = z.object({
  role: messageRoleSchema,
  content: z.string(),
  name: z.string().optional(),
  metadata: z.record(z.unknown()).optional(),
});
export type Message = z.infer<typeof messageSchema>;

// ---------------------------------------------------------------------------
// Prompt
// ---------------------------------------------------------------------------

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

// ---------------------------------------------------------------------------
// Token usage & Tool calls
// ---------------------------------------------------------------------------

export const tokenUsageSchema = z.object({
  promptTokens: z.number().default(0),
  completionTokens: z.number().default(0),
  totalTokens: z.number().default(0),
});
export type TokenUsage = z.infer<typeof tokenUsageSchema>;

export const toolCallSchema = z.object({
  toolName: z.string(),
  arguments: z.record(z.unknown()),
  result: z.unknown().optional(),
  durationMs: z.number().optional(),
});
export type ToolCall = z.infer<typeof toolCallSchema>;

// ---------------------------------------------------------------------------
// Agent
// ---------------------------------------------------------------------------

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
  metadata: z.record(z.unknown()),
  createdAt: z.string(),
  updatedAt: z.string(),
});
export type AgentConfig = z.infer<typeof agentConfigSchema>;

// ---------------------------------------------------------------------------
// Execution
// ---------------------------------------------------------------------------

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

// ---------------------------------------------------------------------------
// Graph
// ---------------------------------------------------------------------------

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

// ---------------------------------------------------------------------------
// Evaluation
// ---------------------------------------------------------------------------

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

// ---------------------------------------------------------------------------
// Pagination
// ---------------------------------------------------------------------------

export const paginationMetaSchema = z.object({
  total: z.number(),
  page: z.number(),
  pageSize: z.number(),
  totalPages: z.number(),
});
export type PaginationMeta = z.infer<typeof paginationMetaSchema>;

export function paginatedResponseSchema<T extends z.ZodType>(itemSchema: T) {
  return z.object({
    items: z.array(itemSchema),
    meta: paginationMetaSchema,
  });
}

export interface PaginatedResponse<T> {
  items: T[];
  meta: PaginationMeta;
}

// ---------------------------------------------------------------------------
// List params
// ---------------------------------------------------------------------------

export const listParamsSchema = z.object({
  page: z.number().min(1).optional(),
  pageSize: z.number().min(1).max(100).optional(),
  sortBy: z.string().optional(),
  sortOrder: sortOrderSchema.optional(),
  search: z.string().optional(),
  tags: z.array(z.string()).optional(),
});
export type ListParams = z.infer<typeof listParamsSchema>;

// ---------------------------------------------------------------------------
// Streaming
// ---------------------------------------------------------------------------

export const streamChunkSchema = z.object({
  executionId: z.string(),
  delta: z.string().optional(),
  toolCall: toolCallSchema.optional(),
  finished: z.boolean(),
  error: z.string().optional(),
});
export type StreamChunk = z.infer<typeof streamChunkSchema>;

// ---------------------------------------------------------------------------
// Client config
// ---------------------------------------------------------------------------

export interface ClientConfig {
  baseUrl: string;
  apiKey?: string;
  timeout?: number;
  maxRetries?: number;
  retryBackoff?: number;
  headers?: Record<string, string>;
}

// ---------------------------------------------------------------------------
// Error classes
// ---------------------------------------------------------------------------

export class SDKError extends Error {
  public readonly statusCode?: number;
  public readonly body?: unknown;

  constructor(message: string, opts?: { statusCode?: number; body?: unknown }) {
    super(message);
    this.name = "SDKError";
    this.statusCode = opts?.statusCode;
    this.body = opts?.body;
  }
}

export class APIError extends SDKError {
  constructor(message: string, opts?: { statusCode?: number; body?: unknown }) {
    super(message, opts);
    this.name = "APIError";
  }
}

export class AuthenticationError extends APIError {
  constructor(message: string, opts?: { statusCode?: number; body?: unknown }) {
    super(message, { ...opts, statusCode: opts?.statusCode ?? 401 });
    this.name = "AuthenticationError";
  }
}

export class NotFoundError extends APIError {
  constructor(message: string, opts?: { statusCode?: number; body?: unknown }) {
    super(message, { ...opts, statusCode: opts?.statusCode ?? 404 });
    this.name = "NotFoundError";
  }
}

export class RateLimitError extends APIError {
  public readonly retryAfter?: number;

  constructor(
    message: string,
    opts?: { statusCode?: number; body?: unknown; retryAfter?: number },
  ) {
    super(message, { ...opts, statusCode: opts?.statusCode ?? 429 });
    this.name = "RateLimitError";
    this.retryAfter = opts?.retryAfter;
  }
}

export class ValidationError extends APIError {
  constructor(message: string, opts?: { statusCode?: number; body?: unknown }) {
    super(message, { ...opts, statusCode: opts?.statusCode ?? 422 });
    this.name = "ValidationError";
  }
}

export class ConflictError extends APIError {
  constructor(message: string, opts?: { statusCode?: number; body?: unknown }) {
    super(message, { ...opts, statusCode: opts?.statusCode ?? 409 });
    this.name = "ConflictError";
  }
}

export class InternalError extends APIError {
  constructor(message: string, opts?: { statusCode?: number; body?: unknown }) {
    super(message, { ...opts, statusCode: opts?.statusCode ?? 500 });
    this.name = "InternalError";
  }
}
