/**
 * Multi-Agent Engineering System API client.
 *
 * Provides a typed client with automatic retries, streaming support,
 * and comprehensive error handling.
 *
 * @example
 * ```ts
 * import { MultiAgentClient, ExecuteRequest } from "@multi-agent/sdk";
 *
 * const client = new MultiAgentClient({
 *   baseUrl: "http://localhost:8000",
 *   apiKey: "sk-...",
 * });
 *
 * // Create a prompt
 * const prompt = await client.prompts.create({
 *   name: "summarizer",
 *   template: "Summarize: {{text}}",
 *   variables: ["text"],
 * });
 *
 * // Execute an agent
 * const result = await client.agents.execute({
 *   agentId: "agent-001",
 *   inputs: { query: "Hello, world!" },
 * });
 * console.log(result.output);
 * ```
 */

import axios, { AxiosInstance, AxiosRequestConfig, AxiosResponse, AxiosError } from "axios";
import type {
  AgentConfig,
  ClientConfig,
  CreateEvalRequest,
  CreateGraphRequest,
  EvalResult,
  ExecuteRequest,
  ExecuteResponse,
  Graph,
  GraphExecutionResult,
  GraphStatus,
  ListParams,
  PaginatedResponse,
  PaginationMeta,
  Prompt,
  PromptCreate,
  PromptUpdate,
  StreamChunk,
  UpdateGraphRequest,
} from "./types.js";
import {
  APIError,
  AuthenticationError,
  ConflictError,
  InternalError,
  NotFoundError,
  RateLimitError,
  SDKError,
  ValidationError,
} from "./types.js";

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const DEFAULT_BASE_URL = "http://localhost:8000";
const DEFAULT_TIMEOUT = 30_000;
const DEFAULT_MAX_RETRIES = 3;
const DEFAULT_RETRY_BACKOFF = 500;
const MAX_RETRY_BACKOFF = 30_000;

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function buildError(statusCode: number, body: unknown): SDKError {
  const detail =
    typeof body === "object" && body !== null
      ? ((body as Record<string, unknown>).detail ??
        (body as Record<string, unknown>).message ??
        JSON.stringify(body))
      : String(body);

  switch (statusCode) {
    case 401:
    case 403:
      return new AuthenticationError(String(detail), { statusCode, body });
    case 404:
      return new NotFoundError(String(detail), { statusCode, body });
    case 409:
      return new ConflictError(String(detail), { statusCode, body });
    case 422:
      return new ValidationError(String(detail), { statusCode, body });
    case 429:
      return new RateLimitError(String(detail), { statusCode, body });
    default:
      if (statusCode >= 500) {
        return new InternalError(String(detail), { statusCode, body });
      }
      return new APIError(String(detail), { statusCode, body });
  }
}

function paramsToQuery(params?: ListParams): Record<string, string> {
  if (!params) return {};
  const q: Record<string, string> = {};
  if (params.page !== undefined && params.page !== 1) q.page = String(params.page);
  if (params.pageSize !== undefined && params.pageSize !== 20)
    q.page_size = String(params.pageSize);
  if (params.sortBy) q.sort_by = params.sortBy;
  if (params.sortOrder) q.sort_order = params.sortOrder;
  if (params.search) q.search = params.search;
  if (params.tags?.length) q.tags = params.tags.join(",");
  return q;
}

function parsePaginated<T>(
  data: unknown,
  mapper: (item: unknown) => T,
): PaginatedResponse<T> {
  const obj = data as Record<string, unknown>;
  const itemsRaw = Array.isArray(obj.items) ? obj.items : (Array.isArray(data) ? data : []);
  const metaRaw = (obj.meta as Record<string, unknown>) ?? {};

  return {
    items: itemsRaw.map(mapper),
    meta: {
      total: (metaRaw.total as number) ?? itemsRaw.length,
      page: (metaRaw.page as number) ?? 1,
      pageSize: (metaRaw.page_size as number) ?? itemsRaw.length,
      totalPages: (metaRaw.total_pages as number) ?? 1,
    },
  };
}

// ---------------------------------------------------------------------------
// Prompt namespace
// ---------------------------------------------------------------------------

class PromptsNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  /**
   * List prompts with optional filtering and pagination.
   *
   * @param params - Filtering, sorting, and pagination parameters.
   * @returns Paginated list of prompts.
   *
   * @example
   * ```ts
   * const result = await client.prompts.list({ search: "code", tags: ["review"] });
   * for (const p of result.items) {
   *   console.log(p.name, p.id);
   * }
   * ```
   */
  async list(params?: ListParams): Promise<PaginatedResponse<Prompt>> {
    const client = await this.http();
    const response = await client.get("/api/prompts", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as Prompt);
  }

  /**
   * Retrieve a prompt by ID.
   *
   * @param promptId - Unique prompt identifier.
   * @returns The prompt resource.
   * @throws NotFoundError if the prompt does not exist.
   *
   * @example
   * ```ts
   * const prompt = await client.prompts.get("prompt-abc123");
   * console.log(prompt.template);
   * ```
   */
  async get(promptId: string): Promise<Prompt> {
    const client = await this.http();
    const response = await client.get(`/api/prompts/${promptId}`);
    return response.data as Prompt;
  }

  /**
   * Create a new prompt.
   *
   * @param payload - Prompt creation payload.
   * @returns The newly created prompt.
   * @throws ValidationError if the payload is invalid.
   *
   * @example
   * ```ts
   * const prompt = await client.prompts.create({
   *   name: "summarizer",
   *   template: "Summarize: {{text}}",
   *   variables: ["text"],
   * });
   * ```
   */
  async create(payload: PromptCreate): Promise<Prompt> {
    const client = await this.http();
    const response = await client.post("/api/prompts", payload);
    return response.data as Prompt;
  }

  /**
   * Update an existing prompt. Only provided fields are changed.
   *
   * @param promptId - ID of the prompt to update.
   * @param payload - Fields to update.
   * @returns The updated prompt.
   * @throws NotFoundError if the prompt does not exist.
   *
   * @example
   * ```ts
   * const updated = await client.prompts.update("prompt-abc123", {
   *   template: "Revised: {{text}}",
   * });
   * ```
   */
  async update(promptId: string, payload: PromptUpdate): Promise<Prompt> {
    const client = await this.http();
    const response = await client.patch(`/api/prompts/${promptId}`, payload);
    return response.data as Prompt;
  }

  /**
   * Delete a prompt.
   *
   * @param promptId - ID of the prompt to delete.
   * @throws NotFoundError if the prompt does not exist.
   *
   * @example
   * ```ts
   * await client.prompts.delete("prompt-abc123");
   * ```
   */
  async delete(promptId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/prompts/${promptId}`);
  }

  /**
   * List all versions of a prompt.
   *
   * @param promptId - ID of the prompt.
   * @returns List of version records.
   *
   * @example
   * ```ts
   * const versions = await client.prompts.versions("prompt-abc123");
   * console.log(`${versions.length} versions available`);
   * ```
   */
  async versions(promptId: string): Promise<Record<string, unknown>[]> {
    const client = await this.http();
    const response = await client.get(`/api/prompts/${promptId}/versions`);
    const data = response.data;
    return Array.isArray(data) ? data : ((data as Record<string, unknown>).items as Record<string, unknown>[]) ?? [];
  }
}

// ---------------------------------------------------------------------------
// Agent namespace
// ---------------------------------------------------------------------------

class AgentsNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  /**
   * List registered agents.
   *
   * @param params - Filtering and pagination parameters.
   * @returns Paginated list of agent configurations.
   *
   * @example
   * ```ts
   * const agents = await client.agents.list();
   * for (const agent of agents.items) {
   *   console.log(agent.name, agent.model);
   * }
   * ```
   */
  async list(params?: ListParams): Promise<PaginatedResponse<AgentConfig>> {
    const client = await this.http();
    const response = await client.get("/api/agents", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as AgentConfig);
  }

  /**
   * Retrieve an agent by ID.
   *
   * @param agentId - Unique agent identifier.
   * @returns The agent configuration.
   * @throws NotFoundError if the agent does not exist.
   *
   * @example
   * ```ts
   * const agent = await client.agents.get("agent-001");
   * console.log(agent.model);
   * ```
   */
  async get(agentId: string): Promise<AgentConfig> {
    const client = await this.http();
    const response = await client.get(`/api/agents/${agentId}`);
    return response.data as AgentConfig;
  }

  /**
   * Execute an agent synchronously.
   *
   * @param request - Execution request with agent ID and inputs.
   * @returns Execution response with output and metadata.
   * @throws APIError if execution fails.
   *
   * @example
   * ```ts
   * const result = await client.agents.execute({
   *   agentId: "agent-001",
   *   inputs: { query: "What is 2+2?" },
   * });
   * console.log(result.output);
   * ```
   */
  async execute(request: ExecuteRequest): Promise<ExecuteResponse> {
    const client = await this.http();
    const response = await client.post("/api/agents/execute", request);
    return response.data as ExecuteResponse;
  }

  /**
   * Execute an agent and stream response chunks.
   *
   * Uses Server-Sent Events (SSE) or newline-delimited JSON to deliver
   * incremental output.
   *
   * @param request - Execution request (stream flag is forced to true).
   * @returns Async iterable of stream chunks.
   *
   * @example
   * ```ts
   * for await (const chunk of client.agents.executeStream({
   *   agentId: "agent-001",
   *   inputs: { query: "Tell me a story" },
   * })) {
   *   if (chunk.delta) process.stdout.write(chunk.delta);
   * }
   * ```
   */
  async *executeStream(request: ExecuteRequest): AsyncGenerator<StreamChunk> {
    const client = await this.http();
    const payload = { ...request, stream: true };

    const response = await client.post("/api/agents/execute", payload, {
      responseType: "stream",
    });

    const stream = response.data as import("stream").Readable;
    let buffer = "";

    for await (const chunk of stream) {
      buffer += chunk.toString();
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";

      for (const line of lines) {
        if (!line.trim()) continue;
        try {
          const parsed = JSON.parse(line) as StreamChunk;
          yield parsed;
          if (parsed.finished) return;
        } catch {
          // Skip malformed lines
        }
      }
    }

    // Process remaining buffer
    if (buffer.trim()) {
      try {
        const parsed = JSON.parse(buffer) as StreamChunk;
        yield parsed;
      } catch {
        // Skip malformed final chunk
      }
    }
  }

  /**
   * Cancel a running execution.
   *
   * @param executionId - ID of the execution to cancel.
   *
   * @example
   * ```ts
   * await client.agents.stop("exec-abc123");
   * ```
   */
  async stop(executionId: string): Promise<void> {
    const client = await this.http();
    await client.post(`/api/agents/executions/${executionId}/stop`);
  }

  /**
   * Retrieve the result of a previous execution.
   *
   * @param executionId - Unique execution identifier.
   * @returns The execution response.
   *
   * @example
   * ```ts
   * const result = await client.agents.getExecution("exec-abc123");
   * console.log(result.output);
   * ```
   */
  async getExecution(executionId: string): Promise<ExecuteResponse> {
    const client = await this.http();
    const response = await client.get(`/api/agents/executions/${executionId}`);
    return response.data as ExecuteResponse;
  }
}

// ---------------------------------------------------------------------------
// Graph namespace
// ---------------------------------------------------------------------------

class GraphsNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  /**
   * List agent graphs.
   *
   * @param params - Filtering and pagination parameters.
   * @returns Paginated list of graphs.
   */
  async list(params?: ListParams): Promise<PaginatedResponse<Graph>> {
    const client = await this.http();
    const response = await client.get("/api/graphs", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as Graph);
  }

  /**
   * Retrieve a graph by ID.
   *
   * @param graphId - Unique graph identifier.
   * @returns The graph resource.
   * @throws NotFoundError if the graph does not exist.
   */
  async get(graphId: string): Promise<Graph> {
    const client = await this.http();
    const response = await client.get(`/api/graphs/${graphId}`);
    return response.data as Graph;
  }

  /**
   * Create a new agent graph.
   *
   * @param payload - Graph creation payload.
   * @returns The newly created graph.
   *
   * @example
   * ```ts
   * const graph = await client.graphs.create({
   *   name: "pipeline",
   *   nodes: [{ nodeId: "a", agentId: "agent-1" }],
   * });
   * ```
   */
  async create(payload: CreateGraphRequest): Promise<Graph> {
    const client = await this.http();
    const response = await client.post("/api/graphs", payload);
    return response.data as Graph;
  }

  /**
   * Update an existing graph.
   *
   * @param graphId - ID of the graph to update.
   * @param payload - Fields to update.
   * @returns The updated graph.
   */
  async update(graphId: string, payload: UpdateGraphRequest): Promise<Graph> {
    const client = await this.http();
    const response = await client.patch(`/api/graphs/${graphId}`, payload);
    return response.data as Graph;
  }

  /**
   * Delete a graph.
   *
   * @param graphId - ID of the graph to delete.
   */
  async delete(graphId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/graphs/${graphId}`);
  }

  /**
   * Execute a complete agent graph.
   *
   * @param graphId - ID of the graph to execute.
   * @param inputs - Optional input variables for the graph's entry nodes.
   * @returns Execution results for all nodes in the graph.
   *
   * @example
   * ```ts
   * const result = await client.graphs.execute("graph-abc", {
   *   inputs: { query: "Hello" },
   * });
   * for (const [nodeId, nodeResult] of Object.entries(result.nodeResults)) {
   *   console.log(`${nodeId}: ${nodeResult.output?.slice(0, 100)}`);
   * }
   * ```
   */
  async execute(
    graphId: string,
    inputs?: Record<string, unknown>,
  ): Promise<GraphExecutionResult> {
    const client = await this.http();
    const response = await client.post(`/api/graphs/${graphId}/execute`, {
      inputs: inputs ?? {},
    });
    return response.data as GraphExecutionResult;
  }
}

