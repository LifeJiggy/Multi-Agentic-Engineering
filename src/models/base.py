"""Base model provider abstractions and shared data types.

Defines the abstract interface every LLM provider must implement, the
canonical ModelResponse envelope, and a typed ModelError hierarchy used
throughout the models package.
"""

from __future__ import annotations

import abc
import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import (
    Any,
    AsyncIterator,
    Callable,
    Dict,
    Iterator,
    List,
    Optional,
    Sequence,
    Set,
    Type,
    Union,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class FinishReason(Enum):
    STOP = "stop"
    LENGTH = "length"
    TOOL_CALL = "tool_calls"
    CONTENT_FILTER = "content_filter"
    ERROR = "error"
    UNKNOWN = "unknown"


class Role(Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class ContentType(Enum):
    TEXT = "text"
    IMAGE_URL = "image_url"
    IMAGE_BASE64 = "image_base64"
    AUDIO = "audio"
    VIDEO = "video"
    FILE = "file"


class ProviderStatus(Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"
    DISABLED = "disabled"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class ContentPart:
    """A single part of a multi-modal message content block."""

    type: ContentType
    text: Optional[str] = None
    image_url: Optional[str] = None
    image_data: Optional[str] = None
    mime_type: Optional[str] = None
    file_name: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def text_block(cls, text: str) -> "ContentPart":
        return cls(type=ContentType.TEXT, text=text)

    @classmethod
    def image_url_block(cls, url: str) -> "ContentPart":
        return cls(type=ContentType.IMAGE_URL, image_url=url)

    @classmethod
    def image_b64_block(cls, data: str, mime: str = "image/png") -> "ContentPart":
        return cls(type=ContentType.IMAGE_BASE64, image_data=data, mime_type=mime)

    @classmethod
    def audio_block(cls, data: str, mime: str = "audio/wav") -> "ContentPart":
        return cls(type=ContentType.AUDIO, image_data=data, mime_type=mime)


Content = Union[str, List[ContentPart]]


@dataclass
class Message:
    """Canonical message exchanged with any provider."""

    role: Role
    content: Content
    name: Optional[str] = None
    tool_call_id: Optional[str] = None
    tool_calls: Optional[List[Dict[str, Any]]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def system(cls, text: str) -> "Message":
        return cls(role=Role.SYSTEM, content=text)

    @classmethod
    def user(cls, text: str) -> "Message":
        return cls(cls.user.__name__, Role.USER, text) if False else cls(
            role=Role.USER, content=text
        )

    @classmethod
    def assistant(cls, text: str, **kwargs: Any) -> "Message":
        return cls(role=Role.ASSISTANT, content=text, **kwargs)

    @classmethod
    def tool(cls, tool_call_id: str, text: str) -> "Message":
        return cls(
            role=Role.TOOL,
            content=text,
            tool_call_id=tool_call_id,
        )

    def to_dict(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {"role": self.role.value}
        if isinstance(self.content, str):
            result["content"] = self.content
        elif isinstance(self.content, list):
            result["content"] = [
                self._part_to_dict(p) for p in self.content
            ]
        if self.name:
            result["name"] = self.name
        if self.tool_call_id:
            result["tool_call_id"] = self.tool_call_id
        if self.tool_calls:
            result["tool_calls"] = self.tool_calls
        return result

    @staticmethod
    def _part_to_dict(part: ContentPart) -> Dict[str, Any]:
        if part.type == ContentType.TEXT:
            return {"type": "text", "text": part.text}
        if part.type == ContentType.IMAGE_URL:
            return {
                "type": "image_url",
                "image_url": {"url": part.image_url},
            }
        if part.type in (ContentType.IMAGE_BASE64, ContentType.AUDIO):
            return {
                "type": "image" if part.type == ContentType.IMAGE_BASE64 else "audio",
                "image" if part.type == ContentType.IMAGE_BASE64 else "audio": {
                    "data": part.image_data,
                    "mime_type": part.mime_type or "application/octet-stream",
                },
            }
        return {"type": part.type.value, "text": part.text or ""}


@dataclass
class ToolDefinition:
    """Describes a tool available to the model."""

    name: str
    description: str
    parameters: Dict[str, Any] = field(default_factory=dict)
    required: List[str] = field(default_factory=list)
    strict: bool = False

    def to_openai_dict(self) -> Dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": self.parameters,
                    "required": self.required,
                },
                "strict": self.strict,
            },
        }

    def to_anthropic_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": {
                "type": "object",
                "properties": self.parameters,
                "required": self.required,
            },
        }

    def to_cohere_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameter_definitions": {
                k: {
                    "type": "object",
                    "description": v.get("description", ""),
                    "required": k in self.required,
                }
                for k, v in self.parameters.items()
            },
        }

    def to_gemini_dict(self) -> Dict[str, Any]:
        return {
            "function_declarations": [
                {
                    "name": self.name,
                    "description": self.description,
                    "parameters": {
                        "type": "object",
                        "properties": self.parameters,
                        "required": self.required,
                    },
                }
            ]
        }


