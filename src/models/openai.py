"""OpenAI GPT provider adapter.

Supports GPT-4o, GPT-4 Turbo, GPT-4, GPT-3.5 Turbo, and the o-series
reasoning models via the OpenAI Chat Completions API.  Handles function
calling, structured outputs, vision, and streaming.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Tuple, Union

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
    TokenLimitError,
    ToolDefinition,
    Usage,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Model metadata
# ---------------------------------------------------------------------------

OPENAI_MODELS: Dict[str, ModelInfo] = {
    "gpt-4o": ModelInfo(
        model_id="gpt-4o",
        display_name="GPT-4o",
        provider="openai",
        context_window=128_000,
        max_output_tokens=16_384,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.0025,
        cost_per_1k_output_tokens=0.01,
        description="Fastest, most affordable GPT-4 class model",
        tags=["flagship", "fast", "multimodal"],
    ),
    "gpt-4o-mini": ModelInfo(
        model_id="gpt-4o-mini",
        display_name="GPT-4o Mini",
        provider="openai",
        context_window=128_000,
        max_output_tokens=16_384,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.00015,
        cost_per_1k_output_tokens=0.0006,
        description="Affordable small model for simple tasks",
        tags=["fast", "cheap"],
    ),
    "gpt-4-turbo": ModelInfo(
        model_id="gpt-4-turbo",
        display_name="GPT-4 Turbo",
        provider="openai",
        context_window=128_000,
        max_output_tokens=4_096,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.01,
        cost_per_1k_output_tokens=0.03,
        description="GPT-4 with 128k context and vision",
        tags=["reasoning", "vision"],
    ),
    "gpt-4": ModelInfo(
        model_id="gpt-4",
        display_name="GPT-4",
        provider="openai",
        context_window=8_192,
        max_output_tokens=4_096,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.03,
        cost_per_1k_output_tokens=0.06,
        description="Original GPT-4 model",
        tags=["reasoning"],
    ),
    "gpt-3.5-turbo": ModelInfo(
        model_id="gpt-3.5-turbo",
        display_name="GPT-3.5 Turbo",
        provider="openai",
        context_window=16_385,
        max_output_tokens=4_096,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0005,
        cost_per_1k_output_tokens=0.0015,
        description="Fast, affordable legacy model",
        tags=["fast", "cheap", "legacy"],
    ),
    "o1": ModelInfo(
        model_id="o1",
        display_name="o1",
        provider="openai",
        context_window=200_000,
        max_output_tokens=100_000,
        supports_streaming=False,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.015,
        cost_per_1k_output_tokens=0.06,
        description="Reasoning model for complex problems",
        tags=["reasoning", "chain-of-thought"],
    ),
    "o1-mini": ModelInfo(
        model_id="o1-mini",
        display_name="o1 Mini",
        provider="openai",
        context_window=128_000,
        max_output_tokens=65_536,
        supports_streaming=False,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.003,
        cost_per_1k_output_tokens=0.012,
        description="Affordable reasoning model",
        tags=["reasoning", "cheap"],
    ),
    "o3-mini": ModelInfo(
        model_id="o3-mini",
        display_name="o3 Mini",
        provider="openai",
        context_window=200_000,
        max_output_tokens=100_000,
        supports_streaming=False,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.0011,
        cost_per_1k_output_tokens=0.0044,
        description="Cost-efficient reasoning model",
        tags=["reasoning", "cost-effective"],
    ),
}


def list_openai_models() -> List[ModelInfo]:
    return list(OPENAI_MODELS.values())


def get_openai_model_info(model_id: str) -> Optional[ModelInfo]:
    return OPENAI_MODELS.get(model_id)


# ---------------------------------------------------------------------------
# Message conversion
# ---------------------------------------------------------------------------

def convert_messages(
    messages: List[Message],
    system_prompt: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Convert internal messages to OpenAI chat format."""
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
            entry["content"] = _convert_content_parts(msg.content)

        if msg.name:
            entry["name"] = msg.name

        converted.append(entry)

    # Ensure first message is user or system (OpenAI requirement)
    if converted and converted[0]["role"] not in ("system", "user", "developer"):
        converted.insert(0, {"role": "user", "content": "[context]"})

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


