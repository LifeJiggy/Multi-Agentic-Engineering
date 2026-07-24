/**
 * Batch operations for the Multi-Agent Engineering System SDK.
 *
 * Execute multiple API operations concurrently with controlled parallelism,
 * error isolation, and result aggregation.
 *
 * @example
 * ```ts
 * import { BatchRunner } from "@multi-agent/sdk";
 *
 * const runner = new BatchRunner(client, { maxConcurrency: 5 });
 *
 * const results = await runner.run([
 *   { operation: "create", type: "prompt", data: { name: "p1", template: "Hi" } },
 *   { operation: "create", type: "prompt", data: { name: "p2", template: "Hello" } },
 *   { operation: "execute", type: "agent", data: { agentId: "a1", inputs: {} } },
 * ]);
 *
 * console.log(`${results.succeeded} succeeded, ${results.failed} failed`);
 * ```
 */

import type { MultiAgentClient } from "./client.js";
import { BatchError } from "./errors.js";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type BatchOperationType = "prompt" | "agent" | "graph" | "eval" | "memory" | "task" | "knowledge" | "rule" | "skill" | "model" | "tool" | "loop" | "context";

export type BatchOperationAction = "create" | "update" | "delete" | "get" | "execute" | "list";

export interface BatchOperation {
  id?: string;
  operation: BatchOperationAction;
  type: BatchOperationType;
  targetId?: string;
  data?: Record<string, unknown>;
}

export interface BatchResultItem {
  id: string;
  operation: BatchOperation;
  success: boolean;
  data?: unknown;
  error?: string;
  durationMs: number;
}

export interface BatchResults {
  batchId: string;
  total: number;
  succeeded: number;
  failed: number;
  skipped: number;
  results: BatchResultItem[];
  durationMs: number;
}

export interface BatchRunnerOptions {
  /** Maximum concurrent operations. Default: 5. */
  maxConcurrency?: number;
  /** Continue executing remaining operations after a failure. Default: true. */
  continueOnError?: boolean;
  /** Timeout per individual operation in ms. Default: 30000. */
  operationTimeoutMs?: number;
  /** Delay between operation batches in ms. Default: 0. */
  delayBetweenMs?: number;
  /** Callback invoked after each operation completes. */
  onProgress?: (completed: number, total: number, result: BatchResultItem) => void;
}

// ---------------------------------------------------------------------------
// Batch runner
// ---------------------------------------------------------------------------

/**
 * Execute batch API operations with controlled concurrency.
 */
export class BatchRunner {
  private readonly client: MultiAgentClient;
  private readonly options: Required<BatchRunnerOptions>;

  constructor(client: MultiAgentClient, options?: BatchRunnerOptions) {
    this.client = client;
    this.options = {
      maxConcurrency: options?.maxConcurrency ?? 5,
      continueOnError: options?.continueOnError ?? true,
      operationTimeoutMs: options?.operationTimeoutMs ?? 30_000,
      delayBetweenMs: options?.delayBetweenMs ?? 0,
      onProgress: options?.onProgress ?? (() => {}),
    };
  }

