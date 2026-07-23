"""
Performance Analysis Module

Provides comprehensive performance analysis including trend detection,
anomaly detection, improvement tracking, and report generation.
"""

from __future__ import annotations

import logging
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple
import math

logger = logging.getLogger(__name__)


class TrendDirection(Enum):
    """Direction of a detected trend."""
    IMPROVING = "improving"
    STABLE = "stable"
    DECLINING = "declining"
    VOLATILE = "volatile"


class AnomalySeverity(Enum):
    """Severity of a detected anomaly."""
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class TimeRange:
    """Time range for analysis."""
    start: datetime
    end: datetime
    
    @property
    def duration_hours(self) -> float:
        """Get duration in hours."""
        delta = self.end - self.start
        return delta.total_seconds() / 3600
    
    def contains(self, dt: datetime) -> bool:
        """Check if a datetime is within this range."""
        return self.start <= dt <= self.end


@dataclass
class MetricEvent:
    """A single metric data point."""
    timestamp: datetime
    metric_name: str
    value: float
    tags: Dict[str, str] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Metrics:
    """Computed aggregate metrics."""
    accuracy: float = 0.0
    avg_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    p99_latency_ms: float = 0.0
    error_rate: float = 0.0
    throughput: float = 0.0
    user_satisfaction: float = 0.0
    token_efficiency: float = 0.0
    computed_at: datetime = field(default_factory=datetime.now)
    
    def to_dict(self) -> Dict[str, float]:
        """Convert to dictionary."""
        return {
            "accuracy": self.accuracy,
            "avg_latency_ms": self.avg_latency_ms,
            "p95_latency_ms": self.p95_latency_ms,
            "p99_latency_ms": self.p99_latency_ms,
            "error_rate": self.error_rate,
            "throughput": self.throughput,
            "user_satisfaction": self.user_satisfaction,
            "token_efficiency": self.token_efficiency,
        }


@dataclass
class Trend:
    """Represents a detected trend."""
    metric_name: str
    direction: TrendDirection
    magnitude: float
    confidence: float
    start_value: float
    end_value: float
    duration_hours: float
    description: str


@dataclass
class Anomaly:
    """Represents a detected anomaly."""
    metric_name: str
    value: float
    expected_range: Tuple[float, float]
    severity: AnomalySeverity
    timestamp: datetime
    deviation_score: float
    description: str


@dataclass
class ImprovementRecord:
    """Record of a performance improvement."""
    timestamp: datetime
    metric_name: str
    before_value: float
    after_value: float
    improvement_pct: float
    cause: str
    validated: bool = False


