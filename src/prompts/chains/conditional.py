"""
Conditional Prompt Chains for the Multi-Agent Engineering System.

Implements conditional branching logic based on step output, condition
evaluation, fallback branches, and chain composition.

Example usage::

    chain = ConditionalChain("router_chain")
    chain.add_branch_condition("classify", {
        "positive": "generate_positive_response",
        "negative": "generate_negative_response",
    })
    chain.add_fallback("generate_neutral_response")
    result = chain.run({"input": "I love this!"})
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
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
# Enums
# ---------------------------------------------------------------------------


class ConditionType(Enum):
    """Types of conditions for branching."""

    STRING_MATCH = "string_match"
    CONTAINS = "contains"
    REGEX = "regex"
    EQUALS_IGNORE_CASE = "equals_ignore_case"
    STARTS_WITH = "starts_with"
    ENDS_WITH = "ends_with"
    NUMERIC_GT = "numeric_gt"
    NUMERIC_LT = "numeric_lt"
    NUMERIC_EQ = "numeric_eq"
    KEY_EXISTS = "key_exists"
    CUSTOM = "custom"


class BranchResult(Enum):
    """Result of branch evaluation."""

    MATCHED = "matched"
    NO_MATCH = "no_match"
    ERROR = "error"


class ChainRunStatus(Enum):
    """Status of a conditional chain run."""

    IDLE = "idle"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class Condition:
    """A condition that evaluates chain state to determine branching."""

    name: str
    condition_type: ConditionType
    value: Any = None
    variable_name: str = ""
    custom_fn: Optional[Callable[[Dict[str, Any]], bool]] = None
    negated: bool = False
    priority: int = 50

    def evaluate(self, context: Dict[str, Any]) -> bool:
        """Evaluate this condition against the given context."""
        try:
            result = self._evaluate_inner(context)
            return not result if self.negated else result
        except Exception as exc:
            logger.warning("Condition '%s' evaluation error: %s", self.name, exc)
            return False

    def _evaluate_inner(self, context: Dict[str, Any]) -> bool:
        if self.condition_type == ConditionType.CUSTOM and self.custom_fn:
            return self.custom_fn(context)

        target_value = context.get(self.variable_name, "")

        if self.condition_type == ConditionType.STRING_MATCH:
            return str(target_value) == str(self.value)
        if self.condition_type == ConditionType.CONTAINS:
            return str(self.value) in str(target_value)
        if self.condition_type == ConditionType.REGEX:
            return bool(re.search(str(self.value), str(target_value)))
        if self.condition_type == ConditionType.EQUALS_IGNORE_CASE:
            return str(target_value).lower() == str(self.value).lower()
        if self.condition_type == ConditionType.STARTS_WITH:
            return str(target_value).startswith(str(self.value))
        if self.condition_type == ConditionType.ENDS_WITH:
            return str(target_value).endswith(str(self.value))
        if self.condition_type == ConditionType.NUMERIC_GT:
            return float(target_value) > float(self.value)
        if self.condition_type == ConditionType.NUMERIC_LT:
            return float(target_value) < float(self.value)
        if self.condition_type == ConditionType.NUMERIC_EQ:
            return float(target_value) == float(self.value)
        if self.condition_type == ConditionType.KEY_EXISTS:
            return self.value in context
        return False


@dataclass
class Branch:
    """A conditional branch in the chain."""

    name: str
    condition: Condition
    steps: List[str] = field(default_factory=list)
    target_chain: Optional[str] = None
    priority: int = 50
    enabled: bool = True
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class BranchPath:
    """Represents an evaluated branch path through the chain."""

    branch_name: str
    steps_executed: List[str]
    condition_results: Dict[str, bool]
    final_output: Optional[str] = None
    duration_ms: float = 0.0


@dataclass
class ConditionEvaluation:
    """Result of evaluating a set of conditions."""

    branch_name: str
    matched: bool
    condition_results: Dict[str, bool]
    evaluation_time_ms: float = 0.0


@dataclass
class ChainStepConfig:
    """Configuration for a step within a conditional chain."""

    name: str
    prompt_template: str
    output_key: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=list)
    enabled: bool = True

    @property
    def effective_output_key(self) -> str:
        return self.output_key or f"{self.name}_output"


@dataclass
class ChainBranchResult:
    """Result of executing a branch path."""

    branch_name: str
    outputs: Dict[str, str] = field(default_factory=dict)
    final_output: Optional[str] = None
    status: str = "completed"
    error: Optional[str] = None
    duration_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "branch_name": self.branch_name,
            "final_output": self.final_output,
            "status": self.status,
            "error": self.error,
            "duration_ms": self.duration_ms,
            "outputs": self.outputs,
        }


@dataclass
class ConditionalChainState:
    """State of a conditional chain during execution."""

    chain_id: str
    chain_name: str
    status: ChainRunStatus = ChainRunStatus.IDLE
    variables: Dict[str, Any] = field(default_factory=dict)
    branch_evaluations: List[ConditionEvaluation] = field(default_factory=list)
    active_branch: Optional[str] = None
    branch_results: List[ChainBranchResult] = field(default_factory=list)
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    error: Optional[str] = None
    fallback_used: bool = False

    @property
    def elapsed_seconds(self) -> float:
        if self.started_at is None:
            return 0.0
        end = self.finished_at or time.time()
        return end - self.started_at

    @property
    def final_output(self) -> Optional[str]:
        for br in reversed(self.branch_results):
            if br.final_output:
                return br.final_output
        return None


# ---------------------------------------------------------------------------
# Template Renderer
# ---------------------------------------------------------------------------


def _render(template: str, context: Dict[str, Any]) -> str:
    result = template
    for key, value in context.items():
        result = result.replace("{{" + key + "}}", str(value))
    return result


# ---------------------------------------------------------------------------
# ConditionalChain
# ---------------------------------------------------------------------------


class ConditionalChain:
    """Prompt chain with conditional branching based on output evaluation.

    Args:
        name: Chain name.
        description: Optional description.
        fallback_branch: Optional name of fallback branch.
        stop_on_first_match: Whether to stop evaluating after first match.
    """

    def __init__(
        self,
        name: str,
        description: str = "",
        fallback_branch: Optional[str] = None,
        stop_on_first_match: bool = True,
    ) -> None:
        self._name = name
        self._description = description
        self._fallback_branch = fallback_branch
        self._stop_on_first_match = stop_on_first_match
        self._branches: Dict[str, Branch] = {}
        self._steps: Dict[str, ChainStepConfig] = {}
        self._fallback_steps: List[str] = []
        self._state: Optional[ConditionalChainState] = None
        self._render_fn: Optional[Callable[[str, Dict[str, Any]], str]] = None
        self._lock = threading.Lock()
        logger.info("ConditionalChain '%s' created", name)

    @property
    def name(self) -> str:
        return self._name

    @property
    def state(self) -> Optional[ConditionalChainState]:
        return self._state

    # -- Step management ----------------------------------------------------

    def add_step(
        self,
        name: str,
        prompt_template: str,
        *,
        output_key: Optional[str] = None,
        enabled: bool = True,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ChainStepConfig:
        with self._lock:
            config = ChainStepConfig(
                name=name,
                prompt_template=prompt_template,
                output_key=output_key,
                metadata=metadata or {},
                enabled=enabled,
            )
            self._steps[name] = config
            return config

    def get_step(self, name: str) -> Optional[ChainStepConfig]:
        return self._steps.get(name)

    def list_steps(self) -> List[str]:
        return list(self._steps.keys())

    # -- Branch management --------------------------------------------------

    def add_branch(
        self,
        name: str,
        condition: Condition,
        steps: List[str],
        *,
        target_chain: Optional[str] = None,
        priority: int = 50,
        enabled: bool = True,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Branch:
        """Add a conditional branch."""
        with self._lock:
            branch = Branch(
                name=name,
                condition=condition,
                steps=steps,
                target_chain=target_chain,
                priority=priority,
                enabled=enabled,
                metadata=metadata or {},
            )
            self._branches[name] = branch
            logger.debug("Branch '%s' added to chain '%s'", name, self._name)
            return branch

    def add_branch_condition(
        self,
        variable_name: str,
        value_map: Dict[str, str],
        *,
        condition_type: ConditionType = ConditionType.EQUALS_IGNORE_CASE,
        priority: int = 50,
    ) -> List[Branch]:
        """Add multiple branches from a value→step mapping."""
        branches = []
        for value, step_name in value_map.items():
            condition = Condition(
                name=f"{variable_name}_eq_{value}",
                condition_type=condition_type,
                value=value,
                variable_name=variable_name,
            )
            branch = self.add_branch(
                name=f"branch_{value}",
                condition=condition,
                steps=[step_name],
                priority=priority,
            )
            branches.append(branch)
        return branches

    def add_regex_branch(
        self,
        variable_name: str,
        pattern: str,
        step_name: str,
        *,
        branch_name: Optional[str] = None,
        negated: bool = False,
    ) -> Branch:
        """Add a branch triggered by a regex match."""
        name = branch_name or f"regex_{variable_name}_{pattern[:20]}"
        condition = Condition(
            name=f"regex_{name}",
            condition_type=ConditionType.REGEX,
            value=pattern,
            variable_name=variable_name,
            negated=negated,
        )
        return self.add_branch(name, condition, [step_name])

    def add_custom_branch(
        self,
        name: str,
        custom_fn: Callable[[Dict[str, Any]], bool],
        steps: List[str],
        *,
        negated: bool = False,
        priority: int = 50,
    ) -> Branch:
        """Add a branch with a custom evaluation function."""
        condition = Condition(
            name=f"custom_{name}",
            condition_type=ConditionType.CUSTOM,
            custom_fn=custom_fn,
            negated=negated,
        )
        return self.add_branch(name, condition, steps, priority=priority)

    def remove_branch(self, name: str) -> bool:
        with self._lock:
            return self._branches.pop(name, None) is not None

    def enable_branch(self, name: str) -> bool:
        if name in self._branches:
            self._branches[name].enabled = True
            return True
        return False

    def disable_branch(self, name: str) -> bool:
        if name in self._branches:
            self._branches[name].enabled = False
            return True
        return False

    def get_branch(self, name: str) -> Optional[Branch]:
        return self._branches.get(name)

    def list_branches(self, enabled_only: bool = False) -> List[str]:
        if enabled_only:
            return [n for n, b in self._branches.items() if b.enabled]
        return list(self._branches.keys())

    # -- Fallback management ------------------------------------------------

    def set_fallback(self, steps: List[str]) -> None:
        self._fallback_steps = steps
        self._fallback_branch = "__fallback__"

    def set_fallback_chain(self, chain_name: str) -> None:
        self._fallback_branch = chain_name
        self._fallback_steps = []

    # -- Condition evaluation -----------------------------------------------

    def evaluate_conditions(
        self, context: Dict[str, Any]
    ) -> List[ConditionEvaluation]:
        """Evaluate all branch conditions against context."""
        evaluations: List[ConditionEvaluation] = []
        sorted_branches = sorted(
            self._branches.values(),
            key=lambda b: b.priority,
            reverse=True,
        )
        for branch in sorted_branches:
            if not branch.enabled:
                continue
            start = time.monotonic()
            matched = branch.condition.evaluate(context)
            elapsed = (time.monotonic() - start) * 1000
            evaluation = ConditionEvaluation(
                branch_name=branch.name,
                matched=matched,
                condition_results={branch.condition.name: matched},
                evaluation_time_ms=elapsed,
            )
            evaluations.append(evaluation)
        return evaluations

    def find_matching_branch(
        self, context: Dict[str, Any]
    ) -> Optional[Branch]:
        """Find the first matching branch."""
        sorted_branches = sorted(
            self._branches.values(),
            key=lambda b: b.priority,
            reverse=True,
        )
        for branch in sorted_branches:
            if not branch.enabled:
                continue
            if branch.condition.evaluate(context):
                return branch
        return None

    # -- Execution ----------------------------------------------------------

    def run(
        self,
        initial_context: Dict[str, Any],
        *,
        execute_fn: Optional[Callable[[str], str]] = None,
    ) -> Dict[str, Any]:
        """Run the conditional chain."""
        chain_id = str(uuid.uuid4())[:12]
        self._state = ConditionalChainState(
            chain_id=chain_id,
            chain_name=self._name,
            status=ChainRunStatus.RUNNING,
            variables=dict(initial_context),
            started_at=time.time(),
        )

        logger.info("ConditionalChain '%s' started (id=%s)", self._name, chain_id)

        evaluations = self.evaluate_conditions(self._state.variables)
        self._state.branch_evaluations = evaluations

        matching_branch = self.find_matching_branch(self._state.variables)

        if matching_branch:
            self._state.active_branch = matching_branch.name
            logger.info("Branch '%s' matched", matching_branch.name)

            if matching_branch.target_chain:
                result = ChainBranchResult(
                    branch_name=matching_branch.name,
                    status="completed",
                )
                self._state.branch_results.append(result)
            else:
                branch_result = self._execute_branch(
                    matching_branch, self._state.variables, execute_fn
                )
                self._state.branch_results.append(branch_result)
        else:
            logger.info("No branch matched, using fallback")
            self._state.fallback_used = True
            fallback_result = self._execute_fallback(
                self._state.variables, execute_fn
            )
            self._state.branch_results.append(fallback_result)

        self._state.status = ChainRunStatus.COMPLETED
        self._state.finished_at = time.time()

        return self._build_result()

    def _execute_branch(
        self,
        branch: Branch,
        variables: Dict[str, Any],
        execute_fn: Optional[Callable[[str], str]],
    ) -> ChainBranchResult:
        """Execute all steps in a branch."""
        start = time.monotonic()
        outputs: Dict[str, str] = {}
        context = dict(variables)

        for step_name in branch.steps:
            step_config = self._steps.get(step_name)
            if step_config is None:
                logger.warning("Step '%s' not found, skipping", step_name)
                continue
            if not step_config.enabled:
                continue

            rendered = _render(step_config.prompt_template, context)
            try:
                if execute_fn:
                    output = execute_fn(rendered)
                else:
                    output = f"[branch:{branch.name}] {rendered}"

                outputs[step_name] = output
                context[step_config.effective_output_key] = output
                context["last_output"] = output

            except Exception as exc:
                logger.error("Branch step '%s' failed: %s", step_name, exc)
                return ChainBranchResult(
                    branch_name=branch.name,
                    outputs=outputs,
                    final_output=outputs.get(step_name),
                    status="failed",
                    error=str(exc),
                    duration_ms=(time.monotonic() - start) * 1000,
                )

        final = list(outputs.values())[-1] if outputs else None
        return ChainBranchResult(
            branch_name=branch.name,
            outputs=outputs,
            final_output=final,
            status="completed",
            duration_ms=(time.monotonic() - start) * 1000,
        )

    def _execute_fallback(
        self,
        variables: Dict[str, Any],
        execute_fn: Optional[Callable[[str], str]],
    ) -> ChainBranchResult:
        """Execute the fallback path."""
        start = time.monotonic()
        context = dict(variables)
        outputs: Dict[str, str] = {}

        for step_name in self._fallback_steps:
            step_config = self._steps.get(step_name)
            if step_config is None:
                continue
            if not step_config.enabled:
                continue

            rendered = _render(step_config.prompt_template, context)
            try:
                if execute_fn:
                    output = execute_fn(rendered)
                else:
                    output = f"[fallback] {rendered}"
                outputs[step_name] = output
                context[step_config.effective_output_key] = output
            except Exception as exc:
                return ChainBranchResult(
                    branch_name="__fallback__",
                    status="failed",
                    error=str(exc),
                    duration_ms=(time.monotonic() - start) * 1000,
                )

        final = list(outputs.values())[-1] if outputs else None
        return ChainBranchResult(
            branch_name="__fallback__",
            outputs=outputs,
            final_output=final,
            status="completed",
            duration_ms=(time.monotonic() - start) * 1000,
        )

    # -- Visualisation ------------------------------------------------------

    def visualise(self) -> Dict[str, Any]:
        """Generate a visual representation of the chain structure."""
        state = self._state
        branches_info = []
        for name, branch in self._branches.items():
            info = {
                "name": name,
                "condition": {
                    "type": branch.condition.condition_type.value,
                    "variable": branch.condition.variable_name,
                    "value": str(branch.condition.value),
                    "negated": branch.condition.negated,
                },
                "steps": branch.steps,
                "enabled": branch.enabled,
                "priority": branch.priority,
                "matched": False,
            }
            if state:
                for eval_ in state.branch_evaluations:
                    if eval_.branch_name == name:
                        info["matched"] = eval_.matched
            branches_info.append(info)

        return {
            "chain_name": self._name,
            "description": self._description,
            "status": state.status.value if state else "idle",
            "branches": branches_info,
            "fallback": self._fallback_branch,
            "fallback_steps": self._fallback_steps,
            "active_branch": state.active_branch if state else None,
            "fallback_used": state.fallback_used if state else False,
        }

    def get_condition_trace(self) -> List[Dict[str, Any]]:
        """Get detailed condition evaluation trace."""
        if self._state is None:
            return []
        return [
            {
                "branch": ev.branch_name,
                "matched": ev.matched,
                "conditions": ev.condition_results,
                "time_ms": ev.evaluation_time_ms,
            }
            for ev in self._state.branch_evaluations
        ]

    # -- Import / Export ----------------------------------------------------

    def export_chain(self) -> Dict[str, Any]:
        return {
            "name": self._name,
            "description": self._description,
            "fallback_branch": self._fallback_branch,
            "stop_on_first_match": self._stop_on_first_match,
            "steps": {
                n: {"prompt_template": s.prompt_template, "output_key": s.output_key}
                for n, s in self._steps.items()
            },
            "branches": {
                n: {
                    "condition": {
                        "type": b.condition.condition_type.value,
                        "variable": b.condition.variable_name,
                        "value": str(b.condition.value),
                        "negated": b.condition.negated,
                    },
                    "steps": b.steps,
                    "priority": b.priority,
                    "enabled": b.enabled,
                }
                for n, b in self._branches.items()
            },
            "fallback_steps": self._fallback_steps,
        }

    # -- Stats --------------------------------------------------------------

    def get_stats(self) -> Dict[str, Any]:
        return {
            "chain_name": self._name,
            "total_steps": len(self._steps),
            "total_branches": len(self._branches),
            "enabled_branches": sum(1 for b in self._branches.values() if b.enabled),
            "has_fallback": bool(self._fallback_steps or self._fallback_branch),
            "status": self._state.status.value if self._state else "idle",
        }

    def _build_result(self) -> Dict[str, Any]:
        state = self._state
        if state is None:
            return {"error": "Chain was not executed"}
        return {
            "chain_name": self._name,
            "chain_id": state.chain_id,
            "status": state.status.value,
            "active_branch": state.active_branch,
            "fallback_used": state.fallback_used,
            "final_output": state.final_output,
            "branch_results": [br.to_dict() for br in state.branch_results],
            "elapsed_seconds": state.elapsed_seconds,
            "error": state.error,
        }

    def __repr__(self) -> str:
        return f"ConditionalChain(name={self._name!r}, branches={len(self._branches)})"
