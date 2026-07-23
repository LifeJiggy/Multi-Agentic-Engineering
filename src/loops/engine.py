"""Core loop engine for the Multi-Agent Engineering System.

Provides the LoopEngine that runs step functions until termination,
emits events at each step, enforces timeouts, and supports graceful
shutdown. The engine integrates with the state machine, checkpoint
manager, observer, cost tracker, and policy system.
"""

from __future__ import annotations

import asyncio
import logging
import signal
import time
import uuid
from concurrent.futures import TimeoutError as FuturesTimeoutError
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
    Protocol,
    Sequence,
    Tuple,
    TypeVar,
    Union,
    runtime_checkable,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")


class LoopTerminationReason(Enum):
    """Reason the loop terminated."""
    COMPLETED = "completed"
    MAX_ITERATIONS = "max_iterations"
    TIMEOUT = "timeout"
    BUDGET_EXCEEDED = "budget_exceeded"
    USER_ABORT = "user_abort"
    ERROR = "error"
    STEP_CONDITION = "step_condition"


class StepResult(Enum):
    """Result of a single step execution."""
    CONTINUE = "continue"
    STOP = "stop"
    PAUSE = "pause"
    CHECKPOINT = "checkpoint"
    ERROR = "error"


@dataclass
class StepOutcome:
    """Outcome of a single loop step."""
    iteration: int
    result: StepResult
    state: Dict[str, Any]
    elapsed_ms: float
    token_usage: Optional[Dict[str, int]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    timestamp: datetime = field(default_factory=datetime.utcnow)


@dataclass
class LoopResult:
    """Final result of a loop execution."""
    loop_id: str
    termination_reason: LoopTerminationReason
    final_state: Dict[str, Any]
    total_iterations: int
    total_elapsed_ms: float
    step_outcomes: List[StepOutcome] = field(default_factory=list)
    checkpoints_created: int = 0
    errors: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=datetime.utcnow)

    @property
    def success(self) -> bool:
        return self.termination_reason == LoopTerminationReason.COMPLETED

    @property
    def avg_step_ms(self) -> float:
        if not self.step_outcomes:
            return 0.0
        return sum(s.elapsed_ms for s in self.step_outcomes) / len(self.step_outcomes)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "loop_id": self.loop_id,
            "termination_reason": self.termination_reason.value,
            "final_state": self.final_state,
            "total_iterations": self.total_iterations,
            "total_elapsed_ms": self.total_elapsed_ms,
            "avg_step_ms": self.avg_step_ms,
            "checkpoints_created": self.checkpoints_created,
            "errors": self.errors,
            "success": self.success,
            "metadata": self.metadata,
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass
class LoopConfig:
    """Configuration for the loop engine."""
    loop_id: Optional[str] = None
    max_iterations: int = 100
    timeout_seconds: float = 600.0
    checkpoint_interval: int = 5
    step_timeout_seconds: float = 60.0
    token_budget: int = 500000
    time_budget_seconds: float = 600.0
    pause_on_error: bool = False
    auto_checkpoint: bool = True
    emit_events: bool = True
    debug_mode: bool = False


class StepFunction(Protocol):
    """Protocol for a loop step function."""
    async def __call__(self, state: Dict[str, Any], iteration: int) -> Tuple[StepResult, Dict[str, Any]]:
        """Execute one iteration. Returns (result, new_state)."""
        ...


class TerminationCondition(Protocol):
    """Protocol for a termination condition check."""
    def __call__(self, state: Dict[str, Any], iteration: int) -> bool:
        """Return True if the loop should terminate."""
        ...


@runtime_checkable
class LoopEventHandler(Protocol):
    """Protocol for loop event handlers."""
    async def on_step_start(self, loop_id: str, iteration: int, state: Dict[str, Any]) -> None: ...
    async def on_step_end(self, loop_id: str, outcome: StepOutcome) -> None: ...
    async def on_checkpoint(self, loop_id: str, checkpoint_id: str) -> None: ...
    async def on_error(self, loop_id: str, iteration: int, error: Exception) -> None: ...
    async def on_state_change(self, loop_id: str, old_state: str, new_state: str) -> None: ...
    async def on_loop_start(self, loop_id: str) -> None: ...
    async def on_loop_end(self, loop_id: str, result: LoopResult) -> None: ...


