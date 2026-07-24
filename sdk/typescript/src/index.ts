/**
 * Multi-Agent Engineering System TypeScript SDK
 *
 * A typed, production-ready client for interacting with the Multi-Agent
 * Engineering System API. Covers all 20 modules with retries, streaming,
 * authentication, pagination, batch operations, and comprehensive error handling.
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
 *   name: "code-review",
 *   template: "Review the following code: {{code}}",
 *   variables: ["code"],
 * });
 *
 * console.log(prompt.id);
 * await client.destroy();
 * ```
 *
 * @packageDocumentation
 */

export const VERSION = "0.2.0" as const;

// ── Client ──────────────────────────────────────────────────────────────────
export { MultiAgentClient } from "./client.js";

// ── Types & Schemas ─────────────────────────────────────────────────────────
export {
  // Enums
  messageRoleSchema,
  executionStatusSchema,
  agentStatusSchema,
  graphStatusSchema,
  evalStatusSchema,
  sortOrderSchema,
  memoryScopeSchema,
  memoryTypeSchema,
  taskPrioritySchema,
  taskStatusSchema,
  skillStatusSchema,
  modelProviderSchema,
  hookEventSchema,
  ruleTypeSchema,
  loopStatusSchema,
  toolTypeSchema,
  knowledgeSourceTypeSchema,
  selfEvolutionActionSchema,
  evolutionStatusSchema,

  // Core
  messageSchema,
  paginationMetaSchema,
  listParamsSchema,
  streamChunkSchema,
  tokenUsageSchema,
  toolCallSchema,

  // Prompts
  promptVersionSchema,
  promptSchema,
  promptCreateSchema,
  promptUpdateSchema,

  // Agents
  agentConfigSchema,
  agentCreateSchema,
  agentUpdateSchema,
  executeRequestSchema,
  executeResponseSchema,

  // Graphs
  graphNodeSchema,
  graphEdgeSchema,
  graphSchema,
  createGraphRequestSchema,
  updateGraphRequestSchema,
  graphExecutionResultSchema,

  // Evals
  evalMetricSchema,
  evalResultSchema,
  createEvalRequestSchema,

  // Memory
  memoryEntrySchema,
  memoryCreateSchema,
  memoryUpdateSchema,
  memorySearchSchema,
  memorySearchResultSchema,

  // Tasks
  taskSchema,
  taskCreateSchema,
  taskUpdateSchema,

  // Knowledge
  knowledgeSourceSchema,
  knowledgeCreateSchema,
  knowledgeUpdateSchema,
  knowledgeQuerySchema,
  knowledgeResultSchema,
  knowledgeQueryResultSchema,

  // Rules
  ruleSchema,
  ruleCreateSchema,
  ruleUpdateSchema,

  // Skills
  skillSchema,
  skillCreateSchema,
  skillUpdateSchema,
  skillExecuteSchema,
  skillExecuteResultSchema,

  // Models
  modelSchema,
  modelCreateSchema,
  modelUpdateSchema,
  modelTestSchema,
  modelTestResultSchema,

  // Tools
  toolDefinitionSchema,
  toolSchema,
  toolCreateSchema,
  toolUpdateSchema,
  toolExecuteSchema,
  toolExecuteResultSchema,

  // Loops
  loopConfigSchema,
  loopSchema,
  loopCreateSchema,
  loopUpdateSchema,

  // Context
  contextSchema,
  contextCreateSchema,
  contextUpdateSchema,
  contextAddMessageSchema,
  contextCompactionSchema,

  // Hooks
  hookSchema,
  hookCreateSchema,
  hookUpdateSchema,
  hookExecutionSchema,

  // Self Evolution
  evolutionProposalSchema,
  evolutionProposalCreateSchema,
  evolutionReviewSchema,

  // Storage
  storageObjectSchema,
  storageUploadSchema,

  // Token Optimization
  tokenBudgetSchema,
  tokenUsageLogSchema,
  optimizationSuggestionSchema,

  // Server
  serverStatusSchema,
  serverConfigSchema,

  // Zod utility
  paginatedResponseSchema,

  // TypeScript types
  type MessageRole,
  type ExecutionStatus,
  type AgentStatus,
  type GraphStatus,
  type EvalStatus,
  type SortOrder,
  type MemoryScope,
  type MemoryType,
  type TaskPriority,
  type TaskStatus,
  type SkillStatus,
  type ModelProvider,
  type HookEvent,
  type RuleType,
  type LoopStatus,
  type ToolType,
  type KnowledgeSourceType,
  type SelfEvolutionAction,
  type EvolutionStatus,
  type Message,
  type PaginationMeta,
  type PaginatedResponse,
  type ListParams,
  type StreamChunk,
  type TokenUsage,
  type ToolCall,
  type PromptVersion,
  type Prompt,
  type PromptCreate,
  type PromptUpdate,
  type AgentConfig,
  type AgentCreate,
  type AgentUpdate,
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
  type MemoryEntry,
  type MemoryCreate,
  type MemoryUpdate,
  type MemorySearch,
  type MemorySearchResult,
  type Task,
  type TaskCreate,
  type TaskUpdate,
  type KnowledgeSource,
  type KnowledgeCreate,
  type KnowledgeUpdate,
  type KnowledgeQuery,
  type KnowledgeResult,
  type KnowledgeQueryResult,
  type Rule,
  type RuleCreate,
  type RuleUpdate,
  type Skill,
  type SkillCreate,
  type SkillUpdate,
  type SkillExecute,
  type SkillExecuteResult,
  type Model,
  type ModelCreate,
  type ModelUpdate,
  type ModelTest,
  type ModelTestResult,
  type ToolDefinition,
  type Tool,
  type ToolCreate,
  type ToolUpdate,
  type ToolExecuteInput,
  type ToolExecuteResult,
  type LoopConfig,
  type Loop,
  type LoopCreate,
  type LoopUpdate,
  type Context,
  type ContextCreate,
  type ContextUpdate,
  type ContextAddMessage,
  type ContextCompaction,
  type Hook,
  type HookCreate,
  type HookUpdate,
  type HookExecution,
  type EvolutionProposal,
  type EvolutionProposalCreate,
  type EvolutionReview,
  type StorageObject,
  type StorageUpload,
  type TokenBudget,
  type TokenUsageLog,
  type OptimizationSuggestion,
  type ServerStatus,
  type ServerConfig,
  type ClientConfig,
} from "./types.js";

