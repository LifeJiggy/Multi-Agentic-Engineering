"""Data models for the Multi-Agent Engineering System SDK.

All models use Pydantic v2 for validation and serialization. They mirror the
API's JSON schemas and provide sensible defaults for optional fields.
"""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Any, Generic, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class MessageRole(str, enum.Enum):
    """Role of a message in a conversation."""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class ExecutionStatus(str, enum.Enum):
    """Lifecycle status of an agent execution."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


class AgentStatus(str, enum.Enum):
    """Registration status of an agent."""

    ACTIVE = "active"
    INACTIVE = "inactive"
    DRAFT = "draft"


class GraphStatus(str, enum.Enum):
    """Lifecycle status of an agent graph."""

    DRAFT = "draft"
    ACTIVE = "active"
    ARCHIVED = "archived"


class EvalStatus(str, enum.Enum):
    """Status of an evaluation run."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class SortOrder(str, enum.Enum):
    """Sort direction for list endpoints."""

    ASC = "asc"
    DESC = "desc"


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class SDKError(Exception):
    """Base exception for all SDK errors.

    Attributes:
        message: Human-readable error description.
        status_code: HTTP status code, if the error originated from the API.
        body: Raw response body, if available.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        body: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.body = body

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(message={self.message!r})"


class APIError(SDKError):
    """Error returned by the remote API."""


class AuthenticationError(APIError):
    """Raised when the API returns 401 or 403."""


class NotFoundError(APIError):
    """Raised when the requested resource does not exist (404)."""


class RateLimitError(APIError):
    """Raised when the API returns 429 (Too Many Requests).

    Attributes:
        retry_after: Seconds to wait before retrying, parsed from the
            ``Retry-After`` header when available.
    """

    def __init__(
        self,
        message: str,
        *,
        retry_after: float | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(message, **kwargs)
        self.retry_after = retry_after


class ValidationError(APIError):
    """Raised when the API returns 422 (Unprocessable Entity)."""


class ConflictError(APIError):
    """Raised when the API returns 409 (Conflict)."""


class InternalError(APIError):
    """Raised when the API returns 5xx."""


# ---------------------------------------------------------------------------
# Common helpers
# ---------------------------------------------------------------------------

class _BaseModel(BaseModel):
    """Shared model configuration."""

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=True,
        frozen=False,
        extra="forbid",
        str_strip_whitespace=True,
    )


class _ReadOnlyModel(BaseModel):
    """Model for server-generated fields that should not be sent back."""

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=True,
        frozen=True,
        extra="forbid",
    )


# ---------------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------------

class PaginationMeta(_ReadOnlyModel):
    """Metadata for paginated responses."""

    total: int = Field(description="Total number of items across all pages.")
    page: int = Field(description="Current page number (1-indexed).")
    page_size: int = Field(description="Number of items per page.")
    total_pages: int = Field(description="Total number of pages.")


class PaginatedResponse(_ReadOnlyModel, Generic[T]):
    """Generic paginated response wrapper.

    Example::

        response: PaginatedResponse[Prompt] = client.prompts.list()
        for prompt in response.items:
            print(prompt.name)
        print(f"Page {response.meta.page}/{response.meta.total_pages}")
    """

    items: list[T] = Field(description="List of items for the current page.")
    meta: PaginationMeta = Field(description="Pagination metadata.")


# ---------------------------------------------------------------------------
# Prompt models
# ---------------------------------------------------------------------------

class Message(_BaseModel):
    """A single message in a conversation or prompt history.

    Example::

        msg = Message(role="user", content="Explain this code.")
    """

    role: MessageRole = Field(description="Sender role (system, user, assistant, tool).")
    content: str = Field(description="Text content of the message.")
    name: str | None = Field(default=None, description="Optional display name.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Arbitrary metadata.")


class PromptVersion(_ReadOnlyModel):
    """A immutable snapshot of a prompt's content.

    Versions are created automatically whenever a prompt is updated.
    """

    version_id: str = Field(description="Unique version identifier.")
    version_number: int = Field(description="Monotonically increasing version number.")
    template: str = Field(description="Prompt template text at this version.")
    variables: list[str] = Field(default_factory=list, description="Template variable names.")
    created_at: datetime = Field(description="Timestamp when this version was created.")
    created_by: str | None = Field(default=None, description="User who created this version.")


class Prompt(_ReadOnlyModel):
    """A prompt resource stored in the system.

    Prompts are versioned: every update creates a new immutable version while
    the prompt resource itself always points to the latest version.

    Example::

        prompt = client.prompts.get("prompt-abc123")
        print(prompt.template)
        print(f"Version {prompt.version.version_number}")
    """

    id: str = Field(description="Unique prompt identifier.")
    name: str = Field(description="Human-readable prompt name.")
    description: str | None = Field(default=None, description="Optional description.")
    template: str = Field(description="Current prompt template with {{variable}} placeholders.")
    variables: list[str] = Field(default_factory=list, description="Declared template variables.")
    tags: list[str] = Field(default_factory=list, description="Categorization tags.")
    version: PromptVersion = Field(description="Current version metadata.")
    versions_count: int = Field(description="Total number of historical versions.")
    messages: list[Message] = Field(default_factory=list, description="Conversation messages.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Arbitrary key-value metadata.")
    created_at: datetime = Field(description="Creation timestamp (ISO 8601).")
    updated_at: datetime = Field(description="Last modification timestamp (ISO 8601).")


class PromptCreate(_BaseModel):
    """Payload for creating a new prompt.

    Example::

        client.prompts.create(PromptCreate(
            name="summarizer",
            template="Summarize the following: {{text}}",
            variables=["text"],
            tags=["nlp", "summarization"],
        ))
    """

    name: str = Field(min_length=1, max_length=256, description="Prompt name.")
    description: str | None = Field(default=None, max_length=2048, description="Description.")
    template: str = Field(min_length=1, description="Prompt template with {{var}} placeholders.")
    variables: list[str] = Field(default_factory=list, description="Template variable names.")
    tags: list[str] = Field(default_factory=list, description="Categorization tags.")
    messages: list[Message] = Field(default_factory=list, description="Initial messages.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Arbitrary metadata.")


class PromptUpdate(_BaseModel):
    """Payload for updating an existing prompt.

    All fields are optional; only provided fields are changed. Omitting a field
    leaves the existing value intact.

    Example::

        client.prompts.update("prompt-abc123", PromptUpdate(
            template="Summarize concisely: {{text}}",
        ))
    """

    name: str | None = Field(default=None, min_length=1, max_length=256)
    description: str | None = Field(default=None, max_length=2048)
    template: str | None = Field(default=None, min_length=1)
    variables: list[str] | None = None
    tags: list[str] | None = None
    messages: list[Message] | None = None
    metadata: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# Agent models
# ---------------------------------------------------------------------------

class AgentConfig(_ReadOnlyModel):
    """Configuration for a registered agent.

    Example::

        agent = client.agents.get("agent-001")
        print(agent.model)
        print(agent.temperature)
    """

    id: str = Field(description="Unique agent identifier.")
    name: str = Field(description="Human-readable agent name.")
    description: str | None = Field(default=None, description="Agent description.")
    status: AgentStatus = Field(description="Agent availability status.")
    model: str = Field(description="LLM model identifier (e.g. 'gpt-4o').")
    system_prompt_id: str | None = Field(
        default=None,
        description="ID of the system prompt used by this agent.",
    )
    temperature: float = Field(default=0.7, ge=0.0, le=2.0, description="Sampling temperature.")
    max_tokens: int = Field(default=4096, ge=1, description="Maximum output tokens.")
    tools: list[str] = Field(default_factory=list, description="Tool names available to the agent.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Arbitrary metadata.")
    created_at: datetime = Field(description="Creation timestamp.")
    updated_at: datetime = Field(description="Last update timestamp.")


class ToolCall(_ReadOnlyModel):
    """A tool invocation made during execution.

    The system records every tool call so callers can inspect agent reasoning.
    """

    tool_name: str = Field(description="Name of the invoked tool.")
    arguments: dict[str, Any] = Field(description="Arguments passed to the tool.")
    result: Any | None = Field(default=None, description="Tool return value, if completed.")
    duration_ms: int | None = Field(default=None, description="Wall-clock time in milliseconds.")


class ExecuteRequest(_BaseModel):
    """Request payload for executing an agent.

    Example::

        response = client.agents.execute(ExecuteRequest(
            agent_id="agent-001",
            inputs={"query": "What is the capital of France?"},
            stream=False,
        ))
    """

    agent_id: str = Field(description="ID of the agent to execute.")
    inputs: dict[str, Any] = Field(description="Input variables for the agent's prompt.")
    stream: bool = Field(default=False, description="Whether to stream the response.")
    timeout_seconds: float = Field(
        default=30.0,
        ge=1.0,
        le=300.0,
        description="Execution timeout in seconds.",
    )
    conversation_id: str | None = Field(
        default=None,
        description="Optional conversation ID for multi-turn sessions.",
    )
    metadata: dict[str, Any] = Field(default_factory=dict, description="Request metadata.")


class ExecuteResponse(_ReadOnlyModel):
    """Response from an agent execution.

    Example::

        result = client.agents.execute(ExecuteRequest(
            agent_id="agent-001",
            inputs={"query": "Hello"},
        ))
        print(result.output)
        print(f"Used {result.token_usage.total_tokens} tokens")
    """

    execution_id: str = Field(description="Unique execution identifier.")
    agent_id: str = Field(description="ID of the agent that was executed.")
    status: ExecutionStatus = Field(description="Final execution status.")
    output: str | None = Field(default=None, description="Agent's text output, if any.")
    messages: list[Message] = Field(default_factory=list, description="Full conversation history.")
    tool_calls: list[ToolCall] = Field(default_factory=list, description="Tool invocations made.")
    token_usage: TokenUsage = Field(default_factory=lambda: TokenUsage(), description="Token counters.")
    duration_ms: int = Field(description="Total execution time in milliseconds.")
    error: str | None = Field(default=None, description="Error message if execution failed.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Response metadata.")
    created_at: datetime = Field(description="Execution start timestamp.")
    completed_at: datetime | None = Field(default=None, description="Execution end timestamp.")


class TokenUsage(_ReadOnlyModel):
    """Token usage breakdown for an execution."""

    prompt_tokens: int = Field(default=0, description="Tokens consumed by the prompt.")
    completion_tokens: int = Field(default=0, description="Tokens generated by the model.")
    total_tokens: int = Field(default=0, description="Sum of prompt + completion tokens.")


# ---------------------------------------------------------------------------
# Graph models
# ---------------------------------------------------------------------------

class GraphNode(_BaseModel):
    """A single node in an agent execution graph.

    Each node references an agent and optionally overrides its configuration.
    """

    node_id: str = Field(description="Unique node identifier within the graph.")
    agent_id: str = Field(description="ID of the agent for this node.")
    name: str | None = Field(default=None, description="Display name override.")
    inputs_mapping: dict[str, str] = Field(
        default_factory=dict,
        description="Maps this node's input names to upstream node output keys.",
    )
    config_overrides: dict[str, Any] = Field(
        default_factory=dict,
        description="Temporary overrides for agent config (temperature, etc.).",
    )
    metadata: dict[str, Any] = Field(default_factory=dict, description="Node metadata.")


class GraphEdge(_BaseModel):
    """A directed edge connecting two nodes in a graph.

    Edges define the data flow: the output of ``source_node`` feeds into the
    input of ``target_node``.
    """

    source_node: str = Field(description="Upstream node ID.")
    target_node: str = Field(description="Downstream node ID.")
    source_output: str | None = Field(
        default=None,
        description="Key in source output to forward; None means entire output.",
    )
    target_input: str | None = Field(
        default=None,
        description="Key in target input to populate; None means default input.",
    )
    condition: str | None = Field(
        default=None,
        description="Optional Jinja2 expression; edge traversed only when truthy.",
    )


class Graph(_ReadOnlyModel):
    """An agent execution graph (DAG).

    Graphs allow composing multiple agents into a pipeline where outputs
    flow through edges to downstream nodes.

    Example::

        graph = client.graphs.get("graph-abc")
        print(f"Nodes: {len(graph.nodes)}, Edges: {len(graph.edges)}")
    """

    id: str = Field(description="Unique graph identifier.")
    name: str = Field(description="Human-readable graph name.")
    description: str | None = Field(default=None, description="Graph description.")
    status: GraphStatus = Field(description="Graph lifecycle status.")
    nodes: list[GraphNode] = Field(description="Ordered list of graph nodes.")
    edges: list[GraphEdge] = Field(description="Directed edges between nodes.")
    entry_nodes: list[str] = Field(
        default_factory=list,
        description="Node IDs that have no incoming edges (entry points).",
    )
    metadata: dict[str, Any] = Field(default_factory=dict, description="Graph metadata.")
    created_at: datetime = Field(description="Creation timestamp.")
    updated_at: datetime = Field(description="Last update timestamp.")


class CreateGraphRequest(_BaseModel):
    """Payload for creating a new agent graph.

    Example::

        graph = client.graphs.create(CreateGraphRequest(
            name="review-pipeline",
            nodes=[
                GraphNode(node_id="fetch", agent_id="agent-fetcher"),
                GraphNode(node_id="review", agent_id="agent-reviewer"),
            ],
            edges=[
                GraphEdge(source_node="fetch", target_node="review"),
            ],
            entry_nodes=["fetch"],
        ))
    """

    name: str = Field(min_length=1, max_length=256, description="Graph name.")
    description: str | None = Field(default=None, max_length=2048, description="Description.")
    nodes: list[GraphNode] = Field(min_length=1, description="Graph nodes.")
    edges: list[GraphEdge] = Field(default_factory=list, description="Graph edges.")
    entry_nodes: list[str] = Field(default_factory=list, description="Entry point node IDs.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Graph metadata.")


class UpdateGraphRequest(_BaseModel):
    """Payload for updating an existing graph."""

    name: str | None = Field(default=None, min_length=1, max_length=256)
    description: str | None = Field(default=None, max_length=2048)
    nodes: list[GraphNode] | None = None
    edges: list[GraphEdge] | None = None
    entry_nodes: list[str] | None = None
    status: GraphStatus | None = None
    metadata: dict[str, Any] | None = None


class GraphExecutionResult(_ReadOnlyModel):
    """Result of executing a complete agent graph.

    Each node's output is keyed by its ``node_id``.
    """

    graph_execution_id: str = Field(description="Unique graph execution identifier.")
    graph_id: str = Field(description="ID of the executed graph.")
    status: ExecutionStatus = Field(description="Overall graph execution status.")
    node_results: dict[str, ExecuteResponse] = Field(
        description="Map of node_id -> execution result for each node.",
    )
    duration_ms: int = Field(description="Total graph execution time in milliseconds.")
    error: str | None = Field(default=None, description="Error message if graph execution failed.")
    created_at: datetime = Field(description="Graph execution start timestamp.")
    completed_at: datetime | None = Field(default=None, description="Graph execution end timestamp.")


# ---------------------------------------------------------------------------
# Eval models
# ---------------------------------------------------------------------------

class EvalMetric(_BaseModel):
    """A single evaluation metric.

    Metrics are defined by name and type, and populated with results after
    an evaluation run completes.
    """

    name: str = Field(description="Metric name (e.g. 'accuracy', 'latency_p99').")
    metric_type: str = Field(
        description="Metric type: 'numeric', 'boolean', 'categorical', 'text'.",
    )
    value: Any | None = Field(default=None, description="Computed metric value.")
    threshold: float | None = Field(default=None, description="Pass/fail threshold, if any.")
    passed: bool | None = Field(default=None, description="Whether metric passed the threshold.")


class EvalResult(_ReadOnlyModel):
    """Result of an evaluation run.

    Evaluations compare agent outputs against expected values using a set of
    configurable metrics.

    Example::

        eval_result = client.evals.get("eval-xyz")
        for metric in eval_result.metrics:
            print(f"{metric.name}: {metric.value} (passed={metric.passed})")
    """

    id: str = Field(description="Unique evaluation identifier.")
    name: str = Field(description="Human-readable evaluation name.")
    status: EvalStatus = Field(description="Evaluation status.")
    agent_id: str = Field(description="ID of the evaluated agent.")
    prompt_id: str | None = Field(default=None, description="ID of the tested prompt.")
    test_cases: int = Field(description="Number of test cases in the evaluation.")
    passed_cases: int = Field(default=0, description="Number of test cases that passed.")
    failed_cases: int = Field(default=0, description="Number of test cases that failed.")
    metrics: list[EvalMetric] = Field(default_factory=list, description="Computed evaluation metrics.")
    score: float | None = Field(default=None, ge=0.0, le=1.0, description="Aggregate score (0-1).")
    duration_ms: int | None = Field(default=None, description="Total evaluation time in milliseconds.")
    error: str | None = Field(default=None, description="Error message if evaluation failed.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Evaluation metadata.")
    created_at: datetime = Field(description="Evaluation creation timestamp.")
    completed_at: datetime | None = Field(default=None, description="Evaluation completion timestamp.")


class CreateEvalRequest(_BaseModel):
    """Payload for creating a new evaluation run.

    Example::

        eval_result = client.evals.create(CreateEvalRequest(
            name="accuracy-test",
            agent_id="agent-001",
            prompt_id="prompt-abc",
            test_cases=50,
            metrics=[
                EvalMetric(name="accuracy", metric_type="numeric", threshold=0.85),
            ],
        ))
    """

    name: str = Field(min_length=1, max_length=256, description="Evaluation name.")
    agent_id: str = Field(description="ID of the agent to evaluate.")
    prompt_id: str | None = Field(default=None, description="ID of the prompt to evaluate.")
    test_cases: int = Field(ge=1, description="Number of test cases.")
    metrics: list[EvalMetric] = Field(default_factory=list, description="Metrics to compute.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Evaluation metadata.")


# ---------------------------------------------------------------------------
# Conversation / Chat models
# ---------------------------------------------------------------------------

class ConversationMessage(_BaseModel):
    """A message in a conversation context for multi-turn interactions."""

    role: MessageRole = Field(description="Message role.")
    content: str = Field(description="Message content.")
    name: str | None = Field(default=None, description="Optional sender name.")
    tool_call_id: str | None = Field(default=None, description="ID of the tool call this responds to.")
    tool_calls: list[ToolCall] | None = Field(default=None, description="Tool calls in this message.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Message metadata.")


class Conversation(_ReadOnlyModel):
    """A multi-turn conversation session.

    Conversations maintain context across multiple agent executions.
    """

    id: str = Field(description="Unique conversation identifier.")
    agent_id: str = Field(description="ID of the primary agent.")
    title: str | None = Field(default=None, description="Conversation title.")
    messages: list[ConversationMessage] = Field(default_factory=list, description="Message history.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Conversation metadata.")
    created_at: datetime = Field(description="Creation timestamp.")
    updated_at: datetime = Field(description="Last update timestamp.")


# ---------------------------------------------------------------------------
# Streaming models
# ---------------------------------------------------------------------------

class StreamChunk(BaseModel):
    """A single chunk from a streaming execution response.

    Used when ``ExecuteRequest.stream=True``.
    """

    execution_id: str = Field(description="Execution identifier.")
    delta: str | None = Field(default=None, description="Incremental text output.")
    tool_call: ToolCall | None = Field(default=None, description="Tool call event.")
    finished: bool = Field(default=False, description="True when the stream is complete.")
    error: str | None = Field(default=None, description="Error if the stream ended abnormally.")


# ---------------------------------------------------------------------------
# List / filter parameters
# ---------------------------------------------------------------------------

class ListParams(BaseModel):
    """Common parameters for list endpoints.

    Example::

        prompts = client.prompts.list(ListParams(
            page=2,
            page_size=25,
            sort_by="updated_at",
            sort_order="desc",
            search="summarize",
            tags=["nlp"],
        ))
    """

    page: int = Field(default=1, ge=1, description="Page number (1-indexed).")
    page_size: int = Field(default=20, ge=1, le=100, description="Items per page.")
    sort_by: str | None = Field(default=None, description="Field to sort by.")
    sort_order: SortOrder = Field(default=SortOrder.DESC, description="Sort direction.")
    search: str | None = Field(default=None, description="Free-text search query.")
    tags: list[str] | None = Field(default=None, description="Filter by tags.")


# ---------------------------------------------------------------------------
# Memory module
# ---------------------------------------------------------------------------

class MemoryEntry(_BaseModel):
    """A single memory entry stored in the system.

    Memory entries are organized by namespace and can have optional TTL
    for automatic expiration.
    """

    id: str = Field(description="Unique memory entry identifier.")
    namespace: str = Field(description="Namespace for organizing memory entries.")
    key: str = Field(description="Key to identify this memory entry within its namespace.")
    value: Any = Field(description="Value stored in this memory entry.")
    embedding: list[float] | None = Field(default=None, description="Optional embedding vector for semantic search.")
    tags: list[str] = Field(default_factory=list, description="Tags for categorization and filtering.")
    ttl_seconds: int | None = Field(default=None, description="Time-to-live in seconds; None means no expiration.")
    created_at: datetime = Field(description="Creation timestamp.")
    updated_at: datetime = Field(description="Last update timestamp.")
    expires_at: datetime | None = Field(default=None, description="Expiration timestamp if TTL is set.")


class MemorySearchResult(_ReadOnlyModel):
    """Result of a semantic memory search."""

    query: str = Field(description="The search query that produced these results.")
    results: list[MemoryEntry] = Field(description="Matching memory entries ordered by relevance.")
    scores: list[float] = Field(description="Relevance scores corresponding to each result.")
    total_count: int = Field(description="Total number of matching entries.")


class MemoryNamespace(_ReadOnlyModel):
    """Metadata for a memory namespace."""

    name: str = Field(description="Namespace name.")
    description: str | None = Field(default=None, description="Namespace description.")
    entry_count: int = Field(description="Number of entries in this namespace.")
    created_at: datetime = Field(description="Creation timestamp.")


class MemoryStoreRequest(_BaseModel):
    """Payload for storing a memory entry."""

    namespace: str = Field(min_length=1, max_length=128, description="Target namespace.")
    key: str = Field(min_length=1, max_length=256, description="Memory key.")
    value: Any = Field(description="Value to store.")
    tags: list[str] = Field(default_factory=list, description="Tags for categorization.")
    ttl_seconds: int | None = Field(default=None, ge=1, description="Time-to-live in seconds.")


class MemorySearchRequest(_BaseModel):
    """Payload for searching memory entries."""

    query: str = Field(min_length=1, description="Search query text.")
    namespace: str | None = Field(default=None, description="Restrict search to a namespace.")
    top_k: int = Field(default=10, ge=1, le=100, description="Maximum number of results.")
    threshold: float = Field(default=0.5, ge=0.0, le=1.0, description="Minimum relevance score.")
    filters: dict[str, Any] = Field(default_factory=dict, description="Additional filters.")


# ---------------------------------------------------------------------------
# Storage module
# ---------------------------------------------------------------------------

class StorageEntry(_ReadOnlyModel):
    """Metadata for a stored file or blob."""

    id: str = Field(description="Unique storage entry identifier.")
    bucket: str = Field(description="Storage bucket name.")
    key: str = Field(description="Object key within the bucket.")
    content_type: str = Field(description="MIME content type.")
    size_bytes: int = Field(description="File size in bytes.")
    etag: str | None = Field(default=None, description="Entity tag for cache validation.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Custom metadata.")
    created_at: datetime = Field(description="Creation timestamp.")
    updated_at: datetime = Field(description="Last update timestamp.")


class StorageUploadRequest(_BaseModel):
    """Payload for uploading content to storage."""

    bucket: str = Field(min_length=1, max_length=128, description="Target bucket name.")
    key: str = Field(min_length=1, max_length=1024, description="Object key.")
    content: str | None = Field(default=None, description="Text content (for text uploads).")
    content_type: str = Field(default="application/octet-stream", description="MIME content type.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Custom metadata.")


class StorageListRequest(_BaseModel):
    """Parameters for listing storage entries."""

    bucket: str = Field(description="Bucket to list.")
    prefix: str | None = Field(default=None, description="Key prefix filter.")
    page: int = Field(default=1, ge=1, description="Page number.")
    page_size: int = Field(default=20, ge=1, le=100, description="Items per page.")


# ---------------------------------------------------------------------------
# Token Optimization module
# ---------------------------------------------------------------------------

class TokenBudget(_ReadOnlyModel):
    """A token budget tracking usage within a time window."""

    id: str = Field(description="Unique budget identifier.")
    name: str = Field(description="Human-readable budget name.")
    total_tokens: int = Field(description="Maximum tokens allowed in the window.")
    used_tokens: int = Field(description="Tokens consumed so far.")
    remaining_tokens: int = Field(description="Tokens remaining in the budget.")
    model: str = Field(description="Model this budget applies to.")
    window_seconds: int = Field(description="Budget window duration in seconds.")


class TokenUsageRecord(_ReadOnlyModel):
    """A single token usage record."""

    id: str = Field(description="Unique record identifier.")
    model: str = Field(description="Model used.")
    prompt_tokens: int = Field(description="Tokens consumed by the prompt.")
    completion_tokens: int = Field(description="Tokens generated by the model.")
    total_tokens: int = Field(description="Total tokens used.")
    cost_usd: float = Field(description="Estimated cost in USD.")
    timestamp: datetime = Field(description="When this usage occurred.")


class TokenOptimizationResult(_ReadOnlyModel):
    """Result of a text token optimization operation."""

    original_tokens: int = Field(description="Token count of the original text.")
    optimized_tokens: int = Field(description="Token count after optimization.")
    savings_percent: float = Field(description="Percentage of tokens saved.")
    optimized_text: str = Field(description="The optimized text output.")


class TokenOptimizeRequest(_BaseModel):
    """Payload for optimizing text to fit a token budget."""

    text: str = Field(min_length=1, description="Text to optimize.")
    target_tokens: int = Field(ge=1, description="Target token count.")
    strategy: str = Field(
        default="compress",
        description="Optimization strategy: 'truncate', 'summarize', or 'compress'.",
    )


# ---------------------------------------------------------------------------
# Hooks module
# ---------------------------------------------------------------------------

class HookEvent(str, enum.Enum):
    """Events that can trigger webhook hooks."""

    AGENT_BEFORE_EXECUTE = "agent.before_execute"
    AGENT_AFTER_EXECUTE = "agent.after_execute"
    PROMPT_BEFORE_RENDER = "prompt.before_render"
    PROMPT_AFTER_RENDER = "prompt.after_render"
    EVAL_COMPLETED = "eval.completed"
    GRAPH_COMPLETED = "graph.completed"
    ERROR_OCCURRED = "error.occurred"


class Hook(_ReadOnlyModel):
    """A registered webhook hook."""

    id: str = Field(description="Unique hook identifier.")
    name: str = Field(description="Human-readable hook name.")
    event_type: str = Field(description="Event type that triggers this hook.")
    url: str = Field(description="URL to call when the event fires.")
    headers: dict[str, str] = Field(default_factory=dict, description="Custom headers for the request.")
    active: bool = Field(default=True, description="Whether the hook is active.")
    retry_count: int = Field(default=3, description="Number of retries on failure.")
    created_at: datetime = Field(description="Creation timestamp.")


class HookCreate(_BaseModel):
    """Payload for creating a hook."""

    name: str = Field(min_length=1, max_length=256, description="Hook name.")
    event_type: str = Field(description="Event type to listen for.")
    url: str = Field(description="Webhook URL.")
    headers: dict[str, str] = Field(default_factory=dict, description="Custom headers.")
    active: bool = Field(default=True, description="Whether the hook is active.")
    retry_count: int = Field(default=3, ge=0, le=10, description="Retry count on failure.")


class HookTrigger(_ReadOnlyModel):
    """Record of a hook being triggered."""

    id: str = Field(description="Unique trigger identifier.")
    hook_id: str = Field(description="ID of the triggered hook.")
    event_type: str = Field(description="Event type that triggered it.")
    payload: dict[str, Any] = Field(description="Event payload sent to the hook.")
    status: str = Field(description="Delivery status.")
    response_code: int | None = Field(default=None, description="HTTP response code from the webhook.")
    triggered_at: datetime = Field(description="When the hook was triggered.")


# ---------------------------------------------------------------------------
# Self-Evolution module
# ---------------------------------------------------------------------------

class EvolutionStrategy(str, enum.Enum):
    """Strategies for self-evolution adjustments."""

    TEMPERATURE_ADJUST = "temperature_adjust"
    MODEL_SWITCH = "model_switch"
    PROMPT_REWRITE = "prompt_rewrite"
    TOOL_ADDITION = "tool_addition"
    RULE_UPDATE = "rule_update"


class EvolutionEntry(_ReadOnlyModel):
    """Record of a self-evolution change."""

    id: str = Field(description="Unique entry identifier.")
    type: str = Field(description="Type of evolution entry.")
    before_config: dict[str, Any] = Field(description="Configuration before the change.")
    after_config: dict[str, Any] = Field(description="Configuration after the change.")
    reason: str = Field(description="Reason for the evolution change.")
    confidence: float = Field(ge=0.0, le=1.0, description="Confidence in the change.")
    created_at: datetime = Field(description="When the change was made.")


class EvolutionSuggestion(_ReadOnlyModel):
    """A suggested evolution change."""

    id: str = Field(description="Unique suggestion identifier.")
    strategy: str = Field(description="Evolution strategy to apply.")
    description: str = Field(description="Description of the suggested change.")
    expected_impact: str = Field(description="Expected impact of the change.")
    confidence: float = Field(ge=0.0, le=1.0, description="Confidence score.")
    applied: bool = Field(default=False, description="Whether this suggestion was applied.")


class EvolutionRequest(_BaseModel):
    """Payload for requesting an evolution change."""

    strategy: str = Field(description="Evolution strategy to use.")
    target_id: str = Field(description="ID of the target to evolve.")
    parameters: dict[str, Any] = Field(default_factory=dict, description="Strategy-specific parameters.")


# ---------------------------------------------------------------------------
# Rules module
# ---------------------------------------------------------------------------

class Rule(_ReadOnlyModel):
    """A rule in the rule engine."""

    id: str = Field(description="Unique rule identifier.")
    name: str = Field(description="Human-readable rule name.")
    description: str | None = Field(default=None, description="Rule description.")
    condition: str = Field(description="Condition expression that triggers this rule.")
    action: str = Field(description="Action to execute when the condition is met.")
    priority: int = Field(default=0, description="Execution priority (higher = earlier).")
    enabled: bool = Field(default=True, description="Whether the rule is active.")
    created_at: datetime = Field(description="Creation timestamp.")


class RuleCreate(_BaseModel):
    """Payload for creating a rule."""

    name: str = Field(min_length=1, max_length=256, description="Rule name.")
    description: str | None = Field(default=None, max_length=2048, description="Description.")
    condition: str = Field(min_length=1, description="Condition expression.")
    action: str = Field(min_length=1, description="Action to execute.")
    priority: int = Field(default=0, description="Execution priority.")
    enabled: bool = Field(default=True, description="Whether the rule is active.")


class RuleResult(_ReadOnlyModel):
    """Result of evaluating a rule against input data."""

    rule_id: str = Field(description="ID of the evaluated rule.")
    matched: bool = Field(description="Whether the rule condition matched.")
    output: Any | None = Field(default=None, description="Output of the rule action if matched.")
    evaluated_at: datetime = Field(description="When the rule was evaluated.")


class AuditEntry(_ReadOnlyModel):
    """Record of a rule evaluation in the audit trail."""

    id: str = Field(description="Unique audit entry identifier.")
    rule_id: str = Field(description="ID of the evaluated rule.")
    input_data: dict[str, Any] = Field(description="Input data used for evaluation.")
    result: RuleResult = Field(description="Evaluation result.")
    timestamp: datetime = Field(description="When the evaluation occurred.")


# ---------------------------------------------------------------------------
# Knowledge module
# ---------------------------------------------------------------------------

class KnowledgeItem(_ReadOnlyModel):
    """A knowledge base item."""

    id: str = Field(description="Unique knowledge item identifier.")
    title: str = Field(description="Item title.")
    content: str = Field(description="Item content text.")
    source: str | None = Field(default=None, description="Source of the knowledge.")
    category: str | None = Field(default=None, description="Knowledge category.")
    tags: list[str] = Field(default_factory=list, description="Tags for categorization.")
    embedding: list[float] | None = Field(default=None, description="Optional embedding vector.")
    relevance_score: float | None = Field(default=None, description="Relevance score from a query.")
    created_at: datetime = Field(description="Creation timestamp.")


class KnowledgeGraphNode(_BaseModel):
    """A node in a knowledge graph."""

    id: str = Field(description="Unique node identifier.")
    label: str = Field(description="Node display label.")
    type: str = Field(description="Node type.")
    properties: dict[str, Any] = Field(default_factory=dict, description="Node properties.")


class KnowledgeGraphEdge(_BaseModel):
    """An edge in a knowledge graph."""

    source: str = Field(description="Source node ID.")
    target: str = Field(description="Target node ID.")
    relation: str = Field(description="Relationship type.")
    weight: float = Field(default=1.0, ge=0.0, description="Edge weight.")


class KnowledgeGraph(_ReadOnlyModel):
    """A knowledge graph connecting related items."""

    id: str = Field(description="Unique graph identifier.")
    name: str = Field(description="Graph name.")
    nodes: list[KnowledgeGraphNode] = Field(description="Graph nodes.")
    edges: list[KnowledgeGraphEdge] = Field(description="Graph edges.")
    node_count: int = Field(description="Number of nodes.")
    edge_count: int = Field(description="Number of edges.")


class KnowledgeQuery(_BaseModel):
    """Payload for querying the knowledge base."""

    query: str = Field(min_length=1, description="Search query.")
    categories: list[str] | None = Field(default=None, description="Filter by categories.")
    top_k: int = Field(default=10, ge=1, le=100, description="Maximum results.")
    min_relevance: float = Field(default=0.0, ge=0.0, le=1.0, description="Minimum relevance score.")
    include_graph: bool = Field(default=False, description="Include knowledge graph in response.")


class KnowledgeIndexRequest(_BaseModel):
    """Payload for indexing knowledge items."""

    items: list[KnowledgeItem] = Field(min_length=1, description="Items to index.")
    update_existing: bool = Field(default=False, description="Update existing items with same ID.")


# ---------------------------------------------------------------------------
# Tasks module
# ---------------------------------------------------------------------------

class TaskStatus(str, enum.Enum):
    """Status of a task."""

    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    BLOCKED = "blocked"


class TaskPriority(str, enum.Enum):
    """Priority levels for tasks."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Task(_ReadOnlyModel):
    """A scheduled or ad-hoc task."""

    id: str = Field(description="Unique task identifier.")
    name: str = Field(description="Human-readable task name.")
    description: str | None = Field(default=None, description="Task description.")
    status: str = Field(description="Current task status.")
    priority: str = Field(default="medium", description="Task priority level.")
    assignee: str | None = Field(default=None, description="Assigned agent or worker.")
    dependencies: list[str] = Field(default_factory=list, description="Task IDs this task depends on.")
    result: dict[str, Any] | None = Field(default=None, description="Task execution result.")
    scheduled_at: datetime | None = Field(default=None, description="Scheduled execution time.")
    started_at: datetime | None = Field(default=None, description="Actual start time.")
    completed_at: datetime | None = Field(default=None, description="Completion timestamp.")
    created_at: datetime = Field(description="Creation timestamp.")