class SimpleEventHandler:
    """Simple event handler using callbacks."""
    def __init__(self) -> None:
        self._callbacks: Dict[str, List[Callable[..., Awaitable[None]]]] = {}
        for name in ("on_step_start", "on_step_end", "on_checkpoint",
                      "on_error", "on_state_change", "on_loop_start", "on_loop_end"):
            self._callbacks[name] = []

    def on(self, event: str, callback: Callable[..., Awaitable[None]]) -> None:
        if event in self._callbacks:
            self._callbacks[event].append(callback)

    async def on_step_start(self, loop_id: str, iteration: int, state: Dict[str, Any]) -> None:
        for cb in self._callbacks.get("on_step_start", []):
            await cb(loop_id, iteration, state)

    async def on_step_end(self, loop_id: str, outcome: StepOutcome) -> None:
        for cb in self._callbacks.get("on_step_end", []):
            await cb(loop_id, outcome)

    async def on_checkpoint(self, loop_id: str, checkpoint_id: str) -> None:
        for cb in self._callbacks.get("on_checkpoint", []):
            await cb(loop_id, checkpoint_id)

    async def on_error(self, loop_id: str, iteration: int, error: Exception) -> None:
        for cb in self._callbacks.get("on_error", []):
            await cb(loop_id, iteration, error)

    async def on_state_change(self, loop_id: str, old_state: str, new_state: str) -> None:
        for cb in self._callbacks.get("on_state_change", []):
            await cb(loop_id, old_state, new_state)

    async def on_loop_start(self, loop_id: str) -> None:
        for cb in self._callbacks.get("on_loop_start", []):
            await cb(loop_id)

    async def on_loop_end(self, loop_id: str, result: LoopResult) -> None:
        for cb in self._callbacks.get("on_loop_end", []):
            await cb(loop_id, result)


