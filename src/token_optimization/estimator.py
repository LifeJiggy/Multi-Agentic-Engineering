"""Cost estimation for the Multi-Agent Engineering System.

Provides per-model pricing, pre-execution cost estimation, cost
comparison, budget impact analysis, and optimization recommendations.
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class CostTier(Enum):
    """Cost tier classification."""

    FREE = "free"
    BUDGET = "budget"
    STANDARD = "standard"
    PREMIUM = "premium"
    ENTERPRISE = "enterprise"


@dataclass
class ModelPricing:
    """Pricing information for a single model variant."""

    model_id: str
    input_per_1k_tokens: float
    output_per_1k_tokens: float
    currency: str = "USD"
    tier: CostTier = CostTier.STANDARD
    context_window: int = 128000
    max_output_tokens: Optional[int] = None
    batch_discount: float = 0.0
    provider: str = ""
    effective_date: Optional[datetime] = None
    notes: str = ""

    @property
    def input_per_token(self) -> float:
        return self.input_per_1k_tokens / 1000.0

    @property
    def output_per_token(self) -> float:
        return self.output_per_1k_tokens / 1000.0

    @property
    def avg_cost_per_1k(self) -> float:
        return (self.input_per_1k_tokens + self.output_per_1k_tokens) / 2.0

    @property
    def cost_tier(self) -> CostTier:
        avg = self.avg_cost_per_1k
        if avg <= 0.001:
            return CostTier.FREE
        if avg <= 0.01:
            return CostTier.BUDGET
        if avg <= 0.05:
            return CostTier.STANDARD
        if avg <= 0.30:
            return CostTier.PREMIUM
        return CostTier.ENTERPRISE


@dataclass
class CostEstimate:
    """Result of a cost estimation operation."""

    model: str
    prompt_tokens: int
    completion_tokens: int
    input_cost: float
    output_cost: float
    total_cost: float
    currency: str = "USD"
    tier: CostTier = CostTier.STANDARD
    timestamp: datetime = field(default_factory=datetime.utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def cost_per_token(self) -> float:
        return self.total_cost / self.total_tokens if self.total_tokens > 0 else 0.0


@dataclass
class ComparisonRow:
    """One model's side in a cost comparison."""

    model: str
    prompt_tokens: int
    completion_tokens: int
    estimated_cost: float
    tier: CostTier
    cost_per_1k_input: float
    cost_per_1k_output: float
    context_window: int

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass
class CostComparison:
    """Side-by-side cost comparison across models."""

    prompt_tokens: int
    completion_tokens: int
    models: List[ComparisonRow]
    cheapest_model: str = ""
    most_expensive_model: str = ""
    timestamp: datetime = field(default_factory=datetime.utcnow)

    @property
    def cheapest_cost(self) -> float:
        if not self.models:
            return 0.0
        return min(m.estimated_cost for m in self.models)

    @property
    def most_expensive_cost(self) -> float:
        if not self.models:
            return 0.0
        return max(m.estimated_cost for m in self.models)

    @property
    def savings_pct(self) -> float:
        if self.most_expensive_cost == 0:
            return 0.0
        return (
            (self.most_expensive_cost - self.cheapest_cost)
            / self.most_expensive_cost
            * 100
        )


@dataclass
class BudgetImpact:
    """Analysis of how an operation would impact the remaining budget."""

    model: str
    estimated_cost: float
    remaining_budget: float
    projected_remaining: float
    utilization_after: float
    will_exceed: bool
    headroom_tokens: int
    recommendation: str


@dataclass
class OptimizationRecommendation:
    """A cost-optimization suggestion."""

    category: str
    description: str
    estimated_savings_pct: float
    estimated_savings_usd: float
    current_model: str
    recommended_model: Optional[str] = None
    priority: str = "medium"
    details: str = ""


