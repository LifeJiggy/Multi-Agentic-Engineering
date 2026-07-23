"""Plan-Execute agent implementation for the Multi-Agent Engineering System.

Implements a two-phase agent that first decomposes a task into a structured plan,
then executes each step sequentially with progress tracking, error handling,
and re-planning on failure.
"""

from __future__ import annotations

import abc
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Sequence,
    Tuple,
    Union,
)

from src.agents.base import (
    AgentConfig,
    AgentResult,
    AgentState,
    BaseAgent,
    CheckpointData,
    EventPayload,
)

logger = logging.getLogger(__name__)


class StepStatus(Enum):
    """Status of a plan step."""

    PENDING = auto()
    IN_PROGRESS = auto()
    COMPLETED = auto()
    FAILED = auto()
    SKIPPED = auto()
    REPLANNED = auto()


@dataclass
class PlanStep:
    """A single step in a plan."""

    step_id: str
    description: str
    action_type: str = "execute"
    parameters: Dict[str, Any] = field(default_factory=dict)
    dependencies: List[str] = field(default_factory=list)
    status: StepStatus = StepStatus.PENDING
    result: Optional[str] = None
    error: Optional[str] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    attempt_count: int = 0
    max_attempts: int = 3

    @property
    def duration(self) -> Optional[float]:
        if self.start_time is None:
            return None
        end = self.end_time or time.time()
        return end - self.start_time

    @property
    def is_terminal(self) -> bool:
        return self.status in {
            StepStatus.COMPLETED,
            StepStatus.FAILED,
            StepStatus.SKIPPED,
        }

    @property
    def is_success(self) -> bool:
        return self.status == StepStatus.COMPLETED

    def mark_started(self) -> None:
        self.status = StepStatus.IN_PROGRESS
        self.start_time = time.time()
        self.attempt_count += 1

    def mark_completed(self, result: str) -> None:
        self.status = StepStatus.COMPLETED
        self.result = result
        self.end_time = time.time()

    def mark_failed(self, error: str) -> None:
        self.status = StepStatus.FAILED
        self.error = error
        self.end_time = time.time()

    def mark_skipped(self) -> None:
        self.status = StepStatus.SKIPPED
        self.end_time = time.time()

    def can_retry(self) -> bool:
        return self.status == StepStatus.FAILED and self.attempt_count < self.max_attempts

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_id": self.step_id,
            "description": self.description,
            "action_type": self.action_type,
            "parameters": self.parameters,
            "dependencies": self.dependencies,
            "status": self.status.name,
            "result": self.result,
            "error": self.error,
            "duration": self.duration,
            "attempt_count": self.attempt_count,
        }


