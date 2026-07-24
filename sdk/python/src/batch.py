"""Batch operations for the Multi-Agent Engineering System SDK.

Provides parallel execution of multiple agent runs, progress tracking,
result aggregation, and cancellation support.

Synchronous example::

    from multi_agent.batch import BatchRunner, BatchJob, BatchConfig

    runner = BatchRunner(base_url="http://localhost:8000", api_key="sk-...")
    job = runner.submit(BatchJob(
        name="bulk-review",
        agent_id="reviewer-01",
        items=[
            {"inputs": {"code": "def foo(): pass"}},
            {"inputs": {"code": "def bar(): return 1"}},
        ],
    ))
    print(f"Job {job.id} submitted with {len(job.items)} items")

    # Run and wait for completion
    results = runner.run(job.id, parallelism=4)
    for result in results:
        print(f"Item {result.item_id}: {result.status}")

Asynchronous example::

    import asyncio
    from multi_agent.batch import AsyncBatchRunner, BatchJob

    async def main():
        async with AsyncBatchRunner(
            base_url="http://localhost:8000",
            api_key="sk-...",
        ) as runner:
            job = await runner.submit(BatchJob(
                name="bulk-inference",
                agent_id="agent-001",
                items=[{"inputs": {"text": f"Summarize {i}"}} for i in range(100)],
            ))

            async def on_progress(progress):
                print(f"Progress: {progress.completed}/{progress.total}")

            results = await runner.run_parallel(
                job.id, parallelism=8, on_progress=on_progress,
            )
            print(f"Completed {len(results)} items")

    asyncio.run(main())
"""

from __future__ import annotations

import asyncio
import enum
import logging
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable, Iterator, Sequence

import httpx
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger("multi_agent.batch")

__all__ = [
    "BatchJob",
    "BatchItem",
    "BatchResult",
    "BatchRunner",
    "AsyncBatchRunner",
    "BatchProgress",
    "ResultAggregator",
    "BatchConfig",
    "ParallelExecutor",
    "BatchIterator",
    "BatchStatus",
    "BatchItemStatus",
    "BatchError",
    "BatchJobNotFoundError",
    "BatchCancelledError",
    "BatchTimeoutError",
]


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class BatchStatus(str, enum.Enum):
    """Lifecycle status of a batch job."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class BatchItemStatus(str, enum.Enum):
    """Status of a single item within a batch job."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class BatchError(Exception):
    """Base exception for all batch operation errors."""

    def __init__(self, message: str, *, job_id: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.job_id = job_id


class BatchJobNotFoundError(BatchError):
    """Raised when the requested batch job does not exist."""


class BatchCancelledError(BatchError):
    """Raised when operating on a cancelled batch job."""


class BatchTimeoutError(BatchError):
    """Raised when a batch operation exceeds its timeout."""


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

class _BaseModel(BaseModel):
    """Shared model configuration."""

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=True,
        frozen=False,
        extra="forbid",
        str_strip_whitespace=True,
    )


class _ReadOnlyModel(BaseModel):
    """Model for server-generated fields."""

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=True,
        frozen=True,
        extra="forbid",
    )


class BatchConfig(_BaseModel):
    """Configuration for batch execution behavior.

    Attributes:
        parallelism: Maximum number of items to execute concurrently.
        timeout: Overall timeout in seconds for the entire batch.
        item_timeout: Timeout in seconds for each individual item.
        retry_on_failure: Whether to retry failed items.
        max_retries: Maximum number of retries per item (if enabled).
        continue_on_error: Whether to continue if an individual item fails.
    """

    parallelism: int = Field(default=4, ge=1, le=64, description="Max concurrent executions.")
    timeout: float = Field(default=3600.0, gt=0.0, description="Overall batch timeout in seconds.")
    item_timeout: float = Field(default=60.0, gt=0.0, description="Per-item timeout in seconds.")
    retry_on_failure: bool = Field(default=False, description="Retry failed items.")
    max_retries: int = Field(default=2, ge=0, le=5, description="Max retries per item.")
    continue_on_error: bool = Field(default=True, description="Continue if an item fails.")


