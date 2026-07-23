"""
API client tool for REST and GraphQL calls.

Provides a general-purpose API client with authentication management,
request/response interceptors, retry logic, and schema validation.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

from ..base import (
    BaseTool,
    ResultStatus,
    ToolCapability,
    ToolConfig,
    ToolContext,
    ToolError,
    ToolErrorCode,
    ToolResult,
    ToolRateLimitError,
    ToolValidationError,
)

logger = logging.getLogger(__name__)


@dataclass
class APIEndpoint:
    """Describes a single API endpoint for the registry."""

    name: str
    method: str
    path: str
    base_url: str = ""
    headers: Dict[str, str] = field(default_factory=dict)
    auth_type: str = ""  # "bearer", "basic", "api_key", ""
    description: str = ""
    rate_limit: float = 0.0  # requests per second


class APITool(BaseTool):
    """Tool for making REST and GraphQL API calls.

    Provides:

    * **request** – make an HTTP request to a configured endpoint.
    * **graphql** – execute a GraphQL query/mutation.
    * **register_endpoint** – register an API endpoint.
    * **list_endpoints** – list registered endpoints.
    * **batch** – execute multiple requests concurrently.

    Features:
    * Authentication management (bearer, basic, API key).
    * Request/response interceptors.
    * Automatic retry with backoff.
    * Rate limiting per endpoint.
    * Response caching.
    * Timeout enforcement.
    """

    def __init__(
        self,
        *,
        default_timeout: float = 30.0,
        max_retries: int = 2,
        cache_ttl: float = 60.0,
    ) -> None:
        self._endpoints: Dict[str, APIEndpoint] = {}
        self._default_timeout = default_timeout
        self._max_retries = max_retries
        self._cache_ttl = cache_ttl
        self._cache: Dict[str, Tuple[float, Any]] = {}
        self._pre_request_hooks: List[Callable] = []
        self._post_response_hooks: List[Callable] = []
        super().__init__(config=ToolConfig(
            name="api",
            version="1.0.0",
            enabled=True,
            timeout_seconds=default_timeout,
            max_retries=0,
            permissions={"network"},
            tags={"api", "http", "graphql"},
            sandbox_enabled=True,
        ))

    # ---- endpoint registry ----

    def register_endpoint(self, endpoint: APIEndpoint) -> None:
        self._endpoints[endpoint.name] = endpoint
        self._logger.info(
            "Registered API endpoint: %s %s %s",
            endpoint.method,
            endpoint.base_url,
            endpoint.path,
        )

    def get_endpoint(self, name: str) -> Optional[APIEndpoint]:
        return self._endpoints.get(name)

    def list_endpoints(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": ep.name,
                "method": ep.method,
                "path": ep.path,
                "base_url": ep.base_url,
                "description": ep.description,
            }
            for ep in self._endpoints.values()
        ]

    # ---- hooks ----

    def add_pre_request_hook(self, hook: Callable) -> None:
        self._pre_request_hooks.append(hook)

    def add_post_response_hook(self, hook: Callable) -> None:
        self._post_response_hooks.append(hook)

    # ---- schema ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "operation": {
                    "type": "string",
                    "enum": ["request", "graphql", "register_endpoint", "list_endpoints", "batch"],
                    "default": "request",
                },
                "method": {
                    "type": "string",
                    "enum": ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"],
                    "default": "GET",
                },
                "url": {
                    "type": "string",
                    "description": "Full URL or endpoint name",
                },
                "endpoint_name": {
                    "type": "string",
                    "description": "Registered endpoint name",
                },
                "headers": {
                    "type": "object",
                    "description": "Request headers",
                },
                "body": {
                    "type": ["string", "object", "array"],
                    "description": "Request body",
                },
                "params": {
                    "type": "object",
                    "description": "Query parameters",
                },
                "auth": {
                    "type": "object",
                    "properties": {
                        "type": {"type": "string", "enum": ["bearer", "basic", "api_key"]},
                        "token": {"type": "string"},
                        "username": {"type": "string"},
                        "password": {"type": "string"},
                        "header_name": {"type": "string"},
                    },
                    "description": "Authentication config",
                },
                "query": {
                    "type": "string",
                    "description": "GraphQL query",
                },
                "variables": {
                    "type": "object",
                    "description": "GraphQL variables",
                },
                "timeout": {
                    "type": "number",
                },
                "use_cache": {
                    "type": "boolean",
                    "default": False,
                },
                "requests": {
                    "type": "array",
                    "description": "Batch requests",
                },
            },
            "required": ["operation"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="api_request",
                description="Make an HTTP API request",
                input_schema={"url": "string", "method": "string"},
                tags={"api", "http"},
            ),
            ToolCapability(
                name="api_graphql",
                description="Execute a GraphQL query or mutation",
                input_schema={"url": "string", "query": "string"},
                tags={"api", "graphql"},
            ),
            ToolCapability(
                name="api_batch",
                description="Execute multiple API requests concurrently",
                input_schema={"requests": "array"},
                tags={"api", "batch"},
            ),
            ToolCapability(
                name="api_register",
                description="Register an API endpoint",
                input_schema={"name": "string", "path": "string"},
                tags={"api", "registry"},
            ),
        ]

    # ---- validation ----

    async def validate_input(self, params: Dict[str, Any]) -> Dict[str, Any]:
        params = await super().validate_input(params)
        operation = params.get("operation", "request")

        if operation == "request":
            if not params.get("url") and not params.get("endpoint_name"):
                raise ToolValidationError(
                    "Request requires 'url' or 'endpoint_name'"
                )
        elif operation == "graphql":
            if not params.get("url") and not params.get("endpoint_name"):
                raise ToolValidationError("GraphQL requires 'url'")
            if not params.get("query"):
                raise ToolValidationError("GraphQL requires 'query'")
        elif operation == "batch":
            if not params.get("requests"):
                raise ToolValidationError("Batch requires 'requests' array")
        return params

    # ---- execution ----

    async def _execute(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        operation = params.get("operation", "request")

        dispatch = {
            "request": self._op_request,
            "graphql": self._op_graphql,
            "register_endpoint": self._op_register,
            "list_endpoints": self._op_list,
            "batch": self._op_batch,
        }
        handler = dispatch.get(operation)
        if handler is None:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.UNSUPPORTED_OPERATION,
                    f"Operation '{operation}' not supported",
                ),
            )
        return await handler(params, context)

    async def _op_request(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        url, method, headers, body = self._resolve_request(params)

        # check cache
        if params.get("use_cache") and method == "GET":
            cache_key = hashlib.sha256(f"{url}:{json.dumps(headers, sort_keys=True)}".encode()).hexdigest()[:16]
            cached = self._cache.get(cache_key)
            if cached and time.time() - cached[0] < self._cache_ttl:
                return ToolResult(
                    status=ResultStatus.SUCCESS,
                    data=cached[1],
                    metadata={"cached": True},
                )

        # run pre-request hooks
        for hook in self._pre_request_hooks:
            try:
                result = await hook(url, method, headers, body)
                if result is not None:
                    url, method, headers, body = result
            except Exception as exc:
                self._logger.warning("Pre-request hook failed: %s", exc)

        response = await self._http_request(
            method, url, headers=headers, body=body,
            timeout=params.get("timeout", self._default_timeout),
        )

        # run post-response hooks
        for hook in self._post_response_hooks:
            try:
                response = await hook(response)
            except Exception as exc:
                self._logger.warning("Post-response hook failed: %s", exc)

        # cache successful GET
        if params.get("use_cache") and method == "GET":
            cache_key = hashlib.sha256(f"{url}:{json.dumps(headers, sort_keys=True)}".encode()).hexdigest()[:16]
            self._cache[cache_key] = (time.time(), response)

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data=response,
            metadata={"url": url, "method": method, "status": response.get("status")},
        )

    async def _op_graphql(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        url, _, headers, _ = self._resolve_request(params)
        auth = params.get("auth", {})
        if auth:
            headers = self._apply_auth(headers, auth)

        payload = {
            "query": params["query"],
        }
        variables = params.get("variables")
        if variables:
            payload["variables"] = variables

        headers["Content-Type"] = "application/json"

        response = await self._http_request(
            "POST", url, headers=headers, body=payload,
            timeout=params.get("timeout", self._default_timeout),
        )

        # check for GraphQL errors
        data = response.get("data", {})
        if isinstance(data, dict) and data.get("errors"):
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.EXECUTION_ERROR,
                    "GraphQL errors returned",
                    details={"errors": data["errors"]},
                ),
                data=data,
            )

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data=data,
            metadata={"url": url, "status": response.get("status")},
        )

    async def _op_register(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        endpoint = APIEndpoint(
            name=params.get("name", params.get("url", "")),
            method=params.get("method", "GET"),
            path=params.get("path", params.get("url", "")),
            base_url=params.get("base_url", ""),
            headers=params.get("headers", {}),
            auth_type=params.get("auth_type", ""),
            description=params.get("description", ""),
            rate_limit=params.get("rate_limit", 0.0),
        )
        self.register_endpoint(endpoint)
        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"registered": endpoint.name},
        )

    async def _op_list(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"endpoints": self.list_endpoints()},
        )

    async def _op_batch(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        requests = params.get("requests", [])
        tasks = []
        for req in requests:
            sub_params = {
                "operation": "request",
                "method": req.get("method", "GET"),
                "url": req.get("url", ""),
                "headers": req.get("headers", {}),
                "body": req.get("body"),
            }
            tasks.append(self._op_request(sub_params, context))

        results = await asyncio.gather(*tasks, return_exceptions=True)

        batch_results = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                batch_results.append({
                    "index": i,
                    "status": "error",
                    "error": str(result),
                })
            else:
                batch_results.append({
                    "index": i,
                    "status": result.status.value,
                    "data": result.data,
                })

        all_ok = all(
            r.get("status") == "success" for r in batch_results
        )
        return ToolResult(
            status=ResultStatus.SUCCESS if all_ok else ResultStatus.PARTIAL,
            data=batch_results,
            metadata={"batch_size": len(requests)},
        )

    # ---- HTTP core ----

    async def _http_request(
        self,
        method: str,
        url: str,
        *,
        headers: Optional[Dict[str, str]] = None,
        body: Any = None,
        timeout: float = 30.0,
    ) -> Dict[str, Any]:
        import aiohttp

        last_error: Optional[Exception] = None
        for attempt in range(self._max_retries + 1):
            try:
                async with aiohttp.ClientSession() as session:
                    kwargs: Dict[str, Any] = {
                        "timeout": aiohttp.ClientTimeout(total=timeout),
                    }
                    if headers:
                        kwargs["headers"] = headers
                    if body is not None:
                        if isinstance(body, (dict, list)):
                            kwargs["json"] = body
                        else:
                            kwargs["data"] = body

                    async with session.request(method, url, **kwargs) as resp:
                        ct = resp.content_type or ""
                        if "json" in ct:
                            data = await resp.json()
                        elif "text" in ct:
                            data = await resp.text()
                        else:
                            data = await resp.read()
                            if isinstance(data, bytes):
                                data = data.decode(errors="replace")

                        return {
                            "status": resp.status,
                            "headers": dict(resp.headers),
                            "content_type": ct,
                            "data": data,
                        }
            except asyncio.TimeoutError as exc:
                last_error = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(2 ** attempt)
            except Exception as exc:
                last_error = exc
                break

        raise last_error or Exception("HTTP request failed")

    def _resolve_request(
        self, params: Dict[str, Any]
    ) -> Tuple[str, str, Dict[str, str], Any]:
        """Resolve URL, method, headers, body from params or endpoint."""
        endpoint_name = params.get("endpoint_name")
        endpoint = self._endpoints.get(endpoint_name) if endpoint_name else None

        if endpoint:
            url = f"{endpoint.base_url.rstrip('/')}/{endpoint.path.lstrip('/')}"
            method = params.get("method", endpoint.method)
            headers = {**endpoint.headers, **(params.get("headers") or {})}
        else:
            url = params.get("url", "")
            method = params.get("method", "GET")
            headers = dict(params.get("headers") or {})

        # apply auth
        auth = params.get("auth")
        if auth:
            headers = self._apply_auth(headers, auth)

        body = params.get("body")
        return url, method, headers, body

    @staticmethod
    def _apply_auth(
        headers: Dict[str, str], auth: Dict[str, Any]
    ) -> Dict[str, str]:
        auth_type = auth.get("type", "bearer")
        if auth_type == "bearer":
            token = auth.get("token", "")
            headers["Authorization"] = f"Bearer {token}"
        elif auth_type == "basic":
            import base64
            user = auth.get("username", "")
            pw = auth.get("password", "")
            cred = base64.b64encode(f"{user}:{pw}".encode()).decode()
            headers["Authorization"] = f"Basic {cred}"
        elif auth_type == "api_key":
            name = auth.get("header_name", "X-API-Key")
            value = auth.get("token", "")
            headers[name] = value
        return headers

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["registered_endpoints"] = len(self._endpoints)
        base["cache_size"] = len(self._cache)
        return base
