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
# Memory namespace
# ---------------------------------------------------------------------------


class _MemoryNamespace:
    """Memory operations.

    Accessed via ``client.memory``.
    """

    def __init__(self, client: _BaseClient) -> None:
        self._client = client

    def list_namespaces(self, params: ListParams | None = None) -> list:
        """List available memory namespaces.

        Args:
            params: Filtering and pagination parameters.

        Returns:
            List of namespace metadata dicts.

        Example::

            namespaces = client.memory.list_namespaces()
        """
        query = self._client._params_to_dict(params)
        return self._client._request("GET", "/api/memory/namespaces", params=query)

    def get(self, namespace: str, key: str) -> dict:
        """Retrieve a memory item by namespace and key.

        Args:
            namespace: Memory namespace.
            key: Item key.

        Returns:
            Memory item data.

        Raises:
            NotFoundError: If the item does not exist.

        Example::

            item = client.memory.get("project", "architecture-decisions")
        """
        return self._client._request("GET", f"/api/memory/{namespace}/{key}")

    def store(
        self,
        namespace: str,
        key: str,
        value: dict | str,
        tags: list[str] | None = None,
        ttl: int | None = None,
    ) -> dict:
        """Store a memory item.

        Args:
            namespace: Memory namespace.
            key: Item key.
            value: Value to store.
            tags: Optional tags for categorization.
            ttl: Time-to-live in seconds (None = no expiry).

        Returns:
            Stored item metadata.

        Example::

            client.memory.store(
                "project",
                "api-design",
                {"version": 2, "style": "REST"},
                tags=["architecture"],
                ttl=86400,
            )
        """
        payload: dict[str, Any] = {"namespace": namespace, "key": key, "value": value}
        if tags is not None:
            payload["tags"] = tags
        if ttl is not None:
            payload["ttl"] = ttl
        return self._client._request("POST", "/api/memory", json=payload)

    def search(
        self,
        query: str,
        namespace: str | None = None,
        top_k: int = 10,
        threshold: float = 0.7,
    ) -> list:
        """Semantic search across memory items.

        Args:
            query: Search query.
            namespace: Optional namespace filter.
            top_k: Maximum results to return.
            threshold: Minimum similarity score (0-1).

        Returns:
            List of matching items with scores.

        Example::

            results = client.memory.search("database schema", top_k=5)
        """
        payload: dict[str, Any] = {
            "query": query,
            "top_k": top_k,
            "threshold": threshold,
        }
        if namespace is not None:
            payload["namespace"] = namespace
        return self._client._request("POST", "/api/memory/search", json=payload)

    def delete(self, namespace: str, key: str) -> None:
        """Delete a memory item.

        Args:
            namespace: Memory namespace.
            key: Item key.
        """
        self._client._request("DELETE", f"/api/memory/{namespace}/{key}")

    def list(self, namespace: str, params: ListParams | None = None) -> PaginatedResponse:
        """List items in a memory namespace.

        Args:
            namespace: Memory namespace to list.
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of memory items.

        Example::

            items = client.memory.list("project", ListParams(page_size=50))
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", f"/api/memory/{namespace}", params=query)
        return PaginatedResponse(
            items=data.get("items", []),
            meta=PaginationMeta(**data.get("meta", {})),
        )


# ---------------------------------------------------------------------------
# Storage namespace
# ---------------------------------------------------------------------------


class _StorageNamespace:
    """File storage operations.

    Accessed via ``client.storage``.
    """

    def __init__(self, client: _BaseClient) -> None:
        self._client = client

    def upload(
        self,
        bucket: str,
        key: str,
        content: bytes | str,
        content_type: str = "application/octet-stream",
    ) -> dict:
        """Upload a file to storage.

        Args:
            bucket: Storage bucket name.
            key: File key/path within the bucket.
            content: File content (bytes or string).
            content_type: MIME type of the content.

        Returns:
            Upload metadata including size and checksum.

        Example::

            client.storage.upload("assets", "logo.png", image_bytes, "image/png")
        """
        payload: dict[str, Any] = {
            "bucket": bucket,
            "key": key,
            "content": content,
            "content_type": content_type,
        }
        return self._client._request("POST", "/api/storage/upload", json=payload)

    def download(self, bucket: str, key: str) -> bytes:
        """Download a file from storage.

        Args:
            bucket: Storage bucket name.
            key: File key/path within the bucket.

        Returns:
            File content as bytes.

        Raises:
            NotFoundError: If the file does not exist.

        Example::

            data = client.storage.download("assets", "logo.png")
        """
        return self._client._request("GET", f"/api/storage/{bucket}/{key}")

    def delete(self, bucket: str, key: str) -> None:
        """Delete a file from storage.

        Args:
            bucket: Storage bucket name.
            key: File key/path within the bucket.
        """
        self._client._request("DELETE", f"/api/storage/{bucket}/{key}")

    def list(
        self, bucket: str, prefix: str | None = None, params: ListParams | None = None
    ) -> PaginatedResponse:
        """List files in a storage bucket.

        Args:
            bucket: Storage bucket name.
            prefix: Optional key prefix filter.
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of file metadata.

        Example::

            files = client.storage.list("assets", prefix="images/")
        """
        query = self._client._params_to_dict(params)
        if prefix is not None:
            query["prefix"] = prefix
        data = self._client._request("GET", f"/api/storage/{bucket}", params=query)
        return PaginatedResponse(
            items=data.get("items", []),
            meta=PaginationMeta(**data.get("meta", {})),
        )

    def get_info(self, bucket: str, key: str) -> dict:
        """Get metadata for a stored file without downloading it.

        Args:
            bucket: Storage bucket name.
            key: File key/path within the bucket.

        Returns:
            File metadata including size, content type, and timestamps.

        Example::

            info = client.storage.get_info("assets", "logo.png")
            print(info["size"])
        """
        return self._client._request("HEAD", f"/api/storage/{bucket}/{key}/info")


# ---------------------------------------------------------------------------
# Token Optimization namespace
# ---------------------------------------------------------------------------


class _TokenOptimizationNamespace:
    """Token optimization and budget management.

    Accessed via ``client.token_optimization``.
    """

    def __init__(self, client: _BaseClient) -> None:
        self._client = client

    def optimize(
        self,
        text: str,
        target_tokens: int | None = None,
        strategy: str = "auto",
    ) -> dict:
        """Optimize text to reduce token usage.

        Args:
            text: Input text to optimize.
            target_tokens: Target token count (None = server default).
            strategy: Optimization strategy ('auto', 'aggressive', 'conservative').

        Returns:
            Optimized text with token count metrics.

        Example::

            result = client.token_optimization.optimize(
                "Long text here...",
                target_tokens=500,
                strategy="auto",
            )
        """
        payload: dict[str, Any] = {"text": text, "strategy": strategy}
        if target_tokens is not None:
            payload["target_tokens"] = target_tokens
        return self._client._request("POST", "/api/token-optimization/optimize", json=payload)

    def get_budget(self, budget_id: str) -> dict:
        """Get token budget details.

        Args:
            budget_id: Budget identifier.

        Returns:
            Budget configuration and current usage.

        Raises:
            NotFoundError: If the budget does not exist.

        Example::

            budget = client.token_optimization.get_budget("monthly-2024")
        """
        return self._client._request("GET", f"/api/token-optimization/budgets/{budget_id}")

    def list_usage(self, params: ListParams | None = None) -> PaginatedResponse:
        """List token usage records.

        Args:
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of usage records.

        Example::

            usage = client.token_optimization.list_usage(ListParams(page_size=50))
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", "/api/token-optimization/usage", params=query)
        return PaginatedResponse(
            items=data.get("items", []),
            meta=PaginationMeta(**data.get("meta", {})),
        )

    def get_usage(self, record_id: str) -> dict:
        """Get a specific usage record.

        Args:
            record_id: Usage record identifier.

        Returns:
            Usage record details.

        Raises:
            NotFoundError: If the record does not exist.

        Example::

            record = client.token_optimization.get_usage("usage-abc123")
        """
        return self._client._request("GET", f"/api/token-optimization/usage/{record_id}")


