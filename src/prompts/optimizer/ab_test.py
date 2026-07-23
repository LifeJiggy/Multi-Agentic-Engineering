"""
A/B Testing Framework for the Multi-Agent Engineering System.

Provides prompt variant comparison, statistical significance calculation,
winner selection, and test result reporting.

Example usage::

    runner = ABTestRunner()
    test = runner.create_test("greeting_v2", variants=[
        ABVariant("control", "Hello {{name}}!"),
        ABVariant("treatment", "Hi {{name}}, welcome aboard!"),
    ])
    runner.record_result(test.test_id, "control", score=0.8)
    winner = runner.analyze(test.test_id)
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import random
import threading
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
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

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums & Constants
# ---------------------------------------------------------------------------


class TestStatus(Enum):
    """Status of an A/B test."""

    DRAFT = "draft"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class SignificanceLevel(Enum):
    """Statistical significance thresholds."""

    P01 = 0.01
    P05 = 0.05
    P10 = 0.10


class WinnerMethod(Enum):
    """Method for selecting the winning variant."""

    HIGHEST_MEAN = "highest_mean"
    HIGHEST_MEDIAN = "highest_median"
    STATISTICAL_SIGNIFICANCE = "statistical_significance"
    BAYESIAN = "bayesian"
    MULTI_ARMED_BANDIT = "multi_armed_bandit"


# ---------------------------------------------------------------------------
# Statistical Helpers
# ---------------------------------------------------------------------------


def _mean(values: List[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _median(values: List[float]) -> float:
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    if n % 2 == 0:
        return (sorted_vals[n // 2 - 1] + sorted_vals[n // 2]) / 2
    return sorted_vals[n // 2]


def _stddev(values: List[float]) -> float:
    if len(values) < 2:
        return 0.0
    m = _mean(values)
    variance = sum((x - m) ** 2 for x in values) / (len(values) - 1)
    return math.sqrt(variance)


def _welch_t_test(a: List[float], b: List[float]) -> Tuple[float, float]:
    """Welch's t-test for unequal variances. Returns (t_stat, approximate p-value)."""
    if len(a) < 2 or len(b) < 2:
        return 0.0, 1.0
    mean_a, mean_b = _mean(a), _mean(b)
    var_a, var_b = _stddev(a) ** 2, _stddev(b) ** 2
    n_a, n_b = len(a), len(b)
    se = math.sqrt(var_a / n_a + var_b / n_b) if (var_a / n_a + var_b / n_b) > 0 else 1e-10
    t_stat = (mean_a - mean_b) / se
    df_num = (var_a / n_a + var_b / n_b) ** 2
    df_den = (var_a / n_a) ** 2 / (n_a - 1) + (var_b / n_b) ** 2 / (n_b - 1)
    df = df_num / df_den if df_den > 0 else 1
    p_value = _approximate_p_value(abs(t_stat), df)
    return t_stat, p_value


def _approximate_p_value(t: float, df: float) -> float:
    """Approximate p-value using the t-distribution."""
    x = df / (df + t * t)
    if x >= 1.0:
        return 1.0
    if x <= 0.0:
        return 0.0
    a = df / 2
    b = 0.5
    p = _regularised_beta(a, b, x)
    return min(1.0, max(0.0, p))


