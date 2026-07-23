"""Exception hierarchy for the Multi-Agent Engineering System.

Provides typed exceptions for every module with error codes, context dictionaries,
and recovery suggestions. Callers can catch at the right granularity — from the
broad MAEError down to specific subtypes like ModelRateLimitError.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional


# --- Error Codes ---

class ErrorCode(str, Enum):
    """Machine-readable error codes for programmatic handling."""

    # Model errors
    MODEL_NOT_FOUND = "MODEL_NOT_FOUND"
    MODEL_TIMEOUT = "MODEL_TIMEOUT"
    MODEL_RATE_LIMIT = "MODEL_RATE_LIMIT"
    MODEL_AUTH_FAILED = "MODEL_AUTH_FAILED"
    MODEL_INVALID_RESPONSE = "MODEL_INVALID_RESPONSE"
    MODEL_CONTEXT_EXCEEDED = "MODEL_CONTEXT_EXCEEDED"
    MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"

    # Agent errors
    AGENT_CONFIG_INVALID = "AGENT_CONFIG_INVALID"
    AGENT_STATE_INVALID = "AGENT_STATE_INVALID"
    AGENT_BUDGET_EXCEEDED = "AGENT_BUDGET_EXCEEDED"
    AGENT_INIT_FAILED = "AGENT_INIT_FAILED"
    AGENT_THINK_FAILED = "AGENT_THINK_FAILED"
    AGENT_ACT_FAILED = "AGENT_ACT_FAILED"
    AGENT_MAX_STEPS = "AGENT_MAX_STEPS"
    AGENT_TIMEOUT = "AGENT_TIMEOUT"

    # Tool errors
    TOOL_NOT_FOUND = "TOOL_NOT_FOUND"
    TOOL_EXECUTION_FAILED = "TOOL_EXECUTION_FAILED"
    TOOL_VALIDATION_FAILED = "TOOL_VALIDATION_FAILED"
    TOOL_TIMEOUT = "TOOL_TIMEOUT"
    TOOL_UNHEALTHY = "TOOL_UNHEALTHY"
    TOOL_UNAUTHORIZED = "TOOL_UNAUTHORIZED"

    # Graph errors
    GRAPH_CYCLE_DETECTED = "GRAPH_CYCLE_DETECTED"
    GRAPH_NODE_FAILED = "GRAPH_NODE_FAILED"
    GRAPH_TIMEOUT = "GRAPH_TIMEOUT"
    GRAPH_INVALID_STRUCTURE = "GRAPH_INVALID_STRUCTURE"
    GRAPH_NODE_NOT_FOUND = "GRAPH_NODE_NOT_FOUND"

    # Storage errors
    STORAGE_NOT_FOUND = "STORAGE_NOT_FOUND"
    STORAGE_CORRUPTION = "STORAGE_CORRUPTION"
    STORAGE_FULL = "STORAGE_FULL"
    STORAGE_ACCESS_DENIED = "STORAGE_ACCESS_DENIED"

    # Config errors
    CONFIG_NOT_FOUND = "CONFIG_NOT_FOUND"
    CONFIG_VALIDATION_FAILED = "CONFIG_VALIDATION_FAILED"
    CONFIG_PARSE_FAILED = "CONFIG_PARSE_FAILED"
    CONFIG_RELOAD_FAILED = "CONFIG_RELOAD_FAILED"

    # Serialization errors
    SERIALIZATION_TYPE_ERROR = "SERIALIZATION_TYPE_ERROR"
    SERIALIZATION_SCHEMA_ERROR = "SERIALIZATION_SCHEMA_ERROR"
    SERIALIZATION_ENCODE_FAILED = "SERIALIZATION_ENCODE_FAILED"
    SERIALIZATION_DECODE_FAILED = "SERIALIZATION_DECODE_FAILED"

    # Middleware errors
    MIDDLEWARE_CHAIN_FAILED = "MIDDLEWARE_CHAIN_FAILED"
    MIDDLEWARE_AUTH_FAILED = "MIDDLEWARE_AUTH_FAILED"
    MIDDLEWARE_RATE_LIMITED = "MIDDLEWARE_RATE_LIMITED"

    # Event errors
    EVENT_HANDLER_FAILED = "EVENT_HANDLER_FAILED"
    EVENT_PUBLISH_FAILED = "EVENT_PUBLISH_FAILED"

    # General
    UNKNOWN = "UNKNOWN"
    INTERNAL = "INTERNAL"
    NOT_IMPLEMENTED = "NOT_IMPLEMENTED"


# --- Recovery Hints ---

RECOVERY_HINTS: Dict[ErrorCode, str] = {
    ErrorCode.MODEL_NOT_FOUND: "Check model_id in ModelConfig and ensure the provider is registered.",
    ErrorCode.MODEL_TIMEOUT: "Increase timeout_seconds or reduce max_tokens. Check network connectivity.",
    ErrorCode.MODEL_RATE_LIMIT: "Back off and retry. Consider reducing request frequency or using a different provider.",
    ErrorCode.MODEL_AUTH_FAILED: "Verify API key is set in the environment variable specified by api_key_env.",
    ErrorCode.MODEL_INVALID_RESPONSE: "Report to model provider. Try adjusting temperature or max_tokens.",
    ErrorCode.MODEL_CONTEXT_EXCEEDED: "Reduce input length. Summarize or truncate messages to fit context window.",
    ErrorCode.MODEL_UNAVAILABLE: "Check provider status page. Retry after a delay.",
    ErrorCode.AGENT_CONFIG_INVALID: "Review AgentConfig fields. Required: agent_id, name, model_id.",
    ErrorCode.AGENT_STATE_INVALID: "Agent cannot perform this action in its current state. Check state machine transitions.",
    ErrorCode.AGENT_BUDGET_EXCEEDED: "Increase token_budget or time_budget_seconds in AgentConfig.",
    ErrorCode.AGENT_INIT_FAILED: "Check agent configuration and model availability.",
    ErrorCode.AGENT_THINK_FAILED: "Review model output. May indicate prompt issues or model errors.",
    ErrorCode.AGENT_ACT_FAILED: "Check tool availability and input parameters.",
    ErrorCode.AGENT_MAX_STEPS: "Increase max_steps or refine the task to reduce required steps.",
    ErrorCode.AGENT_TIMEOUT: "Increase time_budget_seconds or optimize agent logic.",
    ErrorCode.TOOL_NOT_FOUND: "Register the tool with tool_registry before use.",
    ErrorCode.TOOL_EXECUTION_FAILED: "Check tool-specific error. May need to adjust input parameters.",
    ErrorCode.TOOL_VALIDATION_FAILED: "Review tool schema via get_schema() and fix input format.",
    ErrorCode.TOOL_TIMEOUT: "Increase timeout_seconds in ToolConfig or optimize tool execution.",
    ErrorCode.TOOL_UNHEALTHY: "Run health_check(). Tool may need reinitialization or replacement.",
    ErrorCode.TOOL_UNAUTHORIZED: "Check tool credentials and permissions.",
    ErrorCode.GRAPH_CYCLE_DETECTED: "Remove cycles in graph edges. Use topological sort to validate.",
    ErrorCode.GRAPH_NODE_FAILED: "Check node configuration and upstream dependencies.",
    ErrorCode.GRAPH_TIMEOUT: "Increase graph_timeout_seconds or node_timeout_seconds.",
    ErrorCode.GRAPH_INVALID_STRUCTURE: "Ensure all nodes are connected and edges point to existing nodes.",
    ErrorCode.GRAPH_NODE_NOT_FOUND: "Verify node_id exists in the graph. Use get_node() to check.",
    ErrorCode.STORAGE_NOT_FOUND: "Check storage path and permissions.",
    ErrorCode.STORAGE_CORRUPTION: "Rebuild storage from checkpoint or backup.",
    ErrorCode.STORAGE_FULL: "Clear old data or increase storage capacity.",
    ErrorCode.STORAGE_ACCESS_DENIED: "Check file system permissions.",
    ErrorCode.CONFIG_NOT_FOUND: "Add the config source or set a programmatic override.",
    ErrorCode.CONFIG_VALIDATION_FAILED: "Review ConfigSchema. Required fields may be missing.",
    ErrorCode.CONFIG_PARSE_FAILED: "Check config file syntax. Ensure correct format (YAML/JSON/TOML).",
    ErrorCode.CONFIG_RELOAD_FAILED: "Check file permissions and format. Review ConfigWatcher logs.",
    ErrorCode.SERIALIZATION_TYPE_ERROR: "Add custom encoder for the unsupported type in JSONEncoder.",
    ErrorCode.SERIALIZATION_SCHEMA_ERROR: "Validate data matches expected schema before serialization.",
    ErrorCode.SERIALIZATION_ENCODE_FAILED: "Check for non-serializable values (e.g., bytes, sets).",
    ErrorCode.SERIALIZATION_DECODE_FAILED: "Check JSON string format. May be truncated or malformed.",
    ErrorCode.MIDDLEWARE_CHAIN_FAILED: "Review middleware order and error handling.",
    ErrorCode.MIDDLEWARE_AUTH_FAILED: "Check authentication credentials and token validity.",
    ErrorCode.MIDDLEWARE_RATE_LIMITED: "Reduce request rate or increase rate limit configuration.",
    ErrorCode.EVENT_HANDLER_FAILED: "Review handler logic. Check EventBus logs for details.",
    ErrorCode.EVENT_PUBLISH_FAILED: "Ensure EventBus is not shut down. Check event data.",
    ErrorCode.UNKNOWN: "Report this issue with full traceback and context.",
    ErrorCode.INTERNAL: "Internal error. Check logs for details.",
    ErrorCode.NOT_IMPLEMENTED: "This feature is not yet implemented.",
}


# --- Base Exception ---

class MAEError(Exception):
    """Base exception for all MAE System errors.

    Every MAE error carries:
    - error_code: Machine-readable code for programmatic handling.
    - context: Dict with additional details about the error.
    - recovery_hint: Human-readable suggestion for resolving the error.

    Example::

        try:
            await model.generate(messages)
        except ModelRateLimitError as e:
            print(f"Rate limited: {e.recovery_hint}")
            await asyncio.sleep(e.context.get("retry_after", 60))
    """

    def __init__(
        self,
        message: str,
        error_code: ErrorCode = ErrorCode.UNKNOWN,
        context: Optional[Dict[str, Any]] = None,
        recovery_hint: Optional[str] = None,
        cause: Optional[Exception] = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.context = context or {}
        self.recovery_hint = recovery_hint or RECOVERY_HINTS.get(error_code, "")
        if cause is not None:
            self.__cause__ = cause

    def to_dict(self) -> Dict[str, Any]:
        """Serialize exception to a dictionary for logging/transport."""
        return {
            "error_type": type(self).__name__,
            "message": str(self),
            "error_code": self.error_code.value,
            "context": self.context,
            "recovery_hint": self.recovery_hint,
        }

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}("
            f"code={self.error_code.value}, "
            f"msg={str(self)!r})"
        )


# --- Model Errors ---

class ModelError(MAEError):
    """Base error for model provider issues."""

    def __init__(
        self,
        message: str,
        error_code: ErrorCode = ErrorCode.UNKNOWN,
        context: Optional[Dict[str, Any]] = None,
        recovery_hint: Optional[str] = None,
        cause: Optional[Exception] = None,
    ) -> None:
        super().__init__(message, error_code, context, recovery_hint, cause)


class ModelNotFoundError(ModelError):
    """Raised when a requested model is not registered."""

    def __init__(
        self,
        model_id: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            f"Model not found: {model_id}",
            error_code=ErrorCode.MODEL_NOT_FOUND,
            context={**(context or {}), "model_id": model_id},
        )


class ModelTimeoutError(ModelError):
    """Raised when a model request exceeds the timeout."""

    def __init__(
        self,
        model_id: str,
        timeout_seconds: float,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            f"Model {model_id} timed out after {timeout_seconds}s",
            error_code=ErrorCode.MODEL_TIMEOUT,
            context={**(context or {}), "model_id": model_id, "timeout_seconds": timeout_seconds},
        )


class ModelRateLimitError(ModelError):
    """Raised when a model provider rate-limits requests."""

    def __init__(
        self,
        model_id: str,
        retry_after: Optional[float] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        ctx = {**(context or {}), "model_id": model_id}
        if retry_after is not None:
            ctx["retry_after"] = retry_after
        super().__init__(
            f"Rate limited by model provider: {model_id}"
            + (f" (retry after {retry_after}s)" if retry_after else ""),
            error_code=ErrorCode.MODEL_RATE_LIMIT,
            context=ctx,
        )


class ModelAuthError(ModelError):
    """Raised when model authentication fails."""

    def __init__(
        self,
        model_id: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            f"Authentication failed for model: {model_id}",
            error_code=ErrorCode.MODEL_AUTH_FAILED,
            context={**(context or {}), "model_id": model_id},
        )


# --- Agent Errors ---

class AgentError(MAEError):
    """Base error for agent issues."""

    def __init__(
        self,
        message: str,
        error_code: ErrorCode = ErrorCode.UNKNOWN,
        context: Optional[Dict[str, Any]] = None,
        recovery_hint: Optional[str] = None,
        cause: Optional[Exception] = None,
    ) -> None:
        super().__init__(message, error_code, context, recovery_hint, cause)


class AgentConfigError(AgentError):
    """Raised when agent configuration is invalid."""

    def __init__(
        self,
        agent_id: str,
        detail: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            f"Invalid config for agent {agent_id}: {detail}",
            error_code=ErrorCode.AGENT_CONFIG_INVALID,
            context={**(context or {}), "agent_id": agent_id, "detail": detail},
        )


class AgentStateError(AgentError):
    """Raised when an agent action is invalid in its current state."""

    def __init__(
        self,
        agent_id: str,
        current_state: str,
        attempted_action: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            f"Agent {agent_id} in state '{current_state}' cannot '{attempted_action}'",
            error_code=ErrorCode.AGENT_STATE_INVALID,
            context={
                **(context or {}),
                "agent_id": agent_id,
                "current_state": current_state,
                "attempted_action": attempted_action,
            },
        )


class AgentBudgetExceededError(AgentError):
    """Raised when an agent exceeds its token or time budget."""

    def __init__(
        self,
        agent_id: str,
        budget_type: str,
        limit: float,
        current: float,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            f"Agent {agent_id} exceeded {budget_type}: {current}/{limit}",
            error_code=ErrorCode.AGENT_BUDGET_EXCEEDED,
            context={
                **(context or {}),
                "agent_id": agent_id,
                "budget_type": budget_type,
                "limit": limit,
                "current": current,
            },
        )


# --- Tool Errors ---

class ToolError(MAEError):
    """Base error for tool issues."""

    def __init__(
        self,
        message: str,
        error_code: ErrorCode = ErrorCode.UNKNOWN,
        context: Optional[Dict[str, Any]] = None,
        recovery_hint: Optional[str] = None,
        cause: Optional[Exception] = None,
    ) -> None:
        super().__init__(message, error_code, context, recovery_hint, cause)


class ToolNotFoundError(ToolError):
    """Raised when a requested tool is not registered."""

    def __init__(
        self,
        tool_id: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            f"Tool not found: {tool_id}",
            error_code=ErrorCode.TOOL_NOT_FOUND,
            context={**(context or {}), "tool_id": tool_id},
        )


class ToolExecutionError(ToolError):
    """Raised when a tool fails during execution."""

    def __init__(
        self,
        tool_id: str,
        detail: str,
        context: Optional[Dict[str, Any]] = None,
        cause: Optional[Exception] = None,
    ) -> None:
        super().__init__(
            f"Tool {tool_id} execution failed: {detail}",
            error_code=ErrorCode.TOOL_EXECUTION_FAILED,
            context={**(context or {}), "tool_id": tool_id, "detail": detail},
            cause=cause,
        )


class ToolValidationError(ToolError):
    """Raised when tool input validation fails."""

    def __init__(
        self,
        tool_id: str,
        detail: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            f"Tool {tool_id} input validation failed: {detail}",
            error_code=ErrorCode.TOOL_VALIDATION_FAILED,
            context={**(context or {}), "tool_id": tool_id, "detail": detail},
        )


# --- Graph Errors ---

class GraphError(MAEError):
    """Base error for graph/workflow issues."""

    def __init__(
        self,
        message: str,
        error_code: ErrorCode = ErrorCode.UNKNOWN,
        context: Optional[Dict[str, Any]] = None,
        recovery_hint: Optional[str] = None,
        cause: Optional[Exception] = None,
    ) -> None:
        super().__init__(message, error_code, context, recovery_hint, cause)


class GraphCycleError(GraphError):
    """Raised when a cycle is detected in the graph."""

    def __init__(
        self,
        graph_id: str,
        cycle_path: List[str],
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            f"Cycle detected in graph {graph_id}: {' -> '.join(cycle_path)}",
            error_code=ErrorCode.GRAPH_CYCLE_DETECTED,
            context={**(context or {}), "graph_id": graph_id, "cycle_path": cycle_path},
        )


class GraphNodeError(GraphError):
    """Raised when a graph node fails during execution."""

    def __init__(
        self,
        graph_id: str,
        node_id: str,
        detail: str,
        context: Optional[Dict[str, Any]] = None,
        cause: Optional[Exception] = None,
    ) -> None:
        super().__init__(
            f"Node {node_id} in graph {graph_id} failed: {detail}",
            error_code=ErrorCode.GRAPH_NODE_FAILED,
            context={
                **(context or {}),
                "graph_id": graph_id,
                "node_id": node_id,
                "detail": detail,
            },
            cause=cause,
        )


class GraphTimeoutError(GraphError):
    """Raised when graph execution exceeds the timeout."""

    def __init__(
        self,
        graph_id: str,
        timeout_seconds: float,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            f"Graph {graph_id} timed out after {timeout_seconds}s",
            error_code=ErrorCode.GRAPH_TIMEOUT,
            context={**(context or {}), "graph_id": graph_id, "timeout_seconds": timeout_seconds},
        )


# --- Storage Errors ---

class StorageError(MAEError):
    """Base error for storage/persistence issues."""

    def __init__(
        self,
        message: str,
        error_code: ErrorCode = ErrorCode.UNKNOWN,
        context: Optional[Dict[str, Any]] = None,
        recovery_hint: Optional[str] = None,
        cause: Optional[Exception] = None,
    ) -> None:
        super().__init__(message, error_code, context, recovery_hint, cause)


class StorageNotFoundError(StorageError):
    """Raised when a storage entry is not found."""

    def __init__(
        self,
        key: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            f"Storage entry not found: {key}",
            error_code=ErrorCode.STORAGE_NOT_FOUND,
            context={**(context or {}), "key": key},
        )


class StorageCorruptionError(StorageError):
    """Raised when stored data is corrupted or unreadable."""

    def __init__(
        self,
        key: str,
        detail: str = "",
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            f"Storage corruption for key {key}" + (f": {detail}" if detail else ""),
            error_code=ErrorCode.STORAGE_CORRUPTION,
            context={**(context or {}), "key": key, "detail": detail},
        )


# --- Config Errors ---

class ConfigError(MAEError):
    """Base error for configuration issues."""

    def __init__(
        self,
        message: str,
        error_code: ErrorCode = ErrorCode.UNKNOWN,
        context: Optional[Dict[str, Any]] = None,
        recovery_hint: Optional[str] = None,
        cause: Optional[Exception] = None,
    ) -> None:
        super().__init__(message, error_code, context, recovery_hint, cause)


class ConfigNotFoundError(ConfigError):
    """Raised when a required configuration key is missing."""

    def __init__(
        self,
        key: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            f"Required config key not found: {key}",
            error_code=ErrorCode.CONFIG_NOT_FOUND,
            context={**(context or {}), "key": key},
        )


class ConfigValidationError(ConfigError):
    """Raised when configuration validation fails."""

    def __init__(
        self,
        field_path: str,
        message: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            f"Config validation failed at '{field_path}': {message}",
            error_code=ErrorCode.CONFIG_VALIDATION_FAILED,
            context={**(context or {}), "field_path": field_path, "validation_message": message},
        )


# --- Serialization Errors ---

class SerializationError(MAEError):
    """Base error for serialization/deserialization issues."""

    def __init__(
        self,
        message: str,
        error_code: ErrorCode = ErrorCode.UNKNOWN,
        context: Optional[Dict[str, Any]] = None,
        recovery_hint: Optional[str] = None,
        cause: Optional[Exception] = None,
    ) -> None:
        super().__init__(message, error_code, context, recovery_hint, cause)


class SerializationTypeError(SerializationError):
    """Raised when a type cannot be serialized."""

    def __init__(
        self,
        type_name: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            f"Cannot serialize type: {type_name}",
            error_code=ErrorCode.SERIALIZATION_TYPE_ERROR,
            context={**(context or {}), "type_name": type_name},
        )


class SerializationSchemaError(SerializationError):
    """Raised when data doesn't match expected schema."""

    def __init__(
        self,
        detail: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            f"Schema validation failed: {detail}",
            error_code=ErrorCode.SERIALIZATION_SCHEMA_ERROR,
            context={**(context or {}), "detail": detail},
        )


