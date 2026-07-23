"""
Conversation Summarizer for Multi-Agent Engineering System.

Provides sliding window, importance-based, and incremental summarization
strategies for compressing conversation history while preserving key information.
"""

from __future__ import annotations

import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)


class SummaryStrategy(Enum):
    """Available summarization strategies."""
    SLIDING_WINDOW = auto()
    IMPORTANCE_BASED = auto()
    INCREMENTAL = auto()
    TOPIC_CLUSTERING = auto()
    RECURSIVE = auto()
    EXTRACTIVE = auto()


@dataclass
class Message:
    """A single conversation message."""
    role: str
    content: str
    timestamp: float = field(default_factory=time.time)
    token_count: int = 0
    importance_score: float = 0.5
    metadata: Dict[str, Any] = field(default_factory=dict)
    topic: str = ""
    has_tool_call: bool = False
    has_error: bool = False

    def __post_init__(self) -> None:
        if self.token_count == 0:
            self.token_count = max(1, len(self.content) // 4)


@dataclass
class SummaryConfig:
    """Configuration for conversation summarization."""
    strategy: SummaryStrategy = SummaryStrategy.SLIDING_WINDOW
    max_tokens: int = 2048
    summary_ratio: float = 0.25
    window_size: int = 10
    importance_threshold: float = 0.3
    min_messages_before_summary: int = 5
    preserve_system_messages: bool = True
    preserve_last_n_messages: int = 3
    include_metadata: bool = True
    max_summary_length: int = 1000
    merge_consecutive_same_role: bool = True
    topic_clustering_threshold: float = 0.5
    incremental_chunk_size: int = 5
    recursive_depth: int = 3


@dataclass
class SummaryResult:
    """Result of a summarization operation."""
    summary: str
    messages_summarized: int
    messages_preserved: int
    original_token_count: int
    summary_token_count: int
    compression_ratio: float
    strategy_used: SummaryStrategy
    duration_ms: float = 0.0
    topics: List[str] = field(default_factory=list)
    key_points: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def tokens_saved(self) -> int:
        return self.original_token_count - self.summary_token_count


class ImportanceScorer:
    """Scores message importance for importance-based summarization."""

    _KEYWORD_BOOSTS = {
        "error": 0.3,
        "important": 0.2,
        "critical": 0.3,
        "bug": 0.2,
        "fix": 0.15,
        "decided": 0.2,
        "conclusion": 0.2,
        "todo": 0.15,
        "action": 0.1,
        "question": 0.1,
        "answer": 0.1,
        "implementation": 0.1,
        "deploy": 0.15,
        "security": 0.2,
        "breaking": 0.25,
    }

    def __init__(self, config: SummaryConfig | None = None) -> None:
        self._config = config or SummaryConfig()
        self._role_weights = {
            "system": 0.9,
            "assistant": 0.6,
            "user": 0.7,
            "tool": 0.4,
        }

    def score(self, message: Message, position: int, total: int) -> float:
        score = 0.5

        role_weight = self._role_weights.get(message.role, 0.5)
        score *= role_weight

        content_lower = message.content.lower()
        boost = 0.0
        for keyword, weight in self._KEYWORD_BOOSTS.items():
            if keyword in content_lower:
                boost = max(boost, weight)
        score += boost

        if message.has_error:
            score += 0.2
        if message.has_tool_call:
            score += 0.05

        length_factor = min(len(message.content) / 500, 0.3)
        score += length_factor

        recency = position / max(total, 1)
        score += recency * 0.2

        if message.content.endswith("?"):
            score += 0.1

        return min(score, 1.0)


class TopicExtractor:
    """Extracts topics from conversation messages."""

    def __init__(self) -> None:
        self._stop_words = {
            "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
            "have", "has", "had", "do", "does", "did", "will", "would", "could",
            "should", "may", "might", "can", "shall", "to", "of", "in", "for",
            "on", "with", "at", "by", "from", "as", "into", "through", "during",
            "before", "after", "above", "below", "between", "under", "this",
            "that", "these", "those", "it", "its", "and", "but", "or", "not",
            "so", "if", "then", "than", "too", "very", "just", "about", "also",
        }

    def extract_topics(self, messages: List[Message], max_topics: int = 5) -> List[str]:
        word_freq: Dict[str, int] = defaultdict(int)
        for msg in messages:
            words = re.findall(r'\b[a-zA-Z]{3,}\b', msg.content.lower())
            for word in words:
                if word not in self._stop_words:
                    word_freq[word] += 1

        sorted_words = sorted(word_freq.items(), key=lambda x: x[1], reverse=True)
        topics = [word for word, freq in sorted_words[:max_topics] if freq >= 2]
        return topics

    def cluster_by_topic(
        self, messages: List[Message], threshold: float = 0.5
    ) -> List[List[Message]]:
        if not messages:
            return []

        clusters: List[List[Message]] = []
        current_cluster: List[Message] = [messages[0]]

        for i in range(1, len(messages)):
            prev_words = set(messages[i - 1].content.lower().split())
            curr_words = set(messages[i].content.lower().split())
            if prev_words and curr_words:
                overlap = len(prev_words & curr_words) / len(prev_words | curr_words)
            else:
                overlap = 0.0

            if overlap >= threshold:
                current_cluster.append(messages[i])
            else:
                clusters.append(current_cluster)
                current_cluster = [messages[i]]

        if current_cluster:
            clusters.append(current_cluster)

        return clusters


class SlidingWindowSummarizer:
    """Summarizes conversations using a sliding window approach."""

    def __init__(self, config: SummaryConfig | None = None) -> None:
        self._config = config or SummaryConfig()

    def summarize(
        self, messages: List[Message], summary_so_far: str = ""
    ) -> Tuple[str, int, int]:
        window = self._config.window_size
        if len(messages) <= window:
            combined = self._format_messages(messages)
            tokens = max(1, len(combined) // 4)
            return combined, len(messages), 0

        to_summarize = messages[: -self._config.preserve_last_n_messages]
        to_preserve = messages[-self._config.preserve_last_n_messages :]

        preserved_text = self._format_messages(to_preserve)

        chunks = [
            to_summarize[i : i + window]
            for i in range(0, len(to_summarize), window)
        ]

        summary_parts: List[str] = []
        if summary_so_far:
            summary_parts.append(summary_so_far)

        for chunk in chunks:
            chunk_text = self._format_messages(chunk)
            chunk_summary = self._compress(chunk_text)
            summary_parts.append(chunk_summary)

        full_summary = " ".join(summary_parts)
        full_summary = self._truncate(full_summary, self._config.max_summary_length)

        return full_summary, self._config.preserve_last_n_messages, len(to_summarize)

    def _format_messages(self, messages: List[Message]) -> str:
        parts: List[str] = []
        for msg in messages:
            parts.append(f"{msg.role}: {msg.content}")
        return "\n".join(parts)

    def _compress(self, text: str) -> str:
        sentences = re.split(r'[.!?]\s+', text)
        key_sentences: List[str] = []
        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue
            words = set(sentence.lower().split())
            importance_words = {
                "error", "important", "decided", "conclusion", "bug", "fix",
                "todo", "action", "critical", "security", "implementation",
            }
            if words & importance_words:
                key_sentences.append(sentence + ".")
            elif len(sentence) > 20 and len(key_sentences) < len(sentences) * 0.5:
                key_sentences.append(sentence + ".")

        return " ".join(key_sentences) if key_sentences else text[:500]

    def _truncate(self, text: str, max_length: int) -> str:
        if len(text) <= max_length:
            return text
        truncated = text[:max_length]
        last_period = truncated.rfind(".")
        if last_period > max_length * 0.5:
            return truncated[: last_period + 1]
        return truncated + "..."


class ImportanceBasedSummarizer:
    """Summarizes by selecting most important messages."""

    def __init__(self, config: SummaryConfig | None = None) -> None:
        self._config = config or SummaryConfig()
        self._scorer = ImportanceScorer(config)

    def summarize(self, messages: List[Message]) -> Tuple[str, int, int]:
        total = len(messages)
        scored_messages: List[Tuple[float, int, Message]] = []

        for i, msg in enumerate(messages):
            importance = self._scorer.score(msg, i, total)
            scored_messages.append((importance, i, msg))

        scored_messages.sort(key=lambda x: x[0], reverse=True)

        max_keep = max(
            self._config.min_messages_before_summary,
            int(total * (1 - self._config.summary_ratio)),
        )
        selected = scored_messages[:max_keep]
        selected.sort(key=lambda x: x[1])

        summarized_count = total - len(selected)

        parts: List[str] = []
        for _, _, msg in selected:
            parts.append(f"{msg.role}: {msg.content}")

        summary = "\n".join(parts)
        summary = summary[: self._config.max_summary_length]

        return summary, len(selected), summarized_count


class IncrementalSummarizer:
    """Summarizes incrementally, processing messages in chunks."""

    def __init__(self, config: SummaryConfig | None = None) -> None:
        self._config = config or SummaryConfig()
        self._running_summary = ""
        self._processed_count = 0

    def summarize(self, messages: List[Message]) -> Tuple[str, int, int]:
        chunk_size = self._config.incremental_chunk_size
        new_messages = messages[self._processed_count :]

        if not new_messages:
            return self._running_summary, self._processed_count, 0

        chunks = [
            new_messages[i : i + chunk_size]
            for i in range(0, len(new_messages), chunk_size)
        ]

        for chunk in chunks:
            chunk_text = "\n".join(f"{m.role}: {m.content}" for m in chunk)
            if self._running_summary:
                self._running_summary = self._merge_summaries(
                    self._running_summary, chunk_text
                )
            else:
                self._running_summary = self._compress(chunk_text)
            self._processed_count += len(chunk)

        self._running_summary = self._truncate(
            self._running_summary, self._config.max_summary_length
        )

        return self._running_summary, self._processed_count, len(new_messages)

    def _merge_summaries(self, existing: str, new_text: str) -> str:
        new_summary = self._compress(new_text)
        combined = f"{existing}\n\n{new_summary}"
        return self._truncate(combined, self._config.max_summary_length)

    def _compress(self, text: str) -> str:
        sentences = re.split(r'[.!?]\s+', text)
        key_sentences: List[str] = []
        for s in sentences:
            s = s.strip()
            if s and len(s) > 10:
                key_sentences.append(s)
        if not key_sentences:
            return text[:500]
        return ". ".join(key_sentences[:10]) + "."

    def _truncate(self, text: str, max_length: int) -> str:
        if len(text) <= max_length:
            return text
        return text[:max_length].rsplit(".", 1)[0] + "." if "." in text[:max_length] else text[:max_length]

    def reset(self) -> None:
        self._running_summary = ""
        self._processed_count = 0


class RecursiveSummarizer:
    """Recursively summarizes by merging summaries at multiple levels."""

    def __init__(self, config: SummaryConfig | None = None) -> None:
        self._config = config or SummaryConfig()
        self._sliding = SlidingWindowSummarizer(config)

    def summarize(self, messages: List[Message], depth: int = 0) -> Tuple[str, int, int]:
        if depth >= self._config.recursive_depth or len(messages) <= self._config.window_size:
            text = "\n".join(f"{m.role}: {m.content}" for m in messages)
            summary = text[: self._config.max_summary_length]
            return summary, len(messages), 0

        window = self._config.window_size
        chunks = [messages[i : i + window] for i in range(0, len(messages), window)]
        intermediate_summaries: List[str] = []

        for chunk in chunks:
            chunk_summary, _, _ = self.summarize(chunk, depth + 1)
            intermediate_summaries.append(chunk_summary)

        combined = "\n\n".join(intermediate_summaries)
        final_summary = combined[: self._config.max_summary_length]

        return final_summary, len(messages), 0


class ConversationSummarizer:
    """
    Multi-strategy conversation summarizer.

    Supports sliding window, importance-based, incremental, recursive,
    and topic clustering summarization strategies with configurable
    compression and message preservation.
    """

    def __init__(self, config: SummaryConfig | None = None) -> None:
        self._config = config or SummaryConfig()
        self._sliding = SlidingWindowSummarizer(self._config)
        self._importance = ImportanceBasedSummarizer(self._config)
        self._incremental = IncrementalSummarizer(self._config)
        self._recursive = RecursiveSummarizer(self._config)
        self._topic_extractor = TopicExtractor()
        self._summary_count = 0
        self._total_messages_summarized = 0
        logger.info(
            "ConversationSummarizer initialized: strategy=%s, max_tokens=%d",
            self._config.strategy.name,
            self._config.max_tokens,
        )

    @property
    def config(self) -> SummaryConfig:
        return self._config

    @config.setter
    def config(self, value: SummaryConfig) -> None:
        self._config = value
        self._sliding = SlidingWindowSummarizer(value)
        self._importance = ImportanceBasedSummarizer(value)
        self._recursive = RecursiveSummarizer(value)

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "total_summaries": self._summary_count,
            "total_messages_summarized": self._total_messages_summarized,
            "strategy": self._config.strategy.name,
        }

    def _prepare_messages(
        self, messages: List[Dict[str, str]]
    ) -> List[Message]:
        result: List[Message] = []
        for msg in messages:
            message = Message(
                role=msg.get("role", "unknown"),
                content=msg.get("content", ""),
                timestamp=msg.get("timestamp", time.time()),
                metadata=msg.get("metadata", {}),
                has_tool_call=msg.get("has_tool_call", False),
                has_error=msg.get("has_error", False),
            )
            result.append(message)

        if self._config.preserve_system_messages:
            system_msgs = [m for m in result if m.role == "system"]
            non_system = [m for m in result if m.role != "system"]
            return system_msgs + non_system

        return result

    def summarize(
        self,
        messages: List[Dict[str, str]],
        strategy: SummaryStrategy | None = None,
        summary_so_far: str = "",
    ) -> SummaryResult:
        start = time.time()
        self._summary_count += 1
        strat = strategy or self._config.strategy

        prepared = self._prepare_messages(messages)
        total_tokens = sum(m.token_count for m in prepared)

        if strat == SummaryStrategy.SLIDING_WINDOW:
            summary, preserved, summarized = self._sliding.summarize(
                prepared, summary_so_far
            )
        elif strat == SummaryStrategy.IMPORTANCE_BASED:
            summary, preserved, summarized = self._importance.summarize(prepared)
        elif strat == SummaryStrategy.INCREMENTAL:
            summary, preserved, summarized = self._incremental.summarize(prepared)
        elif strat == SummaryStrategy.RECURSIVE:
            summary, preserved, summarized = self._recursive.summarize(prepared)
        else:
            summary, preserved, summarized = self._sliding.summarize(
                prepared, summary_so_far
            )

        summary_tokens = max(1, len(summary) // 4)
        compression = summary_tokens / total_tokens if total_tokens > 0 else 0.0

        topics = self._topic_extractor.extract_topics(prepared)
        elapsed = (time.time() - start) * 1000
        self._total_messages_summarized += summarized

        return SummaryResult(
            summary=summary,
            messages_summarized=summarized,
            messages_preserved=preserved,
            original_token_count=total_tokens,
            summary_token_count=summary_tokens,
            compression_ratio=compression,
            strategy_used=strat,
            duration_ms=elapsed,
            topics=topics,
        )

    def summarize_incremental(
        self, messages: List[Dict[str, str]]
    ) -> SummaryResult:
        return self.summarize(messages, SummaryStrategy.INCREMENTAL)

    def get_incremental_summary(self) -> str:
        return self._incremental._running_summary

    def reset_incremental(self) -> None:
        self._incremental.reset()

    def estimate_summary_tokens(
        self, messages: List[Dict[str, str]]
    ) -> int:
        total_chars = sum(len(m.get("content", "")) for m in messages)
        estimated_tokens = total_chars // 4
        return max(1, int(estimated_tokens * self._config.summary_ratio))

    def summarize_by_topic(
        self, messages: List[Dict[str, str]]
    ) -> Dict[str, SummaryResult]:
        prepared = self._prepare_messages(messages)
        clusters = self._topic_extractor.cluster_by_topic(
            prepared, self._config.topic_clustering_threshold
        )
        results: Dict[str, SummaryResult] = {}
        for i, cluster in enumerate(clusters):
            topic = self._topic_extractor.extract_topics(cluster, max_topics=1)
            topic_name = topic[0] if topic else f"topic_{i}"
            raw_messages = [
                {"role": m.role, "content": m.content}
                for m in cluster
            ]
            result = self.summarize(raw_messages)
            results[topic_name] = result
        return results

    def create_system_summary(
        self, messages: List[Dict[str, str]]
    ) -> str:
        result = self.summarize(messages, SummaryStrategy.IMPORTANCE_BASED)
        return result.summary
