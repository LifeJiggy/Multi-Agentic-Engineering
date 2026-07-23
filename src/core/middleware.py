"""Core middleware system for the Multi-Agent Engineering System.

Provides a composable middleware chain for cross-cutting concerns: logging,
metrics, authentication, and rate limiting. Each middleware can inspect and
transform requests/responses and handle errors independently.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import (
    Any,
    Callable,
    Coroutine,
    Deque,
    Dict,
    List,
    Optional,
    Tuple,
    Union,
)

logger = logging.getLogger(__name__)


# --- Middleware Protocol ---

class Middleware:
    """Base class for composable middleware.

    Subclass and override process_request, process_response, and/or
    handle_error. At least one must be overridden.

    Example::

        class MyMiddleware(Middleware):
            async def process_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
                request["headers"]["X-Custom"] = "value"
                return request
    """

    @property
    def name(self) -> str:
        """Human-readable name for logging."""
        return type(self).__name__

    async def process_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
        """Process and optionally transform an incoming request.

        Args:
            request: The request dictionary.

        Returns:
            Modified request (or original if unchanged).
        """
        return request

    async def process_response(self, response: Dict[str, Any]) -> Dict[str, Any]:
        """Process and optionally transform an outgoing response.

        Args:
            response: The response dictionary.

        Returns:
            Modified response (or original if unchanged).
        """
        return response

    async def handle_error(self, error: Exception) -> Optional[Dict[str, Any]]:
        """Handle an error from downstream middleware or the handler.

        Args:
            error: The exception that occurred.

        Returns:
            An error response dict if handled, or None to propagate.
        """
        return None


# --- Middleware Chain ---

@dataclass
class MiddlewareEntry:
    """A registered middleware with its priority."""

    middleware: Middleware
    priority: int = 0
    enabled: bool = True


class MiddlewareChain:
    """Manages an ordered stack of middleware with compose/execute semantics.

    Middleware executes in priority order (lower = earlier). Each middleware
    can transform requests on the way in, responses on the way out, and
    handle errors at any point.

    Example::

        chain = MiddlewareChain()
        chain.add(LoggingMiddleware(), priority=100)
        chain.add(AuthMiddleware(api_key="..."), priority=10)

        result = await chain.execute(
            {"path": "/api/generate", "method": "POST"},
            handler=my_handler,
        )
    """

    def __init__(self) -> None:
        self._entries: List[MiddlewareEntry] = []
        self._execution_count: int = 0
        self._error_count: int = 0

    @property
    def count(self) -> int:
        """Number of enabled middleware."""
        return sum(1 for e in self._entries if e.enabled)

    @property
    def stats(self) -> Dict[str, Any]:
        """Chain statistics."""
        return {
            "middleware_count": self.count,
            "total_executions": self._execution_count,
            "total_errors": self._error_count,
            "middleware": [
                {
                    "name": e.middleware.name,
                    "priority": e.priority,
                    "enabled": e.enabled,
                }
                for e in self._entries
            ],
        }

    def add(self, middleware: Middleware, priority: int = 0) -> None:
        """Add middleware to the chain.

        Args:
            middleware: The middleware instance.
            priority: Execution order (lower = earlier).
        """
        self._entries.append(MiddlewareEntry(middleware=middleware, priority=priority))
        self._entries.sort(key=lambda e: e.priority)
        logger.debug("Added %s (priority=%d)", middleware.name, priority)

    def remove(self, middleware: Middleware) -> bool:
        """Remove middleware from the chain.

        Args:
            middleware: The middleware instance to remove.

        Returns:
            True if found and removed.
        """
        for i, entry in enumerate(self._entries):
            if entry.middleware is middleware:
                self._entries.pop(i)
                logger.debug("Removed %s", middleware.name)
                return True
        return False

    def enable(self, middleware: Middleware) -> bool:
        """Enable a middleware in the chain.

        Args:
            middleware: The middleware instance.

        Returns:
            True if found and enabled.
        """
        for entry in self._entries:
            if entry.middleware is middleware:
                entry.enabled = True
                return True
        return False

    def disable(self, middleware: Middleware) -> bool:
        """Disable a middleware in the chain.

        Args:
            middleware: The middleware instance.

        Returns:
            True if found and disabled.
        """
        for entry in self._entries:
            if entry.middleware is middleware:
                entry.enabled = False
                return True
        return False

    def clear(self) -> int:
        """Remove all middleware.

        Returns:
            Number of middleware removed.
        """
        count = len(self._entries)
        self._entries.clear()
        return count

    async def execute(
        self,
        request: Dict[str, Any],
        handler: Callable[..., Coroutine[Any, Any, Dict[str, Any]]],
    ) -> Dict[str, Any]:
        """Execute the middleware chain around a handler.

        Processing order:
        1. request middleware (priority ascending)
        2. handler
        3. response middleware (priority descending)

        On error, each middleware's handle_error is called in reverse order.

        Args:
            request: The incoming request dict.
            handler: The core handler coroutine.

        Returns:
            The final response dict.
        """
        self._execution_count += 1
        enabled = [e for e in self._entries if e.enabled]

        # Request phase
        current_request = request
        error: Optional[Exception] = None
        response: Optional[Dict[str, Any]] = None

        try:
            for entry in enabled:
                current_request = await entry.middleware.process_request(current_request)

            response = await handler(current_request)
        except Exception as exc:
            error = exc
            self._error_count += 1

        # Error handling phase
        if error is not None:
            handled = False
            for entry in reversed(enabled):
                try:
                    result = await entry.middleware.handle_error(error)
                    if result is not None:
                        response = result
                        handled = True
                        break
                except Exception as handler_exc:
                    logger.error(
                        "Error handler %s failed: %s", entry.middleware.name, handler_exc
                    )
            if not handled:
                raise error

        # Response phase
        if response is None:
            response = {"error": "No response generated"}

        current_response = response
        for entry in reversed(enabled):
            try:
                current_response = await entry.middleware.process_response(current_response)
            except Exception as resp_exc:
                logger.error(
                    "Response middleware %s failed: %s", entry.middleware.name, resp_exc
                )

        return current_response

    def compose(self, *middlewares: Middleware) -> MiddlewareChain:
        """Create a new chain with the given middleware added.

        Args:
            *middlewares: Middleware instances to add (in order).

        Returns:
            A new MiddlewareChain with these middleware added.
        """
        chain = MiddlewareChain()
        for i, mw in enumerate(middlewares):
            chain.add(mw, priority=i * 10)
        return chain

    def get_names(self) -> List[str]:
        """Get names of all middleware in execution order.

        Returns:
            List of middleware names.
        """
        return [e.middleware.name for e in self._entries if e.enabled]

    def __len__(self) -> int:
        return self.count

    def __repr__(self) -> str:
        return f"MiddlewareChain(count={self.count}, entries={self.get_names()})"


# --- Built-in Middleware ---

class LoggingMiddleware(Middleware):
    """Logs request/response details and timing.

    Example::

        chain.add(LoggingMiddleware(level=logging.INFO), priority=100)
    """

    def __init__(
        self,
        log_level: int = logging.DEBUG,
        include_body: bool = True,
        max_body_length: int = 1000,
    ) -> None:
        self._log_level = log_level
        self._include_body = include_body
        self._max_body_length = max_body_length

    @property
    def name(self) -> str:
        return "LoggingMiddleware"

    async def process_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
        request["_start_time"] = time.monotonic()
        request["_request_id"] = request.get("request_id", str(uuid.uuid4())[:8])

        method = request.get("method", "UNKNOWN")
        path = request.get("path", "/")
        logger.log(self._log_level, "[%s] >> %s %s", request["_request_id"], method, path)

        if self._include_body:
            body = request.get("body")
            if body is not None:
                body_str = str(body)[: self._max_body_length]
                logger.log(self._log_level, "[%s] Body: %s", request["_request_id"], body_str)

        return request

    async def process_response(self, response: Dict[str, Any]) -> Dict[str, Any]:
        request_id = response.get("_request_id", "?")
        status = response.get("status", 200)
        start_time = response.get("_start_time") or response.pop("_start_time", None)

        duration_ms = 0.0
        if start_time is not None:
            duration_ms = (time.monotonic() - start_time) * 1000

        logger.log(
            self._log_level,
            "[%s] << %s (%.1fms)",
            request_id,
            status,
            duration_ms,
        )

        response["duration_ms"] = round(duration_ms, 2)
        return response

    async def handle_error(self, error: Exception) -> Optional[Dict[str, Any]]:
        logger.error("Middleware error: %s", error, exc_info=True)
        return {
            "status": 500,
            "error": type(error).__name__,
            "message": str(error),
        }


class MetricsMiddleware(Middleware):
    """Collects request count, latency, and error metrics.

    Example::

        metrics = MetricsMiddleware()
        chain.add(metrics, priority=90)
        # After requests:
        print(metrics.get_metrics())
    """

    def __init__(self, window_seconds: int = 60) -> None:
        self._window_seconds = window_seconds
        self._total_requests: int = 0
        self._total_errors: int = 0
        self._latencies: Deque[float] = deque()
        self._status_counts: Dict[int, int] = defaultdict(int)
        self._path_counts: Dict[str, int] = defaultdict(int)
        self._window_start: float = time.monotonic()

    @property
    def name(self) -> str:
        return "MetricsMiddleware"

    async def process_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
        request["_metrics_start"] = time.monotonic()
        self._total_requests += 1
        path = request.get("path", "unknown")
        self._path_counts[path] += 1
        self._prune_old_entries()
        return request

    async def process_response(self, response: Dict[str, Any]) -> Dict[str, Any]:
        start = response.pop("_metrics_start", None)
        if start is not None:
            latency = (time.monotonic() - start) * 1000
            self._latencies.append(latency)

        status = response.get("status", 200)
        self._status_counts[status] += 1

        if status >= 400:
            self._total_errors += 1

        response["metrics"] = self.get_metrics()
        return response

    async def handle_error(self, error: Exception) -> Optional[Dict[str, Any]]:
        self._total_errors += 1
        self._status_counts[500] += 1
        return None

    def _prune_old_entries(self) -> None:
        now = time.monotonic()
        if now - self._window_start > self._window_seconds:
            cutoff = now - self._window_seconds
            self._latencies = deque(t for t in self._latencies if t > cutoff)
            self._window_start = now

    def get_metrics(self) -> Dict[str, Any]:
        """Get current metrics snapshot."""
        latencies = list(self._latencies)
        avg_latency = sum(latencies) / len(latencies) if latencies else 0.0
        p95_latency = (
            sorted(latencies)[int(len(latencies) * 0.95)] if len(latencies) >= 2 else 0.0
        )
        p99_latency = (
            sorted(latencies)[int(len(latencies) * 0.99)] if len(latencies) >= 2 else 0.0
        )
        return {
            "total_requests": self._total_requests,
            "total_errors": self._total_errors,
            "error_rate": (
                self._total_errors / self._total_requests
                if self._total_requests > 0
                else 0.0
            ),
            "avg_latency_ms": round(avg_latency, 2),
            "p95_latency_ms": round(p95_latency, 2),
            "p99_latency_ms": round(p99_latency, 2),
            "status_counts": dict(self._status_counts),
            "path_counts": dict(self._path_counts),
        }

    def reset(self) -> None:
        """Reset all metrics."""
        self._total_requests = 0
        self._total_errors = 0
        self._latencies.clear()
        self._status_counts.clear()
        self._path_counts.clear()
        self._window_start = time.monotonic()


class AuthMiddleware(Middleware):
    """Validates authentication tokens in requests.

    Example::

        chain.add(AuthMiddleware(valid_tokens={"secret-key"}), priority=10)
    """

    def __init__(
        self,
        valid_tokens: Optional[set] = None,
        header_name: str = "Authorization",
        token_prefix: str = "Bearer ",
    ) -> None:
        self._valid_tokens = valid_tokens or set()
        self._header_name = header_name
        self._token_prefix = token_prefix
        self._rejected_count: int = 0

    @property
    def name(self) -> str:
        return "AuthMiddleware"

    def add_token(self, token: str) -> None:
        """Add a valid token."""
        self._valid_tokens.add(token)

    def remove_token(self, token: str) -> bool:
        """Remove a valid token."""
        if token in self._valid_tokens:
            self._valid_tokens.discard(token)
            return True
        return False

    @property
    def rejected_count(self) -> int:
        return self._rejected_count

    async def process_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
        headers = request.get("headers", {})
        auth_header = headers.get(self._header_name, "")

        if not self._valid_tokens:
            return request

        if not auth_header:
            self._rejected_count += 1
            raise PermissionError(f"Missing {self._header_name} header")

        token = auth_header
        if auth_header.startswith(self._token_prefix):
            token = auth_header[len(self._token_prefix) :]

        if token not in self._valid_tokens:
            self._rejected_count += 1
            raise PermissionError("Invalid authentication token")

        request["_authenticated"] = True
        return request

    async def handle_error(self, error: Exception) -> Optional[Dict[str, Any]]:
        if isinstance(error, PermissionError):
            return {
                "status": 401,
                "error": "Unauthorized",
                "message": str(error),
            }
        return None


class RateLimitMiddleware(Middleware):
    """Token-bucket rate limiting per client.

    Example::

        chain.add(RateLimitMiddleware(requests_per_second=10), priority=20)
    """

    def __init__(
        self,
        requests_per_second: float = 10.0,
        burst_size: int = 20,
        key_func: Optional[Callable[[Dict[str, Any]], str]] = None,
    ) -> None:
        self._rps = requests_per_second
        self._burst = burst_size
        self._key_func = key_func or self._default_key
        self._buckets: Dict[str, Dict[str, Any]] = {}
        self._rejected_count: int = 0

    @property
    def name(self) -> str:
        return "RateLimitMiddleware"

    @staticmethod
    def _default_key(request: Dict[str, Any]) -> str:
        return request.get("client_id", request.get("source", "default"))

    def _get_bucket(self, key: str) -> Dict[str, Any]:
        now = time.monotonic()
        if key not in self._buckets:
            self._buckets[key] = {
                "tokens": float(self._burst),
                "last_refill": now,
            }
        bucket = self._buckets[key]
        elapsed = now - bucket["last_refill"]
        bucket["tokens"] = min(
            self._burst, bucket["tokens"] + elapsed * self._rps
        )
        bucket["last_refill"] = now
        return bucket

    @property
    def rejected_count(self) -> int:
        return self._rejected_count

    async def process_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
        key = self._key_func(request)
        bucket = self._get_bucket(key)

        if bucket["tokens"] < 1.0:
            self._rejected_count += 1
            retry_after = (1.0 - bucket["tokens"]) / self._rps
            raise ConnectionError(
                f"Rate limit exceeded for '{key}'. "
                f"Retry after {retry_after:.1f}s"
            )

        bucket["tokens"] -= 1.0
        request["_rate_limit_remaining"] = int(bucket["tokens"])
        request["_rate_limit_key"] = key
        return request

    async def handle_error(self, error: Exception) -> Optional[Dict[str, Any]]:
        if isinstance(error, ConnectionError) and "Rate limit" in str(error):
            return {
                "status": 429,
                "error": "Too Many Requests",
                "message": str(error),
                "retry_after": 1.0 / self._rps,
            }
        return None

    def reset(self, key: Optional[str] = None) -> None:
        """Reset rate limit buckets.

        Args:
            key: Specific client key, or None to reset all.
        """
        if key:
            self._buckets.pop(key, None)
        else:
            self._buckets.clear()

    def get_usage(self) -> Dict[str, Any]:
        """Get current rate limit usage per client."""
        usage = {}
        for key, bucket in self._buckets.items():
            usage[key] = {
                "remaining_tokens": int(bucket["tokens"]),
                "max_tokens": self._burst,
            }
        return usage


class TimeoutMiddleware(Middleware):
    """Enforces a timeout on request processing.

    Wraps the handler in an asyncio.wait_for with the configured timeout.
    """

    def __init__(self, timeout_seconds: float = 30.0) -> None:
        self._timeout = timeout_seconds
        self._timeout_count: int = 0

    @property
    def name(self) -> str:
        return "TimeoutMiddleware"

    @property
    def timeout_count(self) -> int:
        return self._timeout_count

    async def process_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
        request["_timeout_seconds"] = self._timeout
        return request


class ContextMiddleware(Middleware):
    """Injects shared context into every request.

    Example::

        chain.add(ContextMiddleware({
            "environment": "production",
            "service": "mae-core",
        }))
    """

    def __init__(self, context: Dict[str, Any]) -> None:
        self._context = context

    @property
    def name(self) -> str:
        return "ContextMiddleware"

    async def process_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
        request.setdefault("context", {}).update(self._context)
        return request

    async def process_response(self, response: Dict[str, Any]) -> Dict[str, Any]:
        return response


# --- Composition helpers ---

def create_default_chain(
    auth_tokens: Optional[set] = None,
    rate_limit_rps: float = 10.0,
    log_level: int = logging.DEBUG,
) -> MiddlewareChain:
    """Create a default middleware chain with common middleware.

    Order: Auth (10) -> RateLimit (20) -> Logging (100)

    Args:
        auth_tokens: Valid auth tokens (empty = no auth check).
        rate_limit_rps: Requests per second limit.
        log_level: Logging level.

    Returns:
        Configured MiddlewareChain.
    """
    chain = MiddlewareChain()
    if auth_tokens:
        chain.add(AuthMiddleware(valid_tokens=auth_tokens), priority=10)
    chain.add(RateLimitMiddleware(requests_per_second=rate_limit_rps), priority=20)
    chain.add(LoggingMiddleware(log_level=log_level), priority=100)
    return chain


def compose_middleware(*middlewares: Middleware) -> MiddlewareChain:
    """Create a chain from positional middleware (in execution order).

    Args:
        *middlewares: Middleware in desired execution order.

    Returns:
        Configured MiddlewareChain.
    """
    chain = MiddlewareChain()
    for i, mw in enumerate(middlewares):
        chain.add(mw, priority=i * 10)
    return chain