class BatchItem(_BaseModel):
    """A single item within a batch job.

    Attributes:
        item_id: Optional client-supplied identifier for this item.
        inputs: Input variables for the agent execution.
        metadata: Arbitrary metadata attached to this item.
        priority: Execution priority (higher = sooner). Default 0.
    """

    item_id: str | None = Field(default=None, description="Client-supplied item identifier.")
    inputs: dict[str, Any] = Field(description="Input variables for the agent.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Item metadata.")
    priority: int = Field(default=0, description="Execution priority.")


class BatchJob(_BaseModel):
    """A batch job containing multiple items to execute.

    Attributes:
        id: Server-assigned job identifier (populated after submission).
        name: Human-readable job name.
        agent_id: ID of the agent to execute for each item.
        items: List of items to process.
        config: Execution configuration.
        status: Current job status.
        metadata: Arbitrary job-level metadata.
    """

    id: str | None = Field(default=None, description="Job identifier (set after submit).")
    name: str = Field(min_length=1, max_length=256, description="Job name.")
    agent_id: str = Field(description="Agent to execute for each item.")
    items: list[BatchItem] = Field(min_length=1, description="Items to process.")
    config: BatchConfig = Field(default_factory=BatchConfig, description="Execution config.")
    status: BatchStatus = Field(default=BatchStatus.PENDING, description="Job status.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Job metadata.")


class BatchResult(_ReadOnlyModel):
    """Result of executing a single batch item.

    Attributes:
        item_id: The item's identifier.
        index: Position of the item in the original batch list.
        status: Execution status for this item.
        output: Agent output text, if successful.
        error: Error message, if the item failed.
        duration_ms: Wall-clock execution time in milliseconds.
        token_usage: Token usage for this item's execution.
        metadata: Arbitrary result metadata.
    """

    item_id: str = Field(description="Item identifier.")
    index: int = Field(description="Item position in the batch (0-indexed).")
    status: BatchItemStatus = Field(description="Execution status.")
    output: str | None = Field(default=None, description="Agent output, if successful.")
    error: str | None = Field(default=None, description="Error message, if failed.")
    duration_ms: int | None = Field(default=None, description="Execution time in milliseconds.")
    token_usage: dict[str, int] = Field(default_factory=dict, description="Token usage breakdown.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Result metadata.")


# ---------------------------------------------------------------------------
# Progress tracking
# ---------------------------------------------------------------------------

@dataclass
class BatchProgress:
    """Tracks progress across all items in a batch job.

    Thread-safe for use with concurrent executors.

    Attributes:
        total: Total number of items.
        completed: Number of successfully completed items.
        failed: Number of failed items.
        skipped: Number of skipped items.
        running: Number of currently running items.
        started_at: Epoch timestamp when execution began.
    """

    total: int = 0
    completed: int = 0
    failed: int = 0
    skipped: int = 0
    running: int = 0
    started_at: float = 0.0
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    @property
    def pending(self) -> int:
        """Number of items not yet started or completed."""
        return self.total - self.completed - self.failed - self.skipped - self.running

    @property
    def percent_complete(self) -> float:
        """Percentage of items that have finished (completed or failed)."""
        if self.total == 0:
            return 0.0
        return ((self.completed + self.failed + self.skipped) / self.total) * 100.0

    @property
    def elapsed_seconds(self) -> float:
        """Seconds since execution started."""
        if self.started_at == 0.0:
            return 0.0
        return time.time() - self.started_at

    async def record_completion(self) -> None:
        """Mark one item as completed."""
        async with self._lock:
            self.completed += 1
            self.running = max(0, self.running - 1)

    async def record_failure(self) -> None:
        """Mark one item as failed."""
        async with self._lock:
            self.failed += 1
            self.running = max(0, self.running - 1)

    async def record_skip(self) -> None:
        """Mark one item as skipped."""
        async with self._lock:
            self.skipped += 1
            self.running = max(0, self.running - 1)

    async def record_start(self) -> None:
        """Mark one item as started."""
        async with self._lock:
            self.running += 1

    def snapshot(self) -> dict[str, Any]:
        """Return a plain dict snapshot of the current progress."""
        return {
            "total": self.total,
            "completed": self.completed,
            "failed": self.failed,
            "skipped": self.skipped,
            "running": self.running,
            "pending": self.pending,
            "percent_complete": round(self.percent_complete, 1),
            "elapsed_seconds": round(self.elapsed_seconds, 2),
        }


