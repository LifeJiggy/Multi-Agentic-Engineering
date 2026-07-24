"""Comprehensive error hierarchy for the Multi-Agent Engineering System SDK.

Provides structured errors with rich context (error codes, request IDs, field-level
validation details) and convenience classmethods for constructing errors from HTTP
responses.  All public error classes inherit from :class:`MultiAgentError` which
itself inherits from :exc:`Exception`.

Typical usage::

    from multi_agent.errors import (
        MultiAgentError,
        AuthenticationError,
        RateLimitError,
        ValidationError,
    )

    try:
        client.agents.get("agent-123")
    except AuthenticationError as exc:
        print(f"Auth failed: {exc.message} (code={exc.error_code})")
    except RateLimitError as exc:
        print(f"Rate limited – retry after {exc.retry_after}s")
    except ValidationError as exc:
        for field, msg in exc.field_errors.items():
            print(f"  {field}: {msg}")
    except MultiAgentError as exc:
        print(f"SDK error: {exc.to_dict()}")
"""

from __future__ import annotations

import enum
from typing import Any


# ---------------------------------------------------------------------------
# Error code constants
# ---------------------------------------------------------------------------

class ErrorCode(str, enum.Enum):
    """Machine-readable error codes used across the SDK."""

    # Generic
    UNKNOWN = "unknown"
    INTERNAL = "internal"

    # Auth
    AUTHENTICATION_FAILED = "authentication_failed"
    AUTHORIZATION_DENIED = "authorization_denied"
    TOKEN_EXPIRED = "token_expired"
    TOKEN_INVALID = "token_invalid"
    API_KEY_INVALID = "api_key_invalid"

    # Rate limiting
    RATE_LIMITED = "rate_limited"
    QUOTA_EXCEEDED = "quota_exceeded"

    # Validation
    VALIDATION_ERROR = "validation_error"
    MISSING_FIELD = "missing_field"
    INVALID_TYPE = "invalid_type"
    INVALID_VALUE = "invalid_value"
    CONSTRAINT_VIOLATION = "constraint_violation"

    # Not found
    RESOURCE_NOT_FOUND = "resource_not_found"

    # Conflict
    RESOURCE_CONFLICT = "resource_conflict"
    DUPLICATE_RESOURCE = "duplicate_resource"
    CONCURRENT_MODIFICATION = "concurrent_modification"

    # Timeout / circuit breaker
    TIMEOUT = "timeout"
    CIRCUIT_OPEN = "circuit_open"
    CIRCUIT_HALF_OPEN = "circuit_half_open"

    # Model / provider
    MODEL_ERROR = "model_error"
    MODEL_TIMEOUT = "model_timeout"
    MODEL_OVERLOADED = "model_overloaded"
    PROVIDER_UNAVAILABLE = "provider_unavailable"

    # Agent
    AGENT_ERROR = "agent_error"
    AGENT_NOT_FOUND = "agent_not_found"
    AGENT_EXECUTION_FAILED = "agent_execution_failed"
    AGENT_CANCELLED = "agent_cancelled"

    # Tool
    TOOL_ERROR = "tool_error"
    TOOL_NOT_FOUND = "tool_not_found"
    TOOL_EXECUTION_FAILED = "tool_execution_failed"
    TOOL_TIMEOUT = "tool_timeout"

    # Graph
    GRAPH_ERROR = "graph_error"
    GRAPH_NOT_FOUND = "graph_not_found"
    GRAPH_CYCLE_DETECTED = "graph_cycle_detected"
    GRAPH_NODE_FAILED = "graph_node_failed"

    # Loop
    LOOP_ERROR = "loop_error"
    LOOP_NOT_FOUND = "loop_not_found"
    LOOP_ITERATION_FAILED = "loop_iteration_failed"
    LOOP_MAX_ITERATIONS = "loop_max_iterations"

    # Server
    SERVER_ERROR = "server_error"
    SERVICE_UNAVAILABLE = "service_unavailable"
    BAD_GATEWAY = "bad_gateway"


# ---------------------------------------------------------------------------
# Base error
# ---------------------------------------------------------------------------

