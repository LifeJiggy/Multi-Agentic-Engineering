"""Model registry — capability metadata, discovery, and health status.

Central catalog of all models across providers with metadata (context
windows, pricing, capabilities), runtime health tracking, and model
discovery helpers.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Type

from .base import (
    BaseModelProvider,
    CircuitBreaker,
    HealthStatus,
    ModelInfo,
    ModelResponse,
    ProviderStatus,
    Usage,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class Capability(Enum):
    TEXT_GENERATION = "text_generation"
    VISION = "vision"
    TOOL_USE = "tool_use"
    STREAMING = "streaming"
    EMBEDDINGS = "embeddings"
    CODE = "code"
    REASONING = "reasoning"
    MULTILINGUAL = "multilingual"
    LONG_CONTEXT = "long_context"
    FAST_INFERENCE = "fast_inference"


class ModelTier(Enum):
    FLAGSHIP = "flagship"
    BALANCED = "balanced"
    FAST = "fast"
    CHEAP = "cheap"
    SPECIALIZED = "specialized"


class HealthState(Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


# ---------------------------------------------------------------------------
# Extended model metadata
# ---------------------------------------------------------------------------

@dataclass
class ModelPricing:
    """Per-token pricing for a model."""

    input_per_1k: float = 0.0
    output_per_1k: float = 0.0
    cached_input_per_1k: float = 0.0
    embedding_per_1k: float = 0.0
    currency: str = "USD"

    def input_cost(self, tokens: int) -> float:
        return tokens / 1000 * self.input_per_1k

    def output_cost(self, tokens: int) -> float:
        return tokens / 1000 * self.output_per_1k

    def total_cost(self, usage: Usage) -> float:
        regular_input = usage.prompt_tokens - usage.cached_tokens
        return (
            regular_input / 1000 * self.input_per_1k
            + usage.completion_tokens / 1000 * self.output_per_1k
            + usage.cached_tokens / 1000 * self.cached_input_per_1k
        )

    def to_dict(self) -> Dict[str, float]:
        return {
            "input_per_1k": self.input_per_1k,
            "output_per_1k": self.output_per_1k,
            "cached_input_per_1k": self.cached_input_per_1k,
            "embedding_per_1k": self.embedding_per_1k,
        }


@dataclass
class ModelConstraints:
    """Hard constraints for a model."""

    max_context_window: int = 128_000
    max_output_tokens: int = 4_096
    max_requests_per_minute: int = 60
    max_tokens_per_minute: int = 100_000
    supports_system_prompt: bool = True
    supports_multi_modal: bool = False
    supports_batch: bool = False


@dataclass
class ModelHealth:
    """Runtime health tracking for a model."""

    state: HealthState = HealthState.UNKNOWN
    last_check: Optional[datetime] = None
    last_success: Optional[datetime] = None
    last_failure: Optional[datetime] = None
    consecutive_failures: int = 0
    total_requests: int = 0
    total_errors: int = 0
    avg_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    error_rate: float = 0.0
    _latencies: List[float] = field(default_factory=list)

    def record_success(self, latency_ms: float) -> None:
        now = datetime.now(timezone.utc)
        self.last_success = now
        self.last_check = now
        self.consecutive_failures = 0
        self.total_requests += 1
        self._latencies.append(latency_ms)
        if len(self._latencies) > 1000:
            self._latencies = self._latencies[-500:]
        self.avg_latency_ms = sum(self._latencies) / len(self._latencies)
        sorted_lat = sorted(self._latencies)
        p95_idx = int(len(sorted_lat) * 0.95)
        self.p95_latency_ms = sorted_lat[min(p95_idx, len(sorted_lat) - 1)]
        self.error_rate = self.total_errors / max(self.total_requests, 1)
        self.state = HealthState.HEALTHY

    def record_failure(self) -> None:
        now = datetime.now(timezone.utc)
        self.last_failure = now
        self.last_check = now
        self.consecutive_failures += 1
        self.total_requests += 1
        self.total_errors += 1
        self.error_rate = self.total_errors / max(self.total_requests, 1)
        if self.consecutive_failures >= 5:
            self.state = HealthState.UNHEALTHY
        elif self.consecutive_failures >= 2:
            self.state = HealthState.DEGRADED

    def to_dict(self) -> Dict[str, Any]:
        return {
            "state": self.state.value,
            "last_check": self.last_check.isoformat() if self.last_check else None,
            "consecutive_failures": self.consecutive_failures,
            "total_requests": self.total_requests,
            "total_errors": self.total_errors,
            "avg_latency_ms": round(self.avg_latency_ms, 1),
            "p95_latency_ms": round(self.p95_latency_ms, 1),
            "error_rate": round(self.error_rate, 4),
        }


@dataclass
class RegisteredModel:
    """A fully-described model entry in the registry."""

    info: ModelInfo
    pricing: ModelPricing = field(default_factory=ModelPricing)
    constraints: ModelConstraints = field(default_factory=ModelConstraints)
    health: ModelHealth = field(default_factory=ModelHealth)
    tags: List[str] = field(default_factory=list)
    aliases: List[str] = field(default_factory=list)
    priority: int = 0  # Higher = preferred
    enabled: bool = True

    @property
    def model_id(self) -> str:
        return self.info.model_id

    @property
    def provider(self) -> str:
        return self.info.provider

    @property
    def display_name(self) -> str:
        return self.info.display_name

    def has_capability(self, cap: Capability) -> bool:
        cap_map = {
            Capability.TEXT_GENERATION: True,
            Capability.VISION: self.info.supports_vision,
            Capability.TOOL_USE: self.info.supports_tool_use,
            Capability.STREAMING: self.info.supports_streaming,
            Capability.EMBEDDINGS: self.info.supports_embeddings,
            Capability.CODE: "code" in self.tags,
            Capability.REASONING: "reasoning" in self.tags,
            Capability.MULTILINGUAL: "multilingual" in self.tags,
            Capability.LONG_CONTEXT: self.constraints.max_context_window >= 256_000,
            Capability.FAST_INFERENCE: "fast" in self.tags,
        }
        return cap_map.get(cap, False)

    def estimate_cost(self, usage: Usage) -> float:
        return self.pricing.total_cost(usage)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "provider": self.provider,
            "display_name": self.display_name,
            "context_window": self.constraints.max_context_window,
            "max_output_tokens": self.constraints.max_output_tokens,
            "pricing": self.pricing.to_dict(),
            "health": self.health.to_dict(),
            "tags": self.tags,
            "aliases": self.aliases,
            "enabled": self.enabled,
            "priority": self.priority,
        }


# ---------------------------------------------------------------------------
# Model Registry
# ---------------------------------------------------------------------------

class ModelRegistry:
    """Central registry for all known models with metadata, health tracking,
    and discovery capabilities.
    """

    def __init__(self) -> None:
        self._models: Dict[str, RegisteredModel] = {}
        self._providers: Dict[str, BaseModelProvider] = {}
        self._provider_classes: Dict[str, Type[BaseModelProvider]] = {}
        self._aliases: Dict[str, str] = {}  # alias -> model_id
        self._capability_index: Dict[Capability, List[str]] = defaultdict(list)
        self._provider_index: Dict[str, List[str]] = defaultdict(list)
        self._tier_index: Dict[ModelTier, List[str]] = defaultdict(list)
        self._health_check_interval: float = 300.0
        self._health_check_task: Optional[asyncio.Task[None]] = None
        logger.info("Model registry initialized")

    # --- Registration ------------------------------------------------------

    def register(
        self,
        model_id: str,
        info: Optional[ModelInfo] = None,
        pricing: Optional[ModelPricing] = None,
        constraints: Optional[ModelConstraints] = None,
        tags: Optional[List[str]] = None,
        aliases: Optional[List[str]] = None,
        priority: int = 0,
    ) -> RegisteredModel:
        """Register a model in the registry."""
        if info is None:
            info = ModelInfo(
                model_id=model_id,
                display_name=model_id,
                provider="unknown",
            )

        model = RegisteredModel(
            info=info,
            pricing=pricing or ModelPricing(
                input_per_1k=info.cost_per_1k_input_tokens,
                output_per_1k=info.cost_per_1k_output_tokens,
            ),
            constraints=constraints or ModelConstraints(
                max_context_window=info.context_window,
                max_output_tokens=info.max_output_tokens,
                supports_multi_modal=info.supports_vision,
            ),
            tags=tags or info.tags,
            aliases=aliases or [],
            priority=priority,
        )

        self._models[model_id] = model
        self._provider_index[info.provider].append(model_id)

        # Build alias index
        for alias in model.aliases:
            self._aliases[alias] = model_id

        # Build capability index
        for cap in Capability:
            if model.has_capability(cap):
                self._capability_index[cap].append(model_id)

        logger.debug("Registered model: %s (%s)", model_id, info.provider)
        return model

    def register_provider_class(
        self,
        provider_name: str,
        provider_class: Type[BaseModelProvider],
    ) -> None:
        """Register a provider class for lazy instantiation."""
        self._provider_classes[provider_name] = provider_class
        logger.debug("Registered provider class: %s", provider_name)

    def get_provider(self, provider_name: str) -> Optional[BaseModelProvider]:
        """Get or return None for a cached provider instance."""
        return self._providers.get(provider_name)

    def set_provider(self, provider_name: str, provider: BaseModelProvider) -> None:
        """Cache a provider instance."""
        self._providers[provider_name] = provider

    # --- Lookup ------------------------------------------------------------

    def get_model(self, model_id: str) -> Optional[RegisteredModel]:
        """Look up a model by ID or alias."""
        if model_id in self._models:
            return self._models[model_id]
        canonical = self._aliases.get(model_id)
        if canonical and canonical in self._models:
            return self._models[canonical]
        return None

    def resolve_model_id(self, model_id: str) -> str:
        """Resolve an alias to canonical model ID."""
        return self._aliases.get(model_id, model_id)

    def list_models(
        self,
        provider: Optional[str] = None,
        capability: Optional[Capability] = None,
        enabled_only: bool = True,
    ) -> List[RegisteredModel]:
        """List models with optional filters."""
        candidates = set(self._models.keys())

        if provider:
            provider_ids = set(self._provider_index.get(provider, []))
            candidates &= provider_ids

        if capability:
            cap_ids = set(self._capability_index.get(capability, []))
            candidates &= cap_ids

        result = [
            self._models[mid]
            for mid in candidates
            if not enabled_only or self._models[mid].enabled
        ]

        return sorted(result, key=lambda m: (-m.priority, m.display_name))

    def find_models(
        self,
        query: str,
        capability: Optional[Capability] = None,
    ) -> List[RegisteredModel]:
        """Fuzzy search for models by name/description."""
        query_lower = query.lower()
        results: List[Tuple[float, RegisteredModel]] = []

        for mid, model in self._models.items():
            if capability and not model.has_capability(capability):
                continue

            score = 0.0
            if query_lower in mid.lower():
                score += 10.0
            if query_lower in model.display_name.lower():
                score += 8.0
            if query_lower in model.info.description.lower():
                score += 5.0
            for tag in model.tags:
                if query_lower in tag.lower():
                    score += 3.0
            for alias in model.aliases:
                if query_lower in alias.lower():
                    score += 7.0

            if score > 0:
                results.append((score, model))

        results.sort(key=lambda x: (-x[0], -x[1].priority))
        return [model for _, model in results]

    def get_cheapest_model(
        self,
        capability: Optional[Capability] = None,
        context_needed: int = 0,
    ) -> Optional[RegisteredModel]:
        """Find the cheapest model that meets requirements."""
        candidates = self.list_models(capability=capability, enabled_only=True)
        valid = [
            m for m in candidates
            if m.constraints.max_context_window >= context_needed
        ]
        if not valid:
            return None
        return min(valid, key=lambda m: m.pricing.input_per_1k)

    def get_fastest_model(
        self,
        capability: Optional[Capability] = None,
    ) -> Optional[RegisteredModel]:
        """Find the model with the lowest latency."""
        candidates = self.list_models(capability=capability, enabled_only=True)
        healthy = [
            m for m in candidates
            if m.health.state in (HealthState.HEALTHY, HealthState.UNKNOWN)
        ]
        if not healthy:
            return candidates[0] if candidates else None
        return min(healthy, key=lambda m: m.health.avg_latency_ms or 0)

    def get_best_model(
        self,
        capability: Optional[Capability] = None,
        prefer: str = "balanced",
    ) -> Optional[RegisteredModel]:
        """Find the best model based on preference."""
        candidates = self.list_models(capability=capability, enabled_only=True)
        if not candidates:
            return None

        if prefer == "cheap":
            return min(candidates, key=lambda m: m.pricing.input_per_1k)
        elif prefer == "fast":
            return min(
                [m for m in candidates if m.health.state != HealthState.UNHEALTHY] or candidates,
                key=lambda m: m.health.avg_latency_ms or float("inf"),
            )
        elif prefer == "quality":
            return max(candidates, key=lambda m: m.priority)
        else:  # balanced
            scored = []
            for m in candidates:
                cost_score = 1.0 / (m.pricing.input_per_1k + 0.0001)
                speed_score = 1.0 / (m.health.avg_latency_ms + 1)
                quality_score = m.priority + 1
                health_mult = {
                    HealthState.HEALTHY: 1.0,
                    HealthState.DEGRADED: 0.5,
                    HealthState.UNHEALTHY: 0.1,
                    HealthState.UNKNOWN: 0.8,
                }[m.health.state]
                total = (cost_score * 0.3 + speed_score * 0.3 + quality_score * 0.4) * health_mult
                scored.append((total, m))
            scored.sort(key=lambda x: -x[0])
            return scored[0][1] if scored else None

    # --- Health management -------------------------------------------------

    async def health_check_all(self) -> Dict[str, HealthStatus]:
        """Run health checks on all registered providers."""
        results: Dict[str, HealthStatus] = {}
        for provider_name, provider in self._providers.items():
            try:
                status = await provider.health_check()
                results[provider_name] = status

                # Update all models for this provider
                for mid in self._provider_index.get(provider_name, []):
                    model = self._models.get(mid)
                    if model:
                        if status.status == ProviderStatus.HEALTHY:
                            model.health.record_success(status.latency_ms)
                        else:
                            model.health.record_failure()
            except Exception as exc:
                logger.error("Health check failed for %s: %s", provider_name, exc)
                results[provider_name] = HealthStatus(
                    status=ProviderStatus.UNHEALTHY,
                    error_message=str(exc),
                )
        return results

    async def health_check_model(self, model_id: str) -> Optional[HealthStatus]:
        """Health check for a specific model's provider."""
        model = self.get_model(model_id)
        if not model:
            return None
        provider = self._providers.get(model.provider)
        if not provider:
            return HealthStatus(
                status=ProviderStatus.UNKNOWN,
                error_message=f"Provider {model.provider} not initialized",
            )
        status = await provider.health_check()
        if status.status == ProviderStatus.HEALTHY:
            model.health.record_success(status.latency_ms)
        else:
            model.health.record_failure()
        return status

    def start_health_monitoring(self, interval: float = 300.0) -> None:
        """Start background health checks."""
        self._health_check_interval = interval
        if self._health_check_task and not self._health_check_task.done():
            return
        self._health_check_task = asyncio.create_task(self._health_check_loop())

    def stop_health_monitoring(self) -> None:
        """Stop background health checks."""
        if self._health_check_task:
            self._health_check_task.cancel()
            self._health_check_task = None

    async def _health_check_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(self._health_check_interval)
                await self.health_check_all()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.error("Health check loop error: %s", exc)
                await asyncio.sleep(30)

    # --- Statistics --------------------------------------------------------

    def get_stats(self) -> Dict[str, Any]:
        """Get aggregate statistics."""
        total_models = len(self._models)
        enabled_models = sum(1 for m in self._models.values() if m.enabled)
        healthy_models = sum(
            1 for m in self._models.values()
            if m.health.state == HealthState.HEALTHY
        )
        providers = set(m.provider for m in self._models.values())

        return {
            "total_models": total_models,
            "enabled_models": enabled_models,
            "healthy_models": healthy_models,
            "providers": sorted(providers),
            "provider_count": len(providers),
            "capabilities": {
                cap.value: len(ids)
                for cap, ids in self._capability_index.items()
            },
            "total_requests": sum(m.health.total_requests for m in self._models.values()),
            "total_errors": sum(m.health.total_errors for m in self._models.values()),
        }

    def export_models(self) -> List[Dict[str, Any]]:
        """Export all registered models as dicts."""
        return [m.to_dict() for m in self._models.values()]

    def __len__(self) -> int:
        return len(self._models)

    def __contains__(self, model_id: str) -> bool:
        return model_id in self._models or model_id in self._aliases

    def __repr__(self) -> str:
        return f"ModelRegistry(models={len(self._models)}, providers={len(self._provider_classes)})"


