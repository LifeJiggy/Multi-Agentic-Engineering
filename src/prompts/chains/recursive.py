"""
Recursive Prompt Chains for the Multi-Agent Engineering System.

Implements recursive chains with depth limits, self-referential prompts,
iterative refinement, and convergence detection.

Example usage::

    chain = RecursiveChain("refine_chain", max_depth=5)
    chain.set_prompt("Refine this text: {{current_output}}")
    chain.set_convergence_check(lambda prev, cur: prev == cur)
    result = chain.run({"current_output": "Initial draft"})
"""

from __future__ import annotations

import hashlib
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
# Enums
# ---------------------------------------------------------------------------


class RecursionStrategy(Enum):
    """Strategy for recursive chain execution."""

    ITERATIVE_REFINEMENT = "iterative_refinement"
    SELF_IMPROVE = "self_improve"
    TREE_EXPLORATION = "tree_exploration"
    DECOMPOSE_RECOMPOSE = "decompose_recompose"
    CRITIQUE_ITERATE = "critique_iterate"


class ConvergenceMethod(Enum):
    """Method used to detect convergence."""

    EXACT_MATCH = "exact_match"
    SIMILARITY_THRESHOLD = "similarity_threshold"
    NO_IMPROVEMENT = "no_improvement"
    CUSTOM_FUNCTION = "custom_function"
    MAX_SCORE_REACHED = "max_score_reached"


class RecursionStatus(Enum):
    """Status of a recursive chain execution."""

    IDLE = "idle"
    RECURSING = "recursing"
    CONVERGED = "converged"
    MAX_DEPTH_REACHED = "max_depth_reached"
    FAILED = "failed"
    CANCELLED = "cancelled"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class RecursionStep:
    """A single iteration in a recursive chain."""

    depth: int
    input_text: str
    output_text: str
    score: Optional[float] = None
    improved: bool = False
    duration_ms: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    @property
    def delta_from_previous(self) -> Optional[float]:
        return self.metadata.get("delta")


@dataclass
class ConvergenceConfig:
    """Configuration for convergence detection."""

    method: ConvergenceMethod = ConvergenceMethod.NO_IMPROVEMENT
    threshold: float = 0.01
    min_iterations: int = 2
    patience: int = 3
    score_fn: Optional[Callable[[str, str], float]] = None
    custom_fn: Optional[Callable[[str, str], bool]] = None
    target_score: Optional[float] = None


@dataclass
class RecursiveChainState:
    """State of a recursive chain during execution."""

    chain_id: str
    chain_name: str
    status: RecursionStatus = RecursionStatus.IDLE
    variables: Dict[str, Any] = field(default_factory=dict)
    steps: List[RecursionStep] = field(default_factory=list)
    current_depth: int = 0
    max_depth: int = 10
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    error: Optional[str] = None
    converged: bool = False
    convergence_reason: str = ""
    best_output: Optional[str] = None
    best_score: Optional[float] = None
    improvement_history: List[float] = field(default_factory=list)

    @property
    def elapsed_seconds(self) -> float:
        if self.started_at is None:
            return 0.0
        end = self.finished_at or time.time()
        return end - self.started_at

    @property
    def iteration_count(self) -> int:
        return len(self.steps)

    @property
    def final_output(self) -> Optional[str]:
        if self.best_output:
            return self.best_output
        if self.steps:
            return self.steps[-1].output_text
        return None

    @property
    def average_improvement(self) -> float:
        if not self.improvement_history:
            return 0.0
        return sum(self.improvement_history) / len(self.improvement_history)


@dataclass
class RefinementResult:
    """Result of a full recursive refinement process."""

    chain_name: str
    initial_input: str
    final_output: Optional[str]
    total_iterations: int
    converged: bool
    convergence_reason: str
    total_duration_ms: float
    improvement_history: List[float]
    steps_summary: List[Dict[str, Any]]
    best_score: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chain_name": self.chain_name,
            "initial_input": self.initial_input,
            "final_output": self.final_output,
            "total_iterations": self.total_iterations,
            "converged": self.converged,
            "convergence_reason": self.convergence_reason,
            "total_duration_ms": self.total_duration_ms,
            "improvement_history": self.improvement_history,
            "best_score": self.best_score,
        }


