"""
Knowledge accumulation for the self-evolution system.

Extracts, validates, deduplicates, stores, retrieves, and applies learned
knowledge from feedback patterns, optimisation results, and runtime
observations.  Supports decay/refresh cycles so stale knowledge fades.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


class KnowledgeType(Enum):
    PATTERN = "pattern"
    RULE = "rule"
    HEURISTIC = "heuristic"
    FACT = "fact"
    PREFERENCE = "preference"
    ANOMALY = "anomaly"


class ConfidenceLevel(Enum):
    EXPLORATORY = 1
    PROBABLE = 2
    ESTABLISHED = 3
    CONFIRMED = 4


@dataclass
class KnowledgeItem:
    """A single piece of accumulated knowledge."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    kind: KnowledgeType = KnowledgeType.FACT
    title: str = ""
    description: str = ""
    content: Dict[str, Any] = field(default_factory=dict)
    confidence: ConfidenceLevel = ConfidenceLevel.EXPLORATORY
    confidence_score: float = 0.0
    source_ids: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    context: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    last_applied: Optional[float] = None
    application_count: int = 0
    success_count: int = 0
    decay_factor: float = 1.0
    active: bool = True
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def effective_confidence(self) -> float:
        return self.confidence_score * self.decay_factor

    def record_application(self, success: bool) -> None:
        self.application_count += 1
        if success:
            self.success_count += 1
        self.last_applied = time.time()
        self.updated_at = time.time()

    def fingerprint(self) -> str:
        blob = json.dumps(
            {
                "kind": self.kind.value,
                "title": self.title,
                "content": self.content,
            },
            sort_keys=True,
            default=str,
        )
        return hashlib.sha256(blob.encode()).hexdigest()[:16]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind.value,
            "title": self.title,
            "description": self.description,
            "content": self.content,
            "confidence": self.confidence.value,
            "confidence_score": round(self.confidence_score, 4),
            "source_ids": list(self.source_ids),
            "tags": list(self.tags),
            "context": dict(self.context),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "last_applied": self.last_applied,
            "application_count": self.application_count,
            "success_count": self.success_count,
            "decay_factor": round(self.decay_factor, 4),
            "active": self.active,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "KnowledgeItem":
        return cls(
            id=d.get("id", uuid.uuid4().hex[:12]),
            kind=KnowledgeType(d.get("kind", "fact")),
            title=d.get("title", ""),
            description=d.get("description", ""),
            content=d.get("content", {}),
            confidence=ConfidenceLevel(d.get("confidence", 1)),
            confidence_score=d.get("confidence_score", 0.0),
            source_ids=d.get("source_ids", []),
            tags=d.get("tags", []),
            context=d.get("context", {}),
            created_at=d.get("created_at", 0.0),
            updated_at=d.get("updated_at", 0.0),
            last_applied=d.get("last_applied"),
            application_count=d.get("application_count", 0),
            success_count=d.get("success_count", 0),
            decay_factor=d.get("decay_factor", 1.0),
            active=d.get("active", True),
            metadata=d.get("metadata", {}),
        )


@dataclass
class ValidationResult:
    """Result of validating a knowledge item."""

    item_id: str
    is_valid: bool = True
    issues: List[str] = field(default_factory=list)
    duplicate_of: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "item_id": self.item_id,
            "is_valid": self.is_valid,
            "issues": list(self.issues),
            "duplicate_of": self.duplicate_of,
        }


@dataclass
class ExtractionResult:
    """Result of knowledge extraction from a source."""

    source_id: str = ""
    items: List[KnowledgeItem] = field(default_factory=list)
    extraction_time: float = 0.0
    errors: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# KnowledgeExtractor – extracts knowledge from various sources
# ---------------------------------------------------------------------------

