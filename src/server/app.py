"""
FastAPI application for the Multi-Agent Engineering System server.

Provides the main application factory, middleware wiring, lifespan management,
exception handlers, event hooks, configuration management, and OpenAPI documentation.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
import time
import uuid
from contextlib import asynccontextmanager
from enum import Enum
from typing import Any, AsyncGenerator, Callable

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .middleware.auth import AuthenticationMiddleware
from .middleware.logging_mw import RequestLoggingMiddleware
from .middleware.rate_limit import RateLimitMiddleware

logger = logging.getLogger(__name__)

APP_TITLE = "Multi-Agent Engineering System API"
APP_DESCRIPTION = (
    "Production API server for prompt management, agent orchestration, "
    "graph-based workflows, and evaluation pipelines. Provides comprehensive "
    "REST APIs for the multi-agent system with JWT authentication, rate limiting, "
    "and structured logging."
)
APP_VERSION = "1.0.0"
APP_CONTACT = {
    "name": "MAES Support",
    "email": "support@maes.example.com",
}
APP_LICENSE = {
    "name": "MIT",
    "url": "https://opensource.org/licenses/MIT",
}

STARTUP_COMPLETE = False


# ---------------------------------------------------------------------------
# Event System
# ---------------------------------------------------------------------------

class EventType(str, Enum):
    """Application event types."""
    STARTUP = "startup"
    SHUTDOWN = "shutdown"
    REQUEST = "request"
    ERROR = "error"
    METRICS = "metrics"


class EventBus:
    """Simple async event bus for application-wide notifications."""

    def __init__(self) -> None:
        self._handlers: dict[EventType, list[Callable]] = {}
        self._event_history: list[dict[str, Any]] = []
        self._max_history = 1000

    def on(self, event_type: EventType, handler: Callable) -> None:
        """Register an event handler."""
        if event_type not in self._handlers:
            self._handlers[event_type] = []
        self._handlers[event_type].append(handler)

    def off(self, event_type: EventType, handler: Callable) -> None:
        """Unregister an event handler."""
        if event_type in self._handlers:
            self._handlers[event_type] = [
                h for h in self._handlers[event_type] if h != handler
            ]

    async def emit(self, event_type: EventType, data: dict[str, Any] | None = None) -> None:
        """Emit an event to all registered handlers."""
        event = {
            "type": event_type,
            "timestamp": time.time(),
            "data": data or {},
        }

        # Store in history
        self._event_history.append(event)
        if len(self._event_history) > self._max_history:
            self._event_history = self._event_history[-self._max_history:]

        # Dispatch to handlers
        handlers = self._handlers.get(event_type, [])
        for handler in handlers:
            try:
                if asyncio.iscoroutinefunction(handler):
                    await handler(event)
                else:
                    handler(event)
            except Exception as e:
                logger.error("Event handler error for %s: %s", event_type, e)

    def get_history(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return recent event history."""
        return self._event_history[-limit:]


# Global event bus instance
event_bus = EventBus()


# ---------------------------------------------------------------------------
# Metrics Collector
# ---------------------------------------------------------------------------

class MetricsCollector:
    """Collects and aggregates application metrics."""

    def __init__(self) -> None:
        self._start_time = time.monotonic()
        self._request_count = 0
        self._error_count = 0
        self._response_times: list[float] = []
        self._max_response_times = 10000

    def record_request(self, method: str, path: str, status_code: int, duration_ms: float) -> None:
        """Record a completed request."""
        self._request_count += 1
        if status_code >= 400:
            self._error_count += 1

        self._response_times.append(duration_ms)
        if len(self._response_times) > self._max_response_times:
            self._response_times = self._response_times[-self._max_response_times:]

    def get_metrics(self) -> dict[str, Any]:
        """Return current metrics snapshot."""
        uptime = time.monotonic() - self._start_time
        avg_response = (
            sum(self._response_times) / len(self._response_times)
            if self._response_times
            else 0
        )
        p99 = 0.0
        if self._response_times:
            sorted_times = sorted(self._response_times)
            p99_idx = int(len(sorted_times) * 0.99)
            p99 = sorted_times[min(p99_idx, len(sorted_times) - 1)]

        return {
            "uptime_seconds": round(uptime, 2),
            "total_requests": self._request_count,
            "total_errors": self._error_count,
            "error_rate": round(self._error_count / max(self._request_count, 1), 4),
            "avg_response_ms": round(avg_response, 2),
            "p99_response_ms": round(p99, 2),
            "requests_per_second": round(self._request_count / max(uptime, 1), 2),
        }


# Global metrics collector
metrics_collector = MetricsCollector()


# ---------------------------------------------------------------------------
# Configuration Management
# ---------------------------------------------------------------------------

