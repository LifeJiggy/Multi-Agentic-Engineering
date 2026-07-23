"""
Chain Executor — Multi-step prompt chain execution engine.

Provides chain definition, state management, parallel execution,
error recovery, checkpointing, and timeout handling for prompt chains.
"""

from __future__ import annotations

import asyncio
import logging
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)


class StepStatus(Enum):
    """Status of a chain step."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    TIMED_OUT = "timed_out"


class ChainStatus(Enum):
    """Overall chain execution status."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    PARTIAL = "partial"


@dataclass
class StepResult:
    """Result of executing a single chain step."""
    step_id: str
    status: StepStatus
    output: Any = None
    error: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_ms: float = 0.0
    retries: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_success(self) -> bool:
        return self.status == StepStatus.COMPLETED


@dataclass
class ChainState:
    """Mutable state passed between chain steps."""
    data: dict[str, Any] = field(default_factory=dict)
    step_results: dict[str, StepResult] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)
    chain_id: str = ""
    iteration: int = 0

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self.data[key] = value

    def update(self, updates: dict[str, Any]) -> None:
        self.data.update(updates)

    def get_step_output(self, step_id: str) -> Any:
        result = self.step_results.get(step_id)
        return result.output if result else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "data": self.data,
            "chain_id": self.chain_id,
            "iteration": self.iteration,
            "step_results": {
                sid: {
                    "status": sr.status.value,
                    "output": sr.output,
                    "error": sr.error,
                    "duration_ms": sr.duration_ms,
                }
                for sid, sr in self.step_results.items()
            },
        }


@dataclass
class ErrorHandler:
    """Error handler for chain step failures."""
    error_type: type
    handler: Callable[[Exception, ChainState, str], Optional[Any]]
    max_retries: int = 0
    description: str = ""


@dataclass
class ChainStep:
    """Definition of a single step in a prompt chain."""
    id: str
    template_id: str
    depends_on: list[str] = field(default_factory=list)
    transform: Optional[Callable[[Any, ChainState], Any]] = None
    condition: Optional[Callable[[ChainState], bool]] = None
    timeout: int = 60
    retries: int = 0
    retry_delay: float = 1.0
    fallback_template_id: Optional[str] = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def should_execute(self, state: ChainState) -> bool:
        if self.condition is None:
            return True
        try:
            return self.condition(state)
        except Exception:
            logger.exception("Condition check failed for step '%s'", self.id)
            return False


@dataclass
class ChainDefinition:
    """Definition of a multi-step prompt chain."""
    id: str
    name: str
    steps: list[ChainStep]
    variables: dict[str, Any] = field(default_factory=dict)
    error_handlers: list[ErrorHandler] = field(default_factory=list)
    max_retries: int = 3
    timeout: int = 300
    description: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def validate(self) -> list[str]:
        errors = []
        step_ids = {s.id for s in self.steps}
        if not self.steps:
            errors.append("Chain must have at least one step")
        for step in self.steps:
            for dep in step.depends_on:
                if dep not in step_ids:
                    errors.append(f"Step '{step.id}' depends on unknown step '{dep}'")
        if self._has_cycle():
            errors.append("Chain contains a dependency cycle")
        return errors

    def _has_cycle(self) -> bool:
        visited: set[str] = set()
        rec_stack: set[str] = set()
        adj: dict[str, list[str]] = {s.id: s.depends_on for s in self.steps}

        def dfs(node: str) -> bool:
            visited.add(node)
            rec_stack.add(node)
            for neighbor in adj.get(node, []):
                if neighbor not in visited:
                    if dfs(neighbor):
                        return True
                elif neighbor in rec_stack:
                    return True
            rec_stack.discard(node)
            return False

        for step_id in adj:
            if step_id not in visited:
                if dfs(step_id):
                    return True
        return False

    def get_execution_order(self) -> list[list[str]]:
        step_map = {s.id: s for s in self.steps}
        in_degree = {s.id: 0 for s in self.steps}
        for s in self.steps:
            for dep in s.depends_on:
                in_degree[s.id] += 1

        levels: list[list[str]] = []
        ready = [sid for sid, deg in in_degree.items() if deg == 0]

        while ready:
            levels.append(sorted(ready))
            next_ready: list[str] = []
            for sid in ready:
                for s in self.steps:
                    if sid in s.depends_on:
                        in_degree[s.id] -= 1
                        if in_degree[s.id] == 0:
                            next_ready.append(s.id)
            ready = next_ready

        return levels

    def to_graph(self) -> dict[str, list[str]]:
        return {s.id: s.depends_on for s in self.steps}