// ---------------------------------------------------------------------------
// Eval namespace
// ---------------------------------------------------------------------------

class EvalsNamespace {
  constructor(private readonly http: () => Promise<AxiosInstance>) {}

  /**
   * List evaluation runs.
   *
   * @param params - Filtering and pagination parameters.
   * @returns Paginated list of evaluation results.
   */
  async list(params?: ListParams): Promise<PaginatedResponse<EvalResult>> {
    const client = await this.http();
    const response = await client.get("/api/evals", { params: paramsToQuery(params) });
    return parsePaginated(response.data, (item) => item as EvalResult);
  }

  /**
   * Retrieve an evaluation by ID.
   *
   * @param evalId - Unique evaluation identifier.
   * @returns The evaluation result.
   * @throws NotFoundError if the evaluation does not exist.
   */
  async get(evalId: string): Promise<EvalResult> {
    const client = await this.http();
    const response = await client.get(`/api/evals/${evalId}`);
    return response.data as EvalResult;
  }

  /**
   * Create and start a new evaluation run.
   *
   * @param payload - Evaluation creation payload.
   * @returns The evaluation result (may be in 'running' or 'queued' status).
   *
   * @example
   * ```ts
   * const result = await client.evals.create({
   *   name: "accuracy-test",
   *   agentId: "agent-001",
   *   testCases: 100,
   * });
   * ```
   */
  async create(payload: CreateEvalRequest): Promise<EvalResult> {
    const client = await this.http();
    const response = await client.post("/api/evals", payload);
    return response.data as EvalResult;
  }

