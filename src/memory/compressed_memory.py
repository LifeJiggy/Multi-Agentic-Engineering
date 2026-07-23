"""Compressed memory with automatic summarization and decompression.

Provides CompressedMemory, a memory backend that automatically summarizes
old entries to reduce storage footprint while maintaining the ability to
decompress on demand. Tracks compression ratios and storage efficiency.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import zlib
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .base import (
    BaseMemory,
    MemoryConfig,
    MemoryEntry,
    MemoryEvictionStrategy,
    MemoryPriority,
    MemorySearchResult,
    MemoryStats,
    MemoryType,
)

logger = logging.getLogger(__name__)


class CompressionMethod(Enum):
    ZLIB = "zlib"
    SUMMARY = "summary"
    HYBRID = "hybrid"


class CompressionState(Enum):
    ORIGINAL = "original"
    COMPRESSED = "compressed"
    ARCHIVED = "archived"


@dataclass
class CompressionConfig:
    method: CompressionMethod = CompressionMethod.HYBRID
    compress_after_seconds: float = 3600.0
    max_original_entries: int = 500
    summary_max_length: int = 200
    compression_threshold_bytes: int = 1024
    enable_decompress_on_read: bool = True
    track_ratios: bool = True
    auto_compress_enabled: bool = True
    batch_compress_size: int = 50


@dataclass
class CompressedEntry:
    key: str
    original_content: Any
    compressed_content: Optional[bytes] = None
    summary: Optional[str] = None
    state: CompressionState = CompressionState.ORIGINAL
    compression_ratio: float = 1.0
    original_size: int = 0
    compressed_size: int = 0
    created_at: datetime = field(default_factory=datetime.utcnow)
    compressed_at: Optional[datetime] = None
    access_count: int = 0
    last_decompressed: Optional[datetime] = None
    tags: Set[str] = field(default_factory=set)
    metadata: Dict[str, Any] = field(default_factory=dict)
    category: str = "default"
    version: int = 1

    @property
    def space_saved_bytes(self) -> int:
        return self.original_size - self.compressed_size

    @property
    def space_saved_pct(self) -> float:
        if self.original_size == 0:
            return 0.0
        return (1.0 - self.compression_ratio) * 100.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "state": self.state.value,
            "compression_ratio": self.compression_ratio,
            "original_size": self.original_size,
            "compressed_size": self.compressed_size,
            "space_saved_bytes": self.space_saved_bytes,
            "created_at": self.created_at.isoformat(),
            "compressed_at": self.compressed_at.isoformat() if self.compressed_at else None,
            "access_count": self.access_count,
            "category": self.category,
            "tags": list(self.tags),
            "version": self.version,
        }


@dataclass
class CompressionStats:
    total_entries: int = 0
    original_entries: int = 0
    compressed_entries: int = 0
    archived_entries: int = 0
    total_original_bytes: int = 0
    total_compressed_bytes: int = 0
    avg_compression_ratio: float = 1.0
    total_space_saved_bytes: int = 0
    compression_operations: int = 0
    decompression_operations: int = 0
    avg_decompression_ms: float = 0.0

    @property
    def overall_ratio(self) -> float:
        if self.total_original_bytes == 0:
            return 1.0
        return self.total_compressed_bytes / self.total_original_bytes

    @property
    def overall_savings_pct(self) -> float:
        return (1.0 - self.overall_ratio) * 100.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_entries": self.total_entries,
            "original_entries": self.original_entries,
            "compressed_entries": self.compressed_entries,
            "archived_entries": self.archived_entries,
            "total_original_bytes": self.total_original_bytes,
            "total_compressed_bytes": self.total_compressed_bytes,
            "avg_compression_ratio": round(self.avg_compression_ratio, 4),
            "total_space_saved_bytes": self.total_space_saved_bytes,
            "overall_savings_pct": round(self.overall_savings_pct, 2),
            "compression_operations": self.compression_operations,
            "decompression_operations": self.decompression_operations,
            "avg_decompression_ms": round(self.avg_decompression_ms, 2),
        }


class TextSummarizer:
    """Extractive text summarizer for memory compression."""

    def __init__(self, max_length: int = 200) -> None:
        self._max_length = max_length

    def summarize(self, text: str) -> str:
        if len(text) <= self._max_length:
            return text
        sentences = self._split_sentences(text)
        if not sentences:
            return text[:self._max_length]
        scored = [(s, self._score_sentence(s, i, len(sentences))) for i, s in enumerate(sentences)]
        scored.sort(key=lambda x: x[1], reverse=True)
        selected: List[str] = []
        current_length = 0
        for sentence, _ in scored:
            if current_length + len(sentence) > self._max_length:
                break
            selected.append(sentence)
            current_length += len(sentence)
        if not selected:
            return text[:self._max_length]
        return " ".join(selected)

    def _split_sentences(self, text: str) -> List[str]:
        parts = re.split(r'(?<=[.!?])\s+', text)
        return [p.strip() for p in parts if p.strip()]

    def _score_sentence(self, sentence: str, index: int, total: int) -> float:
        position_score = 1.0 - (index / max(total, 1))
        length_score = min(len(sentence) / 50.0, 1.0)
        keyword_bonus = 0.0
        important_words = {"important", "key", "result", "conclusion", "therefore", "because"}
        words = set(sentence.lower().split())
        keyword_bonus = len(words.intersection(important_words)) * 0.2
        return position_score * 0.4 + length_score * 0.3 + keyword_bonus + (1.0 / (1 + index)) * 0.3


class CompressedMemory(BaseMemory):
    """Memory with automatic compression and decompression on demand.

    Stores entries in original form initially, then compresses them after
    a configurable age threshold. Supports zlib compression, extractive
    summarization, and hybrid approaches. Tracks compression ratios and
    provides storage efficiency reports.

    Usage::

        cm = CompressedMemory(CompressionConfig(compress_after_seconds=1800))
        cm.store("log_001", long_log_text, tags={"log"})
        # ... later, entry is automatically compressed ...
        value = cm.retrieve("log_001")  # decompressed on access
    """

    def __init__(
        self,
        config: Optional[MemoryConfig] = None,
        compression_config: Optional[CompressionConfig] = None,
        summarizer: Optional[TextSummarizer] = None,
    ) -> None:
        if config is None:
            config = MemoryConfig(
                memory_type=MemoryType.SEMANTIC,
                max_entries=10000,
                max_size_bytes=100 * 1024 * 1024,
                eviction_strategy=MemoryEvictionStrategy.LRU,
            )
        super().__init__(config)
        self._compression_config = compression_config or CompressionConfig()
        self._summarizer = summarizer or TextSummarizer(
            max_length=self._compression_config.summary_max_length
        )
        self._compressed_entries: Dict[str, CompressedEntry] = {}
        self._category_index: Dict[str, Set[str]] = defaultdict(set)
        self._tag_index: Dict[str, Set[str]] = defaultdict(set)
        self._state_index: Dict[CompressionState, Set[str]] = defaultdict(set)
        self._lock = threading.RLock()
        self._stats = CompressionStats()
        self._total_decompression_ms: float = 0.0
        self._decompression_count: int = 0
        logger.info(
            "CompressedMemory initialized (method=%s, compress_after=%.0fs)",
            self._compression_config.method.value,
            self._compression_config.compress_after_seconds,
        )

    def store(
        self,
        key: str,
        value: Any,
        priority: MemoryPriority = MemoryPriority.NORMAL,
        ttl_seconds: Optional[float] = None,
        tags: Optional[Set[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        source: str = "",
        category: str = "default",
    ) -> MemoryEntry:
        content_str = str(value)
        original_size = len(content_str.encode("utf-8"))
        with self._lock:
            comp_entry = CompressedEntry(
                key=key,
                original_content=value,
                original_size=original_size,
                tags=tags or set(),
                metadata=metadata or {},
                category=category,
            )
            self._compressed_entries[key] = comp_entry
            self._category_index[category].add(key)
            for tag in comp_entry.tags:
                self._tag_index[tag].add(key)
            self._state_index[CompressionState.ORIGINAL].add(key)
            self._stats.total_entries += 1
            self._stats.original_entries += 1
            self._stats.total_original_bytes += original_size
        entry = super().store(
            key=key,
            value=value,
            priority=priority,
            ttl_seconds=ttl_seconds,
            tags=tags,
            metadata=metadata,
            source=source,
        )
        return entry

    def retrieve(self, key: str) -> Optional[Any]:
        with self._lock:
            comp_entry = self._compressed_entries.get(key)
            if comp_entry is None:
                return None
            comp_entry.access_count += 1
            if comp_entry.state == CompressionState.COMPRESSED:
                if self._compression_config.enable_decompress_on_read:
                    return self._decompress_entry(key)
                else:
                    return comp_entry.summary or comp_entry.original_content
        return super().retrieve(key)

    def get_summary(self, key: str) -> Optional[str]:
        with self._lock:
            comp_entry = self._compressed_entries.get(key)
            if comp_entry is None:
                return None
            if comp_entry.summary:
                return comp_entry.summary
            content = str(comp_entry.original_content)
            return self._summarizer.summarize(content)

    def compress_entry(self, key: str) -> bool:
        with self._lock:
            comp_entry = self._compressed_entries.get(key)
            if comp_entry is None or comp_entry.state != CompressionState.ORIGINAL:
                return False
            content_str = str(comp_entry.original_content)
            method = self._compression_config.method
            if method == CompressionMethod.ZLIB:
                compressed = zlib.compress(content_str.encode("utf-8"))
                comp_entry.compressed_content = compressed
                comp_entry.compressed_size = len(compressed)
            elif method == CompressionMethod.SUMMARY:
                summary = self._summarizer.summarize(content_str)
                comp_entry.summary = summary
                comp_entry.compressed_size = len(summary.encode("utf-8"))
            elif method == CompressionMethod.HYBRID:
                summary = self._summarizer.summarize(content_str)
                comp_entry.summary = summary
                compressed = zlib.compress(content_str.encode("utf-8"))
                comp_entry.compressed_content = compressed
                comp_entry.compressed_size = min(
                    len(compressed), len(summary.encode("utf-8"))
                )
            comp_entry.compression_ratio = (
                comp_entry.compressed_size / comp_entry.original_size
                if comp_entry.original_size > 0
                else 1.0
            )
            comp_entry.state = CompressionState.COMPRESSED
            comp_entry.compressed_at = datetime.utcnow()
            self._state_index[CompressionState.ORIGINAL].discard(key)
            self._state_index[CompressionState.COMPRESSED].add(key)
            self._stats.original_entries -= 1
            self._stats.compressed_entries += 1
            self._stats.total_compressed_bytes += comp_entry.compressed_size
            self._stats.total_space_saved_bytes += comp_entry.space_saved_bytes
            self._stats.compression_operations += 1
            self._update_stats_ratio()
        logger.debug(
            "Compressed entry %s: ratio=%.2f, saved=%d bytes",
            key, comp_entry.compression_ratio, comp_entry.space_saved_bytes,
        )
        return True

    def compress_batch(self, keys: Optional[List[str]] = None) -> int:
        if keys is None:
            keys = self._get_compressible_keys()
        count = 0
        for key in keys[:self._compression_config.batch_compress_size]:
            if self.compress_entry(key):
                count += 1
        logger.info("Batch compressed %d entries", count)
        return count

    def _decompress_entry(self, key: str) -> Any:
        start = time.time()
        with self._lock:
            comp_entry = self._compressed_entries.get(key)
            if comp_entry is None:
                return None
            if comp_entry.compressed_content is not None:
                try:
                    decompressed = zlib.decompress(comp_entry.compressed_content)
                    result = decompressed.decode("utf-8")
                except Exception as e:
                    logger.warning("Decompression failed for %s: %s", key, e)
                    result = comp_entry.summary or str(comp_entry.original_content)
            elif comp_entry.summary:
                result = comp_entry.summary
            else:
                result = comp_entry.original_content
            comp_entry.last_decompressed = datetime.utcnow()
            elapsed = (time.time() - start) * 1000
            self._total_decompression_ms += elapsed
            self._decompression_count += 1
            self._stats.decompression_operations += 1
            self._stats.avg_decompression_ms = (
                self._total_decompression_ms / self._decompression_count
            )
        return result

    def decompress_entry(self, key: str) -> bool:
        with self._lock:
            comp_entry = self._compressed_entries.get(key)
            if comp_entry is None or comp_entry.state != CompressionState.COMPRESSED:
                return False
            self._decompress_entry(key)
            comp_entry.state = CompressionState.ORIGINAL
            comp_entry.compressed_content = None
            comp_entry.compressed_size = 0
            comp_entry.compression_ratio = 1.0
            self._state_index[CompressionState.COMPRESSED].discard(key)
            self._state_index[CompressionState.ORIGINAL].add(key)
            self._stats.compressed_entries -= 1
            self._stats.original_entries += 1
            self._stats.total_compressed_bytes -= comp_entry.space_saved_bytes
            self._stats.total_space_saved_bytes -= comp_entry.space_saved_bytes
            self._update_stats_ratio()
        return True

    def auto_compress(self) -> int:
        if not self._compression_config.auto_compress_enabled:
            return 0
        keys = self._get_compressible_keys()
        return self.compress_batch(keys)

    def archive_entry(self, key: str) -> bool:
        with self._lock:
            comp_entry = self._compressed_entries.get(key)
            if comp_entry is None:
                return False
            if comp_entry.state == CompressionState.ORIGINAL:
                self.compress_entry(key)
            comp_entry.state = CompressionState.ARCHIVED
            self._state_index[CompressionState.COMPRESSED].discard(key)
            self._state_index[CompressionState.ORIGINAL].discard(key)
            self._state_index[CompressionState.ARCHIVED].add(key)
            self._stats.compressed_entries -= 1
            self._stats.archived_entries += 1
        return True

    def search(
        self,
        query: str,
        limit: int = 10,
        memory_type: Optional[MemoryType] = None,
        tags: Optional[Set[str]] = None,
        min_priority: Optional[MemoryPriority] = None,
    ) -> List[MemorySearchResult]:
        results: List[MemorySearchResult] = []
        query_lower = query.lower()
        with self._lock:
            for key, comp_entry in self._compressed_entries.items():
                if tags and not comp_entry.tags.intersection(tags):
                    continue
                content = ""
                if comp_entry.original_content is not None:
                    content = str(comp_entry.original_content).lower()
                elif comp_entry.summary:
                    content = comp_entry.summary.lower()
                score = 0.0
                if query_lower in content:
                    score = 1.0
                elif any(w in content for w in query_lower.split()):
                    score = 0.5
                if score > 0:
                    entry = MemoryEntry(
                        key=f"compressed:{key}",
                        value=comp_entry.to_dict(),
                        memory_type=MemoryType.SEMANTIC,
                        priority=MemoryPriority.NORMAL,
                    )
                    results.append(MemorySearchResult(entry=entry, score=score))
        results.sort(key=lambda r: r.score, reverse=True)
        return results[:limit]

    def delete(self, key: str) -> bool:
        with self._lock:
            comp_entry = self._compressed_entries.pop(key, None)
            if comp_entry is None:
                return False
            self._category_index[comp_entry.category].discard(key)
            for tag in comp_entry.tags:
                self._tag_index[tag].discard(key)
            for state in CompressionState:
                self._state_index[state].discard(key)
            self._stats.total_entries -= 1
            if comp_entry.state == CompressionState.ORIGINAL:
                self._stats.original_entries -= 1
                self._stats.total_original_bytes -= comp_entry.original_size
            elif comp_entry.state == CompressionState.COMPRESSED:
                self._stats.compressed_entries -= 1
                self._stats.total_compressed_bytes -= comp_entry.compressed_size
            elif comp_entry.state == CompressionState.ARCHIVED:
                self._stats.archived_entries -= 1
        return super().delete(key)

    def get_compression_stats(self) -> Dict[str, Any]:
        return self._stats.to_dict()

    def get_entries_by_state(self, state: CompressionState) -> List[CompressedEntry]:
        keys = self._state_index.get(state, set())
        return [self._compressed_entries[k] for k in keys if k in self._compressed_entries]

    def get_entries_by_category(self, category: str) -> List[CompressedEntry]:
        keys = self._category_index.get(category, set())
        return [self._compressed_entries[k] for k in keys if k in self._compressed_entries]

    def list_categories(self) -> List[str]:
        return list(self._category_index.keys())

    def _get_compressible_keys(self) -> List[str]:
        now = datetime.utcnow()
        compressible: List[str] = []
        with self._lock:
            for key, comp_entry in self._compressed_entries.items():
                if comp_entry.state != CompressionState.ORIGINAL:
                    continue
                age = (now - comp_entry.created_at).total_seconds()
                if age >= self._compression_config.compress_after_seconds:
                    compressible.append(key)
                elif comp_entry.original_size >= self._compression_config.compression_threshold_bytes:
                    compressible.append(key)
        return compressible

    def _update_stats_ratio(self) -> None:
        if self._stats.total_original_bytes > 0:
            self._stats.avg_compression_ratio = (
                self._stats.total_compressed_bytes / self._stats.total_original_bytes
            )
        total = (
            self._stats.original_entries
            + self._stats.compressed_entries
            + self._stats.archived_entries
            + self._stats.total_entries
            - self._stats.total_entries
        )

    def _compute_stats(self) -> MemoryStats:
        stats = MemoryStats()
        stats.total_entries = len(self._compressed_entries)
        stats.entries_by_type = {
            cat: len(keys) for cat, keys in self._category_index.items()
        }
        stats.total_size_bytes = self._stats.total_original_bytes
        return stats

    def get_efficiency_report(self) -> Dict[str, Any]:
        report = self._stats.to_dict()
        report["method"] = self._compression_config.method.value
        report["compress_after_seconds"] = self._compression_config.compress_after_seconds
        report["entries_by_state"] = {
            state.value: len(self._state_index.get(state, set()))
            for state in CompressionState
        }
        report["entries_by_category"] = {
            cat: len(keys) for cat, keys in self._category_index.items()
        }
        if self._stats.total_original_bytes > 0:
            report["estimated_savings_pct"] = round(
                self._stats.overall_savings_pct, 2
            )
        else:
            report["estimated_savings_pct"] = 0.0
        return report

    def to_dict(self) -> Dict[str, Any]:
        base = super().to_dict()
        base["compressed_entries"] = {
            k: e.to_dict() for k, e in self._compressed_entries.items()
        }
        base["compression_stats"] = self._stats.to_dict()
        base["compression_config"] = {
            "method": self._compression_config.method.value,
            "compress_after_seconds": self._compression_config.compress_after_seconds,
        }
        return base

    def __repr__(self) -> str:
        return (
            f"CompressedMemory("
            f"total={self._stats.total_entries}, "
            f"original={self._stats.original_entries}, "
            f"compressed={self._stats.compressed_entries}, "
            f"savings={self._stats.overall_savings_pct:.1f}%)"
        )
