"""Multi-Agent Engineering System API client.

Provides both synchronous (``MultiAgentClient``) and asynchronous
(``AsyncMultiAgentClient``) clients with automatic retries, streaming
support, and comprehensive error handling.

Synchronous example::

    from multi_agent import MultiAgentClient, PromptCreate

    client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")
    prompt = client.prompts.create(PromptCreate(
        name="my-prompt",
        template="Hello {{name}}",
        variables=["name"],
    ))
    print(prompt.id)

Asynchronous example::

    import asyncio
    from multi_agent import AsyncMultiAgentClient, ExecuteRequest

    async def main():
        async with AsyncMultiAgentClient(
            base_url="http://localhost:8000",
            api_key="sk-...",
        ) as client:
            result = await client.agents.execute(ExecuteRequest(
                agent_id="agent-001",
                inputs={"query": "Hello"},
            ))
            print(result.output)

    asyncio.run(main())
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, AsyncIterator

import httpx
from pydantic import TypeAdapter

from multi_agent.models import (
    APIError,
    AuthenticationError,
    ConflictError,
    CreateEvalRequest,
    CreateGraphRequest,
    EvalResult,
    Graph,
    GraphExecutionResult,
    GraphStatus,
    ExecuteRequest,
    ExecuteResponse,
    InternalError,
    ListParams,
    NotFoundError,
    PaginatedResponse,
    PaginationMeta,
    Prompt,
    PromptCreate,
    PromptUpdate,
    RateLimitError,
    SDKError,
    StreamChunk,
    UpdateGraphRequest,
    ValidationError,
)

logger = logging.getLogger("multi_agent")

_DEFAULT_BASE_URL = "http://localhost:8000"
_DEFAULT_TIMEOUT = 30.0
_DEFAULT_MAX_RETRIES = 3
_DEFAULT_RETRY_BACKOFF = 0.5
_MAX_RETRY_BACKOFF = 30.0


def _build_error(status_code: int, body: Any) -> SDKError:
    """Map an HTTP status code to the appropriate SDK error class."""
    detail = ""
    if isinstance(body, dict):
        detail = body.get("detail", body.get("message", str(body)))
    elif isinstance(body, str):
        detail = body

    if status_code in (401, 403):
        return AuthenticationError(detail, status_code=status_code, body=body)
    if status_code == 404:
        return NotFoundError(detail, status_code=status_code, body=body)
    if status_code == 409:
        return ConflictError(detail, status_code=status_code, body=body)
    if status_code == 422:
        return ValidationError(detail, status_code=status_code, body=body)
    if status_code == 429:
        return RateLimitError(detail, status_code=status_code, body=body)
    if status_code >= 500:
        return InternalError(detail, status_code=status_code, body=body)
    return APIError(detail, status_code=status_code, body=body)


# ---------------------------------------------------------------------------
# Resource namespaces
# ---------------------------------------------------------------------------

class _PromptsNamespace:
    """CRUD operations for prompts.

    Accessed via ``client.prompts``.
    """

    def __init__(self, client: _BaseClient) -> None:
        self._client = client

    def list(self, params: ListParams | None = None) -> PaginatedResponse[Prompt]:
        """List prompts with optional filtering and pagination.

        Args:
            params: Filtering, sorting, and pagination parameters.

        Returns:
            Paginated list of prompts.

        Example::

            result = client.prompts.list(ListParams(search="code", tags=["review"]))
            for p in result.items:
                print(p.name, p.id)
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", "/api/prompts", params=query)
        return self._client._parse_paginated(data, Prompt)

    def get(self, prompt_id: str) -> Prompt:
        """Retrieve a prompt by ID.

        Args:
            prompt_id: Unique prompt identifier.

        Raises:
            NotFoundError: If the prompt does not exist.

        Example::

            prompt = client.prompts.get("prompt-abc123")
            print(prompt.template)
        """
        data = self._client._request("GET", f"/api/prompts/{prompt_id}")
        return Prompt.model_validate(data)

    def create(self, payload: PromptCreate) -> Prompt:
        """Create a new prompt.

        Args:
            payload: Prompt creation payload.

        Returns:
            The newly created prompt.

        Raises:
            ValidationError: If the payload is invalid.

        Example::

            prompt = client.prompts.create(PromptCreate(
                name="summarizer",
                template="Summarize: {{text}}",
                variables=["text"],
            ))
        """
        data = self._client._request("POST", "/api/prompts", json=payload.model_dump())
        return Prompt.model_validate(data)

    def update(self, prompt_id: str, payload: PromptUpdate) -> Prompt:
        """Update an existing prompt.

        Only provided fields are changed; omitted fields remain unchanged.

        Args:
            prompt_id: ID of the prompt to update.
            payload: Fields to update.

        Returns:
            The updated prompt.

        Raises:
            NotFoundError: If the prompt does not exist.
            ValidationError: If the payload is invalid.

        Example::

            updated = client.prompts.update("prompt-abc123", PromptUpdate(
                template="Revised: {{text}}",
            ))
        """
        data = self._client._request(
            "PATCH",
            f"/api/prompts/{prompt_id}",
            json=payload.model_dump(exclude_unset=True),
        )
        return Prompt.model_validate(data)

    def delete(self, prompt_id: str) -> None:
        """Delete a prompt.

        Args:
            prompt_id: ID of the prompt to delete.

        Raises:
            NotFoundError: If the prompt does not exist.

        Example::

            client.prompts.delete("prompt-abc123")
        """
        self._client._request("DELETE", f"/api/prompts/{prompt_id}")

    def versions(self, prompt_id: str) -> list[dict[str, Any]]:
        """List all versions of a prompt.

        Args:
            prompt_id: ID of the prompt.

        Returns:
            List of version records.

        Example::

            versions = client.prompts.versions("prompt-abc123")
            print(f"{len(versions)} versions available")
        """
        data = self._client._request("GET", f"/api/prompts/{prompt_id}/versions")
        return data if isinstance(data, list) else data.get("items", [])


