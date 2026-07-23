"""xAI Grok provider adapter.

Supports Grok-1, Grok-1.5, Grok-2, and Grok-2 Vision via the xAI API.
Handles real-time data access, function calling, and streaming.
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

GROK_MODELS: Dict[str, ModelInfo] = {
    "grok-2": ModelInfo(
        model_id="grok-2",
        display_name="Grok-2",
        provider="xai",
        context_window=131_072,
        max_output_tokens=16_384,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.003,
        cost_per_1k_output_tokens=0.015,
        description="Most capable Grok model with real-time data",
        tags=["flagship", "realtime", "vision"],
    ),
    "grok-2-vision": ModelInfo(
        model_id="grok-2-vision",
        display_name="Grok-2 Vision",
        provider="xai",
        context_window=131_072,
        max_output_tokens=16_384,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.003,
        cost_per_1k_output_tokens=0.015,
        description="Grok-2 with enhanced vision capabilities",
        tags=["vision", "multimodal"],
    ),
    "grok-1.5": ModelInfo(
        model_id="grok-1.5",
        display_name="Grok-1.5",
        provider="xai",
        context_window=16_384,
        max_output_tokens=16_384,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0005,
        cost_per_1k_output_tokens=0.0015,
        description="Previous-gen Grok model",
        tags=["legacy"],
    ),
    "grok-1": ModelInfo(
        model_id="grok-1",
        display_name="Grok-1",
        provider="xai",
        context_window=8_192,
        max_output_tokens=4_096,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0005,
        cost_per_1k_output_tokens=0.0015,
        description="Original Grok model",
        tags=["legacy"],
    ),
}


def list_grok_models() -> List[ModelInfo]:
    return list(GROK_MODELS.values())


def get_grok_model_info(model_id: str) -> Optional[ModelInfo]:
    return GROK_MODELS.get(model_id)


# ---------------------------------------------------------------------------
# Message conversion (OpenAI-compatible)
# ---------------------------------------------------------------------------

def convert_messages(
    messages: List[Message],
    system_prompt: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Convert internal messages to xAI (OpenAI-compatible) format."""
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

    # Ensure starts with user
    non_system = [m for m in converted if m["role"] != "system"]
    if non_system and non_system[0]["role"] != "user":
        idx = next(i for i, m in enumerate(converted) if m["role"] != "system")
        converted.insert(idx, {"role": "user", "content": "[context]"})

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
                    parts.append({"type": "image_url", "image_url": {"url": data_url}})
            elif isinstance(item, dict):
                parts.append(item)
        return parts if parts else ""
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
        "content_filter": FinishReason.CONTENT_FILTER,
    }
    return mapping.get(reason or "", FinishReason.UNKNOWN)


# ---------------------------------------------------------------------------
# Grok Provider
# ---------------------------------------------------------------------------

class GrokProvider(BaseModelProvider):
    """xAI Grok API provider.

    Supports Grok-1, Grok-1.5, and Grok-2 with real-time data access,
    vision capabilities, function calling, and streaming.
    """

    DEFAULT_BASE_URL = "https://api.x.ai/v1"
    DEFAULT_MODEL = "grok-2"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = 120.0,
        max_retries: int = 3,
        **kwargs: Any,
    ):
        resolved_key = api_key or os.environ.get("XAI_API_KEY", "")
        if not resolved_key:
            raise ValueError(
                "xAI API key required. Set XAI_API_KEY or pass api_key."
            )
        resolved_model = model or os.environ.get("GROK_MODEL", self.DEFAULT_MODEL)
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
        self._model_info = GROK_MODELS.get(self._model, ModelInfo(
            model_id=self._model,
            display_name=self._model,
            provider="xai",
        ))

    @property
    def name(self) -> str:
        return "xai"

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
            logger.warning("openai SDK not installed; using httpx for Grok")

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
        """Send a chat completion request to xAI."""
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
            provider="xai",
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
        """Stream a Grok chat completion."""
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
                    tool_calls_delta = None
                    if delta.tool_calls:
                        tool_calls_delta = [
                            {
                                "index": tc.index,
                                "id": tc.id or "",
                                "name": tc.function.name if tc.function else "",
                                "arguments": tc.function.arguments if tc.function else "",
                            }
                            for tc in delta.tool_calls
                        ]
                    yield StreamChunk(
                        delta_text=text,
                        delta_tool_calls=tool_calls_delta,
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

    async def count_tokens(self, text: str) -> int:
        """Estimate token count for Grok models."""
        try:
            await self._ensure_client()
            if self._client is not None:
                try:
                    import tiktoken
                    enc = tiktoken.encoding_for_model("gpt-4")
                    return len(enc.encode(text))
                except Exception:
                    pass
        except Exception:
            pass
        return max(1, len(text) // 4)

    async def health_check(self) -> HealthStatus:
        """Verify connectivity to the xAI API."""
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
                raise RateLimitError(retry_after=retry_after, provider="xai", model=self._model)
            if response.status_code >= 500:
                from .base import ProviderUnavailableError
                raise ProviderUnavailableError(provider="xai", model=self._model, status_code=response.status_code)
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
        return list(GROK_MODELS.keys())


def _serialize_openai_compat(response: Any) -> Dict[str, Any]:
    """Convert OpenAI-compatible SDK response to dict."""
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


def create_grok_provider(
    model: str = "grok-2",
    api_key: Optional[str] = None,
    **kwargs: Any,
) -> GrokProvider:
    """Factory to create a configured Grok provider."""
    return GrokProvider(api_key=api_key, model=model, **kwargs)
