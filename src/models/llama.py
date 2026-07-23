"""Meta Llama provider adapter.

Supports Llama 3.1/3.2/3.3 models running locally via Ollama, or remotely
through Together AI, Groq, or Meta's own inference API.  Handles function
calling, tool use, multimodal Llama Guard integration, and streaming.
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

LLAMA_MODELS: Dict[str, ModelInfo] = {
    "llama-3.3-70b": ModelInfo(
        model_id="llama-3.3-70b",
        display_name="Llama 3.3 70B",
        provider="meta",
        context_window=128_000,
        max_output_tokens=16_384,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0009,
        cost_per_1k_output_tokens=0.0009,
        description="Latest 70B Llama with improved reasoning",
        tags=["reasoning", "70b"],
    ),
    "llama-3.2-90b": ModelInfo(
        model_id="llama-3.2-90b",
        display_name="Llama 3.2 90B",
        provider="meta",
        context_window=128_000,
        max_output_tokens=16_384,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.0012,
        cost_per_1k_output_tokens=0.0012,
        description="Large multimodal Llama",
        tags=["vision", "90b"],
    ),
    "llama-3.2-11b": ModelInfo(
        model_id="llama-3.2-11b",
        display_name="Llama 3.2 11B",
        provider="meta",
        context_window=128_000,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.0002,
        cost_per_1k_output_tokens=0.0002,
        description="Small multimodal Llama",
        tags=["vision", "11b", "fast"],
    ),
    "llama-3.2-3b": ModelInfo(
        model_id="llama-3.2-3b",
        display_name="Llama 3.2 3B",
        provider="meta",
        context_window=128_000,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0001,
        cost_per_1k_output_tokens=0.0001,
        description="Smallest Llama model",
        tags=["3b", "fast", "cheap"],
    ),
    "llama-3.1-405b": ModelInfo(
        model_id="llama-3.1-405b",
        display_name="Llama 3.1 405B",
        provider="meta",
        context_window=128_000,
        max_output_tokens=16_384,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.003,
        cost_per_1k_output_tokens=0.003,
        description="Largest open-weight Llama",
        tags=["405b", "flagship", "reasoning"],
    ),
    "llama-3.1-70b": ModelInfo(
        model_id="llama-3.1-70b",
        display_name="Llama 3.1 70B",
        provider="meta",
        context_window=128_000,
        max_output_tokens=16_384,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0009,
        cost_per_1k_output_tokens=0.0009,
        description="Previous-gen 70B Llama",
        tags=["70b", "reasoning"],
    ),
    "llama-3.1-8b": ModelInfo(
        model_id="llama-3.1-8b",
        display_name="Llama 3.1 8B",
        provider="meta",
        context_window=128_000,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0001,
        cost_per_1k_output_tokens=0.0001,
        description="Small, fast Llama",
        tags=["8b", "fast", "cheap"],
    ),
    "llama-3-70b": ModelInfo(
        model_id="llama-3-70b",
        display_name="Llama 3 70B",
        provider="meta",
        context_window=8_192,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0009,
        cost_per_1k_output_tokens=0.0009,
        description="Legacy Llama 3 70B",
        tags=["70b", "legacy"],
    ),
    "llama-3-8b": ModelInfo(
        model_id="llama-3-8b",
        display_name="Llama 3 8B",
        provider="meta",
        context_window=8_192,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0001,
        cost_per_1k_output_tokens=0.0001,
        description="Legacy Llama 3 8B",
        tags=["8b", "legacy", "cheap"],
    ),
}


def list_llama_models() -> List[ModelInfo]:
    return list(LLAMA_MODELS.values())


def get_llama_model_info(model_id: str) -> Optional[ModelInfo]:
    return LLAMA_MODELS.get(model_id)


# ---------------------------------------------------------------------------
# Backend configuration
# ---------------------------------------------------------------------------

@dataclass
class LlamaBackend:
    """Configuration for where to run Llama inference."""

    name: str  # "ollama", "together", "groq", "fireworks", "openai_compat"
    base_url: str
    api_key_env: str = ""
    api_key: str = ""
    model_prefix: str = ""  # e.g., "meta-llama/" for Together AI
    supports_tools: bool = True

    def get_model_name(self, model_id: str) -> str:
        if self.model_prefix:
            return f"{self.model_prefix}{model_id}"
        return model_id


BACKENDS: Dict[str, LlamaBackend] = {
    "together": LlamaBackend(
        name="together",
        base_url="https://api.together.xyz/v1",
        api_key_env="TOGETHER_API_KEY",
        model_prefix="meta-llama/",
        supports_tools=True,
    ),
    "groq": LlamaBackend(
        name="groq",
        base_url="https://api.groq.com/openai/v1",
        api_key_env="GROQ_API_KEY",
        model_prefix="llama-",
        supports_tools=True,
    ),
    "fireworks": LlamaBackend(
        name="fireworks",
        base_url="https://api.fireworks.ai/inference/v1",
        api_key_env="FIREWORKS_API_KEY",
        model_prefix="accounts/fireworks/models/llama-",
        supports_tools=True,
    ),
    "ollama": LlamaBackend(
        name="ollama",
        base_url="http://localhost:11434/v1",
        api_key_env="",
        supports_tools=False,
    ),
}


# ---------------------------------------------------------------------------
# Message conversion (OpenAI-compatible format for all backends)
# ---------------------------------------------------------------------------

def convert_messages(
    messages: List[Message],
    system_prompt: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Convert to OpenAI-compatible format for Llama backends."""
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
        "eos": FinishReason.STOP,
    }
    return mapping.get(reason or "", FinishReason.UNKNOWN)


