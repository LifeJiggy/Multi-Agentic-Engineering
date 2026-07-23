"""Regression detection for evaluation results.

Provides statistical significance testing, trend analysis, automated
alerts, and baseline comparison for detecting performance regressions.
"""

from __future__ import annotations

import json
import logging
import math
import os
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


# ── Statistical functions ──────────────────────────────────────────────


def _mean(values: List[float]) -> float:
    """Compute mean of a list of values."""
    return sum(values) / len(values) if values else 0.0


def _std_dev(values: List[float]) -> float:
    """Compute sample standard deviation."""
    n = len(values)
    if n < 2:
        return 0.0
    m = _mean(values)
    variance = sum((x - m) ** 2 for x in values) / (n - 1)
    return math.sqrt(variance)


def _welch_t_test(
    sample_a: List[float], sample_b: List[float]
) -> Tuple[float, float]:
    """Welch's t-test for unequal variances.

    Returns (t_statistic, approximate p_value).
    """
    n_a, n_b = len(sample_a), len(sample_b)
    if n_a < 2 or n_b < 2:
        return 0.0, 1.0

    mean_a, mean_b = _mean(sample_a), _mean(sample_b)
    var_a = sum((x - mean_a) ** 2 for x in sample_a) / (n_a - 1)
    var_b = sum((x - mean_b) ** 2 for x in sample_b) / (n_b - 1)

    se = math.sqrt(var_a / n_a + var_b / n_b)
    if se == 0:
        return 0.0, 1.0

    t_stat = (mean_a - mean_b) / se

    # Welch-Satterthwaite degrees of freedom
    num = (var_a / n_a + var_b / n_b) ** 2
    denom = (var_a / n_a) ** 2 / (n_a - 1) + (var_b / n_b) ** 2 / (n_b - 1)
    df = num / denom if denom > 0 else 1.0

    # Approximate p-value using normal distribution for large df
    p_value = _approx_t_p_value(abs(t_stat), df)
    return t_stat, p_value


def _approx_t_p_value(t: float, df: float) -> float:
    """Approximate two-tailed p-value for t-distribution.

    Uses a rough approximation valid for df > 1.
    """
    if df <= 0:
        return 1.0
    # For large df, t approaches normal
    if df > 30:
        # Use normal approximation
        x = t / math.sqrt(1 + t ** 2 / (2 * df))
        p = 2.0 * (1.0 - _normal_cdf(x))
        return max(0.0, min(1.0, p))
    # Rough approximation for smaller df
    x = df / (df + t ** 2)
    p = _incomplete_beta(df / 2.0, 0.5, x)
    return max(0.0, min(1.0, p))


def _normal_cdf(x: float) -> float:
    """Approximate standard normal CDF."""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _incomplete_beta(a: float, b: float, x: float) -> float:
    """Approximate regularized incomplete beta function.

    Simple series expansion for rough p-value estimation.
    """
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0

    # Use continued fraction approximation
    max_iter = 200
    eps = 1e-10

    # First term
    result = 1.0
    term = 1.0
    for n in range(1, max_iter):
        if n % 2 == 1:
            m = (n - 1) // 2
            numerator = -(a + m) * (a + b + m) * x
            denominator = (a + 2 * m) * (a + 2 * m + 1)
        else:
            m = n // 2
            numerator = m * (b - m) * x
            denominator = (a + 2 * m - 1) * (a + 2 * m)

        term *= numerator / denominator
        result += term
        if abs(term) < eps * abs(result):
            break

    # Multiply by x^a * (1-x)^b / (a * B(a,b))
    log_prefactor = a * math.log(x) + b * math.log(1 - x) - math.lgamma(a) - math.lgamma(b) + math.lgamma(a + b)
    prefactor = math.exp(log_prefactor) / a
    return max(0.0, min(1.0, prefactor * result))


def _effect_size_cohens_d(
    sample_a: List[float], sample_b: List[float]
) -> float:
    """Compute Cohen's d effect size."""
    mean_a, mean_b = _mean(sample_a), _mean(sample_b)
    n_a, n_b = len(sample_a), len(sample_b)
    if n_a < 2 or n_b < 2:
        return 0.0

    var_a = sum((x - mean_a) ** 2 for x in sample_a) / (n_a - 1)
    var_b = sum((x - mean_b) ** 2 for x in sample_b) / (n_b - 1)

    # Pooled standard deviation
    pooled_std = math.sqrt(
        ((n_a - 1) * var_a + (n_b - 1) * var_b) / (n_a + n_b - 2)
    )
    if pooled_std == 0:
        return 0.0
    return (mean_a - mean_b) / pooled_std


