"""
Auto-optimisation of prompts and agent configurations.

Applies feedback-driven improvement strategies, runs A/B tests, tracks
performance deltas, and rolls back on regression.
"""

from __future__ import annotations

import copy
import json
import logging
import random
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class Strategy(Enum):
    WORD_REDUCTION = "word_reduction"
    CLARITY_IMPROVEMENT = "clarity_improvement"
    STRUCTURE_OPTIMISATION = "structure_optimisation"
    EXAMPLE_ENRICHMENT = "example_enrichment"
    CONSTRAINT_RELAXATION = "constraint_relaxation"
    CONSTRAINT_TIGHTENING = "constraint_tightening"
    FEEDBACK_INCORPORATION = "feedback_incorporation"


class OptimisationStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


class ABTestStatus(Enum):
    DRAFT = "draft"
    RUNNING = "running"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


@dataclass
class OptimisationResult:
    """Outcome of a single optimisation attempt."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    strategy: Strategy = Strategy.CLARITY_IMPROVEMENT
    original_content: Any = None
    optimised_content: Any = None
    changes: List[Dict[str, Any]] = field(default_factory=list)
    metrics_before: Dict[str, float] = field(default_factory=dict)
    metrics_after: Dict[str, float] = field(default_factory=dict)
    improvement: float = 0.0
    status: OptimisationStatus = OptimisationStatus.PENDING
    target_id: str = ""
    created_at: float = field(default_factory=time.time)
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "strategy": self.strategy.value,
            "original_content": self.original_content,
            "optimised_content": self.optimised_content,
            "changes": self.changes,
            "metrics_before": self.metrics_before,
            "metrics_after": self.metrics_after,
            "improvement": round(self.improvement, 4),
            "status": self.status.value,
            "target_id": self.target_id,
            "created_at": self.created_at,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "OptimisationResult":
        return cls(
            id=d.get("id", uuid.uuid4().hex[:10]),
            strategy=Strategy(d.get("strategy", "clarity_improvement")),
            original_content=d.get("original_content"),
            optimised_content=d.get("optimised_content"),
            changes=d.get("changes", []),
            metrics_before=d.get("metrics_before", {}),
            metrics_after=d.get("metrics_after", {}),
            improvement=d.get("improvement", 0.0),
            status=OptimisationStatus(d.get("status", "pending")),
            target_id=d.get("target_id", ""),
            created_at=d.get("created_at", 0.0),
            error=d.get("error"),
        )


@dataclass
class ABTestVariant:
    """One variant in an A/B test."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:6])
    name: str = ""
    content: Any = None
    traffic_pct: float = 50.0
    impressions: int = 0
    conversions: int = 0
    total_score: float = 0.0

    @property
    def conversion_rate(self) -> float:
        return self.conversions / self.impressions if self.impressions > 0 else 0.0

    @property
    def average_score(self) -> float:
        return self.total_score / self.impressions if self.impressions > 0 else 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "content": self.content,
            "traffic_pct": self.traffic_pct,
            "impressions": self.impressions,
            "conversions": self.conversions,
            "total_score": round(self.total_score, 4),
            "conversion_rate": round(self.conversion_rate, 4),
            "average_score": round(self.average_score, 4),
        }


