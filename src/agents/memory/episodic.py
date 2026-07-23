"""Episodic memory implementation for the Multi-Agent Engineering System.

Provides medium-term memory for storing and retrieving past experiences,
episodes, and event sequences that agents can reference for learning
and pattern recognition.
"""

from __future__ import annotations

import json
import logging
import time
import threading
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Dict,
    Iterator,
    List,
    Optional,
    Set,
    Tuple,
    Union,
)

logger = logging.getLogger(__name__)


class EpisodeType(Enum):
    """Types of episodes that can be stored."""

    TASK_EXECUTION = auto()
    DECISION = auto()
    ERROR = auto()
    SUCCESS = auto()
    LEARNING = auto()
    INTERACTION = auto()
    OBSERVATION = auto()
    CUSTOM = auto()


class Importance(Enum):
    """Importance levels for episodes."""

    TRIVIAL = 1
    LOW = 2
    NORMAL = 3
    HIGH = 4
    CRITICAL = 5


@dataclass
class EpisodeEvent:
    """A single event within an episode."""

    event_id: str
    event_type: str
    description: str
    timestamp: float = field(default_factory=time.time)
    data: Dict[str, Any] = field(default_factory=dict)
    outcome: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "description": self.description[:200],
            "timestamp": self.timestamp,
        }


@dataclass
class Episode:
    """A complete episode of agent experience."""

    episode_id: str
    episode_type: EpisodeType
    title: str
    description: str = ""
    importance: Importance = Importance.NORMAL
    events: List[EpisodeEvent] = field(default_factory=list)
    start_time: float = field(default_factory=time.time)
    end_time: Optional[float] = None
    outcome: str = ""
    success: Optional[bool] = None
    tags: Set[str] = field(default_factory=set)
    context: Dict[str, Any] = field(default_factory=dict)
    embedding: Optional[List[float]] = None
    access_count: int = 0
    last_accessed: float = field(default_factory=time.time)

    @property
    def duration(self) -> Optional[float]:
        if self.end_time is None:
            return None
        return self.end_time - self.start_time

    @property
    def event_count(self) -> int:
        return len(self.events)

    @property
    def age_hours(self) -> float:
        return (time.time() - self.start_time) / 3600

    def add_event(
        self,
        event_type: str,
        description: str,
        data: Optional[Dict[str, Any]] = None,
        outcome: str = "",
    ) -> EpisodeEvent:
        event = EpisodeEvent(
            event_id=str(uuid.uuid4())[:8],
            event_type=event_type,
            description=description,
            data=data or {},
            outcome=outcome,
        )
        self.events.append(event)
        return event

    def complete(self, outcome: str = "", success: bool = True) -> None:
        self.end_time = time.time()
        self.outcome = outcome
        self.success = success

    def access(self) -> None:
        self.access_count += 1
        self.last_accessed = time.time()

    def similarity(self, other: Episode) -> float:
        common_tags = self.tags & other.tags
        tag_sim = len(common_tags) / max(1, len(self.tags | other.tags))
        type_sim = 1.0 if self.episode_type == other.episode_type else 0.3
        outcome_sim = 1.0 if self.success == other.success else 0.5
        return tag_sim * 0.4 + type_sim * 0.3 + outcome_sim * 0.3

    def to_dict(self) -> Dict[str, Any]:
        return {
            "episode_id": self.episode_id,
            "type": self.episode_type.name,
            "title": self.title[:100],
            "importance": self.importance.name,
            "events": len(self.events),
            "success": self.success,
            "duration": self.duration,
            "age_hours": round(self.age_hours, 2),
            "tags": list(self.tags),
        }


@dataclass
class EpisodeQuery:
    """Query parameters for searching episodes."""

    query_text: str = ""
    episode_type: Optional[EpisodeType] = None
    importance_min: Importance = Importance.LOW
    tags: Optional[Set[str]] = None
    success_only: Optional[bool] = None
    time_range: Optional[Tuple[float, float]] = None
    max_results: int = 10
    min_similarity: float = 0.3


