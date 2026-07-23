"""
Tool analytics — usage tracking, performance metrics, error rates, and cost analysis.

The :class:`ToolAnalytics` module provides real-time and historical visibility
into tool execution patterns, enabling:

* Per-tool and aggregate performance metrics (latency, throughput, error rates).
* Cost estimation for external API-backed tools.
* Trend analysis over configurable time windows.
* Structured export for dashboards and alerting.
"""

from __future__ import annotations

import collections
import enum
import logging
import time
import threading
import uuid
from dataclasses import dataclass, field
from typing import (
    Any,
    Dict,
    List,
    Optional,
    Set,
    Tuple,
)

from .base import (
    ToolError,
    ToolErrorCode,
    ToolResult,
    ResultStatus,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Metric types
# ---------------------------------------------------------------------------


class MetricKind(enum.Enum):
    """Kind of metric recorded."""

    COUNTER = "counter"
    GAUGE = "gauge"
    HISTOGRAM = "histogram"


@dataclass
class MetricPoint:
    """A single timestamped metric value."""

    name: str
    value: float
    kind: MetricKind
    timestamp: float = field(default_factory=time.time)
    labels: Dict[str, str] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Execution record
# ---------------------------------------------------------------------------


@dataclass
class ExecutionRecord:
    """Immutable record of a single tool execution."""

    execution_id: str
    tool_name: str
    status: ResultStatus
    duration_ms: float
    timestamp: float
    input_size_bytes: int = 0
    output_size_bytes: int = 0
    error_code: Optional[str] = None
    retry_count: int = 0
    cost_usd: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Tool stats (rolling window)
# ---------------------------------------------------------------------------


@dataclass
class ToolStats:
    """Aggregated stats for a single tool over a rolling window."""

    tool_name: str
    total_calls: int = 0
    successful: int = 0
    failed: int = 0
    total_duration_ms: float = 0.0
    min_duration_ms: float = float("inf")
    max_duration_ms: float = 0.0
    total_cost_usd: float = 0.0
    total_input_bytes: int = 0
    total_output_bytes: int = 0
    error_counts: Dict[str, int] = field(default_factory=dict)
    _recent_latencies: collections.deque = field(
        default_factory=lambda: collections.deque(maxlen=500)
    )

    @property
    def avg_duration_ms(self) -> float:
        if self.total_calls == 0:
            return 0.0
        return self.total_duration_ms / self.total_calls

    @property
    def p50_latency_ms(self) -> float:
        return self._percentile(0.50)

    @property
    def p95_latency_ms(self) -> float:
        return self._percentile(0.95)

    @property
    def p99_latency_ms(self) -> float:
        return self._percentile(0.99)

    @property
    def error_rate(self) -> float:
        if self.total_calls == 0:
            return 0.0
        return self.failed / self.total_calls

    @property
    def success_rate(self) -> float:
        return 1.0 - self.error_rate

    @property
    def avg_cost_usd(self) -> float:
        if self.total_calls == 0:
            return 0.0
        return self.total_cost_usd / self.total_calls

    @property
    def throughput_per_minute(self) -> float:
        """Estimate calls per minute based on recent window."""
        if not self._recent_latencies:
            return 0.0
        now = time.time()
        # Count calls in last 60 seconds
        recent = sum(
            1
            for i, lat in enumerate(self._recent_latencies)
            if now - (now - lat) < 60
        )
        return float(recent)

    def record(self, record: ExecutionRecord) -> None:
        """Record a new execution."""
        self.total_calls += 1
        self.total_duration_ms += record.duration_ms
        self.min_duration_ms = min(self.min_duration_ms, record.duration_ms)
        self.max_duration_ms = max(self.max_duration_ms, record.duration_ms)
        self.total_cost_usd += record.cost_usd
        self.total_input_bytes += record.input_size_bytes
        self.total_output_bytes += record.output_size_bytes
        self._recent_latencies.append(record.duration_ms)

        if record.status == ResultStatus.SUCCESS:
            self.successful += 1
        else:
            self.failed += 1
            if record.error_code:
                self.error_counts[record.error_code] = (
                    self.error_counts.get(record.error_code, 0) + 1
                )

    def _percentile(self, p: float) -> float:
        if not self._recent_latencies:
            return 0.0
        ordered = sorted(self._recent_latencies)
        idx = int(len(ordered) * p)
        return ordered[min(idx, len(ordered) - 1)]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tool_name": self.tool_name,
            "total_calls": self.total_calls,
            "successful": self.successful,
            "failed": self.failed,
            "avg_duration_ms": round(self.avg_duration_ms, 2),
            "p50_latency_ms": round(self.p50_latency_ms, 2),
            "p95_latency_ms": round(self.p95_latency_ms, 2),
            "p99_latency_ms": round(self.p99_latency_ms, 2),
            "min_duration_ms": round(self.min_duration_ms, 2) if self.min_duration_ms != float("inf") else 0,
            "max_duration_ms": round(self.max_duration_ms, 2),
            "error_rate": round(self.error_rate, 4),
            "success_rate": round(self.success_rate, 4),
            "total_cost_usd": round(self.total_cost_usd, 6),
            "avg_cost_usd": round(self.avg_cost_usd, 6),
            "total_input_bytes": self.total_input_bytes,
            "total_output_bytes": self.total_output_bytes,
            "error_counts": dict(self.error_counts),
        }