@dataclass
class ABTest:
    """An A/B test between two or more content variants."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    name: str = ""
    target_id: str = ""
    variants: List[ABTestVariant] = field(default_factory=list)
    status: ABTestStatus = ABTestStatus.DRAFT
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    ended_at: Optional[float] = None
    winner_variant_id: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "target_id": self.target_id,
            "variants": [v.to_dict() for v in self.variants],
            "status": self.status.value,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "winner_variant_id": self.winner_variant_id,
            "metadata": self.metadata,
        }


@dataclass
class PerformanceRecord:
    """Tracks performance of a target over time."""

    target_id: str = ""
    timestamps: List[float] = field(default_factory=list)
    scores: List[float] = field(default_factory=list)
    strategy_used: Optional[str] = None
    metadata: List[Dict[str, Any]] = field(default_factory=list)

    def add(self, score: float, *, metadata: Optional[Dict[str, Any]] = None) -> None:
        self.timestamps.append(time.time())
        self.scores.append(score)
        self.metadata.append(metadata or {})

    @property
    def latest_score(self) -> Optional[float]:
        return self.scores[-1] if self.scores else None

    @property
    def average_score(self) -> float:
        return sum(self.scores) / len(self.scores) if self.scores else 0.0

    def trend(self) -> str:
        if len(self.scores) < 3:
            return "insufficient"
        mid = len(self.scores) // 2
        first = sum(self.scores[:mid]) / mid
        second = sum(self.scores[mid:]) / (len(self.scores) - mid)
        diff = second - first
        if diff > 0.05:
            return "improving"
        if diff < -0.05:
            return "declining"
        return "stable"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "target_id": self.target_id,
            "scores": self.scores[-50:],
            "latest_score": self.latest_score,
            "average_score": round(self.average_score, 4),
            "trend": self.trend(),
        }


# ---------------------------------------------------------------------------
# Strategy implementations
# ---------------------------------------------------------------------------

class WordReductionStrategy:
    """Reduces word count while preserving meaning."""

    FILLER_WORDS = frozenset({
        "very", "really", "quite", "just", "basically", "actually",
        "literally", "honestly", "definitely", "certainly", "absolutely",
        "totally", "completely", "entirely", "utterly",
    })

    def apply(self, content: Any, context: Dict[str, Any]) -> Tuple[Any, List[Dict[str, Any]]]:
        if isinstance(content, str):
            return self._reduce_text(content, context)
        if isinstance(content, dict):
            return self._reduce_dict(content, context)
        return content, []

    def _reduce_text(
        self, text: str, context: Dict[str, Any]
    ) -> Tuple[str, List[Dict[str, Any]]]:
        changes: List[Dict[str, Any]] = []
        words = text.split()
        new_words: List[str] = []
        for w in words:
            if w.lower().strip(".,!?") in self.FILLER_WORDS:
                changes.append({
                    "type": "removed_filler",
                    "word": w,
                })
            else:
                new_words.append(w)
        result = " ".join(new_words)
        result = "  ".join(result.split())  # collapse whitespace
        return result, changes

    def _reduce_dict(
        self, d: Dict[str, Any], context: Dict[str, Any]
    ) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        result = copy.deepcopy(d)
        changes: List[Dict[str, Any]] = []
        for key, value in result.items():
            if isinstance(value, str):
                reduced, c = self._reduce_text(value, context)
                result[key] = reduced
                changes.extend([{**ch, "field": key} for ch in c])
        return result, changes


class ClarityImprovementStrategy:
    """Improves prompt clarity through structural patterns."""

    def apply(self, content: Any, context: Dict[str, Any]) -> Tuple[Any, List[Dict[str, Any]]]:
        if isinstance(content, str):
            return self._improve_text(content, context)
        if isinstance(content, dict):
            return self._improve_dict(content, context)
        return content, []

    def _improve_text(
        self, text: str, context: Dict[str, Any]
    ) -> Tuple[str, List[Dict[str, Any]]]:
        changes: List[Dict[str, Any]] = []
        result = text
        if result and result[0].islower():
            result = result[0].upper() + result[1:]
            changes.append({"type": "capitalise_first", "field": "text"})
        if not result.endswith((".", "!", "?")):
            result += "."
            changes.append({"type": "add_terminator", "field": "text"})
        corrections = context.get("corrections", [])
        for corr in corrections:
            if corr.get("from") and corr.get("to"):
                if corr["from"] in result:
                    result = result.replace(corr["from"], corr["to"], 1)
                    changes.append({
                        "type": "applied_correction",
                        "from": corr["from"],
                        "to": corr["to"],
                    })
        return result, changes

    def _improve_dict(
        self, d: Dict[str, Any], context: Dict[str, Any]
    ) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        result = copy.deepcopy(d)
        changes: List[Dict[str, Any]] = []
        for key, value in result.items():
            if isinstance(value, str):
                improved, c = self._improve_text(value, context)
                result[key] = improved
                changes.extend([{**ch, "field": key} for ch in c])
        return result, changes


class StructureOptimisationStrategy:
    """Optimises structural elements of prompts."""

    def apply(self, content: Any, context: Dict[str, Any]) -> Tuple[Any, List[Dict[str, Any]]]:
        if isinstance(content, dict):
            return self._optimise_dict(content, context)
        return content, []

    def _optimise_dict(
        self, d: Dict[str, Any], context: Dict[str, Any]
    ) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        result = copy.deepcopy(d)
        changes: List[Dict[str, Any]] = []
        if "instructions" in result and isinstance(result["instructions"], list):
            instrs = result["instructions"]
            seen = set()
            deduped: List[str] = []
            for instr in instrs:
                key = instr.lower().strip()
                if key not in seen:
                    seen.add(key)
                    deduped.append(instr)
                else:
                    changes.append({
                        "type": "removed_duplicate_instruction",
                        "instruction": instr,
                    })
            result["instructions"] = deduped
        if "examples" in result and isinstance(result["examples"], list):
            examples = result["examples"]
            if len(examples) > 5:
                result["examples"] = examples[:5]
                changes.append({
                    "type": "trimmed_examples",
                    "from": len(examples),
                    "to": 5,
                })
        return result, changes


class FeedbackIncorporationStrategy:
    """Incorporates feedback corrections directly into content."""

    def apply(self, content: Any, context: Dict[str, Any]) -> Tuple[Any, List[Dict[str, Any]]]:
        if isinstance(content, str):
            return self._apply_corrections(content, context)
        if isinstance(content, dict):
            return self._apply_to_dict(content, context)
        return content, []

    def _apply_corrections(
        self, text: str, context: Dict[str, Any]
    ) -> Tuple[str, List[Dict[str, Any]]]:
        changes: List[Dict[str, Any]] = []
        result = text
        for corr in context.get("feedback_corrections", []):
            old = corr.get("text", "")
            if old and old in result:
                new = corr.get("replacement", old.upper())
                result = result.replace(old, new, 1)
                changes.append({
                    "type": "applied_feedback",
                    "correction": old,
                    "replacement": new,
                })
        return result, changes

    def _apply_to_dict(
        self, d: Dict[str, Any], context: Dict[str, Any]
    ) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        result = copy.deepcopy(d)
        all_changes: List[Dict[str, Any]] = []
        for key, value in result.items():
            if isinstance(value, str):
                improved, c = self._apply_corrections(value, context)
                result[key] = improved
                all_changes.extend([{**ch, "field": key} for ch in c])
        return result, all_changes


_STRATEGY_MAP: Dict[Strategy, Any] = {
    Strategy.WORD_REDUCTION: WordReductionStrategy(),
    Strategy.CLARITY_IMPROVEMENT: ClarityImprovementStrategy(),
    Strategy.STRUCTURE_OPTIMISATION: StructureOptimisationStrategy(),
    Strategy.FEEDBACK_INCORPORATION: FeedbackIncorporationStrategy(),
}


# ---------------------------------------------------------------------------
# PerformanceTracker (internal to optimizer)
# ---------------------------------------------------------------------------

class _PerformanceTracker:
    """Tracks optimisation performance per target."""

    def __init__(self) -> None:
        self._records: Dict[str, PerformanceRecord] = defaultdict(
            lambda: PerformanceRecord()
        )

    def record(
        self,
        target_id: str,
        score: float,
        *,
        strategy: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        rec = self._records[target_id]
        rec.target_id = target_id
        rec.strategy_used = strategy
        rec.add(score, metadata=metadata or {})

    def get(self, target_id: str) -> Optional[PerformanceRecord]:
        rec = self._records.get(target_id)
        if rec and rec.scores:
            return rec
        return None

    def all_records(self) -> Dict[str, PerformanceRecord]:
        return dict(self._records)

    def summary(self) -> Dict[str, Any]:
        return {
            tid: rec.to_dict()
            for tid, rec in self._records.items()
            if rec.scores
        }


# ---------------------------------------------------------------------------
# AutoOptimizer – the main façade
# ---------------------------------------------------------------------------

class AutoOptimizer:
    """
    Auto-optimisation engine.

    Applies improvement strategies, manages A/B tests, tracks performance,
    and handles rollback on regression.
    """

    def __init__(
        self,
        storage_path: Optional[str | Path] = None,
        regression_threshold: float = -0.1,
        on_optimisation: Optional[Callable[[OptimisationResult], None]] = None,
    ) -> None:
        self._results: List[OptimisationResult] = []
        self._ab_tests: Dict[str, ABTest] = {}
        self._performance = _PerformanceTracker()
        self._regression_threshold = regression_threshold
        self._on_optimisation = on_optimisation
        self._rollback_history: List[Dict[str, Any]] = []
        self._storage_path = Path(storage_path) if storage_path else None
        if self._storage_path:
            self._storage_path.parent.mkdir(parents=True, exist_ok=True)
            self._load()
        logger.info("AutoOptimizer initialised")

    # -- core optimisation --

    def optimise(
        self,
        target_id: str,
        content: Any,
        strategy: Strategy,
        *,
        context: Optional[Dict[str, Any]] = None,
        metrics_before: Optional[Dict[str, float]] = None,
    ) -> OptimisationResult:
        result = OptimisationResult(
            strategy=strategy,
            original_content=copy.deepcopy(content),
            target_id=target_id,
            metrics_before=metrics_before or {},
        )
        try:
            result.status = OptimisationStatus.RUNNING
            impl = _STRATEGY_MAP.get(strategy)
            if impl is None:
                raise ValueError(f"Unknown strategy: {strategy}")
            optimised, changes = impl.apply(content, context or {})
            result.optimised_content = optimised
            result.changes = changes
            result.status = OptimisationStatus.COMPLETED
            logger.info(
                "Optimised '%s' with %s (%d changes)",
                target_id, strategy.value, len(changes),
            )
        except Exception as exc:
            result.status = OptimisationStatus.FAILED
            result.error = str(exc)
            logger.exception("Optimisation failed for '%s'", target_id)

        self._results.append(result)
        if self._on_optimisation:
            try:
                self._on_optimisation(result)
            except Exception:
                logger.exception("on_optimisation callback error")
        return result

    def optimise_multi(
        self,
        target_id: str,
        content: Any,
        strategies: Optional[List[Strategy]] = None,
        **kwargs: Any,
    ) -> List[OptimisationResult]:
        if strategies is None:
            strategies = list(Strategy)
        results: List[OptimisationResult] = []
        current = copy.deepcopy(content)
        for strat in strategies:
            r = self.optimise(target_id, current, strat, **kwargs)
            results.append(r)
            if r.status == OptimisationStatus.COMPLETED and r.optimised_content is not None:
                current = r.optimised_content
        return results

    def best_optimisation(
        self, target_id: str
    ) -> Optional[OptimisationResult]:
        candidates = [
            r for r in self._results
            if r.target_id == target_id
            and r.status == OptimisationStatus.COMPLETED
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda r: r.improvement)

    # -- rollback --

    def rollback(
        self, target_id: str, result_id: Optional[str] = None
    ) -> Optional[Any]:
        candidates = [
            r for r in self._results
            if r.target_id == target_id
            and r.status == OptimisationStatus.COMPLETED
        ]
        if not candidates:
            return None
        if result_id:
            target = next((r for r in candidates if r.id == result_id), None)
        else:
            target = candidates[-1]
        if target is None:
            return None
        target.status = OptimisationStatus.ROLLED_BACK
        self._rollback_history.append({
            "target_id": target_id,
            "result_id": target.id,
            "strategy": target.strategy.value,
            "rolled_back_at": time.time(),
        })
        logger.info(
            "Rolled back optimisation %s for '%s'", target.id, target_id
        )
        return target.original_content

    # -- A/B testing --

    def create_ab_test(
        self,
        name: str,
        target_id: str,
        variants: List[Tuple[str, Any]],
        *,
        traffic_split: Optional[List[float]] = None,
    ) -> ABTest:
        n = len(variants)
        if traffic_split is None:
            traffic_split = [100.0 / n] * n
        ab_variants = [
            ABTestVariant(
                name=vname,
                content=content,
                traffic_pct=traffic_split[i],
            )
            for i, (vname, content) in enumerate(variants)
        ]
        test = ABTest(
            name=name,
            target_id=target_id,
            variants=ab_variants,
        )
        self._ab_tests[test.id] = test
        logger.info(
            "Created A/B test '%s' with %d variants", name, n
        )
        return test

    def start_ab_test(self, test_id: str) -> bool:
        test = self._ab_tests.get(test_id)
        if test is None or test.status != ABTestStatus.DRAFT:
            return False
        test.status = ABTestStatus.RUNNING
        test.started_at = time.time()
        logger.info("Started A/B test '%s'", test.name)
        return True

    def record_ab_impression(
        self,
        test_id: str,
        variant_id: str,
        score: float = 1.0,
        conversion: bool = False,
    ) -> bool:
        test = self._ab_tests.get(test_id)
        if test is None or test.status != ABTestStatus.RUNNING:
            return False
        for v in test.variants:
            if v.id == variant_id:
                v.impressions += 1
                v.total_score += score
                if conversion:
                    v.conversions += 1
                return True
        return False

    def stop_ab_test(self, test_id: str) -> Optional[ABTest]:
        test = self._ab_tests.get(test_id)
        if test is None or test.status != ABTestStatus.RUNNING:
            return None
        test.status = ABTestStatus.COMPLETED
        test.ended_at = time.time()
        if test.variants:
            best = max(test.variants, key=lambda v: v.average_score)
            test.winner_variant_id = best.id
        logger.info(
            "Stopped A/B test '%s', winner: %s",
            test.name, test.winner_variant_id,
        )
        return test

    def get_ab_test(self, test_id: str) -> Optional[ABTest]:
        return self._ab_tests.get(test_id)

    def list_ab_tests(
        self, *, status: Optional[ABTestStatus] = None
    ) -> List[ABTest]:
        tests = list(self._ab_tests.values())
        if status is not None:
            tests = [t for t in tests if t.status == status]
        return tests

    def winner_content(self, test_id: str) -> Optional[Any]:
        test = self._ab_tests.get(test_id)
        if test is None or test.winner_variant_id is None:
            return None
        for v in test.variants:
            if v.id == test.winner_variant_id:
                return v.content
        return None

    # -- performance tracking --

    def record_performance(
        self,
        target_id: str,
        score: float,
        *,
        strategy: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        self._performance.record(
            target_id, score, strategy=strategy, metadata=metadata
        )

    def performance_of(self, target_id: str) -> Optional[Dict[str, Any]]:
        rec = self._performance.get(target_id)
        if rec is None:
            return None
        return rec.to_dict()

    def performance_summary(self) -> Dict[str, Any]:
        return self._performance.summary()

    def check_regression(
        self, target_id: str, current_score: float
    ) -> bool:
        rec = self._performance.get(target_id)
        if rec is None or rec.latest_score is None:
            return False
        delta = current_score - rec.latest_score
        return delta < self._regression_threshold

    # -- stats --

    def stats(self) -> Dict[str, Any]:
        by_status: Dict[str, int] = defaultdict(int)
        for r in self._results:
            by_status[r.status.value] += 1
        by_strategy: Dict[str, int] = defaultdict(int)
        for r in self._results:
            by_strategy[r.strategy.value] += 1
        return {
            "total_optimisations": len(self._results),
            "by_status": dict(by_status),
            "by_strategy": dict(by_strategy),
            "total_ab_tests": len(self._ab_tests),
            "total_rollbacks": len(self._rollback_history),
        }

    # -- persistence --

    def _load(self) -> None:
        if self._storage_path is None or not self._storage_path.exists():
            return
        try:
            with open(self._storage_path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            for rd in raw.get("results", []):
                self._results.append(OptimisationResult.from_dict(rd))
            for td in raw.get("ab_tests", []):
                test = ABTest(
                    id=td["id"],
                    name=td.get("name", ""),
                    target_id=td.get("target_id", ""),
                    status=ABTestStatus(td.get("status", "draft")),
                    created_at=td.get("created_at", 0.0),
                )
                for vd in td.get("variants", []):
                    test.variants.append(
                        ABTestVariant(
                            id=vd["id"],
                            name=vd.get("name", ""),
                            content=vd.get("content"),
                            traffic_pct=vd.get("traffic_pct", 50),
                            impressions=vd.get("impressions", 0),
                            conversions=vd.get("conversions", 0),
                            total_score=vd.get("total_score", 0.0),
                        )
                    )
                self._ab_tests[test.id] = test
            self._rollback_history = raw.get("rollbacks", [])
            logger.info("Loaded optimizer state from %s", self._storage_path)
        except Exception:
            logger.exception("Failed to load optimizer state")

    def persist(self) -> None:
        if self._storage_path is None:
            return
        data = {
            "results": [r.to_dict() for r in self._results],
            "ab_tests": [t.to_dict() for t in self._ab_tests.values()],
            "rollbacks": self._rollback_history,
        }
        with open(self._storage_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
        logger.debug("Persisted optimizer state")
