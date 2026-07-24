/**
 * Comprehensive error hierarchy for the Multi-Agent Engineering System SDK.
 *
 * All SDK errors extend from `MultiAgentError`, making it easy to catch
 * any SDK-related error with a single handler.
 *
 * @example
 * ```ts
 * import { MultiAgentClient, MultiAgentError, RateLimitError } from "@multi-agent/sdk";
 *
 * try {
 *   await client.agents.execute({ agentId: "x", inputs: {} });
 * } catch (err) {
 *   if (err instanceof RateLimitError) {
 *     console.log(`Rate limited. Retry after ${err.retryAfter}ms`);
 *   } else if (err instanceof MultiAgentError) {
 *     console.log(`SDK error [${err.code}]: ${err.message}`);
 *   }
 * }
 * ```
 */

// ---------------------------------------------------------------------------
// Error codes
// ---------------------------------------------------------------------------

export type ErrorCode =
  | "UNKNOWN"
  | "AUTHENTICATION"
  | "AUTHORIZATION"
  | "RATE_LIMIT"
  | "VALIDATION"
  | "NOT_FOUND"
  | "CONFLICT"
  | "TIMEOUT"
  | "CIRCUIT_BREAKER"
  | "NETWORK"
  | "MODEL"
  | "AGENT"
  | "TOOL"
  | "GRAPH"
  | "EVAL"
  | "MEMORY"
  | "STORAGE"
  | "HOOK"
  | "SKILL"
  | "LOOP"
  | "CONTEXT"
  | "WEBHOOK"
  | "BATCH"
  | "INTERNAL";

// ---------------------------------------------------------------------------
// Base error
// ---------------------------------------------------------------------------

export interface MultiAgentErrorOptions {
  code: ErrorCode;
  statusCode?: number;
  body?: unknown;
  cause?: Error;
  retryable?: boolean;
  metadata?: Record<string, unknown>;
}

/**
 * Base class for all Multi-Agent SDK errors.
 *
 * Every error carries a structured `code` for programmatic matching,
 * an optional HTTP `statusCode`, and a `retryable` flag that the
 * retry layer consults.
 */
export class MultiAgentError extends Error {
  public readonly code: ErrorCode;
  public readonly statusCode?: number;
  public readonly body?: unknown;
  public readonly retryable: boolean;
  public readonly metadata?: Record<string, unknown>;
  public readonly timestamp: string;

  constructor(message: string, opts: MultiAgentErrorOptions) {
    super(message, { cause: opts.cause });
    this.name = "MultiAgentError";
    this.code = opts.code;
    this.statusCode = opts.statusCode;
    this.body = opts.body;
    this.retryable = opts.retryable ?? false;
    this.metadata = opts.metadata;
    this.timestamp = new Date().toISOString();

    // Maintain proper prototype chain for instanceof checks
    Object.setPrototypeOf(this, new.target.prototype);
  }

  toJSON(): Record<string, unknown> {
    return {
      name: this.name,
      code: this.code,
      message: this.message,
      statusCode: this.statusCode,
      retryable: this.retryable,
      timestamp: this.timestamp,
      metadata: this.metadata,
    };
  }
}

// ---------------------------------------------------------------------------
// Authentication errors
// ---------------------------------------------------------------------------

export class AuthenticationError extends MultiAgentError {
  constructor(message: string, opts?: Partial<MultiAgentErrorOptions> & { statusCode?: number }) {
    super(message, {
      code: "AUTHENTICATION",
      statusCode: opts?.statusCode ?? 401,
      retryable: false,
      ...opts,
    });
    this.name = "AuthenticationError";
  }
}

export class AuthorizationError extends MultiAgentError {
  public readonly requiredPermission?: string;

  constructor(
    message: string,
    opts?: Partial<MultiAgentErrorOptions> & {
      statusCode?: number;
      requiredPermission?: string;
    },
  ) {
    super(message, {
      code: "AUTHORIZATION",
      statusCode: opts?.statusCode ?? 403,
      retryable: false,
      ...opts,
    });
    this.name = "AuthorizationError";
    this.requiredPermission = opts?.requiredPermission;
  }
}

