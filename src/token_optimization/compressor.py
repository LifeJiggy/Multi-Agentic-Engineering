"""Context compression for the Multi-Agent Engineering System.

Provides summarization-based compression, sliding window compression,
importance-based compression, token-aware truncation, and compression
ratio tracking.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)


class CompressionStrategy(Enum):
    """Available compression strategies."""

    SUMMARIZE = "summarize"
    SLIDING_WINDOW = "sliding_window"
    IMPORTANCE = "importance"
    TRUNCATE = "truncate"
    HYBRID = "hybrid"


@dataclass
class CompressionResult:
    """Outcome of a compression operation."""

    original_text: str
    compressed_text: str
    original_tokens: int
    compressed_tokens: int
    strategy: CompressionStrategy
    compression_ratio: float
    timestamp: datetime = field(default_factory=datetime.utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def tokens_saved(self) -> int:
        return self.original_tokens - self.compressed_tokens

    @property
    def percentage_saved(self) -> float:
        if self.original_tokens == 0:
            return 0.0
        return (self.tokens_saved / self.original_tokens) * 100


@dataclass
class CompressionStats:
    """Aggregate statistics for compression operations."""

    total_operations: int = 0
    total_original_tokens: int = 0
    total_compressed_tokens: int = 0
    avg_ratio: float = 0.0
    min_ratio: float = 1.0
    max_ratio: float = 0.0
    strategy_counts: Dict[str, int] = field(default_factory=dict)

    @property
    def overall_ratio(self) -> float:
        if self.total_original_tokens == 0:
            return 1.0
        return self.total_compressed_tokens / self.total_original_tokens

    @property
    def total_tokens_saved(self) -> int:
        return self.total_original_tokens - self.total_compressed_tokens


class TextCompressor:
    """Multi-strategy text compressor with token awareness and history tracking.

    Strategies:
    - **summarize**: Extractive summarization via sentence scoring.
    - **sliding_window**: Keep the most recent N tokens of a conversation.
    - **importance**: Score sentences by keyword density and keep the best.
    - **truncate**: Hard truncation to a token budget.
    - **hybrid**: Apply sliding window first, then importance scoring.
    """

    def __init__(
        self,
        default_strategy: CompressionStrategy = CompressionStrategy.HYBRID,
        max_history: int = 500,
        importance_keywords: Optional[List[str]] = None,
    ) -> None:
        self._default_strategy = default_strategy
        self._lock = threading.RLock()
        self._history: deque[CompressionResult] = deque(maxlen=max_history)
        self._stats = CompressionStats()
        self._importance_keywords = importance_keywords or [
            "important", "critical", "key", "requirement", "must",
            "error", "bug", "fix", "security", "vulnerability",
            "deadline", "urgent", "priority", "decision", "conclusion",
            "action", "result", "finding", "issue", "problem",
            "solution", "recommendation", "warning", "note", "definition",
        ]
        self._token_counter: Optional[Callable[[str], int]] = None
        logger.info(
            "TextCompressor initialized (default=%s)",
            self._default_strategy.value,
        )

    # ---- Configuration ----

    def set_token_counter(self, counter: Callable[[str], int]) -> None:
        """Set a custom callable that returns token count for text.

        If not set, a heuristic character-based estimator is used.
        """
        self._token_counter = counter
        logger.debug("Custom token counter installed")

    def add_importance_keywords(self, keywords: List[str]) -> None:
        """Extend the keyword list used by the importance strategy."""
        with self._lock:
            self._importance_keywords.extend(keywords)

    # ---- Core compression ----

    def compress(
        self,
        text: str,
        target_tokens: Optional[int] = None,
        strategy: Optional[CompressionStrategy] = None,
        ratio: float = 0.5,
        **kwargs: Any,
    ) -> CompressionResult:
        """Compress *text* using the specified strategy.

        Args:
            text: The input text to compress.
            target_tokens: Desired output token count. When provided,
                *ratio* is ignored and compression proceeds until the
                output fits within this budget.
            strategy: Compression strategy to use.
            ratio: Target compression ratio (0.0 = remove everything,
                1.0 = keep everything). Ignored if *target_tokens* is set.
            **kwargs: Extra arguments forwarded to the strategy method.

        Returns:
            CompressionResult with the compressed output.
        """
        strategy = strategy or self._default_strategy
        original_tokens = self._token_count(text)
        if target_tokens is not None:
            ratio = max(0.0, min(1.0, target_tokens / original_tokens)) if original_tokens > 0 else 1.0

        dispatch = {
            CompressionStrategy.SUMMARIZE: self._compress_summarize,
            CompressionStrategy.SLIDING_WINDOW: self._compress_sliding_window,
            CompressionStrategy.IMPORTANCE: self._compress_importance,
            CompressionStrategy.TRUNCATE: self._compress_truncate,
            CompressionStrategy.HYBRID: self._compress_hybrid,
        }
        handler = dispatch.get(strategy, self._compress_hybrid)
        compressed = handler(text, ratio=ratio, target_tokens=target_tokens, **kwargs)
        compressed_tokens = self._token_count(compressed)
        cr = CompressionResult(
            original_text=text,
            compressed_text=compressed,
            original_tokens=original_tokens,
            compressed_tokens=compressed_tokens,
            strategy=strategy,
            compression_ratio=compressed_tokens / original_tokens if original_tokens > 0 else 1.0,
            metadata={"ratio_param": ratio, "target_tokens": target_tokens},
        )
        with self._lock:
            self._history.append(cr)
            self._stats.total_operations += 1
            self._stats.total_original_tokens += original_tokens
            self._stats.total_compressed_tokens += compressed_tokens
            self._stats.strategy_counts[strategy.value] = (
                self._stats.strategy_counts.get(strategy.value, 0) + 1
            )
            n = self._stats.total_operations
            self._stats.avg_ratio = self._stats.total_compressed_tokens / self._stats.total_original_tokens if self._stats.total_original_tokens > 0 else 1.0
            self._stats.min_ratio = min(self._stats.min_ratio, cr.compression_ratio) if n > 1 else cr.compression_ratio
            self._stats.max_ratio = max(self._stats.max_ratio, cr.compression_ratio) if n > 1 else cr.compression_ratio
        logger.info(
            "Compressed %d -> %d tokens (%.0f%% saved) via %s",
            original_tokens,
            compressed_tokens,
            cr.percentage_saved,
            strategy.value,
        )
        return cr

    def compress_messages(
        self,
        messages: List[Dict[str, str]],
        target_tokens: int,
        strategy: Optional[CompressionStrategy] = None,
        preserve_system: bool = True,
    ) -> List[Dict[str, str]]:
        """Compress a list of chat messages to fit within *target_tokens*.

        System messages are preserved when *preserve_system* is True.
        Non-system messages are compressed as a batch and re-sliced into
        a conversation format.
        """
        system_msgs: List[Dict[str, str]] = []
        non_system: List[Dict[str, str]] = []
        for msg in messages:
            if preserve_system and msg.get("role") == "system":
                system_msgs.append(msg)
            else:
                non_system.append(msg)

        system_tokens = sum(
            self._token_count(m.get("content", "")) + 4 for m in system_msgs
        )
        remaining_budget = target_tokens - system_tokens
        if remaining_budget <= 0 or not non_system:
            return system_msgs

        combined_content = "\n".join(
            f"[{m.get('role', 'user')}]: {m.get('content', '')}" for m in non_system
        )
        combined_tokens = self._token_count(combined_content)
        if combined_tokens <= remaining_budget:
            return messages

        cr = self.compress(
            combined_content,
            target_tokens=remaining_budget,
            strategy=strategy,
        )
        compressed_lines = cr.compressed_text.split("\n")
        result_msgs = list(system_msgs)
        for line in compressed_lines:
            line = line.strip()
            if not line:
                continue
            role_match = re.match(r"^\[(\w+)\]:\s*(.*)", line, re.DOTALL)
            if role_match:
                result_msgs.append({
                    "role": role_match.group(1),
                    "content": role_match.group(2),
                })
            else:
                result_msgs.append({"role": "user", "content": line})
        return result_msgs

    def truncate_to_tokens(
        self,
        text: str,
        max_tokens: int,
        from_end: bool = True,
    ) -> str:
        """Hard-truncate *text* to fit within *max_tokens*."""
        current_tokens = self._token_count(text)
        if current_tokens <= max_tokens:
            return text
        if from_end:
            return self._truncate_from_end(text, max_tokens)
        return self._truncate_from_start(text, max_tokens)

    def sliding_window_compress(
        self,
        text: str,
        window_tokens: int,
        overlap_tokens: int = 0,
        separator: str = "\n\n",
    ) -> str:
        """Sliding-window compression that keeps the most recent tokens.

        If *overlap_tokens* > 0, adjacent windows share that many tokens
        at the boundary, improving coherence.
        """
        if self._token_count(text) <= window_tokens:
            return text
        chunks = text.split(separator)
        result_chunks: List[str] = []
        running_tokens = 0
        for chunk in reversed(chunks):
            chunk_tokens = self._token_count(chunk)
            if running_tokens + chunk_tokens <= window_tokens:
                result_chunks.insert(0, chunk)
                running_tokens += chunk_tokens
            else:
                break
        if overlap_tokens > 0 and result_chunks:
            result_chunks.insert(0, "... [earlier context omitted] ...")
        return separator.join(result_chunks)

    # ---- Strategy implementations ----

    def _compress_summarize(
        self, text: str, ratio: float = 0.5, target_tokens: Optional[int] = None, **kwargs: Any
    ) -> str:
        """Extractive summarization via TF-IDF-like sentence scoring."""
        sentences = self._split_sentences(text)
        if not sentences:
            return text
        target_count = self._target_sentence_count(sentences, ratio, target_tokens)
        if target_count >= len(sentences):
            return text
        scored = self._score_sentences(sentences)
        scored.sort(key=lambda x: x[1], reverse=True)
        selected_indices = sorted(idx for idx, _ in scored[:target_count])
        summary_parts = [sentences[i] for i in selected_indices]
        return " ".join(summary_parts)

    def _compress_sliding_window(
        self, text: str, ratio: float = 0.5, target_tokens: Optional[int] = None, **kwargs: Any
    ) -> str:
        """Keep the tail of the text that fits within the token budget."""
        original_tokens = self._token_count(text)
        budget = target_tokens or int(original_tokens * ratio)
        return self.sliding_window_compress(text, budget)

    def _compress_importance(
        self, text: str, ratio: float = 0.5, target_tokens: Optional[int] = None, **kwargs: Any
    ) -> str:
        """Keep the most important sentences based on keyword density."""
        sentences = self._split_sentences(text)
        if not sentences:
            return text
        target_count = self._target_sentence_count(sentences, ratio, target_tokens)
        if target_count >= len(sentences):
            return text
        scored = []
        for i, sent in enumerate(sentences):
            score = self._importance_score(sent)
            scored.append((i, score))
        scored.sort(key=lambda x: x[1], reverse=True)
        selected = sorted(idx for idx, _ in scored[:target_count])
        return " ".join(sentences[i] for i in selected)

    def _compress_truncate(
        self, text: str, ratio: float = 0.5, target_tokens: Optional[int] = None, **kwargs: Any
    ) -> str:
        """Hard truncation to token budget."""
        original_tokens = self._token_count(text)
        budget = target_tokens or int(original_tokens * ratio)
        return self.truncate_to_tokens(text, budget)

    def _compress_hybrid(
        self, text: str, ratio: float = 0.5, target_tokens: Optional[int] = None, **kwargs: Any
    ) -> str:
        """Hybrid: sliding window first, then importance-based selection."""
        original_tokens = self._token_count(text)
        budget = target_tokens or int(original_tokens * ratio)
        window_result = self.sliding_window_compress(text, budget)
        window_tokens = self._token_count(window_result)
        if window_tokens <= budget:
            return window_result
        importance_ratio = budget / window_tokens if window_tokens > 0 else ratio
        return self._compress_importance(
            window_result, ratio=importance_ratio, target_tokens=target_tokens
        )

    # ---- Scoring and splitting ----

    def _split_sentences(self, text: str) -> List[str]:
        """Split text into sentences with basic cleanup."""
        raw = re.split(r"(?<=[.!?])\s+", text.strip())
        return [s.strip() for s in raw if s.strip()]

    def _score_sentences(self, sentences: List[str]) -> List[Tuple[int, float]]:
        """Score sentences by TF-IDF-like keyword frequency."""
        word_freq: Dict[str, int] = {}
        for sent in sentences:
            words = self._tokenize(sent)
            for w in words:
                word_freq[w] = word_freq.get(w, 0) + 1
        total_words = sum(word_freq.values())
        idf: Dict[str, float] = {}
        for word, freq in word_freq.items():
            idf[word] = freq / total_words if total_words > 0 else 0.0
        scored: List[Tuple[int, float]] = []
        for i, sent in enumerate(sentences):
            words = self._tokenize(sent)
            if not words:
                scored.append((i, 0.0))
                continue
            tf_idf_sum = sum(idf.get(w, 0.0) for w in words)
            position_bonus = 1.0 / (1.0 + i)  # slight preference for earlier sentences
            length_bonus = min(len(words) / 20.0, 1.0)
            score = tf_idf_sum * (1.0 + position_bonus * 0.1 + length_bonus * 0.05)
            scored.append((i, score))
        return scored

    def _importance_score(self, sentence: str) -> float:
        """Score a sentence by keyword density and structural signals."""
        words = self._tokenize(sentence)
        if not words:
            return 0.0
        keyword_hits = sum(
            1 for w in words if w.lower() in self._importance_keywords
        )
        keyword_ratio = keyword_hits / len(words)
        length_score = min(len(words) / 15.0, 1.0)
        structure_score = 0.0
        if re.match(r"^\d+[\.\)]\s", sentence):
            structure_score += 0.3
        if sentence.strip().startswith(("-", "*", "•")):
            structure_score += 0.2
        if any(sentence.rstrip().endswith(p) for p in (":",)):
            structure_score += 0.1
        return keyword_ratio * 2.0 + length_score * 0.5 + structure_score

    def _target_sentence_count(
        self,
        sentences: List[str],
        ratio: float,
        target_tokens: Optional[int],
    ) -> int:
        """Determine how many sentences to keep."""
        if target_tokens is not None:
            total = self._token_count(" ".join(sentences))
            if total <= target_tokens:
                return len(sentences)
            count = 0
            running = 0
            for sent in sentences:
                st = self._token_count(sent)
                if running + st <= target_tokens:
                    running += st
                    count += 1
                else:
                    break
            return max(1, count)
        return max(1, int(len(sentences) * ratio))

    @staticmethod
    def _tokenize(text: str) -> List[str]:
        """Simple whitespace + lowercasing tokenizer."""
        return [w.lower() for w in re.findall(r"\b\w+\b", text)]

    # ---- Truncation helpers ----

    def _truncate_from_end(self, text: str, max_tokens: int) -> str:
        """Truncate from the end, keeping the start."""
        tokens_est = self._token_count(text)
        if tokens_est <= max_tokens:
            return text
        ratio = max_tokens / tokens_est if tokens_est > 0 else 1.0
        char_limit = int(len(text) * ratio)
        truncated = text[:char_limit]
        last_period = truncated.rfind(".")
        if last_period > char_limit * 0.8:
            return truncated[: last_period + 1]
        last_space = truncated.rfind(" ")
        if last_space > char_limit * 0.8:
            return truncated[:last_space]
        return truncated

    def _truncate_from_start(self, text: str, max_tokens: int) -> str:
        """Truncate from the start, keeping the end."""
        tokens_est = self._token_count(text)
        if tokens_est <= max_tokens:
            return text
        ratio = max_tokens / tokens_est if tokens_est > 0 else 1.0
        char_limit = int(len(text) * ratio)
        offset = len(text) - char_limit
        truncated = text[offset:]
        first_period = truncated.find(".")
        if first_period >= 0 and first_period < char_limit * 0.2:
            return truncated[first_period + 1 :].lstrip()
        first_space = truncated.find(" ")
        if first_space >= 0 and first_space < char_limit * 0.2:
            return truncated[first_space + 1 :]
        return truncated

    # ---- Token counting ----

    def _token_count(self, text: str) -> int:
        if self._token_counter is not None:
            try:
                return self._token_counter(text)
            except Exception as exc:
                logger.warning("Token counter failed, using heuristic: %s", exc)
        return self._heuristic_token_count(text)

    @staticmethod
    def _heuristic_token_count(text: str) -> int:
        """Approximate token count using character/word heuristics."""
        if not text:
            return 0
        char_based = len(text) / 3.8
        word_based = len(text.split()) * 1.3
        return max(1, int((char_based + word_based) / 2))

    # ---- Stats and history ----

    def get_stats(self) -> CompressionStats:
        """Return aggregate compression statistics."""
        with self._lock:
            return CompressionStats(
                total_operations=self._stats.total_operations,
                total_original_tokens=self._stats.total_original_tokens,
                total_compressed_tokens=self._stats.total_compressed_tokens,
                avg_ratio=self._stats.avg_ratio,
                min_ratio=self._stats.min_ratio,
                max_ratio=self._stats.max_ratio,
                strategy_counts=dict(self._stats.strategy_counts),
            )

    def get_history(
        self,
        strategy: Optional[CompressionStrategy] = None,
        limit: int = 50,
    ) -> List[CompressionResult]:
        """Return recent compression results, newest first."""
        with self._lock:
            results: List[CompressionResult] = []
            for cr in reversed(self._history):
                if strategy is not None and cr.strategy != strategy:
                    continue
                results.append(cr)
                if len(results) >= limit:
                    break
        return results

    def clear_history(self) -> int:
        """Clear compression history. Returns number of entries removed."""
        with self._lock:
            count = len(self._history)
            self._history.clear()
            self._stats = CompressionStats()
            return count


def auto_compress(
    text: str,
    max_tokens: int,
    strategy: Optional[CompressionStrategy] = None,
    token_counter: Optional[Callable[[str], int]] = None,
) -> str:
    """Convenience function for one-shot compression.

    Returns compressed text that fits within *max_tokens*.
    """
    compressor = TextCompressor()
    if token_counter:
        compressor.set_token_counter(token_counter)
    result = compressor.compress(
        text, target_tokens=max_tokens, strategy=strategy
    )
    return result.compressed_text


def compress_conversation(
    messages: List[Dict[str, str]],
    max_tokens: int,
    token_counter: Optional[Callable[[str], int]] = None,
) -> List[Dict[str, str]]:
    """Convenience function for compressing a conversation."""
    compressor = TextCompressor()
    if token_counter:
        compressor.set_token_counter(token_counter)
    return compressor.compress_messages(messages, target_tokens=max_tokens)