class _AgentsNamespace:
    """Agent operations.

    Accessed via ``client.agents``.
    """

    def __init__(self, client: _BaseClient) -> None:
        self._client = client

    def list(self, params: ListParams | None = None) -> PaginatedResponse[dict[str, Any]]:
        """List registered agents.

        Args:
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of agent configurations.

        Example::

            agents = client.agents.list()
            for agent in agents.items:
                print(agent["name"], agent["model"])
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", "/api/agents", params=query)
        return self._client._parse_paginated(data, dict)  # type: ignore[type-arg]

    def get(self, agent_id: str) -> dict[str, Any]:
        """Retrieve an agent by ID.

        Args:
            agent_id: Unique agent identifier.

        Example::

            agent = client.agents.get("agent-001")
            print(agent["model"])
        """
        return self._client._request("GET", f"/api/agents/{agent_id}")

    def execute(self, request: ExecuteRequest) -> ExecuteResponse:
        """Execute an agent synchronously.

        Args:
            request: Execution request with agent ID and inputs.

        Returns:
            Execution response with output and metadata.

        Raises:
            APIError: If execution fails.

        Example::

            result = client.agents.execute(ExecuteRequest(
                agent_id="agent-001",
                inputs={"query": "What is 2+2?"},
            ))
            print(result.output)
        """
        data = self._client._request(
            "POST",
            "/api/agents/execute",
            json=request.model_dump(),
        )
        return ExecuteResponse.model_validate(data)

    def execute_stream(self, request: ExecuteRequest) -> AsyncIterator[StreamChunk]:
        """Execute an agent and stream the response chunks.

        Args:
            request: Execution request (stream flag is forced to True).

        Yields:
            StreamChunk instances as they arrive.

        Example::

            async for chunk in client.agents.execute_stream(ExecuteRequest(
                agent_id="agent-001",
                inputs={"query": "Tell me a story"},
            )):
                if chunk.delta:
                    print(chunk.delta, end="", flush=True)
        """
        # Stream is inherently async; delegates to the async client
        return _StreamingIterator(self._client, request)  # type: ignore[return-value]

    def stop(self, execution_id: str) -> None:
        """Cancel a running execution.

        Args:
            execution_id: ID of the execution to cancel.

        Example::

            client.agents.stop("exec-abc123")
        """
        self._client._request("POST", f"/api/agents/executions/{execution_id}/stop")

    def get_execution(self, execution_id: str) -> ExecuteResponse:
        """Retrieve the result of a previous execution.

        Args:
            execution_id: Unique execution identifier.

        Example::

            result = client.agents.get_execution("exec-abc123")
            print(result.output)
        """
        data = self._client._request("GET", f"/api/agents/executions/{execution_id}")
        return ExecuteResponse.model_validate(data)


class _GraphsNamespace:
    """Graph management operations.

    Accessed via ``client.graphs``.
    """

    def __init__(self, client: _BaseClient) -> None:
        self._client = client

    def list(self, params: ListParams | None = None) -> PaginatedResponse[Graph]:
        """List agent graphs.

        Args:
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of graphs.
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", "/api/graphs", params=query)
        return self._client._parse_paginated(data, Graph)

    def get(self, graph_id: str) -> Graph:
        """Retrieve a graph by ID.

        Args:
            graph_id: Unique graph identifier.

        Raises:
            NotFoundError: If the graph does not exist.
        """
        data = self._client._request("GET", f"/api/graphs/{graph_id}")
        return Graph.model_validate(data)

    def create(self, payload: CreateGraphRequest) -> Graph:
        """Create a new agent graph.

        Args:
            payload: Graph creation payload.

        Returns:
            The newly created graph.

        Example::

            graph = client.graphs.create(CreateGraphRequest(
                name="pipeline",
                nodes=[GraphNode(node_id="a", agent_id="agent-1")],
            ))
        """
        from multi_agent.models import GraphNode, GraphEdge

        data = self._client._request("POST", "/api/graphs", json=payload.model_dump())
        return Graph.model_validate(data)

    def update(self, graph_id: str, payload: UpdateGraphRequest) -> Graph:
        """Update an existing graph.

        Args:
            graph_id: ID of the graph to update.
            payload: Fields to update.

        Returns:
            The updated graph.
        """
        data = self._client._request(
            "PATCH",
            f"/api/graphs/{graph_id}",
            json=payload.model_dump(exclude_unset=True),
        )
        return Graph.model_validate(data)

    def delete(self, graph_id: str) -> None:
        """Delete a graph.

        Args:
            graph_id: ID of the graph to delete.
        """
        self._client._request("DELETE", f"/api/graphs/{graph_id}")

    def execute(self, graph_id: str, inputs: dict[str, Any] | None = None) -> GraphExecutionResult:
        """Execute a complete agent graph.

        Args:
            graph_id: ID of the graph to execute.
            inputs: Optional input variables for the graph's entry nodes.

        Returns:
            Execution results for all nodes in the graph.

        Example::

            result = client.graphs.execute("graph-abc", inputs={"query": "Hello"})
            for node_id, node_result in result.node_results.items():
                print(f"{node_id}: {node_result.output[:100]}")
        """
        data = self._client._request(
            "POST",
            f"/api/graphs/{graph_id}/execute",
            json={"inputs": inputs or {}},
        )
        return GraphExecutionResult.model_validate(data)


