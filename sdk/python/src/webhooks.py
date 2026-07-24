"""Webhook support for the Multi-Agent Engineering System SDK.

Provides registration, verification, delivery tracking, and filtering
of webhook notifications for system events.

Synchronous example::

    from multi_agent.webhooks import WebhookManager, WebhookConfig

    manager = WebhookManager(base_url="http://localhost:8000", api_key="sk-...")
    webhook = manager.register(WebhookConfig(
        url="https://my-server.com/webhooks/agent",
        events=["agent.completed", "graph.completed"],
        secret="whsec_...",
    ))
    print(f"Registered webhook: {webhook.id}")

    # Verify an incoming delivery
    is_valid = manager.verify_signature(
        payload=b'{"event": "agent.completed"}',
        signature="sha256=abc123...",
        secret="whsec_...",
    )

Asynchronous example::

    import asyncio
    from multi_agent.webhooks import AsyncWebhookManager, WebhookConfig

    async def main():
        async with AsyncWebhookManager(
            base_url="http://localhost:8000",
            api_key="sk-...",
        ) as manager:
            webhook = await manager.register(WebhookConfig(
                url="https://my-server.com/webhooks",
                events=["agent.completed"],
                secret="whsec_...",
            ))
            print(f"Webhook ID: {webhook.id}")

    asyncio.run(main())
"""

from __future__ import annotations

import asyncio
import enum
import hashlib
import hmac
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Sequence

import httpx
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger("multi_agent.webhooks")

__all__ = [
    "WebhookEvent",
    "WebhookConfig",
    "WebhookEntry",
    "WebhookDelivery",
    "WebhookManager",
    "AsyncWebhookManager",
    "WebhookVerifier",
    "RetryPolicy",
    "WebhookFilter",
    "WebhookError",
    "WebhookNotFoundError",
    "WebhookSignatureError",
    "WebhookDeliveryError",
]


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class WebhookEvent(str, enum.Enum):
    """Supported webhook event types."""

    AGENT_COMPLETED = "agent.completed"
    AGENT_FAILED = "agent.failed"
    EVAL_COMPLETED = "eval.completed"
    GRAPH_COMPLETED = "graph.completed"
    TASK_COMPLETED = "task.completed"
    PROMPT_UPDATED = "prompt.updated"
    LOOP_ITERATION = "loop.iteration"
    CUSTOM = "custom"


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class WebhookError(Exception):
    """Base exception for all webhook errors."""

    def __init__(self, message: str, *, webhook_id: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.webhook_id = webhook_id


class WebhookNotFoundError(WebhookError):
    """Raised when the requested webhook does not exist."""


class WebhookSignatureError(WebhookError):
    """Raised when signature verification fails."""


class WebhookDeliveryError(WebhookError):
    """Raised when a webhook delivery cannot be completed."""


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


class RetryPolicy(_BaseModel):
    """Configuration for webhook delivery retry behavior.

    Attributes:
        max_retries: Maximum number of retry attempts after initial failure.
        initial_delay: Seconds to wait before the first retry.
        max_delay: Upper bound for the exponential backoff delay.
        backoff_factor: Multiplier applied to the delay after each failure.
    """

    max_retries: int = Field(default=3, ge=0, le=10, description="Max retry attempts.")
    initial_delay: float = Field(default=1.0, gt=0.0, description="Initial retry delay in seconds.")
    max_delay: float = Field(default=60.0, gt=0.0, description="Maximum retry delay in seconds.")
    backoff_factor: float = Field(default=2.0, gt=1.0, description="Backoff multiplier.")

    def delay_for_attempt(self, attempt: int) -> float:
        """Compute the wait time for a given retry attempt.

        Args:
            attempt: 0-indexed retry attempt number.

        Returns:
            Delay in seconds, capped at ``max_delay``.
        """
        delay = self.initial_delay * (self.backoff_factor ** attempt)
        return min(delay, self.max_delay)


class WebhookConfig(_BaseModel):
    """Configuration for creating or updating a webhook.

    Attributes:
        url: The HTTPS URL to receive webhook payloads.
        events: List of event types to subscribe to.
        secret: Shared secret for HMAC-SHA256 signature verification.
        description: Human-readable description of the webhook.
        active: Whether the webhook is enabled.
        retry_policy: Retry configuration for failed deliveries.
        metadata: Arbitrary key-value metadata.
    """

    url: str = Field(description="Webhook delivery URL (must be HTTPS).")
    events: list[str] = Field(min_length=1, description="Event types to subscribe to.")
    secret: str | None = Field(default=None, description="HMAC secret for signature verification.")
    description: str | None = Field(default=None, max_length=512, description="Webhook description.")
    active: bool = Field(default=True, description="Whether the webhook is enabled.")
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy, description="Retry configuration.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Arbitrary metadata.")


