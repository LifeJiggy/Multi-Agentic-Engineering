"""
Skill Analytics — Track usage patterns, effectiveness, and execution metrics.

Provides SkillAnalytics for monitoring skill performance, match accuracy,
user satisfaction, and operational health across the skills ecosystem.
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
from typing import Any, Optional

logger = logging.getLogger(__name__)


class MetricType(Enum):
    """Types of metrics collected."""

    COUNTER = "counter"
    GAUGE = "gauge"
    HISTOGRAM = "histogram"
    TIMER = "timer"


class MatchOutcome(Enum):
    """Outcome of a skill match attempt."""

    EXACT = "exact"
    GLOB = "glob"
    REGEX = "regex"
    BM25 = "bm25"
    TAG = "tag"
    NO_MATCH = "no_match"


@dataclass
class MatchEvent:
    """Record of a single skill match attempt."""

    event_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    timestamp: float = field(default_factory=time.time)
    query: str = ""
    skill_id: Optional[str] = None
    outcome: MatchOutcome = MatchOutcome.NO_MATCH
    score: float = 0.0
    latency_ms: float = 0.0
    context: dict = field(default_factory=dict)


@dataclass
class ExecutionEvent:
    """Record of a single skill execution."""

    event_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    timestamp: float = field(default_factory=time.time)
    skill_id: str = ""
    success: bool = True
    duration_ms: float = 0.0
    error: Optional[str] = None
    output_length: int = 0
    context: dict = field(default_factory=dict)


@dataclass
class FeedbackEvent:
    """Record of user feedback on a skill."""

    event_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    timestamp: float = field(default_factory=time.time)
    skill_id: str = ""
    rating: float = 0.0  # 0.0 - 1.0
    comment: str = ""
    context: dict = field(default_factory=dict)


@dataclass
class SkillMetrics:
    """Aggregated metrics for a single skill."""

    skill_id: str = ""
    total_matches: int = 0
    successful_matches: int = 0
    total_executions: int = 0
    successful_executions: int = 0
    total_feedback: int = 0
    avg_rating: float = 0.0
    avg_match_latency_ms: float = 0.0
    avg_execution_duration_ms: float = 0.0
    match_accuracy: float = 0.0
    execution_success_rate: float = 0.0
    last_used: float = 0.0
    first_used: float = 0.0
    match_outcomes: dict = field(default_factory=lambda: defaultdict(int))

    @property
    def usage_score(self) -> float:
        """Composite usage score (0-1) based on frequency and recency."""
        if self.total_executions == 0:
            return 0.0
        frequency = min(self.total_executions / 100.0, 1.0)
        recency = 1.0 / (1.0 + (time.time() - self.last_used) / 86400.0)
        return (frequency * 0.6 + recency * 0.4)


@dataclass
class AnalyticsSnapshot:
    """Point-in-time snapshot of all analytics."""

    timestamp: float = field(default_factory=time.time)
    total_skills: int = 0
    total_matches: int = 0
    total_executions: int = 0
    total_feedback: int = 0
    avg_match_latency_ms: float = 0.0
    avg_execution_duration_ms: float = 0.0
    overall_match_accuracy: float = 0.0
    overall_success_rate: float = 0.0
    top_skills: list = field(default_factory=list)
    match_outcome_distribution: dict = field(default_factory=dict)


class SkillAnalytics:
    """Track usage patterns, effectiveness, and execution metrics for skills."""

    def __init__(self, storage_path: Optional[Path] = None) -> None:
        """Initialize analytics with optional persistent storage.

        Args:
            storage_path: Path to persist analytics data. None = memory only.
        """
        self._storage_path = storage_path
        self._match_events: list[MatchEvent] = []
        self._execution_events: list[ExecutionEvent] = []
        self._feedback_events: list[FeedbackEvent] = []
        self._skill_metrics: dict[str, SkillMetrics] = {}
        self._global_counters: dict[str, int] = defaultdict(int)
        self._global_timers: dict[str, list[float]] = defaultdict(list)
        self._max_events = 10000
        logger.info(
            "SkillAnalytics initialized (storage=%s)",
            storage_path or "memory",
        )

    def record_match(
        self,
        query: str,
        skill_id: Optional[str],
        outcome: MatchOutcome,
        score: float,
        latency_ms: float,
        context: Optional[dict] = None,
    ) -> MatchEvent:
        """Record a skill match attempt.

        Args:
            query: The user query that triggered matching.
            skill_id: Matched skill ID, or None if no match.
            outcome: How the match was determined.
            score: Match confidence score (0-1).
            latency_ms: Time taken for matching in milliseconds.
            context: Additional context about the match.

        Returns:
            The created MatchEvent.
        """
        event = MatchEvent(
            query=query,
            skill_id=skill_id,
            outcome=outcome,
            score=score,
            latency_ms=latency_ms,
            context=context or {},
        )
        self._match_events.append(event)
        self._trim_events(self._match_events)
        self._global_counters["total_matches"] += 1

        if skill_id:
            metrics = self._get_or_create_metrics(skill_id)
            metrics.total_matches += 1
            metrics.match_outcomes[outcome.value] += 1
            if score > 0.5:
                metrics.successful_matches += 1
            self._update_avg_latency(metrics, latency_ms)

        self._global_timers["match_latency"].append(latency_ms)
        self._trim_timers()

        logger.debug(
            "Match recorded: query=%s skill=%s outcome=%s score=%.3f",
            query[:50],
            skill_id,
            outcome.value,
            score,
        )
        return event

    def record_execution(
        self,
        skill_id: str,
        success: bool,
        duration_ms: float,
        error: Optional[str] = None,
        output_length: int = 0,
        context: Optional[dict] = None,
    ) -> ExecutionEvent:
        """Record a skill execution.

        Args:
            skill_id: The skill that was executed.
            success: Whether execution succeeded.
            duration_ms: Execution time in milliseconds.
            error: Error message if failed.
            output_length: Length of output produced.
            context: Additional context.

        Returns:
            The created ExecutionEvent.
        """
        event = ExecutionEvent(
            skill_id=skill_id,
            success=success,
            duration_ms=duration_ms,
            error=error,
            output_length=output_length,
            context=context or {},
        )
        self._execution_events.append(event)
        self._trim_events(self._execution_events)
        self._global_counters["total_executions"] += 1

        metrics = self._get_or_create_metrics(skill_id)
        metrics.total_executions += 1
        metrics.last_used = time.time()
        if metrics.first_used == 0:
            metrics.first_used = time.time()
        if success:
            metrics.successful_executions += 1
        self._update_avg_duration(metrics, duration_ms)

        self._global_timers["execution_duration"].append(duration_ms)
        self._trim_timers()

        logger.debug(
            "Execution recorded: skill=%s success=%s duration=%.1fms",
            skill_id,
            success,
            duration_ms,
        )
        return event

    def record_feedback(
        self,
        skill_id: str,
        rating: float,
        comment: str = "",
        context: Optional[dict] = None,
    ) -> FeedbackEvent:
        """Record user feedback on a skill.

        Args:
            skill_id: The skill that received feedback.
            rating: User rating (0.0 = worst, 1.0 = best).
            comment: Optional text feedback.
            context: Additional context.

        Returns:
            The created FeedbackEvent.
        """
        clamped_rating = max(0.0, min(1.0, rating))
        event = FeedbackEvent(
            skill_id=skill_id,
            rating=clamped_rating,
            comment=comment,
            context=context or {},
        )
        self._feedback_events.append(event)
        self._trim_events(self._feedback_events)
        self._global_counters["total_feedback"] += 1

        metrics = self._get_or_create_metrics(skill_id)
        metrics.total_feedback += 1
        n = metrics.total_feedback
        metrics.avg_rating = ((metrics.avg_rating * (n - 1)) + clamped_rating) / n

        logger.debug(
            "Feedback recorded: skill=%s rating=%.2f",
            skill_id,
            clamped_rating,
        )
        return event

    def get_skill_metrics(self, skill_id: str) -> Optional[SkillMetrics]:
        """Get aggregated metrics for a specific skill."""
        return self._skill_metrics.get(skill_id)

    def get_all_metrics(self) -> dict[str, SkillMetrics]:
        """Get metrics for all tracked skills."""
        return dict(self._skill_metrics)

    def get_top_skills(self, n: int = 10) -> list[SkillMetrics]:
        """Get top N skills by usage score."""
        all_metrics = list(self._skill_metrics.values())
        all_metrics.sort(key=lambda m: m.usage_score, reverse=True)
        return all_metrics[:n]

    def get_least_used_skills(self, n: int = 10) -> list[SkillMetrics]:
        """Get N least-used skills (candidates for removal)."""
        all_metrics = list(self._skill_metrics.values())
        all_metrics.sort(key=lambda m: m.usage_score)
        return all_metrics[:n]

    def get_match_accuracy(self, skill_id: Optional[str] = None) -> float:
        """Calculate match accuracy for a skill or overall.

        Args:
            skill_id: Specific skill, or None for overall accuracy.

        Returns:
            Accuracy as a float between 0.0 and 1.0.
        """
        if skill_id:
            metrics = self._skill_metrics.get(skill_id)
            if not metrics or metrics.total_matches == 0:
                return 0.0
            return metrics.successful_matches / metrics.total_matches

        total = self._global_counters.get("total_matches", 0)
        if total == 0:
            return 0.0
        successful = sum(
            m.successful_matches for m in self._skill_metrics.values()
        )
        return successful / total

    def get_execution_success_rate(self, skill_id: Optional[str] = None) -> float:
        """Calculate execution success rate.

        Args:
            skill_id: Specific skill, or None for overall rate.

        Returns:
            Success rate as a float between 0.0 and 1.0.
        """
        if skill_id:
            metrics = self._skill_metrics.get(skill_id)
            if not metrics or metrics.total_executions == 0:
                return 0.0
            return metrics.successful_executions / metrics.total_executions

        total = self._global_counters.get("total_executions", 0)
        if total == 0:
            return 0.0
        successful = sum(
            m.successful_executions for m in self._skill_metrics.values()
        )
        return successful / total

    def get_match_outcome_distribution(self) -> dict[str, int]:
        """Get distribution of match outcomes across all skills."""
        distribution: dict[str, int] = defaultdict(int)
        for metrics in self._skill_metrics.values():
            for outcome, count in metrics.match_outcomes.items():
                distribution[outcome] += count
        return dict(distribution)

    def get_average_latencies(self) -> dict[str, float]:
        """Get average latencies for matching and execution."""
        match_latencies = self._global_timers.get("match_latency", [])
        exec_latencies = self._global_timers.get("execution_duration", [])
        return {
            "avg_match_latency_ms": (
                sum(match_latencies) / len(match_latencies)
                if match_latencies
                else 0.0
            ),
            "avg_execution_duration_ms": (
                sum(exec_latencies) / len(exec_latencies)
                if exec_latencies
                else 0.0
            ),
        }

    def snapshot(self) -> AnalyticsSnapshot:
        """Create a point-in-time snapshot of all analytics."""
        latencies = self.get_average_latencies()
        top = self.get_top_skills(5)
        return AnalyticsSnapshot(
            total_skills=len(self._skill_metrics),
            total_matches=self._global_counters.get("total_matches", 0),
            total_executions=self._global_counters.get("total_executions", 0),
            total_feedback=self._global_counters.get("total_feedback", 0),
            avg_match_latency_ms=latencies["avg_match_latency_ms"],
            avg_execution_duration_ms=latencies["avg_execution_duration_ms"],
            overall_match_accuracy=self.get_match_accuracy(),
            overall_success_rate=self.get_execution_success_rate(),
            top_skills=[
                {"skill_id": m.skill_id, "usage_score": m.usage_score}
                for m in top
            ],
            match_outcome_distribution=self.get_match_outcome_distribution(),
        )

    def get_recent_events(
        self,
        event_type: str = "match",
        limit: int = 50,
    ) -> list[dict]:
        """Get recent events of a given type.

        Args:
            event_type: One of 'match', 'execution', 'feedback'.
            limit: Maximum events to return.

        Returns:
            List of event dictionaries, most recent first.
        """
        if event_type == "match":
            events = self._match_events
        elif event_type == "execution":
            events = self._execution_events
        elif event_type == "execution":
            events = self._execution_events
        elif event_type == "feedback":
            events = self._feedback_events
        else:
            return []

        recent = events[-limit:]
        recent.reverse()
        return [self._event_to_dict(e) for e in recent]

    def export_json(self) -> str:
        """Export all analytics data as JSON."""
        data = {
            "snapshot": self.snapshot().__dict__,
            "skill_metrics": {
                sid: {
                    "skill_id": m.skill_id,
                    "total_matches": m.total_matches,
                    "successful_matches": m.successful_matches,
                    "total_executions": m.total_executions,
                    "successful_executions": m.successful_executions,
                    "total_feedback": m.total_feedback,
                    "avg_rating": m.avg_rating,
                    "avg_match_latency_ms": m.avg_match_latency_ms,
                    "avg_execution_duration_ms": m.avg_execution_duration_ms,
                    "match_accuracy": m.match_accuracy,
                    "execution_success_rate": m.execution_success_rate,
                    "last_used": m.last_used,
                    "first_used": m.first_used,
                    "match_outcomes": dict(m.match_outcomes),
                    "usage_score": m.usage_score,
                }
                for sid, m in self._skill_metrics.items()
            },
            "global_counters": dict(self._global_counters),
        }
        return json.dumps(data, indent=2, default=str)

    def save(self) -> None:
        """Persist analytics data to storage path."""
        if not self._storage_path:
            return
        try:
            self._storage_path.parent.mkdir(parents=True, exist_ok=True)
            self._storage_path.write_text(self.export_json(), encoding="utf-8")
            logger.info("Analytics saved to %s", self._storage_path)
        except OSError as exc:
            logger.error("Failed to save analytics: %s", exc)

    def load(self) -> bool:
        """Load analytics data from storage path.

        Returns:
            True if loaded successfully, False otherwise.
        """
        if not self._storage_path or not self._storage_path.exists():
            return False
        try:
            raw = self._storage_path.read_text(encoding="utf-8")
            data = json.loads(raw)
            counters = data.get("global_counters", {})
            self._global_counters.update(counters)
            for sid, mdata in data.get("skill_metrics", {}).items():
                metrics = SkillMetrics(skill_id=sid)
                for key, val in mdata.items():
                    if key == "match_outcomes":
                        metrics.match_outcomes = defaultdict(int, val)
                    elif hasattr(metrics, key):
                        setattr(metrics, key, val)
                self._skill_metrics[sid] = metrics
            logger.info("Analytics loaded from %s", self._storage_path)
            return True
        except (json.JSONDecodeError, OSError) as exc:
            logger.error("Failed to load analytics: %s", exc)
            return False

    def reset(self) -> None:
        """Clear all analytics data."""
        self._match_events.clear()
        self._execution_events.clear()
        self._feedback_events.clear()
        self._skill_metrics.clear()
        self._global_counters.clear()
        self._global_timers.clear()
        logger.info("Analytics reset")

    def _get_or_create_metrics(self, skill_id: str) -> SkillMetrics:
        """Get or create metrics entry for a skill."""
        if skill_id not in self._skill_metrics:
            self._skill_metrics[skill_id] = SkillMetrics(skill_id=skill_id)
        return self._skill_metrics[skill_id]

    def _update_avg_latency(self, metrics: SkillMetrics, latency_ms: float) -> None:
        """Update running average match latency."""
        n = metrics.total_matches
        if n == 1:
            metrics.avg_match_latency_ms = latency_ms
        else:
            metrics.avg_match_latency_ms = (
                (metrics.avg_match_latency_ms * (n - 1) + latency_ms) / n
            )

    def _update_avg_duration(
        self, metrics: SkillMetrics, duration_ms: float
    ) -> None:
        """Update running average execution duration."""
        n = metrics.total_executions
        if n == 1:
            metrics.avg_execution_duration_ms = duration_ms
        else:
            metrics.avg_execution_duration_ms = (
                (metrics.avg_execution_duration_ms * (n - 1) + duration_ms) / n
            )

    def _trim_events(self, events: list) -> None:
        """Trim event list to max size."""
        if len(events) > self._max_events:
            excess = len(events) - self._max_events
            del events[:excess]

    def _trim_timers(self) -> None:
        """Trim timer lists to prevent unbounded growth."""
        for key in self._global_timers:
            if len(self._global_timers[key]) > self._max_events:
                self._global_timers[key] = self._global_timers[key][
                    -self._max_events:
                ]

    @staticmethod
    def _event_to_dict(event: Any) -> dict:
        """Convert an event dataclass to a dictionary."""
        result = {}
        for key, val in event.__dict__.items():
            if isinstance(val, Enum):
                result[key] = val.value
            elif isinstance(val, dict):
                result[key] = dict(val)
            else:
                result[key] = val
        return result