# ---------------------------------------------------------------------------
# Hooks namespace
# ---------------------------------------------------------------------------


class _HooksNamespace:
    """Webhook and event hook operations.

    Accessed via ``client.hooks``.
    """

    def __init__(self, client: _BaseClient) -> None:
        self._client = client

    def list(self, params: ListParams | None = None) -> PaginatedResponse:
        """List configured hooks.

        Args:
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of hooks.

        Example::

            hooks = client.hooks.list()
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", "/api/hooks", params=query)
        return PaginatedResponse(
            items=data.get("items", []),
            meta=PaginationMeta(**data.get("meta", {})),
        )

    def get(self, hook_id: str) -> dict:
        """Retrieve a hook by ID.

        Args:
            hook_id: Hook identifier.

        Returns:
            Hook configuration and status.

        Raises:
            NotFoundError: If the hook does not exist.

        Example::

            hook = client.hooks.get("hook-001")
        """
        return self._client._request("GET", f"/api/hooks/{hook_id}")

    def create(self, payload: dict) -> dict:
        """Create a new hook.

        Args:
            payload: Hook configuration (url, events, secret, etc.).

        Returns:
            Created hook data.

        Example::

            hook = client.hooks.create({
                "url": "https://example.com/webhook",
                "events": ["execution.completed"],
                "secret": "whsec_...",
            })
        """
        return self._client._request("POST", "/api/hooks", json=payload)

    def update(self, hook_id: str, payload: dict) -> dict:
        """Update an existing hook.

        Args:
            hook_id: Hook identifier.
            payload: Fields to update.

        Returns:
            Updated hook data.

        Raises:
            NotFoundError: If the hook does not exist.

        Example::

            client.hooks.update("hook-001", {"active": False})
        """
        return self._client._request("PATCH", f"/api/hooks/{hook_id}", json=payload)

    def delete(self, hook_id: str) -> None:
        """Delete a hook.

        Args:
            hook_id: Hook identifier.
        """
        self._client._request("DELETE", f"/api/hooks/{hook_id}")

    def test(self, hook_id: str) -> dict:
        """Send a test event to a hook.

        Args:
            hook_id: Hook identifier.

        Returns:
            Test delivery result including response status.

        Example::

            result = client.hooks.test("hook-001")
            print(result["status_code"])
        """
        return self._client._request("POST", f"/api/hooks/{hook_id}/test")

    def list_triggers(
        self, hook_id: str, params: ListParams | None = None
    ) -> PaginatedResponse:
        """List trigger events for a hook.

        Args:
            hook_id: Hook identifier.
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of trigger events.

        Example::

            triggers = client.hooks.list_triggers("hook-001")
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", f"/api/hooks/{hook_id}/triggers", params=query)
        return PaginatedResponse(
            items=data.get("items", []),
            meta=PaginationMeta(**data.get("meta", {})),
        )


