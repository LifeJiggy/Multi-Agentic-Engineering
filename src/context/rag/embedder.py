"""
Embedding Generation for RAG Pipeline.

Supports multiple backends (OpenAI, local sentence-transformers, cache-based)
with batch embedding, dimension handling, and persistent caching.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import struct
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)


class EmbeddingBackend(Enum):
    """Supported embedding backends."""
    OPENAI = auto()
    LOCAL = auto()
    CACHE_ONLY = auto()
    MOCK = auto()


@dataclass
class EmbeddingConfig:
    """Configuration for embedding generation."""
    backend: str = "local"
    model: str = "all-MiniLM-L6-v2"
    dimensions: int = 384
    batch_size: int = 32
    max_retries: int = 3
    timeout_seconds: float = 30.0
    normalize: bool = True
    cache_dir: str = ""
    api_key: str = ""
    api_base: str = ""
    device: str = "cpu"
    cache_max_size: int = 10000
    cache_ttl_seconds: int = 86400
    enable_cache: bool = True

    def resolve_backend(self) -> EmbeddingBackend:
        mapping = {
            "openai": EmbeddingBackend.OPENAI,
            "local": EmbeddingBackend.LOCAL,
            "cache": EmbeddingBackend.CACHE_ONLY,
            "mock": EmbeddingBackend.MOCK,
        }
        return mapping.get(self.backend.lower(), EmbeddingBackend.LOCAL)


@dataclass
class EmbeddingResult:
    """Result of an embedding operation."""
    embeddings: List[List[float]]
    texts: List[str]
    model: str
    dimensions: int
    duration_ms: float = 0.0
    cache_hits: int = 0
    cache_misses: int = 0
    backend: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


class EmbeddingCache:
    """In-memory and optional disk-based embedding cache."""

    def __init__(
        self,
        max_size: int = 10000,
        ttl_seconds: int = 86400,
        cache_dir: str = "",
    ) -> None:
        self._max_size = max_size
        self._ttl = ttl_seconds
        self._cache_dir = Path(cache_dir) if cache_dir else None
        self._memory_cache: OrderedDict[str, Tuple[List[float], float]] = OrderedDict()
        self._lock = threading.Lock()
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        if self._cache_dir:
            self._cache_dir.mkdir(parents=True, exist_ok=True)

    @property
    def stats(self) -> Dict[str, int]:
        return {
            "hits": self._hits,
            "misses": self._misses,
            "size": len(self._memory_cache),
            "evictions": self._evictions,
        }

    def _key(self, text: str, model: str) -> str:
        raw = f"{model}:{text}"
        return hashlib.sha256(raw.encode()).hexdigest()

    def _is_expired(self, timestamp: float) -> bool:
        return (time.time() - timestamp) > self._ttl

    def get(self, text: str, model: str = "") -> List[float] | None:
        key = self._key(text, model)
        with self._lock:
            if key in self._memory_cache:
                embedding, ts = self._memory_cache[key]
                if not self._is_expired(ts):
                    self._memory_cache.move_to_end(key)
                    self._hits += 1
                    return embedding
                else:
                    del self._memory_cache[key]
            if self._cache_dir:
                cached = self._load_from_disk(key)
                if cached is not None:
                    self._memory_cache[key] = (cached, time.time())
                    self._hits += 1
                    return cached
            self._misses += 1
            return None

    def put(self, text: str, embedding: List[float], model: str = "") -> None:
        key = self._key(text, model)
        with self._lock:
            if len(self._memory_cache) >= self._max_size:
                self._evict()
            self._memory_cache[key] = (embedding, time.time())
            self._memory_cache.move_to_end(key)
        if self._cache_dir:
            self._save_to_disk(key, embedding)

    def get_batch(self, texts: List[str], model: str = "") -> Tuple[List[List[float] | None], List[int]]:
        hits: List[List[float] | None] = []
        miss_indices: List[int] = []
        for i, text in enumerate(texts):
            result = self.get(text, model)
            hits.append(result)
            if result is None:
                miss_indices.append(i)
        return hits, miss_indices

    def put_batch(self, texts: List[str], embeddings: List[List[float]], model: str = "") -> None:
        for text, embedding in zip(texts, embeddings):
            self.put(text, embedding, model)

    def clear(self) -> None:
        with self._lock:
            self._memory_cache.clear()

    def _evict(self) -> None:
        if self._memory_cache:
            self._memory_cache.popitem(last=False)
            self._evictions += 1

    def _save_to_disk(self, key: str, embedding: List[float]) -> None:
        if not self._cache_dir:
            return
        path = self._cache_dir / f"{key}.bin"
        try:
            with open(path, "wb") as f:
                f.write(struct.pack(f"{len(embedding)}f", *embedding))
        except Exception:
            logger.debug("Failed to save embedding to disk: %s", path)

    def _load_from_disk(self, key: str) -> List[float] | None:
        if not self._cache_dir:
            return None
        path = self._cache_dir / f"{key}.bin"
        if not path.exists():
            return None
        try:
            with open(path, "rb") as f:
                data = f.read()
            count = len(data) // 4
            embedding = list(struct.unpack(f"{count}f", data))
            return embedding
        except Exception:
            return None

    def prune_expired(self) -> int:
        with self._lock:
            expired_keys = [
                key for key, (_, ts) in self._memory_cache.items()
                if self._is_expired(ts)
            ]
            for key in expired_keys:
                del self._memory_cache[key]
            return len(expired_keys)


class OpenAIEmbeddingBackend:
    """Embedding backend using OpenAI API."""

    def __init__(self, config: EmbeddingConfig) -> None:
        self._config = config
        self._api_key = config.api_key or os.environ.get("OPENAI_API_KEY", "")
        self._api_base = config.api_base or "https://api.openai.com/v1"
        self._model = config.model or "text-embedding-3-small"

    def embed(self, texts: List[str]) -> List[List[float]]:
        if not self._api_key:
            logger.warning("No OpenAI API key, falling back to mock embeddings")
            return self._mock_embed(texts)

        try:
            import httpx  # type: ignore
        except ImportError:
            logger.warning("httpx not installed, falling back to mock embeddings")
            return self._mock_embed(texts)

        all_embeddings: List[List[float]] = []
        batch_size = self._config.batch_size

        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            for attempt in range(self._config.max_retries):
                try:
                    response = httpx.post(
                        f"{self._api_base}/embeddings",
                        json={
                            "model": self._model,
                            "input": batch,
                        },
                        headers={
                            "Authorization": f"Bearer {self._api_key}",
                            "Content-Type": "application/json",
                        },
                        timeout=self._config.timeout_seconds,
                    )
                    response.raise_for_status()
                    data = response.json()
                    batch_embeddings = [item["embedding"] for item in data["data"]]
                    all_embeddings.extend(batch_embeddings)
                    break
                except Exception as e:
                    if attempt == self._config.max_retries - 1:
                        logger.error("OpenAI embedding failed after %d retries: %s", self._config.max_retries, e)
                        all_embeddings.extend(self._mock_embed(batch))
                    else:
                        time.sleep(2 ** attempt)

        return all_embeddings

    def _mock_embed(self, texts: List[str]) -> List[List[float]]:
        embeddings: List[List[float]] = []
        for text in texts:
            h = hashlib.md5(text.encode()).digest()
            raw = [b / 255.0 for b in h]
            while len(raw) < self._config.dimensions:
                raw.extend(raw[:self._config.dimensions - len(raw)])
            embedding = raw[:self._config.dimensions]
            norm = math.sqrt(sum(x * x for x in embedding))
            if norm > 0:
                embedding = [x / norm for x in embedding]
            embeddings.append(embedding)
        return embeddings


class LocalEmbeddingBackend:
    """Embedding backend using local sentence-transformers."""

    def __init__(self, config: EmbeddingConfig) -> None:
        self._config = config
        self._model = None
        self._model_name = config.model

    def _ensure_model(self) -> None:
        if self._model is not None:
            return
        try:
            from sentence_transformers import SentenceTransformer  # type: ignore
            self._model = SentenceTransformer(
                self._model_name, device=self._config.device
            )
            logger.info("Loaded local model: %s", self._model_name)
        except ImportError:
            logger.warning(
                "sentence-transformers not installed; using mock embeddings"
            )
            self._model = "mock"
        except Exception as e:
            logger.warning("Failed to load model %s: %s", self._model_name, e)
            self._model = "mock"

    def embed(self, texts: List[str]) -> List[List[float]]:
        self._ensure_model()
        if self._model == "mock":
            return self._mock_embed(texts)

        all_embeddings: List[List[float]] = []
        batch_size = self._config.batch_size

        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            try:
                embeddings = self._model.encode(
                    batch,
                    show_progress_bar=False,
                    normalize_embeddings=self._config.normalize,
                    batch_size=batch_size,
                )
                all_embeddings.extend(embeddings.tolist())
            except Exception as e:
                logger.error("Local embedding failed: %s", e)
                all_embeddings.extend(self._mock_embed(batch))

        return all_embeddings

    def _mock_embed(self, texts: List[str]) -> List[List[float]]:
        embeddings: List[List[float]] = []
        for text in texts:
            h = hashlib.md5(text.encode()).digest()
            raw = [b / 255.0 for b in h]
            while len(raw) < self._config.dimensions:
                raw.extend(raw[:self._config.dimensions - len(raw)])
            embedding = raw[:self._config.dimensions]
            norm = math.sqrt(sum(x * x for x in embedding))
            if norm > 0:
                embedding = [x / norm for x in embedding]
            embeddings.append(embedding)
        return embeddings


class EmbeddingGenerator:
    """
    Multi-backend embedding generator with caching and batch support.

    Generates vector embeddings for text using configurable backends
    (OpenAI, local models, cache-only) with persistent caching.
    """

    def __init__(self, config: EmbeddingConfig | None = None) -> None:
        self._config = config or EmbeddingConfig()
        self._cache: EmbeddingCache | None = None
        self._backend: OpenAIEmbeddingBackend | LocalEmbeddingBackend | None = None
        self._total_generated = 0
        self._total_cache_hits = 0

        if self._config.enable_cache:
            self._cache = EmbeddingCache(
                max_size=self._config.cache_max_size,
                ttl_seconds=self._config.cache_ttl_seconds,
                cache_dir=self._config.cache_dir,
            )

        backend_type = self._config.resolve_backend()
        if backend_type == EmbeddingBackend.OPENAI:
            self._backend = OpenAIEmbeddingBackend(self._config)
        elif backend_type == EmbeddingBackend.LOCAL:
            self._backend = LocalEmbeddingBackend(self._config)
        elif backend_type == EmbeddingBackend.MOCK:
            self._backend = LocalEmbeddingBackend(
                EmbeddingConfig(backend="mock", dimensions=self._config.dimensions)
            )

        logger.info(
            "EmbeddingGenerator initialized: backend=%s, model=%s, dims=%d",
            self._config.backend,
            self._config.model,
            self._config.dimensions,
        )

    @property
    def config(self) -> EmbeddingConfig:
        return self._config

    @property
    def dimensions(self) -> int:
        return self._config.dimensions

    @property
    def stats(self) -> Dict[str, Any]:
        cache_stats = self._cache.stats if self._cache else {}
        return {
            "total_generated": self._total_generated,
            "total_cache_hits": self._total_cache_hits,
            "cache": cache_stats,
        }

    def generate(self, text: str) -> List[float]:
        result = self.generate_batch([text])
        return result.embeddings[0] if result.embeddings else []

    def generate_batch(self, texts: List[str]) -> EmbeddingResult:
        start = time.time()
        if not texts:
            return EmbeddingResult(
                embeddings=[],
                texts=[],
                model=self._config.model,
                dimensions=self._config.dimensions,
                backend=self._config.backend,
            )

        embeddings: List[List[float]] = [None] * len(texts)  # type: ignore
        cache_hits = 0
        cache_misses = 0

        if self._cache:
            cached, miss_indices = self._cache.get_batch(texts, self._config.model)
            for i, cached_emb in enumerate(cached):
                if cached_emb is not None:
                    embeddings[i] = cached_emb
                    cache_hits += 1
            texts_to_embed = [texts[i] for i in miss_indices]
            miss_indices_actual = miss_indices
            cache_misses = len(miss_indices)
        else:
            texts_to_embed = texts
            miss_indices_actual = list(range(len(texts)))

        if texts_to_embed and self._backend is not None:
            new_embeddings = self._backend.embed(texts_to_embed)
            for idx, emb in zip(miss_indices_actual, new_embeddings):
                embeddings[idx] = emb
            if self._cache:
                self._cache.put_batch(texts_to_embed, new_embeddings, self._config.model)

        embeddings = [e if e is not None else [0.0] * self._config.dimensions for e in embeddings]

        if self._config.normalize:
            embeddings = [self._normalize(e) for e in embeddings]

        self._total_generated += len(texts_to_embed)
        self._total_cache_hits += cache_hits
        elapsed = (time.time() - start) * 1000

        return EmbeddingResult(
            embeddings=embeddings,
            texts=texts,
            model=self._config.model,
            dimensions=self._config.dimensions,
            duration_ms=elapsed,
            cache_hits=cache_hits,
            cache_misses=cache_misses,
            backend=self._config.backend,
        )

    def similarity(self, a: List[float], b: List[float]) -> float:
        if not a or not b or len(a) != len(b):
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(x * x for x in b))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)

    def batch_similarity(
        self, query: List[float], candidates: List[List[float]]
    ) -> List[float]:
        return [self.similarity(query, c) for c in candidates]

    def _normalize(self, embedding: List[float]) -> List[float]:
        norm = math.sqrt(sum(x * x for x in embedding))
        if norm == 0:
            return embedding
        return [x / norm for x in embedding]

    def reduce_dimensions(
        self, embeddings: List[List[float]], target_dim: int
    ) -> List[List[float]]:
        if not embeddings or not embeddings[0]:
            return embeddings
        current_dim = len(embeddings[0])
        if target_dim >= current_dim:
            return embeddings
        reduced: List[List[float]] = []
        step = max(1, current_dim // target_dim)
        for emb in embeddings:
            sampled = emb[::step][:target_dim]
            while len(sampled) < target_dim:
                sampled.append(0.0)
            reduced.append(sampled)
        return reduced

    def clear_cache(self) -> None:
        if self._cache:
            self._cache.clear()