def _convert_content_parts(content: Any) -> Any:
    """Convert content to OpenAI multi-modal format."""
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
                        "image_url": {"url": item.image_url, "detail": "auto"},
                    })
                elif item.type == ContentType.IMAGE_BASE64:
                    data_url = f"data:{item.mime_type or 'image/png'};base64,{item.image_data}"
                    parts.append({
                        "type": "image_url",
                        "image_url": {"url": data_url, "detail": "auto"},
                    })
            elif isinstance(item, dict):
                parts.append(item)
        return parts if len(parts) > 1 else (parts[0] if parts else "")
    return str(content)


def convert_tools(tools: List[ToolDefinition]) -> List[Dict[str, Any]]:
    """Convert ToolDefinitions to OpenAI function-calling format."""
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
                "strict": t.strict,
            },
        }
        for t in tools
    ]


def map_finish_reason(reason: Optional[str]) -> FinishReason:
    """Map OpenAI finish_reason to canonical enum."""
    mapping: Dict[str, FinishReason] = {
        "stop": FinishReason.STOP,
        "length": FinishReason.LENGTH,
        "tool_calls": FinishReason.TOOL_CALL,
        "function_call": FinishReason.TOOL_CALL,
        "content_filter": FinishReason.CONTENT_FILTER,
    }
    return mapping.get(reason or "", FinishReason.UNKNOWN)


# ---------------------------------------------------------------------------
# OpenAI Provider
# ---------------------------------------------------------------------------

