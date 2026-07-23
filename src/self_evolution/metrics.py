"""
Performance tracking and trend detection for the self-evolution system.

Maintains time-series metrics, detects regressions and improvements,
supports version comparison, and exports data for visualisation.
"""

from __future__ import annotations

import json
import logging
import math
import statistics
import threading
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import (
    Any, Callable, Dict, List, Optional, Sequence, Tuple, Union,
)

logger = logging.getLogger(__name__)

Number = Union[int, float]


class TrendDirection(Enum):
    IMPROVING = "improving"
    STABLE = "stable"
    DECLINING = "declining"
    INSUFFICIENT = "insufficient"


class MetricKind(Enum):
    COUNTER = "counter"
    GAUGE = "gauge"
    HISTOGRAM = "histogram"
    RATE = "rate"


@dataclass
class DataPoint:
    """Single observation in a time-series."""

    value: float
    timestamp: float = field(default_factory=time.time)
    labels: Dict[str, str] = field(default_factory=dict)
    source: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "value": self.value,
            "timestamp": self.timestamp,
            "labels": self.labels,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "DataPoint":
        return cls(
            value=d["value"],
            timestamp=d.get("timestamp", 0.0),
            labels=d.get("labels", {}),
            source=d.get("source", ""),
        )


@dataclass
class MetricDefinition:
    """Schema for a single metric."""

    name: str
    kind: MetricKind = MetricKind.GAUGE
    description: str = ""
    unit: str = ""
    labels: List[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)


@dataclass
class TrendResult:
    """Result of a trend analysis on a metric."""

    metric_name: str
    direction: TrendDirection = TrendDirection.INSUFFICIENT
    slope: float = 0.0
    confidence: float = 0.0
    sample_count: int = 0
    first_value: Optional[float] = None
    last_value: Optional[float] = None
    percent_change: float = 0.0
    analysis_window: Tuple[float, float] = (0.0, 0.0)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "metric_name": self.metric_name,
            "direction": self.direction.value,
            "slope": round(self.slope, 6),
            "confidence": round(self.confidence, 4),
            "sample_count": self.sample_count,
            "first_value": self.first_value,
            "last_value": self.last_value,
            "percent_change": round(self.percent_change, 4),
            "analysis_window": list(self.analysis_window),
        }


@dataclass
class VersionComparison:
    """Side-by-side comparison of two metric snapshots."""

    metric_name: str
    version_a: str
    version_b: str
    value_a: float = 0.0
    value_b: float = 0.0
    delta: float = 0.0
    percent_change: float = 0.0
    improved: bool = False
    significant: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "metric_name": self.metric_name,
            "version_a": self.version_a,
            "version_b": self.version_b,
            "value_a": self.value_a,
            "value_b": self.value_b,
            "delta": round(self.delta, 6),
            "percent_change": round(self.percent_change, 4),
            "improved": self.improved,
            "significant": self.significant,
        }