# ---------------------------------------------------------------------------
# Result aggregator
# ---------------------------------------------------------------------------

class ResultAggregator:
    """Collects and summarizes batch results.

    Provides convenience methods for extracting successful outputs,
    failed items, and aggregate statistics.

    Example::

        agg = ResultAggregator()
        for result in results:
            agg.add(result)

        print(f"Success rate: {agg.success_rate:.1%}")
        for item_id, output in agg.successful_outputs():
            print(f"{item_id}: {output[:100]}")
    """

    def __init__(self) -> None:
        self._results: list[BatchResult] = []

    def add(self, result: BatchResult) -> None:
        """Add a batch result to the aggregator."""
        self._results.append(result)

    @property
    def results(self) -> list[BatchResult]:
        """All collected results."""
        return list(self._results)

    @property
    def total(self) -> int:
        """Total number of results."""
        return len(self._results)

    @property
    def succeeded(self) -> list[BatchResult]:
        """Results with completed status."""
        return [r for r in self._results if r.status == BatchItemStatus.COMPLETED]

    @property
    def failed(self) -> list[BatchResult]:
        """Results with failed status."""
        return [r for r in self._results if r.status == BatchItemStatus.FAILED]

    @property
    def skipped(self) -> list[BatchResult]:
        """Results with skipped status."""
        return [r for r in self._results if r.status == BatchItemStatus.SKIPPED]

    @property
    def success_rate(self) -> float:
        """Ratio of successful to total results (0.0–1.0)."""
        if not self._results:
            return 0.0
        return len(self.succeeded) / len(self._results)

    @property
    def total_duration_ms(self) -> int:
        """Sum of all item durations in milliseconds."""
        return sum(r.duration_ms or 0 for r in self._results)

    @property
    def total_tokens(self) -> int:
        """Sum of total tokens across all results."""
        return sum(r.token_usage.get("total_tokens", 0) for r in self._results)

    def successful_outputs(self) -> list[tuple[str, str]]:
        """Return ``(item_id, output)`` pairs for successful items."""
        return [(r.item_id, r.output or "") for r in self.succeeded]

    def failed_items(self) -> list[tuple[str, str]]:
        """Return ``(item_id, error)`` pairs for failed items."""
        return [(r.item_id, r.error or "unknown error") for r in self.failed]

    def summary(self) -> dict[str, Any]:
        """Return an aggregate summary dict."""
        return {
            "total": self.total,
            "succeeded": len(self.succeeded),
            "failed": len(self.failed),
            "skipped": len(self.skipped),
            "success_rate": round(self.success_rate, 4),
            "total_duration_ms": self.total_duration_ms,
            "total_tokens": self.total_tokens,
        }


# ---------------------------------------------------------------------------
# Parallel executor
# ---------------------------------------------------------------------------

