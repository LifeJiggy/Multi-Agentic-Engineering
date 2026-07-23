"""Token and cost tracking for the loop module of the Multi-Agent Engineering System.

Provides LoopCostTracker with per-iteration token counting, cost estimation,
budget alerts, cost breakdown by category, and historical cost analysis.
Supports multiple model pricing configurations.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class BudgetAlertLevel(Enum):
    """Alert levels for budget thresholds."""
    INFO = "info"           # 50% used
    WARNING = "warning"     # 75% used
    CRITICAL = "critical"   # 90% used
    EXCEEDED = "exceeded"   # 100% used


class CostCategory(Enum):
    """Categories for cost breakdown."""
    INPUT_TOKENS = "input_tokens"
    OUTPUT_TOKENS = "output_tokens"
    TOTAL_TOKENS = "total_tokens"
    COMPUTE = "compute"
    STORAGE = "storage"
    NETWORK = "network"
    OTHER = "other"


@dataclass
class TokenUsage:
    """Token usage for a single request or step."""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    model_id: str = ""
    cached_tokens: int = 0
    reasoning_tokens: int = 0

    def __post_init__(self) -> None:
        if self.total_tokens == 0 and (self.prompt_tokens > 0 or self.completion_tokens > 0):
            self.total_tokens = self.prompt_tokens + self.completion_tokens

    def to_dict(self) -> Dict[str, Any]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "model_id": self.model_id,
            "cached_tokens": self.cached_tokens,
            "reasoning_tokens": self.reasoning_tokens,
        }


@dataclass
class ModelPricing:
    """Pricing configuration for a model."""
    model_id: str
    cost_per_1k_input: float = 0.0
    cost_per_1k_output: float = 0.0
    cost_per_1k_cached: float = 0.0
    cost_per_1k_reasoning: float = 0.0
    currency: str = "USD"
    effective_date: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "cost_per_1k_input": self.cost_per_1k_input,
            "cost_per_1k_output": self.cost_per_1k_output,
            "cost_per_1k_cached": self.cost_per_1k_cached,
            "cost_per_1k_reasoning": self.cost_per_1k_reasoning,
            "currency": self.currency,
        }


@dataclass
class StepCost:
    """Cost breakdown for a single step."""
    iteration: int
    timestamp: datetime = field(default_factory=datetime.utcnow)
    token_usage: TokenUsage = field(default_factory=TokenUsage)
    input_cost: float = 0.0
    output_cost: float = 0.0
    cached_cost: float = 0.0
    reasoning_cost: float = 0.0
    total_cost: float = 0.0
    model_id: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "iteration": self.iteration,
            "timestamp": self.timestamp.isoformat(),
            "token_usage": self.token_usage.to_dict(),
            "input_cost": round(self.input_cost, 6),
            "output_cost": round(self.output_cost, 6),
            "cached_cost": round(self.cached_cost, 6),
            "reasoning_cost": round(self.reasoning_cost, 6),
            "total_cost": round(self.total_cost, 6),
            "model_id": self.model_id,
        }


@dataclass
class BudgetConfig:
    """Budget configuration."""
    token_budget: int = 500000
    cost_budget_usd: float = 10.0
    time_budget_seconds: float = 600.0
    iteration_budget: int = 100
    alert_thresholds: Dict[BudgetAlertLevel, float] = field(default_factory=lambda: {
        BudgetAlertLevel.INFO: 0.5,
        BudgetAlertLevel.WARNING: 0.75,
        BudgetAlertLevel.CRITICAL: 0.9,
        BudgetAlertLevel.EXCEEDED: 1.0,
    })

    def to_dict(self) -> Dict[str, Any]:
        return {
            "token_budget": self.token_budget,
            "cost_budget_usd": self.cost_budget_usd,
            "time_budget_seconds": self.time_budget_seconds,
            "iteration_budget": self.iteration_budget,
            "alert_thresholds": {
                k.value: v for k, v in self.alert_thresholds.items()
            },
        }


@dataclass
class BudgetAlert:
    """Alert when a budget threshold is reached."""
    alert_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    level: BudgetAlertLevel = BudgetAlertLevel.INFO
    message: str = ""
    current_usage: float = 0.0
    budget_limit: float = 0.0
    usage_percent: float = 0.0
    timestamp: datetime = field(default_factory=datetime.utcnow)
    category: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "alert_id": self.alert_id,
            "level": self.level.value,
            "message": self.message,
            "current_usage": round(self.current_usage, 4),
            "budget_limit": round(self.budget_limit, 4),
            "usage_percent": round(self.usage_percent, 2),
            "timestamp": self.timestamp.isoformat(),
            "category": self.category,
        }


class CostTrackerError(Exception):
    """Raised when a cost tracking operation fails."""
    pass


class LoopCostTracker:
    """Tracks token usage and costs for loop iterations.

    Provides per-iteration tracking, budget enforcement, cost estimation,
    and historical analysis. Supports multiple model pricing configurations.

    Usage::

        tracker = LoopCostTracker(
            budget=BudgetConfig(token_budget=100000, cost_budget_usd=5.0),
        )
        tracker.register_model(ModelPricing(model_id="gpt-4", cost_per_1k_input=0.03))
        tracker.record_usage(iteration=0, usage=TokenUsage(prompt_tokens=1000, completion_tokens=500))
        assert tracker.is_over_budget() is False
    """

    def __init__(
        self,
        budget: Optional[BudgetConfig] = None,
        models: Optional[List[ModelPricing]] = None,
    ) -> None:
        self._budget = budget or BudgetConfig()
        self._models: Dict[str, ModelPricing] = {}
        self._step_costs: List[StepCost] = []
        self._total_tokens = 0
        self._total_input_tokens = 0
        self._total_output_tokens = 0
        self._total_cost = 0.0
        self._category_costs: Dict[str, float] = defaultdict(float)
        self._model_costs: Dict[str, float] = defaultdict(float)
        self._alerts: List[BudgetAlert] = []
        self._alert_callbacks: List[Callable[[BudgetAlert], None]] = []
        self._fired_thresholds: Dict[str, bool] = {}
        self._start_time: Optional[datetime] = None
        self._iteration_count = 0
        self._lock = threading.Lock()

        for model in (models or []):
            self.register_model(model)

    @property
    def total_tokens(self) -> int:
        return self._total_tokens

    @property
    def total_cost(self) -> float:
        return self._total_cost

    @property
    def iteration_count(self) -> int:
        return self._iteration_count

    def register_model(self, model: ModelPricing) -> None:
        """Register pricing for a model."""
        self._models[model.model_id] = model
        logger.debug("Registered pricing for model %s", model.model_id)

    def get_model_pricing(self, model_id: str) -> Optional[ModelPricing]:
        return self._models.get(model_id)

    def on_alert(self, callback: Callable[[BudgetAlert], None]) -> None:
        """Register a callback for budget alerts."""
        self._alert_callbacks.append(callback)

    def record_usage(
        self,
        iteration: int,
        usage: TokenUsage,
        model_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> StepCost:
        """Record token usage for a step.

        Args:
            iteration: The iteration number.
            usage: Token usage data.
            model_id: The model used (for pricing).
            metadata: Additional metadata.

        Returns:
            StepCost with the computed cost.
        """
        if model_id is None:
            model_id = usage.model_id
        pricing = self._models.get(model_id)

        input_cost = 0.0
        output_cost = 0.0
        cached_cost = 0.0
        reasoning_cost = 0.0

        if pricing:
            input_cost = (usage.prompt_tokens / 1000.0) * pricing.cost_per_1k_input
            output_cost = (usage.completion_tokens / 1000.0) * pricing.cost_per_1k_output
            if usage.cached_tokens > 0:
                cached_cost = (usage.cached_tokens / 1000.0) * pricing.cost_per_1k_cached
            if usage.reasoning_tokens > 0:
                reasoning_cost = (usage.reasoning_tokens / 1000.0) * pricing.cost_per_1k_reasoning

        total_cost = input_cost + output_cost + cached_cost + reasoning_cost

        step_cost = StepCost(
            iteration=iteration,
            token_usage=usage,
            input_cost=input_cost,
            output_cost=output_cost,
            cached_cost=cached_cost,
            reasoning_cost=reasoning_cost,
            total_cost=total_cost,
            model_id=model_id,
            metadata=metadata or {},
        )

        with self._lock:
            self._step_costs.append(step_cost)
            self._total_tokens += usage.total_tokens
            self._total_input_tokens += usage.prompt_tokens
            self._total_output_tokens += usage.completion_tokens
            self._total_cost += total_cost
            self._model_costs[model_id] += total_cost
            self._iteration_count = max(self._iteration_count, iteration + 1)

        self._check_budget_alerts()
        return step_cost

    def record_cost(
        self,
        iteration: int,
        cost: float,
        category: CostCategory = CostCategory.OTHER,
        model_id: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> StepCost:
        """Record a direct cost without token counting."""
        step_cost = StepCost(
            iteration=iteration,
            total_cost=cost,
            model_id=model_id,
            metadata=metadata or {},
        )

        with self._lock:
            self._step_costs.append(step_cost)
            self._total_cost += cost
            self._category_costs[category.value] += cost
            self._model_costs[model_id] += cost
            self._iteration_count = max(self._iteration_count, iteration + 1)

        self._check_budget_alerts()
        return step_cost

    def is_over_budget(
        self,
        check_tokens: bool = True,
        check_cost: bool = True,
        check_time: bool = True,
        check_iterations: bool = True,
    ) -> bool:
        """Check if any budget is exceeded."""
        if check_tokens and self._total_tokens >= self._budget.token_budget:
            return True
        if check_cost and self._total_cost >= self._budget.cost_budget_usd:
            return True
        if check_time and self._start_time:
            elapsed = (datetime.utcnow() - self._start_time).total_seconds()
            if elapsed >= self._budget.time_budget_seconds:
                return True
        if check_iterations and self._iteration_count >= self._budget.iteration_budget:
            return True
        return False

    def get_budget_usage(self) -> Dict[str, Any]:
        """Get current budget usage as percentages."""
        elapsed = 0.0
        if self._start_time:
            elapsed = (datetime.utcnow() - self._start_time).total_seconds()

        return {
            "tokens": {
                "used": self._total_tokens,
                "budget": self._budget.token_budget,
                "percent": round(
                    (self._total_tokens / self._budget.token_budget * 100)
                    if self._budget.token_budget > 0 else 0, 2
                ),
            },
            "cost": {
                "used": round(self._total_cost, 6),
                "budget": self._budget.cost_budget_usd,
                "percent": round(
                    (self._total_cost / self._budget.cost_budget_usd * 100)
                    if self._budget.cost_budget_usd > 0 else 0, 2
                ),
            },
            "time": {
                "used": round(elapsed, 2),
                "budget": self._budget.time_budget_seconds,
                "percent": round(
                    (elapsed / self._budget.time_budget_seconds * 100)
                    if self._budget.time_budget_seconds > 0 else 0, 2
                ),
            },
            "iterations": {
                "used": self._iteration_count,
                "budget": self._budget.iteration_budget,
                "percent": round(
                    (self._iteration_count / self._budget.iteration_budget * 100)
                    if self._budget.iteration_budget > 0 else 0, 2
                ),
            },
        }

    def get_cost_breakdown(self) -> Dict[str, Any]:
        """Get detailed cost breakdown."""
        return {
            "total_cost_usd": round(self._total_cost, 6),
            "by_model": dict(self._model_costs),
            "by_category": dict(self._category_costs),
            "per_iteration": [s.to_dict() for s in self._step_costs[-20:]],
        }

    def get_token_breakdown(self) -> Dict[str, Any]:
        """Get detailed token breakdown."""
        return {
            "total_tokens": self._total_tokens,
            "input_tokens": self._total_input_tokens,
            "output_tokens": self._total_output_tokens,
            "by_model": self._get_tokens_by_model(),
            "avg_per_iteration": round(
                self._total_tokens / max(self._iteration_count, 1), 2
            ),
        }

    def _get_tokens_by_model(self) -> Dict[str, int]:
        result: Dict[str, int] = defaultdict(int)
        for sc in self._step_costs:
            result[sc.model_id] += sc.token_usage.total_tokens
        return dict(result)

    def _check_budget_alerts(self) -> None:
        """Check and fire budget alerts."""
        usage = self.get_budget_usage()
        for category_name, category_data in usage.items():
            percent = category_data["percent"] / 100.0
            for level, threshold in sorted(
                self._budget.alert_thresholds.items(),
                key=lambda x: x[1],
            ):
                key = f"{category_name}_{level.value}"
                if percent >= threshold and not self._fired_thresholds.get(key, False):
                    self._fired_thresholds[key] = True
                    alert = BudgetAlert(
                        level=level,
                        message=f"{category_name} budget {level.value}: {category_data['percent']}% used",
                        current_usage=category_data["used"],
                        budget_limit=category_data["budget"],
                        usage_percent=category_data["percent"],
                        category=category_name,
                    )
                    self._alerts.append(alert)
                    for cb in self._alert_callbacks:
                        try:
                            cb(alert)
                        except Exception as e:
                            logger.error("Alert callback error: %s", e)
                    if level == BudgetAlertLevel.EXCEEDED:
                        logger.warning("Budget EXCEEDED for %s: %.2f%%",
                                       category_name, category_data["percent"])

    def estimate_cost(
        self,
        prompt_tokens: int,
        completion_tokens: int,
        model_id: str = "",
    ) -> float:
        """Estimate cost for a given token count."""
        pricing = self._models.get(model_id)
        if not pricing:
            return 0.0
        input_cost = (prompt_tokens / 1000.0) * pricing.cost_per_1k_input
        output_cost = (completion_tokens / 1000.0) * pricing.cost_per_1k_output
        return input_cost + output_cost

    def estimate_remaining_budget(self) -> Dict[str, float]:
        """Estimate remaining budget in each category."""
        usage = self.get_budget_usage()
        return {
            "tokens_remaining": max(0, self._budget.token_budget - self._total_tokens),
            "cost_remaining": max(0, self._budget.cost_budget_usd - self._total_cost),
            "iterations_remaining": max(0, self._budget.iteration_budget - self._iteration_count),
        }

    def get_alerts(self, level: Optional[BudgetAlertLevel] = None) -> List[BudgetAlert]:
        """Get budget alerts."""
        if level:
            return [a for a in self._alerts if a.level == level]
        return list(self._alerts)

    def reset_alerts(self) -> None:
        """Reset all alert states and fired flags."""
        self._alerts.clear()
        self._fired_thresholds.clear()

    def start(self) -> None:
        """Start the cost tracker (record start time)."""
        self._start_time = datetime.utcnow()

    def stop(self) -> None:
        """Stop the cost tracker."""
        pass

    def reset(self) -> None:
        """Reset all tracking data."""
        with self._lock:
            self._step_costs.clear()
            self._total_tokens = 0
            self._total_input_tokens = 0
            self._total_output_tokens = 0
            self._total_cost = 0.0
            self._category_costs.clear()
            self._model_costs.clear()
            self._alerts.clear()
            self._fired_thresholds.clear()
            self._start_time = None
            self._iteration_count = 0

    def get_cost_per_iteration(self) -> float:
        """Get average cost per iteration."""
        if self._iteration_count == 0:
            return 0.0
        return self._total_cost / self._iteration_count

    def get_tokens_per_iteration(self) -> float:
        """Get average tokens per iteration."""
        if self._iteration_count == 0:
            return 0.0
        return self._total_tokens / self._iteration_count

    def project_total_cost(self, estimated_iterations: int) -> float:
        """Project total cost based on current average and estimated iterations."""
        avg = self.get_cost_per_iteration()
        return avg * estimated_iterations

    def get_step_cost(self, iteration: int) -> Optional[StepCost]:
        """Get cost data for a specific iteration."""
        for sc in self._step_costs:
            if sc.iteration == iteration:
                return sc
        return None

    def get_cost_history(self, last_n: Optional[int] = None) -> List[Dict[str, Any]]:
        """Get cost history."""
        costs = self._step_costs
        if last_n:
            costs = costs[-last_n:]
        return [sc.to_dict() for sc in costs]

    def get_summary(self) -> Dict[str, Any]:
        """Get a full summary of cost tracking data."""
        return {
            "total_tokens": self._total_tokens,
            "total_cost_usd": round(self._total_cost, 6),
            "iterations": self._iteration_count,
            "avg_cost_per_iteration": round(self.get_cost_per_iteration(), 6),
            "avg_tokens_per_iteration": round(self.get_tokens_per_iteration(), 2),
            "budget_usage": self.get_budget_usage(),
            "budget_remaining": self.estimate_remaining_budget(),
            "model_costs": dict(self._model_costs),
            "alerts_count": len(self._alerts),
            "over_budget": self.is_over_budget(),
            "models_registered": list(self._models.keys()),
        }

    def snapshot(self) -> Dict[str, Any]:
        """Create a serializable snapshot."""
        return {
            "budget": self._budget.to_dict(),
            "models": {k: v.to_dict() for k, v in self._models.items()},
            "total_tokens": self._total_tokens,
            "total_cost": self._total_cost,
            "iteration_count": self._iteration_count,
            "step_costs": [sc.to_dict() for sc in self._step_costs],
            "alerts": [a.to_dict() for a in self._alerts],
            "summary": self.get_summary(),
        }

    def export_json(self) -> str:
        """Export all data as JSON."""
        return json.dumps(self.snapshot(), indent=2, default=str)

    def __repr__(self) -> str:
        return (
            f"LoopCostTracker(tokens={self._total_tokens}, "
            f"cost=${self._total_cost:.4f}, "
            f"iterations={self._iteration_count})"
        )


# Default model pricing for common models
DEFAULT_MODEL_PRICING: List[ModelPricing] = [
    ModelPricing(model_id="gpt-4", cost_per_1k_input=0.03, cost_per_1k_output=0.06),
    ModelPricing(model_id="gpt-4-turbo", cost_per_1k_input=0.01, cost_per_1k_output=0.03),
    ModelPricing(model_id="gpt-4o", cost_per_1k_input=0.005, cost_per_1k_output=0.015),
    ModelPricing(model_id="gpt-4o-mini", cost_per_1k_input=0.00015, cost_per_1k_output=0.0006),
    ModelPricing(model_id="gpt-3.5-turbo", cost_per_1k_input=0.0005, cost_per_1k_output=0.0015),
    ModelPricing(model_id="claude-3-opus", cost_per_1k_input=0.015, cost_per_1k_output=0.075),
    ModelPricing(model_id="claude-3-sonnet", cost_per_1k_input=0.003, cost_per_1k_output=0.015),
    ModelPricing(model_id="claude-3-haiku", cost_per_1k_input=0.00025, cost_per_1k_output=0.00125),
    ModelPricing(model_id="claude-sonnet-4-20250514", cost_per_1k_input=0.003, cost_per_1k_output=0.015),
    ModelPricing(model_id="claude-3-5-sonnet", cost_per_1k_input=0.003, cost_per_1k_output=0.015),
]


def create_cost_tracker_with_defaults(
    budget: Optional[BudgetConfig] = None,
    additional_models: Optional[List[ModelPricing]] = None,
) -> LoopCostTracker:
    """Create a cost tracker pre-loaded with default model pricing."""
    models = list(DEFAULT_MODEL_PRICING)
    if additional_models:
        models.extend(additional_models)
    return LoopCostTracker(budget=budget, models=models)
