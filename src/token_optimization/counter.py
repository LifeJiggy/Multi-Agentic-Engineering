"""Token counting per model for the Multi-Agent Engineering System.

Provides model-aware tokenization, per-model token count tracking,
history and statistics, and batch token counting utilities.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

logger = logging.getLogger(__name__)


class ModelFamily(Enum):
    """Classification of model families by tokenizer behavior."""

    CL100K = "cl100k"
    P50K = "p50k"
    R50K = "r50k"
    O200K = "o200k"
    ANTHROPIC = "anthropic"
    GOOGLE = "google"
    META_LLAMA = "meta_llama"
    MISTRAL = "mistral"
    CUSTOM = "custom"


MODEL_FAMILY_MAP: Dict[str, ModelFamily] = {
    "gpt-4": ModelFamily.CL100K,
    "gpt-4-turbo": ModelFamily.CL100K,
    "gpt-4o": ModelFamily.O200K,
    "gpt-4o-mini": ModelFamily.O200K,
    "gpt-3.5-turbo": ModelFamily.CL100K,
    "gpt-3.5-turbo-16k": ModelFamily.CL100K,
    "text-davinci-003": ModelFamily.P50K,
    "text-davinci-002": ModelFamily.P50K,
    "code-davinci-002": ModelFamily.P50K,
    "claude-3-opus": ModelFamily.ANTHROPIC,
    "claude-3-sonnet": ModelFamily.ANTHROPIC,
    "claude-3-haiku": ModelFamily.ANTHROPIC,
    "claude-3.5-sonnet": ModelFamily.ANTHROPIC,
    "claude-3.5-haiku": ModelFamily.ANTHROPIC,
    "gemini-pro": ModelFamily.GOOGLE,
    "gemini-1.5-pro": ModelFamily.GOOGLE,
    "gemini-1.5-flash": ModelFamily.GOOGLE,
    "gemini-2.0-flash": ModelFamily.GOOGLE,
    "llama-3-8b": ModelFamily.META_LLAMA,
    "llama-3-70b": ModelFamily.META_LLAMA,
    "llama-3.1-8b": ModelFamily.META_LLAMA,
    "llama-3.1-70b": ModelFamily.META_LLAMA,
    "llama-3.1-405b": ModelFamily.META_LLAMA,
    "mistral-7b": ModelFamily.MISTRAL,
    "mistral-large": ModelFamily.MISTRAL,
    "mixtral-8x7b": ModelFamily.MISTRAL,
    "mixtral-8x22b": ModelFamily.MISTRAL,
}

CONTEXT_WINDOW_MAP: Dict[str, int] = {
    "gpt-4": 8192,
    "gpt-4-turbo": 128000,
    "gpt-4o": 128000,
    "gpt-4o-mini": 128000,
    "gpt-3.5-turbo": 4096,
    "gpt-3.5-turbo-16k": 16384,
    "text-davinci-003": 4096,
    "claude-3-opus": 200000,
    "claude-3-sonnet": 200000,
    "claude-3-haiku": 200000,
    "claude-3.5-sonnet": 200000,
    "claude-3.5-haiku": 200000,
    "gemini-pro": 32768,
    "gemini-1.5-pro": 2097152,
    "gemini-1.5-flash": 1048576,
    "gemini-2.0-flash": 1048576,
    "llama-3-8b": 8192,
    "llama-3-70b": 8192,
    "llama-3.1-8b": 131072,
    "llama-3.1-70b": 131072,
    "llama-3.1-405b": 131072,
    "mistral-7b": 32768,
    "mistral-large": 128000,
    "mixtral-8x7b": 32768,
    "mixtral-8x22b": 65536,
}

_TIKTOKEN_IMPORT_FAILED = False
try:
    import tiktoken
except ImportError:
    _TIKTOKEN_IMPORT_FAILED = True
    tiktoken = None  # type: ignore[assignment]


@dataclass
class TokenCount:
    """Result of a single token count operation."""

    model: str
    text: str
    token_count: int
    character_count: int
    word_count: int
    encoding_name: str
    timestamp: datetime = field(default_factory=datetime.utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def chars_per_token(self) -> float:
        return self.character_count / self.token_count if self.token_count > 0 else 0.0

    @property
    def words_per_token(self) -> float:
        return self.word_count / self.token_count if self.token_count > 0 else 0.0


@dataclass
class BatchTokenCount:
    """Aggregated result from counting tokens across multiple text segments."""

    model: str
    total_tokens: int
    segment_counts: List[TokenCount]
    total_characters: int = 0
    total_words: int = 0

    @property
    def segment_count(self) -> int:
        return len(self.segment_counts)

    @property
    def average_tokens_per_segment(self) -> float:
        return self.total_tokens / self.segment_count if self.segment_count > 0 else 0.0

    @property
    def min_tokens(self) -> int:
        if not self.segment_counts:
            return 0
        return min(tc.token_count for tc in self.segment_counts)

    @property
    def max_tokens(self) -> int:
        if not self.segment_counts:
            return 0
        return max(tc.token_count for tc in self.segment_counts)


@dataclass
class TokenStats:
    """Aggregate statistics over a series of token count operations."""

    model: str
    total_counted: int = 0
    total_texts: int = 0
    total_tokens: int = 0
    min_tokens: int = 0
    max_tokens: int = 0
    avg_tokens: float = 0.0
    p50_tokens: float = 0.0
    p95_tokens: float = 0.0
    p99_tokens: float = 0.0
    std_deviation: float = 0.0
    first_seen: Optional[datetime] = None
    last_seen: Optional[datetime] = None

    @property
    def total_characters(self) -> int:
        return self.total_counted


class ModelTokenizer:
    """Model-aware tokenizer backed by tiktoken for OpenAI models and
    heuristic counting for non-OpenAI models.

    Thread-safe: all internal state is protected by a reentrant lock.
    """

    def __init__(
        self,
        default_model: str = "gpt-4o",
        cache_tiktoken_encodings: bool = True,
    ) -> None:
        self._default_model = default_model
        self._cache_tiktoken = cache_tiktoken_encodings
        self._encoding_cache: Dict[str, Any] = {}
        self._lock = threading.RLock()
        self._count_history: deque[TokenCount] = deque(maxlen=10000)
        self._model_stats: Dict[str, _RunningStats] = defaultdict(_RunningStats)
        self._model_family_map = dict(MODEL_FAMILY_MAP)
        self._context_window_map = dict(CONTEXT_WINDOW_MAP)
        logger.info(
            "ModelTokenizer initialized (default=%s, tiktoken_available=%s)",
            self._default_model,
            not _TIKTOKEN_IMPORT_FAILED,
        )

    # ---- Public API ----

    def count_tokens(
        self, text: str, model: Optional[str] = None, **kwargs: Any
    ) -> TokenCount:
        """Count tokens for *text* using the tokenizer for *model*."""
        model = model or self._default_model
        encoding_name = self._encoding_name(model)
        token_count = self._encode(text, model)
        char_count = len(text)
        word_count = len(text.split())
        tc = TokenCount(
            model=model,
            text=text,
            token_count=token_count,
            character_count=char_count,
            word_count=word_count,
            encoding_name=encoding_name,
            metadata=kwargs,
        )
        with self._lock:
            self._count_history.append(tc)
            self._model_stats[model].update(token_count)
        logger.debug(
            "count_tokens model=%s tokens=%d chars=%d words=%d",
            model,
            token_count,
            char_count,
            word_count,
        )
        return tc

    def count_tokens_batch(
        self,
        texts: Sequence[str],
        model: Optional[str] = None,
        **kwargs: Any,
    ) -> BatchTokenCount:
        """Count tokens for a batch of texts in one call."""
        model = model or self._default_model
        counts: List[TokenCount] = []
        total_tokens = 0
        total_chars = 0
        total_words = 0
        for text in texts:
            tc = self.count_tokens(text, model=model, **kwargs)
            counts.append(tc)
            total_tokens += tc.token_count
            total_chars += tc.character_count
            total_words += tc.word_count
        result = BatchTokenCount(
            model=model,
            total_tokens=total_tokens,
            segment_counts=counts,
            total_characters=total_chars,
            total_words=total_words,
        )
        logger.debug(
            "count_tokens_batch model=%s segments=%d total=%d",
            model,
            len(counts),
            total_tokens,
        )
        return result

    def count_message_tokens(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
    ) -> int:
        """Estimate token count for a chat message list.

        Applies the per-message overhead that OpenAI-style APIs charge
        (4 tokens per message + 2 for the conversation priming).
        Non-OpenAI models use a simplified 4-token overhead.
        """
        model = model or self._default_model
        family = self._resolve_family(model)
        overhead_per_message = 4
        priming_tokens = 2
        if family in (ModelFamily.ANTHROPIC,):
            overhead_per_message = 4
            priming_tokens = 1
        elif family in (ModelFamily.GOOGLE, ModelFamily.META_LLAMA, ModelFamily.MISTRAL):
            overhead_per_message = 2
            priming_tokens = 0

        total = priming_tokens
        for msg in messages:
            content = msg.get("content", "")
            token_count = self._encode(content, model)
            total += overhead_per_message + token_count
            role = msg.get("role", "")
            total += self._encode(role, model)
        return total

    def count_system_prompt(
        self,
        system_prompt: str,
        model: Optional[str] = None,
    ) -> int:
        """Count tokens for a system prompt with role overhead."""
        model = model or self._default_model
        content_tokens = self._encode(system_prompt, model)
        role_tokens = self._encode("system", model)
        return 4 + role_tokens + content_tokens

    def estimate_messages_after_truncation(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int,
        model: Optional[str] = None,
        preserve_system: bool = True,
        preserve_last_n: int = 1,
    ) -> List[Dict[str, str]]:
        """Return a truncated message list that fits within *max_tokens*.

        Keeps system message (if *preserve_system*), the last *preserve_last_n*
        user messages, and fills in as many earlier messages as possible from
        the tail end.
        """
        model = model or self._default_model
        if not messages:
            return []

        system_msgs: List[Dict[str, str]] = []
        non_system: List[Dict[str, str]] = []
        for msg in messages:
            if preserve_system and msg.get("role") == "system":
                system_msgs.append(msg)
            else:
                non_system.append(msg)

        system_tokens = sum(
            self.count_message_tokens([m], model=model) for m in system_msgs
        )
        if system_tokens >= max_tokens:
            logger.warning(
                "System prompt alone (%d tokens) exceeds budget (%d)",
                system_tokens,
                max_tokens,
            )
            return system_msgs

        remaining_budget = max_tokens - system_tokens
        if len(non_system) <= preserve_last_n:
            kept = non_system
        else:
            tail = non_system[-preserve_last_n:]
            head = non_system[:-preserve_last_n]
            tail_tokens = sum(
                self.count_message_tokens([m], model=model) for m in tail
            )
            remaining_after_tail = remaining_budget - tail_tokens
            kept_head: List[Dict[str, str]] = []
            running = 0
            for msg in reversed(head):
                msg_tokens = self.count_message_tokens([msg], model=model)
                if running + msg_tokens <= remaining_after_tail:
                    kept_head.insert(0, msg)
                    running += msg_tokens
                else:
                    break
            kept = kept_head + tail

        result = system_msgs + kept
        logger.debug(
            "Truncated messages from %d to %d (budget=%d)",
            len(messages),
            len(result),
            max_tokens,
        )
        return result

    def encoding_name(self, model: Optional[str] = None) -> str:
        """Return the encoding name used by *model*."""
        model = model or self._default_model
        return self._encoding_name(model)

    def context_window(self, model: Optional[str] = None) -> int:
        """Return the context window size for *model*."""
        model = model or self._default_model
        return self._context_window_map.get(model, 4096)

    def tokens_remaining(
        self, used: int, model: Optional[str] = None
    ) -> int:
        """How many tokens are left in the context window after *used* tokens."""
        return max(0, self.context_window(model) - used)

    def get_stats(self, model: Optional[str] = None) -> TokenStats:
        """Aggregate statistics for *model* (or all models if None)."""
        with self._lock:
            if model is not None:
                rs = self._model_stats.get(model)
                if rs is None:
                    return TokenStats(model=model)
                return rs.to_stats(model)
            return self._combined_stats()

    def get_history(
        self,
        model: Optional[str] = None,
        limit: int = 100,
        since: Optional[datetime] = None,
    ) -> List[TokenCount]:
        """Return recent token count records, newest first."""
        with self._lock:
            items: List[TokenCount] = []
            for tc in reversed(self._count_history):
                if model is not None and tc.model != model:
                    continue
                if since is not None and tc.timestamp < since:
                    continue
                items.append(tc)
                if len(items) >= limit:
                    break
        return items

    def register_model(
        self,
        model_id: str,
        family: ModelFamily,
        context_window: int = 128000,
    ) -> None:
        """Register a custom model with its tokenizer family and context size."""
        with self._lock:
            self._model_family_map[model_id] = family
            self._context_window_map[model_id] = context_window
        logger.info(
            "Registered model %s (family=%s, ctx=%d)",
            model_id,
            family.value,
            context_window,
        )

    def clear_history(self, model: Optional[str] = None) -> int:
        """Clear count history. Returns number of entries removed."""
        with self._lock:
            if model is None:
                count = len(self._count_history)
                self._count_history.clear()
                self._model_stats.clear()
                return count
            original = len(self._count_history)
            self._count_history = deque(
                (tc for tc in self._count_history if tc.model != model),
                maxlen=10000,
            )
            self._model_stats.pop(model, None)
            return original - len(self._count_history)

    def hash_text(self, text: str) -> str:
        """Return a fast SHA-256 hex digest of *text* (for caching keys)."""
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    # ---- Internal helpers ----

    def _resolve_family(self, model: str) -> ModelFamily:
        if model in self._model_family_map:
            return self._model_family_map[model]
        for prefix, family in self._model_family_map.items():
            if model.startswith(prefix):
                return family
        return ModelFamily.CUSTOM

    def _encoding_name(self, model: str) -> str:
        family = self._resolve_family(model)
        if family == ModelFamily.ANTHROPIC:
            return "anthropic-claude"
        if family == ModelFamily.GOOGLE:
            return "google-gemini"
        if family == ModelFamily.META_LLAMA:
            return "meta-llama"
        if family == ModelFamily.MISTRAL:
            return "mistral"
        encoding_map = {
            ModelFamily.CL100K: "cl100k_base",
            ModelFamily.O200K: "o200k_base",
            ModelFamily.P50K: "p50k_base",
            ModelFamily.R50K: "r50k_base",
            ModelFamily.CUSTOM: "cl100k_base",
        }
        return encoding_map.get(family, "cl100k_base")

    def _encode(self, text: str, model: str) -> int:
        """Encode text to token count for a given model."""
        if not text:
            return 0
        family = self._resolve_family(model)
        if family in (ModelFamily.CL100K, ModelFamily.O200K, ModelFamily.P50K, ModelFamily.R50K):
            return self._encode_tiktoken(text, family)
        if family in (ModelFamily.ANTHROPIC, ModelFamily.GOOGLE, ModelFamily.META_LLAMA, ModelFamily.MISTRAL):
            return self._estimate_non_openai(text, family)
        return self._estimate_non_openai(text, family)

    def _encode_tiktoken(self, text: str, family: ModelFamily) -> int:
        if _TIKTOKEN_IMPORT_FAILED:
            logger.debug("tiktoken not available, falling back to heuristic")
            return self._estimate_fallback(text)
        encoding_map = {
            ModelFamily.CL100K: "cl100k_base",
            ModelFamily.O200K: "o200k_base",
            ModelFamily.P50K: "p50k_base",
            ModelFamily.R50K: "r50k_base",
        }
        enc_name = encoding_map.get(family, "cl100k_base")
        with self._lock:
            if enc_name not in self._encoding_cache:
                try:
                    self._encoding_cache[enc_name] = tiktoken.get_encoding(enc_name)  # type: ignore[union-attr]
                except Exception as exc:
                    logger.warning("Failed to load encoding %s: %s", enc_name, exc)
                    return self._estimate_fallback(text)
            encoder = self._encoding_cache[enc_name]
        try:
            return len(encoder.encode(text))  # type: ignore[union-attr]
        except Exception as exc:
            logger.warning("tiktoken encode failed: %s", exc)
            return self._estimate_fallback(text)

    @staticmethod
    def _estimate_non_openai(text: str, family: ModelFamily) -> int:
        """Heuristic token estimation for non-OpenAI tokenizers.

        These tokenizers are broadly BPE-based with similar ratios.
        The heuristic uses character-count-based approximation with
        model-family-specific tuning.
        """
        if not text:
            return 0
        char_count = len(text)
        ratio_map = {
            ModelFamily.ANTHROPIC: 3.6,
            ModelFamily.GOOGLE: 3.8,
            ModelFamily.META_LLAMA: 3.5,
            ModelFamily.MISTRAL: 3.7,
            ModelFamily.CUSTOM: 3.6,
        }
        ratio = ratio_map.get(family, 3.6)
        base_estimate = char_count / ratio
        word_count = len(text.split())
        word_estimate = word_count * 1.3
        return max(1, int((base_estimate + word_estimate) / 2))

    @staticmethod
    def _estimate_fallback(text: str) -> int:
        """General-purpose heuristic when no tokenizer is available."""
        if not text:
            return 0
        char_count = len(text)
        word_count = len(text.split())
        char_based = char_count / 4.0
        word_based = word_count * 1.3
        return max(1, int((char_based + word_based) / 2))

    def _combined_stats(self) -> TokenStats:
        all_tokens: List[int] = []
        total_texts = 0
        first_seen: Optional[datetime] = None
        last_seen: Optional[datetime] = None
        for tc in self._count_history:
            all_tokens.append(tc.token_count)
            total_texts += 1
            if first_seen is None or tc.timestamp < first_seen:
                first_seen = tc.timestamp
            if last_seen is None or tc.timestamp > last_seen:
                last_seen = tc.timestamp
        if not all_tokens:
            return TokenStats(model="all", first_seen=None, last_seen=None)
        sorted_tokens = sorted(all_tokens)
        n = len(sorted_tokens)
        return TokenStats(
            model="all",
            total_counted=total_texts,
            total_texts=total_texts,
            total_tokens=sum(all_tokens),
            min_tokens=sorted_tokens[0],
            max_tokens=sorted_tokens[-1],
            avg_tokens=sum(all_tokens) / n,
            p50_tokens=sorted_tokens[n // 2],
            p95_tokens=sorted_tokens[int(n * 0.95)] if n > 1 else sorted_tokens[-1],
            p99_tokens=sorted_tokens[int(n * 0.99)] if n > 1 else sorted_tokens[-1],
            std_deviation=_std_dev(all_tokens),
            first_seen=first_seen,
            last_seen=last_seen,
        )


class _RunningStats:
    """Incremental running statistics (Welford's algorithm)."""

    __slots__ = ("n", "mean", "m2", "min_val", "max_val", "first_time", "last_time")

    def __init__(self) -> None:
        self.n: int = 0
        self.mean: float = 0.0
        self.m2: float = 0.0
        self.min_val: int = 0
        self.max_val: int = 0
        self.first_time: Optional[datetime] = None
        self.last_time: Optional[datetime] = None

    def update(self, value: int) -> None:
        self.n += 1
        delta = value - self.mean
        self.mean += delta / self.n
        delta2 = value - self.mean
        self.m2 += delta * delta2
        if self.n == 1:
            self.min_val = value
            self.max_val = value
            self.first_time = datetime.utcnow()
        else:
            self.min_val = min(self.min_val, value)
            self.max_val = max(self.max_val, value)
        self.last_time = datetime.utcnow()

    def variance(self) -> float:
        return self.m2 / self.n if self.n > 1 else 0.0

    def to_stats(self, model: str) -> TokenStats:
        tokens_sorted: List[int] = []
        return TokenStats(
            model=model,
            total_counted=self.n,
            total_texts=self.n,
            total_tokens=int(self.mean * self.n),
            min_tokens=self.min_val if self.n > 0 else 0,
            max_tokens=self.max_val if self.n > 0 else 0,
            avg_tokens=self.mean,
            std_deviation=self.variance() ** 0.5,
            first_seen=self.first_time,
            last_seen=self.last_time,
        )


def _std_dev(values: List[int]) -> float:
    """Compute standard deviation of a list of ints."""
    n = len(values)
    if n < 2:
        return 0.0
    mean = sum(values) / n
    variance = sum((x - mean) ** 2 for x in values) / (n - 1)
    return variance ** 0.5


def count_tokens_simple(text: str, model: str = "gpt-4o") -> int:
    """Convenience function for one-off token counting."""
    tokenizer = ModelTokenizer(default_model=model)
    return tokenizer.count_tokens(text, model=model).token_count


def estimate_prompt_tokens(
    system: str,
    user_messages: List[str],
    assistant_messages: List[str],
    model: str = "gpt-4o",
) -> int:
    """Estimate total tokens for a full prompt (system + user + assistant turns)."""
    tokenizer = ModelTokenizer(default_model=model)
    total = tokenizer.count_tokens(system, model=model).token_count
    for msg in user_messages:
        total += tokenizer.count_tokens(msg, model=model).token_count + 4
    for msg in assistant_messages:
        total += tokenizer.count_tokens(msg, model=model).token_count + 4
    total += 2
    return total