# --- Middleware Errors ---

class MiddlewareError(MAEError):
    """Base error for middleware issues."""

    def __init__(
        self,
        message: str,
        error_code: ErrorCode = ErrorCode.UNKNOWN,
        context: Optional[Dict[str, Any]] = None,
        recovery_hint: Optional[str] = None,
        cause: Optional[Exception] = None,
    ) -> None:
        super().__init__(message, error_code, context, recovery_hint, cause)


# --- Event Errors ---

class EventError(MAEError):
    """Base error for event system issues."""

    def __init__(
        self,
        message: str,
        error_code: ErrorCode = ErrorCode.UNKNOWN,
        context: Optional[Dict[str, Any]] = None,
        recovery_hint: Optional[str] = None,
        cause: Optional[Exception] = None,
    ) -> None:
        super().__init__(message, error_code, context, recovery_hint, cause)


# --- Error collection helper ---

class ErrorCollection:
    """Collect multiple errors and present them as a single exception.

    Useful when validating a batch of items and wanting to report all
    failures at once rather than stopping at the first.

    Example::

        errors = ErrorCollection("Batch validation")
        for item in items:
            if not validate(item):
                errors.add(ToolValidationError("tool_x", f"bad input: {item}"))
        if errors:
            raise errors.as_exception()
    """

    def __init__(self, description: str = "Multiple errors") -> None:
        self.description = description
        self._errors: List[MAEError] = []

    def add(self, error: MAEError) -> None:
        """Add an error to the collection."""
        self._errors.append(error)

    @property
    def has_errors(self) -> bool:
        return len(self._errors) > 0

    @property
    def error_count(self) -> int:
        return len(self._errors)

    def as_exception(self) -> MAEError:
        """Convert the collection to a single MAEError.

        Returns:
            MAEError with all collected errors in context.
        """
        return MAEError(
            f"{self.description}: {len(self._errors)} error(s)",
            error_code=ErrorCode.INTERNAL,
            context={
                "error_count": len(self._errors),
                "errors": [e.to_dict() for e in self._errors],
            },
        )

    def __len__(self) -> int:
        return len(self._errors)

    def __bool__(self) -> bool:
        return self.has_errors

    def __iter__(self):
        return iter(self._errors)

    def __repr__(self) -> str:
        return f"ErrorCollection({self.description!r}, count={len(self._errors)})"
