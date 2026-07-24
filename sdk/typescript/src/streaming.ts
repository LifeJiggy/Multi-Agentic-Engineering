/**
 * Streaming support for the Multi-Agent Engineering System SDK.
 *
 * Provides SSE parsing, async generator wrappers, event filtering,
 * and reconnection logic for streaming agent responses.
 *
 * @example
 * ```ts
 * import { StreamManager, StreamEvent } from "@multi-agent/sdk";
 *
 * const stream = new StreamManager("http://localhost:8000/api/agents/execute", {
 *   method: "POST",
 *   headers: { Authorization: "Bearer sk-..." },
 *   body: JSON.stringify({ agentId: "a1", inputs: {}, stream: true }),
 * });
 *
 * for await (const event of stream) {
 *   if (event.type === "delta") {
 *     process.stdout.write(event.data.delta ?? "");
 *   }
 * }
 * ```
 */

import { TimeoutError, NetworkError } from "./errors.js";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface StreamEvent<T = unknown> {
  type: string;
  data: T;
  id?: string;
  retry?: number;
  timestamp?: number;
}

export interface StreamDelta {
  executionId: string;
  delta?: string;
  toolCall?: {
    toolName: string;
    arguments: Record<string, unknown>;
  };
  finished: boolean;
  error?: string;
}

export interface StreamManagerOptions {
  method?: string;
  headers?: Record<string, string>;
  body?: string;
  timeoutMs?: number;
  /** Maximum number of reconnection attempts. Default: 3. */
  maxReconnects?: number;
  /** Delay between reconnection attempts in ms. Default: 1000. */
  reconnectDelayMs?: number;
  /** Maximum delay between reconnection attempts. Default: 30000. */
  maxReconnectDelayMs?: number;
  /** Event types to include. If empty, all events are included. */
  eventFilter?: string[];
  /** SSE endpoint (default: URL provided in constructor). */
  signal?: AbortSignal;
}

export interface StreamStats {
  eventsReceived: number;
  bytesReceived: number;
  reconnects: number;
  durationMs: number;
  errors: number;
}

// ---------------------------------------------------------------------------
// SSE line parser
// ---------------------------------------------------------------------------

/**
 * Parse a single SSE event from raw text lines.
 */
function parseSSEEvent(lines: string[]): StreamEvent | null {
  const event: Partial<StreamEvent> = {};
  const dataLines: string[] = [];

  for (const line of lines) {
    if (line.startsWith("event:")) {
      event.type = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trim());
    } else if (line.startsWith("id:")) {
      event.id = line.slice(3).trim();
    } else if (line.startsWith("retry:")) {
      event.retry = Number(line.slice(6).trim());
    }
  }

  if (dataLines.length === 0) return null;

  const dataStr = dataLines.join("\n");
  event.type = event.type ?? "message";
  event.timestamp = Date.now();

  try {
    event.data = JSON.parse(dataStr);
  } catch {
    event.data = dataStr;
  }

  return event as StreamEvent;
}

// ---------------------------------------------------------------------------
// Stream manager
// ---------------------------------------------------------------------------

/**
 * Manage an SSE or NDJSON stream with reconnection and event filtering.
 *
 * Implements AsyncIterable for easy `for await...of` consumption.
 */
export class StreamManager<T = StreamDelta> implements AsyncIterable<StreamEvent<T>> {
  private readonly url: string;
  private readonly options: StreamManagerOptions;
  private aborted = false;
  private abortController: AbortController | null = null;
  private stats: StreamStats = {
    eventsReceived: 0,
    bytesReceived: 0,
    reconnects: 0,
    durationMs: 0,
    errors: 0,
  };

  constructor(url: string, options?: StreamManagerOptions) {
    this.url = url;
    this.options = options ?? {};
  }

  [Symbol.asyncIterator](): AsyncIterator<StreamEvent<T>> {
    return this.iterate();
  }

  /**
   * Abort the stream and stop reconnection.
   */
  abort(): void {
    this.aborted = true;
    this.abortController?.abort();
  }

  /**
   * Get statistics about the stream.
   */
  getStats(): StreamStats {
    return { ...this.stats };
  }

