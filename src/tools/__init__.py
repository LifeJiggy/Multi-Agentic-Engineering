"""
Tools module for the Multi-Agent Engineering System.

Provides the base tool interface, executor with sandboxing, registry for
discovery, and a rich collection of built-in tools and third-party adapters.
"""

from .base import (
    BaseTool,
    ResultStatus,
    ToolCapability,
    ToolConfig,
    ToolContext,
    ToolError,
    ToolErrorCode,
    ToolNotFoundError,
    ToolPermissionError,
    ToolRateLimitError,
    ToolResult,
    ToolSandboxViolation,
    ToolTimeoutError,
    ToolValidationError,
)
from .executor import (
    ExecutorStats,
    ExecutionMetrics,
    RetryPolicy,
    SandboxConfig,
    ToolExecutor,
)
from .registry import DiscoveryQuery, ToolRegistry

__all__ = [
    "BaseTool",
    "DiscoveryQuery",
    "ExecutorStats",
    "ExecutionMetrics",
    "ResultStatus",
    "RetryPolicy",
    "SandboxConfig",
    "ToolCapability",
    "ToolConfig",
    "ToolContext",
    "ToolError",
    "ToolErrorCode",
    "ToolExecutor",
    "ToolNotFoundError",
    "ToolPermissionError",
    "ToolRateLimitError",
    "ToolRegistry",
    "ToolResult",
    "ToolSandboxViolation",
    "ToolTimeoutError",
    "ToolValidationError",
]
