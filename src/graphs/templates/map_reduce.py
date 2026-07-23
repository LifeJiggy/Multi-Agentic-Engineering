"""Map-reduce pattern for the Multi-Agent Engineering System.

Provides a reusable map-reduce template that distributes work across
parallel workers and aggregates results.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)


@dataclass
class MapReduceConfig:
    """Configuration for a map-reduce graph."""

    graph_id: str
    name: str
    description: str = ""
    map_concurrency: int = 8
    reduce_concurrency: int = 1
    chunk_size: Optional[int] = None
    timeout_seconds: float = 300.0
    retry_max: int = 2
    abort_on_map_failure: bool = False
    partial_results: bool = True


@dataclass
class MapTaskResult:
    """Result of a single map task."""

    task_index: int
    input_item: Any = None
    output: Any = None
    success: bool = False
    error: Optional[str] = None
    duration_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the result."""
        return {
            "task_index": self.task_index,
            "success": self.success,
            "error": self.error,
            "duration_ms": self.duration_ms,
        }


@dataclass
class MapReduceResult:
    """Result of a complete map-reduce execution."""

    graph_id: str = ""
    success: bool = True
    mapped_results: List[MapTaskResult] = field(default_factory=list)
    reduced_result: Any = None
    total_duration_ms: float = 0.0
    map_duration_ms: float = 0.0
    reduce_duration_ms: float = 0.0
    total_items: int = 0
    successful_items: int = 0
    failed_items: int = 0

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the result."""
        return {
            "graph_id": self.graph_id,
            "success": self.success,
            "total_items": self.total_items,
            "successful_items": self.successful_items,
            "failed_items": self.failed_items,
            "total_duration_ms": self.total_duration_ms,
            "map_duration_ms": self.map_duration_ms,
            "reduce_duration_ms": self.reduce_duration_ms,
        }


class MapReduceGraph:
    """Map-reduce pattern implementation for parallel data processing.

    Distributes a list of items across parallel map workers, then
    aggregates the results using a reduce function.

    Example:
        >>> mr = MapReduceGraph.create("word-count", name="Word Counter")
        >>> mr.set_map_fn(lambda item: {"word": item, "count": 1})
        >>> mr.set_reduce_fn(lambda results: sum(r.get("count", 0) for r in results))
        >>> result = await mr.execute(["hello", "world", "hello"])
        >>> print(result.reduced_result)  # 3
    """

    def __init__(self, config: Optional[MapReduceConfig] = None) -> None:
        self._config = config or MapReduceConfig(
            graph_id=f"mr-{uuid.uuid4().hex[:8]}",
            name="Unnamed MapReduce",
        )
        self._map_fn: Optional[Callable[[Any], Any]] = None
        self._reduce_fn: Optional[Callable[[List[Any]], Any]] = None
        self._pre_map_fn: Optional[Callable[[List[Any]], List[Any]]] = None
        self._post_reduce_fn: Optional[Callable[[Any], Any]] = None
        self._execution_count = 0
        self._last_result: Optional[MapReduceResult] = None

    @property
    def graph_id(self) -> str:
        """Return the graph identifier."""
        return self._config.graph_id

    @property
    def name(self) -> str:
        """Return the graph name."""
        return self._config.name

    def set_map_fn(self, fn: Callable[[Any], Any]) -> None:
        """Set the map function applied to each item.

        Args:
            fn: Async or sync function that processes a single item.
        """
        self._map_fn = fn

    def set_reduce_fn(self, fn: Callable[[List[Any]], Any]) -> None:
        """Set the reduce function that aggregates mapped results.

        Args:
            fn: Async or sync function that receives list of mapped results.
        """
        self._reduce_fn = fn

    def set_pre_map_fn(self, fn: Callable[[List[Any]], List[Any]]) -> None:
        """Set a pre-processing function applied before mapping.

        Args:
            fn: Function that receives the full item list and returns modified list.
        """
        self._pre_map_fn = fn

    def set_post_reduce_fn(self, fn: Callable[[Any], Any]) -> None:
        """Set a post-processing function applied after reduction.

        Args:
            fn: Function that receives the reduced result.
        """
        self._post_reduce_fn = fn

    def _chunk_items(self, items: List[Any]) -> List[List[Any]]:
        """Split items into chunks for batch processing."""
        chunk_size = self._config.chunk_size
        if not chunk_size or chunk_size <= 0:
            return [items]
        return [items[i:i + chunk_size] for i in range(0, len(items), chunk_size)]

    async def _execute_map_task(
        self,
        item: Any,
        index: int,
    ) -> MapTaskResult:
        """Execute a single map task."""
        import asyncio as _asyncio

        result = MapTaskResult(task_index=index, input_item=item)
        start = time.monotonic()
        try:
            if self._map_fn is None:
                raise RuntimeError("Map function not set")
            if _asyncio.iscoroutinefunction(self._map_fn):
                output = await _asyncio.wait_for(
                    self._map_fn(item), timeout=self._config.timeout_seconds
                )
            else:
                loop = _asyncio.get_event_loop()
                output = await loop.run_in_executor(None, self._map_fn, item)
            result.output = output
            result.success = True
        except _asyncio.TimeoutError:
            result.error = f"Map task {index} timed out"
        except Exception as exc:
            result.error = f"Map task {index} failed: {exc}"
            logger.warning("Map task %d failed: %s", index, exc)
        result.duration_ms = (time.monotonic() - start) * 1000
        return result

    async def _execute_reduce(
        self,
        mapped_results: List[Any],
    ) -> Any:
        """Execute the reduce function."""
        import asyncio as _asyncio

        if self._reduce_fn is None:
            raise RuntimeError("Reduce function not set")
        if _asyncio.iscoroutinefunction(self._reduce_fn):
            return await _asyncio.wait_for(
                self._reduce_fn(mapped_results), timeout=self._config.timeout_seconds
            )
        else:
            loop = _asyncio.get_event_loop()
            return await loop.run_in_executor(None, self._reduce_fn, mapped_results)

    async def execute(
        self,
        items: List[Any],
        *,
        initial: Any = None,
    ) -> MapReduceResult:
        """Execute the full map-reduce pipeline.

        Args:
            items: List of input items to process.
            initial: Optional initial value for the reducer.

        Returns:
            MapReduceResult with mapped and reduced results.
        """
        import asyncio as _asyncio

        result = MapReduceResult(graph_id=self._config.graph_id)
        start_time = time.monotonic()
        result.total_items = len(items)

        processed_items = items
        if self._pre_map_fn:
            try:
                processed_items = self._pre_map_fn(items)
            except Exception as exc:
                logger.warning("Pre-map function failed: %s", exc)

        map_start = time.monotonic()
        semaphore = _asyncio.Semaphore(self._config.map_concurrency)
        map_results: List[MapTaskResult] = []

        async def _bounded_map(item: Any, index: int) -> MapTaskResult:
            async with semaphore:
                return await self._execute_map_task(item, index)

        tasks = [_bounded_map(item, i) for i, item in enumerate(processed_items)]
        map_results = list(await _asyncio.gather(*tasks, return_exceptions=True))

        final_map_results: List[MapTaskResult] = []
        for i, r in enumerate(map_results):
            if isinstance(r, Exception):
                final_map_results.append(MapTaskResult(
                    task_index=i, error=str(r), input_item=processed_items[i]
                ))
            else:
                final_map_results.append(r)

        result.map_duration_ms = (time.monotonic() - map_start) * 1000
        result.mapped_results = final_map_results

        successful_outputs = [r.output for r in final_map_results if r.success]
        failed_count = sum(1 for r in final_map_results if not r.success)
        result.successful_items = len(successful_outputs)
        result.failed_items = failed_count

        if failed_count > 0 and self._config.abort_on_map_failure:
            result.success = False
            result.total_duration_ms = (time.monotonic() - start_time) * 1000
            self._execution_count += 1
            self._last_result = result
            return result

        reduce_start = time.monotonic()
        try:
            if initial is not None and successful_outputs:
                reduced = initial
                for output in successful_outputs:
                    if self._reduce_fn:
                        if _asyncio.iscoroutinefunction(self._reduce_fn):
                            reduced = await self._reduce_fn([reduced, output])
                        else:
                            reduced = self._reduce_fn([reduced, output])
                result.reduced_result = reduced
            else:
                result.reduced_result = await self._execute_reduce(successful_outputs)
        except Exception as exc:
            logger.error("Reduce failed: %s", exc)
            result.success = False
            result.reduced_result = None
        result.reduce_duration_ms = (time.monotonic() - reduce_start) * 1000

        if self._post_reduce_fn and result.reduced_result is not None:
            try:
                result.reduced_result = self._post_reduce_fn(result.reduced_result)
            except Exception as exc:
                logger.warning("Post-reduce function failed: %s", exc)

        result.total_duration_ms = (time.monotonic() - start_time) * 1000
        self._execution_count += 1
        self._last_result = result

        logger.info(
            "MapReduce '%s' completed: %d/%d mapped, reduced=%s (%.1fms)",
            self.graph_id,
            result.successful_items,
            result.total_items,
            "ok" if result.success else "failed",
            result.total_duration_ms,
        )
        return result

    async def execute_parallel_reduce(
        self,
        items: List[Any],
        *,
        reduce_concurrency: int = 4,
    ) -> MapReduceResult:
        """Execute map-reduce with a tree-reduce pattern for large datasets.

        Splits mapped results into chunks and reduces each chunk in parallel,
        then reduces the chunk results.

        Args:
            items: Input items.
            reduce_concurrency: Number of parallel reduce workers.

        Returns:
            MapReduceResult.
        """
        map_result = await self.execute(items)
        if not map_result.success or not map_result.mapped_results:
            return map_result

        outputs = [r.output for r in map_result.mapped_results if r.success]
        if not outputs:
            return map_result

        chunks = [outputs[i:i + 50] for i in range(0, len(outputs), 50)]
        semaphore = asyncio.Semaphore(reduce_concurrency)

        async def _reduce_chunk(chunk: List[Any]) -> Any:
            async with semaphore:
                return await self._execute_reduce(chunk)

        chunk_results = await asyncio.gather(
            *[_reduce_chunk(c) for c in chunks], return_exceptions=True
        )
        valid_results = [r for r in chunk_results if not isinstance(r, Exception)]
        map_result.reduced_result = await self._execute_reduce(valid_results)
        return map_result

    def get_stats(self) -> Dict[str, Any]:
        """Return execution statistics."""
        return {
            "graph_id": self.graph_id,
            "name": self.name,
            "execution_count": self._execution_count,
            "last_result": self._last_result.to_dict() if self._last_result else None,
        }

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the configuration."""
        return {
            "graph_id": self.graph_id,
            "name": self._config.name,
            "description": self._config.description,
            "map_concurrency": self._config.map_concurrency,
            "timeout_seconds": self._config.timeout_seconds,
        }

    @classmethod
    def create(
        cls,
        graph_id: Optional[str] = None,
        *,
        name: str = "Unnamed MapReduce",
        **kwargs: Any,
    ) -> "MapReduceGraph":
        """Factory method to create a MapReduceGraph."""
        config = MapReduceConfig(
            graph_id=graph_id or f"mr-{uuid.uuid4().hex[:8]}",
            name=name,
            **kwargs,
        )
        return cls(config)

    @classmethod
    def from_functions(
        cls,
        graph_id: str,
        name: str,
        map_fn: Callable[[Any], Any],
        reduce_fn: Callable[[List[Any]], Any],
        **kwargs: Any,
    ) -> "MapReduceGraph":
        """Create a MapReduceGraph from map and reduce functions."""
        config = MapReduceConfig(graph_id=graph_id, name=name, **kwargs)
        instance = cls(config)
        instance.set_map_fn(map_fn)
        instance.set_reduce_fn(reduce_fn)
        return instance

    def __repr__(self) -> str:
        return (
            f"MapReduceGraph(id={self.graph_id!r}, name={self.name!r}, "
            f"executions={self._execution_count})"
        )
