"""
RAG Pipeline Orchestrator for Multi-Agent Engineering System.

Orchestrates the chunk → embed → retrieve → rerank pipeline with configurable
stages, error recovery, and pipeline-level metrics.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)


class PipelineStage(Enum):
    """Stages in the RAG pipeline."""
    INGEST = auto()
    CHUNK = auto()
    EMBED = auto()
    INDEX = auto()
    RETRIEVE = auto()
    RERANK = auto()
    POSTPROCESS = auto()


class PipelineStatus(Enum):
    """Status of a pipeline run."""
    PENDING = auto()
    RUNNING = auto()
    COMPLETED = auto()
    FAILED = auto()
    PARTIAL = auto()
    CANCELLED = auto()


@dataclass
class StageResult:
    """Result from a single pipeline stage."""
    stage: PipelineStage
    status: PipelineStatus
    data: Any = None
    error: str = ""
    duration_ms: float = 0.0
    items_in: int = 0
    items_out: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PipelineMetrics:
    """Aggregated metrics for a pipeline run."""
    total_duration_ms: float = 0.0
    stages_completed: int = 0
    stages_failed: int = 0
    total_items_processed: int = 0
    total_chunks_generated: int = 0
    total_embeddings: int = 0
    total_retrieved: int = 0
    total_reranked: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    stage_timings: Dict[str, float] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)

    @property
    def avg_stage_duration_ms(self) -> float:
        if self.stages_completed == 0:
            return 0.0
        return self.total_duration_ms / self.stages_completed

    @property
    def cache_hit_rate(self) -> float:
        total = self.cache_hits + self.cache_misses
        return self.cache_hits / total if total > 0 else 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_duration_ms": self.total_duration_ms,
            "stages_completed": self.stages_completed,
            "stages_failed": self.stages_failed,
            "total_items_processed": self.total_items_processed,
            "total_chunks_generated": self.total_chunks_generated,
            "total_embeddings": self.total_embeddings,
            "total_retrieved": self.total_retrieved,
            "total_reranked": self.total_reranked,
            "cache_hit_rate": f"{self.cache_hit_rate:.1%}",
            "stage_timings": self.stage_timings,
            "errors": self.errors,
        }


@dataclass
class PipelineConfig:
    """Configuration for the RAG pipeline."""
    enabled_stages: List[PipelineStage] = field(default_factory=lambda: [
        PipelineStage.CHUNK,
        PipelineStage.EMBED,
        PipelineStage.RETRIEVE,
        PipelineStage.RERANK,
    ])
    chunk_config: Dict[str, Any] = field(default_factory=lambda: {
        "strategy": "recursive",
        "chunk_size": 512,
        "overlap": 64,
    })
    embed_config: Dict[str, Any] = field(default_factory=lambda: {
        "backend": "local",
        "model": "all-MiniLM-L6-v2",
        "batch_size": 32,
        "dimensions": 384,
    })
    retrieve_config: Dict[str, Any] = field(default_factory=lambda: {
        "top_k": 20,
        "similarity_threshold": 0.3,
        "use_metadata_filter": False,
    })
    rerank_config: Dict[str, Any] = field(default_factory=lambda: {
        "top_k": 5,
        "method": "cross_encoder",
        "mmr_lambda": 0.5,
    })
    max_retries: int = 3
    timeout_seconds: float = 30.0
    enable_metrics: bool = True
    fail_on_stage_error: bool = False
    on_error: str = "skip"


@dataclass
class PipelineRunRequest:
    """Request to run the RAG pipeline."""
    query: str
    documents: List[str] = field(default_factory=list)
    metadata_filters: Dict[str, Any] = field(default_factory=dict)
    top_k: int = 5
    stages_override: List[PipelineStage] | None = None
    config_override: Dict[str, Any] | None = None


@dataclass
class PipelineRunResult:
    """Result of a full pipeline run."""
    status: PipelineStatus
    query: str
    results: List[Dict[str, Any]]
    metrics: PipelineMetrics
    stage_results: List[StageResult]
    reranked_results: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


class StageHandler:
    """Base class for pipeline stage handlers."""

    def __init__(self, stage: PipelineStage) -> None:
        self.stage = stage
        self._pre_hooks: List[Callable[..., Any]] = []
        self._post_hooks: List[Callable[..., Any]] = []

    def add_pre_hook(self, hook: Callable[..., Any]) -> None:
        self._pre_hooks.append(hook)

    def add_post_hook(self, hook: Callable[..., Any]) -> None:
        self._post_hooks.append(hook)

    def execute(self, data: Any, config: Dict[str, Any]) -> Any:
        raise NotImplementedError

    def run(self, data: Any, config: Dict[str, Any]) -> StageResult:
        start = time.time()
        items_in = len(data) if isinstance(data, (list, dict)) else 1

        for hook in self._pre_hooks:
            try:
                data = hook(data) or data
            except Exception as e:
                logger.warning("Pre-hook failed for %s: %s", self.stage.name, e)

        try:
            result = self.execute(data, config)
        except Exception as e:
            elapsed = (time.time() - start) * 1000
            return StageResult(
                stage=self.stage,
                status=PipelineStatus.FAILED,
                error=str(e),
                duration_ms=elapsed,
                items_in=items_in,
            )

        items_out = len(result) if isinstance(result, (list, dict)) else 1

        for hook in self._post_hooks:
            try:
                result = hook(result) or result
            except Exception as e:
                logger.warning("Post-hook failed for %s: %s", self.stage.name, e)

        elapsed = (time.time() - start) * 1000
        return StageResult(
            stage=self.stage,
            status=PipelineStatus.COMPLETED,
            data=result,
            duration_ms=elapsed,
            items_in=items_in,
            items_out=items_out,
        )


class ChunkStageHandler(StageHandler):
    """Handles document chunking stage."""

    def __init__(self) -> None:
        super().__init__(PipelineStage.CHUNK)
        self._chunker = None

    def set_chunker(self, chunker: Any) -> None:
        self._chunker = chunker

    def execute(self, data: Any, config: Dict[str, Any]) -> List[Dict[str, Any]]:
        if self._chunker is None:
            from .chunker import DocumentChunker, ChunkingConfig
            strategy = config.get("strategy", "recursive")
            chunk_config = ChunkingConfig(
                chunk_size=config.get("chunk_size", 512),
                overlap=config.get("overlap", 64),
            )
            self._chunker = DocumentChunker(config=chunk_config)

        if isinstance(data, list) and all(isinstance(d, str) for d in data):
            chunks = self._chunker.chunk_documents(data)
            return [
                {
                    "content": c.content,
                    "metadata": c.metadata.to_dict() if c.metadata else {},
                    "chunk_id": c.chunk_id,
                    "doc_id": c.doc_id,
                }
                for c in chunks
            ]
        elif isinstance(data, dict) and "query" in data:
            return [data]
        elif isinstance(data, list):
            return data
        return [{"content": str(data)}]


class EmbedStageHandler(StageHandler):
    """Handles embedding generation stage."""

    def __init__(self) -> None:
        super().__init__(PipelineStage.EMBED)
        self._embedder = None

    def set_embedder(self, embedder: Any) -> None:
        self._embedder = embedder

    def execute(self, data: Any, config: Dict[str, Any]) -> List[Dict[str, Any]]:
        if not isinstance(data, list):
            data = [data] if data else []

        if self._embedder is None:
            from .embedder import EmbeddingGenerator, EmbeddingConfig
            embed_config = EmbeddingConfig(
                backend=config.get("backend", "local"),
                model=config.get("model", "all-MiniLM-L6-v2"),
                dimensions=config.get("dimensions", 384),
            )
            self._embedder = EmbeddingGenerator(config=embed_config)

        texts = [item.get("content", "") if isinstance(item, dict) else str(item) for item in data]
        embeddings = self._embedder.generate_batch(texts)

        enriched: List[Dict[str, Any]] = []
        for item, embedding in zip(data, embeddings):
            entry = dict(item) if isinstance(item, dict) else {"content": str(item)}
            entry["embedding"] = embedding
            enriched.append(entry)

        return enriched


class RetrieveStageHandler(StageHandler):
    """Handles document retrieval stage."""

    def __init__(self) -> None:
        super().__init__(PipelineStage.RETRIEVE)
        self._retriever = None

    def set_retriever(self, retriever: Any) -> None:
        self._retriever = retriever

    def execute(self, data: Any, config: Dict[str, Any]) -> List[Dict[str, Any]]:
        if self._retriever is None:
            from .retriever import DocumentRetriever, RetrievalConfig
            ret_config = RetrievalConfig(
                top_k=config.get("top_k", 20),
                similarity_threshold=config.get("similarity_threshold", 0.3),
            )
            self._retriever = DocumentRetriever(config=ret_config)

        if isinstance(data, dict) and "query" in data:
            results = self._retriever.retrieve(
                data["query"],
                metadata_filters=data.get("metadata_filters", {}),
            )
            return [
                {
                    "content": r.content,
                    "score": r.score,
                    "metadata": r.metadata,
                    "doc_id": r.doc_id,
                    "chunk_id": r.chunk_id,
                }
                for r in results
            ]

        if isinstance(data, list) and len(data) > 0 and "embedding" in data[0]:
            query_text = ""
            for item in data:
                if isinstance(item, dict) and item.get("source") == "query":
                    query_text = item.get("content", "")
                    break
            if query_text:
                results = self._retriever.retrieve(query_text)
                return [
                    {
                        "content": r.content,
                        "score": r.score,
                        "metadata": r.metadata,
                    }
                    for r in results
                ]

        return data if isinstance(data, list) else []


class RerankStageHandler(StageHandler):
    """Handles result reranking stage."""

    def __init__(self) -> None:
        super().__init__(PipelineStage.RERANK)
        self._reranker = None

    def set_reranker(self, reranker: Any) -> None:
        self._reranker = reranker

    def execute(self, data: Any, config: Dict[str, Any]) -> List[Dict[str, Any]]:
        if not isinstance(data, list):
            return data if isinstance(data, list) else [data]

        if len(data) == 0:
            return []

        top_k = config.get("top_k", 5)
        method = config.get("method", "cross_encoder")
        mmr_lambda = config.get("mmr_lambda", 0.5)

        if self._reranker is None:
            from .reranker import Reranker, RerankerConfig
            reranker_config = RerankerConfig(
                method=method,
                top_k=top_k,
                mmr_lambda=mmr_lambda,
            )
            self._reranker = Reranker(config=reranker_config)

        query = ""
        for item in data:
            if isinstance(item, dict) and item.get("source") == "query":
                query = item.get("content", "")
                break

        candidates = [item for item in data if isinstance(item, dict) and item.get("source") != "query"]

        if not candidates:
            return data

        result = self._reranker.rerank(
            query=query,
            candidates=candidates,
        )

        return [
            {
                "content": r.content,
                "score": r.score,
                "metadata": r.metadata,
                "rerank_score": r.rerank_score,
            }
            for r in result.reranked_items
        ]


class RAGPipeline:
    """
    Orchestrates the full RAG pipeline from ingestion to reranked results.

    Manages chunking, embedding, retrieval, and reranking stages with
    configurable execution, error handling, and comprehensive metrics.
    """

    def __init__(self, config: PipelineConfig | None = None) -> None:
        self._config = config or PipelineConfig()
        self._stage_handlers: Dict[PipelineStage, StageHandler] = {
            PipelineStage.CHUNK: ChunkStageHandler(),
            PipelineStage.EMBED: EmbedStageHandler(),
            PipelineStage.RETRIEVE: RetrieveStageHandler(),
            PipelineStage.RERANK: RerankStageHandler(),
        }
        self._pipeline_hooks: Dict[str, List[Callable[..., Any]]] = {
            "before_run": [],
            "after_run": [],
            "before_stage": [],
            "after_stage": [],
            "on_error": [],
        }
        self._run_count = 0
        logger.info(
            "RAGPipeline initialized with stages: %s",
            [s.name for s in self._config.enabled_stages],
        )

    @property
    def config(self) -> PipelineConfig:
        return self._config

    @config.setter
    def config(self, value: PipelineConfig) -> None:
        self._config = value

    def set_handler(self, stage: PipelineStage, handler: StageHandler) -> None:
        self._stage_handlers[stage] = handler

    def get_handler(self, stage: PipelineStage) -> StageHandler | None:
        return self._stage_handlers.get(stage)

    def add_hook(self, event: str, callback: Callable[..., Any]) -> None:
        if event in self._pipeline_hooks:
            self._pipeline_hooks[event].append(callback)

    def _fire_hooks(self, event: str, **kwargs: Any) -> None:
        for hook in self._pipeline_hooks.get(event, []):
            try:
                hook(**kwargs)
            except Exception:
                logger.exception("Pipeline hook %s failed", event)

    def _stage_config(self, stage: PipelineStage) -> Dict[str, Any]:
        config_map = {
            PipelineStage.CHUNK: self._config.chunk_config,
            PipelineStage.EMBED: self._config.embed_config,
            PipelineStage.RETRIEVE: self._config.retrieve_config,
            PipelineStage.RERANK: self._config.rerank_config,
        }
        return config_map.get(stage, {})

    def _execute_stage(
        self,
        stage: PipelineStage,
        data: Any,
        metrics: PipelineMetrics,
    ) -> StageResult:
        handler = self._stage_handlers.get(stage)
        if handler is None:
            return StageResult(
                stage=stage,
                status=PipelineStatus.FAILED,
                error=f"No handler registered for stage {stage.name}",
            )

        config = self._stage_config(stage)

        self._fire_hooks("before_stage", stage=stage, data=data)

        retries = 0
        last_error = ""
        while retries <= self._config.max_retries:
            result = handler.run(data, config)
            if result.status == PipelineStatus.COMPLETED:
                metrics.stages_completed += 1
                metrics.stage_timings[stage.name] = result.duration_ms
                self._fire_hooks("after_stage", stage=stage, result=result)
                return result

            last_error = result.error
            retries += 1
            if retries <= self._config.max_retries:
                logger.warning(
                    "Stage %s failed (attempt %d/%d): %s",
                    stage.name,
                    retries,
                    self._config.max_retries,
                    last_error,
                )

        metrics.stages_failed += 1
        metrics.errors.append(f"{stage.name}: {last_error}")

        self._fire_hooks("on_error", stage=stage, error=last_error)

        if self._config.fail_on_stage_error:
            return StageResult(
                stage=stage,
                status=PipelineStatus.FAILED,
                error=last_error,
            )

        return StageResult(
            stage=stage,
            status=PipelineStatus.PARTIAL,
            data=data,
            error=last_error,
        )

    def run(self, request: PipelineRunRequest) -> PipelineRunResult:
        start = time.time()
        self._run_count += 1
        metrics = PipelineMetrics()
        stage_results: List[StageResult] = []
        warnings: List[str] = []

        self._fire_hooks("before_run", request=request)

        stages = request.stages_override or self._config.enabled_stages

        current_data: Any = {"query": request.query, "documents": request.documents}
        if request.documents:
            current_data = request.documents

        final_status = PipelineStatus.COMPLETED

        for stage in stages:
            if stage == PipelineStage.RETRIEVE and isinstance(current_data, dict):
                current_data["metadata_filters"] = request.metadata_filters

            stage_result = self._execute_stage(stage, current_data, metrics)
            stage_results.append(stage_result)

            if stage_result.status == PipelineStatus.FAILED:
                if self._config.fail_on_stage_error:
                    final_status = PipelineStatus.FAILED
                    break
                final_status = PipelineStatus.PARTIAL
                warnings.append(f"Stage {stage.name} failed: {stage_result.error}")
            elif stage_result.status == PipelineStatus.PARTIAL:
                final_status = PipelineStatus.PARTIAL
                warnings.append(f"Stage {stage.name} partially completed")
            else:
                if stage_result.data is not None:
                    current_data = stage_result.data

            metrics.total_items_processed = max(
                metrics.total_items_processed,
                stage_result.items_out,
            )

        if stage_results and stage_results[-1].data:
            last_data = stage_results[-1].data
            if isinstance(last_data, list):
                metrics.total_reranked = len(last_data)

        metrics.total_duration_ms = (time.time() - start) * 1000

        reranked = current_data if isinstance(current_data, list) else []

        result = PipelineRunResult(
            status=final_status,
            query=request.query,
            results=reranked,
            metrics=metrics,
            stage_results=stage_results,
            reranked_results=reranked,
            warnings=warnings,
        )

        self._fire_hooks("after_run", result=result)

        logger.info(
            "Pipeline run #%d: status=%s, %d stages, %.1fms",
            self._run_count,
            final_status.name,
            metrics.stages_completed,
            metrics.total_duration_ms,
        )

        return result

    def ingest(self, documents: List[str], config_override: Dict[str, Any] | None = None) -> PipelineRunResult:
        request = PipelineRunRequest(
            query="",
            documents=documents,
            stages_override=[PipelineStage.CHUNK, PipelineStage.EMBED],
            config_override=config_override,
        )
        return self.run(request)

    def query(
        self,
        query: str,
        top_k: int = 5,
        metadata_filters: Dict[str, Any] | None = None,
    ) -> PipelineRunResult:
        request = PipelineRunRequest(
            query=query,
            top_k=top_k,
            metadata_filters=metadata_filters or {},
            stages_override=[PipelineStage.RETRIEVE, PipelineStage.RERANK],
        )
        return self.run(request)

    def full_query(self, query: str, top_k: int = 5) -> PipelineRunResult:
        request = PipelineRunRequest(query=query, top_k=top_k)
        return self.run(request)

    def get_metrics_summary(self) -> Dict[str, Any]:
        return {
            "run_count": self._run_count,
            "enabled_stages": [s.name for s in self._config.enabled_stages],
            "handlers_registered": [
                s.name for s, h in self._stage_handlers.items() if h is not None
            ],
        }
