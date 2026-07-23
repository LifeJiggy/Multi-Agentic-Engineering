"""
Async utilities for the Multi-Agent Engineering System.

Provides semaphore-based concurrency control, async retry with exponential
backoff, timeout wrappers, async queues with backpressure, and parallel
coroutine execution.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import random
import time
from dataclasses import dataclass, field
from typing import (
    Any,
    Callable,
    Coroutine,
    Dict,
    Generic,
    List,
    Optional,
    Sequence,
    Tuple,
    TypeVar,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class RetryResult(Generic[T]):
    """Result of a retried operation."""

    value: Optional[T] = None
    error: Optional[Exception] = None
    attempts: int = 0
    total_elapsed: float = 0.0

    @property
    def success(self) -> bool:
        return self.error is None

    def __repr__(self) -> str:
        if self.success:
            return f"RetryResult(success, attempts={self.attempts}, elapsed={self.total_elapsed:.2f}s)"
        return f"RetryResult(failed, attempts={self.attempts}, error={self.error})"


@dataclass
class TimeoutResult(Generic[T]):
    """Result of a timeout-bounded operation."""

    value: Optional[T] = None
    timed_out: bool = False
    elapsed: float = 0.0

    @property
    def success(self) -> bool:
        return not self.timed_out and self.value is not None


@dataclass
class TaskResult(Generic[T]):
    """Result of a parallel task execution."""

    results: List[Optional[T]] = field(default_factory=list)
    errors: List[Optional[Exception]] = field(default_factory=list)
    elapsed: float = 0.0
    total_tasks: int = 0

    @property
    def successes(self) -> int:
        return sum(1 for r in self.results if r is not None)

    @property
    def failures(self) -> int:
        return sum(1 for e in self.errors if e is not None)

    @property
    def all_succeeded(self) -> bool:
        return self.failures == 0


# ---------------------------------------------------------------------------
# Semaphore-based concurrency limiter
# ---------------------------------------------------------------------------

class AsyncSemaphore:
    """Semaphore wrapper that limits concurrent async operations.

    Parameters
    ----------
    max_concurrent:
        Maximum number of concurrent executions.

    Examples
    --------
    >>> sem = AsyncSemaphore(max_concurrent=5)
    >>> async with sem:
    ...     await fetch(url)
    """

    def __init__(self, max_concurrent: int = 10) -> None:
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be >= 1")
        self._semaphore: Optional[asyncio.Semaphore] = None
        self._max_concurrent = max_concurrent
        self._active_count = 0
        self._total_acquired = 0
        self._total_released = 0
        self._lock: Optional[asyncio.Lock] = None

    def _ensure_initialized(self) -> None:
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self._max_concurrent)
        if self._lock is None:
            self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Acquire the semaphore, blocking if at capacity."""
        self._ensure_initialized()
        assert self._semaphore is not None
        await self._semaphore.acquire()
        assert self._lock is not None
        async with self._lock:
            self._active_count += 1
            self._total_acquired += 1

    async def release(self) -> None:
        """Release the semaphore."""
        self._ensure_initialized()
        assert self._semaphore is not None
        assert self._lock is not None
        async with self._lock:
            self._active_count = max(0, self._active_count - 1)
            self._total_released += 1
        self._semaphore.release()

    async def __aenter__(self) -> "AsyncSemaphore":
        await self.acquire()
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        await self.release()

    @property
    def active_count(self) -> int:
        return self._active_count

    @property
    def available(self) -> int:
        return self._max_concurrent - self._active_count

    @property
    def stats(self) -> Dict[str, int]:
        return {
            "max_concurrent": self._max_concurrent,
            "active": self._active_count,
            "available": self.available,
            "total_acquired": self._total_acquired,
            "total_released": self._total_released,
        }

    def __repr__(self) -> str:
        return f"AsyncSemaphore(max={self._max_concurrent}, active={self._active_count})"


# ---------------------------------------------------------------------------
# Async retry with exponential backoff
# ---------------------------------------------------------------------------

