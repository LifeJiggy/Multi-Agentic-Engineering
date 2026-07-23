"""
Rule analytics for the Multi-Agent Engineering System.

Provides RuleAnalytics tracking rule effectiveness, trigger frequency,
false positive rates, performance metrics, and optimization suggestions.
Supports real-time tracking, time-windowed analysis, and export.

Usage:
    from src.rules.rule_analytics import RuleAnalytics

    analytics = RuleAnalytics(rule_engine=engine)
    analytics.record_result(result)
    report = analytics.get_report()
    suggestions = analytics.suggest_optimizations()
"""

from __future__ import annotations

import logging
import math
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
    Type,
    Union,
)

from .engine import (
    EvaluationReport,
    Rule,
    RuleChain,
    RuleEngine,
    RuleResult,
    RuleSeverity,
    RuleType,
    Verdict,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class MetricType(Enum):
    """Types of tracked metrics."""
    TRIGGER_FREQUENCY = "trigger_frequency"
    PASS_RATE = "pass_rate"
    FALSE_POSITIVE_RATE = "false_positive_rate"
    FALSE_NEGATIVE_RATE = "false_negative_rate"
    AVG_DURATION = "avg_duration"
    SEVERITY_DISTRIBUTION = "severity_distribution"
    ERROR_RATE = "error_rate"
    EFFECTIVENESS = "effectiveness"


class OptimizationType(Enum):
    """Types of optimization suggestions."""
    DISABLE_RULE = "disable_rule"
    ADJUST_SEVERITY = "adjust_severity"
    OPTIMIZE_REGEX = "optimize_regex"
    INCREASE_CACHE_TTL = "increase_cache_ttl"
    REDUCE_REDUNDANCY = "reduce_redundancy"
    SPLIT_RULE = "split_rule"
    MERGE_RULES = "merge_rules"
    UPDATE_PATTERNS = "update_patterns"


class TimeWindow(Enum):
    """Analysis time windows."""
    LAST_HOUR = "last_hour"
    LAST_DAY = "last_day"
    LAST_WEEK = "last_week"
    LAST_MONTH = "last_month"
    ALL_TIME = "all_time"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class RuleMetrics:
    """Comprehensive metrics for a single rule."""
    rule_id: str
    rule_name: str
    rule_type: str = ""
    severity: str = ""
    total_evaluations: int = 0
    pass_count: int = 0
    fail_count: int = 0
    skip_count: int = 0
    error_count: int = 0
    total_duration_ms: float = 0.0
    min_duration_ms: float = float("inf")
    max_duration_ms: float = 0.0
    true_positives: int = 0
    false_positives: int = 0
    true_negatives: int = 0
    false_negatives: int = 0
    first_seen: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    hourly_triggers: Dict[str, int] = field(default_factory=lambda: defaultdict(int))

    @property
    def pass_rate(self) -> float:
        active = self.pass_count + self.fail_count
        return self.pass_count / active if active > 0 else 0.0

    @property
    def fail_rate(self) -> float:
        active = self.pass_count + self.fail_count
        return self.fail_count / active if active > 0 else 0.0

    @property
    def trigger_rate(self) -> float:
        """Frequency of non-skip evaluations."""
        active = self.total_evaluations - self.skip_count
        return active / max(self.total_evaluations, 1)

    @property
    def avg_duration_ms(self) -> float:
        active = self.total_evaluations - self.skip_count
        return self.total_duration_ms / active if active > 0 else 0.0

    @property
    def false_positive_rate(self) -> float:
        total_positive = self.true_positives + self.false_positives
        return self.false_positives / total_positive if total_positive > 0 else 0.0

    @property
    def false_negative_rate(self) -> float:
        total_negative = self.true_negatives + self.false_negatives
        return self.false_negatives / total_negative if total_negative > 0 else 0.0

    @property
    def effectiveness(self) -> float:
        """Composite effectiveness score 0.0–1.0."""
        if self.total_evaluations == 0:
            return 0.0

        components = []

        # Trigger rate contributes (rules that never trigger are less effective)
        components.append(min(self.trigger_rate * 2, 1.0) * 0.3)

        # Pass rate contributes (rules that always pass/fail may be too broad/narrow)
        if 0.1 < self.pass_rate < 0.9:
            components.append(1.0 * 0.3)
        else:
            components.append(self.pass_rate * 0.3)

        # Low error rate is good
        error_rate = self.error_count / max(self.total_evaluations, 1)
        components.append(max(0, 1.0 - error_rate * 5) * 0.2)

        # Reasonable duration
        if self.avg_duration_ms < 10:
            components.append(1.0 * 0.2)
        elif self.avg_duration_ms < 100:
            components.append(0.7 * 0.2)
        else:
            components.append(0.3 * 0.2)

        return sum(components)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "rule_name": self.rule_name,
            "rule_type": self.rule_type,
            "severity": self.severity,
            "total_evaluations": self.total_evaluations,
            "pass_count": self.pass_count,
            "fail_count": self.fail_count,
            "skip_count": self.skip_count,
            "error_count": self.error_count,
            "pass_rate": round(self.pass_rate, 4),
            "fail_rate": round(self.fail_rate, 4),
            "trigger_rate": round(self.trigger_rate, 4),
            "avg_duration_ms": round(self.avg_duration_ms, 3),
            "min_duration_ms": round(self.min_duration_ms, 3) if self.min_duration_ms != float("inf") else 0.0,
            "max_duration_ms": round(self.max_duration_ms, 3),
            "false_positive_rate": round(self.false_positive_rate, 4),
            "false_negative_rate": round(self.false_negative_rate, 4),
            "effectiveness": round(self.effectiveness, 4),
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
        }


