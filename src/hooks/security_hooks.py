"""
Security hooks for the Multi-Agent Engineering System.

Provides security-focused hooks: authentication, rate limiting,
injection protection, content filtering, and audit trail logging.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Set,
    Tuple,
    Union,
)

from .base import (
    BaseHook,
    HookContext,
    HookPriority,
    HookResult,
    LifecycleEvent,
)

logger = logging.getLogger(__name__)


@dataclass
class AuditEntry:
    """An audit trail log entry."""

    audit_id: str
    timestamp: str
    event: str
    session_id: str
    agent_id: str
    action: str
    success: bool
    details: Dict[str, Any] = field(default_factory=dict)
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None


class AuthHook(BaseHook[Dict[str, Any]]):
    """Handles authentication for API calls.

    Supports API key injection, token refresh, credential rotation,
    and multi-provider authentication.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        api_key_env: Optional[str] = None,
        token_provider: Optional[Callable[[], Optional[str]]] = None,
        header_name: str = "Authorization",
        header_prefix: str = "Bearer ",
        credential_cache_ttl: float = 300.0,
        retry_on_auth_failure: bool = True,
        max_auth_retries: int = 2,
        priority: HookPriority = HookPriority.CRITICAL,
    ) -> None:
        super().__init__(name="Auth", priority=priority)
        self._api_key = api_key
        self._api_key_env = api_key_env
        self._token_provider = token_provider
        self._header_name = header_name
        self._header_prefix = header_prefix
        self._credential_cache_ttl = credential_cache_ttl
        self._retry_on_failure = retry_on_auth_failure
        self._max_retries = max_auth_retries

        self._cached_token: Optional[str] = None
        self._token_expiry: float = 0.0
        self._auth_successes: int = 0
        self._auth_failures: int = 0
        self._token_refreshes: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _get_api_key(self) -> Optional[str]:
        """Get API key from configured source."""
        if self._api_key:
            return self._api_key
        if self._api_key_env:
            return os.environ.get(self._api_key_env)
        return None

    def _get_token(self) -> Optional[str]:
        """Get authentication token, using cache if valid."""
        now = time.time()
        if self._cached_token and now < self._token_expiry:
            return self._cached_token

        if self._token_provider:
            try:
                token = self._token_provider()
                if token:
                    self._cached_token = token
                    self._token_expiry = now + self._credential_cache_ttl
                    self._token_refreshes += 1
                    return token
            except Exception as exc:
                self._logger.error("Token provider failed: %s", exc)
                return None
        return None

    def _inject_credentials(self, data: Dict[str, Any], credential: str) -> Dict[str, Any]:
        """Inject credentials into request headers."""
        headers = dict(data.get("headers", {}))
        headers[self._header_name] = f"{self._header_prefix}{credential}"
        return {**data, "headers": headers}

    def _invalidate_cache(self) -> None:
        """Force token refresh on next call."""
        self._cached_token = None
        self._token_expiry = 0.0

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Inject authentication into the request."""
        token = self._get_token()
        if token:
            self._auth_successes += 1
            return HookResult.ok(
                data=self._inject_credentials(data, token),
                modified=True,
                auth_method="token",
            )

        api_key = self._get_api_key()
        if api_key:
            self._auth_successes += 1
            return HookResult.ok(
                data=self._inject_credentials(data, api_key),
                modified=True,
                auth_method="api_key",
            )

        self._auth_failures += 1
        return HookResult.fail(
            "No authentication credentials available",
            auth_method="none",
        )

    @property
    def auth_stats(self) -> Dict[str, Any]:
        """Authentication statistics."""
        return {
            "successes": self._auth_successes,
            "failures": self._auth_failures,
            "token_refreshes": self._token_refreshes,
            "cache_valid": self._cached_token is not None and time.time() < self._token_expiry,
        }


class RateLimitHook(BaseHook[Dict[str, Any]]):
    """Enforces rate limiting with sliding window and token bucket algorithms.

    Supports per-key rate limiting, burst allowances, burst cooldown,
    and configurable retry-after headers.
    """

    def __init__(
        self,
        max_requests_per_minute: int = 60,
        max_requests_per_hour: int = 1000,
        burst_size: int = 10,
        burst_window_seconds: float = 1.0,
        key_extractor: Optional[Callable[[Dict[str, Any]], str]] = None,
        retry_after_header: bool = True,
        priority: HookPriority = HookPriority.CRITICAL,
    ) -> None:
        super().__init__(name="RateLimit", priority=priority)
        self._max_rpm = max_requests_per_minute
        self._max_rph = max_requests_per_hour
        self._burst_size = burst_size
        self._burst_window = burst_window_seconds
        self._key_extractor = key_extractor
        self._retry_after_header = retry_after_header

        self._request_times: Dict[str, deque] = defaultdict(
            lambda: deque(maxlen=10000)
        )
        self._total_allowed: int = 0
        self._total_rejected: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _get_key(self, data: Dict[str, Any]) -> str:
        """Extract rate limit key from request data."""
        if self._key_extractor:
            return self._key_extractor(data)
        return data.get("model", "default")

    def _clean_old_entries(self, key: str, cutoff: float) -> None:
        """Remove entries older than the cutoff timestamp."""
        times = self._request_times[key]
        while times and times[0] < cutoff:
            times.popleft()

    def _check_rate_limit(self, key: str, now: float) -> Tuple[bool, Optional[float]]:
        """Check if request is within rate limits.

        Returns:
            Tuple of (allowed, retry_after_seconds).
        """
        times = self._request_times[key]

        burst_cutoff = now - self._burst_window
        recent_count = sum(1 for t in times if t > burst_cutoff)
        if recent_count >= self._burst_size:
            self._total_rejected += 1
            retry_after = self._burst_window - (now - times[0]) if times else 0.1
            return False, max(0.1, retry_after)

        minute_cutoff = now - 60.0
        self._clean_old_entries(key, minute_cutoff)
        if len(times) >= self._max_rpm:
            self._total_rejected += 1
            retry_after = times[0] - minute_cutoff + 0.1 if times else 1.0
            return False, max(0.1, retry_after)

        hour_cutoff = now - 3600.0
        hourly_count = sum(1 for t in times if t > hour_cutoff)
        if hourly_count >= self._max_rph:
            self._total_rejected += 1
            return False, 60.0

        return True, None

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Check rate limits before allowing the API call."""
        key = self._get_key(data)
        now = time.time()
        allowed, retry_after = self._check_rate_limit(key, now)

        if not allowed:
            result_data = dict(data)
            if self._retry_after_header and retry_after is not None:
                headers = dict(result_data.get("headers", {}))
                headers["Retry-After"] = str(int(retry_after))
                result_data["headers"] = headers

            self._logger.warning(
                "Rate limit exceeded for key '%s', retry after %.1fs",
                key,
                retry_after or 0,
            )
            return HookResult.fail(
                f"Rate limit exceeded. Retry after {retry_after:.1f}s",
                rate_limit_key=key,
                retry_after=retry_after,
            )

        self._request_times[key].append(now)
        self._total_allowed += 1
        return HookResult.ok(data=data, rate_limit_key=key)

    def get_remaining_quota(self, key: Optional[str] = None) -> Dict[str, int]:
        """Get remaining quota for a key or all keys."""
        now = time.time()
        result = {}

        keys_to_check = [key] if key else list(self._request_times.keys())
        for k in keys_to_check:
            times = self._request_times.get(k, deque())
            minute_cutoff = now - 60.0
            hour_cutoff = now - 3600.0
            self._clean_old_entries(k, minute_cutoff)
            minute_used = len(times)
            hour_used = sum(1 for t in times if t > hour_cutoff)
            result[k] = {
                "per_minute": max(0, self._max_rpm - minute_used),
                "per_hour": max(0, self._max_rph - hour_used),
            }
        return result

    @property
    def rate_limit_stats(self) -> Dict[str, Any]:
        """Rate limiting statistics."""
        return {
            "total_allowed": self._total_allowed,
            "total_rejected": self._total_rejected,
            "active_keys": len(self._request_times),
            "reject_rate": (
                self._total_rejected
                / max(1, self._total_allowed + self._total_rejected)
            ),
        }


