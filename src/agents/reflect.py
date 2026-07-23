"""Reflect agent implementation for the Multi-Agent Engineering System.

Implements an agent that uses self-critique and iterative refinement
to improve output quality. The agent generates, critiques, scores,
and refines its outputs against configurable quality thresholds.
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


class CritiqueType(Enum):
    """Types of critique the agent can apply."""

    ACCURACY = auto()
    COMPLETENESS = auto()
    CLARITY = auto()
    RELEVANCE = auto()
    DEPTH = auto()
    CORRECTNESS = auto()
    OVERALL = auto()


@dataclass
class QualityScore:
    """A quality score for a specific dimension."""

    dimension: CritiqueType
    score: float  # 0.0 to 1.0
    weight: float = 1.0
    reasoning: str = ""

    @property
    def weighted_score(self) -> float:
        return self.score * self.weight


@dataclass
class Critique:
    """A single critique of output quality."""

    critique_id: str
    critique_type: CritiqueType
    feedback: str
    severity: str = "medium"
    suggestion: Optional[str] = None
    line_reference: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "critique_id": self.critique_id,
            "type": self.critique_type.name,
            "feedback": self.feedback,
            "severity": self.severity,
            "suggestion": self.suggestion,
        }


@dataclass
class QualityReport:
    """Complete quality report with scores and critiques."""

    scores: List[QualityScore] = field(default_factory=list)
    critiques: List[Critique] = field(default_factory=list)
    iteration: int = 0
    overall_score: float = 0.0
    meets_threshold: bool = False
    summary: str = ""

    @property
    def average_score(self) -> float:
        if not self.scores:
            return 0.0
        total_weight = sum(s.weight for s in self.scores)
        if total_weight == 0:
            return 0.0
        return sum(s.weighted_score for s in self.scores) / total_weight

    @property
    def score_by_dimension(self) -> Dict[str, float]:
        return {s.dimension.name: s.score for s in self.scores}

    @property
    def high_severity_count(self) -> int:
        return sum(1 for c in self.critiques if c.severity == "high")

    @property
    def actionable_critiques(self) -> List[Critique]:
        return [c for c in self.critiques if c.suggestion is not None]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "iteration": self.iteration,
            "overall_score": round(self.overall_score, 4),
            "meets_threshold": self.meets_threshold,
            "average_score": round(self.average_score, 4),
            "scores": [
                {"dimension": s.dimension.name, "score": s.score, "weight": s.weight}
                for s in self.scores
            ],
            "critiques": [c.to_dict() for c in self.critiques],
            "summary": self.summary,
        }


@dataclass
class ComparisonResult:
    """Result of comparing output against a reference."""

    similarity_score: float
    key_differences: List[str]
    improvements_over_reference: List[str]
    regressions: List[str]
    summary: str


@dataclass
class RefinementIteration:
    """Record of a single refinement iteration."""

    iteration: int
    input_text: str
    output_text: str
    critique: QualityReport
    refinement_prompt: str
    duration: float = 0.0
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "iteration": self.iteration,
            "output_length": len(self.output_text),
            "score": self.critique.overall_score,
            "meets_threshold": self.critique.meets_threshold,
            "duration": round(self.duration, 3),
        }


class ScoringEngine:
    """Scores output across multiple quality dimensions."""

    DEFAULT_WEIGHTS = {
        CritiqueType.ACCURACY: 1.0,
        CritiqueType.COMPLETENESS: 0.9,
        CritiqueType.CLARITY: 0.8,
        CritiqueType.RELEVANCE: 0.9,
        CritiqueType.DEPTH: 0.7,
        CritiqueType.CORRECTNESS: 1.0,
    }

    def __init__(
        self,
        weights: Optional[Dict[CritiqueType, float]] = None,
        llm_fn: Optional[Callable[[str], str]] = None,
    ) -> None:
        self._weights = weights or self.DEFAULT_WEIGHTS
        self._llm_fn = llm_fn

    def score(
        self,
        output: str,
        dimensions: Optional[List[CritiqueType]] = None,
        context: Optional[str] = None,
    ) -> List[QualityScore]:
        if dimensions is None:
            dimensions = list(self._weights.keys())

        scores = []
        for dim in dimensions:
            weight = self._weights.get(dim, 1.0)
            if self._llm_fn:
                score_val = self._llm_score(output, dim, context)
            else:
                score_val = self._heuristic_score(output, dim)
            scores.append(
                QualityScore(dimension=dim, score=score_val, weight=weight)
            )
        return scores

    def _llm_score(self, output: str, dim: CritiqueType, context: Optional[str] = None) -> float:
        prompt = (
            f"Rate the following output on a scale of 0.0 to 1.0 for "
            f"{dim.name.lower()}.\n\n"
            f"Output:\n{output[:2000]}\n\n"
            + (f"Context: {context}\n\n" if context else "")
            + "Respond with ONLY a JSON object: {\"score\": <float>, \"reasoning\": \"<text>\"}"
        )
        try:
            result = self._llm_fn(prompt)
            parsed = json.loads(result)
            return max(0.0, min(1.0, float(parsed.get("score", 0.5))))
        except Exception as exc:
            logger.warning("LLM scoring failed for %s: %s", dim.name, exc)
            return 0.5

    def _heuristic_score(self, output: str, dim: CritiqueType) -> float:
        if not output:
            return 0.0

        length = len(output)
        word_count = len(output.split())
        sentence_count = max(1, output.count(".") + output.count("!") + output.count("?"))
        avg_sentence_len = word_count / sentence_count
        has_structure = any(c in output for c in ["\n", "-", "*", "#"])

        if dim == CritiqueType.ACCURACY:
            return min(1.0, 0.5 + (word_count / 2000) * 0.5)
        elif dim == CritiqueType.COMPLETENESS:
            return min(1.0, 0.3 + (word_count / 1000) * 0.7)
        elif dim == CritiqueType.CLARITY:
            clarity = 1.0 if 10 <= avg_sentence_len <= 25 else 0.6
            return clarity * (0.8 if has_structure else 0.6)
        elif dim == CritiqueType.RELEVANCE:
            return min(1.0, 0.4 + (word_count / 500) * 0.6)
        elif dim == CritiqueType.DEPTH:
            return min(1.0, 0.3 + (word_count / 1500) * 0.7)
        elif dim == CritiqueType.CORRECTNESS:
            return min(1.0, 0.6 + (word_count / 3000) * 0.4)
        return 0.5


class CritiqueEngine:
    """Generates critiques of output quality."""

    def __init__(
        self,
        llm_fn: Optional[Callable[[str], str]] = None,
    ) -> None:
        self._llm_fn = llm_fn

    def critique(
        self,
        output: str,
        task: str,
        scores: Optional[List[QualityScore]] = None,
        previous_critiques: Optional[List[Critique]] = None,
    ) -> List[Critique]:
        if self._llm_fn:
            return self._llm_critique(output, task, scores, previous_critiques)
        return self._heuristic_critique(output, task, scores)

    def _llm_critique(
        self,
        output: str,
        task: str,
        scores: Optional[List[QualityScore]] = None,
        previous_critiques: Optional[List[Critique]] = None,
    ) -> List[Critique]:
        score_context = ""
        if scores:
            score_lines = [f"  {s.dimension.name}: {s.score:.2f}" for s in scores]
            score_context = "Current scores:\n" + "\n".join(score_lines) + "\n\n"

        prev_context = ""
        if previous_critiques:
            prev_lines = [f"  - [{c.severity}] {c.feedback}" for c in previous_critiques[-3:]]
            prev_context = "Previous critiques addressed:\n" + "\n".join(prev_lines) + "\n\n"

        prompt = (
            f"Critique the following output for the task: {task}\n\n"
            f"{score_context}{prev_context}"
            f"Output:\n{output[:3000]}\n\n"
            "Provide critiques as JSON array:\n"
            '[{"type": "<ACCURACY|COMPLETENESS|CLARITY|RELEVANCE|DEPTH|CORRECTNESS>",'
            ' "feedback": "<text>", "severity": "<low|medium|high>",'
            ' "suggestion": "<optional improvement>"}]'
        )

        try:
            result = self._llm_fn(prompt)
            parsed = json.loads(result)
            critiques = []
            for i, item in enumerate(parsed if isinstance(parsed, list) else []):
                try:
                    ctype = CritiqueType[item.get("type", "OVERALL").upper()]
                except KeyError:
                    ctype = CritiqueType.OVERALL
                critiques.append(
                    Critique(
                        critique_id=f"critique_{i}",
                        critique_type=ctype,
                        feedback=item.get("feedback", ""),
                        severity=item.get("severity", "medium"),
                        suggestion=item.get("suggestion"),
                    )
                )
            return critiques
        except Exception as exc:
            logger.warning("LLM critique failed: %s", exc)
            return []

    def _heuristic_critique(
        self,
        output: str,
        task: str,
        scores: Optional[List[QualityScore]] = None,
    ) -> List[Critique]:
        critiques = []
        critique_id = 0

        if len(output) < 50:
            critiques.append(
                Critique(
                    critique_id=f"critique_{critique_id}",
                    critique_type=CritiqueType.COMPLETENESS,
                    feedback="Output is very short and may be incomplete.",
                    severity="high",
                    suggestion="Expand the output with more detail and examples.",
                )
            )
            critique_id += 1

        if output.count("\n") < 2 and len(output) > 100:
            critiques.append(
                Critique(
                    critique_id=f"critique_{critique_id}",
                    critique_type=CritiqueType.CLARITY,
                    feedback="Output lacks structure. Consider adding paragraphs or lists.",
                    severity="medium",
                    suggestion="Add headings, bullet points, or paragraph breaks.",
                )
            )
            critique_id += 1

        if scores:
            for s in scores:
                if s.score < 0.5:
                    critiques.append(
                        Critique(
                            critique_id=f"critique_{critique_id}",
                            critique_type=s.dimension,
                            feedback=f"Low {s.dimension.name.lower()} score: {s.score:.2f}",
                            severity="high" if s.score < 0.3 else "medium",
                            suggestion=f"Focus on improving {s.dimension.name.lower()}.",
                        )
                    )
                    critique_id += 1

        if not critiques:
            critiques.append(
                Critique(
                    critique_id=f"critique_{critique_id}",
                    critique_type=CritiqueType.OVERALL,
                    feedback="Output meets basic quality standards.",
                    severity="low",
                )
            )

        return critiques


class ReferenceComparator:
    """Compares output against a reference text."""

    def __init__(self, llm_fn: Optional[Callable[[str], str]] = None) -> None:
        self._llm_fn = llm_fn

    def compare(self, output: str, reference: str) -> ComparisonResult:
        if self._llm_fn:
            return self._llm_compare(output, reference)
        return self._simple_compare(output, reference)

    def _simple_compare(self, output: str, reference: str) -> ComparisonResult:
        output_words = set(output.lower().split())
        ref_words = set(reference.lower().split())

        if not ref_words:
            return ComparisonResult(
                similarity_score=1.0,
                key_differences=[],
                improvements_over_reference=[],
                regressions=[],
                summary="Reference is empty.",
            )

        intersection = output_words & ref_words
        union = output_words | ref_words
        similarity = len(intersection) / max(1, len(union))

        only_in_output = output_words - ref_words
        only_in_ref = ref_words - output_words

        differences = []
        if only_in_output:
            differences.append(f"Output contains {len(only_in_output)} terms not in reference")
        if only_in_ref:
            differences.append(f"Reference contains {len(only_in_ref)} terms not in output")

        improvements = []
        if len(output) > len(reference):
            improvements.append("Output is more detailed than reference")

        regressions = []
        if len(output) < len(reference) * 0.5:
            regressions.append("Output is significantly shorter than reference")

        return ComparisonResult(
            similarity_score=min(1.0, similarity * 1.5),
            key_differences=differences[:5],
            improvements_over_reference=improvements,
            regressions=regressions,
            summary=f"Similarity: {similarity:.2%}, output terms: {len(output_words)}, reference terms: {len(ref_words)}",
        )

    def _llm_compare(self, output: str, reference: str) -> ComparisonResult:
        prompt = (
            "Compare the following output against the reference.\n\n"
            f"Output:\n{output[:2000]}\n\n"
            f"Reference:\n{reference[:2000]}\n\n"
            "Respond with JSON:\n"
            '{"similarity_score": <0.0-1.0>,'
            ' "key_differences": ["<diff>"],'
            ' "improvements": ["<improvement>"],'
            ' "regressions": ["<regression>"],'
            ' "summary": "<text>"}'
        )
        try:
            result = self._llm_fn(prompt)
            parsed = json.loads(result)
            return ComparisonResult(
                similarity_score=float(parsed.get("similarity_score", 0.5)),
                key_differences=parsed.get("key_differences", []),
                improvements_over_reference=parsed.get("improvements", []),
                regressions=parsed.get("regressions", []),
                summary=parsed.get("summary", ""),
            )
        except Exception as exc:
            logger.warning("LLM comparison failed: %s", exc)
            return self._simple_compare(output, reference)


class ReflectAgent(BaseAgent):
    """Reflect agent with self-critique, quality scoring, and iterative refinement.

    Generates output, critiques it, scores it against thresholds,
    and iteratively refines until quality criteria are met.
    """

    DEFAULT_CONFIG = AgentConfig(
        name="reflect_agent",
        max_steps=30,
        max_tokens=60000,
        max_time_seconds=480.0,
        temperature=0.6,
        checkpoint_interval=5,
    )

    def __init__(
        self,
        config: Optional[AgentConfig] = None,
        llm_fn: Optional[Callable[[str], str]] = None,
        quality_threshold: float = 0.7,
        max_iterations: int = 5,
        dimensions: Optional[List[CritiqueType]] = None,
        reference_text: Optional[str] = None,
    ) -> None:
        super().__init__(config or self.DEFAULT_CONFIG)
        self._llm_fn = llm_fn or self._default_llm_fn
        self._quality_threshold = quality_threshold
        self._max_iterations = max_iterations
        self._dimensions = dimensions or list(CritiqueType)
        self._reference_text = reference_text

        self._scoring = ScoringEngine(llm_fn=self._llm_fn)
        self._critique_engine = CritiqueEngine(llm_fn=self._llm_fn)
        self._comparator = ReferenceComparator(llm_fn=self._llm_fn)

        self._iterations: List[RefinementIteration] = []
        self._current_output: str = ""
        self._latest_report: Optional[QualityReport] = None
        self._phase: str = "generate"  # generate | critique | refine | compare
        self._iteration_count: int = 0

    @property
    def iterations(self) -> List[RefinementIteration]:
        return list(self._iterations)

    @property
    def best_output(self) -> str:
        if not self._iterations:
            return self._current_output
        best = max(self._iterations, key=lambda it: it.critique.overall_score)
        return best.output_text

    @property
    def latest_report(self) -> Optional[QualityReport]:
        return self._latest_report

    def on_init(self) -> None:
        self._iterations = []
        self._current_output = ""
        self._latest_report = None
        self._phase = "generate"
        self._iteration_count = 0
        self._emit_event("reflect_init", {"threshold": self._quality_threshold})

    def think(self, observation: str) -> str:
        if self._phase == "generate":
            return self._think_generate(observation)
        elif self._phase == "critique":
            return self._think_critique(observation)
        elif self._phase == "refine":
            return self._think_refine(observation)
        elif self._phase == "compare":
            return self._think_compare(observation)
        return observation

    def act(self, thought: str) -> str:
        if self._phase == "generate":
            return self._act_generate(thought)
        elif self._phase == "critique":
            return self._act_critique(thought)
        elif self._phase == "refine":
            return self._act_refine(thought)
        elif self._phase == "compare":
            return self._act_compare(thought)
        return thought

    def _think_generate(self, observation: str) -> str:
        return (
            f"Generate initial output for the task: {observation}\n"
            "Focus on quality, completeness, and clarity."
        )

    def _act_generate(self, thought: str) -> str:
        prompt = f"Task: {thought}\n\nGenerate a high-quality response."
        output = self._llm_fn(prompt)
        self._current_output = output
        self._phase = "critique"
        return output

    def _think_critique(self, observation: str) -> str:
        return (
            f"Critically evaluate the current output (iteration {self._iteration_count}).\n"
            f"Quality threshold: {self._quality_threshold}"
        )

    def _act_critique(self, thought: str) -> str:
        scores = self._scoring.score(
            self._current_output, self._dimensions, thought
        )
        previous_critiques = []
        for it in self._iterations:
            previous_critiques.extend(it.critique.critiques)

        critiques = self._critique_engine.critique(
            self._current_output,
            thought,
            scores=scores,
            previous_critiques=previous_critiques,
        )

        report = QualityReport(
            scores=scores,
            critiques=critiques,
            iteration=self._iteration_count,
            overall_score=sum(s.weighted_score for s in scores) / max(
                1, sum(s.weight for s in scores)
            ),
            meets_threshold=sum(s.weighted_score for s in scores) / max(
                1, sum(s.weight for s in scores)
            ) >= self._quality_threshold,
            summary=f"Iteration {self._iteration_count}: score={sum(s.weighted_score for s in scores) / max(1, sum(s.weight for s in scores)):.3f}",
        )

        self._latest_report = report
        self._emit_event(
            "critique_complete",
            {
                "iteration": self._iteration_count,
                "score": report.overall_score,
                "meets_threshold": report.meets_threshold,
                "critique_count": len(critiques),
            },
        )

        if report.meets_threshold or self._iteration_count >= self._max_iterations:
            if self._reference_text:
                self._phase = "compare"
            else:
                self._phase = "done"
        else:
            self._phase = "refine"

        return json.dumps(report.to_dict(), indent=2)

    def _think_refine(self, observation: str) -> str:
        actionable = self._latest_report.actionable_critiques if self._latest_report else []
        suggestions = [c.suggestion for c in actionable if c.suggestion]
        return (
            f"Refine the output based on critiques.\n"
            f"Iteration: {self._iteration_count + 1}/{self._max_iterations}\n"
            f"Suggestions: {json.dumps(suggestions[:5])}"
        )

    def _act_refine(self, thought: str) -> str:
        start = time.time()
        refine_prompt = (
            f"Improve the following output based on the critique.\n\n"
            f"Current output:\n{self._current_output[:3000]}\n\n"
            f"Critique context:\n{thought}\n\n"
            "Provide an improved version:"
        )
        refined = self._llm_fn(refine_prompt)
        duration = time.time() - start

        iteration = RefinementIteration(
            iteration=self._iteration_count,
            input_text=self._current_output,
            output_text=refined,
            critique=self._latest_report or QualityReport(),
            refinement_prompt=refine_prompt[:500],
            duration=duration,
        )
        self._iterations.append(iteration)

        self._current_output = refined
        self._iteration_count += 1
        self._phase = "critique"
        return refined

    def _think_compare(self, observation: str) -> str:
        return "Compare the output against the reference text."

    def _act_compare(self, thought: str) -> str:
        comparison = self._comparator.compare(self._current_output, self._reference_text or "")
        self._emit_event(
            "comparison_complete",
            {
                "similarity": comparison.similarity_score,
                "differences": len(comparison.key_differences),
            },
        )
        self._working_memory["comparison"] = {
            "similarity_score": comparison.similarity_score,
            "summary": comparison.summary,
        }
        return (
            f"Comparison Result:\n"
            f"Similarity: {comparison.similarity_score:.2%}\n"
            f"Summary: {comparison.summary}\n"
            f"Differences: {json.dumps(comparison.key_differences[:5])}\n"
            f"Improvements: {json.dumps(comparison.improvements_over_reference)}\n"
            f"Regressions: {json.dumps(comparison.regressions)}"
        )

    def observe(self, action_result: str) -> str:
        if self._phase == "done":
            return self._final_observation()
        return action_result

    def _final_observation(self) -> str:
        best = self.best_output
        report_summary = self._latest_report.to_dict() if self._latest_report else {}
        return json.dumps(
            {
                "status": "complete",
                "iterations": self._iteration_count,
                "final_score": report_summary.get("overall_score", 0),
                "meets_threshold": report_summary.get("meets_threshold", False),
                "output_preview": best[:500],
            },
            indent=2,
        )

    def should_continue(self) -> bool:
        if super().should_continue() is False:
            return False
        if self._phase == "done":
            return False
        if self._phase == "compare" and self._iteration_count > 0:
            return self._step < self._config.max_steps
        return True

    def run(self, initial_input: str, context: Optional[Dict[str, Any]] = None) -> AgentResult:
        result = super().run(initial_input, context)
        result.output = self.best_output
        result.metadata["iterations"] = [it.to_dict() for it in self._iterations]
        result.metadata["final_report"] = (
            self._latest_report.to_dict() if self._latest_report else {}
        )
        return result

    def _default_llm_fn(self, prompt: str) -> str:
        raise NotImplementedError("No LLM function provided.")

    def get_score_history(self) -> List[Tuple[int, float]]:
        return [(it.iteration, it.critique.overall_score) for it in self._iterations]

    def format_report(self) -> str:
        lines = [
            "=== Reflect Agent Report ===",
            f"Threshold: {self._quality_threshold}",
            f"Iterations: {self._iteration_count}",
        ]
        if self._latest_report:
            lines.append(f"Final score: {self._latest_report.overall_score:.3f}")
            lines.append(f"Meets threshold: {self._latest_report.meets_threshold}")
            for s in self._latest_report.scores:
                lines.append(f"  {s.dimension.name}: {s.score:.3f} (w={s.weight})")
            if self._latest_report.critiques:
                lines.append(f"\nCritiques ({len(self._latest_report.critiques)}):")
                for c in self._latest_report.critiques:
                    lines.append(f"  [{c.severity}] {c.feedback}")
                    if c.suggestion:
                        lines.append(f"    -> {c.suggestion}")

        if self._iterations:
            lines.append(f"\nScore history:")
            for it in self._iterations:
                lines.append(
                    f"  Iter {it.iteration}: {it.critique.overall_score:.3f} "
                    f"({it.duration:.1f}s)"
                )

        return "\n".join(lines)

    def __repr__(self) -> str:
        return (
            f"ReflectAgent(id={self._config.agent_id!r}, "
            f"threshold={self._quality_threshold}, "
            f"iterations={self._iteration_count})"
        )