class WebhookEntry(_ReadOnlyModel):
    """A registered webhook resource.

    Returned by the API when listing or retrieving webhooks.

    Attributes:
        id: Unique webhook identifier.
        url: Delivery URL.
        events: Subscribed event types.
        secret: Masked secret (only shown on creation).
        description: Human-readable description.
        active: Whether the webhook is enabled.
        retry_policy: Retry configuration.
        metadata: Arbitrary metadata.
        created_at: Creation timestamp.
        updated_at: Last update timestamp.
    """

    id: str = Field(description="Unique webhook identifier.")
    url: str = Field(description="Delivery URL.")
    events: list[str] = Field(description="Subscribed event types.")
    secret: str | None = Field(default=None, description="Masked secret.")
    description: str | None = Field(default=None, description="Webhook description.")
    active: bool = Field(default=True, description="Whether the webhook is enabled.")
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy, description="Retry configuration.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Arbitrary metadata.")
    created_at: float = Field(description="Creation timestamp (epoch seconds).")
    updated_at: float = Field(description="Last update timestamp (epoch seconds).")


class WebhookDelivery(_ReadOnlyModel):
    """Record of a single webhook delivery attempt.

    Tracks the full lifecycle of a delivery including retries.

    Attributes:
        id: Unique delivery identifier.
        webhook_id: ID of the target webhook.
        event: The event type that triggered the delivery.
        status: Delivery status (pending, delivered, failed, retrying).
        status_code: HTTP response status code, if delivered.
        request_body: The JSON payload that was sent.
        response_body: The response body from the target URL.
        attempt: Current attempt number (1-indexed).
        max_attempts: Total attempts including retries.
        next_retry_at: Epoch timestamp of the next retry, if scheduled.
        error: Error message if delivery failed permanently.
        created_at: Creation timestamp.
        completed_at: Completion timestamp, if finished.
    """

    id: str = Field(description="Unique delivery identifier.")
    webhook_id: str = Field(description="Target webhook ID.")
    event: str = Field(description="Event type.")
    status: str = Field(description="Delivery status.")
    status_code: int | None = Field(default=None, description="HTTP status code.")
    request_body: dict[str, Any] = Field(default_factory=dict, description="Sent payload.")
    response_body: str | None = Field(default=None, description="Response body.")
    attempt: int = Field(default=1, ge=1, description="Current attempt number.")
    max_attempts: int = Field(default=1, ge=1, description="Total allowed attempts.")
    next_retry_at: float | None = Field(default=None, description="Next retry timestamp.")
    error: str | None = Field(default=None, description="Error message.")
    created_at: float = Field(description="Creation timestamp.")
    completed_at: float | None = Field(default=None, description="Completion timestamp.")


# ---------------------------------------------------------------------------
# Webhook verifier
# ---------------------------------------------------------------------------

class WebhookVerifier:
    """HMAC-SHA256 webhook signature verifier.

    Verifies that incoming webhook payloads have not been tampered with
    by comparing the ``X-Webhook-Signature`` header against an HMAC
    computed with the shared secret.

    Example::

        verifier = WebhookVerifier()
        is_valid = verifier.verify(
            payload=b'{"event": "agent.completed"}',
            signature_header="sha256=abc123...",
            secret="whsec_...",
        )
    """

    ALGORITHM = "sha256"

    def verify(
        self,
        payload: bytes,
        signature_header: str,
        secret: str,
        *,
        tolerance: float | None = None,
    ) -> bool:
        """Verify a webhook signature.

        Args:
            payload: Raw request body bytes.
            signature_header: Value of the ``X-Webhook-Signature`` header.
            secret: The shared HMAC secret.
            tolerance: Not used for HMAC (reserved for timestamp-based schemes).

        Returns:
            ``True`` if the signature is valid.
        """
        expected = self.compute(payload, secret)
        return hmac.compare_digest(expected, signature_header)

    def compute(self, payload: bytes, secret: str) -> str:
        """Compute the HMAC-SHA256 signature for a payload.

        Args:
            payload: Raw request body bytes.
            secret: The shared HMAC secret.

        Returns:
            Signature string in ``sha256=<hex>`` format.
        """
        mac = hmac.new(
            secret.encode("utf-8"),
            payload,
            hashlib.sha256,
        )
        return f"{self.ALGORITHM}={mac.hexdigest()}"

    def verify_timestamp(
        self,
        timestamp: float,
        tolerance_seconds: float = 300.0,
    ) -> bool:
        """Check that a timestamp is within the tolerance window.

        Args:
            timestamp: Unix epoch timestamp from the webhook header.
            tolerance_seconds: Maximum age in seconds (default 5 minutes).

        Returns:
            ``True`` if the timestamp is recent enough.
        """
        now = time.time()
        return abs(now - timestamp) <= tolerance_seconds