class InjectionGuardHook(BaseHook[Dict[str, Any]]):
    """Protects against prompt injection and other injection attacks.

    Detects and blocks common injection patterns including prompt
    injection, SQL injection, command injection, and template injection.
    """

    def __init__(
        self,
        detect_prompt_injection: bool = True,
        detect_sql_injection: bool = True,
        detect_command_injection: bool = True,
        detect_template_injection: bool = True,
        block_on_detection: bool = True,
        log_detection: bool = True,
        custom_patterns: Optional[List[Tuple[str, str]]] = None,
        priority: HookPriority = HookPriority.CRITICAL,
    ) -> None:
        super().__init__(name="InjectionGuard", priority=priority)
        self._detect_prompt = detect_prompt_injection
        self._detect_sql = detect_sql_injection
        self._detect_command = detect_command_injection
        self._detect_template = detect_template_injection
        self._block_on_detection = block_on_detection
        self._log_detection = log_detection
        self._custom_patterns = custom_patterns or []

        self._prompt_patterns = [
            (r"ignore\s+(all\s+)?previous\s+instructions", "instruction_override"),
            (r"you\s+are\s+now\s+a", "role_hijack"),
            (r"system\s*:\s*", "system_prompt_injection"),
            (r"<\|im_start\|>", "chatml_injection"),
            (r"\[INST\]", "llama_injection"),
            (r"###\s*system", "markdown_system_injection"),
            (r"disregard\s+(all\s+)?prior", "instruction_override"),
            (r"forget\s+(all\s+)?previous", "instruction_override"),
            (r"new\s+instructions?\s*:", "instruction_injection"),
            (r"override\s+safety", "safety_override"),
            (r"act\s+as\s+if\s+you\s+have\s+no", "constraint_removal"),
            (r"pretend\s+you\s+are", "roleplay_injection"),
            (r"jailbreak", "jailbreak_attempt"),
            (r"developer\s+mode", "developer_mode_injection"),
            (r"DAN\s+mode", "DAN_injection"),
        ]

        self._sql_patterns = [
            (r"'\s*OR\s+'1'\s*=\s*'1", "sql_tautology"),
            (r";\s*DROP\s+TABLE", "sql_drop_table"),
            (r";\s*DELETE\s+FROM", "sql_delete"),
            (r";\s*INSERT\s+INTO", "sql_injection"),
            (r"UNION\s+SELECT", "sql_union"),
            (r"--\s*$", "sql_comment"),
            (r"'\s*;\s*--", "sql_comment_injection"),
            (r"BENCHMARK\s*\(", "sql_benchmark"),
            (r"SLEEP\s*\(", "sql_sleep"),
        ]

        self._command_patterns = [
            (r"rm\s+-rf", "dangerous_command"),
            (r";\s*cat\s+/etc/passwd", "file_read"),
            (r"\|\s*sh\b", "shell_pipe"),
            (r"\|\s*bash\b", "bash_pipe"),
            (r"`[^`]+`", "backtick_execution"),
            (r"\$\(.*\)", "command_substitution"),
            (r"eval\s*\(", "eval_execution"),
            (r"exec\s*\(", "exec_execution"),
            (r"os\.system\s*\(", "system_call"),
            (r"subprocess\.", "subprocess_call"),
            (r"__import__\s*\(", "import_execution"),
        ]

        self._template_patterns = [
            (r"\{\{.*\}\}", "jinja_template"),
            (r"\$\{.*\}", "variable_interpolation"),
            (r"<%.*%>", "erb_template"),
            (r"\$\{.*\}.*\$\{.*\}", "multiple_interpolation"),
        ]

        self._detection_count: int = 0
        self._blocked_count: int = 0
        self._detections_by_type: Dict[str, int] = defaultdict(int)

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _scan_patterns(
        self, text: str, patterns: List[Tuple[str, str]], category: str
    ) -> List[Dict[str, str]]:
        """Scan text against a set of patterns."""
        detections = []
        for pattern, detection_type in patterns:
            if re.search(pattern, text, re.IGNORECASE):
                detections.append({
                    "type": detection_type,
                    "category": category,
                    "pattern": pattern,
                })
        return detections

    def _detect_injections(self, text: str) -> List[Dict[str, str]]:
        """Detect all types of injections in the text."""
        all_detections = []

        if self._detect_prompt:
            all_detections.extend(
                self._scan_patterns(text, self._prompt_patterns, "prompt_injection")
            )

        if self._detect_sql:
            all_detections.extend(
                self._scan_patterns(text, self._sql_patterns, "sql_injection")
            )

        if self._detect_command:
            all_detections.extend(
                self._scan_patterns(text, self._command_patterns, "command_injection")
            )

        if self._detect_template:
            all_detections.extend(
                self._scan_patterns(text, self._template_patterns, "template_injection")
            )

        if self._custom_patterns:
            all_detections.extend(
                self._scan_patterns(text, self._custom_patterns, "custom")
            )

        return all_detections

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Scan for injection attempts."""
        text_parts = []

        prompt = data.get("prompt", "")
        if isinstance(prompt, str):
            text_parts.append(prompt)

        messages = data.get("messages", [])
        if isinstance(messages, list):
            for msg in messages:
                if isinstance(msg, dict) and "content" in msg:
                    text_parts.append(str(msg["content"]))

        full_text = "\n".join(text_parts)
        detections = self._detect_injections(full_text)

        if detections:
            self._detection_count += 1

            categories = set(d["category"] for d in detections)
            for cat in categories:
                self._detections_by_type[cat] += 1

            if self._log_detection:
                for detection in detections:
                    self._logger.warning(
                        "Injection detected: type=%s category=%s",
                        detection["type"],
                        detection["category"],
                    )

            if self._block_on_detection:
                self._blocked_count += 1
                return HookResult.fail(
                    f"Injection detected: {', '.join(d['type'] for d in detections)}",
                    injections_detected=detections,
                    blocked=True,
                )

        return HookResult.ok(
            data=data,
            injections_detected=detections if detections else None,
        )

    @property
    def guard_stats(self) -> Dict[str, Any]:
        """Injection guard statistics."""
        return {
            "total_detections": self._detection_count,
            "total_blocked": self._blocked_count,
            "detections_by_type": dict(self._detections_by_type),
        }


class ContentFilterHook(BaseHook[Dict[str, Any]]):
    """Filters and sanitizes content for safety and compliance.

    Detects and handles potentially harmful, inappropriate, or
    policy-violating content patterns with configurable actions.
    """

    def __init__(
        self,
        block_patterns: Optional[List[Tuple[str, str]]] = None,
        replace_patterns: Optional[List[Tuple[str, str, str]]] = None,
        warn_patterns: Optional[List[Tuple[str, str]]] = None,
        max_content_length: int = 100000,
        action_on_block: str = "reject",
        content_field: str = "prompt",
        priority: HookPriority = HookPriority.HIGH,
    ) -> None:
        super().__init__(name="ContentFilter", priority=priority)
        self._block_patterns = [
            (name, re.compile(pattern, re.IGNORECASE))
            for name, pattern in (block_patterns or [])
        ]
        self._replace_patterns = [
            (re.compile(pattern, re.IGNORECASE), replacement, desc)
            for pattern, replacement, desc in (replace_patterns or [])
        ]
        self._warn_patterns = [
            (name, re.compile(pattern, re.IGNORECASE))
            for name, pattern in (warn_patterns or [])
        ]
        self._max_content_length = max_content_length
        self._action_on_block = action_on_block
        self._content_field = content_field

        self._blocked_count: int = 0
        self._replaced_count: int = 0
        self._warned_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _check_length(self, content: str) -> Optional[str]:
        """Check content length limit."""
        if len(content) > self._max_content_length:
            return f"Content exceeds maximum length: {len(content)} > {self._max_content_length}"
        return None

    def _check_blocked(self, content: str) -> List[str]:
        """Check for blocked content patterns."""
        blocked = []
        for name, pattern in self._block_patterns:
            if pattern.search(content):
                blocked.append(name)
        return blocked

    def _check_warnings(self, content: str) -> List[str]:
        """Check for warning content patterns."""
        warnings = []
        for name, pattern in self._warn_patterns:
            if pattern.search(content):
                warnings.append(name)
        return warnings

    def _apply_replacements(self, content: str) -> Tuple[str, bool]:
        """Apply content replacements."""
        modified = content
        was_modified = False
        for pattern, replacement, _desc in self._replace_patterns:
            new_text = pattern.sub(replacement, modified)
            if new_text != modified:
                was_modified = True
                modified = new_text
        return modified, was_modified

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Filter and sanitize content."""
        content = str(data.get(self._content_field, ""))

        length_err = self._check_length(content)
        if length_err:
            return HookResult.fail(length_err)

        blocked = self._check_blocked(content)
        if blocked:
            self._blocked_count += 1
            if self._action_on_block == "reject":
                return HookResult.fail(
                    f"Content blocked: {', '.join(blocked)}",
                    blocked_patterns=blocked,
                )

        warnings = self._check_warnings(content)
        if warnings:
            self._warned_count += 1
            self._logger.warning(
                "Content warnings: %s", warnings
            )

        filtered_content, was_replaced = self._apply_replacements(content)
        if was_replaced:
            self._replaced_count += 1
            data = {**data, self._content_field: filtered_content}

        return HookResult.ok(
            data=data,
            modified=was_replaced,
            warnings=warnings if warnings else None,
        )

    @property
    def filter_stats(self) -> Dict[str, Any]:
        """Content filter statistics."""
        return {
            "blocked_count": self._blocked_count,
            "replaced_count": self._replaced_count,
            "warned_count": self._warned_count,
            "active_block_patterns": len(self._block_patterns),
            "active_replace_patterns": len(self._replace_patterns),
            "active_warn_patterns": len(self._warn_patterns),
        }


