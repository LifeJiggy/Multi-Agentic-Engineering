"""
Base tool interface for the Multi-Agent Engineering System.

Defines the abstract tool contract, configuration, result types, and error
hierarchy that every tool implementation must follow.  All adapters and
builtins import from this module so that the executor and registry can
operate uniformly regardless of the underlying tool.
"""

from __future__ import annotations

import abc
import asyncio
import enum
import hashlib
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import (
    Any,
    ClassVar,
    Dict,
    Generic,
    List,
    Optional,
    Sequence,
    Set,
    Type,
    TypeVar,
    Union,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")

# ---------------------------------------------------------------------------
# Error hierarchy
# ---------------------------------------------------------------------------


class ToolErrorCode(enum.Enum):
    """Canonical error codes surfaced by every tool."""

    VALIDATION_ERROR = "validation_error"
    TIMEOUT = "timeout"
    PERMISSION_DENIED = "permission_denied"
    NOT_FOUND = "not_found"
    CONFLICT = "conflict"
    RATE_LIMITED = "rate_limited"
    RESOURCE_EXHAUSTED = "resource_exhausted"
    EXECUTION_ERROR = "execution_error"
    NETWORK_ERROR = "network_error"
    CONFIGURATION_ERROR = "configuration_error"
    INTERNAL_ERROR = "internal_error"
    SANDBOX_VIOLATION = "sandbox_violation"
    DEPENDENCY_MISSING = "dependency_missing"
    UNSUPPORTED_OPERATION = "unsupported_operation"


class ToolError(Exception):
    """Base exception for all tool-related errors.

    Attributes:
        code: Canonical error code for programmatic handling.
        message: Human-readable description.
        details: Arbitrary metadata (e.g. field names, retry-after).
        recoverable: Whether the caller may safely retry.
    """

    def __init__(
        self,
        code: ToolErrorCode,
        message: str,
        details: Optional[Dict[str, Any]] = None,
        recoverable: bool = False,
        cause: Optional[BaseException] = None,
    ) -> None:
        self.code = code
        self.message = message
        self.details = details or {}
        self.recoverable = recoverable
        super().__init__(f"[{code.value}] {message}")
        if cause is not None:
            self.__cause__ = cause

    def to_dict(self) -> Dict[str, Any]:
        return {
            "error": True,
            "code": self.code.value,
            "message": self.message,
            "details": self.details,
            "recoverable": self.recoverable,
        }


class ToolValidationError(ToolError):
    """Raised when input validation fails."""

    def __init__(
        self,
        message: str,
        field_errors: Optional[Dict[str, str]] = None,
        **kwargs: Any,
    ) -> None:
        details = kwargs.pop("details", {})
        if field_errors:
            details["field_errors"] = field_errors
        super().__init__(
            code=ToolErrorCode.VALIDATION_ERROR,
            message=message,
            details=details,
            recoverable=False,
            **kwargs,
        )


class ToolTimeoutError(ToolError):
    """Raised when a tool execution exceeds its time budget."""

    def __init__(
        self,
        message: str = "Tool execution timed out",
        timeout_seconds: Optional[float] = None,
        **kwargs: Any,
    ) -> None:
        details = kwargs.pop("details", {})
        if timeout_seconds is not None:
            details["timeout_seconds"] = timeout_seconds
        super().__init__(
            code=ToolErrorCode.TIMEOUT,
            message=message,
            details=details,
            recoverable=True,
            **kwargs,
        )


class ToolPermissionError(ToolError):
    """Raised when the tool lacks required permissions."""

    def __init__(
        self,
        message: str = "Permission denied",
        required_permission: Optional[str] = None,
        **kwargs: Any,
    ) -> None:
        details = kwargs.pop("details", {})
        if required_permission:
            details["required_permission"] = required_permission
        super().__init__(
            code=ToolErrorCode.PERMISSION_DENIED,
            message=message,
            details=details,
            recoverable=False,
            **kwargs,
        )


class ToolNotFoundError(ToolError):
    """Raised when a requested tool or resource is not found."""

    def __init__(self, message: str = "Tool not found", **kwargs: Any) -> None:
        super().__init__(
            code=ToolErrorCode.NOT_FOUND,
            message=message,
            recoverable=False,
            **kwargs,
        )


class ToolRateLimitError(ToolError):
    """Raised when the tool hits an external rate limit."""

    def __init__(
        self,
        message: str = "Rate limited",
        retry_after: Optional[float] = None,
        **kwargs: Any,
    ) -> None:
        details = kwargs.pop("details", {})
        if retry_after is not None:
            details["retry_after_seconds"] = retry_after
        super().__init__(
            code=ToolErrorCode.RATE_LIMITED,
            message=message,
            details=details,
            recoverable=True,
            **kwargs,
        )


class ToolSandboxViolation(ToolError):
    """Raised when execution violates sandbox constraints."""

    def __init__(
        self,
        message: str = "Sandbox violation",
        violation_type: Optional[str] = None,
        **kwargs: Any,
    ) -> None:
        details = kwargs.pop("details", {})
        if violation_type:
            details["violation_type"] = violation_type
        super().__init__(
            code=ToolErrorCode.SANDBOX_VIOLATION,
            message=message,
            details=details,
            recoverable=False,
            **kwargs,
        )


# ---------------------------------------------------------------------------
# Tool result
# ---------------------------------------------------------------------------


class ResultStatus(enum.Enum):
    """Status of a completed tool execution."""

    SUCCESS = "success"
    PARTIAL = "partial"
    FAILURE = "failure"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


@dataclass
class ToolResult(Generic[T]):
    """Standardized result wrapper returned by every tool execution.

    Attributes:
        status: Outcome status.
        data: The payload produced by the tool (may be ``None`` on failure).
        error: Populated when status is not SUCCESS.
        metadata: Arbitrary key-value pairs (tokens used, latency, etc.).
        execution_id: Unique identifier for this execution.
        tool_name: Name of the tool that produced this result.
        duration_ms: Wall-clock time in milliseconds.
        created_at: ISO-8601 timestamp of when the result was created.
    """

    status: ResultStatus
    data: Optional[T] = None
    error: Optional[ToolError] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    execution_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    tool_name: str = ""
    duration_ms: float = 0.0
    created_at: float = field(default_factory=time.time)

    # Convenience helpers ---------------------------------------------------

    @property
    def success(self) -> bool:
        return self.status == ResultStatus.SUCCESS

    @property
    def failed(self) -> bool:
        return self.status in (ResultStatus.FAILURE, ResultStatus.CANCELLED)

    def unwrap(self) -> T:
        """Return *data* or raise the stored :class:`ToolError`."""
        if self.error:
            raise self.error
        if self.data is None:
            raise ToolError(
                ToolErrorCode.INTERNAL_ERROR,
                "Result has no data and no error",
            )
        return self.data

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "status": self.status.value,
            "execution_id": self.execution_id,
            "tool_name": self.tool_name,
            "duration_ms": round(self.duration_ms, 2),
            "created_at": self.created_at,
            "metadata": self.metadata,
        }
        if self.data is not None:
            out["data"] = self.data
        if self.error is not None:
            out["error"] = self.error.to_dict()
        return out

    def fingerprint(self) -> str:
        """Deterministic hash for deduplication / caching."""
        raw = f"{self.tool_name}:{self.status.value}:{self.execution_id}"
        return hashlib.sha256(raw.encode()).hexdigest()[:12]


