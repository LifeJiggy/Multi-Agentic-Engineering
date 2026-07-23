"""
Tool usage hooks for the Multi-Agent Engineering System.

Provides hooks that execute during tool usage: validation, logging,
timeout enforcement, sandboxing, and result transformation.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Pattern,
    Set,
    Tuple,
    Type,
    Union,
)

from .base import (
    AsyncBaseHook,
    BaseHook,
    HookContext,
    HookPriority,
    HookResult,
    LifecycleEvent,
)

logger = logging.getLogger(__name__)


@dataclass
class ToolCall:
    """Information about a tool invocation."""

    tool_name: str
    tool_class: Optional[Type] = None
    args: Dict[str, Any] = field(default_factory=dict)
    kwargs: Dict[str, Any] = field(default_factory=dict)
    caller_id: str = ""
    session_id: str = ""
    timestamp: float = field(default_factory=time.time)


@dataclass
class ToolResult:
    """Result of a tool invocation."""

    success: bool
    output: Any = None
    error: Optional[str] = None
    duration_ms: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SandboxConfig:
    """Configuration for tool sandboxing."""

    allowed_paths: List[str] = field(default_factory=list)
    blocked_paths: List[str] = field(default_factory=list)
    max_file_size: int = 10 * 1024 * 1024
    allowed_commands: Optional[List[str]] = None
    blocked_commands: Optional[List[str]] = None
    network_allowed: bool = True
    max_execution_time: float = 300.0


class ToolValidationHook(BaseHook[Dict[str, Any]]):
    """Validates tool calls before execution.

    Checks tool permissions, argument validity, and safety constraints.
    """

    def __init__(
        self,
        allowed_tools: Optional[Set[str]] = None,
        blocked_tools: Optional[Set[str]] = None,
        argument_validators: Optional[Dict[str, Callable[[Dict[str, Any]], List[str]]]] = None,
        max_args_size: int = 1000000,
        priority: HookPriority = HookPriority.CRITICAL,
    ) -> None:
        super().__init__(name="ToolValidation", priority=priority)
        self._allowed_tools = allowed_tools
        self._blocked_tools = blocked_tools or set()
        self._argument_validators = argument_validators or {}
        self._max_args_size = max_args_size
        self._validation_successes: int = 0
        self._validation_failures: int = 0
        self._blocked_attempts: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_TOOL_USE

    def _check_tool_permission(self, tool_name: str) -> Tuple[bool, Optional[str]]:
        """Check if a tool is allowed to be used."""
        if tool_name in self._blocked_tools:
            return False, f"Tool '{tool_name}' is blocked"

        if self._allowed_tools is not None:
            if tool_name not in self._allowed_tools:
                return False, f"Tool '{tool_name}' is not in the allowed list"

        return True, None

    def _validate_arguments_size(self, args: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
        """Validate that arguments don't exceed size limits."""
        try:
            args_size = len(json.dumps(args, default=str))
            if args_size > self._max_args_size:
                return False, f"Arguments too large: {args_size} > {self._max_args_size}"
        except (TypeError, ValueError):
            pass
        return True, None

    def _run_custom_validators(
        self, tool_name: str, args: Dict[str, Any]
    ) -> List[str]:
        """Run custom argument validators."""
        errors = []
        validator = self._argument_validators.get(tool_name)
        if validator:
            try:
                validator_errors = validator(args)
                errors.extend(validator_errors)
            except Exception as exc:
                errors.append(f"Validator error: {exc}")
        return errors

    def _check_dangerous_patterns(self, args: Dict[str, Any]) -> List[str]:
        """Check for potentially dangerous patterns in arguments."""
        warnings = []
        args_str = json.dumps(args, default=str).lower()

        dangerous_patterns = [
            (r"rm\s+-rf", "dangerous_command"),
            (r"drop\s+table", "dangerous_sql"),
            (r"delete\s+from", "dangerous_sql"),
            (r"<script>", "potential_xss"),
            (r"eval\s*\(", "code_execution"),
            (r"exec\s*\(", "code_execution"),
            (r"os\.system", "system_call"),
            (r"subprocess", "subprocess_call"),
        ]

        for pattern, warning_type in dangerous_patterns:
            if re.search(pattern, args_str):
                warnings.append(warning_type)

        return warnings

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Validate the tool call."""
        tool_name = data.get("tool_name", "")
        args = data.get("args", {})

        allowed, reason = self._check_tool_permission(tool_name)
        if not allowed:
            self._blocked_attempts += 1
            self._validation_failures += 1
            return HookResult.fail(
                reason or f"Tool '{tool_name}' not permitted",
                tool_name=tool_name,
                blocked=True,
            )

        size_ok, size_reason = self._validate_arguments_size(args)
        if not size_ok:
            self._validation_failures += 1
            return HookResult.fail(
                size_reason or "Arguments too large",
                tool_name=tool_name,
            )

        custom_errors = self._run_custom_validators(tool_name, args)
        if custom_errors:
            self._validation_failures += 1
            return HookResult.fail(
                f"Argument validation failed: {'; '.join(custom_errors)}",
                tool_name=tool_name,
                validation_errors=custom_errors,
            )

        dangerous = self._check_dangerous_patterns(args)
        if dangerous:
            self._logger.warning(
                "Dangerous patterns detected in tool '%s': %s",
                tool_name,
                dangerous,
            )
            data["dangerous_patterns"] = dangerous

        self._validation_successes += 1
        return HookResult.ok(
            data=data,
            tool_name=tool_name,
            dangerous_patterns=dangerous,
        )

    @property
    def validation_stats(self) -> Dict[str, Any]:
        """Validation statistics."""
        return {
            "successes": self._validation_successes,
            "failures": self._validation_failures,
            "blocked_attempts": self._blocked_attempts,
        }


class ToolLoggingHook(BaseHook[Dict[str, Any]]):
    """Logs tool invocations and results.

    Records tool calls, arguments, timing, and outcomes for
    debugging and auditing.
    """

    def __init__(
        self,
        log_level: int = logging.DEBUG,
        include_args: bool = True,
        include_result: bool = True,
        max_arg_log_length: int = 1000,
        max_result_log_length: int = 1000,
        sensitive_fields: Optional[Set[str]] = None,
        priority: HookPriority = HookPriority.BACKGROUND,
    ) -> None:
        super().__init__(name="ToolLogging", priority=priority)
        self._log_level = log_level
        self._include_args = include_args
        self._include_result = include_result
        self._max_arg_log_length = max_arg_log_length
        self._max_result_log_length = max_result_log_length
        self._sensitive_fields = sensitive_fields or {"password", "secret", "token", "api_key"}
        self._call_log: List[Dict[str, Any]] = []
        self._max_log_size = 10000
        self._total_calls: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_TOOL_USE

    def _redact_sensitive(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Redact sensitive fields from logged data."""
        redacted = {}
        for key, value in data.items():
            if key.lower() in self._sensitive_fields:
                redacted[key] = "***REDACTED***"
            elif isinstance(value, dict):
                redacted[key] = self._redact_sensitive(value)
            else:
                redacted[key] = value
        return redacted

    def _truncate(self, text: str, max_length: int) -> str:
        """Truncate text for logging."""
        if len(text) <= max_length:
            return text
        return text[:max_length] + f"... [{len(text)} total]"

    def _log_call(self, data: Dict[str, Any], context: HookContext) -> None:
        """Log the tool call."""
        entry = {
            "hook_id": context.hook_id,
            "session_id": context.session_id,
            "agent_id": context.agent_id,
            "tool_name": data.get("tool_name", "unknown"),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        if self._include_args:
            args = data.get("args", {})
            redacted = self._redact_sensitive(args)
            entry["args"] = redacted

        self._call_log.append(entry)
        if len(self._call_log) > self._max_log_size:
            self._call_log = self._call_log[-self._max_log_size // 2 :]

        args_preview = ""
        if self._include_args:
            args_str = json.dumps(data.get("args", {}), default=str, ensure_ascii=False)
            args_preview = self._truncate(args_str, 200)

        self._logger.log(
            self._log_level,
            "Tool call: %s args=%s session=%s",
            entry["tool_name"],
            args_preview,
            context.session_id,
        )

    def _log_result(self, data: Dict[str, Any], result: Dict[str, Any], context: HookContext) -> None:
        """Log the tool result."""
        if not self._include_result:
            return

        output = result.get("output", "")
        if isinstance(output, str):
            output_preview = self._truncate(output, self._max_result_log_length)
        else:
            output_preview = str(output)[:self._max_result_log_length]

        self._logger.log(
            self._log_level,
            "Tool result: %s success=%s output_preview=%s",
            data.get("tool_name", "unknown"),
            result.get("success", True),
            output_preview[:200],
        )

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Log the tool call."""
        self._log_call(data, context)
        self._total_calls += 1

        data["log_timestamp"] = time.time()

        return HookResult.ok(data=data)

    def after(self, context: HookContext, data: Dict[str, Any], result: Any) -> HookResult:
        """Log the tool result."""
        if isinstance(result, dict):
            self._log_result(data, result, context)
        return HookResult.ok(data=result)

    @property
    def recent_calls(self) -> List[Dict[str, Any]]:
        """Get recent tool call log entries."""
        return list(self._call_log[-100:])

    @property
    def logging_stats(self) -> Dict[str, Any]:
        """Logging statistics."""
        return {
            "total_calls_logged": self._total_calls,
            "log_size": len(self._call_log),
        }


class ToolTimeoutHook(BaseHook[Dict[str, Any]]):
    """Enforces timeouts on tool execution.

    Terminates tools that exceed their allowed execution time.
    """

    def __init__(
        self,
        default_timeout: float = 30.0,
        tool_timeouts: Optional[Dict[str, float]] = None,
        on_timeout: Optional[Callable[[str, float], None]] = None,
        priority: HookPriority = HookPriority.HIGH,
    ) -> None:
        super().__init__(name="ToolTimeout", priority=priority)
        self._default_timeout = default_timeout
        self._tool_timeouts = tool_timeouts or {}
        self._on_timeout = on_timeout
        self._timeout_count: int = 0
        self._tool_start_times: Dict[str, float] = {}

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_TOOL_USE

    def _get_timeout(self, tool_name: str) -> float:
        """Get timeout for a specific tool."""
        return self._tool_timeouts.get(tool_name, self._default_timeout)

    def _check_timeout(self, tool_name: str, hook_id: str) -> bool:
        """Check if the tool has exceeded its timeout."""
        start_key = f"{hook_id}:{tool_name}"
        start_time = self._tool_start_times.get(start_key)
        if start_time is None:
            return False

        elapsed = time.time() - start_time
        timeout = self._get_timeout(tool_name)
        return elapsed > timeout

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Record tool start time."""
        tool_name = data.get("tool_name", "unknown")
        start_key = f"{context.hook_id}:{tool_name}"
        self._tool_start_times[start_key] = time.time()

        timeout = self._get_timeout(tool_name)
        data["tool_timeout"] = timeout

        return HookResult.ok(data=data, timeout=timeout)

    def after(self, context: HookContext, data: Dict[str, Any], result: Any) -> HookResult:
        """Check if tool execution was within timeout."""
        tool_name = data.get("tool_name", "unknown")
        start_key = f"{context.hook_id}:{tool_name}"
        start_time = self._tool_start_times.pop(start_key, time.time())
        elapsed_ms = (time.time() - start_time) * 1000

        timeout = self._get_timeout(tool_name)

        if elapsed_ms > timeout * 1000:
            self._timeout_count += 1
            if self._on_timeout:
                try:
                    self._on_timeout(tool_name, elapsed_ms / 1000)
                except Exception as exc:
                    self._logger.warning("Timeout callback failed: %s", exc)

            self._logger.warning(
                "Tool timeout: %s took %.1fs (limit: %.1fs)",
                tool_name,
                elapsed_ms / 1000,
                timeout,
            )

            return HookResult.ok(
                data=data,
                timed_out=True,
                elapsed_ms=elapsed_ms,
                timeout=timeout,
            )

        return HookResult.ok(
            data=data,
            timed_out=False,
            elapsed_ms=elapsed_ms,
        )

    def set_timeout(self, tool_name: str, timeout: float) -> None:
        """Set timeout for a specific tool."""
        self._tool_timeouts[tool_name] = timeout

    @property
    def timeout_stats(self) -> Dict[str, Any]:
        """Timeout statistics."""
        return {
            "total_timeouts": self._timeout_count,
            "default_timeout": self._default_timeout,
            "custom_timeouts": len(self._tool_timeouts),
        }


class ToolSandboxHook(BaseHook[Dict[str, Any]]):
    """Enforces sandboxing constraints on tool execution.

    Restricts file system access, command execution, and network
    operations based on security policies.
    """

    def __init__(
        self,
        config: Optional[SandboxConfig] = None,
        violation_handler: Optional[Callable[[str, Dict[str, Any]], None]] = None,
        priority: HookPriority = HookPriority.CRITICAL,
    ) -> None:
        super().__init__(name="ToolSandbox", priority=priority)
        self._config = config or SandboxConfig()
        self._violation_handler = violation_handler
        self._violations: List[Dict[str, Any]] = []
        self._blocked_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_TOOL_USE

    def _check_path_access(self, path: str) -> Tuple[bool, Optional[str]]:
        """Check if a file path is allowed."""
        normalized = os.path.normpath(path)

        for blocked in self._config.blocked_paths:
            if normalized.startswith(os.path.normpath(blocked)):
                return False, f"Access to blocked path: {blocked}"

        if self._config.allowed_paths:
            allowed = False
            for allowed_path in self._config.allowed_paths:
                if normalized.startswith(os.path.normpath(allowed_path)):
                    allowed = True
                    break
            if not allowed:
                return False, f"Path not in allowed list: {normalized}"

        return True, None

    def _check_command_execution(self, command: str) -> Tuple[bool, Optional[str]]:
        """Check if a command is allowed to be executed."""
        if self._config.blocked_commands:
            for blocked in self._config.blocked_commands:
                if blocked.lower() in command.lower():
                    return False, f"Blocked command pattern: {blocked}"

        if self._config.allowed_commands is not None:
            allowed = False
            for allowed_cmd in self._config.allowed_commands:
                if allowed_cmd.lower() in command.lower():
                    allowed = True
                    break
            if not allowed:
                return False, f"Command not in allowed list: {command[:100]}"

        return True, None

    def _check_file_size(self, file_path: str) -> Tuple[bool, Optional[str]]:
        """Check if a file is within size limits."""
        if os.path.exists(file_path):
            size = os.path.getsize(file_path)
            if size > self._config.max_file_size:
                return False, f"File too large: {size} > {self._config.max_file_size}"
        return True, None

    def _check_network_access(self, data: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
        """Check if network access is allowed."""
        if not self._config.network_allowed:
            url = data.get("url") or data.get("args", {}).get("url")
            if url:
                return False, "Network access is disabled"
        return True, None

    def _record_violation(self, violation_type: str, details: Dict[str, Any]) -> None:
        """Record a sandbox violation."""
        violation = {
            "type": violation_type,
            "timestamp": time.time(),
            "details": details,
        }
        self._violations.append(violation)
        self._blocked_count += 1

        if self._violation_handler:
            try:
                self._violation_handler(violation_type, details)
            except Exception as exc:
                self._logger.error("Violation handler failed: %s", exc)

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Enforce sandbox constraints."""
        tool_name = data.get("tool_name", "")
        args = data.get("args", {})

        if "path" in args:
            allowed, reason = self._check_path_access(args["path"])
            if not allowed:
                self._record_violation("path_access", {
                    "tool": tool_name,
                    "path": args["path"],
                    "reason": reason,
                })
                return HookResult.fail(reason or "Path access denied")

        if "command" in args:
            allowed, reason = self._check_command_execution(args["command"])
            if not allowed:
                self._record_violation("command_execution", {
                    "tool": tool_name,
                    "command": args["command"][:200],
                    "reason": reason,
                })
                return HookResult.fail(reason or "Command execution denied")

        if "file_path" in args:
            allowed, reason = self._check_file_size(args["file_path"])
            if not allowed:
                self._record_violation("file_size", {
                    "tool": tool_name,
                    "file_path": args["file_path"],
                    "reason": reason,
                })
                return HookResult.fail(reason or "File size exceeded")

        allowed, reason = self._check_network_access(data)
        if not allowed:
            self._record_violation("network_access", {
                "tool": tool_name,
                "reason": reason,
            })
            return HookResult.fail(reason or "Network access denied")

        data["sandbox_checked"] = True
        return HookResult.ok(data=data)

    @property
    def sandbox_stats(self) -> Dict[str, Any]:
        """Sandbox statistics."""
        violation_types: Dict[str, int] = defaultdict(int)
        for v in self._violations:
            violation_types[v["type"]] += 1
        return {
            "total_violations": len(self._violations),
            "blocked_count": self._blocked_count,
            "violations_by_type": dict(violation_types),
        }


class ToolResultTransformHook(BaseHook[Dict[str, Any]]):
    """Transforms tool results before they reach the agent.

    Applies post-processing, validation, and enrichment to tool outputs.
    """

    def __init__(
        self,
        transformers: Optional[Dict[str, Callable[[Any], Any]]] = None,
        global_transformers: Optional[List[Callable[[str, Any], Any]]] = None,
        max_result_size: int = 100000,
        truncate_results: bool = True,
        priority: HookPriority = HookPriority.LOW,
    ) -> None:
        super().__init__(name="ToolResultTransform", priority=priority)
        self._transformers = transformers or {}
        self._global_transformers = global_transformers or []
        self._max_result_size = max_result_size
        self._truncate_results = truncate_results
        self._transformation_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_TOOL_RESULT

    def _truncate_result(self, result: Any) -> Any:
        """Truncate oversized results."""
        if not self._truncate_results:
            return result

        if isinstance(result, str) and len(result) > self._max_result_size:
            return result[: self._max_result_size] + f"\n... [truncated, {len(result)} total chars]"

        if isinstance(result, dict):
            try:
                serialized = json.dumps(result, default=str)
                if len(serialized) > self._max_result_size:
                    return {
                        "_truncated": True,
                        "_original_size": len(serialized),
                        "output": str(result)[: self._max_result_size],
                    }
            except (TypeError, ValueError):
                pass

        return result

    def _apply_tool_transformer(self, tool_name: str, result: Any) -> Any:
        """Apply tool-specific transformer."""
        transformer = self._transformers.get(tool_name)
        if transformer:
            try:
                return transformer(result)
            except Exception as exc:
                self._logger.warning(
                    "Tool transformer for '%s' failed: %s", tool_name, exc
                )
        return result

    def _apply_global_transformers(self, tool_name: str, result: Any) -> Any:
        """Apply global transformers."""
        transformed = result
        for transformer in self._global_transformers:
            try:
                transformed = transformer(tool_name, transformed)
            except Exception as exc:
                self._logger.warning("Global transformer failed: %s", exc)
        return transformed

    def _validate_result_structure(self, result: Any) -> List[str]:
        """Validate the structure of the result."""
        warnings = []
        if result is None:
            warnings.append("Result is None")
        if isinstance(result, str) and len(result) == 0:
            warnings.append("Result is empty string")
        if isinstance(result, dict) and not result:
            warnings.append("Result is empty dict")
        return warnings

    def after(self, context: HookContext, data: Dict[str, Any], result: Any) -> HookResult:
        """Transform the tool result."""
        if not isinstance(result, dict):
            result = {"output": result}

        tool_name = result.get("tool_name") or data.get("tool_name", "unknown")

        transformed = self._truncate_result(result.get("output", result))
        transformed = self._apply_tool_transformer(tool_name, transformed)
        transformed = self._apply_global_transformers(tool_name, transformed)

        warnings = self._validate_result_structure(transformed)

        self._transformation_count += 1

        output = {
            **result,
            "output": transformed,
            "transformed": True,
            "warnings": warnings,
        }

        return HookResult.ok(data=output, modified=True)

    @property
    def transform_stats(self) -> Dict[str, Any]:
        """Transformation statistics."""
        return {
            "total_transformations": self._transformation_count,
            "tool_transformers": len(self._transformers),
            "global_transformers": len(self._global_transformers),
        }


class ToolMetricsHook(BaseHook[Dict[str, Any]]):
    """Collects metrics about tool usage.

    Tracks execution times, success rates, and usage patterns.
    """

    def __init__(
        self,
        metrics_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        priority: HookPriority = HookPriority.BACKGROUND,
    ) -> None:
        super().__init__(name="ToolMetrics", priority=priority)
        self._metrics_callback = metrics_callback
        self._tool_metrics: Dict[str, Dict[str, Any]] = defaultdict(
            lambda: {
                "calls": 0,
                "successes": 0,
                "failures": 0,
                "total_time_ms": 0.0,
                "min_time_ms": float("inf"),
                "max_time_ms": 0.0,
            }
        )
        self._total_calls: int = 0
        self._start_times: Dict[str, float] = {}

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_TOOL_USE

    def _record_start(self, tool_name: str, hook_id: str) -> None:
        """Record tool execution start."""
        key = f"{hook_id}:{tool_name}"
        self._start_times[key] = time.time()

    def _record_end(
        self, tool_name: str, hook_id: str, success: bool
    ) -> float:
        """Record tool execution end and return elapsed time."""
        key = f"{hook_id}:{tool_name}"
        start_time = self._start_times.pop(key, time.time())
        elapsed_ms = (time.time() - start_time) * 1000

        metrics = self._tool_metrics[tool_name]
        metrics["calls"] += 1
        if success:
            metrics["successes"] += 1
        else:
            metrics["failures"] += 1
        metrics["total_time_ms"] += elapsed_ms
        metrics["min_time_ms"] = min(metrics["min_time_ms"], elapsed_ms)
        metrics["max_time_ms"] = max(metrics["max_time_ms"], elapsed_ms)
        self._total_calls += 1

        return elapsed_ms

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Record tool call start."""
        tool_name = data.get("tool_name", "unknown")
        self._record_start(tool_name, context.hook_id)
        return HookResult.ok(data=data)

    def after(self, context: HookContext, data: Dict[str, Any], result: Any) -> HookResult:
        """Record tool call completion."""
        tool_name = data.get("tool_name", "unknown")
        if isinstance(result, dict):
            success = result.get("success", True)
        else:
            success = True

        elapsed_ms = self._record_end(tool_name, context.hook_id, success)

        metrics_entry = {
            "tool_name": tool_name,
            "success": success,
            "elapsed_ms": elapsed_ms,
            "timestamp": time.time(),
        }

        if self._metrics_callback:
            try:
                self._metrics_callback(metrics_entry)
            except Exception as exc:
                self._logger.warning("Metrics callback failed: %s", exc)

        return HookResult.ok(
            data=result if isinstance(result, dict) else {"output": result},
            elapsed_ms=elapsed_ms,
        )

    def get_tool_stats(self, tool_name: Optional[str] = None) -> Dict[str, Any]:
        """Get metrics for a specific tool or all tools."""
        if tool_name:
            metrics = self._tool_metrics.get(tool_name, {})
            if metrics["calls"] > 0:
                metrics["avg_time_ms"] = metrics["total_time_ms"] / metrics["calls"]
            else:
                metrics["avg_time_ms"] = 0.0
            return dict(metrics)

        result = {}
        for name, metrics in self._tool_metrics.items():
            if metrics["calls"] > 0:
                metrics["avg_time_ms"] = metrics["total_time_ms"] / metrics["calls"]
            else:
                metrics["avg_time_ms"] = 0.0
            result[name] = dict(metrics)
        return result

    @property
    def aggregate_stats(self) -> Dict[str, Any]:
        """Get aggregate metrics across all tools."""
        total_time = sum(m["total_time_ms"] for m in self._tool_metrics.values())
        total_calls = sum(m["calls"] for m in self._tool_metrics.values())
        total_successes = sum(m["successes"] for m in self._tool_metrics.values())

        return {
            "total_calls": self._total_calls,
            "unique_tools": len(self._tool_metrics),
            "total_time_ms": round(total_time, 2),
            "avg_time_ms": round(total_time / max(1, total_calls), 2),
            "success_rate": total_successes / max(1, total_calls),
        }


class ToolDependencyHook(BaseHook[Dict[str, Any]]):
    """Manages tool dependencies and execution order.

    Ensures tools are executed in the correct order based on
    their dependencies.
    """

    def __init__(
        self,
        dependencies: Optional[Dict[str, List[str]]] = None,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None:
        super().__init__(name="ToolDependency", priority=priority)
        self._dependencies = dependencies or {}
        self._completed_tools: Dict[str, Set[str]] = defaultdict(set)
        self._dependency_violations: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_TOOL_USE

    def _check_dependencies(
        self, tool_name: str, session_id: str
    ) -> Tuple[bool, List[str]]:
        """Check if all dependencies for a tool are satisfied."""
        deps = self._dependencies.get(tool_name, [])
        if not deps:
            return True, []

        completed = self._completed_tools.get(session_id, set())
        missing = [dep for dep in deps if dep not in completed]

        return len(missing) == 0, missing

    def _mark_completed(self, tool_name: str, session_id: str) -> None:
        """Mark a tool as completed for a session."""
        self._completed_tools[session_id].add(tool_name)

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Check tool dependencies."""
        tool_name = data.get("tool_name", "unknown")
        session_id = context.session_id or "default"

        satisfied, missing = self._check_dependencies(tool_name, session_id)
        if not satisfied:
            self._dependency_violations += 1
            return HookResult.fail(
                f"Missing dependencies for '{tool_name}': {', '.join(missing)}",
                missing_dependencies=missing,
            )

        data["dependencies_satisfied"] = True
        return HookResult.ok(data=data)

    def after(self, context: HookContext, data: Dict[str, Any], result: Any) -> HookResult:
        """Mark tool as completed."""
        tool_name = data.get("tool_name", "unknown")
        session_id = context.session_id or "default"

        if isinstance(result, dict) and result.get("success", True):
            self._mark_completed(tool_name, session_id)

        return HookResult.ok(data=result if isinstance(result, dict) else {"output": result})

    def reset_session(self, session_id: str) -> None:
        """Reset completed tools for a session."""
        self._completed_tools.pop(session_id, None)

    @property
    def dependency_stats(self) -> Dict[str, Any]:
        """Dependency statistics."""
        return {
            "registered_dependencies": len(self._dependencies),
            "dependency_violations": self._dependency_violations,
            "active_sessions": len(self._completed_tools),
        }


class ToolCacheHook(BaseHook[Dict[str, Any]]):
    """Caches tool results for repeated identical calls.

    Avoids redundant tool executions by caching results based
    on input arguments.
    """

    def __init__(
        self,
        cache_ttl: float = 300.0,
        max_cache_size: int = 500,
        cache_key_func: Optional[Callable[[str, Dict[str, Any]], str]] = None,
        cacheable_tools: Optional[Set[str]] = None,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None:
        super().__init__(name="ToolCache", priority=priority)
        self._cache_ttl = cache_ttl
        self._max_cache_size = max_cache_size
        self._cache_key_func = cache_key_func
        self._cacheable_tools = cacheable_tools
        self._cache: Dict[str, Tuple[float, Any]] = {}
        self._hits: int = 0
        self._misses: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_TOOL_USE

    def _is_cacheable(self, tool_name: str) -> bool:
        """Check if a tool's result can be cached."""
        if self._cacheable_tools is not None:
            return tool_name in self._cacheable_tools
        return True

    def _compute_cache_key(self, tool_name: str, args: Dict[str, Any]) -> str:
        """Compute cache key from tool name and arguments."""
        if self._cache_key_func:
            return self._cache_key_func(tool_name, args)

        key_data = {"tool": tool_name, "args": args}
        canonical = json.dumps(key_data, sort_keys=True, default=str)
        return hashlib.sha256(canonical.encode()).hexdigest()

    def _evict_expired(self) -> None:
        """Remove expired cache entries."""
        now = time.time()
        expired = [k for k, (ts, _) in self._cache.items() if now - ts > self._cache_ttl]
        for k in expired:
            del self._cache[k]

    def _evict_lru(self) -> None:
        """Remove least recently used entry when at capacity."""
        if len(self._cache) >= self._max_cache_size:
            oldest = min(self._cache, key=lambda k: self._cache[k][0])
            del self._cache[oldest]

    def _get_cached(self, cache_key: str) -> Optional[Any]:
        """Get a cached result if available."""
        if cache_key in self._cache:
            ts, result = self._cache[cache_key]
            if time.time() - ts <= self._cache_ttl:
                return result
            del self._cache[cache_key]
        return None

    def _store_cached(self, cache_key: str, result: Any) -> None:
        """Store a result in the cache."""
        self._evict_lru()
        self._cache[cache_key] = (time.time(), result)

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Check cache before tool execution."""
        self._evict_expired()

        tool_name = data.get("tool_name", "unknown")
        args = data.get("args", {})

        if not self._is_cacheable(tool_name):
            return HookResult.ok(data=data, cache_bypass=True)

        cache_key = self._compute_cache_key(tool_name, args)
        cached = self._get_cached(cache_key)

        if cached is not None:
            self._hits += 1
            data["cached_result"] = cached
            data["cache_hit"] = True
            return HookResult.ok(data=data, cache_hit=True)

        self._misses += 1
        data["cache_key"] = cache_key
        data["cache_hit"] = False
        return HookResult.ok(data=data, cache_hit=False)

    def after(self, context: HookContext, data: Dict[str, Any], result: Any) -> HookResult:
        """Store result in cache if applicable."""
        tool_name = data.get("tool_name", "unknown")

        if not self._is_cacheable(tool_name):
            return HookResult.ok(data=result if isinstance(result, dict) else {"output": result})

        cache_key = data.get("cache_key")
        if cache_key and isinstance(result, dict) and result.get("success", True):
            self._store_cached(cache_key, result)

        output = result if isinstance(result, dict) else {"output": result}
        return HookResult.ok(data=output)

    def invalidate(self, tool_name: Optional[str] = None) -> int:
        """Invalidate cache entries. Returns count of entries removed."""
        if tool_name:
            keys_to_remove = [
                k for k in self._cache
                if tool_name in k
            ]
            for k in keys_to_remove:
                del self._cache[k]
            return len(keys_to_remove)
        count = len(self._cache)
        self._cache.clear()
        return count

    @property
    def cache_stats(self) -> Dict[str, Any]:
        """Cache statistics."""
        total = self._hits + self._misses
        return {
            "size": len(self._cache),
            "hits": self._hits,
            "misses": self._misses,
            "hit_rate": self._hits / max(1, total),
        }
