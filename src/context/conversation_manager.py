"""
Conversation Manager for Multi-Agent Engineering System.

Manages multi-turn conversations with turn tracking, context windowing,
automatic summarization, token-aware truncation, and export capabilities.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class TurnRole(Enum):
    """Roles in a conversation turn."""
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class ConversationEvent(Enum):
    """Events that can occur in conversation lifecycle."""
    TURN_ADDED = auto()
    TURN_REMOVED = auto()
    HISTORY_SUMMARIZED = auto()
    CONTEXT_WINDOW_BUILT = auto()
    HISTORY_EXPORTED = auto()
    HISTORY_CLEARED = auto()
    TOKEN_BUDGET_CHANGED = auto()


class WindowingStrategy(Enum):
    """Strategies for building the context window from history."""
    SLIDING_WINDOW = auto()
    IMPORTANCE_BASED = auto()
    HYBRID = auto()
    TOKEN_BUDGET = auto()


class SummaryStrategy(Enum):
    """Strategies for summarizing conversation history."""
    SLIDING_WINDOW = auto()
    IMPORTANCE_BASED = auto()
    INCREMENTAL = auto()
    EXTRACTIVE = auto()
    TOPIC_CLUSTERING = auto()


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class Turn:
    """A single conversation turn."""
    turn_id: int
    role: TurnRole
    content: str
    timestamp: float = field(default_factory=time.time)
    token_count: int = 0
    importance_score: float = 0.5
    metadata: Dict[str, Any] = field(default_factory=dict)
    has_tool_call: bool = False
    has_error: bool = False
    topic: str = ""
    content_hash: str = ""
    pinned: bool = False

    def __post_init__(self) -> None:
        if self.token_count == 0:
            self.token_count = max(1, len(self.content) // 4)
        if not self.content_hash:
            self.content_hash = hashlib.md5(
                self.content.strip().lower().encode()
            ).hexdigest()[:12]

    def __len__(self) -> int:
        return len(self.content)


@dataclass
class ConversationConfig:
    """Configuration for conversation management."""
    max_history_turns: int = 100
    summary_threshold: int = 20
    preserve_system: bool = True
    preserve_last_n: int = 3
    summary_strategy: SummaryStrategy = SummaryStrategy.SLIDING_WINDOW
    windowing_strategy: WindowingStrategy = WindowingStrategy.HYBRID
    max_summary_tokens: int = 512
    importance_decay_rate: float = 0.02
    enable_topic_detection: bool = True
    tool_output_retention: int = 5
    token_estimator: Callable[[str], int] = lambda s: max(1, len(s) // 4)


@dataclass
class ConversationState:
    """Current state of the conversation."""
    total_turns: int = 0
    total_tokens: int = 0
    summary_count: int = 0
    last_summary_turn: int = 0
    topics: List[str] = field(default_factory=list)
    user_preferences: Dict[str, Any] = field(default_factory=dict)


@dataclass
class WindowResult:
    """Result of building a context window."""
    turns: List[Turn]
    total_tokens: int
    strategy_used: WindowingStrategy
    included_turns: int
    excluded_turns: int
    summary_text: Optional[str] = None


@dataclass
class SummaryResult:
    """Result of summarization."""
    summary: str
    tokens: int
    turns_summarized: int
    strategy_used: SummaryStrategy
    key_topics: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ConversationMetrics:
    """Metrics for conversation operations."""
    total_turns_added: int = 0
    total_summaries_created: int = 0
    total_tokens_processed: int = 0
    avg_turn_tokens: float = 0.0
    longest_turn_tokens: int = 0
    summary_compression_ratio: float = 0.0


# ---------------------------------------------------------------------------
# Token Counter
# ---------------------------------------------------------------------------

class TokenCounter:
    """Estimates token counts for text content."""

    def __init__(self, estimator: Optional[Callable[[str], int]] = None) -> None:
        self._estimator = estimator or (lambda s: max(1, len(s) // 4))

    def count(self, text: str) -> int:
        return self._estimator(text)

    def count_turns(self, turns: Sequence[Turn]) -> int:
        return sum(t.token_count for t in turns)


# ---------------------------------------------------------------------------
# Importance Scorer
# ---------------------------------------------------------------------------

class ImportanceScorer:
    """Scores conversation turns by importance for context retention."""

    def __init__(self, config: ConversationConfig) -> None:
        self.config = config

    def score(self, turn: Turn, all_turns: List[Turn], index: int) -> float:
        """Compute importance score for a turn."""
        score = 0.5

        # Role-based scoring
        if turn.role == TurnRole.SYSTEM:
            score += 0.3
        elif turn.role == TurnRole.USER:
            score += 0.1
        elif turn.role == TurnRole.ASSISTANT:
            if turn.has_tool_call:
                score += 0.15
            if turn.has_error:
                score += 0.1

        # Recency scoring
        age = len(all_turns) - index
        recency_bonus = max(0, 0.2 - age * self.config.importance_decay_rate)
        score += recency_bonus

        # Content length bonus (longer responses often more informative)
        if turn.token_count > 200:
            score += 0.05

        # Error turns are important for debugging
        if turn.has_error:
            score += 0.1

        # Position-based: first and last turns are more important
        if index == 0:
            score += 0.1
        elif index >= len(all_turns) - 2:
            score += 0.15

        turn.importance_score = min(1.0, max(0.0, score))
        return turn.importance_score

    def score_all(self, turns: List[Turn]) -> List[Turn]:
        """Score all turns and return them sorted by importance."""
        for i, turn in enumerate(turns):
            self.score(turn, turns, i)
        return sorted(turns, key=lambda t: t.importance_score, reverse=True)


# ---------------------------------------------------------------------------
# Topic Detector
# ---------------------------------------------------------------------------

class TopicDetector:
    """Detects topics in conversation turns for better summarization."""

    TOPIC_KEYWORDS: Dict[str, List[str]] = {
        "code": ["function", "class", "def", "import", "code", "implement", "write"],
        "debug": ["error", "bug", "fix", "debug", "issue", "problem", "traceback"],
        "design": ["design", "architecture", "pattern", "structure", "layout"],
        "testing": ["test", "assert", "pytest", "unittest", "coverage", "mock"],
        "deployment": ["deploy", "build", "ci", "cd", "pipeline", "release"],
        "database": ["sql", "query", "database", "table", "migration", "schema"],
        "api": ["endpoint", "api", "request", "response", "http", "rest", "graphql"],
        "documentation": ["readme", "docs", "documentation", "comment", "docstring"],
    }

    def detect(self, content: str) -> str:
        """Detect the primary topic of a message."""
        content_lower = content.lower()
        scores: Dict[str, int] = {}

        for topic, keywords in self.TOPIC_KEYWORDS.items():
            score = sum(1 for kw in keywords if kw in content_lower)
            if score > 0:
                scores[topic] = score

        if not scores:
            return "general"
        return max(scores, key=scores.get)

    def detect_topics(self, turns: List[Turn]) -> List[str]:
        """Detect all unique topics across turns."""
        topics: Set[str] = set()
        for turn in turns:
            topic = self.detect(turn.content)
            if topic != "general":
                topics.add(topic)
        return sorted(topics)


# ---------------------------------------------------------------------------
# Summarizer
# ---------------------------------------------------------------------------

class HistorySummarizer:
    """Summarizes conversation history to compress token usage."""

    def __init__(self, config: ConversationConfig) -> None:
        self.config = config
        self._topic_detector = TopicDetector()

    def summarize(
        self,
        turns: List[Turn],
        strategy: Optional[SummaryStrategy] = None,
    ) -> SummaryResult:
        """Summarize conversation turns using the specified strategy."""
        strat = strategy or self.config.summary_strategy

        if strat == SummaryStrategy.SLIDING_WINDOW:
            return self._sliding_window_summary(turns)
        elif strat == SummaryStrategy.IMPORTANCE_BASED:
            return self._importance_summary(turns)
        elif strat == SummaryStrategy.EXTRACTIVE:
            return self._extractive_summary(turns)
        elif strat == SummaryStrategy.INCREMENTAL:
            return self._incremental_summary(turns)
        return self._sliding_window_summary(turns)

    def _sliding_window_summary(self, turns: List[Turn]) -> SummaryResult:
        """Summarize by keeping the most recent turns and extracting key info."""
        if not turns:
            return SummaryResult(summary="", tokens=0, turns_summarized=0,
                                 strategy_used=SummaryStrategy.SLIDING_WINDOW)

        topics = self._topic_detector.detect_topics(turns)
        role_counts: Dict[str, int] = defaultdict(int)
        for t in turns:
            role_counts[t.role.value] += 1

        key_exchanges: List[str] = []
        for turn in turns[-6:]:
            preview = turn.content[:100].replace("\n", " ")
            key_exchanges.append(f"{turn.role.value}: {preview}")

        summary_parts = [
            f"Conversation covered {', '.join(topics) if topics else 'general topics'}.",
            f"Exchange pattern: {', '.join(f'{r}×{c}' for r, c in role_counts.items())}.",
        ]
        if key_exchanges:
            summary_parts.append("Key recent exchanges:")
            summary_parts.extend(key_exchanges)

        summary = "\n".join(summary_parts)
        tokens = max(1, len(summary) // 4)

        return SummaryResult(
            summary=summary,
            tokens=tokens,
            turns_summarized=len(turns),
            strategy_used=SummaryStrategy.SLIDING_WINDOW,
            key_topics=topics,
        )

    def _importance_summary(self, turns: List[Turn]) -> SummaryResult:
        """Summarize by keeping only the most important turns."""
        if not turns:
            return SummaryResult(summary="", tokens=0, turns_summarized=0,
                                 strategy_used=SummaryStrategy.IMPORTANCE_BASED)

        scorer = ImportanceScorer(self.config)
        scored = scorer.score_all(turns)
        top_turns = scored[:max(3, len(scored) // 3)]
        top_turns.sort(key=lambda t: t.timestamp)

        lines = ["Important conversation points:"]
        for t in top_turns:
            preview = t.content[:120].replace("\n", " ")
            lines.append(f"[{t.role.value}] {preview}")

        summary = "\n".join(lines)
        tokens = max(1, len(summary) // 4)

        return SummaryResult(
            summary=summary,
            tokens=tokens,
            turns_summarized=len(turns),
            strategy_used=SummaryStrategy.IMPORTANCE_BASED,
        )

    def _extractive_summary(self, turns: List[Turn]) -> SummaryResult:
        """Extractive summarization: pick the most representative sentences."""
        sentences: List[Tuple[str, float]] = []
        for turn in turns:
            for sent in re.split(r'[.!?]+', turn.content):
                sent = sent.strip()
                if len(sent) > 20:
                    importance = turn.importance_score if hasattr(turn, 'importance_score') else 0.5
                    sentences.append((sent, importance))

        sentences.sort(key=lambda x: x[1], reverse=True)
        top = sentences[:10]
        top.sort(key=lambda x: x[1])

        summary = ". ".join(s[0] for s in top) + "."
        tokens = max(1, len(summary) // 4)

        return SummaryResult(
            summary=summary,
            tokens=tokens,
            turns_summarized=len(turns),
            strategy_used=SummaryStrategy.EXTRACTIVE,
        )

    def _incremental_summary(self, turns: List[Turn]) -> SummaryResult:
        """Incremental summary: build summary by processing turns in order."""
        if not turns:
            return SummaryResult(summary="", tokens=0, turns_summarized=0,
                                 strategy_used=SummaryStrategy.INCREMENTAL)

        accumulator: List[str] = []
        for turn in turns:
            preview = turn.content[:80].replace("\n", " ")
            accumulator.append(f"{turn.role.value}: {preview}")

        summary = "Conversation history (chronological):\n" + "\n".join(accumulator)
        tokens = max(1, len(summary) // 4)

        return SummaryResult(
            summary=summary,
            tokens=tokens,
            turns_summarized=len(turns),
            strategy_used=SummaryStrategy.INCREMENTAL,
        )


# ---------------------------------------------------------------------------
# Context Window Builder
# ---------------------------------------------------------------------------

class ContextWindowBuilder:
    """Builds an optimal context window from conversation history."""

    def __init__(self, config: ConversationConfig, token_counter: TokenCounter) -> None:
        self.config = config
        self._counter = token_counter
        self._summarizer = HistorySummarizer(config)
        self._scorer = ImportanceScorer(config)

    def build(
        self,
        turns: List[Turn],
        max_tokens: int,
        strategy: Optional[WindowingStrategy] = None,
    ) -> WindowResult:
        """Build the context window using the specified strategy."""
        strat = strategy or self.config.windowing_strategy

        if strat == WindowingStrategy.SLIDING_WINDOW:
            return self._sliding_window(turns, max_tokens)
        elif strat == WindowingStrategy.IMPORTANCE_BASED:
            return self._importance_window(turns, max_tokens)
        elif strat == WindowingStrategy.HYBRID:
            return self._hybrid_window(turns, max_tokens)
        elif strat == WindowingStrategy.TOKEN_BUDGET:
            return self._token_budget_window(turns, max_tokens)
        return self._sliding_window(turns, max_tokens)

    def _sliding_window(
        self,
        turns: List[Turn],
        max_tokens: int,
    ) -> WindowResult:
        """Keep the most recent turns that fit the budget."""
        system_turns = [t for t in turns if t.role == TurnRole.SYSTEM] if self.config.preserve_system else []
        non_system = [t for t in turns if t.role != TurnRole.SYSTEM]

        preserved = non_system[-self.config.preserve_last_n:] if self.config.preserve_last_n > 0 else []
        rest = non_system[:-self.config.preserve_last_n] if self.config.preserve_last_n > 0 and len(non_system) > self.config.preserve_last_n else []

        included: List[Turn] = list(system_turns)
        tokens_used = self._counter.count_turns(system_turns)

        for turn in reversed(rest):
            if tokens_used + turn.token_count <= max_tokens:
                included.insert(len(system_turns), turn)
                tokens_used += turn.token_count

        included.extend(preserved)
        tokens_used += self._counter.count_turns(preserved)

        included.sort(key=lambda t: t.timestamp)

        return WindowResult(
            turns=included,
            total_tokens=tokens_used,
            strategy_used=WindowingStrategy.SLIDING_WINDOW,
            included_turns=len(included),
            excluded_turns=len(turns) - len(included),
        )

    def _importance_window(
        self,
        turns: List[Turn],
        max_tokens: int,
    ) -> WindowResult:
        """Select turns by importance score within token budget."""
        scored = self._scorer.score_all(turns)
        included: List[Turn] = []
        tokens_used = 0

        for turn in scored:
            if tokens_used + turn.token_count <= max_tokens:
                included.append(turn)
                tokens_used += turn.token_count

        included.sort(key=lambda t: t.timestamp)

        return WindowResult(
            turns=included,
            total_tokens=tokens_used,
            strategy_used=WindowingStrategy.IMPORTANCE_BASED,
            included_turns=len(included),
            excluded_turns=len(turns) - len(included),
        )

    def _hybrid_window(
        self,
        turns: List[Turn],
        max_tokens: int,
    ) -> WindowResult:
        """Combine sliding window for recent turns with importance for older ones."""
        if not turns:
            return WindowResult(
                turns=[], total_tokens=0,
                strategy_used=WindowingStrategy.HYBRID,
                included_turns=0, excluded_turns=0,
            )

        system_turns = [t for t in turns if t.role == TurnRole.SYSTEM] if self.config.preserve_system else []
        non_system = [t for t in turns if t.role != TurnRole.SYSTEM]

        budget_for_system = sum(t.token_count for t in system_turns)
        remaining = max_tokens - budget_for_system

        recent_n = min(self.config.preserve_last_n, len(non_system))
        recent = non_system[-recent_n:] if recent_n > 0 else []
        older = non_system[:-recent_n] if recent_n > 0 and len(non_system) > recent_n else non_system

        included: List[Turn] = list(system_turns)
        tokens_used = budget_for_system

        for turn in recent:
            if tokens_used + turn.token_count <= max_tokens:
                included.append(turn)
                tokens_used += turn.token_count

        scored_older = self._scorer.score_all(older)
        for turn in scored_older:
            if tokens_used + turn.token_count <= max_tokens:
                included.append(turn)
                tokens_used += turn.token_count

        included.sort(key=lambda t: t.timestamp)

        summary_text = None
        excluded_count = len(turns) - len(included)
        if excluded_count > 3:
            summary_result = self._summarizer.summarize(older)
            summary_text = summary_result.summary

        return WindowResult(
            turns=included,
            total_tokens=tokens_used,
            strategy_used=WindowingStrategy.HYBRID,
            included_turns=len(included),
            excluded_turns=excluded_count,
            summary_text=summary_text,
        )

    def _token_budget_window(
        self,
        turns: List[Turn],
        max_tokens: int,
    ) -> WindowResult:
        """Greedily fill the token budget with the most valuable turns."""
        system_turns = [t for t in turns if t.role == TurnRole.SYSTEM] if self.config.preserve_system else []
        non_system = [t for t in turns if t.role != TurnRole.SYSTEM]

        included: List[Turn] = list(system_turns)
        tokens_used = self._counter.count_turns(system_turns)

        scored = self._scorer.score_all(non_system)
        for turn in scored:
            if tokens_used + turn.token_count <= max_tokens:
                included.append(turn)
                tokens_used += turn.token_count

        included.sort(key=lambda t: t.timestamp)

        return WindowResult(
            turns=included,
            total_tokens=tokens_used,
            strategy_used=WindowingStrategy.TOKEN_BUDGET,
            included_turns=len(included),
            excluded_turns=len(turns) - len(included),
        )


# ---------------------------------------------------------------------------
# ConversationManager
# ---------------------------------------------------------------------------

class ConversationManager:
    """Manages multi-turn conversations with context windowing and summarization.

    Provides turn tracking, automatic summarization when history exceeds thresholds,
    token-aware context windowing, and conversation export.
    """

    def __init__(self, config: Optional[ConversationConfig] = None) -> None:
        self.config = config or ConversationConfig()
        self._turns: List[Turn] = []
        self._next_turn_id = 0
        self._state = ConversationState()
        self._token_counter = TokenCounter(self.config.token_estimator)
        self._window_builder = ContextWindowBuilder(self.config, self._token_counter)
        self._summarizer = HistorySummarizer(self.config)
        self._topic_detector = TopicDetector()
        self._event_handlers: Dict[ConversationEvent, List[Callable[..., None]]] = defaultdict(list)

        logger.info(
            "ConversationManager initialized: max_turns=%d, summary_threshold=%d",
            self.config.max_history_turns,
            self.config.summary_threshold,
        )

    def add_turn(
        self,
        role: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Turn:
        """Add a new turn to the conversation.

        Args:
            role: The role of the speaker (system, user, assistant, tool).
            content: The message content.
            metadata: Optional metadata dict.

        Returns:
            The created Turn object.
        """
        try:
            turn_role = TurnRole(role)
        except ValueError:
            turn_role = TurnRole.USER

        turn = Turn(
            turn_id=self._next_turn_id,
            role=turn_role,
            content=content,
            token_count=self._token_counter.count(content),
            metadata=metadata or {},
            has_tool_call="tool_call" in (metadata or {}),
            has_error="error" in (metadata or {}),
            topic=self._topic_detector.detect(content),
        )

        self._turns.append(turn)
        self._next_turn_id += 1
        self._state.total_turns += 1
        self._state.total_tokens += turn.token_count

        if turn.token_count > self._state.longest_turn_tokens:
            self._state.longest_turn_tokens = turn.token_count

        self._emit(ConversationEvent.TURN_ADDED, turn=turn)

        if len(self._turns) > self.config.max_history_turns:
            self._trim_history()

        if (self._state.total_turns - self._state.last_summary_turn
                >= self.config.summary_threshold):
            self._auto_summarize()

        return turn

    def get_context_window(
        self,
        max_tokens: int,
        strategy: Optional[WindowingStrategy] = None,
    ) -> WindowResult:
        """Build the optimal context window from conversation history.

        Args:
            max_tokens: Maximum tokens for the context window.
            strategy: Optional windowing strategy override.

        Returns:
            WindowResult with the selected turns and metadata.
        """
        result = self._window_builder.build(
            self._turns, max_tokens, strategy
        )
        self._emit(ConversationEvent.CONTEXT_WINDOW_BUILT, result=result)
        return result

    def summarize_history(
        self,
        max_tokens: Optional[int] = None,
        strategy: Optional[SummaryStrategy] = None,
    ) -> SummaryResult:
        """Summarize conversation history to fit within a token budget.

        Args:
            max_tokens: Maximum tokens for the summary.
            strategy: Optional summary strategy override.

        Returns:
            SummaryResult with the generated summary.
        """
        tokens = max_tokens or self.config.max_summary_tokens
        result = self._summarizer.summarize(self._turns, strategy)

        if result.tokens > tokens:
            truncated = result.summary[:tokens * 4]
            result = SummaryResult(
                summary=truncated,
                tokens=max(1, len(truncated) // 4),
                turns_summarized=result.turns_summarized,
                strategy_used=result.strategy_used,
                key_topics=result.key_topics,
            )

        self._state.summary_count += 1
        self._emit(ConversationEvent.HISTORY_SUMMARIZED, result=result)
        return result

    def get_recent(self, n: int = 5) -> List[Turn]:
        """Get the most recent N turns."""
        return list(self._turns[-n:])

    def get_token_count(self) -> int:
        """Get total token count across all turns."""
        return sum(t.token_count for t in self._turns)

    def clear(self) -> None:
        """Clear all conversation history."""
        self._turns.clear()
        self._next_turn_id = 0
        self._state = ConversationState()
        self._emit(ConversationEvent.HISTORY_CLEARED)
        logger.info("Conversation history cleared")

    def export_history(self) -> List[Turn]:
        """Export all turns as a list.

        Returns:
            List of all Turn objects.
        """
        self._emit(ConversationEvent.HISTORY_EXPORTED)
        return list(self._turns)

    def export_as_messages(self) -> List[Dict[str, str]]:
        """Export history as a list of message dicts (for LLM API calls).

        Returns:
            List of {"role": str, "content": str} dicts.
        """
        return [
            {"role": t.role.value, "content": t.content}
            for t in self._turns
        ]

    def on_event(self, event: ConversationEvent, handler: Callable[..., None]) -> None:
        """Register an event handler."""
        self._event_handlers[event].append(handler)

    def get_state(self) -> ConversationState:
        """Get the current conversation state."""
        return self._state

    def get_topics(self) -> List[str]:
        """Get all detected topics in the conversation."""
        return self._topic_detector.detect_topics(self._turns)

    def find_turns_by_role(self, role: str) -> List[Turn]:
        """Find all turns by a specific role."""
        try:
            r = TurnRole(role)
        except ValueError:
            return []
        return [t for t in self._turns if t.role == r]

    def find_turns_by_topic(self, topic: str) -> List[Turn]:
        """Find all turns matching a specific topic."""
        return [t for t in self._turns if t.topic == topic]

    def get_statistics(self) -> Dict[str, Any]:
        """Get conversation statistics."""
        if not self._turns:
            return {"total_turns": 0, "total_tokens": 0}

        role_counts = defaultdict(int)
        for t in self._turns:
            role_counts[t.role.value] += 1

        return {
            "total_turns": self._state.total_turns,
            "total_tokens": self._state.total_tokens,
            "avg_turn_tokens": self._state.total_tokens / max(self._state.total_turns, 1),
            "longest_turn_tokens": self._state.longest_turn_tokens,
            "role_distribution": dict(role_counts),
            "summary_count": self._state.summary_count,
            "topics": self.get_topics(),
        }

    def _trim_history(self) -> None:
        """Trim history to max_history_turns, summarizing removed turns."""
        excess = len(self._turns) - self.config.max_history_turns
        if excess <= 0:
            return

        to_remove = self._turns[:excess]
        summary = self._summarizer.summarize(to_remove)
        self._state.total_tokens -= sum(t.token_count for t in to_remove)
        self._state.last_summary_turn = self._state.total_turns

        self._turns = self._turns[excess:]
        logger.debug(
            "Trimmed %d turns, summary: %s",
            excess,
            summary.summary[:100],
        )

    def _auto_summarize(self) -> None:
        """Auto-summarize when threshold is reached."""
        if len(self._turns) <= self.config.preserve_last_n + 2:
            return

        cutoff = len(self._turns) - self.config.preserve_last_n
        to_summarize = self._turns[:cutoff]

        result = self._summarizer.summarize(to_summarize)
        self._state.last_summary_turn = self._state.total_turns

        logger.debug(
            "Auto-summarized %d turns → %d tokens",
            result.turns_summarized,
            result.tokens,
        )

    def _emit(self, event: ConversationEvent, **kwargs: Any) -> None:
        """Emit a conversation event to registered handlers."""
        for handler in self._event_handlers.get(event, []):
            try:
                handler(event=event, **kwargs)
            except Exception as exc:
                logger.warning("Event handler error for %s: %s", event.name, exc)
