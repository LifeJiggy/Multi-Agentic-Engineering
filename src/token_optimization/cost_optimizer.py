"""Cost optimization engine for the Multi-Agent Engineering System.

Provides model/task routing, budget allocation, cost forecasting,
savings tracking, and usage trend analysis.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class TaskType(Enum):
    """Task types for routing decisions."""

    CHAT = "chat"
    CODE_GENERATION = "code_generation"
    SUMMARIZATION = "summarization"
    ANALYSIS = "analysis"
    TRANSLATION = "translation"
    CREATIVE = "creative"
    RETRIEVAL = "retrieval"
    CLASSIFICATION = "classification"
    EXTRACTION = "extraction"
    GENERAL = "general"


class OptimizationPriority(Enum):
    """Priority levels for optimization decisions."""

    COST = "cost"
    QUALITY = "quality"
    BALANCED = "balanced"
    SPEED = "speed"


@dataclass
class RoutingConstraints:
    """Constraints for model routing decisions."""

    max_cost_per_request: Optional[float] = None
    max_latency_ms: Optional[float] = None
    min_quality_score: Optional[float] = None
    required_context_window: Optional[int] = None
    allowed_providers: Optional[List[str]] = None
    excluded_models: Optional[List[str]] = None
    priority: OptimizationPriority = OptimizationPriority.BALANCED


@dataclass
class RoutingRecommendation:
    """Model routing recommendation."""

    task_type: TaskType
    recommended_model: str
    alternative_models: List[str]
    estimated_cost: float
    estimated_quality: float  # 0.0 to 1.0
    estimated_latency_ms: float
    confidence: float  # 0.0 to 1.0
    reasoning: str
    savings_vs_current: float = 0.0
    timestamp: datetime = field(default_factory=datetime.utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class BudgetAllocation:
    """Budget allocation across task types."""

    total_budget: float
    task_budgets: Dict[str, float]
    task_percentages: Dict[str, float]
    recommended_models: Dict[str, str]
    estimated_daily_tokens: Dict[str, int]
    remaining_budget: float = 0.0
    timestamp: datetime = field(default_factory=datetime.utcnow)

    @property
    def allocation_valid(self) -> bool:
        total = sum(self.task_percentages.values())
        return abs(total - 100.0) < 0.1


@dataclass
class CostForecast:
    """Cost forecast projection."""

    horizon_days: int
    projected_cost: float
    monthly_equivalent: float
    confidence_low: float
    confidence_high: float
    daily_projections: List[Dict[str, float]]
    growth_rate: float
    timestamp: datetime = field(default_factory=datetime.utcnow)


@dataclass
class SavingsRecord:
    """A recorded savings event."""

    timestamp: datetime
    model: str
    tokens_saved: int
    cost_saved: float
    strategy: str
    original_model: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SavingsReport:
    """Aggregate savings report."""

    total_tokens_saved: int = 0
    total_cost_saved: float = 0.0
    cache_savings: float = 0.0
    routing_savings: float = 0.0
    compression_savings: float = 0.0
    dedup_savings: float = 0.0
    records_count: int = 0
    period_start: Optional[datetime] = None
    period_end: Optional[datetime] = None
    savings_by_model: Dict[str, float] = field(default_factory=dict)
    savings_by_strategy: Dict[str, float] = field(default_factory=dict)


@dataclass
class UsageTrend:
    """Detected usage trend."""

    metric: str
    direction: str  # increasing, decreasing, stable
    rate: float  # percentage change per day
    confidence: float
    period_days: int
    current_value: float
    projected_value_7d: float
    projected_value_30d: float


# Default model quality scores (0.0 to 1.0) for routing
DEFAULT_MODEL_QUALITY: Dict[str, float] = {
    "gpt-4o": 0.88,
    "gpt-4o-mini": 0.72,
    "gpt-4-turbo": 0.92,
    "gpt-3.5-turbo": 0.60,
    "claude-3-opus": 0.96,
    "claude-3-sonnet": 0.85,
    "claude-3-haiku": 0.70,
    "claude-3.5-sonnet": 0.90,
    "claude-3.5-haiku": 0.78,
    "gemini-pro": 0.75,
    "gemini-1.5-pro": 0.87,
    "gemini-1.5-flash": 0.65,
    "llama-3.1-8b": 0.55,
    "llama-3.1-70b": 0.78,
    "llama-3.1-405b": 0.88,
    "mistral-7b": 0.52,
    "mistral-large": 0.82,
    "mixtral-8x7b": 0.72,
    "deepseek-chat": 0.70,
    "deepseek-coder": 0.80,
}

# Default cost per 1K tokens (input + output average)
DEFAULT_MODEL_COST: Dict[str, float] = {
    "gpt-4o": 0.00625,
    "gpt-4o-mini": 0.000375,
    "gpt-4-turbo": 0.02,
    "gpt-3.5-turbo": 0.001,
    "claude-3-opus": 0.045,
    "claude-3-sonnet": 0.009,
    "claude-3-haiku": 0.00075,
    "claude-3.5-sonnet": 0.009,
    "claude-3.5-haiku": 0.003,
    "gemini-pro": 0.000375,
    "gemini-1.5-pro": 0.003125,
    "gemini-1.5-flash": 0.000188,
    "llama-3.1-8b": 0.0001,
    "llama-3.1-70b": 0.00088,
    "llama-3.1-405b": 0.003,
    "mistral-7b": 0.0001,
    "mistral-large": 0.004,
    "mixtral-8x7b": 0.00024,
    "deepseek-chat": 0.00021,
    "deepseek-coder": 0.00021,
}

# Task-type to model preference mapping
TASK_MODEL_PREFERENCES: Dict[TaskType, List[str]] = {
    TaskType.CHAT: ["gpt-4o-mini", "claude-3.5-haiku", "gpt-4o"],
    TaskType.CODE_GENERATION: ["deepseek-coder", "gpt-4o", "claude-3.5-sonnet"],
    TaskType.SUMMARIZATION: ["gpt-4o-mini", "claude-3.5-haiku", "gemini-1.5-flash"],
    TaskType.ANALYSIS: ["claude-3.5-sonnet", "gpt-4o", "gemini-1.5-pro"],
    TaskType.TRANSLATION: ["gpt-4o-mini", "gemini-1.5-flash", "claude-3.5-haiku"],
    TaskType.CREATIVE: ["claude-3-opus", "gpt-4-turbo", "claude-3.5-sonnet"],
    TaskType.RETRIEVAL: ["gpt-4o-mini", "gemini-1.5-flash", "deepseek-chat"],
    TaskType.CLASSIFICATION: ["gpt-4o-mini", "claude-3.5-haiku", "gemini-1.5-flash"],
    TaskType.EXTRACTION: ["gpt-4o", "claude-3.5-sonnet", "gpt-4o-mini"],
    TaskType.GENERAL: ["gpt-4o", "claude-3.5-sonnet", "gpt-4o-mini"],
}


class CostOptimizer:
    """Cost optimization engine that recommends model/task combinations,
    manages budget allocation, forecasts costs, and tracks savings.

    Thread-safe: all operations are protected by a reentrant lock.
    """

    def __init__(
        self,
        model_quality: Optional[Dict[str, float]] = None,
        model_cost: Optional[Dict[str, float]] = None,
        task_preferences: Optional[Dict[TaskType, List[str]]] = None,
    ) -> None:
        self._model_quality = dict(DEFAULT_MODEL_QUALITY)
        if model_quality:
            self._model_quality.update(model_quality)
        self._model_cost = dict(DEFAULT_MODEL_COST)
        if model_cost:
            self._model_cost.update(model_cost)
        self._task_preferences = dict(TASK_MODEL_PREFERENCES)
        if task_preferences:
            self._task_preferences.update(task_preferences)

        self._lock = threading.RLock()
        self._savings_records: deque[SavingsRecord] = deque(maxlen=10000)
        self._task_history: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        self._daily_costs: Dict[str, float] = {}
        self._daily_tokens: Dict[str, int] = {}
        self._routing_history: deque[RoutingRecommendation] = deque(maxlen=5000)

        logger.info(
            "CostOptimizer initialized (%d models, %d task types)",
            len(self._model_cost),
            len(self._task_preferences),
        )

    # ---- Model Routing ----

    def recommend_model(
        self,
        task_type: TaskType,
        constraints: Optional[RoutingConstraints] = None,
        current_model: Optional[str] = None,
        estimated_tokens: int = 1000,
    ) -> RoutingRecommendation:
        """Recommend the best model for a task type given constraints.

        Args:
            task_type: The type of task to route.
            constraints: Optional routing constraints.
            current_model: The currently selected model (for savings comparison).
            estimated_tokens: Estimated token count for the request.

        Returns:
            RoutingRecommendation with the best model and alternatives.
        """
        constraints = constraints or RoutingConstraints()
        preferences = self._task_preferences.get(task_type, ["gpt-4o"])

        # Filter by constraints
        candidates = self._filter_candidates(preferences, constraints)

        if not candidates:
            # Fallback to any available model
            candidates = [
                m for m in self._model_cost.keys()
                if constraints.excluded_models is None or m not in constraints.excluded_models
            ]

        if not candidates:
            candidates = ["gpt-4o"]

        # Score each candidate
        scored: List[Tuple[str, float, float, float]] = []
        for model in candidates:
            quality = self._model_quality.get(model, 0.7)
            cost = self._model_cost.get(model, 0.01) * (estimated_tokens / 1000.0)
            latency = self._estimate_latency(model)

            # Check constraints
            if constraints.max_cost_per_request and cost > constraints.max_cost_per_request:
                continue
            if constraints.max_latency_ms and latency > constraints.max_latency_ms:
                continue
            if constraints.min_quality_score and quality < constraints.min_quality_score:
                continue

            # Compute composite score based on priority
            score = self._compute_routing_score(
                quality, cost, latency, constraints.priority
            )
            scored.append((model, score, quality, cost))

        if not scored:
            # Use first preference as fallback
            model = candidates[0]
            quality = self._model_quality.get(model, 0.7)
            cost = self._model_cost.get(model, 0.01) * (estimated_tokens / 1000.0)
            scored.append((model, 0.5, quality, cost))

        scored.sort(key=lambda x: x[1], reverse=True)
        best = scored[0]
        alternatives = [s[0] for s in scored[1:4]]

        # Calculate savings vs current
        savings = 0.0
        if current_model and current_model != best[0]:
            current_cost = self._model_cost.get(current_model, 0.01) * (estimated_tokens / 1000.0)
            savings = current_cost - best[3]

        reasoning = self._generate_routing_reasoning(
            task_type, best[0], best[2], best[3], constraints.priority
        )

        rec = RoutingRecommendation(
            task_type=task_type,
            recommended_model=best[0],
            alternative_models=alternatives,
            estimated_cost=best[3],
            estimated_quality=best[2],
            estimated_latency_ms=self._estimate_latency(best[0]),
            confidence=best[1],
            reasoning=reasoning,
            savings_vs_current=max(0.0, savings),
        )

        with self._lock:
            self._routing_history.append(rec)

        logger.info(
            "Routing recommendation: task=%s model=%s cost=$%.6f quality=%.2f",
            task_type.value,
            best[0],
            best[3],
            best[2],
        )
        return rec

    def recommend_model_batch(
        self,
        tasks: List[Dict[str, Any]],
        total_budget: Optional[float] = None,
    ) -> List[RoutingRecommendation]:
        """Recommend models for a batch of tasks with optional budget constraint.

        Each task dict should have:
            - task_type: TaskType
            - estimated_tokens: int
            - constraints: Optional[RoutingConstraints]
        """
        recommendations: List[RoutingRecommendation] = []
        remaining_budget = total_budget

        # Sort tasks by token count (cheapest first for budget optimization)
        sorted_tasks = sorted(tasks, key=lambda t: t.get("estimated_tokens", 1000))

        for task in sorted_tasks:
            task_type = task.get("task_type", TaskType.GENERAL)
            est_tokens = task.get("estimated_tokens", 1000)
            constraints = task.get("constraints", RoutingConstraints())

            if remaining_budget is not None and remaining_budget <= 0:
                # Force budget model
                constraints.max_cost_per_request = 0.001

            rec = self.recommend_model(
                task_type=task_type,
                constraints=constraints,
                estimated_tokens=est_tokens,
            )
            recommendations.append(rec)

            if remaining_budget is not None:
                remaining_budget -= rec.estimated_cost

        return recommendations

    # ---- Budget Allocation ----

    def allocate_budget(
        self,
        total_budget: float,
        task_distribution: Dict[str, Dict[str, Any]],
        period: str = "monthly",
    ) -> BudgetAllocation:
        """Allocate budget across task types.

        Args:
            total_budget: Total budget in USD.
            task_distribution: Dict mapping task names to config with
                'percentage' and optional 'preferred_model'.
            period: Budget period ('daily', 'weekly', 'monthly').

        Returns:
            BudgetAllocation with per-task budgets and recommendations.
        """
        task_budgets: Dict[str, float] = {}
        task_percentages: Dict[str, float] = {}
        recommended_models: Dict[str, str] = {}
        estimated_daily_tokens: Dict[str, int] = {}

        period_multiplier = {
            "daily": 1.0,
            "weekly": 7.0,
            "monthly": 30.0,
        }.get(period, 30.0)

        for task_name, config in task_distribution.items():
            percentage = config.get("percentage", 0)
            preferred_model = config.get("preferred_model", "gpt-4o")

            task_budgets[task_name] = total_budget * (percentage / 100.0)
            task_percentages[task_name] = percentage
            recommended_models[task_name] = preferred_model

            # Estimate daily tokens based on model cost
            daily_budget = task_budgets[task_name] / period_multiplier
            model_cost = self._model_cost.get(preferred_model, 0.006)
            if model_cost > 0:
                estimated_daily_tokens[task_name] = int(
                    (daily_budget / model_cost) * 1000
                )
            else:
                estimated_daily_tokens[task_name] = 0

        return BudgetAllocation(
            total_budget=total_budget,
            task_budgets=task_budgets,
            task_percentages=task_percentages,
            recommended_models=recommended_models,
            estimated_daily_tokens=estimated_daily_tokens,
            remaining_budget=total_budget,
        )

    def optimize_allocation(
        self,
        current_allocation: BudgetAllocation,
        actual_usage: Dict[str, float],
    ) -> BudgetAllocation:
        """Optimize budget allocation based on actual usage patterns.

        Shifts budget from underutilized tasks to overutilized ones.
        """
        new_percentages: Dict[str, float] = {}
        total_usage = sum(actual_usage.values()) or 1.0

        for task_name, current_pct in current_allocation.task_percentages.items():
            actual = actual_usage.get(task_name, 0.0)
            actual_pct = (actual / total_usage * 100) if total_usage > 0 else current_pct

            # Blend current allocation with actual usage (70/30)
            new_pct = current_pct * 0.7 + actual_pct * 0.3
            new_percentages[task_name] = new_pct

        # Normalize to 100%
        total_new = sum(new_percentages.values())
        if total_new > 0:
            new_percentages = {k: v / total_new * 100 for k, v in new_percentages.items()}

        # Recompute budgets
        new_budgets: Dict[str, float] = {}
        new_tokens: Dict[str, int] = {}
        for task_name, pct in new_percentages.items():
            new_budgets[task_name] = current_allocation.total_budget * (pct / 100.0)
            model = current_allocation.recommended_models.get(task_name, "gpt-4o")
            model_cost = self._model_cost.get(model, 0.006)
            daily_budget = new_budgets[task_name] / 30.0
            new_tokens[task_name] = int((daily_budget / model_cost) * 1000) if model_cost > 0 else 0

        return BudgetAllocation(
            total_budget=current_allocation.total_budget,
            task_budgets=new_budgets,
            task_percentages=new_percentages,
            recommended_models=current_allocation.recommended_models,
            estimated_daily_tokens=new_tokens,
        )

    # ---- Cost Forecasting ----

    def forecast_cost(
        self,
        usage_pattern: Dict[str, Any],
        horizon_days: int = 30,
    ) -> CostForecast:
        """Forecast costs based on usage patterns.

        Args:
            usage_pattern: Dict with 'avg_daily_tokens', 'model_mix',
                and optional 'growth_rate'.
            horizon_days: Number of days to forecast.

        Returns:
            CostForecast with projections and confidence intervals.
        """
        avg_daily_tokens = usage_pattern.get("avg_daily_tokens", 100000)
        model_mix = usage_pattern.get("model_mix", {"gpt-4o": 1.0})
        growth_rate = usage_pattern.get("growth_rate", 0.0)

        # Calculate weighted average cost per token
        weighted_cost = 0.0
        for model, share in model_mix.items():
            cost = self._model_cost.get(model, 0.006)
            weighted_cost += cost * share

        # Daily cost projection with growth
        daily_projections: List[Dict[str, float]] = []
        total_cost = 0.0

        for day in range(horizon_days):
            growth_factor = (1 + growth_rate) ** day
            daily_tokens = avg_daily_tokens * growth_factor
            daily_cost = (daily_tokens / 1000.0) * weighted_cost
            daily_projections.append({
                "day": float(day + 1),
                "tokens": daily_tokens,
                "cost": daily_cost,
            })
            total_cost += daily_cost

        # Monthly equivalent
        monthly_equivalent = (avg_daily_tokens / 1000.0) * weighted_cost * 30.0

        # Confidence intervals (based on growth rate uncertainty)
        uncertainty = 0.1 + abs(growth_rate) * 2
        confidence_low = total_cost * (1 - uncertainty)
        confidence_high = total_cost * (1 + uncertainty)

        return CostForecast(
            horizon_days=horizon_days,
            projected_cost=total_cost,
            monthly_equivalent=monthly_equivalent,
            confidence_low=max(0, confidence_low),
            confidence_high=confidence_high,
            daily_projections=daily_projections,
            growth_rate=growth_rate,
        )

    # ---- Savings Tracking ----

    def track_savings(
        self,
        model: str,
        tokens_saved: int,
        cost_saved: float,
        strategy: str = "routing",
        original_model: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Record a savings event."""
        record = SavingsRecord(
            timestamp=datetime.utcnow(),
            model=model,
            tokens_saved=tokens_saved,
            cost_saved=cost_saved,
            strategy=strategy,
            original_model=original_model,
            metadata=metadata or {},
        )
        with self._lock:
            self._savings_records.append(record)
        logger.debug(
            "Tracked savings: model=%s tokens=%d cost=$%.6f strategy=%s",
            model,
            tokens_saved,
            cost_saved,
            strategy,
        )

    def get_savings_report(
        self,
        since: Optional[datetime] = None,
    ) -> SavingsReport:
        """Generate an aggregate savings report."""
        with self._lock:
            records = list(self._savings_records)

        if since:
            records = [r for r in records if r.timestamp >= since]

        if not records:
            return SavingsReport()

        total_tokens = sum(r.tokens_saved for r in records)
        total_cost = sum(r.cost_saved for r in records)
        by_model: Dict[str, float] = defaultdict(float)
        by_strategy: Dict[str, float] = defaultdict(float)
        cache_savings = 0.0
        routing_savings = 0.0
        compression_savings = 0.0
        dedup_savings = 0.0

        for r in records:
            by_model[r.model] += r.cost_saved
            by_strategy[r.strategy] += r.cost_saved
            if r.strategy == "cache":
                cache_savings += r.cost_saved
            elif r.strategy == "routing":
                routing_savings += r.cost_saved
            elif r.strategy == "compression":
                compression_savings += r.cost_saved
            elif r.strategy == "dedup":
                dedup_savings += r.cost_saved

        return SavingsReport(
            total_tokens_saved=total_tokens,
            total_cost_saved=total_cost,
            cache_savings=cache_savings,
            routing_savings=routing_savings,
            compression_savings=compression_savings,
            dedup_savings=dedup_savings,
            records_count=len(records),
            period_start=records[0].timestamp if records else None,
            period_end=records[-1].timestamp if records else None,
            savings_by_model=dict(by_model),
            savings_by_strategy=dict(by_strategy),
        )

    # ---- Usage Trend Analysis ----

    def analyze_usage_trends(
        self,
        daily_data: Optional[List[Dict[str, Any]]] = None,
    ) -> List[UsageTrend]:
        """Analyze usage trends from daily data.

        Each daily data point should have:
            - date: str (YYYY-MM-DD)
            - tokens: int
            - cost: float
            - model: str (optional)
        """
        if not daily_data:
            daily_data = self._get_default_daily_data()

        if len(daily_data) < 3:
            return []

        trends: List[UsageTrend] = []

        # Token trend
        token_values = [d.get("tokens", 0) for d in daily_data]
        token_trend = self._compute_trend("tokens", token_values, len(daily_data))
        if token_trend:
            trends.append(token_trend)

        # Cost trend
        cost_values = [d.get("cost", 0) for d in daily_data]
        cost_trend = self._compute_trend("cost_usd", cost_values, len(daily_data))
        if cost_trend:
            trends.append(cost_trend)

        # Per-model trends
        model_tokens: Dict[str, List[int]] = defaultdict(list)
        for d in daily_data:
            model = d.get("model", "unknown")
            model_tokens[model].append(d.get("tokens", 0))

        for model, values in model_tokens.items():
            if len(values) >= 3:
                trend = self._compute_trend(f"tokens_{model}", values, len(values))
                if trend:
                    trends.append(trend)

        return trends

    # ---- Recommendations ----

    def get_recommendations(self) -> List[Dict[str, Any]]:
        """Generate optimization recommendations based on historical data."""
        recommendations: List[Dict[str, Any]] = []

        with self._lock:
            savings = self.get_savings_report()
            routing = list(self._routing_history)

        # Check for high-cost model usage
        if routing:
            high_cost_count = sum(
                1 for r in routing
                if self._model_cost.get(r.recommended_model, 0) > 0.01
            )
            if high_cost_count > len(routing) * 0.3:
                recommendations.append({
                    "category": "model_downgrade",
                    "priority": "high",
                    "description": (
                        f"{high_cost_count} requests routed to premium models. "
                        f"Consider task-based routing to reduce costs."
                    ),
                    "estimated_savings_pct": 30.0,
                })

        # Check for compression opportunities
        if savings.records_count > 0:
            compression_ratio = savings.compression_savings / max(savings.total_cost_saved, 0.001)
            if compression_ratio < 0.2:
                recommendations.append({
                    "category": "compression",
                    "priority": "medium",
                    "description": (
                        "Low compression savings. Consider applying adaptive "
                        "compression to more request types."
                    ),
                    "estimated_savings_pct": 15.0,
                })

        # Check cache utilization
        if savings.records_count > 0:
            cache_ratio = savings.cache_savings / max(savings.total_cost_saved, 0.001)
            if cache_ratio < 0.3:
                recommendations.append({
                    "category": "caching",
                    "priority": "medium",
                    "description": (
                        "Low cache hit savings. Review cache TTL settings "
                        "and consider semantic caching for similar queries."
                    ),
                    "estimated_savings_pct": 20.0,
                })

        return recommendations

    # ---- Internal helpers ----

    def _filter_candidates(
        self,
        preferences: List[str],
        constraints: RoutingConstraints,
    ) -> List[str]:
        """Filter model candidates by constraints."""
        candidates = list(preferences)

        if constraints.excluded_models:
            candidates = [m for m in candidates if m not in constraints.excluded_models]

        if constraints.allowed_providers:
            # This is simplified - in production, map models to providers
            pass

        return candidates

    def _compute_routing_score(
        self,
        quality: float,
        cost: float,
        latency: float,
        priority: OptimizationPriority,
    ) -> float:
        """Compute composite routing score."""
        # Normalize cost (lower is better, invert for scoring)
        max_cost = 0.05
        cost_score = 1.0 - min(1.0, cost / max_cost) if max_cost > 0 else 0.5

        # Normalize latency (lower is better)
        max_latency = 5000.0
        latency_score = 1.0 - min(1.0, latency / max_latency)

        if priority == OptimizationPriority.COST:
            return cost_score * 0.6 + quality * 0.3 + latency_score * 0.1
        elif priority == OptimizationPriority.QUALITY:
            return quality * 0.6 + cost_score * 0.2 + latency_score * 0.2
        elif priority == OptimizationPriority.SPEED:
            return latency_score * 0.5 + cost_score * 0.3 + quality * 0.2
        else:  # BALANCED
            return quality * 0.4 + cost_score * 0.35 + latency_score * 0.25

    def _estimate_latency(self, model: str) -> float:
        """Estimate model latency in milliseconds."""
        latency_map = {
            "gpt-4o-mini": 500,
            "gpt-4o": 1500,
            "gpt-4-turbo": 2000,
            "claude-3-haiku": 400,
            "claude-3.5-haiku": 350,
            "claude-3-sonnet": 1200,
            "claude-3.5-sonnet": 1000,
            "claude-3-opus": 3000,
            "gemini-1.5-flash": 300,
            "gemini-1.5-pro": 1500,
            "llama-3.1-8b": 200,
            "llama-3.1-70b": 800,
            "deepseek-chat": 600,
            "mistral-7b": 250,
        }
        return latency_map.get(model, 1000)

    def _generate_routing_reasoning(
        self,
        task_type: TaskType,
        model: str,
        quality: float,
        cost: float,
        priority: OptimizationPriority,
    ) -> str:
        """Generate human-readable reasoning for a routing decision."""
        parts = [
            f"Task type '{task_type.value}' routed to {model}.",
            f"Quality score: {quality:.2f}/1.0.",
            f"Estimated cost: ${cost:.6f}.",
            f"Optimization priority: {priority.value}.",
        ]

        if quality >= 0.9:
            parts.append("High-quality model selected for best results.")
        elif quality >= 0.7:
            parts.append("Good balance of quality and cost.")
        else:
            parts.append("Budget-friendly model selected.")

        if cost < 0.001:
            parts.append("Very low cost per request.")
        elif cost > 0.01:
            parts.append("Premium model - ensure task requires high capability.")

        return " ".join(parts)

    def _compute_trend(
        self,
        metric: str,
        values: List[int],
        period_days: int,
    ) -> Optional[UsageTrend]:
        """Compute trend for a metric using linear regression."""
        if len(values) < 3:
            return None

        n = len(values)
        x_mean = (n - 1) / 2.0
        y_mean = sum(values) / n

        numerator = sum((i - x_mean) * (v - y_mean) for i, v in enumerate(values))
        denominator = sum((i - x_mean) ** 2 for i in range(n))

        if denominator == 0:
            return None

        slope = numerator / denominator
        intercept = y_mean - slope * x_mean

        # Direction
        if slope > y_mean * 0.01:
            direction = "increasing"
        elif slope < -y_mean * 0.01:
            direction = "decreasing"
        else:
            direction = "stable"

        # Growth rate
        rate = (slope / y_mean * 100) if y_mean > 0 else 0.0

        # Projections
        current = values[-1]
        projected_7d = max(0, slope * (n + 6) + intercept)
        projected_30d = max(0, slope * (n + 29) + intercept)

        # Confidence (based on R-squared)
        ss_res = sum((v - (slope * i + intercept)) ** 2 for i, v in enumerate(values))
        ss_tot = sum((v - y_mean) ** 2 for v in values)
        r_squared = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0.0

        return UsageTrend(
            metric=metric,
            direction=direction,
            rate=rate,
            confidence=max(0.0, min(1.0, r_squared)),
            period_days=period_days,
            current_value=float(current),
            projected_value_7d=projected_7d,
            projected_value_30d=projected_30d,
        )

    def _get_default_daily_data(self) -> List[Dict[str, Any]]:
        """Generate default daily data from internal tracking."""
        with self._lock:
            data: List[Dict[str, Any]] = []
            for record in self._savings_records:
                data.append({
                    "date": record.timestamp.strftime("%Y-%m-%d"),
                    "tokens": record.tokens_saved,
                    "cost": record.cost_saved,
                    "model": record.model,
                })
            return data
