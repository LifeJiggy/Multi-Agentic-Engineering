"""
Pre-API-call hooks for the Multi-Agent Engineering System.

Provides hooks that execute before API calls: input validation, prompt
enrichment, rate limiting, authentication, and request logging.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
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
    Pattern,
    Set,
    Tuple,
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
class ValidationResult:
    """Result of input validation."""

    valid: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    sanitized_data: Optional[Dict[str, Any]] = None


@dataclass
class RateLimitState:
    """State for rate limiting."""

    requests: deque = field(default_factory=lambda: deque(maxlen=10000))
    total_requests: int = 0
    rejected_requests: int = 0
    last_reset: float = field(default_factory=time.time)


class InputValidationHook(BaseHook[Dict[str, Any]]):
    """Validates and sanitizes input data before API calls.

    Checks for required fields, type constraints, length limits,
    and potentially dangerous content patterns.
    """

    def __init__(
        self,
        required_fields: Optional[List[str]] = None,
        max_prompt_length: int = 100000,
        max_field_length: int = 50000,
        blocked_patterns: Optional[List[Pattern[str]]] = None,
        sanitizers: Optional[Dict[str, Callable[[Any], Any]]] = None,
        priority: HookPriority = HookPriority.HIGH,
    ) -> None:
        super().__init__(name="InputValidation", priority=priority)
        self._required_fields = required_fields or []
        self._max_prompt_length = max_prompt_length
        self._max_field_length = max_field_length
        self._blocked_patterns = blocked_patterns or []
        self._sanitizers = sanitizers or {}
        self._validation_errors: int = 0
        self._validations_passed: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _validate_required_fields(self, data: Dict[str, Any]) -> List[str]:
        """Check that all required fields are present."""
        errors = []
        for field_name in self._required_fields:
            if field_name not in data:
                errors.append(f"Missing required field: {field_name}")
            elif data[field_name] is None:
                errors.append(f"Required field is null: {field_name}")
        return errors

    def _validate_lengths(self, data: Dict[str, Any]) -> List[str]:
        """Check field length constraints."""
        errors = []
        for key, value in data.items():
            if isinstance(value, str):
                if key == "prompt" and len(value) > self._max_prompt_length:
                    errors.append(
                        f"Prompt exceeds max length: {len(value)} > {self._max_prompt_length}"
                    )
                elif key != "prompt" and len(value) > self._max_field_length:
                    errors.append(
                        f"Field '{key}' exceeds max length: {len(value)} > {self._max_field_length}"
                    )
        return errors

    def _validate_content(self, data: Dict[str, Any]) -> List[str]:
        """Check for blocked content patterns."""
        errors = []
        for key, value in data.items():
            if isinstance(value, str):
                for pattern in self._blocked_patterns:
                    if pattern.search(value):
                        errors.append(
                            f"Field '{key}' contains blocked pattern: {pattern.pattern}"
                        )
        return errors

    def _sanitize(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Apply sanitizers to input data."""
        sanitized = dict(data)
        for field_name, sanitizer in self._sanitizers.items():
            if field_name in sanitized:
                try:
                    sanitized[field_name] = sanitizer(sanitized[field_name])
                except Exception as exc:
                    self._logger.warning(
                        "Sanitizer for '%s' failed: %s", field_name, exc
                    )
        return sanitized

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Validate input data before API call."""
        errors: List[str] = []
        warnings: List[str] = []

        errors.extend(self._validate_required_fields(data))
        errors.extend(self._validate_lengths(data))
        errors.extend(self._validate_content(data))

        if errors:
            self._validation_errors += 1
            return HookResult.fail(
                f"Validation failed with {len(errors)} error(s)",
                validation_errors=errors,
            )

        self._validations_passed += 1
        sanitized = self._sanitize(data)
        modified = sanitized != data

        return HookResult.ok(data=sanitized, modified=modified, warnings=warnings)

    @property
    def validation_stats(self) -> Dict[str, Any]:
        """Validation statistics."""
        return {
            "total_validations": self._validations_passed + self._validation_errors,
            "passed": self._validations_passed,
            "failed": self._validation_errors,
            "pass_rate": (
                self._validations_passed
                / max(1, self._validations_passed + self._validation_errors)
            ),
        }


class PromptEnrichmentHook(BaseHook[Dict[str, Any]]):
    """Enriches prompts with context, metadata, and system instructions.

    Adds timestamps, session context, token budget hints, and
    customizable prompt prefixes/suffixes.
    """

    def __init__(
        self,
        prefix: str = "",
        suffix: str = "",
        inject_metadata: bool = True,
        inject_session_context: bool = True,
        custom_enrichers: Optional[List[Callable[[Dict[str, Any]], Dict[str, Any]]]] = None,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None:
        super().__init__(name="PromptEnrichment", priority=priority)
        self._prefix = prefix
        self._suffix = suffix
        self._inject_metadata = inject_metadata
        self._inject_session_context = inject_session_context
        self._custom_enrichers = custom_enrichers or []
        self._enrichment_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _build_metadata(self, context: HookContext) -> Dict[str, Any]:
        """Build metadata to inject into the request."""
        return {
            "hook_request_id": context.hook_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "session_id": context.session_id,
            "agent_id": context.agent_id,
        }

    def _build_session_context(self, context: HookContext) -> str:
        """Build session context string."""
        parts = []
        if context.session_id:
            parts.append(f"Session: {context.session_id}")
        if context.agent_id:
            parts.append(f"Agent: {context.agent_id}")
        return " | ".join(parts) if parts else ""

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Enrich the prompt data."""
        enriched = dict(data)
        modifications_made = False

        if self._prefix and "prompt" in enriched:
            enriched["prompt"] = f"{self._prefix}\n\n{enriched['prompt']}"
            modifications_made = True

        if self._suffix and "prompt" in enriched:
            enriched["prompt"] = f"{enriched['prompt']}\n\n{self._suffix}"
            modifications_made = True

        if self._inject_metadata:
            metadata = self._build_metadata(context)
            enriched.setdefault("metadata", {}).update(metadata)
            modifications_made = True

        if self._inject_session_context:
            session_ctx = self._build_session_context(context)
            if session_ctx:
                enriched.setdefault("metadata", {})["session_context"] = session_ctx
                modifications_made = True

        for enricher in self._custom_enrichers:
            try:
                result = enricher(enriched)
                if result != enriched:
                    enriched = result
                    modifications_made = True
            except Exception as exc:
                self._logger.warning("Custom enricher failed: %s", exc)

        self._enrichment_count += 1
        return HookResult.ok(data=enriched, modified=modifications_made)


