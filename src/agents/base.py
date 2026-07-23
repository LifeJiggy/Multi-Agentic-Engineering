"""Base agent module for the Multi-Agent Engineering System.

Defines the abstract BaseAgent class with lifecycle hooks, configuration,
state management, event emission, checkpointing, and budget enforcement.
All agent implementations inherit from BaseAgent.
"""

from __future__ import annotations

import abc
import copy
import json
import logging
import time
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum, auto
from pathlib import Path
from typing import (
    Any,
    Callable,
    ClassVar,
    Coroutine,
    Deque,
    Dict,
    Generic,
    List,
    Optional,
    Sequence,
    TypeVar,
    Union,
)
from collections import deque
import threading

logger = logging.getLogger(__name__)

T = TypeVar("T")
R = TypeVar("R")


class AgentState(Enum):
    """Lifecycle states for an agent run."""

    IDLE = auto()
    INITIALIZING = auto()
    THINKING = auto()
    ACTING = auto()
    OBSERVING = auto()
    REFLECTING = auto()
    RECOVERY = auto()
    FINISHING = auto()
    COMPLETED = auto()
    FAILED = auto()
    CANCELLED = auto()

    @property
    def is_terminal(self) -> bool:
        return self in {AgentState.COMPLETED, AgentState.FAILED, AgentState.CANCELLED}

    @property
    def is_active(self) -> bool:
        return not self.is_terminal and self != AgentState.IDLE


@dataclass(frozen=True)
class EventPayload:
    """Immutable event payload emitted by agents."""

    event_type: str
    agent_id: str
    timestamp: float
    data: Dict[str, Any]
    metadata: Dict[str, Any] = field(default_factory=dict)


class EventBus:
    """Thread-safe publish-subscribe event bus for agent events."""

    def __init__(self, max_history: int = 10000) -> None:
        self._subscribers: Dict[str, List[Callable[[EventPayload], None]]] = {}
        self._wildcard_subscribers: List[Callable[[EventPayload], None]] = []
        self._history: Deque[EventPayload] = deque(maxlen=max_history)
        self._lock = threading.Lock()
        self._emit_count: int = 0

    def subscribe(
        self, event_type: str, callback: Callable[[EventPayload], None]
    ) -> None:
        with self._lock:
            if event_type == "*":
                self._wildcard_subscribers.append(callback)
            else:
                self._subscribers.setdefault(event_type, []).append(callback)

    def unsubscribe(
        self, event_type: str, callback: Callable[[EventPayload], None]
    ) -> None:
        with self._lock:
            if event_type == "*":
                self._wildcard_subscribers.remove(callback)
            elif event_type in self._subscribers:
                subs = self._subscribers[event_type]
                if callback in subs:
                    subs.remove(callback)

    def emit(self, payload: EventPayload) -> None:
        with self._lock:
            self._history.append(payload)
            self._emit_count += 1
            handlers = list(self._subscribers.get(payload.event_type, []))
            wildcards = list(self._wildcard_subscribers)

        for handler in handlers:
            try:
                handler(payload)
            except Exception as exc:
                logger.error(
                    "Event handler %s failed for %s: %s",
                    handler.__qualname__,
                    payload.event_type,
                    exc,
                )
        for handler in wildcards:
            try:
                handler(payload)
            except Exception as exc:
                logger.error(
                    "Wildcard handler %s failed: %s", handler.__qualname__, exc
                )

    def history(
        self, event_type: Optional[str] = None, limit: int = 100
    ) -> List[EventPayload]:
        with self._lock:
            events = list(self._history)
        if event_type:
            events = [e for e in events if e.event_type == event_type]
        return events[-limit:]

    @property
    def emit_count(self) -> int:
        return self._emit_count


# Global shared event bus
_default_bus = EventBus()
get_event_bus: Callable[[], EventBus] = lambda: _default_bus


@dataclass
class AgentConfig:
    """Configuration for an agent instance."""

    agent_id: str = ""
    name: str = "unnamed_agent"
    max_steps: int = 50
    max_tokens: int = 100000
    max_time_seconds: float = 600.0
    temperature: float = 0.7
    retry_attempts: int = 3
    retry_delay_seconds: float = 1.0
    checkpoint_interval: int = 10
    checkpoint_dir: Optional[str] = None
    tools: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.agent_id:
            self.agent_id = str(uuid.uuid4())[:12]


