"""Storage monitoring and observability.

Tracks per-backend metrics (latency, throughput, errors), performs periodic
health checks, supports configurable alerting thresholds, and provides
capacity planning data. Integrates with the observer pattern to capture
real-time storage events.
"""

from __future__ import annotations

import asyncio
import logging
import statistics
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

from .base import (
    BaseStorage,
    StorageObserver,
    StorageRecord,
    StorageStatus,
)

logger = logging.getLogger(__name__)


class AlertSeverity(Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class MetricType(Enum):
    COUNTER = "counter"
    GAUGE = "gauge"
    HISTOGRAM = "histogram"


@dataclass
class AlertRule:
    name: str
    metric_name: str
    condition: str
    threshold: float
    severity: AlertSeverity = AlertSeverity.WARNING
    cooldown_seconds: float = 300.0
    enabled: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "metric_name": self.metric_name,
            "condition": self.condition,
            "threshold": self.threshold,
            "severity": self.severity.value,
            "cooldown_seconds": self.cooldown_seconds,
            "enabled": self.enabled,
        }


@dataclass
class Alert:
    rule: AlertRule
    triggered_at: datetime
    current_value: float
    message: str
    acknowledged: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rule": self.rule.to_dict(),
            "triggered_at": self.triggered_at.isoformat(),
            "current_value": self.current_value,
            "message": self.message,
            "acknowledged": self.acknowledged,
        }


@dataclass
class MetricPoint:
    timestamp: float
    value: float
    labels: Dict[str, str] = field(default_factory=dict)


@dataclass
class BackendMetrics:
    backend_name: str
    reads: int = 0
    writes: int = 0
    deletes: int = 0
    errors: int = 0
    read_latencies: deque = field(default_factory=lambda: deque(maxlen=1000))
    write_latencies: deque = field(default_factory=lambda: deque(maxlen=1000))
    query_latencies: deque = field(default_factory=lambda: deque(maxlen=1000))
    error_messages: deque = field(default_factory=lambda: deque(maxlen=100))
    status: StorageStatus = StorageStatus.UNKNOWN
    last_health_check: Optional[datetime] = None
    total_records: int = 0
    total_size_bytes: int = 0

    @property
    def avg_read_latency_ms(self) -> float:
        return statistics.mean(self.read_latencies) if self.read_latencies else 0.0

    @property
    def p95_read_latency_ms(self) -> float:
        if not self.read_latencies:
            return 0.0
        sorted_latencies = sorted(self.read_latencies)
        idx = int(len(sorted_latencies) * 0.95)
        return sorted_latencies[min(idx, len(sorted_latencies) - 1)]

    @property
    def p99_read_latency_ms(self) -> float:
        if not self.read_latencies:
            return 0.0
        sorted_latencies = sorted(self.read_latencies)
        idx = int(len(sorted_latencies) * 0.99)
        return sorted_latencies[min(idx, len(sorted_latencies) - 1)]

    @property
    def avg_write_latency_ms(self) -> float:
        return statistics.mean(self.write_latencies) if self.write_latencies else 0.0

    @property
    def error_rate(self) -> float:
        total = self.reads + self.writes + self.deletes
        return self.errors / total if total > 0 else 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "backend_name": self.backend_name,
            "reads": self.reads,
            "writes": self.writes,
            "deletes": self.deletes,
            "errors": self.errors,
            "error_rate": round(self.error_rate, 4),
            "avg_read_latency_ms": round(self.avg_read_latency_ms, 3),
            "p95_read_latency_ms": round(self.p95_read_latency_ms, 3),
            "p99_read_latency_ms": round(self.p99_read_latency_ms, 3),
            "avg_write_latency_ms": round(self.avg_write_latency_ms, 3),
            "status": self.status.value,
            "total_records": self.total_records,
            "total_size_bytes": self.total_size_bytes,
        }


