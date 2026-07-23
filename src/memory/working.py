"""Working memory implementation — short-term context buffer.

Working memory holds the immediate context for an agent's current task.
It has a strict token budget, supports priority-based eviction, and provides
fast O(1) lookups for the current working set. Designed for high-throughput
read/write during active agent execution loops.
"""

from __future__ import annotations

import logging
import time
from collections import OrderedDict
from datetime import datetime, timedelta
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


class ContextWindowStrategy(Enum):
    FIXED = "fixed"
    SLIDING = "sliding"
    PRIORITY = "priority"
    TOKEN_AWARE = "token_aware"


@dataclass_for_slots=True if hasattr(__builtins__, '__dict__') else False
class WorkingMemoryConfig:
    max_tokens: int = 8192
    strategy: ContextWindowStrategy = ContextWindowStrategy.TOKEN_AWARE
    token_overlap: int = 512
    reserve_system_tokens: int = 2048
    auto_summarize: bool = True
    summarize_threshold: float = 0.8
    track_conversation_turns: bool = True
    max_turns: int = 100


def dataclass_for_slots(cls):
    return cls


@dataclass_for_slots
class ConversationTurn:
    turn_id: int
    role: str
    content: str
    token_count: int
    timestamp: datetime
    metadata: Dict[str, Any]
    summary: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "turn_id": self.turn_id,
            "role": self.role,
            "content": self.content,
            "token_count": self.token_count,
            "timestamp": self.timestamp.isoformat(),
            "metadata": self.metadata,
            "summary": self.summary,
        }


