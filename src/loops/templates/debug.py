"""Debug loop pattern for the Multi-Agent Engineering System.

Provides a reusable debug loop template that orchestrates
iterative debugging with hypothesis generation, experiment design,
execution, analysis, and refinement cycles. Supports systematic
root cause analysis with evidence tracking.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class DebugPhase(Enum):
    """Phases of the debug loop."""
    OBSERVE = "observe"
    HYPOTHESIZE = "hypothesize"
    EXPERIMENT = "experiment"
    ANALYZE = "analyze"
    REFINE = "refine"
    RESOLVE = "resolve"


class HypothesisStatus(Enum):
    """Status of a debugging hypothesis."""
    PROPOSED = "proposed"
    TESTING = "testing"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    PARTIAL = "partial"


class ExperimentResult(Enum):
    """Result of a debugging experiment."""
    SUPPORTS = "supports"
    REFUTES = "refutes"
    INCONCLUSIVE = "inconclusive"
    ERROR = "error"


@dataclass
class Observation:
    """An observation from the bug or system."""
    observation_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    description: str = ""
    symptom: str = ""
    error_message: str = ""
    stack_trace: str = ""
    environment: Dict[str, str] = field(default_factory=dict)
    reproduction_steps: List[str] = field(default_factory=list)
    timestamp: datetime = field(default_factory=datetime.utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "description": self.description,
            "symptom": self.symptom,
            "error_message": self.error_message,
            "has_stack_trace": bool(self.stack_trace),
            "reproduction_steps": self.reproduction_steps,
            "environment": self.environment,
        }


@dataclass
class Hypothesis:
    """A hypothesis about the root cause."""
    hypothesis_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    statement: str = ""
    reasoning: str = ""
    status: HypothesisStatus = HypothesisStatus.PROPOSED
    confidence: float = 0.0
    supporting_evidence: List[str] = field(default_factory=list)
    contradicting_evidence: List[str] = field(default_factory=list)
    parent_hypothesis_id: Optional[str] = None
    created_at: datetime = field(default_factory=datetime.utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "hypothesis_id": self.hypothesis_id,
            "statement": self.statement,
            "reasoning": self.reasoning,
            "status": self.status.value,
            "confidence": self.confidence,
            "evidence_count": len(self.supporting_evidence),
            "contradictions_count": len(self.contradicting_evidence),
        }


@dataclass
class Experiment:
    """A designed experiment to test a hypothesis."""
    experiment_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    hypothesis_id: str = ""
    description: str = ""
    procedure: List[str] = field(default_factory=list)
    expected_outcome: str = ""
    actual_outcome: str = ""
    result: ExperimentResult = ExperimentResult.INCONCLUSIVE
    duration_ms: float = 0.0
    artifacts: List[str] = field(default_factory=list)
    timestamp: datetime = field(default_factory=datetime.utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "experiment_id": self.experiment_id,
            "hypothesis_id": self.hypothesis_id,
            "description": self.description,
            "result": self.result.value,
            "duration_ms": round(self.duration_ms, 2),
            "expected": self.expected_outcome,
            "actual": self.actual_outcome,
        }


@dataclass
class RootCause:
    """A confirmed root cause."""
    cause_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    description: str = ""
    evidence: List[str] = field(default_factory=list)
    hypothesis_id: str = ""
    fix_suggestion: str = ""
    confidence: float = 1.0
    verified: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "cause_id": self.cause_id,
            "description": self.description,
            "evidence_count": len(self.evidence),
            "confidence": self.confidence,
            "verified": self.verified,
        }


@dataclass
class DebugState:
    """Complete state of the debug loop."""
    bug_description: str = ""
    phase: DebugPhase = DebugPhase.OBSERVE
    iteration: int = 0
    observations: List[Observation] = field(default_factory=list)
    hypotheses: List[Hypothesis] = field(default_factory=list)
    experiments: List[Experiment] = field(default_factory=list)
    root_causes: List[RootCause] = field(default_factory=list)
    active_hypothesis_id: Optional[str] = None
    resolved: bool = False
    summary: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "bug_description": self.bug_description,
            "phase": self.phase.value,
            "iteration": self.iteration,
            "observations": len(self.observations),
            "hypotheses": len(self.hypotheses),
            "experiments": len(self.experiments),
            "root_causes": len(self.root_causes),
            "resolved": self.resolved,
        }


@dataclass
class DebugConfig:
    """Configuration for the debug loop."""
    max_iterations: int = 10
    max_hypotheses_per_round: int = 3
    max_experiments_per_round: int = 2
    confidence_threshold: float = 0.8
    auto_experiment: bool = True
    timeout_seconds: float = 600.0
    collect_environment: bool = True
    generate_fix: bool = True


class DebugLoop:
    """Debug loop pattern for systematic root cause analysis.

    Orchestrates debugging through phases: observe (collect symptoms),
    hypothesize (propose causes), experiment (test hypotheses), analyze
    (interpret results), refine (update hypotheses), and resolve
    (confirm root cause and suggest fix).

    Usage::

        debug = DebugLoop(config=DebugConfig(max_iterations=5))
        result = await debug.run("Application crashes on startup with NullPointerException")
    """

    def __init__(
        self,
        config: Optional[DebugConfig] = None,
        observer_fn: Optional[Callable[..., Any]] = None,
        hypothesizer_fn: Optional[Callable[..., Any]] = None,
        experiment_fn: Optional[Callable[..., Any]] = None,
        analyzer_fn: Optional[Callable[..., Any]] = None,
        fixer_fn: Optional[Callable[..., Any]] = None,
    ) -> None:
        self._config = config or DebugConfig()
        self._observer_fn = observer_fn
        self._hypothesizer_fn = hypothesizer_fn
        self._experiment_fn = experiment_fn
        self._analyzer_fn = analyzer_fn
        self._fixer_fn = fixer_fn
        self._state = DebugState()
        self._start_time: Optional[float] = None
        self._callbacks: List[Callable[[str, DebugState], None]] = []

    @property
    def state(self) -> DebugState:
        return self._state

    def on_event(self, callback: Callable[[str, DebugState], None]) -> None:
        self._callbacks.append(callback)

    def _notify(self, event: str) -> None:
        for cb in self._callbacks:
            try:
                cb(event, self._state)
            except Exception as e:
                logger.error("Callback error: %s", e)

    def _elapsed(self) -> float:
        return time.time() - self._start_time if self._start_time else 0.0

    def _check_timeout(self) -> bool:
        return self._elapsed() >= self._config.timeout_seconds

    async def _transition(self, phase: DebugPhase) -> None:
        old = self._state.phase
        self._state.phase = phase
        logger.info("Debug phase: %s -> %s", old.value, phase.value)
        self._notify(f"phase_{phase.value}")

    def _pick_best_hypothesis(self) -> Optional[Hypothesis]:
        """Select the best untested hypothesis."""
        candidates = [
            h for h in self._state.hypotheses
            if h.status == HypothesisStatus.PROPOSED
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda h: h.confidence, reverse=True)
        return candidates[0]

    def _check_resolution(self) -> bool:
        """Check if a root cause has been confirmed."""
        for cause in self._state.root_causes:
            if cause.confidence >= self._config.confidence_threshold:
                cause.verified = True
                return True
        confirmed_hypotheses = [
            h for h in self._state.hypotheses
            if h.status == HypothesisStatus.CONFIRMED
            and h.confidence >= self._config.confidence_threshold
        ]
        if confirmed_hypotheses:
            best = max(confirmed_hypotheses, key=lambda h: h.confidence)
            root_cause = RootCause(
                description=best.statement,
                evidence=best.supporting_evidence,
                hypothesis_id=best.hypothesis_id,
                confidence=best.confidence,
            )
            self._state.root_causes.append(root_cause)
            return True
        return False

    async def _phase_observe(self) -> None:
        """Observe phase: gather symptoms and error information."""
        await self._transition(DebugPhase.OBSERVE)
        if self._observer_fn:
            try:
                result = await self._observer_fn(
                    bug_description=self._state.bug_description,
                    existing_observations=[o.to_dict() for o in self._state.observations],
                )
                if isinstance(result, dict):
                    obs = Observation(
                        description=result.get("description", ""),
                        symptom=result.get("symptom", ""),
                        error_message=result.get("error", ""),
                        stack_trace=result.get("stack_trace", ""),
                        environment=result.get("environment", {}),
                        reproduction_steps=result.get("steps", []),
                    )
                    self._state.observations.append(obs)
                elif isinstance(result, list):
                    for item in result:
                        obs = Observation(
                            description=item.get("description", ""),
                            symptom=item.get("symptom", ""),
                            error_message=item.get("error", ""),
                        )
                        self._state.observations.append(obs)
            except Exception as e:
                logger.error("Observer error: %s", e)
        logger.info("Observations: %d total", len(self._state.observations))

    async def _phase_hypothesize(self) -> None:
        """Hypothesize phase: propose root causes."""
        await self._transition(DebugPhase.HYPOTHESIZE)
        if self._hypothesizer_fn:
            try:
                result = await self._hypothesizer_fn(
                    bug_description=self._state.bug_description,
                    observations=[o.to_dict() for o in self._state.observations],
                    existing_hypotheses=[h.to_dict() for h in self._state.hypotheses],
                    experiments=[e.to_dict() for e in self._state.experiments],
                )
                if isinstance(result, list):
                    for item in result:
                        h = Hypothesis(
                            statement=item.get("statement", ""),
                            reasoning=item.get("reasoning", ""),
                            confidence=item.get("confidence", 0.5),
                            parent_hypothesis_id=item.get("parent_id"),
                        )
                        self._state.hypotheses.append(h)
                elif isinstance(result, dict):
                    for item in result.get("hypotheses", []):
                        h = Hypothesis(
                            statement=item.get("statement", ""),
                            reasoning=item.get("reasoning", ""),
                            confidence=item.get("confidence", 0.5),
                        )
                        self._state.hypotheses.append(h)
            except Exception as e:
                logger.error("Hypothesizer error: %s", e)
        logger.info("Hypotheses: %d total", len(self._state.hypotheses))

    async def _phase_experiment(self) -> None:
        """Experiment phase: test the active hypothesis."""
        await self._transition(DebugPhase.EXPERIMENT)
        hypothesis = self._pick_best_hypothesis()
        if not hypothesis:
            logger.info("No untested hypotheses to experiment on")
            return

        hypothesis.status = HypothesisStatus.TESTING
        self._state.active_hypothesis_id = hypothesis.hypothesis_id

        if self._experiment_fn:
            try:
                result = await self._experiment_fn(
                    hypothesis=hypothesis.to_dict(),
                    observations=[o.to_dict() for o in self._state.observations],
                )
                experiment = Experiment(
                    hypothesis_id=hypothesis.hypothesis_id,
                    description=result.get("description", f"Test: {hypothesis.statement}"),
                    procedure=result.get("procedure", []),
                    expected_outcome=result.get("expected", ""),
                    actual_outcome=result.get("actual", ""),
                    result=ExperimentResult(result.get("result", "inconclusive")),
                    duration_ms=result.get("duration_ms", 0.0),
                )
                self._state.experiments.append(experiment)
            except Exception as e:
                logger.error("Experiment error: %s", e)
                experiment = Experiment(
                    hypothesis_id=hypothesis.hypothesis_id,
                    description=f"Failed experiment for: {hypothesis.statement}",
                    result=ExperimentResult.ERROR,
                )
                self._state.experiments.append(experiment)

    async def _phase_analyze(self) -> None:
        """Analyze phase: interpret experiment results."""
        await self._transition(DebugPhase.ANALYZE)
        latest_experiments = self._state.experiments[-self._config.max_experiments_per_round:]
        for experiment in latest_experiments:
            hypothesis = next(
                (h for h in self._state.hypotheses if h.hypothesis_id == experiment.hypothesis_id),
                None,
            )
            if not hypothesis:
                continue
            if experiment.result == ExperimentResult.SUPPORTS:
                hypothesis.supporting_evidence.append(
                    f"Experiment {experiment.experiment_id}: {experiment.actual_outcome}"
                )
                hypothesis.confidence = min(hypothesis.confidence + 0.2, 1.0)
            elif experiment.result == ExperimentResult.REFUTES:
                hypothesis.contradicting_evidence.append(
                    f"Experiment {experiment.experiment_id}: {experiment.actual_outcome}"
                )
                hypothesis.confidence = max(hypothesis.confidence - 0.3, 0.0)
                hypothesis.status = HypothesisStatus.REJECTED
            elif experiment.result == ExperimentResult.INCONCLUSIVE:
                hypothesis.confidence = max(hypothesis.confidence - 0.05, 0.0)

        if self._analyzer_fn:
            try:
                result = await self._analyzer_fn(
                    experiments=[e.to_dict() for e in latest_experiments],
                    hypotheses=[h.to_dict() for h in self._state.hypotheses],
                )
                if isinstance(result, dict):
                    for update in result.get("updates", []):
                        h_id = update.get("hypothesis_id")
                        h = next((h for h in self._state.hypotheses if h.hypothesis_id == h_id), None)
                        if h:
                            if "confidence" in update:
                                h.confidence = update["confidence"]
                            if "status" in update:
                                h.status = HypothesisStatus(update["status"])
            except Exception as e:
                logger.error("Analyzer error: %s", e)
        if self._check_resolution():
            self._state.resolved = True

    async def _phase_refine(self) -> None:
        """Refine phase: update hypotheses based on evidence."""
        await self._transition(DebugPhase.REFINE)
        for h in self._state.hypotheses:
            if h.status == HypothesisStatus.PROPOSED:
                if len(h.supporting_evidence) >= 2:
                    h.status = HypothesisStatus.CONFIRMED
                elif len(h.contradicting_evidence) >= 2:
                    h.status = HypothesisStatus.REJECTED
                elif h.supporting_evidence and not h.contradicting_evidence:
                    h.status = HypothesisStatus.PARTIAL

    async def _phase_resolve(self) -> None:
        """Resolve phase: confirm root cause and suggest fix."""
        await self._transition(DebugPhase.RESOLVE)
        if not self._state.root_causes and self._state.hypotheses:
            confirmed = [
                h for h in self._state.hypotheses
                if h.status in (HypothesisStatus.CONFIRMED, HypothesisStatus.PARTIAL)
            ]
            if confirmed:
                best = max(confirmed, key=lambda h: h.confidence)
                self._state.root_causes.append(RootCause(
                    description=best.statement,
                    evidence=best.supporting_evidence,
                    hypothesis_id=best.hypothesis_id,
                    confidence=best.confidence,
                ))

        if self._fixer_fn and self._state.root_causes:
            for cause in self._state.root_causes:
                try:
                    result = await self._fixer_fn(
                        root_cause=cause.to_dict(),
                        observations=[o.to_dict() for o in self._state.observations],
                    )
                    if isinstance(result, dict):
                        cause.fix_suggestion = result.get("fix", "")
                    elif isinstance(result, str):
                        cause.fix_suggestion = result
                except Exception as e:
                    logger.error("Fixer error: %s", e)

    async def run(self, bug_description: str) -> DebugState:
        """Run the full debug loop.

        Args:
            bug_description: Description of the bug to debug.

        Returns:
            DebugState with all observations, hypotheses, experiments, and root causes.
        """
        self._state = DebugState(bug_description=bug_description)
        self._start_time = time.time()
        logger.info("Debug started: %s", bug_description[:100])

        await self._phase_observe()

        while self._state.iteration < self._config.max_iterations:
            if self._check_timeout():
                logger.warning("Debug timed out after %.0fs", self._elapsed())
                break
            if self._state.resolved:
                break
            self._state.iteration += 1
            await self._phase_hypothesize()
            await self._phase_experiment()
            await self._phase_analyze()
            if self._state.resolved:
                break
            await self._phase_refine()

        if not self._state.resolved:
            await self._phase_resolve()

        summary_parts = [
            f"# Debug Report",
            f"**Bug**: {bug_description}",
            f"**Resolved**: {self._state.resolved}",
            f"**Iterations**: {self._state.iteration}",
            f"**Hypotheses**: {len(self._state.hypotheses)}",
            f"**Experiments**: {len(self._state.experiments)}",
        ]
        if self._state.root_causes:
            summary_parts.append("")
            summary_parts.append("## Root Cause")
            for cause in self._state.root_causes:
                summary_parts.append(f"- {cause.description} (confidence: {cause.confidence:.0%})")
                if cause.fix_suggestion:
                    summary_parts.append(f"  **Fix**: {cause.fix_suggestion}")
        self._state.summary = "\n".join(summary_parts)

        logger.info("Debug complete: resolved=%s, root_causes=%d",
                     self._state.resolved, len(self._state.root_causes))
        return self._state

    def get_summary(self) -> Dict[str, Any]:
        summary = self._state.to_dict()
        summary["elapsed_seconds"] = round(self._elapsed(), 2)
        summary["hypothesis_breakdown"] = {}
        for h in self._state.hypotheses:
            key = h.status.value
            summary["hypothesis_breakdown"][key] = summary["hypothesis_breakdown"].get(key, 0) + 1
        return summary
