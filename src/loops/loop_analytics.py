"""Analytics and optimization for loop execution.

Provides LoopAnalytics for tracking loop performance, analyzing iteration
patterns, computing cost breakdowns, and generating optimization suggestions.
Integrates with LoopObserver and LoopCostTracker to produce actionable
reports on loop behavior.

Usage::

    analytics = LoopAnalytics(observer=observer, cost_tracker=tracker)
    report = analytics.analyze(result)
    print(report.summary())
    for suggestion in report.optimization_suggestions:
        print(f"  - {suggestion}")
"""

from __future__ import annotations

import json
import logging
import statistics
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Sequence,
    Tuple,
    Union,
)

from .cost_tracker import LoopCostTracker, StepCost
from .engine import LoopResult, LoopTerminationReason, StepOutcome, StepResult
from .observer import LoopObserver, PerformanceMetrics, StepTimelineEntry

logger = logging.getLogger(__name__)


class InsightSeverity(Enum):
    """Severity of an optimization insight."""
    INFO = "info"
    SUGGESTION = "suggestion"
    WARNING = "warning"
    CRITICAL = "critical"


class PatternType(Enum):
    """Types of iteration patterns detected."""
    STABLE = "stable"
    DEGRADING = "degrading"
    OSCILLATING = "oscillating"
    IMPROVING = "improving"
    ERRATIC = "erratic"


@dataclass
class IterationStats:
    """Statistics for a single iteration or window of iterations."""
    start_iteration: int = 0
    end_iteration: int = 0
    count: int = 0
    avg_duration_ms: float = 0.0
    min_duration_ms: float = 0.0
    max_duration_ms: float = 0.0
    std_dev_ms: float = 0.0
    error_count: int = 0
    error_rate: float = 0.0
    total_tokens: int = 0
    avg_tokens: float = 0.0
    total_cost: float = 0.0
    avg_cost: float = 0.0
    continuation_rate: float = 0.0
    stop_rate: float = 0.0
    pause_rate: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "start_iteration": self.start_iteration,
            "end_iteration": self.end_iteration,
            "count": self.count,
            "avg_duration_ms": round(self.avg_duration_ms, 2),
            "min_duration_ms": round(self.min_duration_ms, 2),
            "max_duration_ms": round(self.max_duration_ms, 2),
            "std_dev_ms": round(self.std_dev_ms, 2),
            "error_count": self.error_count,
            "error_rate": round(self.error_rate, 4),
            "total_tokens": self.total_tokens,
            "avg_tokens": round(self.avg_tokens, 2),
            "total_cost": round(self.total_cost, 6),
            "avg_cost": round(self.avg_cost, 6),
            "continuation_rate": round(self.continuation_rate, 4),
            "stop_rate": round(self.stop_rate, 4),
            "pause_rate": round(self.pause_rate, 4),
        }


@dataclass
class CostAnalysis:
    """Detailed cost analysis of a loop execution."""
    total_cost_usd: float = 0.0
    cost_per_iteration: float = 0.0
    cost_per_step_ms: float = 0.0
    cost_trend: str = "stable"
    projected_total: float = 0.0
    projected_iterations: int = 0
    budget_utilization: float = 0.0
    most_expensive_iteration: int = 0
    most_expensive_cost: float = 0.0
    cost_by_model: Dict[str, float] = field(default_factory=dict)
    cost_by_phase: Dict[str, float] = field(default_factory=dict)
    cost_distribution: Dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_cost_usd": round(self.total_cost_usd, 6),
            "cost_per_iteration": round(self.cost_per_iteration, 6),
            "cost_per_step_ms": round(self.cost_per_step_ms, 8),
            "cost_trend": self.cost_trend,
            "projected_total": round(self.projected_total, 6),
            "projected_iterations": self.projected_iterations,
            "budget_utilization": round(self.budget_utilization, 4),
            "most_expensive_iteration": self.most_expensive_iteration,
            "most_expensive_cost": round(self.most_expensive_cost, 6),
            "cost_by_model": {k: round(v, 6) for k, v in self.cost_by_model.items()},
            "cost_by_phase": {k: round(v, 6) for k, v in self.cost_by_phase.items()},
            "cost_distribution": self.cost_distribution,
        }


