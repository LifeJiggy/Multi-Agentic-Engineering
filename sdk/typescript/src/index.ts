/**
 * Multi-Agent Engineering System TypeScript SDK
 *
 * A typed, production-ready client for interacting with the Multi-Agent
 * Engineering System API. Supports retries, streaming, and comprehensive
 * error handling.
 *
 * @example
 * ```ts
 * import { MultiAgentClient, PromptCreate } from "@multi-agent/sdk";
 *
 * const client = new MultiAgentClient({
 *   baseUrl: "http://localhost:8000",
 *   apiKey: "sk-...",
 * });
 *
 * const prompt = await client.prompts.create({
 *   name: "code-review",
 *   template: "Review the following code: {{code}}",
 *   variables: ["code"],
 * });
 *
 * console.log(prompt.id);
 * ```
 *
 * @packageDocumentation
 */

export const VERSION = "0.1.0" as const;

// Re-export all types, schemas, and error classes from types.ts
export {
  // Error classes
  SDKError,
  APIError,
  AuthenticationError,
  NotFoundError,
  RateLimitError,
  ValidationError,
  ConflictError,
  InternalError,

  // Zod schemas
  messageRoleSchema,
  executionStatusSchema,
  agentStatusSchema,
  graphStatusSchema,
  evalStatusSchema,
  sortOrderSchema,
  messageSchema,
  promptVersionSchema,
  promptSchema,
  promptCreateSchema,
  promptUpdateSchema,
  tokenUsageSchema,
  toolCallSchema,
  agentConfigSchema,
  executeRequestSchema,
  executeResponseSchema,
  graphNodeSchema,
  graphEdgeSchema,
  graphSchema,
  createGraphRequestSchema,
  updateGraphRequestSchema,
  graphExecutionResultSchema,
  evalMetricSchema,
  evalResultSchema,
  createEvalRequestSchema,
  paginationMetaSchema,
  paginatedResponseSchema,
  listParamsSchema,
  streamChunkSchema,

  // TypeScript types (re-exported from z.infer)
  type MessageRole,
  type ExecutionStatus,
  type AgentStatus,
  type GraphStatus,
  type EvalStatus,
  type SortOrder,
  type Message,
  type PromptVersion,
  type Prompt,
  type PromptCreate,
  type PromptUpdate,
  type TokenUsage,
  type ToolCall,
  type AgentConfig,
  type ExecuteRequest,
  type ExecuteResponse,
  type GraphNode,
  type GraphEdge,
  type Graph,
  type CreateGraphRequest,
  type UpdateGraphRequest,
  type GraphExecutionResult,
  type EvalMetric,
  type EvalResult,
  type CreateEvalRequest,
  type PaginationMeta,
  type PaginatedResponse,
  type ListParams,
  type StreamChunk,
  type ClientConfig,
} from "./types.js";

// Re-export the client
export { MultiAgentClient } from "./client.js";
