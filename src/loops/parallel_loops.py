"""Parallel loop execution for concurrent loop orchestration.

Provides ParallelLoops for running multiple LoopEngine instances
concurrently, merging results, sharing resources, and coordinating
termination. Supports fan-out/fan-in patterns and bounded concurrency.

Usage::

    parallel = ParallelLoops(max_concurrent=4)
    results = await parallel.run_many(
        step_fn=my_step,
        configs=[
            {"loop_id": "worker-1", "max_iterations": 20},
            {"loop_id": "worker-2", "max_iterations": 30},
        ],
        shared_state={"task": "analysis"},
    )
"""

from __future__ import annotations

import asyncio
import logging
import time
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
    Sequence,
    Set,
    Tuple,
    Union,
)

from .cost_tracker import LoopCostTracker
from .engine import (
    LoopConfig,
    LoopEngine,
    LoopResult,
    LoopTerminationReason,
    StepFunction,
)
from .observer import CompositeObserver, LoopObserver

logger = logging.getLogger(__name__)


class MergeStrategy(Enum):
    """Strategy for merging results from parallel loops."""
    COLLECT_ALL = "collect_all"
    FIRST_SUCCESS = "first_success"
    BEST_RESULT = "best_result"
    REDUCE = "reduce"


class ParallelStatus(Enum):
    """Status of the parallel execution group."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class LoopSpec:
    """Specification for a single loop in a parallel run."""
    loop_id: str = ""
    max_iterations: int = 100
    timeout_seconds: float = 600.0
    step_timeout_seconds: float = 60.0
    token_budget: int = 500_000
    checkpoint_interval: int = 5
    pause_on_error: bool = False
    emit_events: bool = True
    debug_mode: bool = False
    priority: int = 0
    group: str = "default"
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_loop_config(self) -> LoopConfig:
        return LoopConfig(
            loop_id=self.loop_id,
            max_iterations=self.max_iterations,
            timeout_seconds=self.timeout_seconds,
            step_timeout_seconds=self.step_timeout_seconds,
            token_budget=self.token_budget,
            checkpoint_interval=self.checkpoint_interval,
            pause_on_error=self.pause_on_error,
            emit_events=self.emit_events,
            debug_mode=self.debug_mode,
        )


@dataclass
class ParallelResult:
    """Result from a parallel loop execution."""
    group_id: str = ""
    status: ParallelStatus = ParallelStatus.PENDING
    results: List[LoopResult] = field(default_factory=list)
    merged_state: Dict[str, Any] = field(default_factory=dict)
    total_elapsed_ms: float = 0.0
    successful_count: int = 0
    failed_count: int = 0
    cancelled_count: int = 0
    errors: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=datetime.utcnow)

    @property
    def success(self) -> bool:
        return self.status == ParallelStatus.COMPLETED

    @property
    def all_results(self) -> List[LoopResult]:
        return list(self.results)

    @property
    def successful_results(self) -> List[LoopResult]:
        return [r for r in self.results if r.success]

    @property
    def failed_results(self) -> List[LoopResult]:
        return [r for r in self.results if not r.success]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "group_id": self.group_id,
            "status": self.status.value,
            "results": [r.to_dict() for r in self.results],
            "merged_state": self.merged_state,
            "total_elapsed_ms": round(self.total_elapsed_ms, 2),
            "successful_count": self.successful_count,
            "failed_count": self.failed_count,
            "cancelled_count": self.cancelled_count,
            "errors": self.errors,
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass
class SharedResource:
    """A shared resource accessible by multiple loops."""
    resource_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    name: str = ""
    data: Any = None
    lock: Optional[asyncio.Lock] = None
    access_count: int = 0
    last_accessed: Optional[datetime] = None

    def __post_init__(self) -> None:
        if self.lock is None:
            self.lock = asyncio.Lock()


class ParallelLoops:
    """Orchestrates multiple loops running concurrently.

    Provides bounded concurrency, result merging, resource sharing,
    and coordinated lifecycle management for parallel loop execution.

    Usage::

        parallel = ParallelLoops(max_concurrent=4)

        # Run multiple loops
        results = await parallel.run_many(
            step_fn=my_step,
            configs=[
                LoopSpec(loop_id="w1", max_iterations=10),
                LoopSpec(loop_id="w2", max_iterations=20),
            ],
            shared_state={"task": "process"},
        )

        # Fan-out with different step functions
        results = await parallel.fan_out(
            tasks=[
                (step_fn_a, {"data": "a"}),
                (step_fn_b, {"data": "b"}),
            ],
        )
    """

    def __init__(
        self,
        max_concurrent: int = 4,
        shared_observer: Optional[LoopObserver] = None,
        shared_cost_tracker: Optional[LoopCostTracker] = None,
    ) -> None:
        self._max_concurrent = max_concurrent
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._shared_observer = shared_observer or LoopObserver()
        self._composite = CompositeObserver()
        self._shared_cost_tracker = shared_cost_tracker
        self._shared_resources: Dict[str, SharedResource] = {}
        self._active_loops: Dict[str, LoopEngine] = {}
        self._results_history: List[ParallelResult] = []
        self._running = False

    @property
    def max_concurrent(self) -> int:
        return self._max_concurrent

    @property
    def active_count(self) -> int:
        return len(self._active_loops)

    @property
    def is_running(self) -> bool:
        return self._running

    def add_shared_resource(self, resource: SharedResource) -> None:
        """Register a shared resource accessible by all loops."""
        self._shared_resources[resource.resource_id] = resource

    def get_shared_resource(self, resource_id: str) -> Optional[SharedResource]:
        """Get a shared resource by ID."""
        return self._shared_resources.get(resource_id)

    async def acquire_resource(self, resource_id: str) -> Optional[SharedResource]:
        """Acquire a shared resource (acquires its lock)."""
        resource = self._shared_resources.get(resource_id)
        if resource and resource.lock:
            await resource.lock.acquire()
            resource.access_count += 1
            resource.last_accessed = datetime.utcnow()
            return resource
        return resource

    def release_resource(self, resource_id: str) -> None:
        """Release a shared resource lock."""
        resource = self._shared_resources.get(resource_id)
        if resource and resource.lock:
            try:
                resource.lock.release()
            except RuntimeError:
                pass

    async def run_single(
        self,
        step_fn: StepFunction,
        config: Union[LoopSpec, LoopConfig, Dict[str, Any]],
        initial_state: Optional[Dict[str, Any]] = None,
    ) -> LoopResult:
        """Run a single loop with semaphore-bounded concurrency.

        Args:
            step_fn: The step function.
            config: Loop specification.
            initial_state: Starting state.

        Returns:
            LoopResult.
        """
        if isinstance(config, LoopSpec):
            loop_config = config.to_loop_config()
        elif isinstance(config, dict):
            loop_config = LoopConfig(**config)
        else:
            loop_config = config

        child_observer = self._composite.add_loop(loop_config.loop_id or uuid.uuid4().hex[:8])

        engine = LoopEngine(
            config=loop_config,
            observer=child_observer,
            cost_tracker=self._shared_cost_tracker,
        )

        self._active_loops[loop_config.loop_id] = engine

        async with self._semaphore:
            try:
                logger.info("Starting parallel loop %s", loop_config.loop_id)
                result = await engine.run(step_fn, initial_state or {})
                logger.info("Completed parallel loop %s: %s",
                           loop_config.loop_id, result.termination_reason.value)
                return result
            except Exception as e:
                logger.error("Parallel loop %s failed: %s", loop_config.loop_id, e)
                raise
            finally:
                self._active_loops.pop(loop_config.loop_id, None)

    async def run_many(
        self,
        step_fn: StepFunction,
        configs: Sequence[Union[LoopSpec, LoopConfig, Dict[str, Any]]],
        shared_state: Optional[Dict[str, Any]] = None,
        merge: MergeStrategy = MergeStrategy.COLLECT_ALL,
    ) -> ParallelResult:
        """Run multiple loops concurrently with the same step function.

        Args:
            step_fn: The step function for all loops.
            configs: Loop specifications.
            shared_state: Starting state for all loops.
            merge: How to merge results.

        Returns:
            ParallelResult with all results.
        """
        group_id = uuid.uuid4().hex[:12]
        start_time = time.time()
        self._running = True

        parallel_result = ParallelResult(
            group_id=group_id,
            status=ParallelStatus.RUNNING,
            metadata={"config_count": len(configs), "merge_strategy": merge.value},
        )

        tasks = [
            self.run_single(step_fn, config, shared_state)
            for config in configs
        ]

        raw_results = await asyncio.gather(*tasks, return_exceptions=True)

        for i, raw in enumerate(raw_results):
            if isinstance(raw, Exception):
                parallel_result.errors.append(f"Loop {i}: {raw}")
                parallel_result.failed_count += 1
            elif isinstance(raw, LoopResult):
                parallel_result.results.append(raw)
                if raw.success:
                    parallel_result.successful_count += 1
                else:
                    parallel_result.failed_count += 1

        parallel_result.total_elapsed_ms = (time.time() - start_time) * 1000
        parallel_result.merged_state = self._merge_states(
            parallel_result.results, merge
        )

        if parallel_result.failed_count == len(configs):
            parallel_result.status = ParallelStatus.FAILED
        elif parallel_result.failed_count > 0:
            parallel_result.status = ParallelStatus.COMPLETED
        else:
            parallel_result.status = ParallelStatus.COMPLETED

        self._running = False
        self._results_history.append(parallel_result)

        logger.info("Parallel group %s finished: %d success, %d failed, %.0fms",
                     group_id, parallel_result.successful_count,
                     parallel_result.failed_count, parallel_result.total_elapsed_ms)

        return parallel_result

    async def fan_out(
        self,
        tasks: Sequence[Tuple[StepFunction, Dict[str, Any]]],
        max_iterations: int = 100,
        timeout: float = 600.0,
    ) -> ParallelResult:
        """Run different step functions concurrently.

        Args:
            tasks: List of (step_fn, initial_state) tuples.
            max_iterations: Default max iterations per loop.
            timeout: Default timeout per loop.

        Returns:
            ParallelResult.
        """
        group_id = uuid.uuid4().hex[:12]
        start_time = time.time()
        self._running = True

        parallel_result = ParallelResult(
            group_id=group_id,
            status=ParallelStatus.RUNNING,
        )

        async def run_task(idx: int, step_fn: StepFunction, state: Dict[str, Any]) -> LoopResult:
            config = LoopConfig(
                loop_id=f"fan-{group_id}-{idx}",
                max_iterations=max_iterations,
                timeout_seconds=timeout,
            )
            child_obs = self._composite.add_loop(config.loop_id)
            engine = LoopEngine(config=config, observer=child_obs)
            self._active_loops[config.loop_id] = engine
            async with self._semaphore:
                try:
                    return await engine.run(step_fn, state)
                finally:
                    self._active_loops.pop(config.loop_id, None)

        coros = [run_task(i, fn, state) for i, (fn, state) in enumerate(tasks)]
        raw_results = await asyncio.gather(*coros, return_exceptions=True)

        for raw in raw_results:
            if isinstance(raw, Exception):
                parallel_result.errors.append(str(raw))
                parallel_result.failed_count += 1
            elif isinstance(raw, LoopResult):
                parallel_result.results.append(raw)
                if raw.success:
                    parallel_result.successful_count += 1
                else:
                    parallel_result.failed_count += 1

        parallel_result.total_elapsed_ms = (time.time() - start_time) * 1000
        parallel_result.status = (
            ParallelStatus.COMPLETED if parallel_result.failed_count < len(tasks)
            else ParallelStatus.FAILED
        )
        self._running = False
        self._results_history.append(parallel_result)
        return parallel_result

    async def fan_in(
        self,
        step_fn: StepFunction,
        initial_states: Sequence[Dict[str, Any]],
        reducer: Callable[[List[Dict[str, Any]]], Dict[str, Any]],
        max_iterations: int = 100,
        timeout: float = 600.0,
    ) -> ParallelResult:
        """Run loops with different initial states, then reduce results.

        Args:
            step_fn: The step function.
            initial_states: Different starting states for each loop.
            reducer: Function to merge final states.
            max_iterations: Max iterations per loop.
            timeout: Timeout per loop.

        Returns:
            ParallelResult with merged state.
        """
        configs = [
            LoopSpec(
                loop_id=f"fi-{uuid.uuid4().hex[:8]}",
                max_iterations=max_iterations,
                timeout_seconds=timeout,
            )
            for _ in initial_states
        ]

        tasks = []
        for config, state in zip(configs, initial_states):
            tasks.append(self.run_single(step_fn, config, state))

        raw_results = await asyncio.gather(*tasks, return_exceptions=True)

        group_id = uuid.uuid4().hex[:12]
        parallel_result = ParallelResult(group_id=group_id)

        final_states = []
        for raw in raw_results:
            if isinstance(raw, LoopResult):
                parallel_result.results.append(raw)
                final_states.append(raw.final_state)
                if raw.success:
                    parallel_result.successful_count += 1
                else:
                    parallel_result.failed_count += 1
            else:
                parallel_result.errors.append(str(raw))
                parallel_result.failed_count += 1

        if final_states:
            parallel_result.merged_state = reducer(final_states)

        parallel_result.status = ParallelStatus.COMPLETED
        self._results_history.append(parallel_result)
        return parallel_result

    async def map_reduce(
        self,
        items: Sequence[Any],
        map_fn: Callable[[Any], Tuple[StepFunction, Dict[str, Any]]],
        reduce_fn: Callable[[List[Dict[str, Any]]], Dict[str, Any]],
        max_iterations: int = 50,
        timeout: float = 300.0,
    ) -> ParallelResult:
        """Map items to (step_fn, state) pairs, run in parallel, then reduce.

        Args:
            items: Input items.
            map_fn: Maps each item to (step_fn, initial_state).
            reduce_fn: Reduces final states.
            max_iterations: Max iterations per loop.
            timeout: Timeout per loop.

        Returns:
            ParallelResult.
        """
        tasks = [map_fn(item) for item in items]
        return await self.fan_in(
            step_fn=lambda s, i: (StepResult.CONTINUE, s),
            initial_states=[t[1] for t in tasks],
            reducer=reduce_fn,
            max_iterations=max_iterations,
            timeout=timeout,
        )

    def _merge_states(
        self,
        results: List[LoopResult],
        strategy: MergeStrategy,
    ) -> Dict[str, Any]:
        """Merge final states from multiple loop results."""
        if not results:
            return {}

        if strategy == MergeStrategy.COLLECT_ALL:
            merged: Dict[str, Any] = {}
            for r in results:
                for key, value in r.final_state.items():
                    if key not in merged:
                        merged[key] = []
                    if isinstance(merged[key], list):
                        merged[key].append(value)
                    else:
                        merged[key] = [merged[key], value]
            return merged

        if strategy == MergeStrategy.FIRST_SUCCESS:
            for r in results:
                if r.success:
                    return dict(r.final_state)
            return dict(results[0].final_state) if results else {}

        if strategy == MergeStrategy.BEST_RESULT:
            best = max(results, key=lambda r: r.total_iterations if r.success else 0)
            return dict(best.final_state)

        if strategy == MergeStrategy.REDUCE:
            all_states = [r.final_state for r in results]
            merged = {}
            for state in all_states:
                for key, value in state.items():
                    if key in merged:
                        if isinstance(value, (int, float)) and isinstance(merged[key], (int, float)):
                            merged[key] = merged[key] + value
                    else:
                        merged[key] = value
            return merged

        return dict(results[0].final_state)

    def cancel_all(self) -> None:
        """Request shutdown on all active loops."""
        for loop_id, engine in self._active_loops.items():
            logger.info("Cancelling parallel loop %s", loop_id)
            engine.request_shutdown()

    def get_active_loops(self) -> Dict[str, LoopEngine]:
        """Get all currently active loop engines."""
        return dict(self._active_loops)

    def get_results_history(self) -> List[ParallelResult]:
        """Get all previous parallel execution results."""
        return list(self._results_history)

    def get_composite_observer(self) -> CompositeObserver:
        """Get the composite observer for all loops."""
        return self._composite

    def get_all_metrics(self) -> Dict[str, Dict[str, Any]]:
        """Get metrics for all loops from the composite observer."""
        return self._composite.get_all_metrics()

    def get_all_summaries(self) -> Dict[str, Dict[str, Any]]:
        """Get summaries for all loops from the composite observer."""
        return self._composite.get_all_summaries()

    def get_summary(self) -> Dict[str, Any]:
        """Get a summary of the parallel executor."""
        return {
            "max_concurrent": self._max_concurrent,
            "active_loops": self.active_count,
            "is_running": self._running,
            "shared_resources": len(self._shared_resources),
            "total_runs": len(self._results_history),
            "total_loops_executed": sum(
                r.successful_count + r.failed_count
                for r in self._results_history
            ),
        }


class BoundedParallelLoops(ParallelLoops):
    """ParallelLoops with automatic resource cleanup and timeout enforcement."""

    async def run_many(
        self,
        step_fn: StepFunction,
        configs: Sequence[Union[LoopSpec, LoopConfig, Dict[str, Any]]],
        shared_state: Optional[Dict[str, Any]] = None,
        merge: MergeStrategy = MergeStrategy.COLLECT_ALL,
        overall_timeout: Optional[float] = None,
    ) -> ParallelResult:
        """Run with an overall timeout across all loops."""
        if overall_timeout is None:
            return await super().run_many(step_fn, configs, shared_state, merge)

        try:
            return await asyncio.wait_for(
                super().run_many(step_fn, configs, shared_state, merge),
                timeout=overall_timeout,
            )
        except asyncio.TimeoutError:
            logger.warning("Parallel group timed out after %.1fs", overall_timeout)
            self.cancel_all()
            return ParallelResult(
                status=ParallelStatus.FAILED,
                errors=[f"Overall timeout exceeded: {overall_timeout}s"],
            )


class ParallelLoopBuilder:
    """Fluent builder for parallel loop configurations.

    Usage::

        result = await (
            ParallelLoopBuilder()
            .max_concurrent(4)
            .add_loop(LoopSpec(loop_id="w1"))
            .add_loop(LoopSpec(loop_id="w2"))
            .shared_state({"task": "process"})
            .merge(MergeStrategy.COLLECT_ALL)
            .run(my_step_fn)
        )
    """

    def __init__(self) -> None:
        self._max_concurrent: int = 4
        self._configs: List[LoopSpec] = []
        self._shared_state: Dict[str, Any] = {}
        self._merge_strategy: MergeStrategy = MergeStrategy.COLLECT_ALL
        self._observer: Optional[LoopObserver] = None
        self._cost_tracker: Optional[LoopCostTracker] = None
        self._overall_timeout: Optional[float] = None

    def max_concurrent(self, n: int) -> ParallelLoopBuilder:
        self._max_concurrent = n
        return self

    def add_loop(self, config: LoopSpec) -> ParallelLoopBuilder:
        self._configs.append(config)
        return self

    def add_loops(self, configs: Sequence[LoopSpec]) -> ParallelLoopBuilder:
        self._configs.extend(configs)
        return self

    def shared_state(self, state: Dict[str, Any]) -> ParallelLoopBuilder:
        self._shared_state = state
        return self

    def merge(self, strategy: MergeStrategy) -> ParallelLoopBuilder:
        self._merge_strategy = strategy
        return self

    def with_observer(self, observer: LoopObserver) -> ParallelLoopBuilder:
        self._observer = observer
        return self

    def with_cost_tracker(self, tracker: LoopCostTracker) -> ParallelLoopBuilder:
        self._cost_tracker = tracker
        return self

    def overall_timeout(self, seconds: float) -> ParallelLoopBuilder:
        self._overall_timeout = seconds
        return self

    async def run(self, step_fn: StepFunction) -> ParallelResult:
        """Build and run the parallel execution."""
        parallel = BoundedParallelLoops(
            max_concurrent=self._max_concurrent,
            shared_observer=self._observer,
            shared_cost_tracker=self._cost_tracker,
        )
        return await parallel.run_many(
            step_fn=step_fn,
            configs=self._configs,
            shared_state=self._shared_state,
            merge=self._merge_strategy,
            overall_timeout=self._overall_timeout,
        )