class TaskCreate(_BaseModel):
    """Payload for creating a task."""

    name: str = Field(min_length=1, max_length=256, description="Task name.")
    description: str | None = Field(default=None, max_length=2048, description="Description.")
    priority: str = Field(default="medium", description="Priority level.")
    assignee: str | None = Field(default=None, description="Assigned agent ID.")
    dependencies: list[str] = Field(default_factory=list, description="Dependency task IDs.")
    scheduled_at: datetime | None = Field(default=None, description="Scheduled execution time.")


class TaskResult(_ReadOnlyModel):
    """Result of a task execution."""

    task_id: str = Field(description="ID of the executed task.")
    status: str = Field(description="Execution status.")
    output: Any | None = Field(default=None, description="Execution output.")
    error: str | None = Field(default=None, description="Error message if failed.")
    duration_ms: int | None = Field(default=None, description="Execution duration in milliseconds.")


class TaskSchedule(_BaseModel):
    """Schedule configuration for recurring tasks."""

    cron_expression: str = Field(description="Cron expression for the schedule.")
    timezone: str = Field(default="UTC", description="Timezone for the schedule.")
    enabled: bool = Field(default=True, description="Whether the schedule is active.")
    next_run: datetime | None = Field(default=None, description="Next scheduled run time.")
    last_run: datetime | None = Field(default=None, description="Last execution time.")


