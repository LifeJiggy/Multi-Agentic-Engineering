"""
Web fetch and search tool.

Provides HTTP request capabilities and web search integration with
rate limiting, retry logic, caching, and response parsing.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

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
class _CacheEntry:
    data: Any
    created_at: float
    ttl: float

    @property
    def expired(self) -> bool:
        return time.time() - self.created_at > self.ttl


class WebTool(BaseTool):
    """Tool for HTTP requests and web search.

    Provides:

    * **fetch** – fetch a URL and return content.
    * **post** – send a POST request.
    * **search** – web search via configured provider.
    * **head** – HEAD request for metadata.
    * **download** – download a file.

    Features:
    * Response caching with configurable TTL.
    * Rate limiting (per-domain).
    * Automatic retry with backoff.
    * Content type detection and parsing.
    * HTML-to-text conversion.
    """

    def __init__(
        self,
        *,
        user_agent: str = "MultiAgent-Tools/1.0",
        timeout: float = 30.0,
        max_retries: int = 2,
        cache_ttl: float = 300.0,
        rate_limit_per_second: float = 10.0,
        max_response_bytes: int = 10 * 1024 * 1024,
    ) -> None:
        self._user_agent = user_agent
        self._max_retries = max_retries
        self._cache_ttl = cache_ttl
        self._rate_limit = rate_limit_per_second
        self._max_response_bytes = max_response_bytes
        self._cache: Dict[str, _CacheEntry] = {}
        self._rate_limiters: Dict[str, float] = {}
        super().__init__(config=ToolConfig(
            name="web",
            version="1.0.0",
            enabled=True,
            timeout_seconds=timeout,
            max_retries=0,
            permissions={"network"},
            tags={"web", "http", "search"},
            sandbox_enabled=True,
        ))

    # ---- cache ----

    def _cache_key(self, method: str, url: str) -> str:
        return hashlib.sha256(f"{method}:{url}".encode()).hexdigest()[:16]

    def _get_cached(self, key: str) -> Optional[Any]:
        entry = self._cache.get(key)
        if entry and not entry.expired:
            return entry.data
        if entry:
            del self._cache[key]
        return None

    def _set_cache(self, key: str, data: Any) -> None:
        self._cache[key] = _CacheEntry(
            data=data, created_at=time.time(), ttl=self._cache_ttl
        )

    # ---- rate limiting ----

    def _check_rate_limit(self, domain: str) -> bool:
        now = time.time()
        last = self._rate_limiters.get(domain, 0.0)
        if now - last < 1.0 / self._rate_limit:
            return False
        self._rate_limiters[domain] = now
        return True

    # ---- schema ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "operation": {
                    "type": "string",
                    "enum": ["fetch", "post", "search", "head", "download"],
                    "default": "fetch",
                },
                "url": {
                    "type": "string",
                    "description": "Target URL",
                },
                "method": {
                    "type": "string",
                    "default": "GET",
                },
                "headers": {
                    "type": "object",
                    "description": "Request headers",
                },
                "body": {
                    "type": ["string", "object"],
                    "description": "Request body (string or JSON)",
                },
                "query": {
                    "type": "string",
                    "description": "Search query",
                },
                "search_provider": {
                    "type": "string",
                    "enum": ["google", "bing", "duckduckgo"],
                    "default": "duckduckgo",
                },
                "format": {
                    "type": "string",
                    "enum": ["text", "json", "html", "markdown"],
                    "default": "text",
                },
                "max_results": {
                    "type": "integer",
                    "default": 10,
                },
                "timeout": {
                    "type": "number",
                },
                "follow_redirects": {
                    "type": "boolean",
                    "default": True,
                },
                "use_cache": {
                    "type": "boolean",
                    "default": True,
                },
            },
            "required": ["url"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="web_fetch",
                description="Fetch content from a URL",
                input_schema={"url": "string"},
                tags={"web", "http"},
            ),
            ToolCapability(
                name="web_post",
                description="Send POST request to a URL",
                input_schema={"url": "string", "body": "string"},
                tags={"web", "http"},
            ),
            ToolCapability(
                name="web_search",
                description="Search the web",
                input_schema={"query": "string"},
                tags={"web", "search"},
            ),
            ToolCapability(
                name="web_head",
                description="HEAD request for URL metadata",
                input_schema={"url": "string"},
                tags={"web", "http"},
            ),
            ToolCapability(
                name="web_download",
                description="Download a file from URL",
                input_schema={"url": "string"},
                tags={"web", "download"},
            ),
        ]

    # ---- validation ----

    async def validate_input(self, params: Dict[str, Any]) -> Dict[str, Any]:
        params = await super().validate_input(params)
        operation = params.get("operation", "fetch")
        if operation in ("fetch", "post", "head", "download"):
            url = params.get("url", "")
            if not url:
                raise ToolValidationError(f"Operation '{operation}' requires a 'url'")
            if not url.startswith(("http://", "https://")):
                raise ToolValidationError(f"Invalid URL: {url}")
        if operation == "search" and not params.get("query"):
            raise ToolValidationError("Search requires a 'query'")
        return params

    # ---- execution ----

    async def _execute(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        operation = params.get("operation", "fetch")

        # check cache for GET
        if operation == "fetch" and params.get("use_cache", True):
            key = self._cache_key("GET", params["url"])
            cached = self._get_cached(key)
            if cached is not None:
                return ToolResult(
                    status=ResultStatus.SUCCESS,
                    data=cached,
                    metadata={"cached": True},
                )

        dispatch = {
            "fetch": self._op_fetch,
            "post": self._op_post,
            "search": self._op_search,
            "head": self._op_head,
            "download": self._op_download,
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

        try:
            result = await handler(params, context)
        except ToolError:
            raise
        except Exception as exc:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.NETWORK_ERROR,
                    str(exc),
                    cause=exc,
                ),
            )

        # cache successful GET
        if (
            operation == "fetch"
            and result.success
            and params.get("use_cache", True)
        ):
            key = self._cache_key("GET", params["url"])
            self._set_cache(key, result.data)

        return result

    async def _make_request(
        self,
        method: str,
        url: str,
        *,
        headers: Optional[Dict[str, str]] = None,
        body: Optional[Any] = None,
        timeout: Optional[float] = None,
        follow_redirects: bool = True,
    ) -> Dict[str, Any]:
        import aiohttp

        req_headers = {"User-Agent": self._user_agent}
        if headers:
            req_headers.update(headers)

        effective_timeout = timeout or self._config.timeout_seconds
        max_redirects = 10 if follow_redirects else 0

        last_error: Optional[Exception] = None
        for attempt in range(self._max_retries + 1):
            try:
                async with aiohttp.ClientSession(
                    headers=req_headers,
                    max_redirects=max_redirects,
                ) as session:
                    kwargs: Dict[str, Any] = {
                        "timeout": aiohttp.ClientTimeout(
                            total=effective_timeout
                        ),
                    }
                    if body is not None:
                        if isinstance(body, dict):
                            kwargs["json"] = body
                        else:
                            kwargs["data"] = body

                    async with session.request(method, url, **kwargs) as resp:
                        content_type = resp.content_type or ""
                        if "json" in content_type:
                            data = await resp.json()
                        elif "text" in content_type or "html" in content_type:
                            data = await resp.text()
                        else:
                            data = await resp.read()

                        return {
                            "status": resp.status,
                            "headers": dict(resp.headers),
                            "content_type": content_type,
                            "data": data,
                            "url": str(resp.url),
                        }
            except asyncio.TimeoutError as exc:
                last_error = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(2 ** attempt)
            except Exception as exc:
                last_error = exc
                break

        raise last_error or Exception("Request failed")

    async def _op_fetch(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        url = params["url"]
        domain = urllib.parse.urlparse(url).hostname or ""

        if not self._check_rate_limit(domain):
            raise ToolRateLimitError(
                f"Rate limit exceeded for {domain}",
                retry_after=1.0 / self._rate_limit,
            )

        result = await self._make_request(
            "GET",
            url,
            headers=params.get("headers"),
            timeout=params.get("timeout"),
            follow_redirects=params.get("follow_redirects", True),
        )

        fmt = params.get("format", "text")
        parsed = self._parse_response(result, fmt)

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data=parsed,
            metadata={
                "status": result["status"],
                "content_type": result["content_type"],
                "url": result["url"],
            },
        )

    async def _op_post(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        url = params["url"]
        result = await self._make_request(
            "POST",
            url,
            headers=params.get("headers"),
            body=params.get("body"),
            timeout=params.get("timeout"),
        )

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={
                "status": result["status"],
                "data": result["data"],
                "headers": result["headers"],
            },
        )

    async def _op_search(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        query = params["query"]
        provider = params.get("search_provider", "duckduckgo")
        max_results = params.get("max_results", 10)

        # DuckDuckGo instant answer API (no key required)
        if provider == "duckduckgo":
            encoded = urllib.parse.quote(query)
            url = f"https://api.duckduckgo.com/?q={encoded}&format=json&no_html=1"
            result = await self._make_request("GET", url)

            data = result["data"] if isinstance(result["data"], dict) else {}
            results_list = []
            for key in ("Abstract", "Answer", "Definition"):
                if data.get(key):
                    results_list.append({
                        "title": key,
                        "snippet": data[key],
                        "url": data.get(f"{key}URL", ""),
                    })

            for topic in data.get("RelatedTopics", [])[:max_results]:
                if isinstance(topic, dict) and "Text" in topic:
                    results_list.append({
                        "title": topic.get("Text", "")[:100],
                        "snippet": topic.get("Text", ""),
                        "url": topic.get("FirstURL", ""),
                    })

            return ToolResult(
                status=ResultStatus.SUCCESS,
                data={
                    "query": query,
                    "provider": provider,
                    "results": results_list[:max_results],
                    "total": len(results_list),
                },
            )

        # generic search via scraping placeholder
        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={
                "query": query,
                "provider": provider,
                "results": [],
                "message": f"Search provider '{provider}' not fully implemented",
            },
        )

    async def _op_head(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        result = await self._make_request("HEAD", params["url"])
        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={
                "status": result["status"],
                "headers": result["headers"],
                "content_type": result["content_type"],
                "url": result["url"],
            },
        )

    async def _op_download(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        result = await self._make_request("GET", params["url"])
        data = result["data"]

        if isinstance(data, bytes):
            import base64
            encoded = base64.b64encode(data).decode()
            return ToolResult(
                status=ResultStatus.SUCCESS,
                data={
                    "content_base64": encoded,
                    "size": len(data),
                    "content_type": result["content_type"],
                },
            )

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"content": data, "content_type": result["content_type"]},
        )

    # ---- response parsing ----

    def _parse_response(self, result: Dict[str, Any], fmt: str) -> Any:
        data = result["data"]
        if fmt == "json" and isinstance(data, str):
            try:
                return json.loads(data)
            except json.JSONDecodeError:
                return {"raw": data}
        if fmt == "markdown" and isinstance(data, str):
            return self._html_to_markdown(data)
        if fmt == "text" and isinstance(data, str):
            return self._strip_html(data)
        return data

    @staticmethod
    def _strip_html(html: str) -> str:
        """Simple HTML-to-text conversion."""
        text = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL)
        text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.DOTALL)
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\s+", " ", text)
        return text.strip()

    @staticmethod
    def _html_to_markdown(html: str) -> str:
        """Basic HTML-to-markdown conversion."""
        md = html
        md = re.sub(r"<h1[^>]*>(.*?)</h1>", r"# \1\n", md, flags=re.DOTALL)
        md = re.sub(r"<h2[^>]*>(.*?)</h2>", r"## \1\n", md, flags=re.DOTALL)
        md = re.sub(r"<h3[^>]*>(.*?)</h3>", r"### \1\n", md, flags=re.DOTALL)
        md = re.sub(r"<p[^>]*>(.*?)</p>", r"\1\n\n", md, flags=re.DOTALL)
        md = re.sub(r"<br\s*/?>", "\n", md)
        md = re.sub(r"<li[^>]*>(.*?)</li>", r"- \1\n", md, flags=re.DOTALL)
        md = re.sub(r"<a[^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>", r"[\2](\1)", md, flags=re.DOTALL)
        md = re.sub(r"<[^>]+>", "", md)
        md = re.sub(r"\n{3,}", "\n\n", md)
        return md.strip()

    # ---- cache clear ----

    def clear_cache(self) -> int:
        count = len(self._cache)
        self._cache.clear()
        return count

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["cache_size"] = len(self._cache)
        base["rate_limiters"] = len(self._rate_limiters)
        return base