// ---------------------------------------------------------------------------
// Rate limiting
// ---------------------------------------------------------------------------

export class RateLimitError extends MultiAgentError {
  public readonly retryAfter?: number;
  public readonly limit?: number;
  public readonly remaining?: number;
  public readonly resetAt?: string;

  constructor(
    message: string,
    opts?: Partial<MultiAgentErrorOptions> & {
      statusCode?: number;
      retryAfter?: number;
      limit?: number;
      remaining?: number;
      resetAt?: string;
    },
  ) {
    super(message, {
      code: "RATE_LIMIT",
      statusCode: opts?.statusCode ?? 429,
      retryable: true,
      ...opts,
    });
    this.name = "RateLimitError";
    this.retryAfter = opts?.retryAfter;
    this.limit = opts?.limit;
    this.remaining = opts?.remaining;
    this.resetAt = opts?.resetAt;
  }
}

// ---------------------------------------------------------------------------
// Validation
// ---------------------------------------------------------------------------

export class ValidationError extends MultiAgentError {
  public readonly fields?: Array<{ field: string; message: string; code?: string }>;

  constructor(
    message: string,
    opts?: Partial<MultiAgentErrorOptions> & {
      statusCode?: number;
      fields?: Array<{ field: string; message: string; code?: string }>;
    },
  ) {
    super(message, {
      code: "VALIDATION",
      statusCode: opts?.statusCode ?? 422,
      retryable: false,
      ...opts,
    });
    this.name = "ValidationError";
    this.fields = opts?.fields;
  }
}

// ---------------------------------------------------------------------------
// Not found
// ---------------------------------------------------------------------------

export class NotFoundError extends MultiAgentError {
  public readonly resourceType?: string;
  public readonly resourceId?: string;

  constructor(
    message: string,
    opts?: Partial<MultiAgentErrorOptions> & {
      statusCode?: number;
      resourceType?: string;
      resourceId?: string;
    },
  ) {
    super(message, {
      code: "NOT_FOUND",
      statusCode: opts?.statusCode ?? 404,
      retryable: false,
      ...opts,
    });
    this.name = "NotFoundError";
    this.resourceType = opts?.resourceType;
    this.resourceId = opts?.resourceId;
  }
}

// ---------------------------------------------------------------------------
// Conflict
// ---------------------------------------------------------------------------

export class ConflictError extends MultiAgentError {
  public readonly conflictingResource?: string;

  constructor(
    message: string,
    opts?: Partial<MultiAgentErrorOptions> & {
      statusCode?: number;
      conflictingResource?: string;
    },
  ) {
    super(message, {
      code: "CONFLICT",
      statusCode: opts?.statusCode ?? 409,
      retryable: false,
      ...opts,
    });
    this.name = "ConflictError";
    this.conflictingResource = opts?.conflictingResource;
  }
}

// ---------------------------------------------------------------------------
// Timeout
// ---------------------------------------------------------------------------

export class TimeoutError extends MultiAgentError {
  public readonly timeoutMs: number;

  constructor(
    message: string,
    opts?: Partial<MultiAgentErrorOptions> & { timeoutMs?: number },
  ) {
    super(message, {
      code: "TIMEOUT",
      retryable: true,
      ...opts,
    });
    this.name = "TimeoutError";
    this.timeoutMs = opts?.timeoutMs ?? 30_000;
  }
}

// ---------------------------------------------------------------------------
// Circuit breaker
// ---------------------------------------------------------------------------

export class CircuitBreakerError extends MultiAgentError {
  public readonly state: "open" | "half-open";
  public readonly failureCount: number;
  public readonly resetAt: Date;

  constructor(
    message: string,
    opts: Partial<MultiAgentErrorOptions> & {
      state: "open" | "half-open";
      failureCount: number;
      resetAtMs: number;
    },
  ) {
    super(message, {
      code: "CIRCUIT_BREAKER",
      retryable: true,
      ...opts,
    });
    this.name = "CircuitBreakerError";
    this.state = opts.state;
    this.failureCount = opts.failureCount;
    this.resetAt = new Date(opts.resetAtMs);
  }
}

