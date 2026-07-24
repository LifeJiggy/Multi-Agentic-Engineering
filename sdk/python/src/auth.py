"""Authentication providers and middleware for the Multi-Agent SDK.

Provides a pluggable authentication layer with three built-in providers
(:class:`APIKeyAuth`, :class:`JWTAuth`, :class:`OAuth2Auth`) and a
:class:`AuthMiddleware` chain that tries providers in order with automatic
fallback.

Usage::

    from multi_agent.auth import APIKeyAuth, JWTAuth, AuthMiddleware

    # Simple API key
    middleware = AuthMiddleware([APIKeyAuth(api_key="sk-...")])

    # JWT with fallback to API key
    middleware = AuthMiddleware([
        JWTAuth(token_url="https://auth.example.com/token",
                client_id="my-app", client_secret="s3cret"),
        APIKeyAuth(api_key="sk-..."),
    ])

    # Use in client
    client = MultiAgentClient(base_url="...", auth=middleware)
"""

from __future__ import annotations

import abc
import asyncio
import logging
import time
from typing import Any

import httpx

from multi_agent.errors import AuthenticationError, TimeoutError

logger = logging.getLogger("multi_agent.auth")

# ---------------------------------------------------------------------------
# Abstract auth provider
# ---------------------------------------------------------------------------

class AuthProvider(abc.ABC):
    """Base class for authentication providers.

    Subclasses must implement :meth:`get_headers` to return the headers
    that should be attached to outgoing requests.  Optional overrides
    (:meth:`refresh`, :meth:`is_expired`) enable automatic token renewal.
    """

    @abc.abstractmethod
    def get_headers(self) -> dict[str, str]:
        """Return authentication headers for an outgoing request.

        Returns:
            A dict of header name -> value, e.g.
            ``{"Authorization": "Bearer <token>"}``.
        """
        ...

    def refresh(self) -> None:
        """Refresh the authentication credentials.

        The default implementation is a no-op.  Override in providers that
        hold short-lived tokens (e.g. JWT, OAuth2).
        """

    def is_expired(self) -> bool:
        """Return True if the current credentials have expired.

        The default implementation returns False (credentials never expire).
        """
        return False

    def __repr__(self) -> str:
        return f"{type(self).__name__}()"


# ---------------------------------------------------------------------------
# API Key authentication
# ---------------------------------------------------------------------------

class APIKeyAuth(AuthProvider):
    """Static API-key authentication.

    Attaches the key as either an ``Authorization: Bearer <key>`` header
    or a custom header name.

    Args:
        api_key: The API key value.
        header_name: Header to set (default ``Authorization``).
        prefix: Optional prefix before the key (default ``Bearer``).

    Example::

        auth = APIKeyAuth(api_key="sk-abc123")
        headers = auth.get_headers()
        # {"Authorization": "Bearer sk-abc123"}
    """

    def __init__(
        self,
        api_key: str,
        *,
        header_name: str = "Authorization",
        prefix: str = "Bearer",
    ) -> None:
        if not api_key:
            raise ValueError("api_key must not be empty")
        self._api_key = api_key
        self._header_name = header_name
        self._prefix = prefix

    def get_headers(self) -> dict[str, str]:
        if self._prefix:
            return {self._header_name: f"{self._prefix} {self._api_key}"}
        return {self._header_name: self._api_key}

    def __repr__(self) -> str:
        masked = self._api_key[:4] + "..." if len(self._api_key) > 4 else "***"
        return f"APIKeyAuth(key={masked!r})"


# ---------------------------------------------------------------------------
# JWT authentication with auto-refresh
# ---------------------------------------------------------------------------