# ---------------------------------------------------------------------------
# Skills module
# ---------------------------------------------------------------------------

class Skill(_ReadOnlyModel):
    """A registered skill in the system."""

    id: str = Field(description="Unique skill identifier.")
    name: str = Field(description="Human-readable skill name.")
    description: str | None = Field(default=None, description="Skill description.")
    version: str = Field(default="1.0.0", description="Skill version.")
    author: str | None = Field(default=None, description="Skill author.")
    inputs_schema: dict[str, Any] = Field(default_factory=dict, description="JSON Schema for inputs.")
    outputs_schema: dict[str, Any] = Field(default_factory=dict, description="JSON Schema for outputs.")
    tags: list[str] = Field(default_factory=list, description="Tags for categorization.")
    created_at: datetime = Field(description="Creation timestamp.")


class SkillCreate(_BaseModel):
    """Payload for creating a skill."""

    name: str = Field(min_length=1, max_length=256, description="Skill name.")
    description: str | None = Field(default=None, max_length=2048, description="Description.")
    version: str = Field(default="1.0.0", description="Version string.")
    inputs_schema: dict[str, Any] = Field(default_factory=dict, description="Inputs JSON Schema.")
    outputs_schema: dict[str, Any] = Field(default_factory=dict, description="Outputs JSON Schema.")
    tags: list[str] = Field(default_factory=list, description="Tags.")