@dataclass
class OptimizationInsight:
    """A single optimization insight or suggestion."""
    severity: InsightSeverity = InsightSeverity.INFO
    category: str = ""
    title: str = ""
    description: str = ""
    metric_name: str = ""
    current_value: Any = None
    recommended_value: Any = None
    estimated_savings: str = ""
    confidence: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "severity": self.severity.value,
            "category": self.category,
            "title": self.title,
            "description": self.description,
            "metric_name": self.metric_name,
            "current_value": self.current_value,
            "recommended_value": self.recommended_value,
            "estimated_savings": self.estimated_savings,
            "confidence": round(self.confidence, 2),
        }


@dataclass
class PatternAnalysis:
    """Analysis of iteration patterns."""
    pattern_type: PatternType = PatternType.STABLE
    description: str = ""
    affected_metric: str = ""
    window_size: int = 10
    trend_direction: str = "flat"
    trend_strength: float = 0.0
    anomalies: List[int] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "pattern_type": self.pattern_type.value,
            "description": self.description,
            "affected_metric": self.affected_metric,
            "window_size": self.window_size,
            "trend_direction": self.trend_direction,
            "trend_strength": round(self.trend_strength, 4),
            "anomalies": self.anomalies,
        }


@dataclass
class AnalyticsReport:
    """Complete analytics report for a loop execution."""
    loop_id: str = ""
    total_iterations: int = 0
    termination_reason: str = ""
    total_duration_ms: float = 0.0
    success: bool = False
    overall_stats: IterationStats = field(default_factory=IterationStats)
    window_stats: List[IterationStats] = field(default_factory=list)
    cost_analysis: CostAnalysis = field(default_factory=CostAnalysis)
    patterns: List[PatternAnalysis] = field(default_factory=list)
    optimization_suggestions: List[OptimizationInsight] = field(default_factory=list)
    error_analysis: Dict[str, Any] = field(default_factory=dict)
    performance_summary: Dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=datetime.utcnow)

    def summary(self) -> str:
        """Return a human-readable summary."""
        lines = [
            f"Loop: {self.loop_id}",
            f"Iterations: {self.total_iterations}",
            f"Duration: {self.total_duration_ms:.0f}ms",
            f"Success: {self.success}",
            f"Termination: {self.termination_reason}",
            f"Avg step: {self.overall_stats.avg_duration_ms:.1f}ms",
            f"Error rate: {self.overall_stats.error_rate:.1%}",
            f"Total cost: ${self.cost_analysis.total_cost_usd:.4f}",
            f"Cost/iteration: ${self.cost_analysis.cost_per_iteration:.6f}",
            f"Optimization suggestions: {len(self.optimization_suggestions)}",
        ]
        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "loop_id": self.loop_id,
            "total_iterations": self.total_iterations,
            "termination_reason": self.termination_reason,
            "total_duration_ms": round(self.total_duration_ms, 2),
            "success": self.success,
            "overall_stats": self.overall_stats.to_dict(),
            "window_stats": [w.to_dict() for w in self.window_stats],
            "cost_analysis": self.cost_analysis.to_dict(),
            "patterns": [p.to_dict() for p in self.patterns],
            "optimization_suggestions": [s.to_dict() for s in self.optimization_suggestions],
            "error_analysis": self.error_analysis,
            "performance_summary": self.performance_summary,
            "timestamp": self.timestamp.isoformat(),
        }