  private async *iterate(): AsyncGenerator<StreamEvent<T>> {
    const maxReconnects = this.options.maxReconnects ?? 3;
    const reconnectDelay = this.options.reconnectDelayMs ?? 1000;
    const maxReconnectDelay = this.options.maxReconnectDelayMs ?? 30_000;
    const eventFilter = new Set(this.options.eventFilter ?? []);
    const startTime = Date.now();
    let reconnectCount = 0;

    while (!this.aborted) {
      const startConnect = Date.now();
      try {
        this.abortController = new AbortController();
        const timeoutId = this.options.timeoutMs
          ? setTimeout(() => this.abortController?.abort(), this.options.timeoutMs)
          : undefined;

        const response = await fetch(this.url, {
          method: this.options.method ?? "GET",
          headers: this.options.headers,
          body: this.options.body,
          signal: this.abortController.signal,
        });

        if (timeoutId) clearTimeout(timeoutId);

        if (!response.ok) {
          throw new NetworkError(`Stream connection failed: ${response.status} ${response.statusText}`);
        }

        const reader = response.body?.getReader();
        if (!reader) {
          throw new NetworkError("Response body is not readable");
        }

        const decoder = new TextDecoder();
        let buffer = "";
        let eventBuffer: string[] = [];
        reconnectCount = 0;

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;

          const text = decoder.decode(value, { stream: true });
          this.stats.bytesReceived += text.length;
          buffer += text;

          const lines = buffer.split("\n");
          buffer = lines.pop() ?? "";

          for (const line of lines) {
            if (line.trim() === "") {
              // Empty line = end of event
              const event = parseSSEEvent(eventBuffer);
              eventBuffer = [];
              if (!event) continue;

              this.stats.eventsReceived++;

              if (eventFilter.size === 0 || eventFilter.has(event.type)) {
                yield event as StreamEvent<T>;
              }
            } else {
              eventBuffer.push(line);
            }
          }
        }

        // Process remaining buffer
        if (eventBuffer.length > 0) {
          const event = parseSSEEvent(eventBuffer);
          if (event) {
            this.stats.eventsReceived++;
            if (eventFilter.size === 0 || eventFilter.has(event.type)) {
              yield event as StreamEvent<T>;
            }
          }
        }

        // Stream ended normally
        break;
      } catch (err) {
        if (this.aborted) break;
        this.stats.errors++;

        if (err instanceof DOMException && err.name === "AbortError") {
          break;
        }

        if (reconnectCount >= maxReconnects) {
          throw err instanceof NetworkError
            ? err
            : new NetworkError(`Stream failed after ${maxReconnects} reconnects: ${err}`);
        }

        reconnectCount++;
        this.stats.reconnects = reconnectCount;
        const delay = Math.min(reconnectDelay * Math.pow(2, reconnectCount - 1), maxReconnectDelay);
        await new Promise((resolve) => setTimeout(resolve, delay));
      } finally {
        this.stats.durationMs = Date.now() - startTime;
      }
    }
  }
}

// ---------------------------------------------------------------------------
// NDJSON stream parser
// ---------------------------------------------------------------------------

/**
 * Parse a newline-delimited JSON (NDJSON) stream as an async generator.
 *
 * @param stream - ReadableStream of bytes.
 * @param parser - Optional custom parser for each line.
 * @returns AsyncGenerator of parsed objects.
 */
export async function* parseNDJSONStream<T = unknown>(
  stream: ReadableStream<Uint8Array>,
  parser?: (line: string) => T,
): AsyncGenerator<T> {
  const decoder = new TextDecoder();
  const reader = stream.getReader();
  let buffer = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";

      for (const line of lines) {
        if (!line.trim()) continue;
        if (parser) {
          yield parser(line);
        } else {
          yield JSON.parse(line) as T;
        }
      }
    }

    // Process remaining buffer
    if (buffer.trim()) {
      if (parser) {
        yield parser(buffer);
      } else {
        yield JSON.parse(buffer) as T;
      }
    }
  } finally {
    reader.releaseLock();
  }
}

// ---------------------------------------------------------------------------
// Stream helpers
// ---------------------------------------------------------------------------

/**
 * Collect all items from an async generator into an array.
 */
export async function collectStream<T>(generator: AsyncIterable<T>): Promise<T[]> {
  const items: T[] = [];
  for await (const item of generator) {
    items.push(item);
  }
  return items;
}

/**
 * Take only the first N items from an async generator.
 */
export async function* takeStream<T>(generator: AsyncIterable<T>, count: number): AsyncGenerator<T> {
  let taken = 0;
  for await (const item of generator) {
    if (taken >= count) return;
    yield item;
    taken++;
  }
}

/**
 * Filter items from an async generator.
 */
export async function* filterStream<T>(
  generator: AsyncIterable<T>,
  predicate: (item: T) => boolean,
): AsyncGenerator<T> {
  for await (const item of generator) {
    if (predicate(item)) {
      yield item;
    }
  }
}

/**
 * Map items from an async generator.
 */
export async function* mapStream<T, R>(
  generator: AsyncIterable<T>,
  mapper: (item: T) => R,
): AsyncGenerator<R> {
  for await (const item of generator) {
    yield mapper(item);
  }
}
