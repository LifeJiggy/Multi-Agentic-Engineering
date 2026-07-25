"""Episodic memory — session history and experience storage.

Episodic memory stores complete interaction episodes: what happened, when it
happened, what the outcome was, and what can be recalled. Supports temporal
queries, importance-based retention, and episode clustering for efficient
retrieval of past experiences relevant to current tasks.
"""

from __future__ import annotations

import logging
import math
import time
from collections import defaultdict
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .base import (
    BaseMemory,
    MemoryConfig,
    MemoryEntry,
    MemoryEvictionStrategy,
    MemoryPriority,
    MemorySearchResult,
    MemoryType,
)

logger = logging.getLogger(__name__)


class EpisodeStatus(Enum):
    ACTIVE = "active"
    COMPLETED = "completed"
    FAILED = "failed"
    ARCHIVED = "archived"


class RetrievalMode(Enum):
    TEMPORAL = "temporal"
    IMPORTANCE = "importance"
    SIMILARITY = "similarity"
    RECENCY = "recency"
    FREQUENCY = "frequency"


@dataclass
class Episode:
    episode_id: str
    task_description: str
    status: EpisodeStatus
    started_at: datetime
    completed_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None
    steps: List[EpisodeStep] = field(default_factory=list)
    outcome: Optional[str] = None
    error: Optional[str] = None
    importance: float = 0.5
    tags: Set[str] = field(default_factory=set)
    metadata: Dict[str, Any] = field(default_factory=dict)
    context_snapshot: Dict[str, Any] = field(default_factory=dict)
    lessons_learned: List[str] = field(default_factory=list)
    related_episodes: List[str] = field(default_factory=list)
    embedding: Optional[List[float]] = None

    def add_step(self, step: EpisodeStep) -> None:
        self.steps.append(step)

    def complete(self, outcome: str, lessons: Optional[List[str]] = None) -> None:
        self.status = EpisodeStatus.COMPLETED
        self.completed_at = datetime.utcnow()
        if self.started_at:
            self.duration_seconds = (self.completed_at - self.started_at).total_seconds()
        self.outcome = outcome
        if lessons:
            self.lessons_learned.extend(lessons)

    def fail(self, error: str, lessons: Optional[List[str]] = None) -> None:
        self.status = EpisodeStatus.FAILED
        self.completed_at = datetime.utcnow()
        if self.started_at:
            self.duration_seconds = (self.completed_at - self.started_at).total_seconds()
        self.error = error
        if lessons:
            self.lessons_learned.extend(lessons)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "episode_id": self.episode_id,
            "task_description": self.task_description,
            "status": self.status.value,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "duration_seconds": self.duration_seconds,
            "steps": [s.to_dict() for s in self.steps],
            "outcome": self.outcome,
            "error": self.error,
            "importance": self.importance,
            "tags": list(self.tags),
            "metadata": self.metadata,
            "lessons_learned": self.lessons_learned,
            "related_episodes": self.related_episodes,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> Episode:
        steps = [EpisodeStep.from_dict(s) for s in data.get("steps", [])]
        return cls(
            episode_id=data["episode_id"],
            task_description=data["task_description"],
            status=EpisodeStatus(data["status"]),
            started_at=datetime.fromisoformat(data["started_at"]),
            completed_at=(
                datetime.fromisoformat(data["completed_at"])
                if data.get("completed_at")
                else None
            ),
            duration_seconds=data.get("duration_seconds"),
            steps=steps,
            outcome=data.get("outcome"),
            error=data.get("error"),
            importance=data.get("importance", 0.5),
            tags=set(data.get("tags", [])),
            metadata=data.get("metadata", {}),
            lessons_learned=data.get("lessons_learned", []),
            related_episodes=data.get("related_episodes", []),
        )


