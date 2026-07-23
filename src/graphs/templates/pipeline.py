"""Linear pipeline pattern for the Multi-Agent Engineering System.

Provides a reusable pipeline template that chains processing steps
in sequence, with data flowing from one step to the next.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)


@dataclass
class PipelineStep:
    """A single step in the pipeline."""

    step_id: str
    name: str
    processor: Callable[[Dict[str, Any]], Dict[str, Any]]
    timeout_seconds: Optional[float] = None
    skip_on_error: bool = False
    input_transform: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None
    output_transform: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None
    condition: Optional[Callable[[Dict[str, Any]], bool]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PipelineConfig:
    """Configuration for a linear pipeline."""

    pipeline_id: str
    name: str
    description: str = ""
    steps: List[PipelineStep] = field(default_factory=list)
    global_timeout_seconds: float = 300.0
    abort_on_failure: bool = True
    pass_through_failed: bool = False


@dataclass
class PipelineResult:
    """Result of a pipeline execution."""

    pipeline_id: str = ""
    success: bool = True
    final_output: Dict[str, Any] = field(default_factory=dict)
    step_results: List[Dict[str, Any]] = field(default_factory=list)
    total_duration_ms: float = 0.0
    steps_completed: int = 0
    steps_failed: int = 0
    steps_skipped: int = 0
    errors: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the result."""
        return {
            "pipeline_id": self.pipeline_id,
            "success": self.success,
            "steps_completed": self.steps_completed,
            "steps_failed": self.steps_failed,
            "steps_skipped": self.steps_skipped,
            "total_duration_ms": self.total_duration_ms,
            "error_count": len(self.errors),
        }


