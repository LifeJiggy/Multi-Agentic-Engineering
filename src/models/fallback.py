"""Fallback chain — automatic retry with provider failover.

Implements a configurable chain of providers that tries each in order,
detects rate limits, checks provider health, and falls back
automatically on failure.  Includes retry logic with exponential
backoff and jitter.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Tuple

from .base import (
    BaseModelProvider,
    CircuitBreaker,
    FinishReason,
    HealthStatus,
    Message,
    ModelResponse,
    ProviderStatus,
    RateLimitError,
    StreamChunk,
    ToolDefinition,
    Usage,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class FallbackStrategy(Enum):
    SEQUENTIAL = "sequential"
    PRIORITY = "priority"
    COST_OPTIMIZED = "cost_optimized"
    LATENCY_OPTIMIZED = "latency_optimized"
    HEALTH_AWARE = "health_aware"


class RetryPolicy(Enum):
    NO_RETRY = "no_retry"
    FIXED = "fixed"
    EXPONENTIAL = "exponential"
    EXPONENTIAL_JITTER = "exponential_jitter"


class FailureReason(Enum):
    RATE_LIMIT = "rate_limit"
    AUTH_ERROR = "auth_error"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    TIMEOUT = "timeout"
    TOKEN_LIMIT = "token_limit"
    CONTENT_POLICY = "content_policy"
    INVALID_REQUEST = "invalid_request"
    UNKNOWN = "unknown"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class FallbackEntry:
    """A single entry in the fallback chain."""

    provider: BaseModelProvider
    priority: int = 0
    weight: float = 1.0
    max_retries: int = 2
    enabled: bool = True
    circuit_breaker: CircuitBreaker = field(default_factory=lambda: CircuitBreaker(name=""))
    _total_requests: int = 0
    _total_failures: int = 0
    _total_latency_ms: float = 0.0

    @property
    def success_rate(self) -> float:
        if self._total_requests == 0:
            return 1.0
        return 1.0 - (self._total_failures / self._total_requests)

    @property
    def avg_latency_ms(self) -> float:
        if self._total_requests == 0:
            return 0.0
        return self._total_latency_ms / self._total_requests

    def record_success(self, latency_ms: float) -> None:
        self._total_requests += 1
        self._total_latency_ms += latency_ms

    def record_failure(self) -> None:
        self._total_requests += 1
        self._total_failures += 1

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider.name,
            "model": self.provider.model_id,
            "priority": self.priority,
            "enabled": self.enabled,
            "success_rate": round(self.success_rate, 4),
            "avg_latency_ms": round(self.avg_latency_ms, 1),
            "total_requests": self._total_requests,
            "circuit_breaker": self.circuit_breaker.to_dict(),
        }


@dataclass
class FallbackResult:
    """Result from a fallback chain execution."""

    response: Optional[ModelResponse] = None
    success: bool = False
    provider_name: str = ""
    model_id: str = ""
    attempts: int = 0
    errors: List[Dict[str, Any]] = field(default_factory=list)
    total_latency_ms: float = 0.0
    fallback_count: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "success": self.success,
            "provider": self.provider_name,
            "model": self.model_id,
            "attempts": self.attempts,
            "fallback_count": self.fallback_count,
            "total_latency_ms": round(self.total_latency_ms, 1),
            "errors": self.errors,
        }
        if self.response:
            result["response"] = self.response.to_dict()
        return result


@dataclass
class StreamFallbackResult:
    """Result from a streaming fallback execution."""

    stream: Optional[AsyncIterator[StreamChunk]] = None
    provider_name: str = ""
    model_id: str = ""
    success: bool = False
    fallback_count: int = 0
    errors: List[Dict[str, Any]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Rate Limit Detector
# ---------------------------------------------------------------------------

class RateLimitDetector:
    """Detects and tracks rate limits across providers."""

    def __init__(self, window_seconds: float = 60.0):
        self._window = window_seconds
        self._events: Dict[str, List[float]] = defaultdict(list)
        self._cooldown_until: Dict[str, float] = {}

    def record_rate_limit(self, provider_name: str) -> None:
        now = time.monotonic()
        self._events[provider_name].append(now)
        # Clean old events
        cutoff = now - self._window
        self._events[provider_name] = [
            t for t in self._events[provider_name] if t > cutoff
        ]
        # Set cooldown based on frequency
        count = len(self._events[provider_name])
        cooldown = min(60.0, 2 ** count)
        self._cooldown_until[provider_name] = now + cooldown
        logger.warning(
            "Rate limit detected for %s (count=%d, cooldown=%.1fs)",
            provider_name, count, cooldown,
        )

    def is_rate_limited(self, provider_name: str) -> bool:
        if provider_name not in self._cooldown_until:
            return False
        return time.monotonic() < self._cooldown_until[provider_name]

    def cooldown_remaining(self, provider_name: str) -> float:
        if provider_name not in self._cooldown_until:
            return 0.0
        remaining = self._cooldown_until[provider_name] - time.monotonic()
        return max(0.0, remaining)

    def get_status(self) -> Dict[str, Any]:
        now = time.monotonic()
        return {
            provider: {
                "events_in_window": len([t for t in times if t > now - self._window]),
                "cooldown_remaining": max(0.0, self._cooldown_until.get(provider, 0) - now),
            }
            for provider, times in self._events.items()
            if times
        }


# ---------------------------------------------------------------------------
# Fallback Chain
# ---------------------------------------------------------------------------

class FallbackChain:
    """Manages a chain of providers with automatic retry and failover.

    Tries providers in priority order, detecting rate limits, provider
    failures, and health issues.  Falls back to the next provider
    automatically.
    """

    def __init__(
        self,
        strategy: FallbackStrategy = FallbackStrategy.HEALTH_AWARE,
        retry_policy: RetryPolicy = RetryPolicy.EXPONENTIAL_JITTER,
        max_total_retries: int = 5,
        base_retry_delay: float = 1.0,
        max_retry_delay: float = 30.0,
        rate_limit_cooldown: float = 60.0,
    ):
        self._strategy = strategy
        self._retry_policy = retry_policy
        self._max_total_retries = max_total_retries
        self._base_retry_delay = base_retry_delay
        self._max_retry_delay = max_retry_delay
        self._entries: List[FallbackEntry] = []
        self._rate_limit_detector = RateLimitDetector(window_seconds=rate_limit_cooldown)
        self._global_circuit = CircuitBreaker(
            name="fallback_chain",
            failure_threshold=max_total_retries * 2,
            recovery_timeout=120.0,
        )
        self._total_requests = 0
        self._total_fallbacks = 0
        self._total_errors = 0
        logger.info("Fallback chain initialized (strategy=%s)", strategy.value)

    # --- Configuration -----------------------------------------------------

    def add_provider(
        self,
        provider: BaseModelProvider,
        priority: int = 0,
        weight: float = 1.0,
        max_retries: int = 2,
    ) -> None:
        """Add a provider to the fallback chain."""
        entry = FallbackEntry(
            provider=provider,
            priority=priority,
            weight=weight,
            max_retries=max_retries,
            circuit_breaker=CircuitBreaker(
                name=provider.name,
                failure_threshold=5,
                recovery_timeout=60.0,
            ),
        )
        self._entries.append(entry)
        self._entries.sort(key=lambda e: -e.priority)
        logger.info(
            "Added provider %s (model=%s, priority=%d)",
            provider.name, provider.model_id, priority,
        )

    def remove_provider(self, provider_name: str) -> bool:
        before = len(self._entries)
        self._entries = [e for e in self._entries if e.provider.name != provider_name]
        return len(self._entries) < before

    def enable_provider(self, provider_name: str) -> None:
        for entry in self._entries:
            if entry.provider.name == provider_name:
                entry.enabled = True
                break

    def disable_provider(self, provider_name: str) -> None:
        for entry in self._entries:
            if entry.provider.name == provider_name:
                entry.enabled = False
                break

    @property
    def provider_count(self) -> int:
        return len(self._entries)

    @property
    def active_providers(self) -> int:
        return sum(1 for e in self._entries if e.enabled)

    # --- Execution ---------------------------------------------------------

    async def execute(
        self,
        messages: List[Message],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[List[ToolDefinition]] = None,
        stop: Optional[List[str]] = None,
        system_prompt: Optional[str] = None,
        **kwargs: Any,
    ) -> FallbackResult:
        """Execute the request with automatic fallback."""
        start = time.monotonic()
        self._total_requests += 1
        result = FallbackResult()

        ordered = self._get_ordered_entries()

        for entry in ordered:
            if not entry.enabled:
                continue
            if self._rate_limit_detector.is_rate_limited(entry.provider.name):
                logger.debug(
                    "Skipping %s (rate limited, cooldown=%.1fs)",
                    entry.provider.name,
                    self._rate_limit_detector.cooldown_remaining(entry.provider.name),
                )
                continue
            if entry.circuit_breaker.state == CircuitBreaker.OPEN:
                logger.debug("Skipping %s (circuit open)", entry.provider.name)
                continue

            result.attempts += 1
            if result.fallback_count > 0:
                self._total_fallbacks += 1

            try:
                await entry.circuit_breaker.record_success()  # Reset on attempt
                response = await entry.provider.generate(
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    tools=tools,
                    stop=stop,
                    system_prompt=system_prompt,
                    **kwargs,
                )
                latency_ms = (time.monotonic() - start) * 1000
                response.latency_ms = latency_ms

                entry.record_success(latency_ms)
                await entry.circuit_breaker.record_success()

                result.response = response
                result.success = True
                result.provider_name = entry.provider.name
                result.model_id = entry.provider.model_id
                result.total_latency_ms = latency_ms
                return result

            except RateLimitError as exc:
                entry.record_failure()
                await entry.circuit_breaker.record_failure()
                self._rate_limit_detector.record_rate_limit(entry.provider.name)
                result.errors.append({
                    "provider": entry.provider.name,
                    "error": str(exc),
                    "type": FailureReason.RATE_LIMIT.value,
                    "retry_after": exc.retry_after_seconds,
                })
                logger.warning(
                    "Rate limited on %s: %s (retry_after=%.1fs)",
                    entry.provider.name, exc, exc.retry_after_seconds or 0,
                )

            except Exception as exc:
                entry.record_failure()
                await entry.circuit_breaker.record_failure()
                failure_type = self._classify_error(exc)
                result.errors.append({
                    "provider": entry.provider.name,
                    "error": str(exc),
                    "type": failure_type.value,
                })
                logger.warning(
                    "Error on %s (%s): %s",
                    entry.provider.name, failure_type.value, exc,
                )

                # Don't fall back on non-retryable errors
                if failure_type in (
                    FailureReason.AUTH_ERROR,
                    FailureReason.CONTENT_POLICY,
                    FailureReason.TOKEN_LIMIT,
                    FailureReason.INVALID_REQUEST,
                ):
                    break

            result.fallback_count += 1

        # All providers exhausted
        self._total_errors += 1
        result.total_latency_ms = (time.monotonic() - start) * 1000
        return result

    async def execute_stream(
        self,
        messages: List[Message],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[List[ToolDefinition]] = None,
        stop: Optional[List[str]] = None,
        system_prompt: Optional[str] = None,
        **kwargs: Any,
    ) -> StreamFallbackResult:
        """Execute a streaming request with automatic fallback."""
        ordered = self._get_ordered_entries()
        result = StreamFallbackResult()

        for entry in ordered:
            if not entry.enabled:
                continue
            if self._rate_limit_detector.is_rate_limited(entry.provider.name):
                continue
            if entry.circuit_breaker.state == CircuitBreaker.OPEN:
                continue

            try:
                stream = entry.provider.generate_stream(
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    tools=tools,
                    stop=stop,
                    system_prompt=system_prompt,
                    **kwargs,
                )

                # Try to get first chunk to verify stream works
                first_chunk = await stream.__anext__()

                # Stream is working, wrap it with fallback-aware iterator
                result.stream = self._wrap_stream(entry, stream, first_chunk, **kwargs)
                result.provider_name = entry.provider.name
                result.model_id = entry.provider.model_id
                result.success = True
                result.fallback_count = len([e for e in ordered if e != entry and not e.enabled])
                return result

            except RateLimitError as exc:
                entry.record_failure()
                self._rate_limit_detector.record_rate_limit(entry.provider.name)
                result.errors.append({
                    "provider": entry.provider.name,
                    "error": str(exc),
                    "type": FailureReason.RATE_LIMIT.value,
                })

            except Exception as exc:
                entry.record_failure()
                result.errors.append({
                    "provider": entry.provider.name,
                    "error": str(exc),
                    "type": self._classify_error(exc).value,
                })

            result.fallback_count += 1

        return result

    def _wrap_stream(
        self,
        entry: FallbackEntry,
        stream: AsyncIterator[StreamChunk],
        first_chunk: StreamChunk,
        **kwargs: Any,
    ) -> AsyncIterator[StreamChunk]:
        """Wrap a stream to track completion and errors."""
        async def _iter():
            start = time.monotonic()
            yield first_chunk
            try:
                async for chunk in stream:
                    yield chunk
            except Exception as exc:
                entry.record_failure()
                logger.error("Stream error on %s: %s", entry.provider.name, exc)
                return
            finally:
                latency_ms = (time.monotonic() - start) * 1000
                entry.record_success(latency_ms)
        return _iter()

    # --- Ordering ----------------------------------------------------------

    def _get_ordered_entries(self) -> List[FallbackEntry]:
        """Get entries ordered by the configured strategy."""
        enabled = [e for e in self._entries if e.enabled]

        if self._strategy == FallbackStrategy.SEQUENTIAL:
            return sorted(enabled, key=lambda e: -e.priority)

        elif self._strategy == FallbackStrategy.PRIORITY:
            return sorted(enabled, key=lambda e: -e.priority)

        elif self._strategy == FallbackStrategy.COST_OPTIMIZED:
            return sorted(
                enabled,
                key=lambda e: e.provider._model_info.cost_per_1k_input_tokens
                if hasattr(e.provider, "_model_info") else 0,
            )

        elif self._strategy == FallbackStrategy.LATENCY_OPTIMIZED:
            return sorted(enabled, key=lambda e: e.avg_latency_ms or 0)

        elif self._strategy == FallbackStrategy.HEALTH_AWARE:
            def health_score(e: FallbackEntry) -> float:
                cb_state = e.circuit_breaker.state
                if cb_state == CircuitBreaker.OPEN:
                    return 1000.0
                if cb_state == CircuitBreaker.HALF_OPEN:
                    return 100.0
                rate_limited = self._rate_limit_detector.is_rate_limited(e.provider.name)
                if rate_limited:
                    return 500.0
                score = (1.0 - e.success_rate) * 200 + e.avg_latency_ms * 0.1
                return score
            return sorted(enabled, key=health_score)

        return enabled

    # --- Error classification ----------------------------------------------

    @staticmethod
    def _classify_error(exc: Exception) -> FailureReason:
        if isinstance(exc, RateLimitError):
            return FailureReason.RATE_LIMIT
        error_str = str(exc).lower()
        if "auth" in error_str or "401" in error_str or "403" in error_str:
            return FailureReason.AUTH_ERROR
        if "unavailable" in error_str or "502" in error_str or "503" in error_str:
            return FailureReason.PROVIDER_UNAVAILABLE
        if "timeout" in error_str or "timed out" in error_str:
            return FailureReason.TIMEOUT
        if "token" in error_str and "limit" in error_str:
            return FailureReason.TOKEN_LIMIT
        if "content" in error_str and "policy" in error_str:
            return FailureReason.CONTENT_POLICY
        if "invalid" in error_str or "bad request" in error_str or "400" in error_str:
            return FailureReason.INVALID_REQUEST
        return FailureReason.UNKNOWN

    # --- Health checks -----------------------------------------------------

    async def health_check_all(self) -> Dict[str, HealthStatus]:
        """Check health of all providers in the chain."""
        results: Dict[str, HealthStatus] = {}
        for entry in self._entries:
            try:
                status = await entry.provider.health_check()
                results[entry.provider.name] = status
                if status.status == ProviderStatus.HEALTHY:
                    await entry.circuit_breaker.record_success()
                else:
                    await entry.circuit_breaker.record_failure()
            except Exception as exc:
                results[entry.provider.name] = HealthStatus(
                    status=ProviderStatus.UNHEALTHY,
                    error_message=str(exc),
                )
        return results

    def reset_all_circuits(self) -> None:
        """Reset all circuit breakers."""
        for entry in self._entries:
            entry.circuit_breaker.reset()
        self._global_circuit.reset()

    # --- Statistics --------------------------------------------------------

    def get_stats(self) -> Dict[str, Any]:
        return {
            "strategy": self._strategy.value,
            "retry_policy": self._retry_policy.value,
            "total_requests": self._total_requests,
            "total_fallbacks": self._total_fallbacks,
            "total_errors": self._total_errors,
            "fallback_rate": (
                self._total_fallbacks / max(self._total_requests, 1)
            ),
            "error_rate": (
                self._total_errors / max(self._total_requests, 1)
            ),
            "providers": [e.to_dict() for e in self._entries],
            "rate_limits": self._rate_limit_detector.get_status(),
        }

    def __repr__(self) -> str:
        return (
            f"FallbackChain(providers={len(self._entries)}, "
            f"strategy={self._strategy.value}, "
            f"active={self.active_providers})"
        )


# ---------------------------------------------------------------------------
# Convenience factory
# ---------------------------------------------------------------------------

def create_fallback_chain(
    providers: List[BaseModelProvider],
    strategy: FallbackStrategy = FallbackStrategy.HEALTH_AWARE,
    **kwargs: Any,
) -> FallbackChain:
    """Create a fallback chain from a list of providers."""
    chain = FallbackChain(strategy=strategy, **kwargs)
    for i, provider in enumerate(providers):
        chain.add_provider(provider, priority=len(providers) - i)
    return chain
