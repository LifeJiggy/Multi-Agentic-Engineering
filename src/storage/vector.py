"""Vector store backend.

Supports multiple vector database backends (Chroma, Qdrant, Pinecone)
for semantic search, similarity matching, and embedding-based retrieval.
Provides a unified interface across all vector store implementations.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .base import (
    BaseStorage,
    QueryFilter,
    QueryResult,
    StorageConfig,
    StorageConnectionError,
    StorageError,
    StorageRecord,
    StorageStatus,
    StorageType,
)

logger = logging.getLogger(__name__)


class VectorBackend(Enum):
    CHROMA = "chroma"
    QDRANT = "qdrant"
    PINECONE = "pinecone"
    IN_MEMORY = "in_memory"


@dataclass
class VectorRecord:
    id: str
    embedding: List[float]
    content: str
    metadata: Dict[str, Any] = field(default_factory=dict)
    score: Optional[float] = None
    created_at: datetime = field(default_factory=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "content": self.content,
            "metadata": self.metadata,
            "score": self.score,
            "created_at": self.created_at.isoformat(),
        }


@dataclass
class VectorSearchResult:
    records: List[VectorRecord]
    query_time_ms: float = 0.0
    total_found: int = 0


class InMemoryVectorStore:
    def __init__(self, dimensions: int = 1536) -> None:
        self._dimensions = dimensions
        self._vectors: Dict[str, List[float]] = {}
        self._metadata: Dict[str, Dict[str, Any]] = {}
        self._contents: Dict[str, str] = {}

    def upsert(self, id: str, embedding: List[float], content: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        self._vectors[id] = embedding
        self._contents[id] = content
        self._metadata[id] = metadata or {}

    def delete(self, id: str) -> bool:
        if id in self._vectors:
            del self._vectors[id]
            self._contents.pop(id, None)
            self._metadata.pop(id, None)
            return True
        return False

    def search(self, query_embedding: List[float], limit: int = 10, filter_metadata: Optional[Dict[str, Any]] = None) -> List[Tuple[str, float, Dict[str, Any]]]:
        scores: List[Tuple[str, float, Dict[str, Any]]] = []
        for id, vector in self._vectors.items():
            meta = self._metadata.get(id, {})
            if filter_metadata:
                match = all(meta.get(k) == v for k, v in filter_metadata.items())
                if not match:
                    continue
            sim = self._cosine_similarity(query_embedding, vector)
            scores.append((id, sim, meta))
        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:limit]

    def count(self) -> int:
        return len(self._vectors)

    def get(self, id: str) -> Optional[Tuple[List[float], str, Dict[str, Any]]]:
        if id not in self._vectors:
            return None
        return self._vectors[id], self._contents[id], self._metadata.get(id, {})

    @staticmethod
    def _cosine_similarity(a: List[float], b: List[float]) -> float:
        if len(a) != len(b) or not a:
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = sum(x * x for x in a) ** 0.5
        norm_b = sum(x * x for x in b) ** 0.5
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)


class VectorStorage(BaseStorage):
    def __init__(
        self,
        config: Optional[StorageConfig] = None,
        backend: VectorBackend = VectorBackend.IN_MEMORY,
        embedding_fn: Optional[Callable[[str], List[float]]] = None,
        dimensions: int = 1536,
        collection: str = "default",
    ):
        if config is None:
            config = StorageConfig(
                storage_type=StorageType.VECTOR,
                backend=backend.value,
            )
        super().__init__(config)
        self._backend = backend
        self._embedding_fn = embedding_fn
        self._dimensions = dimensions
        self._collection = collection
        self._store: Optional[Any] = None
        self._client: Optional[Any] = None

    async def connect(self) -> None:
        try:
            if self._backend == VectorBackend.IN_MEMORY:
                self._store = InMemoryVectorStore(self._dimensions)
            elif self._backend == VectorBackend.CHROMA:
                await self._connect_chroma()
            elif self._backend == VectorBackend.QDRANT:
                await self._connect_qdrant()
            elif self._backend == VectorBackend.PINECONE:
                await self._connect_pinecone()
            self._connected = True
            logger.info("Vector storage connected: %s", self._backend.value)
        except Exception as e:
            self._track_error(e)
            raise StorageConnectionError(f"Vector storage connection failed: {e}", backend=self._backend.value, cause=e)

    async def _connect_chroma(self) -> None:
        try:
            import chromadb
            self._client = chromadb.PersistentClient(
                path=self._config.options.get("path", "./data/chroma")
            )
            self._store = self._client.get_or_create_collection(
                name=self._collection,
                metadata={"hnsw:space": "cosine"},
            )
        except ImportError:
            raise StorageError("chromadb is required: pip install chromadb", backend="chroma")

    async def _connect_qdrant(self) -> None:
        try:
            from qdrant_client import QdrantClient
            from qdrant_client.models import Distance, VectorParams
            self._client = QdrantClient(
                host=self._config.host,
                port=self._config.port,
            )
            collections = [c.name for c in self._client.get_collections().collections]
            if self._collection not in collections:
                self._client.create_collection(
                    collection_name=self._collection,
                    vectors_config=VectorParams(size=self._dimensions, distance=Distance.COSINE),
                )
            self._store = self._collection
        except ImportError:
            raise StorageError("qdrant_client is required: pip install qdrant-client", backend="qdrant")

    async def _connect_pinecone(self) -> None:
        try:
            import pinecone
            api_key = self._config.options.get("api_key", "")
            pinecone.init(api_key=api_key)
            if self._collection not in pinecone.list_indexes():
                pinecone.create_index(
                    name=self._collection,
                    dimension=self._dimensions,
                    metric="cosine",
                )
            self._store = pinecone.Index(self._collection)
        except ImportError:
            raise StorageError("pinecone is required: pip install pinecone-client", backend="pinecone")

    async def disconnect(self) -> None:
        self._client = None
        self._store = None
        self._connected = False
        logger.info("Vector storage disconnected")

    async def health_check(self) -> StorageStatus:
        if not self._connected:
            return StorageStatus.UNHEALTHY
        try:
            if self._backend == VectorBackend.IN_MEMORY:
                return StorageStatus.HEALTHY
            return StorageStatus.HEALTHY
        except Exception:
            return StorageStatus.DEGRADED

    async def upsert(
        self,
        id: str,
        content: str,
        embedding: Optional[List[float]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> VectorRecord:
        if embedding is None and self._embedding_fn is None:
            raise StorageError("Either embedding or embedding_fn is required", backend=self._backend.value)
        if embedding is None:
            embedding = self._embedding_fn(content)
        meta = metadata or {}
        meta["content"] = content
        meta["created_at"] = datetime.utcnow().isoformat()
        try:
            if self._backend == VectorBackend.IN_MEMORY:
                self._store.upsert(id, embedding, content, meta)
            elif self._backend == VectorBackend.CHROMA:
                self._store.upsert(ids=[id], embeddings=[embedding], metadatas=[meta], documents=[content])
            elif self._backend == VectorBackend.QDRANT:
                from qdrant_client.models import PointStruct
                self._client.upsert(
                    collection_name=self._store,
                    points=[PointStruct(id=id, vector=embedding, payload=meta)],
                )
            elif self._backend == VectorBackend.PINECONE:
                self._store.upsert(vectors=[(id, embedding, meta)])
            record = VectorRecord(id=id, embedding=embedding, content=content, metadata=meta)
            self._notify_write(id, content)
            return record
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"Vector upsert failed: {e}", backend=self._backend.value, cause=e)

    async def search(
        self,
        query: str,
        limit: int = 10,
        filter_metadata: Optional[Dict[str, Any]] = None,
        min_score: float = 0.0,
    ) -> VectorSearchResult:
        start = time.time()
        if self._embedding_fn is None:
            raise StorageError("embedding_fn is required for search", backend=self._backend.value)
        query_embedding = self._embedding_fn(query)
        try:
            results: List[VectorRecord] = []
            if self._backend == VectorBackend.IN_MEMORY:
                raw = self._store.search(query_embedding, limit, filter_metadata)
                for id, score, meta in raw:
                    if score >= min_score:
                        content = meta.pop("content", "")
                        results.append(VectorRecord(id=id, embedding=[], content=content, metadata=meta, score=score))
            elif self._backend == VectorBackend.CHROMA:
                where = filter_metadata if filter_metadata else None
                res = self._store.query(query_embeddings=[query_embedding], n_results=limit, where=where)
                if res["ids"]:
                    for i, id in enumerate(res["ids"][0]):
                        score = 1.0 - res["distances"][0][i] if res.get("distances") else 0.0
                        if score >= min_score:
                            meta = res["metadatas"][0][i] if res.get("metadatas") else {}
                            content = meta.pop("content", "")
                            results.append(VectorRecord(id=id, embedding=[], content=content, metadata=meta, score=score))
            elif self._backend == VectorBackend.QDRANT:
                from qdrant_client.models import Filter, FieldCondition, MatchValue
                must = []
                if filter_metadata:
                    for k, v in filter_metadata.items():
                        must.append(FieldCondition(key=k, match=MatchValue(value=v)))
                query_filter = Filter(must=must) if must else None
                res = self._client.search(
                    collection_name=self._store,
                    query_vector=query_embedding,
                    limit=limit,
                    query_filter=query_filter,
                )
                for hit in res:
                    if hit.score >= min_score:
                        meta = hit.payload or {}
                        content = meta.pop("content", "")
                        results.append(VectorRecord(id=hit.id, embedding=[], content=content, metadata=meta, score=hit.score))
            elif self._backend == VectorBackend.PINECONE:
                res = self._store.query(vector=query_embedding, top_k=limit, include_metadata=True)
                for match in res.matches:
                    if match.score >= min_score:
                        meta = match.metadata or {}
                        content = meta.pop("content", "")
                        results.append(VectorRecord(id=match.id, embedding=[], content=content, metadata=meta, score=match.score))
            elapsed = (time.time() - start) * 1000
            return VectorSearchResult(records=results, query_time_ms=elapsed, total_found=len(results))
        except Exception as e:
            self._track_error(e)
            raise StorageError(f"Vector search failed: {e}", backend=self._backend.value, cause=e)

    async def delete(self, key: str) -> bool:
        try:
            if self._backend == VectorBackend.IN_MEMORY:
                return self._store.delete(key)
            elif self._backend == VectorBackend.CHROMA:
                self._store.delete(ids=[key])
                return True
            elif self._backend == VectorBackend.QDRANT:
                self._client.delete(collection_name=self._store, points_selector=[key])
                return True
            elif self._backend == VectorBackend.PINECONE:
                self._store.delete(ids=[key])
                return True
            return False
        except Exception as e:
            self._track_error(e)
            return False

    async def get(self, key: str) -> Optional[StorageRecord]:
        try:
            if self._backend == VectorBackend.IN_MEMORY:
                result = self._store.get(key)
                if result is None:
                    return None
                embedding, content, meta = result
                return StorageRecord(key=key, value={"content": content, "metadata": meta}, version=1)
            return None
        except Exception as e:
            self._track_error(e)
            return None

    async def put(self, key: str, value: Any, ttl_seconds: Optional[float] = None, metadata: Optional[Dict[str, Any]] = None) -> StorageRecord:
        content = value if isinstance(value, str) else json.dumps(value, default=str)
        record = await self.upsert(key, content, metadata=metadata)
        return StorageRecord(key=key, value=record.to_dict(), version=1)

    async def exists(self, key: str) -> bool:
        if self._backend == VectorBackend.IN_MEMORY:
            return self._store.get(key) is not None
        return False

    async def list_keys(self, prefix: str = "", limit: int = 100, cursor: Optional[str] = None) -> QueryResult:
        return QueryResult(records=[], total_count=0)

    async def _execute_query(self, filters: Optional[List[QueryFilter]], limit: int, offset: int, order_by: Optional[str], order_desc: bool) -> QueryResult:
        return QueryResult(records=[], total_count=0)

    async def count(self) -> int:
        if self._backend == VectorBackend.IN_MEMORY:
            return self._store.count()
        return 0

    def __repr__(self) -> str:
        return f"VectorStorage(backend={self._backend.value!r}, collection={self._collection!r})"
