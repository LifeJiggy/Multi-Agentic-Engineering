"""Together AI meta-provider adapter.

Together AI provides a unified API for running open-source models
(Llama, Mixtral, Qwen, DeepSeek, Gemma, etc.) with a single API key.
This adapter acts as a routing layer that maps model IDs to the correct
Together model name.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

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
    TokenBucket,
    ToolDefinition,
    Usage,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Supported models via Together AI
# ---------------------------------------------------------------------------

TOGETHER_MODELS: Dict[str, ModelInfo] = {
    "meta-llama/Llama-3.3-70B-Instruct-Turbo": ModelInfo(
        model_id="meta-llama/Llama-3.3-70B-Instruct-Turbo",
        display_name="Llama 3.3 70B Turbo",
        provider="together",
        context_window=128_000,
        max_output_tokens=16_384,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.00088,
        cost_per_1k_output_tokens=0.00088,
        description="Fastest Llama 3.3 70B",
        tags=["llama", "70b", "fast"],
    ),
    "meta-llama/Llama-3.3-70B-Instruct-Turbo-Free": ModelInfo(
        model_id="meta-llama/Llama-3.3-70B-Instruct-Turbo-Free",
        display_name="Llama 3.3 70B Free",
        provider="together",
        context_window=128_000,
        max_output_tokens=16_384,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0,
        cost_per_1k_output_tokens=0.0,
        description="Free tier Llama 3.3 70B",
        tags=["llama", "70b", "free"],
    ),
    "meta-llama/Meta-Llama-3.1-405B-Instruct-Turbo": ModelInfo(
        model_id="meta-llama/Meta-Llama-3.1-405B-Instruct-Turbo",
        display_name="Llama 3.1 405B Turbo",
        provider="together",
        context_window=128_000,
        max_output_tokens=16_384,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0035,
        cost_per_1k_output_tokens=0.0035,
        description="Largest open-weight Llama",
        tags=["llama", "405b", "flagship"],
    ),
    "meta-llama/Meta-Llama-3.1-70B-Instruct-Turbo": ModelInfo(
        model_id="meta-llama/Meta-Llama-3.1-70B-Instruct-Turbo",
        display_name="Llama 3.1 70B Turbo",
        provider="together",
        context_window=128_000,
        max_output_tokens=16_384,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.00088,
        cost_per_1k_output_tokens=0.00088,
        description="Fast Llama 3.1 70B",
        tags=["llama", "70b"],
    ),
    "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo": ModelInfo(
        model_id="meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo",
        display_name="Llama 3.1 8B Turbo",
        provider="together",
        context_window=128_000,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0001,
        cost_per_1k_output_tokens=0.0001,
        description="Fast, affordable Llama 3.1 8B",
        tags=["llama", "8b", "cheap"],
    ),
    "mistralai/Mixtral-8x22B-Instruct-v0.1": ModelInfo(
        model_id="mistralai/Mixtral-8x22B-Instruct-v0.1",
        display_name="Mixtral 8x22B",
        provider="together",
        context_window=65_536,
        max_output_tokens=32_768,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0012,
        cost_per_1k_output_tokens=0.0012,
        description="Mixture-of-experts 8x22B",
        tags=["mixtral", "moe"],
    ),
    "Qwen/Qwen2.5-72B-Instruct-Turbo": ModelInfo(
        model_id="Qwen/Qwen2.5-72B-Instruct-Turbo",
        display_name="Qwen 2.5 72B Turbo",
        provider="together",
        context_window=131_072,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0012,
        cost_per_1k_output_tokens=0.0012,
        description="Qwen 2.5 72B via Together",
        tags=["qwen", "72b"],
    ),
    "deepseek-ai/DeepSeek-R1": ModelInfo(
        model_id="deepseek-ai/DeepSeek-R1",
        display_name="DeepSeek R1",
        provider="together",
        context_window=64_000,
        max_output_tokens=16_384,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        cost_per_1k_input_tokens=0.00055,
        cost_per_1k_output_tokens=0.00219,
        description="DeepSeek reasoning model",
        tags=["deepseek", "reasoning"],
    ),
    "google/gemma-2-27b-it": ModelInfo(
        model_id="google/gemma-2-27b-it",
        display_name="Gemma 2 27B",
        provider="together",
        context_window=8_192,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        cost_per_1k_input_tokens=0.00027,
        cost_per_1k_output_tokens=0.00027,
        description="Google Gemma 2 27B",
        tags=["gemma", "27b"],
    ),
    "databricks/dbrx-instruct": ModelInfo(
        model_id="databricks/dbrx-instruct",
        display_name="DBRX Instruct",
        provider="together",
        context_window=32_768,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0012,
        cost_per_1k_output_tokens=0.0012,
        description="Databricks DBRX",
        tags=["dbrx", "moe"],
    ),
}


def list_together_models() -> List[ModelInfo]:
    return list(TOGETHER_MODELS.values())


def get_together_model_info(model_id: str) -> Optional[ModelInfo]:
    return TOGETHER_MODELS.get(model_id)


# ---------------------------------------------------------------------------
# Message conversion (OpenAI-compatible)
# ---------------------------------------------------------------------------

def convert_messages(
    messages: List[Message],
    system_prompt: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Convert to Together AI (OpenAI-compatible) format."""
    converted: List[Dict[str, Any]] = []

    if system_prompt:
        converted.append({"role": "system", "content": system_prompt})

    for msg in messages:
        if msg.role == Role.SYSTEM:
            converted.append({"role": "system", "content": _extract_text(msg.content)})
            continue

        role = msg.role.value
        entry: Dict[str, Any] = {"role": role}

        if msg.role == Role.TOOL:
            entry["role"] = "tool"
            entry["tool_call_id"] = msg.tool_call_id or ""
            entry["content"] = _extract_text(msg.content)
        elif msg.role == Role.ASSISTANT:
            if msg.tool_calls:
                entry["content"] = _extract_text(msg.content) if msg.content else None
                entry["tool_calls"] = msg.tool_calls
            else:
                entry["content"] = _extract_text(msg.content)
        else:
            entry["content"] = _extract_text(msg.content)

        converted.append(entry)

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
    """Convert to OpenAI function-calling format."""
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