class LoopEngine:
    """Core loop engine that runs a step function until termination.

    The engine manages the lifecycle of a loop: starting, stepping,
    checkpointing, pausing, resuming, and stopping. It integrates with
    policies, observers, and cost trackers through pluggable hooks.

    Usage::

        engine = LoopEngine(config=LoopConfig(max_iterations=10))
        result = await engine.run(my_step_function, initial_state)
    """

    def __init__(
        self,
        config: Optional[LoopConfig] = None,
        policies: Optional[List[Any]] = None,
        observer: Optional[Any] = None,
        cost_tracker: Optional[Any] = None,
        checkpoint_manager: Optional[Any] = None,
        state_machine: Optional[Any] = None,
    ) -> None:
        self._config = config or LoopConfig()
        self._loop_id = self._config.loop_id or f"loop-{uuid.uuid4().hex[:12]}"
        self._policies = policies or []
        self._observer = observer
        self._cost_tracker = cost_tracker
        self._checkpoint_manager = checkpoint_manager
        self._state_machine = state_machine

        self._state: Dict[str, Any] = {}
        self._iteration = 0
        self._running = False
        self._paused = False
        self._shutdown_requested = False
        self._start_time: Optional[float] = None
        self._step_outcomes: List[StepOutcome] = []
        self._errors: List[str] = []
        self._checkpoints_created = 0
        self._event_handlers: List[LoopEventHandler] = []
        self._simple_handler = SimpleEventHandler()
        self._lock = asyncio.Lock()

        self._setup_signal_handlers()

    @property
    def loop_id(self) -> str:
        return self._loop_id

    @property
    def iteration(self) -> int:
        return self._iteration

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_paused(self) -> bool:
        return self._paused

    @property
    def config(self) -> LoopConfig:
        return self._config

    def add_event_handler(self, handler: LoopEventHandler) -> None:
        self._event_handlers.append(handler)

    def on(self, event: str, callback: Callable[..., Awaitable[None]]) -> None:
        self._simple_handler.on(event, callback)

    def add_policy(self, policy: Any) -> None:
        self._policies.append(policy)

    def _setup_signal_handlers(self) -> None:
        try:
            loop = asyncio.get_event_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    loop.add_signal_handler(sig, self._handle_signal)
                except NotImplementedError:
                    pass
        except RuntimeError:
            pass

    def _handle_signal(self) -> None:
        logger.info("Loop %s received shutdown signal", self._loop_id)
        self._shutdown_requested = True

    async def _emit_event(self, event_type: str, **kwargs: Any) -> None:
        if not self._config.emit_events:
            return
        for handler in self._event_handlers:
            try:
                method = getattr(handler, event_type, None)
                if method and asyncio.iscoroutinefunction(method):
                    await method(**kwargs)
            except Exception as e:
                logger.error("Event handler error on %s: %s", event_type, e)

    async def _call_observer(self, method_name: str, *args: Any) -> None:
        """Call an observer method, handling both sync and async."""
        if not self._observer or not hasattr(self._observer, method_name):
            return
        method = getattr(self._observer, method_name)
        if asyncio.iscoroutinefunction(method):
            await method(*args)
        else:
            method(*args)

    async def _notify_step_start(self) -> None:
        await self._emit_event("on_step_start", loop_id=self._loop_id,
                               iteration=self._iteration, state=self._state)
        await self._call_observer("on_step_start", self._loop_id, self._iteration, self._state)

    async def _notify_step_end(self, outcome: StepOutcome) -> None:
        await self._emit_event("on_step_end", loop_id=self._loop_id, outcome=outcome)
        await self._call_observer("on_step_end", self._loop_id, outcome)

    async def _notify_error(self, iteration: int, error: Exception) -> None:
        await self._emit_event("on_error", loop_id=self._loop_id,
                               iteration=iteration, error=error)
        await self._call_observer("on_error", self._loop_id, iteration, error)

    async def _notify_checkpoint(self, checkpoint_id: str) -> None:
        await self._emit_event("on_checkpoint", loop_id=self._loop_id,
                               checkpoint_id=checkpoint_id)
        await self._call_observer("on_checkpoint", self._loop_id, checkpoint_id)

    async def _run_policies(self, phase: str, context: Dict[str, Any]) -> Dict[str, Any]:
        """Run all policies for a given phase and return merged context."""
        merged = dict(context)
        for policy in self._policies:
            hook_name = f"on_{phase}"
            hook = getattr(policy, hook_name, None)
            if hook and callable(hook):
                try:
                    if asyncio.iscoroutinefunction(hook):
                        result = await hook(**merged)
                    else:
                        result = hook(**merged)
                    if isinstance(result, dict):
                        merged.update(result)
                except Exception as e:
                    logger.warning("Policy %s.%s error: %s", type(policy).__name__, hook_name, e)
        return merged

    async def _check_budget(self) -> Optional[str]:
        """Check if any budget is exceeded. Returns reason or None."""
        if self._cost_tracker and hasattr(self._cost_tracker, "is_over_budget"):
            if self._cost_tracker.is_over_budget():
                return "Token budget exceeded"
        elapsed = time.time() - (self._start_time or time.time())
        if elapsed > self._config.time_budget_seconds:
            return "Time budget exceeded"
        return None

    async def _should_auto_checkpoint(self) -> bool:
        if not self._config.auto_checkpoint or not self._checkpoint_manager:
            return False
        if self._config.checkpoint_interval <= 0:
            return False
        return self._iteration % self._config.checkpoint_interval == 0

    async def _create_checkpoint(self) -> Optional[str]:
        if not self._checkpoint_manager:
            return None
        try:
            if hasattr(self._checkpoint_manager, "save"):
                cp = await self._checkpoint_manager.save(
                    loop_id=self._loop_id,
                    iteration=self._iteration,
                    state=self._state,
                    metadata={"step_outcomes_count": len(self._step_outcomes)},
                )
                cp_id = cp.checkpoint_id if hasattr(cp, "checkpoint_id") else str(uuid.uuid4())
                self._checkpoints_created += 1
                await self._notify_checkpoint(cp_id)
                logger.info("Checkpoint %s created at iteration %d", cp_id, self._iteration)
                return cp_id
        except Exception as e:
            logger.error("Checkpoint creation failed: %s", e)
        return None

    async def _apply_step_timeout(self, coro: Awaitable[StepOutcome]) -> StepOutcome:
        if self._config.step_timeout_seconds > 0:
            try:
                return await asyncio.wait_for(coro, timeout=self._config.step_timeout_seconds)
            except (asyncio.TimeoutError, FuturesTimeoutError):
                return StepOutcome(
                    iteration=self._iteration,
                    result=StepResult.ERROR,
                    state=self._state,
                    elapsed_ms=self._config.step_timeout_seconds * 1000,
                    error="Step timeout exceeded",
                )
        return await coro

    def _check_termination_conditions(self, conditions: Optional[List[TerminationCondition]]) -> bool:
        if not conditions:
            return False
        return any(c(self._state, self._iteration) for c in conditions)

    def _check_max_iterations(self) -> bool:
        return self._iteration >= self._config.max_iterations

    async def run(
        self,
        step_fn: StepFunction,
        initial_state: Optional[Dict[str, Any]] = None,
        termination_conditions: Optional[List[TerminationCondition]] = None,
    ) -> LoopResult:
        """Run the loop engine with the given step function.

        Args:
            step_fn: Async function that takes (state, iteration) and returns
                (StepResult, new_state).
            initial_state: Starting state dict. Defaults to empty dict.
            termination_conditions: Additional conditions to check each iteration.

        Returns:
            LoopResult with final state and metadata.
        """
        self._state = dict(initial_state or {})
        self._iteration = 0
        self._running = True
        self._paused = False
        self._shutdown_requested = False
        self._start_time = time.time()
        self._step_outcomes = []
        self._errors = []
        self._checkpoints_created = 0

        if self._state_machine and hasattr(self._state_machine, "transition"):
            await self._state_machine.transition("idle", "running")

        await self._emit_event("on_loop_start", loop_id=self._loop_id)
        await self._call_observer("on_loop_start", self._loop_id)

        logger.info("Loop %s started (max_iter=%d, timeout=%.0fs)",
                     self._loop_id, self._config.max_iterations, self._config.timeout_seconds)

        termination_reason = LoopTerminationReason.COMPLETED

        try:
            while self._running:
                if self._shutdown_requested:
                    termination_reason = LoopTerminationReason.USER_ABORT
                    logger.info("Loop %s: shutdown requested", self._loop_id)
                    break

                if self._check_max_iterations():
                    termination_reason = LoopTerminationReason.MAX_ITERATIONS
                    logger.info("Loop %s: max iterations reached (%d)",
                                self._loop_id, self._config.max_iterations)
                    break

                elapsed = time.time() - self._start_time
                if elapsed > self._config.timeout_seconds:
                    termination_reason = LoopTerminationReason.TIMEOUT
                    logger.info("Loop %s: timeout exceeded (%.1fs)",
                                self._loop_id, self._config.timeout_seconds)
                    break

                budget_reason = await self._check_budget()
                if budget_reason:
                    termination_reason = LoopTerminationReason.BUDGET_EXCEEDED
                    logger.info("Loop %s: %s", self._loop_id, budget_reason)
                    break

                if self._check_termination_conditions(termination_conditions):
                    termination_reason = LoopTerminationReason.STEP_CONDITION
                    logger.info("Loop %s: termination condition met", self._loop_id)
                    break

                await self._notify_step_start()

                step_start = time.time()
                error_msg: Optional[str] = None
                result = StepResult.CONTINUE

                try:
                    pre_ctx = await self._run_policies("step_pre", {
                        "state": self._state,
                        "iteration": self._iteration,
                    })
                    self._state = pre_ctx.get("state", self._state)

                    result, new_state = await self._apply_step_timeout(
                        asyncio.ensure_future(step_fn(self._state, self._iteration))
                    )
                    self._state = new_state

                    post_ctx = await self._run_policies("step_post", {
                        "state": self._state,
                        "iteration": self._iteration,
                        "result": result,
                    })
                    self._state = post_ctx.get("state", self._state)
                    result = post_ctx.get("result", result)

                except Exception as e:
                    result = StepResult.ERROR
                    error_msg = str(e)
                    self._errors.append(f"Iteration {self._iteration}: {e}")
                    logger.error("Loop %s step %d error: %s", self._loop_id, self._iteration, e)
                    await self._notify_error(self._iteration, e)

                    error_ctx = await self._run_policies("error", {
                        "state": self._state,
                        "iteration": self._iteration,
                        "error": e,
                    })
                    retry_decision = error_ctx.get("retry", False)
                    if retry_decision:
                        self._iteration += 1
                        continue

                step_ms = (time.time() - step_start) * 1000
                outcome = StepOutcome(
                    iteration=self._iteration,
                    result=result,
                    state=self._state,
                    elapsed_ms=step_ms,
                    error=error_msg,
                )
                self._step_outcomes.append(outcome)
                await self._notify_step_end(outcome)

                if result == StepResult.STOP:
                    termination_reason = LoopTerminationReason.COMPLETED
                    logger.info("Loop %s: step signaled STOP at iteration %d",
                                self._loop_id, self._iteration)
                    break

                if result == StepResult.PAUSE:
                    self._paused = True
                    if self._state_machine and hasattr(self._state_machine, "transition"):
                        await self._state_machine.transition("running", "paused")
                    logger.info("Loop %s: paused at iteration %d", self._loop_id, self._iteration)
                    while self._paused and not self._shutdown_requested:
                        await asyncio.sleep(0.1)
                    if self._shutdown_requested:
                        termination_reason = LoopTerminationReason.USER_ABORT
                        break
                    self._paused = False
                    if self._state_machine and hasattr(self._state_machine, "transition"):
                        await self._state_machine.transition("paused", "running")

                if result == StepResult.ERROR:
                    if self._config.pause_on_error:
                        self._paused = True
                        logger.warning("Loop %s: paused on error at iteration %d",
                                       self._loop_id, self._iteration)
                        while self._paused and not self._shutdown_requested:
                            await asyncio.sleep(0.1)
                    else:
                        termination_reason = LoopTerminationReason.ERROR
                        break

                if await self._should_auto_checkpoint():
                    await self._create_checkpoint()

                self._iteration += 1

        except asyncio.CancelledError:
            termination_reason = LoopTerminationReason.USER_ABORT
            logger.info("Loop %s: cancelled", self._loop_id)
        except Exception as e:
            termination_reason = LoopTerminationReason.ERROR
            self._errors.append(f"Fatal: {e}")
            logger.error("Loop %s fatal error: %s", self._loop_id, e)

        self._running = False
        total_elapsed = (time.time() - self._start_time) * 1000 if self._start_time else 0

        if self._state_machine and hasattr(self._state_machine, "transition"):
            current = getattr(self._state_machine, "current_state", "running")
            if termination_reason == LoopTerminationReason.COMPLETED:
                target = "completed"
            elif termination_reason == LoopTerminationReason.ERROR:
                target = "error"
            else:
                target = "aborted"
            try:
                await self._state_machine.transition(current, target)
            except Exception:
                pass

        loop_result = LoopResult(
            loop_id=self._loop_id,
            termination_reason=termination_reason,
            final_state=self._state,
            total_iterations=self._iteration,
            total_elapsed_ms=total_elapsed,
            step_outcomes=self._step_outcomes,
            checkpoints_created=self._checkpoints_created,
            errors=self._errors,
        )

        await self._emit_event("on_loop_end", loop_id=self._loop_id, result=loop_result)
        await self._call_observer("on_loop_end", self._loop_id, loop_result)

        logger.info("Loop %s finished: reason=%s, iterations=%d, elapsed=%.0fms",
                     self._loop_id, termination_reason.value, self._iteration, total_elapsed)

        return loop_result

    def request_shutdown(self) -> None:
        """Request graceful shutdown of the loop."""
        self._shutdown_requested = True
        logger.info("Shutdown requested for loop %s", self._loop_id)

    def pause(self) -> None:
        """Request the loop to pause after the current step."""
        self._paused = True
        logger.info("Pause requested for loop %s", self._loop_id)

    def resume(self) -> None:
        """Resume a paused loop."""
        if self._paused:
            self._paused = False
            logger.info("Loop %s resumed", self._loop_id)

    async def run_from_checkpoint(
        self,
        step_fn: StepFunction,
        checkpoint: Any,
        termination_conditions: Optional[List[TerminationCondition]] = None,
    ) -> LoopResult:
        """Resume a loop from a previously saved checkpoint.

        Args:
            step_fn: The step function to continue executing.
            checkpoint: Checkpoint object with state and iteration info.
            termination_conditions: Optional termination conditions.

        Returns:
            LoopResult from the resumed execution.
        """
        if hasattr(checkpoint, "state"):
            self._state = dict(checkpoint.state)
        elif isinstance(checkpoint, dict):
            self._state = dict(checkpoint.get("state", {}))
        else:
            raise ValueError("Checkpoint must have a 'state' attribute or key")

        if hasattr(checkpoint, "iteration"):
            self._iteration = checkpoint.iteration
        elif isinstance(checkpoint, dict):
            self._iteration = checkpoint.get("iteration", 0)

        logger.info("Loop %s resuming from checkpoint at iteration %d",
                     self._loop_id, self._iteration)

        if self._checkpoint_manager and hasattr(self._checkpoint_manager, "restore"):
            await self._checkpoint_manager.restore(checkpoint)

        return await self.run(step_fn, self._state, termination_conditions)

    async def stop(self) -> LoopResult:
        """Stop the loop and return the current result."""
        self._running = False
        self._shutdown_requested = True

        total_elapsed = (time.time() - self._start_time) * 1000 if self._start_time else 0
        return LoopResult(
            loop_id=self._loop_id,
            termination_reason=LoopTerminationReason.USER_ABORT,
            final_state=self._state,
            total_iterations=self._iteration,
            total_elapsed_ms=total_elapsed,
            step_outcomes=self._step_outcomes,
            checkpoints_created=self._checkpoints_created,
            errors=self._errors,
        )

    def get_step_history(self) -> List[StepOutcome]:
        """Return the list of step outcomes."""
        return list(self._step_outcomes)

    def get_current_state(self) -> Dict[str, Any]:
        """Return the current loop state."""
        return dict(self._state)

    def set_state(self, state: Dict[str, Any]) -> None:
        """Replace the current loop state."""
        self._state = dict(state)

    def update_state(self, updates: Dict[str, Any]) -> None:
        """Merge updates into the current loop state."""
        self._state.update(updates)

    def get_summary(self) -> Dict[str, Any]:
        """Return a summary of the loop's current status."""
        elapsed = time.time() - self._start_time if self._start_time else 0
        return {
            "loop_id": self._loop_id,
            "iteration": self._iteration,
            "running": self._running,
            "paused": self._paused,
            "elapsed_seconds": round(elapsed, 2),
            "steps_completed": len(self._step_outcomes),
            "errors": len(self._errors),
            "checkpoints": self._checkpoints_created,
        }