def _mann_whitney_u(
    sample_a: List[float], sample_b: List[float]
) -> Tuple[float, float]:
    """Mann-Whitney U test (non-parametric).

    Returns (U statistic, approximate p-value).
    """
    n_a, n_b = len(sample_a), len(sample_b)
    if n_a == 0 or n_b == 0:
        return 0.0, 1.0

    # Combine and rank
    combined = [(v, "a") for v in sample_a] + [(v, "b") for v in sample_b]
    combined.sort(key=lambda x: x[0])

    # Assign ranks
    ranks = [0.0] * len(combined)
    i = 0
    while i < len(combined):
        j = i
        while j < len(combined) and combined[j][0] == combined[i][0]:
            j += 1
        avg_rank = (i + j + 1) / 2.0  # 1-indexed average rank
        for k in range(i, j):
            ranks[k] = avg_rank
        i = j

    # Sum ranks for sample A
    rank_sum_a = sum(
        ranks[i]
        for i in range(len(combined))
        if combined[i][1] == "a"
    )

    # U statistic
    u_a = rank_sum_a - n_a * (n_a + 1) / 2.0
    u_b = n_a * n_b - u_a
    u = min(u_a, u_b)

    # Normal approximation for p-value
    mean_u = n_a * n_b / 2.0
    std_u = math.sqrt(n_a * n_b * (n_a + n_b + 1) / 12.0)
    if std_u == 0:
        return u, 1.0

    z = (u - mean_u) / std_u
    p_value = 2.0 * _normal_cdf(abs(z))
    return u, max(0.0, min(1.0, p_value))


# ── Data structures ────────────────────────────────────────────────────


class Severity(str, Enum):
    """Severity of a regression."""

    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class RegressionType(str, Enum):
    """Type of regression detected."""

    MEAN_SHIFT = "mean_shift"
    VARIANCE_INCREASE = "variance_increase"
    PERCENTILE_DEGRADATION = "percentile_degradation"
    DISTRIBUTION_CHANGE = "distribution_change"
    OUTLIER_INCREASE = "outlier_increase"
    CONSISTENCY_DEGRADATION = "consistency_degradation"


@dataclass
class RegressionResult:
    """A single detected regression."""

    metric_name: str
    regression_type: RegressionType
    severity: Severity
    baseline_value: float
    current_value: float
    change_pct: float
    p_value: float
    effect_size: float
    is_significant: bool
    description: str = ""
    recommendation: str = ""
    timestamp: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "metric_name": self.metric_name,
            "regression_type": self.regression_type.value,
            "severity": self.severity.value,
            "baseline_value": round(self.baseline_value, 4),
            "current_value": round(self.current_value, 4),
            "change_pct": round(self.change_pct, 4),
            "p_value": round(self.p_value, 6),
            "effect_size": round(self.effect_size, 4),
            "is_significant": self.is_significant,
            "description": self.description,
            "recommendation": self.recommendation,
            "timestamp": self.timestamp,
        }


@dataclass
class RegressionConfig:
    """Configuration for regression detection."""

    significance_level: float = 0.05
    min_sample_size: int = 5
    mean_shift_threshold: float = 0.05
    variance_increase_threshold: float = 1.5
    percentile_threshold: float = 0.10
    outlier_z_score: float = 3.0
    baseline_window: int = 10
    alert_on_critical: bool = True
    alert_on_high: bool = True
    alert_on_medium: bool = False
    min_effect_size: float = 0.2
    use_parametric: bool = True
    use_non_parametric: bool = True

    def __post_init__(self) -> None:
        if self.significance_level <= 0 or self.significance_level >= 1:
            raise ValueError("significance_level must be between 0 and 1")
        if self.min_sample_size < 2:
            raise ValueError("min_sample_size must be >= 2")


# ── Alert system ───────────────────────────────────────────────────────


@dataclass
class AlertConfig:
    """Configuration for regression alerts."""

    enabled: bool = True
    channels: List[str] = field(default_factory=lambda: ["log"])
    min_severity: Severity = Severity.MEDIUM
    throttle_minutes: int = 30
    callback: Optional[Callable[[RegressionResult], None]] = None


