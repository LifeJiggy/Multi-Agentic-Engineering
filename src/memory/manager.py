"""Memory manager — orchestrates all memory tiers.

The MemoryManager coordinates working, episodic, semantic, and procedural
memory into a unified interface. Handles memory consolidation, cross-tier
search, lifecycle management, and provides the primary API for agents to
interact with memory.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .base import (
    BaseMemory,
    MemoryConfig,
    MemoryEntry,
    MemoryObserver,
    MemoryPriority,
    MemorySearchResult,
    MemoryType,
)
from .working import WorkingMemory, WorkingMemoryConfig
from .episodic import EpisodicMemory, Episode, EpisodeStatus, EpisodeStep, RetrievalMode
from .semantic import SemanticMemory, SearchMode
from .procedural import (
    ProceduralMemory,
    Procedure,
    ProcedureStep,
    ProcedureStatus,
    StepType,
)

logger = logging.getLogger(__name__)


class ConsolidationStrategy(Enum):
    PERIODIC = "periodic"
    ON_DEMAND = "on_demand"
    THRESHOLD = "threshold"
    HYBRID = "hybrid"


class MemoryTier(Enum):
    WORKING = "working"
    EPISODIC = "episodic"
    SEMANTIC = "semantic"
    PROCEDURAL = "procedural"


@dataclass
class MemoryManagerConfig:
    consolidation_strategy: ConsolidationStrategy = ConsolidationStrategy.HYBRID
    consolidation_interval_seconds: float = 300.0
    consolidation_threshold: float = 0.8
    enable_auto_promote: bool = True
    promotion_threshold: int = 3
    enable_cross_tier_search: bool = True
    max_search_results: int = 50
    enable_memory_compression: bool = True
    compression_threshold_entries: int = 10000
    enable_memory_persistence: bool = True
    persistence_path: str = "./data/memory"
    enable_metrics: bool = True


@dataclass
class MemoryMetrics:
    total_stores: int = 0
    total_retrieves: int = 0
    total_searches: int = 0
    total_consolidations: int = 0
    total_promotions: int = 0
    avg_retrieve_latency_ms: float = 0.0
    avg_search_latency_ms: float = 0.0
    tier_hit_rates: Dict[str, float] = field(default_factory=dict)
    last_consolidation: Optional[datetime] = None
    memory_size_bytes: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_stores": self.total_stores,
            "total_retrieves": self.total_retrieves,
            "total_searches": self.total_searches,
            "total_consolidations": self.total_consolidations,
            "total_promotions": self.total_promotions,
            "avg_retrieve_latency_ms": self.avg_retrieve_latency_ms,
            "avg_search_latency_ms": self.avg_search_latency_ms,
            "tier_hit_rates": self.tier_hit_rates,
            "last_consolidation": (
                self.last_consolidation.isoformat()
                if self.last_consolidation
                else None
            ),
            "memory_size_bytes": self.memory_size_bytes,
        }


class MemoryManager:
    def __init__(
        self,
        config: Optional[MemoryManagerConfig] = None,
        working_config: Optional[WorkingMemoryConfig] = None,
        token_counter: Optional[Callable[[str], int]] = None,
        embedding_fn: Optional[Callable[[str], List[float]]] = None,
    ):
        self._config = config or MemoryManagerConfig()
        self._working = WorkingMemory(working_config=working_config, token_counter=token_counter)
        self._episodic = EpisodicMemory()
        self._semantic = SemanticMemory(embedding_fn=embedding_fn)
        self._procedural = ProceduralMemory()
        self._memories: Dict[MemoryType, BaseMemory] = {
            MemoryType.WORKING: self._working,
            MemoryType.EPISODIC: self._episodic,
            MemoryType.SEMANTIC: self._semantic,
            MemoryType.PROCEDURAL: self._procedural,
        }
        self._metrics = MemoryMetrics()
        self._consolidation_timer: Optional[threading.Timer] = None
        self._lock = threading.RLock()
        self._active_episode_id: Optional[str] = None
        self._promotion_counts: Dict[str, int] = {}
        self._callbacks: List[Callable[[str, Dict[str, Any]], None]] = []
        self._running = False

    @property
    def working(self) -> WorkingMemory:
        return self._working

    @property
    def episodic(self) -> EpisodicMemory:
        return self._episodic

    @property
    def semantic(self) -> SemanticMemory:
        return self._semantic

    @property
    def procedural(self) -> ProceduralMemory:
        return self._procedural

    @property
    def metrics(self) -> MemoryMetrics:
        return self._compute_metrics()

    def start(self) -> None:
        self._running = True
        if self._config.consolidation_strategy in (
            ConsolidationStrategy.PERIODIC,
            ConsolidationStrategy.HYBRID,
        ):
            self._start_consolidation_timer()
        logger.info("Memory manager started")

    def stop(self) -> None:
        self._running = False
        if self._consolidation_timer:
            self._consolidation_timer.cancel()
        logger.info("Memory manager stopped")

    def store(
        self,
        key: str,
        value: Any,
        tier: MemoryTier = MemoryTier.WORKING,
        priority: MemoryPriority = MemoryPriority.NORMAL,
        ttl_seconds: Optional[float] = None,
        tags: Optional[Set[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        source: str = "",
    ) -> MemoryEntry:
        memory = self._memories[tier.value if hasattr(tier, 'value') else tier]
        entry = memory.store(
            key=key,
            value=value,
            priority=priority,
            ttl_seconds=ttl_seconds,
            tags=tags,
            metadata=metadata,
            source=source,
        )
        self._metrics.total_stores += 1
        self._notify("store", {"key": key, "tier": tier.value if hasattr(tier, 'value') else str(tier)})
        return entry

    def retrieve(self, key: str, tier: Optional[MemoryTier] = None) -> Optional[Any]:
        start = time.time()
        if tier:
            memory = self._memories[tier.value if hasattr(tier, 'value') else tier]
            result = memory.retrieve(key)
            self._track_latency("retrieve", (time.time() - start) * 1000)
            self._metrics.total_retrieves += 1
            return result
        for memory in self._memories.values():
            result = memory.retrieve(key)
            if result is not None:
                self._track_latency("retrieve", (time.time() - start) * 1000)
                self._metrics.total_retrieves += 1
                return result
        self._track_latency("retrieve", (time.time() - start) * 1000)
        self._metrics.total_retrieves += 1
        return None

    def search(
        self,
        query: str,
        tiers: Optional[List[MemoryTier]] = None,
        limit: int = 10,
        tags: Optional[Set[str]] = None,
        min_priority: Optional[MemoryPriority] = None,
    ) -> List[MemorySearchResult]:
        start = time.time()
        all_results: List[MemorySearchResult] = []
        search_tiers = tiers or list(MemoryTier)
        for tier in search_tiers:
            memory = self._memories.get(tier if isinstance(tier, str) else tier.value if hasattr(tier, 'value') else tier)
            if memory is None:
                continue
            try:
                results = memory.search(
                    query=query,
                    limit=limit,
                    tags=tags,
                    min_priority=min_priority,
                )
                for r in results:
                    r.metadata = {"tier": tier.value if hasattr(tier, 'value') else str(tier)} if not hasattr(r, 'metadata') else r.metadata
                all_results.extend(results)
            except Exception as e:
                logger.warning("Search failed on tier %s: %s", tier, e)
        all_results.sort(key=lambda r: r.score, reverse=True)
        self._track_latency("search", (time.time() - start) * 1000)
        self._metrics.total_searches += 1
        return all_results[:limit]

    def add_context(
        self,
        content: str,
        role: str = "system",
        priority: MemoryPriority = MemoryPriority.NORMAL,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> MemoryEntry:
        key = f"ctx_{uuid.uuid4().hex[:8]}"
        return self._working.add_context(
            key=key,
            content=content,
            priority=priority,
            role=role,
            metadata=metadata,
        )

    def add_user_message(self, content: str, metadata: Optional[Dict[str, Any]] = None):
        return self._working.add_user_message(content, metadata)

    def add_assistant_message(self, content: str, metadata: Optional[Dict[str, Any]] = None):
        return self._working.add_assistant_message(content, metadata)

    def get_messages(self, include_system: bool = True) -> List[Dict[str, str]]:
        return self._working.get_messages(include_system)

    def start_episode(
        self,
        task_description: str,
        importance: float = 0.5,
        tags: Optional[Set[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Episode:
        episode_id = f"ep_{uuid.uuid4().hex[:8]}"
        episode = self._episodic.start_episode(
            episode_id=episode_id,
            task_description=task_description,
            importance=importance,
            tags=tags,
            metadata=metadata,
        )
        self._active_episode_id = episode_id
        return episode

    def add_episode_step(
        self,
        action: str,
        input_data: Dict[str, Any],
        output_data: Dict[str, Any],
        success: bool = True,
        error: Optional[str] = None,
        tool_used: Optional[str] = None,
        model_used: Optional[str] = None,
        tokens_used: int = 0,
        cost_usd: float = 0.0,
    ) -> Optional[EpisodeStep]:
        if self._active_episode_id is None:
            return None
        return self._episodic.add_step(
            episode_id=self._active_episode_id,
            action=action,
            input_data=input_data,
            output_data=output_data,
            success=success,
            error=error,
            tool_used=tool_used,
            model_used=model_used,
            tokens_used=tokens_used,
            cost_usd=cost_usd,
        )

    def complete_episode(
        self,
        outcome: str,
        lessons: Optional[List[str]] = None,
    ) -> Optional[Episode]:
        if self._active_episode_id is None:
            return None
        episode = self._episodic.complete_episode(
            episode_id=self._active_episode_id,
            outcome=outcome,
            lessons=lessons,
        )
        self._active_episode_id = None
        if self._config.enable_auto_promote:
            self._promote_episode_knowledge(episode)
        return episode

    def fail_episode(
        self,
        error: str,
        lessons: Optional[List[str]] = None,
    ) -> Optional[Episode]:
        if self._active_episode_id is None:
            return None
        episode = self._episodic.fail_episode(
            episode_id=self._active_episode_id,
            error=error,
            lessons=lessons,
        )
        self._active_episode_id = None
        return episode

    def store_knowledge(
        self,
        key: str,
        content: str,
        category: str = "general",
        source: str = "",
        confidence: float = 1.0,
        tags: Optional[Set[str]] = None,
    ):
        return self._semantic.store_knowledge(
            key=key,
            content=content,
            category=category,
            source=source,
            confidence=confidence,
            tags=tags,
        )

    def search_knowledge(
        self,
        query: str,
        limit: int = 10,
        category: Optional[str] = None,
        mode: SearchMode = SearchMode.HYBRID,
    ) -> List[MemorySearchResult]:
        return self._semantic.search(query, limit=limit, category=category, mode=mode)

    def store_procedure(
        self,
        procedure_id: str,
        name: str,
        description: str,
        steps: Optional[List[ProcedureStep]] = None,
        category: str = "general",
        tags: Optional[Set[str]] = None,
    ) -> Procedure:
        return self._procedural.store_procedure(
            procedure_id=procedure_id,
            name=name,
            description=description,
            steps=steps,
            category=category,
            tags=tags,
        )

    def search_procedures(
        self,
        query: str,
        limit: int = 10,
        category: Optional[str] = None,
        status: Optional[ProcedureStatus] = None,
    ) -> List[MemorySearchResult]:
        return self._procedural.search(query, limit=limit, category=category, status=status)

    def consolidate(self) -> Dict[str, Any]:
        results = {}
        with self._lock:
            results["working"] = len(self._working.keys())
            episodic_consolidated = self._episodic.consolidate()
            results["episodic_consolidated"] = len(episodic_consolidated)
            semantic_stats = self._semantic._compute_stats()
            results["semantic_entries"] = semantic_stats.total_entries
            procedural_stats = self._procedural._compute_stats()
            results["procedural_procedures"] = procedural_stats.total_procedures
            self._metrics.total_consolidations += 1
            self._metrics.last_consolidation = datetime.utcnow()
        logger.info("Memory consolidation completed: %s", results)
        return results

    def _promote_episode_knowledge(self, episode: Episode) -> None:
        if episode.status != EpisodeStatus.COMPLETED:
            return
        if not episode.lessons_learned:
            return
        for lesson in episode.lessons_learned:
            key = f"lesson_{episode.episode_id}_{hash(lesson) % 10000}"
            self._semantic.store_knowledge(
                key=key,
                content=lesson,
                category="lessons_learned",
                source=f"episode:{episode.episode_id}",
                confidence=episode.importance,
                tags=episode.tags,
            )
            self._metrics.total_promotions += 1

    def _start_consolidation_timer(self) -> None:
        def _consolidate():
            if self._running:
                try:
                    self.consolidate()
                except Exception as e:
                    logger.error("Consolidation error: %s", e)
                self._start_consolidation_timer()
        self._consolidation_timer = threading.Timer(
            self._config.consolidation_interval_seconds,
            _consolidate,
        )
        self._consolidation_timer.daemon = True
        self._consolidation_timer.start()

    def _track_latency(self, operation: str, latency_ms: float) -> None:
        if operation == "retrieve":
            n = self._metrics.total_retrieves
            self._metrics.avg_retrieve_latency_ms = (
                (self._metrics.avg_retrieve_latency_ms * max(0, n - 1) + latency_ms) / max(1, n)
            )
        elif operation == "search":
            n = self._metrics.total_searches
            self._metrics.avg_search_latency_ms = (
                (self._metrics.avg_search_latency_ms * max(0, n - 1) + latency_ms) / max(1, n)
            )

    def _compute_metrics(self) -> MemoryMetrics:
        metrics = self._metrics
        metrics.tier_hit_rates = {}
        for tier_name, memory in self._memories.items():
            stats = memory._compute_stats() if hasattr(memory, '_compute_stats') else None
            if stats and hasattr(stats, 'hit_rate'):
                metrics.tier_hit_rates[tier_name.value if hasattr(tier_name, 'value') else str(tier_name)] = stats.hit_rate
        return metrics

    def on(self, event: str, callback: Callable[[str, Dict[str, Any]], None]) -> None:
        self._callbacks.append(callback)

    def _notify(self, event: str, data: Dict[str, Any]) -> None:
        for callback in self._callbacks:
            try:
                callback(event, data)
            except Exception as e:
                logger.warning("Memory callback error: %s", e)

    def get_stats(self) -> Dict[str, Any]:
        return {
            "working": self._working.stats.to_dict() if hasattr(self._working.stats, 'to_dict') else {},
            "episodic": self._episodic.stats.to_dict(),
            "semantic": self._semantic._compute_stats().to_dict(),
            "procedural": self._procedural._compute_stats().to_dict(),
            "manager": self._compute_metrics().to_dict(),
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "config": {
                "consolidation_strategy": self._config.consolidation_strategy.value,
                "consolidation_interval_seconds": self._config.consolidation_interval_seconds,
                "enable_auto_promote": self._config.enable_auto_promote,
                "enable_cross_tier_search": self._config.enable_cross_tier_search,
            },
            "working": self._working.to_dict(),
            "episodic": self._episodic.to_dict(),
            "semantic": self._semantic.to_dict(),
            "procedural": self._procedural.to_dict(),
            "metrics": self._compute_metrics().to_dict(),
        }

    def __repr__(self) -> str:
        return (
            f"MemoryManager("
            f"working={len(self._working)}, "
            f"episodic={len(self._episodic._episodes)}, "
            f"semantic={len(self._semantic._entries_map)}, "
            f"procedural={len(self._procedural._procedures)})"
        )