@dataclass
class Usage:
    """Token usage statistics for a single request."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cached_tokens: int = 0

    def add(self, other: "Usage") -> "Usage":
        return Usage(
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
            total_tokens=self.total_tokens + other.total_tokens,
            cached_tokens=self.cached_tokens + other.cached_tokens,
        )

    def to_dict(self) -> Dict[str, int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "cached_tokens": self.cached_tokens,
        }


@dataclass
class CostInfo:
    """Monetary cost for a request."""

    input_cost_usd: float = 0.0
    output_cost_usd: float = 0.0
    cached_input_cost_usd: float = 0.0

    @property
    def total_cost_usd(self) -> float:
        return self.input_cost_usd + self.output_cost_usd + self.cached_input_cost_usd

    def to_dict(self) -> Dict[str, float]:
        return {
            "input_cost_usd": self.input_cost_usd,
            "output_cost_usd": self.output_cost_usd,
            "cached_input_cost_usd": self.cached_input_cost_usd,
            "total_cost_usd": self.total_cost_usd,
        }


@dataclass
class ModelResponse:
    """Standard response envelope returned by every provider."""

    content: str = ""
    finish_reason: FinishReason = FinishReason.UNKNOWN
    usage: Usage = field(default_factory=Usage)
    cost: CostInfo = field(default_factory=CostInfo)
    model: str = ""
    provider: str = ""
    request_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    latency_ms: float = 0.0
    tool_calls: Optional[List[Dict[str, Any]]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def has_tool_calls(self) -> bool:
        return bool(self.tool_calls)

    def to_dict(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "content": self.content,
            "finish_reason": self.finish_reason.value,
            "usage": self.usage.to_dict(),
            "cost": self.cost.to_dict(),
            "model": self.model,
            "provider": self.provider,
            "request_id": self.request_id,
            "latency_ms": self.latency_ms,
            "timestamp": self.timestamp.isoformat(),
        }
        if self.tool_calls:
            result["tool_calls"] = self.tool_calls
        if self.metadata:
            result["metadata"] = self.metadata
        return result


@dataclass
class StreamChunk:
    """A single chunk from a streaming response."""

    delta_text: str = ""
    delta_tool_calls: Optional[List[Dict[str, Any]]] = None
    finish_reason: Optional[FinishReason] = None
    usage: Optional[Usage] = None
    chunk_index: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class HealthStatus:
    """Health information for a provider."""

    status: ProviderStatus = ProviderStatus.UNKNOWN
    latency_ms: float = 0.0
    last_check: Optional[datetime] = None
    error_message: Optional[str] = None
    consecutive_failures: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ModelInfo:
    """Metadata about a specific model."""

    model_id: str
    display_name: str
    provider: str
    context_window: int = 4096
    max_output_tokens: int = 4096
    supports_streaming: bool = True
    supports_tool_use: bool = False
    supports_vision: bool = False
    supports_embeddings: bool = False
    cost_per_1k_input_tokens: float = 0.0
    cost_per_1k_output_tokens: float = 0.0
    description: str = ""
    deprecation_date: Optional[str] = None
    tags: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Error hierarchy
# ---------------------------------------------------------------------------

class ModelError(Exception):
    """Base exception for all model-provider errors."""

    def __init__(
        self,
        message: str,
        provider: str = "",
        model: str = "",
        status_code: Optional[int] = None,
        request_id: Optional[str] = None,
        retryable: bool = False,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.provider = provider
        self.model = model
        self.status_code = status_code
        self.request_id = request_id
        self.retryable = retryable
        self.metadata = metadata or {}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "error_type": type(self).__name__,
            "message": str(self),
            "provider": self.provider,
            "model": self.model,
            "status_code": self.status_code,
            "request_id": self.request_id,
            "retryable": self.retryable,
            "metadata": self.metadata,
        }


class AuthenticationError(ModelError):
    """Raised when API credentials are invalid or missing."""

    def __init__(self, message: str = "Invalid or missing API credentials", **kwargs: Any):
        kwargs.setdefault("retryable", False)
        super().__init__(message, **kwargs)


class RateLimitError(ModelError):
    """Raised when the provider rate-limits the request."""

    def __init__(
        self,
        message: str = "Rate limit exceeded",
        retry_after: Optional[float] = None,
        **kwargs: Any,
    ):
        kwargs.setdefault("retryable", True)
        super().__init__(message, **kwargs)
        self.retry_after = retry_after

    @property
    def retry_after_seconds(self) -> Optional[float]:
        return self.retry_after


class TokenLimitError(ModelError):
    """Raised when the request exceeds the model's context window."""

    def __init__(self, message: str = "Token limit exceeded", **kwargs: Any):
        kwargs.setdefault("retryable", False)
        super().__init__(message, **kwargs)