@dataclass
class EpisodeStep:
    step_id: int
    action: str
    input_data: Dict[str, Any]
    output_data: Dict[str, Any]
    timestamp: datetime
    duration_ms: Optional[float] = None
    success: bool = True
    error: Optional[str] = None
    tool_used: Optional[str] = None
    model_used: Optional[str] = None
    tokens_used: int = 0
    cost_usd: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_id": self.step_id,
            "action": self.action,
            "input_data": self.input_data,
            "output_data": self.output_data,
            "timestamp": self.timestamp.isoformat(),
            "duration_ms": self.duration_ms,
            "success": self.success,
            "error": self.error,
            "tool_used": self.tool_used,
            "model_used": self.model_used,
            "tokens_used": self.tokens_used,
            "cost_usd": self.cost_usd,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> EpisodeStep:
        return cls(
            step_id=data["step_id"],
            action=data["action"],
            input_data=data.get("input_data", {}),
            output_data=data.get("output_data", {}),
            timestamp=datetime.fromisoformat(data["timestamp"]),
            duration_ms=data.get("duration_ms"),
            success=data.get("success", True),
            error=data.get("error"),
            tool_used=data.get("tool_used"),
            model_used=data.get("model_used"),
            tokens_used=data.get("tokens_used", 0),
            cost_usd=data.get("cost_usd", 0.0),
        )


@dataclass
class EpisodeCluster:
    cluster_id: str
    theme: str
    episode_ids: List[str]
    centroid_embedding: Optional[List[float]] = None
    avg_importance: float = 0.0
    total_steps: int = 0
    created_at: datetime = field(default_factory=datetime.utcnow)


@dataclass
class EpisodicStats:
    total_episodes: int = 0
    active_episodes: int = 0
    completed_episodes: int = 0
    failed_episodes: int = 0
    avg_duration_seconds: float = 0.0
    avg_steps_per_episode: float = 0.0
    avg_importance: float = 0.0
    total_steps: int = 0
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    clusters_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_episodes": self.total_episodes,
            "active_episodes": self.active_episodes,
            "completed_episodes": self.completed_episodes,
            "failed_episodes": self.failed_episodes,
            "avg_duration_seconds": self.avg_duration_seconds,
            "avg_steps_per_episode": self.avg_steps_per_episode,
            "avg_importance": self.avg_importance,
            "total_steps": self.total_steps,
            "total_tokens": self.total_tokens,
            "total_cost_usd": self.total_cost_usd,
            "clusters_count": self.clusters_count,
        }