# ---------------------------------------------------------------------------
# Self-Evolution namespace
# ---------------------------------------------------------------------------


class _SelfEvolutionNamespace:
    """Self-evolution and improvement tracking.

    Accessed via ``client.self_evolution``.
    """

    def __init__(self, client: _BaseClient) -> None:
        self._client = client

    def list(self, params: ListParams | None = None) -> PaginatedResponse:
        """List evolution entries.

        Args:
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of evolution entries.

        Example::

            entries = client.self_evolution.list()
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", "/api/self-evolution", params=query)
        return PaginatedResponse(
            items=data.get("items", []),
            meta=PaginationMeta(**data.get("meta", {})),
        )

    def get(self, entry_id: str) -> dict:
        """Retrieve an evolution entry by ID.

        Args:
            entry_id: Entry identifier.

        Returns:
            Evolution entry details.

        Raises:
            NotFoundError: If the entry does not exist.

        Example::

            entry = client.self_evolution.get("evo-001")
        """
        return self._client._request("GET", f"/api/self-evolution/{entry_id}")

    def suggest(
        self,
        strategy: str,
        target_id: str | None = None,
        parameters: dict | None = None,
    ) -> dict:
        """Generate an evolution suggestion.

        Args:
            strategy: Evolution strategy to apply.
            target_id: Optional target (agent, prompt, etc.) to evolve.
            parameters: Strategy-specific parameters.

        Returns:
            Suggested evolution with rationale.

        Example::

            suggestion = client.self_evolution.suggest(
                strategy="prompt-optimization",
                target_id="prompt-001",
            )
        """
        payload: dict[str, Any] = {"strategy": strategy}
        if target_id is not None:
            payload["target_id"] = target_id
        if parameters is not None:
            payload["parameters"] = parameters
        return self._client._request("POST", "/api/self-evolution/suggest", json=payload)

    def apply(self, entry_id: str) -> dict:
        """Apply an evolution entry.

        Args:
            entry_id: Entry identifier to apply.

        Returns:
            Result of applying the evolution.

        Raises:
            NotFoundError: If the entry does not exist.

        Example::

            result = client.self_evolution.apply("evo-001")
        """
        return self._client._request("POST", f"/api/self-evolution/{entry_id}/apply")

    def revert(self, entry_id: str) -> dict:
        """Revert an applied evolution entry.

        Args:
            entry_id: Entry identifier to revert.

        Returns:
            Result of reverting the evolution.

        Raises:
            NotFoundError: If the entry does not exist.

        Example::

            client.self_evolution.revert("evo-001")
        """
        return self._client._request("POST", f"/api/self-evolution/{entry_id}/revert")


# ---------------------------------------------------------------------------
# Rules namespace
# ---------------------------------------------------------------------------


class _RulesNamespace:
    """Rule management and evaluation.

    Accessed via ``client.rules``.
    """

    def __init__(self, client: _BaseClient) -> None:
        self._client = client

    def list(self, params: ListParams | None = None) -> PaginatedResponse:
        """List configured rules.

        Args:
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of rules.

        Example::

            rules = client.rules.list()
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", "/api/rules", params=query)
        return PaginatedResponse(
            items=data.get("items", []),
            meta=PaginationMeta(**data.get("meta", {})),
        )

    def get(self, rule_id: str) -> dict:
        """Retrieve a rule by ID.

        Args:
            rule_id: Rule identifier.

        Returns:
            Rule configuration.

        Raises:
            NotFoundError: If the rule does not exist.

        Example::

            rule = client.rules.get("rule-001")
        """
        return self._client._request("GET", f"/api/rules/{rule_id}")

    def create(self, payload: dict) -> dict:
        """Create a new rule.

        Args:
            payload: Rule configuration.

        Returns:
            Created rule data.

        Example::

            rule = client.rules.create({
                "name": "max-tokens",
                "condition": "input_tokens > 4000",
                "action": "reject",
            })
        """
        return self._client._request("POST", "/api/rules", json=payload)

    def update(self, rule_id: str, payload: dict) -> dict:
        """Update an existing rule.

        Args:
            rule_id: Rule identifier.
            payload: Fields to update.

        Returns:
            Updated rule data.

        Raises:
            NotFoundError: If the rule does not exist.

        Example::

            client.rules.update("rule-001", {"active": False})
        """
        return self._client._request("PATCH", f"/api/rules/{rule_id}", json=payload)

    def delete(self, rule_id: str) -> None:
        """Delete a rule.

        Args:
            rule_id: Rule identifier.
        """
        self._client._request("DELETE", f"/api/rules/{rule_id}")

    def evaluate(self, rule_id: str, input_data: dict) -> dict:
        """Evaluate a rule against input data.

        Args:
            rule_id: Rule identifier.
            input_data: Data to evaluate the rule against.

        Returns:
            Evaluation result including match status and details.

        Example::

            result = client.rules.evaluate("rule-001", {"text": "Hello world"})
        """
        return self._client._request(
            "POST", f"/api/rules/{rule_id}/evaluate", json=input_data
        )

    def audit(self, rule_id: str, params: ListParams | None = None) -> PaginatedResponse:
        """Get audit log for a rule.

        Args:
            rule_id: Rule identifier.
            params: Filtering and pagination parameters.

        Returns:
            Paginated audit log entries.

        Example::

            log = client.rules.audit("rule-001")
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", f"/api/rules/{rule_id}/audit", params=query)
        return PaginatedResponse(
            items=data.get("items", []),
            meta=PaginationMeta(**data.get("meta", {})),
        )


# ---------------------------------------------------------------------------
# Knowledge namespace
# ---------------------------------------------------------------------------


class _KnowledgeNamespace:
    """Knowledge base operations.

    Accessed via ``client.knowledge``.
    """

    def __init__(self, client: _BaseClient) -> None:
        self._client = client

    def list(self, params: ListParams | None = None) -> PaginatedResponse:
        """List knowledge base items.

        Args:
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of knowledge items.

        Example::

            items = client.knowledge.list()
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", "/api/knowledge", params=query)
        return PaginatedResponse(
            items=data.get("items", []),
            meta=PaginationMeta(**data.get("meta", {})),
        )

    def get(self, item_id: str) -> dict:
        """Retrieve a knowledge item by ID.

        Args:
            item_id: Item identifier.

        Returns:
            Knowledge item data.

        Raises:
            NotFoundError: If the item does not exist.

        Example::

            item = client.knowledge.get("kb-001")
        """
        return self._client._request("GET", f"/api/knowledge/{item_id}")

    def query(
        self,
        query_text: str,
        categories: list[str] | None = None,
        top_k: int = 10,
    ) -> list:
        """Query the knowledge base with semantic search.

        Args:
            query_text: Search query.
            categories: Optional category filter.
            top_k: Maximum results to return.

        Returns:
            List of matching knowledge items with relevance scores.

        Example::

            results = client.knowledge.query(
                "How do I configure authentication?",
                categories=["docs", "tutorials"],
            )
        """
        payload: dict[str, Any] = {"query": query_text, "top_k": top_k}
        if categories is not None:
            payload["categories"] = categories
        return self._client._request("POST", "/api/knowledge/query", json=payload)

    def index(self, items: list[dict]) -> dict:
        """Index items into the knowledge base.

        Args:
            items: List of items to index (each with content, metadata, etc.).

        Returns:
            Indexing result with count of items processed.

        Example::

            client.knowledge.index([
                {"content": "Article text...", "metadata": {"source": "docs"}},
            ])
        """
        return self._client._request("POST", "/api/knowledge/index", json={"items": items})

    def delete(self, item_id: str) -> None:
        """Delete a knowledge item.

        Args:
            item_id: Item identifier.
        """
        self._client._request("DELETE", f"/api/knowledge/{item_id}")

    def get_graph(self, graph_id: str) -> dict:
        """Retrieve a knowledge graph.

        Args:
            graph_id: Graph identifier.

        Returns:
            Knowledge graph with nodes and edges.

        Raises:
            NotFoundError: If the graph does not exist.

        Example::

            graph = client.knowledge.get_graph("graph-001")
        """
        return self._client._request("GET", f"/api/knowledge/graphs/{graph_id}")

    def create_graph(
        self, name: str, nodes: list[dict], edges: list[dict]
    ) -> dict:
        """Create a knowledge graph.

        Args:
            name: Graph name.
            nodes: List of node definitions.
            edges: List of edge definitions.

        Returns:
            Created graph data.

        Example::

            graph = client.knowledge.create_graph(
                name="api-concepts",
                nodes=[{"id": "n1", "label": "Authentication"}],
                edges=[{"source": "n1", "target": "n2"}],
            )
        """
        payload: dict[str, Any] = {
            "name": name,
            "nodes": nodes,
            "edges": edges,
        }
        return self._client._request("POST", "/api/knowledge/graphs", json=payload)