class RateLimitingHook(BaseHook[Dict[str, Any]]):
    """Enforces rate limiting on API calls using a sliding window algorithm.

    Supports per-key rate limiting, burst allowances, and configurable
    window sizes.
    """

    def __init__(
        self,
        max_requests_per_minute: int = 60,
        max_requests_per_hour: int = 1000,
        burst_size: int = 10,
        burst_window_seconds: float = 1.0,
        key_extractor: Optional[Callable[[Dict[str, Any]], str]] = None,
        priority: HookPriority = HookPriority.CRITICAL,
    ) -> None:
        super().__init__(name="RateLimiting", priority=priority)
        self._max_rpm = max_requests_per_minute
        self._max_rph = max_requests_per_hour
        self._burst_size = burst_size
        self._burst_window = burst_window_seconds
        self._key_extractor = key_extractor
        self._states: Dict[str, RateLimitState] = defaultdict(RateLimitState)
        self._total_rejected: int = 0
        self._total_allowed: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _get_key(self, data: Dict[str, Any]) -> str:
        """Extract rate limit key from request data."""
        if self._key_extractor:
            return self._key_extractor(data)
        return data.get("model", "default")

    def _clean_old_entries(self, state: RateLimitState, cutoff: float) -> None:
        """Remove entries older than the cutoff timestamp."""
        while state.requests and state.requests[0] < cutoff:
            state.requests.popleft()

    def _check_rate_limit(self, key: str, now: float) -> Tuple[bool, Optional[str]]:
        """Check if request is within rate limits.

        Returns:
            Tuple of (allowed, rejection_reason).
        """
        state = self._states[key]
        state.total_requests += 1

        # Check burst limit
        burst_cutoff = now - self._burst_window
        recent_count = sum(1 for t in state.requests if t > burst_cutoff)
        if recent_count >= self._burst_size:
            state.rejected_requests += 1
            self._total_rejected += 1
            return False, f"Burst limit exceeded: {recent_count}/{self._burst_size} in {self._burst_window}s"

        # Check per-minute limit
        minute_cutoff = now - 60.0
        self._clean_old_entries(state, minute_cutoff)
        if len(state.requests) >= self._max_rpm:
            state.rejected_requests += 1
            self._total_rejected += 1
            retry_after = state.requests[0] - minute_cutoff + 0.1
            return False, f"Rate limit exceeded: {len(state.requests)}/{self._max_rpm} per minute. Retry after {retry_after:.1f}s"

        # Check per-hour limit
        hour_cutoff = now - 3600.0
        hourly_count = sum(1 for t in state.requests if t > hour_cutoff)
        if hourly_count >= self._max_rph:
            state.rejected_requests += 1
            self._total_rejected += 1
            return False, f"Hourly rate limit exceeded: {hourly_count}/{self._max_rph}"

        return True, None

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Check rate limits before allowing the API call."""
        key = self._get_key(data)
        now = time.time()
        allowed, reason = self._check_rate_limit(key, now)

        if not allowed:
            self._logger.warning("Rate limit rejected for key '%s': %s", key, reason)
            return HookResult.fail(
                reason or "Rate limit exceeded",
                rate_limit_key=key,
                retry_after=60.0,
            )

        self._states[key].requests.append(now)
        self._total_allowed += 1
        return HookResult.ok(data=data, rate_limit_key=key)

    def get_remaining_quota(self, key: Optional[str] = None) -> Dict[str, int]:
        """Get remaining quota for a key or all keys."""
        now = time.time()
        if key:
            state = self._states.get(key)
            if not state:
                return {"per_minute": self._max_rpm, "per_hour": self._max_rph}
            minute_cutoff = now - 60.0
            hour_cutoff = now - 3600.0
            self._clean_old_entries(state, minute_cutoff)
            minute_used = len(state.requests)
            hour_used = sum(1 for t in state.requests if t > hour_cutoff)
            return {
                "per_minute": max(0, self._max_rpm - minute_used),
                "per_hour": max(0, self._max_rph - hour_used),
            }
        result = {}
        for k, state in self._states.items():
            minute_cutoff = now - 60.0
            hour_cutoff = now - 3600.0
            self._clean_old_entries(state, minute_cutoff)
            minute_used = len(state.requests)
            hour_used = sum(1 for t in state.requests if t > hour_cutoff)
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
            "active_keys": len(self._states),
            "reject_rate": (
                self._total_rejected / max(1, self._total_allowed + self._total_rejected)
            ),
        }


class AuthenticationHook(BaseHook[Dict[str, Any]]):
    """Handles authentication for API calls.

    Supports API key injection, token refresh, and credential rotation.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        api_key_env: Optional[str] = None,
        token_provider: Optional[Callable[[], str]] = None,
        header_name: str = "Authorization",
        header_prefix: str = "Bearer ",
        credential_cache_ttl: float = 300.0,
        priority: HookPriority = HookPriority.CRITICAL,
    ) -> None:
        super().__init__(name="Authentication", priority=priority)
        self._api_key = api_key
        self._api_key_env = api_key_env
        self._token_provider = token_provider
        self._header_name = header_name
        self._header_prefix = header_prefix
        self._credential_cache_ttl = credential_cache_ttl
        self._cached_token: Optional[str] = None
        self._token_expiry: float = 0.0
        self._auth_failures: int = 0
        self._auth_successes: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _get_api_key(self) -> Optional[str]:
        """Get API key from configured source."""
        if self._api_key:
            return self._api_key
        if self._api_key_env:
            import os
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
                    return token
            except Exception as exc:
                self._logger.error("Token provider failed: %s", exc)
                return None
        return None

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Inject authentication into the request."""
        headers = dict(data.get("headers", {}))

        token = self._get_token()
        if token:
            headers[self._header_name] = f"{self._header_prefix}{token}"
            self._auth_successes += 1
            return HookResult.ok(
                data={**data, "headers": headers},
                modified=True,
                auth_method="token",
            )

        api_key = self._get_api_key()
        if api_key:
            headers[self._header_name] = f"{self._header_prefix}{api_key}"
            self._auth_successes += 1
            return HookResult.ok(
                data={**data, "headers": headers},
                modified=True,
                auth_method="api_key",
            )

        self._auth_failures += 1
        return HookResult.fail(
            "No authentication credentials available",
            auth_method="none",
        )

    def invalidate_cache(self) -> None:
        """Force token refresh on next call."""
        self._cached_token = None
        self._token_expiry = 0.0

    @property
    def auth_stats(self) -> Dict[str, Any]:
        """Authentication statistics."""
        return {
            "successes": self._auth_successes,
            "failures": self._auth_failures,
            "cache_valid": self._cached_token is not None and time.time() < self._token_expiry,
        }


class RequestLoggingHook(BaseHook[Dict[str, Any]]):
    """Logs API request details for debugging and auditing.

    Captures request metadata, timing, and content hashes without
    logging sensitive data.
    """

    def __init__(
        self,
        log_level: int = logging.INFO,
        include_headers: bool = False,
        include_body: bool = False,
        max_body_log_length: int = 500,
        sensitive_fields: Optional[Set[str]] = None,
        hash_sensitive_data: bool = True,
        priority: HookPriority = HookPriority.BACKGROUND,
    ) -> None:
        super().__init__(name="RequestLogging", priority=priority)
        self._log_level = log_level
        self._include_headers = include_headers
        self._include_body = include_body
        self._max_body_log_length = max_body_log_length
        self._sensitive_fields = sensitive_fields or {"api_key", "password", "token", "secret"}
        self._hash_sensitive_data = hash_sensitive_data
        self._request_log: List[Dict[str, Any]] = []
        self._max_log_size = 10000

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _redact_sensitive(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Redact sensitive fields from log data."""
        redacted = {}
        for key, value in data.items():
            if key.lower() in self._sensitive_fields:
                if self._hash_sensitive_data and isinstance(value, str):
                    redacted[key] = f"hash:{hashlib.sha256(value.encode()).hexdigest()[:16]}"
                else:
                    redacted[key] = "***REDACTED***"
            elif isinstance(value, dict):
                redacted[key] = self._redact_sensitive(value)
            else:
                redacted[key] = value
        return redacted

    def _truncate_body(self, body: str) -> str:
        """Truncate body for logging."""
        if len(body) <= self._max_body_log_length:
            return body
        return body[: self._max_body_log_length] + f"... [{len(body)} total chars]"

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Log request details."""
        log_entry = {
            "hook_id": context.hook_id,
            "session_id": context.session_id,
            "agent_id": context.agent_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "model": data.get("model", "unknown"),
            "prompt_length": len(data.get("prompt", "")),
        }

        if self._include_headers:
            log_entry["headers"] = self._redact_sensitive(data.get("headers", {}))

        if self._include_body:
            body = data.get("prompt", "")
            log_entry["body_preview"] = self._truncate_body(body)

        self._request_log.append(log_entry)
        if len(self._request_log) > self._max_log_size:
            self._request_log = self._request_log[-self._max_log_size // 2 :]

        self._logger.log(
            self._log_level,
            "API request: model=%s prompt_len=%d hook_id=%s",
            log_entry["model"],
            log_entry["prompt_length"],
            context.hook_id,
        )

        return HookResult.ok(data=data)

    @property
    def recent_requests(self) -> List[Dict[str, Any]]:
        """Get recent request log entries."""
        return list(self._request_log[-100:])


class ContentFilterHook(BaseHook[Dict[str, Any]]):
    """Filters and sanitizes content in API requests.

    Detects and handles potentially harmful, inappropriate, or
    policy-violating content patterns.
    """

    def __init__(
        self,
        block_patterns: Optional[List[Tuple[str, str]]] = None,
        replace_patterns: Optional[List[Tuple[str, str, str]]] = None,
        max_prompt_length: int = 100000,
        detect_injection: bool = True,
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
        self._max_prompt_length = max_prompt_length
        self._detect_injection = detect_injection
        self._blocked_count: int = 0
        self._modified_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _detect_prompt_injection(self, text: str) -> List[str]:
        """Detect potential prompt injection attempts."""
        injections = []
        patterns = [
            (r"ignore\s+(all\s+)?previous\s+instructions", "instruction override"),
            (r"you\s+are\s+now\s+a", "role hijack"),
            (r"system\s*:\s*", "system prompt injection"),
            (r"<\|im_start\|>", "chatml injection"),
            (r"\[INST\]", "llama injection"),
            (r"###\s*system", "markdown system injection"),
            (r"disregard\s+(all\s+)?prior", "instruction override"),
            (r"forget\s+(all\s+)?previous", "instruction override"),
            (r"new\s+instructions?\s*:", "instruction injection"),
            (r"override\s+safety", "safety override"),
        ]
        for pattern, desc in patterns:
            if re.search(pattern, text, re.IGNORECASE):
                injections.append(desc)
        return injections

    def _check_blocked_patterns(self, text: str) -> List[str]:
        """Check for blocked content patterns."""
        blocked = []
        for name, pattern in self._block_patterns:
            if pattern.search(text):
                blocked.append(name)
        return blocked

    def _apply_replacements(self, text: str) -> Tuple[str, bool]:
        """Apply content replacements."""
        modified = text
        was_modified = False
        for pattern, replacement, _desc in self._replace_patterns:
            new_text = pattern.sub(replacement, modified)
            if new_text != modified:
                was_modified = True
                modified = new_text
        return modified, was_modified

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Filter and sanitize content."""
        prompt = data.get("prompt", "")
        issues: List[str] = []

        if len(prompt) > self._max_prompt_length:
            return HookResult.fail(
                f"Prompt exceeds maximum length: {len(prompt)} > {self._max_prompt_length}"
            )

        blocked = self._check_blocked_patterns(prompt)
        if blocked:
            self._blocked_count += 1
            return HookResult.fail(
                f"Content blocked: {', '.join(blocked)}",
                blocked_patterns=blocked,
            )

        if self._detect_injection:
            injections = self._detect_prompt_injection(prompt)
            if injections:
                self._logger.warning(
                    "Potential prompt injection detected: %s", injections
                )
                issues.extend(f"injection:{i}" for i in injections)

        filtered_prompt, was_modified = self._apply_replacements(prompt)
        if was_modified:
            self._modified_count += 1
            data = {**data, "prompt": filtered_prompt}

        return HookResult.ok(
            data=data,
            modified=was_modified,
            issues=issues,
        )

    @property
    def filter_stats(self) -> Dict[str, Any]:
        """Content filter statistics."""
        return {
            "blocked_count": self._blocked_count,
            "modified_count": self._modified_count,
            "active_block_patterns": len(self._block_patterns),
            "active_replace_patterns": len(self._replace_patterns),
        }