class SkillMatch(_ReadOnlyModel):
    """Result of matching skills to a set of inputs."""

    skill_id: str = Field(description="Matched skill identifier.")
    score: float = Field(ge=0.0, le=1.0, description="Match confidence score.")
    reasons: list[str] = Field(default_factory=list, description="Reasons for the match.")


class SkillExecution(_ReadOnlyModel):
    """Record of a skill execution."""

    id: str = Field(description="Unique execution identifier.")
    skill_id: str = Field(description="ID of the executed skill.")
    inputs: dict[str, Any] = Field(description="Inputs provided to the skill.")
    outputs: dict[str, Any] | None = Field(default=None, description="Outputs produced by the skill.")
    status: str = Field(description="Execution status.")
    duration_ms: int | None = Field(default=None, description="Execution duration.")
    error: str | None = Field(default=None, description="Error message if failed.")


class SkillComposeRequest(_BaseModel):
    """Payload for composing multiple skills."""

    skill_ids: list[str] = Field(min_length=1, description="Ordered list of skill IDs to compose.")
    inputs: dict[str, Any] = Field(default_factory=dict, description="Initial inputs for the pipeline.")


# ---------------------------------------------------------------------------
# Models module (LLM model management)
# ---------------------------------------------------------------------------

class ModelInfo(_ReadOnlyModel):
    """Information about an available LLM model."""

    id: str = Field(description="Model identifier.")
    name: str = Field(description="Human-readable model name.")
    provider: str = Field(description="Model provider (e.g. 'openai', 'anthropic').")
    version: str | None = Field(default=None, description="Model version.")
    max_tokens: int = Field(description="Maximum context window tokens.")
    supports_streaming: bool = Field(default=True, description="Whether streaming is supported.")
    supports_tools: bool = Field(default=False, description="Whether tool calling is supported.")
    pricing_per_1k_tokens: float | None = Field(default=None, description="Cost per 1K tokens in USD.")
    capabilities: list[str] = Field(default_factory=list, description="Model capabilities.")


