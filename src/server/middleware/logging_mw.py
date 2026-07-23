"""
Request logging middleware.

Provides request/response logging, correlation ID generation,
performance timing, and structured error logging.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import StreamingResponse

logger = logging.getLogger(__name__)

# Paths to exclude from detailed logging
_EXCLUDED_PATHS = frozenset([
    "/health",
    "/ready",
    "/info",
    "/docs",
    "/redoc",
    "/openapi.json",
])


class _TimedStream:
    """Wraps a response stream to measure transfer time."""

    def __init__(self, stream: Any, timer: _RequestTimer) -> None:
        self._stream = stream
        self._timer = timer

    async def __aiter__(self):
        async for chunk in self._stream:
            yield chunk
        self._timer.end_response()

    async def close(self) -> None:
        if hasattr(self._stream, "close"):
            await self._stream.close()


class _RequestTimer:
    """Tracks timing for a single request lifecycle."""

    def __init__(self) -> None:
        self.start_time: float = 0.0
        self.handler_start: float = 0.0
        self.handler_end: float = 0.0
        self.response_end: float = 0.0

    def start(self) -> None:
        self.start_time = time.perf_counter()

    def begin_handler(self) -> None:
        self.handler_start = time.perf_counter()

    def end_handler(self) -> None:
        self.handler_end = time.perf_counter()

    def end_response(self) -> None:
        self.response_end = time.perf_counter()

    @property
    def total_ms(self) -> float:
        if self.response_end > 0:
            return (self.response_end - self.start_time) * 1000
        return (time.perf_counter() - self.start_time) * 1000

    @property
    def handler_ms(self) -> float:
        if self.handler_end > 0:
            return (self.handler_end - self.handler_start) * 1000
        return 0.0

    @property
    def ttfb_ms(self) -> float:
        """Time to first byte (handler processing time)."""
        if self.handler_start > 0 and self.handler_end > 0:
            return (self.handler_end - self.handler_start) * 1000
        return 0.0


def _generate_correlation_id() -> str:
    """Generate a unique correlation ID for request tracing."""
    return str(uuid.uuid4())[:12]


def _sanitize_headers(headers: dict[str, str]) -> dict[str, str]:
    """Remove sensitive headers from log output."""
    sensitive = {
        "authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
        "x-auth-token",
    }
    return {
        k: v if k.lower() not in sensitive else "[REDACTED]"
        for k, v in headers.items()
    }


def _get_client_ip(request: Request) -> str:
    """Extract client IP from request, respecting proxy headers."""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        return real_ip
    if request.client:
        return request.client.host
    return "unknown"


def _log_level_for_status(status_code: int) -> int:
    """Determine log level based on HTTP status code."""
    if status_code >= 500:
        return logging.ERROR
    if status_code >= 400:
        return logging.WARNING
    if status_code >= 300:
        return logging.INFO
    return logging.DEBUG


def _should_log(path: str) -> bool:
    """Determine if a path should receive detailed logging."""
    return not any(path.startswith(p) for p in _EXCLUDED_PATHS)


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """FastAPI middleware for structured request/response logging.

    Features:
    - Correlation ID generation and propagation
    - Request/response timing
    - Client IP extraction
    - Sensitive header redaction
    - Configurable log levels by status code
    - Streaming response support
    """

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """Process each request with logging and timing."""
        timer = _RequestTimer()
        timer.start()

        # Generate correlation ID
        correlation_id = request.headers.get("X-Request-ID") or _generate_correlation_id()
        request.state.request_id = correlation_id
        request.state.timer = timer

        client_ip = _get_client_ip(request)
        method = request.method
        path = request.url.path
        query = str(request.query_params) if request.query_params else ""

        # Log incoming request
        if _should_log(path):
            logger.info(
                "[%s] >>> %s %s%s %s",
                correlation_id,
                method,
                path,
                f"?{query}" if query else "",
                f"from={client_ip}",
            )
            # Log request headers at debug level
            sanitized = _sanitize_headers(dict(request.headers))
            logger.debug("[%s] Request headers: %s", correlation_id, sanitized)

        # Process request
        timer.begin_handler()
        try:
            response = await call_next(request)
        except Exception:
            timer.end_handler()
            timer.end_response()
            logger.exception(
                "[%s] !!! Unhandled exception processing %s %s",
                correlation_id,
                method,
                path,
            )
            raise
        timer.end_handler()

        # Add correlation ID to response
        response.headers["X-Request-ID"] = correlation_id

        # Handle streaming responses
        if isinstance(response, StreamingResponse):
            response.body_iterator = _TimedStream(response.body_iterator, timer)
            # Estimate response end for non-streaming case
            timer.end_response()

        # Log response
        status_code = response.status_code
        level = _log_level_for_status(status_code)
        elapsed_ms = timer.total_ms

        if _should_log(path):
            log_fn = logger.log
            log_fn(
                level,
                "[%s] <<< %s %s %s [%d] %.1fms",
                correlation_id,
                method,
                path,
                _status_text(status_code),
                status_code,
                elapsed_ms,
            )

            # Log slow requests as warnings
            if elapsed_ms > 1000:
                logger.warning(
                    "[%s] Slow request detected: %s %s took %.1fms",
                    correlation_id,
                    method,
                    path,
                    elapsed_ms,
                )

            # Log errors with additional context
            if status_code >= 500:
                logger.error(
                    "[%s] Server error: %s %s returned %d (%.1fms)",
                    correlation_id,
                    method,
                    path,
                    status_code,
                    elapsed_ms,
                )

        return response


def _status_text(status_code: int) -> str:
    """Map status code to a short text label."""
    labels = {
        200: "OK",
        201: "Created",
        202: "Accepted",
        204: "No Content",
        301: "Moved",
        302: "Found",
        304: "Not Modified",
        400: "Bad Request",
        401: "Unauthorized",
        403: "Forbidden",
        404: "Not Found",
        409: "Conflict",
        422: "Unprocessable",
        429: "Too Many Requests",
        500: "Internal Error",
        502: "Bad Gateway",
        503: "Unavailable",
    }
    return labels.get(status_code, f"Status {status_code}")


# ---------------------------------------------------------------------------
# Request context helpers
# ---------------------------------------------------------------------------

def get_request_id(request: Request) -> str:
    """Get the correlation ID for the current request."""
    return getattr(request.state, "request_id", "unknown")


def get_request_timer(request: Request) -> _RequestTimer | None:
    """Get the timer for the current request."""
    return getattr(request.state, "timer", None)


def get_client_ip(request: Request) -> str:
    """Get the client IP from a request."""
    return _get_client_ip(request)


# ---------------------------------------------------------------------------
# Audit Logger
# ---------------------------------------------------------------------------

class AuditLogger:
    """Structured audit logger for security-sensitive operations."""

    def __init__(self) -> None:
        self._logger = logging.getLogger("maes.audit")
        self._events: list[dict[str, Any]] = []
        self._max_events = 10000

    def log_auth_event(
        self,
        request: Request,
        event_type: str,
        success: bool,
        details: dict[str, Any] | None = None,
    ) -> None:
        """Log an authentication event."""
        event = {
            "event_type": event_type,
            "success": success,
            "client_ip": _get_client_ip(request),
            "path": request.url.path,
            "method": request.method,
            "user_agent": request.headers.get("User-Agent", "unknown"),
            "request_id": getattr(request.state, "request_id", "unknown"),
            "timestamp": time.time(),
            "details": details or {},
        }
        self._record_event(event)

        level = logging.INFO if success else logging.WARNING
        self._logger.log(
            level,
            "AUTH %s %s from %s",
            event_type,
            "SUCCESS" if success else "FAILED",
            event["client_ip"],
        )

    def log_data_access(
        self,
        request: Request,
        resource_type: str,
        resource_id: str,
        action: str,
        user_id: str | None = None,
    ) -> None:
        """Log a data access event for audit trail."""
        event = {
            "event_type": "data_access",
            "resource_type": resource_type,
            "resource_id": resource_id,
            "action": action,
            "user_id": user_id or "anonymous",
            "client_ip": _get_client_ip(request),
            "path": request.url.path,
            "request_id": getattr(request.state, "request_id", "unknown"),
            "timestamp": time.time(),
        }
        self._record_event(event)
        self._logger.info(
            "DATA_ACCESS %s/%s by %s (%s)",
            resource_type,
            resource_id,
            event["user_id"],
            action,
        )

    def log_security_event(
        self,
        request: Request,
        event_type: str,
        severity: str,
        details: dict[str, Any],
    ) -> None:
        """Log a security event (rate limit, auth failure, etc.)."""
        event = {
            "event_type": event_type,
            "severity": severity,
            "client_ip": _get_client_ip(request),
            "path": request.url.path,
            "method": request.method,
            "request_id": getattr(request.state, "request_id", "unknown"),
            "timestamp": time.time(),
            "details": details,
        }
        self._record_event(event)

        level = logging.WARNING if severity in ("high", "critical") else logging.INFO
        self._logger.log(
            level,
            "SECURITY %s [%s] from %s: %s",
            event_type,
            severity,
            event["client_ip"],
            details.get("message", ""),
        )

    def _record_event(self, event: dict[str, Any]) -> None:
        """Record an event in the audit log."""
        self._events.append(event)
        if len(self._events) > self._max_events:
            self._events = self._events[-self._max_events:]

    def get_recent_events(self, limit: int = 100) -> list[dict[str, Any]]:
        """Get recent audit events."""
        return self._events[-limit:]

    def get_events_by_type(self, event_type: str, limit: int = 100) -> list[dict[str, Any]]:
        """Get audit events filtered by type."""
        filtered = [e for e in self._events if e.get("event_type") == event_type]
        return filtered[-limit:]


# Global audit logger
audit_logger = AuditLogger()


# ---------------------------------------------------------------------------
# Structured log formatters
# ---------------------------------------------------------------------------

class StructuredFormatter(logging.Formatter):
    """JSON structured log formatter for production use."""

    def format(self, record: logging.LogRecord) -> str:
        import json

        log_data = {
            "timestamp": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        # Add extra fields if present
        for key in ("request_id", "method", "path", "status_code", "elapsed_ms"):
            if hasattr(record, key):
                log_data[key] = getattr(record, key)

        if record.exc_info and record.exc_info[0] is not None:
            log_data["exception"] = self.formatException(record.exc_info)

        return json.dumps(log_data)


class AccessLogFormatter(logging.Formatter):
    """Apache-style access log formatter."""

    def format(self, record: logging.LogRecord) -> str:
        return (
            f'{getattr(record, "client_ip", "-")} '
            f'- - '
            f'[{self.formatTime(record)}] '
            f'"{getattr(record, "method", "")} {getattr(record, "path", "")} '
            f'HTTP/1.1" {getattr(record, "status_code", 0)} '
            f'{getattr(record, "elapsed_ms", 0):.1f}ms'
        )


class ColoredFormatter(logging.Formatter):
    """Colored console formatter for development."""

    COLORS = {
        "DEBUG": "\033[36m",    # Cyan
        "INFO": "\033[32m",     # Green
        "WARNING": "\033[33m",  # Yellow
        "ERROR": "\033[31m",    # Red
        "CRITICAL": "\033[35m", # Magenta
    }
    RESET = "\033[0m"

    def format(self, record: logging.LogRecord) -> str:
        color = self.COLORS.get(record.levelname, "")
        reset = self.RESET
        record.levelname = f"{color}{record.levelname}{reset}"
        return super().format(record)


# ---------------------------------------------------------------------------
# Middleware configuration
# ---------------------------------------------------------------------------

def configure_logging(
    level: int = logging.INFO,
    structured: bool = False,
    log_file: str | None = None,
    colored: bool = False,
) -> None:
    """Configure application logging.

    Args:
        level: Minimum log level.
        structured: Use JSON structured format.
        log_file: Optional file path for log output.
        colored: Use colored output (development only).
    """
    root = logging.getLogger()
    root.setLevel(level)

    # Remove existing handlers
    root.handlers.clear()

    # Console handler
    console = logging.StreamHandler()
    if structured:
        console.setFormatter(StructuredFormatter())
    elif colored:
        console.setFormatter(ColoredFormatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
        ))
    else:
        console.setFormatter(logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
        ))
    root.addHandler(console)

    # File handler (optional)
    if log_file:
        file_handler = logging.FileHandler(log_file)
        file_handler.setFormatter(StructuredFormatter())
        root.addHandler(file_handler)

    # Silence noisy libraries
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.error").setLevel(logging.INFO)
    logging.getLogger("fastapi").setLevel(logging.INFO)
    logging.getLogger("multipart").setLevel(logging.WARNING)


# ---------------------------------------------------------------------------
# Log rotation helpers
# ---------------------------------------------------------------------------

def _setup_rotating_file_handler(
    filepath: str,
    max_bytes: int = 10 * 1024 * 1024,  # 10MB
    backup_count: int = 5,
) -> logging.Handler:
    """Create a rotating file handler for log rotation."""
    from logging.handlers import RotatingFileHandler

    handler = RotatingFileHandler(
        filepath,
        maxBytes=max_bytes,
        backupCount=backup_count,
    )
    handler.setFormatter(StructuredFormatter())
    return handler


# ---------------------------------------------------------------------------
# Request body logger
# ---------------------------------------------------------------------------

def log_request_body(request: Request, max_size: int = 1024) -> str | None:
    """Read and log the request body (for debugging).

    Args:
        request: FastAPI request object.
        max_size: Maximum bytes to log.

    Returns:
        Request body as string, or None if empty.
    """
    import asyncio

    async def _read_body() -> str | None:
        try:
            body = await request.body()
            if not body:
                return None
            decoded = body.decode("utf-8", errors="replace")
            if len(decoded) > max_size:
                return decoded[:max_size] + f"... [truncated, {len(decoded)} bytes total]"
            return decoded
        except Exception:
            return None

    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            return None  # Can't read body in async context without awaiting
        return loop.run_until_complete(_read_body())
    except RuntimeError:
        return None
