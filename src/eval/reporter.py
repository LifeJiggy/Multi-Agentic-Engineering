"""Evaluation result reporting.

Generates JSON, HTML, and Markdown reports with trend visualization
from pipeline evaluation results.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


# ── Configuration ──────────────────────────────────────────────────────


@dataclass
class ReportConfig:
    """Configuration for report generation."""

    output_dir: str = "./eval_reports"
    formats: List[str] = field(default_factory=lambda: ["json", "markdown", "html"])
    include_raw_results: bool = True
    include_charts: bool = True
    include_trend: bool = True
    include_comparisons: bool = True
    max_results_per_section: int = 50
    title: str = "Evaluation Report"
    author: str = "MAES Eval System"
    custom_sections: Dict[str, str] = field(default_factory=dict)


# ── Trend visualization (text-based) ───────────────────────────────────


def _spark_line(values: List[float], width: int = 20) -> str:
    """Generate a text-based spark line for a list of values."""
    if not values:
        return ""

    blocks = " ▁▂▃▄▅▆▇█"
    min_val = min(values)
    max_val = max(values)
    val_range = max_val - min_val

    if val_range == 0:
        return blocks[4] * min(len(values), width)

    sampled = values
    if len(values) > width:
        step = len(values) / width
        sampled = [values[int(i * step)] for i in range(width)]

    return "".join(
        blocks[min(int((v - min_val) / val_range * 8), 8)]
        for v in sampled
    )


def _bar_chart(
    data: Dict[str, float],
    width: int = 40,
    title: Optional[str] = None,
) -> str:
    """Generate a text-based bar chart."""
    if not data:
        return ""

    max_val = max(abs(v) for v in data.values()) if data else 1.0
    if max_val == 0:
        max_val = 1.0

    lines: List[str] = []
    if title:
        lines.append(f"  {title}")
        lines.append("  " + "-" * (width + 20))

    max_key_len = max(len(k) for k in data.keys())
    for key, value in sorted(data.items(), key=lambda x: -x[1]):
        bar_len = int((abs(value) / max_val) * width)
        bar = "█" * bar_len
        lines.append(f"  {key:>{max_key_len}} | {bar} {value:.3f}")

    return "\n".join(lines)


def _mini_trend(values: List[float], label: str = "") -> str:
    """Generate a mini trend summary."""
    if not values:
        return f"{label}: no data"

    from src.eval.regression import _mean, _std_dev

    mean_val = _mean(values)
    std_val = _std_dev(values)
    trend = "↑" if len(values) > 1 and values[-1] > values[0] else (
        "↓" if len(values) > 1 and values[-1] < values[0] else "→"
    )
    return f"{label}: {trend} {mean_val:.4f} ± {std_val:.4f} (n={len(values)})"


# ── Report sections ────────────────────────────────────────────────────


def _generate_summary_section(result: Any) -> Dict[str, Any]:
    """Generate executive summary section."""
    overall_scores = result.compute_overall_scores()
    return {
        "title": "Executive Summary",
        "pipeline_name": result.pipeline_name,
        "status": result.status.value,
        "total_cases": result.total_cases,
        "passed_cases": result.total_passed,
        "overall_pass_rate": round(result.overall_pass_rate, 4),
        "duration_seconds": round(result.duration_seconds, 2),
        "overall_scores": {k: round(v, 4) for k, v in overall_scores.items()},
        "benchmark_count": len(result.benchmark_results),
    }


def _generate_benchmark_section(benchmark_result: Any) -> Dict[str, Any]:
    """Generate detailed benchmark section."""
    return {
        "name": benchmark_result.benchmark_name,
        "total_cases": benchmark_result.total_cases,
        "passed_cases": benchmark_result.passed_cases,
        "failed_cases": benchmark_result.failed_cases,
        "pass_rate": round(benchmark_result.pass_rate, 4),
        "avg_scores": {k: round(v, 4) for k, v in benchmark_result.avg_scores.items()},
        "avg_latency_ms": round(benchmark_result.avg_latency_ms, 2),
        "duration_seconds": round(benchmark_result.duration_seconds, 2),
        "case_results": [
            {
                "case_id": cr.case_id,
                "success": cr.success,
                "scores": {k: round(v, 4) for k, v in cr.scores.items()},
                "latency_ms": round(cr.latency_ms, 2),
                "error": cr.error,
            }
            for cr in benchmark_result.case_results
        ],
    }


def _generate_metrics_section(result: Any) -> Dict[str, Any]:
    """Generate metrics breakdown section."""
    all_scores: Dict[str, List[float]] = defaultdict(list)
    for br in result.benchmark_results:
        for cr in br.case_results:
            for k, v in cr.scores.items():
                all_scores[k].append(v)

    metrics_summary: Dict[str, Any] = {}
    for metric_name, values in sorted(all_scores.items()):
        from src.eval.regression import _mean, _std_dev, _percentile

        sorted_vals = sorted(values)
        metrics_summary[metric_name] = {
            "count": len(values),
            "mean": round(_mean(values), 4),
            "std": round(_std_dev(values), 4),
            "min": round(min(values), 4),
            "max": round(max(values), 4),
            "p50": round(_percentile(sorted_vals, 50), 4),
            "p95": round(_percentile(sorted_vals, 95), 4),
        }

    return {"title": "Metrics Breakdown", "metrics": metrics_summary}


def _generate_latency_section(result: Any) -> Dict[str, Any]:
    """Generate latency analysis section."""
    latencies: List[float] = []
    per_benchmark: Dict[str, List[float]] = defaultdict(list)

    for br in result.benchmark_results:
        for cr in br.case_results:
            if cr.latency_ms > 0:
                latencies.append(cr.latency_ms)
                per_benchmark[br.benchmark_name].append(cr.latency_ms)

    from src.eval.regression import _mean, _std_dev, _percentile

    overall_stats = {}
    if latencies:
        sorted_lat = sorted(latencies)
        overall_stats = {
            "count": len(latencies),
            "mean_ms": round(_mean(latencies), 2),
            "std_ms": round(_std_dev(latencies), 2),
            "min_ms": round(min(latencies), 2),
            "max_ms": round(max(latencies), 2),
            "p50_ms": round(_percentile(sorted_lat, 50), 2),
            "p95_ms": round(_percentile(sorted_lat, 95), 2),
            "p99_ms": round(_percentile(sorted_lat, 99), 2),
        }

    per_bench_stats = {}
    for name, vals in per_benchmark.items():
        sorted_vals = sorted(vals)
        per_bench_stats[name] = {
            "count": len(vals),
            "mean_ms": round(_mean(vals), 2),
            "p95_ms": round(_percentile(sorted_vals, 95), 2),
        }

    return {
        "title": "Latency Analysis",
        "overall": overall_stats,
        "per_benchmark": per_bench_stats,
    }


def _generate_failure_section(result: Any) -> Dict[str, Any]:
    """Generate failure analysis section."""
    failures: List[Dict[str, Any]] = []
    for br in result.benchmark_results:
        for cr in br.case_results:
            if not cr.success:
                failures.append({
                    "benchmark": br.benchmark_name,
                    "case_id": cr.case_id,
                    "error": cr.error,
                })

    error_types: Dict[str, int] = defaultdict(int)
    for f in failures:
        error_key = (f["error"] or "unknown")[:100]
        error_types[error_key] += 1

    return {
        "title": "Failure Analysis",
        "total_failures": len(failures),
        "failure_rate": round(
            len(failures) / result.total_cases if result.total_cases else 0, 4
        ),
        "top_errors": dict(
            sorted(error_types.items(), key=lambda x: -x[1])[:10]
        ),
        "failures": failures[:50],
    }


def _generate_comparison_section(
    base_result: Any, candidate_result: Any
) -> Dict[str, Any]:
    """Generate comparison section between two results."""
    base_scores = base_result.compute_overall_scores()
    cand_scores = candidate_result.compute_overall_scores()

    all_keys = set(base_scores) | set(cand_scores)
    comparisons: Dict[str, Dict[str, Any]] = {}
    for k in sorted(all_keys):
        b = base_scores.get(k, 0.0)
        c = cand_scores.get(k, 0.0)
        comparisons[k] = {
            "base": round(b, 4),
            "candidate": round(c, 4),
            "delta": round(c - b, 4),
            "improved": c > b,
            "change_pct": round((c - b) / b * 100, 2) if b != 0 else 0.0,
        }

    return {
        "title": "Comparison",
        "base_pipeline": base_result.pipeline_name,
        "candidate_pipeline": candidate_result.pipeline_name,
        "metrics": comparisons,
        "base_pass_rate": round(base_result.overall_pass_rate, 4),
        "candidate_pass_rate": round(candidate_result.overall_pass_rate, 4),
    }


# ── Format generators ──────────────────────────────────────────────────


def _to_json(report_data: Dict[str, Any], pretty: bool = True) -> str:
    """Serialize report data to JSON."""
    indent = 2 if pretty else None
    return json.dumps(report_data, indent=indent, default=str)


def _to_markdown(report_data: Dict[str, Any]) -> str:
    """Convert report data to Markdown format."""
    lines: List[str] = []

    title = report_data.get("title", "Evaluation Report")
    lines.append(f"# {title}")
    lines.append("")

    # Summary
    summary = report_data.get("summary", {})
    if summary:
        lines.append("## Executive Summary")
        lines.append("")
        lines.append(f"- **Pipeline**: {summary.get('pipeline_name', 'N/A')}")
        lines.append(f"- **Status**: {summary.get('status', 'N/A')}")
        lines.append(f"- **Total Cases**: {summary.get('total_cases', 0)}")
        lines.append(f"- **Pass Rate**: {summary.get('overall_pass_rate', 0):.1%}")
        lines.append(f"- **Duration**: {summary.get('duration_seconds', 0):.2f}s")
        lines.append("")

        scores = summary.get("overall_scores", {})
        if scores:
            lines.append("### Overall Scores")
            lines.append("")
            for k, v in sorted(scores.items()):
                lines.append(f"- **{k}**: {v:.4f}")
            lines.append("")

    # Benchmarks
    benchmarks = report_data.get("benchmarks", [])
    if benchmarks:
        lines.append("## Benchmark Results")
        lines.append("")
        for bm in benchmarks:
            lines.append(f"### {bm.get('name', 'Unknown')}")
            lines.append("")
            lines.append(f"- Cases: {bm.get('total_cases', 0)} "
                         f"(Passed: {bm.get('passed_cases', 0)}, "
                         f"Failed: {bm.get('failed_cases', 0)})")
            lines.append(f"- Pass Rate: {bm.get('pass_rate', 0):.1%}")
            lines.append(f"- Avg Latency: {bm.get('avg_latency_ms', 0):.1f}ms")
            lines.append("")

            avg_scores = bm.get("avg_scores", {})
            if avg_scores:
                lines.append("| Metric | Score |")
                lines.append("|--------|-------|")
                for k, v in sorted(avg_scores.items()):
                    lines.append(f"| {k} | {v:.4f} |")
                lines.append("")

    # Metrics
    metrics = report_data.get("metrics", {})
    if metrics and metrics.get("metrics"):
        lines.append("## Metrics Breakdown")
        lines.append("")
        lines.append("| Metric | Count | Mean | Std | Min | Max | P50 | P95 |")
        lines.append("|--------|-------|------|-----|-----|-----|-----|-----|")
        for name, stats in sorted(metrics["metrics"].items()):
            lines.append(
                f"| {name} | {stats.get('count', 0)} | "
                f"{stats.get('mean', 0):.4f} | {stats.get('std', 0):.4f} | "
                f"{stats.get('min', 0):.4f} | {stats.get('max', 0):.4f} | "
                f"{stats.get('p50', 0):.4f} | {stats.get('p95', 0):.4f} |"
            )
        lines.append("")

    # Latency
    latency = report_data.get("latency", {})
    if latency and latency.get("overall"):
        lines.append("## Latency Analysis")
        lines.append("")
        overall = latency["overall"]
        lines.append(f"- Mean: {overall.get('mean_ms', 0):.1f}ms")
        lines.append(f"- P50: {overall.get('p50_ms', 0):.1f}ms")
        lines.append(f"- P95: {overall.get('p95_ms', 0):.1f}ms")
        lines.append(f"- P99: {overall.get('p99_ms', 0):.1f}ms")
        lines.append("")

    # Failures
    failures = report_data.get("failures", {})
    if failures and failures.get("total_failures", 0) > 0:
        lines.append("## Failure Analysis")
        lines.append("")
        lines.append(f"- Total Failures: {failures['total_failures']}")
        lines.append(f"- Failure Rate: {failures.get('failure_rate', 0):.1%}")
        lines.append("")
        top_errors = failures.get("top_errors", {})
        if top_errors:
            lines.append("### Top Errors")
            lines.append("")
            for error, count in list(top_errors.items())[:5]:
                lines.append(f"- `{error[:80]}`: {count} occurrences")
            lines.append("")

    # Comparison
    comparison = report_data.get("comparison")
    if comparison:
        lines.append("## Comparison")
        lines.append("")
        lines.append(f"- Base: {comparison.get('base_pipeline', 'N/A')}")
        lines.append(f"- Candidate: {comparison.get('candidate_pipeline', 'N/A')}")
        lines.append("")
        comp_metrics = comparison.get("metrics", {})
        if comp_metrics:
            lines.append("| Metric | Base | Candidate | Delta | Improved |")
            lines.append("|--------|------|-----------|-------|----------|")
            for k, v in sorted(comp_metrics.items()):
                icon = "✓" if v.get("improved") else "✗"
                lines.append(
                    f"| {k} | {v['base']:.4f} | {v['candidate']:.4f} | "
                    f"{v['delta']:+.4f} | {icon} |"
                )
            lines.append("")

    # Trend
    trend = report_data.get("trend")
    if trend:
        lines.append("## Trend Analysis")
        lines.append("")
        for metric_name, trend_data in trend.items():
            direction = trend_data.get("trend", "unknown")
            lines.append(
                f"- **{metric_name}**: {direction} "
                f"(slope={trend_data.get('slope', 0):.4f}, "
                f"R²={trend_data.get('r_squared', 0):.3f})"
            )
        lines.append("")

    # Footer
    lines.append("---")
    lines.append(f"*Generated by {report_data.get('author', 'MAES Eval System')} "
                 f"on {report_data.get('generated_at', 'N/A')}*")

    return "\n".join(lines)


def _to_html(report_data: Dict[str, Any]) -> str:
    """Convert report data to HTML format."""
    title = report_data.get("title", "Evaluation Report")
    summary = report_data.get("summary", {})

    html_parts = [
        "<!DOCTYPE html>",
        "<html lang='en'>",
        "<head>",
        "<meta charset='UTF-8'>",
        "<meta name='viewport' content='width=device-width, initial-scale=1.0'>",
        f"<title>{title}</title>",
        "<style>",
        _get_report_css(),
        "</style>",
        "</head>",
        "<body>",
        f"<div class='container'>",
        f"<h1>{title}</h1>",
        f"<p class='subtitle'>Generated on {report_data.get('generated_at', 'N/A')}</p>",
    ]

    # Summary
    if summary:
        html_parts.extend([
            "<div class='card'>",
            "<h2>Executive Summary</h2>",
            "<div class='grid'>",
            f"<div class='stat'><span class='label'>Status</span>"
            f"<span class='value status-{summary.get('status', 'unknown')}'>"
            f"{summary.get('status', 'N/A')}</span></div>",
            f"<div class='stat'><span class='label'>Pass Rate</span>"
            f"<span class='value'>{summary.get('overall_pass_rate', 0):.1%}</span></div>",
            f"<div class='stat'><span class='label'>Total Cases</span>"
            f"<span class='value'>{summary.get('total_cases', 0)}</span></div>",
            f"<div class='stat'><span class='label'>Duration</span>"
            f"<span class='value'>{summary.get('duration_seconds', 0):.2f}s</span></div>",
            "</div></div>",
        ])

        scores = summary.get("overall_scores", {})
        if scores:
            html_parts.append("<div class='card'><h2>Overall Scores</h2>")
            html_parts.append("<table><thead><tr><th>Metric</th><th>Score</th></tr></thead><tbody>")
            for k, v in sorted(scores.items()):
                html_parts.append(
                    f"<tr><td>{k}</td><td>{v:.4f}</td></tr>"
                )
            html_parts.append("</tbody></table></div>")

    # Benchmarks
    benchmarks = report_data.get("benchmarks", [])
    if benchmarks:
        html_parts.append("<div class='card'><h2>Benchmark Results</h2>")
        for bm in benchmarks:
            html_parts.extend([
                f"<h3>{bm.get('name', 'Unknown')}</h3>",
                f"<p>Cases: {bm.get('total_cases', 0)} | "
                f"Pass Rate: {bm.get('pass_rate', 0):.1%} | "
                f"Avg Latency: {bm.get('avg_latency_ms', 0):.1f}ms</p>",
            ])
            avg_scores = bm.get("avg_scores", {})
            if avg_scores:
                html_parts.append("<table><thead><tr><th>Metric</th><th>Score</th></tr></thead><tbody>")
                for mk, mv in sorted(avg_scores.items()):
                    html_parts.append(f"<tr><td>{mk}</td><td>{mv:.4f}</td></tr>")
                html_parts.append("</tbody></table>")
        html_parts.append("</div>")

    # Failures
    failures = report_data.get("failures", {})
    if failures and failures.get("total_failures", 0) > 0:
        html_parts.extend([
            "<div class='card'>",
            "<h2>Failure Analysis</h2>",
            f"<p>Total: {failures['total_failures']} | "
            f"Rate: {failures.get('failure_rate', 0):.1%}</p>",
        ])
        top_errors = failures.get("top_errors", {})
        if top_errors:
            html_parts.append("<table><thead><tr><th>Error</th><th>Count</th></tr></thead><tbody>")
            for error, count in list(top_errors.items())[:10]:
                html_parts.append(f"<tr><td><code>{error[:80]}</code></td><td>{count}</td></tr>")
            html_parts.append("</tbody></table>")
        html_parts.append("</div>")

    # Comparison
    comparison = report_data.get("comparison")
    if comparison:
        html_parts.extend([
            "<div class='card'>",
            "<h2>Comparison</h2>",
            f"<p>Base: {comparison.get('base_pipeline', 'N/A')} vs "
            f"Candidate: {comparison.get('candidate_pipeline', 'N/A')}</p>",
            "<table><thead><tr><th>Metric</th><th>Base</th><th>Candidate</th><th>Delta</th><th></th></tr></thead><tbody>",
        ])
        for k, v in sorted(comparison.get("metrics", {}).items()):
            icon = "&#10003;" if v.get("improved") else "&#10007;"
            html_parts.append(
                f"<tr><td>{k}</td><td>{v['base']:.4f}</td>"
                f"<td>{v['candidate']:.4f}</td>"
                f"<td>{v['delta']:+.4f}</td><td>{icon}</td></tr>"
            )
        html_parts.append("</tbody></table></div>")

    html_parts.extend([
        f"<p class='footer'>Generated by {report_data.get('author', 'MAES Eval System')}</p>",
        "</div>",
        "</body>",
        "</html>",
    ])

    return "\n".join(html_parts)


def _get_report_css() -> str:
    """Return CSS styles for HTML report."""
    return """
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
               background: #f5f5f5; color: #333; line-height: 1.6; }
        .container { max-width: 1000px; margin: 0 auto; padding: 20px; }
        h1 { font-size: 2em; margin-bottom: 5px; }
        h2 { font-size: 1.4em; margin: 15px 0 10px; border-bottom: 2px solid #e0e0e0; padding-bottom: 5px; }
        h3 { font-size: 1.1em; margin: 10px 0 5px; }
        .subtitle { color: #666; margin-bottom: 20px; }
        .card { background: white; border-radius: 8px; padding: 20px; margin-bottom: 20px;
                box-shadow: 0 1px 3px rgba(0,0,0,0.1); }
        .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 15px; }
        .stat { text-align: center; padding: 10px; }
        .label { display: block; color: #666; font-size: 0.85em; }
        .value { display: block; font-size: 1.8em; font-weight: bold; margin-top: 5px; }
        .status-completed { color: #2e7d32; }
        .status-failed { color: #c62828; }
        .status-running { color: #f57f17; }
        table { width: 100%; border-collapse: collapse; margin: 10px 0; }
        th, td { padding: 8px 12px; text-align: left; border-bottom: 1px solid #e0e0e0; }
        th { background: #f5f5f5; font-weight: 600; }
        tr:hover { background: #fafafa; }
        code { background: #f0f0f0; padding: 2px 6px; border-radius: 3px; font-size: 0.9em; }
        .footer { text-align: center; color: #999; margin-top: 30px; font-size: 0.85em; }
    """


# ── EvalReporter class ────────────────────────────────────────────────


class EvalReporter:
    """Generates evaluation reports in multiple formats.

    Supports JSON, Markdown, and HTML output with trend visualization,
    comparison analysis, and structured failure reporting.

    Usage:
        reporter = EvalReporter()
        report_path = reporter.generate(pipeline_result)
        reporter.generate_comparison(base_result, candidate_result)
    """

    def __init__(self, config: Optional[ReportConfig] = None) -> None:
        self.config = config or ReportConfig()
        self._report_history: List[Dict[str, Any]] = []
        logger.debug("EvalReporter initialized")

    def generate(
        self,
        result: Any,
        formats: Optional[List[str]] = None,
        comparison_with: Optional[Any] = None,
    ) -> Dict[str, str]:
        """Generate report files from pipeline result.

        Returns dict of {format: file_path}.
        """
        output_dir = Path(self.config.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base_name = f"{result.pipeline_name}_{timestamp}"

        # Build report data
        report_data = self._build_report_data(result, comparison_with)
        report_data["generated_at"] = datetime.now().isoformat()
        report_data["author"] = self.config.author

        output_paths: Dict[str, str] = {}
        fmts = formats or self.config.formats

        for fmt in fmts:
            if fmt == "json":
                path = output_dir / f"{base_name}.json"
                path.write_text(_to_json(report_data), encoding="utf-8")
                output_paths["json"] = str(path)
                logger.info("JSON report written to %s", path)

            elif fmt == "markdown":
                path = output_dir / f"{base_name}.md"
                path.write_text(_to_markdown(report_data), encoding="utf-8")
                output_paths["markdown"] = str(path)
                logger.info("Markdown report written to %s", path)

            elif fmt == "html":
                path = output_dir / f"{base_name}.html"
                path.write_text(_to_html(report_data), encoding="utf-8")
                output_paths["html"] = str(path)
                logger.info("HTML report written to %s", path)

        self._report_history.append({
            "timestamp": time.time(),
            "pipeline_name": result.pipeline_name,
            "formats": list(output_paths.keys()),
            "paths": output_paths,
        })

        return output_paths

    def _build_report_data(
        self,
        result: Any,
        comparison_with: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Build complete report data dictionary."""
        report: Dict[str, Any] = {
            "title": self.config.title,
            "summary": _generate_summary_section(result),
            "benchmarks": [
                _generate_benchmark_section(br)
                for br in result.benchmark_results
            ],
        }

        if self.config.include_raw_results and self.config.include_comparisons:
            report["metrics"] = _generate_metrics_section(result)
            report["latency"] = _generate_latency_section(result)
            report["failures"] = _generate_failure_section(result)

        if comparison_with and self.config.include_comparisons:
            report["comparison"] = _generate_comparison_section(
                comparison_with, result
            )

        if self.config.include_trend:
            report["trend"] = self._compute_trends(result)

        report.update(self.config.custom_sections)

        return report

    def _compute_trends(self, result: Any) -> Dict[str, Any]:
        """Compute trend data for each metric."""
        all_scores: Dict[str, List[float]] = defaultdict(list)
        for br in result.benchmark_results:
            for cr in br.case_results:
                for k, v in cr.scores.items():
                    all_scores[k].append(v)

        from src.eval.regression import _mean, _std_dev

        trends: Dict[str, Any] = {}
        for metric_name, values in all_scores.items():
            if len(values) < 3:
                continue

            n = len(values)
            x_mean = (n - 1) / 2.0
            y_mean = _mean(values)

            ss_xy = sum(
                (i - x_mean) * (v - y_mean) for i, v in enumerate(values)
            )
            ss_xx = sum((i - x_mean) ** 2 for i in range(n))

            slope = ss_xy / ss_xx if ss_xx > 0 else 0.0

            ss_res = sum(
                (v - (slope * i + (y_mean - slope * x_mean))) ** 2
                for i, v in enumerate(values)
            )
            ss_tot = sum((v - y_mean) ** 2 for v in values)
            r_squared = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 0.0

            if abs(slope) < 0.001:
                trend = "stable"
            elif slope > 0:
                trend = "improving"
            else:
                trend = "degrading"

            trends[metric_name] = {
                "trend": trend,
                "slope": round(slope, 6),
                "r_squared": round(r_squared, 4),
                "n_points": n,
                "spark": _spark_line(values),
            }

        return trends

    def generate_comparison(
        self,
        base_result: Any,
        candidate_result: Any,
        formats: Optional[List[str]] = None,
    ) -> Dict[str, str]:
        """Generate a comparison report between two pipeline results."""
        output_dir = Path(self.config.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base_name = f"comparison_{base_result.pipeline_name}_vs_{candidate_result.pipeline_name}_{timestamp}"

        comparison_data = _generate_comparison_section(base_result, candidate_result)
        comparison_data["generated_at"] = datetime.now().isoformat()

        report_data = {
            "title": f"Comparison: {base_result.pipeline_name} vs {candidate_result.pipeline_name}",
            "comparison": comparison_data,
            "base_summary": _generate_summary_section(base_result),
            "candidate_summary": _generate_summary_section(candidate_result),
            "generated_at": datetime.now().isoformat(),
            "author": self.config.author,
        }

        output_paths: Dict[str, str] = {}
        fmts = formats or self.config.formats

        for fmt in fmts:
            if fmt == "json":
                path = output_dir / f"{base_name}.json"
                path.write_text(_to_json(report_data), encoding="utf-8")
                output_paths["json"] = str(path)

            elif fmt == "markdown":
                path = output_dir / f"{base_name}.md"
                lines = [
                    f"# Comparison Report",
                    f"",
                    f"**Base**: {base_result.pipeline_name} | "
                    f"**Candidate**: {candidate_result.pipeline_name}",
                    f"",
                    f"Generated: {report_data['generated_at']}",
                    f"",
                    "---",
                    f"",
                ]

                comp = comparison_data.get("metrics", {})
                if comp:
                    lines.append("## Metrics Comparison")
                    lines.append("")
                    lines.append("| Metric | Base | Candidate | Delta | Status |")
                    lines.append("|--------|------|-----------|-------|--------|")
                    for k, v in sorted(comp.items()):
                        icon = "✓" if v.get("improved") else "✗"
                        lines.append(
                            f"| {k} | {v['base']:.4f} | {v['candidate']:.4f} | "
                            f"{v['delta']:+.4f} | {icon} |"
                        )
                    lines.append("")

                path.write_text("\n".join(lines), encoding="utf-8")
                output_paths["markdown"] = str(path)

            elif fmt == "html":
                path = output_dir / f"{base_name}.html"
                path.write_text(_to_html(report_data), encoding="utf-8")
                output_paths["html"] = str(path)

        return output_paths

    def generate_trend_report(
        self,
        historical_results: List[Any],
        metric_name: str,
        output_format: str = "markdown",
    ) -> str:
        """Generate a trend report from historical results."""
        values: List[float] = []
        timestamps: List[str] = []
        for r in historical_results:
            scores = r.compute_overall_scores()
            if metric_name in scores:
                values.append(scores[metric_name])
                timestamps.append(
                    datetime.fromtimestamp(r.start_time).isoformat()
                    if r.start_time else "N/A"
                )

        if not values:
            return f"No data found for metric '{metric_name}'"

        from src.eval.regression import _mean, _std_dev, _percentile

        sorted_vals = sorted(values)

        trend_lines = [
            f"# Trend Report: {metric_name}",
            "",
            f"**Data Points**: {len(values)}",
            f"**Mean**: {_mean(values):.4f}",
            f"**Std Dev**: {_std_dev(values):.4f}",
            f"**Min**: {min(values):.4f}",
            f"**Max**: {max(values):.4f}",
            f"**P50**: {_percentile(sorted_vals, 50):.4f}",
            f"**P95**: {_percentile(sorted_vals, 95):.4f}",
            "",
            "## Trend",
            "",
            f"```\n{_spark_line(values, width=40)}\n```",
            "",
            "## History",
            "",
            "| # | Timestamp | Value |",
            "|---|-----------|-------|",
        ]

        for i, (ts, v) in enumerate(zip(timestamps, values)):
            trend_lines.append(f"| {i+1} | {ts} | {v:.4f} |")

        return "\n".join(trend_lines)

    def get_report_history(self) -> List[Dict[str, Any]]:
        """Get history of generated reports."""
        return list(self._report_history)


# ── Standalone convenience functions ───────────────────────────────────


def generate_report(
    result: Any,
    output_dir: str = "./eval_reports",
    formats: Optional[List[str]] = None,
) -> Dict[str, str]:
    """Quick report generation with default config."""
    config = ReportConfig(output_dir=output_dir, formats=formats or ["json", "markdown"])
    reporter = EvalReporter(config)
    return reporter.generate(result)


def generate_comparison_report(
    base: Any,
    candidate: Any,
    output_dir: str = "./eval_reports",
) -> Dict[str, str]:
    """Quick comparison report generation."""
    config = ReportConfig(output_dir=output_dir)
    reporter = EvalReporter(config)
    return reporter.generate_comparison(base, candidate)


def format_summary(result: Any) -> str:
    """Format a one-line summary of pipeline results."""
    return (
        f"{result.pipeline_name}: "
        f"{result.overall_pass_rate:.1%} pass rate "
        f"({result.total_passed}/{result.total_cases}) "
        f"in {result.duration_seconds:.1f}s"
    )
