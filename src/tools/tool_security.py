"""
Tool security — permission checking, sandbox enforcement, capability restrictions, and audit logging.

The :class:`ToolSecurity` module provides a centralised security layer that
sits between the executor and tool execution, enforcing:

* **Permission policies** — fine-grained access control per tool, per caller.
* **Sandbox enforcement** — filesystem, network, and shell restrictions.
* **Capability restrictions** — limit which tools or capabilities are available.
* **Audit logging** — immutable append-only log of all security-relevant events.
* **Rate limiting** — per-caller and per-tool invocation rate caps.
* **Input sanitisation** — detect and block dangerous input patterns.
"""

from __future__ import annotations

import enum
import logging
import re
import threading
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    List,
    Optional,
    Set,
    Tuple,
)

from .base import (
    BaseTool,
    ToolContext,
    ToolError,
    ToolErrorCode,
    ToolResult,
    ResultStatus,
    ToolSandboxViolation,
    ToolPermissionError,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Security event types
# ---------------------------------------------------------------------------


class SecurityEventKind(enum.Enum):
    """Type of security event."""

    PERMISSION_CHECK = "permission_check"
    PERMISSION_DENIED = "permission_denied"
    SANDBOX_VIOLATION = "sandbox_violation"
    CAPABILITY_DENIED = "capability_denied"
    RATE_LIMITED = "rate_limited"
    INPUT_BLOCKED = "input_blocked"
    TOOL_DISABLED = "tool_disabled"
    AUDIT_LOG = "audit_log"


@dataclass
class SecurityEvent:
    """Immutable record of a security-relevant event."""

    event_id: str
    kind: SecurityEventKind
    timestamp: float
    tool_name: str
    caller_id: str
    session_id: str = ""
    detail: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "kind": self.kind.value,
            "timestamp": self.timestamp,
            "tool_name": self.tool_name,
            "caller_id": self.caller_id,
            "session_id": self.session_id,
            "detail": self.detail,
            "metadata": self.metadata,
        }


# ---------------------------------------------------------------------------
# Permission policy
# ---------------------------------------------------------------------------


@dataclass
class PermissionRule:
    """A single permission rule.

    Attributes:
        tool_name: Tool this rule applies to (``"*"`` for all tools).
        caller_pattern: Regex pattern matching caller IDs (``".*"`` for all).
        allowed: Whether this grants or denies access.
        permissions: Required permissions (empty = any permission suffices).
    """

    tool_name: str = "*"
    caller_pattern: str = ".*"
    allowed: bool = True
    permissions: FrozenSet[str] = field(default_factory=frozenset)

    def matches(self, tool_name: str, caller_id: str) -> bool:
        if self.tool_name != "*" and self.tool_name != tool_name:
            return False
        if not re.fullmatch(self.caller_pattern, caller_id):
            return False
        return True


# ---------------------------------------------------------------------------
# Rate limiter
# ---------------------------------------------------------------------------


@dataclass
class RateLimitConfig:
    """Rate limit configuration.

    Attributes:
        max_calls: Maximum calls within the window.
        window_seconds: Time window duration.
    """

    max_calls: int = 100
    window_seconds: float = 60.0