class MultiAgentError(Exception):
    """Base exception for all SDK errors.

    Every SDK error carries a human-readable *message*, an optional HTTP
    *status_code*, a machine-readable *error_code*, free-form *details*, and
    an optional *request_id* for tracing.

    Attributes:
        message: Human-readable description of the error.
        status_code: HTTP status code when the error originated from the API.
        error_code: Machine-readable error code (see :class:`ErrorCode`).
        details: Arbitrary extra context (dict or string).
        request_id: Server-side request ID for log correlation.
        body: Raw response body, if available.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        error_code: str | ErrorCode | None = None,
        details: Any | None = None,
        request_id: str | None = None,
        body: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code or ErrorCode.UNKNOWN
        self.details = details
        self.request_id = request_id
        self.body = body

    def __repr__(self) -> str:
        parts = [f"message={self.message!r}"]
        if self.status_code is not None:
            parts.append(f"status_code={self.status_code}")
        if self.error_code:
            parts.append(f"error_code={self.error_code!r}")
        if self.request_id:
            parts.append(f"request_id={self.request_id!r}")
        return f"{self.__class__.__name__}({', '.join(parts)})"

    def __str__(self) -> str:
        parts = [self.message]
        if self.error_code and self.error_code != ErrorCode.UNKNOWN:
            parts.append(f"[{self.error_code}]")
        if self.request_id:
            parts.append(f"(request_id={self.request_id})")
        return " ".join(parts)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the error to a JSON-friendly dictionary."""
        d: dict[str, Any] = {
            "error_type": type(self).__name__,
            "message": self.message,
        }
        if self.status_code is not None:
            d["status_code"] = self.status_code
        if self.error_code:
            d["error_code"] = self.error_code.value if isinstance(self.error_code, ErrorCode) else self.error_code
        if self.request_id:
            d["request_id"] = self.request_id
        if self.details is not None:
            d["details"] = self.details
        return d

    @classmethod
    def from_response(
        cls,
        status_code: int,
        body: Any,
        *,
        request_id: str | None = None,
    ) -> MultiAgentError:
        """Build the appropriate error subclass from an HTTP response.

        Parses the response body (expected to be a dict or string) and
        returns a more specific error subclass when possible.

        Args:
            status_code: HTTP status code.
            body: Parsed response body (dict or str).
            request_id: Optional request ID header value.

        Returns:
            A concrete :class:`MultiAgentError` subclass instance.
        """
        message = ""
        error_code: str | None = None
        details: Any = None

        if isinstance(body, dict):
            message = body.get("detail", body.get("message", body.get("error", str(body))))
            error_code = body.get("error_code") or body.get("code")
            details = body.get("details") or body.get("errors")
        elif isinstance(body, str):
            message = body
        else:
            message = str(body) if body else ""

        _map: dict[int, type[MultiAgentError]] = {
            401: AuthenticationError,
            403: AuthorizationError,
            404: NotFoundError,
            408: TimeoutError,
            409: ConflictError,
            422: ValidationError,
            429: RateLimitError,
            500: InternalError,
            502: BadGatewayError,
            503: ServiceUnavailableError,
        }
        error_cls = _map.get(status_code, ServerError)

        kwargs: dict[str, Any] = dict(
            message=message,
            status_code=status_code,
            details=details,
            request_id=request_id,
            body=body,
        )
        if error_code:
            kwargs["error_code"] = error_code

        # RateLimitError extracts retry_after
        if error_cls is RateLimitError and isinstance(body, dict):
            retry = body.get("retry_after") or body.get("retry-after")
            if retry is not None:
                kwargs["retry_after"] = float(retry)

        # ValidationError extracts field_errors
        if error_cls is ValidationError and isinstance(body, dict):
            raw_fields = body.get("field_errors") or body.get("errors")
            if isinstance(raw_fields, dict):
                kwargs["field_errors"] = raw_fields

        # ModelError extracts model info
        if error_cls is ModelError and isinstance(body, dict):
            kwargs["model_name"] = body.get("model_name") or body.get("model")
            kwargs["provider"] = body.get("provider")

        return error_cls(**kwargs)


# ---------------------------------------------------------------------------
# HTTP-derived errors
# ---------------------------------------------------------------------------

class AuthenticationError(MultiAgentError):
    """Raised when authentication fails (HTTP 401).

    Attributes:
        error_code: Defaults to :attr:`ErrorCode.AUTHENTICATION_FAILED`.
    """

    def __init__(self, message: str = "Authentication failed", **kwargs: Any) -> None:
        kwargs.setdefault("error_code", ErrorCode.AUTHENTICATION_FAILED)
        super().__init__(message, **kwargs)


class AuthorizationError(MultiAgentError):
    """Raised when the caller lacks permission (HTTP 403)."""

    def __init__(self, message: str = "Authorization denied", **kwargs: Any) -> None:
        kwargs.setdefault("error_code", ErrorCode.AUTHORIZATION_DENIED)
        super().__init__(message, **kwargs)