class ModelConfig(_BaseModel):
    """Configuration for a model invocation."""

    model_id: str = Field(description="Model to use.")
    temperature: float = Field(default=0.7, ge=0.0, le=2.0, description="Sampling temperature.")
    max_tokens: int = Field(default=4096, ge=1, description="Maximum output tokens.")
    top_p: float = Field(default=1.0, ge=0.0, le=1.0, description="Top-p sampling parameter.")
    stop_sequences: list[str] = Field(default_factory=list, description="Stop sequences.")
    frequency_penalty: float = Field(default=0.0, ge=-2.0, le=2.0, description="Frequency penalty.")
    presence_penalty: float = Field(default=0.0, ge=-2.0, le=2.0, description="Presence penalty.")


class ModelBenchmark(_ReadOnlyModel):
    """A benchmark result for a model."""

    model_id: str = Field(description="Model identifier.")
    metric_name: str = Field(description="Benchmark metric name.")
    value: float = Field(description="Metric value.")
    sample_size: int = Field(description="Number of samples tested.")
    timestamp: datetime = Field(description="When the benchmark was run.")


class ModelListRequest(_BaseModel):
    """Parameters for listing available models."""

    provider: str | None = Field(default=None, description="Filter by provider.")
    supports_streaming: bool | None = Field(default=None, description="Filter by streaming support.")
    min_tokens: int | None = Field(default=None, ge=1, description="Minimum context window.")
    max_price: float | None = Field(default=None, ge=0.0, description="Maximum price per 1K tokens.")