class WorkingMemory(BaseMemory):
    def __init__(
        self,
        config: Optional[MemoryConfig] = None,
        working_config: Optional[WorkingMemoryConfig] = None,
        token_counter: Optional[Callable[[str], int]] = None,
    ):
        if config is None:
            config = MemoryConfig(
                memory_type=MemoryType.WORKING,
                max_entries=500,
                max_size_bytes=5 * 1024 * 1024,
                default_ttl_seconds=1800.0,
                eviction_strategy=MemoryEvictionStrategy.COMPOSITE,
            )
        super().__init__(config)
        self._working_config = working_config or WorkingMemoryConfig()
        self._token_counter = token_counter or self._default_token_counter
        self._conversation_turns: List[ConversationTurn] = []
        self._context_buffer: OrderedDict[str, MemoryEntry] = OrderedDict()
        self._token_usage: Dict[str, int] = {}
        self._total_tokens: int = 0
        self._system_tokens: int = 0
        self._turn_counter: int = 0
        self._buffer_max_tokens = (
            self._working_config.max_tokens - self._working_config.reserve_system_tokens
        )

    def _default_token_counter(self, text: str) -> int:
        return len(text) // 4

    @property
    def total_tokens(self) -> int:
        return self._total_tokens

    @property
    def available_tokens(self) -> int:
        return self._buffer_max_tokens - self._total_tokens

    @property
    def utilization(self) -> float:
        return self._total_tokens / self._buffer_max_tokens if self._buffer_max_tokens > 0 else 0.0

    @property
    def conversation_turns(self) -> List[ConversationTurn]:
        return list(self._conversation_turns)

    def add_context(
        self,
        key: str,
        content: str,
        priority: MemoryPriority = MemoryPriority.NORMAL,
        role: str = "system",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> MemoryEntry:
        tokens = self._token_counter(content)
        entry = self.store(
            key=key,
            value=content,
            priority=priority,
            tags={role},
            metadata={"token_count": tokens, **(metadata or {})},
            source="context",
        )
        self._context_buffer[key] = entry
        self._token_usage[key] = tokens
        self._total_tokens += tokens
        self._enforce_budget()
        return entry

    def add_user_message(
        self,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ConversationTurn:
        self._turn_counter += 1
        tokens = self._token_counter(content)
        turn = ConversationTurn(
            turn_id=self._turn_counter,
            role="user",
            content=content,
            token_count=tokens,
            timestamp=datetime.utcnow(),
            metadata=metadata or {},
        )
        self._conversation_turns.append(turn)
        key = f"turn_{self._turn_counter}_user"
        self.add_context(key, content, role="user", metadata={"turn_id": self._turn_counter})
        self._trim_old_turns()
        return turn

    def add_assistant_message(
        self,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ConversationTurn:
        self._turn_counter += 1
        tokens = self._token_counter(content)
        turn = ConversationTurn(
            turn_id=self._turn_counter,
            role="assistant",
            content=content,
            token_count=tokens,
            timestamp=datetime.utcnow(),
            metadata=metadata or {},
        )
        self._conversation_turns.append(turn)
        key = f"turn_{self._turn_counter}_assistant"
        self.add_context(key, content, role="assistant", metadata={"turn_id": self._turn_counter})
        self._trim_old_turns()
        return turn

    def add_system_instruction(
        self,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ConversationTurn:
        tokens = self._token_counter(content)
        turn = ConversationTurn(
            turn_id=0,
            role="system",
            content=content,
            token_count=tokens,
            timestamp=datetime.utcnow(),
            metadata=metadata or {},
        )
        self._system_tokens = tokens
        key = "system_instruction"
        self.add_context(key, content, priority=MemoryPriority.CRITICAL, role="system")
        return turn

    def get_messages(self, include_system: bool = True) -> List[Dict[str, str]]:
        messages = []
        if include_system:
            sys_entry = self._entries.get("system_instruction")
            if sys_entry:
                messages.append({"role": "system", "content": sys_entry.value})
        for turn in self._conversation_turns:
            messages.append({"role": turn.role, "content": turn.content})
        return messages

    def get_token_usage(self) -> Dict[str, Any]:
        return {
            "total_tokens": self._total_tokens,
            "system_tokens": self._system_tokens,
            "buffer_tokens": self._buffer_max_tokens,
            "available_tokens": self.available_tokens,
            "utilization": self.utilization,
            "turn_count": len(self._conversation_turns),
            "entry_count": len(self._entries),
            "per_entry": dict(self._token_usage),
        }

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
        for key, entry in self._entries.items():
            if entry.is_expired():
                continue
            if memory_type and entry.memory_type != memory_type:
                continue
            if tags and not entry.tags.intersection(tags):
                continue
            if min_priority and entry.priority.value < min_priority.value:
                continue
            content = str(entry.value).lower()
            score = 0.0
            if query_lower in content:
                score = 1.0
            elif any(word in content for word in query_lower.split()):
                score = 0.5
            if score > 0:
                results.append(MemorySearchResult(entry=entry, score=score))
        results.sort(key=lambda r: (r.score, r.entry.priority.value), reverse=True)
        return results[:limit]

    def get_recent_context(self, n_turns: int = 10) -> List[Dict[str, Any]]:
        recent = self._conversation_turns[-n_turns:]
        return [t.to_dict() for t in recent]

    def summarize_old_turns(self, max_age_turns: int = 20) -> Optional[str]:
        if len(self._conversation_turns) <= max_age_turns:
            return None
        old_turns = self._conversation_turns[:-max_age_turns]
        summary_parts = []
        for turn in old_turns:
            summary_parts.append(f"{turn.role}: {turn.content[:200]}")
        summary = " | ".join(summary_parts)
        for turn in old_turns:
            turn.summary = summary
        return summary

    def _enforce_budget(self) -> None:
        strategy = self._working_config.strategy
        if strategy == ContextWindowStrategy.TOKEN_AWARE:
            self._enforce_token_budget()
        elif strategy == ContextWindowStrategy.PRIORITY:
            self._enforce_priority_budget()
        elif strategy == ContextWindowStrategy.SLIDING:
            self._enforce_sliding_budget()

    def _enforce_token_budget(self) -> None:
        while self._total_tokens > self._buffer_max_tokens and self._context_buffer:
            oldest_key, oldest_entry = next(iter(self._context_buffer.items()))
            if oldest_entry.priority == MemoryPriority.CRITICAL:
                keys = list(self._context_buffer.keys())
                for k in keys:
                    e = self._context_buffer[k]
                    if e.priority != MemoryPriority.CRITICAL:
                        self._remove_from_buffer(k)
                        break
                else:
                    break
            else:
                self._remove_from_buffer(oldest_key)

    def _enforce_priority_budget(self) -> None:
        if self._total_tokens <= self._buffer_max_tokens:
            return
        entries_with_priority = [
            (k, e, e.priority.value) for k, e in self._context_buffer.items()
        ]
        entries_with_priority.sort(key=lambda x: x[2])
        for key, entry, _ in entries_with_priority:
            if self._total_tokens <= self._buffer_max_tokens:
                break
            if entry.priority != MemoryPriority.CRITICAL:
                self._remove_from_buffer(key)

    def _enforce_sliding_budget(self) -> None:
        while len(self._context_buffer) > self._working_config.max_turns:
            oldest_key = next(iter(self._context_buffer))
            self._remove_from_buffer(oldest_key)

    def _remove_from_buffer(self, key: str) -> None:
        entry = self._context_buffer.pop(key, None)
        if entry:
            tokens = self._token_usage.pop(key, 0)
            self._total_tokens -= tokens
            self._total_tokens = max(0, self._total_tokens)

    def _trim_old_turns(self) -> None:
        max_turns = self._working_config.max_turns
        if len(self._conversation_turns) > max_turns:
            excess = len(self._conversation_turns) - max_turns
            self._conversation_turns = self._conversation_turns[excess:]

    def reset(self) -> None:
        self._context_buffer.clear()
        self._token_usage.clear()
        self._total_tokens = 0
        self._conversation_turns.clear()
        self._turn_counter = 0
        self.clear()

    def to_dict(self) -> Dict[str, Any]:
        base = super().to_dict()
        base["working_config"] = {
            "max_tokens": self._working_config.max_tokens,
            "strategy": self._working_config.strategy.value,
            "total_tokens": self._total_tokens,
            "available_tokens": self.available_tokens,
            "utilization": self.utilization,
        }
        base["conversation_turns"] = [t.to_dict() for t in self._conversation_turns]
        return base

    def __repr__(self) -> str:
        return (
            f"WorkingMemory("
            f"tokens={self._total_tokens}/{self._buffer_max_tokens}, "
            f"turns={len(self._conversation_turns)}, "
            f"entries={len(self._entries)})"
        )