@dataclass
class OptimizationSuggestion:
    """A suggestion for improving rule performance."""
    suggestion_id: str
    optimization_type: OptimizationType
    rule_id: str
    description: str
    current_value: Any = None
    suggested_value: Any = None
    estimated_impact: float = 0.0
    rationale: str = ""
    priority: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "suggestion_id": self.suggestion_id,
            "optimization_type": self.optimization_type.value,
            "rule_id": self.rule_id,
            "description": self.description,
            "current_value": self.current_value,
            "suggested_value": self.suggested_value,
            "estimated_impact": round(self.estimated_impact, 4),
            "rationale": self.rationale,
            "priority": self.priority,
        }


@dataclass
class AnalyticsReport:
    """Comprehensive analytics report."""
    report_id: str
    generated_at: float
    time_window: str
    total_rules: int = 0
    total_evaluations: int = 0
    overall_pass_rate: float = 0.0
    overall_effectiveness: float = 0.0
    avg_duration_ms: float = 0.0
    rule_metrics: List[RuleMetrics] = field(default_factory=list)
    optimization_suggestions: List[OptimizationSuggestion] = field(default_factory=list)
    severity_distribution: Dict[str, int] = field(default_factory=dict)
    type_distribution: Dict[str, int] = field(default_factory=dict)
    top_performers: List[str] = field(default_factory=list)
    worst_performers: List[str] = field(default_factory=list)
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "report_id": self.report_id,
            "generated_at": self.generated_at,
            "time_window": self.time_window,
            "total_rules": self.total_rules,
            "total_evaluations": self.total_evaluations,
            "overall_pass_rate": round(self.overall_pass_rate, 4),
            "overall_effectiveness": round(self.overall_effectiveness, 4),
            "avg_duration_ms": round(self.avg_duration_ms, 3),
            "severity_distribution": self.severity_distribution,
            "type_distribution": self.type_distribution,
            "top_performers": self.top_performers,
            "worst_performers": self.worst_performers,
            "optimization_count": len(self.optimization_suggestions),
            "rule_metrics_count": len(self.rule_metrics),
        }


@dataclass
class TrendData:
    """Time-series data point for trend analysis."""
    timestamp: float
    value: float
    label: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "value": round(self.value, 4),
            "label": self.label,
        }


# ---------------------------------------------------------------------------
# RuleAnalytics
# ---------------------------------------------------------------------------

