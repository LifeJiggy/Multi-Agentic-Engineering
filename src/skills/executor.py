"""Skill execution engine for the Multi-Agent Engineering System.

This module provides skill execution functionality including parameter substitution,
skill context management, output validation, execution history, and error handling
with retry logic.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

from .base import (
    SkillDefinition,
    SkillInputSchema,
    SkillOutputSchema,
    SkillStatus,
)

logger = logging.getLogger(__name__)


# --- Execution Enums ---

class ExecutionStatus(Enum):
    """Status of a skill execution."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    RETRYING = "retrying"
    TIMEOUT = "timeout"


class RetryStrategy(Enum):
    """Strategy for retrying failed executions."""
    NONE = "none"
    FIXED_DELAY = "fixed_delay"
    EXPONENTIAL_BACKOFF = "exponential_backoff"
    LINEAR_BACKOFF = "linear_backoff"


# --- Execution Context ---

@dataclass
class SkillContext:
    """Context for skill execution."""
    context_id: str = ""
    variables: Dict[str, Any] = field(default_factory=dict)
    environment: Dict[str, str] = field(default_factory=dict)
    parent_context: Optional[SkillContext] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    _created_at: datetime = field(default_factory=datetime.utcnow)

    def get_variable(self, name: str, default: Any = None) -> Any:
        """Get a variable from the context."""
        if name in self.variables:
            return self.variables[name]
        if self.parent_context:
            return self.parent_context.get_variable(name, default)
        return default

    def set_variable(self, name: str, value: Any) -> None:
        """Set a variable in the context."""
        self.variables[name] = value

    def get_all_variables(self) -> Dict[str, Any]:
        """Get all variables including from parent contexts."""
        all_vars = {}
        if self.parent_context:
            all_vars.update(self.parent_context.get_all_variables())
        all_vars.update(self.variables)
        return all_vars

    def merge(self, other: SkillContext) -> SkillContext:
        """Merge another context into this one."""
        merged_vars = self.get_all_variables()
        merged_vars.update(other.get_all_variables())

        return SkillContext(
            context_id=f"{self.context_id}:{other.context_id}",
            variables=merged_vars,
            environment={**self.environment, **other.environment},
            metadata={**self.metadata, **other.metadata},
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serialize context to dictionary."""
        return {
            "context_id": self.context_id,
            "variables": self.variables,
            "environment": self.environment,
            "metadata": self.metadata,
            "created_at": self._created_at.isoformat(),
        }


# --- Parameter Substitutor ---

class ParameterSubstitutor:
    """Substitute parameters in skill instructions and templates."""

    VARIABLE_PATTERN = re.compile(r'\$\{(\w+(?:\.\w+)*)\}')
    TEMPLATE_PATTERN = re.compile(r'\{\{(\w+(?:\.\w+)*)\}\}')
    ESCAPE_PATTERN = re.compile(r'\\\$\{|\{\{')

    def __init__(self):
        """Initialize the parameter substitutor."""
        self._custom_transforms: Dict[str, Callable[[Any], str]] = {}

    def substitute(
        self,
        template: str,
        context: SkillContext,
        strict: bool = False,
    ) -> str:
        """Substitute parameters in a template string."""
        result = template

        for match in self.VARIABLE_PATTERN.finditer(template):
            full_match = match.group(0)
            var_path = match.group(1)
            value = self._resolve_variable(var_path, context)

            if value is None:
                if strict:
                    raise ValueError(f"Variable '{var_path}' not found in context")
                continue

            substituted = self._format_value(var_path, value, context)
            result = result.replace(full_match, substituted)

        for match in self.TEMPLATE_PATTERN.finditer(result):
            full_match = match.group(0)
            var_path = match.group(1)
            value = self._resolve_variable(var_path, context)

            if value is None:
                if strict:
                    raise ValueError(f"Variable '{var_path}' not found in context")
                continue

            substituted = self._format_value(var_path, value, context)
            result = result.replace(full_match, substituted)

        return result

    def _resolve_variable(self, var_path: str, context: SkillContext) -> Any:
        """Resolve a variable path to its value."""
        parts = var_path.split(".")
        current: Any = context.get_all_variables()

        for part in parts:
            if isinstance(current, dict) and part in current:
                current = current[part]
            elif hasattr(current, part):
                current = getattr(current, part)
            else:
                return None

        return current

    def _format_value(
        self,
        var_path: str,
        value: Any,
        context: SkillContext,
    ) -> str:
        """Format a value for substitution."""
        base_name = var_path.split(".")[0]

        if base_name in self._custom_transforms:
            return self._custom_transforms[base_name](value)

        if isinstance(value, str):
            return value
        elif isinstance(value, (int, float)):
            return str(value)
        elif isinstance(value, bool):
            return "true" if value else "false"
        elif isinstance(value, (list, dict)):
            return json.dumps(value)
        else:
            return str(value)

    def register_transform(
        self,
        name: str,
        transform: Callable[[Any], str],
    ) -> None:
        """Register a custom transform for a variable."""
        self._custom_transforms[name] = transform

    def extract_variables(self, template: str) -> List[str]:
        """Extract all variable names from a template."""
        variables = set()
        for match in self.VARIABLE_PATTERN.finditer(template):
            variables.add(match.group(1))
        for match in self.TEMPLATE_PATTERN.finditer(template):
            variables.add(match.group(1))
        return sorted(variables)

    def validate_template(
        self,
        template: str,
        available_variables: Set[str],
    ) -> Tuple[bool, List[str]]:
        """Validate that all template variables are available."""
        errors = []
        required_vars = self.extract_variables(template)

        for var in required_vars:
            base_name = var.split(".")[0]
            if base_name not in available_variables:
                errors.append(f"Variable '{var}' is not available in context")

        return len(errors) == 0, errors


# --- Execution History ---

@dataclass
class ExecutionRecord:
    """Record of a skill execution."""
    execution_id: str = ""
    skill_id: str = ""
    skill_name: str = ""
    status: ExecutionStatus = ExecutionStatus.PENDING
    inputs: Dict[str, Any] = field(default_factory=dict)
    outputs: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    traceback_str: Optional[str] = None
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    duration_ms: float = 0.0
    retry_count: int = 0
    context_snapshot: Optional[Dict[str, Any]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize execution record to dictionary."""
        return {
            "execution_id": self.execution_id,
            "skill_id": self.skill_id,
            "skill_name": self.skill_name,
            "status": self.status.value,
            "inputs": self.inputs,
            "outputs": self.outputs,
            "error": self.error,
            "start_time": self.start_time.isoformat() if self.start_time else None,
            "end_time": self.end_time.isoformat() if self.end_time else None,
            "duration_ms": self.duration_ms,
            "retry_count": self.retry_count,
            "metadata": self.metadata,
        }


class ExecutionHistory:
    """Track execution history for skills."""

    def __init__(self, max_records: int = 1000):
        """Initialize execution history."""
        self._max_records = max_records
        self._records: List[ExecutionRecord] = []
        self._skill_records: Dict[str, List[ExecutionRecord]] = {}

    def add_record(self, record: ExecutionRecord) -> None:
        """Add an execution record."""
        self._records.append(record)

        if record.skill_id not in self._skill_records:
            self._skill_records[record.skill_id] = []
        self._skill_records[record.skill_id].append(record)

        if len(self._records) > self._max_records:
            self._trim_old_records()

    def get_records(
        self,
        skill_id: Optional[str] = None,
        status: Optional[ExecutionStatus] = None,
        limit: int = 100,
    ) -> List[ExecutionRecord]:
        """Get execution records with optional filters."""
        if skill_id:
            records = self._skill_records.get(skill_id, [])
        else:
            records = self._records

        if status:
            records = [r for r in records if r.status == status]

        return records[-limit:]

    def get_latest_record(self, skill_id: str) -> Optional[ExecutionRecord]:
        """Get the latest execution record for a skill."""
        records = self._skill_records.get(skill_id, [])
        return records[-1] if records else None

    def get_statistics(self, skill_id: Optional[str] = None) -> Dict[str, Any]:
        """Get execution statistics."""
        if skill_id:
            records = self._skill_records.get(skill_id, [])
        else:
            records = self._records

        if not records:
            return {"total": 0, "success_rate": 0.0}

        total = len(records)
        completed = sum(1 for r in records if r.status == ExecutionStatus.COMPLETED)
        failed = sum(1 for r in records if r.status == ExecutionStatus.FAILED)
        avg_duration = (
            sum(r.duration_ms for r in records) / total if total > 0 else 0.0
        )

        return {
            "total": total,
            "completed": completed,
            "failed": failed,
            "success_rate": completed / total if total > 0 else 0.0,
            "avg_duration_ms": avg_duration,
            "last_execution": records[-1].end_time.isoformat() if records else None,
        }

    def _trim_old_records(self) -> None:
        """Trim old records to stay within max_records."""
        trim_count = len(self._records) - self._max_records
        if trim_count <= 0:
            return

        self._records = self._records[trim_count:]

        self._skill_records.clear()
        for record in self._records:
            if record.skill_id not in self._skill_records:
                self._skill_records[record.skill_id] = []
            self._skill_records[record.skill_id].append(record)

    def clear(self) -> None:
        """Clear all execution records."""
        self._records.clear()
        self._skill_records.clear()


# --- Retry Handler ---

class RetryHandler:
    """Handle retry logic for failed skill executions."""

    def __init__(
        self,
        max_retries: int = 3,
        strategy: RetryStrategy = RetryStrategy.EXPONENTIAL_BACKOFF,
        base_delay: float = 1.0,
        max_delay: float = 30.0,
    ):
        """Initialize the retry handler."""
        self._max_retries = max_retries
        self._strategy = strategy
        self._base_delay = base_delay
        self._max_delay = max_delay

    def should_retry(
        self,
        attempt: int,
        error: Exception,
        record: ExecutionRecord,
    ) -> bool:
        """Determine if an execution should be retried."""
        if attempt >= self._max_retries:
            return False

        if self._strategy == RetryStrategy.NONE:
            return False

        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            return False

        if isinstance(error, ValueError):
            return False

        return True

    def get_delay(self, attempt: int) -> float:
        """Get the delay before the next retry."""
        if self._strategy == RetryStrategy.FIXED_DELAY:
            return self._base_delay
        elif self._strategy == RetryStrategy.EXPONENTIAL_BACKOFF:
            delay = self._base_delay * (2 ** attempt)
            return min(delay, self._max_delay)
        elif self._strategy == RetryStrategy.LINEAR_BACKOFF:
            delay = self._base_delay * (attempt + 1)
            return min(delay, self._max_delay)
        else:
            return 0.0

    def get_retry_info(self, attempt: int) -> Dict[str, Any]:
        """Get information about the next retry."""
        return {
            "attempt": attempt + 1,
            "max_retries": self._max_retries,
            "delay_seconds": self.get_delay(attempt),
            "strategy": self._strategy.value,
        }


# --- Output Validator ---

class OutputValidator:
    """Validate skill execution outputs."""

    def __init__(self):
        """Initialize the output validator."""
        self._custom_validators: Dict[str, Callable[[Any], bool]] = {}

    def validate(
        self,
        outputs: Dict[str, Any],
        schema: SkillOutputSchema,
    ) -> Tuple[bool, List[str]]:
        """Validate outputs against a schema."""
        is_valid, errors = schema.validate(outputs)

        for key, value in outputs.items():
            if key in self._custom_validators:
                if not self._custom_validators[key](value):
                    is_valid = False
                    errors.append(f"Custom validation failed for '{key}'")

        return is_valid, errors

    def validate_partial(
        self,
        outputs: Dict[str, Any],
        schema: SkillOutputSchema,
    ) -> Tuple[bool, List[str]]:
        """Validate partial outputs (not all fields required)."""
        errors = []
        field_map = {f.name: f for f in schema.fields}

        for key, value in outputs.items():
            if key in field_map:
                if not field_map[key].validate(value):
                    errors.append(f"Invalid value for field '{key}'")

        return len(errors) == 0, errors

    def register_validator(
        self,
        field_name: str,
        validator: Callable[[Any], bool],
    ) -> None:
        """Register a custom validator for a field."""
        self._custom_validators[field_name] = validator

    def sanitize_output(
        self,
        outputs: Dict[str, Any],
        schema: SkillOutputSchema,
    ) -> Dict[str, Any]:
        """Sanitize outputs to match schema field types."""
        sanitized = {}
        field_map = {f.name: f for f in schema.fields}

        for key, value in outputs.items():
            if key in field_map:
                field = field_map[key]
                sanitized[key] = self._coerce_type(value, field.schema_type.value)
            else:
                sanitized[key] = value

        return sanitized

    def _coerce_type(self, value: Any, target_type: str) -> Any:
        """Coerce a value to the target type."""
        try:
            if target_type == "string":
                return str(value)
            elif target_type == "integer":
                return int(value)
            elif target_type == "float":
                return float(value)
            elif target_type == "boolean":
                return bool(value)
        except (ValueError, TypeError):
            pass
        return value


# --- Skill Executor ---

class SkillExecutor:
    """Main skill execution engine."""

    def __init__(
        self,
        max_concurrent: int = 10,
        default_timeout: float = 300.0,
        retry_strategy: RetryStrategy = RetryStrategy.EXPONENTIAL_BACKOFF,
        max_retries: int = 3,
    ):
        """Initialize the skill executor."""
        self._max_concurrent = max_concurrent
        self._default_timeout = default_timeout
        self._semaphore = asyncio.Semaphore(max_concurrent)

        self._substitutor = ParameterSubstitutor()
        self._history = ExecutionHistory()
        self._retry_handler = RetryHandler(
            max_retries=max_retries,
            strategy=retry_strategy,
        )
        self._output_validator = OutputValidator()

        self._running_executions: Dict[str, asyncio.Task] = {}
        self._execution_counter = 0

    async def execute(
        self,
        skill: SkillDefinition,
        inputs: Dict[str, Any],
        context: Optional[SkillContext] = None,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Execute a skill with the given inputs."""
        if skill.status != SkillStatus.ACTIVE:
            raise ValueError(f"Skill '{skill.metadata.name}' is not active (status: {skill.status.value})")

        is_valid, errors = skill.validate_input(inputs)
        if not is_valid:
            raise ValueError(f"Invalid input: {'; '.join(errors)}")

        context = context or SkillContext()
        timeout = timeout or self._default_timeout

        self._execution_counter += 1
        execution_id = f"exec_{self._execution_counter}_{int(time.time() * 1000)}"

        record = ExecutionRecord(
            execution_id=execution_id,
            skill_id=skill.skill_id,
            skill_name=skill.metadata.name,
            inputs=inputs,
            start_time=datetime.utcnow(),
            context_snapshot=context.to_dict(),
        )

        try:
            async with self._semaphore:
                record.status = ExecutionStatus.RUNNING
                logger.info(f"Executing skill '{skill.metadata.name}' (id={execution_id})")

                substituted_inputs = self._substitute_parameters(inputs, context)

                if skill.execute_fn:
                    result = await asyncio.wait_for(
                        self._execute_function(skill, substituted_inputs, context),
                        timeout=timeout,
                    )
                else:
                    result = await self._execute_instructions(skill, substituted_inputs, context)

                is_valid, val_errors = self._output_validator.validate(
                    result, skill.output_schema
                )
                if not is_valid:
                    logger.warning(f"Output validation warnings: {val_errors}")

                record.outputs = result
                record.status = ExecutionStatus.COMPLETED
                record.end_time = datetime.utcnow()
                record.duration_ms = (
                    record.end_time - record.start_time
                ).total_seconds() * 1000

                self._history.add_record(record)
                logger.info(
                    f"Skill '{skill.metadata.name}' completed in "
                    f"{record.duration_ms:.1f}ms"
                )
                return result

        except asyncio.TimeoutError:
            record.status = ExecutionStatus.TIMEOUT
            record.error = f"Execution timed out after {timeout}s"
            record.end_time = datetime.utcnow()
            record.duration_ms = (
                record.end_time - record.start_time
            ).total_seconds() * 1000
            self._history.add_record(record)
            raise TimeoutError(f"Skill execution timed out after {timeout}s")

        except Exception as e:
            record.status = ExecutionStatus.FAILED
            record.error = str(e)
            record.traceback_str = traceback.format_exc()
            record.end_time = datetime.utcnow()
            record.duration_ms = (
                record.end_time - record.start_time
            ).total_seconds() * 1000
            self._history.add_record(record)

            if self._retry_handler.should_retry(0, e, record):
                delay = self._retry_handler.get_delay(0)
                logger.warning(
                    f"Skill '{skill.metadata.name}' failed, retrying in {delay}s: {e}"
                )
                await asyncio.sleep(delay)
                return await self.execute(
                    skill, inputs, context, timeout
                )

            raise

    async def execute_batch(
        self,
        skill: SkillDefinition,
        batch_inputs: List[Dict[str, Any]],
        context: Optional[SkillContext] = None,
        timeout: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """Execute a skill on a batch of inputs."""
        tasks = [
            self.execute(skill, inputs, context, timeout)
            for inputs in batch_inputs
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        processed = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                processed.append({
                    "error": str(result),
                    "index": i,
                    "status": "failed",
                })
            else:
                processed.append(result)

        return processed

    async def execute_chain(
        self,
        skills: List[SkillDefinition],
        initial_inputs: Dict[str, Any],
        context: Optional[SkillContext] = None,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Execute a chain of skills sequentially."""
        context = context or SkillContext()
        current_inputs = initial_inputs
        chain_outputs = {}

        for i, skill in enumerate(skills):
            logger.info(
                f"Chain step {i + 1}/{len(skills)}: executing '{skill.metadata.name}'"
            )

            result = await self.execute(skill, current_inputs, context, timeout)
            chain_outputs[skill.metadata.name] = result

            context.set_variable(f"step_{i}_output", result)
            current_inputs = result

        return chain_outputs

    async def _execute_function(
        self,
        skill: SkillDefinition,
        inputs: Dict[str, Any],
        context: SkillContext,
    ) -> Dict[str, Any]:
        """Execute a skill using its execute function."""
        if skill.execute_fn is None:
            raise ValueError("Skill has no execute function")

        result = skill.execute_fn(inputs, context)
        if asyncio.iscoroutine(result):
            result = await result

        if not isinstance(result, dict):
            result = {"result": result}

        return result

    async def _execute_instructions(
        self,
        skill: SkillDefinition,
        inputs: Dict[str, Any],
        context: SkillContext,
    ) -> Dict[str, Any]:
        """Execute a skill based on its instructions."""
        substituted_instructions = self._substitutor.substitute(
            skill.instructions, context
        )

        return {
            "instructions": substituted_instructions,
            "inputs": inputs,
            "status": "completed",
            "message": "Instructions processed successfully",
        }

    def _substitute_parameters(
        self,
        inputs: Dict[str, Any],
        context: SkillContext,
    ) -> Dict[str, Any]:
        """Substitute parameters in inputs using context."""
        substituted = {}
        for key, value in inputs.items():
            if isinstance(value, str):
                substituted[key] = self._substitutor.substitute(value, context)
            elif isinstance(value, dict):
                substituted[key] = self._substitute_parameters(value, context)
            elif isinstance(value, list):
                substituted[key] = [
                    self._substitutor.substitute(v, context) if isinstance(v, str) else v
                    for v in value
                ]
            else:
                substituted[key] = value
        return substituted

    def get_history(
        self,
        skill_id: Optional[str] = None,
        status: Optional[ExecutionStatus] = None,
        limit: int = 100,
    ) -> List[ExecutionRecord]:
        """Get execution history."""
        return self._history.get_records(skill_id, status, limit)

    def get_statistics(self, skill_id: Optional[str] = None) -> Dict[str, Any]:
        """Get execution statistics."""
        return self._history.get_statistics(skill_id)

    def get_running_executions(self) -> List[str]:
        """Get IDs of currently running executions."""
        return list(self._running_executions.keys())

    async def cancel_execution(self, execution_id: str) -> bool:
        """Cancel a running execution."""
        task = self._running_executions.get(execution_id)
        if task:
            task.cancel()
            return True
        return False

    def clear_history(self) -> None:
        """Clear execution history."""
        self._history.clear()

    def get_substitutor(self) -> ParameterSubstitutor:
        """Get the parameter substitutor."""
        return self._substitutor

    def get_output_validator(self) -> OutputValidator:
        """Get the output validator."""
        return self._output_validator


# --- Skill Execution Middleware ---

class ExecutionMiddleware:
    """Middleware for skill execution pipeline."""

    def __init__(self):
        """Initialize the middleware stack."""
        self._pre_hooks: List[Callable[[SkillDefinition, Dict[str, Any]], Any]] = []
        self._post_hooks: List[Callable[[SkillDefinition, Dict[str, Any], Dict[str, Any]], Any]] = []
        self._error_hooks: List[Callable[[SkillDefinition, Exception], Any]] = []

    def add_pre_hook(
        self,
        hook: Callable[[SkillDefinition, Dict[str, Any]], Any],
    ) -> None:
        """Add a pre-execution hook."""
        self._pre_hooks.append(hook)

    def add_post_hook(
        self,
        hook: Callable[[SkillDefinition, Dict[str, Any], Dict[str, Any]], Any],
    ) -> None:
        """Add a post-execution hook."""
        self._post_hooks.append(hook)

    def add_error_hook(
        self,
        hook: Callable[[SkillDefinition, Exception], Any],
    ) -> None:
        """Add an error hook."""
        self._error_hooks.append(hook)

    async def run_pre_hooks(
        self,
        skill: SkillDefinition,
        inputs: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Run all pre-execution hooks."""
        modified_inputs = inputs
        for hook in self._pre_hooks:
            result = hook(skill, modified_inputs)
            if asyncio.iscoroutine(result):
                result = await result
            if isinstance(result, dict):
                modified_inputs = result
        return modified_inputs

    async def run_post_hooks(
        self,
        skill: SkillDefinition,
        inputs: Dict[str, Any],
        outputs: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Run all post-execution hooks."""
        modified_outputs = outputs
        for hook in self._post_hooks:
            result = hook(skill, inputs, modified_outputs)
            if asyncio.iscoroutine(result):
                result = await result
            if isinstance(result, dict):
                modified_outputs = result
        return modified_outputs

    async def run_error_hooks(
        self,
        skill: SkillDefinition,
        error: Exception,
    ) -> None:
        """Run all error hooks."""
        for hook in self._error_hooks:
            result = hook(skill, error)
            if asyncio.iscoroutine(result):
                await result


# --- Module Exports ---

__all__ = [
    "ExecutionStatus",
    "RetryStrategy",
    "SkillContext",
    "ParameterSubstitutor",
    "ExecutionRecord",
    "ExecutionHistory",
    "RetryHandler",
    "OutputValidator",
    "SkillExecutor",
    "ExecutionMiddleware",
]
