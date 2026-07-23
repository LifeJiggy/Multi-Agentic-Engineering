"""
Request schemas for the Multi-Agent Engineering System API.

Pydantic models for all API request bodies including prompt creation,
agent execution, graph management, and evaluation runs.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# Prompt Schemas
# ---------------------------------------------------------------------------

class PromptCreateRequest(BaseModel):
    """Request body for creating a new prompt."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="Human-readable prompt name",
    )
    description: str | None = Field(
        None,
        max_length=2000,
        description="Optional description of the prompt's purpose",
    )
    template: str = Field(
        ...,
        min_length=1,
        max_length=50000,
        description="Prompt template with {variable} placeholders",
    )
    variables: list[str] | None = Field(
        None,
        description="List of expected variable names",
    )
    tags: list[str] | None = Field(
        None,
        description="Categorization tags",
    )
    creator: str | None = Field(
        None,
        max_length=100,
        description="Creator identifier",
    )
    metadata: dict[str, Any] | None = Field(
        None,
        description="Arbitrary metadata key-value pairs",
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return v.strip()

    @field_validator("template")
    @classmethod
    def validate_template(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Template cannot be empty or whitespace")
        return v


class PromptUpdateRequest(BaseModel):
    """Request body for updating an existing prompt."""

    name: str | None = Field(
        None,
        min_length=1,
        max_length=200,
        description="Updated prompt name",
    )
    description: str | None = Field(
        None,
        max_length=2000,
        description="Updated description",
    )
    template: str | None = Field(
        None,
        min_length=1,
        max_length=50000,
        description="Updated template content",
    )
    variables: list[str] | None = Field(
        None,
        description="Updated variable list",
    )
    tags: list[str] | None = Field(
        None,
        description="Updated tags",
    )
    metadata: dict[str, Any] | None = Field(
        None,
        description="Updated metadata",
    )
    is_active: bool | None = Field(
        None,
        description="Active status flag",
    )


class PromptTestRequest(BaseModel):
    """Request body for testing a prompt template."""

    template: str = Field(
        ...,
        min_length=1,
        max_length=50000,
        description="Template to test",
    )
    variables: dict[str, str] | None = Field(
        None,
        description="Variable values for substitution",
    )


# ---------------------------------------------------------------------------
# Agent Schemas
# ---------------------------------------------------------------------------

class AgentType(str, Enum):
    """Supported agent types."""
    PLANNER = "planner"
    EXECUTOR = "executor"
    REVIEWER = "reviewer"
    CRITIC = "critic"
    ORCHESTRATOR = "orchestrator"
    CUSTOM = "custom"


class AgentRunRequest(BaseModel):
    """Request body for starting an agent run."""

    agent_type: str = Field(
        ...,
        description="Type of agent to execute",
    )
    input: str | dict[str, Any] = Field(
        ...,
        description="Input data for the agent",
    )
    parameters: dict[str, Any] | None = Field(
        None,
        description="Agent-specific parameters",
    )
    config_id: str | None = Field(
        None,
        description="Reference to a saved agent configuration",
    )
    timeout_seconds: float | None = Field(
        30,
        ge=1,
        le=300,
        description="Maximum execution time in seconds",
    )
    execution_time_seconds: float | None = Field(
        None,
        ge=0.1,
        le=60,
        description="Simulated execution delay (testing only)",
    )
    priority: int | None = Field(
        5,
        ge=1,
        le=10,
        description="Execution priority (1=highest, 10=lowest)",
    )
    callback_url: str | None = Field(
        None,
        description="URL for completion webhook notification",
    )


class AgentConfigCreateRequest(BaseModel):
    """Request body for creating an agent configuration."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="Configuration name",
    )
    agent_type: str = Field(
        ...,
        description="Agent type for this configuration",
    )
    description: str | None = Field(
        None,
        max_length=2000,
        description="Configuration description",
    )
    parameters: dict[str, Any] | None = Field(
        None,
        description="Default parameters for this agent type",
    )
    max_retries: int | None = Field(
        3,
        ge=0,
        le=10,
        description="Maximum retry attempts on failure",
    )
    timeout_seconds: float | None = Field(
        60,
        ge=1,
        le=600,
        description="Default execution timeout",
    )
    created_by: str | None = Field(
        None,
        description="Creator identifier",
    )


class AgentConfigUpdateRequest(BaseModel):
    """Request body for updating an agent configuration."""

    name: str | None = Field(
        None,
        min_length=1,
        max_length=200,
    )
    description: str | None = Field(None, max_length=2000)
    parameters: dict[str, Any] | None = None
    max_retries: int | None = Field(None, ge=0, le=10)
    timeout_seconds: float | None = Field(None, ge=1, le=600)
    is_active: bool | None = None


# ---------------------------------------------------------------------------
# Graph Schemas
# ---------------------------------------------------------------------------

class GraphNodeRequest(BaseModel):
    """Schema for a graph node definition."""

    id: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Unique node identifier",
    )
    name: str | None = Field(
        None,
        max_length=200,
        description="Human-readable node name",
    )
    type: str = Field(
        "default",
        description="Node type (determines execution behavior)",
    )
    data: dict[str, Any] | None = Field(
        None,
        description="Node-specific configuration data",
    )
    position: dict[str, float] | None = Field(
        None,
        description="Visual position hint {x, y}",
    )


class GraphEdgeRequest(BaseModel):
    """Schema for a graph edge definition."""

    source: str = Field(
        ...,
        description="Source node ID",
    )
    target: str = Field(
        ...,
        description="Target node ID",
    )
    label: str | None = Field(
        None,
        max_length=100,
        description="Edge label",
    )
    weight: float | None = Field(
        1.0,
        ge=0,
        description="Edge weight",
    )
    condition: str | None = Field(
        None,
        description="Conditional expression for edge traversal",
    )


class GraphCreateRequest(BaseModel):
    """Request body for creating a new graph."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="Graph name",
    )
    description: str | None = Field(
        None,
        max_length=2000,
        description="Graph description",
    )
    nodes: list[GraphNodeRequest] | None = Field(
        None,
        description="List of graph nodes",
    )
    edges: list[GraphEdgeRequest] | None = Field(
        None,
        description="List of graph edges",
    )
    metadata: dict[str, Any] | None = Field(
        None,
        description="Arbitrary metadata",
    )
    creator: str | None = Field(
        None,
        description="Creator identifier",
    )


class GraphUpdateRequest(BaseModel):
    """Request body for updating a graph."""

    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=2000)
    nodes: list[GraphNodeRequest] | None = None
    edges: list[GraphEdgeRequest] | None = None
    metadata: dict[str, Any] | None = None
    is_active: bool | None = None


