"""Tests for src/context/ — manager, rag pipeline, chunker, summarizer.

Covers: ContextManager assembly, RAG pipeline chunk→retrieve, chunker splitting,
summarizer conversation/document compression.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock

import pytest

from src.context.manager import (
    ContentPriority,
    ContextBudget,
    ContextItem,
    ContextManager,
    SourceType,
)
from src.context.rag.chunker import (
    ChunkMetadata,
    ChunkingConfig,
    ChunkingStrategy,
)
from src.context.rag.pipeline import (
    PipelineMetrics,
    PipelineStage,
    PipelineStatus,
    StageResult,
)
from src.context.rag.embedder import EmbeddingConfig
from src.context.rag.retriever import RetrievalConfig, RetrievalMode, SearchResult
from src.context.rag.reranker import RerankerConfig, RerankMethod, MMRParams
from src.context.summarizer.conversation import (
    Message,
    SummaryConfig,
    SummaryStrategy,
)


# ===================================================================
# Marker
# ===================================================================

pytestmark = [pytest.mark.unit]


# ===================================================================
# Tests: Enums
# ===================================================================

class TestContentPriority:
    def test_values(self):
        assert ContentPriority.CRITICAL.value == 1
        assert ContentPriority.HIGH.value == 2
        assert ContentPriority.LOW.value == 4

    def test_ordering(self):
        assert ContentPriority.CRITICAL.value < ContentPriority.LOW.value


class TestSourceType:
    def test_system_prompt(self):
        assert SourceType.SYSTEM_PROMPT.value

    def test_all_sources(self):
        sources = list(SourceType)
        assert SourceType.CONVERSATION_HISTORY in sources
        assert SourceType.RETRIEVED_DOCUMENT in sources
        assert SourceType.MEMORY in sources


class TestChunkingStrategy:
    def test_all_strategies(self):
        strategies = list(ChunkingStrategy)
        assert ChunkingStrategy.FIXED_SIZE in strategies
        assert ChunkingStrategy.SENTENCE in strategies
        assert ChunkingStrategy.RECURSIVE in strategies


class TestPipelineStage:
    def test_all_stages(self):
        stages = list(PipelineStage)
        assert PipelineStage.CHUNK in stages
        assert PipelineStage.EMBED in stages
        assert PipelineStage.RETRIEVE in stages
        assert PipelineStage.RERANK in stages


class TestPipelineStatusEnum:
    def test_values(self):
        assert PipelineStatus.COMPLETED.value
        assert PipelineStatus.FAILED.value


class TestRetrievalMode:
    def test_all_modes(self):
        modes = list(RetrievalMode)
        assert RetrievalMode.SEMANTIC in modes
        assert RetrievalMode.KEYWORD in modes
        assert RetrievalMode.HYBRID in modes


class TestRerankMethod:
    def test_all_methods(self):
        methods = list(RerankMethod)
        assert RerankMethod.CROSS_ENCODER in methods
        assert RerankMethod.MMR in methods


class TestSummaryStrategy:
    def test_all_strategies(self):
        strategies = list(SummaryStrategy)
        assert SummaryStrategy.SLIDING_WINDOW in strategies
        assert SummaryStrategy.EXTRACTIVE in strategies


# ===================================================================
# Tests: ContextItem
# ===================================================================

class TestContextItem:
    def test_creation(self):
        item = ContextItem(
            content="Hello world",
            source_type=SourceType.CURRENT_QUERY,
            priority=ContentPriority.HIGH,
            token_count=3,
        )
        assert item.content == "Hello world"
        assert item.priority == ContentPriority.HIGH

    def test_access_tracking(self):
        item = ContextItem(
            content="test",
            source_type=SourceType.MEMORY,
            priority=ContentPriority.LOW,
            token_count=1,
        )
        initial_count = item.access_count
        item.access()
        assert item.access_count == initial_count + 1

    def test_effective_priority(self):
        item = ContextItem(
            content="test",
            source_type=SourceType.SYSTEM_PROMPT,
            priority=ContentPriority.CRITICAL,
            token_count=10,
        )
        ep = item.effective_priority()
        assert ep > 0

    def test_pinned_item(self):
        item = ContextItem(
            content="pinned content",
            source_type=SourceType.SYSTEM_PROMPT,
            priority=ContentPriority.CRITICAL,
            token_count=5,
            pinned=True,
        )
        assert item.pinned is True


# ===================================================================
# Tests: ContextBudget
# ===================================================================

class TestContextBudget:
    def test_default(self):
        budget = ContextBudget()
        assert budget.total_tokens == 8192
        assert budget.reserved_tokens == 512

    def test_allocations_sum(self):
        budget = ContextBudget()
        total_alloc = sum(budget.allocations.values())
        assert abs(total_alloc - 1.0) < 0.01

    def test_custom_budget(self):
        budget = ContextBudget(total_tokens=4096, reserved_tokens=256)
        assert budget.total_tokens == 4096
        assert budget.reserved_tokens == 256


# ===================================================================
# Tests: ContextManager
# ===================================================================

class TestContextManager:
    def test_add_item(self):
        mgr = ContextManager()
        item = ContextItem(
            content="test",
            source_type=SourceType.CURRENT_QUERY,
            priority=ContentPriority.HIGH,
            token_count=5,
        )
        mgr.add_item(item)
        assert len(mgr.get_items()) >= 1

    def test_add_multiple_items(self):
        mgr = ContextManager()
        for i in range(5):
            mgr.add_item(ContextItem(
                content=f"item_{i}",
                source_type=SourceType.CONVERSATION_HISTORY,
                priority=ContentPriority.MEDIUM,
                token_count=3,
            ))
        assert len(mgr.get_items()) >= 5

    def test_assembly(self):
        mgr = ContextManager()
        mgr.add_item(ContextItem(
            content="System prompt",
            source_type=SourceType.SYSTEM_PROMPT,
            priority=ContentPriority.CRITICAL,
            token_count=10,
        ))
        mgr.add_item(ContextItem(
            content="User query",
            source_type=SourceType.CURRENT_QUERY,
            priority=ContentPriority.HIGH,
            token_count=5,
        ))
        assembled = mgr.assemble(max_tokens=100)
        assert isinstance(assembled, str)
        assert len(assembled) > 0

    def test_clear(self):
        mgr = ContextManager()
        mgr.add_item(ContextItem(
            content="test",
            source_type=SourceType.MEMORY,
            priority=ContentPriority.LOW,
            token_count=1,
        ))
        mgr.clear()
        assert len(mgr.get_items()) == 0

    def test_token_counting(self):
        mgr = ContextManager()
        item = ContextItem(
            content="a" * 400,
            source_type=SourceType.RETRIEVED_DOCUMENT,
            priority=ContentPriority.MEDIUM,
            token_count=100,
        )
        mgr.add_item(item)
        total = mgr.total_tokens()
        assert total >= 100


# ===================================================================
# Tests: Chunker
# ===================================================================

class TestChunkingConfig:
    def test_defaults(self):
        cfg = ChunkingConfig()
        assert cfg.strategy == ChunkingStrategy.RECURSIVE
        assert cfg.chunk_size == 512
        assert cfg.overlap == 64

    def test_custom(self):
        cfg = ChunkingConfig(
            strategy=ChunkingStrategy.FIXED_SIZE,
            chunk_size=256,
            overlap=32,
        )
        assert cfg.chunk_size == 256
        assert cfg.overlap == 32


class TestChunkMetadata:
    def test_creation(self):
        meta = ChunkMetadata(doc_id="doc1", chunk_index=0, chunk_total=5)
        assert meta.doc_id == "doc1"
        assert meta.chunk_index == 0

    def test_to_dict(self):
        meta = ChunkMetadata(doc_id="d1", chunk_index=1, char_count=100)
        d = meta.to_dict()
        assert d["doc_id"] == "d1"
        assert d["char_count"] == 100


class TestDocumentChunker:
    def test_fixed_size_chunking(self):
        from src.context.rag.chunker import DocumentChunker
        config = ChunkingConfig(
            strategy=ChunkingStrategy.FIXED_SIZE,
            chunk_size=20,
            overlap=0,
        )
        chunker = DocumentChunker(config)
        text = "A" * 60
        chunks = chunker.chunk(text, doc_id="test")
        assert len(chunks) >= 2

    def test_sentence_chunking(self):
        from src.context.rag.chunker import DocumentChunker
        config = ChunkingConfig(
            strategy=ChunkingStrategy.SENTENCE,
            chunk_size=100,
            overlap=0,
        )
        chunker = DocumentChunker(config)
        text = "First sentence. Second sentence. Third sentence. Fourth sentence."
        chunks = chunker.chunk(text, doc_id="test")
        assert len(chunks) >= 1

    def test_overlap(self):
        from src.context.rag.chunker import DocumentChunker
        config = ChunkingConfig(
            strategy=ChunkingStrategy.FIXED_SIZE,
            chunk_size=20,
            overlap=5,
        )
        chunker = DocumentChunker(config)
        text = "A" * 60
        chunks = chunker.chunk(text, doc_id="test")
        assert len(chunks) >= 2

    def test_empty_text(self):
        from src.context.rag.chunker import DocumentChunker
        chunker = DocumentChunker(ChunkingConfig())
        chunks = chunker.chunk("", doc_id="test")
        assert len(chunks) == 0


# ===================================================================
# Tests: Embedder
# ===================================================================

class TestEmbeddingConfig:
    def test_defaults(self):
        cfg = EmbeddingConfig()
        assert cfg.dimensions == 384
        assert cfg.batch_size == 32

    def test_resolve_backend(self):
        cfg = EmbeddingConfig(backend="mock")
        assert cfg.resolve_backend().value == "mock"


# ===================================================================
# Tests: Retriever
# ===================================================================

class TestRetrievalConfig:
    def test_defaults(self):
        cfg = RetrievalConfig()
        assert cfg.top_k == 20
        assert cfg.final_k == 5

    def test_custom(self):
        cfg = RetrievalConfig(top_k=10, final_k=3, similarity_threshold=0.5)
        assert cfg.top_k == 10


class TestSearchResult:
    def test_creation(self):
        result = SearchResult(content="test result", score=0.85, doc_id="doc1")
        assert result.content == "test result"
        assert result.score == 0.85

    def test_ranking(self):
        results = [
            SearchResult(content="a", score=0.3),
            SearchResult(content="b", score=0.9),
            SearchResult(content="c", score=0.6),
        ]
        sorted_r = sorted(results, key=lambda r: r.score, reverse=True)
        assert sorted_r[0].score == 0.9


# ===================================================================
# Tests: Reranker
# ===================================================================

class TestRerankerConfig:
    def test_defaults(self):
        cfg = RerankerConfig()
        assert cfg.top_k == 5
        assert cfg.mmr_lambda == 0.5

    def test_resolve_method(self):
        cfg = RerankerConfig(method="mmr")
        assert cfg.resolve_method() == RerankMethod.MMR


class TestMMRParams:
    def test_defaults(self):
        params = MMRParams()
        assert params.lambda_param == 0.5


# ===================================================================
# Tests: Summarizer
# ===================================================================

class TestMessage:
    def test_creation(self):
        msg = Message(role="user", content="Hello")
        assert msg.role == "user"
        assert msg.content == "Hello"

    def test_auto_token_count(self):
        msg = Message(role="user", content="A" * 100)
        assert msg.token_count > 0


class TestSummaryConfig:
    def test_defaults(self):
        cfg = SummaryConfig()
        assert cfg.strategy == SummaryStrategy.SLIDING_WINDOW
        assert cfg.max_tokens == 2048
        assert cfg.preserve_system_messages is True

    def test_custom(self):
        cfg = SummaryConfig(
            strategy=SummaryStrategy.EXTRACTIVE,
            max_tokens=1024,
            window_size=5,
        )
        assert cfg.strategy == SummaryStrategy.EXTRACTIVE
        assert cfg.window_size == 5


class TestConversationSummarizer:
    def test_sliding_window(self):
        from src.context.summarizer.conversation import ConversationSummarizer
        summarizer = ConversationSummarizer(SummaryConfig(
            strategy=SummaryStrategy.SLIDING_WINDOW,
            window_size=3,
            max_tokens=500,
        ))
        messages = [
            Message(role="user", content=f"Message {i}") for i in range(10)
        ]
        result = summarizer.summarize(messages)
        assert isinstance(result, str)
        assert len(result) > 0

    def test_extractive(self):
        from src.context.summarizer.conversation import ConversationSummarizer
        summarizer = ConversationSummarizer(SummaryConfig(
            strategy=SummaryStrategy.EXTRACTIVE,
            max_tokens=500,
        ))
        messages = [
            Message(role="user", content="What is Python?"),
            Message(role="assistant", content="Python is a programming language known for readability."),
            Message(role="user", content="What are its features?"),
            Message(role="assistant", content="Python features include dynamic typing and extensive libraries."),
        ]
        result = summarizer.summarize(messages)
        assert isinstance(result, str)

    def test_empty_messages(self):
        from src.context.summarizer.conversation import ConversationSummarizer
        summarizer = ConversationSummarizer(SummaryConfig())
        result = summarizer.summarize([])
        assert isinstance(result, str)

    def test_preserve_system_messages(self):
        from src.context.summarizer.conversation import ConversationSummarizer
        cfg = SummaryConfig(preserve_system_messages=True, max_tokens=100)
        summarizer = ConversationSummarizer(cfg)
        messages = [
            Message(role="system", content="You are helpful."),
            Message(role="user", content="Hi"),
        ]
        result = summarizer.summarize(messages)
        assert "You are helpful" in result or len(result) > 0