DEFAULT_MODEL_PRICING: Dict[str, ModelPricing] = {
    "gpt-4o": ModelPricing(
        model_id="gpt-4o",
        input_per_1k_tokens=0.0025,
        output_per_1k_tokens=0.01,
        tier=CostTier.STANDARD,
        context_window=128000,
        provider="openai",
    ),
    "gpt-4o-mini": ModelPricing(
        model_id="gpt-4o-mini",
        input_per_1k_tokens=0.00015,
        output_per_1k_tokens=0.0006,
        tier=CostTier.BUDGET,
        context_window=128000,
        provider="openai",
    ),
    "gpt-4-turbo": ModelPricing(
        model_id="gpt-4-turbo",
        input_per_1k_tokens=0.01,
        output_per_1k_tokens=0.03,
        tier=CostTier.PREMIUM,
        context_window=128000,
        provider="openai",
    ),
    "gpt-3.5-turbo": ModelPricing(
        model_id="gpt-3.5-turbo",
        input_per_1k_tokens=0.0005,
        output_per_1k_tokens=0.0015,
        tier=CostTier.BUDGET,
        context_window=4096,
        provider="openai",
    ),
    "claude-3-opus": ModelPricing(
        model_id="claude-3-opus",
        input_per_1k_tokens=0.015,
        output_per_1k_tokens=0.075,
        tier=CostTier.ENTERPRISE,
        context_window=200000,
        provider="anthropic",
    ),
    "claude-3-sonnet": ModelPricing(
        model_id="claude-3-sonnet",
        input_per_1k_tokens=0.003,
        output_per_1k_tokens=0.015,
        tier=CostTier.STANDARD,
        context_window=200000,
        provider="anthropic",
    ),
    "claude-3-haiku": ModelPricing(
        model_id="claude-3-haiku",
        input_per_1k_tokens=0.00025,
        output_per_1k_tokens=0.00125,
        tier=CostTier.BUDGET,
        context_window=200000,
        provider="anthropic",
    ),
    "claude-3.5-sonnet": ModelPricing(
        model_id="claude-3.5-sonnet",
        input_per_1k_tokens=0.003,
        output_per_1k_tokens=0.015,
        tier=CostTier.STANDARD,
        context_window=200000,
        provider="anthropic",
    ),
    "claude-3.5-haiku": ModelPricing(
        model_id="claude-3.5-haiku",
        input_per_1k_tokens=0.001,
        output_per_1k_tokens=0.005,
        tier=CostTier.BUDGET,
        context_window=200000,
        provider="anthropic",
    ),
    "gemini-pro": ModelPricing(
        model_id="gemini-pro",
        input_per_1k_tokens=0.00025,
        output_per_1k_tokens=0.0005,
        tier=CostTier.BUDGET,
        context_window=32768,
        provider="google",
    ),
    "gemini-1.5-pro": ModelPricing(
        model_id="gemini-1.5-pro",
        input_per_1k_tokens=0.00125,
        output_per_1k_tokens=0.005,
        tier=CostTier.STANDARD,
        context_window=2097152,
        provider="google",
    ),
    "gemini-1.5-flash": ModelPricing(
        model_id="gemini-1.5-flash",
        input_per_1k_tokens=0.000075,
        output_per_1k_tokens=0.0003,
        tier=CostTier.FREE,
        context_window=1048576,
        provider="google",
    ),
    "llama-3.1-8b": ModelPricing(
        model_id="llama-3.1-8b",
        input_per_1k_tokens=0.0001,
        output_per_1k_tokens=0.0001,
        tier=CostTier.FREE,
        context_window=131072,
        provider="meta",
    ),
    "llama-3.1-70b": ModelPricing(
        model_id="llama-3.1-70b",
        input_per_1k_tokens=0.00088,
        output_per_1k_tokens=0.00088,
        tier=CostTier.BUDGET,
        context_window=131072,
        provider="meta",
    ),
    "llama-3.1-405b": ModelPricing(
        model_id="llama-3.1-405b",
        input_per_1k_tokens=0.003,
        output_per_1k_tokens=0.003,
        tier=CostTier.STANDARD,
        context_window=131072,
        provider="meta",
    ),
    "mistral-7b": ModelPricing(
        model_id="mistral-7b",
        input_per_1k_tokens=0.0001,
        output_per_1k_tokens=0.0001,
        tier=CostTier.FREE,
        context_window=32768,
        provider="mistral",
    ),
    "mistral-large": ModelPricing(
        model_id="mistral-large",
        input_per_1k_tokens=0.002,
        output_per_1k_tokens=0.006,
        tier=CostTier.STANDARD,
        context_window=128000,
        provider="mistral",
    ),
    "mixtral-8x7b": ModelPricing(
        model_id="mixtral-8x7b",
        input_per_1k_tokens=0.00024,
        output_per_1k_tokens=0.00024,
        tier=CostTier.BUDGET,
        context_window=32768,
        provider="mistral",
    ),
    "deepseek-chat": ModelPricing(
        model_id="deepseek-chat",
        input_per_1k_tokens=0.00014,
        output_per_1k_tokens=0.00028,
        tier=CostTier.BUDGET,
        context_window=128000,
        provider="deepseek",
    ),
    "deepseek-coder": ModelPricing(
        model_id="deepseek-coder",
        input_per_1k_tokens=0.00014,
        output_per_1k_tokens=0.00028,
        tier=CostTier.BUDGET,
        context_window=128000,
        provider="deepseek",
    ),
    "qwen-turbo": ModelPricing(
        model_id="qwen-turbo",
        input_per_1k_tokens=0.0003,
        output_per_1k_tokens=0.0006,
        tier=CostTier.BUDGET,
        context_window=128000,
        provider="alibaba",
    ),
    "command-r-plus": ModelPricing(
        model_id="command-r-plus",
        input_per_1k_tokens=0.0025,
        output_per_1k_tokens=0.01,
        tier=CostTier.STANDARD,
        context_window=128000,
        provider="cohere",
    ),
}