# ---------------------------------------------------------------------------
# Webhook filter
# ---------------------------------------------------------------------------

@dataclass
class WebhookFilter:
    """Filter webhook deliveries for listing or querying.

    Attributes:
        webhook_id: Filter by specific webhook.
        event: Filter by event type.
        status: Filter by delivery status.
        since: Only deliveries created after this epoch timestamp.
        until: Only deliveries created before this epoch timestamp.
        limit: Maximum number of results.
    """

    webhook_id: str | None = None
    event: str | None = None
    status: str | None = None
    since: float | None = None
    until: float | None = None
    limit: int | None = None

    def to_query_params(self) -> dict[str, str]:
        """Convert filter fields to query parameters."""
        params: dict[str, str] = {}
        if self.webhook_id is not None:
            params["webhook_id"] = self.webhook_id
        if self.event is not None:
            params["event"] = self.event
        if self.status is not None:
            params["status"] = self.status
        if self.since is not None:
            params["since"] = str(self.since)
        if self.until is not None:
            params["until"] = str(self.until)
        if self.limit is not None:
            params["limit"] = str(self.limit)
        return params


# ---------------------------------------------------------------------------
# Synchronous WebhookManager
# ---------------------------------------------------------------------------

class WebhookManager:
    """Synchronous webhook management client.

    Provides CRUD operations for webhook registration, delivery tracking,
    and signature verification.

    Args:
        base_url: Base URL of the API server.
        api_key: API key for authentication.
        timeout: Request timeout in seconds.
        max_retries: Maximum number of retries for transient errors.

    Example::

        manager = WebhookManager(
            base_url="http://localhost:8000",
            api_key="sk-...",
        )

        # Register a webhook
        webhook = manager.register(WebhookConfig(
            url="https://my-server.com/hooks",
            events=["agent.completed", "graph.completed"],
            secret="whsec_...",
        ))

        # List all webhooks
        for wh in manager.list():
            print(f"{wh.id}: {wh.url}")

        # Check deliveries
        for delivery in manager.get_deliveries(
            WebhookFilter(webhook_id=wh.id, status="failed")
        ):
            print(f"Failed: {delivery.error}")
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
        self._verifier = WebhookVerifier()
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

    def __enter__(self) -> WebhookManager:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def register(self, config: WebhookConfig) -> WebhookEntry:
        """Register a new webhook.

        Args:
            config: Webhook configuration.

        Returns:
            The created webhook entry.

        Raises:
            WebhookError: If registration fails.

        Example::

            webhook = manager.register(WebhookConfig(
                url="https://my-server.com/hooks",
                events=["agent.completed"],
                secret="whsec_...",
            ))
        """
        response = self._http.post("/api/webhooks", json=config.model_dump())
        self._handle_error(response)
        return WebhookEntry.model_validate(response.json())

    def update(self, webhook_id: str, config: WebhookConfig) -> WebhookEntry:
        """Update an existing webhook.

        Args:
            webhook_id: ID of the webhook to update.
            config: Updated configuration (replaces all fields).

        Returns:
            The updated webhook entry.

        Raises:
            WebhookNotFoundError: If the webhook does not exist.

        Example::

            updated = manager.update("wh-abc123", WebhookConfig(
                url="https://new-server.com/hooks",
                events=["agent.completed", "eval.completed"],
            ))
        """
        response = self._http.put(f"/api/webhooks/{webhook_id}", json=config.model_dump())
        self._handle_error(response, webhook_id=webhook_id)
        return WebhookEntry.model_validate(response.json())

    def delete(self, webhook_id: str) -> None:
        """Delete a webhook.

        Args:
            webhook_id: ID of the webhook to delete.

        Raises:
            WebhookNotFoundError: If the webhook does not exist.

        Example::

            manager.delete("wh-abc123")
        """
        response = self._http.delete(f"/api/webhooks/{webhook_id}")
        self._handle_error(response, webhook_id=webhook_id)

    def list(self) -> list[WebhookEntry]:
        """List all registered webhooks.

        Returns:
            List of webhook entries.

        Example::

            for webhook in manager.list():
                print(f"{webhook.id}: {webhook.url} ({len(webhook.events)} events)")
        """
        response = self._http.get("/api/webhooks")
        self._handle_error(response)
        data = response.json()
        items = data if isinstance(data, list) else data.get("items", [])
        return [WebhookEntry.model_validate(item) for item in items]

    def get(self, webhook_id: str) -> WebhookEntry:
        """Retrieve a webhook by ID.

        Args:
            webhook_id: Unique webhook identifier.

        Returns:
            The webhook entry.

        Raises:
            WebhookNotFoundError: If the webhook does not exist.

        Example::

            webhook = manager.get("wh-abc123")
            print(webhook.url)
        """
        response = self._http.get(f"/api/webhooks/{webhook_id}")
        self._handle_error(response, webhook_id=webhook_id)
        return WebhookEntry.model_validate(response.json())

    def test(self, webhook_id: str) -> WebhookDelivery:
        """Send a test payload to a webhook.

        Sends a ``webhook.test`` event to the webhook URL and returns
        the delivery result.

        Args:
            webhook_id: ID of the webhook to test.

        Returns:
            The delivery record.

        Raises:
            WebhookNotFoundError: If the webhook does not exist.
            WebhookDeliveryError: If the test delivery fails.

        Example::

            delivery = manager.test("wh-abc123")
            if delivery.status == "delivered":
                print(f"Test succeeded (HTTP {delivery.status_code})")
        """
        response = self._http.post(f"/api/webhooks/{webhook_id}/test")
        self._handle_error(response, webhook_id=webhook_id)
        return WebhookDelivery.model_validate(response.json())

    def get_deliveries(self, filter: WebhookFilter | None = None) -> list[WebhookDelivery]:
        """List webhook deliveries with optional filtering.

        Args:
            filter: Optional filter criteria.

        Returns:
            List of delivery records.

        Example::

            failed = manager.get_deliveries(WebhookFilter(
                webhook_id="wh-abc123",
                status="failed",
                limit=10,
            ))
        """
        params = filter.to_query_params() if filter else {}
        response = self._http.get("/api/webhooks/deliveries", params=params)
        self._handle_error(response)
        data = response.json()
        items = data if isinstance(data, list) else data.get("items", [])
        return [WebhookDelivery.model_validate(item) for item in items]

    def verify_signature(
        self,
        payload: bytes,
        signature: str,
        secret: str,
    ) -> bool:
        """Verify a webhook delivery signature.

        Args:
            payload: Raw request body bytes.
            signature: Value of the ``X-Webhook-Signature`` header.
            secret: The shared HMAC secret.

        Returns:
            ``True`` if the signature is valid.

        Example::

            is_valid = manager.verify_signature(
                payload=request.body,
                signature=request.headers["X-Webhook-Signature"],
                secret="whsec_...",
            )
            if not is_valid:
                raise HTTPException(status_code=401)
        """
        return self._verifier.verify(payload, signature, secret)

    def _handle_error(
        self,
        response: httpx.Response,
        *,
        webhook_id: str | None = None,
    ) -> None:
        """Check an HTTP response and raise webhook-specific errors."""
        if response.status_code < 400:
            return
        try:
            body = response.json()
            detail = body.get("detail", body.get("message", str(body)))
        except Exception:
            detail = response.text

        if response.status_code == 404:
            raise WebhookNotFoundError(detail, webhook_id=webhook_id)
        raise WebhookError(
            f"HTTP {response.status_code}: {detail}",
            webhook_id=webhook_id,
        )


# ---------------------------------------------------------------------------
# Async WebhookManager
# ---------------------------------------------------------------------------

class AsyncWebhookManager:
    """Asynchronous webhook management client.

    Provides the same operations as ``WebhookManager`` but in an async
    context using ``httpx.AsyncClient``.

    Args:
        base_url: Base URL of the API server.
        api_key: API key for authentication.
        timeout: Request timeout in seconds.
        max_retries: Maximum number of retries for transient errors.

    Example::

        async with AsyncWebhookManager(
            base_url="http://localhost:8000",
            api_key="sk-...",
        ) as manager:
            webhook = await manager.register(WebhookConfig(
                url="https://my-server.com/hooks",
                events=["agent.completed"],
            ))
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
        self._verifier = WebhookVerifier()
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

    async def __aenter__(self) -> AsyncWebhookManager:
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.close()

    async def register(self, config: WebhookConfig) -> WebhookEntry:
        """Register a new webhook.

        Args:
            config: Webhook configuration.

        Returns:
            The created webhook entry.

        Raises:
            WebhookError: If registration fails.
        """
        response = await self._http.post("/api/webhooks", json=config.model_dump())
        await self._handle_error(response)
        return WebhookEntry.model_validate(response.json())

    async def update(self, webhook_id: str, config: WebhookConfig) -> WebhookEntry:
        """Update an existing webhook.

        Args:
            webhook_id: ID of the webhook to update.
            config: Updated configuration.

        Returns:
            The updated webhook entry.

        Raises:
            WebhookNotFoundError: If the webhook does not exist.
        """
        response = await self._http.put(
            f"/api/webhooks/{webhook_id}",
            json=config.model_dump(),
        )
        await self._handle_error(response, webhook_id=webhook_id)
        return WebhookEntry.model_validate(response.json())

    async def delete(self, webhook_id: str) -> None:
        """Delete a webhook.

        Args:
            webhook_id: ID of the webhook to delete.

        Raises:
            WebhookNotFoundError: If the webhook does not exist.
        """
        response = await self._http.delete(f"/api/webhooks/{webhook_id}")
        await self._handle_error(response, webhook_id=webhook_id)

    async def list(self) -> list[WebhookEntry]:
        """List all registered webhooks.

        Returns:
            List of webhook entries.
        """
        response = await self._http.get("/api/webhooks")
        await self._handle_error(response)
        data = response.json()
        items = data if isinstance(data, list) else data.get("items", [])
        return [WebhookEntry.model_validate(item) for item in items]

    async def get(self, webhook_id: str) -> WebhookEntry:
        """Retrieve a webhook by ID.

        Args:
            webhook_id: Unique webhook identifier.

        Returns:
            The webhook entry.

        Raises:
            WebhookNotFoundError: If the webhook does not exist.
        """
        response = await self._http.get(f"/api/webhooks/{webhook_id}")
        await self._handle_error(response, webhook_id=webhook_id)
        return WebhookEntry.model_validate(response.json())

    async def test(self, webhook_id: str) -> WebhookDelivery:
        """Send a test payload to a webhook.

        Args:
            webhook_id: ID of the webhook to test.

        Returns:
            The delivery record.

        Raises:
            WebhookNotFoundError: If the webhook does not exist.
            WebhookDeliveryError: If the test delivery fails.
        """
        response = await self._http.post(f"/api/webhooks/{webhook_id}/test")
        await self._handle_error(response, webhook_id=webhook_id)
        return WebhookDelivery.model_validate(response.json())

    async def get_deliveries(self, filter: WebhookFilter | None = None) -> list[WebhookDelivery]:
        """List webhook deliveries with optional filtering.

        Args:
            filter: Optional filter criteria.

        Returns:
            List of delivery records.
        """
        params = filter.to_query_params() if filter else {}
        response = await self._http.get("/api/webhooks/deliveries", params=params)
        await self._handle_error(response)
        data = response.json()
        items = data if isinstance(data, list) else data.get("items", [])
        return [WebhookDelivery.model_validate(item) for item in items]

    def verify_signature(
        self,
        payload: bytes,
        signature: str,
        secret: str,
    ) -> bool:
        """Verify a webhook delivery signature.

        This is a pure computation and does not require a network call,
        so it is synchronous even on the async client.

        Args:
            payload: Raw request body bytes.
            signature: Value of the ``X-Webhook-Signature`` header.
            secret: The shared HMAC secret.

        Returns:
            ``True`` if the signature is valid.
        """
        return self._verifier.verify(payload, signature, secret)

    async def _handle_error(
        self,
        response: httpx.Response,
        *,
        webhook_id: str | None = None,
    ) -> None:
        """Check an HTTP response and raise webhook-specific errors."""
        if response.status_code < 400:
            return
        try:
            body = response.json()
            detail = body.get("detail", body.get("message", str(body)))
        except Exception:
            detail = response.text

        if response.status_code == 404:
            raise WebhookNotFoundError(detail, webhook_id=webhook_id)
        raise WebhookError(
            f"HTTP {response.status_code}: {detail}",
            webhook_id=webhook_id,
        )
