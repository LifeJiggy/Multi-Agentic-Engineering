"""
Auto-Tuning for the Multi-Agent Engineering System.

Provides automatic prompt improvement based on feedback, optimisation
strategies, and performance tracking.

Example usage::

    tuner = PromptTuner()
    config = tuner.create_optimisation(
        prompt_name="classification",
        objective="maximise_accuracy",
        strategy="iterative_refinement",
    )
    result = tuner.run_optimisation(config.test_id, evaluate_fn=my_eval)
"""

from __future__ import annotations

import copy
import hashlib
import logging
import math
import random
import threading
import time
import uuid
from collections import defaultdict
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
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class OptimisationStrategy(Enum):
    """Strategies for prompt optimisation."""

    ITERATIVE_REFINEMENT = "iterative_refinement"
    RANDOM_SEARCH = "random_search"
    GRID_SEARCH = "grid_search"
    BAYESIAN = "bayesian"
    EVOLUTIONARY = "evolutionary"
    FEEDBACK_LOOP = "feedback_loop"


class ObjectiveType(Enum):
    """Types of optimisation objectives."""

    MAXIMISE = "maximise"
    MINIMISE = "minimise"
    TARGET = "target"


class TuningStatus(Enum):
    """Status of an optimisation run."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    PAUSED = "paused"


class FeedbackType(Enum):
    """Types of feedback for prompt improvement."""

    RATING = "rating"
    BINARY = "binary"
    COMPARISON = "comparison"
    TEXT_CORRECTION = "text_correction"
    METRIC = "metric"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class OptimisationObjective:
    """An objective for prompt optimisation."""

    name: str
    objective_type: ObjectiveType
    target_value: Optional[float] = None
    weight: float = 1.0
    direction: str = "maximise"

    @property
    def is_maximise(self) -> bool:
        return self.objective_type == ObjectiveType.MAXIMISE


@dataclass
class PromptVariant:
    """A prompt variant generated during optimisation."""

    variant_id: str
    prompt_text: str
    score: Optional[float] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    generation: int = 0
    parent_id: Optional[str] = None
    created_at: float = field(default_factory=time.time)


@dataclass
class FeedbackEntry:
    """A feedback entry for prompt improvement."""

    feedback_id: str
    prompt_name: str
    feedback_type: FeedbackType
    prompt_text: str
    output_text: str
    rating: Optional[float] = None
    correction: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)


@dataclass
class TuningConfig:
    """Configuration for a tuning run."""

    test_id: str
    prompt_name: str
    strategy: OptimisationStrategy
    objectives: List[OptimisationObjective]
    max_iterations: int = 20
    population_size: int = 10
    mutation_rate: float = 0.1
    learning_rate: float = 0.05
    early_stop_patience: int = 5
    early_stop_threshold: float = 0.001
    constraints: Dict[str, Any] = field(default_factory=dict)


@dataclass
class TuningStep:
    """A single step in an optimisation run."""

    iteration: int
    variant: PromptVariant
    score: float
    improvement: float = 0.0
    duration_ms: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class TuningResult:
    """Result of an optimisation run."""

    test_id: str
    prompt_name: str
    status: TuningStatus
    best_variant: Optional[PromptVariant] = None
    steps: List[TuningStep] = field(default_factory=list)
    total_duration_ms: float = 0.0
    iterations_completed: int = 0
    improvement_pct: float = 0.0
    convergence_reason: str = ""

    @property
    def best_score(self) -> Optional[float]:
        return self.best_variant.score if self.best_variant else None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "test_id": self.test_id,
            "prompt_name": self.prompt_name,
            "status": self.status.value,
            "best_score": self.best_score,
            "iterations_completed": self.iterations_completed,
            "improvement_pct": round(self.improvement_pct, 2),
            "convergence_reason": self.convergence_reason,
            "total_duration_ms": round(self.total_duration_ms, 2),
            "best_prompt": self.best_variant.prompt_text[:200] if self.best_variant else None,
        }


# ---------------------------------------------------------------------------
# Prompt Perturbation Helpers
# ---------------------------------------------------------------------------


def _perturb_prompt(prompt: str, rate: float = 0.1) -> str:
    """Apply random perturbations to a prompt."""
    lines = prompt.split("\n")
    perturbed = []
    for line in lines:
        if random.random() < rate:
            perturbations = [
                lambda l: l.upper(),
                lambda l: l.lower(),
                lambda l: l + " Be specific.",
                lambda l: l + " Think carefully.",
                lambda l: "Please " + l[0].lower() + l[1:] if l else l,
                lambda l: l.rstrip(". ") + ".",
                lambda l: "Consider: " + l,
            ]
            line = random.choice(perturbations)(line)
        perturbed.append(line)
    return "\n".join(perturbed)


def _extract_phrases(text: str) -> List[str]:
    """Extract key phrases from prompt text."""
    sentences = [s.strip() for s in text.split(".") if s.strip()]
    return sentences


def _generate_instruction_variants(instruction: str, n: int = 5) -> List[str]:
    """Generate variants of an instruction."""
    prefixes = [
        "Please ", "You must ", "Always ", "When asked, ",
        "For this task, ", "Important: ", "Note: ",
    ]
    suffixes = [
        " Be thorough.", " Be concise.", " Think step by step.",
        " Provide examples.", " Consider edge cases.",
        " Be precise.", " Explain your reasoning.",
    ]
    variants = [instruction]
    for _ in range(n - 1):
        variant = instruction
        if random.random() < 0.5:
            variant = random.choice(prefixes) + variant[0].lower() + variant[1:] if variant else variant
        if random.random() < 0.5:
            variant = variant.rstrip(". ") + random.choice(suffixes)
        variants.append(variant)
    return variants


# ---------------------------------------------------------------------------
# PromptTuner
# ---------------------------------------------------------------------------


class PromptTuner:
    """Automatic prompt improvement based on feedback and evaluation.

    Args:
        default_strategy: Default optimisation strategy.
        max_history: Maximum history entries to retain.
    """

    def __init__(
        self,
        default_strategy: OptimisationStrategy = OptimisationStrategy.FEEDBACK_LOOP,
        max_history: int = 1000,
    ) -> None:
        self._configs: Dict[str, TuningConfig] = {}
        self._results: Dict[str, TuningResult] = {}
        self._feedback: Dict[str, List[FeedbackEntry]] = defaultdict(list)
        self._variants: Dict[str, List[PromptVariant]] = defaultdict(list)
        self._history: Dict[str, List[TuningStep]] = defaultdict(list)
        self._performance_log: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        self._default_strategy = default_strategy
        self._max_history = max_history
        self._lock = threading.Lock()
        logger.info("PromptTuner initialised (strategy=%s)", default_strategy.value)

    # -- Optimisation management -------------------------------------------

    def create_optimisation(
        self,
        prompt_name: str,
        initial_prompt: str,
        *,
        objective: str = "maximise_score",
        strategy: Optional[OptimisationStrategy] = None,
        objectives: Optional[List[OptimisationObjective]] = None,
        max_iterations: int = 20,
        population_size: int = 10,
    ) -> TuningConfig:
        """Create a new optimisation configuration."""
        test_id = hashlib.sha256(f"{prompt_name}:{time.time()}".encode()).hexdigest()[:12]

        if objectives is None:
            obj_type = ObjectiveType.MAXIMISE if "maximise" in objective else ObjectiveType.MINIMISE
            objectives = [OptimisationObjective(name=objective, objective_type=obj_type)]

        config = TuningConfig(
            test_id=test_id,
            prompt_name=prompt_name,
            strategy=strategy or self._default_strategy,
            objectives=objectives,
            max_iterations=max_iterations,
            population_size=population_size,
        )

        with self._lock:
            self._configs[test_id] = config
            initial_variant = PromptVariant(
                variant_id=str(uuid.uuid4())[:12],
                prompt_text=initial_prompt,
                generation=0,
            )
            self._variants[test_id] = [initial_variant]

        logger.info(
            "Optimisation '%s' created for prompt '%s' (strategy=%s)",
            test_id,
            prompt_name,
            config.strategy.value,
        )
        return config

    def get_config(self, test_id: str) -> Optional[TuningConfig]:
        return self._configs.get(test_id)

    def list_optimisations(self, prompt_name: Optional[str] = None) -> List[str]:
        if prompt_name:
            return [
                tid for tid, c in self._configs.items()
                if c.prompt_name == prompt_name
            ]
        return list(self._configs.keys())

    # -- Feedback management ------------------------------------------------

    def record_feedback(
        self,
        prompt_name: str,
        prompt_text: str,
        output_text: str,
        *,
        feedback_type: FeedbackType = FeedbackType.RATING,
        rating: Optional[float] = None,
        correction: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> FeedbackEntry:
        """Record feedback for a prompt."""
        entry = FeedbackEntry(
            feedback_id=hashlib.sha256(f"{prompt_name}:{time.time()}".encode()).hexdigest()[:12],
            prompt_name=prompt_name,
            feedback_type=feedback_type,
            prompt_text=prompt_text,
            output_text=output_text,
            rating=rating,
            correction=correction,
            metadata=metadata or {},
        )
        with self._lock:
            self._feedback[prompt_name].append(entry)
            if len(self._feedback[prompt_name]) > self._max_history:
                self._feedback[prompt_name] = self._feedback[prompt_name][-self._max_history:]
        return entry

    def get_feedback(
        self,
        prompt_name: str,
        *,
        feedback_type: Optional[FeedbackType] = None,
        limit: int = 100,
    ) -> List[FeedbackEntry]:
        entries = self._feedback.get(prompt_name, [])
        if feedback_type:
            entries = [e for e in entries if e.feedback_type == feedback_type]
        return entries[-limit:]

    def get_feedback_summary(self, prompt_name: str) -> Dict[str, Any]:
        entries = self._feedback.get(prompt_name, [])
        if not entries:
            return {"count": 0}
        ratings = [e.rating for e in entries if e.rating is not None]
        return {
            "count": len(entries),
            "avg_rating": sum(ratings) / len(ratings) if ratings else None,
            "min_rating": min(ratings) if ratings else None,
            "max_rating": max(ratings) if ratings else None,
            "feedback_types": {ft.value: sum(1 for e in entries if e.feedback_type == ft) for ft in FeedbackType},
        }

    # -- Running optimisation -----------------------------------------------

    def run_optimisation(
        self,
        test_id: str,
        evaluate_fn: Callable[[str], float],
        *,
        initial_prompt: Optional[str] = None,
    ) -> TuningResult:
        """Run the optimisation process."""
        config = self._configs.get(test_id)
        if config is None:
            raise ValueError(f"Optimisation '{test_id}' not found")

        start = time.monotonic()
        variants = self._variants.get(test_id, [])
        if not variants and initial_prompt:
            variants = [PromptVariant(
                variant_id=str(uuid.uuid4())[:12],
                prompt_text=initial_prompt,
                generation=0,
            )]
            self._variants[test_id] = variants

        if not variants:
            raise ValueError("No initial prompt variant available")

        if config.strategy == OptimisationStrategy.FEEDBACK_LOOP:
            result = self._run_feedback_loop(test_id, config, evaluate_fn, variants)
        elif config.strategy == OptimisationStrategy.ITERATIVE_REFINEMENT:
            result = self._run_iterative_refinement(test_id, config, evaluate_fn, variants)
        elif config.strategy == OptimisationStrategy.RANDOM_SEARCH:
            result = self._run_random_search(test_id, config, evaluate_fn, variants)
        elif config.strategy == OptimisationStrategy.EVOLUTIONARY:
            result = self._run_evolutionary(test_id, config, evaluate_fn, variants)
        else:
            result = self._run_iterative_refinement(test_id, config, evaluate_fn, variants)

        result.total_duration_ms = (time.monotonic() - start) * 1000

        if variants:
            best = max(variants, key=lambda v: v.score if v.score is not None else -float("inf"))
            result.best_variant = best
            if variants[0].score and best.score and variants[0].score != 0:
                result.improvement_pct = ((best.score - variants[0].score) / abs(variants[0].score)) * 100

        self._results[test_id] = result
        return result

    def _run_feedback_loop(
        self,
        test_id: str,
        config: TuningConfig,
        evaluate_fn: Callable[[str], float],
        variants: List[PromptVariant],
    ) -> TuningResult:
        """Run feedback-loop based optimisation."""
        steps: List[TuningStep] = []
        best_score = -float("inf")
        patience_count = 0

        for iteration in range(config.max_iterations):
            current = variants[-1]
            start_iter = time.monotonic()

            score = evaluate_fn(current.prompt_text)
            improvement = score - best_score if best_score > -float("inf") else 0.0
            current.score = score

            if score > best_score:
                best_score = score
                patience_count = 0
            else:
                patience_count += 1

            step = TuningStep(
                iteration=iteration,
                variant=current,
                score=score,
                improvement=improvement,
                duration_ms=(time.monotonic() - start_iter) * 1000,
            )
            steps.append(step)
            self._history[test_id].append(step)

            if patience_count >= config.early_stop_patience:
                logger.info("Early stopping at iteration %d", iteration)
                break

            feedback_entries = self._feedback.get(config.prompt_name, [])
            new_prompt = self._improve_from_feedback(current.prompt_text, feedback_entries)
            new_variant = PromptVariant(
                variant_id=str(uuid.uuid4())[:12],
                prompt_text=new_prompt,
                generation=iteration + 1,
                parent_id=current.variant_id,
            )
            variants.append(new_variant)

        best = max(variants, key=lambda v: v.score if v.score is not None else -float("inf"))
        return TuningResult(
            test_id=test_id,
            prompt_name=config.prompt_name,
            status=TuningStatus.COMPLETED,
            best_variant=best,
            steps=steps,
            iterations_completed=len(steps),
            convergence_reason="Completed" if len(steps) < config.max_iterations else "Max iterations reached",
        )

    def _run_iterative_refinement(
        self,
        test_id: str,
        config: TuningConfig,
        evaluate_fn: Callable[[str], float],
        variants: List[PromptVariant],
    ) -> TuningResult:
        """Run iterative refinement optimisation."""
        steps: List[TuningStep] = []
        best_score = -float("inf")
        patience_count = 0

        for iteration in range(config.max_iterations):
            current = variants[-1]
            start_iter = time.monotonic()

            score = evaluate_fn(current.prompt_text)
            improvement = score - best_score if best_score > -float("inf") else 0.0
            current.score = score

            if score > best_score:
                best_score = score
                patience_count = 0
            else:
                patience_count += 1

            step = TuningStep(
                iteration=iteration,
                variant=current,
                score=score,
                improvement=improvement,
                duration_ms=(time.monotonic() - start_iter) * 1000,
            )
            steps.append(step)
            self._history[test_id].append(step)

            if patience_count >= config.early_stop_patience:
                break

            new_prompt = _perturb_prompt(current.prompt_text, rate=config.learning_rate)
            new_variant = PromptVariant(
                variant_id=str(uuid.uuid4())[:12],
                prompt_text=new_prompt,
                generation=iteration + 1,
                parent_id=current.variant_id,
            )
            variants.append(new_variant)

        best = max(variants, key=lambda v: v.score if v.score is not None else -float("inf"))
        return TuningResult(
            test_id=test_id,
            prompt_name=config.prompt_name,
            status=TuningStatus.COMPLETED,
            best_variant=best,
            steps=steps,
            iterations_completed=len(steps),
            convergence_reason="Completed" if len(steps) < config.max_iterations else "Max iterations reached",
        )

    def _run_random_search(
        self,
        test_id: str,
        config: TuningConfig,
        evaluate_fn: Callable[[str], float],
        variants: List[PromptVariant],
    ) -> TuningResult:
        """Run random search optimisation."""
        steps: List[TuningStep] = []

        base_text = variants[0].prompt_text if variants else ""
        base_score = evaluate_fn(base_text)
        variants[0].score = base_score
        best_score = base_score

        for i in range(config.max_iterations):
            start_iter = time.monotonic()
            candidate = _perturb_prompt(base_text, rate=random.uniform(0.05, 0.3))
            score = evaluate_fn(candidate)

            variant = PromptVariant(
                variant_id=str(uuid.uuid4())[:12],
                prompt_text=candidate,
                score=score,
                generation=i + 1,
            )
            variants.append(variant)

            step = TuningStep(
                iteration=i,
                variant=variant,
                score=score,
                improvement=score - best_score,
                duration_ms=(time.monotonic() - start_iter) * 1000,
            )
            steps.append(step)
            self._history[test_id].append(step)

            if score > best_score:
                best_score = score

        best = max(variants, key=lambda v: v.score if v.score is not None else -float("inf"))
        return TuningResult(
            test_id=test_id,
            prompt_name=config.prompt_name,
            status=TuningStatus.COMPLETED,
            best_variant=best,
            steps=steps,
            iterations_completed=len(steps),
            convergence_reason="Random search completed",
        )

    def _run_evolutionary(
        self,
        test_id: str,
        config: TuningConfig,
        evaluate_fn: Callable[[str], float],
        variants: List[PromptVariant],
    ) -> TuningResult:
        """Run evolutionary optimisation."""
        steps: List[TuningStep] = []
        base_text = variants[0].prompt_text if variants else ""

        population: List[PromptVariant] = []
        for i in range(config.population_size):
            prompt = _perturb_prompt(base_text, rate=0.15) if i > 0 else base_text
            score = evaluate_fn(prompt)
            v = PromptVariant(
                variant_id=str(uuid.uuid4())[:12],
                prompt_text=prompt,
                score=score,
                generation=0,
            )
            population.append(v)
            variants.append(v)

        best_score = max(v.score for v in population if v.score is not None) if population else 0.0

        for gen in range(config.max_iterations):
            start_iter = time.monotonic()
            population.sort(key=lambda v: v.score if v.score is not None else -float("inf"), reverse=True)

            survivors = population[:max(2, config.population_size // 2)]

            offspring: List[PromptVariant] = []
            while len(offspring) < config.population_size - len(survivors):
                parent = random.choice(survivors)
                child_text = _perturb_prompt(parent.prompt_text, rate=config.mutation_rate)
                score = evaluate_fn(child_text)
                child = PromptVariant(
                    variant_id=str(uuid.uuid4())[:12],
                    prompt_text=child_text,
                    score=score,
                    generation=gen + 1,
                    parent_id=parent.variant_id,
                )
                offspring.append(child)
                variants.append(child)

            population = survivors + offspring
            gen_best = max(v.score for v in population if v.score is not None) if population else 0.0
            improvement = gen_best - best_score
            if gen_best > best_score:
                best_score = gen_best

            step = TuningStep(
                iteration=gen,
                variant=max(population, key=lambda v: v.score if v.score is not None else -float("inf")),
                score=best_score,
                improvement=improvement,
                duration_ms=(time.monotonic() - start_iter) * 1000,
            )
            steps.append(step)
            self._history[test_id].append(step)

        best = max(variants, key=lambda v: v.score if v.score is not None else -float("inf"))
        return TuningResult(
            test_id=test_id,
            prompt_name=config.prompt_name,
            status=TuningStatus.COMPLETED,
            best_variant=best,
            steps=steps,
            iterations_completed=len(steps),
            convergence_reason="Evolutionary search completed",
        )

    # -- Feedback-driven improvement ----------------------------------------

    def _improve_from_feedback(
        self,
        prompt_text: str,
        feedback_entries: List[FeedbackEntry],
    ) -> str:
        """Improve a prompt based on accumulated feedback."""
        if not feedback_entries:
            return _perturb_prompt(prompt_text, rate=0.1)

        negative = [e for e in feedback_entries if e.rating is not None and e.rating < 0.5]
        corrections = [e for e in feedback_entries if e.correction]

        if corrections:
            latest_correction = corrections[-1].correction or ""
            if latest_correction:
                sentences = _extract_phrases(prompt_text)
                if sentences:
                    improved = prompt_text.replace(
                        sentences[-1],
                        f"{sentences[-1]} {latest_correction}",
                    )
                    return improved

        if len(negative) > len(feedback_entries) / 2:
            variants = _generate_instruction_variants(prompt_text, n=3)
            return random.choice(variants[1:]) if len(variants) > 1 else prompt_text

        return _perturb_prompt(prompt_text, rate=0.08)

    # -- Performance tracking -----------------------------------------------

    def log_performance(
        self,
        prompt_name: str,
        metrics: Dict[str, Any],
    ) -> None:
        """Log performance metrics for a prompt."""
        with self._lock:
            self._performance_log[prompt_name].append({
                "metrics": metrics,
                "timestamp": time.time(),
            })

    def get_performance_history(
        self,
        prompt_name: str,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        return self._performance_log.get(prompt_name, [])[-limit:]

    # -- Results ------------------------------------------------------------

    def get_result(self, test_id: str) -> Optional[TuningResult]:
        return self._results.get(test_id)

    def get_history(self, test_id: str) -> List[TuningStep]:
        return self._history.get(test_id, [])

    # -- Stats --------------------------------------------------------------

    def get_stats(self) -> Dict[str, Any]:
        return {
            "optimisations_total": len(self._configs),
            "completed": sum(
                1 for r in self._results.values()
                if r.status == TuningStatus.COMPLETED
            ),
            "feedback_entries": sum(len(fb) for fb in self._feedback.values()),
            "prompts_tracked": len(self._performance_log),
            "default_strategy": self._default_strategy.value,
        }
