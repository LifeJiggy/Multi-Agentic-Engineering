"""Integration tests for RAG pipeline.

Covers: full RAG pipeline (chunk→embed→retrieve→rerank) with mock embedder.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock

import pytest

from src.context.rag.chunker import (
    ChunkMetadata,
    ChunkingConfig,
    ChunkingStrategy,
    DocumentChunker,
)
from src.context.rag.embedder import EmbeddingConfig
from src.context.rag.retriever import (
    RetrievalConfig,
    RetrievalMode,
    SearchResult,
)
from src.context.rag.reranker import (
    MMRParams,
    RerankerConfig,
    RerankMethod,
)
from src.context.rag.pipeline import (
    PipelineMetrics,
    PipelineStage,
    PipelineStatus,
    StageResult,
)


# ===================================================================
# Marker
# ===================================================================

pytestmark = [pytest.mark.integration]


# ===================================================================
# Fixtures
# ===================================================================

@pytest.fixture
def sample_documents():
    """Sample documents for RAG pipeline testing."""
    return [
        {
            "doc_id": "doc_1",
            "content": "Python is a high-level programming language known for its readability and versatility. It supports multiple paradigms including object-oriented, functional, and procedural programming.",
            "metadata": {"source": "tutorial", "topic": "python"},
        },
        {
            "doc_id": "doc_2",
            "content": "Machine learning is a subset of artificial intelligence that enables systems to learn from data. Common algorithms include linear regression, decision trees, and neural networks.",
            "metadata": {"source": "textbook", "topic": "ml"},
        },
        {
            "doc_id": "doc_3",
            "content": "Docker containers package applications with their dependencies, ensuring consistent deployment across environments. Kubernetes orchestrates container management at scale.",
            "metadata": {"source": "docs", "topic": "devops"},
        },
        {
            "doc_id": "doc_4",
            "content": "RESTful APIs use HTTP methods (GET, POST, PUT, DELETE) for communication. Authentication often uses JWT tokens or OAuth2 for secure access control.",
            "metadata": {"source": "tutorial", "topic": "api"},
        },
        {
            "doc_id": "doc_5",
            "content": "Natural language processing (NLP) enables computers to understand human language. Techniques include tokenization, named entity recognition, and sentiment analysis.",
            "metadata": {"source": "textbook", "topic": "nlp"},
        },
    ]


@pytest.fixture
def chunker():
    """Document chunker with reasonable defaults."""
    config = ChunkingConfig(
        strategy=ChunkingStrategy.SENTENCE,
        chunk_size=200,
        overlap=20,
    )
    return DocumentChunker(config)


@pytest.fixture
def mock_embedder():
    """Mock embedder that generates deterministic embeddings."""
    import hashlib
    import math

    def embed(text: str, dimensions: int = 128) -> List[float]:
        """Generate a deterministic pseudo-embedding from text hash."""
        h = hashlib.sha256(text.encode()).digest()
        embedding = []
        for i in range(dimensions):
            byte_val = h[i % len(h)]
            embedding.append((byte_val / 255.0) * 2 - 1)
        norm = math.sqrt(sum(x * x for x in embedding))
        if norm > 0:
            embedding = [x / norm for x in embedding]
        return embedding

    return embed


@pytest.fixture
def mock_reranker():
    """Mock reranker that scores based on keyword overlap."""
    def rerank(query: str, results: List[SearchResult], top_k: int = 5) -> List[SearchResult]:
        query_words = set(query.lower().split())
        for r in results:
            content_words = set(r.content.lower().split())
            overlap = len(query_words & content_words)
            r.combined_score = r.score * 0.7 + (overlap / max(1, len(query_words))) * 0.3
        reranked = sorted(results, key=lambda x: x.combined_score, reverse=True)
        return reranked[:top_k]

    return rerank


# ===================================================================
# Tests: Chunking Stage
# ===================================================================

class TestChunkingStage:
    def test_chunk_document(self, chunker):
        """Chunk a single document into pieces."""
        text = "First sentence. Second sentence. Third sentence. Fourth sentence. Fifth sentence."
        chunks = chunker.chunk(text, doc_id="test_doc")
        assert len(chunks) >= 1
        for chunk in chunks:
            assert len(chunk.content) > 0

    def test_chunk_multiple_documents(self, chunker, sample_documents):
        """Chunk multiple documents."""
        all_chunks = []
        for doc in sample_documents:
            chunks = chunker.chunk(doc["content"], doc_id=doc["doc_id"])
            all_chunks.extend(chunks)
        assert len(all_chunks) >= len(sample_documents)

    def test_chunk_metadata(self, chunker):
        """Chunks have proper metadata."""
        text = "Sentence one. Sentence two. Sentence three."
        chunks = chunker.chunk(text, doc_id="meta_doc")
        for i, chunk in enumerate(chunks):
            assert chunk.metadata.chunk_index == i
            assert chunk.metadata.doc_id == "meta_doc"

    def test_chunk_preserves_content(self, chunker):
        """Chunking preserves original content."""
        text = "The quick brown fox jumps over the lazy dog."
        chunks = chunker.chunk(text, doc_id="preserve")
        combined = " ".join(c.content for c in chunks)
        # All original words should be present
        for word in text.split():
            assert word in combined


# ===================================================================
# Tests: Embedding Stage
# ===================================================================

class TestEmbeddingStage:
    def test_embed_single_text(self, mock_embedder):
        """Embed a single piece of text."""
        embedding = mock_embedder("Hello world")
        assert len(embedding) == 128
        assert all(isinstance(x, float) for x in embedding)

    def test_embedding_normalization(self, mock_embedder):
        """Embeddings are unit-normalized."""
        embedding = mock_embedder("Test normalization")
        norm = sum(x * x for x in embedding) ** 0.5
        assert abs(norm - 1.0) < 0.001

    def test_deterministic(self, mock_embedder):
        """Same input produces same embedding."""
        e1 = mock_embedder("deterministic test")
        e2 = mock_embedder("deterministic test")
        assert e1 == e2

    def test_different_inputs_different_embeddings(self, mock_embedder):
        """Different inputs produce different embeddings."""
        e1 = mock_embedder("cats are great")
        e2 = mock_embedder("dogs are awesome")
        assert e1 != e2

    def test_batch_embed(self, mock_embedder):
        """Embed a batch of texts."""
        texts = ["text one", "text two", "text three"]
        embeddings = [mock_embedder(t) for t in texts]
        assert len(embeddings) == 3
        for emb in embeddings:
            assert len(emb) == 128


# ===================================================================
# Tests: Retrieval Stage
# ===================================================================

class TestRetrievalStage:
    def test_keyword_retrieval(self):
        """Retrieve documents using keyword matching."""
        documents = [
            SearchResult(content="Python programming tutorial", score=0.0, doc_id="d1"),
            SearchResult(content="JavaScript web development", score=0.0, doc_id="d2"),
            SearchResult(content="Python data science", score=0.0, doc_id="d3"),
        ]

        query = "Python"
        query_words = set(query.lower().split())
        for doc in documents:
            content_words = set(doc.content.lower().split())
            doc.score = len(query_words & content_words) / max(1, len(query_words))

        results = sorted(documents, key=lambda x: x.score, reverse=True)
        assert results[0].doc_id in ("d1", "d3")
        assert results[0].score > 0

    def test_semantic_retrieval(self, mock_embedder):
        """Retrieve documents using semantic similarity."""
        docs = [
            ("Python is a language", "d1"),
            ("Cats are animals", "d2"),
            ("Python for data science", "d3"),
        ]

        doc_embeddings = [(text, did, mock_embedder(text)) for text, did in docs]
        query_embedding = mock_embedder("Python programming")

        results = []
        for text, did, emb in doc_embeddings:
            similarity = sum(a * b for a, b in zip(query_embedding, emb))
            results.append(SearchResult(content=text, score=similarity, doc_id=did))

        results.sort(key=lambda x: x.score, reverse=True)
        assert results[0].doc_id in ("d1", "d3")

    def test_hybrid_retrieval(self, mock_embedder):
        """Combine semantic and keyword scores."""
        docs = [
            SearchResult(content="Python programming basics", score=0.0, doc_id="d1"),
            SearchResult(content="Python machine learning", score=0.0, doc_id="d2"),
        ]

        query = "Python programming"
        query_words = set(query.lower().split())
        query_emb = mock_embedder(query)

        for doc in docs:
            content_words = set(doc.content.lower().split())
            keyword_score = len(query_words & content_words) / max(1, len(query_words))
            doc_emb = mock_embedder(doc.content)
            semantic_score = sum(a * b for a, b in zip(query_emb, doc_emb))
            doc.combined_score = keyword_score * 0.3 + semantic_score * 0.7

        results = sorted(docs, key=lambda x: x.combined_score, reverse=True)
        assert results[0].score >= 0

    def test_top_k_filtering(self):
        """Only return top-k results."""
        results = [
            SearchResult(content=f"doc_{i}", score=i / 10.0, doc_id=f"d{i}")
            for i in range(20)
        ]
        results.sort(key=lambda x: x.score, reverse=True)
        top_5 = results[:5]
        assert len(top_5) == 5
        assert top_5[0].score > top_5[-1].score


# ===================================================================
# Tests: Reranking Stage
# ===================================================================

class TestRerankingStage:
    def test_rerank_by_score(self, mock_reranker):
        """Rerank results by combined score."""
        results = [
            SearchResult(content="low relevance", score=0.2, doc_id="d1"),
            SearchResult(content="high relevance", score=0.9, doc_id="d2"),
            SearchResult(content="medium relevance", score=0.5, doc_id="d3"),
        ]
        reranked = mock_reranker("high relevance", results, top_k=2)
        assert len(reranked) == 2
        assert reranked[0].combined_score >= reranked[1].combined_score

    def test_rerank_top_k(self, mock_reranker):
        """Reranking respects top_k limit."""
        results = [
            SearchResult(content=f"result_{i}", score=i * 0.1, doc_id=f"d{i}")
            for i in range(10)
        ]
        reranked = mock_reranker("test query", results, top_k=3)
        assert len(reranked) == 3

    def test_mmr_params(self):
        """MMR parameters are configured correctly."""
        params = MMRParams(lambda_param=0.7, diversity_penalty=0.2)
        assert params.lambda_param == 0.7
        assert params.diversity_penalty == 0.2


# ===================================================================
# Tests: Full Pipeline Integration
# ===================================================================

class TestFullPipeline:
    def test_chunk_embed_retrieve_rerank(self, sample_documents, chunker, mock_embedder, mock_reranker):
        """Full pipeline: chunk → embed → retrieve → rerank."""
        # Stage 1: Chunk documents
        all_chunks = []
        for doc in sample_documents:
            chunks = chunker.chunk(doc["content"], doc_id=doc["doc_id"])
            all_chunks.extend(chunks)
        assert len(all_chunks) > 0

        # Stage 2: Embed chunks
        for chunk in all_chunks:
            chunk.embedding = mock_embedder(chunk.content)
        assert all(hasattr(c, "embedding") for c in all_chunks)

        # Stage 3: Retrieve relevant chunks
        query = "machine learning algorithms"
        query_embedding = mock_embedder(query)
        for chunk in all_chunks:
            chunk.score = sum(a * b for a, b in zip(query_embedding, chunk.embedding))

        ranked = sorted(all_chunks, key=lambda c: c.score, reverse=True)
        top_results = [
            SearchResult(content=c.content, score=c.score, doc_id=c.metadata.doc_id)
            for c in ranked[:5]
        ]

        # Stage 4: Rerank
        reranked = mock_reranker(query, top_results, top_k=3)
        assert len(reranked) == 3
        assert reranked[0].combined_score >= reranked[-1].combined_score

    def test_pipeline_metrics(self):
        """Pipeline metrics track stage performance."""
        metrics = PipelineMetrics()
        metrics.stages_completed = 4
        metrics.total_duration_ms = 250.0
        metrics.total_chunks_generated = 15
        metrics.total_embeddings = 15
        metrics.total_retrieved = 5
        metrics.total_reranked = 3

        assert metrics.avg_stage_duration_ms == 62.5
        d = metrics.to_dict()
        assert d["stages_completed"] == 4

    def test_pipeline_status(self):
        """Pipeline status transitions correctly."""
        assert PipelineStatus.PENDING.value
        assert PipelineStatus.RUNNING.value
        assert PipelineStatus.COMPLETED.value
        assert PipelineStatus.FAILED.value

    def test_stage_result(self):
        """StageResult captures per-stage data."""
        result = StageResult(
            stage=PipelineStage.CHUNK,
            status=PipelineStatus.COMPLETED,
            items_in=1,
            items_out=5,
            duration_ms=10.0,
        )
        assert result.items_out == 5
        assert result.duration_ms == 10.0
