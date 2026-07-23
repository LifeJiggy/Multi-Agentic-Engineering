"""Mistral AI provider adapter.

Supports Mistral Large, Mistral Medium, Mistral Small, Mixtral, and the
Codestral family via the Mistral API (compatible with OpenAI format).
Handles function calling, JSON mode, streaming, and embeddings.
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
# Model metadata
# ---------------------------------------------------------------------------

MISTRAL_MODELS: Dict[str, ModelInfo] = {
    "mistral-large-latest": ModelInfo(
        model_id="mistral-large-latest",
        display_name="Mistral Large",
        provider="mistral",
        context_window=128_000,
        max_output_tokens=32_768,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.002,
        cost_per_1k_output_tokens=0.006,
        description="Most capable Mistral model",
        tags=["flagship", "reasoning"],
    ),
    "mistral-medium-latest": ModelInfo(
        model_id="mistral-medium-latest",
        display_name="Mistral Medium",
        provider="mistral",
        context_window=32_000,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0027,
        cost_per_1k_output_tokens=0.0081,
        description="Balanced Mistral model",
        tags=["balanced"],
    ),
    "mistral-small-latest": ModelInfo(
        model_id="mistral-small-latest",
        display_name="Mistral Small",
        provider="mistral",
        context_window=32_000,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.001,
        cost_per_1k_output_tokens=0.003,
        description="Fast and affordable Mistral model",
        tags=["fast", "cheap"],
    ),
    "mixtral-8x22b": ModelInfo(
        model_id="mixtral-8x22b",
        display_name="Mixtral 8x22B",
        provider="mistral",
        context_window=65_536,
        max_output_tokens=32_768,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.002,
        cost_per_1k_output_tokens=0.006,
        description="Large mixture-of-experts model",
        tags=["moe", "reasoning"],
    ),
    "mixtral-8x7b": ModelInfo(
        model_id="mixtral-8x7b",
        display_name="Mixtral 8x7B",
        provider="mistral",
        context_window=32_768,
        max_output_tokens=32_768,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0006,
        cost_per_1k_output_tokens=0.0006,
        description="Open-weight mixture-of-experts",
        tags=["moe", "open-source"],
    ),
    "codestral-latest": ModelInfo(
        model_id="codestral-latest",
        display_name="Codestral",
        provider="mistral",
        context_window=32_000,
        max_output_tokens=32_768,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.001,
        cost_per_1k_output_tokens=0.003,
        description="Specialized code generation model",
        tags=["code", "fill-in-middle"],
    ),
    "open-mixtral-8x22b": ModelInfo(
        model_id="open-mixtral-8x22b",
        display_name="Open Mixtral 8x22B",
        provider="mistral",
        context_window=65_536,
        max_output_tokens=32_768,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.002,
        cost_per_1k_output_tokens=0.006,
        description="Open-weight 8x22B model",
        tags=["moe", "open-source"],
    ),
    "open-mixtral-8x7b": ModelInfo(
        model_id="open-mixtral-8x7b",
        display_name="Open Mixtral 8x7B",
        provider="mistral",
        context_window=32_768,
        max_output_tokens=32_768,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0006,
        cost_per_1k_output_tokens=0.0006,
        description="Open-weight 8x7B model",
        tags=["moe", "open-source", "cheap"],
    ),
    "mistral-nemo": ModelInfo(
        model_id="mistral-nemo",
        display_name="Mistral Nemo",
        provider="mistral",
        context_window=128_000,
        max_output_tokens=32_768,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0003,
        cost_per_1k_output_tokens=0.0003,
        description="Small, fast Mistral model",
        tags=["fast", "cheap"],
    ),
}


def list_mistral_models() -> List[ModelInfo]:
    return list(MISTRAL_MODELS.values())


def get_mistral_model_info(model_id: str) -> Optional[ModelInfo]:
    return MISTRAL_MODELS.get(model_id)


# ---------------------------------------------------------------------------
# Message conversion (Mistral uses OpenAI-compatible format)
# ---------------------------------------------------------------------------

def convert_messages(
    messages: List[Message],
    system_prompt: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Convert internal messages to Mistral (OpenAI-compatible) format."""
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
            entry["content"] = _convert_content(msg.content)

        if msg.name:
            entry["name"] = msg.name

        converted.append(entry)

    # Mistral requires first non-system message to be user
    non_system = [m for m in converted if m["role"] != "system"]
    if non_system and non_system[0]["role"] != "user":
        converted.insert(
            next(i for i, m in enumerate(converted) if m["role"] != "system"),
            {"role": "user", "content": "[context]"},
        )

    return converted


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, ContentPart) and item.text:
                parts.append(item.text)
            elif isinstance(item, dict) and item.get("type") == "text":
                parts.append(item.get("text", ""))
        return "\n".join(parts)
    return str(content)


