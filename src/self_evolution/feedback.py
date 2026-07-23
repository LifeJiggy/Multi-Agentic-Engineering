"""
Feedback collection and analysis for the self-evolution system.

Collects structured feedback from users, automated evaluators, and system
instruments.  Analyses sentiment, extracts actionable patterns, aggregates
scores, and persists everything for downstream consumption by the optimizer
and knowledge modules.
"""

from __future__ import annotations

import hashlib
import json
import logging
import statistics
import threading
import time
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Enums and data classes
# ---------------------------------------------------------------------------

class FeedbackType(Enum):
    RATING = "rating"
    CORRECTION = "correction"
    PREFERENCE = "preference"
    IMPLICIT = "implicit"
    EVALUATOR = "evaluator"


class SentimentLabel(Enum):
    POSITIVE = "positive"
    NEUTRAL = "neutral"
    NEGATIVE = "negative"


class FeedbackSeverity(Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass
class FeedbackItem:
    """Single feedback artefact."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    feedback_type: FeedbackType = FeedbackType.RATING
    source: str = "user"
    target_id: str = ""
    target_version: str = ""
    rating: Optional[float] = None
    correction: Optional[str] = None
    preference: Optional[Dict[str, Any]] = None
    implicit_signals: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    sentiment: SentimentLabel = SentimentLabel.NEUTRAL
    sentiment_score: float = 0.0
    processed: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "feedback_type": self.feedback_type.value,
            "source": self.source,
            "target_id": self.target_id,
            "target_version": self.target_version,
            "rating": self.rating,
            "correction": self.correction,
            "preference": self.preference,
            "implicit_signals": self.implicit_signals,
            "metadata": self.metadata,
            "timestamp": self.timestamp,
            "sentiment": self.sentiment.value,
            "sentiment_score": self.sentiment_score,
            "processed": self.processed,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FeedbackItem":
        return cls(
            id=data.get("id", uuid.uuid4().hex[:12]),
            feedback_type=FeedbackType(data.get("feedback_type", "rating")),
            source=data.get("source", "user"),
            target_id=data.get("target_id", ""),
            target_version=data.get("target_version", ""),
            rating=data.get("rating"),
            correction=data.get("correction"),
            preference=data.get("preference"),
            implicit_signals=data.get("implicit_signals", {}),
            metadata=data.get("metadata", {}),
            timestamp=data.get("timestamp", time.time()),
            sentiment=SentimentLabel(data.get("sentiment", "neutral")),
            sentiment_score=data.get("sentiment_score", 0.0),
            processed=data.get("processed", False),
        )


@dataclass
class FeedbackPattern:
    """An extracted pattern from aggregated feedback."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    description: str = ""
    pattern_type: str = ""
    frequency: int = 0
    examples: List[str] = field(default_factory=list)
    targets: List[str] = field(default_factory=list)
    confidence: float = 0.0
    first_seen: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)


@dataclass
class AggregatedFeedback:
    """Aggregated feedback summary for a specific target."""

    target_id: str = ""
    total_count: int = 0
    average_rating: float = 0.0
    rating_std: float = 0.0
    sentiment_distribution: Dict[str, int] = field(default_factory=dict)
    top_corrections: List[Tuple[str, int]] = field(default_factory=list)
    top_patterns: List[str] = field(default_factory=list)
    trend: str = "stable"
    period_start: float = 0.0
    period_end: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "target_id": self.target_id,
            "total_count": self.total_count,
            "average_rating": self.average_rating,
            "rating_std": self.rating_std,
            "sentiment_distribution": self.sentiment_distribution,
            "top_corrections": self.top_corrections,
            "top_patterns": self.top_patterns,
            "trend": self.trend,
            "period_start": self.period_start,
            "period_end": self.period_end,
        }


# ---------------------------------------------------------------------------
# Sentiment analyser  (rule-based – no ML dependency)
# ---------------------------------------------------------------------------

_POSITIVE_WORDS = frozenset({
    "good", "great", "excellent", "perfect", "amazing", "helpful",
    "useful", "clear", "accurate", "fast", "clean", "elegant",
    "efficient", "impressive", "optimal", "well", "best", "love",
    "correct", "right", "solid", "smooth", "nice", "works",
})

_NEGATIVE_WORDS = frozenset({
    "bad", "poor", "wrong", "slow", "broken", "confusing", "unclear",
    "inaccurate", "slow", "terrible", "terrible", "useless", "fail",
    "error", "bug", "issue", "problem", "crash", "hang", "stuck",
    "worse", "worst", "hate", "annoying", "frustrating", "ugly",
    "verbose", "redundant", "inefficient", "repetitive",
})