# ---------------------------------------------------------------------------
# Tasks namespace
# ---------------------------------------------------------------------------


class _TasksNamespace:
    """Task management and scheduling.

    Accessed via ``client.tasks``.
    """

    def __init__(self, client: _BaseClient) -> None:
        self._client = client

    def list(self, params: ListParams | None = None) -> PaginatedResponse:
        """List tasks.

        Args:
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of tasks.

        Example::

            tasks = client.tasks.list()
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", "/api/tasks", params=query)
        return PaginatedResponse(
            items=data.get("items", []),
            meta=PaginationMeta(**data.get("meta", {})),
        )

    def get(self, task_id: str) -> dict:
        """Retrieve a task by ID.

        Args:
            task_id: Task identifier.

        Returns:
            Task details including status and results.

        Raises:
            NotFoundError: If the task does not exist.

        Example::

            task = client.tasks.get("task-001")
        """
        return self._client._request("GET", f"/api/tasks/{task_id}")

    def create(self, payload: dict) -> dict:
        """Create and start a new task.

        Args:
            payload: Task configuration (type, inputs, agent_id, etc.).

        Returns:
            Created task data.

        Example::

            task = client.tasks.create({
                "type": "generation",
                "agent_id": "agent-001",
                "inputs": {"prompt": "Hello"},
            })
        """
        return self._client._request("POST", "/api/tasks", json=payload)

    def update(self, task_id: str, payload: dict) -> dict:
        """Update an existing task.

        Args:
            task_id: Task identifier.
            payload: Fields to update.

        Returns:
            Updated task data.

        Raises:
            NotFoundError: If the task does not exist.

        Example::

            client.tasks.update("task-001", {"priority": "high"})
        """
        return self._client._request("PATCH", f"/api/tasks/{task_id}", json=payload)

    def delete(self, task_id: str) -> None:
        """Delete a task.

        Args:
            task_id: Task identifier.
        """
        self._client._request("DELETE", f"/api/tasks/{task_id}")

    def cancel(self, task_id: str) -> None:
        """Cancel a running task.

        Args:
            task_id: Task identifier.

        Example::

            client.tasks.cancel("task-001")
        """
        self._client._request("POST", f"/api/tasks/{task_id}/cancel")

    def get_result(self, task_id: str) -> dict:
        """Get the result of a completed task.

        Args:
            task_id: Task identifier.

        Returns:
            Task result data.

        Raises:
            NotFoundError: If the task does not exist.
            ConflictError: If the task is not yet complete.

        Example::

            result = client.tasks.get_result("task-001")
            print(result["output"])
        """
        return self._client._request("GET", f"/api/tasks/{task_id}/result")

    def schedule(self, schedule_config: dict) -> dict:
        """Schedule a recurring task.

        Args:
            schedule_config: Schedule configuration (cron, interval, task config).

        Returns:
            Scheduled task data with next run time.

        Example::

            scheduled = client.tasks.schedule({
                "cron": "0 9 * * *",
                "task": {"type": "report", "agent_id": "agent-002"},
            })
        """
        return self._client._request("POST", "/api/tasks/schedule", json=schedule_config)


# ---------------------------------------------------------------------------
# Skills namespace
# ---------------------------------------------------------------------------


class _SkillsNamespace:
    """Skill management and execution.

    Accessed via ``client.skills``.
    """

    def __init__(self, client: _BaseClient) -> None:
        self._client = client

    def list(self, params: ListParams | None = None) -> PaginatedResponse:
        """List available skills.

        Args:
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of skills.

        Example::

            skills = client.skills.list()
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", "/api/skills", params=query)
        return PaginatedResponse(
            items=data.get("items", []),
            meta=PaginationMeta(**data.get("meta", {})),
        )

    def get(self, skill_id: str) -> dict:
        """Retrieve a skill by ID.

        Args:
            skill_id: Skill identifier.

        Returns:
            Skill definition and metadata.

        Raises:
            NotFoundError: If the skill does not exist.

        Example::

            skill = client.skills.get("skill-001")
        """
        return self._client._request("GET", f"/api/skills/{skill_id}")

    def create(self, payload: dict) -> dict:
        """Create a new skill.

        Args:
            payload: Skill definition (name, description, instructions, etc.).

        Returns:
            Created skill data.

        Example::

            skill = client.skills.create({
                "name": "code-review",
                "description": "Review code for best practices",
                "instructions": "Analyze the provided code...",
            })
        """
        return self._client._request("POST", "/api/skills", json=payload)

    def update(self, skill_id: str, payload: dict) -> dict:
        """Update an existing skill.

        Args:
            skill_id: Skill identifier.
            payload: Fields to update.

        Returns:
            Updated skill data.

        Raises:
            NotFoundError: If the skill does not exist.

        Example::

            client.skills.update("skill-001", {"instructions": "New instructions..."})
        """
        return self._client._request("PATCH", f"/api/skills/{skill_id}", json=payload)

    def delete(self, skill_id: str) -> None:
        """Delete a skill.

        Args:
            skill_id: Skill identifier.
        """
        self._client._request("DELETE", f"/api/skills/{skill_id}")

    def match(self, inputs: dict, top_k: int = 5) -> list:
        """Match inputs against available skills.

        Args:
            inputs: Input context for matching.
            top_k: Maximum number of skills to return.

        Returns:
            List of matched skills with relevance scores.

        Example::

            matches = client.skills.match({"task": "code review", "language": "python"})
        """
        payload: dict[str, Any] = {"inputs": inputs, "top_k": top_k}
        return self._client._request("POST", "/api/skills/match", json=payload)

    def execute(self, skill_id: str, inputs: dict) -> dict:
        """Execute a skill with given inputs.

        Args:
            skill_id: Skill identifier.
            inputs: Input data for the skill.

        Returns:
            Skill execution result.

        Example::

            result = client.skills.execute("skill-001", {"code": "print('hello')"})
        """
        return self._client._request(
            "POST", f"/api/skills/{skill_id}/execute", json=inputs
        )

    def compose(self, skill_ids: list[str], inputs: dict) -> dict:
        """Compose multiple skills into a pipeline.

        Args:
            skill_ids: List of skill IDs to compose in order.
            inputs: Input data for the pipeline.

        Returns:
            Composed execution result.

        Example::

            result = client.skills.compose(
                ["skill-001", "skill-002"],
                {"data": "input text"},
            )
        """
        payload: dict[str, Any] = {"skill_ids": skill_ids, "inputs": inputs}
        return self._client._request("POST", "/api/skills/compose", json=payload)