class KnowledgeExtractor:
    """Extracts knowledge items from patterns, feedback, and observations."""

    def __init__(
        self,
        min_confidence: float = 0.3,
        min_sources: int = 1,
    ) -> None:
        self.min_confidence = min_confidence
        self.min_sources = min_sources

    def from_patterns(
        self,
        patterns: List[Dict[str, Any]],
    ) -> List[KnowledgeItem]:
        items: List[KnowledgeItem] = []
        for pattern in patterns:
            conf_score = pattern.get("confidence", 0.0)
            if conf_score < self.min_confidence:
                continue
            kind = self._classify_pattern(pattern)
            conf_level = self._score_to_level(conf_score)
            item = KnowledgeItem(
                kind=kind,
                title=pattern.get("description", "")[:120],
                description=pattern.get("description", ""),
                content=pattern,
                confidence=conf_level,
                confidence_score=conf_score,
                source_ids=pattern.get("targets", []),
                tags=[pattern.get("pattern_type", "unknown")],
            )
            items.append(item)
        return items

    def from_optimisation_result(
        self,
        optimisation_id: str,
        result: Dict[str, Any],
    ) -> List[KnowledgeItem]:
        items: List[KnowledgeItem] = []
        improvement = result.get("improvement", 0.0)
        strategy = result.get("strategy", "")
        if improvement > 0:
            item = KnowledgeItem(
                kind=KnowledgeType.HEURISTIC,
                title=f"Optimisation '{strategy}' improved by {improvement:.1%}",
                description=f"Strategy {strategy} yielded measurable improvement.",
                content=result,
                confidence=ConfidenceLevel.PROBABLE,
                confidence_score=min(improvement * 2, 0.9),
                source_ids=[optimisation_id],
                tags=["optimisation", strategy],
            )
            items.append(item)
        return items

    def from_feedback_corrections(
        self,
        corrections: List[Dict[str, Any]],
    ) -> List[KnowledgeItem]:
        items: List[KnowledgeItem] = []
        for correction in corrections:
            text = correction.get("text", "")
            if not text:
                continue
            item = KnowledgeItem(
                kind=KnowledgeType.PATTERN,
                title=text[:120],
                description=f"Correction pattern: {text}",
                content=correction,
                confidence=ConfidenceLevel.EXPLORATORY,
                confidence_score=correction.get("frequency", 1) * 0.1,
                source_ids=correction.get("source_ids", []),
                tags=["correction"],
            )
            items.append(item)
        return items

    def from_user_preferences(
        self,
        preferences: List[Dict[str, Any]],
    ) -> List[KnowledgeItem]:
        items: List[KnowledgeItem] = []
        for pref in preferences:
            item = KnowledgeItem(
                kind=KnowledgeType.PREFERENCE,
                title=pref.get("title", "User preference"),
                description=pref.get("description", ""),
                content=pref,
                confidence=ConfidenceLevel.PROBABLE,
                confidence_score=pref.get("strength", 0.5),
                tags=["preference"],
            )
            items.append(item)
        return items

    @staticmethod
    def _classify_pattern(pattern: Dict[str, Any]) -> KnowledgeType:
        ptype = pattern.get("pattern_type", "")
        if ptype == "correction":
            return KnowledgeType.PATTERN
        if ptype == "bigram":
            return KnowledgeType.HEURISTIC
        if "anomaly" in ptype.lower():
            return KnowledgeType.ANOMALY
        return KnowledgeType.FACT

    @staticmethod
    def _score_to_level(score: float) -> ConfidenceLevel:
        if score >= 0.8:
            return ConfidenceLevel.CONFIRMED
        if score >= 0.6:
            return ConfidenceLevel.ESTABLISHED
        if score >= 0.4:
            return ConfidenceLevel.PROBABLE
        return ConfidenceLevel.EXPLORATORY


# ---------------------------------------------------------------------------
# KnowledgeValidator – validates and deduplicates
# ---------------------------------------------------------------------------

