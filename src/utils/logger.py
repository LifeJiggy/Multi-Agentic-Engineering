"""
Structured logging utilities for the Multi-Agent Engineering System.

Provides JSON formatting, correlation IDs, context enrichment, log rotation,
performance (timing) logging, async-safe logging, and per-module log levels.
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import logging.handlers
import os
import sys
import time
import traceback
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple, TypeVar, Union

F = TypeVar("F", bound=Callable[..., Any])


# ---------------------------------------------------------------------------
# Context variables (correlation / request IDs)
# ---------------------------------------------------------------------------

_correlation_id: ContextVar[Optional[str]] = ContextVar("correlation_id", default=None)
_request_id: ContextVar[Optional[str]] = ContextVar("request_id", default=None)
_user_id: ContextVar[Optional[str]] = ContextVar("user_id", default=None)
_extra_context: ContextVar[Dict[str, Any]] = ContextVar("extra_context", default={})

# Global default log level
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()


# ---------------------------------------------------------------------------
# JSON formatter
# ---------------------------------------------------------------------------

class JSONFormatter(logging.Formatter):
    """Emit each log record as a single JSON line.

    The output schema:
    ``{"timestamp": "...", "level": "...", "logger": "...", "message": "...",
      "correlation_id": ..., "module": "...", "func": "...", "line": ...,
      "context": {}, "exception": ...}``
    """

    def __init__(
        self,
        include_stack_info: bool = False,
        json_ensure_ascii: bool = False,
    ) -> None:
        super().__init__()
        self.include_stack_info = include_stack_info
        self.json_ensure_ascii = json_ensure_ascii

    def format(self, record: logging.LogRecord) -> str:
        log_entry: Dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "module": record.module,
            "func": record.funcName,
            "line": record.lineno,
            "process": record.process,
            "thread": record.thread,
        }

        # correlation / request IDs from context vars
        corr = _correlation_id.get()
        if corr is not None:
            log_entry["correlation_id"] = corr
        req = _request_id.get()
        if req is not None:
            log_entry["request_id"] = req
        uid = _user_id.get()
        if uid is not None:
            log_entry["user_id"] = uid

        # merge extra context
        ctx = _extra_context.get()
        if ctx:
            log_entry["context"] = ctx

        # merge extra fields set via ``extra={}``
        for key in ("component", "agent", "model", "token_count", "duration_ms"):
            val = getattr(record, key, None)
            if val is not None:
                log_entry[key] = val

        if self.include_stack_info and record.exc_info:
            log_entry["exception"] = self.formatException(record.exc_info)

        if record.exc_info and not log_entry.get("exception"):
            log_entry["exception"] = self.formatException(record.exc_info)

        if record.stack_info:
            log_entry["stack_info"] = record.stack_info

        return json.dumps(
            log_entry,
            ensure_ascii=self.json_ensure_ascii,
            default=str,
        )


# ---------------------------------------------------------------------------
# Console formatter (human-readable)
# ---------------------------------------------------------------------------

class ConsoleFormatter(logging.Formatter):
    """Colourised console formatter for development use."""

    COLOURS = {
        "DEBUG": "\033[36m",     # cyan
        "INFO": "\033[32m",      # green
        "WARNING": "\033[33m",   # yellow
        "ERROR": "\033[31m",     # red
        "CRITICAL": "\033[1;31m",
    }
    RESET = "\033[0m"

    def __init__(self, use_colour: bool = True) -> None:
        super().__init__()
        self.use_colour = use_colour

    def format(self, record: logging.LogRecord) -> str:
        level = record.levelname
        if self.use_colour and sys.stderr.isatty():
            colour = self.COLOURS.get(level, "")
            level = f"{colour}{level:8s}{self.RESET}"
        else:
            level = f"{level:8s}"

        corr = _correlation_id.get()
        corr_str = f" [{corr[:8]}]" if corr else ""

        timestamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
        base = f"{timestamp} {level}{corr_str} {record.name}: {record.getMessage()}"

        if record.exc_info:
            base += "\n" + self.formatException(record.exc_info)

        return base


# ---------------------------------------------------------------------------
# StructuredLogger
# ---------------------------------------------------------------------------

class StructuredLogger:
    """High-level logger that wraps ``logging.Logger`` with structured output,
    correlation-ID tracking, and context enrichment.

    Parameters
    ----------
    name:
        Logger name (typically ``__name__`` of the caller).
    level:
        Minimum log level string (e.g. ``"DEBUG"``).
    json_format:
        If ``True``, output JSON; otherwise human-readable console.
    log_file:
        Optional file path — enables rotating file handler.
    max_bytes:
        Max bytes per log file before rotation.
    backup_count:
        Number of rotated backups to keep.
    """

    def __init__(
        self,
        name: str = "app",
        level: str = LOG_LEVEL,
        json_format: bool = False,
        log_file: Optional[str] = None,
        max_bytes: int = 10 * 1024 * 1024,  # 10 MB
        backup_count: int = 5,
    ) -> None:
        self._name = name
        self._logger = logging.getLogger(name)
        self._logger.setLevel(getattr(logging, level.upper(), logging.INFO))
        self._logger.propagate = False

        if not self._logger.handlers:
            self._setup_handlers(
                json_format=json_format,
                log_file=log_file,
                max_bytes=max_bytes,
                backup_count=backup_count,
            )

    def _setup_handlers(
        self,
        json_format: bool,
        log_file: Optional[str],
        max_bytes: int,
        backup_count: int,
    ) -> None:
        if json_format:
            formatter: logging.Formatter = JSONFormatter()
        else:
            formatter = ConsoleFormatter(use_colour=sys.stderr.isatty())

        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(formatter)
        self._logger.addHandler(stream)

        if log_file:
            file_handler = logging.handlers.RotatingFileHandler(
                log_file,
                maxBytes=max_bytes,
                backupCount=backup_count,
                encoding="utf-8",
            )
            file_handler.setFormatter(JSONFormatter())
            self._logger.addHandler(file_handler)

    # -- property -----------------------------------------------------------

    @property
    def logger(self) -> logging.Logger:
        return self._logger

    # -- context management -------------------------------------------------

    def set_correlation_id(self, cid: str) -> None:
        _correlation_id.set(cid)

    def set_request_id(self, rid: str) -> None:
        _request_id.set(rid)

    def set_user_id(self, uid: str) -> None:
        _user_id.set(uid)

    def set_context(self, **kwargs: Any) -> None:
        """Merge key-value pairs into the per-request context dict."""
        ctx = _extra_context.get().copy()
        ctx.update(kwargs)
        _extra_context.set(ctx)

    def clear_context(self) -> None:
        _extra_context.set({})

    # -- log methods --------------------------------------------------------

    def debug(self, msg: str, **kwargs: Any) -> None:
        self._logger.debug(msg, extra=kwargs)

    def info(self, msg: str, **kwargs: Any) -> None:
        self._logger.info(msg, extra=kwargs)

    def warning(self, msg: str, **kwargs: Any) -> None:
        self._logger.warning(msg, extra=kwargs)

    def error(self, msg: str, exc_info: bool = False, **kwargs: Any) -> None:
        self._logger.error(msg, exc_info=exc_info, extra=kwargs)

    def critical(self, msg: str, exc_info: bool = True, **kwargs: Any) -> None:
        self._logger.critical(msg, exc_info=exc_info, extra=kwargs)

    def exception(self, msg: str, **kwargs: Any) -> None:
        self._logger.exception(msg, extra=kwargs)

    # -- child loggers ------------------------------------------------------

    def child(self, suffix: str) -> "StructuredLogger":
        """Return a ``StructuredLogger`` sharing the same handlers but with a
        child logger name."""
        child_logger = StructuredLogger.__new__(StructuredLogger)
        child_logger._name = f"{self._name}.{suffix}"
        child_logger._logger = logging.getLogger(child_logger._name)
        child_logger._logger.setLevel(self._logger.level)
        child_logger._logger.propagate = False
        # share handlers
        child_logger._logger.handlers = list(self._logger.handlers)
        return child_logger


# ---------------------------------------------------------------------------
# Performance / timing logging
# ---------------------------------------------------------------------------

class PerformanceLogger:
    """Context manager and decorator for timing code blocks.

    Usage as context manager::

        with perf_log.measure("db_query"):
            run_query()

    Usage as decorator::

        @perf_log.measure("fetch_data")
        def fetch_data(): ...
    """

    def __init__(self, logger: StructuredLogger) -> None:
        self._logger = logger

    def measure(
        self,
        operation: str,
        **extra: Any,
    ) -> "_TimingContext":
        """Return a ``_TimingContext`` that logs elapsed time on exit."""
        return _TimingContext(self._logger, operation, extra)

    def __call__(self, operation: str, **extra: Any) -> Callable[[F], F]:
        """Decorator form."""
        def decorator(fn: F) -> F:
            @functools.wraps(fn)
            def wrapper(*args: Any, **kwargs: Any) -> Any:
                with _TimingContext(self._logger, operation, extra):
                    return fn(*args, **kwargs)
            return wrapper  # type: ignore[return-value]
        return decorator


class _TimingContext:
    """Context manager that logs elapsed time."""

    def __init__(
        self,
        logger: StructuredLogger,
        operation: str,
        extra: Dict[str, Any],
    ) -> None:
        self._logger = logger
        self._operation = operation
        self._extra = extra
        self._start: float = 0.0

    def __enter__(self) -> "_TimingContext":
        self._start = time.perf_counter()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        elapsed = (time.perf_counter() - self._start) * 1000  # ms
        payload = {
            "duration_ms": round(elapsed, 2),
            "component": "perf",
        }
        payload.update(self._extra)

        if exc_type is not None:
            self._logger.warning(
                f"{self._operation} failed after {elapsed:.1f}ms",
                **payload,
            )
        else:
            self._logger.info(
                f"{self._operation} completed in {elapsed:.1f}ms",
                **payload,
            )


# ---------------------------------------------------------------------------
# Audit logger
# ---------------------------------------------------------------------------

class AuditLogger:
    """Specialised logger for security / audit events.

    Audit events are always emitted at ``INFO`` level with extra fields
    ``audit_action``, ``audit_target``, ``audit_result``.
    """

    def __init__(self, base_logger: StructuredLogger) -> None:
        self._logger = base_logger.child("audit")

    def log_event(
        self,
        action: str,
        target: str,
        result: str = "success",
        actor: Optional[str] = None,
        **extra: Any,
    ) -> None:
        ctx = {
            "audit_action": action,
            "audit_target": target,
            "audit_result": result,
            "component": "audit",
        }
        if actor:
            ctx["audit_actor"] = actor
        ctx.update(extra)
        self._logger.info(f"AUDIT: {action} -> {target} [{result}]", **ctx)

    def login(self, user: str, success: bool, ip: str = "") -> None:
        self.log_event(
            action="login",
            target=user,
            result="success" if success else "failure",
            actor=user,
            ip=ip,
        )

    def access(self, user: str, resource: str, allowed: bool) -> None:
        self.log_event(
            action="access",
            target=resource,
            result="granted" if allowed else "denied",
            actor=user,
        )


# ---------------------------------------------------------------------------
# Log handler helpers
# ---------------------------------------------------------------------------

def setup_file_handler(
    logger_instance: logging.Logger,
    path: str,
    level: int = logging.INFO,
    max_bytes: int = 10 * 1024 * 1024,
    backup_count: int = 5,
) -> logging.handlers.RotatingFileHandler:
    """Attach a rotating file handler to a logger."""
    handler = logging.handlers.RotatingFileHandler(
        path,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
    )
    handler.setLevel(level)
    handler.setFormatter(JSONFormatter())
    logger_instance.addHandler(handler)
    return handler


def setup_syslog_handler(
    logger_instance: logging.Logger,
    address: str = "localhost",
    port: int = 514,
    facility: int = logging.handlers.SysLogHandler.LOG_USER,
) -> logging.handlers.SysLogHandler:
    """Attach a syslog handler."""
    handler = logging.handlers.SysLogHandler(address=(address, port), facility=facility)
    handler.setFormatter(JSONFormatter())
    logger_instance.addHandler(handler)
    return handler


def setup_http_handler(
    logger_instance: logging.Logger,
    url: str,
    method: str = "POST",
    level: int = logging.ERROR,
) -> logging.handlers.HTTPHandler:
    """Attach an HTTP handler for remote log aggregation."""
    from urllib.parse import urlparse
    parsed = urlparse(url)
    handler = logging.handlers.HTTPHandler(
        host=parsed.netloc,
        url=parsed.path,
        method=method,
    )
    handler.setLevel(level)
    logger_instance.addHandler(handler)
    return handler


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def create_logger(
    name: str = "app",
    level: str = LOG_LEVEL,
    json_format: bool = False,
    log_file: Optional[str] = None,
    **kwargs: Any,
) -> StructuredLogger:
    """Factory function to create a ``StructuredLogger``."""
    return StructuredLogger(
        name=name,
        level=level,
        json_format=json_format,
        log_file=log_file,
        **kwargs,
    )


# ---------------------------------------------------------------------------
# Global default logger instance
# ---------------------------------------------------------------------------

_default_logger: Optional[StructuredLogger] = None


def get_logger(name: str = "app") -> StructuredLogger:
    """Get (or create) the default global logger."""
    global _default_logger
    if _default_logger is None:
        _default_logger = create_logger(name)
    return _default_logger


# ---------------------------------------------------------------------------
# Async-safe logging
# ---------------------------------------------------------------------------

class AsyncStructuredLogger:
    """Async-safe wrapper around ``StructuredLogger``.

    Ensures log writes are serialized through an ``asyncio.Lock`` so that
    concurrent coroutines don't interleave partial JSON lines.

    All logging methods are coroutines (``await``).  For synchronous
    call-sites that run inside an event loop, use ``emit`` instead.
    """

    def __init__(self, base_logger: StructuredLogger) -> None:
        self._base = base_logger
        self._lock: Optional[asyncio.Lock] = None

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    async def debug(self, msg: str, **kwargs: Any) -> None:
        lock = self._get_lock()
        async with lock:
            self._base.debug(msg, **kwargs)

    async def info(self, msg: str, **kwargs: Any) -> None:
        lock = self._get_lock()
        async with lock:
            self._base.info(msg, **kwargs)

    async def warning(self, msg: str, **kwargs: Any) -> None:
        lock = self._get_lock()
        async with lock:
            self._base.warning(msg, **kwargs)

    async def error(self, msg: str, exc_info: bool = False, **kwargs: Any) -> None:
        lock = self._get_lock()
        async with lock:
            self._base.error(msg, exc_info=exc_info, **kwargs)

    async def critical(self, msg: str, exc_info: bool = True, **kwargs: Any) -> None:
        lock = self._get_lock()
        async with lock:
            self._base.critical(msg, exc_info=exc_info, **kwargs)

    async def exception(self, msg: str, **kwargs: Any) -> None:
        lock = self._get_lock()
        async with lock:
            self._base.exception(msg, **kwargs)

    def emit(self, level: int, msg: str, **kwargs: Any) -> None:
        """Synchronous emit — safe to call from within an async context
        when you don't need to ``await``."""
        self._base._logger.log(level, msg, extra=kwargs)

    async def set_correlation_id(self, cid: str) -> None:
        lock = self._get_lock()
        async with lock:
            self._base.set_correlation_id(cid)

    async def set_context(self, **kwargs: Any) -> None:
        lock = self._get_lock()
        async with lock:
            self._base.set_context(**kwargs)

    async def clear_context(self) -> None:
        lock = self._get_lock()
        async with lock:
            self._base.clear_context()

    @property
    def base(self) -> StructuredLogger:
        return self._base


