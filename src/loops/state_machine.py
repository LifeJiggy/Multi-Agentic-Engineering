"""State machine for the loop module of the Multi-Agent Engineering System.

Provides LoopStateMachine with well-defined states (idle, running, paused,
checkpointing, error, completed, aborted), transition guards, state history,
and serialization. Enforces valid transitions and supports guard functions
that can block or modify transitions.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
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


class LoopState(Enum):
    """All possible states for a loop."""
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"
    CHECKPOINTING = "checkpointing"
    ERROR = "error"
    COMPLETED = "completed"
    ABORTED = "aborted"


class TransitionResult(Enum):
    """Result of a transition attempt."""
    SUCCESS = "success"
    BLOCKED = "blocked"
    INVALID = "invalid"
    GUARD_FAILED = "guard_failed"


@dataclass
class TransitionRecord:
    """Record of a single state transition."""
    transition_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    from_state: LoopState = LoopState.IDLE
    to_state: LoopState = LoopState.IDLE
    timestamp: datetime = field(default_factory=datetime.utcnow)
    guard_results: List[Dict[str, Any]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    duration_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "transition_id": self.transition_id,
            "from_state": self.from_state.value,
            "to_state": self.to_state.value,
            "timestamp": self.timestamp.isoformat(),
            "guard_results": self.guard_results,
            "metadata": self.metadata,
            "error": self.error,
            "duration_ms": self.duration_ms,
        }


@dataclass
class GuardFunction:
    """A guard function that can approve or block a transition."""
    name: str
    func: Callable[[LoopState, LoopState, Dict[str, Any]], Awaitable[bool]]
    priority: int = 0
    description: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "priority": self.priority,
            "description": self.description,
        }


@dataclass
class TransitionHook:
    """Hook that runs before or after a transition."""
    name: str
    func: Callable[[LoopState, LoopState, Dict[str, Any]], Awaitable[None]]
    phase: str = "before"  # "before" or "after"
    priority: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "phase": self.phase,
            "priority": self.priority,
        }


# Default valid transitions
DEFAULT_TRANSITIONS: Dict[LoopState, Set[LoopState]] = {
    LoopState.IDLE: {LoopState.RUNNING, LoopState.ABORTED},
    LoopState.RUNNING: {LoopState.PAUSED, LoopState.CHECKPOINTING, LoopState.ERROR, LoopState.COMPLETED, LoopState.ABORTED},
    LoopState.PAUSED: {LoopState.RUNNING, LoopState.ABORTED, LoopState.ERROR},
    LoopState.CHECKPOINTING: {LoopState.RUNNING, LoopState.ERROR, LoopState.ABORTED},
    LoopState.ERROR: {LoopState.RUNNING, LoopState.ABORTED, LoopState.IDLE},
    LoopState.COMPLETED: {LoopState.IDLE},
    LoopState.ABORTED: {LoopState.IDLE},
}


class StateMachineError(Exception):
    """Raised when a state machine operation fails."""
    pass


class InvalidTransitionError(StateMachineError):
    """Raised for invalid state transitions."""
    pass


class GuardBlockedError(StateMachineError):
    """Raised when a guard blocks a transition."""
    pass


class LoopStateMachine:
    """State machine for managing loop lifecycle states.

    Enforces valid transitions between states and supports guard functions
    that can approve or block transitions, hooks that run before/after
    transitions, and full state history tracking.

    Usage::

        sm = LoopStateMachine()
        await sm.transition(LoopState.IDLE, LoopState.RUNNING)
        assert sm.current_state == LoopState.RUNNING
    """

    def __init__(
        self,
        initial_state: LoopState = LoopState.IDLE,
        valid_transitions: Optional[Dict[LoopState, Set[LoopState]]] = None,
        enable_history: bool = True,
        max_history: int = 1000,
    ) -> None:
        self._state = initial_state
        self._valid_transitions = valid_transitions or copy.deepcopy(DEFAULT_TRANSITIONS)
        self._guards: Dict[Tuple[LoopState, LoopState], List[GuardFunction]] = {}
        self._hooks: List[TransitionHook] = []
        self._history: List[TransitionRecord] = []
        self._enable_history = enable_history
        self._max_history = max_history
        self._listeners: List[Callable[[LoopState, LoopState, TransitionRecord], None]] = []
        self._async_listeners: List[Callable[[LoopState, LoopState, TransitionRecord], Awaitable[None]]] = []
        self._state_entry_data: Dict[LoopState, Dict[str, Any]] = {}
        self._lock = asyncio.Lock()
        self._state_entered_at: datetime = datetime.utcnow()
        self._total_time_in_states: Dict[str, float] = {s.value: 0.0 for s in LoopState}

    @property
    def current_state(self) -> LoopState:
        return self._state

    @property
    def state_name(self) -> str:
        return self._state.value

    @property
    def history(self) -> List[TransitionRecord]:
        return list(self._history)

    @property
    def history_length(self) -> int:
        return len(self._history)

    def can_transition(self, from_state: LoopState, to_state: LoopState) -> bool:
        """Check if a transition is valid without executing it."""
        valid_targets = self._valid_transitions.get(from_state, set())
        return to_state in valid_targets

    def get_valid_transitions(self) -> Dict[str, List[str]]:
        """Get all valid transitions as a dictionary."""
        return {
            state.value: [t.value for t in targets]
            for state, targets in self._valid_transitions.items()
        }

    def add_valid_transition(self, from_state: LoopState, to_state: LoopState) -> None:
        """Add a valid transition to the state machine."""
        if from_state not in self._valid_transitions:
            self._valid_transitions[from_state] = set()
        self._valid_transitions[from_state].add(to_state)
        logger.debug("Added valid transition: %s -> %s", from_state.value, to_state.value)

    def remove_valid_transition(self, from_state: LoopState, to_state: LoopState) -> None:
        """Remove a valid transition."""
        if from_state in self._valid_transitions:
            self._valid_transitions[from_state].discard(to_state)

    def add_guard(
        self,
        from_state: LoopState,
        to_state: LoopState,
        guard: GuardFunction,
    ) -> None:
        """Add a guard function for a specific transition."""
        key = (from_state, to_state)
        if key not in self._guards:
            self._guards[key] = []
        self._guards[key].append(guard)
        self._guards[key].sort(key=lambda g: g.priority, reverse=True)
        logger.debug("Added guard '%s' for transition %s -> %s",
                      guard.name, from_state.value, to_state.value)

    def remove_guard(self, from_state: LoopState, to_state: LoopState, guard_name: str) -> bool:
        """Remove a named guard from a transition."""
        key = (from_state, to_state)
        if key in self._guards:
            original_len = len(self._guards[key])
            self._guards[key] = [g for g in self._guards[key] if g.name != guard_name]
            return len(self._guards[key]) < original_len
        return False

    def add_hook(self, hook: TransitionHook) -> None:
        """Add a transition hook (before or after)."""
        self._hooks.append(hook)
        self._hooks.sort(key=lambda h: h.priority)
        logger.debug("Added %s hook '%s'", hook.phase, hook.name)

    def remove_hook(self, hook_name: str) -> bool:
        """Remove a hook by name."""
        original_len = len(self._hooks)
        self._hooks = [h for h in self._hooks if h.name != hook_name]
        return len(self._hooks) < original_len

    def add_listener(
        self,
        listener: Callable[[LoopState, LoopState, TransitionRecord], None],
    ) -> None:
        """Add a synchronous transition listener."""
        self._listeners.append(listener)

    def add_async_listener(
        self,
        listener: Callable[[LoopState, LoopState, TransitionRecord], Awaitable[None]],
    ) -> None:
        """Add an async transition listener."""
        self._async_listeners.append(listener)

    def remove_listener(
        self,
        listener: Callable[[LoopState, LoopState, TransitionRecord], None],
    ) -> bool:
        """Remove a listener."""
        try:
            self._listeners.remove(listener)
            return True
        except ValueError:
            return False

    async def _run_guards(
        self,
        from_state: LoopState,
        to_state: LoopState,
        context: Dict[str, Any],
    ) -> Tuple[bool, List[Dict[str, Any]]]:
        """Run all guards for a transition. Returns (approved, guard_results)."""
        key = (from_state, to_state)
        guards = self._guards.get(key, [])
        results: List[Dict[str, Any]] = []

        for guard in guards:
            try:
                approved = await guard.func(from_state, to_state, context)
                result = {
                    "guard": guard.name,
                    "approved": approved,
                    "timestamp": datetime.utcnow().isoformat(),
                }
                results.append(result)
                if not approved:
                    logger.info("Guard '%s' blocked transition %s -> %s",
                                guard.name, from_state.value, to_state.value)
                    return False, results
            except Exception as e:
                result = {
                    "guard": guard.name,
                    "approved": False,
                    "error": str(e),
                    "timestamp": datetime.utcnow().isoformat(),
                }
                results.append(result)
                logger.error("Guard '%s' error: %s", guard.name, e)
                return False, results

        return True, results

    async def _run_hooks(
        self,
        from_state: LoopState,
        to_state: LoopState,
        phase: str,
        context: Dict[str, Any],
    ) -> None:
        """Run hooks for a given phase (before/after)."""
        matching_hooks = sorted(
            [h for h in self._hooks if h.phase == phase],
            key=lambda h: h.priority,
        )
        for hook in matching_hooks:
            try:
                await hook.func(from_state, to_state, context)
            except Exception as e:
                logger.error("Hook '%s' error during %s: %s", hook.name, phase, e)

    async def _notify_listeners(
        self,
        from_state: LoopState,
        to_state: LoopState,
        record: TransitionRecord,
    ) -> None:
        """Notify all listeners of a state change."""
        for listener in self._listeners:
            try:
                listener(from_state, to_state, record)
            except Exception as e:
                logger.error("Listener error: %s", e)
        for listener in self._async_listeners:
            try:
                await listener(from_state, to_state, record)
            except Exception as e:
                logger.error("Async listener error: %s", e)

    async def transition(
        self,
        from_state: Union[LoopState, str],
        to_state: Union[LoopState, str],
        metadata: Optional[Dict[str, Any]] = None,
    ) -> TransitionRecord:
        """Execute a state transition.

        Args:
            from_state: The expected current state (must match).
            to_state: The target state.
            metadata: Optional metadata for the transition.

        Returns:
            TransitionRecord with details of the transition.

        Raises:
            InvalidTransitionError: If the transition is not valid.
            GuardBlockedError: If a guard blocks the transition.
            StateMachineError: If from_state doesn't match current state.
        """
        if isinstance(from_state, str):
            from_state = LoopState(from_state)
        if isinstance(to_state, str):
            to_state = LoopState(to_state)

        async with self._lock:
            start_time = datetime.utcnow()
            context = metadata or {}

            if from_state != self._state:
                record = TransitionRecord(
                    from_state=from_state,
                    to_state=to_state,
                    metadata=context,
                    error=f"Expected state {from_state.value}, got {self._state.value}",
                )
                self._add_history(record)
                raise StateMachineError(
                    f"Cannot transition: expected {from_state.value}, "
                    f"current state is {self._state.value}"
                )

            if not self.can_transition(from_state, to_state):
                record = TransitionRecord(
                    from_state=from_state,
                    to_state=to_state,
                    metadata=context,
                    error=f"Invalid transition: {from_state.value} -> {to_state.value}",
                )
                self._add_history(record)
                raise InvalidTransitionError(
                    f"Invalid transition: {from_state.value} -> {to_state.value}. "
                    f"Valid targets: {[t.value for t in self._valid_transitions.get(from_state, set())]}"
                )

            approved, guard_results = await self._run_guards(from_state, to_state, context)
            if not approved:
                record = TransitionRecord(
                    from_state=from_state,
                    to_state=to_state,
                    guard_results=guard_results,
                    metadata=context,
                    error="Guard blocked transition",
                    duration_ms=(datetime.utcnow() - start_time).total_seconds() * 1000,
                )
                self._add_history(record)
                raise GuardBlockedError(
                    f"Guard blocked transition {from_state.value} -> {to_state.value}"
                )

            await self._run_hooks(from_state, to_state, "before", context)

            old_state = self._state
            self._track_time_in_state()
            self._state = to_state
            self._state_entered_at = datetime.utcnow()
            self._state_entry_data[to_state] = context

            record = TransitionRecord(
                from_state=from_state,
                to_state=to_state,
                guard_results=guard_results,
                metadata=context,
                duration_ms=(datetime.utcnow() - start_time).total_seconds() * 1000,
            )
            self._add_history(record)

            await self._run_hooks(from_state, to_state, "after", context)
            await self._notify_listeners(old_state, to_state, record)

            logger.debug("Transition: %s -> %s (%.1fms)",
                          from_state.value, to_state.value, record.duration_ms)

            return record

    async def force_transition(
        self,
        to_state: Union[LoopState, str],
        reason: str = "force",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> TransitionRecord:
        """Force a transition without checking validity or guards.

        Use sparingly - this bypasses all safety checks.
        """
        if isinstance(to_state, str):
            to_state = LoopState(to_state)

        async with self._lock:
            start_time = datetime.utcnow()
            ctx = dict(metadata or {})
            ctx["force_reason"] = reason

            old_state = self._state
            self._track_time_in_state()
            self._state = to_state
            self._state_entered_at = datetime.utcnow()

            record = TransitionRecord(
                from_state=old_state,
                to_state=to_state,
                metadata=ctx,
                duration_ms=(datetime.utcnow() - start_time).total_seconds() * 1000,
            )
            self._add_history(record)
            await self._notify_listeners(old_state, to_state, record)

            logger.warning("Force transition: %s -> %s (reason: %s)",
                            old_state.value, to_state.value, reason)
            return record

    def _track_time_in_state(self) -> None:
        elapsed = (datetime.utcnow() - self._state_entered_at).total_seconds()
        self._total_time_in_states[self._state.value] = (
            self._total_time_in_states.get(self._state.value, 0.0) + elapsed
        )

    def _add_history(self, record: TransitionRecord) -> None:
        if self._enable_history:
            self._history.append(record)
            if len(self._history) > self._max_history:
                self._history = self._history[-self._max_history:]

    def get_time_in_state(self, state: Union[LoopState, str]) -> float:
        """Get total time spent in a given state (seconds)."""
        if isinstance(state, str):
            state = LoopState(state)
        return self._total_time_in_states.get(state.value, 0.0)

    def get_state_entry_data(self, state: Union[LoopState, str]) -> Dict[str, Any]:
        """Get metadata from when we last entered a state."""
        if isinstance(state, str):
            state = LoopState(state)
        return dict(self._state_entry_data.get(state, {}))

    def get_history_since(self, since: datetime) -> List[TransitionRecord]:
        """Get transitions that occurred since a given datetime."""
        return [r for r in self._history if r.timestamp >= since]

    def get_transitions_for(self, state: LoopState) -> List[TransitionRecord]:
        """Get all transitions involving a specific state."""
        return [
            r for r in self._history
            if r.from_state == state or r.to_state == state
        ]

    def reset(self, new_state: LoopState = LoopState.IDLE) -> None:
        """Reset the state machine to a given state, clearing history."""
        self._state = new_state
        self._history.clear()
        self._state_entered_at = datetime.utcnow()
        self._total_time_in_states = {s.value: 0.0 for s in LoopState}
        self._state_entry_data.clear()
        logger.info("State machine reset to %s", new_state.value)

    def snapshot(self) -> Dict[str, Any]:
        """Create a serializable snapshot of the current state."""
        return {
            "current_state": self._state.value,
            "history": [r.to_dict() for r in self._history],
            "time_in_states": dict(self._total_time_in_states),
            "state_entry_data": {
                k.value: v for k, v in self._state_entry_data.items()
            },
            "valid_transitions": self.get_valid_transitions(),
            "snapshot_time": datetime.utcnow().isoformat(),
        }

    def restore(self, snapshot: Dict[str, Any]) -> None:
        """Restore state from a snapshot."""
        state_str = snapshot.get("current_state", "idle")
        self._state = LoopState(state_str)
        self._history = [
            TransitionRecord(
                transition_id=r.get("transition_id", uuid.uuid4().hex[:12]),
                from_state=LoopState(r["from_state"]),
                to_state=LoopState(r["to_state"]),
                timestamp=datetime.fromisoformat(r["timestamp"]),
                guard_results=r.get("guard_results", []),
                metadata=r.get("metadata", {}),
                error=r.get("error"),
                duration_ms=r.get("duration_ms", 0.0),
            )
            for r in snapshot.get("history", [])
        ]
        self._total_time_in_states = snapshot.get("time_in_states", {})
        entry_data = snapshot.get("state_entry_data", {})
        self._state_entry_data = {
            LoopState(k): v for k, v in entry_data.items()
        }
        self._state_entered_at = datetime.utcnow()
        logger.info("State machine restored to %s", self._state.value)

    def to_json(self) -> str:
        """Serialize the state machine to JSON."""
        return json.dumps(self.snapshot(), indent=2, default=str)

    def from_json(self, json_str: str) -> None:
        """Restore the state machine from a JSON string."""
        self.restore(json.loads(json_str))

    def get_statistics(self) -> Dict[str, Any]:
        """Get statistics about state transitions."""
        transition_counts: Dict[str, int] = {}
        for record in self._history:
            key = f"{record.from_state.value}->{record.to_state.value}"
            transition_counts[key] = transition_counts.get(key, 0) + 1

        guard_blocks = sum(
            1 for r in self._history if r.error == "Guard blocked transition"
        )
        avg_duration = (
            sum(r.duration_ms for r in self._history) / len(self._history)
            if self._history else 0.0
        )

        return {
            "current_state": self._state.value,
            "total_transitions": len(self._history),
            "transition_counts": transition_counts,
            "guard_blocks": guard_blocks,
            "average_duration_ms": round(avg_duration, 2),
            "time_in_states": dict(self._total_time_in_states),
            "unique_states_visited": len(set(
                r.to_state for r in self._history
            )) | {self._state},
        }

    def validate(self) -> List[str]:
        """Validate the state machine configuration. Returns list of issues."""
        issues: List[str] = []
        all_states = set(LoopState)
        for state, targets in self._valid_transitions.items():
            for target in targets:
                if state not in all_states:
                    issues.append(f"Unknown source state in transitions: {state}")
                if target not in all_states:
                    issues.append(f"Unknown target state in transitions: {target}")

        unreachable = all_states - {r.to_state for r in self._history} - {self._state}
        if unreachable and self._history:
            issues.append(f"States never visited: {[s.value for s in unreachable]}")

        return issues

    def __repr__(self) -> str:
        return (
            f"LoopStateMachine(state={self._state.value}, "
            f"transitions={len(self._history)})"
        )


class AsyncGuardBuilder:
    """Builder for creating async guard functions with common patterns."""

    @staticmethod
    def min_time_in_state(seconds: float) -> GuardFunction:
        """Guard that requires minimum time in the current state."""
        async def guard(from_state: LoopState, to_state: LoopState, ctx: Dict[str, Any]) -> bool:
            min_time = ctx.get("min_time_in_state", seconds)
            entered_at = ctx.get("state_entered_at")
            if entered_at is None:
                return True
            if isinstance(entered_at, str):
                entered_at = datetime.fromisoformat(entered_at)
            elapsed = (datetime.utcnow() - entered_at).total_seconds()
            return elapsed >= min_time
        return GuardFunction(
            name=f"min_time_{seconds}s",
            func=guard,
            description=f"Require at least {seconds}s in current state",
        )

    @staticmethod
    def max_consecutive_errors(threshold: int) -> GuardFunction:
        """Guard that blocks transitions after too many consecutive errors."""
        async def guard(from_state: LoopState, to_state: LoopState, ctx: Dict[str, Any]) -> bool:
            if to_state != LoopState.ERROR:
                return True
            consecutive = ctx.get("consecutive_errors", 0)
            return consecutive < threshold
        return GuardFunction(
            name=f"max_errors_{threshold}",
            func=guard,
            description=f"Block after {threshold} consecutive errors",
        )

    @staticmethod
    def require_metadata_keys(*keys: str) -> GuardFunction:
        """Guard that requires specific keys in transition metadata."""
        async def guard(from_state: LoopState, to_state: LoopState, ctx: Dict[str, Any]) -> bool:
            return all(k in ctx for k in keys)
        return GuardFunction(
            name=f"require_keys_{len(keys)}",
            func=guard,
            description=f"Require metadata keys: {', '.join(keys)}",
        )

    @staticmethod
    def custom(
        name: str,
        func: Callable[[LoopState, LoopState, Dict[str, Any]], Awaitable[bool]],
        priority: int = 0,
    ) -> GuardFunction:
        """Create a custom guard function."""
        return GuardFunction(name=name, func=func, priority=priority)
