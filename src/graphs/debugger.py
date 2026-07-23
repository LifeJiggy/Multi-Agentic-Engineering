"""Graph debugging for the Multi-Agent Engineering System.

Provides step-through execution, breakpoints, state inspection,
execution replay, and detailed logging for graph debugging.
"""

from __future__ import annotations

import copy
import logging
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


class DebugState(Enum):
    """State of the debugger."""

    IDLE = "idle"
    STEPPING = "stepping"
    RUNNING = "running"
    PAUSED = "paused"
    BREAKPOINT_HIT = "breakpoint_hit"
    COMPLETED = "completed"
    ERROR = "error"


class BreakpointType(Enum):
    """Types of breakpoints."""

    NODE_ENTER = "node_enter"
    NODE_EXIT = "node_exit"
    NODE_ERROR = "node_error"
    CONDITION = "condition"
    STATE_CHANGE = "state_change"
    EDGE_TRAVERSAL = "edge_traversal"


class StepAction(Enum):
    """Actions available during step-through debugging."""

    STEP_OVER = "step_over"
    STEP_INTO = "step_into"
    STEP_OUT = "step_out"
    CONTINUE = "continue"
    PAUSE = "pause"
    RESTART = "restart"


@dataclass
class Breakpoint:
    """A breakpoint that pauses execution."""

    breakpoint_id: str = field(default_factory=lambda: f"bp-{uuid.uuid4().hex[:6]}")
    breakpoint_type: BreakpointType = BreakpointType.NODE_ENTER
    target_id: Optional[str] = None
    condition: Optional[str] = None
    hit_count: int = 0
    max_hits: Optional[int] = None
    enabled: bool = True
    one_shot: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)

    def should_trigger(self, context: Dict[str, Any]) -> bool:
        """Check if the breakpoint should trigger given the context."""
        if not self.enabled:
            return False
        if self.max_hits is not None and self.hit_count >= self.max_hits:
            return False
        if self.condition:
            try:
                result = eval(self.condition, {"__builtins__": {}}, context)
                if not result:
                    return False
            except Exception:
                return False
        return True

    def record_hit(self) -> None:
        """Record that the breakpoint was hit."""
        self.hit_count += 1
        if self.one_shot:
            self.enabled = False


@dataclass
class DebugEvent:
    """An event captured during debugging."""

    event_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    timestamp: float = field(default_factory=time.monotonic)
    event_type: str = ""
    node_id: Optional[str] = None
    data: Dict[str, Any] = field(default_factory=dict)
    state_snapshot: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the event."""
        return {
            "event_id": self.event_id,
            "timestamp": self.timestamp,
            "event_type": self.event_type,
            "node_id": self.node_id,
            "data": self.data,
        }


@dataclass
class DebugSession:
    """A recorded debugging session for replay."""

    session_id: str = field(default_factory=lambda: f"session-{uuid.uuid4().hex[:8]}")
    graph_id: str = ""
    events: List[DebugEvent] = field(default_factory=list)
    breakpoints: List[Breakpoint] = field(default_factory=list)
    start_time: float = field(default_factory=time.monotonic)
    end_time: Optional[float] = None
    final_state: Optional[Dict[str, Any]] = None

    @property
    def duration_ms(self) -> float:
        """Calculate session duration in milliseconds."""
        end = self.end_time or time.monotonic()
        return (end - self.start_time) * 1000

    @property
    def event_count(self) -> int:
        """Return the number of events."""
        return len(self.events)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the session."""
        return {
            "session_id": self.session_id,
            "graph_id": self.graph_id,
            "event_count": self.event_count,
            "duration_ms": self.duration_ms,
            "events": [e.to_dict() for e in self.events],
            "breakpoints": [
                {
                    "id": bp.breakpoint_id,
                    "type": bp.breakpoint_type.value,
                    "target": bp.target_id,
                    "hit_count": bp.hit_count,
                }
                for bp in self.breakpoints
            ],
        }


