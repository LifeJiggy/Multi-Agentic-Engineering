"""Alibaba Qwen provider adapter.

Supports Qwen-Turbo, Qwen-Plus, Qwen-Max, Qwen-Long, and Qwen-VL via
the DashScope API.  Handles multi-language prompts, tool calling,
multimodal content, and streaming.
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

QWEN_MODELS: Dict[str, ModelInfo] = {
    "qwen-max": ModelInfo(
        model_id="qwen-max",
        display_name="Qwen Max",
        provider="alibaba",
        context_window=32_768,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0004,
        cost_per_1k_output_tokens=0.0012,
        description="Most capable Qwen model",
        tags=["flagship", "reasoning"],
    ),
    "qwen-max-latest": ModelInfo(
        model_id="qwen-max-latest",
        display_name="Qwen Max Latest",
        provider="alibaba",
        context_window=32_768,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0004,
        cost_per_1k_output_tokens=0.0012,
        description="Latest Qwen Max snapshot",
        tags=["flagship", "latest"],
    ),
    "qwen-plus": ModelInfo(
        model_id="qwen-plus",
        display_name="Qwen Plus",
        provider="alibaba",
        context_window=131_072,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.00008,
        cost_per_1k_output_tokens=0.0002,
        description="Balanced Qwen model",
        tags=["balanced"],
    ),
    "qwen-turbo": ModelInfo(
        model_id="qwen-turbo",
        display_name="Qwen Turbo",
        provider="alibaba",
        context_window=131_072,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.00002,
        cost_per_1k_output_tokens=0.00006,
        description="Fast and affordable Qwen model",
        tags=["fast", "cheap"],
    ),
    "qwen-long": ModelInfo(
        model_id="qwen-long",
        display_name="Qwen Long",
        provider="alibaba",
        context_window=10_000_000,
        max_output_tokens=6_000,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        cost_per_1k_input_tokens=0.000005,
        cost_per_1k_output_tokens=0.00002,
        description="Extremely long context window",
        tags=["long-context", "cheap"],
    ),
    "qwen-vl-max": ModelInfo(
        model_id="qwen-vl-max",
        display_name="Qwen VL Max",
        provider="alibaba",
        context_window=32_768,
        max_output_tokens=4_096,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=True,
        cost_per_1k_input_tokens=0.0002,
        cost_per_1k_output_tokens=0.0006,
        description="Multimodal Qwen with vision",
        tags=["vision", "multimodal"],
    ),
    "qwen-vl-plus": ModelInfo(
        model_id="qwen-vl-plus",
        display_name="Qwen VL Plus",
        provider="alibaba",
        context_window=131_072,
        max_output_tokens=4_096,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=True,
        cost_per_1k_input_tokens=0.00008,
        cost_per_1k_output_tokens=0.0002,
        description="Affordable vision Qwen",
        tags=["vision", "cheap"],
    ),
    "qwen-coder-plus": ModelInfo(
        model_id="qwen-coder-plus",
        display_name="Qwen Coder Plus",
        provider="alibaba",
        context_window=131_072,
        max_output_tokens=16_384,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.00008,
        cost_per_1k_output_tokens=0.0002,
        description="Specialized code model",
        tags=["code", "coder"],
    ),
}


def list_qwen_models() -> List[ModelInfo]:
    return list(QWEN_MODELS.values())


def get_qwen_model_info(model_id: str) -> Optional[ModelInfo]:
    return QWEN_MODELS.get(model_id)


# ---------------------------------------------------------------------------
# Message conversion (OpenAI-compatible for DashScope)
# ---------------------------------------------------------------------------

def convert_messages(
    messages: List[Message],
    system_prompt: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Convert to Qwen (OpenAI-compatible) format."""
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
        "null": FinishReason.STOP,
    }
    return mapping.get(reason or "", FinishReason.UNKNOWN)


# ---------------------------------------------------------------------------
# Qwen Provider
# ---------------------------------------------------------------------------

class QwenProvider(BaseModelProvider):
    """Alibaba Qwen / DashScope API provider.

    Supports Qwen-Turbo, Qwen-Plus, Qwen-Max, Qwen-Long, and Qwen-VL
    with tool calling, multimodal content, and streaming.
    """

    DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    DEFAULT_MODEL = "qwen-max"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = 120.0,
        max_retries: int = 3,
        **kwargs: Any,
    ):
        resolved_key = api_key or os.environ.get("DASHSCOPE_API_KEY", "")
        if not resolved_key:
            raise ValueError(
                "DashScope API key required. Set DASHSCOPE_API_KEY or pass api_key."
            )
        resolved_model = model or os.environ.get("QWEN_MODEL", self.DEFAULT_MODEL)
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
        self._model_info = QWEN_MODELS.get(self._model, ModelInfo(
            model_id=self._model,
            display_name=self._model,
            provider="alibaba",
        ))

    @property
    def name(self) -> str:
        return "alibaba"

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
            logger.warning("openai SDK not installed; using httpx for Qwen")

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
        """Send a chat completion request to Qwen."""
        start = time.monotonic()
        converted = convert_messages(messages, system_prompt)

        request_body: Dict[str, Any] = {
            "model": self._model,
            "messages": converted,
            "temperature": temperature,
        }
        if max_tokens:
            request_body["max_tokens"] = max_tokens
        if tools and self._model in ("qwen-max", "qwen-plus", "qwen-turbo", "qwen-coder-plus"):
            request_body["tools"] = convert_tools(tools)
            if kwargs.get("tool_choice"):
                request_body["tool_choice"] = kwargs["tool_choice"]
        if stop:
            request_body["stop"] = stop
        if kwargs.get("top_p") is not None:
            request_body["top_p"] = kwargs["top_p"]
        if kwargs.get("seed") is not None:
            request_body["seed"] = kwargs["seed"]
        if kwargs.get("response_format"):
            request_body["response_format"] = kwargs["response_format"]
        if kwargs.get("enable_search") is not None:
            request_body["enable_search"] = kwargs["enable_search"]
        if kwargs.get("plugins"):
            request_body["plugins"] = kwargs["plugins"]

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
            provider="alibaba",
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
        """Stream a Qwen chat completion."""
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
        if tools and self._model in ("qwen-max", "qwen-plus", "qwen-turbo", "qwen-coder-plus"):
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
        """Estimate token count for Qwen models."""
        # Qwen uses a similar tokenizer; ~3.5 chars per token for CJK
        return max(1, len(text) // 3)

    async def health_check(self) -> HealthStatus:
        """Verify connectivity to the DashScope API."""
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
                raise RateLimitError(retry_after=retry_after, provider="alibaba", model=self._model)
            if response.status_code >= 500:
                from .base import ProviderUnavailableError
                raise ProviderUnavailableError(provider="alibaba", model=self._model, status_code=response.status_code)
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
        return list(QWEN_MODELS.keys())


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


def create_qwen_provider(
    model: str = "qwen-max",
    api_key: Optional[str] = None,
    **kwargs: Any,
) -> QwenProvider:
    """Factory to create a configured Qwen provider."""
    return QwenProvider(api_key=api_key, model=model, **kwargs)