class GraphExecuteRequest(BaseModel):
    """Request body for executing a graph."""

    input: dict[str, Any] | None = Field(
        None,
        description="Input data for the graph execution",
    )
    parameters: dict[str, Any] | None = Field(
        None,
        description="Execution parameters",
    )
    start_nodes: list[str] | None = Field(
        None,
        description="Specific nodes to start execution from",
    )
    timeout_seconds: float | None = Field(
        300,
        ge=1,
        le=3600,
        description="Maximum execution time",
    )
    callback_url: str | None = Field(
        None,
        description="Webhook URL for completion notification",
    )


# ---------------------------------------------------------------------------
# Evaluation Schemas
# ---------------------------------------------------------------------------

class EvalTargetType(str, Enum):
    """Target types for evaluation."""
    PROMPT = "prompt"
    AGENT = "agent"
    GRAPH = "graph"
    CUSTOM = "custom"


class TestCaseRequest(BaseModel):
    """Schema for a single test case."""

    input: str = Field(
        ...,
        description="Test input",
    )
    expected: str = Field(
        ...,
        description="Expected output",
    )
    metadata: dict[str, Any] | None = Field(
        None,
        description="Test case metadata",
    )


class EvalRunRequest(BaseModel):
    """Request body for starting an evaluation run."""

    name: str | None = Field(
        None,
        max_length=200,
        description="Evaluation name",
    )
    target_type: str = Field(
        ...,
        description="Type of target being evaluated (prompt, agent, graph)",
    )
    target_id: str = Field(
        ...,
        description="ID of the target to evaluate",
    )
    config_id: str | None = Field(
        None,
        description="Reference to a saved eval configuration",
    )
    test_cases: list[TestCaseRequest] | None = Field(
        None,
        description="Test cases to run",
    )
    parameters: dict[str, Any] | None = Field(
        None,
        description="Evaluation parameters",
    )
    metrics: list[str] | None = Field(
        None,
        description="Metrics to compute (default: accuracy, f1, bleu)",
    )
    sample_size: int | None = Field(
        None,
        ge=1,
        description="Number of test cases to sample",
    )


class EvalConfigCreateRequest(BaseModel):
    """Request body for creating an evaluation configuration."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="Configuration name",
    )
    description: str | None = Field(
        None,
        max_length=2000,
        description="Configuration description",
    )
    target_type: str = Field(
        ...,
        description="Target type this config applies to",
    )
    test_cases: list[TestCaseRequest] | None = Field(
        None,
        description="Default test cases",
    )
    metrics: list[str] | None = Field(
        None,
        description="Metrics to compute",
    )
    parameters: dict[str, Any] | None = Field(
        None,
        description="Evaluation parameters",
    )
    created_by: str | None = Field(
        None,
        description="Creator identifier",
    )


# ---------------------------------------------------------------------------
# Auth Schemas
# ---------------------------------------------------------------------------

class TokenCreateRequest(BaseModel):
    """Request body for creating a JWT token."""

    username: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Username for the token",
    )
    role: str = Field(
        "user",
        description="User role (admin, user, readonly)",
    )
    expires_hours: int = Field(
        24,
        ge=1,
        le=720,
        description="Token lifetime in hours",
    )


class APIKeyCreateRequest(BaseModel):
    """Request body for creating an API key."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="Key name for identification",
    )
    role: str = Field(
        "user",
        description="Role associated with this key",
    )


# ---------------------------------------------------------------------------
# Common Schemas
# ---------------------------------------------------------------------------

class PaginationParams(BaseModel):
    """Common pagination parameters."""

    limit: int = Field(20, ge=1, le=100, description="Items per page")
    offset: int = Field(0, ge=0, description="Offset from start")


class SearchParams(BaseModel):
    """Common search parameters."""

    search: str | None = Field(None, description="Search query string")
    sort_by: str | None = Field(None, description="Sort field")
    sort_order: str | None = Field("desc", description="Sort direction (asc/desc)")


class BulkOperationRequest(BaseModel):
    """Request body for bulk operations."""

    ids: list[str] = Field(
        ...,
        min_length=1,
        max_length=100,
        description="List of entity IDs",
    )
    operation: str = Field(
        ...,
        description="Operation to perform (delete, archive, etc.)",
    )
    parameters: dict[str, Any] | None = Field(
        None,
        description="Operation-specific parameters",
    )