# ---------------------------------------------------------------------------
# Models namespace (LLM models)
# ---------------------------------------------------------------------------


class _ModelsNamespace:
    """LLM model management and benchmarking.

    Accessed via ``client.models``.
    """

    def __init__(self, client: _BaseClient) -> None:
        self._client = client

    def list(self, params: ListParams | None = None) -> PaginatedResponse:
        """List available LLM models.

        Args:
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of models.

        Example::

            models = client.models.list()
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", "/api/models", params=query)
        return PaginatedResponse(
            items=data.get("items", []),
            meta=PaginationMeta(**data.get("meta", {})),
        )

    def get(self, model_id: str) -> dict:
        """Retrieve model details.

        Args:
            model_id: Model identifier.

        Returns:
            Model configuration and capabilities.

        Raises:
            NotFoundError: If the model does not exist.

        Example::

            model = client.models.get("gpt-4o")
        """
        return self._client._request("GET", f"/api/models/{model_id}")

    def configure(self, model_id: str, config: dict) -> dict:
        """Configure model parameters.

        Args:
            model_id: Model identifier.
            config: Configuration settings (temperature, max_tokens, etc.).

        Returns:
            Updated model configuration.

        Example::

            client.models.configure("gpt-4o", {
                "temperature": 0.7,
                "max_tokens": 4096,
            })
        """
        return self._client._request(
            "PATCH", f"/api/models/{model_id}/configure", json=config
        )

    def benchmark(self, model_id: str, params: dict | None = None) -> dict:
        """Run benchmarks on a model.

        Args:
            model_id: Model identifier.
            params: Benchmark configuration (test set, metrics, etc.).

        Returns:
            Benchmark results.

        Example::

            results = client.models.benchmark("gpt-4o", {"test_set": "standard"})
        """
        payload = params or {}
        return self._client._request(
            "POST", f"/api/models/{model_id}/benchmark", json=payload
        )

    def list_benchmarks(self, model_id: str) -> list:
        """List benchmark results for a model.

        Args:
            model_id: Model identifier.

        Returns:
            List of benchmark result summaries.

        Example::

            benchmarks = client.models.list_benchmarks("gpt-4o")
        """
        return self._client._request("GET", f"/api/models/{model_id}/benchmarks")


# ---------------------------------------------------------------------------
# Loops namespace
# ---------------------------------------------------------------------------


class _LoopsNamespace:
    """Recurring loop management.

    Accessed via ``client.loops``.
    """

    def __init__(self, client: _BaseClient) -> None:
        self._client = client

    def list(self, params: ListParams | None = None) -> PaginatedResponse:
        """List configured loops.

        Args:
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of loops.

        Example::

            loops = client.loops.list()
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", "/api/loops", params=query)
        return PaginatedResponse(
            items=data.get("items", []),
            meta=PaginationMeta(**data.get("meta", {})),
        )

    def get(self, loop_id: str) -> dict:
        """Retrieve a loop by ID.

        Args:
            loop_id: Loop identifier.

        Returns:
            Loop configuration and current state.

        Raises:
            NotFoundError: If the loop does not exist.

        Example::

            loop = client.loops.get("loop-001")
        """
        return self._client._request("GET", f"/api/loops/{loop_id}")

    def create(self, config: dict) -> dict:
        """Create a new loop.

        Args:
            config: Loop configuration (prompt, interval, conditions, etc.).

        Returns:
            Created loop data.

        Example::

            loop = client.loops.create({
                "prompt": "Check deployment status",
                "interval_seconds": 300,
                "agent_id": "agent-001",
            })
        """
        return self._client._request("POST", "/api/loops", json=config)

    def start(self, loop_id: str) -> None:
        """Start a paused loop.

        Args:
            loop_id: Loop identifier.

        Example::

            client.loops.start("loop-001")
        """
        self._client._request("POST", f"/api/loops/{loop_id}/start")

    def stop(self, loop_id: str) -> None:
        """Stop a running loop.

        Args:
            loop_id: Loop identifier.

        Example::

            client.loops.stop("loop-001")
        """
        self._client._request("POST", f"/api/loops/{loop_id}/stop")

    def get_state(self, loop_id: str) -> dict:
        """Get the current state of a loop.

        Args:
            loop_id: Loop identifier.

        Returns:
            Loop state including last run, status, and metrics.

        Example::

            state = client.loops.get_state("loop-001")
        """
        return self._client._request("GET", f"/api/loops/{loop_id}/state")

    def get_iterations(
        self, loop_id: str, params: ListParams | None = None
    ) -> PaginatedResponse:
        """Get iteration history for a loop.

        Args:
            loop_id: Loop identifier.
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of loop iterations.

        Example::

            iterations = client.loops.get_iterations("loop-001")
        """
        query = self._client._params_to_dict(params)
        data = self._client._request(
            "GET", f"/api/loops/{loop_id}/iterations", params=query
        )
        return PaginatedResponse(
            items=data.get("items", []),
            meta=PaginationMeta(**data.get("meta", {})),
        )

    def get_checkpoint(self, checkpoint_id: str) -> dict:
        """Retrieve a loop checkpoint.

        Args:
            checkpoint_id: Checkpoint identifier.

        Returns:
            Checkpoint data.

        Raises:
            NotFoundError: If the checkpoint does not exist.

        Example::

            checkpoint = client.loops.get_checkpoint("cp-001")
        """
        return self._client._request("GET", f"/api/loops/checkpoints/{checkpoint_id}")