class RegressionAlert:
    """Handles alert dispatching for regressions."""

    def __init__(self, config: Optional[AlertConfig] = None) -> None:
        self.config = config or AlertConfig()
        self._last_alerts: Dict[str, float] = {}
        self._alert_history: List[Dict[str, Any]] = []

    def should_alert(self, result: RegressionResult) -> bool:
        """Check if this regression should trigger an alert."""
        if not self.config.enabled:
            return False

        severity_order = {
            Severity.INFO: 0, Severity.LOW: 1, Severity.MEDIUM: 2,
            Severity.HIGH: 3, Severity.CRITICAL: 4,
        }
        if severity_order.get(result.severity, 0) < severity_order.get(self.config.min_severity, 0):
            return False

        # Throttle check
        key = f"{result.metric_name}:{result.regression_type.value}"
        last = self._last_alerts.get(key, 0)
        if time.time() - last < self.config.throttle_minutes * 60:
            return False

        return True

    def send_alert(self, result: RegressionResult) -> None:
        """Dispatch an alert for a regression."""
        if not self.should_alert(result):
            return

        key = f"{result.metric_name}:{result.regression_type.value}"
        self._last_alerts[key] = time.time()

        alert_data = {
            "metric": result.metric_name,
            "type": result.regression_type.value,
            "severity": result.severity.value,
            "description": result.description,
            "change_pct": result.change_pct,
            "timestamp": result.timestamp,
        }
        self._alert_history.append(alert_data)

        if "log" in self.config.channels:
            level = {
                Severity.INFO: logging.INFO,
                Severity.LOW: logging.WARNING,
                Severity.MEDIUM: logging.WARNING,
                Severity.HIGH: logging.ERROR,
                Severity.CRITICAL: logging.CRITICAL,
            }.get(result.severity, logging.WARNING)
            logger.log(level, "REGRESSION DETECTED: %s", result.description)

        if self.config.callback:
            try:
                self.config.callback(result)
            except Exception as exc:
                logger.error("Alert callback failed: %s", exc)

    def get_alert_history(self) -> List[Dict[str, Any]]:
        """Return alert history."""
        return list(self._alert_history)


# ── RegressionDetector class ──────────────────────────────────────────