  /**
   * Delete an evaluation.
   *
   * @param evalId - ID of the evaluation to delete.
   */
  async delete(evalId: string): Promise<void> {
    const client = await this.http();
    await client.delete(`/api/evals/${evalId}`);
  }
}

// ---------------------------------------------------------------------------
// Main client
// ---------------------------------------------------------------------------

/**
 * Synchronous-style client for the Multi-Agent Engineering System API.
 *
 * Despite the async methods (required by HTTP), this client provides a
 * straightforward request/response interface without streaming generators
 * at the top level.
 *
 * @example
 * ```ts
 * const client = new MultiAgentClient({
 *   baseUrl: "http://localhost:8000",
 *   apiKey: "sk-my-key",
 * });
 *
 * const prompts = await client.prompts.list();
 * const result = await client.agents.execute({
 *   agentId: "agent-001",
 *   inputs: { query: "Hello" },
 * });
 * console.log(result.output);
 *
 * // Clean up
 * await client.destroy();
 * ```
 */
export class MultiAgentClient {
  private readonly config: Required<
    Pick<ClientConfig, "baseUrl" | "timeout" | "maxRetries" | "retryBackoff">
  > &
    Pick<ClientConfig, "apiKey" | "headers">;

  private axiosInstance: AxiosInstance | null = null;

  /** Prompt CRUD operations. */
  public readonly prompts: PromptsNamespace;

  /** Agent execution operations. */
  public readonly agents: AgentsNamespace;

  /** Agent graph management operations. */
  public readonly graphs: GraphsNamespace;

  /** Evaluation operations. */
  public readonly evals: EvalsNamespace;