def _regularised_beta(a: float, b: float, x: float) -> float:
    """Regularised incomplete beta function approximation."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    if a <= 0 or b <= 0:
        return 0.0
    lbeta = math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)
    front = math.exp(math.log(x) * a + math.log(1 - x) * b - lbeta) / a
    f = 1.0
    c = 1.0
    d = 0.0
    for i in range(200):
        m = i // 2 + 1
        numerator: float
        if i == 0:
            numerator = 1.0
        elif i % 2 == 0:
            numerator = m * (b - m) * x / ((a + 2 * m - 2) * (a + 2 * m - 1))
        else:
            numerator = -(a + m - 1) * (a + b + m - 1) * x / ((a + 2 * m - 1) * (a + 2 * m))
        d = 1.0 + numerator * d
        if abs(d) < 1e-30:
            d = 1e-30
        d = 1.0 / d
        c = 1.0 + numerator / c
        if abs(c) < 1e-30:
            c = 1e-30
        f *= d * c
    return front * (f - 1.0)


def _cohens_d(a: List[float], b: List[float]) -> float:
    """Effect size (Cohen's d) between two groups."""
    if len(a) < 2 or len(b) < 2:
        return 0.0
    mean_a, mean_b = _mean(a), _mean(b)
    pooled_std = math.sqrt(
        ((len(a) - 1) * _stddev(a) ** 2 + (len(b) - 1) * _stddev(b) ** 2)
        / (len(a) + len(b) - 2)
    )
    if pooled_std == 0:
        return 0.0
    return (mean_a - mean_b) / pooled_std


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class ABVariant:
    """A variant in an A/B test."""

    name: str
    prompt_template: str
    description: str = ""
    weight: float = 1.0
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def token_estimate(self) -> int:
        return max(1, len(self.prompt_template) // 4)


@dataclass
class VariantResult:
    """Aggregated results for a single variant."""

    variant_name: str
    scores: List[float] = field(default_factory=list)
    latencies_ms: List[float] = field(default_factory=list)
    token_counts: List[int] = field(default_factory=list)
    error_count: int = 0
    sample_count: int = 0

    @property
    def mean_score(self) -> float:
        return _mean(self.scores) if self.scores else 0.0

    @property
    def median_score(self) -> float:
        return _median(self.scores) if self.scores else 0.0

    @property
    def stddev_score(self) -> float:
        return _stddev(self.scores) if self.scores else 0.0

    @property
    def mean_latency(self) -> float:
        return _mean(self.latencies_ms) if self.latencies_ms else 0.0

    @property
    def mean_tokens(self) -> float:
        return _mean(self.token_counts) if self.token_counts else 0.0

    @property
    def error_rate(self) -> float:
        total = self.sample_count + self.error_count
        return self.error_count / total if total > 0 else 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "variant_name": self.variant_name,
            "sample_count": self.sample_count,
            "mean_score": round(self.mean_score, 4),
            "median_score": round(self.median_score, 4),
            "stddev_score": round(self.stddev_score, 4),
            "mean_latency_ms": round(self.mean_latency, 2),
            "mean_tokens": round(self.mean_tokens, 1),
            "error_rate": round(self.error_rate, 4),
            "error_count": self.error_count,
        }


@dataclass
class SignificanceResult:
    """Result of a statistical significance test."""

    variant_a: str
    variant_b: str
    t_statistic: float
    p_value: float
    significant: bool
    effect_size: float
    confidence_level: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "variant_a": self.variant_a,
            "variant_b": self.variant_b,
            "t_statistic": round(self.t_statistic, 4),
            "p_value": round(self.p_value, 6),
            "significant": self.significant,
            "effect_size": round(self.effect_size, 4),
            "confidence_level": self.confidence_level,
        }


@dataclass
class TestResult:
    """Complete result of an A/B test analysis."""

    test_id: str
    test_name: str
    status: TestStatus
    variant_results: Dict[str, VariantResult]
    winner: Optional[str] = None
    significance_tests: List[SignificanceResult] = field(default_factory=list)
    recommendation: str = ""
    analysis_time_ms: float = 0.0
    total_samples: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "test_id": self.test_id,
            "test_name": self.test_name,
            "status": self.status.value,
            "winner": self.winner,
            "total_samples": self.total_samples,
            "recommendation": self.recommendation,
            "analysis_time_ms": round(self.analysis_time_ms, 2),
            "variants": {
                name: vr.to_dict() for name, vr in self.variant_results.items()
            },
            "significance_tests": [st.to_dict() for st in self.significance_tests],
        }


