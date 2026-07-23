"""Task history, audit trail, and replay capability.

Provides :class:`TaskHistory` which records every task lifecycle event,
supports querying by task, time range, event type, and actor, enforces
retention policies, exports to JSON/CSV, and can replay state changes.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import threading
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    Iterator,
    List,
    Optional,
    Protocol,
    Sequence,
    Set,
    Tuple,
)

from .base import (
    Task,
    TaskEvent,
    TaskEventType,
    TaskResult,
    TaskStatus,
    TaskPriority,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class HistoryExportFormat(Enum):
    JSON = "json"
    CSV = "csv"
    JSONL = "jsonl"


class RetentionAction(Enum):
    DELETE = "delete"
    ARCHIVE = "archive"
    NONE = "none"


# ---------------------------------------------------------------------------
# Audit entry
# ---------------------------------------------------------------------------


@dataclass
class AuditEntry:
    """Immutable record of a single task mutation for audit purposes."""

    entry_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    task_id: str = ""
    event_type: str = ""
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    old_state: Optional[Dict[str, Any]] = None
    new_state: Optional[Dict[str, Any]] = None
    actor: Optional[str] = None
    description: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entry_id": self.entry_id,
            "task_id": self.task_id,
            "event_type": self.event_type,
            "timestamp": self.timestamp.isoformat(),
            "old_state": self.old_state,
            "new_state": self.new_state,
            "actor": self.actor,
            "description": self.description,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AuditEntry":
        d = dict(data)
        d["timestamp"] = datetime.fromisoformat(d["timestamp"])
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in d.items() if k in known})


# ---------------------------------------------------------------------------
# Replay record
# ---------------------------------------------------------------------------


@dataclass
class ReplayRecord:
    """A step in a task's history that can be replayed."""

    step_index: int
    event: TaskEvent
    snapshot_before: Optional[Dict[str, Any]] = None
    snapshot_after: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_index": self.step_index,
            "event": self.event.to_dict(),
            "snapshot_before": self.snapshot_before,
            "snapshot_after": self.snapshot_after,
        }


# ---------------------------------------------------------------------------
# Retention policy
# ---------------------------------------------------------------------------


@dataclass
class RetentionPolicy:
    """Defines how long history records are kept."""

    max_age_days: int = 90
    max_events_per_task: int = 1000
    max_total_events: int = 100000
    action: RetentionAction = RetentionAction.DELETE
    exclude_event_types: Set[str] = field(default_factory=set)


# ---------------------------------------------------------------------------
# History listener
# ---------------------------------------------------------------------------


class HistoryListener(Protocol):
    def on_event_recorded(self, event: TaskEvent) -> None: ...
    def on_audit_recorded(self, entry: AuditEntry) -> None: ...
    def on_retention_applied(self, removed_count: int) -> None: ...


# ---------------------------------------------------------------------------
# TaskHistory
# ---------------------------------------------------------------------------