class _EvalsNamespace:
    """Evaluation operations.

    Accessed via ``client.evals``.
    """

    def __init__(self, client: _BaseClient) -> None:
        self._client = client

    def list(self, params: ListParams | None = None) -> PaginatedResponse[EvalResult]:
        """List evaluation runs.

        Args:
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of evaluation results.
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", "/api/evals", params=query)
        return self._client._parse_paginated(data, EvalResult)

    def get(self, eval_id: str) -> EvalResult:
        """Retrieve an evaluation by ID.

        Args:
            eval_id: Unique evaluation identifier.

        Raises:
            NotFoundError: If the evaluation does not exist.
        """
        data = self._client._request("GET", f"/api/evals/{eval_id}")
        return EvalResult.model_validate(data)

    def create(self, payload: CreateEvalRequest) -> EvalResult:
        """Create and start a new evaluation run.

        Args:
            payload: Evaluation creation payload.

        Returns:
            The evaluation result (may be in 'running' or 'queued' status).

        Example::

            result = client.evals.create(CreateEvalRequest(
                name="accuracy-test",
                agent_id="agent-001",
                test_cases=100,
            ))
        """
        data = self._client._request("POST", "/api/evals", json=payload.model_dump())
        return EvalResult.model_validate(data)

    def delete(self, eval_id: str) -> None:
        """Delete an evaluation.

        Args:
            eval_id: ID of the evaluation to delete.
        """
        self._client._request("DELETE", f"/api/evals/{eval_id}")


# ---------------------------------------------------------------------------
# Base client (shared logic)
# ---------------------------------------------------------------------------

class _BaseClient:
    """Shared client logic for sync and async variants."""

    def __init__(
        self,
        base_url: str = _DEFAULT_BASE_URL,
        api_key: str | None = None,
        timeout: float = _DEFAULT_TIMEOUT,
        max_retries: int = _DEFAULT_MAX_RETRIES,
        retry_backoff: float = _DEFAULT_RETRY_BACKOFF,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self.retry_backoff = retry_backoff
        self.extra_headers = headers or {}

        # Resource namespaces
        self.prompts = _PromptsNamespace(self)
        self.agents = _AgentsNamespace(self)
        self.graphs = _GraphsNamespace(self)
        self.evals = _EvalsNamespace(self)

    @property
    def _default_headers(self) -> dict[str, str]:
        h: dict[str, str] = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "multi-agent-sdk-python/0.1.0",
        }
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        h.update(self.extra_headers)
        return h

    @staticmethod
    def _params_to_dict(params: ListParams | None) -> dict[str, Any]:
        if params is None:
            return {}
        d = params.model_dump(exclude_none=True, exclude_defaults=True)
        # Convert list values to comma-separated strings for query params
        for k, v in d.items():
            if isinstance(v, list):
                d[k] = ",".join(str(i) for i in v)
        return d

    @staticmethod
    def _parse_paginated(
        data: Any,
        item_type: type,  # type: ignore[type-arg]
    ) -> PaginatedResponse:
        """Parse a paginated response from raw API data."""
        items_raw = data.get("items", data) if isinstance(data, dict) else data
        items = [item_type.model_validate(item) for item in items_raw]  # type: ignore[union-attr]
        meta_raw = data.get("meta", {}) if isinstance(data, dict) else {}
        meta = PaginationMeta(
            total=meta_raw.get("total", len(items)),
            page=meta_raw.get("page", 1),
            page_size=meta_raw.get("page_size", len(items)),
            total_pages=meta_raw.get("total_pages", 1),
        )
        return PaginatedResponse(items=items, meta=meta)

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Make an HTTP request with retry logic. Must be overridden."""
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Synchronous client
# ---------------------------------------------------------------------------