@dataclass
class Alert:
    """A performance alert triggered by trend detection."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    metric_name: str = ""
    severity: str = "warning"
    message: str = ""
    timestamp: float = field(default_factory=time.time)
    details: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# MetricSeries – the core time-series container
# ---------------------------------------------------------------------------

class MetricSeries:
    """Thread-safe time-series container for a single metric."""

    def __init__(
        self,
        definition: MetricDefinition,
        max_points: int = 10_000,
    ) -> None:
        self.definition = definition
        self._points: List[DataPoint] = []
        self._max_points = max_points
        self._lock = threading.Lock()
        self._sum = 0.0
        self._count = 0
        self._min = float("inf")
        self._max = float("-inf")

    def record(
        self,
        value: float,
        *,
        timestamp: Optional[float] = None,
        labels: Optional[Dict[str, str]] = None,
        source: str = "",
    ) -> DataPoint:
        ts = timestamp or time.time()
        pt = DataPoint(value=value, timestamp=ts, labels=labels or {}, source=source)
        with self._lock:
            self._points.append(pt)
            if len(self._points) > self._max_points:
                self._points = self._points[-self._max_points:]
            self._sum += value
            self._count += 1
            if value < self._min:
                self._min = value
            if value > self._max:
                self._max = value
        return pt

    def query(
        self,
        since: Optional[float] = None,
        until: Optional[float] = None,
        limit: int = 1000,
    ) -> List[DataPoint]:
        with self._lock:
            pts = self._points
            if since is not None:
                pts = [p for p in pts if p.timestamp >= since]
            if until is not None:
                pts = [p for p in pts if p.timestamp <= until]
            return pts[-limit:]

    @property
    def count(self) -> int:
        with self._lock:
            return self._count

    @property
    def latest(self) -> Optional[DataPoint]:
        with self._lock:
            return self._points[-1] if self._points else None

    @property
    def sum(self) -> float:
        with self._lock:
            return self._sum

    @property
    def mean(self) -> float:
        with self._lock:
            return self._sum / self._count if self._count else 0.0

    @property
    def variance(self) -> float:
        with self._lock:
            if self._count < 2:
                return 0.0
            return statistics.variance(p.value for p in self._points)

    @property
    def std(self) -> float:
        return math.sqrt(self.variance)

    @property
    def min_value(self) -> float:
        with self._lock:
            return self._min if self._min != float("inf") else 0.0

    @property
    def max_value(self) -> float:
        with self._lock:
            return self._max if self._max != float("-inf") else 0.0

    def quantile(self, q: float) -> float:
        with self._lock:
            if not self._points:
                return 0.0
            vals = sorted(p.value for p in self._points)
            idx = int(q * (len(vals) - 1))
            return vals[idx]

    def reset(self) -> int:
        with self._lock:
            n = len(self._points)
            self._points.clear()
            self._sum = 0.0
            self._count = 0
            self._min = float("inf")
            self._max = float("-inf")
        return n

    def snapshot_values(self) -> List[float]:
        with self._lock:
            return [p.value for p in self._points]


# ---------------------------------------------------------------------------
# Trend detector
# ---------------------------------------------------------------------------

class TrendDetector:
    """Detects trends in metric series using linear regression."""

    @staticmethod
    def _linear_regression(
        x: List[float], y: List[float]
    ) -> Tuple[float, float, float]:
        n = len(x)
        if n < 2:
            return 0.0, 0.0, 0.0
        mean_x = sum(x) / n
        mean_y = sum(y) / n
        ss_xy = sum((xi - mean_x) * (yi - mean_y) for xi, yi in zip(x, y))
        ss_xx = sum((xi - mean_x) ** 2 for xi in x)
        ss_yy = sum((yi - mean_y) ** 2 for yi in y)
        if ss_xx == 0:
            return 0.0, mean_y, 0.0
        slope = ss_xy / ss_xx
        intercept = mean_y - slope * mean_x
        if ss_yy == 0:
            r_squared = 1.0 if slope == 0 else 0.0
        else:
            r_squared = (ss_xy ** 2) / (ss_xx * ss_yy) if (ss_xx * ss_yy) > 0 else 0.0
        return slope, intercept, r_squared

    def detect(
        self,
        series: MetricSeries,
        *,
        window_seconds: Optional[float] = None,
        min_points: int = 5,
    ) -> TrendResult:
        now = time.time()
        since = now - window_seconds if window_seconds else None
        points = series.query(since=since, limit=50_000)

        result = TrendResult(metric_name=series.definition.name)
        if len(points) < min_points:
            return result

        timestamps = [p.timestamp for p in points]
        values = [p.value for p in points]
        t0, t1 = min(timestamps), max(timestamps)
        result.analysis_window = (t0, t1)
        result.sample_count = len(points)
        result.first_value = values[0]
        result.last_value = values[-1]

        if result.first_value and result.first_value != 0:
            result.percent_change = (
                (result.last_value - result.first_value) / abs(result.first_value)
            ) * 100

        x = [t - t0 for t in timestamps]
        slope, _, r_sq = self._linear_regression(x, values)
        result.slope = slope
        result.confidence = r_sq

        if r_sq < 0.3:
            result.direction = TrendDirection.INSUFFICIENT
        elif slope > 0.001:
            result.direction = TrendDirection.IMPROVING
        elif slope < -0.001:
            result.direction = TrendDirection.DECLINING
        else:
            result.direction = TrendDirection.STABLE

        return result

    def detect_all(
        self,
        registry: "PerformanceTracker",
        *,
        window_seconds: Optional[float] = None,
    ) -> List[TrendResult]:
        results: List[TrendResult] = []
        for name in registry.list_metrics():
            series = registry.get_series(name)
            if series is not None:
                results.append(self.detect(series, window_seconds=window_seconds))
        return results


# ---------------------------------------------------------------------------
# Visualisation export
# ---------------------------------------------------------------------------

class VisualisationExporter:
    """Exports metric data to common chart-friendly formats."""

    @staticmethod
    def to_json_chart(
        series: MetricSeries,
        *,
        limit: int = 500,
    ) -> Dict[str, Any]:
        points = series.query(limit=limit)
        return {
            "metric": series.definition.name,
            "unit": series.definition.unit,
            "data": [
                {"t": p.timestamp, "v": p.value, **p.labels}
                for p in points
            ],
        }

    @staticmethod
    def to_csv(
        series: MetricSeries,
        *,
        limit: int = 2000,
    ) -> str:
        points = series.query(limit=limit)
        header = "timestamp,value\n"
        rows = "\n".join(
            f"{p.timestamp:.3f},{p.value}" for p in points
        )
        return header + rows

    @staticmethod
    def to_svg_sparkline(
        series: MetricSeries,
        *,
        width: int = 400,
        height: int = 60,
        limit: int = 200,
    ) -> str:
        points = series.query(limit=limit)
        if not points:
            return f'<svg width="{width}" height="{height}"></svg>'
        values = [p.value for p in points]
        mn, mx = min(values), max(values)
        span = mx - mn if mx != mn else 1.0
        step_x = width / max(len(values) - 1, 1)

        coords: List[str] = []
        for i, v in enumerate(values):
            x = i * step_x
            y = height - ((v - mn) / span) * (height - 4) - 2
            coords.append(f"{x:.1f},{y:.1f}")

        polyline = " ".join(coords)
        return (
            f'<svg width="{width}" height="{height}" xmlns="http://www.w3.org/2000/svg">'
            f'<polyline fill="none" stroke="#3b82f6" stroke-width="1.5" points="{polyline}"/>'
            f"</svg>"
        )

    @staticmethod
    def export_all_metrics(
        registry: "PerformanceTracker",
        fmt: str = "json",
        limit: int = 500,
    ) -> Any:
        names = registry.list_metrics()
        if fmt == "json":
            return {
                name: VisualisationExporter.to_json_chart(
                    registry.get_series(name), limit=limit  # type: ignore[arg-type]
                )
                for name in names
                if registry.get_series(name) is not None
            }
        if fmt == "csv":
            parts: List[str] = []
            for name in names:
                s = registry.get_series(name)
                if s is not None:
                    parts.append(f"# {name}\n{VisualisationExporter.to_csv(s, limit=limit)}")
            return "\n\n".join(parts)
        raise ValueError(f"Unsupported export format: {fmt}")


# ---------------------------------------------------------------------------
# PerformanceTracker – the main façade
# ---------------------------------------------------------------------------

class PerformanceTracker:
    """
    Central performance-tracking system.

    Manages metric definitions, stores time-series data, detects trends,
    compares versions, and exports visualisations.
    """

    def __init__(
        self,
        storage_path: Optional[str | Path] = None,
        auto_persist_interval: float = 60.0,
    ) -> None:
        self._series: Dict[str, MetricSeries] = {}
        self._definitions: Dict[str, MetricDefinition] = {}
        self._trend_detector = TrendDetector()
        self._alerts: List[Alert] = []
        self._version_snapshots: Dict[str, Dict[str, float]] = {}
        self._alert_callbacks: List[Callable[[Alert], None]] = []
        self._storage_path = Path(storage_path) if storage_path else None
        self._lock = threading.RLock()
        self._auto_persist_interval = auto_persist_interval
        self._last_persist = time.time()

        if self._storage_path:
            self._storage_path.parent.mkdir(parents=True, exist_ok=True)
            self._load()
        logger.info("PerformanceTracker initialised")

    # -- metric registration --

    def define_metric(
        self,
        name: str,
        kind: MetricKind = MetricKind.GAUGE,
        description: str = "",
        unit: str = "",
        labels: Optional[List[str]] = None,
    ) -> MetricDefinition:
        with self._lock:
            if name in self._definitions:
                return self._definitions[name]
            defn = MetricDefinition(
                name=name,
                kind=kind,
                description=description,
                unit=unit,
                labels=labels or [],
            )
            self._definitions[name] = defn
            self._series[name] = MetricSeries(defn)
        logger.debug("Defined metric %s (%s)", name, kind.value)
        return defn

    def ensure_metric(self, name: str) -> MetricDefinition:
        if name in self._definitions:
            return self._definitions[name]
        return self.define_metric(name)

    def get_definition(self, name: str) -> Optional[MetricDefinition]:
        return self._definitions.get(name)

    def list_metrics(self) -> List[str]:
        with self._lock:
            return list(self._definitions.keys())

    # -- recording --

    def record(
        self,
        name: str,
        value: float,
        *,
        timestamp: Optional[float] = None,
        labels: Optional[Dict[str, str]] = None,
        source: str = "",
    ) -> DataPoint:
        with self._lock:
            if name not in self._series:
                self.ensure_metric(name)
            series = self._series[name]
        pt = series.record(
            value, timestamp=timestamp, labels=labels, source=source
        )
        self._maybe_auto_persist()
        return pt

    def increment(
        self,
        name: str,
        amount: float = 1.0,
        **kwargs: Any,
    ) -> DataPoint:
        with self._lock:
            current = 0.0
            if name in self._series and self._series[name].latest:
                current = self._series[name].latest.value
        return self.record(name, current + amount, **kwargs)

    # -- querying --

    def get_series(self, name: str) -> Optional[MetricSeries]:
        return self._series.get(name)

    def latest_value(self, name: str) -> Optional[float]:
        s = self._series.get(name)
        if s and s.latest:
            return s.latest.value
        return None

    def summary(self, name: str) -> Dict[str, Any]:
        s = self._series.get(name)
        if s is None:
            return {"error": f"metric '{name}' not found"}
        return {
            "name": name,
            "count": s.count,
            "mean": round(s.mean, 6),
            "std": round(s.std, 6),
            "min": s.min_value,
            "max": s.max_value,
            "p50": s.quantile(0.5),
            "p95": s.quantile(0.95),
            "p99": s.quantile(0.99),
            "latest": s.latest.value if s.latest else None,
        }

    # -- trends --

    def detect_trend(
        self,
        name: str,
        *,
        window_seconds: Optional[float] = None,
    ) -> Optional[TrendResult]:
        s = self._series.get(name)
        if s is None:
            return None
        result = self._trend_detector.detect(s, window_seconds=window_seconds)
        self._check_alerts(result)
        return result

    def detect_all_trends(
        self,
        *,
        window_seconds: Optional[float] = None,
    ) -> List[TrendResult]:
        return self._trend_detector.detect_all(self, window_seconds=window_seconds)

    # -- versioning --

    def snapshot_version(self, version_tag: str) -> Dict[str, float]:
        snapshot: Dict[str, float] = {}
        with self._lock:
            for name, series in self._series.items():
                if series.latest:
                    snapshot[name] = series.latest.value
        self._version_snapshots[version_tag] = snapshot
        logger.info(
            "Snapshot for version '%s' with %d metrics", version_tag, len(snapshot)
        )
        return snapshot

    def compare_versions(
        self,
        version_a: str,
        version_b: str,
        *,
        significance_threshold: float = 5.0,
    ) -> List[VersionComparison]:
        snap_a = self._version_snapshots.get(version_a, {})
        snap_b = self._version_snapshots.get(version_b, {})
        all_metrics = set(snap_a.keys()) | set(snap_b.keys())
        comparisons: List[VersionComparison] = []
        for m in sorted(all_metrics):
            va = snap_a.get(m, 0.0)
            vb = snap_b.get(m, 0.0)
            delta = vb - va
            pct = (delta / abs(va) * 100) if va != 0 else 0.0
            comp = VersionComparison(
                metric_name=m,
                version_a=version_a,
                version_b=version_b,
                value_a=va,
                value_b=vb,
                delta=delta,
                percent_change=pct,
                improved=delta > 0,
                significant=abs(pct) >= significance_threshold,
            )
            comparisons.append(comp)
        return comparisons

    # -- alerts --

    def on_alert(self, callback: Callable[[Alert], None]) -> None:
        self._alert_callbacks.append(callback)

    def _check_alerts(self, trend: TrendResult) -> None:
        if trend.direction == TrendDirection.DECLINING and trend.confidence > 0.5:
            alert = Alert(
                metric_name=trend.metric_name,
                severity="warning" if abs(trend.percent_change) < 20 else "critical",
                message=(
                    f"Metric '{trend.metric_name}' declining "
                    f"({trend.percent_change:+.1f}%, confidence={trend.confidence:.2f})"
                ),
                details=trend.to_dict(),
            )
            self._alerts.append(alert)
            for cb in self._alert_callbacks:
                try:
                    cb(alert)
                except Exception:
                    logger.exception("Alert callback error")

    def get_alerts(
        self,
        *,
        severity: Optional[str] = None,
        since: Optional[float] = None,
        limit: int = 100,
    ) -> List[Alert]:
        alerts = self._alerts
        if severity:
            alerts = [a for a in alerts if a.severity == severity]
        if since:
            alerts = [a for a in alerts if a.timestamp >= since]
        return alerts[-limit:]

    # -- visualisation --

    def export_chart(
        self,
        name: str,
        fmt: str = "json",
        limit: int = 500,
    ) -> Any:
        s = self._series.get(name)
        if s is None:
            return None
        if fmt == "json":
            return VisualisationExporter.to_json_chart(s, limit=limit)
        if fmt == "csv":
            return VisualisationExporter.to_csv(s, limit=limit)
        if fmt == "svg":
            return VisualisationExporter.to_svg_sparkline(s, limit=limit)
        raise ValueError(f"Unsupported format: {fmt}")

    def export_all(self, fmt: str = "json", limit: int = 500) -> Any:
        return VisualisationExporter.export_all_metrics(self, fmt=fmt, limit=limit)

    # -- persistence --

    def _load(self) -> None:
        if self._storage_path is None:
            return
        if not self._storage_path.exists():
            return
        try:
            with open(self._storage_path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            for mdef in raw.get("definitions", []):
                self.define_metric(
                    mdef["name"],
                    kind=MetricKind(mdef.get("kind", "gauge")),
                    description=mdef.get("description", ""),
                    unit=mdef.get("unit", ""),
                )
            for name, points in raw.get("series", {}).items():
                if name in self._series:
                    for pt in points:
                        self._series[name].record(
                            pt["value"],
                            timestamp=pt.get("timestamp"),
                            labels=pt.get("labels", {}),
                        )
            self._version_snapshots = raw.get("versions", {})
            logger.info("Loaded metrics from %s", self._storage_path)
        except Exception:
            logger.exception("Failed to load metrics store")

    def persist(self) -> None:
        if self._storage_path is None:
            return
        data: Dict[str, Any] = {
            "definitions": [],
            "series": {},
            "versions": self._version_snapshots,
        }
        with self._lock:
            for defn in self._definitions.values():
                data["definitions"].append({
                    "name": defn.name,
                    "kind": defn.kind.value,
                    "description": defn.description,
                    "unit": defn.unit,
                })
            for name, series in self._series.items():
                data["series"][name] = [
                    pt.to_dict() for pt in series.query(limit=100_000)
                ]
        with open(self._storage_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
        self._last_persist = time.time()
        logger.debug("Persisted metrics to %s", self._storage_path)

    def _maybe_auto_persist(self) -> None:
        if (
            self._storage_path
            and time.time() - self._last_persist > self._auto_persist_interval
        ):
            try:
                self.persist()
            except Exception:
                logger.exception("Auto-persist failed")

    # -- reset --

    def reset_metric(self, name: str) -> bool:
        s = self._series.get(name)
        if s:
            s.reset()
            return True
        return False

    def reset_all(self) -> int:
        count = 0
        for s in self._series.values():
            s.reset()
            count += 1
        self._alerts.clear()
        return count