# ---------------------------------------------------------------------------
# Async timing decorator
# ---------------------------------------------------------------------------

def async_measure(
    logger: StructuredLogger,
    operation: str,
    **extra: Any,
) -> Callable[[F], F]:
    """Decorator that logs elapsed time for an async function.

    Usage::

        @async_measure(logger, "fetch_data")
        async def fetch_data(): ...
    """

    def decorator(fn: F) -> F:
        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            start = time.perf_counter()
            try:
                result = await fn(*args, **kwargs)
                elapsed = (time.perf_counter() - start) * 1000
                payload = {"duration_ms": round(elapsed, 2), "component": "perf"}
                payload.update(extra)
                logger.info(f"{operation} completed in {elapsed:.1f}ms", **payload)
                return result
            except Exception:
                elapsed = (time.perf_counter() - start) * 1000
                payload = {"duration_ms": round(elapsed, 2), "component": "perf"}
                payload.update(extra)
                logger.warning(f"{operation} failed after {elapsed:.1f}ms", **payload)
                raise

        return wrapper  # type: ignore[return-value]

    return decorator


# ---------------------------------------------------------------------------
# Per-module log level configuration
# ---------------------------------------------------------------------------

class ModuleLogLevelManager:
    """Configure log levels per module or logger name prefix.

    Usage::

        mgr = ModuleLogLevelManager()
        mgr.set_level("src.agents.planner", "DEBUG")
        mgr.set_level("src.tools.web", "WARNING")
        mgr.apply()  # patches logging.getLogger level attrs
    """

    def __init__(self) -> None:
        self._overrides: Dict[str, int] = {}

    def set_level(self, module: str, level: str) -> None:
        """Register a level override for *module* (matched by prefix)."""
        self._overrides[module] = getattr(logging, level.upper(), logging.INFO)

    def get_level(self, module: str) -> Optional[int]:
        """Return the overridden level for *module*, or ``None``."""
        return self._overrides.get(module)

    def clear(self) -> None:
        self._overrides.clear()

    def apply(self) -> None:
        """Apply all overrides to matching loggers."""
        for prefix, level in self._overrides.items():
            logger_instance = logging.getLogger(prefix)
            logger_instance.setLevel(level)

    def match(self, name: str) -> Optional[int]:
        """Find the most specific override that matches *name*."""
        best_prefix = ""
        best_level: Optional[int] = None
        for prefix, level in self._overrides.items():
            if name == prefix or name.startswith(prefix + "."):
                if len(prefix) > len(best_prefix):
                    best_prefix = prefix
                    best_level = level
        return best_level

    def snapshot(self) -> Dict[str, str]:
        """Return a serialisable snapshot of overrides."""
        level_names = {v: k for k, v in logging._nameToLevel.items()}  # type: ignore[attr-defined]
        return {k: level_names.get(v, str(v)) for k, v in self._overrides.items()}

    @classmethod
    def from_dict(cls, data: Dict[str, str]) -> "ModuleLogLevelManager":
        """Create from a ``{module: level_string}`` dict."""
        mgr = cls()
        for module, level_str in data.items():
            mgr.set_level(module, level_str)
        return mgr