@dataclass
class IterationCallback:
    """Callback invoked after each recursion iteration."""

    fn: Callable[[RecursionStep, Dict[str, Any]], None]
    name: str = ""


# ---------------------------------------------------------------------------
# Similarity Helpers
# ---------------------------------------------------------------------------


def _simple_similarity(a: str, b: str) -> float:
    """Jaccard token similarity."""
    tokens_a = set(a.lower().split())
    tokens_b = set(b.lower().split())
    if not tokens_a or not tokens_b:
        return 0.0
    intersection = tokens_a & tokens_b
    union = tokens_a | tokens_b
    return len(intersection) / len(union)


# ---------------------------------------------------------------------------
# Template Renderer
# ---------------------------------------------------------------------------


def _render(template: str, context: Dict[str, Any]) -> str:
    result = template
    for key, value in context.items():
        result = result.replace("{{" + key + "}}", str(value))
    return result


# ---------------------------------------------------------------------------
# RecursiveChain
# ---------------------------------------------------------------------------


class RecursiveChain:
    """Recursive prompt chain with depth limits and convergence detection.

    Args:
        name: Chain name.
        description: Optional description.
        max_depth: Maximum recursion depth.
        strategy: Recursion strategy.
        convergence: Convergence configuration.
    """

    def __init__(
        self,
        name: str,
        description: str = "",
        max_depth: int = 10,
        strategy: RecursionStrategy = RecursionStrategy.ITERATIVE_REFINEMENT,
        convergence: Optional[ConvergenceConfig] = None,
    ) -> None:
        self._name = name
        self._description = description
        self._max_depth = max_depth
        self._strategy = strategy
        self._convergence = convergence or ConvergenceConfig()
        self._prompt_template: str = ""
        self._critique_template: str = ""
        self._decompose_template: str = ""
        self._recompose_template: str = ""
        self._callbacks: List[IterationCallback] = []
        self._state: Optional[RecursiveChainState] = None
        self._render_fn: Optional[Callable[[str, Dict[str, Any]], str]] = None
        self._score_fn: Optional[Callable[[str], float]] = None
        self._lock = threading.Lock()
        logger.info(
            "RecursiveChain '%s' created (max_depth=%d, strategy=%s)",
            name,
            max_depth,
            strategy.value,
        )

    @property
    def name(self) -> str:
        return self._name

    @property
    def state(self) -> Optional[RecursiveChainState]:
        return self._state

    def set_render_function(self, fn: Callable[[str, Dict[str, Any]], str]) -> None:
        self._render_fn = fn

    def set_score_function(self, fn: Callable[[str], float]) -> None:
        """Set a scoring function to evaluate output quality."""
        self._score_fn = fn

    # -- Template management ------------------------------------------------

    def set_prompt(self, template: str) -> None:
        """Set the main recursive prompt template."""
        self._prompt_template = template

    def set_critique_template(self, template: str) -> None:
        """Set a critique template for critique-iterate strategy."""
        self._critique_template = template

    def set_decompose_template(self, template: str) -> None:
        """Set a decomposition template."""
        self._decompose_template = template

    def set_recompose_template(self, template: str) -> None:
        """Set a recomposition template."""
        self._recompose_template = template

    # -- Convergence configuration ------------------------------------------

    def set_convergence_check(
        self,
        fn: Callable[[str, str], bool],
        *,
        min_iterations: int = 2,
        patience: int = 3,
    ) -> None:
        """Set a custom convergence check function."""
        self._convergence = ConvergenceConfig(
            method=ConvergenceMethod.CUSTOM_FUNCTION,
            custom_fn=fn,
            min_iterations=min_iterations,
            patience=patience,
        )

    def set_similarity_convergence(
        self,
        threshold: float = 0.95,
        *,
        min_iterations: int = 2,
        patience: int = 3,
    ) -> None:
        """Set similarity-based convergence."""
        self._convergence = ConvergenceConfig(
            method=ConvergenceMethod.SIMILARITY_THRESHOLD,
            threshold=threshold,
            min_iterations=min_iterations,
            patience=patience,
        )

    def set_no_improvement_convergence(
        self,
        patience: int = 3,
        *,
        min_iterations: int = 2,
    ) -> None:
        """Set no-improvement convergence (stop when score stops improving)."""
        self._convergence = ConvergenceConfig(
            method=ConvergenceMethod.NO_IMPROVEMENT,
            patience=patience,
            min_iterations=min_iterations,
        )

    def set_target_score(self, target: float) -> None:
        """Set a target score for max-score-reached convergence."""
        self._convergence.target_score = target
        self._convergence.method = ConvergenceMethod.MAX_SCORE_REACHED

    # -- Callbacks ----------------------------------------------------------

    def add_callback(self, fn: Callable[[RecursionStep, Dict[str, Any]], None], name: str = "") -> None:
        self._callbacks.append(IterationCallback(fn=fn, name=name))

    # -- Execution ----------------------------------------------------------

    def run(
        self,
        initial_context: Dict[str, Any],
        *,
        execute_fn: Optional[Callable[[str], str]] = None,
    ) -> Dict[str, Any]:
        """Run the recursive chain until convergence or max depth."""
        chain_id = str(uuid.uuid4())[:12]
        self._state = RecursiveChainState(
            chain_id=chain_id,
            chain_name=self._name,
            status=RecursionStatus.RECURSING,
            variables=dict(initial_context),
            max_depth=self._max_depth,
            started_at=time.time(),
        )

        logger.info("RecursiveChain '%s' started (id=%s)", self._name, chain_id)

        current_output = initial_context.get("current_output", initial_context.get("input", ""))
        if not current_output:
            current_output = initial_context.get("input", "")

        self._state.best_output = current_output
        if self._score_fn:
            self._state.best_score = self._score_fn(current_output)

        no_improvement_count = 0

        for depth in range(self._max_depth):
            self._state.current_depth = depth

            rendered = self._render_prompt(depth, current_output, self._state.variables)

            start = time.monotonic()
            try:
                if execute_fn:
                    new_output = execute_fn(rendered)
                else:
                    new_output = f"[iteration {depth + 1}] {rendered}"
            except Exception as exc:
                self._state.status = RecursionStatus.FAILED
                self._state.error = str(exc)
                self._state.finished_at = time.time()
                logger.error("RecursiveChain '%s' failed at depth %d: %s", self._name, depth, exc)
                return self._build_result()

            duration_ms = (time.monotonic() - start) * 1000

            score = None
            improved = False
            delta = 0.0
            if self._score_fn:
                score = self._score_fn(new_output)
                if self._state.best_score is not None:
                    delta = score - self._state.best_score
                    improved = score > self._state.best_score
                if improved or self._state.best_score is None:
                    self._state.best_output = new_output
                    self._state.best_score = score
                self._state.improvement_history.append(delta)
            else:
                if new_output != current_output:
                    improved = True
                self._state.best_output = new_output

            step = RecursionStep(
                depth=depth,
                input_text=rendered[:500],
                output_text=new_output,
                score=score,
                improved=improved,
                duration_ms=duration_ms,
                metadata={"delta": delta},
            )
            self._state.steps.append(step)

            for callback in self._callbacks:
                try:
                    callback.fn(step, self._state.variables)
                except Exception as cb_exc:
                    logger.warning("Callback '%s' error: %s", callback.name, cb_exc)

            if not improved:
                no_improvement_count += 1
            else:
                no_improvement_count = 0

            if self._check_convergence(depth, current_output, new_output, no_improvement_count, score):
                self._state.converged = True
                self._state.convergence_reason = self._convergence_reason_text(
                    depth, no_improvement_count, score
                )
                self._state.status = RecursionStatus.CONVERGED
                self._state.finished_at = time.time()
                logger.info(
                    "RecursiveChain '%s' converged at depth %d: %s",
                    self._name,
                    depth,
                    self._state.convergence_reason,
                )
                return self._build_result()

            current_output = new_output

        self._state.status = RecursionStatus.MAX_DEPTH_REACHED
        self._state.convergence_reason = f"Maximum depth ({self._max_depth}) reached"
        self._state.finished_at = time.time()
        logger.info("RecursiveChain '%s' reached max depth %d", self._name, self._max_depth)
        return self._build_result()

    def _render_prompt(self, depth: int, current_output: str, variables: Dict[str, Any]) -> str:
        """Render the prompt for the current iteration."""
        context = dict(variables)
        context["current_output"] = current_output
        context["depth"] = str(depth)
        context["iteration"] = str(depth + 1)

        template = self._prompt_template
        if self._strategy == RecursionStrategy.CRITIQUE_ITERATE and depth % 2 == 1 and self._critique_template:
            template = self._critique_template

        if self._render_fn:
            return self._render_fn(template, context)
        return _render(template, context)

    def _check_convergence(
        self,
        depth: int,
        prev_output: str,
        current_output: str,
        no_improvement_count: int,
        current_score: Optional[float],
    ) -> bool:
        """Check if convergence criteria are met."""
        min_iters = self._convergence.min_iterations
        if depth + 1 < min_iters:
            return False

        method = self._convergence.method

        if method == ConvergenceMethod.EXACT_MATCH:
            return prev_output == current_output

        if method == ConvergenceMethod.SIMILARITY_THRESHOLD:
            sim = _simple_similarity(prev_output, current_output)
            return sim >= self._convergence.threshold

        if method == ConvergenceMethod.NO_IMPROVEMENT:
            return no_improvement_count >= self._convergence.patience

        if method == ConvergenceMethod.MAX_SCORE_REACHED:
            if current_score is not None and self._convergence.target_score is not None:
                return current_score >= self._convergence.target_score

        if method == ConvergenceMethod.CUSTOM_FUNCTION and self._convergence.custom_fn:
            return self._convergence.custom_fn(prev_output, current_output)

        return False

    def _convergence_reason_text(
        self, depth: int, no_improvement_count: int, score: Optional[float]
    ) -> str:
        method = self._convergence.method
        if method == ConvergenceMethod.EXACT_MATCH:
            return "Output stabilised (exact match)"
        if method == ConvergenceMethod.SIMILARITY_THRESHOLD:
            return f"Similarity threshold ({self._convergence.threshold}) met"
        if method == ConvergenceMethod.NO_IMPROVEMENT:
            return f"No improvement for {self._convergence.patience} iterations"
        if method == ConvergenceMethod.MAX_SCORE_REACHED and score is not None:
            return f"Target score {self._convergence.target_score} reached (actual: {score:.4f})"
        if method == ConvergenceMethod.CUSTOM_FUNCTION:
            return "Custom convergence function returned True"
        return "Convergence detected"

    # -- Self-improvement variant -------------------------------------------

    def run_self_improve(
        self,
        initial_text: str,
        *,
        execute_fn: Optional[Callable[[str], str]] = None,
        improve_instruction: str = "Improve this text while preserving meaning:",
    ) -> Dict[str, Any]:
        """Run with self-improvement strategy (prompt = improve_instruction + current)."""
        original_strategy = self._strategy
        original_template = self._prompt_template
        self._strategy = RecursionStrategy.SELF_IMPROVE
        self._prompt_template = f"{improve_instruction}\n\n{{{{current_output}}}}"

        result = self.run(
            {"current_output": initial_text, "input": initial_text},
            execute_fn=execute_fn,
        )

        self._strategy = original_strategy
        self._prompt_template = original_template
        return result

    # -- Visualisation & introspection --------------------------------------

    def visualise(self) -> Dict[str, Any]:
        """Generate a visual representation of the recursion."""
        state = self._state
        steps_info = [
            {
                "depth": s.depth,
                "score": s.score,
                "improved": s.improved,
                "duration_ms": s.duration_ms,
                "output_preview": s.output_text[:100] + "..." if len(s.output_text) > 100 else s.output_text,
            }
            for s in (state.steps if state else [])
        ]
        return {
            "chain_name": self._name,
            "strategy": self._strategy.value,
            "max_depth": self._max_depth,
            "status": state.status.value if state else "idle",
            "current_depth": state.current_depth if state else 0,
            "converged": state.converged if state else False,
            "convergence_reason": state.convergence_reason if state else "",
            "total_iterations": state.iteration_count if state else 0,
            "steps": steps_info,
            "improvement_history": state.improvement_history if state else [],
        }

    def get_improvement_curve(self) -> List[Dict[str, Any]]:
        """Get the improvement curve over iterations."""
        if self._state is None:
            return []
        cumulative = 0.0
        curve = []
        for i, delta in enumerate(self._state.improvement_history):
            cumulative += delta
            curve.append({
                "iteration": i + 1,
                "delta": delta,
                "cumulative": cumulative,
                "score": self._state.steps[i].score if i < len(self._state.steps) else None,
            })
        return curve

    # -- Import / Export ----------------------------------------------------

    def export_chain(self) -> Dict[str, Any]:
        return {
            "name": self._name,
            "description": self._description,
            "max_depth": self._max_depth,
            "strategy": self._strategy.value,
            "prompt_template": self._prompt_template,
            "critique_template": self._critique_template,
            "convergence": {
                "method": self._convergence.method.value,
                "threshold": self._convergence.threshold,
                "min_iterations": self._convergence.min_iterations,
                "patience": self._convergence.patience,
            },
        }

    @classmethod
    def import_chain(cls, data: Dict[str, Any]) -> "RecursiveChain":
        conv_data = data.get("convergence", {})
        convergence = ConvergenceConfig(
            method=ConvergenceMethod(conv_data.get("method", "no_improvement")),
            threshold=conv_data.get("threshold", 0.01),
            min_iterations=conv_data.get("min_iterations", 2),
            patience=conv_data.get("patience", 3),
        )
        chain = cls(
            name=data["name"],
            description=data.get("description", ""),
            max_depth=data.get("max_depth", 10),
            strategy=RecursionStrategy(data.get("strategy", "iterative_refinement")),
            convergence=convergence,
        )
        if data.get("prompt_template"):
            chain.set_prompt(data["prompt_template"])
        if data.get("critique_template"):
            chain.set_critique_template(data["critique_template"])
        return chain

    # -- Stats --------------------------------------------------------------

    def get_stats(self) -> Dict[str, Any]:
        state = self._state
        return {
            "chain_name": self._name,
            "strategy": self._strategy.value,
            "max_depth": self._max_depth,
            "status": state.status.value if state else "idle",
            "iterations_completed": state.iteration_count if state else 0,
            "converged": state.converged if state else False,
            "best_score": state.best_score if state else None,
            "elapsed_ms": state.elapsed_seconds * 1000 if state else 0,
            "average_improvement": state.average_improvement if state else 0.0,
        }

    def _build_result(self) -> Dict[str, Any]:
        state = self._state
        if state is None:
            return {"error": "Chain was not executed"}

        steps_summary = [
            {
                "depth": s.depth,
                "score": s.score,
                "improved": s.improved,
                "duration_ms": s.duration_ms,
            }
            for s in state.steps
        ]

        return {
            "chain_name": self._name,
            "chain_id": state.chain_id,
            "status": state.status.value,
            "final_output": state.final_output,
            "iterations": state.iteration_count,
            "converged": state.converged,
            "convergence_reason": state.convergence_reason,
            "best_score": state.best_score,
            "improvement_history": state.improvement_history,
            "steps_summary": steps_summary,
            "elapsed_seconds": state.elapsed_seconds,
            "error": state.error,
        }

    def reset(self) -> None:
        self._state = None

    def __repr__(self) -> str:
        return f"RecursiveChain(name={self._name!r}, strategy={self._strategy.value}, max_depth={self._max_depth})"