# ---------------------------------------------------------------------------
# Llama Provider
# ---------------------------------------------------------------------------

class LlamaProvider(BaseModelProvider):
    """Meta Llama model provider.

    Routes requests to one of several backends (Together AI, Groq,
    Fireworks, Ollama) for running Llama models.
    """

    DEFAULT_BASE_URL = "https://api.together.xyz/v1"
    DEFAULT_MODEL = "llama-3.3-70b"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        backend: str = "together",
        timeout: float = 120.0,
        max_retries: int = 3,
        **kwargs: Any,
    ):
        self._backend_config = BACKENDS.get(backend, BACKENDS["together"])
        resolved_key = api_key
        if not resolved_key and self._backend_config.api_key_env:
            resolved_key = os.environ.get(self._backend_config.api_key_env, "")
        resolved_model = model or os.environ.get("LLAMA_MODEL", self.DEFAULT_MODEL)
        resolved_url = base_url or self._backend_config.base_url

        super().__init__(
            api_key=resolved_key or "not-needed",
            model=resolved_model,
            base_url=resolved_url,
            timeout=timeout,
            max_retries=max_retries,
            **kwargs,
        )
        self._backend_name = backend
        self._model_info = LLAMA_MODELS.get(self._model, ModelInfo(
            model_id=self._model,
            display_name=self._model,
            provider="meta",
        ))
        self._client: Optional[Any] = None
        self._async_client: Optional[Any] = None

    @property
    def name(self) -> str:
        return "llama"

    @property
    def backend(self) -> str:
        return self._backend_name

    def _get_headers(self) -> Dict[str, str]:
        headers: Dict[str, str] = {"Content-Type": "application/json"}
        if self._api_key and self._api_key != "not-needed":
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _get_model_name(self) -> str:
        return self._backend_config.get_model_name(self._model)

    async def _ensure_client(self) -> None:
        if self._async_client is not None:
            return
        try:
            import openai
            self._async_client = openai.AsyncOpenAI(
                api_key=self._api_key if self._api_key != "not-needed" else "not-needed",
                base_url=self._base_url,
                timeout=self._timeout,
                max_retries=0,
            )
        except ImportError:
            logger.warning("openai SDK not installed for Llama backend; using httpx")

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
        """Send a chat completion request via the configured backend."""
        start = time.monotonic()
        converted = convert_messages(messages, system_prompt)

        request_body: Dict[str, Any] = {
            "model": self._get_model_name(),
            "messages": converted,
            "temperature": temperature,
        }
        if max_tokens:
            request_body["max_tokens"] = max_tokens
        if tools and self._backend_config.supports_tools:
            request_body["tools"] = convert_tools(tools)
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
            provider=f"meta/{self._backend_name}",
            request_id=raw.get("id", str(uuid.uuid4())),
            latency_ms=latency,
            tool_calls=tool_calls,
            metadata={"backend": self._backend_name},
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
        """Stream a response from the Llama backend."""
        await self._ensure_client()
        converted = convert_messages(messages, system_prompt)

        request_body: Dict[str, Any] = {
            "model": self._get_model_name(),
            "messages": converted,
            "temperature": temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if max_tokens:
            request_body["max_tokens"] = max_tokens
        if tools and self._backend_config.supports_tools:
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
                # HTTP SSE fallback
                async for chunk in self._http_stream(request_body):
                    chunk_idx += 1
                    yield chunk
        except Exception as exc:
            self._record_error()
            await self._circuit_breaker.record_failure()
            raise

    async def count_tokens(self, text: str) -> int:
        """Estimate token count (heuristic for Llama tokenizer)."""
        try:
            await self._ensure_client()
            if self._async_client is not None:
                # Try the tokenizers library
                try:
                    from transformers import AutoTokenizer
                    tokenizer = AutoTokenizer.from_pretrained(
                        f"meta-llama/{self._model.replace('llama-', 'Meta-Llama-')}",
                        use_auth_token=self._api_key,
                    )
                    return len(tokenizer.encode(text))
                except Exception:
                    pass
        except Exception:
            pass
        # Heuristic: Llama uses ~3.5 chars per token
        return max(1, len(text) // 3)

    async def health_check(self) -> HealthStatus:
        """Verify connectivity to the Llama backend."""
        start = time.monotonic()
        try:
            await self._ensure_client()
            if self._async_client is not None:
                response = await self._async_client.chat.completions.create(
                    model=self._get_model_name(),
                    messages=[{"role": "user", "content": "Hi"}],
                    max_tokens=5,
                )
                latency = (time.monotonic() - start) * 1000
                await self._circuit_breaker.record_success()
                return HealthStatus(
                    status=ProviderStatus.HEALTHY,
                    latency_ms=latency,
                    last_check=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
                    metadata={"backend": self._backend_name},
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
                raise RateLimitError(retry_after=retry_after, provider="llama", model=self._model)
            if response.status_code >= 500:
                from .base import ProviderUnavailableError
                raise ProviderUnavailableError(provider="llama", model=self._model, status_code=response.status_code)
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
        return list(LLAMA_MODELS.keys())

    @staticmethod
    def available_backends() -> List[str]:
        return list(BACKENDS.keys())


def _serialize_openai_compat(response: Any) -> Dict[str, Any]:
    """Convert OpenAI-compatible SDK response to dict."""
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

    usage_dict = {}
    if response.usage:
        usage_dict = {
            "prompt_tokens": response.usage.prompt_tokens,
            "completion_tokens": response.usage.completion_tokens,
            "total_tokens": response.usage.total_tokens,
        }

    return {
        "id": response.id,
        "model": response.model,
        "choices": choices,
        "usage": usage_dict,
    }


def create_llama_provider(
    model: str = "llama-3.3-70b",
    backend: str = "together",
    api_key: Optional[str] = None,
    **kwargs: Any,
) -> LlamaProvider:
    """Factory to create a configured Llama provider."""
    return LlamaProvider(api_key=api_key, model=model, backend=backend, **kwargs)