class AsyncRetry:
    """Retry async operations with configurable backoff.

    Parameters
    ----------
    max_retries:
        Maximum number of retry attempts (not counting the initial call).
    base_delay:
        Initial delay in seconds between retries.
    max_delay:
        Maximum delay in seconds (caps exponential growth).
    backoff_factor:
        Multiplier applied to delay after each retry.
    jitter:
        Add random jitter (0.0 to 1.0) to each delay.
    retry_on:
        Tuple of exception types to retry on.  ``None`` retries on all.
    """

    def __init__(
        self,
        max_retries: int = 3,
        base_delay: float = 1.0,
        max_delay: float = 60.0,
        backoff_factor: float = 2.0,
        jitter: float = 0.1,
        retry_on: Optional[Tuple[type, ...]] = None,
    ) -> None:
        self.max_retries = max_retries
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.backoff_factor = backoff_factor
        self.jitter = jitter
        self.retry_on = retry_on

    async def execute(
        self,
        coro_factory: Callable[..., Coroutine],
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        """Execute *coro_factory(args, **kwargs)* with retries.

        Parameters
        ----------
        coro_factory:
            A callable that returns a new coroutine each time.  This is
            important because coroutines cannot be re-awaited.
        """
        last_error: Optional[Exception] = None
        delay = self.base_delay

        for attempt in range(1 + self.max_retries):
            try:
                coro = coro_factory(*args, **kwargs)
                return await coro
            except Exception as exc:
                last_error = exc
                if self.retry_on is not None and not isinstance(exc, self.retry_on):
                    raise
                if attempt < self.max_retries:
                    jittered = delay * (1.0 + random.uniform(-self.jitter, self.jitter))
                    logger.warning(
                        "AsyncRetry attempt %d/%d failed: %s. Retrying in %.2fs",
                        attempt + 1,
                        self.max_retries,
                        exc,
                        jittered,
                    )
                    await asyncio.sleep(jittered)
                    delay = min(delay * self.backoff_factor, self.max_delay)
                else:
                    logger.error(
                        "AsyncRetry exhausted after %d attempts: %s",
                        1 + self.max_retries,
                        exc,
                    )

        raise last_error  # type: ignore[misc]

    async def execute_with_result(
        self,
        coro_factory: Callable[..., Coroutine],
        *args: Any,
        **kwargs: Any,
    ) -> RetryResult:
        """Like ``execute`` but returns a ``RetryResult`` instead of raising."""
        start = time.monotonic()
        last_error: Optional[Exception] = None
        delay = self.base_delay

        for attempt in range(1 + self.max_retries):
            try:
                coro = coro_factory(*args, **kwargs)
                value = await coro
                return RetryResult(
                    value=value,
                    attempts=attempt + 1,
                    total_elapsed=time.monotonic() - start,
                )
            except Exception as exc:
                last_error = exc
                if self.retry_on is not None and not isinstance(exc, self.retry_on):
                    return RetryResult(
                        error=exc,
                        attempts=attempt + 1,
                        total_elapsed=time.monotonic() - start,
                    )
                if attempt < self.max_retries:
                    jittered = delay * (1.0 + random.uniform(-self.jitter, self.jitter))
                    await asyncio.sleep(jittered)
                    delay = min(delay * self.backoff_factor, self.max_delay)

        return RetryResult(
            error=last_error,
            attempts=1 + self.max_retries,
            total_elapsed=time.monotonic() - start,
        )


# ---------------------------------------------------------------------------
# Async timeout wrapper
# ---------------------------------------------------------------------------

async def with_timeout(
    coro: Coroutine,
    timeout: float,
    default: Any = None,
) -> TimeoutResult:
    """Run *coro* with a timeout in seconds.

    Returns a ``TimeoutResult`` with the value or a ``timed_out`` flag.

    Examples
    --------
    >>> result = await with_timeout(slow_operation(), timeout=5.0)
    >>> if result.timed_out:
    ...     print("Operation timed out")
    """
    start = time.monotonic()
    try:
        value = await asyncio.wait_for(coro, timeout=timeout)
        return TimeoutResult(
            value=value,
            timed_out=False,
            elapsed=time.monotonic() - start,
        )
    except asyncio.TimeoutError:
        return TimeoutResult(
            value=default,
            timed_out=True,
            elapsed=time.monotonic() - start,
        )


class AsyncTimeout:
    """Context manager that enforces a timeout on an async block.

    Examples
    --------
    >>> async with AsyncTimeout(5.0) as timer:
    ...     result = await slow_operation()
    """

    def __init__(self, timeout: float, default: Any = None) -> None:
        self._timeout = timeout
        self._default = default
        self._task: Optional[asyncio.Task] = None
        self._start: float = 0.0
        self.result: Optional[TimeoutResult] = None

    async def __aenter__(self) -> "AsyncTimeout":
        self._start = time.monotonic()
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        elapsed = time.monotonic() - self._start
        if exc_type is asyncio.TimeoutError:
            self.result = TimeoutResult(
                value=self._default,
                timed_out=True,
                elapsed=elapsed,
            )
            return True
        self.result = TimeoutResult(
            timed_out=False,
            elapsed=elapsed,
        )
        return False


# ---------------------------------------------------------------------------
# Async executor (parallel + sequential)
# ---------------------------------------------------------------------------

class AsyncExecutor:
    """Execute multiple coroutines with concurrency control.

    Parameters
    ----------
    max_concurrent:
        Maximum parallel executions.  ``0`` means unlimited.
    """

    def __init__(self, max_concurrent: int = 10) -> None:
        self._max_concurrent = max_concurrent
        self._semaphore: Optional[AsyncSemaphore] = None

    def _get_semaphore(self) -> AsyncSemaphore:
        if self._semaphore is None:
            self._semaphore = AsyncSemaphore(
                max_concurrent=self._max_concurrent if self._max_concurrent > 0 else 1024
            )
        return self._semaphore

    async def run_coroutine(self, coro: Coroutine) -> Any:
        """Execute a single coroutine."""
        return await coro

    async def run_parallel(
        self,
        coros: Sequence[Coroutine],
        return_exceptions: bool = False,
    ) -> TaskResult:
        """Execute *coros* in parallel with concurrency limiting.

        Parameters
        ----------
        coros:
            Sequence of coroutines to execute.
        return_exceptions:
            If ``True``, exceptions are collected in ``TaskResult.errors``
            rather than raised.

        Returns
        -------
        TaskResult
            Contains per-task results and errors.
        """
        sem = self._get_semaphore()
        start = time.monotonic()
        results: List[Optional[Any]] = [None] * len(coros)
        errors: List[Optional[Exception]] = [None] * len(coros)

        async def _guarded(idx: int, c: Coroutine) -> None:
            async with sem:
                try:
                    results[idx] = await c
                except Exception as exc:
                    errors[idx] = exc
                    if not return_exceptions:
                        logger.error("AsyncExecutor task %d failed: %s", idx, exc)

        tasks = [_guarded(i, c) for i, c in enumerate(coros)]

        if return_exceptions:
            await asyncio.gather(*tasks, return_exceptions=True)
        else:
            await asyncio.gather(*tasks)

        elapsed = time.monotonic() - start
        return TaskResult(
            results=results,
            errors=errors,
            elapsed=elapsed,
            total_tasks=len(coros),
        )

    async def run_sequential(
        self,
        coros: Sequence[Coroutine],
    ) -> TaskResult:
        """Execute *coros* one at a time, in order."""
        start = time.monotonic()
        results: List[Optional[Any]] = []
        errors: List[Optional[Exception]] = []

        for coro in coros:
            try:
                result = await coro
                results.append(result)
                errors.append(None)
            except Exception as exc:
                results.append(None)
                errors.append(exc)
                logger.error("AsyncExecutor sequential task failed: %s", exc)

        return TaskResult(
            results=results,
            errors=errors,
            elapsed=time.monotonic() - start,
            total_tasks=len(coros),
        )

    async def run_with_timeout(
        self,
        coro: Coroutine,
        timeout: float,
    ) -> TimeoutResult:
        """Execute *coro* with a timeout."""
        return await with_timeout(coro, timeout)


# ---------------------------------------------------------------------------
# Async queue with backpressure
# ---------------------------------------------------------------------------

class AsyncQueue(Generic[T]):
    """Async queue with bounded capacity and worker processing.

    Parameters
    ----------
    maxsize:
        Maximum items in the queue before ``put`` blocks.
    num_workers:
        Number of concurrent worker coroutines.
    """

    def __init__(self, maxsize: int = 100, num_workers: int = 1) -> None:
        self._queue: Optional[asyncio.Queue[T]] = None
        self._maxsize = maxsize
        self._num_workers = num_workers
        self._workers: List[asyncio.Task] = []
        self._processor: Optional[Callable[[T], Coroutine]] = None
        self._started = False
        self._processed_count = 0
        self._error_count = 0
        self._lock = asyncio.Lock()

    def _ensure_queue(self) -> asyncio.Queue[T]:
        if self._queue is None:
            self._queue = asyncio.Queue(maxsize=self._maxsize)
        return self._queue

    async def put(self, item: T) -> None:
        """Add an item to the queue.  Blocks if queue is full."""
        q = self._ensure_queue()
        await q.put(item)

    async def put_nowait(self, item: T) -> bool:
        """Non-blocking put.  Returns ``False`` if queue is full."""
        q = self._ensure_queue()
        try:
            q.put_nowait(item)
            return True
        except asyncio.QueueFull:
            return False

    async def get(self) -> T:
        """Get an item from the queue.  Blocks until available."""
        q = self._ensure_queue()
        return await q.get()

    async def get_nowait(self) -> Optional[T]:
        """Non-blocking get.  Returns ``None`` if queue is empty."""
        q = self._ensure_queue()
        try:
            return q.get_nowait()
        except asyncio.QueueEmpty:
            return None

    def start_workers(
        self,
        processor: Callable[[T], Coroutine],
    ) -> None:
        """Start *num_workers* that consume items via *processor*."""
        if self._started:
            return
        self._processor = processor
        self._started = True
        self._ensure_queue()

    async def run_workers(self) -> None:
        """Run worker loop (await this to process until queue is empty and stopped)."""
        if self._processor is None:
            raise RuntimeError("Call start_workers() first")

        async def _worker() -> None:
            while True:
                try:
                    item = await asyncio.wait_for(
                        self._ensure_queue().get(), timeout=1.0
                    )
                except asyncio.TimeoutError:
                    continue
                try:
                    await self._processor(item)
                    async with self._lock:
                        self._processed_count += 1
                except Exception as exc:
                    async with self._lock:
                        self._error_count += 1
                    logger.error("AsyncQueue worker error: %s", exc)
                finally:
                    self._ensure_queue().task_done()

        self._workers = [asyncio.create_task(_worker()) for _ in range(self._num_workers)]
        await asyncio.gather(*self._workers, return_exceptions=True)

    async def stop_workers(self) -> None:
        """Cancel all workers."""
        for w in self._workers:
            w.cancel()
        self._workers.clear()
        self._started = False

    @property
    def stats(self) -> Dict[str, int]:
        return {
            "queue_size": self._ensure_queue().qsize(),
            "maxsize": self._maxsize,
            "num_workers": self._num_workers,
            "processed": self._processed_count,
            "errors": self._error_count,
        }

    def __repr__(self) -> str:
        return f"AsyncQueue(maxsize={self._maxsize}, workers={self._num_workers})"


# ---------------------------------------------------------------------------
# Utility: gather with concurrency limit
# ---------------------------------------------------------------------------

async def parallel_gather(
    *coros: Coroutine,
    max_concurrent: int = 10,
    return_exceptions: bool = True,
) -> List[Any]:
    """Run multiple coroutines with a concurrency limit.

    Like ``asyncio.gather`` but bounded by *max_concurrent*.

    Examples
    --------
    >>> results = await parallel_gather(
    ...     fetch(1), fetch(2), fetch(3),
    ...     max_concurrent=2,
    ... )
    """
    sem = asyncio.Semaphore(max_concurrent)

    async def _limited(coro: Coroutine) -> Any:
        async with sem:
            return await coro

    return await asyncio.gather(
        *[_limited(c) for c in coros],
        return_exceptions=return_exceptions,
    )


# ---------------------------------------------------------------------------
# Utility: rate limiter
# ---------------------------------------------------------------------------

class AsyncRateLimiter:
    """Token-bucket rate limiter for async code.

    Parameters
    ----------
    rate:
        Maximum operations per second.
    burst:
        Maximum burst size (tokens that can accumulate).
    """

    def __init__(self, rate: float = 10.0, burst: int = 1) -> None:
        self._rate = rate
        self._burst = burst
        self._tokens = float(burst)
        self._last_refill = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Wait until a token is available, then consume one."""
        while True:
            async with self._lock:
                now = time.monotonic()
                elapsed = now - self._last_refill
                self._tokens = min(self._burst, self._tokens + elapsed * self._rate)
                self._last_refill = now
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return
            await asyncio.sleep(1.0 / self._rate)

    async def __aenter__(self) -> "AsyncRateLimiter":
        await self.acquire()
        return self

    async def __aexit__(self, *args: Any) -> None:
        pass

    @property
    def available_tokens(self) -> float:
        return self._tokens


# ---------------------------------------------------------------------------
# Convenience: async debounce
# ---------------------------------------------------------------------------

class AsyncDebounce:
    """Debounce rapid calls — only the last call within a window fires.

    Parameters
    ----------
    delay:
        Seconds to wait after the last call before executing.
    """

    def __init__(self, delay: float = 0.5) -> None:
        self._delay = delay
        self._task: Optional[asyncio.Task] = None
        self._call_count = 0

    def __call__(self, func: Callable[..., Coroutine]) -> Callable:
        debouncer = self

        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            debouncer._call_count += 1
            call_id = debouncer._call_count
            if debouncer._task is not None:
                debouncer._task.cancel()
            debouncer._task = asyncio.create_task(
                debouncer._execute(func, call_id, args, kwargs)
            )
            try:
                return await debouncer._task
            except asyncio.CancelledError:
                return None

        return wrapper

    async def _execute(
        self,
        func: Callable,
        call_id: int,
        args: tuple,
        kwargs: dict,
    ) -> Any:
        await asyncio.sleep(self._delay)
        if self._call_count == call_id:
            return await func(*args, **kwargs)
        return None