@dataclass
class Plan:
    """A complete execution plan composed of ordered steps."""

    plan_id: str
    task: str
    steps: List[PlanStep] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    version: int = 1

    @property
    def total_steps(self) -> int:
        return len(self.steps)

    @property
    def completed_steps(self) -> int:
        return sum(1 for s in self.steps if s.status == StepStatus.COMPLETED)

    @property
    def failed_steps(self) -> List[PlanStep]:
        return [s for s in self.steps if s.status == StepStatus.FAILED]

    @property
    def progress_pct(self) -> float:
        if self.total_steps == 0:
            return 0.0
        return (self.completed_steps / self.total_steps) * 100

    @property
    def is_complete(self) -> bool:
        return all(s.is_terminal for s in self.steps)

    @property
    def has_failures(self) -> bool:
        return len(self.failed_steps) > 0

    def get_step(self, step_id: str) -> Optional[PlanStep]:
        for step in self.steps:
            if step.step_id == step_id:
                return step
        return None

    def get_ready_steps(self) -> List[PlanStep]:
        completed_ids = {s.step_id for s in self.steps if s.status == StepStatus.COMPLETED}
        skipped_ids = {s.step_id for s in self.steps if s.status == StepStatus.SKIPPED}
        done = completed_ids | skipped_ids
        ready = []
        for step in self.steps:
            if step.status != StepStatus.PENDING:
                continue
            if all(dep in done for dep in step.dependencies):
                ready.append(step)
        return ready

    def to_dict(self) -> Dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "task": self.task,
            "steps": [s.to_dict() for s in self.steps],
            "metadata": self.metadata,
            "version": self.version,
            "progress_pct": self.progress_pct,
        }

    def visualization(self) -> str:
        lines = [
            f"=== Plan: {self.plan_id} (v{self.version}) ===",
            f"Task: {self.task}",
            f"Progress: {self.progress_pct:.0f}% ({self.completed_steps}/{self.total_steps})",
            "",
        ]
        status_icons = {
            StepStatus.PENDING: "[ ]",
            StepStatus.IN_PROGRESS: "[>]",
            StepStatus.COMPLETED: "[x]",
            StepStatus.FAILED: "[!]",
            StepStatus.SKIPPED: "[-]",
            StepStatus.REPLANNED: "[~]",
        }
        for step in self.steps:
            icon = status_icons.get(step.status, "[?]")
            dep_str = f" (deps: {step.dependencies})" if step.dependencies else ""
            duration_str = f" ({step.duration:.1f}s)" if step.duration else ""
            attempt_str = f" [{step.attempt_count}x]" if step.attempt_count > 1 else ""
            lines.append(f"  {icon} {step.step_id}: {step.description}{dep_str}{duration_str}{attempt_str}")
            if step.error:
                lines.append(f"       ERROR: {step.error}")
        return "\n".join(lines)


@dataclass
class ExecutionProgress:
    """Tracks overall execution progress."""

    total_steps: int = 0
    completed_steps: int = 0
    failed_steps: int = 0
    skipped_steps: int = 0
    replan_count: int = 0
    total_duration: float = 0.0
    step_durations: Dict[str, float] = field(default_factory=dict)

    @property
    def success_rate(self) -> float:
        executed = self.completed_steps + self.failed_steps
        if executed == 0:
            return 0.0
        return self.completed_steps / executed

    def record_step(self, step: PlanStep) -> None:
        if step.duration is not None:
            self.step_durations[step.step_id] = step.duration
        if step.status == StepStatus.COMPLETED:
            self.completed_steps += 1
        elif step.status == StepStatus.FAILED:
            self.failed_steps += 1
        elif step.status == StepStatus.SKIPPED:
            self.skipped_steps += 1

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_steps": self.total_steps,
            "completed_steps": self.completed_steps,
            "failed_steps": self.failed_steps,
            "skipped_steps": self.skipped_steps,
            "success_rate": round(self.success_rate, 3),
            "replan_count": self.replan_count,
            "total_duration": round(self.total_duration, 3),
        }


class PlanParser:
    """Parses structured plan output from LLM into Plan objects."""

    STEP_PATTERN_NONE = None

    def parse_plan(self, task: str, raw_output: str) -> Plan:
        plan_id = str(uuid.uuid4())[:8]
        steps: List[PlanStep] = []

        lines = raw_output.strip().split("\n")
        current_step: Optional[PlanStep] = None

        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue

            if stripped.lower().startswith("step") and ":" in stripped:
                parts = stripped.split(":", 1)
                step_num = len(steps) + 1
                step_id = f"step_{step_num}"
                desc = parts[1].strip() if len(parts) > 1 else parts[0].strip()
                current_step = PlanStep(step_id=step_id, description=desc)
                steps.append(current_step)
            elif stripped.startswith("-") and current_step is not None:
                item = stripped.lstrip("- ").strip()
                if item.startswith("depends on:"):
                    deps = item.split(":", 1)[1].strip()
                    current_step.dependencies = [
                        d.strip() for d in deps.split(",") if d.strip()
                    ]
                elif item.startswith("action:"):
                    current_step.action_type = item.split(":", 1)[1].strip()
                else:
                    current_step.parameters.setdefault("subtasks", []).append(item)

        if not steps:
            steps = [
                PlanStep(
                    step_id="step_1",
                    description=raw_output.strip()[:200],
                    action_type="execute",
                )
            ]

        return Plan(plan_id=plan_id, task=task, steps=steps)

    def parse_step_result(self, raw_output: str) -> str:
        return raw_output.strip()