# ---------------------------------------------------------------------------
# Loops module
# ---------------------------------------------------------------------------

class LoopConfig(_BaseModel):
    """Configuration for an optimization loop."""

    name: str = Field(min_length=1, max_length=256, description="Loop name.")
    max_iterations: int = Field(default=100, ge=1, description="Maximum iterations.")
    convergence_threshold: float = Field(default=0.001, ge=0.0, description="Stop when improvement is below this.")
    evaluation_metric: str = Field(default="score", description="Metric to optimize.")
    timeout_seconds: float = Field(default=3600.0, ge=1.0, description="Total timeout in seconds.")


class LoopState(_ReadOnlyModel):
    """Current state of an optimization loop."""

    id: str = Field(description="Unique loop identifier.")
    config: LoopConfig = Field(description="Loop configuration.")
    current_iteration: int = Field(description="Current iteration number.")
    best_value: float | None = Field(default=None, description="Best metric value seen so far.")
    history: list[float] = Field(default_factory=list, description="History of metric values.")
    status: str = Field(description="Current loop status.")
    started_at: datetime | None = Field(default=None, description="When the loop started.")
    completed_at: datetime | None = Field(default=None, description="When the loop completed.")


class LoopIteration(_ReadOnlyModel):
    """Record of a single loop iteration."""

    iteration: int = Field(description="Iteration number.")
    inputs: dict[str, Any] = Field(description="Inputs for this iteration.")
    outputs: dict[str, Any] = Field(description="Outputs from this iteration.")
    metric_value: float = Field(description="Evaluation metric value.")
    duration_ms: int = Field(description="Iteration duration in milliseconds.")


