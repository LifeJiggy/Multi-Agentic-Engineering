"""
Monitoring hooks for the Multi-Agent Engineering System.

Provides observability hooks: metrics collection, structured logging,
distributed tracing, alerting, and performance monitoring.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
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

from .base import (
    BaseHook,
    HookContext,
    HookPriority,
    HookResult,
    LifecycleEvent,
)

logger = logging.getLogger(__name__)


@dataclass
class MetricPoint:
    """A single metric data point."""

    name: str
    value: float
    timestamp: float = field(default_factory=time.time)
    tags: Dict[str, str] = field(default_factory=dict)
    metric_type: str = "gauge"


@dataclass
class TraceSpan:
    """A span in a distributed trace."""

    trace_id: str
    span_id: str
    parent_span_id: Optional[str]
    operation: str
    start_time: float
    end_time: Optional[float] = None
    duration_ms: Optional[float] = None
    status: str = "ok"
    tags: Dict[str, str] = field(default_factory=dict)
    logs: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class AlertRule:
    """Definition of an alerting rule."""

    name: str
    condition: Callable[[Dict[str, Any]], bool]
    severity: str = "warning"
    message_template: str = ""
    cooldown_seconds: float = 300.0
    enabled: bool = True


class MetricsHook(BaseHook[Dict[str, Any]]):
    """Collects and aggregates metrics from hook executions.

    Tracks counters, gauges, histograms, and custom metrics with
    configurable aggregation windows and export.
    """

    def __init__(
        self,
        counters: Optional[List[str]] = None,
        gauges: Optional[List[str]] = None,
        histograms: Optional[List[str]] = None,
        export_interval: float = 60.0,
        export_callback: Optional[Callable[[List[MetricPoint]], None]] = None,
        max_points_per_metric: int = 1000,
        priority: HookPriority = HookPriority.BACKGROUND,
    ) -> None:
        super().__init__(name="Metrics", priority=priority)
        self._counter_names = set(counters or [])
        self._gauge_names = set(gauges or [])
        self._histogram_names = set(histograms or [])
        self._export_interval = export_interval
        self._export_callback = export_callback
        self._max_points = max_points_per_metric

        self._counters: Dict[str, float] = defaultdict(float)
        self._gauges: Dict[str, float] = {}
        self._histograms: Dict[str, List[float]] = defaultdict(list)
        self._custom_metrics: Dict[str, List[MetricPoint]] = defaultdict(list)
        self._last_export: float = time.time()
        self._total_points: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def increment_counter(
        self, name: str, value: float = 1.0, tags: Optional[Dict[str, str]] = None
    ) -> None:
        """Increment a counter metric."""
        self._counters[name] += value
        self._record_point(name, self._counters[name], "counter", tags or {})

    def set_gauge(
        self, name: str, value: float, tags: Optional[Dict[str, str]] = None
    ) -> None:
        """Set a gauge metric value."""
        self._gauges[name] = value
        self._record_point(name, value, "gauge", tags or {})

    def observe_histogram(
        self, name: str, value: float, tags: Optional[Dict[str, str]] = None
    ) -> None:
        """Record a histogram observation."""
        self._histograms[name].append(value)
        if len(self._histograms[name]) > self._max_points:
            self._histograms[name] = self._histograms[name][-self._max_points // 2 :]
        self._record_point(name, value, "histogram", tags or {})

    def _record_point(
        self, name: str, value: float, metric_type: str, tags: Dict[str, str]
    ) -> None:
        """Record a metric point."""
        point = MetricPoint(
            name=name,
            value=value,
            timestamp=time.time(),
            tags=tags,
            metric_type=metric_type,
        )
        self._custom_metrics[name].append(point)
        if len(self._custom_metrics[name]) > self._max_points:
            self._custom_metrics[name] = self._custom_metrics[name][-self._max_points // 2 :]
        self._total_points += 1

    def _maybe_export(self) -> None:
        """Export metrics if the interval has elapsed."""
        now = time.time()
        if now - self._last_export < self._export_interval:
            return
        if not self._export_callback:
            return

        points = []
        for name, metric_points in self._custom_metrics.items():
            recent = [p for p in metric_points if now - p.timestamp < self._export_interval]
            points.extend(recent)

        if points:
            try:
                self._export_callback(points)
            except Exception as exc:
                self._logger.warning("Metrics export failed: %s", exc)

        self._last_export = now

    def get_counter(self, name: str) -> float:
        """Get the current counter value."""
        return self._counters.get(name, 0.0)

    def get_gauge(self, name: str) -> Optional[float]:
        """Get the current gauge value."""
        return self._gauges.get(name)

    def get_histogram(self, name: str) -> Dict[str, float]:
        """Get histogram statistics."""
        values = self._histograms.get(name, [])
        if not values:
            return {"count": 0, "min": 0, "max": 0, "mean": 0, "p50": 0, "p95": 0, "p99": 0}

        sorted_vals = sorted(values)
        count = len(sorted_vals)
        return {
            "count": count,
            "min": sorted_vals[0],
            "max": sorted_vals[-1],
            "mean": sum(sorted_vals) / count,
            "p50": sorted_vals[count // 2],
            "p95": sorted_vals[int(count * 0.95)] if count > 1 else sorted_vals[-1],
            "p99": sorted_vals[int(count * 0.99)] if count > 1 else sorted_vals[-1],
        }

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Collect metrics from the response data."""
        self._maybe_export()

        usage = data.get("usage", {})
        if usage:
            prompt_tokens = usage.get("prompt_tokens", 0)
            completion_tokens = usage.get("completion_tokens", 0)
            self.increment_counter("api.total_tokens", prompt_tokens + completion_tokens)
            self.increment_counter("api.prompt_tokens", prompt_tokens)
            self.increment_counter("api.completion_tokens", completion_tokens)

        latency = data.get("latency_ms", 0)
        if latency > 0:
            self.observe_histogram("api.latency_ms", latency)

        model = data.get("model", "unknown")
        self.increment_counter(f"api.calls.{model}")

        self.increment_counter("api.total_calls")

        return HookResult.ok(data=data)

    @property
    def metrics_summary(self) -> Dict[str, Any]:
        """Get a summary of all collected metrics."""
        return {
            "counters": dict(self._counters),
            "gauges": dict(self._gauges),
            "histograms": {
                name: self.get_histogram(name)
                for name in self._histograms
            },
            "total_points": self._total_points,
        }


