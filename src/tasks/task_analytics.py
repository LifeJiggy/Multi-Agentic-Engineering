"""Task analytics and performance reporting.

Provides :class:`TaskAnalytics` for tracking completion rates, duration
analysis, bottleneck detection, time-series metrics, and performance
reports across the task subsystem.
"""

from __future__ import annotations

import logging
import statistics
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from enum import Enum, auto
from typing import (
    Any,
    Dict,
    FrozenSet,
    List,
    Optional,
    Set,
    Tuple,
)

from .base import (
    Task,
    TaskPriority,
    TaskResult,
    TaskStatus,
)
from .history import TaskHistory
from .tracker import TaskTracker, SLAStatus

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums & constants
# ---------------------------------------------------------------------------


class MetricType(Enum):
    COUNTER = auto()
    GAUGE = auto()
    HISTOGRAM = auto()
    SUMMARY = auto()


class ReportFormat(Enum):
    JSON = "json"
    TEXT = "text"
    CSV = "csv"


class BottleneckType(Enum):
    DEPENDENCY = "dependency"
    RESOURCE = "resource"
    DURATION = "duration"
    RETRY = "retry"
    QUEUE = "queue"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class MetricPoint:
    """Single data point in a time-series metric."""

    timestamp: datetime
    value: float
    labels: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp.isoformat(),
            "value": self.value,
            "labels": self.labels,
        }


@dataclass
class MetricSeries:
    """Named time-series of metric points."""

    name: str
    metric_type: MetricType = MetricType.GAUGE
    points: List[MetricPoint] = field(default_factory=list)
    unit: str = ""

    def add_point(self, value: float, labels: Optional[Dict[str, str]] = None) -> None:
        self.points.append(MetricPoint(
            timestamp=datetime.now(timezone.utc),
            value=value,
            labels=labels or {},
        ))

    def latest(self) -> Optional[float]:
        return self.points[-1].value if self.points else None

    def mean(self) -> Optional[float]:
        if not self.points:
            return None
        return statistics.mean(p.value for p in self.points)

    def sum(self) -> float:
        return sum(p.value for p in self.points)

    def count(self) -> int:
        return len(self.points)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "metric_type": self.metric_type.name,
            "unit": self.unit,
            "point_count": len(self.points),
            "latest": self.latest(),
            "mean": self.mean(),
            "sum": self.sum(),
        }


@dataclass
class DurationStats:
    """Statistical summary of task durations."""

    count: int = 0
    mean_seconds: float = 0.0
    median_seconds: float = 0.0
    min_seconds: float = 0.0
    max_seconds: float = 0.0
    std_dev_seconds: float = 0.0
    p90_seconds: float = 0.0
    p95_seconds: float = 0.0
    p99_seconds: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "count": self.count,
            "mean_seconds": round(self.mean_seconds, 2),
            "median_seconds": round(self.median_seconds, 2),
            "min_seconds": round(self.min_seconds, 2),
            "max_seconds": round(self.max_seconds, 2),
            "std_dev_seconds": round(self.std_dev_seconds, 2),
            "p90_seconds": round(self.p90_seconds, 2),
            "p95_seconds": round(self.p95_seconds, 2),
            "p99_seconds": round(self.p99_seconds, 2),
        }


@dataclass
class Bottleneck:
    """Identified performance bottleneck."""

    bottleneck_type: BottleneckType
    description: str
    severity: float  # 0.0 (minor) to 1.0 (critical)
    affected_tasks: List[str] = field(default_factory=list)
    recommendation: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "bottleneck_type": self.bottleneck_type.value,
            "description": self.description,
            "severity": round(self.severity, 2),
            "affected_tasks": self.affected_tasks,
            "recommendation": self.recommendation,
        }


@dataclass
class CompletionRateReport:
    """Completion rate statistics for a set of tasks."""

    total_tasks: int = 0
    completed: int = 0
    failed: int = 0
    cancelled: int = 0
    in_progress: int = 0
    pending: int = 0
    completion_rate: float = 0.0
    failure_rate: float = 0.0
    by_priority: Dict[str, float] = field(default_factory=dict)
    by_assignee: Dict[str, float] = field(default_factory=dict)
    time_window: Optional[Tuple[datetime, datetime]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_tasks": self.total_tasks,
            "completed": self.completed,
            "failed": self.failed,
            "cancelled": self.cancelled,
            "in_progress": self.in_progress,
            "pending": self.pending,
            "completion_rate": round(self.completion_rate, 4),
            "failure_rate": round(self.failure_rate, 4),
            "by_priority": self.by_priority,
            "by_assignee": self.by_assignee,
        }