@dataclass
class EpisodeSummary:
    """Summary statistics for episodic memory."""

    total_episodes: int = 0
    episodes_by_type: Dict[str, int] = field(default_factory=dict)
    episodes_by_importance: Dict[str, int] = field(default_factory=dict)
    success_rate: float = 0.0
    avg_events_per_episode: float = 0.0
    total_events: int = 0
    oldest_episode_age_hours: float = 0.0
    newest_episode_age_hours: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_episodes": self.total_episodes,
            "total_events": self.total_events,
            "success_rate": round(self.success_rate, 3),
            "episodes_by_type": self.episodes_by_type,
        }


class SimilarityEngine:
    """Computes similarity between episodes."""

    def __init__(self, llm_fn: Optional[Callable[[str], str]] = None) -> None:
        self._llm_fn = llm_fn

    def compute_similarity(self, ep1: Episode, ep2: Episode) -> float:
        base_sim = ep1.similarity(ep2)
        if self._llm_fn:
            llm_sim = self._llm_similarity(ep1, ep2)
            return (base_sim + llm_sim) / 2.0
        return base_sim

    def find_similar(
        self,
        target: Episode,
        candidates: List[Episode],
        threshold: float = 0.3,
        max_results: int = 5,
    ) -> List[Tuple[Episode, float]]:
        scored = []
        for candidate in candidates:
            if candidate.episode_id == target.episode_id:
                continue
            sim = self.compute_similarity(target, candidate)
            if sim >= threshold:
                scored.append((candidate, sim))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:max_results]

    def _llm_similarity(self, ep1: Episode, ep2: Episode) -> float:
        prompt = (
            f"Rate the similarity between these two episodes (0.0 to 1.0).\n\n"
            f"Episode 1: {ep1.title} - {ep1.description[:200]}\n"
            f"Episode 2: {ep2.title} - {ep2.description[:200]}\n\n"
            'Respond with JSON: {"similarity": <float>}'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            return float(parsed.get("similarity", 0.5))
        except Exception:
            return ep1.similarity(ep2)


class Consolidator:
    """Consolidates and summarizes episodic memories."""

    def __init__(self, llm_fn: Optional[Callable[[str], str]] = None) -> None:
        self._llm_fn = llm_fn

    def consolidate(
        self,
        episodes: List[Episode],
        max_summary_length: int = 500,
    ) -> str:
        if not episodes:
            return "No episodes to consolidate."

        if self._llm_fn:
            return self._llm_consolidate(episodes, max_summary_length)
        return self._heuristic_consolidate(episodes)

    def _heuristic_consolidate(self, episodes: List[Episode]) -> str:
        type_counts: Dict[str, int] = defaultdict(int)
        for ep in episodes:
            type_counts[ep.episode_type.name] += 1

        success_count = sum(1 for ep in episodes if ep.success is True)
        total = len(episodes)

        lines = [
            f"Consolidated summary of {total} episodes:",
            f"Types: {dict(type_counts)}",
            f"Success rate: {success_count}/{total} ({success_count/max(1,total)*100:.0f}%)",
            "",
            "Key patterns:",
        ]

        high_importance = [ep for ep in episodes if ep.importance.value >= Importance.HIGH.value]
        if high_importance:
            lines.append(f"  {len(high_importance)} high/critical importance episodes")
            for ep in high_importance[:3]:
                lines.append(f"    - {ep.title}")

        failed = [ep for ep in episodes if ep.success is False]
        if failed:
            lines.append(f"  {len(failed)} failed episodes")
            for ep in failed[:3]:
                lines.append(f"    - {ep.title}")

        return "\n".join(lines)

    def _llm_consolidate(self, episodes: List[Episode], max_len: int) -> str:
        episodes_text = "\n".join(
            f"- [{ep.episode_type.name}] {ep.title} (success={ep.success}, importance={ep.importance.name})"
            for ep in episodes[:20]
        )
        prompt = (
            f"Consolidate these {len(episodes)} episodes into a concise summary.\n\n"
            f"Episodes:\n{episodes_text}\n\n"
            f"Provide a summary of key patterns, lessons, and insights "
            f"(max {max_len} characters)."
        )
        try:
            return self._llm_fn(prompt)
        except Exception as exc:
            logger.warning("LLM consolidation failed: %s", exc)
            return self._heuristic_consolidate(episodes)


class EpisodicMemory:
    """Medium-term episodic memory for storing and retrieving experiences.

    Stores episodes with metadata, supports similarity search, importance-based
    retrieval, and periodic consolidation.
    """

    def __init__(
        self,
        max_episodes: int = 500,
        agent_id: str = "",
        llm_fn: Optional[Callable[[str], str]] = None,
        consolidation_interval: int = 50,
    ) -> None:
        self._agent_id = agent_id
        self._episodes: Dict[str, Episode] = {}
        self._max_episodes = max_episodes
        self._consolidation_interval = consolidation_interval
        self._store_count = 0
        self._lock = threading.RLock()

        self._similarity_engine = SimilarityEngine(llm_fn=llm_fn)
        self._consolidator = Consolidator(llm_fn=llm_fn)
        self._consolidated_summaries: List[str] = []
        self._current_episode: Optional[Episode] = None

    @property
    def episode_count(self) -> int:
        return len(self._episodes)

    @property
    def current_episode(self) -> Optional[Episode]:
        return self._current_episode

    def begin_episode(
        self,
        episode_type: EpisodeType,
        title: str,
        description: str = "",
        importance: Importance = Importance.NORMAL,
        tags: Optional[Set[str]] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> Episode:
        with self._lock:
            if self._current_episode and self._current_episode.end_time is None:
                self._current_episode.complete(outcome="interrupted", success=None)

            episode = Episode(
                episode_id=str(uuid.uuid4())[:10],
                episode_type=episode_type,
                title=title,
                description=description,
                importance=importance,
                tags=tags or set(),
                context=context or {},
            )
            self._current_episode = episode
            return episode

    def end_episode(
        self,
        outcome: str = "",
        success: bool = True,
    ) -> Optional[Episode]:
        with self._lock:
            if self._current_episode is None:
                return None
            self._current_episode.complete(outcome=outcome, success=success)
            self._store_episode(self._current_episode)
            episode = self._current_episode
            self._current_episode = None
            return episode

    def store_episode(self, episode: Episode) -> None:
        with self._lock:
            self._store_episode(episode)

    def _store_episode(self, episode: Episode) -> None:
        if len(self._episodes) >= self._max_episodes:
            self._evict()

        self._episodes[episode.episode_id] = episode
        self._store_count += 1

        if self._store_count % self._consolidation_interval == 0:
            self._auto_consolidate()

    def _evict(self) -> None:
        sorted_eps = sorted(
            self._episodes.values(),
            key=lambda e: (e.importance.value, -e.age_hours),
        )
        to_remove = max(1, len(sorted_eps) // 10)
        for ep in sorted_eps[:to_remove]:
            del self._episodes[ep.episode_id]

    def _auto_consolidate(self) -> None:
        recent = sorted(
            self._episodes.values(),
            key=lambda e: e.start_time,
            reverse=True,
        )[:50]
        summary = self._consolidator.consolidate(recent)
        self._consolidated_summaries.append(summary)
        logger.info("Auto-consolidated %d episodes", len(recent))

    def retrieve(self, episode_id: str) -> Optional[Episode]:
        with self._lock:
            episode = self._episodes.get(episode_id)
            if episode:
                episode.access()
            return episode

    def search(self, query: EpisodeQuery) -> List[Episode]:
        with self._lock:
            candidates = list(self._episodes.values())

        if query.episode_type is not None:
            candidates = [e for e in candidates if e.episode_type == query.episode_type]

        if query.importance_min is not None:
            candidates = [
                e for e in candidates
                if e.importance.value >= query.importance_min.value
            ]

        if query.tags:
            candidates = [e for e in candidates if query.tags & e.tags]

        if query.success_only is not None:
            candidates = [e for e in candidates if e.success == query.success_only]

        if query.time_range:
            start, end = query.time_range
            candidates = [e for e in candidates if start <= e.start_time <= end]

        if query.query_text:
            query_ep = Episode(
                episode_id="query",
                episode_type=EpisodeType.CUSTOM,
                title=query.query_text,
                description=query.query_text,
            )
            scored = self._similarity_engine.find_similar(
                query_ep, candidates, threshold=query.min_similarity
            )
            candidates = [ep for ep, _ in scored]

        candidates.sort(key=lambda e: (e.importance.value, -e.age_hours))
        return candidates[:query.max_results]

    def find_similar(
        self,
        episode: Episode,
        threshold: float = 0.3,
        max_results: int = 5,
    ) -> List[Tuple[Episode, float]]:
        with self._lock:
            candidates = list(self._episodes.values())
        return self._similarity_engine.find_similar(episode, candidates, threshold, max_results)

    def get_by_type(self, episode_type: EpisodeType) -> List[Episode]:
        with self._lock:
            return [e for e in self._episodes.values() if e.episode_type == episode_type]

    def get_successful(self) -> List[Episode]:
        with self._lock:
            return [e for e in self._episodes.values() if e.success is True]

    def get_failed(self) -> List[Episode]:
        with self._lock:
            return [e for e in self._episodes.values() if e.success is False]

    def get_recent(self, n: int = 10) -> List[Episode]:
        with self._lock:
            sorted_eps = sorted(
                self._episodes.values(), key=lambda e: e.start_time, reverse=True
            )
        return sorted_eps[:n]

    def get_important(self, min_importance: Importance = Importance.HIGH) -> List[Episode]:
        with self._lock:
            return [
                e for e in self._episodes.values()
                if e.importance.value >= min_importance.value
            ]

    def consolidate(self, episodes: Optional[List[Episode]] = None) -> str:
        if episodes is None:
            episodes = list(self._episodes.values())
        summary = self._consolidator.consolidate(episodes)
        self._consolidated_summaries.append(summary)
        return summary

    def summary_stats(self) -> EpisodeSummary:
        with self._lock:
            stats = EpisodeSummary()
            stats.total_episodes = len(self._episodes)
            stats.total_events = sum(e.event_count for e in self._episodes.values())

            type_counts: Dict[str, int] = defaultdict(int)
            importance_counts: Dict[str, int] = defaultdict(int)
            success_count = 0
            total_with_outcome = 0

            for ep in self._episodes.values():
                type_counts[ep.episode_type.name] += 1
                importance_counts[ep.importance.name] += 1
                if ep.success is not None:
                    total_with_outcome += 1
                    if ep.success:
                        success_count += 1

            stats.episodes_by_type = dict(type_counts)
            stats.episodes_by_importance = dict(importance_counts)
            stats.success_rate = success_count / max(1, total_with_outcome)

            if self._episodes:
                ages = [e.age_hours for e in self._episodes.values()]
                stats.oldest_episode_age_hours = max(ages)
                stats.newest_episode_age_hours = min(ages)
                stats.avg_events_per_episode = stats.total_events / len(self._episodes)

            return stats

    def clear(self) -> None:
        with self._lock:
            self._episodes.clear()
            self._current_episode = None
            self._store_count = 0

    def __len__(self) -> int:
        return len(self._episodes)

    def __contains__(self, episode_id: str) -> bool:
        return episode_id in self._episodes

    def __iter__(self) -> Iterator[Episode]:
        return iter(self._episodes.values())

    def get_all_episode_ids(self) -> List[str]:
        """Return all episode IDs."""
        with self._lock:
            return list(self._episodes.keys())

    def get_episode(self, episode_id: str) -> Optional[Episode]:
        """Get a specific episode by ID, updating access count."""
        with self._lock:
            episode = self._episodes.get(episode_id)
            if episode:
                episode.access()
            return episode

    def get_by_tag(self, tag: str) -> List[Episode]:
        """Get all episodes with a specific tag."""
        with self._lock:
            return [e for e in self._episodes.values() if tag in e.tags]

    def get_by_importance(self, min_importance: Importance = Importance.NORMAL) -> List[Episode]:
        """Get episodes at or above a minimum importance level."""
        with self._lock:
            return [
                e for e in self._episodes.values()
                if e.importance.value >= min_importance.value
            ]

    def get_by_time_range(self, start: float, end: float) -> List[Episode]:
        """Get episodes within a time range (unix timestamps)."""
        with self._lock:
            return [
                e for e in self._episodes.values()
                if start <= e.start_time <= end
            ]

    def get_longest_episodes(self, n: int = 10) -> List[Episode]:
        """Get the n longest episodes by duration."""
        with self._lock:
            completed = [e for e in self._episodes.values() if e.duration is not None]
            completed.sort(key=lambda e: e.duration, reverse=True)
        return completed[:n]

    def get_most_eventful(self, n: int = 10) -> List[Episode]:
        """Get episodes with the most events."""
        with self._lock:
            sorted_eps = sorted(
                self._episodes.values(),
                key=lambda e: e.event_count,
                reverse=True,
            )
        return sorted_eps[:n]

    def update_episode(
        self,
        episode_id: str,
        title: Optional[str] = None,
        description: Optional[str] = None,
        importance: Optional[Importance] = None,
        tags: Optional[Set[str]] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Update metadata of an existing episode."""
        with self._lock:
            episode = self._episodes.get(episode_id)
            if episode is None:
                return False
            if title is not None:
                episode.title = title
            if description is not None:
                episode.description = description
            if importance is not None:
                episode.importance = importance
            if tags is not None:
                episode.tags.update(tags)
            if context is not None:
                episode.context.update(context)
            return True

    def remove_episode(self, episode_id: str) -> bool:
        """Remove an episode by ID."""
        with self._lock:
            if episode_id in self._episodes:
                del self._episodes[episode_id]
                return True
            return False

    def add_event_to_current(
        self,
        event_type: str,
        description: str,
        data: Optional[Dict[str, Any]] = None,
        outcome: str = "",
    ) -> Optional[EpisodeEvent]:
        """Add an event to the currently active episode."""
        with self._lock:
            if self._current_episode is None:
                return None
            return self._current_episode.add_event(event_type, description, data, outcome)

    def get_current_events(self) -> List[EpisodeEvent]:
        """Get events from the current active episode."""
        with self._lock:
            if self._current_episode is None:
                return []
            return list(self._current_episode.events)

    def export_episodes(self) -> List[Dict[str, Any]]:
        """Export all episodes as a list of dictionaries."""
        with self._lock:
            return [ep.to_dict() for ep in self._episodes.values()]

    def get_consolidated_summaries(self) -> List[str]:
        """Get all consolidated summaries."""
        return list(self._consolidated_summaries)

    def clear_consolidated_summaries(self) -> int:
        """Clear consolidated summaries. Returns count cleared."""
        count = len(self._consolidated_summaries)
        self._consolidated_summaries.clear()
        return count

    def find_patterns(self) -> Dict[str, Any]:
        """Analyze episodes to find common patterns."""
        with self._lock:
            episodes = list(self._episodes.values())

        if not episodes:
            return {"patterns": [], "total_analyzed": 0}

        type_success: Dict[str, List[bool]] = defaultdict(list)
        tag_success: Dict[str, List[bool]] = defaultdict(list)
        for ep in episodes:
            if ep.success is not None:
                type_success[ep.episode_type.name].append(ep.success)
                for tag in ep.tags:
                    tag_success[tag].append(ep.success)

        patterns = []
        for etype, results in type_success.items():
            if len(results) >= 3:
                success_rate = sum(results) / len(results)
                patterns.append({
                    "type": etype,
                    "count": len(results),
                    "success_rate": round(success_rate, 3),
                })

        for tag, results in tag_success.items():
            if len(results) >= 3:
                success_rate = sum(results) / len(results)
                patterns.append({
                    "tag": tag,
                    "count": len(results),
                    "success_rate": round(success_rate, 3),
                })

        return {"patterns": patterns, "total_analyzed": len(episodes)}

    def get_failure_analysis(self) -> Dict[str, Any]:
        """Analyze failed episodes for common factors."""
        with self._lock:
            failed = [e for e in self._episodes.values() if e.success is False]

        if not failed:
            return {"failed_count": 0, "common_factors": []}

        type_counts: Dict[str, int] = defaultdict(int)
        tag_counts: Dict[str, int] = defaultdict(int)
        for ep in failed:
            type_counts[ep.episode_type.name] += 1
            for tag in ep.tags:
                tag_counts[tag] += 1

        common_factors = []
        for etype, count in sorted(type_counts.items(), key=lambda x: x[1], reverse=True):
            common_factors.append({"factor": f"type:{etype}", "count": count})
        for tag, count in sorted(tag_counts.items(), key=lambda x: x[1], reverse=True):
            common_factors.append({"factor": f"tag:{tag}", "count": count})

        return {
            "failed_count": len(failed),
            "common_factors": common_factors[:10],
        }

    def __repr__(self) -> str:
        return (
            f"EpisodicMemory(agent={self._agent_id!r}, "
            f"episodes={len(self._episodes)}/{self._max_episodes})"
        )