class MultiAgentClient(_BaseClient):
    """Synchronous client for the Multi-Agent Engineering System API.

    Args:
        base_url: Base URL of the API server.
        api_key: API key for authentication.
        timeout: Request timeout in seconds.
        max_retries: Maximum number of retries for transient errors.
        retry_backoff: Initial backoff delay in seconds (doubles each retry).
        headers: Additional headers to include in every request.

    Example::

        client = MultiAgentClient(
            base_url="http://localhost:8000",
            api_key="sk-my-key",
        )

        # List prompts
        prompts = client.prompts.list()
        for p in prompts.items:
            print(p.name)

        # Execute an agent
        result = client.agents.execute(ExecuteRequest(
            agent_id="agent-001",
            inputs={"query": "Hello, world!"},
        ))
        print(result.output)
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._http = httpx.Client(
            base_url=self.base_url,
            timeout=self.timeout,
            headers=self._default_headers,
        )

    def __enter__(self) -> MultiAgentClient:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying HTTP client and release resources."""
        self._http.close()

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Execute an HTTP request with exponential backoff retries.

        Retries on 429 (rate limit) and 5xx (server errors) with exponential
        backoff. Does not retry on 4xx errors other than 429.
        """
        last_error: SDKError | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self._http.request(method, path, **kwargs)
                return self._handle_response(response)
            except RateLimitError as exc:
                last_error = exc
                retry_after = exc.retry_after or (
                    self.retry_backoff * (2 ** attempt)
                )
                wait = min(retry_after, _MAX_RETRY_BACKOFF)
                logger.warning(
                    "Rate limited, retrying in %.1fs (attempt %d/%d)",
                    wait, attempt + 1, self.max_retries,
                )
                time.sleep(wait)
            except InternalError as exc:
                last_error = exc
                wait = min(self.retry_backoff * (2 ** attempt), _MAX_RETRY_BACKOFF)
                logger.warning(
                    "Server error %d, retrying in %.1fs (attempt %d/%d)",
                    exc.status_code or 500, wait, attempt + 1, self.max_retries,
                )
                time.sleep(wait)
            except APIError:
                raise
            except httpx.RequestError as exc:
                last_error = SDKError(
                    f"Request failed: {exc}",
                    status_code=None,
                )
                if attempt < self.max_retries:
                    wait = min(self.retry_backoff * (2 ** attempt), _MAX_RETRY_BACKOFF)
                    logger.warning(
                        "Request error, retrying in %.1fs (attempt %d/%d): %s",
                        wait, attempt + 1, self.max_retries, exc,
                    )
                    time.sleep(wait)
        raise last_error or SDKError("Request failed after all retries")

    def _handle_response(self, response: httpx.Response) -> Any:
        """Parse an HTTP response, raising SDK errors on failure."""
        if response.status_code >= 200 and response.status_code < 300:
            if response.status_code == 204:
                return None
            return response.json()

        try:
            body = response.json()
        except Exception:
            body = response.text

        raise _build_error(response.status_code, body)


class _StreamingIterator:
    """Synchronous wrapper around async streaming."""

    def __init__(self, client: MultiAgentClient, request: ExecuteRequest) -> None:
        self._client = client
        self._request = request

    def __iter__(self) -> Any:
        """Stream chunks from a synchronous request using httpx stream."""
        payload = self._request.model_dump()
        payload["stream"] = True
        url = f"{self._client.base_url}/api/agents/execute"
        with self._client._http.stream("POST", url, json=payload) as response:
            if response.status_code >= 400:
                try:
                    body = response.read()
                    err_body = body.json() if body else None
                except Exception:
                    err_body = None
                raise _build_error(response.status_code, err_body)
            for line in response.iter_lines():
                if not line:
                    continue
                try:
                    chunk = StreamChunk.model_validate_json(line)
                except Exception:
                    continue
                yield chunk
                if chunk.finished:
                    break


# ---------------------------------------------------------------------------
# Async client
# ---------------------------------------------------------------------------

class AsyncMultiAgentClient(_BaseClient):
    """Asynchronous client for the Multi-Agent Engineering System API.

    Use this client in async contexts (``asyncio``, FastAPI, etc.).

    Args:
        base_url: Base URL of the API server.
        api_key: API key for authentication.
        timeout: Request timeout in seconds.
        max_retries: Maximum number of retries for transient errors.
        retry_backoff: Initial backoff delay in seconds.
        headers: Additional headers to include in every request.

    Example::

        async with AsyncMultiAgentClient(
            base_url="http://localhost:8000",
            api_key="sk-my-key",
        ) as client:
            result = await client.agents.execute(ExecuteRequest(
                agent_id="agent-001",
                inputs={"query": "Hello"},
            ))
            print(result.output)
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._http = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.timeout,
            headers=self._default_headers,
        )

    async def __aenter__(self) -> AsyncMultiAgentClient:
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.close()

    async def close(self) -> None:
        """Close the underlying async HTTP client."""
        await self._http.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Execute an async HTTP request with exponential backoff retries."""
        last_error: SDKError | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = await self._http.request(method, path, **kwargs)
                return self._handle_response(response)
            except RateLimitError as exc:
                last_error = exc
                retry_after = exc.retry_after or (
                    self.retry_backoff * (2 ** attempt)
                )
                wait = min(retry_after, _MAX_RETRY_BACKOFF)
                logger.warning(
                    "Rate limited, retrying in %.1fs (attempt %d/%d)",
                    wait, attempt + 1, self.max_retries,
                )
                await asyncio.sleep(wait)
            except InternalError as exc:
                last_error = exc
                wait = min(self.retry_backoff * (2 ** attempt), _MAX_RETRY_BACKOFF)
                logger.warning(
                    "Server error, retrying in %.1fs (attempt %d/%d)",
                    wait, attempt + 1, self.max_retries,
                )
                await asyncio.sleep(wait)
            except APIError:
                raise
            except httpx.RequestError as exc:
                last_error = SDKError(f"Request failed: {exc}", status_code=None)
                if attempt < self.max_retries:
                    wait = min(self.retry_backoff * (2 ** attempt), _MAX_RETRY_BACKOFF)
                    logger.warning(
                        "Request error, retrying in %.1fs (attempt %d/%d)",
                        wait, attempt + 1, self.max_retries,
                    )
                    await asyncio.sleep(wait)
        raise last_error or SDKError("Request failed after all retries")

    def _handle_response(self, response: httpx.Response) -> Any:
        """Parse an HTTP response, raising SDK errors on failure."""
        if 200 <= response.status_code < 300:
            if response.status_code == 204:
                return None
            return response.json()
        try:
            body = response.json()
        except Exception:
            body = response.text
        raise _build_error(response.status_code, body)

    async def execute_stream(self, request: ExecuteRequest) -> AsyncIterator[StreamChunk]:
        """Execute an agent and stream response chunks asynchronously.

        Args:
            request: Execution request (stream flag is forced to True).

        Yields:
            StreamChunk instances as they arrive.

        Example::

            async for chunk in client.execute_stream(ExecuteRequest(
                agent_id="agent-001",
                inputs={"query": "Tell me a story"},
            )):
                if chunk.delta:
                    print(chunk.delta, end="", flush=True)
        """
        payload = request.model_dump()
        payload["stream"] = True
        url = "/api/agents/execute"
        async with self._http.stream("POST", url, json=payload) as response:
            if response.status_code >= 400:
                try:
                    body = await response.aread()
                    err_body = body.json() if body else None
                except Exception:
                    err_body = None
                raise _build_error(response.status_code, err_body)
            async for line in response.aiter_lines():
                if not line:
                    continue
                try:
                    chunk = StreamChunk.model_validate_json(line)
                except Exception:
                    continue
                yield chunk
                if chunk.finished:
                    break