def _tokenize(text: str) -> List[str]:
    return [w.lower().strip(".,!?;:\"'") for w in text.split()]


def _detect_negation(tokens: List[str]) -> List[bool]:
    negators = {"not", "no", "never", "neither", "nor", "nobody",
                "nothing", "nowhere", "hardly", "barely", "scarcely"}
    flags: List[bool] = []
    negate = False
    for tok in tokens:
        if tok in negators:
            negate = True
        elif negate and tok not in negators:
            flags.append(True)
            negate = False
        else:
            negate = False
            flags.append(False)
    return flags


class SentimentAnalyser:
    """Lightweight lexicon-based sentiment analyser."""

    def __init__(self) -> None:
        self._positive = _POSITIVE_WORDS
        self._negative = _NEGATIVE_WORDS

    def analyse(self, text: str) -> Tuple[SentimentLabel, float]:
        tokens = _tokenize(text)
        negation_flags = _detect_negation(tokens)

        pos = neg = 0
        for i, tok in enumerate(tokens):
            negated = negation_flags[i] if i < len(negation_flags) else False
            if tok in self._positive:
                if negated:
                    neg += 1
                else:
                    pos += 1
            elif tok in self._negative:
                if negated:
                    pos += 1
                else:
                    neg += 1

        total = pos + neg
        if total == 0:
            return SentimentLabel.NEUTRAL, 0.0
        score = (pos - neg) / total
        if score > 0.1:
            return SentimentLabel.POSITIVE, score
        if score < -0.1:
            return SentimentLabel.NEGATIVE, score
        return SentimentLabel.NEUTRAL, score

    def bulk_analyse(
        self, texts: Sequence[str]
    ) -> List[Tuple[SentimentLabel, float]]:
        return [self.analyse(t) for t in texts]


# ---------------------------------------------------------------------------
# Pattern extraction
# ---------------------------------------------------------------------------

class PatternExtractor:
    """Extracts recurring patterns from a batch of feedback items."""

    def __init__(
        self,
        min_frequency: int = 3,
        ngram_size: int = 3,
    ) -> None:
        self.min_frequency = min_frequency
        self.ngram_size = ngram_size

    @staticmethod
    def _ngrams(text: str, n: int) -> List[str]:
        tokens = _tokenize(text)
        return [
            " ".join(tokens[i : i + n])
            for i in range(len(tokens) - n + 1)
        ]

    def extract(self, items: List[FeedbackItem]) -> List[FeedbackPattern]:
        correction_counts: Counter[str] = Counter()
        correction_targets: Dict[str, List[str]] = defaultdict(list)
        target_map: Dict[str, List[str]] = defaultdict(list)

        for item in items:
            text = ""
            if item.correction:
                text = item.correction
                correction_counts[text] += 1
                correction_targets[text].append(item.target_id)
                target_map[item.target_id].append(text)
            elif item.metadata.get("description"):
                text = str(item.metadata["description"])
                for ng in self._ngrams(text, self.ngram_size):
                    correction_counts[ng] += 1
                    correction_targets[ng].append(item.target_id)

        patterns: List[FeedbackPattern] = []
        for phrase, count in correction_counts.most_common():
            if count < self.min_frequency:
                break
            targets = list(set(correction_targets.get(phrase, [])))
            conf = min(count / max(len(items), 1), 1.0)
            patterns.append(
                FeedbackPattern(
                    description=phrase,
                    pattern_type="correction",
                    frequency=count,
                    examples=[phrase],
                    targets=targets,
                    confidence=conf,
                )
            )

        bigram_counts: Counter[str] = Counter()
        for target_id, corrections in target_map.items():
            for c in corrections:
                for ng in self._ngrams(c, 2):
                    bigram_counts[ng] += 1
        for phrase, count in bigram_counts.most_common(20):
            if count >= self.min_frequency:
                patterns.append(
                    FeedbackPattern(
                        description=phrase,
                        pattern_type="bigram",
                        frequency=count,
                        confidence=min(count / max(len(items), 1), 1.0),
                    )
                )
        return patterns


# ---------------------------------------------------------------------------
# Feedback storage  (JSON-file based with thread-safe writes)
# ---------------------------------------------------------------------------