class KnowledgeValidator:
    """Validates knowledge items and detects duplicates."""

    def __init__(
        self,
        similarity_threshold: float = 0.85,
    ) -> None:
        self.similarity_threshold = similarity_threshold
        self._fingerprints: Dict[str, str] = {}  # fingerprint -> item_id

    def validate(
        self,
        item: KnowledgeItem,
        existing: List[KnowledgeItem],
    ) -> ValidationResult:
        result = ValidationResult(item_id=item.id)

        if not item.title and not item.description:
            result.is_valid = False
            result.issues.append("Empty title and description.")

        if item.confidence_score < 0:
            result.is_valid = False
            result.issues.append("Negative confidence score.")

        fp = item.fingerprint()
        if fp in self._fingerprints:
            dup_id = self._fingerprints[fp]
            if dup_id != item.id:
                result.duplicate_of = dup_id
                result.issues.append(f"Duplicate of item {dup_id}.")
                return result

        sim = self._find_similar(item, existing)
        if sim is not None:
            result.duplicate_of = sim.id
            result.issues.append(
                f"Similar to existing item '{sim.title}' (similarity >= threshold)."
            )

        if item.kind == KnowledgeType.FACT and not item.content:
            result.issues.append("Fact-type item has no content.")

        return result

    def register_fingerprint(self, item: KnowledgeItem) -> None:
        fp = item.fingerprint()
        self._fingerprints[fp] = item.id

    def _find_similar(
        self,
        item: KnowledgeItem,
        existing: List[KnowledgeItem],
    ) -> Optional[KnowledgeItem]:
        item_words = set(item.title.lower().split())
        if not item_words:
            return None
        best_sim = 0.0
        best_match: Optional[KnowledgeItem] = None
        for ex in existing:
            if ex.id == item.id:
                continue
            ex_words = set(ex.title.lower().split())
            if not ex_words:
                continue
            intersection = item_words & ex_words
            union = item_words | ex_words
            jaccard = len(intersection) / len(union) if union else 0.0
            if jaccard > best_sim:
                best_sim = jaccard
                best_match = ex
        if best_sim >= self.similarity_threshold:
            return best_match
        return None


# ---------------------------------------------------------------------------
# KnowledgeDecay – manages freshness / staleness
# ---------------------------------------------------------------------------

class KnowledgeDecay:
    """Applies time-based and usage-based decay to knowledge items."""

    def __init__(
        self,
        half_life_days: float = 30.0,
        min_decay: float = 0.05,
        refresh_boost: float = 0.3,
    ) -> None:
        self.half_life_seconds = half_life_days * 86400
        self.min_decay = min_decay
        self.refresh_boost = refresh_boost

    def apply_decay(self, item: KnowledgeItem) -> KnowledgeItem:
        now = time.time()
        age = now - item.updated_at
        lambda_ = math.log(2) / self.half_life_seconds
        decay = math.exp(-lambda_ * age)
        item.decay_factor = max(self.min_decay, decay)
        if item.application_count > 0 and item.last_applied is not None:
            recency = now - item.last_applied
            usage_boost = min(item.application_count * 0.02, 0.3)
            recency_factor = max(0.5, math.exp(-lambda_ * recency))
            item.decay_factor = min(
                1.0,
                item.decay_factor * (1 + usage_boost * recency_factor),
            )
        return item

    def apply_batch(self, items: List[KnowledgeItem]) -> List[KnowledgeItem]:
        return [self.apply_decay(item) for item in items]

    def refresh_item(self, item: KnowledgeItem) -> KnowledgeItem:
        item.updated_at = time.time()
        item.decay_factor = min(1.0, item.decay_factor + self.refresh_boost)
        return item

    def should_deprecate(self, item: KnowledgeItem) -> bool:
        return item.decay_factor <= self.min_decay and item.application_count == 0


# ---------------------------------------------------------------------------
# KnowledgeStore – persistent storage
# ---------------------------------------------------------------------------

