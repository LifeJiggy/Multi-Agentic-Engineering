"""
Automated Evaluation - Continuous evaluation with CI integration.

Provides AutomatedEval for continuous evaluation, CI integration,
regression alerts, and performance tracking.
"""

import hashlib
import json
import logging
import os
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

logger = logging.getLogger(__name__)


@dataclass
class EvalTrigger:
    """Configuration for when to trigger evaluation."""
    on_commit: bool = True
    on_merge: bool = True
    on_schedule: bool = False
    schedule_interval: str = "0 */6 * * *"
    on_file_change: List[str] = field(default_factory=list)
    on_pr: bool = True
    min_changes: int = 1


@dataclass
class RegressionAlert:
    """Alert raised when a regression is detected."""
    alert_id: str
    benchmark_id: str
    timestamp: float
    severity: str
    metric: str
    expected: float
    actual: float
    change: float
    version: str
    message: str
    acknowledged: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PerformanceRecord:
    """Record of evaluation performance metrics."""
    benchmark_id: str
    version: str
    timestamp: float
    total_tasks: int
    completed_tasks: int
    failed_tasks: int
    total_duration: float
    avg_latency: float
    p50_latency: float
    p95_latency: float
    p99_latency: float
    tokens_per_second: float
    cost: float
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class EvalSchedule:
    """Schedule configuration for automated evaluation."""
    schedule_id: str
    benchmark_ids: List[str]
    cron_expression: str
    enabled: bool = True
    last_run: Optional[float] = None
    next_run: Optional[float] = None
    version: str = "latest"
    notify_on_complete: bool = True
    notify_on_regression: bool = True


@dataclass
class EvalRunResult:
    """Result of a single automated evaluation run."""
    run_id: str
    schedule_id: str
    benchmark_results: Dict[str, Any]
    start_time: float
    end_time: float
    success: bool
    errors: List[str] = field(default_factory=list)
    alerts: List[RegressionAlert] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


