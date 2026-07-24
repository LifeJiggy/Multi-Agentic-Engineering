/**
 * Shared utility functions for the Multi-Agent Engineering System SDK.
 *
 * Pure functions with no side effects — safe to import individually.
 *
 * @example
 * ```ts
 * import { sleep, retry, deepMerge, generateId } from "@multi-agent/sdk";
 * ```
 */

import { randomBytes, createHash } from "crypto";

// ---------------------------------------------------------------------------
// Async helpers
// ---------------------------------------------------------------------------

/**
 * Sleep for a given number of milliseconds.
 *
 * @param ms - Duration in milliseconds.
 * @returns A promise that resolves after the delay.
 */
export function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * Execute a function with automatic retry and exponential backoff.
 *
 * @param fn - Async function to retry.
 * @param opts - Retry options.
 * @returns The function result.
 * @throws The last error after all retries are exhausted.
 *
 * @example
 * ```ts
 * const data = await retry(
 *   () => client.get("/api/prompts"),
 *   { maxRetries: 3, backoffMs: 500 },
 * );
 * ```
 */
export async function retry<T>(
  fn: () => Promise<T>,
  opts?: {
    maxRetries?: number;
    backoffMs?: number;
    maxBackoffMs?: number;
    onRetry?: (attempt: number, error: Error) => void;
    retryIf?: (error: Error) => boolean;
  },
): Promise<T> {
  const maxRetries = opts?.maxRetries ?? 3;
  const backoffMs = opts?.backoffMs ?? 500;
  const maxBackoffMs = opts?.maxBackoffMs ?? 30_000;

  let lastError: Error | undefined;
  for (let attempt = 0; attempt <= maxRetries; attempt++) {
    try {
      return await fn();
    } catch (err) {
      lastError = err instanceof Error ? err : new Error(String(err));

      if (attempt >= maxRetries) break;
      if (opts?.retryIf && !opts.retryIf(lastError)) break;

      opts?.onRetry?.(attempt + 1, lastError);
      const delay = Math.min(backoffMs * Math.pow(2, attempt), maxBackoffMs);
      const jitter = delay * (0.5 + Math.random() * 0.5);
      await sleep(jitter);
    }
  }

  throw lastError ?? new Error("retry: all attempts failed");
}

/**
 * Execute a function with a timeout.
 *
 * @param fn - Async function to execute.
 * @param timeoutMs - Maximum time in milliseconds.
 * @param label - Optional label for error messages.
 * @returns The function result.
 * @throws TimeoutError if the function does not complete in time.
 *
 * @example
 * ```ts
 * const result = await withTimeout(
 *   () => fetch("https://api.example.com/data"),
 *   5000,
 *   "fetch-data",
 * );
 * ```
 */
export async function withTimeout<T>(
  fn: () => Promise<T>,
  timeoutMs: number,
  label?: string,
): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => {
      reject(new Error(`Timeout after ${timeoutMs}ms${label ? ` (${label})` : ""}`));
    }, timeoutMs);

    fn()
      .then((result) => {
        clearTimeout(timer);
        resolve(result);
      })
      .catch((err) => {
        clearTimeout(timer);
        reject(err);
      });
  });
}

// ---------------------------------------------------------------------------
// Object helpers
// ---------------------------------------------------------------------------

/**
 * Deep merge two objects. Arrays are replaced, not concatenated.
 *
 * @param target - Base object.
 * @param source - Override object.
 * @returns Merged object (new reference).
 */
export function deepMerge<T extends Record<string, unknown>>(
  target: T,
  source: Partial<T>,
): T {
  const result: Record<string, unknown> = { ...target };
  for (const [key, value] of Object.entries(source)) {
    if (value === undefined) continue;
    if (
      typeof value === "object" &&
      value !== null &&
      !Array.isArray(value) &&
      typeof result[key] === "object" &&
      result[key] !== null &&
      !Array.isArray(result[key])
    ) {
      result[key] = deepMerge(
        result[key] as Record<string, unknown>,
        value as Record<string, unknown>,
      );
    } else {
      result[key] = value;
    }
  }
  return result as T;
}