class RateLimitError(MultiAgentError):
    """Raised when the API returns 429 (Too Many Requests).

    Attributes:
        retry_after: Seconds the caller should wait before retrying.
    """

    def __init__(
        self,
        message: str = "Rate limit exceeded",
        *,
        retry_after: float | None = None,
        **kwargs: Any,
    ) -> None:
        kwargs.setdefault("error_code", ErrorCode.RATE_LIMITED)
        super().__init__(message, **kwargs)
        self.retry_after = retry_after

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        if self.retry_after is not None:
            d["retry_after"] = self.retry_after
        return d


class ValidationError(MultiAgentError):
    """Raised when request validation fails (HTTP 422).

    Attributes:
        field_errors: Mapping of field name to error message(s).
    """

    def __init__(
        self,
        message: str = "Validation error",
        *,
        field_errors: dict[str, str | list[str]] | None = None,
        **kwargs: Any,
    ) -> None:
        kwargs.setdefault("error_code", ErrorCode.VALIDATION_ERROR)
        super().__init__(message, **kwargs)
        self.field_errors: dict[str, str | list[str]] = field_errors or {}

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        if self.field_errors:
            d["field_errors"] = self.field_errors
        return d


class NotFoundError(MultiAgentError):
    """Raised when the requested resource does not exist (HTTP 404)."""

    def __init__(self, message: str = "Resource not found", **kwargs: Any) -> None:
        kwargs.setdefault("error_code", ErrorCode.RESOURCE_NOT_FOUND)
        super().__init__(message, **kwargs)


class ConflictError(MultiAgentError):
    """Raised on resource conflict (HTTP 409)."""

    def __init__(self, message: str = "Resource conflict", **kwargs: Any) -> None:
        kwargs.setdefault("error_code", ErrorCode.RESOURCE_CONFLICT)
        super().__init__(message, **kwargs)


# ---------------------------------------------------------------------------
# Timeout / circuit breaker
# ---------------------------------------------------------------------------

class TimeoutError(MultiAgentError):
    """Raised when a request exceeds its deadline (HTTP 408 or client-side)."""

    def __init__(self, message: str = "Request timed out", **kwargs: Any) -> None:
        kwargs.setdefault("error_code", ErrorCode.TIMEOUT)
        super().__init__(message, **kwargs)


class CircuitBreakerError(MultiAgentError):
    """Raised when the circuit breaker is open and rejects the request.

    Attributes:
        error_code: One of :attr:`ErrorCode.CIRCUIT_OPEN` or
            :attr:`ErrorCode.CIRCUIT_HALF_OPEN`.
    """

    def __init__(
        self,
        message: str = "Circuit breaker is open",
        *,
        failure_count: int | None = None,
        reset_timeout: float | None = None,
        **kwargs: Any,
    ) -> None:
        kwargs.setdefault("error_code", ErrorCode.CIRCUIT_OPEN)
        super().__init__(message, **kwargs)
        self.failure_count = failure_count
        self.reset_timeout = reset_timeout

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        if self.failure_count is not None:
            d["failure_count"] = self.failure_count
        if self.reset_timeout is not None:
            d["reset_timeout"] = self.reset_timeout
        return d


# ---------------------------------------------------------------------------
# Model / provider errors
# ---------------------------------------------------------------------------

class ModelError(MultiAgentError):
    """Raised when the underlying LLM provider returns an error.

    Attributes:
        model_name: The model identifier that failed.
        provider: The provider name (e.g. ``openai``, ``anthropic``).
    """

    def __init__(
        self,
        message: str = "Model error",
        *,
        model_name: str | None = None,
        provider: str | None = None,
        **kwargs: Any,
    ) -> None:
        kwargs.setdefault("error_code", ErrorCode.MODEL_ERROR)
        super().__init__(message, **kwargs)
        self.model_name = model_name
        self.provider = provider

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        if self.model_name:
            d["model_name"] = self.model_name
        if self.provider:
            d["provider"] = self.provider
        return d


# ---------------------------------------------------------------------------
# Agent errors
# ---------------------------------------------------------------------------

class AgentError(MultiAgentError):
    """Raised when an agent-related operation fails.

    Attributes:
        agent_id: ID of the agent involved.
        execution_id: ID of the execution, if applicable.
    """

    def __init__(
        self,
        message: str = "Agent error",
        *,
        agent_id: str | None = None,
        execution_id: str | None = None,
        **kwargs: Any,
    ) -> None:
        kwargs.setdefault("error_code", ErrorCode.AGENT_ERROR)
        super().__init__(message, **kwargs)
        self.agent_id = agent_id
        self.execution_id = execution_id

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        if self.agent_id:
            d["agent_id"] = self.agent_id
        if self.execution_id:
            d["execution_id"] = self.execution_id
        return d


# ---------------------------------------------------------------------------
# Tool errors
# ---------------------------------------------------------------------------

