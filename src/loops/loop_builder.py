"""Fluent builder for constructing loop configurations.

Provides LoopBuilder with a chainable API for assembling LoopEngine
instances with policies, observers, checkpoints, cost budgets, and
termination conditions — all without imperative boilerplate.

Usage::

    result = await (
        LoopBuilder()
        .with_name("research-loop")
        .max_iterations(50)
        .timeout(300)
        .token_budget(100_000)
        .cost_budget(5.0)
        .with_policy(RetryPolicy(max_retries=3))
        .with_policy(BudgetPolicy(cost_tracker=tracker))
        .with_observer(observer)
        .with_checkpoint(base_dir="./checkpoints")
        .on_complete(lambda r: print(f"Done: {r.total_iterations} steps"))
        .build_and_run(my_step_fn, initial_state={"x": 0})
    )
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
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

from .checkpoint import CheckpointBackend, CheckpointManager
from .cost_tracker import (
    BudgetConfig,
    LoopCostTracker,
    ModelPricing,
    create_cost_tracker_with_defaults,
)
from .engine import (
    LoopConfig,
    LoopEngine,
    LoopResult,
    StepFunction,
    TerminationCondition,
)
from .observer import EventFilter, LoopObserver
from .state_machine import LoopStateMachine

logger = logging.getLogger(__name__)

T = TypeVar("T")


@dataclass
class LoopSpec:
    """Immutable specification for a loop before it is built."""
    loop_id: Optional[str] = None
    max_iterations: int = 100
    timeout_seconds: float = 600.0
    checkpoint_interval: int = 5
    step_timeout_seconds: float = 60.0
    token_budget: int = 500_000
    cost_budget_usd: float = 10.0
    time_budget_seconds: float = 600.0
    iteration_budget: int = 100
    pause_on_error: bool = False
    auto_checkpoint: bool = True
    emit_events: bool = True
    debug_mode: bool = False
    policies: List[Any] = field(default_factory=list)
    observer: Optional[LoopObserver] = None
    cost_tracker: Optional[LoopCostTracker] = None
    checkpoint_manager: Optional[CheckpointManager] = None
    state_machine: Optional[LoopStateMachine] = None
    model_pricings: List[ModelPricing] = field(default_factory=list)
    termination_conditions: List[TerminationCondition] = field(default_factory=list)
    event_filter: Optional[EventFilter] = None
    on_complete_callbacks: List[Callable[[LoopResult], None]] = field(default_factory=list)
    on_error_callbacks: List[Callable[[Exception, int], None]] = field(default_factory=list)
    on_step_callbacks: List[Callable[[int, Any], None]] = field(default_factory=list)
    custom_config_overrides: Dict[str, Any] = field(default_factory=dict)


class LoopBuilder:
    """Fluent builder for constructing and running loops.

    Chain methods to configure every aspect of a loop, then call
    ``build()`` to get a ``LoopEngine`` or ``build_and_run()`` to
    execute immediately.

    Usage::

        builder = LoopBuilder()
        builder.with_name("my-loop").max_iterations(50).timeout(300)
        engine = builder.build()
        result = await engine.run(step_fn, {})
    """

    def __init__(self, spec: Optional[LoopSpec] = None) -> None:
        self._spec = spec or LoopSpec()

    @property
    def spec(self) -> LoopSpec:
        """Return the current specification (read-only copy)."""
        return LoopSpec(**self._spec.__dict__)

    # -- Identity --

    def with_name(self, name: str) -> LoopBuilder:
        """Set the loop identifier."""
        self._spec.loop_id = name
        return self

    # -- Limits --

    def max_iterations(self, n: int) -> LoopBuilder:
        """Set the maximum number of iterations."""
        self._spec.max_iterations = n
        return self

    def timeout(self, seconds: float) -> LoopBuilder:
        """Set the total loop timeout in seconds."""
        self._spec.timeout_seconds = seconds
        return self

    def step_timeout(self, seconds: float) -> LoopBuilder:
        """Set the per-step timeout in seconds."""
        self._spec.step_timeout_seconds = seconds
        return self

    def iteration_budget(self, n: int) -> LoopBuilder:
        """Set the maximum number of iterations (via cost tracker)."""
        self._spec.iteration_budget = n
        return self

    # -- Budgets --

    def token_budget(self, tokens: int) -> LoopBuilder:
        """Set the total token budget."""
        self._spec.token_budget = tokens
        return self

    def cost_budget(self, usd: float) -> LoopBuilder:
        """Set the total cost budget in USD."""
        self._spec.cost_budget_usd = usd
        return self

    def time_budget(self, seconds: float) -> LoopBuilder:
        """Set the time budget for the cost tracker."""
        self._spec.time_budget_seconds = seconds
        return self

    # -- Checkpointing --

    def checkpoint_interval(self, interval: int) -> LoopBuilder:
        """Set how often to auto-checkpoint (every N iterations)."""
        self._spec.checkpoint_interval = interval
        return self

    def with_checkpoint(
        self,
        backend: CheckpointBackend = CheckpointBackend.JSON,
        base_dir: Optional[str] = None,
        db_path: Optional[str] = None,
        max_checkpoints: int = 50,
        auto_prune: bool = True,
    ) -> LoopBuilder:
        """Configure and attach a CheckpointManager."""
        self._spec.checkpoint_manager = CheckpointManager(
            backend=backend,
            base_dir=base_dir,
            db_path=db_path,
            max_checkpoints=max_checkpoints,
            auto_prune=auto_prune,
        )
        return self

    def attach_checkpoint_manager(self, manager: CheckpointManager) -> LoopBuilder:
        """Attach a pre-configured CheckpointManager."""
        self._spec.checkpoint_manager = manager
        return self

    def auto_checkpoint(self, enabled: bool = True) -> LoopBuilder:
        """Enable or disable auto-checkpointing."""
        self._spec.auto_checkpoint = enabled
        return self

    # -- Policies --

    def with_policy(self, policy: Any) -> LoopBuilder:
        """Add a policy to the execution pipeline."""
        self._spec.policies.append(policy)
        return self

    def with_policies(self, policies: Sequence[Any]) -> LoopBuilder:
        """Add multiple policies at once."""
        self._spec.policies.extend(policies)
        return self

    # -- Observer --

    def with_observer(self, observer: Union[LoopObserver, bool] = True) -> LoopBuilder:
        """Attach an observer. Pass True for a default observer."""
        if isinstance(observer, bool):
            self._spec.observer = LoopObserver(debug_mode=self._spec.debug_mode)
        else:
            self._spec.observer = observer
        return self

    def with_event_filter(self, event_filter: EventFilter) -> LoopBuilder:
        """Configure an event filter on the observer."""
        self._spec.event_filter = event_filter
        if self._spec.observer is None:
            self._spec.observer = LoopObserver(event_filter=event_filter)
        else:
            self._spec.observer._event_filter = event_filter
        return self

    def debug(self, enabled: bool = True) -> LoopBuilder:
        """Enable or disable debug mode."""
        self._spec.debug_mode = enabled
        return self

    # -- Cost Tracker --

    def with_cost_tracker(self, tracker: LoopCostTracker) -> LoopBuilder:
        """Attach a pre-configured cost tracker."""
        self._spec.cost_tracker = tracker
        return self

    def with_model_pricing(self, model: ModelPricing) -> LoopBuilder:
        """Register a model pricing configuration."""
        self._spec.model_pricings.append(model)
        return self

    def with_model_pricings(self, models: Sequence[ModelPricing]) -> LoopBuilder:
        """Register multiple model pricing configurations."""
        self._spec.model_pricings.extend(models)
        return self

    # -- State Machine --

    def with_state_machine(self, sm: LoopStateMachine) -> LoopBuilder:
        """Attach a pre-configured state machine."""
        self._spec.state_machine = sm
        return self

    # -- Termination --

    def with_termination(self, condition: TerminationCondition) -> LoopBuilder:
        """Add a custom termination condition."""
        self._spec.termination_conditions.append(condition)
        return self

    def with_terminations(self, conditions: Sequence[TerminationCondition]) -> LoopBuilder:
        """Add multiple termination conditions."""
        self._spec.termination_conditions.extend(conditions)
        return self

    def until(self, predicate: Callable[[Dict[str, Any], int], bool]) -> LoopBuilder:
        """Add a termination condition from a predicate function."""
        self._spec.termination_conditions.append(predicate)
        return self

    # -- Callbacks --

    def on_complete(self, callback: Callable[[LoopResult], None]) -> LoopBuilder:
        """Register a callback when the loop completes."""
        self._spec.on_complete_callbacks.append(callback)
        return self

    def on_error(self, callback: Callable[[Exception, int], None]) -> LoopBuilder:
        """Register a callback when a step errors."""
        self._spec.on_error_callbacks.append(callback)
        return self

    def on_step(self, callback: Callable[[int, Any], None]) -> LoopBuilder:
        """Register a callback after each step."""
        self._spec.on_step_callbacks.append(callback)
        return self

    # -- Behavior flags --

    def pause_on_error(self, enabled: bool = True) -> LoopBuilder:
        """Pause instead of stopping on error."""
        self._spec.pause_on_error = enabled
        return self

    def emit_events(self, enabled: bool = True) -> LoopBuilder:
        """Enable or disable event emission."""
        self._spec.emit_events = enabled
        return self

    # -- Custom overrides --

    def set(self, key: str, value: Any) -> LoopBuilder:
        """Set an arbitrary config key (escape hatch)."""
        self._spec.custom_config_overrides[key] = value
        return self

    # -- Building --

    def build_config(self) -> LoopConfig:
        """Build the LoopConfig from the spec."""
        config = LoopConfig(
            loop_id=self._spec.loop_id,
            max_iterations=self._spec.max_iterations,
            timeout_seconds=self._spec.timeout_seconds,
            checkpoint_interval=self._spec.checkpoint_interval,
            step_timeout_seconds=self._spec.step_timeout_seconds,
            token_budget=self._spec.token_budget,
            time_budget_seconds=self._spec.time_budget_seconds,
            pause_on_error=self._spec.pause_on_error,
            auto_checkpoint=self._spec.auto_checkpoint,
            emit_events=self._spec.emit_events,
            debug_mode=self._spec.debug_mode,
        )
        for key, value in self._spec.custom_config_overrides.items():
            if hasattr(config, key):
                setattr(config, key, value)
        return config

    def build_cost_tracker(self) -> Optional[LoopCostTracker]:
        """Build the cost tracker from the spec."""
        if self._spec.cost_tracker is not None:
            if self._spec.model_pricings:
                for model in self._spec.model_pricings:
                    self._spec.cost_tracker.register_model(model)
            return self._spec.cost_tracker

        budget = BudgetConfig(
            token_budget=self._spec.token_budget,
            cost_budget_usd=self._spec.cost_budget_usd,
            time_budget_seconds=self._spec.time_budget_seconds,
            iteration_budget=self._spec.iteration_budget,
        )

        if self._spec.model_pricings:
            return LoopCostTracker(budget=budget, models=self._spec.model_pricings)
        return create_cost_tracker_with_defaults(budget=budget)

    def build_observer(self) -> Optional[LoopObserver]:
        """Build the observer from the spec."""
        if self._spec.observer is not None:
            if self._spec.event_filter and self._spec.observer._event_filter is None:
                self._spec.observer._event_filter = self._spec.event_filter
            return self._spec.observer
        if self._spec.debug_mode or self._spec.emit_events:
            return LoopObserver(
                debug_mode=self._spec.debug_mode,
                event_filter=self._spec.event_filter,
            )
        return None

    def build(self) -> LoopEngine:
        """Build the LoopEngine from the current spec."""
        config = self.build_config()
        cost_tracker = self.build_cost_tracker()
        observer = self.build_observer()

        engine = LoopEngine(
            config=config,
            policies=list(self._spec.policies),
            observer=observer,
            cost_tracker=cost_tracker,
            checkpoint_manager=self._spec.checkpoint_manager,
            state_machine=self._spec.state_machine,
        )

        for cb in self._spec.on_complete_callbacks:
            engine.on("on_loop_end", lambda loop_id, result, _cb=cb: _cb(result))
        for cb in self._spec.on_error_callbacks:
            engine.on("on_error", lambda loop_id, iteration, error, _cb=cb: _cb(error, iteration))
        for cb in self._spec.on_step_callbacks:
            engine.on("on_step_end", lambda loop_id, outcome, _cb=cb: _cb(outcome.iteration, outcome))

        return engine

    async def build_and_run(
        self,
        step_fn: StepFunction,
        initial_state: Optional[Dict[str, Any]] = None,
    ) -> LoopResult:
        """Build the engine and run it immediately.

        Args:
            step_fn: The step function to execute.
            initial_state: Starting state dict.

        Returns:
            LoopResult from the execution.
        """
        engine = self.build()
        result = await engine.run(
            step_fn,
            initial_state or {},
            termination_conditions=self._spec.termination_conditions or None,
        )
        for cb in self._spec.on_complete_callbacks:
            try:
                cb(result)
            except Exception as e:
                logger.error("on_complete callback error: %s", e)
        return result

    def clone(self) -> LoopBuilder:
        """Create a copy of this builder with the same spec."""
        return LoopBuilder(spec=self.spec)

    def reset(self) -> LoopBuilder:
        """Reset the builder to defaults."""
        self._spec = LoopSpec()
        return self

    def __repr__(self) -> str:
        return (
            f"LoopBuilder(name={self._spec.loop_id}, "
            f"max_iter={self._spec.max_iterations}, "
            f"policies={len(self._spec.policies)})"
        )


# -- Preset builders --


def build_simple_loop(
    step_fn: StepFunction,
    max_iterations: int = 100,
    timeout: float = 600.0,
    initial_state: Optional[Dict[str, Any]] = None,
) -> LoopResult:
    """Quick helper: build and run a simple loop with one line.

    Args:
        step_fn: The step function.
        max_iterations: Max iterations.
        timeout: Total timeout in seconds.
        initial_state: Starting state.

    Returns:
        LoopResult.
    """
    builder = (
        LoopBuilder()
        .max_iterations(max_iterations)
        .timeout(timeout)
        .emit_events(False)
    )
    return asyncio.get_event_loop().run_until_complete(
        builder.build_and_run(step_fn, initial_state)
    )


def build_observed_loop(
    step_fn: StepFunction,
    max_iterations: int = 100,
    timeout: float = 600.0,
    initial_state: Optional[Dict[str, Any]] = None,
    debug: bool = False,
) -> Tuple[LoopResult, LoopObserver]:
    """Build and run a loop with full observation.

    Returns:
        Tuple of (LoopResult, LoopObserver).
    """
    observer = LoopObserver(debug_mode=debug)
    builder = (
        LoopBuilder()
        .max_iterations(max_iterations)
        .timeout(timeout)
        .with_observer(observer)
        .debug(debug)
    )
    engine = builder.build()
    result = asyncio.get_event_loop().run_until_complete(
        engine.run(step_fn, initial_state or {})
    )
    return result, observer


def build_budgeted_loop(
    step_fn: StepFunction,
    max_iterations: int = 100,
    token_budget: int = 100_000,
    cost_budget: float = 5.0,
    model: Optional[ModelPricing] = None,
    initial_state: Optional[Dict[str, Any]] = None,
) -> Tuple[LoopResult, LoopCostTracker]:
    """Build and run a loop with budget tracking.

    Returns:
        Tuple of (LoopResult, LoopCostTracker).
    """
    builder = (
        LoopBuilder()
        .max_iterations(max_iterations)
        .token_budget(token_budget)
        .cost_budget(cost_budget)
    )
    if model:
        builder.with_model_pricing(model)
    engine = builder.build()
    tracker = engine._cost_tracker
    result = asyncio.get_event_loop().run_until_complete(
        engine.run(step_fn, initial_state or {})
    )
    return result, tracker


def build_resumable_loop(
    step_fn: StepFunction,
    checkpoint_dir: str = "./checkpoints",
    max_iterations: int = 100,
    timeout: float = 600.0,
    initial_state: Optional[Dict[str, Any]] = None,
) -> LoopResult:
    """Build and run a loop with automatic checkpointing for resumability.

    Returns:
        LoopResult.
    """
    builder = (
        LoopBuilder()
        .max_iterations(max_iterations)
        .timeout(timeout)
        .with_checkpoint(base_dir=checkpoint_dir, auto_prune=True)
        .checkpoint_interval(5)
    )
    engine = builder.build()
    return asyncio.get_event_loop().run_until_complete(
        engine.run(step_fn, initial_state or {})
    )


def build_multi_policy_loop(
    step_fn: StepFunction,
    policies: Sequence[Any],
    max_iterations: int = 100,
    timeout: float = 600.0,
    initial_state: Optional[Dict[str, Any]] = None,
) -> LoopResult:
    """Build and run a loop with multiple policies.

    Returns:
        LoopResult.
    """
    builder = (
        LoopBuilder()
        .max_iterations(max_iterations)
        .timeout(timeout)
        .with_policies(policies)
    )
    engine = builder.build()
    return asyncio.get_event_loop().run_until_complete(
        engine.run(step_fn, initial_state or {})
    )


class LoopBuilderChain:
    """Convenience wrapper for building multiple related loops.

    Useful when you need several loops that share configuration.

    Usage::

        chain = LoopBuilderChain()
        chain.shared_observer(observer).shared_cost_tracker(tracker)
        engine1 = chain.named("loop-1").max_iterations(10).build()
        engine2 = chain.named("loop-2").max_iterations(20).build()
    """

    def __init__(self) -> None:
        self._shared_policies: List[Any] = []
        self._shared_observer: Optional[LoopObserver] = None
        self._shared_cost_tracker: Optional[LoopCostTracker] = None
        self._shared_checkpoint_manager: Optional[CheckpointManager] = None
        self._shared_overrides: Dict[str, Any] = {}
        self._builders: List[LoopBuilder] = []

    def shared_policies(self, policies: Sequence[Any]) -> LoopBuilderChain:
        """Set shared policies for all loops in the chain."""
        self._shared_policies = list(policies)
        return self

    def shared_observer(self, observer: LoopObserver) -> LoopBuilderChain:
        """Set a shared observer."""
        self._shared_observer = observer
        return self

    def shared_cost_tracker(self, tracker: LoopCostTracker) -> LoopBuilderChain:
        """Set a shared cost tracker."""
        self._shared_cost_tracker = tracker
        return self

    def shared_checkpoint_manager(self, manager: CheckpointManager) -> LoopBuilderChain:
        """Set a shared checkpoint manager."""
        self._shared_checkpoint_manager = manager
        return self

    def shared_timeout(self, seconds: float) -> LoopBuilderChain:
        """Set a shared timeout override."""
        self._shared_overrides["timeout_seconds"] = seconds
        return self

    def named(self, name: str) -> LoopBuilder:
        """Create a new builder in this chain with shared config applied."""
        builder = LoopBuilder().with_name(name)
        if self._shared_policies:
            builder.with_policies(self._shared_policies)
        if self._shared_observer:
            builder.with_observer(self._shared_observer)
        if self._shared_cost_tracker:
            builder.with_cost_tracker(self._shared_cost_tracker)
        if self._shared_checkpoint_manager:
            builder.attach_checkpoint_manager(self._shared_checkpoint_manager)
        for key, value in self._shared_overrides.items():
            builder.set(key, value)
        self._builders.append(builder)
        return builder

    def get_all_builders(self) -> List[LoopBuilder]:
        """Return all builders created in this chain."""
        return list(self._builders)

    def build_all(self) -> List[LoopEngine]:
        """Build all engines in the chain."""
        return [b.build() for b in self._builders]

    async def run_all(
        self,
        step_fn: StepFunction,
        initial_state: Optional[Dict[str, Any]] = None,
    ) -> List[LoopResult]:
        """Build and run all loops in parallel.

        Args:
            step_fn: The step function (shared).
            initial_state: Starting state (shared).

        Returns:
            List of LoopResult, one per builder.
        """
        engines = self.build_all()
        tasks = [engine.run(step_fn, initial_state or {}) for engine in engines]
        return list(await asyncio.gather(*tasks))
