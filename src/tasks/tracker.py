"""Progress tracking and SLA monitoring for the task subsystem.

Provides :class:`TaskTracker` which attaches to a :class:`TaskManager` and
records progress percentages, milestones, time estimates vs actuals,
SLA compliance, and produces human-readable progress reports.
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
    Callable,
    Dict,
    List,
    Optional,
    Protocol,
    Sequence,
    Set,
    Tuple,
)

from .base import (
    Task,
    TaskEventType,
    TaskPriority,
    TaskResult,
    TaskStatus,
    TaskSummary,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums & constants
# ---------------------------------------------------------------------------


class SLAStatus(Enum):
    """SLA compliance classification."""

    ON_TRACK = "on_track"
    AT_RISK = "at_risk"
    BREACHED = "breached"
    UNKNOWN = "unknown"


class MilestoneStatus(Enum):
    PENDING = "pending"
    REACHED = "reached"
    SKIPPED = "skipped"
    FAILED = "failed"


# SLA thresholds as fraction of remaining time
SLA_AT_RISK_THRESHOLD = 0.2   # < 20 % time left -> at risk
SLA_BREACHED_THRESHOLD = 0.0  # 0 % time left -> breached

# Progress snapshot maximum retention
MAX_PROGRESS_HISTORY = 1000


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class ProgressSnapshot:
    """Point-in-time progress reading for a task."""

    task_id: str
    percentage: float
    timestamp: datetime
    message: str = ""
    elapsed_seconds: float = 0.0
    estimated_remaining_seconds: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "percentage": self.percentage,
            "timestamp": self.timestamp.isoformat(),
            "message": self.message,
            "elapsed_seconds": self.elapsed_seconds,
            "estimated_remaining_seconds": self.estimated_remaining_seconds,
        }


@dataclass
class Milestone:
    """A named checkpoint within a task's execution."""

    name: str
    task_id: str
    target_percentage: float
    status: MilestoneStatus = MilestoneStatus.PENDING
    reached_at: Optional[datetime] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "task_id": self.task_id,
            "target_percentage": self.target_percentage,
            "status": self.status.value,
            "reached_at": self.reached_at.isoformat() if self.reached_at else None,
            "metadata": self.metadata,
        }


@dataclass
class TimeEstimate:
    """Estimated vs actual time for a task."""

    task_id: str
    estimated_seconds: float
    actual_seconds: Optional[float] = None
    variance_pct: Optional[float] = None  # (actual - est) / est * 100

    def compute_variance(self) -> Optional[float]:
        if self.actual_seconds is not None and self.estimated_seconds > 0:
            self.variance_pct = (
                (self.actual_seconds - self.estimated_seconds)
                / self.estimated_seconds
                * 100
            )
            return self.variance_pct
        return None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "estimated_seconds": self.estimated_seconds,
            "actual_seconds": self.actual_seconds,
            "variance_pct": self.variance_pct,
        }


@dataclass
class SLAInfo:
    """SLA status for a single task."""

    task_id: str
    deadline: datetime
    status: SLAStatus
    remaining_seconds: float
    estimated_remaining_seconds: Optional[float] = None
    buffer_seconds: Optional[float] = None  # remaining - estimated

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "deadline": self.deadline.isoformat(),
            "status": self.status.value,
            "remaining_seconds": self.remaining_seconds,
            "estimated_remaining_seconds": self.estimated_remaining_seconds,
            "buffer_seconds": self.buffer_seconds,
        }


@dataclass
class ProgressReport:
    """Aggregate progress report for a set of tasks."""

    total_tasks: int = 0
    completed: int = 0
    in_progress: int = 0
    pending: int = 0
    failed: int = 0
    cancelled: int = 0
    overall_pct: float = 0.0
    tasks_on_track: int = 0
    tasks_at_risk: int = 0
    tasks_breached: int = 0
    avg_time_variance_pct: Optional[float] = None
    generated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    task_details: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_tasks": self.total_tasks,
            "completed": self.completed,
            "in_progress": self.in_progress,
            "pending": self.pending,
            "failed": self.failed,
            "cancelled": self.cancelled,
            "overall_pct": round(self.overall_pct, 2),
            "tasks_on_track": self.tasks_on_track,
            "tasks_at_risk": self.tasks_at_risk,
            "tasks_breached": self.tasks_breached,
            "avg_time_variance_pct": self.avg_time_variance_pct,
            "generated_at": self.generated_at.isoformat(),
            "task_details": self.task_details,
        }