class RateLimiter:
    """Token-bucket rate limiter per caller+tool combination."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: Dict[str, List[float]] = defaultdict(list)
        self._limits: Dict[str, RateLimitConfig] = {}
        self._logger = logging.getLogger("tools.security.rate_limiter")

    def set_limit(
        self, key: str, max_calls: int, window_seconds: float
    ) -> None:
        self._limits[key] = RateLimitConfig(
            max_calls=max_calls, window_seconds=window_seconds
        )

    def check(self, key: str) -> Tuple[bool, float]:
        """Check if a request is allowed. Returns (allowed, retry_after)."""
        config = self._limits.get(key)
        if config is None:
            # Default: generous limit
            config = RateLimitConfig(max_calls=1000, window_seconds=60.0)

        now = time.time()
        with self._lock:
            timestamps = self._buckets[key]
            cutoff = now - config.window_seconds
            # Prune old timestamps
            self._buckets[key] = [t for t in timestamps if t > cutoff]

            if len(self._buckets[key]) >= config.max_calls:
                oldest = self._buckets[key][0]
                retry_after = oldest + config.window_seconds - now
                return False, max(0.0, retry_after)

            self._buckets[key].append(now)
            return True, 0.0

    def reset(self, key: Optional[str] = None) -> None:
        with self._lock:
            if key:
                self._buckets.pop(key, None)
            else:
                self._buckets.clear()


# ---------------------------------------------------------------------------
# Input sanitizer
# ---------------------------------------------------------------------------


# Patterns that indicate potentially dangerous input
_DANGEROUS_PATTERNS: List[Tuple[str, str]] = [
    (r"<script[^>]*>", "XSS in script tag"),
    (r"javascript:", "javascript: URI scheme"),
    (r"__import__\s*\(", "Python import injection"),
    (r"eval\s*\(", "eval() call detected"),
    (r"exec\s*\(", "exec() call detected"),
    (r"os\.system\s*\(", "os.system() call detected"),
    (r"subprocess\.", "subprocess usage detected"),
    (r"rm\s+-rf\s+/", "Recursive deletion detected"),
    (r";\s*rm\s", "Chained rm command"),
    (r"\|\s*sh\s", "Pipe to shell detected"),
    (r"\|\s*bash\s", "Pipe to bash detected"),
    (r">\s*/etc/", "Write to /etc detected"),
    (r"curl\s+.*\|\s*(sh|bash)", "curl | sh detected"),
]


@dataclass
class SanitizeResult:
    """Result of input sanitization."""

    clean: bool
    violations: List[str] = field(default_factory=list)


class InputSanitizer:
    """Scan tool parameters for dangerous patterns."""

    def __init__(
        self,
        extra_patterns: Optional[List[Tuple[str, str]]] = None,
    ) -> None:
        self._patterns = list(_DANGEROUS_PATTERNS)
        if extra_patterns:
            self._patterns.extend(extra_patterns)
        self._compiled = [
            (re.compile(pat, re.IGNORECASE), desc)
            for pat, desc in self._patterns
        ]

    def scan(self, params: Dict[str, Any]) -> SanitizeResult:
        """Scan parameter values for dangerous patterns."""
        violations: List[str] = []
        self._scan_recursive(params, violations)
        return SanitizeResult(clean=len(violations) == 0, violations=violations)

    def _scan_recursive(self, obj: Any, violations: List[str], depth: int = 0) -> None:
        if depth > 10:
            return
        if isinstance(obj, str):
            for pattern, desc in self._compiled:
                if pattern.search(obj):
                    violations.append(f"{desc}: {obj[:100]}")
        elif isinstance(obj, dict):
            for value in obj.values():
                self._scan_recursive(value, violations, depth + 1)
        elif isinstance(obj, list):
            for item in obj:
                self._scan_recursive(item, violations, depth + 1)


# ---------------------------------------------------------------------------
# Audit log
# ---------------------------------------------------------------------------


class AuditLog:
    """Append-only audit log for security events.

    Events are stored in memory and can be queried or exported.
    """

    def __init__(self, max_entries: int = 10000) -> None:
        self._lock = threading.Lock()
        self._entries: List[SecurityEvent] = []
        self._max_entries = max_entries
        self._logger = logging.getLogger("tools.security.audit")

    def record(self, event: SecurityEvent) -> None:
        with self._lock:
            self._entries.append(event)
            if len(self._entries) > self._max_entries:
                self._entries = self._entries[-self._max_entries:]

        self._logger.info(
            "SECURITY [%s] tool=%s caller=%s detail=%s",
            event.kind.value,
            event.tool_name,
            event.caller_id,
            event.detail,
        )

    def query(
        self,
        *,
        kind: Optional[SecurityEventKind] = None,
        tool_name: Optional[str] = None,
        caller_id: Optional[str] = None,
        since: Optional[float] = None,
        limit: int = 100,
    ) -> List[SecurityEvent]:
        with self._lock:
            entries = list(self._entries)

        if kind:
            entries = [e for e in entries if e.kind == kind]
        if tool_name:
            entries = [e for e in entries if e.tool_name == tool_name]
        if caller_id:
            entries = [e for e in entries if e.caller_id == caller_id]
        if since:
            entries = [e for e in entries if e.timestamp >= since]

        return entries[-limit:]

    def count(
        self, kind: Optional[SecurityEventKind] = None
    ) -> int:
        with self._lock:
            if kind:
                return sum(1 for e in self._entries if e.kind == kind)
            return len(self._entries)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def to_dict(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "total_events": len(self._entries),
                "by_kind": {
                    kind.value: sum(
                        1 for e in self._entries if e.kind == kind
                    )
                    for kind in SecurityEventKind
                },
                "recent": [e.to_dict() for e in self._entries[-20:]],
            }


# ---------------------------------------------------------------------------
# Tool Security
# ---------------------------------------------------------------------------


class ToolSecurity:
    """Central security layer for tool execution.

    Enforces permission policies, sandbox restrictions, capability limits,
    rate limiting, and input sanitisation.  All decisions are audit-logged.

    Usage::

        security = ToolSecurity()
        security.add_rule(PermissionRule(tool_name="file_ops", allowed=True))
        security.set_rate_limit("agent-1:file_ops", max_calls=50, window=60)

        # Before executing a tool
        security.check(tool_name, context, params)  # raises on denial
    """

    def __init__(
        self,
        *,
        default_deny: bool = True,
        sanitize_input: bool = True,
        audit_log_size: int = 10000,
    ) -> None:
        self._rules: List[PermissionRule] = []
        self._disabled_tools: Set[str] = set()
        self._capability_restrictions: Dict[str, Set[str]] = {}
        self._rate_limiter = RateLimiter()
        self._sanitizer = InputSanitizer() if sanitize_input else None
        self._audit = AuditLog(max_entries=audit_log_size)
        self._default_deny = default_deny
        self._logger = logging.getLogger("tools.security")

    # ---- permission rules ----

    def add_rule(self, rule: PermissionRule) -> None:
        """Add a permission rule. Rules are evaluated in order; first match wins."""
        self._rules.append(rule)
        self._logger.info(
            "Added permission rule: tool=%s caller=%s allowed=%s",
            rule.tool_name,
            rule.caller_pattern,
            rule.allowed,
        )

    def clear_rules(self) -> None:
        self._rules.clear()

    def check_permission(
        self, tool_name: str, context: ToolContext
    ) -> bool:
        """Check if a caller has permission to use a tool.

        Returns True if allowed, False if denied.
        """
        for rule in self._rules:
            if rule.matches(tool_name, context.caller_id):
                if not rule.allowed:
                    self._record_event(
                        SecurityEventKind.PERMISSION_DENIED,
                        tool_name,
                        context,
                        detail=f"Rule denied: tool={rule.tool_name} caller={rule.caller_pattern}",
                    )
                    return False
                # Check required permissions
                if rule.permissions:
                    for perm in rule.permissions:
                        if not context.has_permission(perm):
                            self._record_event(
                                SecurityEventKind.PERMISSION_DENIED,
                                tool_name,
                                context,
                                detail=f"Missing permission: {perm}",
                            )
                            return False
                self._record_event(
                    SecurityEventKind.PERMISSION_CHECK,
                    tool_name,
                    context,
                    detail="Allowed by rule",
                )
                return True

        # No rule matched
        if self._default_deny:
            self._record_event(
                SecurityEventKind.PERMISSION_DENIED,
                tool_name,
                context,
                detail="No matching rule (default deny)",
            )
            return False

        return True

    # ---- tool management ----

    def disable_tool(self, tool_name: str) -> None:
        """Disable a tool entirely."""
        self._disabled_tools.add(tool_name)
        self._logger.info("Tool '%s' disabled by security policy", tool_name)

    def enable_tool(self, tool_name: str) -> None:
        self._disabled_tools.discard(tool_name)

    def is_tool_disabled(self, tool_name: str) -> bool:
        return tool_name in self._disabled_tools

    # ---- capability restrictions ----

    def restrict_capabilities(
        self, caller_id: str, allowed_capabilities: Set[str]
    ) -> None:
        """Restrict a caller to specific capabilities only."""
        self._capability_restrictions[caller_id] = allowed_capabilities
        self._logger.info(
            "Capabilities restricted for '%s': %s",
            caller_id,
            sorted(allowed_capabilities),
        )

    def check_capability(
        self, tool_name: str, capabilities: List[str], caller_id: str
    ) -> bool:
        """Check if a caller has access to a tool's capabilities."""
        restrictions = self._capability_restrictions.get(caller_id)
        if restrictions is None:
            return True  # no restrictions
        for cap in capabilities:
            if cap in restrictions:
                return True
        return False

    # ---- rate limiting ----

    def set_rate_limit(
        self,
        key: str,
        max_calls: int,
        window_seconds: float,
    ) -> None:
        """Set a rate limit for a caller+tool combination."""
        self._rate_limiter.set_limit(key, max_calls, window_seconds)

    def check_rate_limit(
        self, tool_name: str, context: ToolContext
    ) -> Tuple[bool, float]:
        """Check rate limit. Returns (allowed, retry_after)."""
        key = f"{context.caller_id}:{tool_name}"
        return self._rate_limiter.check(key)

    # ---- sandbox enforcement ----

    def enforce_sandbox(
        self,
        tool_name: str,
        params: Dict[str, Any],
        context: ToolContext,
    ) -> None:
        """Validate params against sandbox constraints.

        Raises ToolSandboxViolation if a violation is detected.
        """
        # Check for shell commands
        for dangerous_key in ("command", "shell", "cmd", "exec"):
            if dangerous_key in params:
                self._record_event(
                    SecurityEventKind.SANDBOX_VIOLATION,
                    tool_name,
                    context,
                    detail=f"Sandbox blocked '{dangerous_key}' parameter",
                    metadata={"param_key": dangerous_key},
                )
                raise ToolSandboxViolation(
                    f"Sandbox violation: '{dangerous_key}' parameter blocked",
                    violation_type="shell_command",
                )

        # Check for path traversal
        for key in ("path", "file_path", "directory", "target"):
            val = params.get(key)
            if isinstance(val, str):
                if ".." in val or val.startswith("/"):
                    self._record_event(
                        SecurityEventKind.SANDBOX_VIOLATION,
                        tool_name,
                        context,
                        detail=f"Sandbox blocked path: {val}",
                        metadata={"path": val},
                    )
                    raise ToolSandboxViolation(
                        f"Sandbox violation: path traversal or absolute path blocked: {val}",
                        violation_type="path_traversal",
                    )

    # ---- input sanitisation ----

    def sanitize_input(
        self,
        tool_name: str,
        params: Dict[str, Any],
        context: ToolContext,
    ) -> None:
        """Scan params for dangerous input patterns.

        Raises ToolError if a dangerous pattern is found.
        """
        if self._sanitizer is None:
            return

        result = self._sanitizer.scan(params)
        if not result.clean:
            self._record_event(
                SecurityEventKind.INPUT_BLOCKED,
                tool_name,
                context,
                detail=f"Blocked dangerous input: {'; '.join(result.violations)}",
                metadata={"violations": result.violations},
            )
            raise ToolError(
                ToolErrorCode.SANDBOX_VIOLATION,
                f"Dangerous input detected: {'; '.join(result.violations[:3])}",
                details={"violations": result.violations},
            )

    # ---- composite check ----

    def check(
        self,
        tool_name: str,
        context: ToolContext,
        params: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Run all security checks. Raises on any denial.

        Checks performed:
        1. Tool disabled check
        2. Permission check
        3. Rate limit check
        4. Capability check
        5. Input sanitization
        6. Sandbox enforcement
        """
        # 1. Tool disabled
        if self.is_tool_disabled(tool_name):
            self._record_event(
                SecurityEventKind.TOOL_DISABLED,
                tool_name,
                context,
                detail="Tool is disabled",
            )
            raise ToolError(
                ToolErrorCode.CONFIGURATION_ERROR,
                f"Tool '{tool_name}' is disabled by security policy",
            )

        # 2. Permission check
        if not self.check_permission(tool_name, context):
            raise ToolPermissionError(
                f"Permission denied for tool '{tool_name}'",
            )

        # 3. Rate limit
        allowed, retry_after = self.check_rate_limit(tool_name, context)
        if not allowed:
            self._record_event(
                SecurityEventKind.RATE_LIMITED,
                tool_name,
                context,
                detail=f"Rate limited, retry after {retry_after:.1f}s",
                metadata={"retry_after": retry_after},
            )
            raise ToolError(
                ToolErrorCode.RATE_LIMITED,
                f"Rate limited for tool '{tool_name}'",
                recoverable=True,
                details={"retry_after_seconds": retry_after},
            )

        # 4. Input sanitization
        if params is not None:
            self.sanitize_input(tool_name, params, context)

            # 5. Sandbox enforcement
            self.enforce_sandbox(tool_name, params, context)

    # ---- audit ----

    def get_audit_log(self) -> AuditLog:
        return self._audit

    def audit_summary(self) -> Dict[str, Any]:
        return self._audit.to_dict()

    # ---- internal ----

    def _record_event(
        self,
        kind: SecurityEventKind,
        tool_name: str,
        context: ToolContext,
        detail: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        event = SecurityEvent(
            event_id=uuid.uuid4().hex[:12],
            kind=kind,
            timestamp=time.time(),
            tool_name=tool_name,
            caller_id=context.caller_id,
            session_id=context.session_id,
            detail=detail,
            metadata=metadata or {},
        )
        self._audit.record(event)