class ToolError(MultiAgentError):
    """Raised when a tool invocation fails.

    Attributes:
        tool_name: Name of the tool that failed.
    """

    def __init__(
        self,
        message: str = "Tool error",
        *,
        tool_name: str | None = None,
        **kwargs: Any,
    ) -> None:
        kwargs.setdefault("error_code", ErrorCode.TOOL_ERROR)
        super().__init__(message, **kwargs)
        self.tool_name = tool_name

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        if self.tool_name:
            d["tool_name"] = self.tool_name
        return d


# ---------------------------------------------------------------------------
# Graph errors
# ---------------------------------------------------------------------------

class GraphError(MultiAgentError):
    """Raised when a graph operation fails.

    Attributes:
        graph_id: ID of the graph involved.
        node_id: ID of the node where failure occurred, if applicable.
    """

    def __init__(
        self,
        message: str = "Graph error",
        *,
        graph_id: str | None = None,
        node_id: str | None = None,
        **kwargs: Any,
    ) -> None:
        kwargs.setdefault("error_code", ErrorCode.GRAPH_ERROR)
        super().__init__(message, **kwargs)
        self.graph_id = graph_id
        self.node_id = node_id

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        if self.graph_id:
            d["graph_id"] = self.graph_id
        if self.node_id:
            d["node_id"] = self.node_id
        return d


# ---------------------------------------------------------------------------
# Loop errors
# ---------------------------------------------------------------------------

class LoopError(MultiAgentError):
    """Raised when an agent loop (iterative execution) fails.

    Attributes:
        loop_id: ID of the loop.
    """

    def __init__(
        self,
        message: str = "Loop error",
        *,
        loop_id: str | None = None,
        **kwargs: Any,
    ) -> None:
        kwargs.setdefault("error_code", ErrorCode.LOOP_ERROR)
        super().__init__(message, **kwargs)
        self.loop_id = loop_id

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        if self.loop_id:
            d["loop_id"] = self.loop_id
        return d


# ---------------------------------------------------------------------------
# Server errors
# ---------------------------------------------------------------------------

class ServerError(MultiAgentError):
    """Base class for 5xx server errors."""

    def __init__(self, message: str = "Server error", **kwargs: Any) -> None:
        kwargs.setdefault("error_code", ErrorCode.SERVER_ERROR)
        super().__init__(message, **kwargs)


class InternalError(ServerError):
    """Raised on HTTP 500 (Internal Server Error)."""

    def __init__(self, message: str = "Internal server error", **kwargs: Any) -> None:
        kwargs.setdefault("error_code", ErrorCode.INTERNAL)
        super().__init__(message, **kwargs)


class ServiceUnavailableError(ServerError):
    """Raised on HTTP 503 (Service Unavailable)."""

    def __init__(self, message: str = "Service unavailable", **kwargs: Any) -> None:
        kwargs.setdefault("error_code", ErrorCode.SERVICE_UNAVAILABLE)
        super().__init__(message, **kwargs)


class BadGatewayError(ServerError):
    """Raised on HTTP 502 (Bad Gateway)."""

    def __init__(self, message: str = "Bad gateway", **kwargs: Any) -> None:
        kwargs.setdefault("error_code", ErrorCode.BAD_GATEWAY)
        super().__init__(message, **kwargs)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def classify_status_code(status_code: int) -> type[MultiAgentError]:
    """Return the error class that corresponds to an HTTP status code.

    Args:
        status_code: HTTP status code (e.g. 401, 429, 500).

    Returns:
        The most appropriate :class:`MultiAgentError` subclass.
    """
    _mapping: dict[int, type[MultiAgentError]] = {
        400: ValidationError,
        401: AuthenticationError,
        403: AuthorizationError,
        404: NotFoundError,
        408: TimeoutError,
        409: ConflictError,
        422: ValidationError,
        429: RateLimitError,
        500: InternalError,
        502: BadGatewayError,
        503: ServiceUnavailableError,
    }
    return _mapping.get(status_code, ServerError)


__all__ = [
    # Constants
    "ErrorCode",
    # Base
    "MultiAgentError",
    # HTTP errors
    "AuthenticationError",
    "AuthorizationError",
    "RateLimitError",
    "ValidationError",
    "NotFoundError",
    "ConflictError",
    # Timeout / circuit breaker
    "TimeoutError",
    "CircuitBreakerError",
    # Model / provider
    "ModelError",
    # Agent
    "AgentError",
    # Tool
    "ToolError",
    # Graph
    "GraphError",
    # Loop
    "LoopError",
    # Server
    "ServerError",
    "InternalError",
    "ServiceUnavailableError",
    "BadGatewayError",
    # Helpers
    "classify_status_code",
]