@dataclass
class CheckpointData:
    """Serializable agent checkpoint for state persistence and recovery."""

    agent_id: str
    agent_name: str
    state: str
    step: int
    timestamp: str
    conversation_history: List[Dict[str, str]]
    working_memory: Dict[str, Any]
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, default=str)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> CheckpointData:
        return cls(**data)

    @classmethod
    def from_json(cls, json_str: str) -> CheckpointData:
        return cls.from_dict(json.loads(json_str))

    def save(self, path: Union[str, Path]) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(self.to_json(), encoding="utf-8")
        return p

    @classmethod
    def load(cls, path: Union[str, Path]) -> CheckpointData:
        return cls.from_json(Path(path).read_text(encoding="utf-8"))


@dataclass
class AgentResult:
    """Result returned by an agent after execution."""

    agent_id: str
    agent_name: str
    success: bool
    output: Any
    state: AgentState
    steps_taken: int
    tokens_used: int
    elapsed_seconds: float
    error: Optional[str] = None
    checkpoints: List[CheckpointData] = field(default_factory=list)
    events: List[EventPayload] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def summary(self) -> str:
        status = "SUCCESS" if self.success else "FAILED"
        return (
            f"[{status}] {self.agent_name} ({self.agent_id}): "
            f"{self.steps_taken} steps, {self.tokens_used} tokens, "
            f"{self.elapsed_seconds:.2f}s"
        )

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["state"] = self.state.name
        return d


class BudgetEnforcer:
    """Enforces token and time budgets for agent execution."""

    def __init__(
        self,
        max_tokens: int = 100000,
        max_time_seconds: float = 600.0,
        agent_id: str = "",
    ) -> None:
        self.max_tokens = max_tokens
        self.max_time_seconds = max_time_seconds
        self.agent_id = agent_id
        self._tokens_used = 0
        self._start_time: Optional[float] = None
        self._step_count = 0

    def start(self) -> None:
        self._start_time = time.monotonic()

    def record_tokens(self, count: int) -> None:
        self._tokens_used += count

    def increment_step(self) -> None:
        self._step_count += 1

    def check_token_budget(self) -> bool:
        return self._tokens_used < self.max_tokens

    def check_time_budget(self) -> bool:
        if self._start_time is None:
            return True
        return (time.monotonic() - self._start_time) < self.max_time_seconds

    def check_step_budget(self, max_steps: int) -> bool:
        return self._step_count < max_steps

    def all_budgets_ok(self, max_steps: int) -> bool:
        return (
            self.check_token_budget()
            and self.check_time_budget()
            and self.check_step_budget(max_steps)
        )

    @property
    def tokens_remaining(self) -> int:
        return max(0, self.max_tokens - self._tokens_used)

    @property
    def elapsed(self) -> float:
        if self._start_time is None:
            return 0.0
        return time.monotonic() - self._start_time

    def report(self) -> Dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "tokens_used": self._tokens_used,
            "tokens_remaining": self.tokens_remaining,
            "token_budget_pct": round(
                self._tokens_used / max(1, self.max_tokens) * 100, 2
            ),
            "elapsed_seconds": round(self.elapsed, 3),
            "time_budget_pct": round(
                self.elapsed / max(0.1, self.max_time_seconds) * 100, 2
            ),
            "steps_taken": self._step_count,
        }


