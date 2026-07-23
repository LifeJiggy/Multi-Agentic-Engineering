"""
Post-API-call hooks for the Multi-Agent Engineering System.

Provides hooks that execute after API calls: response validation,
metrics collection, caching, transformation, and audit logging.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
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
class ResponseMetrics:
    """Collected metrics for an API response."""

    request_id: str = ""
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: float = 0.0
    time_to_first_token_ms: Optional[float] = None
    tokens_per_second: Optional[float] = None
    status_code: Optional[int] = None
    error: Optional[str] = None
    cached: bool = False
    timestamp: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


class ResponseValidationHook(BaseHook[Dict[str, Any]]):
    """Validates API responses for correctness and completeness.

    Checks response structure, content quality, token usage, and
    consistency with the original request.
    """

    def __init__(
        self,
        required_fields: Optional[List[str]] = None,
        max_response_length: int = 1000000,
        min_response_length: int = 1,
        validate_json: bool = False,
        content_patterns: Optional[List[Tuple[str, Pattern[str]]]] = None,
        priority: HookPriority = HookPriority.HIGH,
    ) -> None:
        super().__init__(name="ResponseValidation", priority=priority)
        self._required_fields = required_fields or ["content"]
        self._max_response_length = max_response_length
        self._min_response_length = min_response_length
        self._validate_json = validate_json
        self._content_patterns = content_patterns or []
        self._validation_successes: int = 0
        self._validation_failures: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def _validate_structure(self, response: Dict[str, Any]) -> List[str]:
        """Validate response structure."""
        errors = []
        for field_name in self._required_fields:
            if field_name not in response:
                errors.append(f"Missing required field: {field_name}")
        return errors

    def _validate_content_length(self, response: Dict[str, Any]) -> List[str]:
        """Validate response content length."""
        errors = []
        content = response.get("content", "")
        if isinstance(content, str):
            if len(content) > self._max_response_length:
                errors.append(
                    f"Response too long: {len(content)} > {self._max_response_length}"
                )
            if len(content) < self._min_response_length:
                errors.append(
                    f"Response too short: {len(content)} < {self._min_response_length}"
                )
        return errors

    def _validate_json_content(self, response: Dict[str, Any]) -> List[str]:
        """Validate JSON content if required."""
        errors = []
        if self._validate_json:
            content = response.get("content", "")
            if isinstance(content, str):
                try:
                    json.loads(content)
                except json.JSONDecodeError as exc:
                    errors.append(f"Invalid JSON in response: {exc}")
        return errors

    def _validate_content_patterns(self, response: Dict[str, Any]) -> List[str]:
        """Validate content against required patterns."""
        errors = []
        content = response.get("content", "")
        if isinstance(content, str):
            for name, pattern in self._content_patterns:
                if not pattern.search(content):
                    errors.append(f"Response missing required pattern: {name}")
        return errors

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Validate the API response."""
        errors: List[str] = []
        errors.extend(self._validate_structure(data))
        errors.extend(self._validate_content_length(data))
        errors.extend(self._validate_json_content(data))
        errors.extend(self._validate_content_patterns(data))

        if errors:
            self._validation_failures += 1
            return HookResult.fail(
                f"Response validation failed: {'; '.join(errors)}",
                validation_errors=errors,
            )

        self._validation_successes += 1
        return HookResult.ok(data=data, validated=True)

    @property
    def validation_stats(self) -> Dict[str, Any]:
        """Validation statistics."""
        total = self._validation_successes + self._validation_failures
        return {
            "successes": self._validation_successes,
            "failures": self._validation_failures,
            "total": total,
            "success_rate": self._validation_successes / max(1, total),
        }


