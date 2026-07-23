"""Latency measurement metrics.

Provides P50/P95/P99 percentile measurement, throughput analysis,
time-to-first-token tracking, and latency distribution analysis.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Generator, List, Optional, Tuple

logger = logging.getLogger(__name__)


# ── Percentile computation ─────────────────────────────────────────────


def _percentile(sorted_values: List[float], p: float) -> float:
    """Compute the p-th percentile from a sorted list."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    k = (len(sorted_values) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_values[int(k)]
    return sorted_values[f] * (c - k) + sorted_values[c] * (k - f)


def _compute_statistics(values: List[float]) -> Dict[str, float]:
    """Compute comprehensive statistics for a list of values."""
    if not values:
        return {
            "count": 0,
            "sum": 0.0,
            "mean": 0.0,
            "median": 0.0,
            "std_dev": 0.0,
            "min": 0.0,
            "max": 0.0,
            "p50": 0.0,
            "p75": 0.0,
            "p90": 0.0,
            "p95": 0.0,
            "p99": 0.0,
            "iqr": 0.0,
            "cv": 0.0,
        }

    sorted_vals = sorted(values)
    n = len(sorted_vals)
    total = sum(sorted_vals)
    mean = total / n
    variance = sum((x - mean) ** 2 for x in sorted_vals) / n
    std_dev = math.sqrt(variance)

    median = _percentile(sorted_vals, 50)
    q1 = _percentile(sorted_vals, 25)
    q3 = _percentile(sorted_vals, 75)

    return {
        "count": n,
        "sum": total,
        "mean": mean,
        "median": median,
        "std_dev": std_dev,
        "min": sorted_vals[0],
        "max": sorted_vals[-1],
        "p50": _percentile(sorted_vals, 50),
        "p75": _percentile(sorted_vals, 75),
        "p90": _percentile(sorted_vals, 90),
        "p95": _percentile(sorted_vals, 95),
        "p99": _percentile(sorted_vals, 99),
        "iqr": q3 - q1,
        "cv": std_dev / mean if mean > 0 else 0.0,
    }


# ── Latency tracker ────────────────────────────────────────────────────


class LatencyTracker:
    """Thread-safe latency tracker with snapshot support.

    Tracks timing measurements and provides on-demand statistical
    analysis of collected samples.
    """

    def __init__(self, name: str = "default", max_samples: int = 100_000) -> None:
        self.name = name
        self._max_samples = max_samples
        self._samples: List[float] = []
        self._timestamps: List[float] = []
        self._labels: Dict[int, str] = {}
        self._lock = threading.Lock()
        self._start_times: Dict[str, float] = {}
        logger.debug("LatencyTracker '%s' created (max_samples=%d)", name, max_samples)

    def record(self, latency_ms: float, label: Optional[str] = None) -> None:
        """Record a latency measurement in milliseconds."""
        with self._lock:
            if len(self._samples) >= self._max_samples:
                # Drop oldest 10% when buffer is full
                drop_count = self._max_samples // 10
                self._samples = self._samples[drop_count:]
                self._timestamps = self._timestamps[drop_count:]
                # Re-index labels
                self._labels = {
                    k - drop_count: v
                    for k, v in self._labels.items()
                    if k >= drop_count
                }
            idx = len(self._samples)
            self._samples.append(latency_ms)
            self._timestamps.append(time.monotonic())
            if label:
                self._labels[idx] = label

    def start(self, operation_id: str) -> None:
        """Start timing an operation."""
        with self._lock:
            self._start_times[operation_id] = time.monotonic()

    def stop(self, operation_id: str, label: Optional[str] = None) -> float:
        """Stop timing and record the latency. Returns latency in ms."""
        with self._lock:
            start = self._start_times.pop(operation_id, None)
            if start is None:
                logger.warning("No start time for operation '%s'", operation_id)
                return 0.0
            elapsed_ms = (time.monotonic() - start) * 1000.0
        self.record(elapsed_ms, label)
        return elapsed_ms

    @contextmanager
    def measure(
        self, label: Optional[str] = None
    ) -> Generator[Dict[str, Any], None, None]:
        """Context manager that measures and records elapsed time."""
        start = time.monotonic()
        info: Dict[str, Any] = {"label": label, "start_time": start}
        try:
            yield info
        finally:
            elapsed_ms = (time.monotonic() - start) * 1000.0
            self.record(elapsed_ms, label)
            info["elapsed_ms"] = elapsed_ms

    def get_statistics(self) -> Dict[str, float]:
        """Get comprehensive latency statistics."""
        with self._lock:
            samples = list(self._samples)
        return _compute_statistics(samples)

    def get_percentile(self, p: float) -> float:
        """Get a specific percentile."""
        with self._lock:
            samples = sorted(self._samples)
        return _percentile(samples, p)

    def get_throughput(self, window_seconds: float = 60.0) -> float:
        """Compute throughput (operations per second) over a time window."""
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            recent_count = sum(
                1 for t in self._timestamps if t >= cutoff
            )
        return recent_count / window_seconds

    def get_samples(self, limit: Optional[int] = None) -> List[float]:
        """Get a copy of recorded samples."""
        with self._lock:
            if limit:
                return list(self._samples[-limit:])
            return list(self._samples)

    def get_labeled_samples(self) -> Dict[str, List[float]]:
        """Group samples by label."""
        with self._lock:
            labeled: Dict[str, List[float]] = defaultdict(list)
            for idx, label in self._labels.items():
                if idx < len(self._samples):
                    labeled[label].append(self._samples[idx])
            return dict(labeled)

    def clear(self) -> None:
        """Clear all recorded samples."""
        with self._lock:
            self._samples.clear()
            self._timestamps.clear()
            self._labels.clear()
            self._start_times.clear()

    def snapshot(self) -> Dict[str, Any]:
        """Take a full snapshot of current state."""
        stats = self.get_statistics()
        return {
            "name": self.name,
            "statistics": stats,
            "sample_count": stats["count"],
            "throughput_1m": self.get_throughput(60.0),
            "throughput_5m": self.get_throughput(300.0),
        }


