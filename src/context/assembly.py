"""
Context Assembly Engine for Multi-Agent Engineering System.

Combines system prompts, conversation history, retrieved documents, and
current queries within a token budget with priority ordering and deduplication.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

logger = logging.getLogger(__name__)


class SlotType(Enum):
    """Assembly slot types defining insertion order."""
    SYSTEM_PROMPT = auto()
    PERSONA = auto()
    INSTRUCTIONS = auto()
    TOOLS = auto()
    MEMORY = auto()
    RETRIEVED_DOCS = auto()
    HISTORY = auto()
    WORKING_STATE = auto()
    CURRENT_QUERY = auto()
    OUTPUT_FORMAT = auto()


class AssemblyStrategy(Enum):
    """Strategies for combining context items."""
    CONCATENATE = auto()
    PRIORITY_QUEUE = auto()
    ROUND_ROBIN = auto()
    WEIGHTED = auto()
    ADAPTIVE = auto()


@dataclass
class ContentSlot:
    """A named slot in the context assembly."""
    slot_type: SlotType
    content: str
    token_count: int
    priority: int = 5
    required: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)
    source_id: str = ""
    created_at: float = field(default_factory=time.time)


@dataclass
class AssemblyConfig:
    """Configuration for context assembly."""
    strategy: AssemblyStrategy = AssemblyStrategy.PRIORITY_QUEUE
    total_token_budget: int = 8192
    system_prompt_tokens: int = 1024
    history_tokens: int = 2048
    retrieved_tokens: int = 2048
    query_tokens: int = 512
    reserved_tokens: int = 512
    dedup_enabled: bool = True
    dedup_similarity_threshold: float = 0.80
    min_content_length: int = 10
    enable_compression: bool = False
    compression_ratio: float = 0.5
    separator: str = "\n\n"

    @property
    def available_tokens(self) -> int:
        return self.total_token_budget - self.reserved_tokens


@dataclass
class SlotAllocation:
    """Tracks token allocation for a slot type."""
    slot_type: SlotType
    allocated_tokens: int
    used_tokens: int = 0
    overflow: int = 0

    @property
    def remaining(self) -> int:
        return max(0, self.allocated_tokens - self.used_tokens)

    @property
    def utilization(self) -> float:
        if self.allocated_tokens == 0:
            return 0.0
        return self.used_tokens / self.allocated_tokens


@dataclass
class AssemblyOutput:
    """Final output of context assembly."""
    text: str
    total_tokens: int
    slots_used: int
    slots_dropped: int
    allocations: Dict[str, SlotAllocation]
    dedup_count: int
    assembly_time_ms: float
    strategy_used: AssemblyStrategy
    warnings: List[str] = field(default_factory=list)


class TokenEstimator:
    """Lightweight token estimator for assembly decisions."""

    _WORD_RE = re.compile(r"\b\w+\b")
    _CODE_BLOCK_RE = re.compile(r"```[\s\S]*?```", re.MULTILINE)

    def __init__(self, chars_per_token: float = 3.8) -> None:
        self._cpt = chars_per_token
        self._cache: Dict[str, int] = {}
        self._cache_max = 5000

    def estimate(self, text: str) -> int:
        if text in self._cache:
            return self._cache[text]
        code_blocks = self._CODE_BLOCK_RE.findall(text)
        code_tokens = sum(len(block) / 2.5 for block in code_blocks)
        non_code = self._CODE_BLOCK_RE.sub("", text)
        word_tokens = len(self._WORD_RE.findall(non_code)) * 1.3
        char_tokens = len(non_code) / self._cpt
        total = max(1, int(code_tokens + (word_tokens + char_tokens) / 2))

        if len(self._cache) >= self._cache_max:
            for k in list(self._cache.keys())[:2500]:
                del self._cache[k]
        self._cache[text] = total
        return total

    def estimate_batch(self, texts: Sequence[str]) -> List[int]:
        return [self.estimate(t) for t in texts]


class ContentDeduplicator:
    """Removes duplicate or near-duplicate content from assembly inputs."""

    def __init__(self, similarity_threshold: float = 0.80) -> None:
        self._threshold = similarity_threshold
        self._seen_hashes: Set[int] = set()
        self._content_hashes: List[Tuple[int, str, int]] = []

    def reset(self) -> None:
        self._seen_hashes.clear()
        self._content_hashes.clear()

    def _shingle(self, text: str, k: int = 3) -> Set[str]:
        words = text.lower().split()
        if len(words) < k:
            return {" ".join(words)}
        return {" ".join(words[i : i + k]) for i in range(len(words) - k + 1)}

    def _jaccard(self, set_a: Set[str], set_b: Set[str]) -> float:
        if not set_a or not set_b:
            return 0.0
        return len(set_a & set_b) / len(set_a | set_b)

    def is_duplicate(self, content: str, slot_type: SlotType | None = None) -> bool:
        content_hash = hash(content[:500])
        if content_hash in self._seen_hashes:
            return True
        shingles = self._shingle(content)
        for existing_hash, existing_content, _ in self._content_hashes:
            if abs(hash(existing_content[:500]) - content_hash) < 50:
                existing_shingles = self._shingle(existing_content)
                similarity = self._jaccard(shingles, existing_shingles)
                if similarity >= self._threshold:
                    return True
        return False

    def register(self, content: str, slot_type: SlotType | None = None) -> None:
        content_hash = hash(content[:500])
        self._seen_hashes.add(content_hash)
        st_value = slot_type.value if slot_type else 0
        self._content_hashes.append((content_hash, content, st_value))

    def deduplicate_slots(self, slots: List[ContentSlot]) -> List[ContentSlot]:
        self.reset()
        unique: List[ContentSlot] = []
        removed = 0
        for slot in sorted(slots, key=lambda s: (-s.priority, s.slot_type.value)):
            if self.is_duplicate(slot.content, slot.slot_type):
                removed += 1
                continue
            if len(slot.content.strip()) < 10:
                removed += 1
                continue
            self.register(slot.content, slot.slot_type)
            unique.append(slot)
        if removed > 0:
            logger.debug("Deduplicator removed %d duplicate slots", removed)
        return unique


class ContextAssembler:
    """
    Assembles context windows from multiple content slots.

    Combines system prompts, history, retrieved docs, and queries within
    a configurable token budget, applying priority ordering and deduplication.
    """

    def __init__(self, config: AssemblyConfig | None = None) -> None:
        self._config = config or AssemblyConfig()
        self._estimator = TokenEstimator()
        self._deduplicator = ContentDeduplicator(
            self._config.dedup_similarity_threshold
        )
        self._slots: List[ContentSlot] = []
        self._allocations: Dict[SlotType, SlotAllocation] = {}
        self._init_allocations()
        self._assembly_count = 0
        self._hooks: Dict[str, List[Callable[..., Any]]] = {
            "pre_assembly": [],
            "post_assembly": [],
            "on_overflow": [],
            "on_dedup": [],
        }
        logger.info(
            "ContextAssembler initialized: budget=%d, strategy=%s",
            self._config.total_token_budget,
            self._config.strategy.name,
        )

    def _init_allocations(self) -> None:
        budget = self._config.available_tokens
        allocation_map = {
            SlotType.SYSTEM_PROMPT: 0.18,
            SlotType.PERSONA: 0.03,
            SlotType.INSTRUCTIONS: 0.08,
            SlotType.TOOLS: 0.05,
            SlotType.MEMORY: 0.08,
            SlotType.RETRIEVED_DOCS: 0.28,
            SlotType.HISTORY: 0.18,
            SlotType.WORKING_STATE: 0.04,
            SlotType.CURRENT_QUERY: 0.05,
            SlotType.OUTPUT_FORMAT: 0.03,
        }
        for slot_type, pct in allocation_map.items():
            allocated = int(budget * pct)
            self._allocations[slot_type] = SlotAllocation(
                slot_type=slot_type, allocated_tokens=allocated
            )

    @property
    def config(self) -> AssemblyConfig:
        return self._config

    @config.setter
    def config(self, value: AssemblyConfig) -> None:
        self._config = value
        self._init_allocations()

    @property
    def allocations(self) -> Dict[SlotType, SlotAllocation]:
        return dict(self._allocations)

    def add_hook(self, event: str, callback: Callable[..., Any]) -> None:
        if event in self._hooks:
            self._hooks[event].append(callback)

    def set_slot(self, slot_type: SlotType, content: str, **kwargs: Any) -> ContentSlot:
        token_count = kwargs.pop("token_count", None) or self._estimator.estimate(content)
        required = kwargs.pop("required", slot_type in (SlotType.SYSTEM_PROMPT, SlotType.CURRENT_QUERY))
        priority = kwargs.pop("priority", self._slot_default_priority(slot_type))
        slot = ContentSlot(
            slot_type=slot_type,
            content=content,
            token_count=token_count,
            priority=priority,
            required=required,
            metadata=kwargs.get("metadata", {}),
            source_id=kwargs.get("source_id", ""),
        )
        self._slots = [s for s in self._slots if s.slot_type != slot_type]
        self._slots.append(slot)
        return slot

    def add_slot(self, slot_type: SlotType, content: str, **kwargs: Any) -> ContentSlot:
        token_count = kwargs.pop("token_count", None) or self._estimator.estimate(content)
        slot = ContentSlot(
            slot_type=slot_type,
            content=content,
            token_count=token_count,
            priority=kwargs.get("priority", 5),
            required=kwargs.get("required", False),
            metadata=kwargs.get("metadata", {}),
            source_id=kwargs.get("source_id", ""),
        )
        self._slots.append(slot)
        return slot

    def set_history(self, messages: List[Dict[str, str]], separator: str = "\n") -> None:
        parts: List[str] = []
        for msg in messages:
            role = msg.get("role", "unknown")
            content = msg.get("content", "")
            parts.append(f"{role}: {content}")
        combined = separator.join(parts)
        self.set_slot(SlotType.HISTORY, combined)

    def set_retrieved_documents(self, documents: List[str], separator: str = "\n\n---\n\n") -> None:
        combined = separator.join(documents)
        self.set_slot(SlotType.RETRIEVED_DOCS, combined)

    def set_current_query(self, query: str) -> None:
        self.set_slot(SlotType.CURRENT_QUERY, query)

    def set_system_prompt(self, prompt: str) -> None:
        self.set_slot(SlotType.SYSTEM_PROMPT, prompt, required=True)

    def clear(self) -> None:
        self._slots.clear()

    def clear_slot(self, slot_type: SlotType) -> None:
        self._slots = [s for s in self._slots if s.slot_type != slot_type]

    def _slot_default_priority(self, slot_type: SlotType) -> int:
        priority_map = {
            SlotType.SYSTEM_PROMPT: 10,
            SlotType.CURRENT_QUERY: 9,
            SlotType.INSTRUCTIONS: 8,
            SlotType.PERSONA: 7,
            SlotType.OUTPUT_FORMAT: 6,
            SlotType.MEMORY: 5,
            SlotType.RETRIEVED_DOCS: 4,
            SlotType.HISTORY: 3,
            SlotType.WORKING_STATE: 2,
            SlotType.TOOLS: 1,
        }
        return priority_map.get(slot_type, 5)

    def _fit_slots_to_budget(
        self, slots: List[ContentSlot], budget_tokens: int
    ) -> Tuple[List[ContentSlot], List[ContentSlot]]:
        required = [s for s in slots if s.required]
        optional = [s for s in slots if not s.required]
        optional.sort(key=lambda s: (-s.priority, self._slot_order(s.slot_type)))

        required_tokens = sum(s.token_count for s in required)
        remaining = budget_tokens - required_tokens

        if remaining < 0:
            logger.warning(
                "Required slots exceed budget: %d required vs %d available",
                required_tokens,
                budget_tokens,
            )
            return required, optional

        selected: List[ContentSlot] = list(required)
        dropped: List[ContentSlot] = []
        for slot in optional:
            if slot.token_count <= remaining:
                selected.append(slot)
                remaining -= slot.token_count
            else:
                dropped.append(slot)

        return selected, dropped

    def _slot_order(self, slot_type: SlotType) -> int:
        order = [
            SlotType.SYSTEM_PROMPT,
            SlotType.CURRENT_QUERY,
            SlotType.INSTRUCTIONS,
            SlotType.PERSONA,
            SlotType.OUTPUT_FORMAT,
            SlotType.TOOLS,
            SlotType.MEMORY,
            SlotType.RETRIEVED_DOCS,
            SlotType.WORKING_STATE,
            SlotType.HISTORY,
        ]
        try:
            return order.index(slot_type)
        except ValueError:
            return len(order)

    def _order_slots(self, slots: List[ContentSlot]) -> List[ContentSlot]:
        return sorted(slots, key=lambda s: (-s.priority, self._slot_order(s.slot_type)))

    def _format_slots(self, ordered: List[ContentSlot]) -> str:
        parts: List[str] = []
        for slot in ordered:
            content = slot.content.strip()
            if content:
                parts.append(content)
        return self._config.separator.join(parts)

    def _fire_hooks(self, event: str, **kwargs: Any) -> None:
        for callback in self._hooks.get(event, []):
            try:
                callback(**kwargs)
            except Exception:
                logger.exception("Hook %s callback failed", event)

    def assemble(self) -> AssemblyOutput:
        start = time.time()
        self._assembly_count += 1
        warnings: List[str] = []

        self._fire_hooks("pre_assembly", slots=self._slots)

        slots_to_process = list(self._slots)

        if self._config.dedup_enabled:
            before_count = len(slots_to_process)
            slots_to_process = self._deduplicator.deduplicate_slots(slots_to_process)
            dedup_count = before_count - len(slots_to_process)
            if dedup_count > 0:
                self._fire_hooks("on_dedup", count=dedup_count)
        else:
            dedup_count = 0

        budget = self._config.available_tokens
        selected, dropped = self._fit_slots_to_budget(slots_to_process, budget)

        if dropped:
            dropped_names = [s.slot_type.name for s in dropped]
            warnings.append(f"Dropped slots due to budget: {', '.join(dropped_names)}")
            self._fire_hooks("on_overflow", dropped=dropped)

        ordered = self._order_slots(selected)
        assembled_text = self._format_slots(ordered)

        total_tokens = self._estimator.estimate(assembled_text)

        for slot in selected:
            alloc = self._allocations.get(slot.slot_type)
            if alloc:
                alloc.used_tokens += slot.token_count

        strategy = self._config.strategy
        elapsed_ms = (time.time() - start) * 1000

        allocations_snapshot = {
            st.name: SlotAllocation(
                slot_type=alloc.slot_type,
                allocated_tokens=alloc.allocated_tokens,
                used_tokens=alloc.used_tokens,
                overflow=max(0, alloc.used_tokens - alloc.allocated_tokens),
            )
            for st, alloc in self._allocations.items()
            if alloc.used_tokens > 0
        }

        result = AssemblyOutput(
            text=assembled_text,
            total_tokens=total_tokens,
            slots_used=len(selected),
            slots_dropped=len(dropped),
            allocations=allocations_snapshot,
            dedup_count=dedup_count,
            assembly_time_ms=elapsed_ms,
            strategy_used=strategy,
            warnings=warnings,
        )

        self._fire_hooks("post_assembly", result=result)

        logger.info(
            "Assembly #%d: %d tokens, %d slots used, %d dropped, %.1fms",
            self._assembly_count,
            total_tokens,
            len(selected),
            len(dropped),
            elapsed_ms,
        )

        return result

    def get_token_usage(self) -> Dict[str, Any]:
        usage: Dict[str, Any] = {}
        total_used = 0
        for st, alloc in self._allocations.items():
            if alloc.used_tokens > 0:
                usage[st.name] = {
                    "allocated": alloc.allocated_tokens,
                    "used": alloc.used_tokens,
                    "remaining": alloc.remaining,
                    "utilization": f"{alloc.utilization:.1%}",
                }
                total_used += alloc.used_tokens
        usage["total"] = {
            "allocated": self._config.available_tokens,
            "used": total_used,
            "remaining": max(0, self._config.available_tokens - total_used),
        }
        return usage

    def preview(self, max_chars: int = 3000) -> str:
        result = self.assemble()
        text = result.text
        if len(text) <= max_chars:
            return text
        return text[:max_chars] + f"\n... ({len(text) - max_chars} chars truncated)"

    def reset_allocations(self) -> None:
        for alloc in self._allocations.values():
            alloc.used_tokens = 0
            alloc.overflow = 0

    def validate(self) -> List[str]:
        issues: List[str] = []
        required_types = {SlotType.SYSTEM_PROMPT, SlotType.CURRENT_QUERY}
        present_types = {s.slot_type for s in self._slots}
        missing = required_types - present_types
        if missing:
            issues.append(f"Missing required slots: {[s.name for s in missing]}")

        total_tokens = sum(s.token_count for s in self._slots)
        if total_tokens > self._config.available_tokens:
            issues.append(
                f"Total slot tokens ({total_tokens}) exceed budget "
                f"({self._config.available_tokens})"
            )

        for slot in self._slots:
            if slot.token_count > self._config.available_tokens * 0.6:
                issues.append(
                    f"Slot {slot.slot_type.name} uses {slot.token_count} tokens "
                    f"({slot.token_count / self._config.available_tokens:.0%} of budget)"
                )

        return issues
