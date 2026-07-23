"""
Model Manager - Provider lifecycle orchestration, health monitoring, usage tracking, cost aggregation.

This module provides the central orchestration layer for managing multiple LLM providers,
including health checks, cost tracking, request routing, and provider lifecycle management.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Union

logger = logging.getLogger(__name__)


class ProviderState(Enum):
    """Provider operational state."""

    INITIALIZING = "initializing"
    READY = "ready"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    DISABLED = "disabled"


@dataclass
class HealthStatus:
    """Health check result for a provider."""

    provider: str
    healthy: bool
    latency_ms: float
    timestamp: float
    error: Optional[str] = None
    state: ProviderState = ProviderState.READY

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "healthy": self.healthy,
            "latency_ms": self.latency_ms,
            "timestamp": self.timestamp,
            "error": self.error,
            "state": self.state.value,
        }


@dataclass
class CostRecord:
    """Record of token usage and cost for a single request."""

    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_usd: float
    timestamp: float
    request_id: Optional[str] = None


@dataclass
class UsageStats:
    """Aggregated usage statistics for a provider."""

    total_requests: int = 0
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    avg_latency_ms: float = 0.0
    error_count: int = 0
    success_count: int = 0
    last_request_time: Optional[float] = None

    @property
    def success_rate(self) -> float:
        total = self.success_count + self.error_count
        return self.success_count / total if total > 0 else 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_requests": self.total_requests,
            "total_tokens": self.total_tokens,
            "total_cost_usd": round(self.total_cost_usd, 6),
            "avg_latency_ms": round(self.avg_latency_ms, 2),
            "error_count": self.error_count,
            "success_count": self.success_count,
            "success_rate": round(self.success_rate, 4),
            "last_request_time": self.last_request_time,
        }


@dataclass
class ProviderConfig:
    """Configuration for a single provider."""

    name: str
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    default_model: Optional[str] = None
    timeout: float = 30.0
    max_retries: int = 3
    rate_limit_rpm: int = 60
    rate_limit_tpm: int = 100000
    daily_cost_limit: float = 100.0
    enabled: bool = True
    priority: int = 0
    weight: float = 1.0
    models: Dict[str, Dict[str, Any]] = field(default_factory=dict)


class CostTracker:
    """Track token usage and costs across providers."""

    def __init__(self, daily_limit: float = 1000.0, monthly_limit: float = 20000.0):
        self.daily_limit = daily_limit
        self.monthly_limit = monthly_limit
        self.records: List[CostRecord] = []
        self._daily_totals: Dict[str, float] = defaultdict(float)
        self._monthly_totals: Dict[str, float] = defaultdict(float)
        self._provider_totals: Dict[str, float] = defaultdict(float)
        logger.info(
            "CostTracker initialized: daily_limit=%.2f, monthly_limit=%.2f",
            daily_limit,
            monthly_limit,
        )

    def record(self, cost_record: CostRecord) -> None:
        self.records.append(cost_record)
        self._daily_totals[cost_record.provider] += cost_record.cost_usd
        self._monthly_totals[cost_record.provider] += cost_record.cost_usd
        self._provider_totals[cost_record.provider] += cost_record.cost_usd
        logger.debug(
            "Cost recorded: provider=%s, cost=%.6f, tokens=%d",
            cost_record.provider,
            cost_record.cost_usd,
            cost_record.total_tokens,
        )

    def get_provider_cost(self, provider: str) -> float:
        return self._provider_totals.get(provider, 0.0)

    def get_daily_cost(self, provider: Optional[str] = None) -> float:
        if provider:
            return self._daily_totals.get(provider, 0.0)
        return sum(self._daily_totals.values())

    def get_monthly_cost(self, provider: Optional[str] = None) -> float:
        if provider:
            return self._monthly_totals.get(provider, 0.0)
        return sum(self._monthly_totals.values())

    def check_daily_limit(self, provider: Optional[str] = None) -> bool:
        current = self.get_daily_cost(provider)
        limit = self.daily_limit
        return current < limit

    def check_monthly_limit(self, provider: Optional[str] = None) -> bool:
        current = self.get_monthly_cost(provider)
        limit = self.monthly_limit
        return current < limit

    def reset_daily(self) -> None:
        self._daily_totals.clear()
        logger.info("Daily cost totals reset")

    def reset_monthly(self) -> None:
        self._monthly_totals.clear()
        logger.info("Monthly cost totals reset")

    def reset_all(self) -> None:
        self.records.clear()
        self._daily_totals.clear()
        self._monthly_totals.clear()
        self._provider_totals.clear()
        logger.info("All cost records reset")

    def get_summary(self) -> Dict[str, Any]:
        return {
            "daily_total": round(self.get_daily_cost(), 6),
            "monthly_total": round(self.get_monthly_cost(), 6),
            "daily_limit": self.daily_limit,
            "monthly_limit": self.monthly_limit,
            "by_provider": {
                p: round(c, 6) for p, c in self._provider_totals.items()
            },
            "total_records": len(self.records),
        }


class HealthMonitor:
    """Monitor provider health with periodic checks."""

    def __init__(self, check_interval: float = 60.0, timeout: float = 10.0):
        self.check_interval = check_interval
        self.timeout = timeout
        self._checks: Dict[str, Callable] = {}
        self._history: Dict[str, List[HealthStatus]] = defaultdict(list)
        self._current_status: Dict[str, HealthStatus] = {}
        self._last_check: Dict[str, float] = {}
        logger.info(
            "HealthMonitor initialized: interval=%.1fs, timeout=%.1fs",
            check_interval,
            timeout,
        )

    def register(self, provider: str, check_fn: Callable) -> None:
        self._checks[provider] = check_fn
        logger.info("Health check registered for provider: %s", provider)

    def unregister(self, provider: str) -> None:
        self._checks.pop(provider, None)
        self._current_status.pop(provider, None)
        self._history.pop(provider, None)
        logger.info("Health check unregistered for provider: %s", provider)

    async def check_provider(self, provider: str) -> HealthStatus:
        check_fn = self._checks.get(provider)
        if not check_fn:
            return HealthStatus(
                provider=provider,
                healthy=False,
                latency_ms=0,
                timestamp=time.time(),
                error="No health check registered",
                state=ProviderState.DISABLED,
            )

        start_time = time.time()
        try:
            result = await asyncio.wait_for(
                check_fn(), timeout=self.timeout
            )
            latency_ms = (time.time() - start_time) * 1000

            status = HealthStatus(
                provider=provider,
                healthy=True,
                latency_ms=latency_ms,
                timestamp=time.time(),
                state=ProviderState.READY,
            )
            self._current_status[provider] = status
            self._history[provider].append(status)
            self._last_check[provider] = time.time()
            logger.debug(
                "Health check passed: provider=%s, latency=%.1fms",
                provider,
                latency_ms,
            )
            return status

        except asyncio.TimeoutError:
            latency_ms = (time.time() - start_time) * 1000
            status = HealthStatus(
                provider=provider,
                healthy=False,
                latency_ms=latency_ms,
                timestamp=time.time(),
                error="Health check timed out",
                state=ProviderState.UNHEALTHY,
            )
            self._current_status[provider] = status
            self._history[provider].append(status)
            logger.warning("Health check timed out: provider=%s", provider)
            return status

        except Exception as e:
            latency_ms = (time.time() - start_time) * 1000
            status = HealthStatus(
                provider=provider,
                healthy=False,
                latency_ms=latency_ms,
                timestamp=time.time(),
                error=str(e),
                state=ProviderState.UNHEALTHY,
            )
            self._current_status[provider] = status
            self._history[provider].append(status)
            logger.error(
                "Health check failed: provider=%s, error=%s", provider, str(e)
            )
            return status

    async def check_all(self) -> Dict[str, HealthStatus]:
        results = {}
        for provider in self._checks:
            results[provider] = await self.check_provider(provider)
        return results

    def get_status(self, provider: str) -> Optional[HealthStatus]:
        return self._current_status.get(provider)

    def get_history(
        self, provider: str, limit: int = 100
    ) -> List[HealthStatus]:
        history = self._history.get(provider, [])
        return history[-limit:]

    def get_healthy_providers(self) -> List[str]:
        return [
            p
            for p, s in self._current_status.items()
            if s.healthy
        ]

    def get_unhealthy_providers(self) -> List[str]:
        return [
            p
            for p, s in self._current_status.items()
            if not s.healthy
        ]

    def should_check(self, provider: str) -> bool:
        last = self._last_check.get(provider, 0)
        return (time.time() - last) >= self.check_interval

    def get_success_rate(self, provider: str, window: int = 50) -> float:
        history = self._history.get(provider, [])
        if not history:
            return 0.0
        recent = history[-window:]
        successes = sum(1 for h in recent if h.healthy)
        return successes / len(recent)


class RateLimiter:
    """Token bucket rate limiter for provider requests."""

    def __init__(self, capacity: int, refill_rate: float):
        self.capacity = capacity
        self.refill_rate = refill_rate
        self.tokens = float(capacity)
        self.last_refill = time.time()
        self._lock = asyncio.Lock()

    async def acquire(self, tokens: int = 1) -> bool:
        async with self._lock:
            self._refill()
            if self.tokens >= tokens:
                self.tokens -= tokens
                return True
            return False

    async def wait_and_acquire(
        self, tokens: int = 1, timeout: float = 30.0
    ) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if await self.acquire(tokens):
                return True
            await asyncio.sleep(0.1)
        return False

    def _refill(self) -> None:
        now = time.time()
        elapsed = now - self.last_refill
        self.tokens = min(
            self.capacity, self.tokens + elapsed * self.refill_rate
        )
        self.last_refill = now

    def get_wait_time(self, tokens: int = 1) -> float:
        self._refill()
        if self.tokens >= tokens:
            return 0.0
        needed = tokens - self.tokens
        return needed / self.refill_rate


class ModelManager:
    """
    Central orchestrator for LLM provider management.

    Manages provider lifecycle, health monitoring, cost tracking,
    usage statistics, and request routing with fallback support.
    """

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        auto_discover: bool = True,
        enable_health_monitoring: bool = True,
        enable_cost_tracking: bool = True,
    ):
        self.config = config or {}
        self.auto_discover = auto_discover
        self._providers: Dict[str, Any] = {}
        self._provider_configs: Dict[str, ProviderConfig] = {}
        self._provider_states: Dict[str, ProviderState] = {}
        self._rate_limiters: Dict[str, RateLimiter] = {}

        self.health_monitor = HealthMonitor(
            check_interval=self.config.get("health_check_interval", 60.0),
            timeout=self.config.get("health_check_timeout", 10.0),
        )

        self.cost_tracker = (
            CostTracker(
                daily_limit=self.config.get("cost_limits", {}).get("daily", 1000.0),
                monthly_limit=self.config.get("cost_limits", {}).get("monthly", 20000.0),
            )
            if enable_cost_tracking
            else None
        )

        self._usage_stats: Dict[str, UsageStats] = defaultdict(UsageStats)
        self._request_count = 0
        self._fallback_chain: List[str] = self.config.get("fallback_chain", [])
        self._default_provider: Optional[str] = self.config.get("default_provider")

        if auto_discover:
            self._discover_providers()

        logger.info(
            "ModelManager initialized: providers=%d, health_monitoring=%s, cost_tracking=%s",
            len(self._providers),
            enable_health_monitoring,
            enable_cost_tracking,
        )

    def _discover_providers(self) -> None:
        try:
            from src.models import (
                OpenAIProvider,
                AnthropicProvider,
                GeminiProvider,
                CohereProvider,
                MistralProvider,
                OllamaProvider,
                TogetherProvider,
                GrokProvider,
                DeepSeekProvider,
                QwenProvider,
                LlamaProvider,
            )

            provider_classes = {
                "openai": OpenAIProvider,
                "anthropic": AnthropicProvider,
                "gemini": GeminiProvider,
                "cohere": CohereProvider,
                "mistral": MistralProvider,
                "ollama": OllamaProvider,
                "together": TogetherProvider,
                "grok": GrokProvider,
                "deepseek": DeepSeekProvider,
                "qwen": QwenProvider,
                "llama": LlamaProvider,
            }

            for name, cls in provider_classes.items():
                provider_config = self.config.get("providers", {}).get(name, {})
                if provider_config.get("enabled", True):
                    try:
                        provider = cls(config=provider_config)
                        self.register_provider(name, provider, provider_config)
                    except Exception as e:
                        logger.warning(
                            "Failed to initialize provider %s: %s", name, str(e)
                        )

        except ImportError as e:
            logger.warning("Could not auto-discover providers: %s", str(e))

    def register_provider(
        self,
        name: str,
        provider: Any,
        config: Optional[Dict[str, Any]] = None,
    ) -> None:
        self._providers[name] = provider
        provider_config = ProviderConfig(name=name, **(config or {}))
        self._provider_configs[name] = provider_config
        self._provider_states[name] = ProviderState.INITIALIZING
        self._rate_limiters[name] = RateLimiter(
            capacity=provider_config.rate_limit_rpm,
            refill_rate=provider_config.rate_limit_rpm / 60.0,
        )

        if provider_config.api_key:
            self.health_monitor.register(
                name, lambda p=provider: p.health_check()
            )

        self._provider_states[name] = ProviderState.READY
        logger.info("Provider registered: %s (models=%d)", name, len(provider_config.models))

    def unregister_provider(self, name: str) -> None:
        self._providers.pop(name, None)
        self._provider_configs.pop(name, None)
        self._provider_states.pop(name, None)
        self._rate_limiters.pop(name, None)
        self.health_monitor.unregister(name)
        logger.info("Provider unregistered: %s", name)

    def get_provider(self, name: str) -> Any:
        provider = self._providers.get(name)
        if not provider:
            raise ValueError(f"Provider not found: {name}")
        return provider

    def list_providers(self) -> List[str]:
        return list(self._providers.keys())

    def get_available_providers(self) -> List[str]:
        return [
            name
            for name, state in self._provider_states.items()
            if state == ProviderState.READY
        ]

    def get_provider_status(self) -> Dict[str, Dict[str, Any]]:
        status = {}
        for name in self._providers:
            health = self.health_monitor.get_status(name)
            usage = self._usage_stats[name]
            status[name] = {
                "state": self._provider_states.get(name, ProviderState.DISABLED).value,
                "healthy": health.healthy if health else None,
                "latency_ms": health.latency_ms if health else None,
                "usage": usage.to_dict(),
                "models": list(self._provider_configs.get(name, ProviderConfig(name="")).models.keys()),
            }
        return status

    async def health_check_all(self) -> Dict[str, HealthStatus]:
        return await self.health_monitor.check_all()

    def record_request(
        self,
        provider: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: float,
        cost_usd: float,
        success: bool = True,
    ) -> None:
        usage = self._usage_stats[provider]
        usage.total_requests += 1
        usage.total_tokens += prompt_tokens + completion_tokens
        usage.total_cost_usd += cost_usd
        usage.last_request_time = time.time()

        if success:
            usage.success_count += 1
            n = usage.success_count
            usage.avg_latency_ms = (
                (usage.avg_latency_ms * (n - 1) + latency_ms) / n
            )
        else:
            usage.error_count += 1

        if self.cost_tracker:
            self.cost_tracker.record(
                CostRecord(
                    provider=provider,
                    model=model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=prompt_tokens + completion_tokens,
                    cost_usd=cost_usd,
                    timestamp=time.time(),
                )
            )

        self._request_count += 1
        logger.debug(
            "Request recorded: provider=%s, model=%s, tokens=%d, latency=%.1fms, cost=%.6f",
            provider,
            model,
            prompt_tokens + completion_tokens,
            latency_ms,
            cost_usd,
        )

    def can_make_request(self, provider: str) -> bool:
        config = self._provider_configs.get(provider)
        if not config or not config.enabled:
            return False

        if self._provider_states.get(provider) != ProviderState.READY:
            return False

        if self.cost_tracker and not self.cost_tracker.check_daily_limit(provider):
            logger.warning("Daily cost limit reached for provider: %s", provider)
            return False

        return True

    async def acquire_rate_limit(self, provider: str) -> bool:
        limiter = self._rate_limiters.get(provider)
        if not limiter:
            return True
        return await limiter.acquire()

    def get_fallback_chain(self, primary: str) -> List[str]:
        chain = []
        if primary in self._fallback_chain:
            idx = self._fallback_chain.index(primary)
            chain = self._fallback_chain[idx + 1:]
        else:
            chain = [
                p
                for p in self._fallback_chain
                if p != primary
            ]
        return [p for p in chain if self._provider_states.get(p) == ProviderState.READY]

    def disable_provider(self, name: str, reason: str = "Manual disable") -> None:
        if name in self._provider_states:
            self._provider_states[name] = ProviderState.DISABLED
            logger.warning("Provider disabled: %s (reason: %s)", name, reason)

    def enable_provider(self, name: str) -> None:
        if name in self._provider_configs:
            self._provider_states[name] = ProviderState.READY
            logger.info("Provider enabled: %s", name)

    def get_usage_stats(self) -> Dict[str, Dict[str, Any]]:
        return {name: stats.to_dict() for name, stats in self._usage_stats.items()}

    def get_total_cost(self) -> float:
        return sum(stats.total_cost_usd for stats in self._usage_stats.values())

    def get_total_requests(self) -> int:
        return self._request_count

    def reset_stats(self) -> None:
        self._usage_stats.clear()
        self._request_count = 0
        if self.cost_tracker:
            self.cost_tracker.reset_all()
        logger.info("All statistics reset")

    def set_fallback_chain(self, chain: List[str]) -> None:
        self._fallback_chain = chain
        logger.info("Fallback chain updated: %s", chain)

    def set_default_provider(self, provider: str) -> None:
        self._default_provider = provider
        logger.info("Default provider set to: %s", provider)

    def get_default_provider(self) -> Optional[str]:
        return self._default_provider

    def to_dict(self) -> Dict[str, Any]:
        return {
            "providers": self.list_providers(),
            "available": self.get_available_providers(),
            "default_provider": self._default_provider,
            "fallback_chain": self._fallback_chain,
            "usage_stats": self.get_usage_stats(),
            "total_cost": self.get_total_cost(),
            "total_requests": self._request_count,
            "cost_summary": self.cost_tracker.get_summary() if self.cost_tracker else None,
        }