# ---------------------------------------------------------------------------
# Log aggregator (collects records for batch flush)
# ---------------------------------------------------------------------------

class LogAggregator:
    """Collect log records in memory and flush them in bulk.

    Useful for batching logs before sending to a remote collector
    or writing to a file in a single I/O operation.
    """

    def __init__(self, capacity: int = 1000) -> None:
        self._capacity = capacity
        self._buffer: List[Dict[str, Any]] = []
        self._lock = logging.handlers.QueueHandler  # type: ignore[attr-defined]

    def append(self, record: Dict[str, Any]) -> None:
        """Append a log entry dict to the buffer."""
        if len(self._buffer) >= self._capacity:
            self._buffer.pop(0)
        self._buffer.append(record)

    def flush(self) -> List[Dict[str, Any]]:
        """Return and clear the buffer."""
        out = list(self._buffer)
        self._buffer.clear()
        return out

    @property
    def size(self) -> int:
        return len(self._buffer)

    def to_jsonl(self) -> str:
        """Serialise buffered records as JSONL."""
        return "\n".join(json.dumps(r, default=str) for r in self._buffer)

    def filter_by_level(self, min_level: str) -> List[Dict[str, Any]]:
        """Return records at or above *min_level*."""
        level_num = getattr(logging, min_level.upper(), logging.INFO)
        names = {v: k for k, v in logging._nameToLevel.items()}  # type: ignore[attr-defined]
        return [
            r for r in self._buffer
            if getattr(logging, names.get(r.get("level", "INFO"), "INFO"), logging.INFO) >= level_num
        ]


# ---------------------------------------------------------------------------
# Global aggregator instance
# ---------------------------------------------------------------------------

_global_aggregator: Optional[LogAggregator] = None


def get_aggregator(capacity: int = 1000) -> LogAggregator:
    """Get (or create) the global log aggregator."""
    global _global_aggregator
    if _global_aggregator is None:
        _global_aggregator = LogAggregator(capacity=capacity)
    return _global_aggregator