class MetricsCollectionHook(BaseHook[Dict[str, Any]]):
    """Collects detailed metrics from API responses.

    Tracks token usage, latency, throughput, and cost estimates.
    """

    def __init__(
        self,
        cost_per_1k_input: float = 0.0,
        cost_per_1k_output: float = 0.0,
        track_latency: bool = True,
        track_throughput: bool = True,
        metrics_callback: Optional[Callable[[ResponseMetrics], None]] = None,
        priority: HookPriority = HookPriority.BACKGROUND,
    ) -> None:
        super().__init__(name="MetricsCollection", priority=priority)
        self._cost_per_1k_input = cost_per_1k_input
        self._cost_per_1k_output = cost_per_1k_output
        self._track_latency = track_latency
        self._track_throughput = track_throughput
        self._metrics_callback = metrics_callback
        self._metrics_history: List[ResponseMetrics] = []
        self._max_history = 10000
        self._total_cost: float = 0.0
        self._total_tokens: int = 0
        self._total_requests: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def _extract_metrics(self, response: Dict[str, Any], context: HookContext) -> ResponseMetrics:
        """Extract metrics from response data."""
        usage = response.get("usage", {})
        prompt_tokens = usage.get("prompt_tokens", 0)
        completion_tokens = usage.get("completion_tokens", 0)
        total_tokens = usage.get("total_tokens", prompt_tokens + completion_tokens)

        latency_ms = response.get("latency_ms", 0.0)
        ttft = response.get("time_to_first_token_ms")

        tokens_per_second = None
        if self._track_throughput and latency_ms > 0 and completion_tokens > 0:
            tokens_per_second = completion_tokens / (latency_ms / 1000)

        return ResponseMetrics(
            request_id=context.hook_id,
            model=response.get("model", "unknown"),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            latency_ms=latency_ms,
            time_to_first_token_ms=ttft,
            tokens_per_second=tokens_per_second,
            status_code=response.get("status_code"),
            error=response.get("error"),
            cached=response.get("cached", False),
            timestamp=datetime.now(timezone.utc).isoformat(),
            metadata={
                "session_id": context.session_id,
                "agent_id": context.agent_id,
            },
        )

    def _estimate_cost(self, metrics: ResponseMetrics) -> float:
        """Estimate cost based on token usage."""
        input_cost = (metrics.prompt_tokens / 1000.0) * self._cost_per_1k_input
        output_cost = (metrics.completion_tokens / 1000.0) * self._cost_per_1k_output
        return input_cost + output_cost

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Collect metrics from the response."""
        metrics = self._extract_metrics(data, context)
        cost = self._estimate_cost(metrics)
        metrics.metadata["estimated_cost"] = cost

        self._metrics_history.append(metrics)
        if len(self._metrics_history) > self._max_history:
            self._metrics_history = self._metrics_history[-self._max_history // 2 :]

        self._total_cost += cost
        self._total_tokens += metrics.total_tokens
        self._total_requests += 1

        if self._metrics_callback:
            try:
                self._metrics_callback(metrics)
            except Exception as exc:
                self._logger.warning("Metrics callback failed: %s", exc)

        data["metrics"] = {
            "prompt_tokens": metrics.prompt_tokens,
            "completion_tokens": metrics.completion_tokens,
            "total_tokens": metrics.total_tokens,
            "latency_ms": metrics.latency_ms,
            "tokens_per_second": metrics.tokens_per_second,
            "estimated_cost": cost,
        }

        return HookResult.ok(
            data=data,
            metrics=metrics.__dict__,
            estimated_cost=cost,
        )

    @property
    def aggregate_metrics(self) -> Dict[str, Any]:
        """Get aggregate metrics across all collected data."""
        if not self._metrics_history:
            return {"total_requests": 0}

        latencies = [m.latency_ms for m in self._metrics_history if m.latency_ms > 0]
        throughputs = [
            m.tokens_per_second
            for m in self._metrics_history
            if m.tokens_per_second is not None
        ]

        return {
            "total_requests": self._total_requests,
            "total_tokens": self._total_tokens,
            "total_cost": round(self._total_cost, 6),
            "avg_latency_ms": round(sum(latencies) / max(1, len(latencies)), 2),
            "max_latency_ms": round(max(latencies), 2) if latencies else 0,
            "avg_throughput": round(sum(throughputs) / max(1, len(throughputs)), 2) if throughputs else 0,
            "p95_latency_ms": round(
                sorted(latencies)[int(len(latencies) * 0.95)] if latencies else 0, 2
            ),
        }

    def get_metrics_history(self, limit: int = 100) -> List[ResponseMetrics]:
        """Get recent metrics history."""
        return self._metrics_history[-limit:]


class ResponseCachingHook(BaseHook[Dict[str, Any]]):
    """Caches API responses for repeated or similar requests.

    Supports exact-match and semantic caching with configurable
    TTL and eviction policies.
    """

    def __init__(
        self,
        ttl: float = 300.0,
        max_cache_size: int = 1000,
        cache_key_func: Optional[Callable[[Dict[str, Any]], str]] = None,
        cache_conditions: Optional[List[Callable[[Dict[str, Any]], bool]]] = None,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None:
        super().__init__(name="ResponseCaching", priority=priority)
        self._ttl = ttl
        self._max_cache_size = max_cache_size
        self._cache_key_func = cache_key_func
        self._cache_conditions = cache_conditions or []
        self._cache: Dict[str, Tuple[float, Any]] = {}
        self._hits: int = 0
        self._misses: int = 0
        self._evictions: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def _compute_cache_key(self, data: Dict[str, Any]) -> str:
        """Compute cache key from request data."""
        if self._cache_key_func:
            return self._cache_key_func(data)

        key_data = {
            "model": data.get("model"),
            "prompt": data.get("prompt", "")[:500],
            "temperature": data.get("temperature"),
            "max_tokens": data.get("max_tokens"),
        }
        canonical = json.dumps(key_data, sort_keys=True, default=str)
        return hashlib.sha256(canonical.encode()).hexdigest()

    def _should_cache(self, data: Dict[str, Any]) -> bool:
        """Check if this response should be cached."""
        if data.get("error"):
            return False
        if data.get("stream"):
            return False
        for condition in self._cache_conditions:
            try:
                if not condition(data):
                    return False
            except Exception:
                pass
        return True

    def _evict_expired(self) -> None:
        """Remove expired cache entries."""
        now = time.time()
        expired = [k for k, (ts, _) in self._cache.items() if now - ts > self._ttl]
        for k in expired:
            del self._cache[k]
            self._evictions += 1

    def _evict_lru(self) -> None:
        """Remove least recently used entry when at capacity."""
        if len(self._cache) >= self._max_cache_size:
            oldest_key = min(self._cache, key=lambda k: self._cache[k][0])
            del self._cache[oldest_key]
            self._evictions += 1

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Cache the API response."""
        self._evict_expired()

        cache_key = context.get("dedup_request_hash") or self._compute_cache_key(data)

        if not self._should_cache(data):
            return HookResult.ok(data=data, cached=False)

        self._evict_lru()
        self._cache[cache_key] = (time.time(), data)
        self._hits += 1

        return HookResult.ok(
            data=data,
            cached=True,
            cache_key=cache_key,
            cache_size=len(self._cache),
        )

    def get_cached(self, cache_key: str) -> Optional[Dict[str, Any]]:
        """Retrieve a cached response by key."""
        if cache_key in self._cache:
            ts, response = self._cache[cache_key]
            if time.time() - ts <= self._ttl:
                return response
            del self._cache[cache_key]
        return None

    def invalidate(self, cache_key: Optional[str] = None) -> int:
        """Invalidate cache entries. Returns number of entries removed."""
        if cache_key:
            if cache_key in self._cache:
                del self._cache[cache_key]
                return 1
            return 0
        count = len(self._cache)
        self._cache.clear()
        return count

    @property
    def cache_stats(self) -> Dict[str, Any]:
        """Cache statistics."""
        return {
            "size": len(self._cache),
            "max_size": self._max_cache_size,
            "hits": self._hits,
            "evictions": self._evictions,
            "hit_rate": self._hits / max(1, self._hits + self._misses),
        }


