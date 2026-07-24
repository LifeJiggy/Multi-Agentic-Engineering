/**
 * Webhook management for the Multi-Agent Engineering System SDK.
 *
 * Register, verify, and manage webhook subscriptions for real-time
 * event notifications from the API.
 *
 * @example
 * ```ts
 * import { WebhookManager } from "@multi-agent/sdk";
 *
 * const manager = new WebhookManager(client);
 *
 * // Register a webhook
 * const webhook = await manager.create({
 *   url: "https://myapp.com/webhooks/agent",
 *   events: ["agent.completed", "eval.completed"],
 *   secret: "whsec_...",
 * });
 *
 * // Verify an incoming webhook signature
 * const isValid = manager.verifySignature(payload, signature, webhook.secret);
 * ```
 */

import type { MultiAgentClient } from "./client.js";
import { WebhookError } from "./errors.js";
import { generateId } from "./utils.js";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type WebhookEvent =
  | "agent.created"
  | "agent.updated"
  | "agent.deleted"
  | "agent.started"
  | "agent.completed"
  | "agent.failed"
  | "graph.created"
  | "graph.updated"
  | "graph.executed"
  | "graph.completed"
  | "graph.failed"
  | "eval.created"
  | "eval.completed"
  | "eval.failed"
  | "prompt.created"
  | "prompt.updated"
  | "prompt.versioned"
  | "memory.created"
  | "memory.updated"
  | "memory.deleted"
  | "task.created"
  | "task.updated"
  | "task.completed"
  | "task.failed"
  | "loop.started"
  | "loop.iteration"
  | "loop.completed"
  | "loop.failed"
  | "skill.installed"
  | "skill.executed"
  | "self_evolution.proposed"
  | "self_evolution.applied"
  | "self_evolution.reverted"
  | "*";

export interface Webhook {
  id: string;
  url: string;
  events: WebhookEvent[];
  secret: string;
  active: boolean;
  description?: string;
  headers?: Record<string, string>;
  retryPolicy?: {
    maxRetries: number;
    backoffMs: number;
  };
  createdAt: string;
  updatedAt: string;
}

export interface WebhookCreate {
  url: string;
  events: WebhookEvent[];
  secret?: string;
  description?: string;
  headers?: Record<string, string>;
  retryPolicy?: {
    maxRetries: number;
    backoffMs: number;
  };
}

export interface WebhookUpdate {
  url?: string;
  events?: WebhookEvent[];
  active?: boolean;
  description?: string;
  headers?: Record<string, string>;
}

export interface WebhookDelivery {
  id: string;
  webhookId: string;
  event: WebhookEvent;
  status: "pending" | "success" | "failed" | "retrying";
  statusCode?: number;
  response?: string;
  attempts: number;
  nextRetryAt?: string;
  createdAt: string;
  completedAt?: string;
}

export interface WebhookPayload {
  event: WebhookEvent;
  timestamp: string;
  data: unknown;
  webhookId: string;
  deliveryId: string;
}

// ---------------------------------------------------------------------------
// HMAC signature verification
// ---------------------------------------------------------------------------

/**
 * Verify a webhook HMAC-SHA256 signature.
 *
 * @param payload - Raw request body.
 * @param signature - Signature from the webhook header.
 * @param secret - Webhook signing secret.
 * @param tolerance - Maximum age in seconds (default 300).
 * @returns `true` if the signature is valid.
 */
export async function verifyWebhookSignature(
  payload: string | Uint8Array,
  signature: string,
  secret: string,
  tolerance = 300,
): Promise<boolean> {
  // Support both "sha256=..." and raw hex signatures
  const cleanSig = signature.startsWith("sha256=") ? signature.slice(7) : signature;

  // Parse timestamp from signature header if present
  const parts = cleanSig.split(",");
  let timestamp: number | undefined;
  let sigHex = parts[0];

  for (const part of parts) {
    const [key, value] = part.split("=");
    if (key === "t" && value) {
      timestamp = Number(value);
    } else if (key === "v1" || (!key && value)) {
      sigHex = value ?? part;
    }
  }

  // Check timestamp tolerance
  if (timestamp !== undefined) {
    const age = Math.floor(Date.now() / 1000) - timestamp;
    if (age > tolerance) return false;
  }

  // Compute HMAC-SHA256
  const encoder = new TextEncoder();
  const key = await crypto.subtle.importKey(
    "raw",
    encoder.encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );

  const body = typeof payload === "string" ? encoder.encode(payload) : payload;
  const signatureBuffer = await crypto.subtle.sign("HMAC", key, body);
  const expected = Array.from(new Uint8Array(signatureBuffer))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");

  // Constant-time comparison
  if (sigHex.length !== expected.length) return false;
  let result = 0;
  for (let i = 0; i < sigHex.length; i++) {
    result |= sigHex.charCodeAt(i) ^ expected.charCodeAt(i);
  }
  return result === 0;
}