# ---------------------------------------------------------------------------
# Tool configuration
# ---------------------------------------------------------------------------


@dataclass
class ToolConfig:
    """Configuration envelope for a tool instance.

    Attributes:
        name: Unique human-readable tool name (e.g. ``"file_ops"``).
        version: Semver string.
        enabled: Whether the tool is active.
        timeout_seconds: Default execution timeout.
        max_retries: How many times to retry on recoverable errors.
        retry_backoff_base: Base for exponential back-off (seconds).
        permissions: Set of permission strings required by this tool.
        tags: Arbitrary labels used for discovery / filtering.
        max_concurrent: Max parallel executions allowed (0 = unlimited).
        sandbox_enabled: Whether sandbox restrictions apply.
        config: Tool-specific key-value settings.
    """

    name: str
    version: str = "0.1.0"
    enabled: bool = True
    timeout_seconds: float = 60.0
    max_retries: int = 2
    retry_backoff_base: float = 1.0
    permissions: Set[str] = field(default_factory=set)
    tags: Set[str] = field(default_factory=set)
    max_concurrent: int = 0
    sandbox_enabled: bool = True
    config: Dict[str, Any] = field(default_factory=dict)

    def fingerprint(self) -> str:
        return f"{self.name}@{self.version}"


@dataclass
class ToolCapability:
    """Describes one capability a tool provides.

    The registry uses capabilities for discovery: a caller says "I need
    ``read_file``" and the registry returns the tool that offers it.
    """

    name: str
    description: str = ""
    input_schema: Dict[str, Any] = field(default_factory=dict)
    output_schema: Dict[str, Any] = field(default_factory=dict)
    tags: Set[str] = field(default_factory=set)


