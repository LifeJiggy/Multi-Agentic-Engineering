"""Ollama local model adapter.

Supports running any Ollama-compatible model locally.  Handles model
management (pull, list, run), local inference, streaming, and health
checking of the local Ollama server.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Dict, List, Optional

from .base import (
    BaseModelProvider,
    CircuitBreaker,
    ContentPart,
    ContentType,
    CostInfo,
    FinishReason,
    HealthStatus,
    InvalidRequestError,
    Message,
    ModelInfo,
    ModelResponse,
    ProviderStatus,
    RateLimitError,
    Role,
    StreamChunk,
    ToolDefinition,
    Usage,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Common Ollama model info
# ---------------------------------------------------------------------------

OLLAMA_DEFAULT_MODELS: Dict[str, ModelInfo] = {
    "llama3.3": ModelInfo(
        model_id="llama3.3",
        display_name="Llama 3.3",
        provider="ollama",
        context_window=128_000,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        description="Llama 3.3 via Ollama",
        tags=["llama", "local"],
    ),
    "llama3.2": ModelInfo(
        model_id="llama3.2",
        display_name="Llama 3.2",
        provider="ollama",
        context_window=128_000,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        description="Llama 3.2 via Ollama",
        tags=["llama", "local"],
    ),
    "llama3.1": ModelInfo(
        model_id="llama3.1",
        display_name="Llama 3.1",
        provider="ollama",
        context_window=128_000,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        description="Llama 3.1 via Ollama",
        tags=["llama", "local"],
    ),
    "mistral": ModelInfo(
        model_id="mistral",
        display_name="Mistral",
        provider="ollama",
        context_window=32_768,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        description="Mistral via Ollama",
        tags=["mistral", "local"],
    ),
    "mixtral": ModelInfo(
        model_id="mixtral",
        display_name="Mixtral",
        provider="ollama",
        context_window=32_768,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        description="Mixtral MoE via Ollama",
        tags=["mixtral", "local", "moe"],
    ),
    "codellama": ModelInfo(
        model_id="codellama",
        display_name="Code Llama",
        provider="ollama",
        context_window=16_384,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        description="Code Llama via Ollama",
        tags=["code", "local"],
    ),
    "deepseek-coder": ModelInfo(
        model_id="deepseek-coder",
        display_name="DeepSeek Coder",
        provider="ollama",
        context_window=16_384,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        description="DeepSeek Coder via Ollama",
        tags=["code", "local"],
    ),
    "qwen2.5": ModelInfo(
        model_id="qwen2.5",
        display_name="Qwen 2.5",
        provider="ollama",
        context_window=131_072,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        description="Qwen 2.5 via Ollama",
        tags=["qwen", "local"],
    ),
    "gemma2": ModelInfo(
        model_id="gemma2",
        display_name="Gemma 2",
        provider="ollama",
        context_window=8_192,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        description="Google Gemma 2 via Ollama",
        tags=["gemma", "local"],
    ),
    "phi3": ModelInfo(
        model_id="phi3",
        display_name="Phi-3",
        provider="ollama",
        context_window=128_000,
        max_output_tokens=4_096,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        description="Microsoft Phi-3 via Ollama",
        tags=["phi", "local", "small"],
    ),
}


def list_ollama_models() -> List[ModelInfo]:
    return list(OLLAMA_DEFAULT_MODELS.values())


# ---------------------------------------------------------------------------
# Ollama API helpers
# ---------------------------------------------------------------------------

class OllamaClient:
    """Minimal async HTTP client for the Ollama API."""

    def __init__(self, base_url: str = "http://localhost:11434", timeout: float = 300.0):
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._httpx_client: Optional[Any] = None

    async def _get_client(self) -> Any:
        if self._httpx_client is None:
            try:
                import httpx
            except ImportError:
                raise ImportError("httpx is required for Ollama provider")
            self._httpx_client = httpx.AsyncClient(timeout=self._timeout)
        return self._httpx_client

    async def list_models(self) -> List[Dict[str, Any]]:
        """List all locally available models."""
        client = await self._get_client()
        response = await client.get(f"{self._base_url}/api/tags")
        response.raise_for_status()
        return response.json().get("models", [])

    async def pull_model(self, model_name: str, stream: bool = False) -> Any:
        """Pull a model from the Ollama registry."""
        client = await self._get_client()
        response = await client.post(
            f"{self._base_url}/api/pull",
            json={"name": model_name, "stream": stream},
        )
        response.raise_for_status()
        return response.json()

    async def show_model(self, model_name: str) -> Dict[str, Any]:
        """Get details about a specific model."""
        client = await self._get_client()
        response = await client.post(
            f"{self._base_url}/api/show",
            json={"name": model_name},
        )
        response.raise_for_status()
        return response.json()

    async def delete_model(self, model_name: str) -> bool:
        """Delete a locally installed model."""
        client = await self._get_client()
        response = await client.delete(
            f"{self._base_url}/api/delete",
            json={"name": model_name},
        )
        return response.status_code == 200

    async def generate(
        self,
        model: str,
        messages: List[Dict[str, str]],
        options: Optional[Dict[str, Any]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Non-streaming generate via /api/chat."""
        client = await self._get_client()
        body: Dict[str, Any] = {"model": model, "messages": messages, "stream": False}
        if options:
            body["options"] = options
        if tools:
            body["tools"] = tools
        response = await client.post(f"{self._base_url}/api/chat", json=body)
        response.raise_for_status()
        return response.json()

    async def generate_stream(
        self,
        model: str,
        messages: List[Dict[str, str]],
        options: Optional[Dict[str, Any]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        """Streaming generate via /api/chat."""
        client = await self._get_client()
        body: Dict[str, Any] = {"model": model, "messages": messages, "stream": True}
        if options:
            body["options"] = options
        if tools:
            body["tools"] = tools
        async with client.stream("POST", f"{self._base_url}/api/chat", json=body) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line.strip():
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError:
                        continue

    async def health(self) -> bool:
        """Check if the Ollama server is reachable."""
        try:
            client = await self._get_client()
            response = await client.get(f"{self._base_url}/api/tags")
            return response.status_code == 200
        except Exception:
            return False

    async def close(self) -> None:
        if self._httpx_client:
            await self._httpx_client.aclose()
            self._httpx_client = None


# ---------------------------------------------------------------------------
# Message conversion
# ---------------------------------------------------------------------------

def convert_messages(
    messages: List[Message],
    system_prompt: Optional[str] = None,
) -> List[Dict[str, str]]:
    """Convert internal messages to Ollama chat format."""
    converted: List[Dict[str, str]] = []

    if system_prompt:
        converted.append({"role": "system", "content": system_prompt})

    for msg in messages:
        if msg.role == Role.SYSTEM:
            converted.append({"role": "system", "content": _extract_text(msg.content)})
            continue

        role = msg.role.value
        if msg.role == Role.TOOL:
            converted.append({"role": "user", "content": f"Tool result: {_extract_text(msg.content)}"})
        elif msg.role == Role.ASSISTANT:
            converted.append({"role": "assistant", "content": _extract_text(msg.content)})
        else:
            converted.append({"role": role, "content": _extract_text(msg.content)})

    return converted


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, ContentPart) and item.text:
                parts.append(item.text)
        return "\n".join(parts)
    return str(content)


def convert_tools(tools: List[ToolDefinition]) -> List[Dict[str, Any]]:
    """Convert ToolDefinitions to Ollama tool format."""
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": {
                    "type": "object",
                    "properties": t.parameters,
                    "required": t.required,
                },
            },
        }
        for t in tools
    ]


