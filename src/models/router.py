"""Model router — intelligent task-to-model mapping and load balancing.

Routes requests to the optimal model based on task type, cost constraints,
latency requirements, provider health, and configurable routing policies.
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
from typing import Any, Callable, Dict, List, Optional, Tuple

from .base import (
    BaseModelProvider,
    FinishReason,
    HealthStatus,
    Message,
    ModelResponse,
    ProviderStatus,
    ToolDefinition,
    Usage,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class TaskType(Enum):
    GENERAL = "general"
    CODE = "code"
    REASONING = "reasoning"
    CREATIVE = "creative"
    FAST = "fast"
    CHEAP = "cheap"
    VISION = "vision"
    EMBEDDING = "embedding"
    TRANSLATION = "translation"
    SUMMARIZATION = "summarization"
    ANALYSIS = "analysis"
    CONVERSATION = "conversation"


class RoutingStrategy(Enum):
    COST_OPTIMIZED = "cost_optimized"
    LATENCY_OPTIMIZED = "latency_optimized"
    QUALITY_OPTIMIZED = "quality_optimized"
    BALANCED = "balanced"
    ROUND_ROBIN = "round_robin"
    LEAST_LOADED = "least_loaded"
    RANDOM = "random"


class LoadBalanceAlgorithm(Enum):
    ROUND_ROBIN = "round_robin"
    WEIGHTED_ROUND_ROBIN = "weighted_round_robin"
    LEAST_CONNECTIONS = "least_connections"
    LEAST_LATENCY = "least_latency"
    RANDOM = "random"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class RouteRule:
    """A single routing rule mapping task types to model preferences."""

    task_type: TaskType
    preferred_models: List[str] = field(default_factory=list)
    excluded_models: List[str] = field(default_factory=list)
    strategy: RoutingStrategy = RoutingStrategy.BALANCED
    max_cost_per_request: Optional[float] = None
    max_latency_ms: Optional[float] = None
    min_context_window: int = 0
    require_tools: bool = False
    require_vision: bool = False
    tags: List[str] = field(default_factory=list)


@dataclass
class RouteMetrics:
    """Tracking metrics for a specific model in routing decisions."""

    model_id: str
    total_routed: int = 0
    total_errors: int = 0
    total_latency_ms: float = 0.0
    total_cost_usd: float = 0.0
    last_routed: Optional[datetime] = None
    active_connections: int = 0
    avg_latency_ms: float = 0.0
    error_rate: float = 0.0
    cost_per_request: float = 0.0

    def record_route(self, latency_ms: float, cost: float, success: bool) -> None:
        self.total_routed += 1
        self.total_latency_ms += latency_ms
        self.total_cost_usd += cost
        self.last_routed = datetime.now(timezone.utc)
        if not success:
            self.total_errors += 1
        self.avg_latency_ms = self.total_latency_ms / self.total_routed
        self.error_rate = self.total_errors / self.total_routed
        self.cost_per_request = self.total_cost_usd / self.total_routed

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "total_routed": self.total_routed,
            "total_errors": self.total_errors,
            "avg_latency_ms": round(self.avg_latency_ms, 1),
            "total_cost_usd": round(self.total_cost_usd, 6),
            "error_rate": round(self.error_rate, 4),
            "active_connections": self.active_connections,
        }


@dataclass
class RouteDecision:
    """The result of a routing decision."""

    model_id: str
    provider: str
    strategy_used: RoutingStrategy
    reason: str
    alternatives: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Load Balancer
# ---------------------------------------------------------------------------

class LoadBalancer:
    """Implements various load-balancing algorithms across model providers."""

    def __init__(self, algorithm: LoadBalanceAlgorithm = LoadBalanceAlgorithm.LEAST_LATENCY):
        self._algorithm = algorithm
        self._metrics: Dict[str, RouteMetrics] = {}
        self._rr_index: int = 0
        self._weights: Dict[str, float] = {}

    def add_model(self, model_id: str, weight: float = 1.0) -> None:
        if model_id not in self._metrics:
            self._metrics[model_id] = RouteMetrics(model_id=model_id)
        self._weights[model_id] = weight

    def remove_model(self, model_id: str) -> None:
        self._metrics.pop(model_id, None)
        self._weights.pop(model_id, None)

    def select(self, candidates: List[str]) -> Optional[str]:
        """Select a model from candidates using the configured algorithm."""
        valid = [c for c in candidates if c in self._metrics or c in self._weights]
        if not valid:
            return candidates[0] if candidates else None

        if self._algorithm == LoadBalanceAlgorithm.ROUND_ROBIN:
            return self._round_robin(valid)
        elif self._algorithm == LoadBalanceAlgorithm.WEIGHTED_ROUND_ROBIN:
            return self._weighted_round_robin(valid)
        elif self._algorithm == LoadBalanceAlgorithm.LEAST_CONNECTIONS:
            return self._least_connections(valid)
        elif self._algorithm == LoadBalanceAlgorithm.LEAST_LATENCY:
            return self._least_latency(valid)
        elif self._algorithm == LoadBalanceAlgorithm.RANDOM:
            return random.choice(valid)
        return valid[0]

    def _round_robin(self, candidates: List[str]) -> str:
        model = candidates[self._rr_index % len(candidates)]
        self._rr_index += 1
        return model

    def _weighted_round_robin(self, candidates: List[str]) -> str:
        total_weight = sum(self._weights.get(c, 1.0) for c in candidates)
        r = random.uniform(0, total_weight)
        cumulative = 0.0
        for c in candidates:
            cumulative += self._weights.get(c, 1.0)
            if r <= cumulative:
                return c
        return candidates[-1]

    def _least_connections(self, candidates: List[str]) -> str:
        return min(
            candidates,
            key=lambda c: self._metrics.get(c, RouteMetrics(c)).active_connections,
        )

    def _least_latency(self, candidates: List[str]) -> str:
        def score(c: str) -> float:
            m = self._metrics.get(c)
            if not m or m.total_routed == 0:
                return 0.0  # Unknown = lowest score = prefer untested
            return m.avg_latency_ms + (m.error_rate * 1000)
        return min(candidates, key=score)

    def record(self, model_id: str, latency_ms: float, cost: float, success: bool) -> None:
        if model_id not in self._metrics:
            self._metrics[model_id] = RouteMetrics(model_id=model_id)
        self._metrics[model_id].record_route(latency_ms, cost, success)

    def increment_connections(self, model_id: str) -> None:
        if model_id in self._metrics:
            self._metrics[model_id].active_connections += 1

    def decrement_connections(self, model_id: str) -> None:
        if model_id in self._metrics and self._metrics[model_id].active_connections > 0:
            self._metrics[model_id].active_connections -= 1

    def get_metrics(self) -> Dict[str, Dict[str, Any]]:
        return {mid: m.to_dict() for mid, m in self._metrics.items()}


# ---------------------------------------------------------------------------
# Model Router
# ---------------------------------------------------------------------------

class ModelRouter:
    """Routes requests to optimal models based on task requirements,
    cost constraints, and real-time health/latency data.
    """

    def __init__(
        self,
        default_strategy: RoutingStrategy = RoutingStrategy.BALANCED,
        default_model: Optional[str] = None,
    ):
        self._default_strategy = default_strategy
        self._default_model = default_model
        self._rules: Dict[TaskType, RouteRule] = {}
        self._models: Dict[str, Any] = {}  # model_id -> RegisteredModel or similar
        self._providers: Dict[str, Any] = {}  # provider_name -> provider instance
        self._load_balancer = LoadBalancer(LoadBalanceAlgorithm.LEAST_LATENCY)
        self._route_history: List[RouteDecision] = []
        self._max_history = 1000
        self._cost_budget: Optional[float] = None
        self._cost_spent: float = 0.0
        self._latency_budget_ms: Optional[float] = None
        self._circuit_breakers: Dict[str, bool] = {}  # model_id -> is_open
        logger.info("Model router initialized with strategy: %s", default_strategy.value)

    # --- Configuration -----------------------------------------------------

    def add_rule(self, rule: RouteRule) -> None:
        """Add or replace a routing rule for a task type."""
        self._rules[rule.task_type] = rule
        logger.debug("Added routing rule for %s", rule.task_type.value)

    def set_default_rule(
        self,
        task_type: TaskType,
        preferred_models: Optional[List[str]] = None,
        strategy: Optional[RoutingStrategy] = None,
        **kwargs: Any,
    ) -> None:
        """Create a simple default rule for a task type."""
        rule = RouteRule(
            task_type=task_type,
            preferred_models=preferred_models or [],
            strategy=strategy or self._default_strategy,
            **kwargs,
        )
        self.add_rule(rule)

    def set_cost_budget(self, budget_usd: float) -> None:
        self._cost_budget = budget_usd
        self._cost_spent = 0.0

    def set_latency_budget(self, latency_ms: float) -> None:
        self._latency_budget_ms = latency_ms

    def register_model(self, model_id: str, model_info: Any = None, provider: Any = None) -> None:
        """Register a model and optionally its provider."""
        self._models[model_id] = model_info
        self._load_balancer.add_model(model_id)
        if provider and hasattr(model_info, 'provider'):
            self._providers[model_info.provider] = provider

    def register_provider(self, name: str, provider: Any) -> None:
        self._providers[name] = provider

    # --- Routing decisions -------------------------------------------------

    def route(
        self,
        task_type: TaskType,
        context_length: int = 0,
        requires_tools: bool = False,
        requires_vision: bool = False,
        max_cost: Optional[float] = None,
        prefer: Optional[str] = None,
        exclude: Optional[List[str]] = None,
    ) -> RouteDecision:
        """Make a routing decision for the given task."""
        rule = self._rules.get(task_type)
        strategy = rule.strategy if rule else self._default_strategy

        candidates = self._get_candidates(
            task_type=task_type,
            context_length=context_length,
            requires_tools=requires_tools,
            requires_vision=requires_vision,
            rule=rule,
            exclude=exclude,
        )

        if not candidates:
            if self._default_model:
                return RouteDecision(
                    model_id=self._default_model,
                    provider=self._get_provider(self._default_model),
                    strategy_used=strategy,
                    reason="Fallback to default model",
                )
            raise ValueError(f"No models available for task type: {task_type.value}")

        # Apply prefer override
        if prefer and prefer in candidates:
            candidates = [prefer] + [c for c in candidates if c != prefer]

        # Filter by cost budget
        if max_cost is not None or self._cost_budget is not None:
            budget = max_cost or float("inf")
            candidates = self._filter_by_cost(candidates, budget)

        # Filter by latency budget
        if self._latency_budget_ms is not None:
            candidates = self._filter_by_latency(candidates, self._latency_budget_ms)

        # Filter out circuit-broken models
        candidates = [c for c in candidates if not self._circuit_breakers.get(c, False)]

        if not candidates:
            # Fallback: ignore circuit breakers
            candidates = self._get_candidates(
                task_type=task_type, rule=rule, exclude=exclude,
            )

        # Select based on strategy
        selected = self._select_by_strategy(candidates, strategy)
        provider = self._get_provider(selected)

        decision = RouteDecision(
            model_id=selected,
            provider=provider,
            strategy_used=strategy,
            reason=f"Selected by {strategy.value} for {task_type.value}",
            alternatives=[c for c in candidates if c != selected][:3],
            metadata={
                "candidates_count": len(candidates),
                "context_length": context_length,
                "requires_tools": requires_tools,
            },
        )

        self._record_decision(decision)
        return decision

    def _get_candidates(
        self,
        task_type: TaskType,
        context_length: int = 0,
        requires_tools: bool = False,
        requires_vision: bool = False,
        rule: Optional[RouteRule] = None,
        exclude: Optional[List[str]] = None,
    ) -> List[str]:
        """Get candidate models for a task."""
        candidates: List[str] = []

        # Start with preferred models from rule
        if rule and rule.preferred_models:
            candidates = [
                m for m in rule.preferred_models
                if m in self._models
            ]

        # If no preferred, use all registered models
        if not candidates:
            candidates = list(self._models.keys())

        # Apply task-type tag filtering
        if task_type == TaskType.CODE:
            candidates = [
                m for m in candidates
                if self._has_tag(m, "code") or self._has_tag(m, "reasoning") or self._has_tag(m, "")
            ]
        elif task_type == TaskType.VISION:
            candidates = [
                m for m in candidates
                if self._has_vision(m)
            ]
        elif task_type == TaskType.FAST:
            candidates = [
                m for m in candidates
                if self._has_tag(m, "fast") or self._has_tag(m, "cheap")
            ]
        elif task_type == TaskType.CHEAP:
            candidates = sorted(
                candidates,
                key=lambda m: self._get_cost(m),
            )

        # Filter by context length
        if context_length > 0:
            candidates = [
                m for m in candidates
                if self._get_context_window(m) >= context_length
            ]

        # Filter by tool requirement
        if requires_tools:
            candidates = [
                m for m in candidates
                if self._has_tools(m)
            ]

        # Filter by vision requirement
        if requires_vision:
            candidates = [
                m for m in candidates
                if self._has_vision(m)
            ]

        # Apply exclusions
        excluded = set(exclude or [])
        if rule:
            excluded.update(rule.excluded_models)
        candidates = [m for m in candidates if m not in excluded]

        return candidates

    def _select_by_strategy(
        self,
        candidates: List[str],
        strategy: RoutingStrategy,
    ) -> str:
        if not candidates:
            raise ValueError("No candidates to select from")

        if strategy == RoutingStrategy.COST_OPTIMIZED:
            return min(candidates, key=lambda m: self._get_cost(m))
        elif strategy == RoutingStrategy.LATENCY_OPTIMIZED:
            return self._load_balancer.select(candidates) or candidates[0]
        elif strategy == RoutingStrategy.QUALITY_OPTIMIZED:
            return candidates[0]  # Assume sorted by quality
        elif strategy == RoutingStrategy.ROUND_ROBIN:
            lb = LoadBalancer(LoadBalanceAlgorithm.ROUND_ROBIN)
            for c in candidates:
                lb.add_model(c)
            return lb.select(candidates) or candidates[0]
        elif strategy == RoutingStrategy.LEAST_LOADED:
            lb = LoadBalancer(LoadBalanceAlgorithm.LEAST_CONNECTIONS)
            for c in candidates:
                lb.add_model(c)
            return lb.select(candidates) or candidates[0]
        elif strategy == RoutingStrategy.RANDOM:
            return random.choice(candidates)
        else:  # BALANCED
            return self._load_balancer.select(candidates) or candidates[0]

    # --- Helpers ------------------------------------------------------------

    def _get_cost(self, model_id: str) -> float:
        model = self._models.get(model_id)
        if model and hasattr(model, "pricing"):
            return model.pricing.input_per_1k
        if model and hasattr(model, "cost_per_1k_input_tokens"):
            return model.cost_per_1k_input_tokens
        return 0.0

    def _get_context_window(self, model_id: str) -> int:
        model = self._models.get(model_id)
        if model and hasattr(model, "constraints"):
            return model.constraints.max_context_window
        if model and hasattr(model, "context_window"):
            return model.context_window
        return 4096

    def _has_tag(self, model_id: str, tag: str) -> bool:
        if not tag:
            return True
        model = self._models.get(model_id)
        if model and hasattr(model, "tags"):
            return tag in model.tags
        if model and hasattr(model, "info") and hasattr(model.info, "tags"):
            return tag in model.info.tags
        return False

    def _has_tools(self, model_id: str) -> bool:
        model = self._models.get(model_id)
        if model and hasattr(model, "supports_tool_use"):
            return model.supports_tool_use
        if model and hasattr(model, "info"):
            return getattr(model.info, "supports_tool_use", False)
        return False

    def _has_vision(self, model_id: str) -> bool:
        model = self._models.get(model_id)
        if model and hasattr(model, "supports_vision"):
            return model.supports_vision
        if model and hasattr(model, "info"):
            return getattr(model.info, "supports_vision", False)
        return False

    def _get_provider(self, model_id: str) -> str:
        model = self._models.get(model_id)
        if model and hasattr(model, "provider"):
            return model.provider
        if model and hasattr(model, "info"):
            return getattr(model.info, "provider", "unknown")
        return "unknown"

    def _filter_by_cost(self, candidates: List[str], max_cost: float) -> List[str]:
        return [c for c in candidates if self._get_cost(c) <= max_cost]

    def _filter_by_latency(self, candidates: List[str], max_latency_ms: float) -> List[str]:
        return [
            c for c in candidates
            if self._load_balancer._metrics.get(c, RouteMetrics(c)).avg_latency_ms <= max_latency_ms
            or self._load_balancer._metrics.get(c, RouteMetrics(c)).total_routed == 0
        ]

    def _record_decision(self, decision: RouteDecision) -> None:
        self._route_history.append(decision)
        if len(self._route_history) > self._max_history:
            self._route_history = self._route_history[-self._max_history // 2:]

    # --- Circuit breaker management ----------------------------------------

    def trip_circuit(self, model_id: str) -> None:
        self._circuit_breakers[model_id] = True
        logger.warning("Circuit tripped for model: %s", model_id)

    def reset_circuit(self, model_id: str) -> None:
        self._circuit_breakers.pop(model_id, None)
        logger.info("Circuit reset for model: %s", model_id)

    def is_circuit_open(self, model_id: str) -> bool:
        return self._circuit_breakers.get(model_id, False)

    # --- Record results ----------------------------------------------------

    def record_success(self, model_id: str, latency_ms: float, cost: float) -> None:
        self._load_balancer.record(model_id, latency_ms, cost, success=True)
        self._cost_spent += cost

    def record_failure(self, model_id: str) -> None:
        self._load_balancer.record(model_id, 0, 0, success=False)

    # --- Statistics --------------------------------------------------------

    def get_stats(self) -> Dict[str, Any]:
        return {
            "default_strategy": self._default_strategy.value,
            "rules_count": len(self._rules),
            "models_count": len(self._models),
            "providers_count": len(self._providers),
            "route_history_size": len(self._route_history),
            "cost_spent_usd": round(self._cost_spent, 6),
            "cost_budget_usd": self._cost_budget,
            "circuit_broken": list(self._circuit_breakers.keys()),
            "load_balancer": self._load_balancer.get_metrics(),
        }

    def get_recent_routes(self, limit: int = 20) -> List[Dict[str, Any]]:
        return [
            {
                "model_id": d.model_id,
                "provider": d.provider,
                "strategy": d.strategy_used.value,
                "reason": d.reason,
                "alternatives": d.alternatives,
            }
            for d in self._route_history[-limit:]
        ]

    def __repr__(self) -> str:
        return (
            f"ModelRouter(strategy={self._default_strategy.value}, "
            f"models={len(self._models)}, rules={len(self._rules)})"
        )


# ---------------------------------------------------------------------------
# Pre-configured routing profiles
# ---------------------------------------------------------------------------

def create_balanced_router(default_model: str = "gpt-4o") -> ModelRouter:
    """Router optimized for balanced cost/quality."""
    router = ModelRouter(
        default_strategy=RoutingStrategy.BALANCED,
        default_model=default_model,
    )
    router.add_rule(RouteRule(
        task_type=TaskType.CODE,
        preferred_models=[
            "claude-3-5-sonnet-20241022",
            "gpt-4o",
            "deepseek-chat",
            "qwen-coder-plus",
        ],
        strategy=RoutingStrategy.QUALITY_OPTIMIZED,
    ))
    router.add_rule(RouteRule(
        task_type=TaskType.FAST,
        preferred_models=[
            "gpt-4o-mini",
            "claude-3-5-haiku-20241022",
            "mistral-small-latest",
            "gemini-2.0-flash",
        ],
        strategy=RoutingStrategy.LATENCY_OPTIMIZED,
    ))
    router.add_rule(RouteRule(
        task_type=TaskType.CHEAP,
        preferred_models=[
            "gpt-4o-mini",
            "claude-3-haiku-20240307",
            "mistral-nemo",
            "llama-3.1-8b",
        ],
        strategy=RoutingStrategy.COST_OPTIMIZED,
    ))
    router.add_rule(RouteRule(
        task_type=TaskType.REASONING,
        preferred_models=[
            "claude-3-opus-20240229",
            "o1",
            "deepseek-reasoner",
            "gpt-4o",
        ],
        strategy=RoutingStrategy.QUALITY_OPTIMIZED,
    ))
    router.add_rule(RouteRule(
        task_type=TaskType.VISION,
        preferred_models=[
            "gpt-4o",
            "claude-3-5-sonnet-20241022",
            "gemini-2.0-flash",
        ],
        strategy=RoutingStrategy.QUALITY_OPTIMIZED,
        require_vision=True,
    ))
    return router


def create_cost_optimized_router(default_model: str = "gpt-4o-mini") -> ModelRouter:
    """Router that always picks the cheapest option."""
    return ModelRouter(
        default_strategy=RoutingStrategy.COST_OPTIMIZED,
        default_model=default_model,
    )


def create_quality_router(default_model: str = "claude-3-opus-20240229") -> ModelRouter:
    """Router that always picks the highest-quality option."""
    return ModelRouter(
        default_strategy=RoutingStrategy.QUALITY_OPTIMIZED,
        default_model=default_model,
    )
