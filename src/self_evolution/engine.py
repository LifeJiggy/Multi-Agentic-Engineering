"""
Self-evolution orchestrator.

Coordinates improvement cycles: collect feedback → analyse → propose →
validate → apply → measure.  Manages evolution strategies, maintains
history, supports rollback, and drives scheduling.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .feedback import (
    FeedbackCollector,
    FeedbackItem,
    FeedbackPattern,
    FeedbackType,
    PatternExtractor,
)
from .knowledge import KnowledgeAccumulator, KnowledgeItem
from .metrics import PerformanceTracker, TrendDirection
from .optimizer import AutoOptimizer, Strategy
from .rules import RuleGenerator, RuleScope
from .versioning import ArtifactVersioner, ArtifactKind, Stage

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

class EvolutionPhase(Enum):
    IDLE = "idle"
    COLLECTING = "collecting"
    ANALYSING = "analysing"
    PROPOSING = "proposing"
    VALIDATING = "validating"
    APPLYING = "applying"
    MEASURING = "measuring"
    ROLLING_BACK = "rolling_back"


class EvolutionStrategy(Enum):
    GRADUAL = "gradual"
    AGGRESSIVE = "aggressive"
    CONSERVATIVE = "conservative"
    SELECTIVE = "selective"


class CycleStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


@dataclass
class Proposal:
    """A proposed change from the evolution analysis."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    kind: str = "prompt_optimisation"
    target_id: str = ""
    description: str = ""
    strategy: Strategy = Strategy.CLARITY_IMPROVEMENT
    content_change: Optional[Dict[str, Any]] = None
    source_feedback_ids: List[str] = field(default_factory=list)
    source_pattern_ids: List[str] = field(default_factory=list)
    confidence: float = 0.0
    estimated_impact: float = 0.0
    created_at: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "target_id": self.target_id,
            "description": self.description,
            "strategy": self.strategy.value,
            "content_change": self.content_change,
            "source_feedback_ids": list(self.source_feedback_ids),
            "source_pattern_ids": list(self.source_pattern_ids,
            ),
            "confidence": round(self.confidence, 4),
            "estimated_impact": round(self.estimated_impact, 4),
            "created_at": self.created_at,
            "metadata": dict(self.metadata),
        }