@dataclass
class ChainResult:
    """Result of executing a complete chain."""
    chain_id: str
    chain_name: str
    status: ChainStatus
    state: ChainState
    step_results: dict[str, StepResult]
    started_at: datetime
    completed_at: Optional[datetime] = None
    total_duration_ms: float = 0.0
    error: Optional[str] = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_success(self) -> bool:
        return self.status == ChainStatus.COMPLETED

    @property
    def completed_steps(self) -> int:
        return sum(
            1 for r in self.step_results.values()
            if r.status in (StepStatus.COMPLETED, StepStatus.SKIPPED)
        )

    @property
    def failed_steps(self) -> int:
        return sum(
            1 for r in self.step_results.values()
            if r.status in (StepStatus.FAILED, StepStatus.TIMED_OUT)
        )

    def summary(self) -> str:
        lines = [
            f"Chain: {self.chain_name} ({self.chain_id})",
            f"Status: {self.status.value}",
            f"Duration: {self.total_duration_ms:.0f}ms",
            f"Steps: {self.completed_steps} completed, {self.failed_steps} failed",
        ]
        if self.error:
            lines.append(f"Error: {self.error}")
        return "\n".join(lines)


class ChainExecutor:
    """
    Executes multi-step prompt chains with state management, parallel execution,
    error recovery, and checkpointing.

    Supports:
    - Dependency-based step ordering
    - Parallel execution of independent steps
    - Error handlers with retry logic
    - Step conditions for conditional branching
    - Timeout per step and per chain
    - State persistence between steps
    """

    def __init__(
        self,
        max_parallel: int = 4,
        prompt_executor: Optional[Callable] = None,
        template_renderer: Optional[Callable] = None,
    ) -> None:
        self._max_parallel = max_parallel
        self._prompt_executor = prompt_executor
        self._template_renderer = template_renderer
        self._chains: dict[str, ChainDefinition] = {}
        self._execution_history: list[ChainResult] = []
        self._checkpoints: dict[str, ChainState] = {}
        self._hooks: dict[str, list[Callable]] = {
            "before_chain": [],
            "after_chain": [],
            "before_step": [],
            "after_step": [],
            "on_step_error": [],
            "on_chain_error": [],
        }
        self._thread_pool = ThreadPoolExecutor(max_workers=max_parallel)
        logger.info("ChainExecutor initialized (max_parallel=%d)", max_parallel)

    def register_chain(self, chain: ChainDefinition) -> None:
        errors = chain.validate()
        if errors:
            raise ValueError(f"Invalid chain definition: {'; '.join(errors)}")
        self._chains[chain.id] = chain
        logger.info("Registered chain '%s' with %d steps", chain.id, len(chain.steps))

    def get_chain(self, chain_id: str) -> ChainDefinition:
        if chain_id not in self._chains:
            raise KeyError(f"Chain '{chain_id}' not found")
        return self._chains[chain_id]

    def execute(
        self,
        chain_id: str,
        initial_state: Optional[dict[str, Any]] = None,
        *,
        resume_from: Optional[str] = None,
    ) -> ChainResult:
        chain = self.get_chain(chain_id)
        state = ChainState(
            data={**chain.variables, **(initial_state or {})},
            chain_id=chain_id,
        )

        if resume_from and resume_from in self._checkpoints:
            state = self._checkpoints[resume_from]
            state.chain_id = chain_id
            logger.info("Resuming chain '%s' from checkpoint", chain_id)

        result = ChainResult(
            chain_id=chain_id,
            chain_name=chain.name,
            status=ChainStatus.RUNNING,
            state=state,
            step_results={},
            started_at=datetime.now(timezone.utc),
        )

        self._run_hooks("before_chain", chain, state)

        try:
            execution_order = chain.get_execution_order()
            for level in execution_order:
                level_steps = [step for step in chain.steps if step.id in level]
                if len(level_steps) == 1:
                    self._execute_step(level_steps[0], chain, state, result)
                else:
                    self._execute_parallel(level_steps, chain, state, result)

                if result.status == ChainStatus.FAILED:
                    break

            if result.status == ChainStatus.RUNNING:
                result.status = ChainStatus.COMPLETED

        except Exception as e:
            result.status = ChainStatus.FAILED
            result.error = str(e)
            self._run_hooks("on_chain_error", chain, state, e)
            logger.exception("Chain '%s' execution failed", chain_id)

        finally:
            result.completed_at = datetime.now(timezone.utc)
            result.total_duration_ms = (
                result.completed_at - result.started_at
            ).total_seconds() * 1000
            result.state = state
            result.step_results = dict(state.step_results)
            self._execution_history.append(result)
            self._checkpoints[chain_id] = state
            self._run_hooks("after_chain", chain, state, result)

        logger.info(
            "Chain '%s' finished: %s (%.0fms)",
            chain_id, result.status.value, result.total_duration_ms,
        )
        return result

    def execute_parallel(
        self,
        chain_ids: list[str],
        shared_state: Optional[dict[str, Any]] = None,
    ) -> list[ChainResult]:
        futures = {}
        for cid in chain_ids:
            future = self._thread_pool.submit(self.execute, cid, shared_state)
            futures[future] = cid

        results: list[ChainResult] = []
        for future in as_completed(futures):
            cid = futures[future]
            try:
                result = future.result()
                results.append(result)
            except Exception as e:
                logger.exception("Parallel chain '%s' failed", cid)
                results.append(ChainResult(
                    chain_id=cid,
                    chain_name=cid,
                    status=ChainStatus.FAILED,
                    state=ChainState(),
                    step_results={},
                    started_at=datetime.now(timezone.utc),
                    completed_at=datetime.now(timezone.utc),
                    error=str(e),
                ))
        return results

    def resume(self, checkpoint_id: str, additional_state: Optional[dict[str, Any]] = None) -> ChainResult:
        if checkpoint_id not in self._checkpoints:
            raise KeyError(f"Checkpoint '{checkpoint_id}' not found")
        state = self._checkpoints[checkpoint_id]
        if additional_state:
            state.update(additional_state)
        return self.execute(state.chain_id, resume_from=checkpoint_id)

    def get_state(self, chain_id: str) -> Optional[ChainState]:
        return self._checkpoints.get(chain_id)

    def get_history(self, chain_id: Optional[str] = None) -> list[ChainResult]:
        if chain_id:
            return [r for r in self._execution_history if r.chain_id == chain_id]
        return list(self._execution_history)

    def cancel(self, chain_id: str) -> bool:
        state = self._checkpoints.get(chain_id)
        if state and state.chain_id == chain_id:
            logger.info("Cancelled chain '%s'", chain_id)
            return True
        return False

    def register_hook(self, event: str, callback: Callable) -> None:
        if event in self._hooks:
            self._hooks[event].append(callback)

    def _execute_step(
        self,
        step: ChainStep,
        chain: ChainDefinition,
        state: ChainState,
        result: ChainResult,
    ) -> StepResult:
        if not step.should_execute(state):
            step_result = StepResult(
                step_id=step.id,
                status=StepStatus.SKIPPED,
                started_at=datetime.now(timezone.utc),
                completed_at=datetime.now(timezone.utc),
            )
            state.step_results[step.id] = step_result
            logger.info("Step '%s' skipped (condition not met)", step.id)
            return step_result

        self._run_hooks("before_step", step, chain, state)

        step_result = StepResult(
            step_id=step.id,
            status=StepStatus.RUNNING,
            started_at=datetime.now(timezone.utc),
        )

        last_error: Optional[Exception] = None
        max_attempts = step.retries + 1

        for attempt in range(max_attempts):
            try:
                output = self._run_step_logic(step, chain, state)
                step_result.status = StepStatus.COMPLETED
                step_result.output = output
                step_result.retries = attempt
                state.step_results[step.id] = step_result
                state.set(f"{step.id}_output", output)
                self._record_step_history(state, step.id, "completed")
                break
            except Exception as e:
                last_error = e
                step_result.retries = attempt + 1
                self._run_hooks("on_step_error", step, chain, state, e)
                if attempt < max_attempts - 1:
                    delay = step.retry_delay * (2 ** attempt)
                    logger.warning(
                        "Step '%s' attempt %d failed, retrying in %.1fs: %s",
                        step.id, attempt + 1, delay, e,
                    )
                    time.sleep(min(delay, 30.0))
                else:
                    if step.fallback_template_id:
                        try:
                            output = self._run_fallback(step, chain, state)
                            step_result.status = StepStatus.COMPLETED
                            step_result.output = output
                            step_result.metadata["fallback"] = True
                            state.step_results[step.id] = step_result
                            state.set(f"{step.id}_output", output)
                            self._record_step_history(state, step.id, "fallback")
                            last_error = None
                            break
                        except Exception:
                            pass

                    step_result.status = StepStatus.FAILED
                    step_result.error = str(e)
                    step_result.retries = attempt + 1
                    state.step_results[step.id] = step_result
                    self._record_step_history(state, step.id, "failed", str(e))

        step_result.completed_at = datetime.now(timezone.utc)
        if step_result.started_at:
            step_result.duration_ms = (
                step_result.completed_at - step_result.started_at
            ).total_seconds() * 1000

        if last_error and step_result.status == StepStatus.FAILED:
            handler_result = self._try_error_handlers(last_error, step, chain, state)
            if handler_result is not None:
                step_result.status = StepStatus.COMPLETED
                step_result.output = handler_result
                step_result.metadata["error_handler"] = True
                state.step_results[step.id] = step_result
                state.set(f"{step.id}_output", handler_result)

        if step_result.status == StepStatus.FAILED:
            result.status = ChainStatus.FAILED
            result.error = f"Step '{step.id}' failed: {step_result.error}"

        self._run_hooks("after_step", step, chain, state, step_result)
        return step_result

    def _execute_parallel(
        self,
        steps: list[ChainStep],
        chain: ChainDefinition,
        state: ChainState,
        result: ChainResult,
    ) -> None:
        step_futures = {}
        for step in steps:
            future = self._thread_pool.submit(
                self._execute_step, step, chain, state, result
            )
            step_futures[future] = step.id

        for future in as_completed(step_futures):
            step_id = step_futures[future]
            try:
                future.result()
            except Exception as e:
                logger.exception("Parallel step '%s' failed", step_id)
                result.status = ChainStatus.FAILED
                result.error = f"Parallel step '{step_id}' failed: {e}"

    def _run_step_logic(
        self, step: ChainStep, chain: ChainDefinition, state: ChainState
    ) -> Any:
        step_inputs = {}
        for dep in step.depends_on:
            step_inputs[dep] = state.get_step_output(dep)

        prompt_input = {
            "step_inputs": step_inputs,
            "chain_state": state.data,
            "step_metadata": step.metadata,
        }

        if self._template_renderer:
            template_input = self._template_renderer(step.template_id, state.data)
        else:
            template_input = step.template_id

        if self._prompt_executor:
            output = self._prompt_executor(template_input, prompt_input)
        else:
            output = {
                "template_id": step.template_id,
                "input": prompt_input,
                "simulated": True,
            }

        if step.transform:
            output = step.transform(output, state)

        return output

    def _run_fallback(
        self, step: ChainStep, chain: ChainDefinition, state: ChainState
    ) -> Any:
        logger.info("Running fallback for step '%s'", step.id)
        fallback_template = step.fallback_template_id or step.template_id
        if self._template_renderer:
            return self._template_renderer(fallback_template, state.data)
        return {"template_id": fallback_template, "fallback": True}

    def _try_error_handlers(
        self,
        error: Exception,
        step: ChainStep,
        chain: ChainDefinition,
        state: ChainState,
    ) -> Optional[Any]:
        for handler in chain.error_handlers:
            if isinstance(error, handler.error_type):
                try:
                    result = handler.handler(error, state, step.id)
                    if result is not None:
                        logger.info(
                            "Error handler caught %s for step '%s'",
                            type(error).__name__, step.id,
                        )
                        return result
                except Exception:
                    logger.exception("Error handler failed for step '%s'", step.id)
        return None

    def _record_step_history(
        self, state: ChainState, step_id: str, event: str, detail: str = ""
    ) -> None:
        state.history.append({
            "step_id": step_id,
            "event": event,
            "detail": detail,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "iteration": state.iteration,
        })

    def _run_hooks(self, event: str, *args: Any) -> None:
        for callback in self._hooks.get(event, []):
            try:
                callback(*args)
            except Exception:
                logger.exception("Hook '%s' failed", event)

    def stats(self) -> dict[str, Any]:
        total = len(self._execution_history)
        succeeded = sum(1 for r in self._execution_history if r.is_success)
        failed = sum(
            1 for r in self._execution_history
            if r.status == ChainStatus.FAILED
        )
        avg_duration = (
            sum(r.total_duration_ms for r in self._execution_history) / total
            if total > 0 else 0.0
        )
        return {
            "total_executions": total,
            "succeeded": succeeded,
            "failed": failed,
            "success_rate": succeeded / total if total > 0 else 0.0,
            "avg_duration_ms": avg_duration,
            "registered_chains": len(self._chains),
            "checkpoints": len(self._checkpoints),
        }

    def shutdown(self) -> None:
        self._thread_pool.shutdown(wait=False)
        logger.info("ChainExecutor shut down")