async def run_simple_loop(
    step_fn: StepFunction,
    initial_state: Optional[Dict[str, Any]] = None,
    max_iterations: int = 100,
    timeout_seconds: float = 600.0,
    **kwargs: Any,
) -> LoopResult:
    """Convenience function to run a simple loop without full engine setup.

    Args:
        step_fn: The step function to execute repeatedly.
        initial_state: Starting state dict.
        max_iterations: Maximum number of iterations.
        timeout_seconds: Total timeout in seconds.
        **kwargs: Additional LoopConfig fields.

    Returns:
        LoopResult with final state and metadata.
    """
    config = LoopConfig(
        max_iterations=max_iterations,
        timeout_seconds=timeout_seconds,
        **kwargs,
    )
    engine = LoopEngine(config=config)
    return await engine.run(step_fn, initial_state or {})


async def run_with_retry(
    step_fn: StepFunction,
    initial_state: Optional[Dict[str, Any]] = None,
    max_iterations: int = 100,
    max_retries: int = 3,
    retry_delay: float = 1.0,
    **kwargs: Any,
) -> LoopResult:
    """Run a loop with retry logic on errors.

    Args:
        step_fn: The step function.
        initial_state: Starting state.
        max_iterations: Max iterations.
        max_retries: Max retries per step on error.
        retry_delay: Delay between retries in seconds.
        **kwargs: Additional config fields.

    Returns:
        LoopResult with final state.
    """
    retry_count = 0

    async def resilient_step(state: Dict[str, Any], iteration: int) -> Tuple[StepResult, Dict[str, Any]]:
        nonlocal retry_count
        try:
            result, new_state = await step_fn(state, iteration)
            retry_count = 0
            return result, new_state
        except Exception:
            retry_count += 1
            if retry_count >= max_retries:
                raise
            await asyncio.sleep(retry_delay * (2 ** (retry_count - 1)))
            result, new_state = await step_fn(state, iteration)
            retry_count = 0
            return result, new_state

    config = LoopConfig(max_iterations=max_iterations, **kwargs)
    engine = LoopEngine(config=config)
    return await engine.run(resilient_step, initial_state or {})


def create_loop_factory(
    policies: Optional[List[Any]] = None,
    observer: Optional[Any] = None,
    cost_tracker: Optional[Any] = None,
    checkpoint_manager: Optional[Any] = None,
    default_config: Optional[LoopConfig] = None,
) -> Callable[..., LoopEngine]:
    """Factory function to create pre-configured LoopEngine instances.

    Args:
        policies: Default policies to attach.
        observer: Default observer.
        cost_tracker: Default cost tracker.
        checkpoint_manager: Default checkpoint manager.
        default_config: Default configuration to merge with.

    Returns:
        A factory callable that creates LoopEngine instances.
    """
    def factory(**overrides: Any) -> LoopEngine:
        base = default_config or LoopConfig()
        for key, value in overrides.items():
            if hasattr(base, key):
                setattr(base, key, value)
        return LoopEngine(
            config=base,
            policies=list(policies or []),
            observer=observer,
            cost_tracker=cost_tracker,
            checkpoint_manager=checkpoint_manager,
        )
    return factory