class ContentPolicyError(ModelError):
    """Raised when content is rejected by the provider's safety filter."""

    def __init__(self, message: str = "Content policy violation", **kwargs: Any):
        kwargs.setdefault("retryable", False)
        super().__init__(message, **kwargs)


class ProviderUnavailableError(ModelError):
    """Raised when the provider is unreachable or returns 5xx."""

    def __init__(self, message: str = "Provider unavailable", **kwargs: Any):
        kwargs.setdefault("retryable", True)
        super().__init__(message, **kwargs)


class TimeoutError(ModelError):
    """Raised when a request exceeds the configured timeout."""

    def __init__(self, message: str = "Request timed out", **kwargs: Any):
        kwargs.setdefault("retryable", True)
        super().__init__(message, **kwargs)


class InvalidRequestError(ModelError):
    """Raised when the provider rejects the request payload."""

    def __init__(self, message: str = "Invalid request", **kwargs: Any):
        kwargs.setdefault("retryable", False)
        super().__init__(message, **kwargs)


class ToolExecutionError(ModelError):
    """Raised when a tool call fails during model interaction."""

    def __init__(self, message: str = "Tool execution failed", **kwargs: Any):
        kwargs.setdefault("retryable", False)
        super().__init__(message, **kwargs)


# ---------------------------------------------------------------------------
# Retry / circuit-breaker helpers
# ---------------------------------------------------------------------------

class CircuitBreaker:
    """Simple circuit breaker for provider health gating."""

    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: float = 60.0,
        name: str = "",
    ):
        self.name = name
        self._failure_threshold = failure_threshold
        self._recovery_timeout = recovery_timeout
        self._state = self.CLOSED
        self._failure_count = 0
        self._last_failure_time: Optional[float] = None
        self._success_count = 0
        self._lock = asyncio.Lock()

    @property
    def state(self) -> str:
        if self._state == self.OPEN and self._last_failure_time is not None:
            if time.monotonic() - self._last_failure_time > self._recovery_timeout:
                self._state = self.HALF_OPEN
        return self._state

    @property
    def is_available(self) -> bool:
        s = self.state
        return s in (self.CLOSED, self.HALF_OPEN)

    async def record_success(self) -> None:
        async with self._lock:
            if self._state == self.HALF_OPEN:
                self._state = self.CLOSED
                self._failure_count = 0
                logger.info("Circuit breaker %s recovered (CLOSED)", self.name)
            elif self._state == self.CLOSED:
                self._failure_count = max(0, self._failure_count - 1)

    async def record_failure(self) -> None:
        async with self._lock:
            self._failure_count += 1
            self._last_failure_time = time.monotonic()
            if self._failure_count >= self._failure_threshold:
                if self._state != self.OPEN:
                    logger.warning(
                        "Circuit breaker %s tripped (OPEN) after %d failures",
                        self.name,
                        self._failure_count,
                    )
                self._state = self.OPEN
            elif self._state == self.HALF_OPEN:
                self._state = self.OPEN
                logger.info("Circuit breaker %s re-tripped during recovery", self.name)

    def reset(self) -> None:
        self._state = self.CLOSED
        self._failure_count = 0
        self._last_failure_time = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "state": self.state,
            "failure_count": self._failure_count,
            "failure_threshold": self._failure_threshold,
            "recovery_timeout": self._recovery_timeout,
        }