class BaseAgent(abc.ABC):
    """Abstract base class for all agents.

    Provides lifecycle hooks (init, think, act, observe, finish),
    event emission, checkpoint support, and budget enforcement.
    Subclasses must implement at minimum `think` and `act`.
    """

    def __init__(
        self,
        config: Optional[AgentConfig] = None,
        event_bus: Optional[EventBus] = None,
    ) -> None:
        self._config = config or AgentConfig()
        self._event_bus = event_bus or get_event_bus()
        self._state = AgentState.IDLE
        self._step = 0
        self._tokens_used = 0
        self._conversation_history: List[Dict[str, str]] = []
        self._working_memory: Dict[str, Any] = {}
        self._checkpoints: List[CheckpointData] = []
        self._start_time: Optional[float] = None
        self._budget = BudgetEnforcer(
            max_tokens=self._config.max_tokens,
            max_time_seconds=self._config.max_time_seconds,
            agent_id=self._config.agent_id,
        )
        self._events: List[EventPayload] = []
        self._logger = logging.getLogger(
            f"agents.{self._config.name}.{self._config.agent_id}"
        )

    @property
    def config(self) -> AgentConfig:
        return self._config

    @property
    def state(self) -> AgentState:
        return self._state

    @property
    def step(self) -> int:
        return self._step

    @property
    def conversation_history(self) -> List[Dict[str, str]]:
        return list(self._conversation_history)

    @property
    def working_memory(self) -> Dict[str, Any]:
        return dict(self._working_memory)

    def _emit_event(self, event_type: str, data: Optional[Dict[str, Any]] = None) -> None:
        payload = EventPayload(
            event_type=event_type,
            agent_id=self._config.agent_id,
            timestamp=time.time(),
            data=data or {},
            metadata={"step": self._step, "state": self._state.name},
        )
        self._events.append(payload)
        self._event_bus.emit(payload)

    def _transition(self, new_state: AgentState) -> None:
        old = self._state
        self._state = new_state
        self._emit_event(
            "state_transition",
            {"from": old.name, "to": new_state.name},
        )
        self._logger.debug("State: %s -> %s", old.name, new_state.name)

    def _add_to_history(self, role: str, content: str) -> None:
        self._conversation_history.append({"role": role, "content": content})

    def _checkpoint(self) -> CheckpointData:
        cp = CheckpointData(
            agent_id=self._config.agent_id,
            agent_name=self._config.name,
            state=self._state.name,
            step=self._step,
            timestamp=datetime.now(timezone.utc).isoformat(),
            conversation_history=copy.deepcopy(self._conversation_history),
            working_memory=copy.deepcopy(self._working_memory),
        )
        self._checkpoints.append(cp)
        if self._config.checkpoint_dir:
            try:
                cp_dir = Path(self._config.checkpoint_dir)
                cp_file = cp_dir / f"{self._config.agent_id}_step{self._step}.json"
                cp.save(cp_file)
            except Exception as exc:
                self._logger.warning("Checkpoint save failed: %s", exc)
        self._emit_event("checkpoint", {"step": self._step})
        return cp

    def _restore_checkpoint(self, checkpoint: CheckpointData) -> None:
        self._state = AgentState(checkpoint.state) if hasattr(AgentState, checkpoint.state) else AgentState.RECOVERY
        self._step = checkpoint.step
        self._conversation_history = copy.deepcopy(checkpoint.conversation_history)
        self._working_memory = copy.deepcopy(checkpoint.working_memory)
        self._emit_event("checkpoint_restored", {"step": self._step})
        self._logger.info("Restored checkpoint at step %d", self._step)

    # --- Lifecycle hooks (subclasses override as needed) ---

    def on_init(self) -> None:
        """Called once before the agent loop starts."""
        pass

    @abc.abstractmethod
    def think(self, observation: str) -> str:
        """Reason about the current state and decide next action.

        Args:
            observation: The latest observation or input.

        Returns:
            A string representing the agent's thought/reasoning.
        """
        ...

    @abc.abstractmethod
    def act(self, thought: str) -> str:
        """Execute an action based on the thought.

        Args:
            thought: The reasoning output from think().

        Returns:
            A string representing the action result.
        """
        ...

    def observe(self, action_result: str) -> str:
        """Process the result of an action and produce an observation.

        Override for custom observation processing. Default returns
        the action result as-is.
        """
        return action_result

    def on_finish(self, result: AgentResult) -> None:
        """Called after the agent loop completes. Override for cleanup."""
        pass

    def on_error(self, error: Exception) -> None:
        """Called when an error occurs during execution. Override for recovery."""
        pass

    def should_continue(self) -> bool:
        """Check if the agent should continue its main loop.

        Override to implement custom termination conditions.
        """
        if self._state.is_terminal:
            return False
        return self._budget.all_budgets_ok(self._config.max_steps)

    # --- Main execution loop ---

    def run(self, initial_input: str, context: Optional[Dict[str, Any]] = None) -> AgentResult:
        """Execute the agent's main loop.

        Args:
            initial_input: The initial prompt or task description.
            context: Optional additional context for the run.

        Returns:
            AgentResult with the output of the agent.
        """
        self._start_time = time.monotonic()
        self._budget.start()
        self._working_memory["context"] = context or {}
        observation = initial_input

        try:
            self._transition(AgentState.INITIALIZING)
            self._emit_event("run_start", {"input": initial_input[:500]})
            self.on_init()
            self._transition(AgentState.THINKING)
        except Exception as exc:
            self._logger.error("Initialization failed: %s", exc)
            return self._make_result(success=False, error=str(exc))

        try:
            while self.should_continue():
                if self._step > 0 and self._step % self._config.checkpoint_interval == 0:
                    self._checkpoint()

                self._budget.increment_step()
                self._step += 1

                try:
                    self._transition(AgentState.THINKING)
                    thought = self.think(observation)
                    self._add_to_history("assistant", thought)
                    self._emit_event("thought", {"content": thought[:500]})
                except Exception as exc:
                    self._logger.error("Think failed at step %d: %s", self._step, exc)
                    self._transition(AgentState.RECOVERY)
                    self.on_error(exc)
                    observation = f"Error during thinking: {exc}"
                    continue

                try:
                    self._transition(AgentState.ACTING)
                    action_result = self.act(thought)
                    self._add_to_history("action", action_result)
                    self._emit_event("action", {"result": action_result[:500]})
                except Exception as exc:
                    self._logger.error("Act failed at step %d: %s", self._step, exc)
                    self._transition(AgentState.RECOVERY)
                    self.on_error(exc)
                    observation = f"Error during action: {exc}"
                    continue

                try:
                    self._transition(AgentState.OBSERVING)
                    observation = self.observe(action_result)
                    self._add_to_history("observation", observation)
                    self._emit_event("observation", {"content": observation[:500]})
                except Exception as exc:
                    self._logger.error("Observe failed at step %d: %s", self._step, exc)
                    observation = f"Error during observation: {exc}"

            self._transition(AgentState.FINISHING)
            self._checkpoint()
            result = self._make_result(success=True, output=observation)
            self._transition(AgentState.COMPLETED)
            self.on_finish(result)
            self._emit_event("run_complete", result.to_dict())
            return result

        except Exception as exc:
            self._logger.error("Fatal error: %s", exc, exc_info=True)
            self._transition(AgentState.FAILED)
            return self._make_result(success=False, error=str(exc))

    def _make_result(
        self,
        success: bool,
        output: Any = None,
        error: Optional[str] = None,
    ) -> AgentResult:
        elapsed = time.monotonic() - self._start_time if self._start_time else 0.0
        return AgentResult(
            agent_id=self._config.agent_id,
            agent_name=self._config.name,
            success=success,
            output=output,
            state=self._state,
            steps_taken=self._step,
            tokens_used=self._budget._tokens_used,
            elapsed_seconds=elapsed,
            error=error,
            checkpoints=list(self._checkpoints),
            events=list(self._events),
            metadata={"budget_report": self._budget.report()},
        )

    def save_checkpoint(self, path: Union[str, Path]) -> Path:
        """Manually save a checkpoint to disk."""
        cp = self._checkpoint()
        return cp.save(path)

    def restore_from_checkpoint(self, path: Union[str, Path]) -> None:
        """Restore agent state from a checkpoint file."""
        cp = CheckpointData.load(path)
        self._restore_checkpoint(cp)

    def cancel(self) -> AgentResult:
        """Cancel the agent run."""
        self._transition(AgentState.CANCELLED)
        return self._make_result(success=False, error="Cancelled by user")

    def get_event_history(
        self,
        event_type: Optional[str] = None,
        limit: int = 50,
    ) -> List[EventPayload]:
        """Return recent events, optionally filtered by type."""
        events = self._events
        if event_type:
            events = [e for e in events if e.event_type == event_type]
        return events[-limit:]

    def get_conversation_text(self) -> str:
        """Return the full conversation history as formatted text."""
        lines = []
        for entry in self._conversation_history:
            role = entry.get("role", "unknown")
            content = entry.get("content", "")
            lines.append(f"[{role.upper()}] {content}")
        return "\n\n".join(lines)

    def update_working_memory(self, key: str, value: Any) -> None:
        """Update a working memory entry."""
        self._working_memory[key] = value

    def get_from_working_memory(self, key: str, default: Any = None) -> Any:
        """Retrieve a value from working memory."""
        return self._working_memory.get(key, default)

    def clear_working_memory(self) -> None:
        """Clear all working memory entries."""
        self._working_memory.clear()

    def get_status_summary(self) -> Dict[str, Any]:
        """Return a comprehensive status summary."""
        elapsed = time.monotonic() - self._start_time if self._start_time else 0.0
        return {
            "agent_id": self._config.agent_id,
            "agent_name": self._config.name,
            "state": self._state.name,
            "step": self._step,
            "tokens_used": self._budget._tokens_used,
            "tokens_remaining": self._budget.tokens_remaining,
            "elapsed_seconds": round(elapsed, 3),
            "event_count": len(self._events),
            "checkpoint_count": len(self._checkpoints),
            "memory_keys": list(self._working_memory.keys()),
        }

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}(id={self._config.agent_id!r}, "
            f"name={self._config.name!r}, state={self._state.name}, "
            f"step={self._step})"
        )