@dataclass
class StateInspection:
    """A snapshot of state at a particular point during debugging."""

    inspection_id: str = field(default_factory=lambda: f"insp-{uuid.uuid4().hex[:6]}")
    timestamp: float = field(default_factory=time.monotonic)
    node_id: Optional[str] = None
    global_state: Dict[str, Any] = field(default_factory=dict)
    node_states: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    stack_trace: List[str] = field(default_factory=list)
    variables: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the inspection."""
        return {
            "inspection_id": self.inspection_id,
            "timestamp": self.timestamp,
            "node_id": self.node_id,
            "global_state": self.global_state,
            "node_states": self.node_states,
            "stack_trace": self.stack_trace,
            "variables": self.variables,
        }


class GraphDebugger:
    """Interactive graph debugger with step-through, breakpoints, and replay.

    Features:
        - Step-through execution (step over, step into, step out)
        - Conditional and unconditional breakpoints
        - State inspection at any point
        - Execution replay from recorded sessions
        - Watch expressions for monitoring values
        - Call stack tracking

    Example:
        >>> debugger = GraphDebugger(graph_engine)
        >>> debugger.add_breakpoint("fetch", BreakpointType.NODE_ENTER)
        >>> debugger.add_watch("data.count")
        >>> await debugger.run_debug_session(input_data)
    """

    def __init__(self, graph_engine: Any) -> None:
        self._engine = graph_engine
        self._state = DebugState.IDLE
        self._breakpoints: Dict[str, Breakpoint] = {}
        self._watch_expressions: List[Tuple[str, Optional[str]]] = []
        self._call_stack: List[str] = []
        self._events: List[DebugEvent] = []
        self._inspections: List[StateInspection] = []
        self._current_node: Optional[str] = None
        self._sessions: List[DebugSession] = []
        self._event_handlers: List[Callable[[DebugEvent], None]] = []
        self._step_counter: int = 0
        self._execution_history: List[Dict[str, Any]] = []
        self._pause_event: Optional[asyncio.Event] = None

    @property
    def state(self) -> DebugState:
        """Return the current debugger state."""
        return self._state

    @property
    def current_node(self) -> Optional[str]:
        """Return the currently executing node."""
        return self._current_node

    @property
    def call_stack(self) -> List[str]:
        """Return the current call stack."""
        return list(self._call_stack)

    @property
    def breakpoint_count(self) -> int:
        """Return the number of breakpoints."""
        return len(self._breakpoints)

    @property
    def event_count(self) -> int:
        """Return the number of captured events."""
        return len(self._events)

    @property
    def inspection_count(self) -> int:
        """Return the number of state inspections."""
        return len(self._inspections)

    def on_event(self, handler: Callable[[DebugEvent], None]) -> None:
        """Register an event handler."""
        self._event_handlers.append(handler)

    def _emit_event(self, event: DebugEvent) -> None:
        """Emit a debug event."""
        self._events.append(event)
        for handler in self._event_handlers:
            try:
                handler(event)
            except Exception:
                logger.exception("Debug event handler error")

    def add_breakpoint(
        self,
        target_id: str,
        breakpoint_type: BreakpointType = BreakpointType.NODE_ENTER,
        *,
        condition: Optional[str] = None,
        max_hits: Optional[int] = None,
        one_shot: bool = False,
    ) -> Breakpoint:
        """Add a breakpoint.

        Args:
            target_id: Node ID or other target for the breakpoint.
            breakpoint_type: Type of breakpoint.
            condition: Optional Python expression that must be true.
            max_hits: Maximum number of times to trigger.
            one_shot: If True, disable after first hit.

        Returns:
            The created Breakpoint.
        """
        bp = Breakpoint(
            breakpoint_type=breakpoint_type,
            target_id=target_id,
            condition=condition,
            max_hits=max_hits,
            one_shot=one_shot,
        )
        self._breakpoints[bp.breakpoint_id] = bp
        logger.debug(
            "Added breakpoint '%s' on %s:%s",
            bp.breakpoint_id, breakpoint_type.value, target_id,
        )
        return bp

    def remove_breakpoint(self, breakpoint_id: str) -> bool:
        """Remove a breakpoint by ID.

        Args:
            breakpoint_id: The breakpoint to remove.

        Returns:
            True if the breakpoint was found and removed.
        """
        if breakpoint_id in self._breakpoints:
            del self._breakpoints[breakpoint_id]
            return True
        return False

    def clear_breakpoints(self) -> None:
        """Remove all breakpoints."""
        self._breakpoints.clear()

    def enable_breakpoint(self, breakpoint_id: str) -> bool:
        """Enable a breakpoint."""
        bp = self._breakpoints.get(breakpoint_id)
        if bp:
            bp.enabled = True
            return True
        return False

    def disable_breakpoint(self, breakpoint_id: str) -> bool:
        """Disable a breakpoint."""
        bp = self._breakpoints.get(breakpoint_id)
        if bp:
            bp.enabled = False
            return True
        return False

    def get_breakpoints(self) -> List[Breakpoint]:
        """Return all breakpoints."""
        return list(self._breakpoints.values())

    def add_watch(self, expression: str, label: Optional[str] = None) -> None:
        """Add a watch expression.

        Args:
            expression: Python expression to monitor.
            label: Optional display label.
        """
        self._watch_expressions.append((expression, label))

    def remove_watch(self, expression: str) -> bool:
        """Remove a watch expression."""
        before = len(self._watch_expressions)
        self._watch_expressions = [
            (e, l) for e, l in self._watch_expressions if e != expression
        ]
        return len(self._watch_expressions) < before

    def clear_watches(self) -> None:
        """Remove all watch expressions."""
        self._watch_expressions.clear()

    def _check_breakpoints(
        self,
        event_type: str,
        node_id: Optional[str],
        context: Dict[str, Any],
    ) -> Optional[Breakpoint]:
        """Check if any breakpoint should trigger."""
        for bp in self._breakpoints.values():
            if not bp.enabled:
                continue
            type_match = False
            if bp.breakpoint_type.value == event_type:
                if bp.target_id is None or bp.target_id == node_id:
                    type_match = True
            if type_match and bp.should_trigger(context):
                bp.record_hit()
                return bp
        return None

    def _evaluate_watches(self, context: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Evaluate all watch expressions and return their values."""
        results: List[Dict[str, Any]] = []
        for expression, label in self._watch_expressions:
            try:
                value = eval(expression, {"__builtins__": {}}, context)
                results.append({
                    "expression": expression,
                    "label": label or expression,
                    "value": repr(value),
                })
            except Exception as exc:
                results.append({
                    "expression": expression,
                    "label": label or expression,
                    "error": str(exc),
                })
        return results

    def take_inspection(
        self,
        state: Any = None,
        node_id: Optional[str] = None,
    ) -> StateInspection:
        """Take a state inspection snapshot.

        Args:
            state: The GraphState object (optional).
            node_id: Current node ID.

        Returns:
            The created StateInspection.
        """
        inspection = StateInspection(node_id=node_id)
        if state is not None:
            if hasattr(state, "get_all_global"):
                inspection.global_state = state.get_all_global()
            if hasattr(state, "node_ids"):
                for nid in state.node_ids:
                    inspection.node_states[nid] = state.get_all_node(nid)
        inspection.stack_trace = list(self._call_stack)
        context = {
            "global_state": inspection.global_state,
            "node_states": inspection.node_states,
            "current_node": node_id,
        }
        inspection.variables = {
            expr: repr(eval(expr, {"__builtins__": {}}, context))
            for expr, _ in self._watch_expressions
        }
        self._inspections.append(inspection)
        logger.debug("Inspection taken at node '%s'", node_id)
        return inspection

    async def step_through(
        self,
        input_data: Optional[Dict[str, Any]] = None,
        *,
        max_steps: int = 1000,
    ) -> DebugSession:
        """Run the graph in step-through debug mode.

        Args:
            input_data: Initial input data.
            max_steps: Maximum steps before forced stop.

        Returns:
            The recorded DebugSession.
        """
        import asyncio as _asyncio

        session = DebugSession(graph_id=self._engine.config.graph_id)
        self._state = DebugState.STEPPING
        self._events.clear()
        self._step_counter = 0

        self._emit_event(DebugEvent(
            event_type="session_started",
            data={"graph_id": self._engine.config.graph_id},
        ))

        order = self._engine.topological_sort()
        nodes = self._engine.get_all_nodes()
        input_data = input_data or {}

        completed_outputs: Dict[str, Dict[str, Any]] = {}
        all_state: Dict[str, Any] = dict(input_data)

        for node_id in order:
            if self._step_counter >= max_steps:
                logger.warning("Max steps reached (%d)", max_steps)
                break

            self._step_counter += 1
            self._current_node = node_id
            self._call_stack.append(node_id)

            node = nodes[node_id]
            node_input = self._resolve_debug_inputs(node_id, nodes, completed_outputs, input_data)

            enter_event = DebugEvent(
                event_type="node_enter",
                node_id=node_id,
                data={"input_keys": list(node_input.keys())},
                state_snapshot=copy.deepcopy(all_state),
            )
            self._emit_event(enter_event)

            bp = self._check_breakpoints("node_enter", node_id, all_state)
            if bp:
                self._state = DebugState.BREAKPOINT_HIT
                logger.info(
                    "Breakpoint '%s' hit at node '%s'",
                    bp.breakpoint_id, node_id,
                )

            start = time.monotonic()
            try:
                timeout = node.timeout_seconds or self._engine.config.node_timeout_seconds
                if asyncio.iscoroutinefunction(node.executor):
                    output = await _asyncio.wait_for(
                        node.executor(node_input), timeout=timeout
                    )
                else:
                    output = node.executor(node_input)
                if not isinstance(output, dict):
                    output = {"result": output}
                duration = (time.monotonic() - start) * 1000

                completed_outputs[node_id] = output
                all_state.update(output)

                exit_event = DebugEvent(
                    event_type="node_exit",
                    node_id=node_id,
                    data={
                        "output_keys": list(output.keys()),
                        "duration_ms": duration,
                    },
                )
                self._emit_event(exit_event)

                self._execution_history.append({
                    "step": self._step_counter,
                    "node_id": node_id,
                    "status": "completed",
                    "duration_ms": duration,
                    "input": node_input,
                    "output": output,
                })

            except Exception as exc:
                duration = (time.monotonic() - start) * 1000
                error_event = DebugEvent(
                    event_type="node_error",
                    node_id=node_id,
                    data={"error": str(exc), "duration_ms": duration},
                )
                self._emit_event(error_event)
                self._execution_history.append({
                    "step": self._step_counter,
                    "node_id": node_id,
                    "status": "failed",
                    "error": str(exc),
                    "duration_ms": duration,
                })
                break
            finally:
                if self._call_stack and self._call_stack[-1] == node_id:
                    self._call_stack.pop()

        self._state = DebugState.COMPLETED
        session.events = list(self._events)
        session.breakpoints = list(self._breakpoints.values())
        session.end_time = time.monotonic()
        session.final_state = copy.deepcopy(all_state)

        self._sessions.append(session)
        self._emit_event(DebugEvent(
            event_type="session_finished",
            data={"session_id": session.session_id},
        ))

        return session

    def _resolve_debug_inputs(
        self,
        node_id: str,
        nodes: Dict[str, Any],
        completed_outputs: Dict[str, Dict[str, Any]],
        initial_input: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Resolve inputs for a node during debug execution."""
        merged: Dict[str, Any] = {"_node_id": node_id}
        node = nodes[node_id]
        for source_id in node.edges_in:
            if source_id in completed_outputs:
                for key, value in completed_outputs[source_id].items():
                    merged[f"{source_id}.{key}"] = value
                    merged[key] = value
        if len(merged) <= 1:
            merged.update(initial_input)
        return merged

    async def continue_execution(self) -> Optional[DebugEvent]:
        """Continue execution after a breakpoint hit."""
        if self._pause_event:
            self._pause_event.set()
            self._pause_event = None
        self._state = DebugState.RUNNING
        event = DebugEvent(event_type="continue", data={"step": self._step_counter})
        self._emit_event(event)
        return event

    def pause(self) -> DebugEvent:
        """Pause the debugger."""
        self._state = DebugState.PAUSED
        event = DebugEvent(event_type="pause", data={"step": self._step_counter})
        self._emit_event(event)
        return event

    def restart(self) -> None:
        """Restart the debugger."""
        self._state = DebugState.IDLE
        self._call_stack.clear()
        self._current_node = None
        self._step_counter = 0
        self._execution_history.clear()
        self._events.clear()
        self._inspections.clear()
        self._emit_event(DebugEvent(event_type="restart"))
        logger.debug("Debugger restarted")

    def get_execution_history(self) -> List[Dict[str, Any]]:
        """Return the complete execution history."""
        return list(self._execution_history)

    def get_events(self, event_type: Optional[str] = None) -> List[DebugEvent]:
        """Get events, optionally filtered by type."""
        if event_type:
            return [e for e in self._events if e.event_type == event_type]
        return list(self._events)

    def get_inspections(self) -> List[StateInspection]:
        """Return all state inspections."""
        return list(self._inspections)

    def get_sessions(self) -> List[DebugSession]:
        """Return all recorded debug sessions."""
        return list(self._sessions)

    def replay_session(
        self,
        session: DebugSession,
        *,
        callback: Optional[Callable[[DebugEvent], None]] = None,
    ) -> None:
        """Replay a recorded debug session.

        Args:
            session: The session to replay.
            callback: Optional callback invoked for each event.
        """
        logger.info(
            "Replaying session '%s' (%d events)",
            session.session_id, session.event_count,
        )
        for event in session.events:
            if callback:
                try:
                    callback(event)
                except Exception:
                    logger.exception("Replay callback error")
            logger.debug(
                "Replay event: %s (node=%s)",
                event.event_type, event.node_id,
            )

    def find_node_events(self, node_id: str) -> List[DebugEvent]:
        """Find all events related to a specific node."""
        return [e for e in self._events if e.node_id == node_id]

    def get_node_timing(self) -> Dict[str, Dict[str, float]]:
        """Get timing information for each node."""
        timing: Dict[str, Dict[str, float]] = defaultdict(lambda: {"total_ms": 0, "count": 0})
        for entry in self._execution_history:
            nid = entry.get("node_id", "")
            dur = entry.get("duration_ms", 0)
            timing[nid]["total_ms"] += dur
            timing[nid]["count"] += 1
        for nid in timing:
            count = timing[nid]["count"]
            if count > 0:
                timing[nid]["avg_ms"] = timing[nid]["total_ms"] / count
        return dict(timing)

    def export_session(self, session: DebugSession, format: str = "json") -> str:
        """Export a debug session to a string.

        Args:
            session: The session to export.
            format: Output format ('json' or 'text').

        Returns:
            The exported session data.
        """
        if format == "json":
            import json
            return json.dumps(session.to_dict(), indent=2, ensure_ascii=False)
        elif format == "text":
            lines = [
                f"Debug Session: {session.session_id}",
                f"Graph: {session.graph_id}",
                f"Duration: {session.duration_ms:.1f}ms",
                f"Events: {session.event_count}",
                "",
                "Events:",
            ]
            for event in session.events:
                lines.append(
                    f"  [{event.event_type}] node={event.node_id} "
                    f"data={event.data}"
                )
            return "\n".join(lines)
        raise ValueError(f"Unsupported format: {format}")


# Need to import asyncio for the type annotation in _pause_event
import asyncio  # noqa: E402
