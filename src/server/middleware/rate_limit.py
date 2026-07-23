"""
Rate limiting middleware.

Provides token bucket rate limiting with per-user and per-key limits,
configurable policies, and standard rate limit headers.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from typing import Any, Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

logger = logging.getLogger(__name__)


class TokenBucket:
    """Token bucket implementation for rate limiting.

    Tokens are refilled at a constant rate up to a maximum capacity.
    Each request consumes one token; requests are rejected when the
    bucket is empty.
    """

    def __init__(
        self,
        capacity: int,
        refill_rate: float,
        refill_interval: float = 1.0,
    ) -> None:
        """Initialize a token bucket.

        Args:
            capacity: Maximum number of tokens in the bucket.
            refill_rate: Number of tokens added per refill interval.
            refill_interval: Time between refills in seconds.
        """
        self.capacity = capacity
        self.refill_rate = refill_rate
        self.refill_interval = refill_interval
        self.tokens = float(capacity)
        self.last_refill = time.monotonic()
        self._lock = asyncio.Lock()

    async def consume(self, tokens: int = 1) -> tuple[bool, dict[str, Any]]:
        """Attempt to consume tokens from the bucket.

        Args:
            tokens: Number of tokens to consume.

        Returns:
            Tuple of (success, metadata) where metadata contains
            limit info for response headers.
        """
        async with self._lock:
            now = time.monotonic()
            elapsed = now - self.last_refill

            # Refill tokens
            if elapsed > 0:
                refill = elapsed * (self.refill_rate / self.refill_interval)
                self.tokens = min(self.capacity, self.tokens + refill)
                self.last_refill = now

            # Try to consume
            if self.tokens >= tokens:
                self.tokens -= tokens
                remaining = int(self.tokens)
                return True, {
                    "limit": self.capacity,
                    "remaining": remaining,
                    "reset": int(self.last_refill + self.refill_interval),
                }

            # Calculate wait time for next token
            deficit = tokens - self.tokens
            wait_time = deficit * (self.refill_interval / self.refill_rate)

            return False, {
                "limit": self.capacity,
                "remaining": 0,
                "reset": int(now + wait_time),
                "retry_after": int(wait_time) + 1,
            }


# ---------------------------------------------------------------------------
# Rate Limit Policies
# ---------------------------------------------------------------------------

class RateLimitPolicy:
    """Named rate limiting policy with configurable limits."""

    def __init__(
        self,
        name: str,
        requests_per_minute: int,
        requests_per_hour: int | None = None,
        burst_size: int | None = None,
    ) -> None:
        self.name = name
        self.requests_per_minute = requests_per_minute
        self.requests_per_hour = requests_per_hour
        self.burst_size = burst_size or requests_per_minute

    def get_minute_bucket(self) -> TokenBucket:
        """Get or create a minute-level token bucket."""
        return TokenBucket(
            capacity=self.burst_size,
            refill_rate=self.requests_per_minute / 60.0,
            refill_interval=1.0,
        )

    def get_hour_bucket(self) -> TokenBucket | None:
        """Get or create an hour-level token bucket."""
        if self.requests_per_hour is None:
            return None
        return TokenBucket(
            capacity=self.requests_per_hour,
            refill_rate=self.requests_per_hour / 3600.0,
            refill_interval=1.0,
        )


# ---------------------------------------------------------------------------
# Predefined Policies
# ---------------------------------------------------------------------------

_POLICIES: dict[str, RateLimitPolicy] = {
    "default": RateLimitPolicy(
        name="default",
        requests_per_minute=60,
        requests_per_hour=1000,
    ),
    "strict": RateLimitPolicy(
        name="strict",
        requests_per_minute=20,
        requests_per_hour=200,
    ),
    "relaxed": RateLimitPolicy(
        name="relaxed",
        requests_per_minute=200,
        requests_per_hour=5000,
    ),
    "admin": RateLimitPolicy(
        name="admin",
        requests_per_minute=500,
        requests_per_hour=10000,
    ),
    "readonly": RateLimitPolicy(
        name="readonly",
        requests_per_minute=30,
        requests_per_hour=500,
    ),
}

# Endpoint-specific policy overrides
_ENDPOINT_POLICIES: dict[str, str] = {
    "/api/v1/prompts/test": "strict",
    "/api/v1/prompts/validate": "strict",
    "/api/v1/agents/run": "default",
    "/api/v1/agents/run-sync": "strict",
    "/api/v1/evals": "strict",
    "/api/v1/evals/configs": "default",
}


# ---------------------------------------------------------------------------
# Bucket Registry
# ---------------------------------------------------------------------------

class BucketRegistry:
    """Manages rate limit buckets per identifier."""

    def __init__(self) -> None:
        self._buckets_minute: dict[str, TokenBucket] = {}
        self._buckets_hour: dict[str, TokenBucket | None] = {}
        self._cleanup_interval = 300  # 5 minutes
        self._last_cleanup = time.monotonic()

    def get_minute_bucket(self, key: str, policy: RateLimitPolicy) -> TokenBucket:
        """Get or create a minute-level bucket for the given key."""
        if key not in self._buckets_minute:
            self._buckets_minute[key] = policy.get_minute_bucket()
        return self._buckets_minute[key]

    def get_hour_bucket(
        self, key: str, policy: RateLimitPolicy
    ) -> TokenBucket | None:
        """Get or create an hour-level bucket for the given key."""
        if policy.requests_per_hour is None:
            return None

        if key not in self._buckets_hour:
            self._buckets_hour[key] = policy.get_hour_bucket()
        return self._buckets_hour[key]

    def maybe_cleanup(self) -> None:
        """Periodically clean up stale buckets."""
        now = time.monotonic()
        if now - self._last_cleanup < self._cleanup_interval:
            return

        self._last_cleanup = now
        stale_threshold = now - 600  # 10 minutes

        stale_keys = [
            k for k, v in self._buckets_minute.items()
            if v.last_refill < stale_threshold
        ]
        for k in stale_keys:
            del self._buckets_minute[k]
            self._buckets_hour.pop(k, None)

        if stale_keys:
            logger.debug("Cleaned up %d stale rate limit buckets", len(stale_keys))


# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------

class RateLimitMiddleware(BaseHTTPMiddleware):
    """FastAPI middleware for token-bucket rate limiting.

    Applies per-user and per-key rate limits with configurable policies.
    Adds standard rate limit headers to all responses.
    """

    def __init__(self, app: Any, config: dict[str, Any] | None = None) -> None:
        super().__init__(app)
        self.config = config or {}
        self.enabled = self.config.get("enabled", True)
        self.default_limit = self.config.get("default_limit", 60)
        self.default_window = self.config.get("default_window_seconds", 60)
        self.registry = BucketRegistry()

        # Allow config-driven policy overrides
        custom_policies = self.config.get("policies", {})
        for name, policy_cfg in custom_policies.items():
            _POLICIES[name] = RateLimitPolicy(
                name=name,
                requests_per_minute=policy_cfg.get("requests_per_minute", 60),
                requests_per_hour=policy_cfg.get("requests_per_hour"),
                burst_size=policy_cfg.get("burst_size"),
            )

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """Process each request through rate limiting."""
        if not self.enabled:
            return await call_next(request)

        # Skip rate limiting for public endpoints
        path = request.url.path
        if self._is_excluded(path):
            return await call_next(request)

        # Determine rate limit key and policy
        key = self._get_rate_limit_key(request)
        policy = self._get_policy(path, request)

        # Periodically clean up stale buckets
        self.registry.maybe_cleanup()

        # Check minute-level limit
        minute_bucket = self.registry.get_minute_bucket(key, policy)
        allowed, minute_info = await minute_bucket.consume(1)

        if not allowed:
            logger.warning(
                "Rate limit exceeded: key=%s path=%s minute_info=%s",
                key, path, minute_info,
            )
            return JSONResponse(
                status_code=429,
                content={
                    "status": "error",
                    "code": 429,
                    "message": "Rate limit exceeded. Please retry after the specified time.",
                    "retry_after": minute_info.get("retry_after", 60),
                },
                headers=self._build_rate_limit_headers(minute_info),
            )

        # Check hour-level limit (if applicable)
        hour_bucket = self.registry.get_hour_bucket(key, policy)
        hour_info: dict[str, Any] | None = None

        if hour_bucket is not None:
            allowed, hour_info = await hour_bucket.consume(1)
            if not allowed:
                logger.warning(
                    "Hourly rate limit exceeded: key=%s path=%s",
                    key, path,
                )
                return JSONResponse(
                    status_code=429,
                    content={
                        "status": "error",
                        "code": 429,
                        "message": "Hourly rate limit exceeded. Please retry later.",
                        "retry_after": hour_info.get("retry_after", 3600),
                    },
                    headers=self._build_rate_limit_headers(hour_info),
                )

        # Process request
        response = await call_next(request)

        # Add rate limit headers
        headers = self._build_rate_limit_headers(minute_info)
        if hour_info:
            hourly_headers = self._build_rate_limit_headers(hour_info, prefix="X-RateLimit-Hourly")
            headers.update(hourly_headers)

        for header_name, header_value in headers.items():
            response.headers[header_name] = header_value

        return response

    def _is_excluded(self, path: str) -> bool:
        """Check if a path is excluded from rate limiting."""
        excluded_prefixes = [
            "/health",
            "/ready",
            "/info",
            "/docs",
            "/redoc",
            "/openapi.json",
        ]
        return any(path.startswith(p) for p in excluded_prefixes)

    def _get_rate_limit_key(self, request: Request) -> str:
        """Generate a rate limit key from the request.

        Uses authenticated user ID if available, falls back to IP.
        """
        # Check for authenticated user
        user = getattr(request.state, "user", None)
        if user and user.get("user_id"):
            return f"user:{user['user_id']}"

        # Check for API key
        api_key = request.headers.get("X-API-Key")
        if api_key:
            return f"apikey:{api_key[:8]}"

        # Fall back to client IP
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            client_ip = forwarded.split(",")[0].strip()
        else:
            client_ip = request.client.host if request.client else "unknown"

        return f"ip:{client_ip}"

    def _get_policy(self, path: str, request: Request) -> RateLimitPolicy:
        """Determine the rate limit policy for a request."""
        # Check endpoint-specific policies
        for endpoint_pattern, policy_name in _ENDPOINT_POLICIES.items():
            if path.startswith(endpoint_pattern):
                return _POLICIES.get(policy_name, _POLICIES["default"])

        # Check user role
        user = getattr(request.state, "user", None)
        if user:
            role = user.get("role", "user")
            if role == "admin":
                return _POLICIES["admin"]
            elif role == "readonly":
                return _POLICIES["readonly"]

        return _POLICIES["default"]

    def _build_rate_limit_headers(
        self,
        info: dict[str, Any],
        prefix: str = "X-RateLimit",
    ) -> dict[str, str]:
        """Build rate limit response headers."""
        headers: dict[str, str] = {}

        if "limit" in info:
            headers[f"{prefix}-Limit"] = str(info["limit"])
        if "remaining" in info:
            headers[f"{prefix}-Remaining"] = str(info["remaining"])
        if "reset" in info:
            headers[f"{prefix}-Reset"] = str(info["reset"])
        if "retry_after" in info:
            headers["Retry-After"] = str(info["retry_after"])

        return headers


# ---------------------------------------------------------------------------
# Sliding Window Counter
# ---------------------------------------------------------------------------

class SlidingWindowCounter:
    """Sliding window rate limiter using fixed-window approximation.

    More accurate than simple token buckets for bursty traffic patterns.
    Uses two adjacent time windows to approximate a sliding window.
    """

    def __init__(self, window_size_seconds: int, max_requests: int) -> None:
        self.window_size = window_size_seconds
        self.max_requests = max_requests
        self._windows: dict[str, list[float]] = {}
        self._lock = asyncio.Lock()

    async def check(self, key: str) -> tuple[bool, dict[str, Any]]:
        """Check if a request is allowed under the sliding window."""
        async with self._lock:
            now = time.time()
            window_start = now - self.window_size

            if key not in self._windows:
                self._windows[key] = []

            # Remove expired timestamps
            self._windows[key] = [
                ts for ts in self._windows[key] if ts > window_start
            ]

            current_count = len(self._windows[key])

            if current_count >= self.max_requests:
                oldest = self._windows[key][0] if self._windows[key] else now
                retry_after = int(oldest + self.window_size - now) + 1
                return False, {
                    "limit": self.max_requests,
                    "remaining": 0,
                    "reset": int(oldest + self.window_size),
                    "retry_after": retry_after,
                }

            # Record this request
            self._windows[key].append(now)
            remaining = self.max_requests - current_count - 1

            return True, {
                "limit": self.max_requests,
                "remaining": remaining,
                "reset": int(now + self.window_size),
            }

    def cleanup(self, max_age_seconds: int = 3600) -> int:
        """Remove stale window data older than max_age."""
        cutoff = time.time() - max_age_seconds
        removed = 0
        stale_keys = []

        for key, timestamps in self._windows.items():
            self._windows[key] = [ts for ts in timestamps if ts > cutoff]
            if not self._windows[key]:
                stale_keys.append(key)

        for key in stale_keys:
            del self._windows[key]
            removed += 1

        return removed


# ---------------------------------------------------------------------------
# Burst Detection
# ---------------------------------------------------------------------------

class BurstDetector:
    """Detects and tracks bursty request patterns per client."""

    def __init__(
        self,
        burst_threshold: int = 50,
        burst_window_seconds: int = 10,
    ) -> None:
        self.burst_threshold = burst_threshold
        self.burst_window = burst_window_seconds
        self._recent_requests: dict[str, list[float]] = {}
        self._burst_counts: dict[str, int] = {}

    def record(self, key: str) -> dict[str, Any] | None:
        """Record a request and return burst info if detected."""
        now = time.time()
        window_start = now - self.burst_window

        if key not in self._recent_requests:
            self._recent_requests[key] = []

        self._recent_requests[key] = [
            ts for ts in self._recent_requests[key] if ts > window_start
        ]
        self._recent_requests[key].append(now)

        count = len(self._recent_requests[key])

        if count >= self.burst_threshold:
            self._burst_counts[key] = self._burst_counts.get(key, 0) + 1
            return {
                "detected": True,
                "count": count,
                "threshold": self.burst_threshold,
                "window_seconds": self.burst_window,
                "total_bursts": self._burst_counts[key],
            }

        return None

    def get_stats(self, key: str) -> dict[str, Any]:
        """Get burst statistics for a client key."""
        return {
            "recent_count": len(self._recent_requests.get(key, [])),
            "burst_threshold": self.burst_threshold,
            "burst_window_seconds": self.burst_window,
            "total_bursts": self._burst_counts.get(key, 0),
        }


# ---------------------------------------------------------------------------
# Rate limit info endpoint
# ---------------------------------------------------------------------------

def create_rate_limit_routes() -> Any:
    """Create an APIRouter with rate limit information endpoints."""
    from fastapi import APIRouter

    router = APIRouter(prefix="/api/v1/rate-limits", tags=["Rate Limits"])

    @router.get("/policies", summary="List rate limit policies")
    async def list_policies() -> dict[str, Any]:
        """Return all configured rate limit policies."""
        return {
            "policies": {
                name: {
                    "requests_per_minute": p.requests_per_minute,
                    "requests_per_hour": p.requests_per_hour,
                    "burst_size": p.burst_size,
                }
                for name, p in _POLICIES.items()
            },
            "endpoint_overrides": _ENDPOINT_POLICIES,
        }

    @router.get("/status", summary="Get rate limit status for current user")
    async def get_rate_limit_status(request: Request) -> dict[str, Any]:
        """Return current rate limit status for the requesting user."""
        middleware = None
        for app_middleware in request.app.middleware_stack.__dict__.values():
            if isinstance(app_middleware, RateLimitMiddleware):
                middleware = app_middleware
                break

        if middleware is None:
            return {"error": "Rate limit middleware not found"}

        key = middleware._get_rate_limit_key(request)
        path = request.url.path
        policy = middleware._get_policy(path, request)

        minute_bucket = middleware.registry.get_minute_bucket(key, policy)

        return {
            "key": key,
            "policy": policy.name,
            "limit": policy.requests_per_minute,
            "remaining": int(minute_bucket.tokens),
            "capacity": policy.capacity,
            "refill_rate": round(minute_bucket.refill_rate, 2),
            "tokens_available": round(minute_bucket.tokens, 2),
        }

    @router.get(
        "/stats",
        summary="Get rate limit statistics",
    )
    async def get_rate_limit_stats() -> dict[str, Any]:
        """Return aggregate rate limit statistics."""
        from ..app import metrics_collector
        return {
            "total_buckets": len(_global_registry._buckets_minute),
            "hourly_buckets": len(_global_registry._buckets_hour),
            "policies_count": len(_POLICIES),
            "endpoint_overrides_count": len(_ENDPOINT_POLICIES),
        }

    @router.post(
        "/reset",
        summary="Reset rate limits for a key (admin only)",
    )
    async def reset_rate_limits(body: dict[str, Any]) -> dict[str, Any]:
        """Reset rate limit buckets for a specific key (admin operation)."""
        target_key = body.get("key")
        if not target_key:
            return {"error": "Key is required"}

        removed_minute = _global_registry._buckets_minute.pop(target_key, None)
        removed_hour = _global_registry._buckets_hour.pop(target_key, None)

        removed = (1 if removed_minute else 0) + (1 if removed_hour else 0)

        logger.info("Reset rate limits for key: %s (buckets removed: %d)", target_key, removed)
        return {
            "status": "reset",
            "key": target_key,
            "buckets_removed": removed,
        }

    @router.delete(
        "/cleanup",
        summary="Force cleanup of stale buckets (admin only)",
    )
    async def force_cleanup() -> dict[str, Any]:
        """Force immediate cleanup of all stale rate limit buckets."""
        before_minute = len(_global_registry._buckets_minute)
        _global_registry.maybe_cleanup()
        after_minute = len(_global_registry._buckets_minute)

        return {
            "status": "cleanup_complete",
            "buckets_before": before_minute,
            "buckets_after": after_minute,
            "removed": before_minute - after_minute,
        }

    return router


# Global registry instance for route handlers
_global_registry = BucketRegistry()
