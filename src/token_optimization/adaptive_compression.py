"""Adaptive compression for the Multi-Agent Engineering System.

Provides context-aware compression that adjusts aggressiveness based
on content importance, quality preservation, and content-type detection.
"""

from __future__ import annotations

import logging
import math
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class ContentType(Enum):
    """Detected content types for compression strategy selection."""

    CODE = "code"
    TECHNICAL = "technical"
    NARRATIVE = "narrative"
    CONVERSATIONAL = "conversational"
    DATA = "data"
    INSTRUCTION = "instruction"
    MIXED = "mixed"
    UNKNOWN = "unknown"


class CompressionLevel(Enum):
    """Compression aggressiveness levels."""

    NONE = "none"
    MINIMAL = "minimal"
    MODERATE = "moderate"
    AGGRESSIVE = "aggressive"
    MAXIMUM = "maximum"


@dataclass
class ContentAnalysis:
    """Analysis of content characteristics for adaptive compression."""

    content_type: ContentType
    importance_score: float  # 0.0 to 1.0
    complexity_score: float  # 0.0 to 1.0
    information_density: float  # 0.0 to 1.0
    has_code: bool
    has_structured_data: bool
    has_headers: bool
    word_count: int
    sentence_count: int
    avg_sentence_length: float
    keyword_density: float
    technical_term_ratio: float