  /**
   * Execute a batch of operations.
   *
   * @param operations - Array of operations to execute.
   * @returns Aggregated results with per-operation outcomes.
   */
  async run(operations: BatchOperation[]): Promise<BatchResults> {
    const batchId = `batch_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
    const startTime = Date.now();
    const results: BatchResultItem[] = [];

    // Assign IDs to operations
    const ops = operations.map((op, i) => ({
      ...op,
      id: op.id ?? `op_${i}`,
    }));

    // Execute with concurrency control
    const queue = [...ops];
    const running: Promise<void>[] = [];

    const executeOp = async (op: BatchOperation & { id: string }) => {
      const opStart = Date.now();
      const result: BatchResultItem = {
        id: op.id,
        operation: op,
        success: false,
        durationMs: 0,
      };

      try {
        const data = await this.executeWithTimeout(
          () => this.executeOperation(op),
          this.options.operationTimeoutMs,
        );
        result.success = true;
        result.data = data;
      } catch (err) {
        result.success = false;
        result.error = err instanceof Error ? err.message : String(err);
        if (!this.options.continueOnError) {
          throw new BatchError(`Batch operation ${op.id} failed: ${result.error}`, {
            batchId,
            failedItems: 1,
          });
        }
      } finally {
        result.durationMs = Date.now() - opStart;
        results.push(result);
        this.options.onProgress(results.length, ops.length, result);
      }
    };

    while (queue.length > 0 || running.length > 0) {
      // Fill concurrency slots
      while (running.length < this.options.maxConcurrency && queue.length > 0) {
        const op = queue.shift()!;
        const promise = executeOp(op).then(() => {
          const idx = running.indexOf(promise);
          if (idx >= 0) running.splice(idx, 1);
        });
        running.push(promise);
      }

      // Wait for at least one to finish
      if (running.length > 0) {
        await Promise.race(running);
      }

      // Optional delay between batches
      if (this.options.delayBetweenMs > 0 && running.length === 0 && queue.length > 0) {
        await new Promise((r) => setTimeout(r, this.options.delayBetweenMs));
      }
    }

    // Wait for all remaining
    await Promise.allSettled(running);

    const succeeded = results.filter((r) => r.success).length;
    const failed = results.filter((r) => !r.success).length;

    return {
      batchId,
      total: ops.length,
      succeeded,
      failed,
      skipped: 0,
      results,
      durationMs: Date.now() - startTime,
    };
  }

  /**
   * Execute a batch of operations and return only successful results.
   */
  async runSuccessful(operations: BatchOperation[]): Promise<unknown[]> {
    const results = await this.run(operations);
    return results.results.filter((r) => r.success).map((r) => r.data);
  }

  /**
   * Count operations by type.
   */
  static summarize(operations: BatchOperation[]): Record<BatchOperationType, number> {
    const summary: Record<string, number> = {};
    for (const op of operations) {
      summary[op.type] = (summary[op.type] ?? 0) + 1;
    }
    return summary as Record<BatchOperationType, number>;
  }

  private async executeWithTimeout<T>(fn: () => Promise<T>, timeoutMs: number): Promise<T> {
    return new Promise<T>((resolve, reject) => {
      const timer = setTimeout(() => {
        reject(new Error(`Operation timed out after ${timeoutMs}ms`));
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

  private async executeOperation(op: BatchOperation): Promise<unknown> {
    const { operation, type, targetId, data } = op;

    switch (type) {
      case "prompt": {
        switch (operation) {
          case "create": return this.client.prompts.create(data as any);
          case "update": return this.client.prompts.update(targetId!, data as any);
          case "delete": return this.client.prompts.delete(targetId!);
          case "get": return this.client.prompts.get(targetId!);
          case "list": return this.client.prompts.list(data as any);
          default: throw new Error(`Unsupported operation: ${operation}`);
        }
      }
      case "agent": {
        switch (operation) {
          case "create": return this.client.agents.create(data as any);
          case "update": return this.client.agents.update(targetId!, data as any);
          case "delete": return this.client.agents.delete(targetId!);
          case "get": return this.client.agents.get(targetId!);
          case "execute": return this.client.agents.execute(data as any);
          case "list": return this.client.agents.list(data as any);
          default: throw new Error(`Unsupported operation: ${operation}`);
        }
      }
      case "graph": {
        switch (operation) {
          case "create": return this.client.graphs.create(data as any);
          case "update": return this.client.graphs.update(targetId!, data as any);
          case "delete": return this.client.graphs.delete(targetId!);
          case "get": return this.client.graphs.get(targetId!);
          case "execute": return this.client.graphs.execute(targetId!, data as any);
          case "list": return this.client.graphs.list(data as any);
          default: throw new Error(`Unsupported operation: ${operation}`);
        }
      }
      case "eval": {
        switch (operation) {
          case "create": return this.client.evals.create(data as any);
          case "delete": return this.client.evals.delete(targetId!);
          case "get": return this.client.evals.get(targetId!);
          case "list": return this.client.evals.list(data as any);
          default: throw new Error(`Unsupported operation: ${operation}`);
        }
      }
      case "memory": {
        switch (operation) {
          case "create": return this.client.memory.create(data as any);
          case "update": return this.client.memory.update(targetId!, data as any);
          case "delete": return this.client.memory.delete(targetId!);
          case "get": return this.client.memory.get(targetId!);
          case "list": return this.client.memory.list(data as any);
          default: throw new Error(`Unsupported operation: ${operation}`);
        }
      }
      case "task": {
        switch (operation) {
          case "create": return this.client.tasks.create(data as any);
          case "update": return this.client.tasks.update(targetId!, data as any);
          case "delete": return this.client.tasks.delete(targetId!);
          case "get": return this.client.tasks.get(targetId!);
          case "list": return this.client.tasks.list(data as any);
          default: throw new Error(`Unsupported operation: ${operation}`);
        }
      }
      case "knowledge": {
        switch (operation) {
          case "create": return this.client.knowledge.create(data as any);
          case "update": return this.client.knowledge.update(targetId!, data as any);
          case "delete": return this.client.knowledge.delete(targetId!);
          case "get": return this.client.knowledge.get(targetId!);
          case "list": return this.client.knowledge.list(data as any);
          default: throw new Error(`Unsupported operation: ${operation}`);
        }
      }
      case "rule": {
        switch (operation) {
          case "create": return this.client.rules.create(data as any);
          case "update": return this.client.rules.update(targetId!, data as any);
          case "delete": return this.client.rules.delete(targetId!);
          case "get": return this.client.rules.get(targetId!);
          case "list": return this.client.rules.list(data as any);
          default: throw new Error(`Unsupported operation: ${operation}`);
        }
      }
      case "skill": {
        switch (operation) {
          case "create": return this.client.skills.create(data as any);
          case "update": return this.client.skills.update(targetId!, data as any);
          case "delete": return this.client.skills.delete(targetId!);
          case "get": return this.client.skills.get(targetId!);
          case "list": return this.client.skills.list(data as any);
          case "execute": return this.client.skills.execute(targetId!, data as any);
          default: throw new Error(`Unsupported operation: ${operation}`);
        }
      }
      case "model": {
        switch (operation) {
          case "create": return this.client.models.create(data as any);
          case "update": return this.client.models.update(targetId!, data as any);
          case "delete": return this.client.models.delete(targetId!);
          case "get": return this.client.models.get(targetId!);
          case "list": return this.client.models.list(data as any);
          default: throw new Error(`Unsupported operation: ${operation}`);
        }
      }
      case "tool": {
        switch (operation) {
          case "create": return this.client.tools.create(data as any);
          case "update": return this.client.tools.update(targetId!, data as any);
          case "delete": return this.client.tools.delete(targetId!);
          case "get": return this.client.tools.get(targetId!);
          case "list": return this.client.tools.list(data as any);
          case "execute": return this.client.tools.execute(targetId!, data as any);
          default: throw new Error(`Unsupported operation: ${operation}`);
        }
      }
      case "loop": {
        switch (operation) {
          case "create": return this.client.loops.create(data as any);
          case "update": return this.client.loops.update(targetId!, data as any);
          case "delete": return this.client.loops.delete(targetId!);
          case "get": return this.client.loops.get(targetId!);
          case "execute": return this.client.loops.start(targetId!, data as any);
          case "list": return this.client.loops.list(data as any);
          default: throw new Error(`Unsupported operation: ${operation}`);
        }
      }
      case "context": {
        switch (operation) {
          case "create": return this.client.context.create(data as any);
          case "update": return this.client.context.update(targetId!, data as any);
          case "delete": return this.client.context.delete(targetId!);
          case "get": return this.client.context.get(targetId!);
          case "list": return this.client.context.list(data as any);
          default: throw new Error(`Unsupported operation: ${operation}`);
        }
      }
      default:
        throw new Error(`Unsupported type: ${type}`);
    }
  }
}