/**
 * Pick specified keys from an object.
 *
 * @param obj - Source object.
 * @param keys - Keys to pick.
 * @returns New object with only the picked keys.
 *
 * @example
 * ```ts
 * pick({ a: 1, b: 2, c: 3 }, ["a", "c"]); // { a: 1, c: 3 }
 * ```
 */
export function pick<T extends Record<string, unknown>, K extends keyof T>(
  obj: T,
  keys: K[],
): Pick<T, K> {
  const result = {} as Pick<T, K>;
  for (const key of keys) {
    if (key in obj) {
      result[key] = obj[key];
    }
  }
  return result;
}

/**
 * Omit specified keys from an object.
 *
 * @param obj - Source object.
 * @param keys - Keys to omit.
 * @returns New object without the omitted keys.
 *
 * @example
 * ```ts
 * omit({ a: 1, b: 2, c: 3 }, ["b"]); // { a: 1, c: 3 }
 * ```
 */
export function omit<T extends Record<string, unknown>, K extends keyof T>(
  obj: T,
  keys: K[],
): Omit<T, K> {
  const keysSet = new Set<string | number | symbol>(keys);
  const result = {} as Record<string, unknown>;
  for (const [key, value] of Object.entries(obj)) {
    if (!keysSet.has(key)) {
      result[key] = value;
    }
  }
  return result as Omit<T, K>;
}

/**
 * Check if a value is a plain object (not an array, null, or other primitive).
 */
export function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Recursively freeze an object (deep freeze).
 */
export function deepFreeze<T extends Record<string, unknown>>(obj: T): Readonly<T> {
  Object.freeze(obj);
  for (const value of Object.values(obj)) {
    if (isPlainObject(value)) {
      deepFreeze(value);
    }
  }
  return obj as Readonly<T>;
}

// ---------------------------------------------------------------------------
// Function helpers
// ---------------------------------------------------------------------------

/**
 * Debounce a function — delays execution until `delayMs` after the last call.
 *
 * @param fn - Function to debounce.
 * @param delayMs - Debounce delay in milliseconds.
 * @returns Debounced function with a `cancel` method.
 */
export function debounce<T extends (...args: unknown[]) => unknown>(
  fn: T,
  delayMs: number,
): T & { cancel: () => void } {
  let timer: ReturnType<typeof setTimeout> | undefined;

  const debounced = ((...args: unknown[]) => {
    if (timer !== undefined) clearTimeout(timer);
    timer = setTimeout(() => fn(...args), delayMs);
  }) as T & { cancel: () => void };

  debounced.cancel = () => {
    if (timer !== undefined) {
      clearTimeout(timer);
      timer = undefined;
    }
  };

  return debounced;
}

/**
 * Throttle a function — executes at most once every `intervalMs`.
 *
 * @param fn - Function to throttle.
 * @param intervalMs - Minimum interval between calls.
 * @returns Throttled function with a `cancel` method.
 */
export function throttle<T extends (...args: unknown[]) => unknown>(
  fn: T,
  intervalMs: number,
): T & { cancel: () => void } {
  let lastCall = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const throttled = ((...args: unknown[]) => {
    const now = Date.now();
    const remaining = intervalMs - (now - lastCall);

    if (remaining <= 0) {
      if (timer !== undefined) {
        clearTimeout(timer);
        timer = undefined;
      }
      lastCall = now;
      fn(...args);
    } else if (timer === undefined) {
      timer = setTimeout(() => {
        lastCall = Date.now();
        timer = undefined;
        fn(...args);
      }, remaining);
    }
  }) as T & { cancel: () => void };

  throttled.cancel = () => {
    if (timer !== undefined) {
      clearTimeout(timer);
      timer = undefined;
    }
  };

  return throttled;
}

// ---------------------------------------------------------------------------
// ID & validation helpers
// ---------------------------------------------------------------------------