// ---------------------------------------------------------------------------
// Network
// ---------------------------------------------------------------------------

export class NetworkError extends MultiAgentError {
  public readonly originalError?: Error;

  constructor(message: string, opts?: Partial<MultiAgentErrorOptions> & { cause?: Error }) {
    super(message, {
      code: "NETWORK",
      retryable: true,
      ...opts,
    });
    this.name = "NetworkError";
    this.originalError = opts?.cause;
  }
}

// ---------------------------------------------------------------------------
// Domain-specific errors
// ---------------------------------------------------------------------------

export class ModelError extends MultiAgentError {
  public readonly modelId?: string;
  public readonly provider?: string;

  constructor(
    message: string,
    opts?: Partial<MultiAgentErrorOptions> & {
      modelId?: string;
      provider?: string;
      statusCode?: number;
    },
  ) {
    super(message, {
      code: "MODEL",
      retryable: opts?.statusCode !== undefined && opts.statusCode >= 500,
      ...opts,
    });
    this.name = "ModelError";
    this.modelId = opts?.modelId;
    this.provider = opts?.provider;
  }
}

export class AgentError extends MultiAgentError {
  public readonly agentId?: string;
  public readonly executionId?: string;

  constructor(
    message: string,
    opts?: Partial<MultiAgentErrorOptions> & {
      agentId?: string;
      executionId?: string;
      statusCode?: number;
    },
  ) {
    super(message, {
      code: "AGENT",
      retryable: false,
      ...opts,
    });
    this.name = "AgentError";
    this.agentId = opts?.agentId;
    this.executionId = opts?.executionId;
  }
}

export class ToolError extends MultiAgentError {
  public readonly toolName?: string;

  constructor(
    message: string,
    opts?: Partial<MultiAgentErrorOptions> & { toolName?: string; statusCode?: number },
  ) {
    super(message, {
      code: "TOOL",
      retryable: false,
      ...opts,
    });
    this.name = "ToolError";
    this.toolName = opts?.toolName;
  }
}

export class GraphError extends MultiAgentError {
  public readonly graphId?: string;
  public readonly nodeId?: string;

  constructor(
    message: string,
    opts?: Partial<MultiAgentErrorOptions> & {
      graphId?: string;
      nodeId?: string;
      statusCode?: number;
    },
  ) {
    super(message, {
      code: "GRAPH",
      retryable: false,
      ...opts,
    });
    this.name = "GraphError";
    this.graphId = opts?.graphId;
    this.nodeId = opts?.nodeId;
  }
}

export class EvalError extends MultiAgentError {
  public readonly evalId?: string;

  constructor(
    message: string,
    opts?: Partial<MultiAgentErrorOptions> & { evalId?: string; statusCode?: number },
  ) {
    super(message, {
      code: "EVAL",
      retryable: false,
      ...opts,
    });
    this.name = "EvalError";
    this.evalId = opts?.evalId;
  }
}

export class MemoryError extends MultiAgentError {
  constructor(message: string, opts?: Partial<MultiAgentErrorOptions>) {
    super(message, { code: "MEMORY", ...opts });
    this.name = "MemoryError";
  }
}

export class StorageError extends MultiAgentError {
  constructor(message: string, opts?: Partial<MultiAgentErrorOptions>) {
    super(message, { code: "STORAGE", ...opts });
    this.name = "StorageError";
  }
}

export class HookError extends MultiAgentError {
  public readonly hookId?: string;

  constructor(
    message: string,
    opts?: Partial<MultiAgentErrorOptions> & { hookId?: string },
  ) {
    super(message, { code: "HOOK", ...opts });
    this.name = "HookError";
    this.hookId = opts?.hookId;
  }
}

export class SkillError extends MultiAgentError {
  public readonly skillId?: string;

  constructor(
    message: string,
    opts?: Partial<MultiAgentErrorOptions> & { skillId?: string },
  ) {
    super(message, { code: "SKILL", ...opts });
    this.name = "SkillError";
    this.skillId = opts?.skillId;
  }
}