class EpisodicMemory(BaseMemory):
    def __init__(
        self,
        config: Optional[MemoryConfig] = None,
        max_episodes: int = 1000,
        auto_cluster: bool = True,
        cluster_threshold: float = 0.7,
    ):
        if config is None:
            config = MemoryConfig(
                memory_type=MemoryType.EPISODIC,
                max_entries=max_episodes,
                max_size_bytes=50 * 1024 * 1024,
                eviction_strategy=MemoryEvictionStrategy.COMPOSITE,
            )
        super().__init__(config)
        self._episodes: Dict[str, Episode] = {}
        self._clusters: Dict[str, EpisodeCluster] = {}
        self._episode_index: Dict[str, List[str]] = defaultdict(list)
        self._tag_index: Dict[str, Set[str]] = defaultdict(set)
        self._status_index: Dict[EpisodeStatus, Set[str]] = defaultdict(set)
        self._temporal_index: List[Tuple[datetime, str]] = []
        self._auto_cluster = auto_cluster
        self._cluster_threshold = cluster_threshold
        self._step_counter: Dict[str, int] = defaultdict(int)

    @property
    def stats(self) -> EpisodicStats:
        return self._compute_stats()

    def start_episode(
        self,
        episode_id: str,
        task_description: str,
        importance: float = 0.5,
        tags: Optional[Set[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        context_snapshot: Optional[Dict[str, Any]] = None,
    ) -> Episode:
        episode = Episode(
            episode_id=episode_id,
            task_description=task_description,
            status=EpisodeStatus.ACTIVE,
            started_at=datetime.utcnow(),
            importance=importance,
            tags=tags or set(),
            metadata=metadata or {},
            context_snapshot=context_snapshot or {},
        )
        self._episodes[episode_id] = episode
        self._status_index[EpisodeStatus.ACTIVE].add(episode_id)
        self._temporal_index.append((episode.started_at, episode_id))
        self._temporal_index.sort(key=lambda x: x[0])
        for tag in episode.tags:
            self._tag_index[tag].add(episode_id)
        self.store(
            key=f"episode:{episode_id}",
            value=episode.to_dict(),
            priority=MemoryPriority.HIGH if importance > 0.7 else MemoryPriority.NORMAL,
            tags=episode.tags,
            metadata={"type": "episode", "status": "active"},
        )
        logger.info("Started episode %s: %s", episode_id, task_description[:80])
        return episode

    def add_step(
        self,
        episode_id: str,
        action: str,
        input_data: Dict[str, Any],
        output_data: Dict[str, Any],
        success: bool = True,
        error: Optional[str] = None,
        tool_used: Optional[str] = None,
        model_used: Optional[str] = None,
        tokens_used: int = 0,
        cost_usd: float = 0.0,
        duration_ms: Optional[float] = None,
    ) -> EpisodeStep:
        episode = self._episodes.get(episode_id)
        if episode is None:
            raise ValueError(f"Episode not found: {episode_id}")
        if episode.status != EpisodeStatus.ACTIVE:
            raise ValueError(f"Episode {episode_id} is not active (status: {episode.status.value})")
        self._step_counter[episode_id] += 1
        step = EpisodeStep(
            step_id=self._step_counter[episode_id],
            action=action,
            input_data=input_data,
            output_data=output_data,
            timestamp=datetime.utcnow(),
            duration_ms=duration_ms,
            success=success,
            error=error,
            tool_used=tool_used,
            model_used=model_used,
            tokens_used=tokens_used,
            cost_usd=cost_usd,
        )
        episode.add_step(step)
        key = f"episode:{episode_id}:step:{step.step_id}"
        self.store(
            key=key,
            value=step.to_dict(),
            priority=MemoryPriority.NORMAL,
            tags=episode.tags,
            metadata={"type": "step", "episode_id": episode_id},
        )
        return step

    def complete_episode(
        self,
        episode_id: str,
        outcome: str,
        lessons: Optional[List[str]] = None,
    ) -> Episode:
        episode = self._episodes.get(episode_id)
        if episode is None:
            raise ValueError(f"Episode not found: {episode_id}")
        self._status_index[EpisodeStatus.ACTIVE].discard(episode_id)
        episode.complete(outcome, lessons)
        self._status_index[EpisodeStatus.COMPLETED].add(episode_id)
        self._update_episode_entry(episode)
        if self._auto_cluster and len(self._episodes) >= 10:
            self._try_cluster(episode)
        logger.info("Completed episode %s: %s", episode_id, outcome[:80])
        return episode

    def fail_episode(
        self,
        episode_id: str,
        error: str,
        lessons: Optional[List[str]] = None,
    ) -> Episode:
        episode = self._episodes.get(episode_id)
        if episode is None:
            raise ValueError(f"Episode not found: {episode_id}")
        self._status_index[EpisodeStatus.ACTIVE].discard(episode_id)
        episode.fail(error, lessons)
        self._status_index[EpisodeStatus.FAILED].add(episode_id)
        self._update_episode_entry(episode)
        logger.info("Failed episode %s: %s", episode_id, error[:80])
        return episode

    def get_episode(self, episode_id: str) -> Optional[Episode]:
        return self._episodes.get(episode_id)

    def get_episodes_by_status(self, status: EpisodeStatus) -> List[Episode]:
        ids = self._status_index.get(status, set())
        return [self._episodes[eid] for eid in ids if eid in self._episodes]

    def get_episodes_by_tag(self, tag: str) -> List[Episode]:
        ids = self._tag_index.get(tag, set())
        return [self._episodes[eid] for eid in ids if eid in self._episodes]

    def get_recent_episodes(self, limit: int = 10) -> List[Episode]:
        recent_ids = [eid for _, eid in self._temporal_index[-limit:]]
        return [self._episodes[eid] for eid in recent_ids if eid in self._episodes]

    def get_successful_episodes(self) -> List[Episode]:
        return self.get_episodes_by_status(EpisodeStatus.COMPLETED)

    def get_failed_episodes(self) -> List[Episode]:
        return self.get_episodes_by_status(EpisodeStatus.FAILED)

    def search(
        self,
        query: str,
        limit: int = 10,
        memory_type: Optional[MemoryType] = None,
        tags: Optional[Set[str]] = None,
        min_priority: Optional[MemoryPriority] = None,
        mode: RetrievalMode = RetrievalMode.SIMILARITY,
    ) -> List[MemorySearchResult]:
        results: List[MemorySearchResult] = []
        query_lower = query.lower()
        for episode_id, episode in self._episodes.items():
            if tags and not episode.tags.intersection(tags):
                continue
            score = 0.0
            if query_lower in episode.task_description.lower():
                score = 1.0
            elif any(word in episode.task_description.lower() for word in query_lower.split()):
                score = 0.6
            if episode.outcome and query_lower in episode.outcome.lower():
                score = max(score, 0.8)
            for lesson in episode.lessons_learned:
                if query_lower in lesson.lower():
                    score = max(score, 0.7)
            if mode == RetrievalMode.IMPORTANCE:
                score = score * 0.6 + episode.importance * 0.4
            elif mode == RetrievalMode.RECENCY:
                age_hours = (datetime.utcnow() - episode.started_at).total_seconds() / 3600
                recency = math.exp(-age_hours / 168)  # decay over 1 week
                score = score * 0.6 + recency * 0.4
            elif mode == RetrievalMode.FREQUENCY:
                related_count = len(episode.related_episodes)
                freq_score = min(related_count / 5.0, 1.0)
                score = score * 0.6 + freq_score * 0.4
            if score > 0:
                entry = MemoryEntry(
                    key=f"episode:{episode_id}",
                    value=episode.to_dict(),
                    memory_type=MemoryType.EPISODIC,
                    priority=MemoryPriority.HIGH if episode.importance > 0.7 else MemoryPriority.NORMAL,
                )
                results.append(MemorySearchResult(entry=entry, score=score))
        results.sort(key=lambda r: r.score, reverse=True)
        return results[:limit]

    def search_by_time_range(
        self,
        start: datetime,
        end: datetime,
        status: Optional[EpisodeStatus] = None,
    ) -> List[Episode]:
        results = []
        for ts, eid in self._temporal_index:
            if ts < start:
                continue
            if ts > end:
                break
            episode = self._episodes.get(eid)
            if episode and (status is None or episode.status == status):
                results.append(episode)
        return results

    def get_lessons_learned(
        self,
        tags: Optional[Set[str]] = None,
        min_importance: float = 0.0,
    ) -> List[Dict[str, Any]]:
        lessons = []
        for episode in self._episodes.values():
            if episode.status not in (EpisodeStatus.COMPLETED, EpisodeStatus.FAILED):
                continue
            if episode.importance < min_importance:
                continue
            if tags and not episode.tags.intersection(tags):
                continue
            for lesson in episode.lessons_learned:
                lessons.append({
                    "lesson": lesson,
                    "episode_id": episode.episode_id,
                    "task": episode.task_description,
                    "status": episode.status.value,
                    "importance": episode.importance,
                    "timestamp": episode.completed_at.isoformat() if episode.completed_at else None,
                })
        lessons.sort(key=lambda x: x["importance"], reverse=True)
        return lessons

    def get_cluster(self, cluster_id: str) -> Optional[EpisodeCluster]:
        return self._clusters.get(cluster_id)

    def list_clusters(self) -> List[EpisodeCluster]:
        return list(self._clusters.values())

    def archive_episode(self, episode_id: str) -> Optional[Episode]:
        episode = self._episodes.get(episode_id)
        if episode is None:
            return None
        for status in EpisodeStatus:
            self._status_index[status].discard(episode_id)
        episode.status = EpisodeStatus.ARCHIVED
        self._status_index[EpisodeStatus.ARCHIVED].add(episode_id)
        self._update_episode_entry(episode)
        return episode

    def delete_episode(self, episode_id: str) -> bool:
        episode = self._episodes.pop(episode_id, None)
        if episode is None:
            return False
        for status in EpisodeStatus:
            self._status_index[status].discard(episode_id)
        for tag in episode.tags:
            self._tag_index[tag].discard(episode_id)
        self._temporal_index = [(ts, eid) for ts, eid in self._temporal_index if eid != episode_id]
        self.delete(f"episode:{episode_id}")
        for step in episode.steps:
            self.delete(f"episode:{episode_id}:step:{step.step_id}")
        return True

    def _update_episode_entry(self, episode: Episode) -> None:
        key = f"episode:{episode.episode_id}"
        entry = self._entries.get(key)
        if entry:
            entry.value = episode.to_dict()
            entry.updated_at = datetime.utcnow()
            entry.version += 1

    def _try_cluster(self, new_episode: Episode) -> None:
        if not new_episode.steps:
            return
        similar_episodes = []
        for eid, ep in self._episodes.items():
            if eid == new_episode.episode_id:
                continue
            if ep.status == EpisodeStatus.ARCHIVED:
                continue
            sim = self._compute_similarity(new_episode, ep)
            if sim >= self._cluster_threshold:
                similar_episodes.append((eid, sim))
        if similar_episodes:
            existing_cluster = None
            for eid, _ in similar_episodes:
                for cluster in self._clusters.values():
                    if eid in cluster.episode_ids:
                        existing_cluster = cluster
                        break
                if existing_cluster:
                    break
            if existing_cluster:
                existing_cluster.episode_ids.append(new_episode.episode_id)
                n = len(existing_cluster.episode_ids)
                existing_cluster.avg_importance = (
                    (existing_cluster.avg_importance * (n - 1) + new_episode.importance) / n
                )
                existing_cluster.total_steps += len(new_episode.steps)
            else:
                cluster_id = f"cluster_{len(self._clusters) + 1}"
                episode_ids = [eid for eid, _ in similar_episodes] + [new_episode.episode_id]
                self._clusters[cluster_id] = EpisodeCluster(
                    cluster_id=cluster_id,
                    theme=new_episode.task_description[:100],
                    episode_ids=episode_ids,
                    avg_importance=new_episode.importance,
                    total_steps=sum(
                        len(self._episodes[eid].steps)
                        for eid in episode_ids
                        if eid in self._episodes
                    ),
                )

    def _compute_similarity(self, a: Episode, b: Episode) -> float:
        if a.embedding and b.embedding:
            return self._cosine_similarity(a.embedding, b.embedding)
        a_words = set(a.task_description.lower().split())
        b_words = set(b.task_description.lower().split())
        if not a_words or not b_words:
            return 0.0
        intersection = a_words.intersection(b_words)
        union = a_words.union(b_words)
        jaccard = len(intersection) / len(union) if union else 0.0
        tag_overlap = 0.0
        if a.tags and b.tags:
            tag_intersection = a.tags.intersection(b.tags)
            tag_union = a.tags.union(b.tags)
            tag_overlap = len(tag_intersection) / len(tag_union) if tag_union else 0.0
        return jaccard * 0.6 + tag_overlap * 0.4

    @staticmethod
    def _cosine_similarity(a: List[float], b: List[float]) -> float:
        if len(a) != len(b) or not a:
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(x * x for x in b))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)

    def _compute_stats(self) -> EpisodicStats:
        stats = EpisodicStats()
        stats.total_episodes = len(self._episodes)
        stats.active_episodes = len(self._status_index.get(EpisodeStatus.ACTIVE, set()))
        stats.completed_episodes = len(self._status_index.get(EpisodeStatus.COMPLETED, set()))
        stats.failed_episodes = len(self._status_index.get(EpisodeStatus.FAILED, set()))
        stats.clusters_count = len(self._clusters)
        durations = []
        step_counts = []
        importances = []
        total_steps = 0
        total_tokens = 0
        total_cost = 0.0
        for ep in self._episodes.values():
            if ep.duration_seconds is not None:
                durations.append(ep.duration_seconds)
            step_counts.append(len(ep.steps))
            importances.append(ep.importance)
            total_steps += len(ep.steps)
            for step in ep.steps:
                total_tokens += step.tokens_used
                total_cost += step.cost_usd
        stats.total_steps = total_steps
        stats.total_tokens = total_tokens
        stats.total_cost_usd = total_cost
        if durations:
            stats.avg_duration_seconds = sum(durations) / len(durations)
        if step_counts:
            stats.avg_steps_per_episode = sum(step_counts) / len(step_counts)
        if importances:
            stats.avg_importance = sum(importances) / len(importances)
        return stats

    def to_dict(self) -> Dict[str, Any]:
        base = super().to_dict()
        base["episodes"] = {eid: ep.to_dict() for eid, ep in self._episodes.items()}
        base["clusters"] = {
            cid: {
                "cluster_id": c.cluster_id,
                "theme": c.theme,
                "episode_ids": c.episode_ids,
                "avg_importance": c.avg_importance,
                "total_steps": c.total_steps,
            }
            for cid, c in self._clusters.items()
        }
        base["stats"] = self._compute_stats().to_dict()
        return base

    def __repr__(self) -> str:
        stats = self._compute_stats()
        return (
            f"EpisodicMemory("
            f"episodes={stats.total_episodes}, "
            f"active={stats.active_episodes}, "
            f"completed={stats.completed_episodes}, "
            f"clusters={stats.clusters_count})"
        )