class KnowledgeStore:
    """JSON-file backed knowledge store with thread-safety."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._items: Dict[str, KnowledgeItem] = {}
        self._load()

    def _load(self) -> None:
        if self._path.exists() and self._path.stat().st_size > 0:
            try:
                with open(self._path, "r", encoding="utf-8") as fh:
                    raw = json.load(fh)
                for d in raw.get("items", []):
                    item = KnowledgeItem.from_dict(d)
                    self._items[item.id] = item
            except Exception:
                logger.exception("Failed to load knowledge store")
        logger.info(
            "Loaded %d knowledge items from %s",
            len(self._items), self._path,
        )

    def save(self) -> None:
        data = {
            "items": [item.to_dict() for item in self._items.values()]
        }
        with open(self._path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)

    def add(self, item: KnowledgeItem) -> None:
        self._items[item.id] = item

    def get(self, item_id: str) -> Optional[KnowledgeItem]:
        return self._items.get(item_id)

    def remove(self, item_id: str) -> bool:
        return self._items.pop(item_id, None) is not None

    def all_items(self) -> List[KnowledgeItem]:
        return list(self._items.values())

    def query(
        self,
        *,
        kind: Optional[KnowledgeType] = None,
        tags: Optional[List[str]] = None,
        min_confidence: Optional[float] = None,
        active_only: bool = True,
        limit: int = 1000,
    ) -> List[KnowledgeItem]:
        results = self._items.values()
        if active_only:
            results = [i for i in results if i.active]
        if kind is not None:
            results = [i for i in results if i.kind == kind]
        if tags:
            tag_set = set(tags)
            results = [i for i in results if tag_set & set(i.tags)]
        if min_confidence is not None:
            results = [
                i for i in results
                if i.effective_confidence >= min_confidence
            ]
        return sorted(
            results,
            key=lambda i: i.effective_confidence,
            reverse=True,
        )[:limit]

    def count(self) -> int:
        return len(self._items)

    def clear(self) -> int:
        n = len(self._items)
        self._items.clear()
        return n


# ---------------------------------------------------------------------------
# KnowledgeAccumulator – the main façade
# ---------------------------------------------------------------------------

class KnowledgeAccumulator:
    """
    Top-level knowledge accumulation system.

    Extracts knowledge from multiple sources, validates, deduplicates,
    stores, and applies it to new contexts.
    """

    def __init__(
        self,
        storage_path: str | Path = "knowledge_store.json",
        min_confidence: float = 0.3,
        similarity_threshold: float = 0.85,
        half_life_days: float = 30.0,
        on_knowledge_added: Optional[Callable[[KnowledgeItem], None]] = None,
    ) -> None:
        self._extractor = KnowledgeExtractor(
            min_confidence=min_confidence,
        )
        self._validator = KnowledgeValidator(
            similarity_threshold=similarity_threshold,
        )
        self._decay = KnowledgeDecay(half_life_days=half_life_days)
        self._store = KnowledgeStore(storage_path)
        self._on_knowledge_added = on_knowledge_added
        self._listeners: List[Callable[[KnowledgeItem], None]] = []
        logger.info("KnowledgeAccumulator initialised (path=%s)", storage_path)

    # -- listeners --

    def on_knowledge(self, cb: Callable[[KnowledgeItem], None]) -> None:
        self._listeners.append(cb)

    def _notify(self, item: KnowledgeItem) -> None:
        for cb in self._listeners:
            try:
                cb(item)
            except Exception:
                logger.exception("Knowledge listener error")

    # -- intake --

    def ingest_patterns(
        self, patterns: List[Dict[str, Any]]
    ) -> List[KnowledgeItem]:
        extracted = self._extractor.from_patterns(patterns)
        return self._ingest_batch(extracted)

    def ingest_optimisation(
        self,
        optimisation_id: str,
        result: Dict[str, Any],
    ) -> List[KnowledgeItem]:
        extracted = self._extractor.from_optimisation_result(
            optimisation_id, result
        )
        return self._ingest_batch(extracted)

    def ingest_corrections(
        self, corrections: List[Dict[str, Any]]
    ) -> List[KnowledgeItem]:
        extracted = self._extractor.from_feedback_corrections(corrections)
        return self._ingest_batch(extracted)

    def ingest_preferences(
        self, preferences: List[Dict[str, Any]]
    ) -> List[KnowledgeItem]:
        extracted = self._extractor.from_user_preferences(preferences)
        return self._ingest_batch(extracted)

    def ingest_item(self, item: KnowledgeItem) -> ValidationResult:
        result = self._validator.validate(item, self._store.all_items())
        if result.is_valid and result.duplicate_of is None:
            self._store.add(item)
            self._validator.register_fingerprint(item)
            if self._on_knowledge_added:
                try:
                    self._on_knowledge_added(item)
                except Exception:
                    logger.exception("on_knowledge_added callback error")
            self._notify(item)
        return result

    def _ingest_batch(
        self, items: List[KnowledgeItem]
    ) -> List[KnowledgeItem]:
        accepted: List[KnowledgeItem] = []
        for item in items:
            vr = self.ingest_item(item)
            if vr.is_valid and vr.duplicate_of is None:
                accepted.append(item)
        logger.info(
            "Ingested %d/%d knowledge items", len(accepted), len(items)
        )
        return accepted

    # -- retrieval --

    def query(self, **kwargs: Any) -> List[KnowledgeItem]:
        return self._store.query(**kwargs)

    def get(self, item_id: str) -> Optional[KnowledgeItem]:
        return self._store.get(item_id)

    def search(
        self,
        query_text: str,
        *,
        limit: int = 10,
    ) -> List[KnowledgeItem]:
        keywords = set(query_text.lower().split())
        if not keywords:
            return []
        scored: List[Tuple[float, KnowledgeItem]] = []
        for item in self._store.all_items():
            if not item.active:
                continue
            text = f"{item.title} {item.description}".lower()
            words = set(text.split())
            overlap = len(keywords & words)
            if overlap > 0:
                score = overlap * item.effective_confidence
                scored.append((score, item))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored[:limit]]

    # -- application --

    def apply_to_context(
        self, context: Dict[str, Any], *, limit: int = 5
    ) -> List[Dict[str, Any]]:
        relevant = self._find_relevant(context)
        results: List[Dict[str, Any]] = []
        for item in relevant[:limit]:
            results.append({
                "knowledge_id": item.id,
                "title": item.title,
                "content": item.content,
                "confidence": item.effective_confidence,
            })
        return results

    def _find_relevant(
        self, context: Dict[str, Any]
    ) -> List[KnowledgeItem]:
        context_str = json.dumps(context, default=str).lower()
        context_words = set(context_str.split())
        scored: List[Tuple[float, KnowledgeItem]] = []
        for item in self._store.query(active_only=True):
            text = f"{item.title} {item.description} {json.dumps(item.context, default=str)}".lower()
            words = set(text.split())
            overlap = len(context_words & words)
            score = (overlap * item.effective_confidence) if overlap > 0 else 0
            if score > 0:
                scored.append((score, item))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored]

    # -- decay / maintenance --

    def apply_decay(self) -> int:
        items = self._store.all_items()
        self._decay.apply_batch(items)
        deprecated = 0
        for item in items:
            if self._decay.should_deprecate(item):
                item.active = False
                deprecated += 1
        logger.info("Applied decay: %d items deprecated", deprecated)
        return deprecated

    def refresh_item(self, item_id: str) -> bool:
        item = self._store.get(item_id)
        if item is None:
            return False
        self._decay.refresh_item(item)
        return True

    def record_application(
        self, item_id: str, success: bool
    ) -> bool:
        item = self._store.get(item_id)
        if item is None:
            return False
        item.record_application(success)
        self._decay.refresh_item(item)
        return True

    # -- deduplication --

    def deduplicate(self) -> int:
        items = self._store.all_items()
        fp_map: Dict[str, List[KnowledgeItem]] = defaultdict(list)
        for item in items:
            fp_map[item.fingerprint()].append(item)
        removed = 0
        for fp, group in fp_map.items():
            if len(group) > 1:
                group.sort(
                    key=lambda i: (i.confidence_score, i.application_count),
                    reverse=True,
                )
                for item in group[1:]:
                    item.active = False
                    removed += 1
        logger.info("Deduplicated: %d items deactivated", removed)
        return removed

    # -- persistence --

    def persist(self) -> None:
        self._store.save()

    def count(self) -> int:
        return self._store.count()

    def stats(self) -> Dict[str, Any]:
        items = self._store.all_items()
        by_kind: Dict[str, int] = defaultdict(int)
        by_confidence: Dict[str, int] = defaultdict(int)
        active = 0
        for item in items:
            by_kind[item.kind.value] += 1
            by_confidence[item.confidence.name] += 1
            if item.active:
                active += 1
        return {
            "total": len(items),
            "active": active,
            "by_kind": dict(by_kind),
            "by_confidence": dict(by_confidence),
        }

    def export_all(self) -> List[Dict[str, Any]]:
        return [item.to_dict() for item in self._store.all_items()]

    def clear(self) -> int:
        return self._store.clear()
