"""
Response schemas for the Multi-Agent Engineering System API.

Pydantic models for all API response bodies including success/error responses,
paginated results, and status responses.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Base Response Models
# ---------------------------------------------------------------------------

class StatusResponse(BaseModel):
    """Generic status response for operations that return a simple status."""

    status: str = Field(
        ...,
        description="Operation status (ok, error, pending, etc.)",
    )
    message: str | None = Field(
        None,
        description="Human-readable status message",
    )
    timestamp: str | None = Field(
        None,
        description="ISO timestamp of the response",
    )


class ErrorResponse(BaseModel):
    """Standard error response structure."""

    status: str = Field("error", description="Always 'error' for error responses")
    code: int = Field(..., description="HTTP status code")
    message: str = Field(..., description="Error description")
    details: Any | None = Field(None, description="Additional error details")
    request_id: str | None = Field(None, description="Correlation ID for tracing")


class PaginatedResponse(BaseModel):
    """Paginated list response with metadata."""

    items: list[Any] = Field(
        ...,
        description="List of items in this page",
    )
    total: int = Field(
        ...,
        description="Total number of matching items",
    )
    limit: int = Field(
        ...,
        description="Maximum items per page",
    )
    offset: int = Field(
        ...,
        description="Current offset from start",
    )
    has_more: bool = Field(
        ...,
        description="Whether more items exist beyond this page",
    )


# ---------------------------------------------------------------------------
# Prompt Responses
# ---------------------------------------------------------------------------

class PromptResponse(BaseModel):
    """Response model for a prompt entity."""

    id: str = Field(..., description="Unique prompt identifier")
    name: str = Field(..., description="Prompt name")
    description: str = Field("", description="Prompt description")
    template: str = Field(..., description="Template content")
    variables: list[str] = Field(default_factory=list, description="Expected variables")
    tags: list[str] = Field(default_factory=list, description="Categorization tags")
    creator: str = Field("anonymous", description="Creator identifier")
    version: int = Field(1, description="Current version number")
    content_hash: str = Field("", description="Content hash for deduplication")
    created_at: str = Field(..., description="Creation timestamp (ISO 8601)")
    updated_at: str = Field(..., description="Last update timestamp (ISO 8601)")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Custom metadata")
    is_active: bool = Field(True, description="Whether the prompt is active")


class PromptTestResponse(BaseModel):
    """Response model for prompt template testing."""

    rendered: str = Field(..., description="Rendered template with variables substituted")
    placeholders: list[str] = Field(
        default_factory=list,
        description="Found placeholder names in template",
    )
    variables_provided: list[str] = Field(
        default_factory=list,
        description="Variable names provided in request",
    )
    errors: list[str] = Field(
        default_factory=list,
        description="Validation errors (missing/unused variables)",
    )
    is_valid: bool = Field(..., description="Whether template is valid")


class PromptVersionResponse(BaseModel):
    """Response model for a prompt version."""

    version: int = Field(..., description="Version number")
    template: str = Field(..., description="Template at this version")
    created_at: str = Field(..., description="Version creation timestamp")
    content_hash: str = Field("", description="Content hash")
    rollback_from: int | None = Field(
        None,
        description="Original version if this is a rollback",
    )


# ---------------------------------------------------------------------------
# Agent Responses
# ---------------------------------------------------------------------------

class AgentRunResponse(BaseModel):
    """Response model for starting an agent run."""

    run_id: str = Field(..., description="Unique run identifier")
    status: str = Field(..., description="Initial status (pending)")
    agent_type: str = Field(..., description="Agent type being executed")
    created_at: str = Field(..., description="Creation timestamp")
    status_url: str = Field(..., description="URL to poll for status")


class AgentStatusResponse(BaseModel):
    """Response model for agent run status."""

    run_id: str = Field(..., description="Run identifier")
    status: str = Field(..., description="Current status")
    agent_type: str = Field(..., description="Agent type")
    created_at: str = Field(..., description="Creation timestamp")
    started_at: str | None = Field(None, description="Execution start timestamp")
    completed_at: str | None = Field(None, description="Completion timestamp")
    result: dict[str, Any] | None = Field(None, description="Execution result (when completed)")
    error: str | None = Field(None, description="Error message (when failed)")


class AgentConfigResponse(BaseModel):
    """Response model for agent configuration."""

    id: str = Field(..., description="Configuration identifier")
    name: str = Field(..., description="Configuration name")
    agent_type: str = Field(..., description="Agent type")
    description: str = Field("", description="Description")
    parameters: dict[str, Any] = Field(default_factory=dict, description="Default parameters")
    max_retries: int = Field(3, description="Max retry attempts")
    timeout_seconds: float = Field(60, description="Execution timeout")
    created_at: str = Field(..., description="Creation timestamp")
    updated_at: str = Field(..., description="Last update timestamp")
    created_by: str = Field("anonymous", description="Creator")
    is_active: bool = Field(True, description="Active status")


# ---------------------------------------------------------------------------
# Graph Responses
# ---------------------------------------------------------------------------

class GraphNodeResponse(BaseModel):
    """Response model for a graph node."""

    id: str = Field(..., description="Node identifier")
    name: str | None = Field(None, description="Node name")
    type: str = Field("default", description="Node type")
    data: dict[str, Any] = Field(default_factory=dict, description="Node data")
    position: dict[str, float] | None = Field(None, description="Visual position")


class GraphEdgeResponse(BaseModel):
    """Response model for a graph edge."""

    source: str = Field(..., description="Source node ID")
    target: str = Field(..., description="Target node ID")
    label: str | None = Field(None, description="Edge label")
    weight: float = Field(1.0, description="Edge weight")
    condition: str | None = Field(None, description="Conditional expression")


class GraphResponse(BaseModel):
    """Response model for a graph entity."""

    id: str = Field(..., description="Graph identifier")
    name: str = Field(..., description="Graph name")
    description: str = Field("", description="Description")
    nodes: list[dict[str, Any]] = Field(default_factory=list, description="Graph nodes")
    edges: list[dict[str, Any]] = Field(default_factory=list, description="Graph edges")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Metadata")
    creator: str = Field("anonymous", description="Creator")
    version: int = Field(1, description="Version number")
    created_at: str = Field(..., description="Creation timestamp")
    updated_at: str = Field(..., description="Last update timestamp")
    is_active: bool = Field(True, description="Active status")
    execution_count: int = Field(0, description="Number of times executed")


class GraphStatusResponse(BaseModel):
    """Response model for graph execution status."""

    execution_id: str = Field(..., description="Execution identifier")
    graph_id: str = Field(..., description="Graph identifier")
    graph_name: str = Field(..., description="Graph name")
    status: str = Field(..., description="Execution status")
    created_at: str = Field(..., description="Creation timestamp")
    started_at: str | None = Field(None, description="Start timestamp")
    completed_at: str | None = Field(None, description="Completion timestamp")
    results: list[dict[str, Any]] | None = Field(None, description="Node results")
    error: str | None = Field(None, description="Error message")


class GraphVisualizationResponse(BaseModel):
    """Response model for graph visualization data."""

    graph_id: str = Field(..., description="Graph identifier")
    name: str = Field(..., description="Graph name")
    nodes: list[dict[str, Any]] = Field(default_factory=list, description="Visualization nodes")
    edges: list[dict[str, Any]] = Field(default_factory=list, description="Visualization edges")
    stats: dict[str, Any] = Field(default_factory=dict, description="Graph statistics")


# ---------------------------------------------------------------------------
# Evaluation Responses
# ---------------------------------------------------------------------------

class EvalRunResponse(BaseModel):
    """Response model for starting an evaluation run."""

    run_id: str = Field(..., description="Run identifier")
    status: str = Field(..., description="Initial status")
    name: str = Field(..., description="Evaluation name")
    created_at: str = Field(..., description="Creation timestamp")
    status_url: str = Field(..., description="URL to poll for status")


class EvalResultResponse(BaseModel):
    """Response model for evaluation run details."""

    run_id: str = Field(..., description="Run identifier")
    name: str | None = Field(None, description="Evaluation name")
    target_type: str = Field(..., description="Target type")
    target_id: str = Field(..., description="Target identifier")
    status: str = Field(..., description="Run status")
    created_at: str = Field(..., description="Creation timestamp")
    started_at: str | None = Field(None, description="Start timestamp")
    completed_at: str | None = Field(None, description="Completion timestamp")
    metrics: dict[str, Any] | None = Field(None, description="Computed metrics")
    error: str | None = Field(None, description="Error message")


class EvalCompareResponse(BaseModel):
    """Response model for evaluation comparison."""

    run_ids: list[str] = Field(..., description="Compared run identifiers")
    comparisons: dict[str, Any] = Field(
        ...,
        description="Metric-wise comparison data",
    )
    winner_run_id: str | None = Field(
        None,
        description="Run ID with best overall performance",
    )
    summary: dict[str, Any] = Field(
        default_factory=dict,
        description="Comparison summary statistics",
    )


class EvalConfigResponse(BaseModel):
    """Response model for evaluation configuration."""

    id: str = Field(..., description="Configuration identifier")
    name: str = Field(..., description="Configuration name")
    description: str = Field("", description="Description")
    target_type: str = Field(..., description="Target type")
    test_cases: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Test case definitions",
    )
    metrics: list[str] = Field(
        default_factory=lambda: ["accuracy", "f1", "bleu"],
        description="Metrics to compute",
    )
    parameters: dict[str, Any] = Field(
        default_factory=dict,
        description="Evaluation parameters",
    )
    created_at: str = Field(..., description="Creation timestamp")
    updated_at: str = Field(..., description="Last update timestamp")
    created_by: str = Field("anonymous", description="Creator")
    is_active: bool = Field(True, description="Active status")
    run_count: int = Field(0, description="Number of runs using this config")


# ---------------------------------------------------------------------------
# System Responses
# ---------------------------------------------------------------------------

class HealthResponse(BaseModel):
    """Health check response."""

    status: str = Field("healthy", description="Health status")
    version: str = Field(..., description="API version")
    uptime_seconds: float = Field(..., description="Seconds since startup")


class ReadinessResponse(BaseModel):
    """Readiness check response."""

    status: str = Field(..., description="Readiness status (ready/not_ready)")
    checks: dict[str, str] = Field(..., description="Component health checks")
    version: str = Field(..., description="API version")


class ServerInfoResponse(BaseModel):
    """Server metadata response."""

    title: str = Field(..., description="API title")
    version: str = Field(..., description="API version")
    docs: str = Field(..., description="Documentation URL")
    redoc: str = Field(..., description="ReDoc URL")
    openapi: str = Field(..., description="OpenAPI spec URL")
    features: list[str] = Field(default_factory=list, description="Enabled features")


# ---------------------------------------------------------------------------
# Auth Responses
# ---------------------------------------------------------------------------

class TokenResponse(BaseModel):
    """JWT token creation response."""

    access_token: str = Field(..., description="JWT access token")
    token_type: str = Field("bearer", description="Token type")
    expires_in_hours: int = Field(..., description="Token lifetime")
    role: str = Field(..., description="User role")


class APIKeyResponse(BaseModel):
    """API key creation response."""

    api_key: str = Field(..., description="New API key (shown once)")
    name: str = Field(..., description="Key name")
    role: str = Field(..., description="Associated role")
    created_at: str = Field(..., description="Creation timestamp")
    warning: str = Field(
        "Store this key securely. It will not be shown again.",
        description="Security warning",
    )


class TokenVerifyResponse(BaseModel):
    """Token verification response."""

    valid: bool = Field(..., description="Whether token is valid")
    claims: dict[str, Any] | None = Field(None, description="Token claims (if valid)")
    error: str | None = Field(None, description="Error message (if invalid)")


# ---------------------------------------------------------------------------
# Metrics Responses
# ---------------------------------------------------------------------------

class MetricsOverviewResponse(BaseModel):
    """Aggregate metrics overview."""

    total_prompts: int = Field(0, description="Total prompts")
    active_prompts: int = Field(0, description="Active prompts")
    total_agents: int = Field(0, description="Total agent configs")
    total_graphs: int = Field(0, description="Total graphs")
    total_evals: int = Field(0, description="Total eval runs")


class RateLimitPolicyResponse(BaseModel):
    """Rate limit policy information."""

    policies: dict[str, dict[str, Any]] = Field(
        ...,
        description="Named rate limit policies",
    )
    endpoint_overrides: dict[str, str] = Field(
        default_factory=dict,
        description="Endpoint-specific policy overrides",
    )


# ---------------------------------------------------------------------------
# Bulk Operation Responses
# ---------------------------------------------------------------------------

class BulkOperationResponse(BaseModel):
    """Response for bulk operations."""

    processed: int = Field(..., description="Number of items processed")
    succeeded: int = Field(0, description="Number of successful operations")
    failed: int = Field(0, description="Number of failed operations")
    errors: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Details of any failures",
    )


# ---------------------------------------------------------------------------
# Pagination Helpers
# ---------------------------------------------------------------------------

class PaginationMeta(BaseModel):
    """Pagination metadata."""

    total: int = Field(..., description="Total items")
    limit: int = Field(..., description="Page size")
    offset: int = Field(..., description="Current offset")
    has_more: bool = Field(..., description="More pages exist")
    page: int = Field(..., description="Current page number (1-indexed)")
    total_pages: int = Field(..., description="Total number of pages")


def create_paginated_response(
    items: list[Any],
    total: int,
    limit: int,
    offset: int,
) -> dict[str, Any]:
    """Factory function for consistent paginated responses."""
    page = (offset // limit) + 1 if limit > 0 else 1
    total_pages = (total + limit - 1) // limit if limit > 0 else 0

    return {
        "items": items,
        "pagination": {
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": (offset + limit) < total,
            "page": page,
            "total_pages": total_pages,
        },
    }


# ---------------------------------------------------------------------------
# Workflow Responses
# ---------------------------------------------------------------------------

class WorkflowNodeStatus(BaseModel):
    """Status of a single node in a workflow execution."""

    node_id: str = Field(..., description="Node identifier")
    node_type: str = Field(..., description="Node type")
    status: str = Field(..., description="Execution status (pending/running/completed/failed)")
    started_at: str | None = Field(None, description="Execution start time")
    completed_at: str | None = Field(None, description="Execution completion time")
    output: Any | None = Field(None, description="Node output data")
    error: str | None = Field(None, description="Error message if failed")
    duration_ms: float | None = Field(None, description="Execution duration in milliseconds")


class WorkflowExecutionResponse(BaseModel):
    """Response for a workflow execution."""

    execution_id: str = Field(..., description="Execution identifier")
    workflow_id: str = Field(..., description="Workflow definition identifier")
    status: str = Field(..., description="Overall execution status")
    node_statuses: list[WorkflowNodeStatus] = Field(
        default_factory=list,
        description="Status of each node",
    )
    created_at: str = Field(..., description="Creation timestamp")
    started_at: str | None = Field(None, description="Start timestamp")
    completed_at: str | None = Field(None, description="Completion timestamp")
    total_duration_ms: float | None = Field(None, description="Total execution time")
    error: str | None = Field(None, description="Error message if failed")


# ---------------------------------------------------------------------------
# Agent Execution Detail Responses
# ---------------------------------------------------------------------------

class AgentExecutionLog(BaseModel):
    """A single log entry from an agent execution."""

    timestamp: str = Field(..., description="Log entry timestamp")
    level: str = Field(..., description="Log level (info/warning/error)")
    message: str = Field(..., description="Log message")
    data: dict[str, Any] | None = Field(None, description="Additional log data")


class AgentExecutionDetailResponse(BaseModel):
    """Detailed response for an agent execution including logs."""

    run_id: str = Field(..., description="Run identifier")
    agent_type: str = Field(..., description="Agent type")
    status: str = Field(..., description="Execution status")
    input: Any = Field(..., description="Original input")
    output: Any | None = Field(None, description="Execution output")
    logs: list[AgentExecutionLog] = Field(
        default_factory=list,
        description="Execution logs",
    )
    metrics: dict[str, Any] = Field(
        default_factory=dict,
        description="Execution metrics (tokens, latency, etc.)",
    )
    created_at: str = Field(..., description="Creation timestamp")
    started_at: str | None = Field(None, description="Start timestamp")
    completed_at: str | None = Field(None, description="Completion timestamp")
    duration_ms: float | None = Field(None, description="Total execution time")
    error: str | None = Field(None, description="Error message if failed")
    retry_count: int = Field(0, description="Number of retries attempted")


# ---------------------------------------------------------------------------
# Graph Execution Detail Responses
# ---------------------------------------------------------------------------

class GraphNodeExecutionResult(BaseModel):
    """Result of a single graph node execution."""

    node_id: str = Field(..., description="Node identifier")
    node_type: str = Field(..., description="Node type")
    status: str = Field(..., description="Execution status")
    input_data: dict[str, Any] = Field(default_factory=dict, description="Node input")
    output_data: dict[str, Any] = Field(default_factory=dict, description="Node output")
    started_at: str | None = Field(None, description="Start timestamp")
    completed_at: str | None = Field(None, description="Completion timestamp")
    duration_ms: float | None = Field(None, description="Execution duration")
    error: str | None = Field(None, description="Error message if failed")


class GraphExecutionDetailResponse(BaseModel):
    """Detailed response for a graph execution."""

    execution_id: str = Field(..., description="Execution identifier")
    graph_id: str = Field(..., description="Graph identifier")
    graph_name: str = Field(..., description="Graph name")
    status: str = Field(..., description="Overall execution status")
    node_results: list[GraphNodeExecutionResult] = Field(
        default_factory=list,
        description="Results for each node",
    )
    execution_order: list[str] = Field(
        default_factory=list,
        description="Order in which nodes were executed",
    )
    created_at: str = Field(..., description="Creation timestamp")
    started_at: str | None = Field(None, description="Start timestamp")
    completed_at: str | None = Field(None, description="Completion timestamp")
    total_duration_ms: float | None = Field(None, description="Total execution time")
    error: str | None = Field(None, description="Error message if failed")


# ---------------------------------------------------------------------------
# Evaluation Detail Responses
# ---------------------------------------------------------------------------

class EvalTestCaseResult(BaseModel):
    """Result for a single test case in an evaluation."""

    index: int = Field(..., description="Test case index")
    input: str = Field(..., description="Test input")
    expected: str = Field(..., description="Expected output")
    predicted: str = Field(..., description="Actual output")
    correct: bool = Field(..., description="Whether prediction matched expected")
    metrics: dict[str, float] = Field(
        default_factory=dict,
        description="Per-test-case metrics",
    )
    latency_ms: float | None = Field(None, description="Inference latency")


class EvalExecutionDetailResponse(BaseModel):
    """Detailed response for an evaluation execution."""

    run_id: str = Field(..., description="Run identifier")
    name: str | None = Field(None, description="Evaluation name")
    target_type: str = Field(..., description="Target type")
    target_id: str = Field(..., description="Target identifier")
    status: str = Field(..., description="Execution status")
    test_case_results: list[EvalTestCaseResult] = Field(
        default_factory=list,
        description="Results for each test case",
    )
    aggregate_metrics: dict[str, Any] = Field(
        default_factory=dict,
        description="Aggregated metrics across all test cases",
    )
    created_at: str = Field(..., description="Creation timestamp")
    started_at: str | None = Field(None, description="Start timestamp")
    completed_at: str | None = Field(None, description="Completion timestamp")
    total_duration_ms: float | None = Field(None, description="Total evaluation time")
    error: str | None = Field(None, description="Error message if failed")


# ---------------------------------------------------------------------------
# Comparison Responses
# ---------------------------------------------------------------------------

class ComparisonResult(BaseModel):
    """Result of comparing two or more items."""

    item_id: str = Field(..., description="Item identifier")
    item_name: str | None = Field(None, description="Item name")
    metrics: dict[str, float] = Field(default_factory=dict, description="Item metrics")
    rank: int | None = Field(None, description="Rank among compared items")
    is_winner: bool = Field(False, description="Whether this item won")


class ComparisonResponse(BaseModel):
    """Response for a comparison operation."""

    comparison_id: str = Field(..., description="Comparison identifier")
    comparison_type: str = Field(..., description="Type of comparison (eval, prompt, agent)")
    results: list[ComparisonResult] = Field(
        default_factory=list,
        description="Comparison results",
    )
    winner_id: str | None = Field(None, description="Winner identifier")
    summary: dict[str, Any] = Field(default_factory=dict, description="Summary statistics")
    created_at: str = Field(..., description="Creation timestamp")


# ---------------------------------------------------------------------------
# Export/Import Responses
# ---------------------------------------------------------------------------

class ExportResponse(BaseModel):
    """Response for an export operation."""

    export_id: str = Field(..., description="Export identifier")
    format: str = Field(..., description="Export format (json, csv, yaml)")
    item_count: int = Field(..., description="Number of items exported")
    file_size_bytes: int = Field(..., description="Size of exported file")
    download_url: str = Field(..., description="URL to download the export")
    expires_at: str = Field(..., description="Export expiration timestamp")


class ImportResponse(BaseModel):
    """Response for an import operation."""

    import_id: str = Field(..., description="Import identifier")
    status: str = Field(..., description="Import status")
    items_processed: int = Field(0, description="Items processed")
    items_succeeded: int = Field(0, description="Items successfully imported")
    items_failed: int = Field(0, description="Items that failed import")
    errors: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Import errors",
    )
    warnings: list[str] = Field(default_factory=list, description="Import warnings")


# ---------------------------------------------------------------------------
# User Management Responses
# ---------------------------------------------------------------------------

class UserResponse(BaseModel):
    """Response model for user information."""

    user_id: str = Field(..., description="User identifier")
    username: str = Field(..., description="Username")
    email: str | None = Field(None, description="Email address")
    role: str = Field(..., description="User role")
    is_active: bool = Field(True, description="Whether user is active")
    created_at: str = Field(..., description="Account creation timestamp")
    last_login: str | None = Field(None, description="Last login timestamp")
    permissions: list[str] = Field(default_factory=list, description="User permissions")


class SessionResponse(BaseModel):
    """Response model for session information."""

    session_id: str = Field(..., description="Session identifier")
    user_id: str = Field(..., description="User identifier")
    created_at: str = Field(..., description="Session creation timestamp")
    expires_at: str = Field(..., description="Session expiration timestamp")
    is_active: bool = Field(True, description="Whether session is active")
    ip_address: str | None = Field(None, description="Client IP address")
    user_agent: str | None = Field(None, description="Client user agent")


# ---------------------------------------------------------------------------
# Audit Log Responses
# ---------------------------------------------------------------------------

class AuditLogEntry(BaseModel):
    """Single audit log entry."""

    event_id: str = Field(..., description="Event identifier")
    event_type: str = Field(..., description="Event type")
    user_id: str | None = Field(None, description="User who performed the action")
    resource_type: str | None = Field(None, description="Resource type affected")
    resource_id: str | None = Field(None, description="Resource ID affected")
    action: str = Field(..., description="Action performed")
    details: dict[str, Any] = Field(default_factory=dict, description="Additional details")
    ip_address: str | None = Field(None, description="Client IP address")
    timestamp: str = Field(..., description="Event timestamp")


class AuditLogResponse(BaseModel):
    """Response for audit log queries."""

    entries: list[AuditLogEntry] = Field(default_factory=list, description="Log entries")
    total: int = Field(0, description="Total matching entries")
    filters: dict[str, Any] = Field(default_factory=dict, description="Applied filters")


# ---------------------------------------------------------------------------
# WebSocket Responses
# ---------------------------------------------------------------------------

class WebSocketMessage(BaseModel):
    """Message format for WebSocket communication."""

    type: str = Field(..., description="Message type (subscribe, unsubscribe, data, error)")
    channel: str | None = Field(None, description="Channel name")
    data: Any | None = Field(None, description="Message payload")
    error: str | None = Field(None, description="Error message")
    timestamp: str = Field(..., description="Message timestamp")