class LoggingHook(BaseHook[Dict[str, Any]]):
    """Structured logging hook for all lifecycle events.

    Captures structured log entries with context, timing, and
    configurable output destinations.
    """

    def __init__(
        self,
        log_level: int = logging.INFO,
        include_context: bool = True,
        include_timing: bool = True,
        include_data_preview: bool = True,
        max_preview_length: int = 200,
        sensitive_fields: Optional[Set[str]] = None,
        structured_output: bool = True,
        log_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        priority: HookPriority = HookPriority.BACKGROUND,
    ) -> None:
        super().__init__(name="Logging", priority=priority)
        self._log_level = log_level
        self._include_context = include_context
        self._include_timing = include_timing
        self._include_data_preview = include_data_preview
        self._max_preview_length = max_preview_length
        self._sensitive_fields = sensitive_fields or {
            "api_key", "password", "token", "secret", "authorization",
        }
        self._structured_output = structured_output
        self._log_callback = log_callback
        self._log_buffer: deque = deque(maxlen=10000)
        self._total_entries: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def _redact_sensitive(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Redact sensitive fields from log data."""
        redacted = {}
        for key, value in data.items():
            if key.lower() in self._sensitive_fields:
                redacted[key] = "***REDACTED***"
            elif isinstance(value, dict):
                redacted[key] = self._redact_sensitive(value)
            else:
                redacted[key] = value
        return redacted

    def _build_log_entry(
        self, context: HookContext, data: Dict[str, Any], event_name: str
    ) -> Dict[str, Any]:
        """Build a structured log entry."""
        entry: Dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": logging.getLevelName(self._log_level),
            "event": event_name,
            "hook_id": context.hook_id,
        }

        if self._include_context:
            entry["session_id"] = context.session_id
            entry["agent_id"] = context.agent_id

        if self._include_timing:
            entry["context_timestamp"] = context.timestamp
            entry["elapsed_ms"] = (time.time() - context.timestamp) * 1000

        if self._include_data_preview:
            preview_data = self._redact_sensitive(data)
            entry["data_keys"] = list(preview_data.keys())
            content = preview_data.get("content", "")
            if isinstance(content, str):
                entry["content_preview"] = content[: self._max_preview_length]
            model = preview_data.get("model")
            if model:
                entry["model"] = model

        return entry

    def _emit_log(self, entry: Dict[str, Any]) -> None:
        """Emit the log entry."""
        self._log_buffer.append(entry)
        self._total_entries += 1

        if self._structured_output:
            self._logger.log(
                self._log_level,
                "Hook event: %s session=%s agent=%s",
                entry.get("event"),
                entry.get("session_id", ""),
                entry.get("agent_id", ""),
            )
        else:
            self._logger.log(self._log_level, json.dumps(entry, default=str))

        if self._log_callback:
            try:
                self._log_callback(entry)
            except Exception as exc:
                self._logger.warning("Log callback failed: %s", exc)

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Log the hook event."""
        event_name = context.event.value if context.event else "unknown"
        entry = self._build_log_entry(context, data, event_name)
        self._emit_log(entry)
        return HookResult.ok(data=data)

    def get_recent_logs(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Get recent log entries."""
        return list(self._log_buffer)[-limit:]

    @property
    def logging_stats(self) -> Dict[str, Any]:
        """Logging statistics."""
        return {
            "total_entries": self._total_entries,
            "buffer_size": len(self._log_buffer),
        }


class TracingHook(BaseHook[Dict[str, Any]]):
    """Distributed tracing hook for tracking request flow.

    Creates and propagates trace contexts through the hook chain,
    recording spans with timing, status, and metadata.
    """

    def __init__(
        self,
        service_name: str = "multi-agent-system",
        sample_rate: float = 1.0,
        max_spans_per_trace: int = 100,
        export_spans: Optional[Callable[[List[TraceSpan]], None]] = None,
        priority: HookPriority = HookPriority.BACKGROUND,
    ) -> None:
        super().__init__(name="Tracing", priority=priority)
        self._service_name = service_name
        self._sample_rate = sample_rate
        self._max_spans = max_spans_per_trace
        self._export_spans = export_spans

        self._active_traces: Dict[str, List[TraceSpan]] = {}
        self._completed_traces: deque = deque(maxlen=1000)
        self._span_counter: int = 0
        self._total_traces: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def _should_sample(self) -> bool:
        """Determine if this trace should be sampled."""
        import random
        return random.random() < self._sample_rate

    def _generate_trace_id(self) -> str:
        """Generate a unique trace ID."""
        return uuid.uuid4().hex

    def _generate_span_id(self) -> str:
        """Generate a unique span ID."""
        self._span_counter += 1
        return f"span_{self._span_counter}_{uuid.uuid4().hex[:8]}"

    def start_span(
        self,
        trace_id: str,
        operation: str,
        parent_span_id: Optional[str] = None,
        tags: Optional[Dict[str, str]] = None,
    ) -> TraceSpan:
        """Start a new trace span."""
        span = TraceSpan(
            trace_id=trace_id,
            span_id=self._generate_span_id(),
            parent_span_id=parent_span_id,
            operation=operation,
            start_time=time.time(),
            tags=tags or {},
        )

        if trace_id not in self._active_traces:
            self._active_traces[trace_id] = []
        self._active_traces[trace_id].append(span)

        return span

    def finish_span(self, span: TraceSpan, status: str = "ok") -> None:
        """Finish a trace span."""
        span.end_time = time.time()
        span.duration_ms = (span.end_time - span.start_time) * 1000
        span.status = status

    def _get_or_create_trace(self, context: HookContext) -> str:
        """Get existing trace ID or create a new one."""
        existing = context.get("trace_id")
        if existing:
            return existing

        if not self._should_sample():
            return ""

        trace_id = self._generate_trace_id()
        context.set("trace_id", trace_id)
        self._total_traces += 1
        return trace_id

    def _maybe_export(self, trace_id: str) -> None:
        """Export completed trace spans."""
        if not self._export_spans or not trace_id:
            return

        spans = self._active_traces.get(trace_id, [])
        if len(spans) >= self._max_spans:
            try:
                self._export_spans(list(spans))
            except Exception as exc:
                self._logger.warning("Span export failed: %s", exc)
            self._completed_traces.append({
                "trace_id": trace_id,
                "span_count": len(spans),
            })
            del self._active_traces[trace_id]

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Create a trace span for this hook execution."""
        trace_id = self._get_or_create_trace(context)
        if not trace_id:
            return HookResult.ok(data=data)

        parent = context.get("current_span_id")
        span = self.start_span(
            trace_id=trace_id,
            operation=f"{context.event.value}.{self.name}",
            parent_span_id=parent,
            tags={
                "service": self._service_name,
                "session_id": context.session_id,
                "agent_id": context.agent_id,
            },
        )

        context.set("current_span_id", span.span_id)
        context.set("trace_id", trace_id)

        self.finish_span(span)
        self._maybe_export(trace_id)

        return HookResult.ok(
            data=data,
            trace_id=trace_id,
            span_id=span.span_id,
        )

    @property
    def tracing_stats(self) -> Dict[str, Any]:
        """Tracing statistics."""
        return {
            "total_traces": self._total_traces,
            "active_traces": len(self._active_traces),
            "total_spans": self._span_counter,
            "completed_traces": len(self._completed_traces),
        }


class AlertHook(BaseHook[Dict[str, Any]]):
    """Sends alerts when conditions are met.

    Supports configurable alert rules with cooldowns, severity levels,
    and multiple notification channels.
    """

    def __init__(
        self,
        rules: Optional[List[AlertRule]] = None,
        alert_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        max_alerts_per_minute: int = 10,
        include_context: bool = True,
        priority: HookPriority = HookPriority.LOW,
    ) -> None:
        super().__init__(name="Alert", priority=priority)
        self._rules = rules or []
        self._alert_callback = alert_callback
        self._max_alerts_per_minute = max_alerts_per_minute
        self._include_context = include_context

        self._last_alerts: Dict[str, float] = {}
        self._alert_history: deque = deque(maxlen=1000)
        self._total_alerts: int = 0
        self._suppressed_alerts: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def add_rule(self, rule: AlertRule) -> None:
        """Add an alert rule."""
        self._rules.append(rule)

    def remove_rule(self, name: str) -> bool:
        """Remove an alert rule by name."""
        for i, rule in enumerate(self._rules):
            if rule.name == name:
                self._rules.pop(i)
                return True
        return False

    def _should_alert(self, rule: AlertRule) -> bool:
        """Check if an alert should be sent based on cooldown and rate limits."""
        if not rule.enabled:
            return False

        now = time.time()

        last = self._last_alerts.get(rule.name, 0)
        if now - last < rule.cooldown_seconds:
            self._suppressed_alerts += 1
            return False

        recent_count = sum(1 for t in self._alert_history if now - t < 60.0)
        if recent_count >= self._max_alerts_per_minute:
            self._suppressed_alerts += 1
            return False

        return True

    def _send_alert(
        self, rule: AlertRule, data: Dict[str, Any], context: HookContext
    ) -> None:
        """Send an alert."""
        now = time.time()
        self._last_alerts[rule.name] = now
        self._alert_history.append(now)
        self._total_alerts += 1

        alert_payload: Dict[str, Any] = {
            "rule_name": rule.name,
            "severity": rule.severity,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "message": rule.message_template or f"Alert: {rule.name}",
        }

        if self._include_context:
            alert_payload["session_id"] = context.session_id
            alert_payload["agent_id"] = context.agent_id
            alert_payload["event"] = context.event.value

        self._logger.warning(
            "ALERT [%s] %s: %s",
            rule.severity.upper(),
            rule.name,
            alert_payload["message"],
        )

        if self._alert_callback:
            try:
                self._alert_callback(alert_payload)
            except Exception as exc:
                self._logger.error("Alert callback failed: %s", exc)

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Evaluate alert rules."""
        for rule in self._rules:
            try:
                if rule.condition(data) and self._should_alert(rule):
                    self._send_alert(rule, data, context)
            except Exception as exc:
                self._logger.warning("Alert rule '%s' evaluation failed: %s", rule.name, exc)

        return HookResult.ok(data=data)

    @property
    def alert_stats(self) -> Dict[str, Any]:
        """Alert statistics."""
        now = time.time()
        return {
            "total_alerts": self._total_alerts,
            "suppressed_alerts": self._suppressed_alerts,
            "recent_alerts_1m": sum(1 for t in self._alert_history if now - t < 60.0),
            "active_rules": len([r for r in self._rules if r.enabled]),
        }


class PerformanceMonitoringHook(BaseHook[Dict[str, Any]]):
    """Monitors hook execution performance.

    Tracks execution times, throughput, error rates, and identifies
    slow hooks and bottlenecks.
    """

    def __init__(
        self,
        slow_threshold_ms: float = 100.0,
        track_percentiles: bool = True,
        window_size: int = 1000,
        performance_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        priority: HookPriority = HookPriority.BACKGROUND,
    ) -> None:
        super().__init__(name="PerformanceMonitoring", priority=priority)
        self._slow_threshold_ms = slow_threshold_ms
        self._track_percentiles = track_percentiles
        self._window_size = window_size
        self._performance_callback = performance_callback

        self._hook_times: Dict[str, deque] = defaultdict(
            lambda: deque(maxlen=window_size)
        )
        self._hook_errors: Dict[str, int] = defaultdict(int)
        self._hook_calls: Dict[str, int] = defaultdict(int)
        self._slow_hooks: List[Dict[str, Any]] = []
        self._total_observations: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def _record_hook_time(self, hook_name: str, duration_ms: float) -> None:
        """Record hook execution time."""
        self._hook_times[hook_name].append(duration_ms)
        self._hook_calls[hook_name] += 1
        self._total_observations += 1

        if duration_ms > self._slow_threshold_ms:
            self._slow_hooks.append({
                "hook": hook_name,
                "duration_ms": duration_ms,
                "timestamp": time.time(),
            })
            if len(self._slow_hooks) > 100:
                self._slow_hooks = self._slow_hooks[-50:]

    def _calculate_stats(self, hook_name: str) -> Dict[str, float]:
        """Calculate performance statistics for a hook."""
        times = list(self._hook_times.get(hook_name, []))
        if not times:
            return {"count": 0, "mean_ms": 0, "min_ms": 0, "max_ms": 0}

        sorted_times = sorted(times)
        count = len(sorted_times)
        stats: Dict[str, float] = {
            "count": count,
            "mean_ms": sum(sorted_times) / count,
            "min_ms": sorted_times[0],
            "max_ms": sorted_times[-1],
        }

        if self._track_percentiles and count > 1:
            stats["p50_ms"] = sorted_times[count // 2]
            stats["p95_ms"] = sorted_times[int(count * 0.95)]
            stats["p99_ms"] = sorted_times[int(count * 0.99)]

        return stats

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Record performance observation for the current hook execution."""
        start_time = context.get("hook_start_time")
        if start_time is None:
            start_time = context.timestamp

        duration_ms = (time.time() - start_time) * 1000

        hook_name = context.get("hook_name", context.event.value)
        self._record_hook_time(hook_name, duration_ms)

        if duration_ms > self._slow_threshold_ms:
            self._logger.warning(
                "Slow hook detected: %s took %.1fms (threshold: %.1fms)",
                hook_name,
                duration_ms,
                self._slow_threshold_ms,
            )

        return HookResult.ok(data=data)

    def get_hook_performance(self, hook_name: Optional[str] = None) -> Dict[str, Any]:
        """Get performance stats for a specific hook or all hooks."""
        if hook_name:
            return self._calculate_stats(hook_name)

        return {
            name: self._calculate_stats(name)
            for name in set(list(self._hook_times.keys()) + list(self._hook_calls.keys()))
        }

    def get_slow_hooks(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Get the most recent slow hook executions."""
        return self._slow_hooks[-limit:]

    @property
    def performance_summary(self) -> Dict[str, Any]:
        """Get a performance summary across all hooks."""
        all_stats = {
            name: self._calculate_stats(name)
            for name in self._hook_times
        }

        total_calls = sum(self._hook_calls.values())
        total_errors = sum(self._hook_errors.values())

        return {
            "total_observations": self._total_observations,
            "total_calls": total_calls,
            "total_errors": total_errors,
            "error_rate": total_errors / max(1, total_calls),
            "unique_hooks": len(self._hook_times),
            "slow_hooks_count": len(self._slow_hooks),
            "hooks": all_stats,
        }