@dataclass
class ABTest:
    """An A/B test definition."""

    test_id: str
    name: str
    variants: List[ABVariant]
    status: TestStatus = TestStatus.DRAFT
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    ended_at: Optional[float] = None
    description: str = ""
    min_samples_per_variant: int = 30
    significance_level: float = 0.05
    winner_method: WinnerMethod = WinnerMethod.STATISTICAL_SIGNIFICANCE
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def variant_names(self) -> List[str]:
        return [v.name for v in self.variants]

    @property
    def duration_seconds(self) -> float:
        if self.started_at is None:
            return 0.0
        end = self.ended_at or time.time()
        return end - self.started_at


# ---------------------------------------------------------------------------
# ABTestRunner
# ---------------------------------------------------------------------------


class ABTestRunner:
    """Manages A/B tests, records results, and analyses outcomes.

    Args:
        default_significance: Default significance level.
        default_winner_method: Default winner selection method.
    """

    def __init__(
        self,
        default_significance: float = 0.05,
        default_winner_method: WinnerMethod = WinnerMethod.STATISTICAL_SIGNIFICANCE,
    ) -> None:
        self._tests: Dict[str, ABTest] = {}
        self._results: Dict[str, Dict[str, VariantResult]] = {}
        self._sample_log: Dict[str, List[Dict[str, Any]]] = {}
        self._default_significance = default_significance
        self._default_winner_method = default_winner_method
        self._lock = threading.Lock()
        logger.info("ABTestRunner initialised (alpha=%.2f)", default_significance)

    # -- Test management ----------------------------------------------------

    def create_test(
        self,
        name: str,
        variants: List[ABVariant],
        *,
        description: str = "",
        min_samples_per_variant: int = 30,
        significance_level: Optional[float] = None,
        winner_method: Optional[WinnerMethod] = None,
    ) -> ABTest:
        """Create a new A/B test."""
        with self._lock:
            test_id = hashlib.sha256(f"{name}:{time.time()}".encode()).hexdigest()[:12]
            test = ABTest(
                test_id=test_id,
                name=name,
                variants=variants,
                description=description,
                min_samples_per_variant=min_samples_per_variant,
                significance_level=significance_level or self._default_significance,
                winner_method=winner_method or self._default_winner_method,
            )
            self._tests[test_id] = test
            self._results[test_id] = {v.name: VariantResult(variant_name=v.name) for v in variants}
            self._sample_log[test_id] = []
            logger.info(
                "AB test '%s' created (id=%s, %d variants)",
                name,
                test_id,
                len(variants),
            )
            return test

    def get_test(self, test_id: str) -> Optional[ABTest]:
        return self._tests.get(test_id)

    def list_tests(self, status: Optional[TestStatus] = None) -> List[str]:
        if status:
            return [t.test_id for t in self._tests.values() if t.status == status]
        return list(self._tests.keys())

    def delete_test(self, test_id: str) -> bool:
        removed = self._tests.pop(test_id, None)
        if removed:
            self._results.pop(test_id, None)
            self._sample_log.pop(test_id, None)
        return removed is not None

    def start_test(self, test_id: str) -> bool:
        test = self._tests.get(test_id)
        if test is None or test.status not in (TestStatus.DRAFT, TestStatus.PAUSED):
            return False
        test.status = TestStatus.RUNNING
        test.started_at = time.time()
        logger.info("AB test '%s' started", test.name)
        return True

    def pause_test(self, test_id: str) -> bool:
        test = self._tests.get(test_id)
        if test is None or test.status != TestStatus.RUNNING:
            return False
        test.status = TestStatus.PAUSED
        logger.info("AB test '%s' paused", test.name)
        return True

    def stop_test(self, test_id: str) -> bool:
        test = self._tests.get(test_id)
        if test is None:
            return False
        test.status = TestStatus.COMPLETED
        test.ended_at = time.time()
        logger.info("AB test '%s' stopped", test.name)
        return True

    # -- Result recording ---------------------------------------------------

    def record_result(
        self,
        test_id: str,
        variant_name: str,
        *,
        score: float,
        latency_ms: float = 0.0,
        tokens: int = 0,
        error: bool = False,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Record a single result for a variant."""
        test = self._tests.get(test_id)
        if test is None:
            logger.warning("Test '%s' not found", test_id)
            return False

        variant_results = self._results.get(test_id)
        if variant_results is None or variant_name not in variant_results:
            logger.warning("Variant '%s' not found in test '%s'", variant_name, test_id)
            return False

        vr = variant_results[variant_name]
        if error:
            vr.error_count += 1
        else:
            vr.scores.append(score)
            if latency_ms > 0:
                vr.latencies_ms.append(latency_ms)
            if tokens > 0:
                vr.token_counts.append(tokens)
        vr.sample_count += 1

        self._sample_log[test_id].append({
            "variant": variant_name,
            "score": score,
            "latency_ms": latency_ms,
            "tokens": tokens,
            "error": error,
            "timestamp": time.time(),
            "metadata": metadata or {},
        })

        return True

    def record_batch(
        self,
        test_id: str,
        results: List[Dict[str, Any]],
    ) -> int:
        """Record multiple results at once. Returns count of successful records."""
        count = 0
        for r in results:
            if self.record_result(
                test_id,
                r["variant"],
                score=r.get("score", 0.0),
                latency_ms=r.get("latency_ms", 0.0),
                tokens=r.get("tokens", 0),
                error=r.get("error", False),
                metadata=r.get("metadata"),
            ):
                count += 1
        return count

    # -- Analysis -----------------------------------------------------------

    def analyze(self, test_id: str) -> TestResult:
        """Analyse the test results and determine a winner."""
        start = time.monotonic()
        test = self._tests.get(test_id)
        if test is None:
            raise ValueError(f"Test '{test_id}' not found")

        variant_results = self._results.get(test_id, {})
        significance_tests: List[SignificanceResult] = []
        winner: Optional[str] = None

        variant_names = list(variant_results.keys())
        for i in range(len(variant_names)):
            for j in range(i + 1, len(variant_names)):
                vr_a = variant_results[variant_names[i]]
                vr_b = variant_results[variant_names[j]]
                if len(vr_a.scores) >= 2 and len(vr_b.scores) >= 2:
                    t_stat, p_val = _welch_t_test(vr_a.scores, vr_b.scores)
                    sig_result = SignificanceResult(
                        variant_a=variant_names[i],
                        variant_b=variant_names[j],
                        t_statistic=t_stat,
                        p_value=p_val,
                        significant=p_val < test.significance_level,
                        effect_size=_cohens_d(vr_a.scores, vr_b.scores),
                        confidence_level=1.0 - test.significance_level,
                    )
                    significance_tests.append(sig_result)

        winner = self._select_winner(test, variant_results, significance_tests)

        total_samples = sum(vr.sample_count for vr in variant_results.values())
        elapsed_ms = (time.monotonic() - start) * 1000

        recommendation = self._build_recommendation(
            winner, variant_results, significance_tests, test
        )

        if test.status == TestStatus.RUNNING and winner:
            enough_samples = all(
                vr.sample_count >= test.min_samples_per_variant
                for vr in variant_results.values()
            )
            has_significant = any(st.significant for st in significance_tests)
            if enough_samples and has_significant:
                test.status = TestStatus.COMPLETED
                test.ended_at = time.time()

        return TestResult(
            test_id=test_id,
            test_name=test.name,
            status=test.status,
            variant_results=variant_results,
            winner=winner,
            significance_tests=significance_tests,
            recommendation=recommendation,
            analysis_time_ms=elapsed_ms,
            total_samples=total_samples,
        )

    def _select_winner(
        self,
        test: ABTest,
        variant_results: Dict[str, VariantResult],
        significance_tests: List[SignificanceResult],
    ) -> Optional[str]:
        """Select the winning variant."""
        method = test.winner_method
        if method == WinnerMethod.HIGHEST_MEAN:
            best_name = None
            best_score = -float("inf")
            for name, vr in variant_results.items():
                if vr.mean_score > best_score and vr.sample_count > 0:
                    best_score = vr.mean_score
                    best_name = name
            return best_name

        if method == WinnerMethod.HIGHEST_MEDIAN:
            best_name = None
            best_score = -float("inf")
            for name, vr in variant_results.items():
                if vr.median_score > best_score and vr.sample_count > 0:
                    best_score = vr.median_score
                    best_name = name
            return best_name

        if method == WinnerMethod.STATISTICAL_SIGNIFICANCE:
            return self._winner_by_significance(variant_results, significance_tests, test)

        if method == WinnerMethod.MULTI_ARMED_BANDIT:
            return self._winner_by_ucb(variant_results)

        best_name = None
        best_score = -float("inf")
        for name, vr in variant_results.items():
            if vr.mean_score > best_score and vr.sample_count > 0:
                best_score = vr.mean_score
                best_name = name
        return best_name

    def _winner_by_significance(
        self,
        variant_results: Dict[str, VariantResult],
        significance_tests: List[SignificanceResult],
        test: ABTest,
    ) -> Optional[str]:
        """Select winner based on statistical significance."""
        names = list(variant_results.keys())
        if len(names) < 2:
            return names[0] if names else None

        scores = {name: 0 for name in names}
        for st in significance_tests:
            if st.significant:
                if st.t_statistic > 0:
                    scores[st.variant_a] += 1
                else:
                    scores[st.variant_b] += 1

        if all(s == 0 for s in scores.values()):
            return max(names, key=lambda n: variant_results[n].mean_score)

        return max(scores, key=scores.get)  # type: ignore

    def _winner_by_ucb(self, variant_results: Dict[str, VariantResult]) -> Optional[str]:
        """Upper Confidence Bound selection."""
        total_pulls = sum(vr.sample_count for vr in variant_results.values())
        if total_pulls == 0:
            return None

        best_name = None
        best_ucb = -float("inf")
        for name, vr in variant_results.items():
            if vr.sample_count == 0:
                return name
            mean_reward = vr.mean_score
            exploration = math.sqrt(2 * math.log(total_pulls) / vr.sample_count)
            ucb = mean_reward + exploration
            if ucb > best_ucb:
                best_ucb = ucb
                best_name = name
        return best_name

    def _build_recommendation(
        self,
        winner: Optional[str],
        variant_results: Dict[str, VariantResult],
        significance_tests: List[SignificanceResult],
        test: ABTest,
    ) -> str:
        """Build a human-readable recommendation."""
        if winner is None:
            return "Insufficient data to determine a winner. Continue the test."

        wr = variant_results[winner]
        sig_found = any(st.significant for st in significance_tests)
        enough_samples = all(
            vr.sample_count >= test.min_samples_per_variant
            for vr in variant_results.values()
        )

        lines = [f"Recommended winner: {winner}"]
        lines.append(f"Mean score: {wr.mean_score:.4f} (±{wr.stddev_score:.4f})")
        lines.append(f"Sample size: {wr.sample_count}")

        if sig_found:
            sig_test = next(st for st in significance_tests if st.significant)
            lines.append(
                f"Statistically significant (p={sig_test.p_value:.4f}, "
                f"effect size={sig_test.effect_size:.4f})"
            )
        else:
            lines.append("No statistically significant difference found.")

        if not enough_samples:
            min_needed = max(test.min_samples_per_variant - min(vr.sample_count for vr in variant_results.values()), 0)
            lines.append(f"Need {min_needed} more samples per variant for robust conclusion.")

        return "\n".join(lines)

    # -- Utilities ----------------------------------------------------------

    def get_stats(self) -> Dict[str, Any]:
        return {
            "total_tests": len(self._tests),
            "running": sum(1 for t in self._tests.values() if t.status == TestStatus.RUNNING),
            "completed": sum(1 for t in self._tests.values() if t.status == TestStatus.COMPLETED),
            "default_significance": self._default_significance,
        }

    def export_results(self, test_id: str) -> Optional[Dict[str, Any]]:
        try:
            result = self.analyze(test_id)
            return result.to_dict()
        except ValueError:
            return None