class RegressionDetector:
    """Detects performance regressions using statistical analysis.

    Compares current evaluation results against a baseline using
    Welch's t-test, Mann-Whitney U test, Cohen's d effect size,
    and multiple regression type checks.

    Usage:
        detector = RegressionDetector()
        detector.set_baseline("accuracy", [0.85, 0.87, 0.86])
        results = detector.detect({"accuracy": [0.82, 0.83, 0.81]})
    """

    def __init__(self, config: Optional[RegressionConfig] = None) -> None:
        self.config = config or RegressionConfig()
        self._baselines: Dict[str, List[float]] = {}
        self._history: List[Dict[str, Any]] = []
        self._alert = RegressionAlert()
        self._results_store_path: Optional[str] = None
        logger.debug("RegressionDetector initialized")

    # ── Baseline management ────────────────────────────────────────────

    def set_baseline(self, metric_name: str, values: List[float]) -> None:
        """Set baseline values for a metric."""
        self._baselines[metric_name] = list(values)
        logger.debug(
            "Baseline set for '%s': %d samples, mean=%.4f",
            metric_name,
            len(values),
            _mean(values),
        )

    def set_baseline_from_dict(
        self, baselines: Dict[str, List[float]]
    ) -> None:
        """Set baselines for multiple metrics."""
        for name, values in baselines.items():
            self.set_baseline(name, values)

    def load_baseline_from_file(self, path: str) -> None:
        """Load baselines from a JSON file."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for name, values in data.items():
                if isinstance(values, list):
                    self.set_baseline(name, values)
            logger.info("Baselines loaded from %s", path)
        except (FileNotFoundError, json.JSONDecodeError) as exc:
            logger.error("Failed to load baseline from %s: %s", path, exc)

    def save_baseline_to_file(self, path: str) -> None:
        """Save baselines to a JSON file."""
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self._baselines, f, indent=2)
            logger.info("Baselines saved to %s", path)
        except Exception as exc:
            logger.error("Failed to save baseline: %s", exc)

    def get_baseline(self, metric_name: str) -> Optional[List[float]]:
        """Get baseline values for a metric."""
        return self._baselines.get(metric_name)

    # ── Detection ──────────────────────────────────────────────────────

    def detect(
        self,
        current_results: Dict[str, List[float]],
        baseline_overrides: Optional[Dict[str, List[float]]] = None,
    ) -> List[RegressionResult]:
        """Detect regressions by comparing current results against baseline.

        Args:
            current_results: Current metric values {metric_name: [values]}.
            baseline_overrides: Optional override baselines for this detection run.

        Returns:
            List of detected regressions.
        """
        regressions: List[RegressionResult] = []
        baselines = {**self._baselines}
        if baseline_overrides:
            baselines.update(baseline_overrides)

        for metric_name, current_values in current_results.items():
            baseline = baselines.get(metric_name)
            if not baseline or len(baseline) < self.config.min_sample_size:
                logger.debug(
                    "Skipping '%s': insufficient baseline (%d samples)",
                    metric_name,
                    len(baseline) if baseline else 0,
                )
                continue

            if len(current_values) < self.config.min_sample_size:
                logger.debug(
                    "Skipping '%s': insufficient current samples (%d)",
                    metric_name,
                    len(current_values),
                )
                continue

            metric_regressions = self._detect_metric_regression(
                metric_name, baseline, current_values
            )
            regressions.extend(metric_regressions)

        # Sort by severity
        severity_order = {
            Severity.CRITICAL: 0, Severity.HIGH: 1, Severity.MEDIUM: 2,
            Severity.LOW: 3, Severity.INFO: 4,
        }
        regressions.sort(key=lambda r: severity_order.get(r.severity, 5))

        # Send alerts
        for reg in regressions:
            self._alert.send_alert(reg)

        # Store results
        self._history.append({
            "timestamp": time.time(),
            "metrics_checked": list(current_results.keys()),
            "regressions_found": len(regressions),
            "regressions": [r.to_dict() for r in regressions],
        })

        logger.info(
            "Regression detection complete: %d regressions found across %d metrics",
            len(regressions),
            len(current_results),
        )

        return regressions

    def _detect_metric_regression(
        self,
        metric_name: str,
        baseline: List[float],
        current: List[float],
    ) -> List[RegressionResult]:
        """Detect regressions for a single metric."""
        regressions: List[RegressionResult] = []

        mean_b = _mean(baseline)
        mean_c = _mean(current)
        std_b = _std_dev(baseline)
        std_c = _std_dev(current)
        change_pct = (mean_c - mean_b) / mean_b if mean_b != 0 else 0.0

        # 1. Mean shift detection
        if self.config.use_parametric:
            t_stat, p_value = _welch_t_test(baseline, current)
            effect = _effect_size_cohens_d(baseline, current)

            if (
                p_value < self.config.significance_level
                and abs(effect) >= self.config.min_effect_size
            ):
                severity = self._classify_severity(change_pct, effect, p_value)
                direction = "decreased" if mean_c < mean_b else "increased"
                regressions.append(RegressionResult(
                    metric_name=metric_name,
                    regression_type=RegressionType.MEAN_SHIFT,
                    severity=severity,
                    baseline_value=mean_b,
                    current_value=mean_c,
                    change_pct=change_pct,
                    p_value=p_value,
                    effect_size=effect,
                    is_significant=True,
                    description=(
                        f"{metric_name} {direction} from {mean_b:.4f} to {mean_c:.4f} "
                        f"({change_pct:+.2%}, p={p_value:.4f}, d={effect:.3f})"
                    ),
                    recommendation=self._generate_recommendation(
                        metric_name, change_pct, severity
                    ),
                ))

        # 2. Variance increase detection
        if std_b > 0:
            variance_ratio = std_c / std_b
            if variance_ratio > self.config.variance_increase_threshold:
                regressions.append(RegressionResult(
                    metric_name=metric_name,
                    regression_type=RegressionType.VARIANCE_INCREASE,
                    severity=Severity.MEDIUM if variance_ratio < 2.0 else Severity.HIGH,
                    baseline_value=std_b,
                    current_value=std_c,
                    change_pct=variance_ratio - 1.0,
                    p_value=0.0,
                    effect_size=variance_ratio,
                    is_significant=True,
                    description=(
                        f"{metric_name} variance increased: std {std_b:.4f} -> {std_c:.4f} "
                        f"(ratio: {variance_ratio:.2f}x)"
                    ),
                    recommendation=(
                        f"Investigate sources of variance in {metric_name}. "
                        "Consider checking for edge cases or inconsistent inputs."
                    ),
                ))

        # 3. Percentile degradation
        from src.eval.metrics.latency import _percentile

        for pct in [95, 99]:
            base_p = _percentile(sorted(baseline), pct)
            curr_p = _percentile(sorted(current), pct)
            if base_p > 0:
                pct_change = (curr_p - base_p) / base_p
                if pct_change > self.config.percentile_threshold:
                    regressions.append(RegressionResult(
                        metric_name=f"{metric_name}_p{pct}",
                        regression_type=RegressionType.PERCENTILE_DEGRADATION,
                        severity=Severity.MEDIUM,
                        baseline_value=base_p,
                        current_value=curr_p,
                        change_pct=pct_change,
                        p_value=0.0,
                        effect_size=pct_change,
                        is_significant=True,
                        description=(
                            f"{metric_name} P{pct} degraded from {base_p:.4f} to {curr_p:.4f} "
                            f"(+{pct_change:.2%})"
                        ),
                        recommendation=(
                            f"Investigate tail-case regressions in {metric_name}. "
                            "Check for edge cases or outlier inputs."
                        ),
                    ))

        # 4. Outlier increase
        if mean_b > 0 and std_b > 0:
            threshold = mean_b - self.config.outlier_z_score * std_b
            base_outliers = sum(1 for x in baseline if x < threshold)
            curr_outliers = sum(1 for x in current if x < threshold)
            if len(current) > 0 and curr_outliers > base_outliers * 1.5:
                regressions.append(RegressionResult(
                    metric_name=metric_name,
                    regression_type=RegressionType.OUTLIER_INCREASE,
                    severity=Severity.LOW,
                    baseline_value=float(base_outliers),
                    current_value=float(curr_outliers),
                    change_pct=(curr_outliers - base_outliers) / max(base_outliers, 1),
                    p_value=0.0,
                    effect_size=0.0,
                    is_significant=True,
                    description=(
                        f"{metric_name} outlier count increased: {base_outliers} -> {curr_outliers}"
                    ),
                    recommendation=f"Review outlier cases for {metric_name}.",
                ))

        # 5. Non-parametric test
        if self.config.use_non_parametric and len(baseline) >= 5 and len(current) >= 5:
            u_stat, u_p = _mann_whitney_u(baseline, current)
            if u_p < self.config.significance_level:
                effect = _effect_size_cohens_d(baseline, current)
                if abs(effect) >= self.config.min_effect_size:
                    already_detected = any(
                        r.regression_type == RegressionType.MEAN_SHIFT
                        for r in regressions
                    )
                    if not already_detected:
                        severity = self._classify_severity(change_pct, effect, u_p)
                        regressions.append(RegressionResult(
                            metric_name=metric_name,
                            regression_type=RegressionType.DISTRIBUTION_CHANGE,
                            severity=severity,
                            baseline_value=mean_b,
                            current_value=mean_c,
                            change_pct=change_pct,
                            p_value=u_p,
                            effect_size=effect,
                            is_significant=True,
                            description=(
                                f"{metric_name} distribution shift detected "
                                f"(Mann-Whitney U p={u_p:.4f})"
                            ),
                            recommendation=self._generate_recommendation(
                                metric_name, change_pct, severity
                            ),
                        ))

        return regressions

    def _classify_severity(
        self,
        change_pct: float,
        effect_size: float,
        p_value: float,
    ) -> Severity:
        """Classify regression severity."""
        abs_change = abs(change_pct)
        abs_effect = abs(effect_size)

        if abs_change > 0.20 or abs_effect > 1.0:
            return Severity.CRITICAL
        if abs_change > 0.10 or abs_effect > 0.8:
            return Severity.HIGH
        if abs_change > 0.05 or abs_effect > 0.5:
            return Severity.MEDIUM
        if abs_change > 0.02 or abs_effect > 0.2:
            return Severity.LOW
        return Severity.INFO

    def _generate_recommendation(
        self,
        metric_name: str,
        change_pct: float,
        severity: Severity,
    ) -> str:
        """Generate a recommendation based on the regression."""
        direction = "decrease" if change_pct < 0 else "increase"
        if severity in (Severity.CRITICAL, Severity.HIGH):
            return (
                f"URGENT: Investigate {metric_name} {direction} immediately. "
                f"Consider rolling back recent changes and running a full "
                f"diagnostic on affected components."
            )
        if severity == Severity.MEDIUM:
            return (
                f"Investigate the {direction} in {metric_name}. "
                f"Review recent model/prompt changes and compare against "
                f"known working configurations."
            )
        return (
            f"Monitor {metric_name} for continued {direction}. "
            f"If trend persists, investigate potential causes."
        )

    # ── Trend analysis ─────────────────────────────────────────────────

    def analyze_trend(
        self,
        metric_name: str,
        values: List[float],
    ) -> Dict[str, Any]:
        """Analyze the trend direction and strength of metric values."""
        if len(values) < 3:
            return {"trend": "insufficient_data", "slope": 0.0, "r_squared": 0.0}

        n = len(values)
        x = list(range(n))
        x_mean = _mean([float(i) for i in x])
        y_mean = _mean(values)

        # Linear regression
        ss_xy = sum((i - x_mean) * (v - y_mean) for i, v in enumerate(values))
        ss_xx = sum((i - x_mean) ** 2 for i in range(n))

        if ss_xx == 0:
            return {"trend": "flat", "slope": 0.0, "r_squared": 0.0}

        slope = ss_xy / ss_xx
        intercept = y_mean - slope * x_mean

        # R-squared
        ss_res = sum((v - (slope * i + intercept)) ** 2 for i, v in enumerate(values))
        ss_tot = sum((v - y_mean) ** 2 for v in values)
        r_squared = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 0.0

        # Classify trend
        if abs(slope) < 0.001:
            trend = "stable"
        elif slope > 0:
            trend = "improving" if metric_name != "error_rate" else "degrading"
        else:
            trend = "degrading" if metric_name != "error_rate" else "improving"

        return {
            "trend": trend,
            "slope": slope,
            "intercept": intercept,
            "r_squared": r_squared,
            "start_value": values[0],
            "end_value": values[-1],
            "total_change": values[-1] - values[0],
            "n_points": n,
        }

    def detect_trend_regression(
        self,
        metric_name: str,
        values: List[float],
        min_points: int = 5,
    ) -> Optional[RegressionResult]:
        """Detect regression based on sustained negative trend."""
        if len(values) < min_points:
            return None

        trend = self.analyze_trend(metric_name, values)

        if trend["trend"] == "degrading" and trend["r_squared"] > 0.5:
            severity = (
                Severity.HIGH
                if abs(trend["slope"]) > 0.01
                else Severity.MEDIUM
            )
            return RegressionResult(
                metric_name=metric_name,
                regression_type=RegressionType.MEAN_SHIFT,
                severity=severity,
                baseline_value=values[0],
                current_value=values[-1],
                change_pct=(values[-1] - values[0]) / values[0] if values[0] != 0 else 0.0,
                p_value=0.0,
                effect_size=abs(trend["slope"]),
                is_significant=True,
                description=(
                    f"Sustained negative trend in {metric_name}: "
                    f"slope={trend['slope']:.4f}, R²={trend['r_squared']:.3f}"
                ),
                recommendation=(
                    f"The metric {metric_name} shows a consistent downward trend. "
                    "Investigate recent changes that may have caused this."
                ),
            )
        return None

    # ── Reporting ──────────────────────────────────────────────────────

    def get_history(self) -> List[Dict[str, Any]]:
        """Get detection history."""
        return list(self._history)

    def get_alerts(self) -> List[Dict[str, Any]]:
        """Get alert history."""
        return self._alert.get_alert_history()

    def summary(self) -> Dict[str, Any]:
        """Get summary of regression detection state."""
        return {
            "baselines": {
                name: {
                    "count": len(vals),
                    "mean": round(_mean(vals), 4),
                    "std": round(_std_dev(vals), 4),
                }
                for name, vals in self._baselines.items()
            },
            "detection_runs": len(self._history),
            "total_regressions": sum(
                h["regressions_found"] for h in self._history
            ),
            "alerts_sent": len(self._alert.get_alert_history()),
        }
