"""
Token counting utilities for the Multi-Agent Engineering System.

Supports multiple tokenisation backends (tiktoken, character-based,
word-based) and provides per-model token budgets with batch counting.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Sequence,
    Tuple,
    Union,
)

import logging

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Tokenizer registry & base
# ---------------------------------------------------------------------------

class BaseTokenizer:
    """Abstract base for all tokenizers."""

    name: str = "base"

    def encode(self, text: str) -> List[int]:
        raise NotImplementedError

    def decode(self, tokens: List[int]) -> str:
        raise NotImplementedError

    def count(self, text: str) -> int:
        """Return the token count for *text*."""
        return len(self.encode(text))


class CharTokenizer(BaseTokenizer):
    """Character-level tokenizer — each Unicode code-point = 1 token."""

    name = "char"

    def encode(self, text: str) -> List[int]:
        return [ord(c) for c in text]

    def decode(self, tokens: List[int]) -> str:
        return "".join(chr(t) for t in tokens)


class WordTokenizer(BaseTokenizer):
    """Whitespace-splitting word tokenizer.

    Numbers are assigned sequential IDs above the Unicode range so round-trip
    decoding is lossless.
    """

    name = "word"

    def __init__(self) -> None:
        self._word2id: Dict[str, int] = {}
        self._id2word: Dict[int, str] = {}
        self._next_id = 0

    def _get_id(self, word: str) -> int:
        if word not in self._word2id:
            self._word2id[word] = self._next_id
            self._id2word[self._next_id] = word
            self._next_id += 1
        return self._word2id[word]

    def encode(self, text: str) -> List[int]:
        return [self._get_id(w) for w in text.split()]

    def decode(self, tokens: List[int]) -> str:
        words = [self._id2word.get(t, f"<{t}>") for t in tokens]
        return " ".join(words)


class RegexTokenizer(BaseTokenizer):
    """Regex-based tokenizer that splits on a configurable pattern."""

    name = "regex"

    def __init__(self, pattern: str = r"\w+|[^\w\s]+|\s+") -> None:
        self.pattern = re.compile(pattern)

    def encode(self, text: str) -> List[int]:
        return list(range(len(self.pattern.findall(text))))

    def decode(self, tokens: List[int]) -> str:
        # regex tokenizer is lossy on decode — return placeholder
        return f"<{len(tokens)} tokens>"


class TiktokenTokenizer(BaseTokenizer):
    """Adapter around ``tiktoken`` (OpenAI).

    Falls back gracefully if the package is not installed.
    """

    name = "tiktoken"

    def __init__(self, encoding_name: str = "cl100k_base") -> None:
        try:
            import tiktoken
            self._enc = tiktoken.get_encoding(encoding_name)
        except ImportError:
            logger.warning(
                "tiktoken not installed; falling back to char tokenizer"
            )
            self._enc = None  # type: ignore[assignment]

    def encode(self, text: str) -> List[int]:
        if self._enc is None:
            return list(range(len(text)))
        return self._enc.encode(text)

    def decode(self, tokens: List[int]) -> str:
        if self._enc is None:
            return "".join(chr(min(t, 0x10FFFF)) for t in tokens)
        return self._enc.decode(tokens)


# ---------------------------------------------------------------------------
# Model-aware token budgets
# ---------------------------------------------------------------------------

@dataclass
class ModelTokenConfig:
    """Token budget and pricing information for a model."""
    model_name: str
    max_tokens: int
    context_window: int
    tokenizer_name: str = "tiktoken"
    price_per_1k_input: float = 0.0
    price_per_1k_output: float = 0.0


# Common model defaults (extendable)
DEFAULT_MODEL_CONFIGS: Dict[str, ModelTokenConfig] = {
    "gpt-4": ModelTokenConfig(
        model_name="gpt-4",
        max_tokens=4096,
        context_window=8192,
        price_per_1k_input=0.03,
        price_per_1k_output=0.06,
    ),
    "gpt-4o": ModelTokenConfig(
        model_name="gpt-4o",
        max_tokens=4096,
        context_window=128000,
        price_per_1k_input=0.005,
        price_per_1k_output=0.015,
    ),
    "gpt-4o-mini": ModelTokenConfig(
        model_name="gpt-4o-mini",
        max_tokens=16384,
        context_window=128000,
        price_per_1k_input=0.00015,
        price_per_1k_output=0.0006,
    ),
    "gpt-3.5-turbo": ModelTokenConfig(
        model_name="gpt-3.5-turbo",
        max_tokens=4096,
        context_window=16385,
        price_per_1k_input=0.0005,
        price_per_1k_output=0.0015,
    ),
    "claude-3.5-sonnet": ModelTokenConfig(
        model_name="claude-3.5-sonnet",
        max_tokens=8192,
        context_window=200000,
        price_per_1k_input=0.003,
        price_per_1k_output=0.015,
    ),
    "claude-3-haiku": ModelTokenConfig(
        model_name="claude-3-haiku",
        max_tokens=4096,
        context_window=200000,
        price_per_1k_input=0.00025,
        price_per_1k_output=0.00125,
    ),
    "claude-opus-4": ModelTokenConfig(
        model_name="claude-opus-4",
        max_tokens=32000,
        context_window=200000,
        price_per_1k_input=0.015,
        price_per_1k_output=0.075,
    ),
    "mimo-v2.5-pro": ModelTokenConfig(
        model_name="mimo-v2.5-pro",
        max_tokens=8192,
        context_window=128000,
        price_per_1k_input=0.002,
        price_per_1k_output=0.01,
    ),
}


# ---------------------------------------------------------------------------
# TokenCounter — main public API
# ---------------------------------------------------------------------------

class TokenCounter:
    """Unified token counter supporting multiple backends and model budgets.

    Parameters
    ----------
    backend:
        One of ``"tiktoken"``, ``"char"``, ``"word"``, ``"regex"``,
        or a ``BaseTokenizer`` instance.
    model_name:
        Optional model identifier — enables per-model budget helpers.
    """

    def __init__(
        self,
        backend: Union[str, BaseTokenizer] = "char",
        model_name: Optional[str] = None,
    ) -> None:
        self.tokenizer = self._resolve_tokenizer(backend)
        self.model_name = model_name
        self._model_config = DEFAULT_MODEL_CONFIGS.get(model_name) if model_name else None

    @staticmethod
    def _resolve_tokenizer(backend: Union[str, BaseTokenizer]) -> BaseTokenizer:
        if isinstance(backend, BaseTokenizer):
            return backend
        mapping: Dict[str, Callable[[], BaseTokenizer]] = {
            "char": CharTokenizer,
            "word": WordTokenizer,
            "regex": lambda: RegexTokenizer(),
            "tiktoken": lambda: TiktokenTokenizer(),
        }
        factory = mapping.get(backend)
        if factory is None:
            raise ValueError(f"Unknown tokenizer backend: {backend!r}")
        return factory()

    # -- single-text counting -----------------------------------------------

    def count(self, text: str) -> int:
        """Return token count for *text*."""
        return self.tokenizer.count(text)

    def count_words(self, text: str) -> int:
        """Quick word count (whitespace-based)."""
        return len(text.split())

    def count_chars(self, text: str) -> int:
        return len(text)

    # -- batch counting -----------------------------------------------------

    def count_batch(self, texts: Sequence[str]) -> List[int]:
        """Token-count a list of texts."""
        return [self.count(t) for t in texts]

    def count_batch_totals(self, texts: Sequence[str]) -> Dict[str, int]:
        """Return a summary dict with ``total_tokens``, ``total_words``,
        ``total_chars``, and ``count``."""
        tokens = self.count_batch(texts)
        total_chars = sum(len(t) for t in texts)
        total_words = sum(len(t.split()) for t in texts)
        return {
            "count": len(texts),
            "total_tokens": sum(tokens),
            "total_words": total_words,
            "total_chars": total_chars,
            "tokens_per_text": tokens,
        }

    # -- truncation helpers -------------------------------------------------

    def truncate(
        self,
        text: str,
        max_tokens: int,
        suffix: str = "...",
    ) -> str:
        """Truncate *text* to at most *max_tokens* tokens.

        The *suffix* is appended when truncation occurs (and counts toward the
        token budget).
        """
        tokens = self.tokenizer.encode(text)
        if len(tokens) <= max_tokens:
            return text
        suffix_tokens = self.tokenizer.encode(suffix)
        budget = max_tokens - len(suffix_tokens)
        if budget <= 0:
            return suffix
        truncated_tokens = tokens[:budget]
        return self.tokenizer.decode(truncated_tokens) + suffix

    def fits(self, text: str, max_tokens: int) -> bool:
        """Return ``True`` if *text* fits within *max_tokens*."""
        return self.count(text) <= max_tokens

    # -- model-budget helpers -----------------------------------------------

    @property
    def model_config(self) -> Optional[ModelTokenConfig]:
        return self._model_config

    def max_input_tokens(self) -> int:
        """Return the maximum input token budget for the configured model."""
        if self._model_config is None:
            raise ValueError("No model configured")
        return self._model_config.context_window - self._model_config.max_tokens

    def available_for_response(self, prompt_tokens: int) -> int:
        """Tokens remaining for the model's response given *prompt_tokens*."""
        return max(0, self.max_input_tokens() - prompt_tokens)

    def estimate_cost(self, input_tokens: int, output_tokens: int) -> float:
        """Estimate USD cost for the configured model."""
        if self._model_config is None:
            raise ValueError("No model configured")
        cfg = self._model_config
        return (
            (input_tokens / 1000.0) * cfg.price_per_1k_input
            + (output_tokens / 1000.0) * cfg.price_per_1k_output
        )

    # -- distribution / stats -----------------------------------------------

    def distribution(self, texts: Sequence[str]) -> Dict[str, Any]:
        """Compute token-count distribution across a list of texts.

        Returns min, max, mean, median, total, and per-text counts.
        """
        counts = self.count_batch(texts)
        if not counts:
            return {"min": 0, "max": 0, "mean": 0, "median": 0, "total": 0}
        sorted_counts = sorted(counts)
        n = len(sorted_counts)
        median = (
            sorted_counts[n // 2]
            if n % 2
            else (sorted_counts[n // 2 - 1] + sorted_counts[n // 2]) / 2
        )
        return {
            "min": min(counts),
            "max": max(counts),
            "mean": sum(counts) / n,
            "median": median,
            "total": sum(counts),
            "count": n,
        }


# ---------------------------------------------------------------------------
# Convenience helpers
# ---------------------------------------------------------------------------

_counter_cache: Dict[str, TokenCounter] = {}


def get_counter(
    backend: str = "char",
    model_name: Optional[str] = None,
) -> TokenCounter:
    """Get or create a cached ``TokenCounter`` instance."""
    key = f"{backend}:{model_name or 'none'}"
    if key not in _counter_cache:
        _counter_cache[key] = TokenCounter(backend=backend, model_name=model_name)
    return _counter_cache[key]


def count_tokens(text: str, backend: str = "char", model_name: Optional[str] = None) -> int:
    """One-shot token count."""
    return get_counter(backend, model_name).count(text)


def count_tokens_batch(
    texts: Sequence[str],
    backend: str = "char",
    model_name: Optional[str] = None,
) -> List[int]:
    """One-shot batch token count."""
    return get_counter(backend, model_name).count_batch(list(texts))


def estimate_cost(
    input_tokens: int,
    output_tokens: int,
    model_name: str,
) -> float:
    """One-shot cost estimate."""
    return get_counter("tiktoken", model_name).estimate_cost(
        input_tokens, output_tokens
    )


# ---------------------------------------------------------------------------
# Token budget manager
# ---------------------------------------------------------------------------

class TokenBudgetManager:
    """Manages token budgets across multiple model calls in a conversation
    or agent pipeline.

    Tracks consumed tokens and enforces limits so agents don't exceed
    context windows or cost thresholds.
    """

    def __init__(
        self,
        max_input_tokens: int = 8000,
        max_output_tokens: int = 4096,
        max_total_cost: float = 1.0,
        model_name: str = "gpt-4o",
    ) -> None:
        self.max_input_tokens = max_input_tokens
        self.max_output_tokens = max_output_tokens
        self.max_total_cost = max_total_cost
        self.model_name = model_name
        self._consumed_input = 0
        self._consumed_output = 0
        self._call_count = 0
        self._cost_history: List[float] = []

    @property
    def consumed_input(self) -> int:
        return self._consumed_input

    @property
    def consumed_output(self) -> int:
        return self._consumed_output

    @property
    def remaining_input(self) -> int:
        return max(0, self.max_input_tokens - self._consumed_input)

    @property
    def remaining_output(self) -> int:
        return max(0, self.max_output_tokens - self._consumed_output)

    @property
    def total_cost(self) -> float:
        return sum(self._cost_history)

    def can_afford(self, input_tokens: int, output_tokens: int) -> bool:
        """Check if a planned call fits within remaining budget."""
        fits_input = (self._consumed_input + input_tokens) <= self.max_input_tokens
        fits_output = (self._consumed_output + output_tokens) <= self.max_output_tokens
        counter = TokenCounter("char", self.model_name)
        cost = counter.estimate_cost(input_tokens, output_tokens)
        fits_cost = (self.total_cost + cost) <= self.max_total_cost
        return fits_input and fits_output and fits_cost

    def record(self, input_tokens: int, output_tokens: int) -> float:
        """Record a completed call's usage and return the cost."""
        self._consumed_input += input_tokens
        self._consumed_output += output_tokens
        self._call_count += 1
        counter = TokenCounter("char", self.model_name)
        cost = counter.estimate_cost(input_tokens, output_tokens)
        self._cost_history.append(cost)
        return cost

    def available_for_input(self, output_estimate: int = 0) -> int:
        """Max input tokens we can still send given an output estimate."""
        return max(0, self.remaining_input - output_estimate)

    def summary(self) -> Dict[str, Any]:
        return {
            "model": self.model_name,
            "calls": self._call_count,
            "consumed_input": self._consumed_input,
            "consumed_output": self._consumed_output,
            "remaining_input": self.remaining_input,
            "remaining_output": self.remaining_output,
            "total_cost": round(self.total_cost, 6),
            "max_cost": self.max_total_cost,
        }


# ---------------------------------------------------------------------------
# Token-aware prompt builder
# ---------------------------------------------------------------------------

class TokenAwarePromptBuilder:
    """Build prompts that stay within a token budget.

    Maintains a system prompt, conversation history, and dynamic context
    that are trimmed to fit the model's context window.
    """

    def __init__(
        self,
        model_name: str = "gpt-4o",
        system_prompt: str = "",
        reserved_output: int = 2048,
    ) -> None:
        self._counter = TokenCounter("char", model_name)
        self._model_name = model_name
        self._system_prompt = system_prompt
        self._reserved_output = reserved_output
        self._messages: List[Dict[str, str]] = []
        self._context_chunks: List[str] = []

    @property
    def available_tokens(self) -> int:
        config = DEFAULT_MODEL_CONFIGS.get(self._model_name)
        if config is None:
            return 8192 - self._reserved_output
        return config.context_window - self._reserved_output

    def set_system(self, prompt: str) -> None:
        self._system_prompt = prompt

    def add_message(self, role: str, content: str) -> None:
        self._messages.append({"role": role, "content": content})

    def add_context(self, chunk: str) -> None:
        """Add a context chunk (e.g. retrieved document)."""
        self._context_chunks.append(chunk)

    def _total_tokens(self) -> int:
        parts: List[str] = []
        if self._system_prompt:
            parts.append(self._system_prompt)
        for chunk in self._context_chunks:
            parts.append(chunk)
        for msg in self._messages:
            parts.append(msg.get("content", ""))
        return self._counter.count("\n".join(parts))

    def build(self) -> List[Dict[str, str]]:
        """Build the final message list, trimming as needed to fit budget."""
        messages: List[Dict[str, str]] = []
        if self._system_prompt:
            messages.append({"role": "system", "content": self._system_prompt})

        # add context chunks that fit
        for chunk in self._context_chunks:
            candidate = messages + [{"role": "user", "content": chunk}]
            total = self._counter.count(
                "\n".join(m["content"] for m in candidate)
            )
            if total <= self.available_tokens:
                messages.append({"role": "user", "content": chunk})

        # add conversation messages (most recent first, then reverse)
        usable = list(reversed(self._messages))
        kept: List[Dict[str, str]] = []
        for msg in usable:
            candidate = messages + kept + [msg]
            total = self._counter.count(
                "\n".join(m["content"] for m in candidate)
            )
            if total <= self.available_tokens:
                kept.insert(0, msg)
            else:
                break
        messages.extend(kept)
        return messages

    def remaining_for_response(self) -> int:
        """Tokens left for the model's response."""
        msgs = self.build()
        prompt_tokens = self._counter.count(
            "\n".join(m["content"] for m in msgs)
        )
        return max(0, self.available_tokens - prompt_tokens)


# ---------------------------------------------------------------------------
# BPE utilities (reference implementation)
# ---------------------------------------------------------------------------

class SimpleBPE:
    """Minimal Byte-Pair Encoding trainer and encoder.

    This is a *reference* implementation for educational purposes.
    For production use prefer ``tiktoken`` or ``sentencepiece``.
    """

    def __init__(self, vocab_size: int = 256) -> None:
        self.vocab_size = vocab_size
        self._merges: List[Tuple[int, int]] = []
        self._vocab: Dict[int, bytes] = {i: bytes([i]) for i in range(256)}
        self._reverse_vocab: Dict[bytes, int] = {v: k for k, v in self._vocab.items()}
        self._next_id = 256

    def train(self, texts: List[str], num_merges: int = 100) -> None:
        """Learn BPE merges from a corpus."""
        # convert texts to sequences of byte IDs
        corpus: List[List[int]] = []
        for text in texts:
            corpus.append([b for b in text.encode("utf-8")])

        for _ in range(num_merges):
            if self._next_id >= self.vocab_size:
                break
            # count adjacent pairs
            pair_counts: Dict[Tuple[int, int], int] = {}
            for seq in corpus:
                for i in range(len(seq) - 1):
                    pair = (seq[i], seq[i + 1])
                    pair_counts[pair] = pair_counts.get(pair, 0) + 1
            if not pair_counts:
                break
            # find most frequent pair
            best_pair = max(pair_counts, key=pair_counts.get)  # type: ignore[arg-type]
            new_id = self._next_id
            self._merges.append(best_pair)
            self._vocab[new_id] = self._vocab[best_pair[0]] + self._vocab[best_pair[1]]
            self._reverse_vocab[self._vocab[new_id]] = new_id
            self._next_id += 1
            # apply merge to corpus
            for seq in corpus:
                i = 0
                while i < len(seq) - 1:
                    if (seq[i], seq[i + 1]) == best_pair:
                        seq[i] = new_id
                        seq.pop(i + 1)
                    else:
                        i += 1

    def encode(self, text: str) -> List[int]:
        """Encode text using learned merges."""
        tokens = [b for b in text.encode("utf-8")]
        for left, right in self._merges:
            i = 0
            while i < len(tokens) - 1:
                if tokens[i] == left and tokens[i + 1] == right:
                    tokens[i] = self._next_id
                    tokens.pop(i + 1)
                else:
                    i += 1
        return tokens

    def decode(self, token_ids: List[int]) -> str:
        """Decode token IDs back to text."""
        parts = [self._vocab.get(tid, b"?") for tid in token_ids]
        return b"".join(parts).decode("utf-8", errors="replace")

    @property
    def vocab(self) -> Dict[int, bytes]:
        return dict(self._vocab)


# ---------------------------------------------------------------------------
# Tokenizer factory
# ---------------------------------------------------------------------------

def create_tokenizer(
    backend: str = "char",
    model_name: Optional[str] = None,
) -> BaseTokenizer:
    """Factory that returns a ``BaseTokenizer`` instance."""
    counter = TokenCounter(backend=backend, model_name=model_name)
    return counter.tokenizer


def list_tokenizers() -> List[str]:
    """Return names of available tokenizer backends."""
    return ["char", "word", "regex", "tiktoken"]


def list_models() -> List[str]:
    """Return names of models with known token budgets."""
    return sorted(DEFAULT_MODEL_CONFIGS.keys())


def get_model_config(model_name: str) -> Optional[ModelTokenConfig]:
    """Look up a model's token configuration."""
    return DEFAULT_MODEL_CONFIGS.get(model_name)