class FeedbackStorage:
    """JSON-file backed feedback store with thread-safe writes."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._cache: List[FeedbackItem] = []
        self._load()

    # -- internal helpers --

    def _load(self) -> None:
        if self._path.exists() and self._path.stat().st_size > 0:
            try:
                with open(self._path, "r", encoding="utf-8") as fh:
                    raw = json.load(fh)
                self._cache = [FeedbackItem.from_dict(r) for r in raw]
            except (json.JSONDecodeError, KeyError) as exc:
                logger.warning("Corrupt feedback store, starting fresh: %s", exc)
                self._cache = []
        else:
            self._cache = []

    def _flush(self) -> None:
        with open(self._path, "w", encoding="utf-8") as fh:
            json.dump(
                [item.to_dict() for item in self._cache],
                fh,
                indent=2,
                ensure_ascii=False,
            )

    # -- public API --

    def add(self, item: FeedbackItem) -> None:
        with self._lock:
            self._cache.append(item)
            self._flush()
        logger.debug("Stored feedback %s for target %s", item.id, item.target_id)

    def add_many(self, items: List[FeedbackItem]) -> int:
        with self._lock:
            self._cache.extend(items)
            self._flush()
        return len(items)

    def query(
        self,
        target_id: Optional[str] = None,
        feedback_type: Optional[FeedbackType] = None,
        since: Optional[float] = None,
        limit: int = 100,
    ) -> List[FeedbackItem]:
        results = self._cache
        if target_id is not None:
            results = [i for i in results if i.target_id == target_id]
        if feedback_type is not None:
            results = [i for i in results if i.feedback_type == feedback_type]
        if since is not None:
            results = [i for i in results if i.timestamp >= since]
        return results[-limit:]

    def count(self) -> int:
        return len(self._cache)

    def clear(self) -> int:
        with self._lock:
            n = len(self._cache)
            self._cache.clear()
            self._flush()
        return n

    def fingerprints(self) -> List[str]:
        """Return content fingerprints for dedup checks."""
        fps: List[str] = []
        for item in self._cache:
            blob = json.dumps(
                {
                    "t": item.target_id,
                    "r": item.rating,
                    "c": item.correction,
                    "ts": round(item.timestamp, 2),
                },
                sort_keys=True,
            )
            fps.append(hashlib.sha256(blob.encode()).hexdigest()[:16])
        return fps


# ---------------------------------------------------------------------------
# Main collector
# ---------------------------------------------------------------------------

class FeedbackCollector:
    """Top-level façade that wires storage, sentiment, and pattern extraction."""

    def __init__(
        self,
        storage_path: str | Path = "feedback_store.json",
        min_pattern_frequency: int = 3,
        on_feedback: Optional[Callable[[FeedbackItem], None]] = None,
    ) -> None:
        self._storage = FeedbackStorage(storage_path)
        self._sentiment = SentimentAnalyser()
        self._pattern_extractor = PatternExtractor(
            min_frequency=min_pattern_frequency
        )
        self._on_feedback = on_feedback
        self._listeners: List[Callable[[FeedbackItem], None]] = []
        logger.info(
            "FeedbackCollector initialised (storage=%s)", storage_path
        )

    # -- listener registration --

    def on_feedback(
        self, callback: Callable[[FeedbackItem], None]
    ) -> None:
        self._listeners.append(callback)

    def _notify(self, item: FeedbackItem) -> None:
        for cb in self._listeners:
            try:
                cb(item)
            except Exception:
                logger.exception("Feedback listener error")

    # -- submission helpers --

    def submit_rating(
        self,
        target_id: str,
        rating: float,
        *,
        source: str = "user",
        version: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> FeedbackItem:
        clamped = max(0.0, min(5.0, rating))
        item = FeedbackItem(
            feedback_type=FeedbackType.RATING,
            source=source,
            target_id=target_id,
            target_version=version,
            rating=clamped,
            metadata=metadata or {},
        )
        label, score = self._sentiment.analyse(str(clamped))
        item.sentiment = label
        item.sentiment_score = score
        self._storage.add(item)
        self._notify(item)
        return item

    def submit_correction(
        self,
        target_id: str,
        correction: str,
        *,
        source: str = "user",
        version: str = "",
        severity: FeedbackSeverity = FeedbackSeverity.WARNING,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> FeedbackItem:
        item = FeedbackItem(
            feedback_type=FeedbackType.CORRECTION,
            source=source,
            target_id=target_id,
            target_version=version,
            correction=correction,
            metadata={**(metadata or {}), "severity": severity.value},
        )
        label, score = self._sentiment.analyse(correction)
        item.sentiment = label
        item.sentiment_score = score
        self._storage.add(item)
        self._notify(item)
        return item

    def submit_preference(
        self,
        target_id: str,
        preferred: str,
        rejected: str,
        *,
        source: str = "user",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> FeedbackItem:
        item = FeedbackItem(
            feedback_type=FeedbackType.PREFERENCE,
            source=source,
            target_id=target_id,
            preference={"preferred": preferred, "rejected": rejected},
            metadata=metadata or {},
        )
        combined = f"{preferred} {rejected}"
        label, score = self._sentiment.analyse(combined)
        item.sentiment = label
        item.sentiment_score = score
        self._storage.add(item)
        self._notify(item)
        return item

    def submit_implicit(
        self,
        target_id: str,
        signals: Dict[str, Any],
        *,
        source: str = "instrument",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> FeedbackItem:
        item = FeedbackItem(
            feedback_type=FeedbackType.IMPLICIT,
            source=source,
            target_id=target_id,
            implicit_signals=signals,
            metadata=metadata or {},
        )
        self._storage.add(item)
        self._notify(item)
        return item

    def submit_evaluator(
        self,
        target_id: str,
        rating: float,
        evaluation: Dict[str, Any],
        *,
        version: str = "",
    ) -> FeedbackItem:
        item = FeedbackItem(
            feedback_type=FeedbackType.EVALUATOR,
            source="evaluator",
            target_id=target_id,
            target_version=version,
            rating=rating,
            metadata=evaluation,
        )
        label, score = self._sentiment.analyse(
            json.dumps(evaluation, default=str)
        )
        item.sentiment = label
        item.sentiment_score = score
        self._storage.add(item)
        self._notify(item)
        return item

    # -- retrieval / analysis --

    def query(self, **kwargs: Any) -> List[FeedbackItem]:
        return self._storage.query(**kwargs)

    def count(self) -> int:
        return self._storage.count()

    def patterns(
        self, items: Optional[List[FeedbackItem]] = None
    ) -> List[FeedbackPattern]:
        if items is None:
            items = self._storage.query(limit=10_000)
        return self._pattern_extractor.extract(items)

    def aggregate(
        self,
        target_id: str,
        since: Optional[float] = None,
    ) -> AggregatedFeedback:
        items = self._storage.query(target_id=target_id, since=since)
        if not items:
            return AggregatedFeedback(target_id=target_id)

        ratings = [i.rating for i in items if i.rating is not None]
        avg = statistics.mean(ratings) if ratings else 0.0
        std = statistics.stdev(ratings) if len(ratings) > 1 else 0.0

        sentiment_dist: Dict[str, int] = Counter()
        for i in items:
            sentiment_dist[i.sentiment.value] += 1

        correction_counter: Counter[str] = Counter()
        for i in items:
            if i.correction:
                correction_counter[i.correction] += 1

        trend = self._compute_trend(ratings)

        ts = [i.timestamp for i in items]
        return AggregatedFeedback(
            target_id=target_id,
            total_count=len(items),
            average_rating=round(avg, 3),
            rating_std=round(std, 3),
            sentiment_distribution=dict(sentiment_dist),
            top_corrections=correction_counter.most_common(10),
            trend=trend,
            period_start=min(ts),
            period_end=max(ts),
        )

    def sentiment_of(self, text: str) -> Tuple[SentimentLabel, float]:
        return self._sentiment.analyse(text)

    def bulk_sentiment(
        self, texts: Sequence[str]
    ) -> List[Tuple[SentimentLabel, float]]:
        return self._sentiment.bulk_analyse(texts)

    def mark_processed(self, item_ids: List[str]) -> int:
        id_set = set(item_ids)
        count = 0
        for item in self._storage._cache:
            if item.id in id_set and not item.processed:
                item.processed = True
                count += 1
        if count:
            with self._storage._lock:
                self._storage._flush()
        return count

    def clear(self) -> int:
        return self._storage.clear()

    def fingerprints(self) -> List[str]:
        return self._storage.fingerprints()

    # -- helpers --

    @staticmethod
    def _compute_trend(ratings: List[float]) -> str:
        if len(ratings) < 4:
            return "insufficient_data"
        mid = len(ratings) // 2
        first_half = statistics.mean(ratings[:mid])
        second_half = statistics.mean(ratings[mid:])
        diff = second_half - first_half
        if diff > 0.15:
            return "improving"
        if diff < -0.15:
            return "declining"
        return "stable"

    # -- serialisation --

    def export_all(self) -> List[Dict[str, Any]]:
        return [i.to_dict() for i in self._storage._cache]

    def import_items(self, data: List[Dict[str, Any]]) -> int:
        items = [FeedbackItem.from_dict(d) for d in data]
        return self._storage.add_many(items)