def _convert_content(content: Any) -> Any:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[Dict[str, Any]] = []
        for item in content:
            if isinstance(item, ContentPart):
                if item.type == ContentType.TEXT:
                    parts.append({"type": "text", "text": item.text or ""})
                elif item.type == ContentType.IMAGE_URL:
                    parts.append({
                        "type": "image_url",
                        "image_url": {"url": item.image_url},
                    })
                elif item.type == ContentType.IMAGE_BASE64:
                    data_url = f"data:{item.mime_type or 'image/png'};base64,{item.image_data}"
                    parts.append({
                        "type": "image_url",
                        "image_url": {"url": data_url},
                    })
            elif isinstance(item, dict):
                parts.append(item)
        return parts if parts else ""
    return str(content)


def convert_tools(tools: List[ToolDefinition]) -> List[Dict[str, Any]]:
    """Convert ToolDefinitions to Mistral function-calling format."""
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
        "content_filter": FinishReason.CONTENT_FILTER,
        "model_length": FinishReason.LENGTH,
    }
    return mapping.get(reason or "", FinishReason.UNKNOWN)


# ---------------------------------------------------------------------------
# Mistral Provider
# ---------------------------------------------------------------------------

class MistralProvider(BaseModelProvider):
    """Mistral AI API provider.

    Uses the Mistral API (OpenAI-compatible) with support for function
    calling, JSON mode, streaming, and embeddings.
    """

    DEFAULT_BASE_URL = "https://api.mistral.ai/v1"
    DEFAULT_MODEL = "mistral-large-latest"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = 120.0,
        max_retries: int = 3,
        **kwargs: Any,
    ):
        resolved_key = api_key or os.environ.get("MISTRAL_API_KEY", "")
        if not resolved_key:
            raise ValueError(
                "Mistral API key required. Set MISTRAL_API_KEY or pass api_key."
            )
        resolved_model = model or os.environ.get("MISTRAL_MODEL", self.DEFAULT_MODEL)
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
        self._model_info = MISTRAL_MODELS.get(self._model, ModelInfo(
            model_id=self._model,
            display_name=self._model,
            provider="mistral",
        ))

    @property
    def name(self) -> str:
        return "mistral"

    def _get_headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

    async def _ensure_client(self) -> None:
        if self._async_client is not None:
            return
        try:
            from mistralai import MistralAsync
            self._async_client = MistralAsync(api_key=self._api_key)
        except ImportError:
            logger.warning("mistralai SDK not installed; using httpx fallback")

    async def generate(
        self,
        messages: List[Message],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[List[ToolDefinition]] = None,
        stop: Optional[List[str]] = None,
        system_prompt: Optional[str] = None,
        response_format: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ) -> ModelResponse:
        """Send a chat completion request to Mistral."""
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
        if response_format:
            request_body["response_format"] = response_format
        if kwargs.get("top_p") is not None:
            request_body["top_p"] = kwargs["top_p"]
        if kwargs.get("random_seed") is not None:
            request_body["random_seed"] = kwargs["random_seed"]
        if kwargs.get("safe_prompt") is not None:
            request_body["safe_prompt"] = kwargs["safe_prompt"]

        async def _do_request() -> Dict[str, Any]:
            await self._ensure_client()
            if self._async_client is not None:
                response = await self._async_client.chat.complete_async(**request_body)
                return _serialize_mistral_response(response)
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
        tool_calls_raw = message.get("tool_calls")

        tool_calls = None
        if tool_calls_raw:
            tool_calls = []
            for tc in tool_calls_raw:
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
            model=raw.get("model", self._model),
            provider="mistral",
            request_id=raw.get("id", str(uuid.uuid4())),
            latency_ms=latency,
            tool_calls=tool_calls,
            metadata={"safe_prompt": raw.get("safe_prompt")},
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
        """Stream a Mistral chat completion."""
        await self._ensure_client()
        converted = convert_messages(messages, system_prompt)

        request_body: Dict[str, Any] = {
            "model": self._model,
            "messages": converted,
            "temperature": temperature,
            "stream": True,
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
                stream = await self._async_client.chat.complete_async(**request_body)
                async for chunk in stream:
                    chunk_idx += 1
                    if not chunk.choices:
                        continue
                    choice = chunk.choices[0]
                    delta = choice.delta
                    yield StreamChunk(
                        delta_text=delta.content if delta.content else "",
                        delta_tool_calls=[
                            {
                                "index": tc.index,
                                "id": tc.id or "",
                                "name": tc.function.name if tc.function else "",
                                "arguments": tc.function.arguments if tc.function else "",
                            }
                            for tc in (delta.tool_calls or [])
                        ] if delta.tool_calls else None,
                        finish_reason=map_finish_reason(choice.finish_reason) if choice.finish_reason else None,
                        chunk_index=chunk_idx,
                    )
            else:
                # HTTP SSE fallback
                async for chunk in self._http_stream(request_body):
                    chunk_idx += 1
                    yield chunk
        except Exception as exc:
            self._record_error()
            await self._circuit_breaker.record_failure()
            raise

    async def count_tokens(self, text: str) -> int:
        """Count tokens (heuristic fallback)."""
        try:
            await self._ensure_client()
            if self._async_client is not None:
                result = await self._async_client.tokens.encode_async(text)
                return len(result.tokens)
        except Exception:
            pass
        return max(1, len(text) // 4)

    async def embed(
        self,
        texts: List[str],
        model: str = "mistral-embed",
        **kwargs: Any,
    ) -> List[List[float]]:
        """Generate embeddings for a list of texts."""
        await self._ensure_client()
        if self._async_client is not None:
            response = await self._async_client.embeddings.create_async(
                model=model,
                input=texts,
            )
            return [item.embedding for item in response.data]
        # HTTP fallback
        result = await self._http_request({
            "model": model,
            "input": texts,
        })
        return [item["embedding"] for item in result.get("data", [])]

    async def health_check(self) -> HealthStatus:
        """Verify connectivity to the Mistral API."""
        start = time.monotonic()
        try:
            await self._ensure_client()
            if self._async_client is not None:
                response = await self._async_client.chat.complete_async(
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
        input_rate = info.cost_per_1k_input_tokens
        output_rate = info.cost_per_1k_output_tokens
        return CostInfo(
            input_cost_usd=usage.prompt_tokens / 1000 * input_rate,
            output_cost_usd=usage.completion_tokens / 1000 * output_rate,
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
                raise RateLimitError(retry_after=retry_after, provider="mistral", model=self._model)
            if response.status_code in (401, 403):
                from .base import AuthenticationError
                raise AuthenticationError(provider="mistral", model=self._model)
            if response.status_code >= 500:
                from .base import ProviderUnavailableError
                raise ProviderUnavailableError(provider="mistral", model=self._model, status_code=response.status_code)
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
        return list(MISTRAL_MODELS.keys())

    @staticmethod
    def get_model_info(model_id: str) -> Optional[ModelInfo]:
        return MISTRAL_MODELS.get(model_id)


def _serialize_mistral_response(response: Any) -> Dict[str, Any]:
    """Convert Mistral SDK response to dict."""
    choices = []
    for choice in response.choices:
        msg = choice.message
        choice_dict: Dict[str, Any] = {
            "index": choice.index,
            "finish_reason": choice.finish_reason,
            "message": {
                "role": msg.role,
                "content": msg.content,
            },
        }
        if hasattr(msg, "tool_calls") and msg.tool_calls:
            choice_dict["message"]["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": tc.type,
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    },
                }
                for tc in msg.tool_calls
            ]
        choices.append(choice_dict)

    return {
        "id": response.id,
        "object": "chat.completion",
        "created": response.created,
        "model": response.model,
        "choices": choices,
        "usage": {
            "prompt_tokens": response.usage.prompt_tokens if response.usage else 0,
            "completion_tokens": response.usage.completion_tokens if response.usage else 0,
            "total_tokens": response.usage.total_tokens if response.usage else 0,
        },
        "safe_prompt": getattr(response, "safe_prompt", False),
    }


def create_mistral_provider(
    model: str = "mistral-large-latest",
    api_key: Optional[str] = None,
    **kwargs: Any,
) -> MistralProvider:
    """Factory to create a configured Mistral provider."""
    return MistralProvider(api_key=api_key, model=model, **kwargs)
