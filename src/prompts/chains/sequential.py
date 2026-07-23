"""
Sequential Prompt Chains for the Multi-Agent Engineering System.

Implements sequential chains that pass the output of one prompt as input
to the next, with chain state management, visualisation, and debugging.

Example usage::

    chain = SequentialChain("my_chain")
    chain.add_step("step1", "Summarise this: {{input}}")
    chain.add_step("step2", "Expand this summary: {{step1_output}}")
    result = chain.run({"input": "Long text here"})
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Set,
    Tuple,
    Union,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums & Constants
# ---------------------------------------------------------------------------


class StepStatus(Enum):
    """Execution status of a chain step."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class ChainStatus(Enum):
    """Overall chain execution status."""

    IDLE = "idle"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class OutputMapping(Enum):
    """How the step output is mapped to the next step's context."""

    DIRECT = "direct"
    FIELD = "field"
    TRANSFORM = "transform"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class StepConfig:
    """Configuration for a single chain step."""

    name: str
    prompt_template: str
    input_field: Optional[str] = None
    output_field: Optional[str] = None
    output_mapping: OutputMapping = OutputMapping.DIRECT
    transform_fn: Optional[Callable[[str], str]] = None
    enabled: bool = True
    retries: int = 0
    timeout_seconds: Optional[float] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    pre_hook: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None
    post_hook: Optional[Callable[[str, Dict[str, Any]], str]] = None

    @property
    def output_key(self) -> str:
        return self.output_field or f"{self.name}_output"


@dataclass
class StepResult:
    """Result of executing a single chain step."""

    step_name: str
    status: StepStatus
    input_text: str = ""
    output_text: str = ""
    error: Optional[str] = None
    duration_ms: float = 0.0
    retries_used: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def success(self) -> bool:
        return self.status == StepStatus.COMPLETED

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_name": self.step_name,
            "status": self.status.value,
            "input_text": self.input_text[:200] + "..." if len(self.input_text) > 200 else self.input_text,
            "output_text": self.output_text[:200] + "..." if len(self.output_text) > 200 else self.output_text,
            "error": self.error,
            "duration_ms": self.duration_ms,
            "retries_used": self.retries_used,
        }


@dataclass
class ChainState:
    """Mutable state maintained during chain execution."""

    chain_id: str
    chain_name: str
    status: ChainStatus = ChainStatus.IDLE
    variables: Dict[str, Any] = field(default_factory=dict)
    step_results: List[StepResult] = field(default_factory=list)
    current_step_index: int = 0
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    error: Optional[str] = None
    total_tokens_used: int = 0

    @property
    def elapsed_seconds(self) -> float:
        if self.started_at is None:
            return 0.0
        end = self.finished_at or time.time()
        return end - self.started_at

    @property
    def final_output(self) -> Optional[str]:
        if not self.step_results:
            return None
        for result in reversed(self.step_results):
            if result.success and result.output_text:
                return result.output_text
        return None

    def get_variable(self, key: str) -> Any:
        return self.variables.get(key)

    def set_variable(self, key: str, value: Any) -> None:
        self.variables[key] = value


@dataclass
class ChainStepDebugInfo:
    """Debug information for a chain step."""

    step_name: str
    prompt_rendered: str
    context_snapshot: Dict[str, Any]
    output: str
    duration_ms: float
    status: StepStatus
    error: Optional[str] = None


@dataclass
class ChainVisualisation:
    """Visual representation of a chain's structure and execution."""

    chain_name: str
    steps: List[Dict[str, Any]]
    total_steps: int
    completed_steps: int
    failed_steps: int
    status: ChainStatus
    total_duration_ms: float

    def to_text(self) -> str:
        lines = [f"Chain: {self.chain_name} ({self.status.value})"]
        lines.append(f"Progress: {self.completed_steps}/{self.total_steps} steps")
        lines.append("-" * 40)
        for i, step in enumerate(self.steps):
            status_icon = {"completed": "[OK]", "failed": "[!!]", "pending": "[..]", "running": "[>>]", "skipped": "[--]"}.get(step["status"], "[??]")
            lines.append(f"  {i + 1}. {status_icon} {step['name']}")
            if step.get("duration_ms"):
                lines.append(f"     Duration: {step['duration_ms']:.1f}ms")
            if step.get("error"):
                lines.append(f"     Error: {step['error']}")
        lines.append("-" * 40)
        lines.append(f"Total Duration: {self.total_duration_ms:.1f}ms")
        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chain_name": self.chain_name,
            "steps": self.steps,
            "total_steps": self.total_steps,
            "completed_steps": self.completed_steps,
            "failed_steps": self.failed_steps,
            "status": self.status.value,
            "total_duration_ms": self.total_duration_ms,
        }