class Checkpoint(_ReadOnlyModel):
    """A saved state checkpoint for a loop."""

    id: str = Field(description="Unique checkpoint identifier.")
    loop_id: str = Field(description="ID of the parent loop.")
    iteration: int = Field(description="Iteration at which this checkpoint was saved.")
    state_snapshot: dict[str, Any] = Field(description="Serialized loop state.")
    created_at: datetime = Field(description="When the checkpoint was created.")


class LoopResult(_ReadOnlyModel):
    """Final result of a completed optimization loop."""

    loop_id: str = Field(description="ID of the completed loop.")
    final_iteration: int = Field(description="Total iterations executed.")
    best_value: float = Field(description="Best metric value achieved.")
    best_outputs: dict[str, Any] = Field(description="Outputs that produced the best value.")
    total_duration_ms: int = Field(description="Total loop duration in milliseconds.")
    checkpoints: list[Checkpoint] = Field(default_factory=list, description="Saved checkpoints.")


# ---------------------------------------------------------------------------
# Tools module
# ---------------------------------------------------------------------------

class Tool(_ReadOnlyModel):
    """A registered tool available for agent use."""

    id: str = Field(description="Unique tool identifier.")
    name: str = Field(description="Human-readable tool name.")
    description: str | None = Field(default=None, description="Tool description.")
    parameters_schema: dict[str, Any] = Field(default_factory=dict, description="JSON Schema for parameters.")
    return_schema: dict[str, Any] = Field(default_factory=dict, description="JSON Schema for return value.")
    timeout_seconds: float = Field(default=30.0, description="Execution timeout.")
    enabled: bool = Field(default=True, description="Whether the tool is active.")
    created_at: datetime = Field(description="Creation timestamp.")


class ToolCreate(_BaseModel):
    """Payload for registering a new tool."""

    name: str = Field(min_length=1, max_length=256, description="Tool name.")
    description: str | None = Field(default=None, max_length=2048, description="Description.")
    parameters_schema: dict[str, Any] = Field(default_factory=dict, description="Parameters JSON Schema.")
    return_schema: dict[str, Any] = Field(default_factory=dict, description="Return JSON Schema.")
    timeout_seconds: float = Field(default=30.0, ge=0.1, le=300.0, description="Execution timeout.")


class ToolResult(_ReadOnlyModel):
    """Result of a tool execution."""

    tool_id: str = Field(description="ID of the executed tool.")
    call_id: str = Field(description="Unique call identifier.")
    output: Any | None = Field(default=None, description="Tool output value.")
    error: str | None = Field(default=None, description="Error message if execution failed.")
    duration_ms: int = Field(description="Execution duration in milliseconds.")
    token_cost: int = Field(default=0, description="Tokens consumed by this call.")