# ---------------------------------------------------------------------------
# Time window for trend analysis
# ---------------------------------------------------------------------------


@dataclass
class TimeWindow:
    """A time-bucketed window for trend analysis."""

    bucket_seconds: float = 60.0
    max_buckets: int = 60
    _buckets: Dict[int, Dict[str, int]] = field(default_factory=dict)
    _call_buckets: Dict[int, int] = field(default_factory=dict)

    def _bucket_key(self, timestamp: float) -> int:
        return int(timestamp // self.bucket_seconds)

    def record_call(self, timestamp: float, tool_name: str, success: bool) -> None:
        key = self._bucket_key(timestamp)
        self._call_buckets[key] = self._call_buckets.get(key, 0) + 1

        tool_key = f"{tool_name}:{'ok' if success else 'err'}"
        bucket = self._buckets.setdefault(key, {})
        bucket[tool_key] = bucket.get(tool_key, 0) + 1

        # Evict old buckets
        cutoff = self._bucket_key(time.time()) - self.max_buckets
        for old_key in list(self._buckets.keys()):
            if old_key < cutoff:
                del self._buckets[old_key]
                self._call_buckets.pop(old_key, None)

    def calls_per_bucket(self) -> List[Tuple[float, int]]:
        """Return [(timestamp, count), ...] for each bucket."""
        return [
            (key * self.bucket_seconds, count)
            for key, count in sorted(self._call_buckets.items())
        ]


# ---------------------------------------------------------------------------
# Cost model
# ---------------------------------------------------------------------------


@dataclass
class CostModel:
    """Simple cost model for estimating execution costs.

    Attributes:
        base_cost_usd: Flat cost per invocation.
        per_input_token: Cost per input token.
        per_output_token: Cost per output token.
        tokens_per_byte: Approximate tokens per byte of data.
    """

    base_cost_usd: float = 0.0
    per_input_token: float = 0.0
    per_output_token: float = 0.0
    tokens_per_byte: float = 0.25

    def estimate(
        self,
        input_bytes: int,
        output_bytes: int,
    ) -> float:
        """Estimate cost in USD for a given execution."""
        input_tokens = input_bytes * self.tokens_per_byte
        output_tokens = output_bytes * self.tokens_per_byte
        return (
            self.base_cost_usd
            + input_tokens * self.per_input_token
            + output_tokens * self.per_output_token
        )


# ---------------------------------------------------------------------------
# Tool Analytics
# ---------------------------------------------------------------------------


class ToolAnalytics:
    """Central analytics engine for tool execution metrics.

    Usage::

        analytics = ToolAnalytics()
        record = analytics.record_execution(result)
        stats = analytics.get_stats("my_tool")
        report = analytics.get_report()
    """

    def __init__(
        self,
        *,
        bucket_seconds: float = 60.0,
        max_buckets: int = 60,
        cost_models: Optional[Dict[str, CostModel]] = None,
    ) -> None:
        self._lock = threading.Lock()
        self._records: List[ExecutionRecord] = []
        self._tool_stats: Dict[str, ToolStats] = {}
        self._window = TimeWindow(
            bucket_seconds=bucket_seconds,
            max_buckets=max_buckets,
        )
        self._cost_models = cost_models or {}
        self._global_stats = ToolStats(tool_name="__global__")
        self._logger = logging.getLogger("tools.analytics")

    # ---- recording ----

    def record_execution(
        self,
        result: ToolResult,
        *,
        input_size_bytes: int = 0,
        output_size_bytes: int = 0,
        cost_usd: Optional[float] = None,
    ) -> ExecutionRecord:
        """Record a tool execution result.

        Returns the created ExecutionRecord.
        """
        # Estimate cost if not provided
        if cost_usd is None:
            cost_usd = self._estimate_cost(
                result.tool_name, input_size_bytes, output_size_bytes
            )

        record = ExecutionRecord(
            execution_id=result.execution_id,
            tool_name=result.tool_name,
            status=result.status,
            duration_ms=result.duration_ms,
            timestamp=time.time(),
            input_size_bytes=input_size_bytes,
            output_size_bytes=output_size_bytes,
            error_code=result.error.code.value if result.error else None,
            retry_count=result.metadata.get("metrics", {}).get("retry_count", 0),
            cost_usd=cost_usd,
            metadata=result.metadata,
        )

        with self._lock:
            self._records.append(record)

            # Update per-tool stats
            tool_stats = self._tool_stats.setdefault(
                result.tool_name,
                ToolStats(tool_name=result.tool_name),
            )
            tool_stats.record(record)

            # Update global stats
            self._global_stats.record(record)

            # Update time window
            self._window.record_call(
                record.timestamp,
                record.tool_name,
                record.status == ResultStatus.SUCCESS,
            )

        self._logger.debug(
            "Recorded execution %s [%s] %.1fms $%.6f",
            record.execution_id,
            record.status.value,
            record.duration_ms,
            record.cost_usd,
        )
        return record

    # ---- query ----

    def get_stats(self, tool_name: str) -> Optional[ToolStats]:
        """Get aggregated stats for a specific tool."""
        with self._lock:
            return self._tool_stats.get(tool_name)

    def get_all_stats(self) -> Dict[str, ToolStats]:
        """Get stats for all tools."""
        with self._lock:
            return dict(self._tool_stats)

    def get_global_stats(self) -> ToolStats:
        """Get aggregate stats across all tools."""
        with self._lock:
            return self._global_stats

    def get_records(
        self,
        tool_name: Optional[str] = None,
        status: Optional[ResultStatus] = None,
        since: Optional[float] = None,
        limit: int = 100,
    ) -> List[ExecutionRecord]:
        """Query execution records with optional filters."""
        with self._lock:
            records = self._records

        if tool_name:
            records = [r for r in records if r.tool_name == tool_name]
        if status:
            records = [r for r in records if r.status == status]
        if since:
            records = [r for r in records if r.timestamp >= since]

        return records[-limit:]

    def get_trend(self, tool_name: Optional[str] = None) -> List[Tuple[float, int]]:
        """Get call volume trend from time window buckets."""
        return self._window.calls_per_bucket()

    # ---- reporting ----

    def get_report(self) -> Dict[str, Any]:
        """Generate a full analytics report."""
        with self._lock:
            all_stats = {
                name: stats.to_dict()
                for name, stats in self._tool_stats.items()
            }

        return {
            "global": self._global_stats.to_dict(),
            "tools": all_stats,
            "tool_count": len(all_stats),
            "total_records": len(self._records),
            "trend": [
                {"timestamp": ts, "calls": count}
                for ts, count in self._window.calls_per_bucket()
            ],
        }

    def get_top_tools(
        self, metric: str = "total_calls", limit: int = 10
    ) -> List[Dict[str, Any]]:
        """Get top tools by a given metric."""
        with self._lock:
            stats_list = [s.to_dict() for s in self._tool_stats.values()]

        stats_list.sort(key=lambda s: s.get(metric, 0), reverse=True)
        return stats_list[:limit]

    def get_error_summary(self) -> Dict[str, Dict[str, int]]:
        """Get error counts by tool and error code."""
        with self._lock:
            summary: Dict[str, Dict[str, int]] = {}
            for name, stats in self._tool_stats.items():
                if stats.error_counts:
                    summary[name] = dict(stats.error_counts)
            return summary

    def get_cost_breakdown(self) -> Dict[str, float]:
        """Get total cost by tool."""
        with self._lock:
            return {
                name: round(stats.total_cost_usd, 6)
                for name, stats in self._tool_stats.items()
                if stats.total_cost_usd > 0
            }

    # ---- lifecycle ----

    def reset(self) -> None:
        """Clear all recorded data."""
        with self._lock:
            self._records.clear()
            self._tool_stats.clear()
            self._global_stats = ToolStats(tool_name="__global__")
            self._window = TimeWindow(
                bucket_seconds=self._window.bucket_seconds,
                max_buckets=self._window.max_buckets,
            )
        self._logger.info("Analytics reset")

    def set_cost_model(self, tool_name: str, model: CostModel) -> None:
        """Register a cost model for a tool."""
        self._cost_models[tool_name] = model
        self._logger.info("Cost model set for '%s'", tool_name)

    # ---- internal ----

    def _estimate_cost(
        self,
        tool_name: str,
        input_bytes: int,
        output_bytes: int,
    ) -> float:
        model = self._cost_models.get(tool_name)
        if model:
            return model.estimate(input_bytes, output_bytes)
        return 0.0