# ---------------------------------------------------------------------------
# Tools namespace
# ---------------------------------------------------------------------------


class _ToolsNamespace:
    """Tool management and execution.

    Accessed via ``client.tools``.
    """

    def __init__(self, client: _BaseClient) -> None:
        self._client = client

    def list(self, params: ListParams | None = None) -> PaginatedResponse:
        """List available tools.

        Args:
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of tools.

        Example::

            tools = client.tools.list()
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", "/api/tools", params=query)
        return PaginatedResponse(
            items=data.get("items", []),
            meta=PaginationMeta(**data.get("meta", {})),
        )

    def get(self, tool_id: str) -> dict:
        """Retrieve a tool by ID.

        Args:
            tool_id: Tool identifier.

        Returns:
            Tool definition and metadata.

        Raises:
            NotFoundError: If the tool does not exist.

        Example::

            tool = client.tools.get("tool-001")
        """
        return self._client._request("GET", f"/api/tools/{tool_id}")

    def create(self, payload: dict) -> dict:
        """Create a new tool.

        Args:
            payload: Tool definition (name, description, parameters, handler, etc.).

        Returns:
            Created tool data.

        Example::

            tool = client.tools.create({
                "name": "calculator",
                "description": "Perform mathematical calculations",
                "parameters": {"type": "object", "properties": {"expression": {"type": "string"}}},
            })
        """
        return self._client._request("POST", "/api/tools", json=payload)

    def update(self, tool_id: str, payload: dict) -> dict:
        """Update an existing tool.

        Args:
            tool_id: Tool identifier.
            payload: Fields to update.

        Returns:
            Updated tool data.

        Raises:
            NotFoundError: If the tool does not exist.

        Example::

            client.tools.update("tool-001", {"description": "Updated description"})
        """
        return self._client._request("PATCH", f"/api/tools/{tool_id}", json=payload)

    def delete(self, tool_id: str) -> None:
        """Delete a tool.

        Args:
            tool_id: Tool identifier.
        """
        self._client._request("DELETE", f"/api/tools/{tool_id}")

    def execute(self, tool_id: str, arguments: dict) -> dict:
        """Execute a tool with given arguments.

        Args:
            tool_id: Tool identifier.
            arguments: Tool-specific arguments.

        Returns:
            Tool execution result.

        Example::

            result = client.tools.execute("tool-001", {"expression": "2 + 2"})
        """
        return self._client._request(
            "POST", f"/api/tools/{tool_id}/execute", json=arguments
        )

    def get_schema(self, tool_id: str) -> dict:
        """Get the JSON Schema for a tool's parameters.

        Args:
            tool_id: Tool identifier.

        Returns:
            JSON Schema describing the tool's input parameters.

        Example::

            schema = client.tools.get_schema("tool-001")
        """
        return self._client._request("GET", f"/api/tools/{tool_id}/schema")

    def monitor(self, tool_id: str) -> dict:
        """Get monitoring data for a tool.

        Args:
            tool_id: Tool identifier.

        Returns:
            Tool usage metrics and health data.

        Example::

            metrics = client.tools.monitor("tool-001")
            print(metrics["avg_latency_ms"])
        """
        return self._client._request("GET", f"/api/tools/{tool_id}/monitor")


# ---------------------------------------------------------------------------
# Context namespace
# ---------------------------------------------------------------------------


class _ContextNamespace:
    """Context window management.

    Accessed via ``client.context``.
    """

    def __init__(self, client: _BaseClient) -> None:
        self._client = client

    def list(self, params: ListParams | None = None) -> PaginatedResponse:
        """List context entries.

        Args:
            params: Filtering and pagination parameters.

        Returns:
            Paginated list of context entries.

        Example::

            entries = client.context.list()
        """
        query = self._client._params_to_dict(params)
        data = self._client._request("GET", "/api/context", params=query)
        return PaginatedResponse(
            items=data.get("items", []),
            meta=PaginationMeta(**data.get("meta", {})),
        )

    def get(self, key: str, scope: str | None = None) -> dict:
        """Retrieve a context entry by key.

        Args:
            key: Context key.
            scope: Optional scope filter (e.g., 'session', 'global').

        Returns:
            Context entry data.

        Raises:
            NotFoundError: If the entry does not exist.

        Example::

            ctx = client.context.get("user-preferences", scope="session")
        """
        params: dict[str, Any] = {}
        if scope is not None:
            params["scope"] = scope
        return self._client._request("GET", f"/api/context/{key}", params=params)

    def set(
        self,
        key: str,
        value: Any,
        source: str | None = None,
        scope: str | None = None,
        priority: int | None = None,
        ttl: int | None = None,
    ) -> dict:
        """Set a context entry.

        Args:
            key: Context key.
            value: Context value.
            source: Optional source identifier.
            scope: Optional scope (e.g., 'session', 'global').
            priority: Optional priority (higher = more important).
            ttl: Optional time-to-live in seconds.

        Returns:
            Set confirmation with metadata.

        Example::

            client.context.set(
                "current-task",
                {"id": "task-001", "status": "running"},
                source="agent",
                scope="session",
                priority=10,
            )
        """
        payload: dict[str, Any] = {"key": key, "value": value}
        if source is not None:
            payload["source"] = source
        if scope is not None:
            payload["scope"] = scope
        if priority is not None:
            payload["priority"] = priority
        if ttl is not None:
            payload["ttl"] = ttl
        return self._client._request("POST", "/api/context", json=payload)

    def delete(self, key: str, scope: str | None = None) -> None:
        """Delete a context entry.

        Args:
            key: Context key.
            scope: Optional scope filter.

        Example::

            client.context.delete("current-task", scope="session")
        """
        params: dict[str, Any] = {}
        if scope is not None:
            params["scope"] = scope
        self._client._request("DELETE", f"/api/context/{key}", params=params)

    def get_window(self, window_id: str) -> dict:
        """Get a context window snapshot.

        Args:
            window_id: Window identifier.

        Returns:
            Context window contents and metadata.

        Raises:
            NotFoundError: If the window does not exist.

        Example::

            window = client.context.get_window("window-001")
        """
        return self._client._request("GET", f"/api/context/windows/{window_id}")

    def clear(self, scope: str | None = None) -> None:
        """Clear context entries.

        Args:
            scope: Optional scope to clear (None = clear all).

        Example::

            client.context.clear(scope="session")
        """
        params: dict[str, Any] = {}
        if scope is not None:
            params["scope"] = scope
        self._client._request("DELETE", "/api/context", params=params)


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
        self.memory = _MemoryNamespace(self)
        self.storage = _StorageNamespace(self)
        self.token_optimization = _TokenOptimizationNamespace(self)
        self.hooks = _HooksNamespace(self)
        self.self_evolution = _SelfEvolutionNamespace(self)
        self.rules = _RulesNamespace(self)
        self.knowledge = _KnowledgeNamespace(self)
        self.tasks = _TasksNamespace(self)
        self.skills = _SkillsNamespace(self)
        self.models = _ModelsNamespace(self)
        self.loops = _LoopsNamespace(self)
        self.tools = _ToolsNamespace(self)
        self.context = _ContextNamespace(self)

    @property
    def _default_headers(self) -> dict[str, str]:
        h: dict[str, str] = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "multi-agent-sdk-python/0.2.0",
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