@dataclass
class Report:
    """Comprehensive performance report."""
    time_range: TimeRange
    metrics: Metrics
    trends: List[Trend]
    anomalies: List[Anomaly]
    improvements: List[ImprovementRecord]
    recommendations: List[str]
    generated_at: datetime = field(default_factory=datetime.now)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert report to dictionary."""
        return {
            "time_range": {
                "start": self.time_range.start.isoformat(),
                "end": self.time_range.end.isoformat(),
            },
            "metrics": self.metrics.to_dict(),
            "trends": [
                {
                    "metric": t.metric_name,
                    "direction": t.direction.value,
                    "magnitude": t.magnitude,
                    "confidence": t.confidence,
                }
                for t in self.trends
            ],
            "anomalies": [
                {
                    "metric": a.metric_name,
                    "value": a.value,
                    "severity": a.severity.value,
                    "timestamp": a.timestamp.isoformat(),
                }
                for a in self.anomalies
            ],
            "improvement_count": len(self.improvements),
            "recommendations": self.recommendations,
        }


class PerformanceAnalyzer:
    """
    Comprehensive performance analysis system.
    
    Provides trend detection, anomaly detection, improvement tracking,
    and detailed reporting capabilities.
    """
    
    def __init__(
        self,
        window_size: int = 100,
        anomaly_threshold: float = 2.0,
        trend_sensitivity: float = 0.1,
        min_data_points: int = 10,
    ):
        """
        Initialize the performance analyzer.
        
        Args:
            window_size: Number of data points to consider
            anomaly_threshold: Standard deviations for anomaly detection
            trend_sensitivity: Minimum slope for trend detection
            min_data_points: Minimum data points for analysis
        """
        self.window_size = window_size
        self.anomaly_threshold = anomaly_threshold
        self.trend_sensitivity = trend_sensitivity
        self.min_data_points = min_data_points
        
        self._events: List[MetricEvent] = []
        self._improvements: List[ImprovementRecord] = []
        self._baselines: Dict[str, float] = {}
        
        logger.info("PerformanceAnalyzer initialized")
    
    def add_event(self, event: MetricEvent) -> None:
        """
        Add a metric event for analysis.
        
        Args:
            event: The metric event to record
        """
        self._events.append(event)
        if len(self._events) > self.window_size * 10:
            self._events = self._events[-self.window_size * 5:]
    
    def add_events(self, events: List[MetricEvent]) -> None:
        """Add multiple metric events."""
        for event in events:
            self.add_event(event)
    
    def set_baseline(self, metric_name: str, value: float) -> None:
        """Set a baseline value for a metric."""
        self._baselines[metric_name] = value
    
    def compute_metrics(
        self,
        time_range: Optional[TimeRange] = None,
    ) -> Metrics:
        """
        Compute aggregate metrics for a time range.
        
        Args:
            time_range: Optional time range (uses all data if None)
            
        Returns:
            Computed Metrics object
        """
        events = self._filter_events(time_range)
        
        if not events:
            logger.warning("No events to compute metrics from")
            return Metrics()
        
        metric_values: Dict[str, List[float]] = defaultdict(list)
        for event in events:
            metric_values[event.metric_name].append(event.value)
        
        metrics = Metrics()
        
        if "accuracy" in metric_values:
            values = metric_values["accuracy"]
            metrics.accuracy = statistics.mean(values)
        
        if "latency_ms" in metric_values:
            values = sorted(metric_values["latency_ms"])
            metrics.avg_latency_ms = statistics.mean(values)
            metrics.p95_latency_ms = self._percentile(values, 0.95)
            metrics.p99_latency_ms = self._percentile(values, 0.99)
        
        if "errors" in metric_values and "total" in metric_values:
            errors = sum(metric_values["errors"])
            total = sum(metric_values["total"])
            metrics.error_rate = errors / total if total > 0 else 0.0
        
        if "tokens_used" in metric_values and "accuracy" in metric_values:
            tokens = metric_values["tokens_used"]
            accuracy = metric_values["accuracy"]
            if tokens and accuracy:
                metrics.token_efficiency = statistics.mean(accuracy) / (
                    statistics.mean(tokens) / 1000
                )
        
        if "satisfaction" in metric_values:
            metrics.user_satisfaction = statistics.mean(
                metric_values["satisfaction"]
            )
        
        if time_range:
            duration_hours = time_range.duration_hours
            total_events = len(events)
            metrics.throughput = total_events / duration_hours if duration_hours > 0 else 0
        
        logger.debug(f"Computed metrics: {metrics.to_dict()}")
        return metrics
    
    def detect_trends(
        self,
        metric_name: Optional[str] = None,
        time_range: Optional[TimeRange] = None,
    ) -> List[Trend]:
        """
        Detect trends in metrics.
        
        Args:
            metric_name: Specific metric to analyze (all if None)
            time_range: Time range to analyze
            
        Returns:
            List of detected trends
        """
        trends: List[Trend] = []
        
        events = self._filter_events(time_range)
        
        if metric_name:
            metric_names = [metric_name]
        else:
            metric_names = list(set(e.metric_name for e in events))
        
        for name in metric_names:
            metric_events = [
                e for e in events if e.metric_name == name
            ]
            
            if len(metric_events) < self.min_data_points:
                continue
            
            sorted_events = sorted(metric_events, key=lambda e: e.timestamp)
            values = [e.value for e in sorted_events]
            
            trend = self._analyze_trend(name, values, sorted_events)
            if trend:
                trends.append(trend)
        
        logger.info(f"Detected {len(trends)} trends")
        return trends
    
    def _analyze_trend(
        self,
        metric_name: str,
        values: List[float],
        events: List[MetricEvent],
    ) -> Optional[Trend]:
        """Analyze trend for a single metric."""
        if len(values) < self.min_data_points:
            return None
        
        n = len(values)
        x = list(range(n))
        y = values
        
        x_mean = statistics.mean(x)
        y_mean = statistics.mean(y)
        
        numerator = sum((xi - x_mean) * (yi - y_mean) for xi, yi in zip(x, y))
        denominator = sum((xi - x_mean) ** 2 for xi in x)
        
        if denominator == 0:
            return None
        
        slope = numerator / denominator
        y_intercept = y_mean - slope * x_mean
        
        y_predicted = [slope * xi + y_intercept for xi in x]
        ss_res = sum((yi - yp) ** 2 for yi, yp in zip(y, y_predicted))
        ss_tot = sum((yi - y_mean) ** 2 for yi in y)
        
        r_squared = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0
        
        if abs(slope) < self.trend_sensitivity:
            direction = TrendDirection.STABLE
        elif r_squared > 0.7:
            direction = TrendDirection.IMPROVING if slope > 0 else TrendDirection.DECLINING
        else:
            direction = TrendDirection.VOLATILE
        
        start_value = values[0]
        end_value = values[-1]
        magnitude = abs(end_value - start_value) / start_value if start_value != 0 else 0
        
        duration_hours = 0
        if events:
            duration = events[-1].timestamp - events[0].timestamp
            duration_hours = duration.total_seconds() / 3600
        
        if direction == TrendDirection.IMPROVING:
            desc = f"{metric_name} is improving by {magnitude:.1%}"
        elif direction == TrendDirection.DECLINING:
            desc = f"{metric_name} is declining by {magnitude:.1%}"
        elif direction == TrendDirection.VOLATILE:
            desc = f"{metric_name} shows volatile behavior"
        else:
            desc = f"{metric_name} is stable"
        
        return Trend(
            metric_name=metric_name,
            direction=direction,
            magnitude=magnitude,
            confidence=r_squared,
            start_value=start_value,
            end_value=end_value,
            duration_hours=duration_hours,
            description=desc,
        )
    
    def detect_anomalies(
        self,
        metric_name: Optional[str] = None,
        time_range: Optional[TimeRange] = None,
    ) -> List[Anomaly]:
        """
        Detect anomalies in metrics.
        
        Args:
            metric_name: Specific metric to analyze (all if None)
            time_range: Time range to analyze
            
        Returns:
            List of detected anomalies
        """
        anomalies: List[Anomaly] = []
        
        events = self._filter_events(time_range)
        
        if metric_name:
            metric_names = [metric_name]
        else:
            metric_names = list(set(e.metric_name for e in events))
        
        for name in metric_names:
            metric_events = [
                e for e in events if e.metric_name == name
            ]
            
            if len(metric_events) < self.min_data_points:
                continue
            
            values = [e.value for e in metric_events]
            
            mean = statistics.mean(values)
            stdev = statistics.stdev(values) if len(values) > 1 else 0
            
            if stdev == 0:
                continue
            
            for event in metric_events:
                z_score = abs(event.value - mean) / stdev
                
                if z_score > self.anomaly_threshold:
                    severity = self._classify_anomaly_severity(z_score)
                    
                    lower_bound = mean - self.anomaly_threshold * stdev
                    upper_bound = mean + self.anomaly_threshold * stdev
                    
                    if event.value > upper_bound:
                        desc = f"{name} unusually high: {event.value:.2f}"
                    else:
                        desc = f"{name} unusually low: {event.value:.2f}"
                    
                    anomaly = Anomaly(
                        metric_name=name,
                        value=event.value,
                        expected_range=(lower_bound, upper_bound),
                        severity=severity,
                        timestamp=event.timestamp,
                        deviation_score=z_score,
                        description=desc,
                    )
                    anomalies.append(anomaly)
        
        logger.info(f"Detected {len(anomalies)} anomalies")
        return anomalies
    
    def _classify_anomaly_severity(self, z_score: float) -> AnomalySeverity:
        """Classify anomaly severity based on z-score."""
        if z_score > 4.0:
            return AnomalySeverity.CRITICAL
        elif z_score > 3.0:
            return AnomalySeverity.HIGH
        elif z_score > 2.5:
            return AnomalySeverity.MEDIUM
        else:
            return AnomalySeverity.LOW
    
    def track_improvement(
        self,
        metric_name: str,
        before_value: float,
        after_value: float,
        cause: str,
        validated: bool = False,
    ) -> ImprovementRecord:
        """
        Track a performance improvement.
        
        Args:
            metric_name: Name of the improved metric
            before_value: Value before improvement
            after_value: Value after improvement
            cause: Cause of the improvement
            validated: Whether the improvement is validated
            
        Returns:
            ImprovementRecord
        """
        if before_value != 0:
            improvement_pct = (after_value - before_value) / abs(before_value)
        else:
            improvement_pct = 0.0
        
        record = ImprovementRecord(
            timestamp=datetime.now(),
            metric_name=metric_name,
            before_value=before_value,
            after_value=after_value,
            improvement_pct=improvement_pct,
            cause=cause,
            validated=validated,
        )
        
        self._improvements.append(record)
        logger.info(
            f"Tracked improvement: {metric_name} "
            f"{improvement_pct:+.1%} ({cause})"
        )
        
        return record
    
    def get_improvements(
        self,
        metric_name: Optional[str] = None,
        time_range: Optional[TimeRange] = None,
    ) -> List[ImprovementRecord]:
        """Get tracked improvements."""
        improvements = self._improvements
        
        if metric_name:
            improvements = [
                i for i in improvements if i.metric_name == metric_name
            ]
        
        if time_range:
            improvements = [
                i for i in improvements
                if time_range.contains(i.timestamp)
            ]
        
        return improvements
    
    def generate_report(
        self,
        time_range: Optional[TimeRange] = None,
    ) -> Report:
        """
        Generate a comprehensive performance report.
        
        Args:
            time_range: Time range for the report
            
        Returns:
            Complete Report object
        """
        if time_range is None:
            end = datetime.now()
            start = end - timedelta(hours=24)
            time_range = TimeRange(start=start, end=end)
        
        metrics = self.compute_metrics(time_range)
        trends = self.detect_trends(time_range=time_range)
        anomalies = self.detect_anomalies(time_range=time_range)
        improvements = self.get_improvements(time_range=time_range)
        
        recommendations = self._generate_recommendations(
            metrics, trends, anomalies
        )
        
        report = Report(
            time_range=time_range,
            metrics=metrics,
            trends=trends,
            anomalies=anomalies,
            improvements=improvements,
            recommendations=recommendations,
        )
        
        logger.info(f"Generated report for {time_range.duration_hours:.1f} hours")
        return report
    
    def _generate_recommendations(
        self,
        metrics: Metrics,
        trends: List[Trend],
        anomalies: List[Anomaly],
    ) -> List[str]:
        """Generate recommendations based on analysis."""
        recommendations = []
        
        if metrics.accuracy < 0.8:
            recommendations.append(
                "Accuracy is below 80%. Consider reviewing prompt templates."
            )
        
        if metrics.error_rate > 0.1:
            recommendations.append(
                "Error rate exceeds 10%. Investigate common failure modes."
            )
        
        if metrics.p95_latency_ms > 5000:
            recommendations.append(
                "P95 latency exceeds 5s. Consider optimizing response generation."
            )
        
        for trend in trends:
            if trend.direction == TrendDirection.DECLINING and trend.confidence > 0.7:
                recommendations.append(
                    f"{trend.metric_name} is declining. "
                    f"Investigate root cause."
                )
        
        critical_anomalies = [
            a for a in anomalies if a.severity == AnomalySeverity.CRITICAL
        ]
        if critical_anomalies:
            recommendations.append(
                f"{len(critical_anomalies)} critical anomalies detected. "
                f"Immediate investigation recommended."
            )
        
        if not recommendations:
            recommendations.append("Performance is within acceptable parameters.")
        
        return recommendations
    
    def _filter_events(
        self, time_range: Optional[TimeRange]
    ) -> List[MetricEvent]:
        """Filter events by time range."""
        if time_range is None:
            return self._events[-self.window_size:]
        
        return [
            e for e in self._events
            if time_range.contains(e.timestamp)
        ][-self.window_size:]
    
    def _percentile(self, sorted_values: List[float], percentile: float) -> float:
        """Calculate percentile from sorted values."""
        if not sorted_values:
            return 0.0
        
        index = int(len(sorted_values) * percentile)
        index = min(index, len(sorted_values) - 1)
        return sorted_values[index]
    
    def get_statistics(self) -> Dict[str, Any]:
        """Get analyzer statistics."""
        return {
            "total_events": len(self._events),
            "total_improvements": len(self._improvements),
            "metric_types": list(set(e.metric_name for e in self._events)),
            "time_span_hours": self._get_time_span_hours(),
        }
    
    def _get_time_span_hours(self) -> float:
        """Get the time span of stored events in hours."""
        if len(self._events) < 2:
            return 0.0
        
        timestamps = [e.timestamp for e in self._events]
        span = max(timestamps) - min(timestamps)
        return span.total_seconds() / 3600
    
    def clear(self) -> None:
        """Clear all stored data."""
        self._events.clear()
        self._improvements.clear()
        self._baselines.clear()
        logger.debug("PerformanceAnalyzer cleared")


def create_analyzer(
    config: Optional[Dict[str, Any]] = None,
) -> PerformanceAnalyzer:
    """
    Factory function to create a PerformanceAnalyzer.
    
    Args:
        config: Optional configuration dictionary
        
    Returns:
        Configured PerformanceAnalyzer instance
    """
    config = config or {}
    
    return PerformanceAnalyzer(
        window_size=config.get("window_size", 100),
        anomaly_threshold=config.get("anomaly_threshold", 2.0),
        trend_sensitivity=config.get("trend_sensitivity", 0.1),
        min_data_points=config.get("min_data_points", 10),
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    analyzer = PerformanceAnalyzer(window_size=50)
    
    base_time = datetime.now() - timedelta(hours=24)
    
    import random
    random.seed(42)
    
    for i in range(100):
        timestamp = base_time + timedelta(minutes=i * 15)
        
        accuracy = 0.85 + random.gauss(0, 0.05)
        latency = 500 + random.gauss(0, 100)
        
        analyzer.add_event(MetricEvent(
            timestamp=timestamp,
            metric_name="accuracy",
            value=max(0, min(1, accuracy)),
        ))
        analyzer.add_event(MetricEvent(
            timestamp=timestamp,
            metric_name="latency_ms",
            value=max(100, latency),
        ))
    
    time_range = TimeRange(
        start=base_time,
        end=datetime.now(),
    )
    
    report = analyzer.generate_report(time_range)
    
    print("=== Performance Report ===")
    print(f"Time Range: {time_range.duration_hours:.1f} hours")
    print(f"Metrics: {report.metrics.to_dict()}")
    print(f"\nTrends: {len(report.trends)}")
    for trend in report.trends:
        print(f"  - {trend.description}")
    print(f"\nAnomalies: {len(report.anomalies)}")
    for anomaly in report.anomalies[:5]:
        print(f"  - {anomaly.description}")
    print(f"\nRecommendations:")
    for rec in report.recommendations:
        print(f"  - {rec}")