class ModelCostEstimator:
    """Estimates and compares costs across models, tracks spending,
    and provides optimization recommendations.

    Thread-safe: all shared state is protected by a reentrant lock.
    """

    def __init__(
        self,
        custom_pricing: Optional[Dict[str, ModelPricing]] = None,
        default_currency: str = "USD",
    ) -> None:
        self._pricing: Dict[str, ModelPricing] = dict(DEFAULT_MODEL_PRICING)
        if custom_pricing:
            self._pricing.update(custom_pricing)
        self._default_currency = default_currency
        self._lock = threading.RLock()
        self._estimate_history: deque[CostEstimate] = deque(maxlen=5000)
        self._total_spent: float = 0.0
        self._spend_by_model: Dict[str, float] = {}
        logger.info(
            "ModelCostEstimator initialized with %d models",
            len(self._pricing),
        )

    # ---- Pricing management ----

    def register_pricing(self, pricing: ModelPricing) -> None:
        """Register or update pricing for a model."""
        with self._lock:
            self._pricing[pricing.model_id] = pricing
        logger.info(
            "Pricing registered for %s (in=%.6f, out=%.6f)",
            pricing.model_id,
            pricing.input_per_1k_tokens,
            pricing.output_per_1k_tokens,
        )

    def get_pricing(self, model: str) -> Optional[ModelPricing]:
        """Return pricing info for *model*, or None if unknown."""
        with self._lock:
            return self._pricing.get(model)

    def list_models(self) -> List[str]:
        """Return all known model IDs."""
        with self._lock:
            return list(self._pricing.keys())

    def list_by_tier(self, tier: CostTier) -> List[ModelPricing]:
        """Return models matching the given cost tier."""
        with self._lock:
            return [p for p in self._pricing.values() if p.tier == tier]

    def cheapest_models(
        self, limit: int = 5
    ) -> List[ModelPricing]:
        """Return the cheapest models by average cost per 1k tokens."""
        with self._lock:
            sorted_p = sorted(
                self._pricing.values(), key=lambda p: p.avg_cost_per_1k
            )
            return sorted_p[:limit]

    # ---- Estimation ----

    def estimate(
        self,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        **metadata: Any,
    ) -> CostEstimate:
        """Estimate the cost of a model invocation."""
        pricing = self._pricing.get(model)
        if pricing is None:
            logger.warning("Unknown model for estimation: %s", model)
            pricing = ModelPricing(
                model_id=model,
                input_per_1k_tokens=0.01,
                output_per_1k_tokens=0.03,
                tier=CostTier.STANDARD,
            )
        input_cost = (prompt_tokens / 1000.0) * pricing.input_per_1k_tokens
        output_cost = (completion_tokens / 1000.0) * pricing.output_per_1k_tokens
        total = input_cost + output_cost
        if pricing.batch_discount > 0:
            total *= 1.0 - pricing.batch_discount
        estimate = CostEstimate(
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            input_cost=input_cost,
            output_cost=output_cost,
            total_cost=total,
            currency=pricing.currency,
            tier=pricing.tier,
            metadata=metadata,
        )
        with self._lock:
            self._estimate_history.append(estimate)
        logger.debug(
            "Cost estimate: model=%s prompt=%d completion=%d cost=%.6f",
            model,
            prompt_tokens,
            completion_tokens,
            total,
        )
        return estimate

    def estimate_from_text(
        self,
        model: str,
        prompt_text: str,
        estimated_output_tokens: int = 1000,
    ) -> CostEstimate:
        """Estimate cost from raw text (auto-counts prompt tokens)."""
        prompt_tokens = self._estimate_tokens(prompt_text)
        return self.estimate(model, prompt_tokens, estimated_output_tokens)

    def record_spend(
        self,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
    ) -> CostEstimate:
        """Record actual spend (after an API call) and track totals."""
        est = self.estimate(model, prompt_tokens, completion_tokens)
        with self._lock:
            self._total_spent += est.total_cost
            self._spend_by_model[model] = (
                self._spend_by_model.get(model, 0.0) + est.total_cost
            )
        return est

    # ---- Comparison ----

    def compare(
        self,
        prompt_tokens: int,
        completion_tokens: int,
        models: Optional[List[str]] = None,
    ) -> CostComparison:
        """Compare costs across multiple models for the same operation."""
        if models is None:
            models = list(self._pricing.keys())
        rows: List[ComparisonRow] = []
        for model in models:
            est = self.estimate(model, prompt_tokens, completion_tokens)
            pricing = self._pricing.get(model)
            rows.append(
                ComparisonRow(
                    model=model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    estimated_cost=est.total_cost,
                    tier=est.tier,
                    cost_per_1k_input=pricing.input_per_1k_tokens if pricing else 0.0,
                    cost_per_1k_output=pricing.output_per_1k_tokens if pricing else 0.0,
                    context_window=pricing.context_window if pricing else 0,
                )
            )
        rows.sort(key=lambda r: r.estimated_cost)
        comparison = CostComparison(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            models=rows,
            cheapest_model=rows[0].model if rows else "",
            most_expensive_model=rows[-1].model if rows else "",
        )
        logger.info(
            "Cost comparison: %d models, cheapest=%s (%.6f), most_expensive=%s (%.6f)",
            len(rows),
            comparison.cheapest_model,
            comparison.cheapest_cost,
            comparison.most_expensive_model,
            comparison.most_expensive_cost,
        )
        return comparison

    # ---- Budget impact ----

    def analyze_budget_impact(
        self,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        remaining_budget_usd: float,
        token_budget_remaining: int = 0,
    ) -> BudgetImpact:
        """Analyze how an operation would impact the remaining budget."""
        est = self.estimate(model, prompt_tokens, completion_tokens)
        projected = remaining_budget_usd - est.total_cost
        will_exceed = projected < 0
        pricing = self._pricing.get(model)
        cost_per_token = (
            (pricing.input_per_1k_tokens + pricing.output_per_1k_tokens) / 2000.0
            if pricing
            else 0.00002
        )
        headroom = int(remaining_budget_usd / cost_per_token) if cost_per_token > 0 else 0
        if will_exceed:
            rec = (
                f"Operation will exceed budget by ${abs(projected):.6f}. "
                f"Consider using a cheaper model or reducing token usage."
            )
        elif projected < remaining_budget_usd * 0.2:
            rec = (
                f"Budget will be low after this operation "
                f"(${projected:.6f} remaining). Monitor closely."
            )
        else:
            rec = (
                f"Budget headroom is sufficient. "
                f"${projected:.6f} will remain after this operation."
            )
        return BudgetImpact(
            model=model,
            estimated_cost=est.total_cost,
            remaining_budget=remaining_budget_usd,
            projected_remaining=max(0.0, projected),
            utilization_after=(
                ((remaining_budget_usd - est.total_cost) / remaining_budget_usd * 100)
                if remaining_budget_usd > 0
                else 100.0
            ),
            will_exceed=will_exceed,
            headroom_tokens=headroom,
            recommendation=rec,
        )

    # ---- Optimization recommendations ----

    def recommend(
        self,
        current_model: str,
        prompt_tokens: int,
        completion_tokens: int,
        remaining_budget_usd: float,
        quality_threshold: float = 0.8,
    ) -> List[OptimizationRecommendation]:
        """Generate cost-optimization recommendations."""
        recommendations: List[OptimizationRecommendation] = []
        current_cost = self.estimate(
            current_model, prompt_tokens, completion_tokens
        ).total_cost

        for model_id, pricing in self._pricing.items():
            if model_id == current_model:
                continue
            alt_cost = self.estimate(
                model_id, prompt_tokens, completion_tokens
            ).total_cost
            if alt_cost < current_cost:
                savings = current_cost - alt_cost
                savings_pct = (savings / current_cost * 100) if current_cost > 0 else 0
                recommendations.append(
                    OptimizationRecommendation(
                        category="model_downgrade",
                        description=(
                            f"Switch from {current_model} to {model_id} "
                            f"to save ${savings:.6f} per request"
                        ),
                        estimated_savings_pct=savings_pct,
                        estimated_savings_usd=savings,
                        current_model=current_model,
                        recommended_model=model_id,
                        priority="high" if savings_pct > 50 else "medium" if savings_pct > 20 else "low",
                        details=(
                            f"Current tier: {self._pricing.get(current_model, pricing).tier.value}, "
                            f"Proposed tier: {pricing.tier.value}"
                        ),
                    )
                )

        if prompt_tokens > 10000:
            compression_savings = current_cost * 0.3
            recommendations.append(
                OptimizationRecommendation(
                    category="prompt_compression",
                    description=(
                        f"Compress prompt from {prompt_tokens} tokens to reduce costs. "
                        f"Estimated 30% token reduction."
                    ),
                    estimated_savings_pct=30.0,
                    estimated_savings_usd=compression_savings,
                    current_model=current_model,
                    priority="medium",
                    details="Use context compression or prompt optimization techniques.",
                )
            )

        if completion_tokens > 4000:
            truncation_savings = current_cost * 0.15
            recommendations.append(
                OptimizationRecommendation(
                    category="output_truncation",
                    description=(
                        f"Limit completion from {completion_tokens} tokens. "
                        f"Estimated 15% cost reduction."
                    ),
                    estimated_savings_pct=15.0,
                    estimated_savings_usd=truncation_savings,
                    current_model=current_model,
                    priority="low",
                    details="Set max_tokens to reduce completion cost.",
                )
            )

        recommendations.sort(key=lambda r: r.estimated_savings_pct, reverse=True)
        return recommendations

    # ---- Historical spend ----

    def total_spent(self) -> float:
        """Total recorded spend in USD."""
        with self._lock:
            return self._total_spent

    def spend_by_model(self) -> Dict[str, float]:
        """Per-model spend breakdown."""
        with self._lock:
            return dict(self._spend_by_model)

    def get_estimate_history(
        self,
        model: Optional[str] = None,
        limit: int = 100,
    ) -> List[CostEstimate]:
        """Return recent cost estimates, newest first."""
        with self._lock:
            results: List[CostEstimate] = []
            for est in reversed(self._estimate_history):
                if model and est.model != model:
                    continue
                results.append(est)
                if len(results) >= limit:
                    break
            return results

    def summary(self) -> Dict[str, Any]:
        """Return a comprehensive cost summary."""
        with self._lock:
            return {
                "total_spent_usd": self._total_spent,
                "spend_by_model": dict(self._spend_by_model),
                "registered_models": len(self._pricing),
                "estimates_tracked": len(self._estimate_history),
            }

    # ---- Internal ----

    def _estimate_tokens(self, text: str) -> int:
        """Estimate token count from text length."""
        if not text:
            return 0
        char_based = len(text) / 3.8
        word_based = len(text.split()) * 1.3
        return max(1, int((char_based + word_based) / 2))


def quick_estimate(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> float:
    """Quick cost estimate for a single invocation.

    Returns the estimated cost in USD.
    """
    estimator = ModelCostEstimator()
    return estimator.estimate(model, prompt_tokens, completion_tokens).total_cost


def find_cheapest_model(
    prompt_tokens: int,
    completion_tokens: int,
    min_context_window: int = 0,
    tier: Optional[CostTier] = None,
) -> Optional[ModelPricing]:
    """Find the cheapest model that fits the constraints."""
    estimator = ModelCostEstimator()
    candidates = list(estimator._pricing.values())
    if min_context_window > 0:
        candidates = [p for p in candidates if p.context_window >= min_context_window]
    if tier is not None:
        candidates = [p for p in candidates if p.tier == tier]
    if not candidates:
        return None
    return min(candidates, key=lambda p: p.avg_cost_per_1k)