@dataclass
class PerformanceReport:
    """Comprehensive performance report."""

    generated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    total_tasks: int = 0
    completion_rate: float = 0.0
    avg_duration: Optional[DurationStats] = None
    duration_by_priority: Dict[str, DurationStats] = field(default_factory=dict)
    duration_by_assignee: Dict[str, DurationStats] = field(default_factory=dict)
    bottlenecks: List[Bottleneck] = field(default_factory=list)
    retry_stats: Dict[str, Any] = field(default_factory=dict)
    sla_stats: Dict[str, Any] = field(default_factory=dict)
    throughput: Dict[str, float] = field(default_factory=dict)
    top_slow_tasks: List[Dict[str, Any]] = field(default_factory=list)
    top_retry_tasks: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "generated_at": self.generated_at.isoformat(),
            "total_tasks": self.total_tasks,
            "completion_rate": round(self.completion_rate, 4),
            "avg_duration": self.avg_duration.to_dict() if self.avg_duration else None,
            "duration_by_priority": {
                k: v.to_dict() for k, v in self.duration_by_priority.items()
            },
            "duration_by_assignee": {
                k: v.to_dict() for k, v in self.duration_by_assignee.items()
            },
            "bottlenecks": [b.to_dict() for b in self.bottlenecks],
            "retry_stats": self.retry_stats,
            "sla_stats": self.sla_stats,
            "throughput": self.throughput,
            "top_slow_tasks": self.top_slow_tasks[:10],
            "top_retry_tasks": self.top_retry_tasks[:10],
        }


# ---------------------------------------------------------------------------
# TaskAnalytics
# ---------------------------------------------------------------------------