class AlertManager:
    """Manages regression alerts and notifications."""

    def __init__(
        self,
        output_dir: str = "./eval_alerts",
        cooldown_minutes: int = 30,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.cooldown_minutes = cooldown_minutes
        self._alerts: List[RegressionAlert] = []
        self._acknowledged: Dict[str, bool] = {}
        self._last_alert_time: Dict[str, float] = {}

        logger.info("AlertManager initialized: output_dir=%s", self.output_dir)

    def raise_alert(self, alert: RegressionAlert) -> bool:
        """Raise a regression alert if not in cooldown."""
        cooldown_key = f"{alert.benchmark_id}:{alert.metric}"
        last_time = self._last_alert_time.get(cooldown_key, 0.0)
        elapsed = time.time() - last_time

        if elapsed < self.cooldown_minutes * 60:
            logger.debug(
                "Alert suppressed (cooldown): %s, elapsed=%.0fs",
                cooldown_key,
                elapsed,
            )
            return False

        self._alerts.append(alert)
        self._last_alert_time[cooldown_key] = time.time()

        self._persist_alert(alert)
        self._send_notifications(alert)

        logger.warning(
            "Regression alert: benchmark=%s metric=%s change=%.4f severity=%s",
            alert.benchmark_id,
            alert.metric,
            alert.change,
            alert.severity,
        )
        return True

    def _persist_alert(self, alert: RegressionAlert) -> None:
        """Persist alert to disk."""
        alert_file = self.output_dir / f"{alert.alert_id}.json"
        data = {
            "alert_id": alert.alert_id,
            "benchmark_id": alert.benchmark_id,
            "timestamp": alert.timestamp,
            "severity": alert.severity,
            "metric": alert.metric,
            "expected": alert.expected,
            "actual": alert.actual,
            "change": alert.change,
            "version": alert.version,
            "message": alert.message,
            "metadata": alert.metadata,
        }
        alert_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _send_notifications(self, alert: RegressionAlert) -> None:
        """Send notifications for an alert."""
        notification = (
            f"[{alert.severity.upper()}] Regression detected in {alert.benchmark_id}: "
            f"{alert.metric} changed from {alert.expected:.4f} to {alert.actual:.4f} "
            f"({alert.change:+.4f})"
        )
        logger.info("Notification: %s", notification)

    def acknowledge_alert(self, alert_id: str, note: str = "") -> bool:
        """Acknowledge an alert."""
        for alert in self._alerts:
            if alert.alert_id == alert_id:
                alert.acknowledged = True
                self._acknowledged[alert_id] = True
                logger.info("Alert acknowledged: %s, note=%s", alert_id, note)
                return True
        return False

    def get_active_alerts(self) -> List[RegressionAlert]:
        """Get all unacknowledged alerts."""
        return [a for a in self._alerts if not a.acknowledged]

    def get_alert_history(
        self, benchmark_id: Optional[str] = None, limit: int = 100
    ) -> List[RegressionAlert]:
        """Get alert history."""
        alerts = self._alerts
        if benchmark_id:
            alerts = [a for a in alerts if a.benchmark_id == benchmark_id]
        return sorted(alerts, key=lambda a: a.timestamp, reverse=True)[:limit]

    def load_persisted_alerts(self) -> None:
        """Load alerts from disk."""
        for alert_file in self.output_dir.glob("*.json"):
            try:
                data = json.loads(alert_file.read_text(encoding="utf-8"))
                alert = RegressionAlert(
                    alert_id=data["alert_id"],
                    benchmark_id=data["benchmark_id"],
                    timestamp=data["timestamp"],
                    severity=data["severity"],
                    metric=data["metric"],
                    expected=data["expected"],
                    actual=data["actual"],
                    change=data["change"],
                    version=data["version"],
                    message=data["message"],
                    acknowledged=data.get("acknowledged", False),
                    metadata=data.get("metadata", {}),
                )
                self._alerts.append(alert)
            except (KeyError, json.JSONDecodeError) as e:
                logger.warning("Failed to load alert from %s: %s", alert_file, e)


class PerformanceTracker:
    """Tracks evaluation performance metrics over time."""

    def __init__(self, output_dir: str = "./eval_performance") -> None:
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._records: Dict[str, List[PerformanceRecord]] = defaultdict(list)

        logger.info("PerformanceTracker initialized: output_dir=%s", self.output_dir)

    def record(
        self,
        benchmark_id: str,
        version: str,
        task_latencies: List[float],
        total_tokens: int,
        total_duration: float,
        total_tasks: int,
        failed_tasks: int = 0,
        cost: float = 0.0,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> PerformanceRecord:
        """Record performance metrics for an evaluation run."""
        completed = total_tasks - failed_tasks
        avg_latency = sum(task_latencies) / len(task_latencies) if task_latencies else 0.0

        sorted_latencies = sorted(task_latencies) if task_latencies else []
        n = len(sorted_latencies)
        p50 = sorted_latencies[int(n * 0.5)] if n > 0 else 0.0
        p95 = sorted_latencies[int(n * 0.95)] if n > 0 else 0.0
        p99 = sorted_latencies[int(n * 0.99)] if n > 0 else 0.0

        tps = total_tokens / total_duration if total_duration > 0 else 0.0

        record = PerformanceRecord(
            benchmark_id=benchmark_id,
            version=version,
            timestamp=time.time(),
            total_tasks=total_tasks,
            completed_tasks=completed,
            failed_tasks=failed_tasks,
            total_duration=total_duration,
            avg_latency=avg_latency,
            p50_latency=p50,
            p95_latency=p95,
            p99_latency=p99,
            tokens_per_second=tps,
            cost=cost,
            metadata=metadata or {},
        )

        self._records[benchmark_id].append(record)
        self._persist_record(record)

        logger.info(
            "Performance recorded: benchmark=%s tasks=%d avg_latency=%.3fs tps=%.1f",
            benchmark_id,
            completed,
            avg_latency,
            tps,
        )
        return record

    def _persist_record(self, record: PerformanceRecord) -> None:
        """Persist a performance record to disk."""
        record_file = self.output_dir / f"{record.benchmark_id}_perf.jsonl"
        data = {
            "benchmark_id": record.benchmark_id,
            "version": record.version,
            "timestamp": record.timestamp,
            "total_tasks": record.total_tasks,
            "completed_tasks": record.completed_tasks,
            "failed_tasks": record.failed_tasks,
            "total_duration": record.total_duration,
            "avg_latency": record.avg_latency,
            "p50_latency": record.p50_latency,
            "p95_latency": record.p95_latency,
            "p99_latency": record.p99_latency,
            "tokens_per_second": record.tokens_per_second,
            "cost": record.cost,
        }
        with open(record_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(data) + "\n")

    def get_history(
        self, benchmark_id: str, limit: int = 100
    ) -> List[PerformanceRecord]:
        """Get performance history for a benchmark."""
        records = self._records.get(benchmark_id, [])
        return sorted(records, key=lambda r: r.timestamp, reverse=True)[:limit]

    def get_summary(self, benchmark_id: str) -> Dict[str, Any]:
        """Get performance summary for a benchmark."""
        records = self.get_history(benchmark_id, limit=100)
        if not records:
            return {}

        latencies = [r.avg_latency for r in records]
        throughputs = [r.tokens_per_second for r in records]
        durations = [r.total_duration for r in records]

        return {
            "benchmark_id": benchmark_id,
            "total_runs": len(records),
            "avg_latency": sum(latencies) / len(latencies),
            "avg_throughput": sum(throughputs) / len(throughputs),
            "avg_duration": sum(durations) / len(durations),
            "total_tasks": sum(r.completed_tasks for r in records),
            "total_cost": sum(r.cost for r in records),
        }


class CIIntegration:
    """Integration with CI/CD pipelines."""

    def __init__(self, config: Optional[Dict[str, Any]] = None) -> None:
        self.config = config or {}
        self._hooks: Dict[str, Callable] = {}
        self._ci_results: List[Dict[str, Any]] = []

        logger.info("CIIntegration initialized")

    def register_hook(self, event: str, callback: Callable) -> None:
        """Register a callback for a CI event."""
        self._hooks[event] = callback
        logger.debug("Hook registered for event: %s", event)

    def trigger_eval(
        self,
        benchmark_ids: List[str],
        version: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Trigger evaluation from CI pipeline."""
        run_id = hashlib.md5(
            f"{time.time()}:{','.join(benchmark_ids)}".encode()
        ).hexdigest()[:12]

        result = {
            "run_id": run_id,
            "benchmark_ids": benchmark_ids,
            "version": version,
            "triggered_at": datetime.now().isoformat(),
            "context": context or {},
            "status": "triggered",
        }

        self._ci_results.append(result)

        if "trigger" in self._hooks:
            self._hooks["trigger"](result)

        logger.info("CI eval triggered: run_id=%s benchmarks=%s", run_id, benchmark_ids)
        return result

    def complete_eval(
        self,
        run_id: str,
        success: bool,
        results: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Mark a CI evaluation as complete."""
        for result in self._ci_results:
            if result["run_id"] == run_id:
                result["status"] = "completed" if success else "failed"
                result["completed_at"] = datetime.now().isoformat()
                result["results"] = results or {}
                break

        if "complete" in self._hooks:
            self._hooks["complete"](result)

        logger.info("CI eval completed: run_id=%s success=%s", run_id, success)

    def generate_status_check(
        self, run_id: str, results: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Generate CI status check results."""
        passed = results.get("passed", True)
        score = results.get("mean_score", 0.0)
        threshold = results.get("threshold", 0.7)

        return {
            "state": "success" if (passed and score >= threshold) else "failure",
            "description": f"Eval score: {score:.4f} (threshold: {threshold})",
            "target_url": results.get("dashboard_url", ""),
            "context": f"eval/{run_id}",
        }

    def get_results(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Get CI evaluation results."""
        return self._ci_results[-limit:]


class AutomatedEval:
    """
    Automated evaluation system with CI integration and regression detection.

    Manages continuous evaluation, triggers, alerts, and performance tracking.
    """

    def __init__(
        self,
        eval_pipeline: Any,
        output_dir: str = "./eval_automated",
        alert_cooldown_minutes: int = 30,
    ) -> None:
        self.eval_pipeline = eval_pipeline
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self.alert_manager = AlertManager(
            output_dir=str(self.output_dir / "alerts"),
            cooldown_minutes=alert_cooldown_minutes,
        )
        self.performance_tracker = PerformanceTracker(
            output_dir=str(self.output_dir / "performance")
        )
        self.ci_integration = CIIntegration()

        self._schedules: Dict[str, EvalSchedule] = {}
        self._run_history: List[EvalRunResult] = []
        self._baseline_cache: Dict[str, Dict[str, float]] = {}

        self._setup_default_hooks()

        logger.info(
            "AutomatedEval initialized: output_dir=%s", self.output_dir
        )

    def _setup_default_hooks(self) -> None:
        """Set up default CI hooks."""
        self.ci_integration.register_hook("trigger", self._on_ci_trigger)
        self.ci_integration.register_hook("complete", self._on_ci_complete)

    def _on_ci_trigger(self, data: Dict[str, Any]) -> None:
        """Handler for CI trigger event."""
        logger.info("CI trigger received: %s", data.get("run_id"))

    def _on_ci_complete(self, data: Dict[str, Any]) -> None:
        """Handler for CI complete event."""
        logger.info("CI complete received: %s", data.get("run_id"))

    def add_schedule(self, schedule: EvalSchedule) -> None:
        """Add an evaluation schedule."""
        self._schedules[schedule.schedule_id] = schedule
        logger.info(
            "Schedule added: id=%s cron=%s benchmarks=%s",
            schedule.schedule_id,
            schedule.cron_expression,
            schedule.benchmark_ids,
        )

    def remove_schedule(self, schedule_id: str) -> bool:
        """Remove an evaluation schedule."""
        if schedule_id in self._schedules:
            del self._schedules[schedule_id]
            logger.info("Schedule removed: %s", schedule_id)
            return True
        return False

    def get_schedules(self) -> List[EvalSchedule]:
        """Get all evaluation schedules."""
        return list(self._schedules.values())

    def run_evaluation(
        self,
        benchmark_ids: List[str],
        version: str = "latest",
        trigger_source: str = "manual",
    ) -> EvalRunResult:
        """Run an evaluation for specified benchmarks."""
        run_id = hashlib.md5(
            f"{time.time()}:{','.join(benchmark_ids)}".encode()
        ).hexdigest()[:12]

        start_time = time.time()
        benchmark_results: Dict[str, Any] = {}
        errors: List[str] = []
        alerts: List[RegressionAlert] = []

        logger.info(
            "Evaluation started: run_id=%s benchmarks=%s version=%s",
            run_id,
            benchmark_ids,
            version,
        )

        for benchmark_id in benchmark_ids:
            try:
                result = self._run_single_benchmark(benchmark_id, version)
                benchmark_results[benchmark_id] = result

                regression_alerts = self._check_regression(
                    benchmark_id, version, result
                )
                alerts.extend(regression_alerts)

            except Exception as e:
                error_msg = f"Benchmark {benchmark_id} failed: {str(e)}"
                errors.append(error_msg)
                logger.error(error_msg)

        end_time = time.time()
        success = len(errors) == 0

        run_result = EvalRunResult(
            run_id=run_id,
            schedule_id="",
            benchmark_results=benchmark_results,
            start_time=start_time,
            end_time=end_time,
            success=success,
            errors=errors,
            alerts=alerts,
            metadata={"trigger_source": trigger_source, "version": version},
        )

        self._run_history.append(run_result)
        self._persist_run_result(run_result)

        logger.info(
            "Evaluation completed: run_id=%s success=%s duration=%.1fs alerts=%d",
            run_id,
            success,
            end_time - start_time,
            len(alerts),
        )

        return run_result

    def _run_single_benchmark(
        self, benchmark_id: str, version: str
    ) -> Dict[str, Any]:
        """Run a single benchmark evaluation."""
        task_latencies: List[float] = []
        total_tokens = 0
        total_tasks = 0
        failed_tasks = 0

        try:
            eval_result = self.eval_pipeline.run(benchmark_id, version)
            total_tasks = len(eval_result.scored_results)

            for scored_result in eval_result.scored_results:
                task_latencies.append(scored_result.task_result.latency)
                token_usage = scored_result.task_result.token_usage
                total_tokens += token_usage.total_tokens
                if not scored_result.task_result.success:
                    failed_tasks += 1

            self.performance_tracker.record(
                benchmark_id=benchmark_id,
                version=version,
                task_latencies=task_latencies,
                total_tokens=total_tokens,
                total_duration=eval_result.duration,
                total_tasks=total_tasks,
                failed_tasks=failed_tasks,
            )

            return {
                "mean_score": eval_result.mean_score(),
                "std_dev": eval_result.std_dev(),
                "pass_rate": eval_result.pass_rate(),
                "total_tasks": total_tasks,
                "failed_tasks": failed_tasks,
                "metric_scores": eval_result.summary.metric_means,
            }

        except Exception as e:
            logger.error("Benchmark execution failed: %s", str(e))
            raise

    def _check_regression(
        self,
        benchmark_id: str,
        version: str,
        result: Dict[str, Any],
    ) -> List[RegressionAlert]:
        """Check for regressions against baseline."""
        alerts: List[RegressionAlert] = []

        if benchmark_id not in self._baseline_cache:
            self._baseline_cache[benchmark_id] = result.get("metric_scores", {})
            return alerts

        baseline = self._baseline_cache[benchmark_id]
        current = result.get("metric_scores", {})

        for metric, current_score in current.items():
            baseline_score = baseline.get(metric, current_score)
            change = current_score - baseline_score

            if change < -0.05:
                severity = "critical" if change < -0.15 else "major" if change < -0.10 else "minor"

                alert = RegressionAlert(
                    alert_id=hashlib.md5(
                        f"{benchmark_id}:{metric}:{time.time()}".encode()
                    ).hexdigest()[:12],
                    benchmark_id=benchmark_id,
                    timestamp=time.time(),
                    severity=severity,
                    metric=metric,
                    expected=baseline_score,
                    actual=current_score,
                    change=change,
                    version=version,
                    message=(
                        f"Regression in {benchmark_id}: {metric} dropped from "
                        f"{baseline_score:.4f} to {current_score:.4f} ({change:+.4f})"
                    ),
                )

                if self.alert_manager.raise_alert(alert):
                    alerts.append(alert)

        self._baseline_cache[benchmark_id] = current
        return alerts

    def _persist_run_result(self, result: EvalRunResult) -> None:
        """Persist run result to disk."""
        result_file = self.output_dir / "run_history.jsonl"
        data = {
            "run_id": result.run_id,
            "schedule_id": result.schedule_id,
            "start_time": result.start_time,
            "end_time": result.end_time,
            "success": result.success,
            "errors": result.errors,
            "alerts_count": len(result.alerts),
            "benchmark_count": len(result.benchmark_results),
            "metadata": result.metadata,
        }
        with open(result_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(data) + "\n")

    def get_run_history(self, limit: int = 50) -> List[EvalRunResult]:
        """Get evaluation run history."""
        return sorted(
            self._run_history, key=lambda r: r.start_time, reverse=True
        )[:limit]

    def get_baseline(self, benchmark_id: str) -> Dict[str, float]:
        """Get the current baseline for a benchmark."""
        return self._baseline_cache.get(benchmark_id, {})

    def set_baseline(
        self, benchmark_id: str, scores: Dict[str, float]
    ) -> None:
        """Manually set the baseline for a benchmark."""
        self._baseline_cache[benchmark_id] = scores
        logger.info("Baseline set for %s: %s", benchmark_id, scores)

    def get_status(self) -> Dict[str, Any]:
        """Get overall automated eval status."""
        return {
            "total_runs": len(self._run_history),
            "successful_runs": sum(1 for r in self._run_history if r.success),
            "active_schedules": sum(1 for s in self._schedules.values() if s.enabled),
            "active_alerts": len(self.alert_manager.get_active_alerts()),
            "baselines": list(self._baseline_cache.keys()),
        }

    def export_report(self, path: Optional[str] = None) -> str:
        """Export automated eval report."""
        report = {
            "generated_at": datetime.now().isoformat(),
            "status": self.get_status(),
            "recent_runs": [
                {
                    "run_id": r.run_id,
                    "success": r.success,
                    "duration": r.end_time - r.start_time,
                    "benchmarks": len(r.benchmark_results),
                    "alerts": len(r.alerts),
                }
                for r in self.get_run_history(limit=20)
            ],
            "active_alerts": [
                {
                    "alert_id": a.alert_id,
                    "benchmark": a.benchmark_id,
                    "severity": a.severity,
                    "metric": a.metric,
                    "change": a.change,
                }
                for a in self.alert_manager.get_active_alerts()
            ],
        }

        report_json = json.dumps(report, indent=2, default=str)
        export_path = Path(path) if path else self.output_dir / "eval_report.json"
        export_path.write_text(report_json, encoding="utf-8")
        logger.info("Report exported to %s", export_path)
        return report_json