# ---------------------------------------------------------------------------
# Callback protocol
# ---------------------------------------------------------------------------


class ProgressListener(Protocol):
    """Receiver of progress updates."""

    def on_progress_updated(
        self, task_id: str, snapshot: ProgressSnapshot
    ) -> None: ...

    def on_milestone_reached(self, milestone: Milestone) -> None: ...

    def on_sla_warning(self, task_id: str, info: SLAInfo) -> None: ...

    def on_sla_breach(self, task_id: str, info: SLAInfo) -> None: ...


# ---------------------------------------------------------------------------
# TaskTracker
# ---------------------------------------------------------------------------


class TaskTracker:
    """Attach to a task manager to track progress, time, SLAs and milestones.

    Example::

        tracker = TaskTracker()
        tracker.set_estimate("task-1", 120.0)
        tracker.update_progress("task-1", 0.3, "Phase 1 done")
        tracker.add_milestone("task-1", "phase-2", 0.7)
        tracker.update_progress("task-1", 0.75)
        # milestone "phase-2" is auto-reached
        report = tracker.progress_report()
    """

    def __init__(self) -> None:
        self._progress: Dict[str, List[ProgressSnapshot]] = defaultdict(list)
        self._milestones: Dict[str, List[Milestone]] = defaultdict(list)
        self._estimates: Dict[str, TimeEstimate] = {}
        self._listeners: List[ProgressListener] = []
        self._lock = threading.Lock()

    # -- Listener ----------------------------------------------------------

    def add_listener(self, listener: ProgressListener) -> None:
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def remove_listener(self, listener: ProgressListener) -> None:
        with self._lock:
            try:
                self._listeners.remove(listener)
            except ValueError:
                pass

    # -- Progress updates --------------------------------------------------

    def update_progress(
        self,
        task_id: str,
        percentage: float,
        message: str = "",
        estimated_remaining_seconds: Optional[float] = None,
    ) -> ProgressSnapshot:
        """Record a new progress percentage for a task (0.0 – 1.0)."""
        pct = max(0.0, min(1.0, percentage))
        elapsed = self._elapsed_since_start(task_id)
        snapshot = ProgressSnapshot(
            task_id=task_id,
            percentage=pct,
            timestamp=datetime.now(timezone.utc),
            message=message,
            elapsed_seconds=elapsed,
            estimated_remaining_seconds=estimated_remaining_seconds,
        )
        with self._lock:
            history = self._progress[task_id]
            history.append(snapshot)
            if len(history) > MAX_PROGRESS_HISTORY:
                self._progress[task_id] = history[-MAX_PROGRESS_HISTORY:]
            self._check_milestones(task_id, pct)
        self._notify_progress(task_id, snapshot)
        logger.debug("Progress %s: %.1f%% %s", task_id, pct * 100, message)
        return snapshot

    def get_progress(self, task_id: str) -> Optional[ProgressSnapshot]:
        with self._lock:
            history = self._progress.get(task_id, [])
            return history[-1] if history else None

    def get_progress_history(self, task_id: str) -> List[ProgressSnapshot]:
        with self._lock:
            return list(self._progress.get(task_id, []))

    def get_latest_percentage(self, task_id: str) -> float:
        snap = self.get_progress(task_id)
        return snap.percentage if snap else 0.0

    # -- Time estimates ----------------------------------------------------

    def set_estimate(self, task_id: str, estimated_seconds: float) -> TimeEstimate:
        with self._lock:
            existing = self._estimates.get(task_id)
            if existing:
                existing.estimated_seconds = estimated_seconds
                return existing
            est = TimeEstimate(task_id=task_id, estimated_seconds=estimated_seconds)
            self._estimates[task_id] = est
            return est

    def record_actual_time(self, task_id: str, actual_seconds: float) -> TimeEstimate:
        with self._lock:
            est = self._estimates.get(task_id)
            if est is None:
                est = TimeEstimate(task_id=task_id, estimated_seconds=actual_seconds)
                self._estimates[task_id] = est
            est.actual_seconds = actual_seconds
            est.compute_variance()
            return est

    def get_estimate(self, task_id: str) -> Optional[TimeEstimate]:
        with self._lock:
            return self._estimates.get(task_id)

    def all_estimates(self) -> List[TimeEstimate]:
        with self._lock:
            return list(self._estimates.values())

    def average_variance_pct(self) -> Optional[float]:
        """Mean time-estimation variance across all completed tasks."""
        with self._lock:
            variances = [
                e.variance_pct
                for e in self._estimates.values()
                if e.variance_pct is not None
            ]
        if not variances:
            return None
        return statistics.mean(variances)

    # -- Milestones --------------------------------------------------------

    def add_milestone(
        self,
        task_id: str,
        name: str,
        target_percentage: float,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Milestone:
        """Register a milestone at a given progress percentage."""
        milestone = Milestone(
            name=name,
            task_id=task_id,
            target_percentage=max(0.0, min(1.0, target_percentage)),
            metadata=metadata or {},
        )
        with self._lock:
            self._milestones[task_id].append(milestone)
        return milestone

    def get_milestones(self, task_id: str) -> List[Milestone]:
        with self._lock:
            return list(self._milestones.get(task_id, []))

    def get_reached_milestones(self, task_id: str) -> List[Milestone]:
        return [m for m in self.get_milestones(task_id) if m.status == MilestoneStatus.REACHED]

    def get_pending_milestones(self, task_id: str) -> List[Milestone]:
        return [m for m in self.get_milestones(task_id) if m.status == MilestoneStatus.PENDING]

    def _check_milestones(self, task_id: str, current_pct: float) -> None:
        for milestone in self._milestones.get(task_id, []):
            if milestone.status != MilestoneStatus.PENDING:
                continue
            if current_pct >= milestone.target_percentage:
                milestone.status = MilestoneStatus.REACHED
                milestone.reached_at = datetime.now(timezone.utc)
                logger.info(
                    "Milestone '%s' reached for task %s at %.1f%%",
                    milestone.name, task_id, current_pct * 100,
                )
                self._notify_milestone(milestone)

    # -- SLA tracking ------------------------------------------------------

    def check_sla(self, task_id: str, task: Task) -> Optional[SLAInfo]:
        """Evaluate SLA status for a task with a deadline."""
        if task.sla_deadline is None:
            return None
        now = datetime.now(timezone.utc)
        remaining = (task.sla_deadline - now).total_seconds()
        est = self.get_progress(task_id)
        est_remaining: Optional[float] = None
        if est and est.estimated_remaining_seconds is not None:
            est_remaining = est.estimated_remaining_seconds
        buffer = (remaining - est_remaining) if est_remaining is not None else None
        if remaining <= 0:
            status = SLAStatus.BREACHED
        elif est_remaining is not None and est_remaining > remaining * (1 + SLA_AT_RISK_THRESHOLD):
            status = SLAStatus.BREACHED
        elif est_remaining is not None and est_remaining > remaining * (1 - SLA_AT_RISK_THRESHOLD):
            status = SLAStatus.AT_RISK
        else:
            status = SLAStatus.ON_TRACK
        info = SLAInfo(
            task_id=task_id,
            deadline=task.sla_deadline,
            status=status,
            remaining_seconds=max(0.0, remaining),
            estimated_remaining_seconds=est_remaining,
            buffer_seconds=buffer,
        )
        if status == SLAStatus.BREACHED:
            self._notify_sla_breach(task_id, info)
        elif status == SLAStatus.AT_RISK:
            self._notify_sla_warning(task_id, info)
        return info

    def check_sla_batch(self, tasks: List[Task]) -> List[SLAInfo]:
        results: List[SLAInfo] = []
        for task in tasks:
            info = self.check_sla(task.task_id, task)
            if info is not None:
                results.append(info)
        return results

    # -- Progress report ---------------------------------------------------

    def progress_report(
        self,
        tasks: Optional[List[Task]] = None,
    ) -> ProgressReport:
        """Generate an aggregate progress report."""
        task_list = tasks or []
        report = ProgressReport()
        report.total_tasks = len(task_list)
        pct_list: List[float] = []
        variances: List[float] = []

        for task in task_list:
            pct = self.get_latest_percentage(task.task_id)
            pct_list.append(pct)

            snap = self.get_progress(task.task_id)
            detail: Dict[str, Any] = {
                "task_id": task.task_id,
                "name": task.name,
                "status": task.status.value,
                "priority": task.priority.name,
                "progress_pct": round(pct * 100, 1),
                "assigned_to": task.assigned_to,
            }
            est = self.get_estimate(task.task_id)
            if est:
                detail["estimated_seconds"] = est.estimated_seconds
                detail["actual_seconds"] = est.actual_seconds
                detail["variance_pct"] = est.variance_pct
                if est.variance_pct is not None:
                    variances.append(est.variance_pct)
            sla_info = self.check_sla(task.task_id, task)
            if sla_info:
                detail["sla_status"] = sla_info.status.value
                detail["sla_remaining_seconds"] = sla_info.remaining_seconds
            report.task_details.append(detail)

            if task.status == TaskStatus.COMPLETED:
                report.completed += 1
            elif task.status == TaskStatus.RUNNING:
                report.in_progress += 1
            elif task.status == TaskStatus.PENDING:
                report.pending += 1
            elif task.status == TaskStatus.FAILED:
                report.failed += 1
            elif task.status == TaskStatus.CANCELLED:
                report.cancelled += 1

            if sla_info:
                if sla_info.status == SLAStatus.ON_TRACK:
                    report.tasks_on_track += 1
                elif sla_info.status == SLAStatus.AT_RISK:
                    report.tasks_at_risk += 1
                elif sla_info.status == SLAStatus.BREACHED:
                    report.tasks_breached += 1

        if pct_list:
            report.overall_pct = statistics.mean(pct_list) * 100
        if variances:
            report.avg_time_variance_pct = round(statistics.mean(variances), 1)
        return report

    # -- Helpers -----------------------------------------------------------

    def _elapsed_since_start(self, task_id: str) -> float:
        """Compute elapsed seconds from first progress update."""
        with self._lock:
            history = self._progress.get(task_id, [])
        if not history:
            return 0.0
        first = history[0].timestamp
        now = datetime.now(timezone.utc)
        return max(0.0, (now - first).total_seconds())

    def estimate_completion_time(
        self, task_id: str, current_pct: Optional[float] = None
    ) -> Optional[datetime]:
        """Predict when a task will finish based on current progress rate."""
        if current_pct is None:
            current_pct = self.get_latest_percentage(task_id)
        if current_pct <= 0.0:
            return None
        elapsed = self._elapsed_since_start(task_id)
        if elapsed <= 0:
            return None
        rate = current_pct / elapsed  # progress per second
        remaining = (1.0 - current_pct) / rate
        return datetime.now(timezone.utc) + timedelta(seconds=remaining)

    # -- Notifications -----------------------------------------------------

    def _notify_progress(self, task_id: str, snapshot: ProgressSnapshot) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener.on_progress_updated(task_id, snapshot)
            except Exception as exc:
                logger.warning("Progress listener error: %s", exc)

    def _notify_milestone(self, milestone: Milestone) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener.on_milestone_reached(milestone)
            except Exception as exc:
                logger.warning("Milestone listener error: %s", exc)

    def _notify_sla_warning(self, task_id: str, info: SLAInfo) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener.on_sla_warning(task_id, info)
            except Exception as exc:
                logger.warning("SLA warning listener error: %s", exc)

    def _notify_sla_breach(self, task_id: str, info: SLAInfo) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener.on_sla_breach(task_id, info)
            except Exception as exc:
                logger.warning("SLA breach listener error: %s", exc)

    # -- Persistence helpers -----------------------------------------------

    def snapshot(self) -> Dict[str, Any]:
        """Serialise tracker state for persistence / debugging."""
        with self._lock:
            progress_data: Dict[str, List[Dict[str, Any]]] = {}
            for tid, snaps in self._progress.items():
                progress_data[tid] = [s.to_dict() for s in snaps]
            milestone_data: Dict[str, List[Dict[str, Any]]] = {}
            for tid, milestones in self._milestones.items():
                milestone_data[tid] = [m.to_dict() for m in milestones]
            estimate_data = {
                tid: e.to_dict() for tid, e in self._estimates.items()
            }
        return {
            "progress": progress_data,
            "milestones": milestone_data,
            "estimates": estimate_data,
        }

    def clear(self) -> None:
        """Reset all tracked data."""
        with self._lock:
            self._progress.clear()
            self._milestones.clear()
            self._estimates.clear()


# ---------------------------------------------------------------------------
# Listener implementations
# ---------------------------------------------------------------------------


class LoggingProgressListener:
    """Logs progress events at INFO / WARNING level."""

    def on_progress_updated(
        self, task_id: str, snapshot: ProgressSnapshot
    ) -> None:
        logger.info(
            "[Progress] %s: %.1f%% %s", task_id,
            snapshot.percentage * 100, snapshot.message,
        )

    def on_milestone_reached(self, milestone: Milestone) -> None:
        logger.info(
            "[Milestone] Task %s reached '%s' at %.1f%%",
            milestone.task_id, milestone.name,
            milestone.target_percentage * 100,
        )

    def on_sla_warning(self, task_id: str, info: SLAInfo) -> None:
        logger.warning(
            "[SLA Warning] Task %s: %.0fs remaining (deadline %s)",
            task_id, info.remaining_seconds, info.deadline.isoformat(),
        )

    def on_sla_breach(self, task_id: str, info: SLAInfo) -> None:
        logger.error(
            "[SLA BREACH] Task %s: deadline %s exceeded",
            task_id, info.deadline.isoformat(),
        )


class CallbackProgressListener:
    """Convenience listener that delegates to plain callables."""

    def __init__(
        self,
        on_progress: Optional[Callable[[str, ProgressSnapshot], None]] = None,
        on_milestone: Optional[Callable[[Milestone], None]] = None,
        on_sla_warning: Optional[Callable[[str, SLAInfo], None]] = None,
        on_sla_breach: Optional[Callable[[str, SLAInfo], None]] = None,
    ) -> None:
        self._on_progress = on_progress
        self._on_milestone = on_milestone
        self._on_sla_warning = on_sla_warning
        self._on_sla_breach = on_sla_breach

    def on_progress_updated(
        self, task_id: str, snapshot: ProgressSnapshot
    ) -> None:
        if self._on_progress:
            self._on_progress(task_id, snapshot)

    def on_milestone_reached(self, milestone: Milestone) -> None:
        if self._on_milestone:
            self._on_milestone(milestone)

    def on_sla_warning(self, task_id: str, info: SLAInfo) -> None:
        if self._on_sla_warning:
            self._on_sla_warning(task_id, info)

    def on_sla_breach(self, task_id: str, info: SLAInfo) -> None:
        if self._on_sla_breach:
            self._on_sla_breach(task_id, info)


__all__ = [
    "TaskTracker",
    "ProgressSnapshot",
    "Milestone",
    "MilestoneStatus",
    "TimeEstimate",
    "SLAInfo",
    "SLAStatus",
    "ProgressReport",
    "ProgressListener",
    "LoggingProgressListener",
    "CallbackProgressListener",
]