// ---------------------------------------------------------------------------
// Webhook manager
// ---------------------------------------------------------------------------

/**
 * Manage webhook registrations and deliveries.
 */
export class WebhookManager {
  private readonly client: MultiAgentClient;

  constructor(client: MultiAgentClient) {
    this.client = client;
  }

  /**
   * List all registered webhooks.
   *
   * @param params - Optional filtering.
   * @returns List of webhooks.
   */
  async list(params?: { active?: boolean; event?: WebhookEvent }): Promise<Webhook[]> {
    const query = new URLSearchParams();
    if (params?.active !== undefined) query.set("active", String(params.active));
    if (params?.event) query.set("event", params.event);

    const qs = query.toString();
    const response = await this.client.request<Webhook[]>(
      "GET",
      `/api/webhooks${qs ? `?${qs}` : ""}`,
    );
    return response;
  }

  /**
   * Get a webhook by ID.
   */
  async get(webhookId: string): Promise<Webhook> {
    return this.client.request<Webhook>("GET", `/api/webhooks/${webhookId}`);
  }

  /**
   * Register a new webhook.
   *
   * @param payload - Webhook configuration.
   * @returns The created webhook with its signing secret.
   */
  async create(payload: WebhookCreate): Promise<Webhook> {
    if (!payload.url) {
      throw new WebhookError("Webhook URL is required");
    }
    if (!payload.events?.length) {
      throw new WebhookError("At least one event must be specified");
    }
    return this.client.request<Webhook>("POST", "/api/webhooks", { data: payload });
  }

  /**
   * Update a webhook's configuration.
   */
  async update(webhookId: string, payload: WebhookUpdate): Promise<Webhook> {
    return this.client.request<Webhook>("PATCH", `/api/webhooks/${webhookId}`, { data: payload });
  }

  /**
   * Delete a webhook.
   */
  async delete(webhookId: string): Promise<void> {
    await this.client.request<void>("DELETE", `/api/webhooks/${webhookId}`);
  }

  /**
   * Get delivery history for a webhook.
   *
   * @param webhookId - Webhook ID.
   * @param params - Optional filtering.
   * @returns List of deliveries.
   */
  async deliveries(
    webhookId: string,
    params?: { status?: WebhookDelivery["status"]; limit?: number },
  ): Promise<WebhookDelivery[]> {
    const query = new URLSearchParams();
    if (params?.status) query.set("status", params.status);
    if (params?.limit) query.set("limit", String(params.limit));

    const qs = query.toString();
    return this.client.request<WebhookDelivery[]>(
      "GET",
      `/api/webhooks/${webhookId}/deliveries${qs ? `?${qs}` : ""}`,
    );
  }

  /**
   * Manually retry a failed delivery.
   */
  async retryDelivery(webhookId: string, deliveryId: string): Promise<WebhookDelivery> {
    return this.client.request<WebhookDelivery>(
      "POST",
      `/api/webhooks/${webhookId}/deliveries/${deliveryId}/retry`,
    );
  }

  /**
   * Test a webhook by sending a test event.
   */
  async test(webhookId: string, event?: WebhookEvent): Promise<WebhookDelivery> {
    return this.client.request<WebhookDelivery>(
      "POST",
      `/api/webhooks/${webhookId}/test`,
      { data: { event: event ?? "agent.completed" } },
    );
  }

  /**
   * Verify a webhook signature against a payload.
   *
   * @param payload - Raw request body string.
   * @param signature - Signature header value.
   * @param secret - Webhook signing secret.
   * @returns `true` if valid.
   */
  async verifySignature(
    payload: string,
    signature: string,
    secret: string,
  ): Promise<boolean> {
    return verifyWebhookSignature(payload, signature, secret);
  }
}