class ToolSchema(_ReadOnlyModel):
    """Schema description for a tool."""

    name: str = Field(description="Tool name.")
    description: str | None = Field(default=None, description="Tool description.")
    parameters: dict[str, Any] = Field(default_factory=dict, description="Parameter definitions.")
    required: list[str] = Field(default_factory=list, description="Required parameter names.")


class ToolMonitorEntry(_ReadOnlyModel):
    """Monitoring data for a tool."""

    tool_id: str = Field(description="Tool identifier.")
    call_count: int = Field(description="Total number of calls.")
    avg_duration_ms: float = Field(description="Average call duration in milliseconds.")
    error_rate: float = Field(ge=0.0, le=1.0, description="Error rate (0-1).")
    last_called_at: datetime | None = Field(default=None, description="Last call timestamp.")


# ---------------------------------------------------------------------------
# Context module
# ---------------------------------------------------------------------------

class ContextEntry(_ReadOnlyModel):
    """A context entry in the context window."""

    id: str = Field(description="Unique context entry identifier.")
    key: str = Field(description="Context key.")
    value: Any = Field(description="Context value.")
    source: str | None = Field(default=None, description="Origin of this context entry.")
    scope: str = Field(default="global", description="Scope: 'global', 'session', or 'agent'.")
    priority: int = Field(default=0, description="Priority for context window management.")
    created_at: datetime = Field(description="Creation timestamp.")
    expires_at: datetime | None = Field(default=None, description="Expiration timestamp.")


class ContextWindow(_ReadOnlyModel):
    """A managed context window with token tracking."""

    id: str = Field(description="Unique window identifier.")
    entries: list[ContextEntry] = Field(description="Context entries in the window.")
    token_count: int = Field(description="Current token count.")
    max_tokens: int = Field(description="Maximum allowed tokens.")
    utilization: float = Field(ge=0.0, le=1.0, description="Token utilization ratio.")


class ContextSetRequest(_BaseModel):
    """Payload for setting a context entry."""

    key: str = Field(min_length=1, max_length=256, description="Context key.")
    value: Any = Field(description="Context value.")
    source: str | None = Field(default=None, description="Source identifier.")
    scope: str = Field(default="global", description="Context scope.")
    priority: int = Field(default=0, description="Entry priority.")
    ttl_seconds: int | None = Field(default=None, ge=1, description="Time-to-live in seconds.")


class ContextGetRequest(_BaseModel):
    """Payload for retrieving context entries."""

    keys: list[str] | None = Field(default=None, description="Specific keys to retrieve (None = all).")
    scope: str | None = Field(default=None, description="Filter by scope.")
    include_metadata: bool = Field(default=False, description="Include metadata in response.")


# ---------------------------------------------------------------------------
# Server module
# ---------------------------------------------------------------------------

class ServerStatus(_ReadOnlyModel):
    """Server health and status information."""

    version: str = Field(description="Server version.")
    uptime_seconds: int = Field(description="Server uptime in seconds.")
    active_agents: int = Field(description="Number of active agents.")
    active_graphs: int = Field(description="Number of active graphs.")
    memory_usage_mb: float = Field(description="Memory usage in megabytes.")
    cpu_usage_percent: float = Field(description="CPU usage percentage.")


class ServerConfig(_ReadOnlyModel):
    """Server configuration details."""

    host: str = Field(description="Server host.")
    port: int = Field(description="Server port.")
    workers: int = Field(description="Number of worker processes.")
    cors_origins: list[str] = Field(default_factory=list, description="Allowed CORS origins.")
    max_connections: int = Field(description="Maximum concurrent connections.")
    rate_limit_per_minute: int = Field(description="Rate limit per minute per client.")


class HealthCheck(_ReadOnlyModel):
    """Detailed health check result."""

    status: str = Field(description="Overall health status: 'healthy', 'degraded', or 'unhealthy'.")
    database: str = Field(description="Database connection status.")
    cache: str = Field(description="Cache connection status.")
    queue: str = Field(description="Queue connection status.")
    timestamp: datetime = Field(description="When the health check was performed.")


class ServerMetrics(_ReadOnlyModel):
    """Server performance metrics."""

    requests_total: int = Field(description="Total requests served.")
    requests_per_second: float = Field(description="Current request rate.")
    avg_latency_ms: float = Field(description="Average request latency in milliseconds.")
    p99_latency_ms: float = Field(description="99th percentile latency in milliseconds.")
    error_rate: float = Field(ge=0.0, le=1.0, description="Error rate (0-1).")


# ---------------------------------------------------------------------------
# Utils module
# ---------------------------------------------------------------------------

class RetryConfig(_BaseModel):
    """Configuration for retry behavior."""

    max_retries: int = Field(default=3, ge=0, le=10, description="Maximum retry attempts.")
    backoff_factor: float = Field(default=0.5, ge=0.0, description="Backoff multiplier.")
    max_delay: float = Field(default=30.0, ge=0.0, description="Maximum delay between retries.")
    retryable_status_codes: list[int] = Field(
        default_factory=lambda: [429, 500, 502, 503, 504],
        description="Status codes that trigger a retry.",
    )


class RateLimitConfig(_BaseModel):
    """Configuration for rate limiting."""

    requests_per_minute: int = Field(default=60, ge=1, description="Requests per minute.")
    burst_size: int = Field(default=10, ge=1, description="Burst allowance.")
    window_seconds: int = Field(default=60, ge=1, description="Rate limit window in seconds.")


class CacheConfig(_BaseModel):
    """Configuration for caching."""

    enabled: bool = Field(default=True, description="Whether caching is enabled.")
    backend: str = Field(default="memory", description="Cache backend: 'memory' or 'redis'.")
    ttl_seconds: int = Field(default=300, ge=1, description="Cache entry time-to-live.")
    max_size: int = Field(default=1000, ge=1, description="Maximum cache entries.")


class LogConfig(_BaseModel):
    """Configuration for logging."""

    level: str = Field(default="INFO", description="Log level.")
    format: str = Field(default="%(asctime)s %(name)s %(levelname)s %(message)s", description="Log format string.")
    output: str = Field(default="stdout", description="Output: 'stdout', 'file', or 'both'.")
    file_path: str | None = Field(default=None, description="Log file path when output includes 'file'.")


class SDKInfo(_ReadOnlyModel):
    """SDK version and build information."""

    version: str = Field(description="SDK version.")
    python_version: str = Field(description="Python version used.")
    api_version: str = Field(description="API version this SDK targets.")
    build_date: str = Field(description="SDK build date.")