class ResponseTransformationHook(BaseHook[Dict[str, Any]]):
    """Transforms API responses before they reach the caller.

    Applies post-processing, format conversion, content extraction,
    and normalization.
    """

    def __init__(
        self,
        transformers: Optional[List[Callable[[Dict[str, Any]], Dict[str, Any]]]] = None,
        extract_content: bool = False,
        normalize_whitespace: bool = False,
        strip_html: bool = False,
        extract_json: bool = False,
        priority: HookPriority = HookPriority.LOW,
    ) -> None:
        super().__init__(name="ResponseTransformation", priority=priority)
        self._transformers = transformers or []
        self._extract_content = extract_content
        self._normalize_whitespace = normalize_whitespace
        self._strip_html = strip_html
        self._extract_json = extract_json
        self._transformation_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def _extract_plain_content(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Extract plain text content from structured response."""
        result = dict(data)
        content = data.get("content", "")
        if isinstance(content, list):
            texts = []
            for item in content:
                if isinstance(item, dict) and "text" in item:
                    texts.append(item["text"])
                elif isinstance(item, str):
                    texts.append(item)
            result["content"] = "\n".join(texts)
        return result

    def _normalize_content_whitespace(self, text: str) -> str:
        """Normalize whitespace in content."""
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r" *\n", "\n", text)
        return text.strip()

    def _strip_html_tags(self, text: str) -> str:
        """Remove HTML tags from content."""
        clean = re.sub(r"<[^>]+>", "", text)
        clean = re.sub(r"&[a-zA-Z]+;", " ", clean)
        clean = re.sub(r"&#\d+;", " ", clean)
        return clean

    def _extract_json_from_content(self, text: str) -> Optional[Any]:
        """Try to extract JSON from response content."""
        patterns = [
            r"```json\s*\n(.*?)\n\s*```",
            r"```\s*\n(.*?)\n\s*```",
            r"(\{.*\})",
            r"(\[.*\])",
        ]
        for pattern in patterns:
            match = re.search(pattern, text, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(1))
                except json.JSONDecodeError:
                    continue
        return None

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Apply transformations to the response."""
        transformed = dict(data)
        modified = False

        if self._extract_content:
            new_data = self._extract_plain_content(transformed)
            if new_data != transformed:
                transformed = new_data
                modified = True

        if self._normalize_whitespace and "content" in transformed:
            content = transformed["content"]
            if isinstance(content, str):
                new_content = self._normalize_content_whitespace(content)
                if new_content != content:
                    transformed["content"] = new_content
                    modified = True

        if self._strip_html and "content" in transformed:
            content = transformed["content"]
            if isinstance(content, str):
                new_content = self._strip_html_tags(content)
                if new_content != content:
                    transformed["content"] = new_content
                    modified = True

        if self._extract_json and "content" in transformed:
            content = transformed["content"]
            if isinstance(content, str):
                json_data = self._extract_json_from_content(content)
                if json_data is not None:
                    transformed["extracted_json"] = json_data
                    modified = True

        for transformer in self._transformers:
            try:
                result = transformer(transformed)
                if result != transformed:
                    transformed = result
                    modified = True
            except Exception as exc:
                self._logger.warning("Transformer failed: %s", exc)

        if modified:
            self._transformation_count += 1

        return HookResult.ok(data=transformed, modified=modified)

    @property
    def transformation_stats(self) -> Dict[str, Any]:
        """Transformation statistics."""
        return {
            "total_transformations": self._transformation_count,
            "active_transformers": len(self._transformers),
        }


class AuditLoggingHook(BaseHook[Dict[str, Any]]):
    """Logs API interactions for audit and compliance purposes.

    Records complete request/response cycles with sensitive data
    redaction and configurable retention.
    """

    def __init__(
        self,
        log_path: Optional[str] = None,
        sensitive_fields: Optional[Set[str]] = None,
        redact_content: bool = False,
        max_log_entries: int = 100000,
        retention_days: int = 90,
        include_request: bool = True,
        include_response: bool = True,
        priority: HookPriority = HookPriority.BACKGROUND,
    ) -> None:
        super().__init__(name="AuditLogging", priority=priority)
        self._log_path = log_path
        self._sensitive_fields = sensitive_fields or {
            "api_key", "password", "token", "secret", "authorization",
        }
        self._redact_content = redact_content
        self._max_log_entries = max_log_entries
        self._retention_days = retention_days
        self._include_request = include_request
        self._include_response = include_response
        self._audit_log: List[Dict[str, Any]] = []
        self._total_entries: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def _redact_data(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Redact sensitive fields from data."""
        redacted = {}
        for key, value in data.items():
            if key.lower() in self._sensitive_fields:
                redacted[key] = "***REDACTED***"
            elif isinstance(value, dict):
                redacted[key] = self._redact_data(value)
            elif isinstance(value, list):
                redacted[key] = [
                    self._redact_data(item) if isinstance(item, dict) else item
                    for item in value
                ]
            else:
                redacted[key] = value
        return redacted

    def _build_audit_entry(
        self, context: HookContext, data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Build an audit log entry."""
        entry = {
            "audit_id": str(uuid.uuid4()),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "hook_id": context.hook_id,
            "session_id": context.session_id,
            "agent_id": context.agent_id,
            "event": "api_call",
        }

        if self._include_request:
            request_data = {
                "model": data.get("model"),
                "prompt_length": len(data.get("prompt", "")),
                "max_tokens": data.get("max_tokens"),
                "temperature": data.get("temperature"),
            }
            entry["request"] = self._redact_data(request_data) if self._redact_content else request_data

        if self._include_response:
            response_data = {
                "content_length": len(data.get("content", "")),
                "usage": data.get("usage"),
                "error": data.get("error"),
                "latency_ms": data.get("latency_ms"),
            }
            entry["response"] = self._redact_data(response_data) if self._redact_content else response_data

        if self._redact_content and "content" in data:
            entry["content_preview"] = "***REDACTED***"
        elif "content" in data:
            content = data.get("content", "")
            entry["content_preview"] = content[:200] + "..." if len(content) > 200 else content

        return entry

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Log the API interaction for audit purposes."""
        import uuid as uuid_mod

        entry = self._build_audit_entry(context, data)

        self._audit_log.append(entry)
        self._total_entries += 1

        if len(self._audit_log) > self._max_log_entries:
            self._audit_log = self._audit_log[-self._max_log_entries // 2 :]

        self._logger.info(
            "Audit: session=%s agent=%s model=%s latency=%.1fms",
            context.session_id,
            context.agent_id,
            data.get("model", "unknown"),
            data.get("latency_ms", 0),
        )

        if self._log_path:
            try:
                import json as json_mod
                import os
                os.makedirs(os.path.dirname(self._log_path) or ".", exist_ok=True)
                with open(self._log_path, "a") as f:
                    f.write(json_mod.dumps(entry) + "\n")
            except Exception as exc:
                self._logger.error("Failed to write audit log: %s", exc)

        return HookResult.ok(data=data, audit_id=entry["audit_id"])

    def get_audit_entries(
        self,
        session_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """Retrieve audit entries with optional filters."""
        entries = self._audit_log
        if session_id:
            entries = [e for e in entries if e.get("session_id") == session_id]
        if agent_id:
            entries = [e for e in entries if e.get("agent_id") == agent_id]
        return entries[-limit:]

    @property
    def audit_stats(self) -> Dict[str, Any]:
        """Audit logging statistics."""
        return {
            "total_entries": self._total_entries,
            "current_entries": len(self._audit_log),
            "log_path": self._log_path,
        }


class ResponseQualityHook(BaseHook[Dict[str, Any]]):
    """Evaluates response quality and flags issues.

    Detects empty responses, error patterns, incomplete output,
    and quality anomalies.
    """

    def __init__(
        self,
        min_content_length: int = 10,
        max_empty_retries: int = 3,
        quality_indicators: Optional[List[Tuple[str, Pattern[str]]]] = None,
        flag_patterns: Optional[List[Tuple[str, Pattern[str]]]] = None,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None:
        super().__init__(name="ResponseQuality", priority=priority)
        self._min_content_length = min_content_length
        self._max_empty_retries = max_empty_retries
        self._quality_indicators = quality_indicators or []
        self._flag_patterns = flag_patterns or []
        self._empty_response_count: int = 0
        self._quality_scores: List[float] = []

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def _check_empty_response(self, data: Dict[str, Any]) -> Optional[str]:
        """Check for empty or near-empty responses."""
        content = data.get("content", "")
        if not content or (isinstance(content, str) and len(content.strip()) < self._min_content_length):
            self._empty_response_count += 1
            return f"Empty or very short response (length: {len(str(content))})"
        return None

    def _check_error_patterns(self, data: Dict[str, Any]) -> List[str]:
        """Check for error patterns in the response."""
        flags = []
        content = data.get("content", "")
        if not isinstance(content, str):
            return flags

        error_patterns = [
            (r"error\s*:", "error_keyword"),
            (r"failed\s+to", "failure_indicator"),
            (r"internal\s+server\s+error", "server_error"),
            (r"rate\s+limit", "rate_limit"),
            (r"quota\s+exceeded", "quota_exceeded"),
            (r"invalid\s+api\s+key", "auth_error"),
        ]
        for pattern, name in error_patterns:
            if re.search(pattern, content, re.IGNORECASE):
                flags.append(name)
        return flags

    def _calculate_quality_score(self, data: Dict[str, Any]) -> float:
        """Calculate a quality score for the response."""
        score = 1.0
        content = data.get("content", "")

        if not content:
            return 0.0

        if isinstance(content, str):
            if len(content) < self._min_content_length:
                score *= 0.5
            if len(content) > 10000:
                score *= 0.9

            repetition_penalty = self._check_repetition(content)
            score *= (1.0 - repetition_penalty * 0.3)

        if data.get("error"):
            score *= 0.3

        return max(0.0, min(1.0, score))

    def _check_repetition(self, text: str) -> float:
        """Check for repetitive content."""
        words = text.split()
        if len(words) < 10:
            return 0.0

        unique_ratio = len(set(words)) / len(words)
        return 1.0 - unique_ratio

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Evaluate response quality."""
        issues: List[str] = []

        empty_issue = self._check_empty_response(data)
        if empty_issue:
            issues.append(empty_issue)

        error_flags = self._check_error_patterns(data)
        if error_flags:
            issues.extend(error_flags)

        quality_score = self._calculate_quality_score(data)
        self._quality_scores.append(quality_score)
        if len(self._quality_scores) > 1000:
            self._quality_scores = self._quality_scores[-500:]

        if issues:
            return HookResult.ok(
                data=data,
                quality_score=quality_score,
                issues=issues,
                quality_warning=True,
            )

        return HookResult.ok(
            data=data,
            quality_score=quality_score,
            quality_warning=False,
        )

    @property
    def quality_stats(self) -> Dict[str, Any]:
        """Quality evaluation statistics."""
        if not self._quality_scores:
            return {"total_evaluations": 0}
        return {
            "total_evaluations": len(self._quality_scores),
            "avg_quality_score": round(sum(self._quality_scores) / len(self._quality_scores), 3),
            "min_quality_score": round(min(self._quality_scores), 3),
            "empty_responses": self._empty_response_count,
        }


class CostTrackingHook(BaseHook[Dict[str, Any]]):
    """Tracks API call costs with budget enforcement.

    Monitors spending against budgets and provides alerts when
    thresholds are approached.
    """

    def __init__(
        self,
        cost_per_1k_input: float = 0.0,
        cost_per_1k_output: float = 0.0,
        session_budget: Optional[float] = None,
        daily_budget: Optional[float] = None,
        alert_threshold: float = 0.8,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None:
        super().__init__(name="CostTracking", priority=priority)
        self._cost_per_1k_input = cost_per_1k_input
        self._cost_per_1k_output = cost_per_1k_output
        self._session_budget = session_budget
        self._daily_budget = daily_budget
        self._alert_threshold = alert_threshold
        self._session_costs: Dict[str, float] = defaultdict(float)
        self._daily_cost: float = 0.0
        self._daily_date: str = datetime.now(timezone.utc).date().isoformat()
        self._total_cost: float = 0.0
        self._alerts: List[Dict[str, Any]] = []

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def _reset_daily_if_needed(self) -> None:
        """Reset daily tracking if date has changed."""
        today = datetime.now(timezone.utc).date().isoformat()
        if today != self._daily_date:
            self._daily_cost = 0.0
            self._daily_date = today

    def _calculate_cost(self, data: Dict[str, Any]) -> float:
        """Calculate cost for this API call."""
        usage = data.get("usage", {})
        prompt_tokens = usage.get("prompt_tokens", 0)
        completion_tokens = usage.get("completion_tokens", 0)
        input_cost = (prompt_tokens / 1000.0) * self._cost_per_1k_input
        output_cost = (completion_tokens / 1000.0) * self._cost_per_1k_output
        return input_cost + output_cost

    def _check_budgets(self, cost: float, session_id: str) -> List[Dict[str, Any]]:
        """Check budget thresholds and generate alerts."""
        alerts = []

        if self._session_budget:
            session_total = self._session_costs[session_id] + cost
            ratio = session_total / self._session_budget
            if ratio >= 1.0:
                alerts.append({
                    "type": "budget_exceeded",
                    "scope": "session",
                    "budget": self._session_budget,
                    "spent": session_total,
                })
            elif ratio >= self._alert_threshold:
                alerts.append({
                    "type": "budget_warning",
                    "scope": "session",
                    "budget": self._session_budget,
                    "spent": session_total,
                    "remaining": self._session_budget - session_total,
                })

        if self._daily_budget:
            daily_total = self._daily_cost + cost
            ratio = daily_total / self._daily_budget
            if ratio >= 1.0:
                alerts.append({
                    "type": "budget_exceeded",
                    "scope": "daily",
                    "budget": self._daily_budget,
                    "spent": daily_total,
                })
            elif ratio >= self._alert_threshold:
                alerts.append({
                    "type": "budget_warning",
                    "scope": "daily",
                    "budget": self._daily_budget,
                    "spent": daily_total,
                    "remaining": self._daily_budget - daily_total,
                })

        return alerts

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Track cost for this API call."""
        self._reset_daily_if_needed()
        cost = self._calculate_cost(data)

        session_id = context.session_id or "default"
        self._session_costs[session_id] += cost
        self._daily_cost += cost
        self._total_cost += cost

        alerts = self._check_budgets(cost, session_id)
        self._alerts.extend(alerts)

        for alert in alerts:
            self._logger.warning(
                "Cost alert: %s - %s scope, spent: $%.4f, budget: $%.4f",
                alert["type"],
                alert["scope"],
                alert["spent"],
                alert["budget"],
            )

        data["cost"] = {
            "this_call": round(cost, 6),
            "session_total": round(self._session_costs[session_id], 6),
            "daily_total": round(self._daily_cost, 6),
            "grand_total": round(self._total_cost, 6),
        }

        return HookResult.ok(
            data=data,
            cost=cost,
            alerts=alerts,
            budget_exceeded=any(a["type"] == "budget_exceeded" for a in alerts),
        )

    def get_budget_status(self, session_id: Optional[str] = None) -> Dict[str, Any]:
        """Get current budget status."""
        self._reset_daily_if_needed()
        status = {
            "daily_cost": round(self._daily_cost, 6),
            "daily_budget": self._daily_budget,
            "daily_remaining": (
                round(self._daily_budget - self._daily_cost, 6)
                if self._daily_budget
                else None
            ),
            "grand_total": round(self._total_cost, 6),
        }
        if session_id:
            session_cost = self._session_costs.get(session_id, 0)
            status["session_cost"] = round(session_cost, 6)
            status["session_budget"] = self._session_budget
            status["session_remaining"] = (
                round(self._session_budget - session_cost, 6)
                if self._session_budget
                else None
            )
        return status

    def reset_session_budget(self, session_id: str) -> None:
        """Reset budget tracking for a session."""
        self._session_costs.pop(session_id, None)


class ResponseLoggingHook(BaseHook[Dict[str, Any]]):
    """Logs response details for debugging and monitoring.

    Captures response metadata, content previews, and timing
    information.
    """

    def __init__(
        self,
        log_level: int = logging.INFO,
        include_content_preview: bool = True,
        content_preview_length: int = 200,
        include_usage: bool = True,
        include_timing: bool = True,
        priority: HookPriority = HookPriority.BACKGROUND,
    ) -> None:
        super().__init__(name="ResponseLogging", priority=priority)
        self._log_level = log_level
        self._include_content_preview = include_content_preview
        self._content_preview_length = content_preview_length
        self._include_usage = include_usage
        self._include_timing = include_timing
        self._response_log: List[Dict[str, Any]] = []
        self._max_log_size = 10000

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Log response details."""
        log_entry = {
            "hook_id": context.hook_id,
            "session_id": context.session_id,
            "agent_id": context.agent_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "model": data.get("model", "unknown"),
            "status": "success" if not data.get("error") else "error",
        }

        if self._include_content_preview:
            content = data.get("content", "")
            if isinstance(content, str):
                preview = content[: self._content_preview_length]
                if len(content) > self._content_preview_length:
                    preview += "..."
                log_entry["content_preview"] = preview

        if self._include_usage:
            log_entry["usage"] = data.get("usage", {})

        if self._include_timing:
            log_entry["latency_ms"] = data.get("latency_ms", 0)

        if data.get("error"):
            log_entry["error"] = str(data["error"])

        self._response_log.append(log_entry)
        if len(self._response_log) > self._max_log_size:
            self._response_log = self._response_log[-self._max_log_size // 2 :]

        self._logger.log(
            self._log_level,
            "API response: model=%s status=%s latency=%.1fms hook_id=%s",
            log_entry["model"],
            log_entry["status"],
            log_entry.get("latency_ms", 0),
            context.hook_id,
        )

        return HookResult.ok(data=data)

    @property
    def recent_responses(self) -> List[Dict[str, Any]]:
        """Get recent response log entries."""
        return list(self._response_log[-100:])
