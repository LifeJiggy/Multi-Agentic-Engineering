/**
 * SDK configuration management.
 *
 * Provides a validated, environment-aware configuration system with
 * sensible defaults and runtime validation via Zod.
 *
 * @example
 * ```ts
 * import { loadConfig, SDKConfig } from "@multi-agent/sdk";
 *
 * const config = loadConfig({
 *   baseUrl: process.env.MULTI_AGENT_URL,
 *   apiKey: process.env.MULTI_AGENT_API_KEY,
 * });
 * ```
 */

import { z } from "zod";

// ---------------------------------------------------------------------------
// Zod schemas
// ---------------------------------------------------------------------------

export const retryConfigSchema = z.object({
  maxRetries: z.number().min(0).max(10).default(3),
  backoffMs: z.number().min(100).max(60_000).default(500),
  maxBackoffMs: z.number().min(1_000).max(300_000).default(30_000),
  retryableStatuses: z.array(z.number()).default([429, 500, 502, 503, 504]),
});
export type RetryConfig = z.infer<typeof retryConfigSchema>;

export const authConfigSchema = z.discriminatedUnion("type", [
  z.object({
    type: z.literal("api-key"),
    apiKey: z.string().min(1),
    headerName: z.string().default("Authorization"),
    headerPrefix: z.string().default("Bearer "),
  }),
  z.object({
    type: z.literal("jwt"),
    accessToken: z.string().min(1),
    refreshToken: z.string().optional(),
    refreshEndpoint: z.string().optional(),
    tokenEndpoint: z.string().optional(),
    clientId: z.string().optional(),
    clientSecret: z.string().optional(),
    autoRefresh: z.boolean().default(true),
    refreshBufferMs: z.number().min(0).default(60_000),
  }),
  z.object({
    type: z.literal("none"),
  }),
]);
export type AuthConfig = z.infer<typeof authConfigSchema>;

export const rateLimitConfigSchema = z.object({
  enabled: z.boolean().default(true),
  maxConcurrent: z.number().min(1).max(100).default(10),
  windowMs: z.number().min(1_000).max(600_000).default(60_000),
  maxPerWindow: z.number().min(1).max(10_000).default(100),
});
export type RateLimitConfig = z.infer<typeof rateLimitConfigSchema>;

export const circuitBreakerConfigSchema = z.object({
  enabled: z.boolean().default(false),
  failureThreshold: z.number().min(1).max(100).default(5),
  resetTimeoutMs: z.number().min(1_000).max(600_000).default(30_000),
  halfOpenMaxAttempts: z.number().min(1).max(10).default(3),
});
export type CircuitBreakerConfig = z.infer<typeof circuitBreakerConfigSchema>;

export const loggingConfigSchema = z.object({
  level: z.enum(["debug", "info", "warn", "error", "none"]).default("warn"),
  redactHeaders: z
    .array(z.string())
    .default(["Authorization", "Cookie", "Set-Cookie"]),
  redactBody: z.array(z.string()).default([]),
});
export type LoggingConfig = z.infer<typeof loggingConfigSchema>;

export const sdkConfigSchema = z.object({
  baseUrl: z.string().url().default("http://localhost:8000"),
  auth: authConfigSchema.default({ type: "none" }),
  timeout: z.number().min(1_000).max(600_000).default(30_000),
  headers: z.record(z.string()).default({}),
  retry: retryConfigSchema.default({}),
  rateLimit: rateLimitConfigSchema.default({}),
  circuitBreaker: circuitBreakerConfigSchema.default({}),
  logging: loggingConfigSchema.default({}),
  userAgent: z.string().default("multi-agent-sdk-typescript/0.2.0"),
});
export type SDKConfig = z.infer<typeof sdkConfigSchema>;

export type SDKConfigInput = z.input<typeof sdkConfigSchema>;

// ---------------------------------------------------------------------------
// Environment-based loading
// ---------------------------------------------------------------------------

interface EnvMapping {
  MULTI_AGENT_BASE_URL?: string;
  MULTI_AGENT_API_KEY?: string;
  MULTI_AGENT_ACCESS_TOKEN?: string;
  MULTI_AGENT_TIMEOUT?: string;
  MULTI_AGENT_MAX_RETRIES?: string;
  MULTI_AGENT_LOG_LEVEL?: string;
  MULTI_AGENT_RATE_LIMIT_MAX?: string;
}

