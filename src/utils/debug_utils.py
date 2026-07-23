"""
Debug and profiling utilities for the Multi-Agent Engineering System.

Provides execution timing, function profiling, memory profiling, execution
tracing, performance counters, and breakpoint helpers.
"""

from __future__ import annotations

import cProfile
import functools
import gc
import hashlib
import io
import logging
import os
import pstats
import sys
import threading
import time
import tracemalloc
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, TypeVar

logger = logging.getLogger(__name__)

F = TypeVar("F", bound=Callable[..., Any])

# Optional memory_profiler import
try:
    from memory_profiler import profile as memory_profile  # type: ignore[import-untyped]

    HAS_MEMORY_PROFILER = True
except ImportError:
    HAS_MEMORY_PROFILER = False

# Optional line_profiler import
try:
    from line_profiler import LineProfiler  # type: ignore[import-untyped]

    HAS_LINE_PROFILER = True
except ImportError:
    HAS_LINE_PROFILER = False


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class TimingResult:
    """Result of a timing measurement."""

    function_name: str
    elapsed_seconds: float
    elapsed_ms: float
    args: tuple = ()
    kwargs: dict = field(default_factory=dict)
    result: Any = None
    exception: Optional[Exception] = None

    @property
    def success(self) -> bool:
        return self.exception is None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "function": self.function_name,
            "elapsed_seconds": round(self.elapsed_seconds, 6),
            "elapsed_ms": round(self.elapsed_ms, 3),
            "success": self.success,
            "exception": str(self.exception) if self.exception else None,
        }

    def __repr__(self) -> str:
        status = "OK" if self.success else "FAIL"
        return (
            f"TimingResult({self.function_name}, "
            f"{self.elapsed_ms:.2f}ms, {status})"
        )


@dataclass
class ProfileResult:
    """Result of a cProfile run."""

    function_name: str
    total_calls: int = 0
    total_time: float = 0.0
    cumulative_time: float = 0.0
    top_functions: List[Dict[str, Any]] = field(default_factory=list)
    raw_stats: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "function": self.function_name,
            "total_calls": self.total_calls,
            "total_time": round(self.total_time, 6),
            "cumulative_time": round(self.cumulative_time, 6),
            "top_functions": self.top_functions[:20],
        }


@dataclass
class TraceResult:
    """Result of an execution trace."""

    function_name: str
    calls: List[Dict[str, Any]] = field(default_factory=list)
    call_count: int = 0
    total_time: float = 0.0
    depth_reached: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "function": self.function_name,
            "call_count": self.call_count,
            "total_time": round(self.total_time, 6),
            "depth_reached": self.depth_reached,
            "calls": self.calls[:50],
        }


@dataclass
class MemorySnapshot:
    """A point-in-time memory snapshot."""

    timestamp: float = 0.0
    current_bytes: int = 0
    peak_bytes: int = 0
    allocations: int = 0
    top_allocations: List[Dict[str, Any]] = field(default_factory=list)
    gc_stats: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "current_mb": round(self.current_bytes / 1048576, 2),
            "peak_mb": round(self.peak_bytes / 1048576, 2),
            "allocations": self.allocations,
            "top_allocations": self.top_allocations[:20],
            "gc": self.gc_stats,
        }


@dataclass
class PerformanceCounter:
    """Named counter for tracking operation counts and timings."""

    name: str
    count: int = 0
    total_time: float = 0.0
    min_time: float = float("inf")
    max_time: float = 0.0
    errors: int = 0

    @property
    def avg_time(self) -> float:
        return self.total_time / self.count if self.count > 0 else 0.0

    def record(self, elapsed: float, error: bool = False) -> None:
        self.count += 1
        self.total_time += elapsed
        self.min_time = min(self.min_time, elapsed)
        self.max_time = max(self.max_time, elapsed)
        if error:
            self.errors += 1

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "count": self.count,
            "total_time": round(self.total_time, 6),
            "avg_time": round(self.avg_time, 6),
            "min_time": round(self.min_time, 6) if self.min_time != float("inf") else 0,
            "max_time": round(self.max_time, 6),
            "errors": self.errors,
        }


