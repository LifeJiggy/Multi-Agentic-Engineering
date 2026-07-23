"""
Eval Dashboard - Real-time evaluation visualization and monitoring.

Provides EvalDashboard for real-time eval visualization, trend charts,
comparison views, and export capabilities.
"""

import json
import logging
import os
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

logger = logging.getLogger(__name__)


@dataclass
class ChartConfig:
    """Configuration for a chart."""
    chart_type: str
    title: str
    x_label: str = ""
    y_label: str = ""
    width: int = 800
    height: int = 600
    color_scheme: str = "default"
    show_legend: bool = True
    show_grid: bool = True
    animate: bool = False


@dataclass
class DashboardWidget:
    """A single dashboard widget."""
    widget_id: str
    widget_type: str
    title: str
    data: Dict[str, Any]
    config: Optional[ChartConfig] = None
    position: Tuple[int, int] = (0, 0)
    size: Tuple[int, int] = (1, 1)
    refresh_interval: float = 0.0
    last_updated: float = 0.0


@dataclass
class EvalSnapshot:
    """Point-in-time snapshot of evaluation state."""
    timestamp: float
    benchmark_id: str
    version: str
    mean_score: float
    std_dev: float
    pass_rate: float
    task_scores: Dict[str, float]
    metric_scores: Dict[str, float]
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class TrendData:
    """Time-series trend data for a metric."""
    metric_name: str
    timestamps: List[float] = field(default_factory=list)
    values: List[float] = field(default_factory=list)
    versions: List[str] = field(default_factory=list)
    trend_direction: str = "stable"
    slope: float = 0.0


@dataclass
class ComparisonView:
    """Side-by-side comparison of two evaluation results."""
    label_a: str
    label_b: str
    snapshot_a: EvalSnapshot
    snapshot_b: EvalSnapshot
    differences: Dict[str, float] = field(default_factory=dict)
    improvements: List[str] = field(default_factory=list)
    regressions: List[str] = field(default_factory=list)
    summary: str = ""


class DashboardExporter:
    """Export dashboard data to various formats."""

    @staticmethod
    def to_json(data: Any, indent: int = 2) -> str:
        """Export data to JSON string."""
        return json.dumps(data, indent=indent, default=str)

    @staticmethod
    def to_csv(rows: List[Dict[str, Any]], columns: Optional[List[str]] = None) -> str:
        """Export data to CSV string."""
        if not rows:
            return ""
        if columns is None:
            columns = list(rows[0].keys())
        header = ",".join(columns)
        lines = [header]
        for row in rows:
            values = [str(row.get(col, "")) for col in columns]
            lines.append(",".join(values))
        return "\n".join(lines)

    @staticmethod
    def to_markdown_table(headers: List[str], rows: List[List[str]]) -> str:
        """Export data to Markdown table."""
        if not headers:
            return ""
        header_line = "| " + " | ".join(headers) + " |"
        separator = "| " + " | ".join(["---"] * len(headers)) + " |"
        data_lines = []
        for row in rows:
            data_lines.append("| " + " | ".join(str(v) for v in row) + " |")
        return "\n".join([header_line, separator] + data_lines)

    @staticmethod
    def to_html_chart(chart_data: Dict[str, Any], chart_type: str = "line") -> str:
        """Generate a simple HTML chart representation."""
        title = chart_data.get("title", "Chart")
        labels = chart_data.get("labels", [])
        datasets = chart_data.get("datasets", [])

        html_parts = [
            f"<div class='chart' data-type='{chart_type}'>",
            f"<h3>{title}</h3>",
            "<div class='chart-content'>",
        ]

        if chart_type == "bar":
            html_parts.append("<div class='bar-chart'>")
            for label, values in zip(labels, [d.get("values", []) for d in datasets]):
                for val in values:
                    html_parts.append(
                        f"<div class='bar' style='height:{val * 100}%' "
                        f"title='{label}: {val:.3f}'></div>"
                    )
            html_parts.append("</div>")
        elif chart_type == "line":
            html_parts.append("<svg class='line-chart'>")
            html_parts.append("</svg>")
        elif chart_type == "pie":
            html_parts.append("<div class='pie-chart'>")
            total = sum(d.get("values", [0])[0] for d in datasets if d.get("values"))
            for dataset in datasets:
                label = dataset.get("label", "")
                val = dataset.get("values", [0])[0]
                pct = (val / total * 100) if total > 0 else 0
                html_parts.append(
                    f"<div class='slice' style='width:{pct}%'>"
                    f"{label}: {pct:.1f}%</div>"
                )
            html_parts.append("</div>")

        html_parts.append("</div></div>")
        return "\n".join(html_parts)