class RuleAnalytics:
    """Tracks and analyzes rule performance metrics.

    Provides per-rule metrics, false positive/negative tracking,
    effectiveness scoring, trend analysis, and optimization suggestions.
    """

    def __init__(
        self,
        rule_engine: RuleEngine,
        window_size: int = 1000,
        enable_real_time: bool = True,
    ) -> None:
        self._engine = rule_engine
        self._window_size = window_size
        self._enable_real_time = enable_real_time

        self._metrics: Dict[str, RuleMetrics] = {}
        self._evaluation_history: List[Tuple[float, str, str]] = []  # (timestamp, rule_id, verdict)
        self._hourly_counts: Dict[str, Counter] = defaultdict(Counter)
        self._total_evaluations = 0
        self._suggestion_counter = 0

        logger.info("RuleAnalytics initialized (window=%d, real_time=%s)", window_size, enable_real_time)

    def _get_or_create_metrics(self, rule_id: str, rule_name: str = "") -> RuleMetrics:
        if rule_id not in self._metrics:
            self._metrics[rule_id] = RuleMetrics(
                rule_id=rule_id,
                rule_name=rule_name or rule_id,
            )
        return self._metrics[rule_id]

    def record_result(self, result: RuleResult, rule_type: str = "", severity: str = "") -> None:
        """Record a single rule evaluation result."""
        metrics = self._get_or_create_metrics(result.rule_id, result.rule_name)
        metrics.rule_type = rule_type or metrics.rule_type
        metrics.severity = severity or metrics.severity
        metrics.total_evaluations += 1
        metrics.total_duration_ms += result.duration_ms
        metrics.min_duration_ms = min(metrics.min_duration_ms, result.duration_ms)
        metrics.max_duration_ms = max(metrics.max_duration_ms, result.duration_ms)
        metrics.last_seen = time.time()

        if result.passed:
            metrics.pass_count += 1
        elif result.failed:
            metrics.fail_count += 1
        elif result.verdict == Verdict.SKIP:
            metrics.skip_count += 1
        elif result.verdict == Verdict.ERROR:
            metrics.error_count += 1

        # Track hourly
        hour_key = time.strftime("%Y-%m-%dT%H:00", time.gmtime())
        metrics.hourly_triggers[hour_key] += 1

        # Track history
        self._evaluation_history.append((time.time(), result.rule_id, result.verdict.value))
        self._total_evaluations += 1

        # Trim history
        if len(self._evaluation_history) > self._window_size:
            self._evaluation_history = self._evaluation_history[-self._window_size:]

    def record_evaluation(self, report: EvaluationReport) -> None:
        """Record all results from an evaluation report."""
        for result in report.all_results:
            self.record_result(result)

    def record_feedback(self, rule_id: str, is_true_positive: bool) -> None:
        """Record human feedback on a rule's verdict (for FP/FN tracking)."""
        metrics = self._metrics.get(rule_id)
        if not metrics:
            return

        if is_true_positive:
            metrics.true_positives += 1
        else:
            # If the rule fired but it was a false alarm
            if metrics.fail_count > metrics.pass_count:
                metrics.false_positives += 1
            else:
                metrics.false_negatives += 1

    def get_effectiveness(self, rule_id: str) -> float:
        """Get the effectiveness score for a rule."""
        metrics = self._metrics.get(rule_id)
        return metrics.effectiveness if metrics else 0.0

    def get_false_positive_rate(self, rule_id: str) -> float:
        """Get the false positive rate for a rule."""
        metrics = self._metrics.get(rule_id)
        return metrics.false_positive_rate if metrics else 0.0

    def get_trigger_frequency(self, rule_id: str) -> float:
        """Get the trigger frequency for a rule."""
        metrics = self._metrics.get(rule_id)
        return metrics.trigger_rate if metrics else 0.0

    def get_rule_metrics(self, rule_id: str) -> Optional[RuleMetrics]:
        return self._metrics.get(rule_id)

    def get_all_metrics(self) -> Dict[str, RuleMetrics]:
        return dict(self._metrics)

    def get_top_performers(self, n: int = 10) -> List[RuleMetrics]:
        """Get the top N performing rules by effectiveness."""
        sorted_rules = sorted(
            self._metrics.values(),
            key=lambda m: m.effectiveness,
            reverse=True,
        )
        return sorted_rules[:n]

    def get_worst_performers(self, n: int = 10) -> List[RuleMetrics]:
        """Get the worst N performing rules by effectiveness."""
        sorted_rules = sorted(
            self._metrics.values(),
            key=lambda m: m.effectiveness,
        )
        return sorted_rules[:n]

    def get_rules_by_false_positive_rate(self, min_rate: float = 0.1) -> List[RuleMetrics]:
        """Get rules with high false positive rates."""
        return [
            m for m in self._metrics.values()
            if m.false_positive_rate >= min_rate
        ]

    def suggest_optimizations(self) -> List[OptimizationSuggestion]:
        """Analyze metrics and generate optimization suggestions."""
        suggestions: List[OptimizationSuggestion] = []

        for rule_id, metrics in self._metrics.items():
            # Never-triggering rules
            if metrics.trigger_rate < 0.01 and metrics.total_evaluations > 100:
                suggestions.append(self._make_suggestion(
                    OptimizationType.DISABLE_RULE,
                    rule_id,
                    f"Rule '{metrics.rule_name}' triggers on <1% of evaluations",
                    current_value="enabled",
                    suggested_value="disabled",
                    impact=0.3,
                    rationale="Rule rarely triggers; consider disabling to reduce overhead",
                    priority=2,
                ))

            # High false positive rate
            if metrics.false_positive_rate > 0.3:
                suggestions.append(self._make_suggestion(
                    OptimizationType.ADJUST_SEVERITY,
                    rule_id,
                    f"Rule '{metrics.rule_name}' has {metrics.false_positive_rate:.0%} false positive rate",
                    current_value=metrics.severity,
                    suggested_value="warning",
                    impact=0.4,
                    rationale="High FP rate suggests the rule is too aggressive",
                    priority=3,
                ))

            # Very slow rules
            if metrics.avg_duration_ms > 100:
                suggestions.append(self._make_suggestion(
                    OptimizationType.OPTIMIZE_REGEX,
                    rule_id,
                    f"Rule '{metrics.rule_name}' averages {metrics.avg_duration_ms:.1f}ms per evaluation",
                    current_value=f"{metrics.avg_duration_ms:.1f}ms",
                    suggested_value="<10ms",
                    impact=0.2,
                    rationale="Slow evaluation; consider optimizing regex or caching",
                    priority=1,
                ))

            # Always passing (may be too permissive)
            if metrics.pass_rate > 0.99 and metrics.total_evaluations > 50:
                suggestions.append(self._make_suggestion(
                    OptimizationType.REDUCE_REDUNDANCY,
                    rule_id,
                    f"Rule '{metrics.rule_name}' passes {metrics.pass_rate:.0%} of the time",
                    current_value=f"{metrics.pass_rate:.0%} pass rate",
                    suggested_value="review necessity",
                    impact=0.1,
                    rationale="Rule almost always passes; may not be providing value",
                    priority=0,
                ))

            # Always failing (may be too strict)
            if metrics.fail_rate > 0.95 and metrics.total_evaluations > 50:
                suggestions.append(self._make_suggestion(
                    OptimizationType.UPDATE_PATTERNS,
                    rule_id,
                    f"Rule '{metrics.rule_name}' fails {metrics.fail_rate:.0%} of the time",
                    current_value=f"{metrics.fail_rate:.0%} fail rate",
                    suggested_value="review criteria",
                    impact=0.3,
                    rationale="Rule almost always fails; criteria may be unrealistic",
                    priority=2,
                ))

        # Sort by priority and impact
        suggestions.sort(key=lambda s: (s.priority, s.estimated_impact), reverse=True)
        return suggestions

    def _make_suggestion(
        self,
        opt_type: OptimizationType,
        rule_id: str,
        description: str,
        current_value: Any = None,
        suggested_value: Any = None,
        impact: float = 0.0,
        rationale: str = "",
        priority: int = 0,
    ) -> OptimizationSuggestion:
        self._suggestion_counter += 1
        return OptimizationSuggestion(
            suggestion_id=f"opt_{self._suggestion_counter:06d}",
            optimization_type=opt_type,
            rule_id=rule_id,
            description=description,
            current_value=current_value,
            suggested_value=suggested_value,
            estimated_impact=impact,
            rationale=rationale,
            priority=priority,
        )

    def get_trend(
        self,
        rule_id: str,
        metric: str = "pass_rate",
        hours: int = 24,
    ) -> List[TrendData]:
        """Get time-series trend data for a metric."""
        metrics = self._metrics.get(rule_id)
        if not metrics:
            return []

        cutoff = time.time() - (hours * 3600)
        trend: List[TrendData] = []

        for hour_key in sorted(metrics.hourly_triggers.keys()):
            try:
                from datetime import datetime, timezone
                dt = datetime.strptime(hour_key, "%Y-%m-%dT%H:00").replace(tzinfo=timezone.utc)
                ts = dt.timestamp()
                if ts >= cutoff:
                    trend.append(TrendData(
                        timestamp=ts,
                        value=float(metrics.hourly_triggers[hour_key]),
                        label=hour_key,
                    ))
            except (ValueError, TypeError):
                continue

        return trend

    def get_report(self, time_window: TimeWindow = TimeWindow.ALL_TIME) -> AnalyticsReport:
        """Generate a comprehensive analytics report."""
        all_metrics = list(self._metrics.values())

        total_evaluations = sum(m.total_evaluations for m in all_metrics)
        total_pass = sum(m.pass_count for m in all_metrics)
        total_fail = sum(m.fail_count for m in all_metrics)
        active = total_pass + total_fail
        overall_pass_rate = total_pass / active if active > 0 else 0.0

        overall_effectiveness = (
            sum(m.effectiveness for m in all_metrics) / len(all_metrics)
            if all_metrics else 0.0
        )

        avg_duration = (
            sum(m.avg_duration_ms for m in all_metrics) / len(all_metrics)
            if all_metrics else 0.0
        )

        severity_dist: Dict[str, int] = Counter(m.severity for m in all_metrics if m.severity)
        type_dist: Dict[str, int] = Counter(m.rule_type for m in all_metrics if m.rule_type)

        top = [m.rule_id for m in self.get_top_performers(5)]
        worst = [m.rule_id for m in self.get_worst_performers(5)]

        suggestions = self.suggest_optimizations()

        report = AnalyticsReport(
            report_id=f"analytics_{int(time.time())}",
            generated_at=time.time(),
            time_window=time_window.value,
            total_rules=len(all_metrics),
            total_evaluations=total_evaluations,
            overall_pass_rate=overall_pass_rate,
            overall_effectiveness=overall_effectiveness,
            avg_duration_ms=avg_duration,
            rule_metrics=all_metrics,
            optimization_suggestions=suggestions,
            severity_distribution=dict(severity_dist),
            type_distribution=dict(type_dist),
            top_performers=top,
            worst_performers=worst,
        )
        return report

    def export_metrics(self) -> List[Dict[str, Any]]:
        """Export all rule metrics as dictionaries."""
        return [m.to_dict() for m in self._metrics.values()]

    def export_suggestions(self) -> List[Dict[str, Any]]:
        """Export optimization suggestions as dictionaries."""
        return [s.to_dict() for s in self.suggest_optimizations()]

    def reset(self) -> None:
        """Reset all analytics state."""
        self._metrics.clear()
        self._evaluation_history.clear()
        self._hourly_counts.clear()
        self._total_evaluations = 0
        self._suggestion_counter = 0
        logger.info("RuleAnalytics reset")

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "rules_tracked": len(self._metrics),
            "total_evaluations": self._total_evaluations,
            "history_size": len(self._evaluation_history),
        }