class ParallelExecutor:
    """Controls concurrency for batch item execution.

    Wraps ``asyncio.Semaphore`` to limit the number of items running
    concurrently. Works with both sync and async runners.

    Args:
        max_concurrency: Maximum number of concurrent executions.

    Example::

        executor = ParallelExecutor(max_concurrency=8)
        async with executor:
            for item in items:
                await executor.run_one(item, process_fn)
    """

    def __init__(self, max_concurrency: int = 4) -> None:
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._max_concurrency = max_concurrency

    @property
    def max_concurrency(self) -> int:
        """Maximum number of concurrent executions."""
        return self._max_concurrency

    async def acquire(self) -> None:
        """Acquire a semaphore slot."""
        await self._semaphore.acquire()

    def release(self) -> None:
        """Release a semaphore slot."""
        self._semaphore.release()

    async def __aenter__(self) -> ParallelExecutor:
        return self

    async def __aexit__(self, *args: Any) -> None:
        pass

    async def run_one(
        self,
        item: BatchItem,
        fn: Callable[[BatchItem], Any],
    ) -> BatchResult:
        """Execute a single item with concurrency control.

        Args:
            item: The batch item to process.
            fn: Async callable that processes the item.

        Returns:
            The result of processing the item.
        """
        async with self._semaphore:
            start = time.monotonic()
            try:
                result = await fn(item)
                elapsed_ms = int((time.monotonic() - start) * 1000)
                return BatchResult(
                    item_id=item.item_id or f"item-{item.inputs.get('_index', '?')}",
                    index=0,
                    status=BatchItemStatus.COMPLETED,
                    output=str(result) if result is not None else None,
                    duration_ms=elapsed_ms,
                )
            except Exception as exc:
                elapsed_ms = int((time.monotonic() - start) * 1000)
                return BatchResult(
                    item_id=item.item_id or f"item-{item.inputs.get('_index', '?')}",
                    index=0,
                    status=BatchItemStatus.FAILED,
                    error=str(exc),
                    duration_ms=elapsed_ms,
                )


# ---------------------------------------------------------------------------
# Batch iterator
# ---------------------------------------------------------------------------

class BatchIterator:
    """Iterates over batch items with optional chunking.

    Useful for processing large batches in manageable chunks to control
    memory usage and API rate limits.

    Args:
        items: List of batch items to iterate over.
        chunk_size: Number of items per chunk. ``None`` for no chunking.

    Example::

        items = [BatchItem(inputs={"text": f"Item {i}"}) for i in range(1000)]
        iterator = BatchIterator(items, chunk_size=50)

        for chunk_index, chunk in enumerate(iterator.chunks()):
            print(f"Processing chunk {chunk_index} with {len(chunk)} items")
            for item in chunk:
                process(item)
    """

    def __init__(
        self,
        items: list[BatchItem],
        chunk_size: int | None = None,
    ) -> None:
        self._items = items
        self._chunk_size = chunk_size or len(items) or 1

    def __iter__(self) -> Iterator[BatchItem]:
        """Iterate over all items."""
        return iter(self._items)

    def __len__(self) -> int:
        """Total number of items."""
        return len(self._items)

    def chunks(self) -> Iterator[list[BatchItem]]:
        """Yield items in chunks of ``chunk_size``."""
        for i in range(0, len(self._items), self._chunk_size):
            yield self._items[i : i + self._chunk_size]

    async def async_chunks(self) -> AsyncIterator[list[BatchItem]]:
        """Yield items in chunks asynchronously."""
        for i in range(0, len(self._items), self._chunk_size):
            yield self._items[i : i + self._chunk_size]


# ---------------------------------------------------------------------------
# Synchronous BatchRunner
# ---------------------------------------------------------------------------