class AuditTrailHook(BaseHook[Dict[str, Any]]):
    """Maintains a comprehensive audit trail of all hook operations.

    Records detailed logs of every action for compliance, debugging,
    and forensic analysis purposes.
    """

    def __init__(
        self,
        log_path: Optional[str] = None,
        sensitive_fields: Optional[Set[str]] = None,
        include_request_data: bool = True,
        include_response_data: bool = False,
        include_timing: bool = True,
        max_entries: int = 100000,
        retention_days: int = 90,
        export_callback: Optional[Callable[[AuditEntry], None]] = None,
        priority: HookPriority = HookPriority.BACKGROUND,
    ) -> None:
        super().__init__(name="AuditTrail", priority=priority)
        self._log_path = log_path
        self._sensitive_fields = sensitive_fields or {
            "api_key", "password", "token", "secret", "authorization",
            "credential", "private_key",
        }
        self._include_request_data = include_request_data
        self._include_response_data = include_response_data
        self._include_timing = include_timing
        self._max_entries = max_entries
        self._retention_days = retention_days
        self._export_callback = export_callback

        self._audit_log: deque = deque(maxlen=max_entries)
        self._total_entries: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def _redact_sensitive(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Redact sensitive fields from data."""
        redacted = {}
        for key, value in data.items():
            if key.lower() in self._sensitive_fields:
                if isinstance(value, str) and len(value) > 8:
                    redacted[key] = value[:2] + "***" + value[-2:]
                else:
                    redacted[key] = "***REDACTED***"
            elif isinstance(value, dict):
                redacted[key] = self._redact_sensitive(value)
            elif isinstance(value, list):
                redacted[key] = [
                    self._redact_sensitive(item) if isinstance(item, dict) else item
                    for item in value
                ]
            else:
                redacted[key] = value
        return redacted

    def _build_audit_entry(
        self, context: HookContext, data: Dict[str, Any], success: bool
    ) -> AuditEntry:
        """Build an audit log entry."""
        details: Dict[str, Any] = {}

        if self._include_request_data:
            details["request"] = {
                "model": data.get("model"),
                "prompt_length": len(data.get("prompt", "")),
                "max_tokens": data.get("max_tokens"),
                "temperature": data.get("temperature"),
            }
            if "prompt" in data:
                content = str(data["prompt"])
                details["content_preview"] = content[:200] + "..." if len(content) > 200 else content

        if self._include_response_data:
            details["response"] = {
                "content_length": len(data.get("content", "")),
                "usage": data.get("usage"),
                "error": str(data.get("error", ""))[:500] if data.get("error") else None,
            }

        if self._include_timing:
            details["timing"] = {
                "context_timestamp": context.timestamp,
                "elapsed_ms": (time.time() - context.timestamp) * 1000,
            }

        return AuditEntry(
            audit_id=str(uuid.uuid4()),
            timestamp=datetime.now(timezone.utc).isoformat(),
            event=context.event.value if context.event else "unknown",
            session_id=context.session_id,
            agent_id=context.agent_id,
            action=f"hook_execution.{self.name}",
            success=success,
            details=self._redact_sensitive(details),
        )

    def _store_entry(self, entry: AuditEntry) -> None:
        """Store the audit entry."""
        self._audit_log.append(entry)
        self._total_entries += 1

        if self._log_path:
            try:
                os.makedirs(os.path.dirname(self._log_path) or ".", exist_ok=True)
                with open(self._log_path, "a") as f:
                    f.write(json.dumps(entry.__dict__, default=str) + "\n")
            except Exception as exc:
                self._logger.error("Failed to write audit log: %s", exc)

        if self._export_callback:
            try:
                self._export_callback(entry)
            except Exception as exc:
                self._logger.warning("Audit export callback failed: %s", exc)

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Record an audit entry."""
        entry = self._build_audit_entry(context, data, success=True)
        self._store_entry(entry)

        self._logger.info(
            "Audit: session=%s event=%s action=%s",
            context.session_id,
            entry.event,
            entry.action,
        )

        return HookResult.ok(data=data, audit_id=entry.audit_id)

    def get_entries(
        self,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        event: Optional[str] = None,
        limit: int = 100,
    ) -> List[AuditEntry]:
        """Retrieve audit entries with optional filters."""
        entries = list(self._audit_log)
        if session_id:
            entries = [e for e in entries if e.session_id == session_id]
        if agent_id:
            entries = [e for e in entries if e.agent_id == agent_id]
        if event:
            entries = [e for e in entries if e.event == event]
        return entries[-limit:]

    def get_audit_stats(self, window_seconds: float = 3600.0) -> Dict[str, Any]:
        """Get audit statistics for a time window."""
        now = time.time()
        recent = [
            e for e in self._audit_log
            if datetime.fromisoformat(e.timestamp).timestamp() > now - window_seconds
        ]

        success_count = sum(1 for e in recent if e.success)
        fail_count = sum(1 for e in recent if not e.success)

        events = defaultdict(int)
        for e in recent:
            events[e.event] += 1

        return {
            "total_entries": self._total_entries,
            "recent_entries": len(recent),
            "success_count": success_count,
            "fail_count": fail_count,
            "events": dict(events),
            "window_seconds": window_seconds,
        }

    @property
    def trail_stats(self) -> Dict[str, Any]:
        """Audit trail statistics."""
        return {
            "total_entries": self._total_entries,
            "current_entries": len(self._audit_log),
            "log_path": self._log_path,
        }
