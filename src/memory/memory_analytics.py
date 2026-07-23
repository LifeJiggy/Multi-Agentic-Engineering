"""Memory analytics — usage patterns, health scoring, and optimization.

Provides MemoryAnalytics for analyzing memory usage patterns, computing access
frequency distributions, scoring memory health, generating optimization
recommendations, and producing memory usage reports.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .base import (
    BaseMemory,
    MemoryConfig,
    MemoryEntry,
    MemoryPriority,
    MemorySearchResult,
    MemoryStats,
    MemoryType,
)

logger = logging.getLogger(__name__)


class HealthGrade(Enum):
    EXCELLENT = "excellent"
    GOOD = "good"
    FAIR = "fair"
    POOR = "poor"
    CRITICAL = "critical"


class OptimizationPriority(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class AnalyticsConfig:
    tracking_window_hours: float = 24.0
    min_access_count_for_pattern: int = 5
    health_score_weights: Dict[str, float] = field(default_factory=lambda: {
        "hit_rate": 0.25,
        "eviction_rate": 0.20,
        "avg_entry_age": 0.15,
        "storage_efficiency": 0.15,
        "promotion_rate": 0.10,
        "search_effectiveness": 0.15,
    })
    enable_real_time_tracking: bool = True
    snapshot_interval_seconds: float = 60.0
    max_snapshots: int = 1440
    recommendation_threshold: float = 0.6


@dataclass
class AccessPattern:
    key: str
    access_count: int
    first_access: datetime
    last_access: datetime
    avg_interval_seconds: float = 0.0
    peak_hour: int = 0
    trend: str = "stable"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "access_count": self.access_count,
            "first_access": self.first_access.isoformat(),
            "last_access": self.last_access.isoformat(),
            "avg_interval_seconds": round(self.avg_interval_seconds, 2),
            "peak_hour": self.peak_hour,
            "trend": self.trend,
        }


@dataclass
class HealthScore:
    overall: float = 0.0
    hit_rate_score: float = 0.0
    eviction_rate_score: float = 0.0
    age_distribution_score: float = 0.0
    storage_efficiency_score: float = 0.0
    promotion_rate_score: float = 0.0
    search_effectiveness_score: float = 0.0
    grade: HealthGrade = HealthGrade.FAIR
    timestamp: datetime = field(default_factory=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "overall": round(self.overall, 4),
            "grade": self.grade.value,
            "hit_rate_score": round(self.hit_rate_score, 4),
            "eviction_rate_score": round(self.eviction_rate_score, 4),
            "age_distribution_score": round(self.age_distribution_score, 4),
            "storage_efficiency_score": round(self.storage_efficiency_score, 4),
            "promotion_rate_score": round(self.promotion_rate_score, 4),
            "search_effectiveness_score": round(self.search_effectiveness_score, 4),
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass
class OptimizationRecommendation:
    priority: OptimizationPriority
    category: str
    title: str
    description: str
    expected_impact: str
    action: str
    metric_before: Optional[float] = None
    metric_after: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "priority": self.priority.value,
            "category": self.category,
            "title": self.title,
            "description": self.description,
            "expected_impact": self.expected_impact,
            "action": self.action,
            "metric_before": self.metric_before,
            "metric_after": self.metric_after,
        }


@dataclass
class MemorySnapshot:
    timestamp: datetime
    total_entries: int
    entries_by_type: Dict[str, int]
    total_size_bytes: int
    hit_rate: float
    eviction_count: int
    avg_access_count: float
    health_score: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp.isoformat(),
            "total_entries": self.total_entries,
            "entries_by_type": dict(self.entries_by_type),
            "total_size_bytes": self.total_size_bytes,
            "hit_rate": round(self.hit_rate, 4),
            "eviction_count": self.eviction_count,
            "avg_access_count": round(self.avg_access_count, 4),
            "health_score": round(self.health_score, 4),
        }


@dataclass
class UsageReport:
    period_start: datetime
    period_end: datetime
    total_operations: int = 0
    operations_by_type: Dict[str, int] = field(default_factory=dict)
    operations_by_tier: Dict[str, int] = field(default_factory=dict)
    avg_latency_ms: float = 0.0
    peak_latency_ms: float = 0.0
    total_searches: int = 0
    avg_search_results: float = 0.0
    top_accessed_keys: List[Dict[str, Any]] = field(default_factory=list)
    least_accessed_keys: List[Dict[str, Any]] = field(default_factory=list)
    health_trend: List[Dict[str, Any]] = field(default_factory=list)
    recommendations: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "period_start": self.period_start.isoformat(),
            "period_end": self.period_end.isoformat(),
            "total_operations": self.total_operations,
            "operations_by_type": self.operations_by_type,
            "operations_by_tier": self.operations_by_tier,
            "avg_latency_ms": round(self.avg_latency_ms, 2),
            "peak_latency_ms": round(self.peak_latency_ms, 2),
            "total_searches": self.total_searches,
            "avg_search_results": round(self.avg_search_results, 2),
            "top_accessed_keys": self.top_accessed_keys[:10],
            "least_accessed_keys": self.least_accessed_keys[:10],
            "health_trend": self.health_trend[-20:],
            "recommendations": [r.to_dict() if hasattr(r, 'to_dict') else r for r in self.recommendations],
        }


class MemoryAnalytics:
    """Analytics engine for memory usage patterns and health scoring.

    Tracks access patterns across memory tiers, computes health scores,
    generates optimization recommendations, and produces usage reports.

    Usage::

        analytics = MemoryAnalytics()
        analytics.track_access("key1", "working", "store")
        analytics.track_access("key1", "working", "retrieve")
        health = analytics.compute_health_score(working_memory)
        report = analytics.generate_report()
    """

    def __init__(self, config: Optional[AnalyticsConfig] = None) -> None:
        self._config = config or AnalyticsConfig()
        self._access_log: List[Dict[str, Any]] = []
        self._access_patterns: Dict[str, AccessPattern] = {}
        self._tier_stats: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self._operation_latencies: Dict[str, List[float]] = defaultdict(list)
        self._snapshots: List[MemorySnapshot] = []
        self._health_history: List[HealthScore] = []
        self._lock = threading.RLock()
        self._total_operations: int = 0
        self._start_time = datetime.utcnow()
        logger.info("MemoryAnalytics initialized (window=%.1fh)", self._config.tracking_window_hours)

    def track_access(
        self,
        key: str,
        tier: str,
        operation: str,
        latency_ms: float = 0.0,
        result_count: int = 0,
        agent_id: Optional[str] = None,
    ) -> None:
        now = datetime.utcnow()
        with self._lock:
            self._total_operations += 1
            self._tier_stats[tier][operation] += 1
            if latency_ms > 0:
                self._operation_latencies[f"{tier}:{operation}"].append(latency_ms)
            entry = {
                "key": key,
                "tier": tier,
                "operation": operation,
                "latency_ms": latency_ms,
                "result_count": result_count,
                "agent_id": agent_id,
                "timestamp": now.isoformat(),
            }
            self._access_log.append(entry)
            if len(self._access_log) > self._config.max_snapshots * 10:
                self._access_log = self._access_log[-self._config.max_snapshots * 5:]
            self._update_pattern(key, now)

    def _update_pattern(self, key: str, timestamp: datetime) -> None:
        if key in self._access_patterns:
            pattern = self._access_patterns[key]
            if pattern.access_count > 0:
                interval = (timestamp - pattern.last_access).total_seconds()
                n = pattern.access_count
                pattern.avg_interval_seconds = (
                    (pattern.avg_interval_seconds * (n - 1) + interval) / n
                )
            pattern.access_count += 1
            pattern.last_access = timestamp
            pattern.trend = self._compute_trend(pattern)
        else:
            self._access_patterns[key] = AccessPattern(
                key=key,
                access_count=1,
                first_access=timestamp,
                last_access=timestamp,
            )

    def _compute_trend(self, pattern: AccessPattern) -> str:
        if pattern.access_count < self._config.min_access_count_for_pattern:
            return "insufficient_data"
        now = datetime.utcnow()
        window = timedelta(hours=self._config.tracking_window_hours)
        recent_cutoff = now - window / 2
        old_cutoff = now - window
        recent_count = 0
        old_count = 0
        for entry in reversed(self._access_log):
            if entry["key"] != pattern.key:
                continue
            ts = datetime.fromisoformat(entry["timestamp"])
            if ts >= recent_cutoff:
                recent_count += 1
            elif ts >= old_cutoff:
                old_count += 1
        if recent_count > old_count * 1.5:
            return "increasing"
        elif recent_count < old_count * 0.5:
            return "decreasing"
        return "stable"

    def compute_health_score(self, memory: BaseMemory) -> HealthScore:
        stats = memory.stats
        weights = self._config.health_score_weights
        hit_rate = stats.hit_rate
        hit_score = min(hit_rate * 1.5, 1.0)
        total_ops = stats.hit_count + stats.miss_count
        eviction_rate = stats.eviction_count / max(total_ops, 1)
        eviction_score = max(0.0, 1.0 - eviction_rate * 5)
        avg_age = stats.avg_access_count
        age_score = min(avg_age / 10.0, 1.0) if avg_age > 0 else 0.5
        size_ratio = stats.total_size_bytes / (memory.config.max_size_bytes or 1)
        efficiency_score = max(0.0, 1.0 - size_ratio)
        search_score = min(hit_rate + 0.3, 1.0)
        promotion_score = 0.7
        overall = (
            hit_score * weights.get("hit_rate", 0.25)
            + eviction_score * weights.get("eviction_rate", 0.20)
            + age_score * weights.get("avg_entry_age", 0.15)
            + efficiency_score * weights.get("storage_efficiency", 0.15)
            + promotion_score * weights.get("promotion_rate", 0.10)
            + search_score * weights.get("search_effectiveness", 0.15)
        )
        grade = self._score_to_grade(overall)
        health = HealthScore(
            overall=overall,
            hit_rate_score=hit_score,
            eviction_rate_score=eviction_score,
            age_distribution_score=age_score,
            storage_efficiency_score=efficiency_score,
            promotion_rate_score=promotion_score,
            search_effectiveness_score=search_score,
            grade=grade,
        )
        with self._lock:
            self._health_history.append(health)
            if len(self._health_history) > self._config.max_snapshots:
                self._health_history = self._health_history[-self._config.max_snapshots:]
        return health

    def _score_to_grade(self, score: float) -> HealthGrade:
        if score >= 0.9:
            return HealthGrade.EXCELLENT
        elif score >= 0.7:
            return HealthGrade.GOOD
        elif score >= 0.5:
            return HealthGrade.FAIR
        elif score >= 0.3:
            return HealthGrade.POOR
        return HealthGrade.CRITICAL

    def get_recommendations(self, memory: BaseMemory) -> List[OptimizationRecommendation]:
        recommendations: List[OptimizationRecommendation] = []
        stats = memory.stats
        total_ops = stats.hit_count + stats.miss_count
        if total_ops > 0 and stats.hit_rate < 0.5:
            recommendations.append(OptimizationRecommendation(
                priority=OptimizationPriority.HIGH,
                category="hit_rate",
                title="Low hit rate detected",
                description=f"Hit rate is {stats.hit_rate:.2%}. Many lookups return nothing.",
                expected_impact="Improve hit rate by 20-30%",
                action="Review TTL settings, increase max_entries, or adjust eviction strategy",
                metric_before=stats.hit_rate,
                metric_after=stats.hit_rate * 1.3,
            ))
        if stats.eviction_count > total_ops * 0.2 and total_ops > 0:
            recommendations.append(OptimizationRecommendation(
                priority=OptimizationPriority.MEDIUM,
                category="eviction",
                title="High eviction rate",
                description=f"Eviction rate is {stats.eviction_count / total_ops:.2%}.",
                expected_impact="Reduce evictions by 50%",
                action="Increase max_entries or max_size_bytes, or use more aggressive consolidation",
                metric_before=stats.eviction_count / total_ops,
                metric_after=stats.eviction_count / total_ops * 0.5,
            ))
        size_ratio = stats.total_size_bytes / (memory.config.max_size_bytes or 1)
        if size_ratio > 0.8:
            recommendations.append(OptimizationRecommendation(
                priority=OptimizationPriority.HIGH,
                category="storage",
                title="Storage near capacity",
                description=f"Storage utilization is {size_ratio:.1%}.",
                expected_impact="Free 30-50% storage",
                action="Enable compression, increase max_size_bytes, or run consolidation",
                metric_before=size_ratio,
                metric_after=size_ratio * 0.5,
            ))
        if stats.oldest_entry_age_seconds > 7 * 86400:
            recommendations.append(OptimizationRecommendation(
                priority=OptimizationPriority.LOW,
                category="age",
                title="Stale entries detected",
                description=f"Oldest entry is {stats.oldest_entry_age_seconds / 86400:.1f} days old.",
                expected_impact="Improve freshness of stored data",
                action="Enable TTL-based eviction or increase consolidation frequency",
                metric_before=stats.oldest_entry_age_seconds,
                metric_after=stats.oldest_entry_age_seconds * 0.3,
            ))
        hot_keys = self._get_hot_keys(5)
        if len(hot_keys) > 3:
            recommendations.append(OptimizationRecommendation(
                priority=OptimizationPriority.MEDIUM,
                category="access_pattern",
                title="Hot key concentration",
                description=f"{len(hot_keys)} keys account for most accesses.",
                expected_impact="Better distribution of access patterns",
                action="Consider caching hot keys separately or promoting to higher-priority tier",
            ))
        return recommendations

    def _get_hot_keys(self, limit: int = 10) -> List[AccessPattern]:
        patterns = list(self._access_patterns.values())
        patterns.sort(key=lambda p: p.access_count, reverse=True)
        return patterns[:limit]

    def get_cold_keys(self, limit: int = 10) -> List[AccessPattern]:
        patterns = list(self._access_patterns.values())
        patterns.sort(key=lambda p: p.access_count)
        return patterns[:limit]

    def capture_snapshot(self, memory: BaseMemory) -> MemorySnapshot:
        stats = memory.stats
        health = self.compute_health_score(memory)
        snapshot = MemorySnapshot(
            timestamp=datetime.utcnow(),
            total_entries=stats.total_entries,
            entries_by_type=dict(stats.entries_by_type),
            total_size_bytes=stats.total_size_bytes,
            hit_rate=stats.hit_rate,
            eviction_count=stats.eviction_count,
            avg_access_count=stats.avg_access_count,
            health_score=health.overall,
        )
        with self._lock:
            self._snapshots.append(snapshot)
            if len(self._snapshots) > self._config.max_snapshots:
                self._snapshots = self._snapshots[-self._config.max_snapshots:]
        return snapshot

    def generate_report(
        self,
        memory: Optional[BaseMemory] = None,
        period_hours: float = 24.0,
    ) -> UsageReport:
        now = datetime.utcnow()
        period_start = now - timedelta(hours=period_hours)
        relevant_logs = [
            e for e in self._access_log
            if datetime.fromisoformat(e["timestamp"]) >= period_start
        ]
        ops_by_type: Dict[str, int] = defaultdict(int)
        ops_by_tier: Dict[str, int] = defaultdict(int)
        latencies: List[float] = []
        search_counts: List[int] = []
        for entry in relevant_logs:
            ops_by_type[entry["operation"]] += 1
            ops_by_tier[entry["tier"]] += 1
            if entry["latency_ms"] > 0:
                latencies.append(entry["latency_ms"])
            if entry["operation"] == "search":
                search_counts.append(entry.get("result_count", 0))
        avg_latency = sum(latencies) / len(latencies) if latencies else 0.0
        peak_latency = max(latencies) if latencies else 0.0
        avg_search_results = sum(search_counts) / len(search_counts) if search_counts else 0.0
        hot = self._get_hot_keys(10)
        cold = self.get_cold_keys(10)
        health_trend = [
            {"timestamp": h.timestamp.isoformat(), "score": h.overall, "grade": h.grade.value}
            for h in self._health_history[-20:]
        ]
        recommendations: List[OptimizationRecommendation] = []
        if memory:
            recommendations = self.get_recommendations(memory)
        report = UsageReport(
            period_start=period_start,
            period_end=now,
            total_operations=len(relevant_logs),
            operations_by_type=dict(ops_by_type),
            operations_by_tier=dict(ops_by_tier),
            avg_latency_ms=avg_latency,
            peak_latency_ms=peak_latency,
            total_searches=len(search_counts),
            avg_search_results=avg_search_results,
            top_accessed_keys=[p.to_dict() for p in hot],
            least_accessed_keys=[p.to_dict() for p in cold],
            health_trend=health_trend,
            recommendations=recommendations,
        )
        return report

    def get_access_frequency_distribution(self) -> Dict[str, int]:
        distribution: Dict[str, int] = defaultdict(int)
        for pattern in self._access_patterns.values():
            bucket = self._bucketize(pattern.access_count)
            distribution[bucket] += 1
        return dict(sorted(distribution.items()))

    def _bucketize(self, count: int) -> str:
        if count == 0:
            return "0"
        elif count == 1:
            return "1"
        elif count <= 5:
            return "2-5"
        elif count <= 10:
            return "6-10"
        elif count <= 50:
            return "11-50"
        elif count <= 100:
            return "51-100"
        return "100+"

    def get_tier_comparison(self) -> Dict[str, Dict[str, Any]]:
        result: Dict[str, Dict[str, Any]] = {}
        for tier, ops in self._tier_stats.items():
            total = sum(ops.values())
            result[tier] = {
                "total_operations": total,
                "operations": dict(ops),
                "avg_operations_per_hour": total / max(
                    (datetime.utcnow() - self._start_time).total_seconds() / 3600, 0.1
                ),
            }
        return result

    def get_latency_percentiles(self, tier: Optional[str] = None) -> Dict[str, float]:
        all_latencies: List[float] = []
        for key, lats in self._operation_latencies.items():
            if tier and not key.startswith(tier):
                continue
            all_latencies.extend(lats)
        if not all_latencies:
            return {"p50": 0, "p90": 0, "p95": 0, "p99": 0, "max": 0}
        all_latencies.sort()
        n = len(all_latencies)
        return {
            "p50": all_latencies[n // 2],
            "p90": all_latencies[int(n * 0.9)],
            "p95": all_latencies[int(n * 0.95)],
            "p99": all_latencies[int(n * 0.99)],
            "max": all_latencies[-1],
        }

    def get_memory_size_trend(self) -> List[Dict[str, Any]]:
        return [
            {
                "timestamp": s.timestamp.isoformat(),
                "size_bytes": s.total_size_bytes,
                "entries": s.total_entries,
            }
            for s in self._snapshots[-50:]
        ]

    def reset(self) -> None:
        with self._lock:
            self._access_log.clear()
            self._access_patterns.clear()
            self._tier_stats.clear()
            self._operation_latencies.clear()
            self._snapshots.clear()
            self._health_history.clear()
            self._total_operations = 0
            self._start_time = datetime.utcnow()
        logger.info("MemoryAnalytics reset")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_operations": self._total_operations,
            "tracked_keys": len(self._access_patterns),
            "snapshots": len(self._snapshots),
            "health_history_length": len(self._health_history),
            "tier_stats": {
                tier: dict(ops) for tier, ops in self._tier_stats.items()
            },
            "start_time": self._start_time.isoformat(),
        }

    def __repr__(self) -> str:
        return (
            f"MemoryAnalytics("
            f"ops={self._total_operations}, "
            f"keys={len(self._access_patterns)}, "
            f"snapshots={len(self._snapshots)})"
        )