# ---------------------------------------------------------------------------
# Ollama Provider
# ---------------------------------------------------------------------------

class OllamaProvider(BaseModelProvider):
    """Ollama local model provider.

    Supports pulling, listing, and running models locally via the Ollama
    API.  All inference runs on the local machine.
    """

    DEFAULT_BASE_URL = "http://localhost:11434"
    DEFAULT_MODEL = "llama3.3"

    def __init__(
        self,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = 300.0,
        max_retries: int = 2,
        auto_pull: bool = False,
        **kwargs: Any,
    ):
        resolved_model = model or os.environ.get("OLLAMA_MODEL", self.DEFAULT_MODEL)
        super().__init__(
            api_key="ollama-local",
            model=resolved_model,
            base_url=base_url or self.DEFAULT_BASE_URL,
            timeout=timeout,
            max_retries=max_retries,
            **kwargs,
        )
        self._auto_pull = auto_pull
        self._client = OllamaClient(
            base_url=self._base_url or self.DEFAULT_BASE_URL,
            timeout=timeout,
        )
        self._model_info = OLLAMA_DEFAULT_MODELS.get(self._model, ModelInfo(
            model_id=self._model,
            display_name=self._model,
            provider="ollama",
        ))

    @property
    def name(self) -> str:
        return "ollama"

    async def _ensure_model(self) -> None:
        """Pull the model if not available locally."""
        if not self._auto_pull:
            return
        try:
            models = await self._client.list_models()
            local_names = {m.get("name", "").split(":")[0] for m in models}
            base_name = self._model.split(":")[0]
            if base_name not in local_names:
                logger.info("Auto-pulling model %s...", self._model)
                await self._client.pull_model(self._model)
        except Exception as exc:
            logger.warning("Failed to check/pull model %s: %s", self._model, exc)

    async def generate(
        self,
        messages: List[Message],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[List[ToolDefinition]] = None,
        stop: Optional[List[str]] = None,
        system_prompt: Optional[str] = None,
        **kwargs: Any,
    ) -> ModelResponse:
        """Run inference locally via Ollama."""
        start = time.monotonic()
        await self._ensure_model()

        converted = convert_messages(messages, system_prompt)
        options: Dict[str, Any] = {"temperature": temperature}
        if max_tokens:
            options["num_predict"] = max_tokens
        if stop:
            options["stop"] = stop
        if kwargs.get("top_p") is not None:
            options["top_p"] = kwargs["top_p"]
        if kwargs.get("top_k") is not None:
            options["top_k"] = kwargs["top_k"]
        if kwargs.get("repeat_penalty") is not None:
            options["repeat_penalty"] = kwargs["repeat_penalty"]
        if kwargs.get("seed") is not None:
            options["seed"] = kwargs["seed"]

        ollama_tools = convert_tools(tools) if tools else None

        async def _do_request() -> Dict[str, Any]:
            return await self._client.generate(
                model=self._model,
                messages=converted,
                options=options,
                tools=ollama_tools,
            )

        raw = await self._retry(_do_request)
        latency = (time.monotonic() - start) * 1000

        message = raw.get("message", {})
        content_text = message.get("content", "")

        tool_calls = None
        if message.get("tool_calls"):
            tool_calls = [
                {
                    "id": str(uuid.uuid4()),
                    "name": tc.get("function", {}).get("name", ""),
                    "arguments": tc.get("function", {}).get("arguments", {}),
                    "type": "function",
                }
                for tc in message["tool_calls"]
            ]

        usage = Usage(
            prompt_tokens=raw.get("prompt_eval_count", 0),
            completion_tokens=raw.get("eval_count", 0),
            total_tokens=raw.get("prompt_eval_count", 0) + raw.get("eval_count", 0),
        )

        finish = FinishReason.STOP
        if raw.get("done") is False:
            finish = FinishReason.LENGTH

        response = ModelResponse(
            content=content_text,
            finish_reason=finish,
            usage=usage,
            cost=CostInfo(),  # Free local inference
            model=self._model,
            provider="ollama",
            request_id=str(uuid.uuid4()),
            latency_ms=latency,
            tool_calls=tool_calls,
            metadata={
                "total_duration_ns": raw.get("total_duration"),
                "load_duration_ns": raw.get("load_duration"),
                "prompt_eval_duration_ns": raw.get("prompt_eval_duration"),
                "eval_duration_ns": raw.get("eval_duration"),
                "eval_count": raw.get("eval_count"),
            },
        )
        self._record_request(latency, usage)
        await self._circuit_breaker.record_success()
        return response

    async def generate_stream(
        self,
        messages: List[Message],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[List[ToolDefinition]] = None,
        stop: Optional[List[str]] = None,
        system_prompt: Optional[str] = None,
        **kwargs: Any,
    ) -> AsyncIterator[StreamChunk]:
        """Stream inference from Ollama."""
        await self._ensure_model()
        converted = convert_messages(messages, system_prompt)
        options: Dict[str, Any] = {"temperature": temperature}
        if max_tokens:
            options["num_predict"] = max_tokens
        if stop:
            options["stop"] = stop

        ollama_tools = convert_tools(tools) if tools else None
        chunk_idx = 0

        try:
            async for raw_chunk in self._client.generate_stream(
                model=self._model,
                messages=converted,
                options=options,
                tools=ollama_tools,
            ):
                chunk_idx += 1
                message = raw_chunk.get("message", {})
                text = message.get("content", "")
                done = raw_chunk.get("done", False)

                finish = None
                usage = None
                if done:
                    finish = FinishReason.STOP
                    usage = Usage(
                        prompt_tokens=raw_chunk.get("prompt_eval_count", 0),
                        completion_tokens=raw_chunk.get("eval_count", 0),
                        total_tokens=(
                            raw_chunk.get("prompt_eval_count", 0)
                            + raw_chunk.get("eval_count", 0)
                        ),
                    )

                tool_calls = None
                if message.get("tool_calls"):
                    tool_calls = [
                        {
                            "id": str(uuid.uuid4()),
                            "name": tc.get("function", {}).get("name", ""),
                            "arguments": tc.get("function", {}).get("arguments", {}),
                            "type": "function",
                        }
                        for tc in message["tool_calls"]
                    ]

                yield StreamChunk(
                    delta_text=text,
                    delta_tool_calls=tool_calls,
                    finish_reason=finish,
                    usage=usage,
                    chunk_index=chunk_idx,
                )
        except Exception as exc:
            self._record_error()
            await self._circuit_breaker.record_failure()
            raise

    async def count_tokens(self, text: str) -> int:
        """Estimate token count for local models."""
        return max(1, len(text) // 4)

    async def health_check(self) -> HealthStatus:
        """Check if the Ollama server is running."""
        start = time.monotonic()
        try:
            healthy = await self._client.health()
            latency = (time.monotonic() - start) * 1000
            if healthy:
                await self._circuit_breaker.record_success()
                return HealthStatus(
                    status=ProviderStatus.HEALTHY,
                    latency_ms=latency,
                    last_check=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
                )
            await self._circuit_breaker.record_failure()
            return HealthStatus(
                status=ProviderStatus.UNHEALTHY,
                latency_ms=latency,
                last_check=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
                error_message="Ollama server returned non-200",
            )
        except Exception as exc:
            latency = (time.monotonic() - start) * 1000
            await self._circuit_breaker.record_failure()
            return HealthStatus(
                status=ProviderStatus.UNHEALTHY,
                latency_ms=latency,
                last_check=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
                error_message=str(exc),
            )

    # --- Model management --------------------------------------------------

    async def list_local_models(self) -> List[Dict[str, Any]]:
        """List all models installed locally."""
        return await self._client.list_models()

    async def pull_model(self, model_name: Optional[str] = None) -> Dict[str, Any]:
        """Pull a model from the Ollama registry."""
        target = model_name or self._model
        return await self._client.pull_model(target)

    async def show_model(self, model_name: Optional[str] = None) -> Dict[str, Any]:
        """Get details about a model."""
        target = model_name or self._model
        return await self._client.show_model(target)

    async def delete_model(self, model_name: str) -> bool:
        """Delete a locally installed model."""
        return await self._client.delete_model(model_name)

    async def close(self) -> None:
        """Close the underlying HTTP client."""
        await self._client.close()

    def estimate_cost(self, usage: Usage) -> CostInfo:
        """Local inference is free."""
        return CostInfo()

    def _compute_cost(self, usage: Usage) -> CostInfo:
        return CostInfo()

    @staticmethod
    def supported_models() -> List[str]:
        return list(OLLAMA_DEFAULT_MODELS.keys())


def create_ollama_provider(
    model: str = "llama3.3",
    base_url: Optional[str] = None,
    auto_pull: bool = False,
    **kwargs: Any,
) -> OllamaProvider:
    """Factory to create a configured Ollama provider."""
    return OllamaProvider(model=model, base_url=base_url, auto_pull=auto_pull, **kwargs)