# ---------------------------------------------------------------------------
# Auto-populate registry with built-in models
# ---------------------------------------------------------------------------

def create_default_registry() -> ModelRegistry:
    """Create a registry pre-populated with all built-in models."""
    registry = ModelRegistry()

    # Import model info from all providers
    try:
        from .claude import ANTHROPIC_MODELS, ClaudeProvider
        for mid, info in ANTHROPIC_MODELS.items():
            registry.register_model(info, tags=info.tags)
        registry.register_provider("anthropic", ClaudeProvider)
    except ImportError:
        pass

    try:
        from .openai import OPENAI_MODELS, OpenAIProvider
        for mid, info in OPENAI_MODELS.items():
            registry.register_model(info, tags=info.tags)
        registry.register_provider("openai", OpenAIProvider)
    except ImportError:
        pass

    try:
        from .gemini import GEMINI_MODELS, GeminiProvider
        for mid, info in GEMINI_MODELS.items():
            registry.register_model(info, tags=info.tags)
        registry.register_provider("google", GeminiProvider)
    except ImportError:
        pass

    try:
        from .mistral import MISTRAL_MODELS, MistralProvider
        for mid, info in MISTRAL_MODELS.items():
            registry.register_model(info, tags=info.tags)
        registry.register_provider("mistral", MistralProvider)
    except ImportError:
        pass

    try:
        from .llama import LLAMA_MODELS, LlamaProvider
        for mid, info in LLAMA_MODELS.items():
            registry.register_model(info, tags=info.tags)
        registry.register_provider("meta", LlamaProvider)
    except ImportError:
        pass

    try:
        from .deepseek import DEEPSEEK_MODELS, DeepSeekProvider
        for mid, info in DEEPSEEK_MODELS.items():
            registry.register_model(info, tags=info.tags)
        registry.register_provider("deepseek", DeepSeekProvider)
    except ImportError:
        pass

    try:
        from .qwen import QWEN_MODELS, QwenProvider
        for mid, info in QWEN_MODELS.items():
            registry.register_model(info, tags=info.tags)
        registry.register_provider("alibaba", QwenProvider)
    except ImportError:
        pass

    try:
        from .cohere import COHERE_MODELS, CohereProvider
        for mid, info in COHERE_MODELS.items():
            registry.register_model(info, tags=info.tags)
        registry.register_provider("cohere", CohereProvider)
    except ImportError:
        pass

    try:
        from .grok import GROK_MODELS, GrokProvider
        for mid, info in GROK_MODELS.items():
            registry.register_model(info, tags=info.tags)
        registry.register_provider("xai", GrokProvider)
    except ImportError:
        pass

    try:
        from .together import TOGETHER_MODELS, TogetherProvider
        for mid, info in TOGETHER_MODELS.items():
            registry.register_model(info, tags=info.tags)
        registry.register_provider("together", TogetherProvider)
    except ImportError:
        pass

    try:
        from .ollama import OLLAMA_DEFAULT_MODELS, OllamaProvider
        for mid, info in OLLAMA_DEFAULT_MODELS.items():
            registry.register_model(info, tags=info.tags)
        registry.register_provider("ollama", OllamaProvider)
    except ImportError:
        pass

    logger.info(
        "Default registry created with %d models from %d providers",
        len(registry),
        len(registry._provider_index),
    )
    return registry