@dataclass
class CapacityForecast:
    backend_name: str
    current_records: int
    current_size_bytes: int
    growth_rate_records_per_hour: float
    growth_rate_bytes_per_hour: float
    estimated_full_at: Optional[datetime] = None
    recommended_action: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "backend_name": self.backend_name,
            "current_records": self.current_records,
            "current_size_bytes": self.current_size_bytes,
            "growth_rate_records_per_hour": round(self.growth_rate_records_per_hour, 2),
            "growth_rate_bytes_per_hour": round(self.growth_rate_bytes_per_hour, 2),
            "estimated_full_at": self.estimated_full_at.isoformat() if self.estimated_full_at else None,
            "recommended_action": self.recommended_action,
        }


class StorageMonitor:
    """Monitors storage backends for health, performance, and capacity.

    Tracks metrics via the StorageObserver interface, performs periodic
    health checks, evaluates alert rules, and generates capacity forecasts.

    Args:
        backends: List of storage backends to monitor.
        health_check_interval: Seconds between health checks.
        metrics_retention_seconds: How long to keep metric history.
        alert_rules: Alert rules to evaluate.
        alert_callback: Callback invoked when an alert fires.
    """

    def __init__(
        self,
        backends: Optional[List[BaseStorage]] = None,
        health_check_interval: float = 30.0,
        metrics_retention_seconds: float = 3600.0,
        alert_rules: Optional[List[AlertRule]] = None,
        alert_callback: Optional[Callable[[Alert], Any]] = None,
    ) -> None:
        self._backends: List[BaseStorage] = backends or []
        self._health_check_interval = health_check_interval
        self._metrics_retention = metrics_retention_seconds
        self._alert_rules: List[AlertRule] = alert_rules or []
        self._alert_callback = alert_callback

        self._metrics: Dict[str, BackendMetrics] = {}
        self._alerts: List[Alert] = []
        self._active_alerts: Dict[str, Alert] = {}
        self._metric_history: Dict[str, deque] = defaultdict(lambda: deque(maxlen=10000))
        self._capacity_history: Dict[str, deque] = defaultdict(lambda: deque(maxlen=1000))
        self._monitoring_task: Optional[asyncio.Task] = None
        self._running = False

    @property
    def is_running(self) -> bool:
        return self._running

    def add_backend(self, backend: BaseStorage) -> None:
        self._backends.append(backend)
        self._metrics[backend.config.backend] = BackendMetrics(
            backend_name=backend.config.backend,
        )
        backend.add_observer(_MonitorObserver(self, backend.config.backend))
        logger.info("Added backend to monitor: %s", backend.config.backend)

    def add_alert_rule(self, rule: AlertRule) -> None:
        self._alert_rules.append(rule)
        logger.info("Added alert rule: %s", rule.name)

    def remove_alert_rule(self, rule_name: str) -> bool:
        before = len(self._alert_rules)
        self._alert_rules = [r for r in self._alert_rules if r.name != rule_name]
        return len(self._alert_rules) < before

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._monitoring_task = asyncio.create_task(self._monitoring_loop())
        logger.info(
            "StorageMonitor started: %d backends, %d alert rules",
            len(self._backends), len(self._alert_rules),
        )

    async def stop(self) -> None:
        self._running = False
        if self._monitoring_task:
            self._monitoring_task.cancel()
            try:
                await self._monitoring_task
            except asyncio.CancelledError:
                pass
        logger.info("StorageMonitor stopped")

    async def check_health(self) -> Dict[str, Dict[str, Any]]:
        results = {}
        for backend in self._backends:
            name = backend.config.backend
            metrics = self._metrics.get(name)
            try:
                status = await backend.health_check()
                if metrics:
                    metrics.status = status
                    metrics.last_health_check = datetime.utcnow()
                results[name] = {
                    "status": status.value,
                    "last_check": datetime.utcnow().isoformat(),
                }
            except Exception as e:
                if metrics:
                    metrics.status = StorageStatus.UNHEALTHY
                    metrics.errors += 1
                    metrics.error_messages.append(str(e))
                results[name] = {
                    "status": StorageStatus.UNHEALTHY.value,
                    "error": str(e),
                }
        return results

    async def get_metrics(self) -> Dict[str, Dict[str, Any]]:
        result = {}
        for name, metrics in self._metrics.items():
            result[name] = metrics.to_dict()
        return result

    def get_alerts(self, include_acknowledged: bool = False) -> List[Dict[str, Any]]:
        alerts = self._alerts
        if not include_acknowledged:
            alerts = [a for a in alerts if not a.acknowledged]
        return [a.to_dict() for a in alerts[-100:]]

    def acknowledge_alert(self, alert_index: int) -> bool:
        if 0 <= alert_index < len(self._alerts):
            self._alerts[alert_index].acknowledged = True
            return True
        return False

    def get_capacity_forecasts(self) -> List[Dict[str, Any]]:
        forecasts = []
        for name, metrics in self._metrics.items():
            history = self._capacity_history.get(name, [])
            if len(history) < 2:
                forecasts.append(CapacityForecast(
                    backend_name=name,
                    current_records=metrics.total_records,
                    current_size_bytes=metrics.total_size_bytes,
                    growth_rate_records_per_hour=0.0,
                    growth_rate_bytes_per_hour=0.0,
                ).to_dict())
                continue
            recent = list(history)[-10:]
            time_span_hours = (recent[-1].timestamp - recent[0].timestamp) / 3600
            if time_span_hours <= 0:
                time_span_hours = 1.0
            record_growth = (recent[-1].value - recent[0].value) / time_span_hours
            forecast = CapacityForecast(
                backend_name=name,
                current_records=metrics.total_records,
                current_size_bytes=metrics.total_size_bytes,
                growth_rate_records_per_hour=record_growth,
                growth_rate_bytes_per_hour=0.0,
            )
            if record_growth > 0 and metrics.total_records > 0:
                forecast.recommended_action = "Consider scaling or archiving old data"
            forecasts.append(forecast.to_dict())
        return forecasts

    def record_metric(
        self, backend_name: str, metric_name: str, value: float, labels: Optional[Dict[str, str]] = None
    ) -> None:
        point = MetricPoint(
            timestamp=time.time(),
            value=value,
            labels=labels or {},
        )
        key = f"{backend_name}:{metric_name}"
        self._metric_history[key].append(point)

    def record_read_latency(self, backend_name: str, latency_ms: float) -> None:
        metrics = self._metrics.get(backend_name)
        if metrics:
            metrics.read_latencies.append(latency_ms)
        self.record_metric(backend_name, "read_latency_ms", latency_ms)

    def record_write_latency(self, backend_name: str, latency_ms: float) -> None:
        metrics = self._metrics.get(backend_name)
        if metrics:
            metrics.write_latencies.append(latency_ms)
        self.record_metric(backend_name, "write_latency_ms", latency_ms)

    def record_error(self, backend_name: str, error_message: str) -> None:
        metrics = self._metrics.get(backend_name)
        if metrics:
            metrics.errors += 1
            metrics.error_messages.append(error_message)
        self.record_metric(backend_name, "errors", 1.0)

    def record_operation(self, backend_name: str, operation: str) -> None:
        metrics = self._metrics.get(backend_name)
        if metrics:
            if operation == "read":
                metrics.reads += 1
            elif operation == "write":
                metrics.writes += 1
            elif operation == "delete":
                metrics.deletes += 1

    def record_capacity(self, backend_name: str, records: int, size_bytes: int) -> None:
        metrics = self._metrics.get(backend_name)
        if metrics:
            metrics.total_records = records
            metrics.total_size_bytes = size_bytes
        point = MetricPoint(timestamp=time.time(), value=float(records))
        self._capacity_history[backend_name].append(point)

    async def _monitoring_loop(self) -> None:
        while self._running:
            try:
                await asyncio.sleep(self._health_check_interval)
                await self.check_health()
                self._evaluate_alerts()
                self._cleanup_old_metrics()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("Monitoring loop error: %s", e)

    def _evaluate_alerts(self) -> None:
        for rule in self._alert_rules:
            if not rule.enabled:
                continue
            if rule.name in self._active_alerts:
                last_alert = self._active_alerts[rule.name]
                elapsed = (datetime.utcnow() - last_alert.triggered_at).total_seconds()
                if elapsed < rule.cooldown_seconds:
                    continue
            for name, metrics in self._metrics.items():
                value = self._get_metric_value(metrics, rule.metric_name)
                if value is None:
                    continue
                triggered = self._check_condition(value, rule.condition, rule.threshold)
                if triggered:
                    alert = Alert(
                        rule=rule,
                        triggered_at=datetime.utcnow(),
                        current_value=value,
                        message=f"[{name}] {rule.metric_name} = {value:.3f} {rule.condition} {rule.threshold}",
                    )
                    self._alerts.append(alert)
                    self._active_alerts[rule.name] = alert
                    logger.warning("Alert fired: %s", alert.message)
                    if self._alert_callback:
                        try:
                            self._alert_callback(alert)
                        except Exception as e:
                            logger.error("Alert callback failed: %s", e)

    def _get_metric_value(self, metrics: BackendMetrics, metric_name: str) -> Optional[float]:
        metric_map = {
            "read_latency_ms": metrics.avg_read_latency_ms,
            "p95_read_latency_ms": metrics.p95_read_latency_ms,
            "write_latency_ms": metrics.avg_write_latency_ms,
            "error_rate": metrics.error_rate,
            "total_errors": float(metrics.errors),
            "total_reads": float(metrics.reads),
            "total_writes": float(metrics.writes),
        }
        return metric_map.get(metric_name)

    @staticmethod
    def _check_condition(value: float, condition: str, threshold: float) -> bool:
        if condition == ">":
            return value > threshold
        elif condition == ">=":
            return value >= threshold
        elif condition == "<":
            return value < threshold
        elif condition == "<=":
            return value <= threshold
        elif condition == "==":
            return abs(value - threshold) < 1e-9
        elif condition == "!=":
            return abs(value - threshold) >= 1e-9
        return False

    def _cleanup_old_metrics(self) -> None:
        cutoff = time.time() - self._metrics_retention
        for key in list(self._metric_history.keys()):
            history = self._metric_history[key]
            while history and history[0].timestamp < cutoff:
                history.popleft()
        for key in list(self._capacity_history.keys()):
            history = self._capacity_history[key]
            while history and history[0].timestamp < cutoff:
                history.popleft()

    def get_summary(self) -> Dict[str, Any]:
        total_reads = sum(m.reads for m in self._metrics.values())
        total_writes = sum(m.writes for m in self._metrics.values())
        total_errors = sum(m.errors for m in self._metrics.values())
        healthy = sum(1 for m in self._metrics.values() if m.status == StorageStatus.HEALTHY)
        return {
            "backends_monitored": len(self._backends),
            "healthy_backends": healthy,
            "total_reads": total_reads,
            "total_writes": total_writes,
            "total_errors": total_errors,
            "active_alerts": len([a for a in self._alerts if not a.acknowledged]),
            "alert_rules": len(self._alert_rules),
            "monitoring_running": self._running,
        }

    def __repr__(self) -> str:
        return (
            f"StorageMonitor(backends={len(self._backends)}, "
            f"rules={len(self._alert_rules)}, "
            f"running={self._running})"
        )


class _MonitorObserver:
    def __init__(self, monitor: StorageMonitor, backend_name: str) -> None:
        self._monitor = monitor
        self._backend_name = backend_name

    def on_write(self, key: str, value: Any) -> None:
        self._monitor.record_operation(self._backend_name, "write")

    def on_read(self, key: str) -> None:
        self._monitor.record_operation(self._backend_name, "read")

    def on_delete(self, key: str) -> None:
        self._monitor.record_operation(self._backend_name, "delete")

    def on_error(self, error: Exception) -> None:
        self._monitor.record_error(self._backend_name, str(error))