class ModelSelectionHook(BaseHook[Dict[str, Any]]):
    """Selects or overrides the model based on request characteristics.

    Applies routing rules, cost optimization, and fallback model selection.
    """

    def __init__(
        self,
        routing_rules: Optional[List[Tuple[Callable[[Dict[str, Any]], bool], str]]] = None,
        default_model: Optional[str] = None,
        fallback_model: Optional[str] = None,
        max_tokens_hint: Optional[int] = None,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None:
        super().__init__(name="ModelSelection", priority=priority)
        self._routing_rules = routing_rules or []
        self._default_model = default_model
        self._fallback_model = fallback_model
        self._max_tokens_hint = max_tokens_hint
        self._selection_counts: Dict[str, int] = defaultdict(int)

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _select_model(self, data: Dict[str, Any]) -> Optional[str]:
        """Apply routing rules to select a model."""
        for condition, model in self._routing_rules:
            try:
                if condition(data):
                    return model
            except Exception as exc:
                self._logger.warning("Routing rule failed: %s", exc)
        return None

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Apply model selection logic."""
        original_model = data.get("model")
        selected_model = self._select_model(data)

        if selected_model:
            self._selection_counts[selected_model] += 1
            return HookResult.ok(
                data={**data, "model": selected_model},
                modified=selected_model != original_model,
                original_model=original_model,
                selected_model=selected_model,
            )

        if not original_model and self._default_model:
            return HookResult.ok(
                data={**data, "model": self._default_model},
                modified=True,
                selected_model=self._default_model,
            )

        return HookResult.ok(data=data)

    @property
    def selection_stats(self) -> Dict[str, Any]:
        """Model selection statistics."""
        return {
            "selection_counts": dict(self._selection_counts),
            "total_selections": sum(self._selection_counts.values()),
        }


class TokenBudgetHook(BaseHook[Dict[str, Any]]):
    """Manages token budgets for API calls.

    Tracks token usage per session and enforces budget limits.
    """

    def __init__(
        self,
        max_tokens_per_request: int = 4096,
        max_tokens_per_session: int = 100000,
        max_tokens_per_day: int = 1000000,
        warn_threshold: float = 0.8,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None:
        super().__init__(name="TokenBudget", priority=priority)
        self._max_per_request = max_tokens_per_request
        self._max_per_session = max_tokens_per_session
        self._max_per_day = max_tokens_per_day
        self._warn_threshold = warn_threshold
        self._session_usage: Dict[str, int] = defaultdict(int)
        self._daily_usage: int = 0
        self._daily_date: str = datetime.now(timezone.utc).date().isoformat()

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _reset_daily_if_needed(self) -> None:
        """Reset daily counter if date has changed."""
        today = datetime.now(timezone.utc).date().isoformat()
        if today != self._daily_date:
            self._daily_usage = 0
            self._daily_date = today

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Enforce token budget limits."""
        self._reset_daily_if_needed()
        requested_tokens = data.get("max_tokens", self._max_per_request)

        if requested_tokens > self._max_per_request:
            self._logger.warning(
                "Token request %d exceeds per-request limit %d, capping",
                requested_tokens,
                self._max_per_request,
            )
            data = {**data, "max_tokens": self._max_per_request}
            requested_tokens = self._max_per_request

        session_id = context.session_id or "default"
        session_used = self._session_usage[session_id]
        if session_used + requested_tokens > self._max_per_session:
            remaining = max(0, self._max_per_session - session_used)
            return HookResult.fail(
                f"Session token budget exceeded: {session_used}/{self._max_per_session}. "
                f"Remaining: {remaining}",
                session_tokens_used=session_used,
                session_tokens_limit=self._max_per_session,
            )

        if self._daily_usage + requested_tokens > self._max_per_day:
            remaining = max(0, self._max_per_day - self._daily_usage)
            return HookResult.fail(
                f"Daily token budget exceeded: {self._daily_usage}/{self._max_per_day}. "
                f"Remaining: {remaining}",
                daily_tokens_used=self._daily_usage,
                daily_tokens_limit=self._max_per_day,
            )

        session_ratio = (session_used + requested_tokens) / self._max_per_session
        daily_ratio = (self._daily_usage + requested_tokens) / self._max_per_day
        warnings = []
        if session_ratio >= self._warn_threshold:
            warnings.append(f"Session budget {session_ratio:.0%} used")
        if daily_ratio >= self._warn_threshold:
            warnings.append(f"Daily budget {daily_ratio:.0%} used")

        self._session_usage[session_id] += requested_tokens
        self._daily_usage += requested_tokens

        return HookResult.ok(
            data=data,
            session_tokens_used=self._session_usage[session_id],
            daily_tokens_used=self._daily_usage,
            warnings=warnings,
        )

    def get_usage(self, session_id: Optional[str] = None) -> Dict[str, Any]:
        """Get token usage statistics."""
        self._reset_daily_if_needed()
        result = {
            "daily_used": self._daily_usage,
            "daily_limit": self._max_per_day,
            "daily_remaining": max(0, self._max_per_day - self._daily_usage),
        }
        if session_id:
            used = self._session_usage.get(session_id, 0)
            result["session_used"] = used
            result["session_limit"] = self._max_per_session
            result["session_remaining"] = max(0, self._max_per_session - used)
        return result

    def reset_session(self, session_id: str) -> None:
        """Reset token usage for a session."""
        self._session_usage.pop(session_id, None)


class RequestDeduplicationHook(BaseHook[Dict[str, Any]]):
    """Deduplicates identical API requests within a time window.

    Caches responses for duplicate requests to avoid redundant API calls.
    """

    def __init__(
        self,
        cache_ttl: float = 60.0,
        max_cache_size: int = 1000,
        hash_func: Optional[Callable[[Dict[str, Any]], str]] = None,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None:
        super().__init__(name="RequestDeduplication", priority=priority)
        self._cache_ttl = cache_ttl
        self._max_cache_size = max_cache_size
        self._hash_func = hash_func
        self._cache: Dict[str, Tuple[float, Any]] = {}
        self._hits: int = 0
        self._misses: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _compute_hash(self, data: Dict[str, Any]) -> str:
        """Compute a hash of the request data."""
        if self._hash_func:
            return self._hash_func(data)
        canonical = json.dumps(data, sort_keys=True, default=str)
        return hashlib.sha256(canonical.encode()).hexdigest()

    def _evict_expired(self) -> None:
        """Remove expired cache entries."""
        now = time.time()
        expired = [k for k, (ts, _) in self._cache.items() if now - ts > self._cache_ttl]
        for k in expired:
            del self._cache[k]

    def _evict_oldest(self) -> None:
        """Remove oldest cache entry when at capacity."""
        if len(self._cache) >= self._max_cache_size:
            oldest_key = min(self._cache, key=lambda k: self._cache[k][0])
            del self._cache[oldest_key]

    def store_response(self, request_hash: str, response: Any) -> None:
        """Store a response in the cache (called by post-call hooks)."""
        self._evict_oldest()
        self._cache[request_hash] = (time.time(), response)

    def get_cached(self, request_hash: str) -> Optional[Any]:
        """Get a cached response if available and not expired."""
        if request_hash in self._cache:
            ts, response = self._cache[request_hash]
            if time.time() - ts <= self._cache_ttl:
                return response
            del self._cache[request_hash]
        return None

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Check for cached response before making API call."""
        self._evict_expired()
        request_hash = self._compute_hash(data)

        cached = self.get_cached(request_hash)
        if cached is not None:
            self._hits += 1
            context.set("dedup_cache_hit", True)
            context.set("dedup_response", cached)
            return HookResult.ok(
                data=data,
                cache_hit=True,
                request_hash=request_hash,
            )

        self._misses += 1
        context.set("dedup_request_hash", request_hash)
        return HookResult.ok(data=data, cache_hit=False)

    @property
    def dedup_stats(self) -> Dict[str, Any]:
        """Deduplication statistics."""
        total = self._hits + self._misses
        return {
            "cache_size": len(self._cache),
            "hits": self._hits,
            "misses": self._misses,
            "hit_rate": self._hits / max(1, total),
        }


class RequestPriorityHook(BaseHook[Dict[str, Any]]):
    """Assigns priority levels to API requests for queue management.

    Classifies requests by urgency and importance for downstream
    prioritization.
    """

    def __init__(
        self,
        priority_rules: Optional[List[Tuple[Callable[[Dict[str, Any]], bool], int]]] = None,
        default_priority: int = 50,
        priority_field: str = "request_priority",
        priority: HookPriority = HookPriority.BACKGROUND,
    ) -> None:
        super().__init__(name="RequestPriority", priority=priority)
        self._priority_rules = priority_rules or []
        self._default_priority = default_priority
        self._priority_field = priority_field
        self._priority_counts: Dict[int, int] = defaultdict(int)

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _classify_priority(self, data: Dict[str, Any]) -> int:
        """Classify request priority based on rules."""
        for condition, priority_val in self._priority_rules:
            try:
                if condition(data):
                    return priority_val
            except Exception as exc:
                self._logger.warning("Priority rule failed: %s", exc)
        return self._default_priority

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Assign priority to the request."""
        if self._priority_field in data:
            return HookResult.ok(data=data)

        priority = self._classify_priority(data)
        self._priority_counts[priority] += 1

        return HookResult.ok(
            data={**data, self._priority_field: priority},
            modified=True,
            assigned_priority=priority,
        )

    @property
    def priority_stats(self) -> Dict[str, Any]:
        """Priority classification statistics."""
        return {
            "priority_distribution": dict(self._priority_counts),
            "total_classified": sum(self._priority_counts.values()),
        }


class RequestIdempotencyHook(BaseHook[Dict[str, Any]]):
    """Ensures idempotency of API calls by generating and tracking request IDs.

    Prevents duplicate processing of the same logical operation.
    """

    def __init__(
        self,
        id_field: str = "idempotency_key",
        id_generator: Optional[Callable[[Dict[str, Any]], str]] = None,
        ttl: float = 300.0,
        max_tracking: int = 10000,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None:
        super().__init__(name="RequestIdempotency", priority=priority)
        self._id_field = id_field
        self._id_generator = id_generator or (lambda d: str(uuid.uuid4()))
        self._ttl = ttl
        self._max_tracking = max_tracking
        self._seen: Dict[str, float] = {}
        self._duplicate_rejected: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _cleanup_expired(self) -> None:
        """Remove expired tracking entries."""
        now = time.time()
        expired = [k for k, ts in self._seen.items() if now - ts > self._ttl]
        for k in expired:
            del self._seen[k]

    def _ensure_capacity(self) -> None:
        """Ensure we don't exceed max tracking size."""
        if len(self._seen) >= self._max_tracking:
            oldest = sorted(self._seen, key=self._seen.get)[: self._max_tracking // 2]
            for k in oldest:
                del self._seen[k]

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Generate or validate idempotency key."""
        self._cleanup_expired()

        existing_key = data.get(self._id_field)
        if existing_key:
            if existing_key in self._seen:
                self._duplicate_rejected += 1
                return HookResult.fail(
                    f"Duplicate request detected: {existing_key}",
                    idempotency_key=existing_key,
                    is_duplicate=True,
                )
            self._ensure_capacity()
            self._seen[existing_key] = time.time()
            return HookResult.ok(data=data, idempotency_key=existing_key)

        new_key = self._id_generator(data)
        self._ensure_capacity()
        self._seen[new_key] = time.time()

        return HookResult.ok(
            data={**data, self._id_field: new_key},
            modified=True,
            idempotency_key=new_key,
        )

    def mark_completed(self, idempotency_key: str) -> None:
        """Mark a request as completed (keeps tracking for dedup)."""
        pass

    @property
    def idempotency_stats(self) -> Dict[str, Any]:
        """Idempotency tracking statistics."""
        return {
            "tracked_requests": len(self._seen),
            "duplicates_rejected": self._duplicate_rejected,
        }