# ── Latency benchmark runner ──────────────────────────────────────────


@dataclass
class LatencyBenchmarkConfig:
    """Configuration for latency benchmarking."""

    warmup_iterations: int = 5
    measured_iterations: int = 100
    timeout_seconds: float = 30.0
    track_time_to_first_token: bool = False
    track_inter_token_latency: bool = False
    percentiles_to_report: List[float] = field(
        default_factory=lambda: [50, 75, 90, 95, 99]
    )


class LatencyBenchmark:
    """Runs latency benchmarks with warmup and statistical analysis."""

    def __init__(self, config: Optional[LatencyBenchmarkConfig] = None) -> None:
        self.config = config or LatencyBenchmarkConfig()

    def run_benchmark(
        self,
        func: Callable[[], Any],
        name: str = "benchmark",
    ) -> Dict[str, Any]:
        """Run a latency benchmark against a callable."""
        tracker = LatencyTracker(name=name)

        # Warmup
        logger.info("Warming up '%s' with %d iterations", name, self.config.warmup_iterations)
        for _ in range(self.config.warmup_iterations):
            try:
                func()
            except Exception:
                pass

        # Measured runs
        logger.info("Measuring '%s' with %d iterations", name, self.config.measured_iterations)
        errors = 0
        for i in range(self.config.measured_iterations):
            try:
                start = time.monotonic()
                func()
                elapsed_ms = (time.monotonic() - start) * 1000.0
                tracker.record(elapsed_ms, label=f"iter_{i}")
            except Exception as exc:
                errors += 1
                logger.warning("Iteration %d failed: %s", i, exc)

        stats = tracker.get_statistics()
        stats["errors"] = errors
        stats["error_rate"] = errors / self.config.measured_iterations if self.config.measured_iterations > 0 else 0.0

        return {
            "name": name,
            "config": {
                "warmup": self.config.warmup_iterations,
                "measured": self.config.measured_iterations,
            },
            "statistics": stats,
            "percentiles": {
                f"p{int(p)}": tracker.get_percentile(p)
                for p in self.config.percentiles_to_report
            },
        }


# ── LatencyMetric class ───────────────────────────────────────────────