  constructor(config: ClientConfig) {
    this.config = {
      baseUrl: config.baseUrl.replace(/\/$/, ""),
      apiKey: config.apiKey,
      timeout: config.timeout ?? DEFAULT_TIMEOUT,
      maxRetries: config.maxRetries ?? DEFAULT_MAX_RETRIES,
      retryBackoff: config.retryBackoff ?? DEFAULT_RETRY_BACKOFF,
      headers: config.headers,
    };

    const httpFactory = () => this.getHttpClient();
    this.prompts = new PromptsNamespace(httpFactory);
    this.agents = new AgentsNamespace(httpFactory);
    this.graphs = new GraphsNamespace(httpFactory);
    this.evals = new EvalsNamespace(httpFactory);
  }

  private getHttpClient(): AxiosInstance {
    if (!this.axiosInstance) {
      const headers: Record<string, string> = {
        Accept: "application/json",
        "Content-Type": "application/json",
        "User-Agent": "multi-agent-sdk-typescript/0.1.0",
      };
      if (this.config.apiKey) {
        headers.Authorization = `Bearer ${this.config.apiKey}`;
      }
      if (this.config.headers) {
        Object.assign(headers, this.config.headers);
      }

      this.axiosInstance = axios.create({
        baseURL: this.config.baseUrl,
        timeout: this.config.timeout,
        headers,
      });

      // Add retry interceptor
      this.axiosInstance.interceptors.response.use(
        (response) => response,
        async (error: AxiosError) => {
          throw await this.handleError(error);
        },
      );
    }
    return this.axiosInstance;
  }

  /**
   * Process an axios error into an SDK error with retry logic.
   */
  private async handleError(error: AxiosError): Promise<SDKError> {
    if (!error.response) {
      return new SDKError(`Request failed: ${error.message}`);
    }

    const { status, data } = error.response;
    const sdkError = buildError(status ?? 0, data);

    // Retry on rate limit and server errors
    if (sdkError instanceof RateLimitError || sdkError instanceof InternalError) {
      const retryAfter = sdkError instanceof RateLimitError ? sdkError.retryAfter : undefined;
      // We don't auto-retry here; the caller can handle retries via the
      // request methods which implement the retry loop.
    }

    return sdkError;
  }

  /**
   * Make an HTTP request with automatic retries for transient errors.
   *
   * @param method - HTTP method.
   * @param path - URL path (relative to base URL).
   * @param config - Axios request config.
   * @returns Response data.
   * @throws SDKError on failure after all retries are exhausted.
   */
  async request<T = unknown>(
    method: "GET" | "POST" | "PATCH" | "DELETE" | "PUT",
    path: string,
    config?: AxiosRequestConfig,
  ): Promise<T> {
    const client = await this.getHttpClient();
    let lastError: SDKError | null = null;

    for (let attempt = 0; attempt <= this.config.maxRetries; attempt++) {
      try {
        const response: AxiosResponse<T> = await client.request({
          method,
          url: path,
          ...config,
        });
        return response.data;
      } catch (error) {
        if (error instanceof SDKError) {
          lastError = error;

          // Only retry on rate limit (429) and server errors (5xx)
          if (error instanceof RateLimitError || error instanceof InternalError) {
            if (attempt < this.config.maxRetries) {
              const retryAfter = error instanceof RateLimitError ? error.retryAfter : undefined;
              const delay = Math.min(
                retryAfter ?? this.config.retryBackoff * Math.pow(2, attempt),
                MAX_RETRY_BACKOFF,
              );
              console.warn(
                `[multi-agent-sdk] Retrying in ${delay}ms (attempt ${attempt + 1}/${this.config.maxRetries})`,
              );
              await new Promise((resolve) => setTimeout(resolve, delay));
              continue;
            }
          }

          // Do not retry on other API errors (4xx except 429)
          throw error;
        }

        // Axios network error
        lastError = new SDKError(
          `Request failed: ${error instanceof Error ? error.message : String(error)}`,
        );
        if (attempt < this.config.maxRetries) {
          const delay = Math.min(
            this.config.retryBackoff * Math.pow(2, attempt),
            MAX_RETRY_BACKOFF,
          );
          await new Promise((resolve) => setTimeout(resolve, delay));
          continue;
        }
      }
    }

    throw lastError ?? new SDKError("Request failed after all retries");
  }

  /**
   * Destroy the client and release resources.
   *
   * Must be called when the client is no longer needed to prevent
   * connection leaks.
   *
   * @example
   * ```ts
   * await client.destroy();
   * ```
   */
  async destroy(): Promise<void> {
    if (this.axiosInstance) {
      this.axiosInstance.interceptors.response.clear();
      this.axiosInstance = null;
    }
  }
}