class EvalDashboard:
    """
    Real-time evaluation dashboard for monitoring and visualizing eval results.

    Provides trend charts, comparison views, widget management, and export.
    """

    def __init__(
        self,
        output_dir: str = "./eval_dashboard",
        auto_refresh: bool = False,
        max_history: int = 1000,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.auto_refresh = auto_refresh
        self.max_history = max_history

        self._snapshots: Dict[str, List[EvalSnapshot]] = defaultdict(list)
        self._widgets: Dict[str, DashboardWidget] = {}
        self._trends: Dict[str, TrendData] = {}
        self._comparisons: List[ComparisonView] = []
        self._exporter = DashboardExporter()
        self._update_times: Dict[str, float] = {}

        logger.info(
            "EvalDashboard initialized: output_dir=%s, auto_refresh=%s",
            self.output_dir,
            self.auto_refresh,
        )

    def add_snapshot(self, snapshot: EvalSnapshot) -> None:
        """Add an evaluation snapshot to the dashboard."""
        key = f"{snapshot.benchmark_id}:{snapshot.version}"
        self._snapshots[key].append(snapshot)

        if len(self._snapshots[key]) > self.max_history:
            self._snapshots[key] = self._snapshots[key][-self.max_history:]

        self._update_trend(snapshot)
        self._update_widgets_for_snapshot(snapshot)

        logger.debug(
            "Snapshot added: benchmark=%s version=%s score=%.4f",
            snapshot.benchmark_id,
            snapshot.version,
            snapshot.mean_score,
        )

    def _update_trend(self, snapshot: EvalSnapshot) -> None:
        """Update trend data with new snapshot."""
        trend_key = f"{snapshot.benchmark_id}:mean_score"
        if trend_key not in self._trends:
            self._trends[trend_key] = TrendData(metric_name="mean_score")

        trend = self._trends[trend_key]
        trend.timestamps.append(snapshot.timestamp)
        trend.values.append(snapshot.mean_score)
        trend.versions.append(snapshot.version)

        if len(trend.timestamps) > self.max_history:
            trend.timestamps = trend.timestamps[-self.max_history:]
            trend.values = trend.values[-self.max_history:]
            trend.versions = trend.versions[-self.max_history:]

        if len(trend.values) >= 3:
            self._calculate_trend_direction(trend)

    def _calculate_trend_direction(self, trend: TrendData) -> None:
        """Calculate trend direction from recent values."""
        n = len(trend.values)
        if n < 2:
            return

        x_values = list(range(n))
        y_values = trend.values
        x_mean = sum(x_values) / n
        y_mean = sum(y_values) / n

        numerator = sum(
            (x - x_mean) * (y - y_mean) for x, y in zip(x_values, y_values)
        )
        denominator = sum((x - x_mean) ** 2 for x in x_values)

        if denominator > 0:
            trend.slope = numerator / denominator
        else:
            trend.slope = 0.0

        if trend.slope > 0.01:
            trend.trend_direction = "improving"
        elif trend.slope < -0.01:
            trend.trend_direction = "declining"
        else:
            trend.trend_direction = "stable"

    def _update_widgets_for_snapshot(self, snapshot: EvalSnapshot) -> None:
        """Update all widgets affected by a new snapshot."""
        for widget in self._widgets.values():
            if (
                widget.refresh_interval > 0
                or widget.widget_type in ("score_card", "trend_line", "bar_chart")
            ):
                widget.last_updated = time.time()

    def get_trend(self, benchmark_id: str, metric: str = "mean_score") -> TrendData:
        """Get trend data for a benchmark metric."""
        trend_key = f"{benchmark_id}:{metric}"
        if trend_key not in self._trends:
            return TrendData(metric_name=metric)
        return self._trends[trend_key]

    def get_all_trends(self) -> Dict[str, TrendData]:
        """Get all trend data."""
        return dict(self._trends)

    def get_history(
        self, benchmark_id: str, version: Optional[str] = None, limit: int = 50
    ) -> List[EvalSnapshot]:
        """Get snapshot history for a benchmark."""
        results: List[EvalSnapshot] = []
        for key, snapshots in self._snapshots.items():
            b_id, v = key.split(":", 1) if ":" in key else (key, "latest")
            if b_id == benchmark_id and (version is None or v == version):
                results.extend(snapshots)
        results.sort(key=lambda s: s.timestamp, reverse=True)
        return results[:limit]

    def create_comparison(
        self,
        snapshot_a: EvalSnapshot,
        snapshot_b: EvalSnapshot,
        label_a: str = "A",
        label_b: str = "B",
    ) -> ComparisonView:
        """Create a side-by-side comparison of two snapshots."""
        differences: Dict[str, float] = {}
        improvements: List[str] = []
        regressions: List[str] = []

        all_metrics = set(snapshot_a.metric_scores.keys()) | set(
            snapshot_b.metric_scores.keys()
        )
        for metric in all_metrics:
            score_a = snapshot_a.metric_scores.get(metric, 0.0)
            score_b = snapshot_b.metric_scores.get(metric, 0.0)
            diff = score_b - score_a
            differences[metric] = diff

            if diff > 0.05:
                improvements.append(metric)
            elif diff < -0.05:
                regressions.append(metric)

        score_diff = snapshot_b.mean_score - snapshot_a.mean_score
        if score_diff > 0.05:
            summary = f"Version {label_b} improves over {label_a} by {score_diff:.4f}"
        elif score_diff < -0.05:
            summary = f"Version {label_b} regresses from {label_a} by {abs(score_diff):.4f}"
        else:
            summary = f"Versions {label_a} and {label_b} perform similarly"

        view = ComparisonView(
            label_a=label_a,
            label_b=label_b,
            snapshot_a=snapshot_a,
            snapshot_b=snapshot_b,
            differences=differences,
            improvements=improvements,
            regressions=regressions,
            summary=summary,
        )

        self._comparisons.append(view)
        logger.info(
            "Comparison created: %s vs %s, diff=%.4f",
            label_a,
            label_b,
            score_diff,
        )
        return view

    def add_widget(self, widget: DashboardWidget) -> None:
        """Add a widget to the dashboard."""
        self._widgets[widget.widget_id] = widget
        logger.debug("Widget added: %s (%s)", widget.widget_id, widget.widget_type)

    def remove_widget(self, widget_id: str) -> bool:
        """Remove a widget from the dashboard."""
        if widget_id in self._widgets:
            del self._widgets[widget_id]
            logger.debug("Widget removed: %s", widget_id)
            return True
        return False

    def get_widgets(self) -> List[DashboardWidget]:
        """Get all dashboard widgets."""
        return list(self._widgets.values())

    def create_score_card(
        self,
        widget_id: str,
        benchmark_id: str,
        title: str = "Score Card",
    ) -> DashboardWidget:
        """Create a score card widget for a benchmark."""
        history = self.get_history(benchmark_id, limit=1)
        current = history[0] if history else None

        data = {
            "benchmark_id": benchmark_id,
            "current_score": current.mean_score if current else 0.0,
            "current_pass_rate": current.pass_rate if current else 0.0,
            "current_std_dev": current.std_dev if current else 0.0,
            "metric_scores": current.metric_scores if current else {},
        }

        widget = DashboardWidget(
            widget_id=widget_id,
            widget_type="score_card",
            title=title,
            data=data,
            position=(0, 0),
            size=(2, 1),
        )
        self.add_widget(widget)
        return widget

    def create_trend_chart(
        self,
        widget_id: str,
        benchmark_id: str,
        metric: str = "mean_score",
        title: str = "Score Trend",
    ) -> DashboardWidget:
        """Create a trend chart widget for a benchmark metric."""
        trend = self.get_trend(benchmark_id, metric)

        data = {
            "benchmark_id": benchmark_id,
            "metric": metric,
            "timestamps": trend.timestamps,
            "values": trend.values,
            "versions": trend.versions,
            "trend_direction": trend.trend_direction,
            "slope": trend.slope,
        }

        config = ChartConfig(
            chart_type="line",
            title=title,
            x_label="Time",
            y_label=metric,
        )

        widget = DashboardWidget(
            widget_id=widget_id,
            widget_type="trend_line",
            title=title,
            data=data,
            config=config,
            position=(0, 1),
            size=(3, 2),
        )
        self.add_widget(widget)
        return widget

    def create_comparison_chart(
        self,
        widget_id: str,
        comparison: ComparisonView,
        title: str = "Version Comparison",
    ) -> DashboardWidget:
        """Create a comparison chart widget."""
        metrics = list(comparison.differences.keys())
        values_a = [
            comparison.snapshot_a.metric_scores.get(m, 0.0) for m in metrics
        ]
        values_b = [
            comparison.snapshot_b.metric_scores.get(m, 0.0) for m in metrics
        ]

        data = {
            "metrics": metrics,
            "label_a": comparison.label_a,
            "label_b": comparison.label_b,
            "values_a": values_a,
            "values_b": values_b,
            "differences": comparison.differences,
            "improvements": comparison.improvements,
            "regressions": comparison.regressions,
        }

        config = ChartConfig(
            chart_type="grouped_bar",
            title=title,
            x_label="Metric",
            y_label="Score",
        )

        widget = DashboardWidget(
            widget_id=widget_id,
            widget_type="comparison_bar",
            title=title,
            data=data,
            config=config,
            position=(0, 0),
            size=(4, 3),
        )
        self.add_widget(widget)
        return widget

    def create_pass_rate_chart(
        self,
        widget_id: str,
        benchmark_id: str,
        title: str = "Pass Rate Trend",
    ) -> DashboardWidget:
        """Create a pass rate chart widget."""
        history = self.get_history(benchmark_id, limit=100)
        history.sort(key=lambda s: s.timestamp)

        timestamps = [s.timestamp for s in history]
        pass_rates = [s.pass_rate for s in history]

        data = {
            "benchmark_id": benchmark_id,
            "timestamps": timestamps,
            "pass_rates": pass_rates,
            "current_rate": pass_rates[-1] if pass_rates else 0.0,
        }

        config = ChartConfig(
            chart_type="area",
            title=title,
            x_label="Time",
            y_label="Pass Rate",
        )

        widget = DashboardWidget(
            widget_id=widget_id,
            widget_type="area_chart",
            title=title,
            data=data,
            config=config,
            position=(2, 1),
            size=(2, 2),
        )
        self.add_widget(widget)
        return widget

    def render_dashboard(self) -> str:
        """Render the full dashboard as HTML."""
        html_parts = [
            "<!DOCTYPE html>",
            "<html><head>",
            "<title>Eval Dashboard</title>",
            "<style>",
            ".dashboard { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; padding: 16px; }",
            ".widget { border: 1px solid #ddd; border-radius: 8px; padding: 16px; background: #fff; }",
            ".widget h3 { margin-top: 0; color: #333; }",
            ".score-big { font-size: 2em; font-weight: bold; color: #2563eb; }",
            ".trend-up { color: #16a34a; }",
            ".trend-down { color: #dc2626; }",
            ".trend-stable { color: #6b7280; }",
            ".bar-chart { display: flex; align-items: flex-end; gap: 4px; height: 200px; }",
            ".bar { background: #3b82f6; min-width: 20px; border-radius: 2px 2px 0 0; }",
            "</style>",
            "</head><body>",
            f"<h1>Eval Dashboard - {datetime.now().strftime('%Y-%m-%d %H:%M')}</h1>",
            "<div class='dashboard'>",
        ]

        for widget in self._widgets.values():
            html_parts.append(self._render_widget(widget))

        html_parts.append("</div></body></html>")
        return "\n".join(html_parts)

    def _render_widget(self, widget: DashboardWidget) -> str:
        """Render a single widget to HTML."""
        parts = [
            f"<div class='widget' style='grid-column: span {widget.size[0]}; "
            f"grid-row: span {widget.size[1]}'>",
            f"<h3>{widget.title}</h3>",
        ]

        if widget.widget_type == "score_card":
            score = widget.data.get("current_score", 0.0)
            pass_rate = widget.data.get("current_pass_rate", 0.0)
            parts.append(f"<div class='score-big'>{score:.4f}</div>")
            parts.append(f"<div>Pass Rate: {pass_rate:.1%}</div>")
            metric_scores = widget.data.get("metric_scores", {})
            for metric, value in metric_scores.items():
                parts.append(f"<div>{metric}: {value:.4f}</div>")

        elif widget.widget_type == "trend_line":
            direction = widget.data.get("trend_direction", "stable")
            trend_class = f"trend-{direction}"
            parts.append(f"<div class='{trend_class}'>Trend: {direction}</div>")
            values = widget.data.get("values", [])
            if values:
                parts.append(f"<div>Latest: {values[-1]:.4f}</div>")
                parts.append(f"<div>Min: {min(values):.4f}</div>")
                parts.append(f"<div>Max: {max(values):.4f}</div>")

        elif widget.widget_type == "comparison_bar":
            improvements = widget.data.get("improvements", [])
            regressions = widget.data.get("regressions", [])
            parts.append(
                f"<div class='trend-up'>Improvements: {len(improvements)}</div>"
            )
            parts.append(
                f"<div class='trend-down'>Regressions: {len(regressions)}</div>"
            )

        elif widget.widget_type == "area_chart":
            rate = widget.data.get("current_rate", 0.0)
            parts.append(f"<div class='score-big'>{rate:.1%}</div>")

        parts.append("</div>")
        return "\n".join(parts)

    def export_json(self, path: Optional[str] = None) -> str:
        """Export dashboard state to JSON."""
        data = {
            "timestamp": datetime.now().isoformat(),
            "snapshots": {
                k: [s.__dict__ for s in v] for k, v in self._snapshots.items()
            },
            "trends": {k: v.__dict__ for k, v in self._trends.items()},
            "widgets": {k: v.__dict__ for k, v in self._widgets.items()},
        }
        json_str = self._exporter.to_json(data)

        if path:
            export_path = Path(path)
        else:
            export_path = self.output_dir / "dashboard_export.json"

        export_path.parent.mkdir(parents=True, exist_ok=True)
        export_path.write_text(json_str, encoding="utf-8")
        logger.info("Dashboard exported to %s", export_path)
        return json_str

    def export_html(self, path: Optional[str] = None) -> str:
        """Export dashboard as HTML file."""
        html = self.render_dashboard()

        if path:
            export_path = Path(path)
        else:
            export_path = self.output_dir / "dashboard.html"

        export_path.parent.mkdir(parents=True, exist_ok=True)
        export_path.write_text(html, encoding="utf-8")
        logger.info("Dashboard HTML exported to %s", export_path)
        return html

    def export_csv(self, benchmark_id: str, path: Optional[str] = None) -> str:
        """Export snapshot history as CSV."""
        history = self.get_history(benchmark_id, limit=10000)
        if not history:
            return ""

        rows = []
        for snapshot in history:
            row = {
                "timestamp": datetime.fromtimestamp(snapshot.timestamp).isoformat(),
                "benchmark_id": snapshot.benchmark_id,
                "version": snapshot.version,
                "mean_score": snapshot.mean_score,
                "std_dev": snapshot.std_dev,
                "pass_rate": snapshot.pass_rate,
            }
            for metric, score in snapshot.metric_scores.items():
                row[f"metric_{metric}"] = score
            rows.append(row)

        csv_str = self._exporter.to_csv(rows)

        if path:
            export_path = Path(path)
        else:
            export_path = self.output_dir / f"{benchmark_id}_history.csv"

        export_path.parent.mkdir(parents=True, exist_ok=True)
        export_path.write_text(csv_str, encoding="utf-8")
        logger.info("CSV exported to %s", export_path)
        return csv_str

    def get_summary(self) -> Dict[str, Any]:
        """Get dashboard summary statistics."""
        total_snapshots = sum(len(v) for v in self._snapshots.values())
        total_benchmarks = len(self._snapshots)
        total_widgets = len(self._widgets)

        latest_scores: Dict[str, float] = {}
        for key, snapshots in self._snapshots.items():
            if snapshots:
                latest = snapshots[-1]
                latest_scores[key] = latest.mean_score

        return {
            "total_snapshots": total_snapshots,
            "total_benchmarks": total_benchmarks,
            "total_widgets": total_widgets,
            "latest_scores": latest_scores,
            "trends": {
                k: {"direction": v.trend_direction, "slope": v.slope}
                for k, v in self._trends.items()
            },
        }

    def clear(self) -> None:
        """Clear all dashboard data."""
        self._snapshots.clear()
        self._widgets.clear()
        self._trends.clear()
        self._comparisons.clear()
        logger.info("Dashboard cleared")