@dataclass
class LatencyScoringConfig:
    """Configuration for latency scoring."""

    target_p50_ms: float = 500.0
    target_p95_ms: float = 2000.0
    target_p99_ms: float = 5000.0
    target_throughput_rps: float = 10.0
    target_ttft_ms: float = 200.0
    scoring_mode: str = "composite"  # composite | threshold
    composite_weights: Dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.composite_weights:
            self.composite_weights = {
                "p50": 0.30,
                "p95": 0.25,
                "p99": 0.20,
                "throughput": 0.15,
                "consistency": 0.10,
            }


class LatencyMetric:
    """Comprehensive latency measurement and scoring.

    Provides percentile measurement (P50/P95/P99), throughput analysis,
    consistency scoring, and latency degradation detection.

    Usage:
        metric = LatencyMetric()
        metric.record(120.5)
        metric.record(135.2)
        result = metric.evaluate()
        score = metric.score(expected=None, actual="")
    """

    def __init__(self, config: Optional[LatencyScoringConfig] = None) -> None:
        self.config = config or LatencyScoringConfig()
        self._tracker = LatencyTracker(name="latency_metric")
        self._baseline: Optional[Dict[str, float]] = None
        logger.debug("LatencyMetric initialized")

    def record(self, latency_ms: float, label: Optional[str] = None) -> None:
        """Record a latency measurement."""
        self._tracker.record(latency_ms, label)

    def record_batch(self, latencies_ms: List[float]) -> None:
        """Record a batch of latency measurements."""
        for lat in latencies_ms:
            self._tracker.record(lat)

    def set_baseline(self, statistics: Dict[str, float]) -> None:
        """Set baseline statistics for regression comparison."""
        self._baseline = statistics

    @contextmanager
    def measure(
        self, label: Optional[str] = None
    ) -> Generator[Dict[str, Any], None, None]:
        """Context manager that measures and records latency."""
        with self._tracker.measure(label) as info:
            yield info

    def score(
        self,
        expected: Optional[str],
        actual: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> float:
        """Compute latency score in [0, 1] where 1.0 = meets targets."""
        result = self.evaluate(context)
        return result["composite_score"]

    def score_detailed(
        self,
        expected: Optional[str],
        actual: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, float]:
        """Return detailed latency sub-scores."""
        result = self.evaluate(context)
        return {
            "latency_composite": result["composite_score"],
            "p50_score": result["p50_score"],
            "p95_score": result["p95_score"],
            "p99_score": result["p99_score"],
            "throughput_score": result["throughput_score"],
            "consistency_score": result["consistency_score"],
        }

    def evaluate(
        self,
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Full latency evaluation."""
        stats = self._tracker.get_statistics()
        throughput = self._tracker.get_throughput(60.0)

        # Score each metric against targets
        p50 = stats.get("p50", 0.0)
        p95 = stats.get("p95", 0.0)
        p99 = stats.get("p99", 0.0)
        cv = stats.get("cv", 1.0)

        # Scores: 1.0 = meets target, decreasing as latency increases
        p50_score = max(0.0, min(1.0, self.config.target_p50_ms / max(p50, 1.0)))
        p95_score = max(0.0, min(1.0, self.config.target_p95_ms / max(p95, 1.0)))
        p99_score = max(0.0, min(1.0, self.config.target_p99_ms / max(p99, 1.0)))

        throughput_score = max(0.0, min(1.0, throughput / max(self.config.target_throughput_rps, 0.1)))

        # Consistency: lower CV = more consistent
        consistency_score = max(0.0, min(1.0, 1.0 - min(cv, 1.0)))

        # Composite
        weights = self.config.composite_weights
        composite = (
            weights.get("p50", 0.3) * p50_score
            + weights.get("p95", 0.25) * p95_score
            + weights.get("p99", 0.2) * p99_score
            + weights.get("throughput", 0.15) * throughput_score
            + weights.get("consistency", 0.1) * consistency_score
        )

        # Baseline comparison
        regression: Optional[Dict[str, Any]] = None
        if self._baseline:
            regression = self._detect_regression(stats, self._baseline)

        return {
            "composite_score": composite,
            "p50": p50,
            "p95": p95,
            "p99": p99,
            "p50_score": p50_score,
            "p95_score": p95_score,
            "p99_score": p99_score,
            "throughput_rps": throughput,
            "throughput_score": throughput_score,
            "consistency_cv": cv,
            "consistency_score": consistency_score,
            "statistics": stats,
            "regression": regression,
        }

    def _detect_regression(
        self,
        current: Dict[str, float],
        baseline: Dict[str, float],
        threshold: float = 1.5,
    ) -> Dict[str, Any]:
        """Detect latency regression against baseline."""
        regressions: List[Dict[str, Any]] = []

        for key in ["p50", "p95", "p99", "mean"]:
            base_val = baseline.get(key, 0)
            curr_val = current.get(key, 0)
            if base_val > 0:
                ratio = curr_val / base_val
                if ratio > threshold:
                    regressions.append({
                        "metric": key,
                        "baseline": round(base_val, 2),
                        "current": round(curr_val, 2),
                        "ratio": round(ratio, 2),
                        "severity": "high" if ratio > 2.0 else "medium",
                    })

        return {
            "has_regression": len(regressions) > 0,
            "regressions": regressions,
            "regression_count": len(regressions),
        }

    def get_statistics(self) -> Dict[str, float]:
        """Get raw latency statistics."""
        return self._tracker.get_statistics()

    def get_percentile(self, p: float) -> float:
        """Get a specific percentile value."""
        return self._tracker.get_percentile(p)

    def get_all_percentiles(
        self, ps: Optional[List[float]] = None
    ) -> Dict[str, float]:
        """Get multiple percentiles at once."""
        percentiles = ps or [10, 25, 50, 75, 90, 95, 99]
        return {f"p{int(p)}": self._tracker.get_percentile(p) for p in percentiles}

    def clear(self) -> None:
        """Clear all recorded measurements."""
        self._tracker.clear()

    def explain(self, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Generate human-readable latency explanation."""
        result = self.evaluate(context)
        explanations: List[str] = []

        if result["p50_score"] < 0.5:
            explanations.append(
                f"P50 latency ({result['p50']:.0f}ms) significantly exceeds "
                f"target ({self.config.target_p50_ms:.0f}ms)"
            )
        if result["p95_score"] < 0.5:
            explanations.append(
                f"P95 latency ({result['p95']:.0f}ms) significantly exceeds "
                f"target ({self.config.target_p95_ms:.0f}ms)"
            )
        if result["p99_score"] < 0.5:
            explanations.append(
                f"P99 latency ({result['p99']:.0f}ms) significantly exceeds "
                f"target ({self.config.target_p99_ms:.0f}ms)"
            )
        if result["consistency_cv"] > 0.5:
            explanations.append(
                f"High coefficient of variation ({result['consistency_cv']:.2f}) "
                f"indicates inconsistent latency"
            )
        if result.get("regression", {}).get("has_regression"):
            explanations.append("Latency regression detected vs baseline")

        if not explanations:
            explanations.append("Latency is within acceptable bounds")

        return {
            "composite_score": result["composite_score"],
            "explanations": explanations,
            "details": result,
        }


# ── Standalone metric functions ────────────────────────────────────────


_global_latency_tracker = LatencyTracker(name="global")


def latency_score(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone composite latency score for pipeline registration."""
    return LatencyMetric().score(expected, actual, context)


def latency_p50(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone P50 latency score."""
    metric = LatencyMetric()
    return metric.score_detailed(expected, actual, context).get("p50_score", 0.0)


def latency_p95(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone P95 latency score."""
    metric = LatencyMetric()
    return metric.score_detailed(expected, actual, context).get("p95_score", 0.0)


def latency_p99(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone P99 latency score."""
    metric = LatencyMetric()
    return metric.score_detailed(expected, actual, context).get("p99_score", 0.0)


def register_all_latency_metrics(
    pipeline: Any,
    prefix: str = "latency",
    weights: Optional[Dict[str, float]] = None,
) -> None:
    """Register all latency metric functions with a pipeline."""
    default_weights = {
        f"{prefix}.composite": 0.30,
        f"{prefix}.p50": 0.20,
        f"{prefix}.p95": 0.20,
        f"{prefix}.p99": 0.15,
        f"{prefix}.throughput": 0.15,
    }
    w = weights or default_weights

    metric_map = {
        f"{prefix}.composite": latency_score,
        f"{prefix}.p50": latency_p50,
        f"{prefix}.p95": latency_p95,
        f"{prefix}.p99": latency_p99,
    }

    for name, fn in metric_map.items():
        pipeline.register_metric(name, fn, weight=w.get(name, 0.1))
