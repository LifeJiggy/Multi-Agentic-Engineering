"""
Sourcegraph code intelligence adapter.

Wraps the Sourcegraph API for code search, navigation, and intelligence.
Sourcegraph provides cross-repository code search, code navigation, and
AI-powered code generation via the Cody assistant.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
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
    ToolValidationError,
)

logger = logging.getLogger(__name__)


@dataclass
class SourcegraphConfig:
    """Sourcegraph adapter configuration.

    Attributes:
        api_base: Sourcegraph instance URL (default: sourcegraph.com).
        api_token: Authentication token.
        cody_enabled: Enable Cody AI assistant.
        cody_model: Model for Cody.
        timeout: API request timeout.
        workspace: Default workspace / repo scope.
    """

    api_base: str = "https://sourcegraph.com"
    api_token: str = ""
    cody_enabled: bool = True
    cody_model: str = "claude-sonnet-4-20250514"
    timeout: float = 30.0
    workspace: str = "."


class SourcegraphAdapter(BaseTool):
    """Adapter wrapping Sourcegraph code intelligence.

    Provides:

    * **search** – cross-repo code search.
    * **navigate** – code navigation (definitions, references).
    * **chat** – Cody AI chat.
    * **generate** – Cody code generation.
    * **explain** – Cody code explanation.
    * **symbols** – symbol search and navigation.

    All operations go through the Sourcegraph / Cody REST API.
    """

    def __init__(self, config: Optional[SourcegraphConfig] = None) -> None:
        self._sg_config = config or SourcegraphConfig()
        super().__init__(config=self._make_config())

    def _make_config(self) -> ToolConfig:
        return ToolConfig(
            name="sourcegraph",
            version="1.0.0",
            enabled=True,
            timeout_seconds=self._sg_config.timeout,
            max_retries=1,
            permissions={"code_read", "network"},
            tags={"code", "search", "intelligence"},
            sandbox_enabled=True,
        )

    # ---- lifecycle ----

    async def setup(self) -> None:
        self._token = self._sg_config.api_token or os.environ.get(
            "SOURCEGRAPH_ACCESS_TOKEN", ""
        )
        self._available = bool(self._token)
        if self._available:
            self._logger.info("Sourcegraph token found; API available")
        else:
            self._logger.warning("No Sourcegraph token; API calls will fail")

    async def teardown(self) -> None:
        self._logger.debug("SourcegraphAdapter teardown")

    # ---- schema & capabilities ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Search query, question, or instruction",
                },
                "operation": {
                    "type": "string",
                    "enum": [
                        "search",
                        "navigate",
                        "chat",
                        "generate",
                        "explain",
                        "symbols",
                    ],
                    "default": "search",
                },
                "repository": {
                    "type": "string",
                    "description": "Repository scope (e.g. 'github.com/org/repo')",
                },
                "file_pattern": {
                    "type": "string",
                    "description": "File pattern filter for search",
                },
                "language": {
                    "type": "string",
                    "description": "Programming language filter",
                },
                "context": {
                    "type": "string",
                    "description": "Additional context for Cody",
                },
                "max_results": {
                    "type": "integer",
                    "default": 20,
                },
            },
            "required": ["prompt"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="code_search",
                description="Cross-repository code search via Sourcegraph",
                input_schema={"prompt": "string"},
                tags={"code", "search"},
            ),
            ToolCapability(
                name="code_navigate",
                description="Code navigation (definitions, references)",
                input_schema={"prompt": "string", "repository": "string"},
                tags={"code", "navigation"},
            ),
            ToolCapability(
                name="cody_chat",
                description="Cody AI conversational assistant",
                input_schema={"prompt": "string"},
                tags={"code", "chat", "ai"},
            ),
            ToolCapability(
                name="cody_generate",
                description="Cody code generation",
                input_schema={"prompt": "string"},
                tags={"code", "generation", "ai"},
            ),
            ToolCapability(
                name="code_explain",
                description="Cody code explanation",
                input_schema={"prompt": "string"},
                tags={"code", "education", "ai"},
            ),
            ToolCapability(
                name="symbol_search",
                description="Symbol search and navigation",
                input_schema={"prompt": "string"},
                tags={"code", "symbols"},
            ),
        ]

    # ---- validation ----

    async def validate_input(self, params: Dict[str, Any]) -> Dict[str, Any]:
        params = await super().validate_input(params)
        if not params.get("prompt", "").strip():
            raise ToolValidationError("Prompt must not be empty")
        return params

    # ---- execution ----

    async def _execute(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        if not self._available:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.CONFIGURATION_ERROR,
                    "No Sourcegraph API token configured",
                ),
            )

        operation = params.get("operation", "search")
        dispatch = {
            "search": self._op_search,
            "navigate": self._op_navigate,
            "chat": self._op_cody_chat,
            "generate": self._op_cody_generate,
            "explain": self._op_cody_explain,
            "symbols": self._op_symbols,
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

    async def _api_request(
        self,
        endpoint: str,
        payload: Dict[str, Any],
        *,
        method: str = "POST",
    ) -> Any:
        import aiohttp

        headers = {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
        }
        url = f"{self._sg_config.api_base}{endpoint}"

        try:
            async with aiohttp.ClientSession() as session:
                async with session.request(
                    method,
                    url,
                    headers=headers,
                    json=payload,
                    timeout=aiohttp.ClientTimeout(
                        total=self._sg_config.timeout
                    ),
                ) as resp:
                    if resp.status != 200:
                        body = await resp.text()
                        raise ToolError(
                            ToolErrorCode.NETWORK_ERROR,
                            f"Sourcegraph API returned {resp.status}",
                            details={"response": body[:1000]},
                        )
                    return await resp.json()
        except aiohttp.ClientError as exc:
            raise ToolError(
                ToolErrorCode.NETWORK_ERROR,
                str(exc),
                cause=exc,
            )

    async def _op_search(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        query = params["prompt"]
        repo = params.get("repository", "")
        if repo:
            query = f"repo:{repo} {query}"
        lang = params.get("language")
        if lang:
            query = f"lang:{lang} {query}"
        fp = params.get("file_pattern")
        if fp:
            query = f"file:{fp} {query}"

        payload = {
            "query": query,
            "first": params.get("max_results", 20),
        }
        try:
            data = await self._api_request("/api/graphql", {
                "query": """
                query Search($query: String!, $first: Int!) {
                    search(query: $query, first: $first) {
                        results {
                            results {
                                ... on FileMatch {
                                    file { path repository { name } }
                                    lineMatches { preview lineNumber }
                                }
                            }
                        }
                    }
                }
                """,
                "variables": payload,
            })
            return ToolResult(
                status=ResultStatus.SUCCESS,
                data=data,
                metadata={"operation": "search"},
            )
        except ToolError as exc:
            return ToolResult(status=ResultStatus.FAILURE, error=exc)

    async def _op_navigate(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        payload = {"query": params["prompt"]}
        try:
            data = await self._api_request("/api/graphql", {
                "query": """
                query Resolve($query: String!) {
                    repositoryRedirect(resolveRevision: $query) {
                        repository { name defaultBranch { name } }
                    }
                }
                """,
                "variables": payload,
            })
            return ToolResult(status=ResultStatus.SUCCESS, data=data)
        except ToolError as exc:
            return ToolResult(status=ResultStatus.FAILURE, error=exc)

    async def _op_cody_chat(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        payload = {
            "query": params["prompt"],
            "model": self._sg_config.cody_model,
        }
        ctx = params.get("context")
        if ctx:
            payload["context"] = ctx
        try:
            data = await self._api_request("/.api/cody/chat", payload)
            return ToolResult(status=ResultStatus.SUCCESS, data=data)
        except ToolError as exc:
            return ToolResult(status=ResultStatus.FAILURE, error=exc)

    async def _op_cody_generate(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        payload = {
            "query": f"Generate code: {params['prompt']}",
            "model": self._sg_config.cody_model,
        }
        try:
            data = await self._api_request("/.api/cody/chat", payload)
            return ToolResult(status=ResultStatus.SUCCESS, data=data)
        except ToolError as exc:
            return ToolResult(status=ResultStatus.FAILURE, error=exc)

    async def _op_cody_explain(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        payload = {
            "query": f"Explain this code: {params['prompt']}",
            "model": self._sg_config.cody_model,
        }
        try:
            data = await self._api_request("/.api/cody/chat", payload)
            return ToolResult(status=ResultStatus.SUCCESS, data=data)
        except ToolError as exc:
            return ToolResult(status=ResultStatus.FAILURE, error=exc)

    async def _op_symbols(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        payload = {
            "query": params["prompt"],
            "first": params.get("max_results", 20),
        }
        try:
            data = await self._api_request("/api/graphql", {
                "query": """
                query Symbols($query: String!, $first: Int!) {
                    symbol(query: $query, first: $first) {
                        results {
                            name kind repository { name }
                            file { path }
                        }
                    }
                }
                """,
                "variables": payload,
            })
            return ToolResult(status=ResultStatus.SUCCESS, data=data)
        except ToolError as exc:
            return ToolResult(status=ResultStatus.FAILURE, error=exc)

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["token_available"] = bool(getattr(self, "_token", ""))
        base["api_base"] = self._sg_config.api_base
        return base