class LinearPipeline:
    """Linear pipeline that chains processing steps sequentially.

    Each step receives the output of the previous step as its input.
    Supports conditional execution, error handling, and input/output
    transformations between steps.

    Example:
        >>> pipeline = LinearPipeline.create("data-pipeline", name="Data Processing")
        >>> pipeline.add_step(PipelineStep(
        ...     step_id="clean",
        ...     name="Clean Data",
        ...     processor=lambda data: {"cleaned": True},
        ... ))
        >>> pipeline.add_step(PipelineStep(
        ...     step_id="analyze",
        ...     name="Analyze",
        ...     processor=lambda data: {"analyzed": True, **data},
        ... ))
        >>> result = await pipeline.execute({"raw": [1, 2, 3]})
    """

    def __init__(self, config: Optional[PipelineConfig] = None) -> None:
        self._config = config or PipelineConfig(
            pipeline_id=f"pipeline-{uuid.uuid4().hex[:8]}",
            name="Unnamed Pipeline",
        )
        self._execution_count = 0

    @property
    def pipeline_id(self) -> str:
        """Return the pipeline identifier."""
        return self._config.pipeline_id

    @property
    def name(self) -> str:
        """Return the pipeline name."""
        return self._config.name

    @property
    def step_count(self) -> int:
        """Return the number of steps."""
        return len(self._config.steps)

    @property
    def steps(self) -> List[PipelineStep]:
        """Return the list of steps."""
        return list(self._config.steps)

    def add_step(
        self,
        step: PipelineStep,
        *,
        after: Optional[str] = None,
    ) -> None:
        """Add a step to the pipeline.

        Args:
            step: The pipeline step to add.
            after: Optional step_id to insert after.
        """
        if after:
            for i, existing in enumerate(self._config.steps):
                if existing.step_id == after:
                    self._config.steps.insert(i + 1, step)
                    return
        self._config.steps.append(step)
        logger.debug("Added step '%s' to pipeline '%s'", step.step_id, self.pipeline_id)

    def remove_step(self, step_id: str) -> bool:
        """Remove a step by ID."""
        before = len(self._config.steps)
        self._config.steps = [s for s in self._config.steps if s.step_id != step_id]
        return len(self._config.steps) < before

    def get_step(self, step_id: str) -> Optional[PipelineStep]:
        """Get a step by ID."""
        for step in self._config.steps:
            if step.step_id == step_id:
                return step
        return None

    async def execute(
        self, input_data: Optional[Dict[str, Any]] = None
    ) -> PipelineResult:
        """Execute the pipeline from start to finish.

        Args:
            input_data: Initial input data for the first step.

        Returns:
            PipelineResult with outputs and statistics.
        """
        import asyncio
        import time

        result = PipelineResult(pipeline_id=self.pipeline_id)
        current_data = dict(input_data or {})
        start_time = time.monotonic()

        for step in self._config.steps:
            elapsed = (time.monotonic() - start_time) * 1000
            if elapsed >= self._config.global_timeout_seconds * 1000:
                result.errors.append(f"Pipeline timed out after {self._config.global_timeout_seconds}s")
                result.success = False
                break

            step_result: Dict[str, Any] = {"step_id": step.step_id, "name": step.name}

            if step.condition:
                try:
                    if not step.condition(current_data):
                        step_result["status"] = "skipped"
                        result.step_results.append(step_result)
                        result.steps_skipped += 1
                        continue
                except Exception as exc:
                    step_result["status"] = "error"
                    step_result["error"] = str(exc)
                    result.step_results.append(step_result)
                    if self._config.abort_on_failure:
                        result.errors.append(f"Step '{step.step_id}' condition error: {exc}")
                        result.success = False
                        break
                    result.steps_failed += 1
                    continue

            step_input = dict(current_data)
            if step.input_transform:
                try:
                    step_input = step.input_transform(step_input)
                except Exception as exc:
                    logger.warning("Input transform failed for step '%s': %s", step.step_id, exc)

            try:
                if asyncio.iscoroutinefunction(step.processor):
                    if step.timeout_seconds:
                        output = await asyncio.wait_for(
                            step.processor(step_input), timeout=step.timeout_seconds
                        )
                    else:
                        output = await step.processor(step_input)
                else:
                    output = step.processor(step_input)

                if not isinstance(output, dict):
                    output = {"result": output}

                if step.output_transform:
                    try:
                        output = step.output_transform(output)
                    except Exception as exc:
                        logger.warning("Output transform failed for step '%s': %s", step.step_id, exc)

                step_result["status"] = "completed"
                step_result["output_keys"] = list(output.keys())
                current_data = output
                result.steps_completed += 1

            except asyncio.TimeoutError:
                error_msg = f"Step '{step.step_id}' timed out"
                step_result["status"] = "timeout"
                step_result["error"] = error_msg
                result.errors.append(error_msg)
                result.steps_failed += 1
                if self._config.abort_on_failure:
                    result.success = False
                    break
                if self._config.pass_through_failed:
                    pass

            except Exception as exc:
                error_msg = f"Step '{step.step_id}' failed: {exc}"
                step_result["status"] = "error"
                step_result["error"] = str(exc)
                result.errors.append(error_msg)
                result.steps_failed += 1
                if self._config.abort_on_failure:
                    result.success = False
                    break
                if step.skip_on_error:
                    logger.warning("Skipping failed step '%s'", step.step_id)

            result.step_results.append(step_result)

        result.final_output = current_data
        result.total_duration_ms = (time.monotonic() - start_time) * 1000
        self._execution_count += 1

        logger.info(
            "Pipeline '%s' completed: %d/%d steps succeeded (%.1fms)",
            self.pipeline_id,
            result.steps_completed,
            self.step_count,
            result.total_duration_ms,
        )
        return result

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the pipeline configuration."""
        return {
            "pipeline_id": self.pipeline_id,
            "name": self._config.name,
            "description": self._config.description,
            "steps": [
                {
                    "step_id": s.step_id,
                    "name": s.name,
                    "skip_on_error": s.skip_on_error,
                }
                for s in self._config.steps
            ],
            "global_timeout_seconds": self._config.global_timeout_seconds,
            "abort_on_failure": self._config.abort_on_failure,
        }

    @classmethod
    def create(
        cls,
        pipeline_id: Optional[str] = None,
        *,
        name: str = "Unnamed Pipeline",
        **kwargs: Any,
    ) -> "LinearPipeline":
        """Factory method to create a pipeline."""
        config = PipelineConfig(
            pipeline_id=pipeline_id or f"pipeline-{uuid.uuid4().hex[:8]}",
            name=name,
            **kwargs,
        )
        return cls(config)

    @classmethod
    def from_functions(
        cls,
        pipeline_id: str,
        name: str,
        functions: List[Callable[[Dict[str, Any]], Dict[str, Any]]],
    ) -> "LinearPipeline":
        """Create a pipeline from a list of functions.

        Args:
            pipeline_id: Pipeline identifier.
            name: Pipeline name.
            functions: List of processing functions.

        Returns:
            A configured LinearPipeline.
        """
        config = PipelineConfig(pipeline_id=pipeline_id, name=name)
        for i, func in enumerate(functions):
            step_name = getattr(func, "__name__", f"step_{i}")
            config.steps.append(PipelineStep(
                step_id=f"step_{i}",
                name=step_name,
                processor=func,
            ))
        return cls(config)

    def __repr__(self) -> str:
        return (
            f"LinearPipeline(id={self.pipeline_id!r}, name={self.name!r}, "
            f"steps={self.step_count})"
        )