export class LoopError extends MultiAgentError {
  public readonly loopId?: string;

  constructor(
    message: string,
    opts?: Partial<MultiAgentErrorOptions> & { loopId?: string },
  ) {
    super(message, { code: "LOOP", ...opts });
    this.name = "LoopError";
    this.loopId = opts?.loopId;
  }
}

export class ContextError extends MultiAgentError {
  constructor(message: string, opts?: Partial<MultiAgentErrorOptions>) {
    super(message, { code: "CONTEXT", ...opts });
    this.name = "ContextError";
  }
}

export class WebhookError extends MultiAgentError {
  public readonly webhookId?: string;

  constructor(
    message: string,
    opts?: Partial<MultiAgentErrorOptions> & { webhookId?: string },
  ) {
    super(message, { code: "WEBHOOK", ...opts });
    this.name = "WebhookError";
    this.webhookId = opts?.webhookId;
  }
}

export class BatchError extends MultiAgentError {
  public readonly batchId?: string;
  public readonly failedItems?: number;

  constructor(
    message: string,
    opts?: Partial<MultiAgentErrorOptions> & { batchId?: string; failedItems?: number },
  ) {
    super(message, { code: "BATCH", ...opts });
    this.name = "BatchError";
    this.batchId = opts?.batchId;
    this.failedItems = opts?.failedItems;
  }
}

export class InternalError extends MultiAgentError {
  constructor(message: string, opts?: Partial<MultiAgentErrorOptions>) {
    super(message, {
      code: "INTERNAL",
      statusCode: opts?.statusCode ?? 500,
      retryable: true,
      ...opts,
    });
    this.name = "InternalError";
  }
}

// ---------------------------------------------------------------------------
// Error factory
// ---------------------------------------------------------------------------

/**
 * Build the appropriate SDK error from an HTTP status code and response body.
 *
 * @param statusCode - HTTP status code.
 * @param body - Parsed response body.
 * @param headers - Response headers (for rate-limit info).
 * @returns The matching error subclass.
 */
export function buildError(
  statusCode: number,
  body: unknown,
  headers?: Record<string, string>,
): MultiAgentError {
  const detail =
    typeof body === "object" && body !== null
      ? ((body as Record<string, unknown>).detail ??
        (body as Record<string, unknown>).message ??
        JSON.stringify(body))
      : String(body);

  const msg = String(detail);
  const parsedFields = typeof body === "object" && body !== null
    ? (body as Record<string, unknown>).fields
    : undefined;

  const rateLimitHeaders: {
    retryAfter?: number;
    limit?: number;
    remaining?: number;
    resetAt?: string;
  } = {};

  if (headers) {
    if (headers["retry-after"]) rateLimitHeaders.retryAfter = Number(headers["retry-after"]) * 1000;
    if (headers["x-ratelimit-limit"]) rateLimitHeaders.limit = Number(headers["x-ratelimit-limit"]);
    if (headers["x-ratelimit-remaining"])
      rateLimitHeaders.remaining = Number(headers["x-ratelimit-remaining"]);
    if (headers["x-ratelimit-reset"]) rateLimitHeaders.resetAt = headers["x-ratelimit-reset"];
  }

  switch (statusCode) {
    case 401:
      return new AuthenticationError(msg, { statusCode, body });
    case 403:
      return new AuthorizationError(msg, { statusCode, body });
    case 404:
      return new NotFoundError(msg, { statusCode, body });
    case 409:
      return new ConflictError(msg, { statusCode, body });
    case 422:
      return new ValidationError(msg, {
        statusCode,
        body,
        fields: Array.isArray(parsedFields)
          ? (parsedFields as Array<{ field: string; message: string; code?: string }>)
          : undefined,
      });
    case 429:
      return new RateLimitError(msg, { statusCode, body, ...rateLimitHeaders });
    default:
      if (statusCode >= 500) {
        return new InternalError(msg, { statusCode, body });
      }
      return new MultiAgentError(msg, {
        code: "UNKNOWN",
        statusCode,
        body,
      });
  }
}