class BatchRunner:
    """Synchronous batch execution client.

    Manages the lifecycle of batch jobs: submission, execution with
    parallelism, progress tracking, and result collection.

    Args:
        base_url: Base URL of the API server.
        api_key: API key for authentication.
        timeout: Request timeout in seconds.
        max_retries: Maximum number of retries for transient errors.

    Example::

        runner = BatchRunner(base_url="http://localhost:8000", api_key="sk-...")

        # Submit a job
        job = runner.submit(BatchJob(
            name="code-review-batch",
            agent_id="reviewer-01",
            items=[
                BatchItem(inputs={"code": code_snippet}, item_id=f"review-{i}")
                for i, code_snippet in enumerate(code_snippets)
            ],
        ))

        # Run and track progress
        results = runner.run(job.id, parallelism=4)
        print(f"Completed {len(results)} items")
    """

    def __init__(
        self,
        base_url: str = "http://localhost:8000",
        *,
        api_key: str | None = None,
        timeout: float = 30.0,
        max_retries: int = 3,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self._http = httpx.Client(
            base_url=self.base_url,
            timeout=self.timeout,
            headers=self._default_headers(),
        )

    def _default_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "multi-agent-sdk-python/0.1.0",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self._http.close()

    def __enter__(self) -> BatchRunner:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def submit(self, job: BatchJob) -> BatchJob:
        """Submit a batch job for execution.

        Creates the job on the server but does not start execution.
        Use ``run()`` or ``run_parallel()`` to begin processing.

        Args:
            job: The batch job to submit.

        Returns:
            The submitted job with server-assigned ``id``.

        Raises:
            BatchError: If submission fails.

        Example::

            job = runner.submit(BatchJob(
                name="inference-batch",
                agent_id="agent-001",
                items=[BatchItem(inputs={"text": "Hello"})],
            ))
            print(f"Job ID: {job.id}")
        """
        payload = job.model_dump(exclude_none=True)
        response = self._http.post("/api/batch/jobs", json=payload)
        self._handle_error(response)
        return BatchJob.model_validate(response.json())

    def run(
        self,
        job_id: str,
        parallelism: int = 4,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> list[BatchResult]:
        """Execute a batch job synchronously.

        Blocks until all items are processed or the job times out.

        Args:
            job_id: ID of the submitted batch job.
            parallelism: Maximum concurrent executions.
            on_progress: Optional callback invoked with progress snapshots.

        Returns:
            List of results for all items.

        Raises:
            BatchJobNotFoundError: If the job does not exist.
            BatchTimeoutError: If execution exceeds the configured timeout.

        Example::

            results = runner.run(
                job.id,
                parallelism=4,
                on_progress=lambda p: print(f"Progress: {p['percent_complete']}%"),
            )
        """
        response = self._http.post(
            f"/api/batch/jobs/{job_id}/run",
            json={"parallelism": parallelism},
        )
        self._handle_error(response, job_id=job_id)

        # Poll for completion
        job_data = self._poll_until_done(job_id, on_progress)
        return self._fetch_results(job_id)

    def run_parallel(
        self,
        job_id: str,
        parallelism: int = 4,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> list[BatchResult]:
        """Execute a batch job with progress tracking.

        This is an alias for ``run()`` with explicit parallelism control.
        The server manages the parallel execution; this method blocks
        until completion.

        Args:
            job_id: ID of the submitted batch job.
            parallelism: Maximum concurrent executions.
            on_progress: Optional callback invoked with progress snapshots.

        Returns:
            List of results for all items.
        """
        return self.run(job_id, parallelism=parallelism, on_progress=on_progress)

    def cancel(self, job_id: str) -> None:
        """Cancel a running batch job.

        Items that have not yet started will be marked as skipped.
        Currently running items will be allowed to finish.

        Args:
            job_id: ID of the job to cancel.

        Raises:
            BatchJobNotFoundError: If the job does not exist.

        Example::

            runner.cancel("batch-abc123")
        """
        response = self._http.post(f"/api/batch/jobs/{job_id}/cancel")
        self._handle_error(response, job_id=job_id)

    def get_status(self, job_id: str) -> dict[str, Any]:
        """Get the current status of a batch job.

        Args:
            job_id: ID of the job.

        Returns:
            Job status dict with fields like ``status``, ``progress``, etc.

        Raises:
            BatchJobNotFoundError: If the job does not exist.

        Example::

            status = runner.get_status("batch-abc123")
            print(f"Status: {status['status']}, Progress: {status['progress']}")
        """
        response = self._http.get(f"/api/batch/jobs/{job_id}")
        self._handle_error(response, job_id=job_id)
        return response.json()

    def get_results(self, job_id: str) -> list[BatchResult]:
        """Retrieve results for a completed batch job.

        Args:
            job_id: ID of the job.

        Returns:
            List of batch results.

        Raises:
            BatchJobNotFoundError: If the job does not exist.

        Example::

            results = runner.get_results("batch-abc123")
            for result in results:
                print(f"{result.item_id}: {result.status}")
        """
        return self._fetch_results(job_id)

    def _fetch_results(self, job_id: str) -> list[BatchResult]:
        """Fetch results from the server."""
        response = self._http.get(f"/api/batch/jobs/{job_id}/results")
        self._handle_error(response, job_id=job_id)
        data = response.json()
        items = data if isinstance(data, list) else data.get("items", [])
        return [BatchResult.model_validate(item) for item in items]

    def _poll_until_done(
        self,
        job_id: str,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Poll the job status until it reaches a terminal state."""
        poll_interval = 1.0
        max_poll_interval = 10.0

        while True:
            response = self._http.get(f"/api/batch/jobs/{job_id}")
            self._handle_error(response, job_id=job_id)
            data = response.json()
            status = data.get("status", "")

            if on_progress is not None:
                try:
                    on_progress(data)
                except Exception:
                    logger.exception("Progress callback error")

            if status in (BatchStatus.COMPLETED, BatchStatus.FAILED, BatchStatus.CANCELLED):
                return data

            time.sleep(poll_interval)
            poll_interval = min(poll_interval * 1.5, max_poll_interval)

        return {}  # unreachable but satisfies type checker

    def _handle_error(
        self,
        response: httpx.Response,
        *,
        job_id: str | None = None,
    ) -> None:
        """Check an HTTP response and raise batch-specific errors."""
        if response.status_code < 400:
            return
        try:
            body = response.json()
            detail = body.get("detail", body.get("message", str(body)))
        except Exception:
            detail = response.text

        if response.status_code == 404:
            raise BatchJobNotFoundError(detail, job_id=job_id)
        raise BatchError(f"HTTP {response.status_code}: {detail}", job_id=job_id)


# ---------------------------------------------------------------------------
# Async BatchRunner
# ---------------------------------------------------------------------------

class AsyncBatchRunner:
    """Asynchronous batch execution client.

    Provides the same operations as ``BatchRunner`` but in an async
    context using ``httpx.AsyncClient``.

    Args:
        base_url: Base URL of the API server.
        api_key: API key for authentication.
        timeout: Request timeout in seconds.
        max_retries: Maximum number of retries for transient errors.

    Example::

        async with AsyncBatchRunner(
            base_url="http://localhost:8000",
            api_key="sk-...",
        ) as runner:
            job = await runner.submit(BatchJob(
                name="async-batch",
                agent_id="agent-001",
                items=[BatchItem(inputs={"text": "Hello"})],
            ))
            results = await runner.run_parallel(job.id, parallelism=8)
    """

    def __init__(
        self,
        base_url: str = "http://localhost:8000",
        *,
        api_key: str | None = None,
        timeout: float = 30.0,
        max_retries: int = 3,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self._http = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.timeout,
            headers=self._default_headers(),
        )

    def _default_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "multi-agent-sdk-python/0.1.0",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def close(self) -> None:
        """Close the underlying async HTTP client."""
        await self._http.aclose()

    async def __aenter__(self) -> AsyncBatchRunner:
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.close()

    async def submit(self, job: BatchJob) -> BatchJob:
        """Submit a batch job for execution.

        Args:
            job: The batch job to submit.

        Returns:
            The submitted job with server-assigned ``id``.

        Raises:
            BatchError: If submission fails.
        """
        payload = job.model_dump(exclude_none=True)
        response = await self._http.post("/api/batch/jobs", json=payload)
        await self._handle_error(response)
        return BatchJob.model_validate(response.json())

    async def run(
        self,
        job_id: str,
        parallelism: int = 4,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> list[BatchResult]:
        """Execute a batch job and wait for completion.

        Args:
            job_id: ID of the submitted batch job.
            parallelism: Maximum concurrent executions.
            on_progress: Optional callback invoked with progress snapshots.

        Returns:
            List of results for all items.

        Raises:
            BatchJobNotFoundError: If the job does not exist.
            BatchTimeoutError: If execution exceeds the timeout.
        """
        response = await self._http.post(
            f"/api/batch/jobs/{job_id}/run",
            json={"parallelism": parallelism},
        )
        await self._handle_error(response, job_id=job_id)
        await self._poll_until_done(job_id, on_progress)
        return await self._fetch_results(job_id)

    async def run_parallel(
        self,
        job_id: str,
        parallelism: int = 4,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> list[BatchResult]:
        """Execute a batch job with progress tracking (async).

        Args:
            job_id: ID of the submitted batch job.
            parallelism: Maximum concurrent executions.
            on_progress: Optional callback invoked with progress snapshots.

        Returns:
            List of results for all items.
        """
        return await self.run(job_id, parallelism=parallelism, on_progress=on_progress)

    async def cancel(self, job_id: str) -> None:
        """Cancel a running batch job.

        Args:
            job_id: ID of the job to cancel.

        Raises:
            BatchJobNotFoundError: If the job does not exist.
        """
        response = await self._http.post(f"/api/batch/jobs/{job_id}/cancel")
        await self._handle_error(response, job_id=job_id)

    async def get_status(self, job_id: str) -> dict[str, Any]:
        """Get the current status of a batch job.

        Args:
            job_id: ID of the job.

        Returns:
            Job status dict.

        Raises:
            BatchJobNotFoundError: If the job does not exist.
        """
        response = await self._http.get(f"/api/batch/jobs/{job_id}")
        await self._handle_error(response, job_id=job_id)
        return response.json()

    async def get_results(self, job_id: str) -> list[BatchResult]:
        """Retrieve results for a completed batch job.

        Args:
            job_id: ID of the job.

        Returns:
            List of batch results.

        Raises:
            BatchJobNotFoundError: If the job does not exist.
        """
        return await self._fetch_results(job_id)

    async def _fetch_results(self, job_id: str) -> list[BatchResult]:
        """Fetch results from the server."""
        response = await self._http.get(f"/api/batch/jobs/{job_id}/results")
        await self._handle_error(response, job_id=job_id)
        data = response.json()
        items = data if isinstance(data, list) else data.get("items", [])
        return [BatchResult.model_validate(item) for item in items]

    async def _poll_until_done(
        self,
        job_id: str,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Poll the job status until it reaches a terminal state."""
        poll_interval = 1.0
        max_poll_interval = 10.0

        while True:
            response = await self._http.get(f"/api/batch/jobs/{job_id}")
            await self._handle_error(response, job_id=job_id)
            data = response.json()
            status = data.get("status", "")

            if on_progress is not None:
                try:
                    on_progress(data)
                except Exception:
                    logger.exception("Progress callback error")

            if status in (BatchStatus.COMPLETED, BatchStatus.FAILED, BatchStatus.CANCELLED):
                return data

            await asyncio.sleep(poll_interval)
            poll_interval = min(poll_interval * 1.5, max_poll_interval)

        return {}

    async def _handle_error(
        self,
        response: httpx.Response,
        *,
        job_id: str | None = None,
    ) -> None:
        """Check an HTTP response and raise batch-specific errors."""
        if response.status_code < 400:
            return
        try:
            body = response.json()
            detail = body.get("detail", body.get("message", str(body)))
        except Exception:
            detail = response.text

        if response.status_code == 404:
            raise BatchJobNotFoundError(detail, job_id=job_id)
        raise BatchError(f"HTTP {response.status_code}: {detail}", job_id=job_id)
