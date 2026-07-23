"""
Regression Detection for the Multi-Agent Engineering System.

Compares prompt versions, detects performance regressions, sends alerts,
and analyses historical trends.

Example usage::

    detector = RegressionDetector(baseline_window=100)
    detector.record_metric("greeting", "v1", accuracy=0.92, latency_ms=150)
    detector.record_metric("greeting", "v2", accuracy=0.88, latency_ms=140)
    alerts = detector.detect_regressions("greeting")
"""

from __future__ import annotations

import hashlib
import logging
import math
import statistics
import threading
import time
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
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class MetricDirection(Enum):
    """Whether higher or lower is better for a metric."""

    HIGHER_IS_BETTER = "higher_is_better"
    LOWER_IS_BETTER = "lower_is_better"


class Severity(Enum):
    """Severity of a regression alert."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class RegressionStatus(Enum):
    """Status of detected regression."""

    DETECTED = "detected"
    INVESTIGATING = "investigating"
    CONFIRMED = "confirmed"
    FALSE_POSITIVE = "false_positive"
    RESOLVED = "resolved"


class TrendDirection(Enum):
    """Direction of a performance trend."""

    IMPROVING = "improving"
    STABLE = "stable"
    DEGRADING = "degrading"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class MetricDataPoint:
    """A single metric data point for a prompt version."""

    prompt_name: str
    version: str
    metrics: Dict[str, float]
    timestamp: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def get(self, metric_name: str, default: float = 0.0) -> float:
        return self.metrics.get(metric_name, default)


@dataclass
class MetricConfig:
    """Configuration for a metric to track."""

    name: str
    direction: MetricDirection = MetricDirection.HIGHER_IS_BETTER
    threshold_percent: float = 5.0
    min_samples: int = 10
    enabled: bool = True


@dataclass
class RegressionAlert:
    """An alert for a detected regression."""

    alert_id: str
    prompt_name: str
    version: str
    metric_name: str
    baseline_value: float
    current_value: float
    change_percent: float
    severity: Severity
    status: RegressionStatus = RegressionStatus.DETECTED
    detected_at: float = field(default_factory=time.time)
    resolved_at: Optional[float] = None
    message: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_active(self) -> bool:
        return self.status in (RegressionStatus.DETECTED, RegressionStatus.INVESTIGATING, RegressionStatus.CONFIRMED)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "alert_id": self.alert_id,
            "prompt_name": self.prompt_name,
            "version": self.version,
            "metric_name": self.metric_name,
            "baseline_value": round(self.baseline_value, 4),
            "current_value": round(self.current_value, 4),
            "change_percent": round(self.change_percent, 2),
            "severity": self.severity.value,
            "status": self.status.value,
            "detected_at": self.detected_at,
            "message": self.message,
        }


@dataclass
class TrendAnalysis:
    """Analysis of metric trends over time."""

    metric_name: str
    direction: TrendDirection
    slope: float
    r_squared: float
    data_points: int
    current_value: float
    predicted_next: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "metric_name": self.metric_name,
            "direction": self.direction.value,
            "slope": round(self.slope, 6),
            "r_squared": round(self.r_squared, 4),
            "data_points": self.data_points,
            "current_value": round(self.current_value, 4),
            "predicted_next": round(self.predicted_next, 4) if self.predicted_next is not None else None,
        }


@dataclass
class VersionComparison:
    """Result of comparing two prompt versions."""

    prompt_name: str
    version_a: str
    version_b: str
    metrics: Dict[str, Dict[str, float]]
    regressions: List[str]
    improvements: List[str]
    neutral: List[str]
    overall: str  # "better", "worse", "mixed", "equivalent"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "prompt_name": self.prompt_name,
            "version_a": self.version_a,
            "version_b": self.version_b,
            "metrics": self.metrics,
            "regressions": self.regressions,
            "improvements": self.improvements,
            "neutral": self.neutral,
            "overall": self.overall,
        }


@dataclass
class RegressionReport:
    """A comprehensive regression detection report."""

    prompt_name: str
    analysis_timestamp: float
    active_alerts: List[RegressionAlert]
    version_comparison: Optional[VersionComparison] = None
    trend_analyses: List[TrendAnalysis] = field(default_factory=list)
    summary: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "prompt_name": self.prompt_name,
            "analysis_timestamp": self.analysis_timestamp,
            "active_alerts": [a.to_dict() for a in self.active_alerts],
            "version_comparison": self.version_comparison.to_dict() if self.version_comparison else None,
            "trend_analyses": [t.to_dict() for t in self.trend_analyses],
            "summary": self.summary,
        }


# ---------------------------------------------------------------------------
# RegressionDetector
# ---------------------------------------------------------------------------


class RegressionDetector:
    """Detects performance regressions across prompt versions.

    Args:
        baseline_window: Number of data points to use as baseline.
        default_threshold: Default regression threshold (percentage).
    """

    def __init__(
        self,
        baseline_window: int = 100,
        default_threshold: float = 5.0,
    ) -> None:
        self._data: Dict[str, Dict[str, List[MetricDataPoint]]] = defaultdict(lambda: defaultdict(list))
        self._metrics: Dict[str, MetricConfig] = {}
        self._alerts: Dict[str, List[RegressionAlert]] = defaultdict(list)
        self._baseline_window = baseline_window
        self._default_threshold = default_threshold
        self._alert_callbacks: List[Callable[[RegressionAlert], None]] = []
        self._lock = threading.Lock()
        logger.info(
            "RegressionDetector initialised (window=%d, threshold=%.1f%%)",
            baseline_window,
            default_threshold,
        )

    # -- Metric configuration -----------------------------------------------

    def register_metric(
        self,
        name: str,
        *,
        direction: MetricDirection = MetricDirection.HIGHER_IS_BETTER,
        threshold_percent: float = 5.0,
        min_samples: int = 10,
    ) -> MetricConfig:
        config = MetricConfig(
            name=name,
            direction=direction,
            threshold_percent=threshold_percent,
            min_samples=min_samples,
        )
        self._metrics[name] = config
        return config

    def get_metric_config(self, name: str) -> Optional[MetricConfig]:
        return self._metrics.get(name)

    # -- Data recording -----------------------------------------------------

    def record_metric(
        self,
        prompt_name: str,
        version: str,
        *,
        timestamp: Optional[float] = None,
        **metrics: float,
    ) -> MetricDataPoint:
        """Record metric data for a prompt version."""
        dp = MetricDataPoint(
            prompt_name=prompt_name,
            version=version,
            metrics=dict(metrics),
            timestamp=timestamp or time.time(),
        )
        with self._lock:
            self._data[prompt_name][version].append(dp)
        return dp

    def record_metrics_batch(
        self,
        prompt_name: str,
        version: str,
        data_points: List[Dict[str, Any]],
    ) -> int:
        count = 0
        for dp in data_points:
            metrics = {k: v for k, v in dp.items() if isinstance(v, (int, float))}
            ts = dp.get("timestamp")
            self.record_metric(
                prompt_name,
                version,
                timestamp=ts,
                **metrics,
            )
            count += 1
        return count

    def get_metric_data(
        self,
        prompt_name: str,
        version: Optional[str] = None,
        metric_name: Optional[str] = None,
    ) -> List[MetricDataPoint]:
        if prompt_name not in self._data:
            return []
        if version:
            points = self._data[prompt_name].get(version, [])
        else:
            points = []
            for v_points in self._data[prompt_name].values():
                points.extend(v_points)
        points.sort(key=lambda p: p.timestamp)
        if metric_name:
            points = [p for p in points if metric_name in p.metrics]
        return points

    # -- Regression detection -----------------------------------------------

    def detect_regressions(
        self,
        prompt_name: str,
        *,
        compare_versions: Optional[Tuple[str, str]] = None,
    ) -> List[RegressionAlert]:
        """Detect regressions for a prompt."""
        alerts: List[RegressionAlert] = []
        versions = list(self._data.get(prompt_name, {}).keys())

        if compare_versions:
            version_a, version_b = compare_versions
        elif len(versions) >= 2:
            version_a = versions[-2]
            version_b = versions[-1]
        else:
            return alerts

        alerts.extend(self._compare_versions(prompt_name, version_a, version_b))

        for alert in alerts:
            self._alerts[prompt_name].append(alert)
            for callback in self._alert_callbacks:
                try:
                    callback(alert)
                except Exception as exc:
                    logger.warning("Alert callback error: %s", exc)

        return alerts

    def _compare_versions(
        self,
        prompt_name: str,
        version_a: str,
        version_b: str,
    ) -> List[RegressionAlert]:
        """Compare two versions and detect regressions."""
        alerts: List[RegressionAlert] = []
        points_a = self._data[prompt_name].get(version_a, [])
        points_b = self._data[prompt_name].get(version_b, [])

        if not points_a or not points_b:
            return alerts

        metric_names = set()
        for p in points_a:
            metric_names.update(p.metrics.keys())
        for p in points_b:
            metric_names.update(p.metrics.keys())

        for metric_name in metric_names:
            values_a = [p.get(metric_name) for p in points_a if metric_name in p.metrics]
            values_b = [p.get(metric_name) for p in points_b if metric_name in p.metrics]

            if not values_a or not values_b:
                continue

            config = self._metrics.get(metric_name)
            threshold = config.threshold_percent if config else self._default_threshold
            direction = config.direction if config else MetricDirection.HIGHER_IS_BETTER

            mean_a = statistics.mean(values_a)
            mean_b = statistics.mean(values_b)

            if mean_a == 0:
                change_pct = 0.0
            else:
                change_pct = ((mean_b - mean_a) / abs(mean_a)) * 100

            is_regression = False
            if direction == MetricDirection.HIGHER_IS_BETTER:
                is_regression = change_pct < -threshold
            else:
                is_regression = change_pct > threshold

            if is_regression:
                severity = self._classify_severity(abs(change_pct), threshold)
                alert_id = hashlib.sha256(
                    f"{prompt_name}:{version_b}:{metric_name}:{time.time()}".encode()
                ).hexdigest()[:12]
                alert = RegressionAlert(
                    alert_id=alert_id,
                    prompt_name=prompt_name,
                    version=version_b,
                    metric_name=metric_name,
                    baseline_value=mean_a,
                    current_value=mean_b,
                    change_percent=change_pct,
                    severity=severity,
                    message=(
                        f"Regression detected in '{metric_name}': "
                        f"{mean_a:.4f} → {mean_b:.4f} ({change_pct:+.2f}%)"
                    ),
                )
                alerts.append(alert)
                logger.warning("Regression: %s", alert.message)

        return alerts

    def _classify_severity(self, change_abs: float, threshold: float) -> Severity:
        if change_abs > threshold * 3:
            return Severity.CRITICAL
        if change_abs > threshold * 1.5:
            return Severity.WARNING
        return Severity.INFO

    # -- Version comparison -------------------------------------------------

    def compare_versions(
        self,
        prompt_name: str,
        version_a: str,
        version_b: str,
    ) -> VersionComparison:
        """Compare two versions across all metrics."""
        points_a = self._data[prompt_name].get(version_a, [])
        points_b = self._data[prompt_name].get(version_b, [])

        metric_names = set()
        for p in points_a:
            metric_names.update(p.metrics.keys())
        for p in points_b:
            metric_names.update(p.metrics.keys())

        metrics_result: Dict[str, Dict[str, float]] = {}
        regressions: List[str] = []
        improvements: List[str] = []
        neutral: List[str] = []

        for metric_name in metric_names:
            values_a = [p.get(metric_name) for p in points_a if metric_name in p.metrics]
            values_b = [p.get(metric_name) for p in points_b if metric_name in p.metrics]

            if not values_a or not values_b:
                continue

            mean_a = statistics.mean(values_a)
            mean_b = statistics.mean(values_b)
            metrics_result[metric_name] = {"version_a": mean_a, "version_b": mean_b}

            config = self._metrics.get(metric_name)
            direction = config.direction if config else MetricDirection.HIGHER_IS_BETTER
            threshold = config.threshold_percent if config else self._default_threshold

            if mean_a == 0:
                change_pct = 0.0
            else:
                change_pct = ((mean_b - mean_a) / abs(mean_a)) * 100

            is_regression = False
            is_improvement = False
            if direction == MetricDirection.HIGHER_IS_BETTER:
                is_regression = change_pct < -threshold
                is_improvement = change_pct > threshold
            else:
                is_regression = change_pct > threshold
                is_improvement = change_pct < -threshold

            if is_regression:
                regressions.append(metric_name)
            elif is_improvement:
                improvements.append(metric_name)
            else:
                neutral.append(metric_name)

        if regressions and improvements:
            overall = "mixed"
        elif regressions:
            overall = "worse"
        elif improvements:
            overall = "better"
        else:
            overall = "equivalent"

        return VersionComparison(
            prompt_name=prompt_name,
            version_a=version_a,
            version_b=version_b,
            metrics=metrics_result,
            regressions=regressions,
            improvements=improvements,
            neutral=neutral,
            overall=overall,
        )

    # -- Trend analysis -----------------------------------------------------

    def analyse_trend(
        self,
        prompt_name: str,
        version: str,
        metric_name: str,
    ) -> Optional[TrendAnalysis]:
        """Analyse the trend of a metric over time."""
        points = [
            p for p in self._data.get(prompt_name, {}).get(version, [])
            if metric_name in p.metrics
        ]
        if len(points) < 5:
            return None

        points.sort(key=lambda p: p.timestamp)
        timestamps = [p.timestamp - points[0].timestamp for p in points]
        values = [p.get(metric_name) for p in points]

        n = len(timestamps)
        sum_x = sum(timestamps)
        sum_y = sum(values)
        sum_xy = sum(x * y for x, y in zip(timestamps, values))
        sum_x2 = sum(x * x for x in timestamps)

        denom = n * sum_x2 - sum_x * sum_x
        if denom == 0:
            slope = 0.0
        else:
            slope = (n * sum_xy - sum_x * sum_y) / denom

        mean_y = sum_y / n
        ss_res = sum((y - (slope * x + (sum_y - slope * sum_x) / n)) ** 2 for x, y in zip(timestamps, values))
        ss_tot = sum((y - mean_y) ** 2 for y in values)
        r_squared = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0.0

        if slope > 0.001:
            direction = TrendDirection.IMPROVING
        elif slope < -0.001:
            direction = TrendDirection.DEGRADING
        else:
            direction = TrendDirection.STABLE

        predicted = slope * timestamps[-1] + (sum_y - slope * sum_x) / n

        return TrendAnalysis(
            metric_name=metric_name,
            direction=direction,
            slope=slope,
            r_squared=r_squared,
            data_points=n,
            current_value=values[-1],
            predicted_next=predicted,
        )

    # -- Alert management ---------------------------------------------------

    def get_active_alerts(self, prompt_name: Optional[str] = None) -> List[RegressionAlert]:
        if prompt_name:
            return [a for a in self._alerts.get(prompt_name, []) if a.is_active]
        all_active = []
        for alerts in self._alerts.values():
            all_active.extend(a for a in alerts if a.is_active)
        return all_active

    def resolve_alert(self, alert_id: str) -> bool:
        for alerts in self._alerts.values():
            for alert in alerts:
                if alert.alert_id == alert_id:
                    alert.status = RegressionStatus.RESOLVED
                    alert.resolved_at = time.time()
                    return True
        return False

    def mark_false_positive(self, alert_id: str) -> bool:
        for alerts in self._alerts.values():
            for alert in alerts:
                if alert.alert_id == alert_id:
                    alert.status = RegressionStatus.FALSE_POSITIVE
                    return True
        return False

    def add_alert_callback(self, callback: Callable[[RegressionAlert], None]) -> None:
        self._alert_callbacks.append(callback)

    # -- Reporting ----------------------------------------------------------

    def generate_report(self, prompt_name: str) -> RegressionReport:
        """Generate a comprehensive regression report."""
        alerts = self.get_active_alerts(prompt_name)
        versions = list(self._data.get(prompt_name, {}).keys())
        comparison = None
        if len(versions) >= 2:
            comparison = self.compare_versions(prompt_name, versions[-2], versions[-1])

        trends: List[TrendAnalysis] = []
        if versions:
            latest = versions[-1]
            metric_names = set()
            for p in self._data[prompt_name].get(latest, []):
                metric_names.update(p.metrics.keys())
            for mn in metric_names:
                trend = self.analyse_trend(prompt_name, latest, mn)
                if trend:
                    trends.append(trend)

        summary_parts = [f"Prompt: {prompt_name}"]
        summary_parts.append(f"Versions tracked: {len(versions)}")
        summary_parts.append(f"Active alerts: {len(alerts)}")
        if comparison:
            summary_parts.append(f"Latest comparison: {comparison.overall}")
        for t in trends:
            summary_parts.append(f"  {t.metric_name}: {t.direction.value} (slope={t.slope:.4f})")

        return RegressionReport(
            prompt_name=prompt_name,
            analysis_timestamp=time.time(),
            active_alerts=alerts,
            version_comparison=comparison,
            trend_analyses=trends,
            summary="\n".join(summary_parts),
        )

    # -- Stats --------------------------------------------------------------

    def get_stats(self) -> Dict[str, Any]:
        total_points = sum(
            len(points)
            for versions in self._data.values()
            for points in versions.values()
        )
        return {
            "prompts_tracked": len(self._data),
            "total_data_points": total_points,
            "metrics_registered": len(self._metrics),
            "active_alerts": len(self.get_active_alerts()),
            "baseline_window": self._baseline_window,
        }