class OpenAIProvider(BaseModelProvider):
    """OpenAI Chat Completions API provider.

    Covers the full range of GPT and o-series models with function calling,
    structured output, vision, and streaming support.
    """

    DEFAULT_BASE_URL = "https://api.openai.com/v1"
    DEFAULT_MODEL = "gpt-4o"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = 120.0,
        max_retries: int = 3,
        organization: Optional[str] = None,
        **kwargs: Any,
    ):
        resolved_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        if not resolved_key:
            raise ValueError(
                "OpenAI API key required. Set OPENAI_API_KEY or pass api_key."
            )
        resolved_model = model or os.environ.get("OPENAI_MODEL", self.DEFAULT_MODEL)
        super().__init__(
            api_key=resolved_key,
            model=resolved_model,
            base_url=base_url or self.DEFAULT_BASE_URL,
            timeout=timeout,
            max_retries=max_retries,
            **kwargs,
        )
        self._organization = organization or os.environ.get("OPENAI_ORG_ID")
        self._client: Optional[Any] = None
        self._async_client: Optional[Any] = None
        self._model_info = OPENAI_MODELS.get(self._model, ModelInfo(
            model_id=self._model,
            display_name=self._model,
            provider="openai",
        ))

    @property
    def name(self) -> str:
        return "openai"

    def _get_headers(self) -> Dict[str, str]:
        headers: Dict[str, str] = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        if self._organization:
            headers["OpenAI-Organization"] = self._organization
        return headers

    async def _ensure_client(self) -> None:
        if self._async_client is not None:
            return
        try:
            import openai
            kwargs: Dict[str, Any] = {
                "api_key": self._api_key,
                "timeout": self._timeout,
                "max_retries": 0,
            }
            if self._base_url:
                kwargs["base_url"] = self._base_url
            if self._organization:
                kwargs["organization"] = self._organization
            self._async_client = openai.AsyncOpenAI(**kwargs)
            self._client = openai.OpenAI(**kwargs)
        except ImportError:
            logger.warning("openai SDK not installed; using httpx fallback")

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
        """Send a chat completion request."""
        start = time.monotonic()
        converted = convert_messages(messages, system_prompt)

        request_body: Dict[str, Any] = {
            "model": self._model,
            "messages": converted,
        }

        # o-series models don't use temperature
        is_reasoning_model = self._model.startswith("o")
        if not is_reasoning_model:
            request_body["temperature"] = temperature

        if max_tokens:
            request_body["max_tokens"] = max_tokens
        if tools:
            request_body["tools"] = convert_tools(tools)
            if kwargs.get("tool_choice"):
                request_body["tool_choice"] = kwargs["tool_choice"]
            elif kwargs.get("parallel_tool_calls") is not None:
                request_body["parallel_tool_calls"] = kwargs["parallel_tool_calls"]
        if stop:
            request_body["stop"] = stop
        if response_format:
            request_body["response_format"] = response_format
        if kwargs.get("seed") is not None:
            request_body["seed"] = kwargs["seed"]
        if kwargs.get("logprobs") is not None:
            request_body["logprobs"] = kwargs["logprobs"]
            if kwargs.get("top_logprobs") is not None:
                request_body["top_logprobs"] = kwargs["top_logprobs"]
        if kwargs.get("presence_penalty") is not None:
            request_body["presence_penalty"] = kwargs["presence_penalty"]
        if kwargs.get("frequency_penalty") is not None:
            request_body["frequency_penalty"] = kwargs["frequency_penalty"]
        if kwargs.get("user"):
            request_body["user"] = kwargs["user"]
        if kwargs.get("reasoning_effort"):
            request_body["reasoning_effort"] = kwargs["reasoning_effort"]

        async def _do_request() -> Dict[str, Any]:
            await self._ensure_client()
            if self._async_client is not None:
                response = await self._async_client.chat.completions.create(**request_body)
                return _serialize_openai_response(response)
            return await self._http_request(request_body)

        raw = await self._retry(_do_request)
        latency = (time.monotonic() - start) * 1000

        raw_usage = raw.get("usage", {})
        usage = Usage(
            prompt_tokens=raw_usage.get("prompt_tokens", 0),
            completion_tokens=raw_usage.get("completion_tokens", 0),
            total_tokens=raw_usage.get("total_tokens", 0),
            cached_tokens=raw_usage.get("prompt_tokens_details", {}).get("cached_tokens", 0),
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
                    "id": tc.get("id", ""),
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
            provider="openai",
            request_id=raw.get("id", str(uuid.uuid4())),
            latency_ms=latency,
            tool_calls=tool_calls,
            metadata={
                "system_fingerprint": raw.get("system_fingerprint"),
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
        """Stream a chat completion response."""
        await self._ensure_client()
        converted = convert_messages(messages, system_prompt)

        request_body: Dict[str, Any] = {
            "model": self._model,
            "messages": converted,
            "stream": True,
            "stream_options": {"include_usage": True},
        }

        is_reasoning_model = self._model.startswith("o")
        if not is_reasoning_model:
            request_body["temperature"] = temperature
        if max_tokens:
            request_body["max_tokens"] = max_tokens
        if tools:
            request_body["tools"] = convert_tools(tools)
            if kwargs.get("tool_choice"):
                request_body["tool_choice"] = kwargs["tool_choice"]
        if stop:
            request_body["stop"] = stop

        chunk_idx = 0
        try:
            if self._async_client is not None:
                stream = await self._async_client.chat.completions.create(**request_body)
                async for chunk in stream:
                    chunk_idx += 1
                    if not chunk.choices and chunk.usage:
                        # Final usage chunk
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
                        tool_calls_delta = []
                        for tc_delta in delta.tool_calls:
                            fn = tc_delta.function
                            args_chunk = fn.arguments if fn and fn.arguments else ""
                            tool_calls_delta.append({
                                "index": tc_delta.index,
                                "id": tc_delta.id or "",
                                "name": fn.name if fn else "",
                                "arguments": args_chunk,
                            })
                    finish = (
                        map_finish_reason(choice.finish_reason)
                        if choice.finish_reason
                        else None
                    )
                    yield StreamChunk(
                        delta_text=text,
                        delta_tool_calls=tool_calls_delta,
                        finish_reason=finish,
                        chunk_index=chunk_idx,
                    )
            else:
                # HTTP fallback: manually parse SSE
                async for chunk in self._http_stream(request_body):
                    chunk_idx += 1
                    yield chunk
        except Exception as exc:
            self._record_error()
            await self._circuit_breaker.record_failure()
            raise

    async def count_tokens(self, text: str) -> int:
        """Count tokens using tiktoken for accurate OpenAI tokenization."""
        try:
            import tiktoken
            enc = tiktoken.encoding_for_model(self._model)
            return len(enc.encode(text))
        except Exception:
            # Fallback heuristic
            return max(1, len(text) // 4)

    async def embed(
        self,
        texts: List[str],
        model: str = "text-embedding-3-small",
        **kwargs: Any,
    ) -> List[List[float]]:
        """Generate embeddings for a list of texts."""
        await self._ensure_client()
        if self._async_client is not None:
            response = await self._async_client.embeddings.create(
                model=model,
                input=texts,
                **kwargs,
            )
            return [item.embedding for item in response.data]
        # HTTP fallback
        result = await self._http_request({
            "model": model,
            "input": texts,
        })
        return [item["embedding"] for item in result.get("data", [])]

    async def health_check(self) -> HealthStatus:
        """Verify connectivity to the OpenAI API."""
        start = time.monotonic()
        try:
            await self._ensure_client()
            if self._async_client is not None:
                models = await self._async_client.models.list()
                latency = (time.monotonic() - start) * 1000
                await self._circuit_breaker.record_success()
                return HealthStatus(
                    status=ProviderStatus.HEALTHY,
                    latency_ms=latency,
                    last_check=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
                    metadata={"models_available": len(list(models.data))[:10]},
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
        """Compute USD cost from token counts."""
        info = self._model_info
        input_rate = info.cost_per_1k_input_tokens
        output_rate = info.cost_per_1k_output_tokens
        cached_rate = input_rate * 0.5  # 50% discount for cached tokens
        return CostInfo(
            input_cost_usd=(usage.prompt_tokens - usage.cached_tokens) / 1000 * input_rate,
            output_cost_usd=usage.completion_tokens / 1000 * output_rate,
            cached_input_cost_usd=usage.cached_tokens / 1000 * cached_rate,
        )

    def _compute_cost(self, usage: Usage) -> CostInfo:
        return self.estimate_cost(usage)

    async def _http_request(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """HTTP fallback when SDK is not available."""
        try:
            import httpx
        except ImportError:
            raise ImportError("Either openai SDK or httpx is required")

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(
                f"{self._base_url}/chat/completions",
                headers=self._get_headers(),
                json=body,
            )
            if response.status_code == 429:
                retry_after = float(response.headers.get("retry-after", "5"))
                raise RateLimitError(
                    retry_after=retry_after,
                    provider="openai",
                    model=self._model,
                )
            if response.status_code in (401, 403):
                from .base import AuthenticationError
                raise AuthenticationError(provider="openai", model=self._model)
            if response.status_code == 400:
                raise InvalidRequestError(
                    message=response.text[:500],
                    provider="openai",
                    model=self._model,
                    status_code=400,
                )
            if response.status_code >= 500:
                from .base import ProviderUnavailableError
                raise ProviderUnavailableError(
                    provider="openai",
                    model=self._model,
                    status_code=response.status_code,
                )
            response.raise_for_status()
            return response.json()

    async def _http_stream(self, body: Dict[str, Any]) -> AsyncIterator[StreamChunk]:
        """Parse SSE stream from OpenAI via httpx."""
        try:
            import httpx
        except ImportError:
            raise ImportError("httpx is required for streaming fallback")

        chunk_idx = 0
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            async with client.stream(
                "POST",
                f"{self._base_url}/chat/completions",
                headers=self._get_headers(),
                json=body,
            ) as response:
                response.raise_for_status()
                buffer = ""
                async for raw_line in response.aiter_lines():
                    if not raw_line.startswith("data: "):
                        continue
                    data_str = raw_line[6:]
                    if data_str.strip() == "[DONE]":
                        yield StreamChunk(delta_text="", finish_reason=FinishReason.STOP, chunk_index=chunk_idx)
                        break
                    try:
                        data = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    chunk_idx += 1
                    if "usage" in data and not data.get("choices"):
                        yield StreamChunk(
                            delta_text="",
                            usage=Usage(
                                prompt_tokens=data["usage"].get("prompt_tokens", 0),
                                completion_tokens=data["usage"].get("completion_tokens", 0),
                                total_tokens=data["usage"].get("total_tokens", 0),
                            ),
                            chunk_index=chunk_idx,
                        )
                        continue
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
        return list(OPENAI_MODELS.keys())

    @staticmethod
    def get_model_info(model_id: str) -> Optional[ModelInfo]:
        return OPENAI_MODELS.get(model_id)


def _serialize_openai_response(response: Any) -> Dict[str, Any]:
    """Convert OpenAI SDK ChatCompletion to plain dict."""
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
        if msg.tool_calls:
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

    usage_dict: Dict[str, Any] = {}
    if response.usage:
        usage_dict = {
            "prompt_tokens": response.usage.prompt_tokens,
            "completion_tokens": response.usage.completion_tokens,
            "total_tokens": response.usage.total_tokens,
            "prompt_tokens_details": getattr(response.usage, "prompt_tokens_details", None) or {},
            "completion_tokens_details": getattr(response.usage, "completion_tokens_details", None) or {},
        }

    return {
        "id": response.id,
        "object": response.object,
        "created": response.created,
        "model": response.model,
        "choices": choices,
        "usage": usage_dict,
        "system_fingerprint": getattr(response, "system_fingerprint", None),
    }


def create_openai_provider(
    model: str = "gpt-4o",
    api_key: Optional[str] = None,
    **kwargs: Any,
) -> OpenAIProvider:
    """Factory to create a configured OpenAI provider."""
    return OpenAIProvider(api_key=api_key, model=model, **kwargs)