/**
 * Generate a cryptographically random ID string.
 *
 * @param length - Number of random bytes (default 16 = 32 hex chars).
 * @returns Hex-encoded random string.
 */
export function generateId(length = 16): string {
  return randomBytes(length).toString("hex");
}

/**
 * Generate a UUID v4 string.
 */
export function generateUUID(): string {
  const bytes = randomBytes(16);
  bytes[6] = (bytes[6] & 0x0f) | 0x40; // version 4
  bytes[8] = (bytes[8] & 0x3f) | 0x80; // variant 1
  const hex = bytes.toString("hex");
  return [
    hex.slice(0, 8),
    hex.slice(8, 12),
    hex.slice(12, 16),
    hex.slice(16, 20),
    hex.slice(20),
  ].join("-");
}

/**
 * Create a SHA-256 hash of a string.
 *
 * @param input - String to hash.
 * @returns Hex-encoded hash.
 */
export function sha256(input: string): string {
  return createHash("sha256").update(input).digest("hex");
}

/**
 * Validate an email address format.
 *
 * @param email - Email to validate.
 * @returns `true` if the email format is valid.
 */
export function validateEmail(email: string): boolean {
  const re = /^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$/;
  return re.test(email);
}

/**
 * Validate a URL format.
 *
 * @param url - URL to validate.
 * @returns `true` if the URL format is valid.
 */
export function validateUrl(url: string): boolean {
  try {
    new URL(url);
    return true;
  } catch {
    return false;
  }
}

// ---------------------------------------------------------------------------
// String helpers
// ---------------------------------------------------------------------------

/**
 * Truncate a string to a maximum length, appending "..." if truncated.
 */
export function truncate(str: string, maxLength: number): string {
  if (str.length <= maxLength) return str;
  return str.slice(0, maxLength - 3) + "...";
}

/**
 * Convert a string to snake_case.
 */
export function toSnakeCase(str: string): string {
  return str
    .replace(/([A-Z])/g, "_$1")
    .toLowerCase()
    .replace(/^_/, "")
    .replace(/__/g, "_");
}

/**
 * Convert a string to camelCase.
 */
export function toCamelCase(str: string): string {
  return str
    .replace(/[-_\s]+(.)/g, (_, c: string) => c.toUpperCase())
    .replace(/^(.)/, (_, c: string) => c.toLowerCase());
}

/**
 * Convert an object's keys to snake_case recursively.
 */
export function keysToSnakeCase(obj: Record<string, unknown>): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(obj)) {
    const newKey = toSnakeCase(key);
    if (isPlainObject(value)) {
      result[newKey] = keysToSnakeCase(value as Record<string, unknown>);
    } else if (Array.isArray(value)) {
      result[newKey] = value.map((item) =>
        isPlainObject(item) ? keysToSnakeCase(item as Record<string, unknown>) : item,
      );
    } else {
      result[newKey] = value;
    }
  }
  return result;
}

/**
 * Convert an object's keys to camelCase recursively.
 */
export function keysToCamelCase(obj: Record<string, unknown>): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(obj)) {
    const newKey = toCamelCase(key);
    if (isPlainObject(value)) {
      result[newKey] = keysToCamelCase(value as Record<string, unknown>);
    } else if (Array.isArray(value)) {
      result[newKey] = value.map((item) =>
        isPlainObject(item) ? keysToCamelCase(item as Record<string, unknown>) : item,
      );
    } else {
      result[newKey] = value;
    }
  }
  return result;
}

// ---------------------------------------------------------------------------
// Type guards
// ---------------------------------------------------------------------------

/**
 * Type guard: check if a value is not null or undefined.
 */
export function isDefined<T>(value: T | null | undefined): value is T {
  return value !== null && value !== undefined;
}

/**
 * Type guard: check if a value is a non-empty string.
 */
export function isNonEmptyString(value: unknown): value is string {
  return typeof value === "string" && value.length > 0;
}

/**
 * Type guard: check if a value is a positive integer.
 */
export function isPositiveInteger(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value > 0;
}