@dataclass
class AdaptiveResult:
    """Result of adaptive compression."""

    original_text: str
    compressed_text: str
    original_tokens: int
    compressed_tokens: int
    content_analysis: ContentAnalysis
    compression_level: CompressionLevel
    quality_score: float  # 0.0 to 1.0
    strategy_used: str
    timestamp: datetime = field(default_factory=datetime.utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def tokens_saved(self) -> int:
        return self.original_tokens - self.compressed_tokens

    @property
    def compression_ratio(self) -> float:
        if self.original_tokens == 0:
            return 1.0
        return self.compressed_tokens / self.original_tokens

    @property
    def percentage_saved(self) -> float:
        if self.original_tokens == 0:
            return 0.0
        return (self.tokens_saved / self.original_tokens) * 100


@dataclass
class AdaptiveStats:
    """Aggregate adaptive compression statistics."""

    total_operations: int = 0
    total_original_tokens: int = 0
    total_compressed_tokens: int = 0
    avg_compression_ratio: float = 0.0
    avg_quality_score: float = 0.0
    content_type_counts: Dict[str, int] = field(default_factory=dict)
    compression_level_counts: Dict[str, int] = field(default_factory=dict)
    quality_rejections: int = 0

    @property
    def overall_savings_pct(self) -> float:
        if self.total_original_tokens == 0:
            return 0.0
        return (
            (self.total_original_tokens - self.total_compressed_tokens)
            / self.total_original_tokens
            * 100
        )


# Technical terms that indicate high-importance content
TECHNICAL_TERMS: set[str] = {
    "api", "sdk", "endpoint", "authentication", "authorization",
    "encryption", "decryption", "certificate", "protocol", "algorithm",
    "database", "query", "index", "transaction", "rollback",
    "microservice", "container", "kubernetes", "docker", "pipeline",
    "regex", "tokenization", "serialization", "deserialization",
    "concurrency", "threading", "async", "await", "callback",
    "compiler", "runtime", "debugger", "profiler", "benchmark",
    "vulnerability", "exploit", "payload", "injection", "overflow",
    "boolean", "integer", "string", "array", "dictionary",
    "function", "method", "class", "interface", "module",
}

# Importance keywords that suggest content should be preserved
IMPORTANCE_KEYWORDS: set[str] = {
    "critical", "important", "must", "required", "mandatory",
    "error", "bug", "fix", "security", "vulnerability",
    "deadline", "urgent", "priority", "decision", "conclusion",
    "action", "result", "finding", "issue", "problem",
    "solution", "recommendation", "warning", "note", "definition",
    "step", "procedure", "instruction", "rule", "constraint",
}


class AdaptiveCompressor:
    """Context-aware adaptive compressor that adjusts compression based
    on content importance, type, and available budget.

    Features:
    - Content type detection (code, technical, narrative, etc.)
    - Importance scoring based on keywords and structure
    - Quality preservation with rollback on degradation
    - Multiple compression strategies per content type
    - Thread-safe operation

    Thread-safe: all operations are protected by a reentrant lock.
    """

    def __init__(
        self,
        quality_threshold: float = 0.7,
        min_compression_ratio: float = 0.2,
        max_compression_ratio: float = 0.95,
        importance_keywords: Optional[set[str]] = None,
        token_counter: Optional[Callable[[str], int]] = None,
    ) -> None:
        self._quality_threshold = quality_threshold
        self._min_ratio = min_compression_ratio
        self._max_ratio = max_compression_ratio
        self._importance_keywords = importance_keywords or IMPORTANCE_KEYWORDS
        self._token_counter = token_counter or self._default_token_count

        self._lock = threading.RLock()
        self._stats = AdaptiveStats()
        self._history: deque[AdaptiveResult] = deque(maxlen=1000)

        logger.info(
            "AdaptiveCompressor initialized (quality=%.2f, min_ratio=%.2f, max_ratio=%.2f)",
            self._quality_threshold,
            self._min_ratio,
            self._max_ratio,
        )

    # ---- Configuration ----

    def set_quality_threshold(self, threshold: float) -> None:
        """Set the minimum quality score for compressed output."""
        with self._lock:
            self._quality_threshold = max(0.0, min(1.0, threshold))
        logger.info("Quality threshold set to %.2f", self._quality_threshold)

    def set_importance_keywords(self, keywords: set[str]) -> None:
        """Update the set of importance keywords."""
        with self._lock:
            self._importance_keywords = set(keywords)
        logger.info("Importance keywords updated (%d keywords)", len(keywords))

    def set_token_counter(self, counter: Callable[[str], int]) -> None:
        """Set a custom token counting function."""
        self._token_counter = counter

    # ---- Core compression ----

    def compress(
        self,
        text: str,
        context: Optional[str] = None,
        target_tokens: Optional[int] = None,
        max_ratio: Optional[float] = None,
    ) -> AdaptiveResult:
        """Compress *text* adaptively based on content analysis.

        Args:
            text: The input text to compress.
            context: Optional surrounding context for importance assessment.
            target_tokens: Optional target token count (overrides ratio).
            max_ratio: Optional maximum compression ratio override.

        Returns:
            AdaptiveResult with compressed output and quality metrics.
        """
        original_tokens = self._token_count(text)

        # Analyze content
        analysis = self._analyze_content(text, context)

        # Select compression level based on analysis
        level = self._select_compression_level(
            analysis, target_tokens, original_tokens
        )

        # Determine effective ratio
        effective_ratio = self._determine_ratio(
            analysis, level, target_tokens, original_tokens, max_ratio
        )

        # Apply compression
        compressed = self._apply_compression(text, analysis, effective_ratio, level)
        compressed_tokens = self._token_count(compressed)

        # Quality check
        quality_score = self._assess_quality(text, compressed, analysis)

        # Rollback if quality too low
        final_text = compressed
        final_tokens = compressed_tokens
        strategy_used = f"{level.value}_{analysis.content_type.value}"

        if quality_score < self._quality_threshold and level != CompressionLevel.NONE:
            # Retry with less aggressive compression
            retry_ratio = min(1.0, effective_ratio + 0.2)
            final_text = self._apply_compression(text, analysis, retry_ratio, CompressionLevel.MINIMAL)
            final_tokens = self._token_count(final_text)
            quality_score = self._assess_quality(text, final_text, analysis)
            strategy_used = f"retry_minimal_{analysis.content_type.value}"

            if quality_score < self._quality_threshold:
                # Give up on compression
                final_text = text
                final_tokens = original_tokens
                quality_score = 1.0
                strategy_used = f"fallback_none_{analysis.content_type.value}"
                with self._lock:
                    self._stats.quality_rejections += 1

        result = AdaptiveResult(
            original_text=text,
            compressed_text=final_text,
            original_tokens=original_tokens,
            compressed_tokens=final_tokens,
            content_analysis=analysis,
            compression_level=level,
            quality_score=quality_score,
            strategy_used=strategy_used,
            metadata={
                "target_tokens": target_tokens,
                "effective_ratio": effective_ratio,
                "retried": quality_score < self._quality_threshold,
            },
        )

        with self._lock:
            self._history.append(result)
            self._stats.total_operations += 1
            self._stats.total_original_tokens += original_tokens
            self._stats.total_compressed_tokens += final_tokens
            self._stats.avg_compression_ratio = (
                self._stats.total_compressed_tokens / self._stats.total_original_tokens
                if self._stats.total_original_tokens > 0
                else 1.0
            )
            self._stats.avg_quality_score = (
                (self._stats.avg_quality_score * (self._stats.total_operations - 1) + quality_score)
                / self._stats.total_operations
            )
            ct = analysis.content_type.value
            self._stats.content_type_counts[ct] = (
                self._stats.content_type_counts.get(ct, 0) + 1
            )
            lv = level.value
            self._stats.compression_level_counts[lv] = (
                self._stats.compression_level_counts.get(lv, 0) + 1
            )

        logger.info(
            "Adaptive compressed: %d -> %d tokens (%.0f%% saved) level=%s type=%s quality=%.2f",
            original_tokens,
            final_tokens,
            result.percentage_saved,
            level.value,
            analysis.content_type.value,
            quality_score,
        )
        return result

    def compress_conversation(
        self,
        messages: List[Dict[str, str]],
        budget: int,
        preserve_system: bool = True,
        preserve_last_n: int = 2,
    ) -> List[Dict[str, str]]:
        """Compress a conversation to fit within *budget* tokens.

        Preserves system messages and the last N user messages at full
        fidelity, compressing older messages adaptively.
        """
        system_msgs: List[Dict[str, str]] = []
        other_msgs: List[Dict[str, str]] = []
        for msg in messages:
            if preserve_system and msg.get("role") == "system":
                system_msgs.append(msg)
            else:
                other_msgs.append(msg)

        system_tokens = sum(self._token_count(m.get("content", "")) + 4 for m in system_msgs)
        remaining_budget = budget - system_tokens

        if remaining_budget <= 0 or not other_msgs:
            return system_msgs

        total_other_tokens = sum(
            self._token_count(m.get("content", "")) + 4 for m in other_msgs
        )

        if total_other_tokens <= remaining_budget:
            return messages

        # Split into head (compressible) and tail (preserved)
        if len(other_msgs) <= preserve_last_n:
            head: List[Dict[str, str]] = []
            tail = other_msgs
        else:
            head = other_msgs[:-preserve_last_n]
            tail = other_msgs[-preserve_last_n:]

        tail_tokens = sum(self._token_count(m.get("content", "")) + 4 for m in tail)
        head_budget = remaining_budget - tail_tokens

        if head_budget <= 0:
            # Compress tail as well
            combined = "\n".join(
                f"[{m.get('role', 'user')}]: {m.get('content', '')}" for m in other_msgs
            )
            result = self.compress(combined, target_tokens=remaining_budget)
            compressed_msgs = self._split_compressed_to_messages(result.compressed_text)
            return system_msgs + compressed_msgs

        # Compress head
        combined_head = "\n".join(
            f"[{m.get('role', 'user')}]: {m.get('content', '')}" for m in head
        )
        head_result = self.compress(combined_head, target_tokens=head_budget)
        compressed_head = self._split_compressed_to_messages(head_result.compressed_text)

        return system_msgs + compressed_head + tail

    # ---- Content analysis ----

    def _analyze_content(
        self, text: str, context: Optional[str] = None
    ) -> ContentAnalysis:
        """Analyze content characteristics for adaptive compression."""
        if not text.strip():
            return ContentAnalysis(
                content_type=ContentType.UNKNOWN,
                importance_score=0.0,
                complexity_score=0.0,
                information_density=0.0,
                has_code=False,
                has_structured_data=False,
                has_headers=False,
                word_count=0,
                sentence_count=0,
                avg_sentence_length=0.0,
                keyword_density=0.0,
                technical_term_ratio=0.0,
            )

        words = text.split()
        word_count = len(words)
        sentences = self._split_sentences(text)
        sentence_count = len(sentences)
        avg_sentence_len = word_count / sentence_count if sentence_count > 0 else 0

        # Detect code
        has_code = bool(re.search(r"```|def |class |function |import |from |const |let |var ", text))

        # Detect structured data
        has_structured = bool(re.search(r"\|.*\||^\s*[-*]\s|^\s*\d+[.)]\s", text, re.MULTILINE))

        # Detect headers
        has_headers = bool(re.search(r"^#{1,6}\s|^[A-Z][^.!?]*:$", text, re.MULTILINE))

        # Technical term ratio
        words_lower = set(w.lower() for w in words)
        tech_hits = len(words_lower & TECHNICAL_TERMS)
        tech_ratio = tech_hits / word_count if word_count > 0 else 0.0

        # Keyword density
        keyword_hits = sum(1 for w in words if w.lower() in self._importance_keywords)
        keyword_density = keyword_hits / word_count if word_count > 0 else 0.0

        # Information density (unique words / total words)
        unique_ratio = len(words_lower) / word_count if word_count > 0 else 0.0

        # Complexity score
        long_sentences = sum(1 for s in sentences if len(s.split()) > 20)
        complexity = min(1.0, (
            tech_ratio * 0.3
            + (long_sentences / sentence_count if sentence_count > 0 else 0) * 0.3
            + (1.0 - unique_ratio) * 0.2
            + (1.0 if has_code else 0.0) * 0.2
        ))

        # Content type detection
        content_type = self._detect_content_type(
            text, has_code, has_structured, has_headers,
            tech_ratio, keyword_density, avg_sentence_len
        )

        # Importance score
        importance = self._compute_importance(
            content_type, keyword_density, tech_ratio,
            has_code, has_structured, has_headers, context
        )

        return ContentAnalysis(
            content_type=content_type,
            importance_score=importance,
            complexity_score=complexity,
            information_density=unique_ratio,
            has_code=has_code,
            has_structured_data=has_structured,
            has_headers=has_headers,
            word_count=word_count,
            sentence_count=sentence_count,
            avg_sentence_length=avg_sentence_len,
            keyword_density=keyword_density,
            technical_term_ratio=tech_ratio,
        )

    def _detect_content_type(
        self,
        text: str,
        has_code: bool,
        has_structured: bool,
        has_headers: bool,
        tech_ratio: float,
        keyword_density: float,
        avg_sentence_len: float,
    ) -> ContentType:
        """Detect the primary content type."""
        if has_code:
            return ContentType.CODE

        if tech_ratio > 0.1:
            return ContentType.TECHNICAL

        if has_structured and has_headers:
            return ContentType.INSTRUCTION

        if avg_sentence_len > 20:
            return ContentType.NARRATIVE

        if keyword_density > 0.05:
            return ContentType.CONVERSATIONAL

        if has_structured:
            return ContentType.DATA

        if has_headers:
            return ContentType.INSTRUCTION

        return ContentType.MIXED

    def _compute_importance(
        self,
        content_type: ContentType,
        keyword_density: float,
        tech_ratio: float,
        has_code: bool,
        has_structured: bool,
        has_headers: bool,
        context: Optional[str],
    ) -> float:
        """Compute content importance score (0.0 to 1.0)."""
        score = 0.3  # base

        # Content type adjustments
        type_bonus = {
            ContentType.CODE: 0.3,
            ContentType.TECHNICAL: 0.25,
            ContentType.INSTRUCTION: 0.2,
            ContentType.DATA: 0.15,
            ContentType.NARRATIVE: 0.05,
            ContentType.CONVERSATIONAL: 0.0,
            ContentType.MIXED: 0.1,
            ContentType.UNKNOWN: 0.05,
        }
        score += type_bonus.get(content_type, 0.0)

        # Keyword density bonus
        score += keyword_density * 2.0

        # Technical term bonus
        score += tech_ratio * 1.5

        # Structure bonus
        if has_code:
            score += 0.1
        if has_structured:
            score += 0.05
        if has_headers:
            score += 0.05

        # Context relevance
        if context:
            context_words = set(context.lower().split())
            text_words = set(TECHNICAL_TERMS)
            overlap = len(context_words & text_words)
            if overlap > 0:
                score += min(0.1, overlap * 0.02)

        return max(0.0, min(1.0, score))

    # ---- Compression level selection ----

    def _select_compression_level(
        self,
        analysis: ContentAnalysis,
        target_tokens: Optional[int],
        original_tokens: int,
    ) -> CompressionLevel:
        """Select compression level based on content analysis."""
        if target_tokens is not None and original_tokens > 0:
            required_ratio = target_tokens / original_tokens
            if required_ratio >= 0.9:
                return CompressionLevel.NONE
            if required_ratio >= 0.7:
                return CompressionLevel.MINIMAL
            if required_ratio >= 0.5:
                return CompressionLevel.MODERATE
            if required_ratio >= 0.3:
                return CompressionLevel.AGGRESSIVE
            return CompressionLevel.MAXIMUM

        # Base selection on importance
        importance = analysis.importance_score

        if importance > 0.8:
            return CompressionLevel.MINIMAL
        if importance > 0.6:
            return CompressionLevel.MODERATE
        if importance > 0.4:
            return CompressionLevel.AGGRESSIVE
        return CompressionLevel.MAXIMUM

    def _determine_ratio(
        self,
        analysis: ContentAnalysis,
        level: CompressionLevel,
        target_tokens: Optional[int],
        original_tokens: int,
        max_ratio: Optional[float],
    ) -> float:
        """Determine the effective compression ratio."""
        if target_tokens is not None and original_tokens > 0:
            return max(self._min_ratio, min(self._max_ratio, target_tokens / original_tokens))

        level_ratios = {
            CompressionLevel.NONE: 1.0,
            CompressionLevel.MINIMAL: 0.85,
            CompressionLevel.MODERATE: 0.6,
            CompressionLevel.AGGRESSIVE: 0.4,
            CompressionLevel.MAXIMUM: 0.25,
        }

        ratio = level_ratios.get(level, 0.5)

        # Adjust for content type
        if analysis.content_type == ContentType.CODE:
            ratio = min(1.0, ratio + 0.2)  # Less aggressive on code
        elif analysis.content_type == ContentType.NARRATIVE:
            ratio = max(0.2, ratio - 0.1)  # More aggressive on narrative

        if max_ratio is not None:
            ratio = min(ratio, max_ratio)

        return max(self._min_ratio, min(self._max_ratio, ratio))

    # ---- Compression application ----

    def _apply_compression(
        self,
        text: str,
        analysis: ContentAnalysis,
        ratio: float,
        level: CompressionLevel,
    ) -> str:
        """Apply compression based on content type and ratio."""
        if level == CompressionLevel.NONE or ratio >= 0.95:
            return text

        if analysis.content_type == ContentType.CODE:
            return self._compress_code(text, ratio)
        elif analysis.content_type == ContentType.NARRATIVE:
            return self._compress_narrative(text, ratio)
        elif analysis.content_type == ContentType.INSTRUCTION:
            return self._compress_instructions(text, ratio)
        elif analysis.content_type == ContentType.DATA:
            return self._compress_data(text, ratio)
        elif analysis.content_type == ContentType.TECHNICAL:
            return self._compress_technical(text, ratio)
        else:
            return self._compress_generic(text, ratio)

    def _compress_code(self, text: str, ratio: float) -> str:
        """Compress code by removing comments and blank lines."""
        lines = text.split("\n")
        compressed: List[str] = []
        in_code_block = False

        for line in lines:
            stripped = line.strip()

            # Track code blocks
            if stripped.startswith("```"):
                in_code_block = not in_code_block
                compressed.append(line)
                continue

            if in_code_block:
                # Inside code: remove comments and blank lines
                if not stripped:
                    continue
                if stripped.startswith("#") or stripped.startswith("//"):
                    continue
                if stripped.startswith("/*") or stripped.startswith("*"):
                    continue
                compressed.append(line)
            else:
                # Outside code: apply standard compression
                if not stripped and ratio < 0.7:
                    continue
                compressed.append(line)

        result = "\n".join(compressed)
        if ratio < 0.5:
            # Further compress: remove docstrings
            result = re.sub(r'"""[\s\S]*?"""', '"""..."""', result)
            result = re.sub(r"'''[\s\S]*?'''", "'''...'''", result)
        return result

    def _compress_narrative(self, text: str, ratio: float) -> str:
        """Compress narrative text by keeping key sentences."""
        sentences = self._split_sentences(text)
        if not sentences:
            return text

        target_count = max(1, int(len(sentences) * ratio))

        # Score sentences
        scored: List[Tuple[int, float]] = []
        for i, sent in enumerate(sentences):
            score = 0.0
            words = sent.split()
            # Position score (earlier = more important)
            score += 1.0 / (1.0 + i * 0.1)
            # Length score (moderate length preferred)
            word_count = len(words)
            if 5 < word_count < 30:
                score += 0.3
            # Keyword score
            keyword_hits = sum(1 for w in words if w.lower() in self._importance_keywords)
            score += keyword_hits * 0.2
            scored.append((i, score))

        scored.sort(key=lambda x: x[1], reverse=True)
        selected = sorted(idx for idx, _ in scored[:target_count])
        return " ".join(sentences[i] for i in selected)

    def _compress_instructions(self, text: str, ratio: float) -> str:
        """Compress instructions by keeping headers and key points."""
        lines = text.split("\n")
        compressed: List[str] = []

        for line in lines:
            stripped = line.strip()
            if not stripped:
                if ratio < 0.7:
                    continue
                compressed.append("")
                continue

            # Always keep headers
            if re.match(r"^#{1,6}\s", stripped) or re.match(r"^[A-Z][^.!?]*:$", stripped):
                compressed.append(line)
                continue

            # Always keep list items with keywords
            if re.match(r"^\s*[-*•]\s|^\s*\d+[.)]\s", stripped):
                keyword_hits = sum(1 for w in stripped.split() if w.lower() in self._importance_keywords)
                if keyword_hits > 0 or ratio > 0.5:
                    compressed.append(line)
                continue

            # For regular text, keep based on ratio
            if ratio >= 0.7:
                compressed.append(line)
            elif ratio >= 0.4:
                # Keep shorter lines
                if len(stripped.split()) < 15:
                    compressed.append(line)

        return "\n".join(compressed)

    def _compress_data(self, text: str, ratio: float) -> str:
        """Compress structured data by keeping essential rows/columns."""
        lines = text.split("\n")
        if not lines:
            return text

        # Keep header and first N data rows
        header = lines[0] if lines[0].strip() else ""
        data_lines = [l for l in lines[1:] if l.strip()]

        target_data = max(1, int(len(data_lines) * ratio))
        kept_data = data_lines[:target_data]

        result_lines = [l for l in [header] + kept_data if l]
        if len(data_lines) > target_data:
            result_lines.append(f"... ({len(data_lines) - target_data} rows omitted)")

        return "\n".join(result_lines)

    def _compress_technical(self, text: str, ratio: float) -> str:
        """Compress technical content preserving definitions and key facts."""
        sentences = self._split_sentences(text)
        if not sentences:
            return text

        target_count = max(1, int(len(sentences) * ratio))
        scored: List[Tuple[int, float]] = []

        for i, sent in enumerate(sentences):
            score = 0.0
            words = sent.lower().split()
            # Technical term density
            tech_hits = sum(1 for w in words if w in TECHNICAL_TERMS)
            score += tech_hits * 0.3
            # Definition detection
            if ":" in sent or "is defined as" in sent.lower() or "means" in sent.lower():
                score += 0.5
            # Importance keywords
            keyword_hits = sum(1 for w in words if w in self._importance_keywords)
            score += keyword_hits * 0.2
            scored.append((i, score))

        scored.sort(key=lambda x: x[1], reverse=True)
        selected = sorted(idx for idx, _ in scored[:target_count])
        return " ".join(sentences[i] for i in selected)

    def _compress_generic(self, text: str, ratio: float) -> str:
        """Generic compression using extractive summarization."""
        sentences = self._split_sentences(text)
        if not sentences:
            return text

        target_count = max(1, int(len(sentences) * ratio))

        # Simple TF scoring
        word_freq: Dict[str, int] = {}
        for sent in sentences:
            for w in sent.lower().split():
                word_freq[w] = word_freq.get(w, 0) + 1

        scored: List[Tuple[int, float]] = []
        for i, sent in enumerate(sentences):
            words = sent.lower().split()
            score = sum(word_freq.get(w, 0) for w in words) / max(len(words), 1)
            # Position bonus
            score *= 1.0 + 0.1 / (1.0 + i)
            scored.append((i, score))

        scored.sort(key=lambda x: x[1], reverse=True)
        selected = sorted(idx for idx, _ in scored[:target_count])
        return " ".join(sentences[i] for i in selected)

    # ---- Quality assessment ----

    def _assess_quality(
        self,
        original: str,
        compressed: str,
        analysis: ContentAnalysis,
    ) -> float:
        """Assess the quality of compressed output (0.0 to 1.0)."""
        if not compressed.strip():
            return 0.0

        quality = 1.0

        # Length penalty (too short is bad)
        orig_words = len(original.split())
        comp_words = len(compressed.split())
        if orig_words > 0:
            word_ratio = comp_words / orig_words
            if word_ratio < 0.1:
                quality *= 0.3
            elif word_ratio < 0.2:
                quality *= 0.6

        # Key term preservation
        orig_terms = set(w.lower() for w in original.split() if w.lower() in TECHNICAL_TERMS)
        comp_terms = set(w.lower() for w in compressed.split() if w.lower() in TECHNICAL_TERMS)
        if orig_terms:
            term_preservation = len(orig_terms & comp_terms) / len(orig_terms)
            quality *= 0.5 + 0.5 * term_preservation

        # Structure preservation
        if analysis.has_headers:
            orig_headers = len(re.findall(r"^#{1,6}\s", original, re.MULTILINE))
            comp_headers = len(re.findall(r"^#{1,6}\s", compressed, re.MULTILINE))
            if orig_headers > 0:
                header_preservation = min(1.0, comp_headers / orig_headers)
                quality *= 0.7 + 0.3 * header_preservation

        # Coherence check (sentence count ratio)
        orig_sents = len(self._split_sentences(original))
        comp_sents = len(self._split_sentences(compressed))
        if orig_sents > 0:
            sent_ratio = comp_sents / orig_sents
            if sent_ratio < 0.05:
                quality *= 0.5

        return max(0.0, min(1.0, quality))

    # ---- Helpers ----

    def _split_sentences(self, text: str) -> List[str]:
        """Split text into sentences."""
        raw = re.split(r"(?<=[.!?])\s+", text.strip())
        return [s.strip() for s in raw if s.strip()]

    def _split_compressed_to_messages(self, text: str) -> List[Dict[str, str]]:
        """Split compressed text back into message format."""
        messages: List[Dict[str, str]] = []
        for line in text.split("\n"):
            line = line.strip()
            if not line:
                continue
            role_match = re.match(r"^\[(\w+)\]:\s*(.*)", line, re.DOTALL)
            if role_match:
                messages.append({
                    "role": role_match.group(1),
                    "content": role_match.group(2),
                })
            else:
                messages.append({"role": "user", "content": line})
        return messages

    def _token_count(self, text: str) -> int:
        """Count tokens using the configured counter."""
        if self._token_counter:
            try:
                return self._token_counter(text)
            except Exception:
                pass
        return self._default_token_count(text)

    @staticmethod
    def _default_token_count(text: str) -> int:
        """Heuristic token count."""
        if not text:
            return 0
        char_based = len(text) / 3.8
        word_based = len(text.split()) * 1.3
        return max(1, int((char_based + word_based) / 2))

    # ---- Stats and history ----

    def get_stats(self) -> AdaptiveStats:
        """Return aggregate compression statistics."""
        with self._lock:
            return AdaptiveStats(
                total_operations=self._stats.total_operations,
                total_original_tokens=self._stats.total_original_tokens,
                total_compressed_tokens=self._stats.total_compressed_tokens,
                avg_compression_ratio=self._stats.avg_compression_ratio,
                avg_quality_score=self._stats.avg_quality_score,
                content_type_counts=dict(self._stats.content_type_counts),
                compression_level_counts=dict(self._stats.compression_level_counts),
                quality_rejections=self._stats.quality_rejections,
            )

    def get_history(self, limit: int = 50) -> List[AdaptiveResult]:
        """Return recent compression results."""
        with self._lock:
            return list(reversed(list(self._history)[-limit:]))
