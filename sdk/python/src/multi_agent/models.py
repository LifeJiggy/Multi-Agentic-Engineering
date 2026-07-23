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