class LoopAnalytics:
    """Analytics engine for loop performance analysis.

    Collects data from LoopResult, LoopObserver, and LoopCostTracker
    to produce comprehensive reports with optimization suggestions.

    Usage::

        analytics = LoopAnalytics(observer=observer, cost_tracker=tracker)
        report = analytics.analyze(result)
        analytics.save_report(report, "report.json")
    """

    def __init__(
        self,
        observer: Optional[LoopObserver] = None,
        cost_tracker: Optional[LoopCostTracker] = None,
        window_size: int = 10,
        anomaly_threshold: float = 2.0,
    ) -> None:
        self._observer = observer
        self._cost_tracker = cost_tracker
        self._window_size = window_size
        self._anomaly_threshold = anomaly_threshold
        self._reports: List[AnalyticsReport] = []
        self._lock = threading.Lock()

    @property
    def report_count(self) -> int:
        return len(self._reports)

    def analyze(self, result: LoopResult) -> AnalyticsReport:
        """Analyze a LoopResult and produce a full report.

        Args:
            result: The LoopResult to analyze.

        Returns:
            AnalyticsReport with all insights.
        """
        report = AnalyticsReport(
            loop_id=result.loop_id,
            total_iterations=result.total_iterations,
            termination_reason=result.termination_reason.value,
            total_duration_ms=result.total_elapsed_ms,
            success=result.success,
        )

        report.overall_stats = self._compute_overall_stats(result)
        report.window_stats = self._compute_window_stats(result)
        report.cost_analysis = self._compute_cost_analysis(result)
        report.patterns = self._detect_patterns(result)
        report.error_analysis = self._analyze_errors(result)
        report.performance_summary = self._build_performance_summary(result)
        report.optimization_suggestions = self._generate_suggestions(
            result, report.overall_stats, report.cost_analysis, report.patterns
        )

        with self._lock:
            self._reports.append(report)

        logger.info("Analytics report generated for %s: %d suggestions",
                     result.loop_id, len(report.optimization_suggestions))

        return report

    def _compute_overall_stats(self, result: LoopResult) -> IterationStats:
        """Compute overall iteration statistics."""
        outcomes = result.step_outcomes
        if not outcomes:
            return IterationStats()

        durations = [o.elapsed_ms for o in outcomes]
        errors = [o for o in outcomes if o.error]
        continuations = [o for o in outcomes if o.result == StepResult.CONTINUE]
        stops = [o for o in outcomes if o.result == StepResult.STOP]
        pauses = [o for o in outcomes if o.result == StepResult.PAUSE]

        tokens = []
        costs = []
        if self._cost_tracker:
            for o in outcomes:
                step_cost = self._cost_tracker.get_step_cost(o.iteration)
                if step_cost:
                    tokens.append(step_cost.token_usage.total_tokens)
                    costs.append(step_cost.total_cost)

        stats = IterationStats(
            start_iteration=outcomes[0].iteration if outcomes else 0,
            end_iteration=outcomes[-1].iteration if outcomes else 0,
            count=len(outcomes),
            avg_duration_ms=statistics.mean(durations) if durations else 0.0,
            min_duration_ms=min(durations) if durations else 0.0,
            max_duration_ms=max(durations) if durations else 0.0,
            std_dev_ms=statistics.stdev(durations) if len(durations) > 1 else 0.0,
            error_count=len(errors),
            error_rate=len(errors) / len(outcomes) if outcomes else 0.0,
            total_tokens=sum(tokens),
            avg_tokens=statistics.mean(tokens) if tokens else 0.0,
            total_cost=sum(costs),
            avg_cost=statistics.mean(costs) if costs else 0.0,
            continuation_rate=len(continuations) / len(outcomes) if outcomes else 0.0,
            stop_rate=len(stops) / len(outcomes) if outcomes else 0.0,
            pause_rate=len(pauses) / len(outcomes) if outcomes else 0.0,
        )
        return stats

    def _compute_window_stats(self, result: LoopResult) -> List[IterationStats]:
        """Compute per-window statistics."""
        outcomes = result.step_outcomes
        if not outcomes:
            return []

        windows: List[IterationStats] = []
        for i in range(0, len(outcomes), self._window_size):
            window = outcomes[i:i + self._window_size]
            durations = [o.elapsed_ms for o in window]
            errors = [o for o in window if o.error]

            tokens = []
            costs = []
            if self._cost_tracker:
                for o in window:
                    sc = self._cost_tracker.get_step_cost(o.iteration)
                    if sc:
                        tokens.append(sc.token_usage.total_tokens)
                        costs.append(sc.total_cost)

            windows.append(IterationStats(
                start_iteration=window[0].iteration,
                end_iteration=window[-1].iteration,
                count=len(window),
                avg_duration_ms=statistics.mean(durations),
                min_duration_ms=min(durations),
                max_duration_ms=max(durations),
                std_dev_ms=statistics.stdev(durations) if len(durations) > 1 else 0.0,
                error_count=len(errors),
                error_rate=len(errors) / len(window),
                total_tokens=sum(tokens),
                avg_tokens=statistics.mean(tokens) if tokens else 0.0,
                total_cost=sum(costs),
                avg_cost=statistics.mean(costs) if costs else 0.0,
            ))
        return windows

    def _compute_cost_analysis(self, result: LoopResult) -> CostAnalysis:
        """Compute detailed cost analysis."""
        analysis = CostAnalysis()

        if not self._cost_tracker:
            return analysis

        snapshot = self._cost_tracker.snapshot()
        analysis.total_cost_usd = snapshot.get("total_cost", 0.0)
        analysis.cost_per_iteration = self._cost_tracker.get_cost_per_iteration()

        total_ms = result.total_elapsed_ms
        if total_ms > 0:
            analysis.cost_per_step_ms = analysis.total_cost_usd / (total_ms / 1000.0)

        budget_usage = self._cost_tracker.get_budget_usage()
        cost_data = budget_usage.get("cost", {})
        analysis.budget_utilization = cost_data.get("percent", 0.0) / 100.0

        step_costs = self._cost_tracker.get_cost_history()
        if step_costs:
            costs = [sc.get("total_cost", 0) for sc in step_costs]
            max_cost_idx = costs.index(max(costs))
            analysis.most_expensive_iteration = step_costs[max_cost_idx].get("iteration", 0)
            analysis.most_expensive_cost = max(costs)

            analysis.cost_distribution = {
                "min": round(min(costs), 6),
                "max": round(max(costs), 6),
                "median": round(statistics.median(costs), 6),
                "p90": round(sorted(costs)[int(len(costs) * 0.9)], 6) if len(costs) > 1 else 0,
            }

            if len(costs) >= 4:
                first_half = costs[:len(costs) // 2]
                second_half = costs[len(costs) // 2:]
                avg_first = statistics.mean(first_half)
                avg_second = statistics.mean(second_half)
                if avg_second > avg_first * 1.2:
                    analysis.cost_trend = "increasing"
                elif avg_second < avg_first * 0.8:
                    analysis.cost_trend = "decreasing"
                else:
                    analysis.cost_trend = "stable"

            remaining = self._cost_tracker.estimate_remaining_budget()
            if analysis.cost_per_iteration > 0:
                remaining_iters = remaining.get("iterations_remaining", 0)
                analysis.projected_total = analysis.total_cost_usd + (
                    analysis.cost_per_iteration * remaining_iters
                )
                analysis.projected_iterations = remaining_iters

        token_breakdown = self._cost_tracker.get_token_breakdown()
        analysis.cost_by_model = snapshot.get("summary", {}).get("model_costs", {})

        return analysis

    def _detect_patterns(self, result: LoopResult) -> List[PatternAnalysis]:
        """Detect iteration patterns (stable, degrading, oscillating, etc.)."""
        patterns: List[PatternAnalysis] = []
        outcomes = result.step_outcomes

        if len(outcomes) < 4:
            return patterns

        durations = [o.elapsed_ms for o in outcomes]
        patterns.append(self._analyze_trend(durations, "duration_ms"))

        error_pattern = self._detect_error_patterns(outcomes)
        if error_pattern:
            patterns.append(error_pattern)

        return patterns

    def _analyze_trend(self, values: List[float], metric_name: str) -> PatternAnalysis:
        """Analyze a time series for trends."""
        if len(values) < 4:
            return PatternAnalysis(pattern_type=PatternType.STABLE, affected_metric=metric_name)

        n = len(values)
        x_mean = (n - 1) / 2.0
        y_mean = statistics.mean(values)

        numerator = sum((i - x_mean) * (v - y_mean) for i, v in enumerate(values))
        denominator = sum((i - x_mean) ** 2 for i in range(n))

        if denominator == 0:
            return PatternAnalysis(pattern_type=PatternType.STABLE, affected_metric=metric_name)

        slope = numerator / denominator
        std_dev = statistics.stdev(values) if len(values) > 1 else 1.0

        if std_dev > 0:
            normalized_slope = slope / std_dev
        else:
            normalized_slope = 0.0

        trend_strength = abs(normalized_slope)
        anomalies = self._find_anomalies(values)

        if trend_strength < 0.1:
            pattern_type = PatternType.STABLE
            direction = "flat"
        elif normalized_slope > 0.1:
            pattern_type = PatternType.DEGRADING
            direction = "up"
        else:
            pattern_type = PatternType.IMPROVING
            direction = "down"

        if anomalies and len(anomalies) > len(values) * 0.2:
            pattern_type = PatternType.ERRATIC

        if trend_strength > 0.3 and direction == "up" and not anomalies:
            pass
        elif self._detect_oscillation(values):
            pattern_type = PatternType.OSCILLATING
            direction = "oscillating"

        descriptions = {
            PatternType.STABLE: f"{metric_name} is stable across iterations.",
            PatternType.DEGRADING: f"{metric_name} is increasing (degrading) over time.",
            PatternType.IMPROVING: f"{metric_name} is decreasing (improving) over time.",
            PatternType.OSCILLATING: f"{metric_name} oscillates between high and low values.",
            PatternType.ERRATIC: f"{metric_name} has erratic behavior with frequent anomalies.",
        }

        return PatternAnalysis(
            pattern_type=pattern_type,
            description=descriptions[pattern_type],
            affected_metric=metric_name,
            trend_direction=direction,
            trend_strength=trend_strength,
            anomalies=anomalies,
        )

    def _detect_oscillation(self, values: List[float]) -> bool:
        """Check if values oscillate (alternate above/below median)."""
        if len(values) < 6:
            return False
        median = statistics.median(values)
        above_below = [1 if v > median else -1 for v in values]
        sign_changes = sum(
            1 for i in range(1, len(above_below))
            if above_below[i] != above_below[i - 1]
        )
        return sign_changes > len(values) * 0.6

    def _find_anomalies(self, values: List[float]) -> List[int]:
        """Find iteration indices with anomalous values."""
        if len(values) < 4:
            return []
        mean = statistics.mean(values)
        std_dev = statistics.stdev(values)
        if std_dev == 0:
            return []
        return [
            i for i, v in enumerate(values)
            if abs(v - mean) > self._anomaly_threshold * std_dev
        ]

    def _detect_error_patterns(self, outcomes: List[StepOutcome]) -> Optional[PatternAnalysis]:
        """Detect error clustering patterns."""
        error_iters = [o.iteration for o in outcomes if o.error]
        if not error_iters:
            return None

        error_rate = len(error_iters) / len(outcomes)

        consecutive = 0
        max_consecutive = 0
        clusters: List[List[int]] = []
        current_cluster: List[int] = []

        for i, o in enumerate(outcomes):
            if o.error:
                consecutive += 1
                current_cluster.append(o.iteration)
            else:
                if consecutive > 0:
                    clusters.append(current_cluster)
                    current_cluster = []
                consecutive = 0
                max_consecutive = max(max_consecutive, consecutive)

        if current_cluster:
            clusters.append(current_cluster)

        large_clusters = [c for c in clusters if len(c) >= 3]

        if large_clusters:
            return PatternAnalysis(
                pattern_type=PatternType.ERRATIC,
                description=f"Error clustering detected: {len(large_clusters)} "
                           f"clusters of 3+ consecutive errors (rate: {error_rate:.1%})",
                affected_metric="error_rate",
                anomalies=error_iters,
            )
        return None

    def _analyze_errors(self, result: LoopResult) -> Dict[str, Any]:
        """Analyze error patterns and types."""
        errors = [o for o in result.step_outcomes if o.error]
        if not errors:
            return {"total_errors": 0, "error_types": {}, "error_iterations": []}

        error_types: Dict[str, int] = defaultdict(int)
        for o in errors:
            error_msg = o.error or "unknown"
            error_type = error_msg.split(":")[0] if ":" in error_msg else error_msg[:50]
            error_types[error_type] += 1

        return {
            "total_errors": len(errors),
            "error_rate": len(errors) / len(result.step_outcomes) if result.step_outcomes else 0,
            "error_types": dict(error_types),
            "error_iterations": [o.iteration for o in errors],
            "first_error_iteration": errors[0].iteration if errors else None,
            "last_error_iteration": errors[-1].iteration if errors else None,
        }

    def _build_performance_summary(self, result: LoopResult) -> Dict[str, Any]:
        """Build a performance summary."""
        summary: Dict[str, Any] = {
            "total_steps": result.total_iterations,
            "total_duration_ms": result.total_elapsed_ms,
        }

        if self._observer:
            metrics = self._observer.get_metrics()
            summary.update({
                "p50_duration_ms": metrics.p50_duration_ms,
                "p90_duration_ms": metrics.p90_duration_ms,
                "p99_duration_ms": metrics.p99_duration_ms,
                "throughput_steps_per_second": metrics.throughput_steps_per_second,
                "total_tokens": metrics.total_tokens,
                "avg_tokens_per_step": metrics.avg_tokens_per_step,
            })

        if self._cost_tracker:
            summary["total_cost_usd"] = self._cost_tracker.total_cost
            summary["avg_cost_per_iteration"] = self._cost_tracker.get_cost_per_iteration()

        return summary

    def _generate_suggestions(
        self,
        result: LoopResult,
        stats: IterationStats,
        cost: CostAnalysis,
        patterns: List[PatternAnalysis],
    ) -> List[OptimizationInsight]:
        """Generate optimization suggestions based on analysis."""
        suggestions: List[OptimizationInsight] = []

        if stats.error_rate > 0.1:
            suggestions.append(OptimizationInsight(
                severity=InsightSeverity.WARNING,
                category="reliability",
                title="High error rate",
                description=f"Error rate is {stats.error_rate:.1%}. Consider adding retry "
                           f"logic or improving error handling in step_fn.",
                metric_name="error_rate",
                current_value=f"{stats.error_rate:.1%}",
                recommended_value="< 5%",
                confidence=0.9,
            ))

        if stats.avg_duration_ms > 5000:
            suggestions.append(OptimizationInsight(
                severity=InsightSeverity.SUGGESTION,
                category="performance",
                title="Slow step execution",
                description=f"Average step duration is {stats.avg_duration_ms:.0f}ms. "
                           f"Consider optimizing the step function or reducing I/O.",
                metric_name="avg_duration_ms",
                current_value=f"{stats.avg_duration_ms:.0f}ms",
                recommended_value="< 1000ms",
                estimated_savings=f"{(stats.avg_duration_ms - 1000) * stats.count:.0f}ms total",
                confidence=0.8,
            ))

        for pattern in patterns:
            if pattern.pattern_type == PatternType.DEGRADING:
                suggestions.append(OptimizationInsight(
                    severity=InsightSeverity.WARNING,
                    category="stability",
                    title=f"Degradation in {pattern.affected_metric}",
                    description=pattern.description,
                    metric_name=pattern.affected_metric,
                    trend_direction=pattern.trend_direction,
                    confidence=0.7,
                ))
            elif pattern.pattern_type == PatternType.ERRATIC:
                suggestions.append(OptimizationInsight(
                    severity=InsightSeverity.WARNING,
                    category="stability",
                    title=f"Erratic behavior in {pattern.affected_metric}",
                    description=pattern.description,
                    metric_name=pattern.affected_metric,
                    confidence=0.6,
                ))

        if cost.cost_trend == "increasing":
            suggestions.append(OptimizationInsight(
                severity=InsightSeverity.SUGGESTION,
                category="cost",
                title="Cost is increasing per iteration",
                description="Cost per iteration is trending upward. Check for growing "
                           "context or increasing token usage.",
                metric_name="cost_trend",
                current_value="increasing",
                confidence=0.75,
            ))

        if cost.budget_utilization > 0.9:
            suggestions.append(OptimizationInsight(
                severity=InsightSeverity.CRITICAL,
                category="budget",
                title="Budget nearly exhausted",
                description=f"Budget utilization is {cost.budget_utilization:.1%}. "
                           f"Consider increasing the budget or reducing usage.",
                metric_name="budget_utilization",
                current_value=f"{cost.budget_utilization:.1%}",
                recommended_value="< 90%",
                confidence=0.95,
            ))

        if stats.pause_rate > 0.1:
            suggestions.append(OptimizationInsight(
                severity=InsightSeverity.INFO,
                category="flow",
                title="Frequent pauses detected",
                description=f"Loop paused {stats.pause_rate:.1%} of the time. "
                           f"Check if pause_on_error is causing excessive interruptions.",
                metric_name="pause_rate",
                current_value=f"{stats.pause_rate:.1%}",
                confidence=0.5,
            ))

        if result.termination_reason == LoopTerminationReason.MAX_ITERATIONS:
            suggestions.append(OptimizationInsight(
                severity=InsightSeverity.SUGGESTION,
                category="completion",
                title="Hit max iterations",
                description="Loop terminated due to max_iterations limit. "
                           "Consider increasing the limit or improving termination conditions.",
                metric_name="termination_reason",
                current_value="max_iterations",
                confidence=0.6,
            ))

        return suggestions

    def get_reports(self, last_n: Optional[int] = None) -> List[AnalyticsReport]:
        """Get generated reports."""
        with self._lock:
            reports = list(self._reports)
        if last_n:
            reports = reports[-last_n:]
        return reports

    def save_report(self, report: AnalyticsReport, path: str) -> None:
        """Save a report to a JSON file."""
        data = report.to_dict()
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, default=str)
        logger.info("Report saved to %s", path)

    def clear(self) -> None:
        """Clear all stored reports."""
        with self._lock:
            self._reports.clear()