@dataclass
class EvolutionCycle:
    """Record of a single evolution cycle."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    status: CycleStatus = CycleStatus.PENDING
    phase: EvolutionPhase = EvolutionPhase.IDLE
    strategy: EvolutionStrategy = EvolutionStrategy.GRADUAL
    started_at: float = field(default_factory=time.time)
    completed_at: Optional[float] = None
    proposals_generated: int = 0
    proposals_applied: int = 0
    feedback_collected: int = 0
    patterns_extracted: int = 0
    rules_generated: int = 0
    metrics_snapshot: Dict[str, Any] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "status": self.status.value,
            "phase": self.phase.value,
            "strategy": self.strategy.value,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "proposals_generated": self.proposals_generated,
            "proposals_applied": self.proposals_applied,
            "feedback_collected": self.feedback_collected,
            "patterns_extracted": self.patterns_extracted,
            "rules_generated": self.rules_generated,
            "metrics_snapshot": self.metrics_snapshot,
            "errors": list(self.errors),
            "metadata": dict(self.metadata),
        }


@dataclass
class EvolutionConfig:
    """Configuration for evolution cycles."""

    min_feedback_for_cycle: int = 5
    max_proposals_per_cycle: int = 10
    auto_rollback_on_regression: bool = True
    rollback_threshold: float = -0.1
    strategies: List[Strategy] = field(
        default_factory=lambda: list(Strategy)
    )
    evolution_strategy: EvolutionStrategy = EvolutionStrategy.GRADUAL
    auto_schedule_enabled: bool = False
    schedule_interval_seconds: float = 3600.0
    knowledge_decay_days: float = 30.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "min_feedback_for_cycle": self.min_feedback_for_cycle,
            "max_proposals_per_cycle": self.max_proposals_per_cycle,
            "auto_rollback_on_regression": self.auto_rollback_on_regression,
            "rollback_threshold": self.rollback_threshold,
            "strategies": [s.value for s in self.strategies],
            "evolution_strategy": self.evolution_strategy.value,
            "auto_schedule_enabled": self.auto_schedule_enabled,
            "schedule_interval_seconds": self.schedule_interval_seconds,
            "knowledge_decay_days": self.knowledge_decay_days,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "EvolutionConfig":
        return cls(
            min_feedback_for_cycle=d.get("min_feedback_for_cycle", 5),
            max_proposals_per_cycle=d.get("max_proposals_per_cycle", 10),
            auto_rollback_on_regression=d.get("auto_rollback_on_regression", True),
            rollback_threshold=d.get("rollback_threshold", -0.1),
            strategies=[
                Strategy(s) for s in d.get("strategies", [s.value for s in Strategy])
            ],
            evolution_strategy=EvolutionStrategy(
                d.get("evolution_strategy", "gradual")
            ),
            auto_schedule_enabled=d.get("auto_schedule_enabled", False),
            schedule_interval_seconds=d.get("schedule_interval_seconds", 3600.0),
            knowledge_decay_days=d.get("knowledge_decay_days", 30.0),
        )


# ---------------------------------------------------------------------------
# ProposalGenerator – creates proposals from analysis results
# ---------------------------------------------------------------------------

class ProposalGenerator:
    """Generates optimisation proposals from feedback and knowledge."""

    def __init__(self, max_proposals: int = 10) -> None:
        self.max_proposals = max_proposals

    def generate(
        self,
        patterns: List[FeedbackPattern],
        knowledge_items: List[KnowledgeItem],
        feedback_items: List[FeedbackItem],
    ) -> List[Proposal]:
        proposals: List[Proposal] = []

        for pattern in patterns[: self.max_proposals]:
            proposal = Proposal(
                kind="pattern_optimisation",
                description=pattern.description,
                strategy=Strategy.FEEDBACK_INCORPORATION,
                source_pattern_ids=[pattern.id],
                confidence=pattern.confidence,
                estimated_impact=pattern.confidence * 0.5,
                metadata={
                    "frequency": pattern.frequency,
                    "targets": pattern.targets,
                },
            )
            if pattern.targets:
                proposal.target_id = pattern.targets[0]
            proposals.append(proposal)

        for item in knowledge_items[: self.max_proposals]:
            if item.effective_confidence > 0.4:
                proposal = Proposal(
                    kind="knowledge_application",
                    target_id=item.context.get("target_id", ""),
                    description=item.title,
                    strategy=Strategy.CLARITY_IMPROVEMENT,
                    confidence=item.effective_confidence,
                    estimated_impact=item.effective_confidence * 0.3,
                    metadata={"knowledge_id": item.id},
                )
                proposals.append(proposal)

        proposals.sort(key=lambda p: p.estimated_impact, reverse=True)
        return proposals[: self.max_proposals]


# ---------------------------------------------------------------------------
# EvolutionEngine – the orchestrator
# ---------------------------------------------------------------------------

class EvolutionEngine:
    """
    Orchestrates the self-evolution lifecycle.

    Coordinates feedback collection, analysis, proposal generation,
    validation, application, and measurement in a repeating cycle.
    """

    def __init__(
        self,
        config: Optional[EvolutionConfig] = None,
        *,
        feedback_path: str | Path = "feedback_store.json",
        knowledge_path: str | Path = "knowledge_store.json",
        metrics_path: str | Path = "metrics_store.json",
        versioning_path: str | Path = "version_store.json",
        rules_path: str | Path = "rules_store.json",
        history_path: str | Path = "evolution_history.json",
    ) -> None:
        self._config = config or EvolutionConfig()

        self._feedback = FeedbackCollector(storage_path=feedback_path)
        self._knowledge = KnowledgeAccumulator(
            storage_path=knowledge_path,
            half_life_days=self._config.knowledge_decay_days,
        )
        self._metrics = PerformanceTracker(storage_path=metrics_path)
        self._versioning = ArtifactVersioner(storage_path=versioning_path)
        self._rules = RuleGenerator(storage_path=rules_path)
        self._optimizer = AutoOptimizer(
            regression_threshold=self._config.rollback_threshold,
        )
        self._proposal_generator = ProposalGenerator(
            max_proposals=self._config.max_proposals_per_cycle,
        )

        self._cycles: List[EvolutionCycle] = []
        self._proposals: List[Proposal] = []
        self._current_cycle: Optional[EvolutionCycle] = None
        self._history: List[Dict[str, Any]] = []
        self._listeners: List[Callable[..., None]] = []
        self._history_path = Path(history_path)
        if self._history_path.exists():
            self._load_history()

        self._metrics.define_metric("evolution.cycles", description="Total evolution cycles")
        self._metrics.define_metric("evolution.proposals", description="Proposals generated")
        self._metrics.define_metric("evolution.applied", description="Proposals applied")
        self._metrics.define_metric("evolution.improvement", description="Average improvement", unit="ratio")

        logger.info("EvolutionEngine initialised")

    # -- listener registration --

    def on_event(self, callback: Callable[..., None]) -> None:
        self._listeners.append(callback)

    def _emit(self, event: str, data: Optional[Dict[str, Any]] = None) -> None:
        payload = {"event": event, "data": data or {}, "timestamp": time.time()}
        for cb in self._listeners:
            try:
                cb(payload)
            except Exception:
                logger.exception("Listener error")

    # -- public access to sub-systems --

    @property
    def feedback(self) -> FeedbackCollector:
        return self._feedback

    @property
    def knowledge(self) -> KnowledgeAccumulator:
        return self._knowledge

    @property
    def metrics(self) -> PerformanceTracker:
        return self._metrics

    @property
    def versioning(self) -> ArtifactVersioner:
        return self._versioning

    @property
    def rules(self) -> RuleGenerator:
        return self._rules

    @property
    def optimizer(self) -> AutoOptimizer:
        return self._optimizer

    @property
    def config(self) -> EvolutionConfig:
        return self._config

    # -- lifecycle --

    def run_cycle(
        self,
        *,
        strategy: Optional[EvolutionStrategy] = None,
        target_id: Optional[str] = None,
    ) -> EvolutionCycle:
        strat = strategy or self._config.evolution_strategy
        cycle = EvolutionCycle(strategy=strat)
        self._current_cycle = cycle
        self._cycles.append(cycle)
        self._emit("cycle_started", {"cycle_id": cycle.id})

        try:
            self._phase_collect(cycle, target_id)
            self._phase_analyse(cycle)
            self._phase_propose(cycle)
            self._phase_validate(cycle)
            self._phase_apply(cycle)
            self._phase_measure(cycle)

            cycle.status = CycleStatus.COMPLETED
            cycle.completed_at = time.time()
            self._emit("cycle_completed", {"cycle_id": cycle.id})
        except Exception as exc:
            cycle.status = CycleStatus.FAILED
            cycle.errors.append(str(exc))
            cycle.completed_at = time.time()
            logger.exception("Evolution cycle %s failed", cycle.id)
            self._emit("cycle_failed", {"cycle_id": cycle.id, "error": str(exc)})

        self._current_cycle = None
        self._metrics.increment("evolution.cycles")
        self._save_history(cycle)
        return cycle

    # -- phases --

    def _phase_collect(
        self, cycle: EvolutionCycle, target_id: Optional[str]
    ) -> None:
        cycle.phase = EvolutionPhase.COLLECTING
        self._emit("phase", {"phase": "collecting", "cycle_id": cycle.id})
        count = self._feedback.count()
        cycle.feedback_collected = count
        logger.info("Phase COLLECT: %d feedback items total", count)

    def _phase_analyse(self, cycle: EvolutionCycle) -> None:
        cycle.phase = EvolutionPhase.ANALYSING
        self._emit("phase", {"phase": "analysing", "cycle_id": cycle.id})

        feedback_items = self._feedback.query(limit=1000)
        patterns = self._feedback.patterns(feedback_items)
        cycle.patterns_extracted = len(patterns)

        if patterns:
            pattern_dicts = [
                {
                    "id": p.id,
                    "description": p.description,
                    "frequency": p.frequency,
                    "confidence": p.confidence,
                    "targets": p.targets,
                    "pattern_type": p.pattern_type,
                }
                for p in patterns
            ]
            self._knowledge.ingest_patterns(pattern_dicts)

        knowledge_items = self._knowledge.query(active_only=True, limit=100)
        self._knowledge.apply_decay()

        self._metrics.record(
            "evolution.patterns_extracted",
            len(patterns),
        )
        logger.info(
            "Phase ANALYSE: %d patterns, %d knowledge items",
            len(patterns), len(knowledge_items),
        )

    def _phase_propose(self, cycle: EvolutionCycle) -> None:
        cycle.phase = EvolutionPhase.PROPOSING
        self._emit("phase", {"phase": "proposing", "cycle_id": cycle.id})

        patterns = self._feedback.patterns()
        knowledge_items = self._knowledge.query(active_only=True, limit=50)
        feedback_items = self._feedback.query(limit=500)

        proposals = self._proposal_generator.generate(
            patterns, knowledge_items, feedback_items
        )

        if cycle.strategy == EvolutionStrategy.CONSERVATIVE:
            proposals = [p for p in proposals if p.confidence >= 0.6]
        elif cycle.strategy == EvolutionStrategy.SELECTIVE:
            proposals = [
                p for p in proposals
                if p.estimated_impact >= 0.3 and p.confidence >= 0.4
            ]
        elif cycle.strategy == EvolutionStrategy.GRADUAL:
            proposals = proposals[:3]
        # aggressive: keep all proposals

        proposals = proposals[: self._config.max_proposals_per_cycle]
        self._proposals.extend(proposals)
        cycle.proposals_generated = len(proposals)
        self._metrics.increment("evolution.proposals", len(proposals))
        logger.info("Phase PROPOSE: %d proposals generated", len(proposals))

    def _phase_validate(self, cycle: EvolutionCycle) -> None:
        cycle.phase = EvolutionPhase.VALIDATING
        self._emit("phase", {"phase": "validating", "cycle_id": cycle.id})

        valid_proposals: List[Proposal] = []
        for proposal in self._proposals:
            if self._validate_proposal(proposal):
                valid_proposals.append(proposal)
        self._proposals = valid_proposals

        rules_conflicts = self._rules.validate_all()
        if rules_conflicts:
            logger.warning("Detected %d rule conflicts during validation", len(rules_conflicts))
        logger.info(
            "Phase VALIDATE: %d proposals valid", len(valid_proposals),
        )

    def _phase_apply(self, cycle: EvolutionCycle) -> None:
        cycle.phase = EvolutionPhase.APPLYING
        self._emit("phase", {"phase": "applying", "cycle_id": cycle.id})

        applied = 0
        for proposal in self._proposals:
            try:
                success = self._apply_proposal(proposal)
                if success:
                    applied += 1
                    cycle.proposals_applied += 1
            except Exception as exc:
                cycle.errors.append(f"Apply proposal {proposal.id}: {exc}")
                logger.exception("Failed to apply proposal %s", proposal.id)

        self._metrics.increment("evolution.applied", applied)
        self._proposals.clear()

        patterns_dicts = [
            {
                "id": p.id,
                "description": p.description,
                "frequency": p.metadata.get("frequency", 1),
                "confidence": p.confidence,
                "targets": p.metadata.get("targets", []),
                "pattern_type": "optimisation",
            }
            for p in self._proposals
        ]
        if patterns_dicts:
            self._rules.generate_from_patterns(patterns_dicts)
            cycle.rules_generated = len(patterns_dicts)

        logger.info("Phase APPLY: %d proposals applied", applied)

    def _phase_measure(self, cycle: EvolutionCycle) -> None:
        cycle.phase = EvolutionPhase.MEASURING
        self._emit("phase", {"phase": "measuring", "cycle_id": cycle.id})

        trends = self._metrics.detect_all_trends()
        declining = [
            t for t in trends
            if t.direction == TrendDirection.DECLINING and t.confidence > 0.5
        ]
        if declining and self._config.auto_rollback_on_regression:
            logger.warning(
                "Detected %d declining metrics, considering rollback",
                len(declining),
            )
            cycle.metadata["declining_metrics"] = [
                t.metric_name for t in declining
            ]
            if self._current_cycle:
                self._do_auto_rollback(cycle)

        snapshot = {}
        for name in self._metrics.list_metrics():
            summary = self._metrics.summary(name)
            if "latest" in summary:
                snapshot[name] = summary["latest"]
        cycle.metrics_snapshot = snapshot
        self._metrics.record(
            "evolution.improvement",
            cycle.proposals_applied / max(cycle.proposals_generated, 1),
        )
        logger.info("Phase MEASURE: metrics snapshot captured")

    # -- proposal handling --

    def _validate_proposal(self, proposal: Proposal) -> bool:
        if proposal.confidence < 0.1:
            return False
        if proposal.target_id and not proposal.description:
            return False
        if proposal.kind == "prompt_optimisation" and proposal.content_change is None:
            return False
        return True

    def _apply_proposal(self, proposal: Proposal) -> bool:
        if proposal.kind == "pattern_optimisation":
            self._knowledge.record_application(
                proposal.metadata.get("knowledge_id", ""), True
            )
            return True

        if proposal.kind == "knowledge_application":
            kid = proposal.metadata.get("knowledge_id", "")
            if kid:
                self._knowledge.record_application(kid, True)
            return True

        if proposal.content_change:
            self._versioning.save_any(
                proposal.target_id,
                ArtifactKind.PROMPT,
                proposal.content_change,
                author="evolution_engine",
                message=f"Auto-evolution: {proposal.description}",
            )
            return True

        return False

    def _do_auto_rollback(self, cycle: EvolutionCycle) -> None:
        cycle.phase = EvolutionPhase.ROLLING_BACK
        self._emit("phase", {"phase": "rolling_back", "cycle_id": cycle.id})
        declining = cycle.metadata.get("declining_metrics", [])
        for metric_name in declining:
            artifact_id = metric_name.split(".")[0] if "." in metric_name else metric_name
            rolled_back = self._versioning.rollback(artifact_id)
            if rolled_back:
                logger.info("Auto-rolled back artifact '%s'", artifact_id)
        cycle.status = CycleStatus.ROLLED_BACK
        self._emit("cycle_rolled_back", {"cycle_id": cycle.id})

    # -- convenience entry points --

    def add_feedback(self, item: FeedbackItem) -> None:
        self._feedback._storage.add(item)
        self._feedback._notify(item)
        self._metrics.record("feedback.count", self._feedback.count())

    def submit_rating(
        self, target_id: str, rating: float, **kwargs: Any
    ) -> FeedbackItem:
        return self._feedback.submit_rating(target_id, rating, **kwargs)

    def submit_correction(
        self, target_id: str, correction: str, **kwargs: Any
    ) -> FeedbackItem:
        return self._feedback.submit_correction(target_id, correction, **kwargs)

    def record_metric(
        self, name: str, value: float, **kwargs: Any
    ) -> None:
        self._metrics.record(name, value, **kwargs)

    def get_proposals(self) -> List[Proposal]:
        return list(self._proposals)

    # -- history --

    def _save_history(self, cycle: EvolutionCycle) -> None:
        self._history.append(cycle.to_dict())
        self._persist_history()

    def _persist_history(self) -> None:
        self._history_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self._history_path, "w", encoding="utf-8") as fh:
            json.dump(self._history, fh, indent=2, ensure_ascii=False)

    def _load_history(self) -> None:
        try:
            with open(self._history_path, "r", encoding="utf-8") as fh:
                self._history = json.load(fh)
        except Exception:
            logger.exception("Failed to load evolution history")

    def history(
        self, *, limit: int = 50
    ) -> List[Dict[str, Any]]:
        return self._history[-limit:]

    def cycles(self, *, limit: int = 20) -> List[EvolutionCycle]:
        return self._cycles[-limit:]

    def current_cycle(self) -> Optional[EvolutionCycle]:
        return self._current_cycle

    # -- rollback --

    def rollback_last_cycle(self) -> Optional[EvolutionCycle]:
        for cycle in reversed(self._cycles):
            if cycle.status == CycleStatus.COMPLETED:
                cycle.status = CycleStatus.ROLLED_BACK
                self._emit(
                    "cycle_rolled_back",
                    {"cycle_id": cycle.id},
                )
                return cycle
        return None

    def rollback_artifact(self, artifact_id: str) -> bool:
        result = self._versioning.rollback(artifact_id)
        return result is not None

    # -- configuration --

    def update_config(self, updates: Dict[str, Any]) -> None:
        for key, value in updates.items():
            if hasattr(self._config, key):
                setattr(self._config, key, value)
        logger.info("Updated evolution config: %s", list(updates.keys()))

    # -- stats --

    def stats(self) -> Dict[str, Any]:
        by_status: Dict[str, int] = defaultdict(int)
        for c in self._cycles:
            by_status[c.status.value] += 1
        return {
            "total_cycles": len(self._cycles),
            "by_status": dict(by_status),
            "total_proposals_generated": sum(
                c.proposals_generated for c in self._cycles
            ),
            "total_proposals_applied": sum(
                c.proposals_applied for c in self._cycles
            ),
            "total_feedback": self._feedback.count(),
            "total_knowledge": self._knowledge.count(),
            "config": self._config.to_dict(),
        }
