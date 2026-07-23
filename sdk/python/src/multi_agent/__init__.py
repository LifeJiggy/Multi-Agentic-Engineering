"""Multi-Agent Engineering System Python SDK.

This SDK provides a typed, production-ready client for interacting with the
Multi-Agent Engineering System API. It supports both synchronous and
asynchronous usage, automatic retries, and comprehensive error handling.

Basic usage::

    from multi_agent import MultiAgentClient, PromptCreate, AgentConfig

    client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

    # Create a prompt
    prompt = client.prompts.create(PromptCreate(
        name="code-review",
        template="Review the following code: {{code}}",
        variables=["code"],
    ))

    # Execute an agent
    result = client.agents.execute(ExecuteRequest(
        agent_id="reviewer-01",
        inputs={"code": "def foo(): pass"},
    ))
"""

from __future__ import annotations

from multi_agent.client import MultiAgentClient, AsyncMultiAgentClient
from multi_agent.models import (
    AgentConfig,
    AgentStatus,
    CreateEvalRequest,
    CreateGraphRequest,
    EvalMetric,
    EvalResult,
    EvalStatus,
    ExecuteRequest,
    ExecuteResponse,
    ExecutionStatus,
    Graph,
    GraphEdge,
    GraphNode,
    GraphStatus,
    Message,
    MessageRole,
    PaginatedResponse,
    Prompt,
    PromptCreate,
    PromptUpdate,
    PromptVersion,
    SDKError,
    APIError,
    AuthenticationError,
    NotFoundError,
    RateLimitError,
    ValidationError,
)

__version__ = "0.1.0"

__all__ = [
    # Clients
    "MultiAgentClient",
    "AsyncMultiAgentClient",
    # Prompt models
    "Prompt",
    "PromptCreate",
    "PromptUpdate",
    "PromptVersion",
    # Agent models
    "AgentConfig",
    "AgentStatus",
    "ExecuteRequest",
    "ExecuteResponse",
    "ExecutionStatus",
    # Graph models
    "Graph",
    "GraphNode",
    "GraphEdge",
    "GraphStatus",
    "CreateGraphRequest",
    # Eval models
    "EvalResult",
    "EvalMetric",
    "EvalStatus",
    "CreateEvalRequest",
    # Message models
    "Message",
    "MessageRole",
    # Common models
    "PaginatedResponse",
    # Errors
    "SDKError",
    "APIError",
    "AuthenticationError",
    "NotFoundError",
    "RateLimitError",
    "ValidationError",
]