class TaskAnalytics:
    """Tracks and reports on task performance across the subsystem.

    Provides completion rate analysis, duration statistics, bottleneck
    detection, time-series metrics, and comprehensive performance reports.

    Example::

        analytics = TaskAnalytics(history=TaskHistory(), tracker=TaskTracker())
        analytics.record_task_completion(task, result)
        rate = analytics.completion_rate()
        report = analytics.performance_report(tasks)
    """

    def __init__(
        self,
        history: Optional[TaskHistory] = None,
        tracker: Optional[TaskTracker] = None,
    ) -> None:
        self._history = history or TaskHistory()
        self._tracker = tracker or TaskTracker()
        self._metrics: Dict[str, MetricSeries] = {}
        self._completion_times: List[Tuple[str, float, str, str]] = []
        self._retry_counts: Dict[str, int] = defaultdict(int)
        self._lock = threading.RLock()

    # -- Recording ---------------------------------------------------------

    def record_task_completion(
        self,
        task: Task,
        result: TaskResult,
    ) -> None:
        """Record completion metrics for a finished task."""
        if task.started_at and task.completed_at:
            duration = (task.completed_at - task.started_at).total_seconds()
        elif result.duration_seconds > 0:
            duration = result.duration_seconds
        else:
            duration = 0.0

        with self._lock:
            self._completion_times.append((
                task.task_id,
                duration,
                task.priority.name,
                task.assigned_to or "__unassigned__",
            ))
            self._retry_counts[task.task_id] = task.retry_count

        self._record_metric(
            "task_duration_seconds",
            duration,
            labels={
                "priority": task.priority.name,
                "assignee": task.assigned_to or "unassigned",
            },
        )
        self._record_metric(
            "task_completed",
            1.0,
            labels={"priority": task.priority.name},
        )

    def record_task_failure(
        self,
        task: Task,
        error: str,
    ) -> None:
        """Record failure metrics for a failed task."""
        self._record_metric(
            "task_failed",
            1.0,
            labels={
                "priority": task.priority.name,
                "error_type": error[:50],
            },
        )
        with self._lock:
            self._retry_counts[task.task_id] = task.retry_count

    def record_queue_wait(self, task_id: str, wait_seconds: float) -> None:
        """Record queue wait time for a task."""
        self._record_metric("queue_wait_seconds", wait_seconds)

    def record_concurrency(self, running_count: int) -> None:
        """Record current concurrency level."""
        self._record_metric("concurrent_tasks", float(running_count))

    # -- Completion rates --------------------------------------------------

    def completion_rate(
        self,
        tasks: Optional[List[Task]] = None,
        after: Optional[datetime] = None,
        before: Optional[datetime] = None,
    ) -> float:
        """Calculate the completion rate for the given task set."""
        if tasks is None:
            return 0.0
        filtered = self._filter_by_time(tasks, after, before)
        if not filtered:
            return 0.0
        completed = sum(1 for t in filtered if t.status == TaskStatus.COMPLETED)
        return completed / len(filtered)

    def completion_rate_report(
        self,
        tasks: Optional[List[Task]] = None,
        after: Optional[datetime] = None,
        before: Optional[datetime] = None,
    ) -> CompletionRateReport:
        """Detailed completion rate report."""
        if tasks is None:
            tasks = []
        filtered = self._filter_by_time(tasks, after, before)
        report = CompletionRateReport(
            total_tasks=len(filtered),
            time_window=(after, before) if after or before else None,
        )

        for task in filtered:
            if task.status == TaskStatus.COMPLETED:
                report.completed += 1
            elif task.status == TaskStatus.FAILED:
                report.failed += 1
            elif task.status == TaskStatus.CANCELLED:
                report.cancelled += 1
            elif task.status == TaskStatus.RUNNING:
                report.in_progress += 1
            elif task.status == TaskStatus.PENDING:
                report.pending += 1

        if report.total_tasks > 0:
            report.completion_rate = report.completed / report.total_tasks
            report.failure_rate = report.failed / report.total_tasks

        by_priority: Dict[str, List[Task]] = defaultdict(list)
        for task in filtered:
            by_priority[task.priority.name].append(task)
        for prio_name, prio_tasks in by_priority.items():
            completed = sum(1 for t in prio_tasks if t.status == TaskStatus.COMPLETED)
            report.by_priority[prio_name] = completed / len(prio_tasks) if prio_tasks else 0.0

        by_assignee: Dict[str, List[Task]] = defaultdict(list)
        for task in filtered:
            agent = task.assigned_to or "__unassigned__"
            by_assignee[agent].append(task)
        for agent, agent_tasks in by_assignee.items():
            completed = sum(1 for t in agent_tasks if t.status == TaskStatus.COMPLETED)
            report.by_assignee[agent] = completed / len(agent_tasks) if agent_tasks else 0.0

        return report

    # -- Duration analysis -------------------------------------------------

    def duration_stats(
        self,
        tasks: Optional[List[Task]] = None,
        status: Optional[TaskStatus] = None,
        priority: Optional[TaskPriority] = None,
        assignee: Optional[str] = None,
    ) -> DurationStats:
        """Compute duration statistics for completed tasks."""
        if tasks is None:
            tasks = []

        durations: List[float] = []
        for task in tasks:
            if status and task.status != status:
                continue
            if priority and task.priority != priority:
                continue
            if assignee and task.assigned_to != assignee:
                continue
            elapsed = task.elapsed_seconds()
            if elapsed is not None and elapsed > 0:
                durations.append(elapsed)

        if not durations:
            return DurationStats()

        durations.sort()
        n = len(durations)
        mean = statistics.mean(durations)
        var = statistics.variance(durations) if n > 1 else 0.0

        return DurationStats(
            count=n,
            mean_seconds=mean,
            median_seconds=statistics.median(durations),
            min_seconds=durations[0],
            max_seconds=durations[-1],
            std_dev_seconds=var**0.5,
            p90_seconds=durations[int(n * 0.9)] if n >= 10 else durations[-1],
            p95_seconds=durations[int(n * 0.95)] if n >= 20 else durations[-1],
            p99_seconds=durations[int(n * 0.99)] if n >= 100 else durations[-1],
        )

    def duration_by_priority(
        self, tasks: Optional[List[Task]] = None
    ) -> Dict[str, DurationStats]:
        """Duration stats grouped by priority."""
        if tasks is None:
            tasks = []
        result: Dict[str, DurationStats] = {}
        for prio in TaskPriority:
            stats = self.duration_stats(tasks=tasks, priority=prio)
            if stats.count > 0:
                result[prio.name] = stats
        return result

    def duration_by_assignee(
        self, tasks: Optional[List[Task]] = None
    ) -> Dict[str, DurationStats]:
        """Duration stats grouped by assignee."""
        if tasks is None:
            tasks = []
        assignees: Set[str] = set()
        for task in tasks:
            if task.assigned_to:
                assignees.add(task.assigned_to)
        result: Dict[str, DurationStats] = {}
        for agent in assignees:
            stats = self.duration_stats(tasks=tasks, assignee=agent)
            if stats.count > 0:
                result[agent] = stats
        return result

    # -- Bottleneck detection ----------------------------------------------

    def bottleneck_analysis(
        self,
        tasks: Optional[List[Task]] = None,
    ) -> List[Bottleneck]:
        """Identify performance bottlenecks in the task set."""
        if tasks is None:
            tasks = []

        bottlenecks: List[Bottleneck] = []

        retry_tasks = [t for t in tasks if t.retry_count > 0]
        if retry_tasks:
            high_retry = [t for t in retry_tasks if t.retry_count >= 2]
            severity = min(1.0, len(high_retry) / max(1, len(tasks)))
            bottlenecks.append(Bottleneck(
                bottleneck_type=BottleneckType.RETRY,
                description=(
                    f"{len(retry_tasks)} tasks required retries, "
                    f"{len(high_retry)} needed 2+"
                ),
                severity=severity,
                affected_tasks=[t.task_id for t in high_retry[:10]],
                recommendation="Review task definitions for unclear requirements or flaky dependencies",
            ))

        duration_stats = self.duration_stats(tasks, status=TaskStatus.COMPLETED)
        if duration_stats.count > 0:
            slow_threshold = duration_stats.mean_seconds * 2
            slow_tasks = []
            for task in tasks:
                elapsed = task.elapsed_seconds()
                if elapsed and elapsed > slow_threshold:
                    slow_tasks.append(task)
            if slow_tasks:
                severity = min(1.0, len(slow_tasks) / max(1, len(tasks)))
                bottlenecks.append(Bottleneck(
                    bottleneck_type=BottleneckType.DURATION,
                    description=(
                        f"{len(slow_tasks)} tasks took >2x average duration "
                        f"({slow_threshold:.0f}s threshold)"
                    ),
                    severity=severity,
                    affected_tasks=[t.task_id for t in slow_tasks[:10]],
                    recommendation="Consider splitting long tasks or increasing concurrency",
                ))

        blocked_tasks = [t for t in tasks if t.status == TaskStatus.BLOCKED]
        if blocked_tasks:
            dep_bottlenecks = self._find_dep_bottlenecks(blocked_tasks, tasks)
            bottlenecks.extend(dep_bottlenecks)

        return bottlenecks

    def _find_dep_bottlenecks(
        self,
        blocked_tasks: List[Task],
        all_tasks: List[Task],
    ) -> List[Bottleneck]:
        """Find tasks that are blocking many others."""
        blocking_count: Dict[str, int] = defaultdict(int)
        task_map = {t.task_id: t for t in all_tasks}
        for task in blocked_tasks:
            for dep_id in task.dependencies:
                dep_task = task_map.get(dep_id)
                if dep_task and dep_task.status != TaskStatus.COMPLETED:
                    blocking_count[dep_id] += 1

        bottlenecks: List[Bottleneck] = []
        for dep_id, count in sorted(
            blocking_count.items(), key=lambda x: -x[1]
        ):
            if count >= 3:
                dep_task = task_map.get(dep_id)
                name = dep_task.name if dep_task else dep_id
                bottlenecks.append(Bottleneck(
                    bottleneck_type=BottleneckType.DEPENDENCY,
                    description=(
                        f"Task '{name}' blocks {count} downstream tasks"
                    ),
                    severity=min(1.0, count / 10),
                    affected_tasks=[dep_id],
                    recommendation="Prioritize this task or split it into smaller pieces",
                ))
        return bottlenecks

    # -- Throughput --------------------------------------------------------

    def throughput_per_hour(
        self,
        tasks: Optional[List[Task]] = None,
        hours: int = 24,
    ) -> Dict[str, float]:
        """Calculate tasks completed per hour for the last N hours."""
        if tasks is None:
            tasks = []
        now = datetime.now(timezone.utc)
        start = now - timedelta(hours=hours)
        hourly: Dict[str, float] = defaultdict(float)

        for task in tasks:
            if task.status != TaskStatus.COMPLETED:
                continue
            if task.completed_at is None:
                continue
            if task.completed_at < start:
                continue
            hour_key = task.completed_at.strftime("%Y-%m-%d %H:00")
            hourly[hour_key] += 1.0

        return dict(hourly)

    # -- Time-series metrics -----------------------------------------------

    def get_metric(self, name: str) -> Optional[MetricSeries]:
        with self._lock:
            return self._metrics.get(name)

    def list_metrics(self) -> List[str]:
        with self._lock:
            return list(self._metrics.keys())

    def metric_summary(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            return {name: ms.to_dict() for name, ms in self._metrics.items()}

    def _record_metric(
        self,
        name: str,
        value: float,
        labels: Optional[Dict[str, str]] = None,
    ) -> None:
        with self._lock:
            if name not in self._metrics:
                self._metrics[name] = MetricSeries(name=name)
            self._metrics[name].add_point(value, labels)

    # -- Performance report ------------------------------------------------

    def performance_report(
        self,
        tasks: Optional[List[Task]] = None,
    ) -> PerformanceReport:
        """Generate a comprehensive performance report."""
        if tasks is None:
            tasks = []

        report = PerformanceReport(total_tasks=len(tasks))

        completed = [t for t in tasks if t.status == TaskStatus.COMPLETED]
        report.completion_rate = (
            len(completed) / len(tasks) if tasks else 0.0
        )

        report.avg_duration = self.duration_stats(tasks, status=TaskStatus.COMPLETED)
        report.duration_by_priority = self.duration_by_priority(tasks)
        report.duration_by_assignee = self.duration_by_assignee(tasks)
        report.bottlenecks = self.bottleneck_analysis(tasks)

        total_retries = sum(t.retry_count for t in tasks)
        tasks_with_retries = sum(1 for t in tasks if t.retry_count > 0)
        report.retry_stats = {
            "total_retries": total_retries,
            "tasks_with_retries": tasks_with_retries,
            "retry_rate": tasks_with_retries / len(tasks) if tasks else 0.0,
        }

        tasks_with_sla = [t for t in tasks if t.sla_deadline is not None]
        sla_met = 0
        sla_breached = 0
        for task in tasks_with_sla:
            sla_info = self._tracker.check_sla(task.task_id, task)
            if sla_info:
                if sla_info.status == SLAStatus.ON_TRACK:
                    sla_met += 1
                elif sla_info.status == SLAStatus.BREACHED:
                    sla_breached += 1
        report.sla_stats = {
            "tasks_with_sla": len(tasks_with_sla),
            "sla_met": sla_met,
            "sla_breached": sla_breached,
            "sla_compliance_rate": sla_met / len(tasks_with_sla) if tasks_with_sla else 0.0,
        }

        report.throughput = self.throughput_per_hour(tasks)

        slow = sorted(
            completed,
            key=lambda t: t.elapsed_seconds() or 0,
            reverse=True,
        )
        report.top_slow_tasks = [
            {
                "task_id": t.task_id,
                "name": t.name,
                "duration_seconds": t.elapsed_seconds(),
                "priority": t.priority.name,
            }
            for t in slow[:10]
        ]

        retried = sorted(
            [t for t in tasks if t.retry_count > 0],
            key=lambda t: t.retry_count,
            reverse=True,
        )
        report.top_retry_tasks = [
            {
                "task_id": t.task_id,
                "name": t.name,
                "retry_count": t.retry_count,
                "status": t.status.value,
            }
            for t in retried[:10]
        ]

        return report

    # -- Helpers -----------------------------------------------------------

    def _filter_by_time(
        self,
        tasks: List[Task],
        after: Optional[datetime],
        before: Optional[datetime],
    ) -> List[Task]:
        result = tasks
        if after:
            result = [t for t in result if t.created_at >= after]
        if before:
            result = [t for t in result if t.created_at <= before]
        return result

    def clear(self) -> None:
        """Reset all analytics state."""
        with self._lock:
            self._metrics.clear()
            self._completion_times.clear()
            self._retry_counts.clear()


__all__ = [
    "TaskAnalytics",
    "MetricType",
    "ReportFormat",
    "BottleneckType",
    "MetricPoint",
    "MetricSeries",
    "DurationStats",
    "Bottleneck",
    "CompletionRateReport",
    "PerformanceReport",
]