// ── Errors ──────────────────────────────────────────────────────────────────
export {
  MultiAgentError,
  AuthenticationError,
  AuthorizationError,
  RateLimitError,
  ValidationError,
  NotFoundError,
  ConflictError,
  TimeoutError,
  CircuitBreakerError,
  NetworkError,
  ModelError,
  AgentError,
  ToolError,
  GraphError,
  EvalError,
  MemoryError,
  StorageError,
  HookError,
  SkillError,
  LoopError,
  ContextError,
  WebhookError,
  BatchError,
  InternalError,
  buildError,
  type ErrorCode,
} from "./errors.js";

// ── Auth ────────────────────────────────────────────────────────────────────
export {
  APIKeyAuth,
  JWTAuth,
  NoAuth,
  type AuthProvider,
  type TokenInfo,
  type JWTAuthConfig,
} from "./auth.js";

// ── Config ──────────────────────────────────────────────────────────────────
export {
  loadConfig,
  validateConfig,
  mergeConfig,
  sdkConfigSchema,
  authConfigSchema,
  retryConfigSchema,
  rateLimitConfigSchema,
  circuitBreakerConfigSchema,
  loggingConfigSchema,
  type SDKConfig,
  type SDKConfigInput,
  type RetryConfig,
  type AuthConfig,
  type RateLimitConfig,
  type CircuitBreakerConfig,
  type LoggingConfig,
} from "./config.js";

// ── Pagination ──────────────────────────────────────────────────────────────
export {
  Paginator,
  CursorPaginator,
  autoPaginate,
  take,
  type PageFetcher,
  type CursorPageFetcher,
  type PaginatorOptions,
  type PaginatorStats,
} from "./pagination.js";

// ── Streaming ───────────────────────────────────────────────────────────────
export {
  StreamManager,
  parseNDJSONStream,
  collectStream,
  takeStream,
  filterStream,
  mapStream,
  type StreamEvent,
  type StreamDelta,
  type StreamManagerOptions,
  type StreamStats,
} from "./streaming.js";

// ── Webhooks ────────────────────────────────────────────────────────────────
export {
  WebhookManager,
  verifyWebhookSignature,
  type Webhook,
  type WebhookCreate,
  type WebhookUpdate,
  type WebhookDelivery,
  type WebhookPayload,
  type WebhookEvent,
} from "./webhooks.js";

// ── Batch ───────────────────────────────────────────────────────────────────
export {
  BatchRunner,
  type BatchOperation,
  type BatchResultItem,
  type BatchResults,
  type BatchRunnerOptions,
  type BatchOperationType,
  type BatchOperationAction,
} from "./batch.js";

// ── Utils ───────────────────────────────────────────────────────────────────
export {
  sleep,
  retry,
  withTimeout,
  deepMerge,
  pick,
  omit,
  isPlainObject,
  deepFreeze,
  debounce,
  throttle,
  generateId,
  generateUUID,
  sha256,
  validateEmail,
  validateUrl,
  truncate,
  toSnakeCase,
  toCamelCase,
  keysToSnakeCase,
  keysToCamelCase,
  isDefined,
  isNonEmptyString,
  isPositiveInteger,
} from "./utils.js";