# ---------------------------------------------------------------------------
# Timing helper
# ---------------------------------------------------------------------------

class _TimingContext:
    """Context manager for timing a code block."""

    def __init__(self, name: str = "<block>") -> None:
        self.name = name
        self.result: Optional[TimingResult] = None
        self._start: float = 0.0

    def __enter__(self) -> "_TimingContext":
        self._start = time.perf_counter()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        elapsed = time.perf_counter() - self._start
        self.result = TimingResult(
            function_name=self.name,
            elapsed_seconds=elapsed,
            elapsed_ms=elapsed * 1000,
            exception=exc_val if exc_val else None,
        )


@contextmanager
def measure_time(name: str = "<block>") -> _TimingContext:
    """Context manager that times a code block.

    Examples
    --------
    >>> with measure_time("db_query") as timer:
    ...     run_query()
    >>> print(timer.result.elapsed_ms)
    """
    ctx = _TimingContext(name)
    with ctx:
        yield ctx


# ---------------------------------------------------------------------------
# DebugHelper — main public API
# ---------------------------------------------------------------------------

class DebugHelper:
    """Comprehensive debugging and profiling assistant.

    Parameters
    ----------
    name:
        Identifier for this debug session (used in log output).
    """

    def __init__(self, name: str = "debug") -> None:
        self._name = name
        self._counters: Dict[str, PerformanceCounter] = {}
        self._snapshots: List[MemorySnapshot] = []

    # -- timing -------------------------------------------------------------

    def measure(self, func: Callable, *args: Any, **kwargs: Any) -> TimingResult:
        """Execute *func* and return a ``TimingResult`` with elapsed time.

        Also supports use as a decorator::

            @debug.measure
            def slow_fn(): ...

            result = slow_fn()  # returns TimingResult
        """
        start = time.perf_counter()
        try:
            result = func(*args, **kwargs)
            elapsed = time.perf_counter() - start
            return TimingResult(
                function_name=func.__qualname__,
                elapsed_seconds=elapsed,
                elapsed_ms=elapsed * 1000,
                args=args,
                kwargs=kwargs,
                result=result,
            )
        except Exception as exc:
            elapsed = time.perf_counter() - start
            return TimingResult(
                function_name=func.__qualname__,
                elapsed_seconds=elapsed,
                elapsed_ms=elapsed * 1000,
                args=args,
                kwargs=kwargs,
                exception=exc,
            )

    def timeit(self, func: F) -> F:
        """Decorator that logs execution time.

        Examples
        --------
        >>> @debug.timeit
        ... def compute(n: int) -> int:
        ...     return sum(i ** 2 for i in range(n))
        """
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            result = self.measure(func, *args, **kwargs)
            if result.success:
                logger.info(
                    "[%s] %s completed in %.2fms",
                    self._name,
                    result.function_name,
                    result.elapsed_ms,
                )
            else:
                logger.warning(
                    "[%s] %s failed after %.2fms: %s",
                    self._name,
                    result.function_name,
                    result.elapsed_ms,
                    result.exception,
                )
                raise result.exception  # type: ignore[misc]
            return result.result

        return wrapper  # type: ignore[return-value]

    # -- profiling ----------------------------------------------------------

    def profile(
        self,
        func: Callable,
        *args: Any,
        sort_by: str = "cumulative",
        top_n: int = 20,
        **kwargs: Any,
    ) -> ProfileResult:
        """Profile *func* execution using ``cProfile``.

        Parameters
        ----------
        sort_by:
            Sort stats by ``"cumulative"``, ``"time"``, ``"calls"``, etc.
        top_n:
            Number of top functions to include in the result.

        Returns
        -------
        ProfileResult
        """
        profiler = cProfile.Profile()
        profiler.enable()
        try:
            result = func(*args, **kwargs)
        finally:
            profiler.disable()

        stream = io.StringIO()
        stats = pstats.Stats(profiler, stream=stream)
        stats.sort_stats(sort_by)
        stats.print_stats(top_n)
        raw_output = stream.getvalue()

        # Parse top functions from cProfile output
        top_functions: List[Dict[str, Any]] = []
        for key, value in stats.stats.items():
            filename, line, func_name = key
            cc, nc, tt, ct, callers = value
            top_functions.append({
                "function": func_name,
                "filename": filename,
                "line": line,
                "ncalls": nc,
                "tottime": round(tt, 6),
                "cumtime": round(ct, 6),
            })
        top_functions.sort(key=lambda x: x["cumtime"], reverse=True)

        return ProfileResult(
            function_name=func.__qualname__,
            total_calls=stats.total_calls,
            total_time=stats.total_tt,
            cumulative_time=stats.total_tt,
            top_functions=top_functions[:top_n],
            raw_stats=raw_output,
        )

    def profile_line(
        self,
        func: F,
        *args: Any,
        **kwargs: Any,
    ) -> F:
        """Decorator that profiles line-by-line execution.

        Requires ``line_profiler`` package.  Falls back to basic timing
        if unavailable.

        Examples
        --------
        >>> @debug.profile_line
        ... def hot_path():
        ...     ...
        """
        if not HAS_LINE_PROFILER:
            logger.warning(
                "line_profiler not installed; falling back to basic timing"
            )
            return self.timeit(func)

        lp = LineProfiler()
        lp.add_function(func)

        @functools.wraps(func)
        def wrapper(*args_inner: Any, **kwargs_inner: Any) -> Any:
            profiler = lp
            profiler.enable()
            try:
                return func(*args_inner, **kwargs_inner)
            finally:
                profiler.disable()
                profiler.print_stats()
                profiler.disable_by_count()

        return wrapper  # type: ignore[return-value]

    # -- memory profiling ---------------------------------------------------

    def memory_snapshot(self) -> MemorySnapshot:
        """Take a snapshot of current memory usage.

        Uses ``tracemalloc`` for allocation tracking and ``gc`` for
        garbage collector stats.
        """
        # Ensure tracemalloc is running
        if not tracemalloc.is_tracing():
            tracemalloc.start()

        current, peak = tracemalloc.get_traced_memory()

        # Top allocations
        snapshot = tracemalloc.take_snapshot()
        stats = snapshot.statistics("lineno")
        top_allocs: List[Dict[str, Any]] = []
        for s in stats[:20]:
            top_allocs.append({
                "file": s.traceback.format()[0] if s.traceback else "<unknown>",
                "size_mb": round(s.size / 1048576, 3),
                "count": s.count,
            })

        # GC stats
        gc_counts = gc.get_count()
        gc_stats = {
            "gen0": gc_counts[0],
            "gen1": gc_counts[1],
            "gen2": gc_counts[2],
            "objects": len(gc.get_objects()),
            "thresholds": gc.get_threshold(),
        }

        snap = MemorySnapshot(
            timestamp=time.time(),
            current_bytes=current,
            peak_bytes=peak,
            allocations=sum(s.count for s in stats),
            top_allocations=top_allocs,
            gc_stats=gc_stats,
        )
        self._snapshots.append(snap)
        return snap

    def memory_profile(self, func: F) -> F:
        """Decorator that logs memory usage per call.

        Requires ``memory_profiler`` package.  Falls back to basic
        timing if unavailable.
        """
        if HAS_MEMORY_PROFILER:
            return memory_profile(func)  # type: ignore[return-value]

        logger.warning(
            "memory_profiler not installed; falling back to basic timing"
        )
        return self.timeit(func)

    # -- execution tracing --------------------------------------------------

    def trace_execution(
        self,
        func: Callable,
        *args: Any,
        max_depth: int = 5,
        **kwargs: Any,
    ) -> TraceResult:
        """Trace function calls within *func* using ``sys.settrace``.

        Captures call/return events up to *max_depth* levels deep.

        Examples
        --------
        >>> result = debug.trace_execution(my_function, arg1, arg2)
        >>> print(result.calls)
        """
        calls: List[Dict[str, Any]] = []
        call_stack: Dict[int, float] = {}
        max_reached = 0

        def _trace(frame: Any, event: str, arg: Any) -> Any:
            depth = len(call_stack)
            if depth > max_reached:
                max_reached = depth

            if depth > max_depth:
                return _trace

            code = frame.f_code
            func_id = id(code)

            if event == "call":
                call_stack[func_id] = time.perf_counter()
                calls.append({
                    "event": "call",
                    "function": code.co_name,
                    "filename": code.co_filename,
                    "line": frame.f_lineno,
                    "depth": depth,
                })
                return _trace

            elif event == "return":
                start_time = call_stack.pop(func_id, time.perf_counter())
                elapsed = time.perf_counter() - start_time
                calls.append({
                    "event": "return",
                    "function": code.co_name,
                    "elapsed_ms": round(elapsed * 1000, 3),
                    "depth": depth,
                })
                return _trace

            return _trace

        old_trace = sys.gettrace()
        sys.settrace(_trace)
        start = time.perf_counter()
        try:
            result = func(*args, **kwargs)
        finally:
            sys.settrace(old_trace)
            elapsed = time.perf_counter() - start

        return TraceResult(
            function_name=func.__qualname__,
            calls=calls,
            call_count=len([c for c in calls if c["event"] == "call"]),
            total_time=elapsed,
            depth_reached=max_reached,
        )

    # -- performance counters -----------------------------------------------

    def counter(self, name: str) -> PerformanceCounter:
        """Get or create a named performance counter."""
        if name not in self._counters:
            self._counters[name] = PerformanceCounter(name=name)
        return self._counters[name]

    def record_counter(self, name: str, elapsed: float, error: bool = False) -> None:
        """Record an elapsed time to a named counter."""
        self.counter(name).record(elapsed, error)

    @contextmanager
    def track(self, name: str) -> Any:
        """Context manager that records elapsed time to a named counter.

        Examples
        --------
        >>> with debug.track("api_call"):
        ...     response = requests.get(url)
        """
        c = self.counter(name)
        start = time.perf_counter()
        error = False
        try:
            yield
        except Exception:
            error = True
            raise
        finally:
            elapsed = time.perf_counter() - start
            c.record(elapsed, error=error)

    def counter_summary(self) -> Dict[str, Dict[str, Any]]:
        """Return a summary of all performance counters."""
        return {name: c.to_dict() for name, c in self._counters.items()}

    # -- breakpoint helper --------------------------------------------------

    def breakpoint_here(self, condition: bool = True) -> None:
        """Trigger ``pdb.set_trace()`` if *condition* is ``True``.

        Useful for conditional breakpoints in non-IDE environments.

        Examples
        --------
        >>> debug.breakpoint_here(n > 100)
        """
        if condition:
            import pdb
            pdb.set_trace()  # noqa: BDB40

    def inspect(self, **locals_vars: Any) -> None:
        """Log local variable values for debugging.

        Examples
        --------
        >>> debug.inspect(user=user, response=response, status_code=code)
        """
        for name, value in locals_vars.items():
            logger.debug(
                "[inspect] %s = %r (type=%s, id=%s)",
                name,
                value,
                type(value).__name__,
                id(value),
            )

    # -- environment info ---------------------------------------------------

    @staticmethod
    def env_info() -> Dict[str, Any]:
        """Collect environment information for debugging."""
        return {
            "python": sys.version,
            "platform": sys.platform,
            "pid": os.getpid(),
            "executable": sys.executable,
            "argv": sys.argv[:5],
            "cwd": os.getcwd(),
            "encoding": sys.getdefaultencoding(),
            "recursion_limit": sys.getrecursionlimit(),
            "tracemalloc_active": tracemalloc.is_tracing(),
            "gc_enabled": gc.isenabled(),
            "thread_count": threading.active_count(),
        }

    # -- snapshot history ---------------------------------------------------

    def snapshot_history(self) -> List[Dict[str, Any]]:
        """Return all recorded memory snapshots."""
        return [s.to_dict() for s in self._snapshots]

    def clear_history(self) -> None:
        self._snapshots.clear()
        self._counters.clear()


# ---------------------------------------------------------------------------
# Global debug instance
# ---------------------------------------------------------------------------

_default_debug: Optional[DebugHelper] = None


def get_debug(name: str = "app") -> DebugHelper:
    """Get or create the global debug helper."""
    global _default_debug
    if _default_debug is None:
        _default_debug = DebugHelper(name)
    return _default_debug
