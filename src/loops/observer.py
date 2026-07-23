"""Loop event observer for the Multi-Agent Engineering System.

Provides LoopObserver for real-time event streaming, performance metrics
collection, step timeline tracking, and debug mode with detailed tracing.
Supports both synchronous and async event handlers with filtering.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import (
    Any,
    Awaitable,
    Callable,
    Dict,
    List,
    Optional,
    Set,
    Tuple,
    Union,
)

logger = logging.getLogger(__name__)


class EventType(Enum):
    """Types of events the observer tracks."""
    LOOP_START = "loop_start"
    LOOP_END = "loop_end"
    STEP_START = "step_start"
    STEP_END = "step_end"
    STEP_ERROR = "step_error"
    CHECKPOINT = "checkpoint"
    STATE_CHANGE = "state_change"
    POLICY_TRIGGER = "policy_trigger"
    BUDGET_ALERT = "budget_alert"
    CUSTOM = "custom"


class EventSeverity(Enum):
    """Severity levels for events."""
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


@dataclass
class LoopEvent:
    """A single event emitted by a loop."""
    event_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    event_type: EventType = EventType.CUSTOM
    severity: EventSeverity = EventSeverity.INFO
    loop_id: str = ""
    iteration: int = 0
    timestamp: datetime = field(default_factory=datetime.utcnow)
    source: str = ""
    message: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    duration_ms: Optional[float] = None
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        result = {
            "event_id": self.event_id,
            "event_type": self.event_type.value,
            "severity": self.severity.value,
            "loop_id": self.loop_id,
            "iteration": self.iteration,
            "timestamp": self.timestamp.isoformat(),
            "source": self.source,
            "message": self.message,
            "data": self.data,
        }
        if self.duration_ms is not None:
            result["duration_ms"] = self.duration_ms
        if self.error:
            result["error"] = self.error
        return result

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), default=str)


@dataclass
class StepTimelineEntry:
    """Entry in the step timeline."""
    iteration: int
    start_time: datetime
    end_time: Optional[datetime] = None
    duration_ms: Optional[float] = None
    status: str = "running"
    error: Optional[str] = None
    token_usage: Optional[Dict[str, int]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_complete(self) -> bool:
        return self.end_time is not None

    def complete(self, status: str = "completed", error: Optional[str] = None) -> None:
        self.end_time = datetime.utcnow()
        self.duration_ms = (self.end_time - self.start_time).total_seconds() * 1000
        self.status = status
        self.error = error

    def to_dict(self) -> Dict[str, Any]:
        return {
            "iteration": self.iteration,
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat() if self.end_time else None,
            "duration_ms": self.duration_ms,
            "status": self.status,
            "error": self.error,
            "token_usage": self.token_usage,
            "metadata": self.metadata,
        }


@dataclass
class PerformanceMetrics:
    """Aggregated performance metrics."""
    total_steps: int = 0
    completed_steps: int = 0
    failed_steps: int = 0
    total_duration_ms: float = 0.0
    avg_step_duration_ms: float = 0.0
    min_step_duration_ms: float = float("inf")
    max_step_duration_ms: float = 0.0
    total_tokens: int = 0
    avg_tokens_per_step: float = 0.0
    throughput_steps_per_second: float = 0.0
    error_rate: float = 0.0
    p50_duration_ms: float = 0.0
    p90_duration_ms: float = 0.0
    p99_duration_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_steps": self.total_steps,
            "completed_steps": self.completed_steps,
            "failed_steps": self.failed_steps,
            "total_duration_ms": round(self.total_duration_ms, 2),
            "avg_step_duration_ms": round(self.avg_step_duration_ms, 2),
            "min_step_duration_ms": round(self.min_step_duration_ms, 2) if self.min_step_duration_ms != float("inf") else 0,
            "max_step_duration_ms": round(self.max_step_duration_ms, 2),
            "total_tokens": self.total_tokens,
            "avg_tokens_per_step": round(self.avg_tokens_per_step, 2),
            "throughput_steps_per_second": round(self.throughput_steps_per_second, 4),
            "error_rate": round(self.error_rate, 4),
            "p50_duration_ms": round(self.p50_duration_ms, 2),
            "p90_duration_ms": round(self.p90_duration_ms, 2),
            "p99_duration_ms": round(self.p99_duration_ms, 2),
        }


class EventFilter:
    """Filter for events based on type, severity, and other criteria."""

    def __init__(
        self,
        event_types: Optional[Set[EventType]] = None,
        min_severity: EventSeverity = EventSeverity.DEBUG,
        loop_ids: Optional[Set[str]] = None,
        exclude_types: Optional[Set[EventType]] = None,
    ) -> None:
        self._event_types = event_types
        self._min_severity = min_severity
        self._loop_ids = loop_ids
        self._exclude_types = exclude_types or set()

    def matches(self, event: LoopEvent) -> bool:
        if event.event_type in self._exclude_types:
            return False
        if self._event_types and event.event_type not in self._event_types:
            return False
        severity_order = [EventSeverity.DEBUG, EventSeverity.INFO, EventSeverity.WARNING,
                          EventSeverity.ERROR, EventSeverity.CRITICAL]
        if severity_order.index(event.severity) < severity_order.index(self._min_severity):
            return False
        if self._loop_ids and event.loop_id not in self._loop_ids:
            return False
        return True


class LoopObserver:
    """Real-time event observer for loop execution.

    Collects events, tracks performance metrics, maintains a step timeline,
    and supports debug mode with detailed tracing. Events can be streamed
    to registered handlers in real-time.

    Usage::

        observer = LoopObserver(debug_mode=True)
        observer.on_event(my_handler)
        # Attach to LoopEngine
        engine = LoopEngine(observer=observer)
        result = await engine.run(step_fn, state)
        metrics = observer.get_metrics()
    """

    def __init__(
        self,
        debug_mode: bool = False,
        max_events: int = 10000,
        max_timeline: int = 1000,
        enable_metrics: bool = True,
        event_filter: Optional[EventFilter] = None,
    ) -> None:
        self._debug_mode = debug_mode
        self._max_events = max_events
        self._max_timeline = max_timeline
        self._enable_metrics = enable_metrics
        self._event_filter = event_filter

        self._events: List[LoopEvent] = []
        self._timeline: List[StepTimelineEntry] = []
        self._active_steps: Dict[int, StepTimelineEntry] = {}
        self._handlers: List[Callable[[LoopEvent], None]] = []
        self._async_handlers: List[Callable[[LoopEvent], Awaitable[None]]] = []
        self._loop_states: Dict[str, Dict[str, Any]] = {}
        self._metrics = PerformanceMetrics()
        self._durations: List[float] = []
        self._token_counts: List[int] = []
        self._error_count = 0
        self._lock = threading.Lock()
        self._start_time: Optional[datetime] = None
        self._end_time: Optional[datetime] = None

    @property
    def debug_mode(self) -> bool:
        return self._debug_mode

    @debug_mode.setter
    def debug_mode(self, value: bool) -> None:
        self._debug_mode = value
        if value:
            logger.setLevel(logging.DEBUG)

    @property
    def event_count(self) -> int:
        return len(self._events)

    def on_event(self, handler: Callable[[LoopEvent], None]) -> None:
        """Register a synchronous event handler."""
        self._handlers.append(handler)

    def on_event_async(self, handler: Callable[[LoopEvent], Awaitable[None]]) -> None:
        """Register an async event handler."""
        self._async_handlers.append(handler)

    def remove_handler(self, handler: Callable[[LoopEvent], None]) -> bool:
        try:
            self._handlers.remove(handler)
            return True
        except ValueError:
            return False

    def _emit(self, event: LoopEvent) -> None:
        """Emit an event to all registered handlers."""
        if self._event_filter and not self._event_filter.matches(event):
            return

        with self._lock:
            self._events.append(event)
            if len(self._events) > self._max_events:
                self._events = self._events[-self._max_events:]

        if self._debug_mode:
            logger.debug("EVENT [%s] %s iter=%d: %s",
                         event.event_type.value, event.loop_id, event.iteration, event.message)

        for handler in self._handlers:
            try:
                handler(event)
            except Exception as e:
                logger.error("Event handler error: %s", e)

        for handler in self._async_handlers:
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    asyncio.ensure_future(handler(event))
            except RuntimeError:
                pass

    async def _emit_async(self, event: LoopEvent) -> None:
        """Emit an event, including async handlers."""
        self._emit(event)
        for handler in self._async_handlers:
            try:
                await handler(event)
            except Exception as e:
                logger.error("Async event handler error: %s", e)

    def on_step_start(self, loop_id: str, iteration: int, state: Dict[str, Any]) -> None:
        """Called when a loop step starts."""
        entry = StepTimelineEntry(
            iteration=iteration,
            start_time=datetime.utcnow(),
        )
        with self._lock:
            self._active_steps[iteration] = entry

        event = LoopEvent(
            event_type=EventType.STEP_START,
            loop_id=loop_id,
            iteration=iteration,
            message=f"Step {iteration} started",
            data={"state_keys": list(state.keys()) if state else []},
        )
        self._emit(event)

    def on_step_end(self, loop_id: str, outcome: Any) -> None:
        """Called when a loop step ends."""
        iteration = getattr(outcome, "iteration", 0)
        result = getattr(outcome, "result", None)
        result_str = result.value if hasattr(result, "value") else str(result)
        elapsed = getattr(outcome, "elapsed_ms", 0.0)
        error = getattr(outcome, "error", None)

        with self._lock:
            entry = self._active_steps.pop(iteration, None)
            if entry:
                entry.complete(
                    status="error" if error else result_str,
                    error=error,
                )
                self._timeline.append(entry)
                if len(self._timeline) > self._max_timeline:
                    self._timeline = self._timeline[-self._max_timeline:]
                self._durations.append(entry.duration_ms or 0.0)

        if self._enable_metrics:
            self._update_metrics(elapsed, error is not None)

        event = LoopEvent(
            event_type=EventType.STEP_ERROR if error else EventType.STEP_END,
            severity=EventSeverity.ERROR if error else EventSeverity.INFO,
            loop_id=loop_id,
            iteration=iteration,
            duration_ms=elapsed,
            message=f"Step {iteration} completed: {result_str}" + (f" ({error})" if error else ""),
            error=error,
            data={"result": result_str, "elapsed_ms": elapsed},
        )
        self._emit(event)

    def on_error(self, loop_id: str, iteration: int, error: Exception) -> None:
        """Called when a loop step errors."""
        with self._lock:
            self._error_count += 1

        event = LoopEvent(
            event_type=EventType.STEP_ERROR,
            severity=EventSeverity.ERROR,
            loop_id=loop_id,
            iteration=iteration,
            message=f"Step {iteration} error: {error}",
            error=str(error),
            data={"error_type": type(error).__name__},
        )
        self._emit(event)

    def on_checkpoint(self, loop_id: str, checkpoint_id: str) -> None:
        """Called when a checkpoint is created."""
        event = LoopEvent(
            event_type=EventType.CHECKPOINT,
            loop_id=loop_id,
            message=f"Checkpoint {checkpoint_id} created",
            data={"checkpoint_id": checkpoint_id},
        )
        self._emit(event)

    def on_state_change(self, loop_id: str, old_state: str, new_state: str) -> None:
        """Called when loop state changes."""
        with self._lock:
            if loop_id not in self._loop_states:
                self._loop_states[loop_id] = {}
            self._loop_states[loop_id]["state"] = new_state
            self._loop_states[loop_id]["changed_at"] = datetime.utcnow().isoformat()

        event = LoopEvent(
            event_type=EventType.STATE_CHANGE,
            loop_id=loop_id,
            message=f"State: {old_state} -> {new_state}",
            data={"old_state": old_state, "new_state": new_state},
        )
        self._emit(event)

    def on_loop_start(self, loop_id: str) -> None:
        """Called when a loop starts."""
        self._start_time = datetime.utcnow()
        event = LoopEvent(
            event_type=EventType.LOOP_START,
            loop_id=loop_id,
            message=f"Loop {loop_id} started",
        )
        self._emit(event)

    def on_loop_end(self, loop_id: str, result: Any) -> None:
        """Called when a loop ends."""
        self._end_time = datetime.utcnow()
        termination = getattr(result, "termination_reason", None)
        term_str = termination.value if hasattr(termination, "value") else str(termination)
        iterations = getattr(result, "total_iterations", 0)

        event = LoopEvent(
            event_type=EventType.LOOP_END,
            severity=EventSeverity.INFO,
            loop_id=loop_id,
            message=f"Loop {loop_id} ended: {term_str} after {iterations} iterations",
            data={
                "termination_reason": term_str,
                "total_iterations": iterations,
            },
        )
        self._emit(event)

    def _update_metrics(self, duration_ms: float, is_error: bool) -> None:
        """Update performance metrics."""
        with self._lock:
            self._metrics.total_steps += 1
            if is_error:
                self._metrics.failed_steps += 1
            else:
                self._metrics.completed_steps += 1
            self._metrics.total_duration_ms += duration_ms

            if self._metrics.total_steps > 0:
                self._metrics.avg_step_duration_ms = (
                    self._metrics.total_duration_ms / self._metrics.total_steps
                )
                self._metrics.error_rate = (
                    self._metrics.failed_steps / self._metrics.total_steps
                )

            if duration_ms > 0:
                self._metrics.min_step_duration_ms = min(
                    self._metrics.min_step_duration_ms, duration_ms
                )
                self._metrics.max_step_duration_ms = max(
                    self._metrics.max_step_duration_ms, duration_ms
                )

            if self._start_time and self._end_time:
                total_secs = (self._end_time - self._start_time).total_seconds()
                if total_secs > 0:
                    self._metrics.throughput_steps_per_second = (
                        self._metrics.total_steps / total_secs
                    )

            if self._durations:
                sorted_dur = sorted(self._durations)
                n = len(sorted_dur)
                self._metrics.p50_duration_ms = sorted_dur[n // 2]
                self._metrics.p90_duration_ms = sorted_dur[int(n * 0.9)]
                self._metrics.p99_duration_ms = sorted_dur[min(int(n * 0.99), n - 1)]

    def add_tokens(self, count: int) -> None:
        """Record token usage for metrics."""
        with self._lock:
            self._token_counts.append(count)
            self._metrics.total_tokens += count
            if self._metrics.total_steps > 0:
                self._metrics.avg_tokens_per_step = (
                    self._metrics.total_tokens / self._metrics.total_steps
                )

    def get_metrics(self) -> PerformanceMetrics:
        """Get current performance metrics."""
        return self._metrics

    def get_metrics_dict(self) -> Dict[str, Any]:
        """Get metrics as a dictionary."""
        return self._metrics.to_dict()

    def get_timeline(self, limit: int = 50) -> List[StepTimelineEntry]:
        """Get the step timeline."""
        with self._lock:
            return list(self._timeline[-limit:])

    def get_timeline_dicts(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Get the step timeline as dictionaries."""
        return [entry.to_dict() for entry in self.get_timeline(limit)]

    def get_events(
        self,
        event_type: Optional[EventType] = None,
        loop_id: Optional[str] = None,
        limit: int = 100,
    ) -> List[LoopEvent]:
        """Get events with optional filtering."""
        with self._lock:
            events = list(self._events)
        if event_type:
            events = [e for e in events if e.event_type == event_type]
        if loop_id:
            events = [e for e in events if e.loop_id == loop_id]
        return events[-limit:]

    def get_event_dicts(
        self,
        event_type: Optional[EventType] = None,
        loop_id: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """Get events as dictionaries."""
        return [e.to_dict() for e in self.get_events(event_type, loop_id, limit)]

    def get_loop_state(self, loop_id: str) -> Dict[str, Any]:
        """Get the tracked state for a loop."""
        return dict(self._loop_states.get(loop_id, {}))

    def get_error_count(self) -> int:
        """Get total error count."""
        with self._lock:
            return self._error_count

    def get_summary(self) -> Dict[str, Any]:
        """Get a summary of all observed data."""
        with self._lock:
            event_type_counts: Dict[str, int] = defaultdict(int)
            for event in self._events:
                event_type_counts[event.event_type.value] += 1
            return {
                "total_events": len(self._events),
                "event_type_counts": dict(event_type_counts),
                "total_errors": self._error_count,
                "timeline_entries": len(self._timeline),
                "active_steps": len(self._active_steps),
                "metrics": self._metrics.to_dict(),
                "loop_ids": list(self._loop_states.keys()),
                "debug_mode": self._debug_mode,
                "start_time": self._start_time.isoformat() if self._start_time else None,
                "end_time": self._end_time.isoformat() if self._end_time else None,
            }

    def clear(self) -> None:
        """Clear all collected data."""
        with self._lock:
            self._events.clear()
            self._timeline.clear()
            self._active_steps.clear()
            self._loop_states.clear()
            self._durations.clear()
            self._token_counts.clear()
            self._error_count = 0
            self._metrics = PerformanceMetrics()
            self._start_time = None
            self._end_time = None

    def export_events_json(self) -> str:
        """Export all events as a JSON string."""
        return json.dumps(self.get_event_dicts(), indent=2, default=str)

    def export_timeline_json(self) -> str:
        """Export the full timeline as a JSON string."""
        return json.dumps(self.get_timeline_dicts(limit=len(self._timeline)), indent=2, default=str)

    def create_child(self, loop_id: str) -> ChildLoopObserver:
        """Create a child observer scoped to a specific loop."""
        return ChildLoopObserver(parent=self, loop_id=loop_id)

    def __repr__(self) -> str:
        return (
            f"LoopObserver(events={len(self._events)}, "
            f"timeline={len(self._timeline)}, "
            f"debug={self._debug_mode})"
        )


class ChildLoopObserver:
    """Scoped observer for a specific loop, filtering events by loop_id."""

    def __init__(self, parent: LoopObserver, loop_id: str) -> None:
        self._parent = parent
        self._loop_id = loop_id

    @property
    def loop_id(self) -> str:
        return self._loop_id

    def on_step_start(self, iteration: int, state: Dict[str, Any]) -> None:
        self._parent.on_step_start(self._loop_id, iteration, state)

    def on_step_end(self, outcome: Any) -> None:
        self._parent.on_step_end(self._loop_id, outcome)

    def on_error(self, iteration: int, error: Exception) -> None:
        self._parent.on_error(self._loop_id, iteration, error)

    def on_checkpoint(self, checkpoint_id: str) -> None:
        self._parent.on_checkpoint(self._loop_id, checkpoint_id)

    def on_state_change(self, old_state: str, new_state: str) -> None:
        self._parent.on_state_change(self._loop_id, old_state, new_state)

    def on_loop_start(self) -> None:
        self._parent.on_loop_start(self._loop_id)

    def on_loop_end(self, result: Any) -> None:
        self._parent.on_loop_end(self._loop_id, result)

    def get_metrics(self) -> PerformanceMetrics:
        return self._parent.get_metrics()

    def get_timeline(self, limit: int = 50) -> List[StepTimelineEntry]:
        entries = self._parent.get_timeline(limit)
        return entries  # Already filtered by parent's timeline

    def get_events(self, event_type: Optional[EventType] = None, limit: int = 100) -> List[LoopEvent]:
        return self._parent.get_events(event_type=event_type, loop_id=self._loop_id, limit=limit)

    def get_summary(self) -> Dict[str, Any]:
        summary = self._parent.get_summary()
        events = self.get_events(limit=10000)
        summary["filtered_events"] = len(events)
        summary["loop_id"] = self._loop_id
        return summary


class CompositeObserver:
    """Observer that fans out events to multiple child observers."""

    def __init__(self) -> None:
        self._children: Dict[str, ChildLoopObserver] = {}
        self._parent = LoopObserver()

    def add_loop(self, loop_id: str) -> ChildLoopObserver:
        child = self._parent.create_child(loop_id)
        self._children[loop_id] = child
        return child

    def remove_loop(self, loop_id: str) -> bool:
        return self._children.pop(loop_id, None) is not None

    def get_observer(self, loop_id: str) -> Optional[ChildLoopObserver]:
        return self._children.get(loop_id)

    def get_all_metrics(self) -> Dict[str, Dict[str, Any]]:
        return {
            loop_id: child.get_metrics().to_dict()
            for loop_id, child in self._children.items()
        }

    def get_all_summaries(self) -> Dict[str, Dict[str, Any]]:
        return {
            loop_id: child.get_summary()
            for loop_id, child in self._children.items()
        }

    @property
    def parent(self) -> LoopObserver:
        return self._parent