class PlanPromptBuilder:
    """Builds prompts for plan generation and re-planning."""

    PLAN_SYSTEM_TEMPLATE = (
        "You are a task planner. Given a task, decompose it into "
        "clear, actionable steps.\n\n"
        "Format your plan as:\n"
        "Step 1: <description>\n"
        "Step 2: <description>\n"
        "  - depends on: step_1\n"
        "  - action: <type>\n"
        "...\n\n"
        "Be specific and actionable. Each step should be independently "
        "verifiable."
    )

    PLAN_USER_TEMPLATE = "Create a plan for: {task}\n\nContext: {context}"

    REPLAN_SYSTEM_TEMPLATE = (
        "The current plan has a failure. Re-plan to work around it.\n"
        "Preserve successful steps. The failed step is: {failed_step}\n"
        "Error: {error}\n"
        "Available context from completed steps:\n{context}"
    )

    STEP_EXECUTE_TEMPLATE = (
        "Execute the following step in the plan:\n"
        "Step: {description}\n"
        "Context from previous steps:\n{context}\n\n"
        "Provide the result of executing this step."
    )

    def build_plan_prompt(self, task: str, context: Optional[Dict[str, Any]] = None) -> str:
        ctx_str = json.dumps(context, indent=2) if context else "None"
        return self.PLAN_USER_TEMPLATE.format(task=task, context=ctx_str)

    def build_replan_prompt(self, failed_step: PlanStep, plan: Plan, error: str) -> str:
        completed = [
            f"  {s.step_id}: {s.description} -> {s.result[:100] if s.result else 'N/A'}"
            for s in plan.steps
            if s.status == StepStatus.COMPLETED
        ]
        ctx_str = "\n".join(completed) if completed else "  None"
        return self.REPLAN_SYSTEM_TEMPLATE.format(
            failed_step=failed_step.description,
            error=error,
            context=ctx_str,
        )

    def build_step_prompt(self, step: PlanStep, context: str) -> str:
        return self.STEP_EXECUTE_TEMPLATE.format(
            description=step.description,
            context=context or "None",
        )