class ConfigManager:
    """Manages application configuration with environment variable overrides."""

    def __init__(self) -> None:
        self._config: dict[str, Any] = {}
        self._overrides: dict[str, Any] = {}

    def load(self, base_config: dict[str, Any]) -> dict[str, Any]:
        """Load configuration with environment overrides."""
        self._config = base_config.copy()
        self._apply_env_overrides()
        self._apply_direct_overrides()
        return self._config

    def _apply_env_overrides(self) -> None:
        """Apply environment variable overrides for common settings."""
        env_map = {
            "MAES_CORS_ORIGINS": ("cors_origins", lambda v: v.split(",")),
            "MAES_JWT_SECRET": ("auth.jwt_secret", str),
            "MAES_RATE_LIMIT_ENABLED": ("rate_limit.enabled", lambda v: v.lower() == "true"),
            "MAES_RATE_LIMIT_DEFAULT": ("rate_limit.default_limit", int),
            "MAES_LOG_LEVEL": ("log_level", str),
            "MAES_AUTH_REQUIRED": ("auth.require_auth", lambda v: v.lower() == "true"),
        }

        for env_key, (config_path, converter) in env_map.items():
            env_val = os.environ.get(env_key)
            if env_val is not None:
                self._set_nested(self._config, config_path, converter(env_val))

    def _apply_direct_overrides(self) -> None:
        """Apply direct configuration overrides."""
        for key, value in self._overrides.items():
            if isinstance(value, dict) and isinstance(self._config.get(key), dict):
                self._config[key].update(value)
            else:
                self._config[key] = value

    def override(self, key: str, value: Any) -> None:
        """Set a direct configuration override."""
        self._overrides[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        """Get a configuration value using dot notation."""
        return self._get_nested(self._config, key, default)

    @staticmethod
    def _set_nested(d: dict, key: str, value: Any) -> None:
        """Set a value using dot notation (e.g., 'auth.jwt_secret')."""
        keys = key.split(".")
        for k in keys[:-1]:
            d = d.setdefault(k, {})
        d[keys[-1]] = value

    @staticmethod
    def _get_nested(d: dict, key: str, default: Any = None) -> Any:
        """Get a value using dot notation."""
        keys = key.split(".")
        for k in keys:
            if isinstance(d, dict):
                d = d.get(k)
            else:
                return default
        return d if d is not None else default


# Global config manager
config_manager = ConfigManager()


# ---------------------------------------------------------------------------
# Application Lifespan
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan handler for startup/shutdown resources."""
    global STARTUP_COMPLETE

    logger.info("Starting %s v%s", APP_TITLE, APP_VERSION)
    logger.info("Python %s on %s", sys.version.split()[0], sys.platform)

    app.state.start_time = time.monotonic()
    app.state.request_count = 0
    app.state.config = config_manager.load(_DEFAULT_CONFIG)

    # Emit startup event
    await event_bus.emit(EventType.STARTUP, {"version": APP_VERSION})

    # Initialize shared resources
    await _initialize_resources(app)
    STARTUP_COMPLETE = True
    logger.info("Startup complete. Server is ready.")

    # Set up signal handlers for graceful shutdown
    _setup_signal_handlers()

    yield

    # Shutdown
    logger.info("Shutting down server...")
    await event_bus.emit(EventType.SHUTDOWN, {})
    await _cleanup_resources(app)
    logger.info("Shutdown complete.")


def _setup_signal_handlers() -> None:
    """Register signal handlers for graceful shutdown."""
    if sys.platform != "win32":
        loop = asyncio.get_event_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, lambda: asyncio.ensure_future(_shutdown_handler()))


async def _shutdown_handler() -> None:
    """Handle graceful shutdown signal."""
    logger.info("Received shutdown signal, initiating graceful shutdown...")
    tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


async def _initialize_resources(app: FastAPI) -> None:
    """Initialize databases, caches, and other shared resources."""
    # Database pool initialization (placeholder)
    app.state.db_pool = None

    # Cache initialization (placeholder)
    app.state.cache = None

    # Initialize event bus with default handlers
    event_bus.on(EventType.ERROR, _log_error_event)

    logger.info("Resource initialization complete.")


async def _log_error_event(event: dict[str, Any]) -> None:
    """Default error event handler."""
    logger.error("Application error event: %s", event.get("data", {}))


async def _cleanup_resources(app: FastAPI) -> None:
    """Release resources acquired during startup."""
    if getattr(app.state, "db_pool", None) is not None:
        try:
            await app.state.db_pool.close()
        except Exception as e:
            logger.error("Error closing database pool: %s", e)

    if getattr(app.state, "cache", None) is not None:
        try:
            await app.state.cache.close()
        except Exception as e:
            logger.error("Error closing cache: %s", e)

    logger.info("Resources cleaned up.")


# ---------------------------------------------------------------------------
# Application Factory
# ---------------------------------------------------------------------------

def create_app(config: dict[str, Any] | None = None) -> FastAPI:
    """Application factory.

    Creates and configures a FastAPI application with all middleware,
    exception handlers, and route registrations.

    Args:
        config: Optional configuration overrides.

    Returns:
        Configured FastAPI application instance.
    """
    cfg = _load_config(config)

    app = FastAPI(
        title=APP_TITLE,
        description=APP_DESCRIPTION,
        version=APP_VERSION,
        contact=APP_CONTACT,
        license_info=APP_LICENSE,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
        openapi_tags=[
            {"name": "Prompts", "description": "Prompt CRUD, testing, versioning"},
            {"name": "Agents", "description": "Agent execution, status, configuration"},
            {"name": "Graphs", "description": "Graph workflows, execution, visualization"},
            {"name": "Evaluation", "description": "Evaluation runs, results, comparison"},
            {"name": "System", "description": "Health, readiness, metrics, events"},
            {"name": "Authentication", "description": "JWT tokens, API keys, RBAC"},
            {"name": "Rate Limits", "description": "Rate limit policies and status"},
        ],
    )

    app.state.config = cfg
    app.state.event_bus = event_bus
    app.state.metrics = metrics_collector

    # ---- Middleware (order matters: outermost first) ----
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.get("cors_origins", ["*"]),
        allow_credentials=cfg.get("cors_credentials", True),
        allow_methods=cfg.get("cors_methods", ["*"]),
        allow_headers=cfg.get("cors_headers", ["*"]),
        expose_headers=["X-Request-ID", "X-RateLimit-Limit", "X-RateLimit-Remaining"],
    )
    app.add_middleware(RateLimitMiddleware, config=cfg.get("rate_limit", {}))
    app.add_middleware(AuthenticationMiddleware, config=cfg.get("auth", {}))
    app.add_middleware(RequestLoggingMiddleware)

    # ---- Exception handlers ----
    _register_exception_handlers(app)

    # ---- Routes ----
    _register_routes(app)

    # ---- Middleware hooks for metrics ----
    _register_middleware_hooks(app)

    return app


# ---------------------------------------------------------------------------
# Middleware Hooks
# ---------------------------------------------------------------------------

def _register_middleware_hooks(app: FastAPI) -> None:
    """Register request/response hooks for metrics collection."""

    @app.middleware("http")
    async def metrics_middleware(request: Request, call_next: Callable) -> Response:
        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start) * 1000

        metrics_collector.record_request(
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=duration_ms,
        )
        return response


# ---------------------------------------------------------------------------
# Exception Handlers
# ---------------------------------------------------------------------------

def _register_exception_handlers(app: FastAPI) -> None:
    """Register global exception handlers on the application."""

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        logger.warning(
            "HTTP %s %s -> %s: %s",
            request.method,
            request.url.path,
            exc.status_code,
            exc.detail,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "status": "error",
                "code": exc.status_code,
                "message": str(exc.detail),
                "request_id": getattr(request.state, "request_id", None),
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = exc.errors()
        logger.warning(
            "Validation error on %s %s: %s",
            request.method,
            request.url.path,
            errors,
        )
        return JSONResponse(
            status_code=422,
            content={
                "status": "error",
                "code": 422,
                "message": "Request validation failed",
                "errors": _format_validation_errors(errors),
                "request_id": getattr(request.state, "request_id", None),
            },
        )

    @app.exception_handler(Exception)
    async def generic_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={
                "status": "error",
                "code": 500,
                "message": "Internal server error",
                "request_id": getattr(request.state, "request_id", None),
            },
        )


def _format_validation_errors(errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Format Pydantic validation errors into a readable structure."""
    formatted = []
    for error in errors:
        loc = " -> ".join(str(l) for l in error.get("loc", []))
        formatted.append({
            "location": loc,
            "message": error.get("msg", "Unknown error"),
            "type": error.get("type", "unknown"),
        })
    return formatted


# ---------------------------------------------------------------------------
# Route Registration
# ---------------------------------------------------------------------------

def _register_routes(app: FastAPI) -> None:
    """Import and include all route modules."""
    from .routes.agents import router as agents_router
    from .routes.eval import router as eval_router
    from .routes.graphs import router as graphs_router
    from .routes.prompts import router as prompts_router

    # Auth management routes
    from .middleware.auth import create_auth_routes
    from .middleware.rate_limit import create_rate_limit_routes

    app.include_router(prompts_router, prefix="/api/v1/prompts", tags=["Prompts"])
    app.include_router(agents_router, prefix="/api/v1/agents", tags=["Agents"])
    app.include_router(graphs_router, prefix="/api/v1/graphs", tags=["Graphs"])
    app.include_router(eval_router, prefix="/api/v1/evals", tags=["Evaluation"])
    app.include_router(create_auth_routes(), tags=["Authentication"])
    app.include_router(create_rate_limit_routes(), tags=["Rate Limits"])

    # ---- System endpoints ----
    _add_system_routes(app)


# ---------------------------------------------------------------------------
# System Endpoints
# ---------------------------------------------------------------------------

def _add_system_routes(app: FastAPI) -> None:
    """Add health, readiness, metrics, and metadata endpoints."""

    @app.get("/health", tags=["System"], summary="Liveness check")
    async def health_check() -> dict[str, Any]:
        """Return simple liveness signal."""
        return {
            "status": "healthy",
            "version": APP_VERSION,
            "uptime_seconds": time.monotonic() - getattr(app.state, "start_time", time.monotonic()),
        }

    @app.get("/ready", tags=["System"], summary="Readiness check")
    async def readiness_check() -> JSONResponse | dict[str, Any]:
        """Return readiness status including dependency checks."""
        checks: dict[str, str] = {}

        # Database check
        if getattr(app.state, "db_pool", None) is not None:
            try:
                # In production: await app.state.db_pool.execute("SELECT 1")
                checks["database"] = "ok"
            except Exception:
                checks["database"] = "error"
        else:
            checks["database"] = "unavailable"

        # Cache check
        if getattr(app.state, "cache", None) is not None:
            checks["cache"] = "ok"
        else:
            checks["cache"] = "unavailable"

        # Startup check
        checks["startup"] = "ok" if STARTUP_COMPLETE else "in_progress"

        ready = all(v == "ok" for v in checks.values())
        result = {
            "status": "ready" if ready else "not_ready",
            "checks": checks,
            "version": APP_VERSION,
        }

        if not ready:
            return JSONResponse(status_code=503, content=result)
        return result

    @app.get("/info", tags=["System"], summary="Server metadata")
    async def server_info() -> dict[str, Any]:
        """Return server metadata and configuration summary."""
        return {
            "title": APP_TITLE,
            "version": APP_VERSION,
            "docs": "/docs",
            "redoc": "/redoc",
            "openapi": "/openapi.json",
            "features": [
                "prompt_management",
                "agent_orchestration",
                "graph_workflows",
                "evaluation_pipelines",
                "jwt_authentication",
                "api_key_auth",
                "role_based_access",
                "rate_limiting",
                "structured_logging",
            ],
            "endpoints": {
                "prompts": "/api/v1/prompts",
                "agents": "/api/v1/agents",
                "graphs": "/api/v1/graphs",
                "evals": "/api/v1/evals",
                "auth": "/api/v1/auth",
            },
        }

    @app.get("/metrics", tags=["System"], summary="Application metrics")
    async def get_metrics() -> dict[str, Any]:
        """Return application metrics and performance data."""
        return {
            **metrics_collector.get_metrics(),
            "event_count": len(event_bus.get_history(limit=0)),
            "version": APP_VERSION,
        }

    @app.get("/events", tags=["System"], summary="Recent events")
    async def get_events(limit: int = 50) -> dict[str, Any]:
        """Return recent application events."""
        return {
            "events": event_bus.get_history(limit=limit),
            "total": len(event_bus._event_history),
        }

    @app.get("/config", tags=["System"], summary="Configuration summary")
    async def get_config() -> dict[str, Any]:
        """Return sanitized configuration (secrets redacted)."""
        config = config_manager._config.copy()
        # Redact sensitive fields
        if "auth" in config:
            auth = config["auth"].copy()
            if "jwt_secret" in auth:
                auth["jwt_secret"] = "***REDACTED***"
            config["auth"] = auth
        return config


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

_DEFAULT_CONFIG: dict[str, Any] = {
    "cors_origins": ["*"],
    "cors_credentials": True,
    "cors_methods": ["*"],
    "cors_headers": ["*"],
    "auth": {
        "jwt_secret": "CHANGE-ME-IN-PRODUCTION",
        "jwt_algorithm": "HS256",
        "api_key_header": "X-API-Key",
        "require_auth": False,
    },
    "rate_limit": {
        "enabled": True,
        "default_limit": 100,
        "default_window_seconds": 60,
    },
    "log_level": "INFO",
    "debug": False,
}


def _load_config(overrides: dict[str, Any] | None) -> dict[str, Any]:
    """Merge default config with optional overrides."""
    cfg: dict[str, Any] = {**_DEFAULT_CONFIG}
    if overrides:
        for key, value in overrides.items():
            if isinstance(value, dict) and isinstance(cfg.get(key), dict):
                cfg[key].update(value)
            else:
                cfg[key] = value
    return cfg


# ---------------------------------------------------------------------------
# Module-level app for ``uvicorn src.server.app:app``
# ---------------------------------------------------------------------------

app = create_app()