/**
 * Load configuration from environment variables, merged with explicit overrides.
 *
 * Environment variables:
 * - `MULTI_AGENT_BASE_URL` — API base URL
 * - `MULTI_AGENT_API_KEY` — API key for authentication
 * - `MULTI_AGENT_ACCESS_TOKEN` — JWT access token
 * - `MULTI_AGENT_TIMEOUT` — Request timeout in ms
 * - `MULTI_AGENT_MAX_RETRIES` — Maximum retry attempts
 * - `MULTI_AGENT_LOG_LEVEL` — Logging level
 * - `MULTI_AGENT_RATE_LIMIT_MAX` — Max requests per window
 *
 * @param overrides - Explicit config values that take precedence over env vars.
 * @returns Validated, fully-resolved configuration.
 * @throws z.ZodError if the combined config is invalid.
 *
 * @example
 * ```ts
 * // Pure env-based config
 * const config = loadConfig();
 *
 * // Env + overrides
 * const config = loadConfig({ baseUrl: "https://api.example.com" });
 * ```
 */
export function loadConfig(overrides?: SDKConfigInput): SDKConfig {
  const env: EnvMapping = typeof process !== "undefined" ? (process.env as EnvMapping) : {};

  const envBased: SDKConfigInput = {
    baseUrl: env.MULTI_AGENT_BASE_URL,
    timeout: env.MULTI_AGENT_TIMEOUT ? Number(env.MULTI_AGENT_TIMEOUT) : undefined,
    retry: env.MULTI_AGENT_MAX_RETRIES
      ? { maxRetries: Number(env.MULTI_AGENT_MAX_RETRIES) }
      : undefined,
    logging: env.MULTI_AGENT_LOG_LEVEL
      ? { level: env.MULTI_AGENT_LOG_LEVEL as SDKConfig["logging"]["level"] }
      : undefined,
    rateLimit: env.MULTI_AGENT_RATE_LIMIT_MAX
      ? { maxPerWindow: Number(env.MULTI_AGENT_RATE_LIMIT_MAX) }
      : undefined,
  };

  // Determine auth from env if not overridden
  let auth: SDKConfigInput["auth"];
  if (overrides?.auth) {
    auth = overrides.auth;
  } else if (env.MULTI_AGENT_ACCESS_TOKEN) {
    auth = { type: "jwt", accessToken: env.MULTI_AGENT_ACCESS_TOKEN };
  } else if (env.MULTI_AGENT_API_KEY) {
    auth = { type: "api-key", apiKey: env.MULTI_AGENT_API_KEY };
  }

  const merged: SDKConfigInput = {
    ...envBased,
    ...(auth ? { auth } : {}),
    ...overrides,
  };

  // Clean up undefined values so Zod defaults apply
  const cleaned = Object.fromEntries(
    Object.entries(merged).filter(([, v]) => v !== undefined),
  ) as SDKConfigInput;

  return sdkConfigSchema.parse(cleaned);
}

// ---------------------------------------------------------------------------
// Config validation helpers
// ---------------------------------------------------------------------------

/**
 * Validate a partial config input without applying defaults.
 * Useful for validating user-provided config before merging.
 *
 * @param input - Partial config to validate.
 * @returns Validation result with either parsed data or errors.
 */
export function validateConfig(
  input: Partial<SDKConfigInput>,
): { success: true; data: SDKConfigInput } | { success: false; errors: z.ZodError } {
  const result = sdkConfigSchema.partial().safeParse(input);
  if (result.success) {
    return { success: true, data: result.data };
  }
  return { success: false, errors: result.error };
}

/**
 * Merge two config objects deeply, with the second taking precedence.
 * Arrays are replaced, not concatenated.
 */
export function mergeConfig(
  base: SDKConfigInput,
  override: Partial<SDKConfigInput>,
): SDKConfigInput {
  const merged: Record<string, unknown> = { ...base };
  for (const [key, value] of Object.entries(override)) {
    if (value === undefined) continue;
    if (
      typeof value === "object" &&
      value !== null &&
      !Array.isArray(value) &&
      typeof merged[key] === "object" &&
      merged[key] !== null &&
      !Array.isArray(merged[key])
    ) {
      merged[key] = { ...(merged[key] as Record<string, unknown>), ...value };
    } else {
      merged[key] = value;
    }
  }
  return merged as SDKConfigInput;
}