# ---------------------------------------------------------------------------
# Abstract base tool
# ---------------------------------------------------------------------------


class BaseTool(abc.ABC):
    """Abstract base class that every tool must subclass.

    Subclasses **must** implement:

    * :pymethod:`_execute` – the actual work.
    * :pymeth:`get_schema` – JSON-Schema-style input descriptor.

    Subclasses **may** override:

    * :pymeth:`validate_input` – custom pre-execution validation.
    * :pymeth:`health_check` – liveness / readiness probe.
    * :pymeth:`get_capabilities` – for capability-based discovery.
    """

    # ---- class-level metadata ----

    _config: ClassVar[Optional[ToolConfig]] = None

    def __init__(self, config: Optional[ToolConfig] = None) -> None:
        self._config = config or self._default_config()
        self._logger = logging.getLogger(
            f"tools.{self._config.name}",
        )
        self._execution_count: int = 0
        self._error_count: int = 0
        self._total_duration_ms: float = 0.0

    # ---- abstract interface ----

    @abc.abstractmethod
    async def _execute(
        self, params: Dict[str, Any], context: "ToolContext"
    ) -> ToolResult:
        """Perform the tool's core operation.

        Args:
            params: Validated input parameters.
            context: Execution context (caller identity, trace, etc.).

        Returns:
            A :class:`ToolResult` wrapping the outcome.
        """

    @abc.abstractmethod
    def get_schema(self) -> Dict[str, Any]:
        """Return a JSON-Schema dict describing accepted input parameters."""

    # ---- optional overrides ----

    def get_config(self) -> ToolConfig:
        return self._config

    def get_capabilities(self) -> List[ToolCapability]:
        """Capabilities this tool offers (used by the registry)."""
        return []

    async def validate_input(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Validate and normalise *params* before execution.

        Default implementation checks required fields from the schema.
        Override for richer validation.
        """
        schema = self.get_schema()
        required = schema.get("required", [])
        properties = schema.get("properties", {})
        errors: Dict[str, str] = {}

        for field_name in required:
            if field_name not in params:
                errors[field_name] = f"Required field '{field_name}' is missing"

        for key, value in params.items():
            prop = properties.get(key, {})
            expected_type = prop.get("type")
            if expected_type and key in params:
                if expected_type == "string" and not isinstance(value, str):
                    errors[key] = f"Expected string, got {type(value).__name__}"
                elif expected_type == "integer" and not isinstance(value, int):
                    errors[key] = f"Expected integer, got {type(value).__name__}"
                elif expected_type == "number" and not isinstance(value, (int, float)):
                    errors[key] = f"Expected number, got {type(value).__name__}"
                elif expected_type == "boolean" and not isinstance(value, bool):
                    errors[key] = f"Expected boolean, got {type(value).__name__}"
                elif expected_type == "array" and not isinstance(value, list):
                    errors[key] = f"Expected array, got {type(value).__name__}"
                elif expected_type == "object" and not isinstance(value, dict):
                    errors[key] = f"Expected object, got {type(value).__name__}"

        if errors:
            raise ToolValidationError(
                f"Validation failed for {self._config.name}",
                field_errors=errors,
            )
        return params

    async def health_check(self) -> Dict[str, Any]:
        """Return a health/status dict.

        Override in subclasses to verify external dependencies.
        """
        return {
            "tool": self._config.name,
            "status": "healthy",
            "enabled": self._config.enabled,
            "execution_count": self._execution_count,
            "error_count": self._error_count,
            "avg_duration_ms": (
                round(self._total_duration_ms / self._execution_count, 2)
                if self._execution_count
                else 0
            ),
        }

    async def setup(self) -> None:
        """One-time initialisation called by the executor after construction."""

    async def teardown(self) -> None:
        """Graceful cleanup called by the executor before disposal."""

    # ---- public entry-point (DO NOT override) ----

    async def execute(
        self,
        params: Dict[str, Any],
        context: Optional["ToolContext"] = None,
    ) -> ToolResult:
        """Validate, execute, and wrap the result.

        This is the method the :class:`ToolExecutor` calls.  Subclasses
        should implement ``_execute`` instead.
        """
        if not self._config.enabled:
            return ToolResult(
                status=ResultStatus.SKIPPED,
                error=ToolError(
                    ToolErrorCode.CONFIGURATION_ERROR,
                    f"Tool '{self._config.name}' is disabled",
                ),
                tool_name=self._config.name,
            )

        ctx = context or ToolContext()
        start = time.monotonic()
        try:
            validated = await self.validate_input(params)
            result = await self._execute(validated, ctx)
            result.tool_name = self._config.name
            return result
        except ToolError as exc:
            self._error_count += 1
            self._logger.warning("Tool error: %s", exc)
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=exc,
                tool_name=self._config.name,
                duration_ms=(time.monotonic() - start) * 1000,
            )
        except Exception as exc:
            self._error_count += 1
            self._logger.exception("Unexpected error in %s", self._config.name)
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.INTERNAL_ERROR,
                    str(exc),
                    cause=exc,
                ),
                tool_name=self._config.name,
                duration_ms=(time.monotonic() - start) * 1000,
            )
        finally:
            elapsed = (time.monotonic() - start) * 1000
            self._execution_count += 1
            self._total_duration_ms += elapsed

    # ---- internal helpers ----

    @staticmethod
    def _default_config() -> ToolConfig:
        raise NotImplementedError(
            "Subclass must either pass a ToolConfig or override _default_config"
        )


# ---------------------------------------------------------------------------
# Tool context (passed into every execution)
# ---------------------------------------------------------------------------


@dataclass
class ToolContext:
    """Execution context injected into every tool call.

    Attributes:
        caller_id: Identifier for the agent or user invoking the tool.
        session_id: Session / conversation identifier.
        trace_id: Distributed-tracing identifier for log correlation.
        workspace: Root directory the tool should treat as its workspace.
        permissions: Set of permissions the caller holds.
        extra: Arbitrary provider-specific data.
    """

    caller_id: str = ""
    session_id: str = ""
    trace_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    workspace: str = "."
    permissions: Set[str] = field(default_factory=set)
    extra: Dict[str, Any] = field(default_factory=dict)

    def has_permission(self, perm: str) -> bool:
        return "*" in self.permissions or perm in self.permissions


# ---------------------------------------------------------------------------
# Type helpers used across the module
# ---------------------------------------------------------------------------

ToolClass = Type[BaseTool]
ToolInstance = BaseTool
ToolParams = Dict[str, Any]
ToolOutput = Any