class TaskHistory:
    """Records all task lifecycle events and provides querying, export,
    retention, and replay capabilities.

    Example::

        history = TaskHistory()
        history.record_event(TaskEvent(
            task_id="t1", event_type=TaskEventType.CREATED, actor="user-1"
        ))
        history.record_audit("t1", "created", "Task created for login page")
        export = history.export(format=HistoryExportFormat.JSON)
    """

    def __init__(
        self,
        retention: Optional[RetentionPolicy] = None,
        max_events: int = 100000,
    ) -> None:
        self._events: List[TaskEvent] = []
        self._audits: List[AuditEntry] = []
        self._task_events: Dict[str, List[int]] = defaultdict(list)  # task_id -> indices
        self._task_audits: Dict[str, List[int]] = defaultdict(list)
        self._retention = retention or RetentionPolicy()
        self._max_events = max_events
        self._listeners: List[HistoryListener] = []
        self._lock = threading.RLock()
        self._recording = True

    # -- Configuration -----------------------------------------------------

    @property
    def recording(self) -> bool:
        return self._recording

    def pause_recording(self) -> None:
        self._recording = False

    def resume_recording(self) -> None:
        self._recording = True

    def set_retention(self, policy: RetentionPolicy) -> None:
        self._retention = policy

    def add_listener(self, listener: HistoryListener) -> None:
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def remove_listener(self, listener: HistoryListener) -> None:
        with self._lock:
            try:
                self._listeners.remove(listener)
            except ValueError:
                pass

    # -- Recording ---------------------------------------------------------

    def record_event(self, event: TaskEvent) -> None:
        """Record a task lifecycle event."""
        if not self._recording:
            return
        with self._lock:
            idx = len(self._events)
            self._events.append(event)
            self._task_events[event.task_id].append(idx)
            if len(self._events) > self._max_events:
                self._prune_oldest()
            self._notify_event(event)

    def record_audit(
        self,
        task_id: str,
        event_type: str,
        description: str = "",
        actor: Optional[str] = None,
        old_state: Optional[Dict[str, Any]] = None,
        new_state: Optional[Dict[str, Any]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> AuditEntry:
        """Record an audit entry."""
        entry = AuditEntry(
            task_id=task_id,
            event_type=event_type,
            old_state=old_state,
            new_state=new_state,
            actor=actor,
            description=description,
            metadata=metadata or {},
        )
        with self._lock:
            idx = len(self._audits)
            self._audits.append(entry)
            self._task_audits[task_id].append(idx)
            self._notify_audit(entry)
        return entry

    def record_task_state_change(
        self,
        task: Task,
        old_status: TaskStatus,
        new_status: TaskStatus,
        actor: Optional[str] = None,
    ) -> None:
        """Convenience: record both a lifecycle event and an audit entry."""
        event = TaskEvent(
            task_id=task.task_id,
            event_type=TaskEventType.PROGRESS_UPDATED,
            old_value=old_status.value,
            new_value=new_status.value,
            actor=actor,
        )
        self.record_event(event)
        self.record_audit(
            task.task_id,
            f"status:{old_status.value}->{new_status.value}",
            f"Task status changed from {old_status.value} to {new_status.value}",
            actor=actor,
            old_state={"status": old_status.value},
            new_state={"status": new_status.value},
        )

    def record_task_completed(
        self, task: Task, result: TaskResult, actor: Optional[str] = None
    ) -> None:
        event = TaskEvent(
            task_id=task.task_id,
            event_type=TaskEventType.COMPLETED,
            new_value="completed",
            actor=actor,
        )
        self.record_event(event)
        self.record_audit(
            task.task_id,
            "completed",
            f"Task completed: success={result.success}",
            actor=actor,
            new_state=result.to_dict(),
        )

    def record_task_failed(
        self, task: Task, error: str, actor: Optional[str] = None
    ) -> None:
        event = TaskEvent(
            task_id=task.task_id,
            event_type=TaskEventType.FAILED,
            new_value=error,
            actor=actor,
        )
        self.record_event(event)
        self.record_audit(
            task.task_id,
            "failed",
            f"Task failed: {error}",
            actor=actor,
            new_state={"error": error},
        )

    # -- Queries -----------------------------------------------------------

    def get_events(
        self,
        task_id: Optional[str] = None,
        event_type: Optional[TaskEventType] = None,
        actor: Optional[str] = None,
        after: Optional[datetime] = None,
        before: Optional[datetime] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[TaskEvent]:
        """Query lifecycle events with filters."""
        with self._lock:
            if task_id:
                indices = self._task_events.get(task_id, [])
                events = [self._events[i] for i in indices if i < len(self._events)]
            else:
                events = list(self._events)
        return self._filter_events(events, event_type, actor, after, before, limit, offset)

    def get_audits(
        self,
        task_id: Optional[str] = None,
        event_type: Optional[str] = None,
        actor: Optional[str] = None,
        after: Optional[datetime] = None,
        before: Optional[datetime] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[AuditEntry]:
        """Query audit entries with filters."""
        with self._lock:
            if task_id:
                indices = self._task_audits.get(task_id, [])
                entries = [self._audits[i] for i in indices if i < len(self._audits)]
            else:
                entries = list(self._audits)
        result: List[AuditEntry] = []
        count = 0
        skipped = 0
        for entry in entries:
            if event_type and entry.event_type != event_type:
                continue
            if actor and entry.actor != actor:
                continue
            if after and entry.timestamp < after:
                continue
            if before and entry.timestamp > before:
                continue
            if skipped < offset:
                skipped += 1
                continue
            result.append(entry)
            count += 1
            if count >= limit:
                break
        return result

    def get_task_timeline(self, task_id: str) -> List[Dict[str, Any]]:
        """Return a unified timeline of events + audits for a task."""
        events = self.get_events(task_id=task_id, limit=10000)
        audits = self.get_audits(task_id=task_id, limit=10000)
        combined: List[Dict[str, Any]] = []
        for e in events:
            combined.append({
                "type": "event",
                "timestamp": e.timestamp.isoformat(),
                "event_type": e.event_type.value,
                "actor": e.actor,
                "old_value": e.old_value,
                "new_value": e.new_value,
            })
        for a in audits:
            combined.append({
                "type": "audit",
                "timestamp": a.timestamp.isoformat(),
                "event_type": a.event_type,
                "actor": a.actor,
                "description": a.description,
            })
        combined.sort(key=lambda x: x["timestamp"])
        return combined

    def event_count(self, task_id: Optional[str] = None) -> int:
        with self._lock:
            if task_id:
                return len(self._task_events.get(task_id, []))
            return len(self._events)

    def audit_count(self, task_id: Optional[str] = None) -> int:
        with self._lock:
            if task_id:
                return len(self._task_audits.get(task_id, []))
            return len(self._audits)

    def task_ids(self) -> FrozenSet[str]:
        with self._lock:
            return frozenset(self._task_events.keys())

    def actor_summary(self) -> Dict[str, int]:
        """Count of events per actor."""
        with self._lock:
            summary: Dict[str, int] = defaultdict(int)
            for event in self._events:
                actor = event.actor or "__system__"
                summary[actor] += 1
            return dict(summary)

    # -- Replay -----------------------------------------------------------

    def build_replay(self, task_id: str) -> List[ReplayRecord]:
        """Build an ordered list of :class:`ReplayRecord` for a task.

        Each record contains the event and before/after state snapshots so
        an external system can replay the task's history.
        """
        events = self.get_events(task_id=task_id, limit=10000)
        records: List[ReplayRecord] = []
        for idx, event in enumerate(events):
            snapshot_before: Optional[Dict[str, Any]] = None
            snapshot_after: Optional[Dict[str, Any]] = None
            if event.old_value:
                snapshot_before = {"status": event.old_value}
            if event.new_value:
                snapshot_after = {"status": event.new_value}
            records.append(ReplayRecord(
                step_index=idx,
                event=event,
                snapshot_before=snapshot_before,
                snapshot_after=snapshot_after,
            ))
        return records

    def replay(
        self,
        task_id: str,
        callback: Callable[[ReplayRecord], None],
    ) -> int:
        """Replay all events for a task, invoking *callback* for each step.

        Returns the number of steps replayed.
        """
        records = self.build_replay(task_id)
        for record in records:
            try:
                callback(record)
            except Exception as exc:
                logger.error(
                    "Replay callback failed at step %d for task %s: %s",
                    record.step_index, task_id, exc,
                )
                break
        return len(records)

    # -- Export ------------------------------------------------------------

    def export(
        self,
        format: HistoryExportFormat = HistoryExportFormat.JSON,
        task_id: Optional[str] = None,
        after: Optional[datetime] = None,
        before: Optional[datetime] = None,
    ) -> str:
        """Export events to a string in the requested format."""
        events = self.get_events(task_id=task_id, after=after, before=before, limit=100000)
        if format == HistoryExportFormat.JSON:
            return json.dumps(
                [e.to_dict() for e in events],
                indent=2, default=str,
            )
        elif format == HistoryExportFormat.JSONL:
            lines = [json.dumps(e.to_dict(), default=str) for e in events]
            return "\n".join(lines)
        elif format == HistoryExportFormat.CSV:
            output = io.StringIO()
            if not events:
                return ""
            fieldnames = list(events[0].to_dict().keys())
            writer = csv.DictWriter(output, fieldnames=fieldnames)
            writer.writeheader()
            for event in events:
                writer.writerow(event.to_dict())
            return output.getvalue()
        raise ValueError(f"Unsupported format: {format}")

    def export_audits(
        self,
        format: HistoryExportFormat = HistoryExportFormat.JSON,
        task_id: Optional[str] = None,
    ) -> str:
        """Export audit entries to a string."""
        audits = self.get_audits(task_id=task_id, limit=100000)
        if format == HistoryExportFormat.JSON:
            return json.dumps([a.to_dict() for a in audits], indent=2, default=str)
        elif format == HistoryExportFormat.JSONL:
            return "\n".join(json.dumps(a.to_dict(), default=str) for a in audits)
        elif format == HistoryExportFormat.CSV:
            output = io.StringIO()
            if not audits:
                return ""
            fieldnames = list(audits[0].to_dict().keys())
            writer = csv.DictWriter(output, fieldnames=fieldnames)
            writer.writeheader()
            for entry in audits:
                writer.writerow(entry.to_dict())
            return output.getvalue()
        raise ValueError(f"Unsupported format: {format}")

    def export_full(self, format: HistoryExportFormat = HistoryExportFormat.JSON) -> str:
        """Export both events and audits combined."""
        with self._lock:
            events = list(self._events)
            audits = list(self._audits)
        combined = {
            "events": [e.to_dict() for e in events],
            "audits": [a.to_dict() for a in audits],
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "event_count": len(events),
            "audit_count": len(audits),
        }
        return json.dumps(combined, indent=2, default=str)

    def import_events(self, data: str, format: HistoryExportFormat = HistoryExportFormat.JSON) -> int:
        """Import events from a string.  Returns count imported."""
        count = 0
        if format == HistoryExportFormat.JSON:
            records = json.loads(data)
            for rec in records:
                event = TaskEvent.from_dict(rec)
                self.record_event(event)
                count += 1
        elif format == HistoryExportFormat.JSONL:
            for line in data.strip().splitlines():
                if line.strip():
                    event = TaskEvent.from_dict(json.loads(line))
                    self.record_event(event)
                    count += 1
        return count

    # -- Retention ---------------------------------------------------------

    def apply_retention(self) -> int:
        """Enforce the retention policy.  Returns count of removed events."""
        if not self._recording:
            return 0
        removed = 0
        now = datetime.now(timezone.utc)
        with self._lock:
            cutoff = now - timedelta(days=self._retention.max_age_days)
            new_events: List[TaskEvent] = []
            new_task_events: Dict[str, List[int]] = defaultdict(list)
            for event in self._events:
                if event.timestamp < cutoff:
                    removed += 1
                    continue
                if event.event_type.value in self._retention.exclude_event_types:
                    removed += 1
                    continue
                new_idx = len(new_events)
                new_events.append(event)
                new_task_events[event.task_id].append(new_idx)
            self._events = new_events
            self._task_events = new_task_events
            if len(self._events) > self._retention.max_total_events:
                excess = len(self._events) - self._retention.max_total_events
                self._events = self._events[excess:]
                self._rebuild_indices()
                removed += excess
        if removed > 0:
            logger.info("Retention policy removed %d events", removed)
            self._notify_retention(removed)
        return removed

    def _prune_oldest(self) -> None:
        """Remove oldest events when over max_events."""
        excess = len(self._events) - self._max_events
        if excess > 0:
            self._events = self._events[excess:]
            self._rebuild_indices()

    def _rebuild_indices(self) -> None:
        self._task_events.clear()
        for idx, event in enumerate(self._events):
            self._task_events[event.task_id].append(idx)

    # -- Filtering helper --------------------------------------------------

    def _filter_events(
        self,
        events: List[TaskEvent],
        event_type: Optional[TaskEventType],
        actor: Optional[str],
        after: Optional[datetime],
        before: Optional[datetime],
        limit: int,
        offset: int,
    ) -> List[TaskEvent]:
        result: List[TaskEvent] = []
        skipped = 0
        for event in events:
            if event_type and event.event_type != event_type:
                continue
            if actor and event.actor != actor:
                continue
            if after and event.timestamp < after:
                continue
            if before and event.timestamp > before:
                continue
            if skipped < offset:
                skipped += 1
                continue
            result.append(event)
            if len(result) >= limit:
                break
        return result

    # -- Notifications -----------------------------------------------------

    def _notify_event(self, event: TaskEvent) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener.on_event_recorded(event)
            except Exception as exc:
                logger.warning("History listener error: %s", exc)

    def _notify_audit(self, entry: AuditEntry) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener.on_audit_recorded(entry)
            except Exception as exc:
                logger.warning("Audit listener error: %s", exc)

    def _notify_retention(self, removed_count: int) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener.on_retention_applied(removed_count)
            except Exception as exc:
                logger.warning("Retention listener error: %s", exc)

    # -- Snapshot ----------------------------------------------------------

    def snapshot(self) -> Dict[str, Any]:
        """Serialise full history state for persistence."""
        with self._lock:
            return {
                "event_count": len(self._events),
                "audit_count": len(self._audits),
                "task_count": len(self._task_events),
                "recording": self._recording,
                "retention": {
                    "max_age_days": self._retention.max_age_days,
                    "max_events_per_task": self._retention.max_events_per_task,
                    "max_total_events": self._retention.max_total_events,
                    "action": self._retention.action.value,
                },
            }

    def clear(self) -> Tuple[int, int]:
        """Remove all history.  Returns (events_removed, audits_removed)."""
        with self._lock:
            e_count = len(self._events)
            a_count = len(self._audits)
            self._events.clear()
            self._audits.clear()
            self._task_events.clear()
            self._task_audits.clear()
        return e_count, a_count


# ---------------------------------------------------------------------------
# Listener implementations
# ---------------------------------------------------------------------------


class LoggingHistoryListener:
    """Logs history events at appropriate levels."""

    def on_event_recorded(self, event: TaskEvent) -> None:
        logger.info(
            "[History] Task %s: %s (actor=%s)",
            event.task_id, event.event_type.value, event.actor,
        )

    def on_audit_recorded(self, entry: AuditEntry) -> None:
        logger.info(
            "[Audit] Task %s: %s - %s",
            entry.task_id, entry.event_type, entry.description,
        )

    def on_retention_applied(self, removed_count: int) -> None:
        logger.info("[Retention] Removed %d old events", removed_count)


class CallbackHistoryListener:
    """Convenience listener with plain callables."""

    def __init__(
        self,
        on_event: Optional[Callable[[TaskEvent], None]] = None,
        on_audit: Optional[Callable[[AuditEntry], None]] = None,
        on_retention: Optional[Callable[[int], None]] = None,
    ) -> None:
        self._on_event = on_event
        self._on_audit = on_audit
        self._on_retention = on_retention

    def on_event_recorded(self, event: TaskEvent) -> None:
        if self._on_event:
            self._on_event(event)

    def on_audit_recorded(self, entry: AuditEntry) -> None:
        if self._on_audit:
            self._on_audit(entry)

    def on_retention_applied(self, removed_count: int) -> None:
        if self._on_retention:
            self._on_retention(removed_count)


__all__ = [
    "TaskHistory",
    "AuditEntry",
    "ReplayRecord",
    "RetentionPolicy",
    "RetentionAction",
    "HistoryExportFormat",
    "HistoryListener",
    "LoggingHistoryListener",
    "CallbackHistoryListener",
]