class JWTAuth(AuthProvider):
    """JWT-based authentication with automatic token refresh.

    Obtains a JSON Web Token from a token endpoint using client credentials,
    caches it, and refreshes it automatically before expiry.

    Args:
        token_url: URL of the OAuth2 token endpoint.
        client_id: Client identifier.
        client_secret: Client secret.
        scopes: Optional list of OAuth2 scopes to request.
        expiry_margin: Seconds before actual expiry to trigger a refresh
            (default 60).
        timeout: HTTP timeout for the token request (default 10s).

    Example::

        auth = JWTAuth(
            token_url="https://auth.example.com/oauth/token",
            client_id="my-app",
            client_secret="s3cret",
            scopes=["api:read", "api:write"],
        )

        # Token is fetched lazily on first get_headers() call
        headers = auth.get_headers()
    """

    def __init__(
        self,
        token_url: str,
        client_id: str,
        client_secret: str,
        *,
        scopes: list[str] | None = None,
        expiry_margin: float = 60.0,
        timeout: float = 10.0,
    ) -> None:
        self._token_url = token_url
        self._client_id = client_id
        self._client_secret = client_secret
        self._scopes = scopes or []
        self._expiry_margin = expiry_margin
        self._timeout = timeout

        self._access_token: str | None = None
        self._expires_at: float = 0.0
        self._refresh_lock: asyncio.Lock | None = None

    # -- synchronous helpers ------------------------------------------------

    def _fetch_token_sync(self) -> dict[str, Any]:
        """Fetch a new token using client credentials (synchronous)."""
        data: dict[str, str] = {
            "grant_type": "client_credentials",
            "client_id": self._client_id,
            "client_secret": self._client_secret,
        }
        if self._scopes:
            data["scope"] = " ".join(self._scopes)

        try:
            with httpx.Client(timeout=self._timeout) as client:
                response = client.post(self._token_url, data=data)
                response.raise_for_status()
                return response.json()
        except httpx.TimeoutException as exc:
            raise TimeoutError(
                f"Token request timed out: {exc}",
                error_code="token_timeout",
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise AuthenticationError(
                f"Token request failed: {exc.response.status_code}",
                status_code=exc.response.status_code,
                body=exc.response.text,
            ) from exc

    def _fetch_token_async(self) -> dict[str, Any]:
        """Fetch a new token using client credentials (async)."""
        data: dict[str, str] = {
            "grant_type": "client_credentials",
            "client_id": self._client_id,
            "client_secret": self._client_secret,
        }
        if self._scopes:
            data["scope"] = " ".join(self._scopes)

        async def _do() -> dict[str, Any]:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(self._token_url, data=data)
                response.raise_for_status()
                return response.json()

        try:
            loop = asyncio.get_running_loop()
            if loop.is_running():
                # We are already inside an async context; create a task
                future: asyncio.Future[dict[str, Any]] = asyncio.ensure_future(_do())
                # Use a small blocking wait with timeout
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor() as pool:
                    result = pool.submit(asyncio.run, _do()).result(timeout=self._timeout + 5)
                return result
            else:
                return asyncio.run(_do())
        except asyncio.TimeoutError as exc:
            raise TimeoutError(
                "Token request timed out",
                error_code="token_timeout",
            ) from exc
        except httpx.TimeoutException as exc:
            raise TimeoutError(
                f"Token request timed out: {exc}",
                error_code="token_timeout",
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise AuthenticationError(
                f"Token request failed: {exc.response.status_code}",
                status_code=exc.response.status_code,
                body=exc.response.text,
            ) from exc

    def _process_token_response(self, token_data: dict[str, Any]) -> None:
        """Extract token and expiry from the response body."""
        self._access_token = token_data.get("access_token")
        if not self._access_token:
            raise AuthenticationError(
                "Token response missing access_token",
                body=token_data,
            )
        expires_in = token_data.get("expires_in", 3600)
        self._expires_at = time.time() + float(expires_in)
        logger.debug(
            "JWT obtained, expires in %ds (margin=%ds)",
            expires_in,
            self._expiry_margin,
        )

    # -- public interface ---------------------------------------------------

    def is_expired(self) -> bool:
        """Return True if the token is missing or about to expire."""
        if self._access_token is None:
            return True
        return time.time() >= (self._expires_at - self._expiry_margin)

    def refresh(self) -> None:
        """Synchronously fetch a fresh JWT from the token endpoint."""
        token_data = self._fetch_token_sync()
        self._process_token_response(token_data)

    async def refresh_async(self) -> None:
        """Asynchronously fetch a fresh JWT from the token endpoint."""
        token_data = self._fetch_token_async()
        self._process_token_response(token_data)

    def get_headers(self) -> dict[str, str]:
        """Return Authorization headers, refreshing the token if needed."""
        if self.is_expired():
            self.refresh()
        if not self._access_token:
            raise AuthenticationError("Failed to obtain access token")
        return {"Authorization": f"Bearer {self._access_token}"}

    async def get_headers_async(self) -> dict[str, str]:
        """Return Authorization headers, refreshing the token if needed (async)."""
        if self.is_expired():
            await self.refresh_async()
        if not self._access_token:
            raise AuthenticationError("Failed to obtain access token")
        return {"Authorization": f"Bearer {self._access_token}"}

    def __repr__(self) -> str:
        return f"JWTAuth(client_id={self._client_id!r}, token_url=...)"


# ---------------------------------------------------------------------------
# OAuth2 Client Credentials
# ---------------------------------------------------------------------------

class OAuth2Auth(AuthProvider):
    """OAuth2 Client Credentials grant authentication.

    Similar to :class:`JWTAuth` but follows the full OAuth2 client credentials
    flow with configurable token endpoint parameters.

    Args:
        token_url: Token endpoint URL.
        client_id: Public client identifier.
        client_secret: Client secret.
        token_field: Response field containing the access token
            (default ``access_token``).
        expiry_field: Response field containing the TTL in seconds
            (default ``expires_in``).
        extra_body: Additional fields to include in the token request.
        scopes: Optional list of scopes.
        timeout: HTTP timeout for the token request (default 10s).

    Example::

        auth = OAuth2Auth(
            token_url="https://auth.example.com/token",
            client_id="service-a",
            client_secret="s3cret",
            extra_body={"audience": "https://api.example.com"},
        )
    """

    def __init__(
        self,
        token_url: str,
        client_id: str,
        client_secret: str,
        *,
        token_field: str = "access_token",
        expiry_field: str = "expires_in",
        extra_body: dict[str, str] | None = None,
        scopes: list[str] | None = None,
        timeout: float = 10.0,
    ) -> None:
        self._token_url = token_url
        self._client_id = client_id
        self._client_secret = client_secret
        self._token_field = token_field
        self._expiry_field = expiry_field
        self._extra_body = extra_body or {}
        self._scopes = scopes or []
        self._timeout = timeout

        self._access_token: str | None = None
        self._expires_at: float = 0.0

    def _build_token_request(self) -> dict[str, str]:
        body: dict[str, str] = {
            "grant_type": "client_credentials",
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            **self._extra_body,
        }
        if self._scopes:
            body["scope"] = " ".join(self._scopes)
        return body

    def _fetch_token(self) -> dict[str, Any]:
        """Fetch a new access token synchronously."""
        try:
            with httpx.Client(timeout=self._timeout) as client:
                response = client.post(self._token_url, data=self._build_token_request())
                response.raise_for_status()
                return response.json()
        except httpx.TimeoutException as exc:
            raise TimeoutError(
                f"OAuth2 token request timed out: {exc}",
                error_code="token_timeout",
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise AuthenticationError(
                f"OAuth2 token request failed: {exc.response.status_code}",
                status_code=exc.response.status_code,
                body=exc.response.text,
            ) from exc

    async def _fetch_token_async(self) -> dict[str, Any]:
        """Fetch a new access token asynchronously."""
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            try:
                response = await client.post(self._token_url, data=self._build_token_request())
                response.raise_for_status()
                return response.json()
            except httpx.TimeoutException as exc:
                raise TimeoutError(
                    f"OAuth2 token request timed out: {exc}",
                    error_code="token_timeout",
                ) from exc
            except httpx.HTTPStatusError as exc:
                raise AuthenticationError(
                    f"OAuth2 token request failed: {exc.response.status_code}",
                    status_code=exc.response.status_code,
                    body=exc.response.text,
                ) from exc

    def _process_response(self, data: dict[str, Any]) -> None:
        self._access_token = data.get(self._token_field)
        if not self._access_token:
            raise AuthenticationError(
                f"Token response missing '{self._token_field}'",
                body=data,
            )
        expires_in = float(data.get(self._expiry_field, 3600))
        self._expires_at = time.time() + expires_in

    def is_expired(self) -> bool:
        if self._access_token is None:
            return True
        # Refresh 30s before expiry
        return time.time() >= (self._expires_at - 30.0)

    def refresh(self) -> None:
        self._process_response(self._fetch_token())

    async def refresh_async(self) -> None:
        self._process_response(await self._fetch_token_async())

    def get_headers(self) -> dict[str, str]:
        if self.is_expired():
            self.refresh()
        if not self._access_token:
            raise AuthenticationError("Failed to obtain OAuth2 access token")
        return {"Authorization": f"Bearer {self._access_token}"}

    async def get_headers_async(self) -> dict[str, str]:
        if self.is_expired():
            await self.refresh_async()
        if not self._access_token:
            raise AuthenticationError("Failed to obtain OAuth2 access token")
        return {"Authorization": f"Bearer {self._access_token}"}

    def __repr__(self) -> str:
        return f"OAuth2Auth(client_id={self._client_id!r})"


# ---------------------------------------------------------------------------
# Auth middleware chain
# ---------------------------------------------------------------------------

class AuthMiddleware(AuthProvider):
    """Chain of auth providers with automatic fallback.

    Tries each provider in order.  If a provider's :meth:`get_headers` raises
    or the resulting headers fail (401 response), the next provider is tried.

    Args:
        providers: Ordered list of :class:`AuthProvider` instances.

    Example::

        middleware = AuthMiddleware([
            JWTAuth(token_url="...", client_id="...", client_secret="..."),
            APIKeyAuth(api_key="sk-..."),
        ])

        # The middleware tries JWT first; if it fails, falls back to API key
        headers = middleware.get_headers()
    """

    def __init__(self, providers: list[AuthProvider]) -> None:
        if not providers:
            raise ValueError("At least one auth provider is required")
        self._providers = list(providers)
        self._active_index: int = 0

    @property
    def active_provider(self) -> AuthProvider:
        """The provider currently in use."""
        return self._providers[self._active_index]

    @property
    def providers(self) -> list[AuthProvider]:
        """Read-only view of the provider chain."""
        return list(self._providers)

    def get_headers(self) -> dict[str, str]:
        """Try each provider in order until one succeeds.

        Returns:
            Authentication headers from the first successful provider.

        Raises:
            AuthenticationError: If all providers fail.
        """
        last_error: Exception | None = None
        for idx, provider in enumerate(self._providers):
            try:
                headers = provider.get_headers()
                if headers:
                    self._active_index = idx
                    return headers
            except Exception as exc:
                last_error = exc
                logger.debug(
                    "Provider %s failed: %s", type(provider).__name__, exc,
                )
                continue
        raise AuthenticationError(
            f"All authentication providers failed ({len(self._providers)} attempted)",
            details=str(last_error) if last_error else None,
        )

    async def get_headers_async(self) -> dict[str, str]:
        """Async variant: try each provider, supporting async refresh.

        Returns:
            Authentication headers from the first successful provider.

        Raises:
            AuthenticationError: If all providers fail.
        """
        last_error: Exception | None = None
        for idx, provider in enumerate(self._providers):
            try:
                # Try async variant first if available
                if hasattr(provider, "get_headers_async"):
                    coro = provider.get_headers_async()
                    if asyncio.iscoroutine(coro):
                        headers = await coro
                    else:
                        headers = coro  # type: ignore[assignment]
                else:
                    headers = provider.get_headers()
                if headers:
                    self._active_index = idx
                    return headers
            except Exception as exc:
                last_error = exc
                logger.debug(
                    "Provider %s failed: %s", type(provider).__name__, exc,
                )
                continue
        raise AuthenticationError(
            f"All authentication providers failed ({len(self._providers)} attempted)",
            details=str(last_error) if last_error else None,
        )

    def refresh(self) -> None:
        """Refresh the currently active provider."""
        self._providers[self._active_index].refresh()

    def is_expired(self) -> bool:
        """Return True if the active provider's credentials are expired."""
        return self._providers[self._active_index].is_expired()

    def failover(self) -> AuthProvider:
        """Manually advance to the next provider in the chain.

        Returns:
            The newly activated provider.

        Raises:
            AuthenticationError: If there are no more providers.
        """
        next_idx = self._active_index + 1
        if next_idx >= len(self._providers):
            raise AuthenticationError("No more authentication providers available")
        self._active_index = next_idx
        logger.info(
            "Failing over to provider %s (index %d)",
            type(self._providers[next_idx]).__name__,
            next_idx,
        )
        return self._providers[next_idx]

    def reset(self) -> None:
        """Reset to the first provider in the chain."""
        self._active_index = 0

    def __repr__(self) -> str:
        names = [type(p).__name__ for p in self._providers]
        active = type(self._providers[self._active_index]).__name__
        return f"AuthMiddleware(providers={names}, active={active!r})"


__all__ = [
    "AuthProvider",
    "APIKeyAuth",
    "JWTAuth",
    "OAuth2Auth",
    "AuthMiddleware",
]