class PlanExecuteAgent(BaseAgent):
    """Plan-Execute agent with decomposition, sequential execution,
    progress tracking, and re-planning on failure.

    The agent first creates a structured plan, then executes each step
    sequentially. If a step fails, it can re-plan around the failure.
    """

    DEFAULT_CONFIG = AgentConfig(
        name="plan_execute_agent",
        max_steps=50,
        max_tokens=80000,
        max_time_seconds=600.0,
        temperature=0.5,
        checkpoint_interval=5,
    )

    def __init__(
        self,
        config: Optional[AgentConfig] = None,
        llm_fn: Optional[Callable[[str], str]] = None,
        step_executor: Optional[Callable[[PlanStep, str], str]] = None,
        max_replans: int = 3,
    ) -> None:
        super().__init__(config or self.DEFAULT_CONFIG)
        self._llm_fn = llm_fn or self._default_llm_fn
        self._step_executor = step_executor or self._default_step_executor
        self._max_replans = max_replans
        self._plan: Optional[Plan] = None
        self._progress = ExecutionProgress()
        self._parser = PlanParser()
        self._prompt_builder = PlanPromptBuilder()
        self._context_accumulator: List[str] = []

    @property
    def plan(self) -> Optional[Plan]:
        return self._plan

    @property
    def progress(self) -> ExecutionProgress:
        return self._progress

    def on_init(self) -> None:
        self._context_accumulator = []
        self._emit_event("plan_execute_init", {})

    def think(self, observation: str) -> str:
        if self._plan is None:
            return self._plan_task(observation)
        return self._decide_next_step(observation)

    def act(self, thought: str) -> str:
        if self._plan is None:
            return self._create_plan(thought)
        return self._execute_next_step(thought)

    def _plan_task(self, task: str) -> str:
        prompt = self._prompt_builder.build_plan_prompt(
            task, self._working_memory.get("context")
        )
        return self._llm_fn(
            f"{PlanPromptBuilder.PLAN_SYSTEM_TEMPLATE}\n\n{prompt}"
        )

    def _create_plan(self, plan_output: str) -> str:
        task = self._working_memory.get("context", {}).get("task", self._conversation_history[0]["content"] if self._conversation_history else "unknown")
        self._plan = self._parser.parse_plan(task, plan_output)
        self._progress.total_steps = self._plan.total_steps
        self._emit_event(
            "plan_created",
            {"plan_id": self._plan.plan_id, "steps": self._plan.total_steps},
        )
        self._working_memory["plan"] = self._plan.to_dict()
        return self._plan.visualization()

    def _decide_next_step(self, observation: str) -> str:
        if self._plan is None or self._plan.is_complete:
            return "Plan is complete."

        ready = self._plan.get_ready_steps()
        if not ready:
            if self._plan.has_failures:
                return self._handle_failure(observation)
            return "No ready steps and no failures."

        step = ready[0]
        context = "\n".join(self._context_accumulator[-5:])
        return self._prompt_builder.build_step_prompt(step, context)

    def _execute_next_step(self, thought: str) -> str:
        if self._plan is None:
            return "No plan created."

        ready = self._plan.get_ready_steps()
        if not ready:
            return "No steps ready for execution."

        step = ready[0]
        step.mark_started()
        self._emit_event("step_started", {"step_id": step.step_id, "description": step.description})

        try:
            result = self._step_executor(step, thought)
            step.mark_completed(result)
            self._progress.record_step(step)
            self._context_accumulator.append(f"[{step.step_id}] {result[:200]}")
            self._emit_event(
                "step_completed",
                {"step_id": step.step_id, "result": result[:300]},
            )
            self._working_memory[f"result_{step.step_id}"] = result[:1000]
            return result
        except Exception as exc:
            error_msg = str(exc)
            step.mark_failed(error_msg)
            self._progress.record_step(step)
            self._emit_event(
                "step_failed",
                {"step_id": step.step_id, "error": error_msg},
            )
            if step.can_retry():
                step.status = StepStatus.PENDING
                return f"Step {step.step_id} failed (will retry): {error_msg}"
            return f"Step {step.step_id} failed: {error_msg}"

    def _handle_failure(self, observation: str) -> str:
        if self._progress.replan_count >= self._max_replans:
            return f"Max replans ({self._max_replans}) reached. Aborting."

        failed_steps = self._plan.failed_steps
        if not failed_steps:
            return "No failed steps to re-plan."

        self._progress.replan_count += 1
        failed = failed_steps[0]
        replan_prompt = self._prompt_builder.build_replan_prompt(
            failed, self._plan, failed.error or "Unknown error"
        )
        self._emit_event(
            "replan_triggered",
            {
                "failed_step": failed.step_id,
                "replan_number": self._progress.replan_count,
            },
        )

        new_plan_output = self._llm_fn(replan_prompt)
        new_plan = self._parser.parse_plan(self._plan.task, new_plan_output)

        completed_ids = {
            s.step_id for s in self._plan.steps if s.status == StepStatus.COMPLETED
        }
        preserved = [
            s for s in new_plan.steps if s.step_id in completed_ids
        ]
        remaining = [
            s for s in new_plan.steps if s.step_id not in completed_ids
        ]
        new_plan.steps = preserved + remaining
        new_plan.version = self._plan.version + 1
        new_plan.plan_id = self._plan.plan_id

        self._plan = new_plan
        self._progress.total_steps = self._plan.total_steps
        self._working_memory["plan"] = self._plan.to_dict()
        self._emit_event("plan_updated", {"version": self._plan.version})
        return self._plan.visualization()

    def observe(self, action_result: str) -> str:
        if self._plan and self._plan.is_complete:
            return self._synthesize_results(action_result)
        return action_result

    def _synthesize_results(self, last_result: str) -> str:
        results = []
        for step in self._plan.steps:
            if step.result:
                results.append(f"[{step.step_id}] {step.description}: {step.result[:200]}")
        self._working_memory["final_results"] = results
        return "\n".join(results) if results else last_result

    def should_continue(self) -> bool:
        if super().should_continue() is False:
            return False
        if self._plan is None:
            return True
        if self._plan.is_complete:
            return False
        return True

    def run(self, initial_input: str, context: Optional[Dict[str, Any]] = None) -> AgentResult:
        if context is None:
            context = {}
        context["task"] = initial_input
        result = super().run(initial_input, context)
        if self._plan:
            result.metadata["plan"] = self._plan.to_dict()
            result.metadata["visualization"] = self._plan.visualization()
            result.metadata["execution_progress"] = self._progress.to_dict()
        return result

    def _default_llm_fn(self, prompt: str) -> str:
        raise NotImplementedError("No LLM function provided.")

    def _default_step_executor(self, step: PlanStep, context: str) -> str:
        prompt = f"Execute: {step.description}\nContext: {context}"
        return self._llm_fn(prompt)

    def format_plan(self) -> str:
        if self._plan is None:
            return "No plan created."
        return self._plan.visualization()

    def get_completed_results(self) -> Dict[str, str]:
        if self._plan is None:
            return {}
        return {
            s.step_id: s.result
            for s in self._plan.steps
            if s.status == StepStatus.COMPLETED and s.result
        }

    def get_pending_steps(self) -> List[PlanStep]:
        """Return all steps that are still pending."""
        if self._plan is None:
            return []
        return [s for s in self._plan.steps if s.status == StepStatus.PENDING]

    def get_failed_steps(self) -> List[PlanStep]:
        """Return all failed steps."""
        if self._plan is None:
            return []
        return self._plan.failed_steps

    def get_step_by_id(self, step_id: str) -> Optional[PlanStep]:
        """Get a specific step by its ID."""
        if self._plan is None:
            return None
        return self._plan.get_step(step_id)

    def get_plan_version(self) -> int:
        """Return the current plan version number."""
        if self._plan is None:
            return 0
        return self._plan.version

    def get_progress_percentage(self) -> float:
        """Return the current progress percentage."""
        if self._plan is None:
            return 0.0
        return self._plan.progress_pct

    def get_execution_summary(self) -> Dict[str, Any]:
        """Return a comprehensive execution summary."""
        summary: Dict[str, Any] = {
            "steps_total": self._progress.total_steps,
            "steps_completed": self._progress.completed_steps,
            "steps_failed": self._progress.failed_steps,
            "replan_count": self._progress.replan_count,
            "success_rate": self._progress.success_rate,
        }
        if self._plan:
            summary["plan_version"] = self._plan.version
            summary["progress_pct"] = self._plan.progress_pct
            summary["duration"] = self._plan.created_at
        return summary

    def cancel_all_pending(self) -> int:
        """Cancel all pending steps. Returns count cancelled."""
        if self._plan is None:
            return 0
        count = 0
        for step in self._plan.steps:
            if step.status == StepStatus.PENDING:
                step.mark_skipped()
                self._progress.record_step(step)
                count += 1
        return count

    def reset_plan(self) -> None:
        """Reset the plan and progress for a fresh start."""
        self._plan = None
        self._progress = ExecutionProgress()
        self._context_accumulator.clear()
        self._phase = "plan"

    def export_plan(self) -> Dict[str, Any]:
        """Export the current plan as a dictionary."""
        if self._plan is None:
            return {}
        return {
            "plan": self._plan.to_dict(),
            "progress": self._progress.to_dict(),
            "context": self._context_accumulator,
        }

    def __repr__(self) -> str:
        plan_info = f"steps={self._plan.total_steps}" if self._plan else "no plan"
        return (
            f"PlanExecuteAgent(id={self._config.agent_id!r}, "
            f"{plan_info}, progress={self._progress.success_rate:.0%})"
        )