class TokenBucket:
    """Token-bucket rate limiter for outbound API calls."""

    def __init__(
        self,
        capacity: int = 60,
        refill_rate: float = 1.0,
        name: str = "",
    ):
        self.name = name
        self._capacity = capacity
        self._refill_rate = refill_rate
        self._tokens = float(capacity)
        self._last_refill = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self, tokens: int = 1) -> float:
        """Return wait seconds before *tokens* are available."""
        async with self._lock:
            self._refill()
            if self._tokens >= tokens:
                self._tokens -= tokens
                return 0.0
            deficit = tokens - self._tokens
            wait = deficit / self._refill_rate
            self._tokens = 0.0
            return wait

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_refill
        self._tokens = min(self._capacity, self._tokens + elapsed * self._refill_rate)
        self._last_refill = now

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "capacity": self._capacity,
            "available": self._tokens,
            "refill_rate": self._refill_rate,
        }


# ---------------------------------------------------------------------------
# Abstract base provider
# ---------------------------------------------------------------------------

class BaseModelProvider(abc.ABC):
    """Abstract base class every LLM provider adapter must implement.

    Subclasses must implement at least ``generate()`` and ``name``.
    All other methods have sensible defaults that can be overridden.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: Optional[str] = None,
        timeout: float = 120.0,
        max_retries: int = 3,
        **kwargs: Any,
    ):
        self._api_key = api_key
        self._model = model
        self._base_url = base_url
        self._timeout = timeout
        self._max_retries = max_retries
        self._circuit_breaker = CircuitBreaker(
            name=self.name,
            failure_threshold=kwargs.get("failure_threshold", 5),
            recovery_timeout=kwargs.get("recovery_timeout", 60.0),
        )
        self._rate_limiter = TokenBucket(
            capacity=kwargs.get("rate_limit_capacity", 60),
            refill_rate=kwargs.get("rate_limit_refill", 1.0),
            name=self.name,
        )
        self._request_count = 0
        self._error_count = 0
        self._total_latency_ms = 0.0
        self._total_tokens = 0
        logger.info("Initialized %s provider for model %s", self.name, self._model)

    # --- properties --------------------------------------------------------

    @property
    def name(self) -> str:
        return type(self).__name__

    @property
    def model_id(self) -> str:
        return self._model

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "provider": self.name,
            "model": self._model,
            "request_count": self._request_count,
            "error_count": self._error_count,
            "avg_latency_ms": (
                self._total_latency_ms / self._request_count
                if self._request_count
                else 0.0
            ),
            "total_tokens": self._total_tokens,
            "circuit_breaker": self._circuit_breaker.to_dict(),
            "rate_limiter": self._rate_limiter.to_dict(),
        }

    # --- abstract ----------------------------------------------------------

    @abc.abstractmethod
    async def generate(
        self,
        messages: List[Message],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[List[ToolDefinition]] = None,
        stop: Optional[List[str]] = None,
        **kwargs: Any,
    ) -> ModelResponse:
        """Send a chat-completion request and return a full response."""
        ...

    @abc.abstractmethod
    async def count_tokens(self, text: str) -> int:
        """Return the approximate token count for *text*."""
        ...

    # --- optional overrides ------------------------------------------------

    async def generate_stream(
        self,
        messages: List[Message],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[List[ToolDefinition]] = None,
        stop: Optional[List[str]] = None,
        **kwargs: Any,
    ) -> AsyncIterator[StreamChunk]:
        """Yield ``StreamChunk`` objects as the response streams in.

        Providers that do not support streaming should override this
        to yield a single chunk from ``generate()``.
        """
        response = await self.generate(
            messages, temperature, max_tokens, tools, stop, **kwargs
        )
        yield StreamChunk(delta_text=response.content, finish_reason=response.finish_reason, usage=response.usage)

    async def embed(
        self,
        texts: List[str],
        **kwargs: Any,
    ) -> List[List[float]]:
        """Return embedding vectors for the given texts.

        Providers that do not support embeddings should raise
        ``NotImplementedError``.
        """
        raise NotImplementedError(f"{self.name} does not support embeddings")

    async def health_check(self) -> HealthStatus:
        """Probe the provider with a minimal request."""
        start = time.monotonic()
        try:
            resp = await self.generate(
                messages=[Message.user("ping")],
                temperature=0.0,
                max_tokens=1,
            )
            latency = (time.monotonic() - start) * 1000
            await self._circuit_breaker.record_success()
            return HealthStatus(
                status=ProviderStatus.HEALTHY,
                latency_ms=latency,
                last_check=datetime.now(timezone.utc),
            )
        except RateLimitError as exc:
            latency = (time.monotonic() - start) * 1000
            return HealthStatus(
                status=ProviderStatus.DEGRADED,
                latency_ms=latency,
                last_check=datetime.now(timezone.utc),
                error_message=str(exc),
            )
        except Exception as exc:
            latency = (time.monotonic() - start) * 1000
            await self._circuit_breaker.record_failure()
            return HealthStatus(
                status=ProviderStatus.UNHEALTHY,
                latency_ms=latency,
                last_check=datetime.now(timezone.utc),
                error_message=str(exc),
                consecutive_failures=self._circuit_breaker._failure_count,
            )

    def estimate_cost(self, usage: Usage) -> CostInfo:
        """Compute USD cost from token counts using the model's pricing."""
        return CostInfo()

    def format_messages(
        self,
        messages: List[Message],
        system_prompt: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Convert internal ``Message`` list to the provider's wire format."""
        result: List[Dict[str, Any]] = []
        if system_prompt:
            result.append({"role": "system", "content": system_prompt})
        for msg in messages:
            result.append(msg.to_dict())
        return result

    def format_tools(
        self,
        tools: List[ToolDefinition],
    ) -> Any:
        """Convert ``ToolDefinition`` list to the provider's format."""
        return [t.to_openai_dict() for t in tools]

    # --- internal helpers --------------------------------------------------

    def _record_request(self, latency_ms: float, usage: Usage) -> None:
        self._request_count += 1
        self._total_latency_ms += latency_ms
        self._total_tokens += usage.total_tokens

    def _record_error(self) -> None:
        self._error_count += 1

    async def _retry(
        self,
        fn: Callable[..., Any],
        retries: Optional[int] = None,
        **kwargs: Any,
    ) -> Any:
        """Execute *fn* with automatic retry on transient errors."""
        max_retries = retries if retries is not None else self._max_retries
        last_exc: Optional[Exception] = None
        for attempt in range(max_retries + 1):
            try:
                if not self._circuit_breaker.is_available:
                    raise ProviderUnavailableError(
                        provider=self.name,
                        model=self._model,
                        metadata={"circuit_breaker": self._circuit_breaker.to_dict()},
                    )
                wait = await self._rate_limiter.acquire()
                if wait > 0:
                    await asyncio.sleep(wait)
                return await fn(**kwargs)
            except RateLimitError as exc:
                last_exc = exc
                self._record_error()
                await self._circuit_breaker.record_failure()
                retry_after = exc.retry_after_seconds or (2 ** attempt)
                logger.warning(
                    "%s rate limited (attempt %d/%d), retry in %.1fs",
                    self.name, attempt + 1, max_retries, retry_after,
                )
                await asyncio.sleep(retry_after)
            except (ProviderUnavailableError, TimeoutError) as exc:
                last_exc = exc
                self._record_error()
                await self._circuit_breaker.record_failure()
                if attempt < max_retries:
                    backoff = min(2 ** attempt * 1.0, 30.0)
                    logger.warning(
                        "%s transient error (attempt %d/%d), retry in %.1fs: %s",
                        self.name, attempt + 1, max_retries, backoff, exc,
                    )
                    await asyncio.sleep(backoff)
            except (AuthenticationError, ContentPolicyError, TokenLimitError, InvalidRequestError):
                raise
            except Exception as exc:
                last_exc = exc
                self._record_error()
                await self._circuit_breaker.record_failure()
                if attempt < max_retries:
                    backoff = min(2 ** attempt * 0.5, 15.0)
                    await asyncio.sleep(backoff)
                else:
                    raise
        raise last_exc or ProviderUnavailableError(
            provider=self.name,
            model=self._model,
            message="Exhausted retries",
        )

    async def _warmup(self) -> None:
        """Optional warm-up: verify connectivity without user interaction."""
        try:
            await self.health_check()
        except Exception:
            pass

    def __repr__(self) -> str:
        return f"<{self.name} model={self._model!r}>"


# ---------------------------------------------------------------------------
# Type aliases
# ---------------------------------------------------------------------------

ProviderFactory = Callable[..., BaseModelProvider]
MessageList = List[Message]
ToolList = List[ToolDefinition]