def map_finish_reason(reason: Optional[str]) -> FinishReason:
    mapping: Dict[str, FinishReason] = {
        "stop": FinishReason.STOP,
        "length": FinishReason.LENGTH,
        "tool_calls": FinishReason.TOOL_CALL,
    }
    return mapping.get(reason or "", FinishReason.UNKNOWN)


# ---------------------------------------------------------------------------
# Together Provider
# ---------------------------------------------------------------------------

class TogetherProvider(BaseModelProvider):
    """Together AI meta-provider.

    Provides a unified interface to run open-source models via the
    Together AI API (OpenAI-compatible format).
    """

    DEFAULT_BASE_URL = "https://api.together.xyz/v1"
    DEFAULT_MODEL = "meta-llama/Llama-3.3-70B-Instruct-Turbo"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = 120.0,
        max_retries: int = 3,
        **kwargs: Any,
    ):
        resolved_key = api_key or os.environ.get("TOGETHER_API_KEY", "")
        if not resolved_key:
            raise ValueError(
                "Together API key required. Set TOGETHER_API_KEY or pass api_key."
            )
        resolved_model = model or os.environ.get("TOGETHER_MODEL", self.DEFAULT_MODEL)
        super().__init__(
            api_key=resolved_key,
            model=resolved_model,
            base_url=base_url or self.DEFAULT_BASE_URL,
            timeout=timeout,
            max_retries=max_retries,
            **kwargs,
        )
        self._client: Optional[Any] = None
        self._async_client: Optional[Any] = None
        self._model_info = TOGETHER_MODELS.get(self._model, ModelInfo(
            model_id=self._model,
            display_name=self._model,
            provider="together",
        ))

    @property
    def name(self) -> str:
        return "together"

    def _get_headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

    async def _ensure_client(self) -> None:
        if self._async_client is not None:
            return
        try:
            import openai
            self._async_client = openai.AsyncOpenAI(
                api_key=self._api_key,
                base_url=self._base_url,
                timeout=self._timeout,
                max_retries=0,
            )
            self._client = openai.OpenAI(
                api_key=self._api_key,
                base_url=self._base_url,
                timeout=self._timeout,
                max_retries=0,
            )
        except ImportError:
            logger.warning("openai SDK not installed; using httpx for Together")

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
        """Send a chat completion request to Together AI."""
        start = time.monotonic()
        converted = convert_messages(messages, system_prompt)

        request_body: Dict[str, Any] = {
            "model": self._model,
            "messages": converted,
            "temperature": temperature,
        }
        if max_tokens:
            request_body["max_tokens"] = max_tokens
        if tools:
            request_body["tools"] = convert_tools(tools)
            if kwargs.get("tool_choice"):
                request_body["tool_choice"] = kwargs["tool_choice"]
        if stop:
            request_body["stop"] = stop
        if kwargs.get("top_p") is not None:
            request_body["top_p"] = kwargs["top_p"]
        if kwargs.get("repetition_penalty") is not None:
            request_body["repetition_penalty"] = kwargs["repetition_penalty"]
        if kwargs.get("logprobs") is not None:
            request_body["logprobs"] = kwargs["logprobs"]

        async def _do_request() -> Dict[str, Any]:
            await self._ensure_client()
            if self._async_client is not None:
                response = await self._async_client.chat.completions.create(**request_body)
                return _serialize_openai_compat(response)
            return await self._http_request(request_body)

        raw = await self._retry(_do_request)
        latency = (time.monotonic() - start) * 1000

        raw_usage = raw.get("usage", {})
        usage = Usage(
            prompt_tokens=raw_usage.get("prompt_tokens", 0),
            completion_tokens=raw_usage.get("completion_tokens", 0),
            total_tokens=raw_usage.get("total_tokens", 0),
        )

        choice = raw.get("choices", [{}])[0] if raw.get("choices") else {}
        message = choice.get("message", {})
        content_text = message.get("content") or ""

        tool_calls = None
        if message.get("tool_calls"):
            tool_calls = []
            for tc in message["tool_calls"]:
                fn = tc.get("function", {})
                args_str = fn.get("arguments", "{}")
                try:
                    args = json.loads(args_str)
                except json.JSONDecodeError:
                    args = {"raw": args_str}
                tool_calls.append({
                    "id": tc.get("id", str(uuid.uuid4())),
                    "name": fn.get("name", ""),
                    "arguments": args,
                    "type": "function",
                })

        response = ModelResponse(
            content=content_text,
            finish_reason=map_finish_reason(choice.get("finish_reason")),
            usage=usage,
            cost=self._compute_cost(usage),
            model=self._model,
            provider="together",
            request_id=raw.get("id", str(uuid.uuid4())),
            latency_ms=latency,
            tool_calls=tool_calls,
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
        """Stream a Together AI chat completion."""
        await self._ensure_client()
        converted = convert_messages(messages, system_prompt)

        request_body: Dict[str, Any] = {
            "model": self._model,
            "messages": converted,
            "temperature": temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if max_tokens:
            request_body["max_tokens"] = max_tokens
        if tools:
            request_body["tools"] = convert_tools(tools)
        if stop:
            request_body["stop"] = stop

        chunk_idx = 0
        try:
            if self._async_client is not None:
                stream = await self._async_client.chat.completions.create(**request_body)
                async for chunk in stream:
                    chunk_idx += 1
                    if not chunk.choices and chunk.usage:
                        yield StreamChunk(
                            delta_text="",
                            usage=Usage(
                                prompt_tokens=chunk.usage.prompt_tokens or 0,
                                completion_tokens=chunk.usage.completion_tokens or 0,
                                total_tokens=chunk.usage.total_tokens or 0,
                            ),
                            chunk_index=chunk_idx,
                        )
                        continue
                    if not chunk.choices:
                        continue
                    choice = chunk.choices[0]
                    delta = choice.delta
                    text = delta.content if delta.content else ""
                    yield StreamChunk(
                        delta_text=text,
                        finish_reason=map_finish_reason(choice.finish_reason) if choice.finish_reason else None,
                        chunk_index=chunk_idx,
                    )
            else:
                async for chunk in self._http_stream(request_body):
                    chunk_idx += 1
                    yield chunk
        except Exception as exc:
            self._record_error()
            await self._circuit_breaker.record_failure()
            raise

    async def embed(
        self,
        texts: List[str],
        model: str = "togethercomputer/m2-bert-80M-8k-retrieval",
        **kwargs: Any,
    ) -> List[List[float]]:
        """Generate embeddings using Together's embedding models."""
        await self._ensure_client()
        if self._async_client is not None:
            response = await self._async_client.embeddings.create(
                model=model,
                input=texts,
            )
            return [item.embedding for item in response.data]
        result = await self._http_request({
            "model": model,
            "input": texts,
        })
        return [item["embedding"] for item in result.get("data", [])]

    async def count_tokens(self, text: str) -> int:
        """Estimate token count."""
        return max(1, len(text) // 4)

    async def health_check(self) -> HealthStatus:
        """Verify connectivity to the Together API."""
        start = time.monotonic()
        try:
            await self._ensure_client()
            if self._async_client is not None:
                response = await self._async_client.chat.completions.create(
                    model=self._model,
                    messages=[{"role": "user", "content": "Hi"}],
                    max_tokens=5,
                )
                latency = (time.monotonic() - start) * 1000
                await self._circuit_breaker.record_success()
                return HealthStatus(
                    status=ProviderStatus.HEALTHY,
                    latency_ms=latency,
                    last_check=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
                )
            return await super().health_check()
        except Exception as exc:
            latency = (time.monotonic() - start) * 1000
            await self._circuit_breaker.record_failure()
            error_str = str(exc).lower()
            status = ProviderStatus.UNHEALTHY
            if "rate" in error_str or "429" in error_str:
                status = ProviderStatus.DEGRADED
            return HealthStatus(
                status=status,
                latency_ms=latency,
                last_check=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
                error_message=str(exc),
            )

    def estimate_cost(self, usage: Usage) -> CostInfo:
        info = self._model_info
        return CostInfo(
            input_cost_usd=usage.prompt_tokens / 1000 * info.cost_per_1k_input_tokens,
            output_cost_usd=usage.completion_tokens / 1000 * info.cost_per_1k_output_tokens,
        )

    def _compute_cost(self, usage: Usage) -> CostInfo:
        return self.estimate_cost(usage)

    async def _http_request(self, body: Dict[str, Any]) -> Dict[str, Any]:
        try:
            import httpx
        except ImportError:
            raise ImportError("httpx is required for HTTP fallback")

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(
                f"{self._base_url}/chat/completions",
                headers=self._get_headers(),
                json=body,
            )
            if response.status_code == 429:
                retry_after = float(response.headers.get("retry-after", "5"))
                raise RateLimitError(retry_after=retry_after, provider="together", model=self._model)
            if response.status_code >= 500:
                from .base import ProviderUnavailableError
                raise ProviderUnavailableError(provider="together", model=self._model, status_code=response.status_code)
            response.raise_for_status()
            return response.json()

    async def _http_stream(self, body: Dict[str, Any]) -> AsyncIterator[StreamChunk]:
        try:
            import httpx
        except ImportError:
            raise ImportError("httpx is required for streaming")

        chunk_idx = 0
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            async with client.stream(
                "POST",
                f"{self._base_url}/chat/completions",
                headers=self._get_headers(),
                json=body,
            ) as response:
                response.raise_for_status()
                async for raw_line in response.aiter_lines():
                    if not raw_line.startswith("data: "):
                        continue
                    data_str = raw_line[6:]
                    if data_str.strip() == "[DONE]":
                        break
                    try:
                        data = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    chunk_idx += 1
                    choices = data.get("choices", [])
                    if not choices:
                        continue
                    choice = choices[0]
                    delta = choice.get("delta", {})
                    yield StreamChunk(
                        delta_text=delta.get("content", ""),
                        finish_reason=map_finish_reason(choice.get("finish_reason")),
                        chunk_index=chunk_idx,
                    )

    @staticmethod
    def supported_models() -> List[str]:
        return list(TOGETHER_MODELS.keys())


def _serialize_openai_compat(response: Any) -> Dict[str, Any]:
    """Convert OpenAI SDK response to dict."""
    choices = []
    for choice in response.choices:
        msg = choice.message
        choice_dict: Dict[str, Any] = {
            "index": choice.index,
            "finish_reason": choice.finish_reason,
            "message": {"role": msg.role, "content": msg.content},
        }
        if hasattr(msg, "tool_calls") and msg.tool_calls:
            choice_dict["message"]["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": tc.type,
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in msg.tool_calls
            ]
        choices.append(choice_dict)

    usage_dict = {}
    if response.usage:
        usage_dict = {
            "prompt_tokens": response.usage.prompt_tokens,
            "completion_tokens": response.usage.completion_tokens,
            "total_tokens": response.usage.total_tokens,
        }

    return {"id": response.id, "model": response.model, "choices": choices, "usage": usage_dict}


def create_together_provider(
    model: str = "meta-llama/Llama-3.3-70B-Instruct-Turbo",
    api_key: Optional[str] = None,
    **kwargs: Any,
) -> TogetherProvider:
    """Factory to create a configured Together provider."""
    return TogetherProvider(api_key=api_key, model=model, **kwargs)