# ---------------------------------------------------------------------------
# Template Renderer (simplified for chain use)
# ---------------------------------------------------------------------------


def _render_template(template: str, context: Dict[str, Any]) -> str:
    """Render a template string with variable substitution."""
    result = template
    for key, value in context.items():
        placeholder = "{{" + key + "}}"
        if placeholder in result:
            result = result.replace(placeholder, str(value))
    return result


# ---------------------------------------------------------------------------
# SequentialChain
# ---------------------------------------------------------------------------


class SequentialChain:
    """Sequential prompt chain that passes output from one step to the next.

    Args:
        name: Name of the chain.
        description: Optional description.
        stop_on_error: Whether to stop execution on step failure.
        max_retries_per_step: Default retries for each step.
    """

    def __init__(
        self,
        name: str,
        description: str = "",
        stop_on_error: bool = True,
        max_retries_per_step: int = 0,
    ) -> None:
        self._name = name
        self._description = description
        self._stop_on_error = stop_on_error
        self._max_retries = max_retries_per_step
        self._steps: List[StepConfig] = []
        self._step_map: Dict[str, int] = {}
        self._state: Optional[ChainState] = None
        self._execution_log: List[Dict[str, Any]] = []
        self._debug_info: List[ChainStepDebugInfo] = []
        self._render_fn: Optional[Callable[[str, Dict[str, Any]], str]] = None
        self._lock = threading.Lock()
        logger.info("SequentialChain '%s' created", name)

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return self._description

    @property
    def state(self) -> Optional[ChainState]:
        return self._state

    @property
    def step_count(self) -> int:
        return len(self._steps)

    def set_render_function(self, fn: Callable[[str, Dict[str, Any]], str]) -> None:
        """Set a custom rendering function for prompt templates."""
        self._render_fn = fn

    # -- Step management ----------------------------------------------------

    def add_step(
        self,
        name: str,
        prompt_template: str,
        *,
        input_field: Optional[str] = None,
        output_field: Optional[str] = None,
        output_mapping: OutputMapping = OutputMapping.DIRECT,
        transform_fn: Optional[Callable[[str], str]] = None,
        enabled: bool = True,
        retries: Optional[int] = None,
        timeout_seconds: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None,
        pre_hook: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
        post_hook: Optional[Callable[[str, Dict[str, Any]], str]] = None,
    ) -> StepConfig:
        """Add a step to the chain."""
        with self._lock:
            if name in self._step_map:
                raise ValueError(f"Step '{name}' already exists in chain '{self._name}'")

            config = StepConfig(
                name=name,
                prompt_template=prompt_template,
                input_field=input_field,
                output_field=output_field,
                output_mapping=output_mapping,
                transform_fn=transform_fn,
                enabled=enabled,
                retries=retries if retries is not None else self._max_retries,
                timeout_seconds=timeout_seconds,
                metadata=metadata or {},
                pre_hook=pre_hook,
                post_hook=post_hook,
            )
            idx = len(self._steps)
            self._steps.append(config)
            self._step_map[name] = idx
            logger.debug("Step '%s' added to chain '%s' at index %d", name, self._name, idx)
            return config

    def add_steps(self, steps: List[Tuple[str, str]]) -> List[StepConfig]:
        """Add multiple steps from (name, template) pairs."""
        return [self.add_step(name, template) for name, template in steps]

    def remove_step(self, name: str) -> bool:
        with self._lock:
            if name not in self._step_map:
                return False
            idx = self._step_map[name]
            self._steps.pop(idx)
            self._step_map = {s.name: i for i, s in enumerate(self._steps)}
            logger.debug("Step '%s' removed from chain '%s'", name, self._name)
            return True

    def replace_step(self, name: str, new_template: str) -> bool:
        with self._lock:
            if name not in self._step_map:
                return False
            self._steps[self._step_map[name]].prompt_template = new_template
            return True

    def enable_step(self, name: str) -> bool:
        if name not in self._step_map:
            return False
        self._steps[self._step_map[name]].enabled = True
        return True

    def disable_step(self, name: str) -> bool:
        if name not in self._step_map:
            return False
        self._steps[self._step_map[name]].enabled = False
        return True

    def get_step(self, name: str) -> Optional[StepConfig]:
        if name not in self._step_map:
            return None
        return self._steps[self._step_map[name]]

    def list_steps(self) -> List[str]:
        return [s.name for s in self._steps]

    # -- Execution ----------------------------------------------------------

    def run(
        self,
        initial_context: Dict[str, Any],
        *,
        execute_fn: Optional[Callable[[str], str]] = None,
        debug: bool = False,
    ) -> Dict[str, Any]:
        """Run the chain from start to finish.

        Args:
            initial_context: Starting variables for the chain.
            execute_fn: Function that takes a rendered prompt and returns output.
            debug: Whether to collect debug information.

        Returns:
            Dictionary with final outputs and execution metadata.
        """
        chain_id = str(uuid.uuid4())[:12]
        self._state = ChainState(
            chain_id=chain_id,
            chain_name=self._name,
            status=ChainStatus.RUNNING,
            variables=dict(initial_context),
            started_at=time.time(),
        )

        if debug:
            self._debug_info = []

        logger.info("Chain '%s' execution started (id=%s)", self._name, chain_id)

        for idx, step in enumerate(self._steps):
            self._state.current_step_index = idx

            if not step.enabled:
                result = StepResult(step_name=step.name, status=StepStatus.SKIPPED)
                self._state.step_results.append(result)
                logger.debug("Step '%s' skipped", step.name)
                continue

            if self._render_fn:
                context = dict(self._state.variables)
                if step.pre_hook:
                    context = step.pre_hook(context)
                rendered = self._render_fn(step.prompt_template, context)
            else:
                context = dict(self._state.variables)
                if step.pre_hook:
                    context = step.pre_hook(context)
                rendered = _render_template(step.prompt_template, context)

            result = self._execute_step(step, rendered, execute_fn)

            if result.output_text and step.post_hook:
                result.output_text = step.post_hook(result.output_text, self._state.variables)

            self._state.step_results.append(result)

            if debug:
                self._debug_info.append(
                    ChainStepDebugInfo(
                        step_name=step.name,
                        prompt_rendered=rendered,
                        context_snapshot=dict(self._state.variables),
                        output=result.output_text,
                        duration_ms=result.duration_ms,
                        status=result.status,
                        error=result.error,
                    )
                )

            if result.success:
                output_value = result.output_text
                if step.transform_fn:
                    output_value = step.transform_fn(output_value)
                self._state.set_variable(step.output_key, output_value)
                self._execution_log.append({
                    "step": step.name,
                    "status": "completed",
                    "duration_ms": result.duration_ms,
                })
            else:
                self._execution_log.append({
                    "step": step.name,
                    "status": "failed",
                    "error": result.error,
                })
                if self._stop_on_error:
                    self._state.status = ChainStatus.FAILED
                    self._state.error = f"Step '{step.name}' failed: {result.error}"
                    self._state.finished_at = time.time()
                    logger.error("Chain '%s' failed at step '%s': %s", self._name, step.name, result.error)
                    return self._build_result()

        self._state.status = ChainStatus.COMPLETED
        self._state.finished_at = time.time()
        logger.info(
            "Chain '%s' completed (%d steps, %.1fms)",
            self._name,
            len(self._state.step_results),
            self._state.elapsed_seconds * 1000,
        )
        return self._build_result()

    def _execute_step(
        self,
        step: StepConfig,
        rendered_prompt: str,
        execute_fn: Optional[Callable[[str], str]],
    ) -> StepResult:
        """Execute a single chain step with retry logic."""
        start = time.monotonic()
        result = StepResult(
            step_name=step.name,
            status=StepStatus.RUNNING,
            input_text=rendered_prompt,
        )

        last_error = None
        for attempt in range(step.retries + 1):
            try:
                if execute_fn:
                    output = execute_fn(rendered_prompt)
                else:
                    output = _default_execute(rendered_prompt)

                result.output_text = output
                result.status = StepStatus.COMPLETED
                result.retries_used = attempt
                result.duration_ms = (time.monotonic() - start) * 1000
                return result

            except Exception as exc:
                last_error = str(exc)
                logger.warning(
                    "Step '%s' attempt %d failed: %s",
                    step.name,
                    attempt + 1,
                    last_error,
                )

        result.status = StepStatus.FAILED
        result.error = last_error or "Unknown error"
        result.duration_ms = (time.monotonic() - start) * 1000
        return result

    # -- State management ---------------------------------------------------

    def reset(self) -> None:
        self._state = None
        self._execution_log.clear()
        self._debug_info.clear()

    def get_state(self) -> Optional[ChainState]:
        return self._state

    def get_variable(self, key: str) -> Any:
        if self._state is None:
            return None
        return self._state.get_variable(key)

    def set_variable(self, key: str, value: Any) -> None:
        if self._state:
            self._state.set_variable(key, value)

    # -- Visualisation & debugging ------------------------------------------

    def visualise(self) -> ChainVisualisation:
        """Generate a visual representation of the chain."""
        state = self._state
        status = state.status if state else ChainStatus.IDLE
        completed = 0
        failed = 0
        steps_info: List[Dict[str, Any]] = []

        for i, step in enumerate(self._steps):
            step_status = "pending"
            duration = 0.0
            error = None
            if state and i < len(state.step_results):
                sr = state.step_results[i]
                step_status = sr.status.value
                duration = sr.duration_ms
                error = sr.error
                if sr.status == StepStatus.COMPLETED:
                    completed += 1
                elif sr.status == StepStatus.FAILED:
                    failed += 1

            steps_info.append({
                "index": i,
                "name": step.name,
                "status": step_status,
                "enabled": step.enabled,
                "duration_ms": duration,
                "error": error,
            })

        total_ms = state.elapsed_seconds * 1000 if state else 0.0

        return ChainVisualisation(
            chain_name=self._name,
            steps=steps_info,
            total_steps=len(self._steps),
            completed_steps=completed,
            failed_steps=failed,
            status=status,
            total_duration_ms=total_ms,
        )

    def get_debug_info(self) -> List[ChainStepDebugInfo]:
        return list(self._debug_info)

    def get_execution_log(self) -> List[Dict[str, Any]]:
        return list(self._execution_log)

    def inspect_variable_flow(self) -> List[Dict[str, Any]]:
        """Trace how variables flow through the chain steps."""
        flow: List[Dict[str, Any]] = []
        current_vars: Dict[str, Any] = {}
        if self._state:
            current_vars = dict(self._state.variables)

        for i, step in enumerate(self._steps):
            rendered = _render_template(step.prompt_template, current_vars)
            flow.append({
                "step_index": i,
                "step_name": step.name,
                "prompt_template": step.prompt_template,
                "rendered_prompt_preview": rendered[:300],
                "input_variables": [k for k in current_vars if f"{{{{{k}}}}}" in step.prompt_template],
                "output_variable": step.output_key,
            })
            if self._state and i < len(self._state.step_results):
                sr = self._state.step_results[i]
                if sr.success:
                    current_vars[step.output_key] = sr.output_text

        return flow

    # -- Import / Export ----------------------------------------------------

    def export_chain(self) -> Dict[str, Any]:
        return {
            "name": self._name,
            "description": self._description,
            "stop_on_error": self._stop_on_error,
            "max_retries": self._max_retries,
            "steps": [
                {
                    "name": s.name,
                    "prompt_template": s.prompt_template,
                    "input_field": s.input_field,
                    "output_field": s.output_field,
                    "enabled": s.enabled,
                    "retries": s.retries,
                    "metadata": s.metadata,
                }
                for s in self._steps
            ],
        }

    @classmethod
    def import_chain(cls, data: Dict[str, Any]) -> "SequentialChain":
        chain = cls(
            name=data["name"],
            description=data.get("description", ""),
            stop_on_error=data.get("stop_on_error", True),
            max_retries_per_step=data.get("max_retries", 0),
        )
        for step_data in data.get("steps", []):
            chain.add_step(
                step_data["name"],
                step_data["prompt_template"],
                input_field=step_data.get("input_field"),
                output_field=step_data.get("output_field"),
                enabled=step_data.get("enabled", True),
                retries=step_data.get("retries", 0),
                metadata=step_data.get("metadata", {}),
            )
        return chain

    # -- Stats & utilities --------------------------------------------------

    def get_stats(self) -> Dict[str, Any]:
        state = self._state
        return {
            "chain_name": self._name,
            "total_steps": len(self._steps),
            "enabled_steps": sum(1 for s in self._steps if s.enabled),
            "status": state.status.value if state else "idle",
            "elapsed_ms": state.elapsed_seconds * 1000 if state else 0,
            "executions_logged": len(self._execution_log),
        }

    def _build_result(self) -> Dict[str, Any]:
        state = self._state
        if state is None:
            return {"error": "Chain was not executed"}

        return {
            "chain_name": self._name,
            "chain_id": state.chain_id,
            "status": state.status.value,
            "final_output": state.final_output,
            "variables": {k: str(v)[:500] for k, v in state.variables.items()},
            "steps": [sr.to_dict() for sr in state.step_results],
            "elapsed_seconds": state.elapsed_seconds,
            "error": state.error,
        }

    def __repr__(self) -> str:
        return f"SequentialChain(name={self._name!r}, steps={len(self._steps)})"


def _default_execute(prompt: str) -> str:
    """Default executor that returns the prompt as-is (for testing)."""
    return f"[executed] {prompt}"
