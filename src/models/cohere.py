"""Cohere provider adapter.

Supports Command R+, Command R, Command, Embed v3, and Rerank via the
Cohere API.  Handles chat, tool use, grounding with citations, and
embedding generation.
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

COHERE_MODELS: Dict[str, ModelInfo] = {
    "command-r-plus-08-2024": ModelInfo(
        model_id="command-r-plus-08-2024",
        display_name="Command R+ (Aug 2024)",
        provider="cohere",
        context_window=128_000,
        max_output_tokens=4_096,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.003,
        cost_per_1k_output_tokens=0.015,
        description="Most capable Cohere model with RAG and tool use",
        tags=["flagship", "rag", "tools"],
    ),
    "command-r-plus": ModelInfo(
        model_id="command-r-plus",
        display_name="Command R+",
        provider="cohere",
        context_window=128_000,
        max_output_tokens=4_096,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.003,
        cost_per_1k_output_tokens=0.015,
        description="Latest Command R+",
        tags=["flagship", "rag", "tools"],
    ),
    "command-r-08-2024": ModelInfo(
        model_id="command-r-08-2024",
        display_name="Command R (Aug 2024)",
        provider="cohere",
        context_window=128_000,
        max_output_tokens=4_096,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.00015,
        cost_per_1k_output_tokens=0.0006,
        description="Balanced Cohere model",
        tags=["balanced"],
    ),
    "command-r": ModelInfo(
        model_id="command-r",
        display_name="Command R",
        provider="cohere",
        context_window=128_000,
        max_output_tokens=4_096,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.00015,
        cost_per_1k_output_tokens=0.0006,
        description="Latest Command R",
        tags=["balanced"],
    ),
    "command": ModelInfo(
        model_id="command",
        display_name="Command",
        provider="cohere",
        context_window=4_096,
        max_output_tokens=4_096,
        supports_streaming=True,
        supports_tool_use=False,
        supports_vision=False,
        cost_per_1k_input_tokens=0.00015,
        cost_per_1k_output_tokens=0.0006,
        description="Legacy Command model",
        tags=["legacy"],
    ),
    "embed-english-v3.0": ModelInfo(
        model_id="embed-english-v3.0",
        display_name="Embed English v3.0",
        provider="cohere",
        context_window=512,
        max_output_tokens=0,
        supports_streaming=False,
        supports_tool_use=False,
        supports_embeddings=True,
        cost_per_1k_input_tokens=0.0001,
        cost_per_1k_output_tokens=0.0,
        description="English embedding model",
        tags=["embeddings", "english"],
    ),
    "embed-multilingual-v3.0": ModelInfo(
        model_id="embed-multilingual-v3.0",
        display_name="Embed Multilingual v3.0",
        provider="cohere",
        context_window=512,
        max_output_tokens=0,
        supports_streaming=False,
        supports_tool_use=False,
        supports_embeddings=True,
        cost_per_1k_input_tokens=0.0001,
        cost_per_1k_output_tokens=0.0,
        description="Multilingual embedding model",
        tags=["embeddings", "multilingual"],
    ),
}


def list_cohere_models() -> List[ModelInfo]:
    return list(COHERE_MODELS.values())


def get_cohere_model_info(model_id: str) -> Optional[ModelInfo]:
    return COHERE_MODELS.get(model_id)


# ---------------------------------------------------------------------------
# Message conversion
# ---------------------------------------------------------------------------

def convert_messages(
    messages: List[Message],
    system_prompt: Optional[str] = None,
) -> Tuple[Optional[str], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Convert to Cohere chat format.

    Returns (system_message, chat_history, current_message).
    """
    chat_history: List[Dict[str, Any]] = []
    system_text = system_prompt
    current_message = ""

    for msg in messages:
        if msg.role == Role.SYSTEM:
            if system_text is None:
                system_text = _extract_text(msg.content)
            else:
                system_text += "\n\n" + _extract_text(msg.content)
            continue

        role = "CHATBOT" if msg.role == Role.ASSISTANT else "USER"
        message_text = _extract_text(msg.content)

        if role == "CHATBOT":
            chat_history.append({
                "role": "CHATBOT",
                "message": message_text,
            })
        elif msg.tool_call_id and msg.role == Role.TOOL:
            # Tool results become user messages in Cohere
            tool_result_text = json.dumps({
                "tool_name": msg.metadata.get("tool_name", "unknown"),
                "result": message_text,
            }) if msg.metadata else message_text
            chat_history.append({
                "role": "TOOL",
                "tool_call_id": msg.tool_call_id,
                "content": tool_result_text,
            })
        else:
            # Last user message becomes current_message
            if chat_history and chat_history[-1].get("role") == "USER":
                # Merge consecutive user messages
                chat_history[-1]["message"] += "\n\n" + message_text
            else:
                chat_history.append({
                    "role": "USER",
                    "message": message_text,
                })

    # Extract the last user message as current_message
    if chat_history and chat_history[-1]["role"] == "USER":
        current_message = chat_history.pop()["message"]

    return system_text, chat_history, current_message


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
    """Convert ToolDefinitions to Cohere tool format."""
    return [
        {
            "name": t.name,
            "description": t.description,
            "parameter_definitions": {
                k: {
                    "type": _map_type(v.get("type", "string")),
                    "description": v.get("description", ""),
                    "required": k in t.required,
                }
                for k, v in t.parameters.items()
            },
        }
        for t in tools
    ]


def _map_type(schema_type: str) -> str:
    mapping = {
        "string": "str",
        "integer": "int",
        "number": "float",
        "boolean": "bool",
        "array": "list",
        "object": "dict",
    }
    return mapping.get(schema_type, "str")


def map_finish_reason(reason: Optional[str]) -> FinishReason:
    mapping: Dict[str, FinishReason] = {
        "COMPLETE": FinishReason.STOP,
        "STOP_SEQUENCE": FinishReason.STOP,
        "MAX_TOKENS": FinishReason.LENGTH,
        "ERROR": FinishReason.ERROR,
    }
    return mapping.get(reason or "", FinishReason.UNKNOWN)


# ---------------------------------------------------------------------------
# Cohere Provider
# ---------------------------------------------------------------------------

class CohereProvider(BaseModelProvider):
    """Cohere API provider.

    Supports Command R+, Command R, and Command models with chat,
    tool use, grounding/citations, and embedding generation.
    """

    DEFAULT_BASE_URL = "https://api.cohere.com/v2"
    DEFAULT_MODEL = "command-r-plus"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = 120.0,
        max_retries: int = 3,
        **kwargs: Any,
    ):
        resolved_key = api_key or os.environ.get("COHERE_API_KEY", "")
        if not resolved_key:
            raise ValueError(
                "Cohere API key required. Set COHERE_API_KEY or pass api_key."
            )
        resolved_model = model or os.environ.get("COHERE_MODEL", self.DEFAULT_MODEL)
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
        self._model_info = COHERE_MODELS.get(self._model, ModelInfo(
            model_id=self._model,
            display_name=self._model,
            provider="cohere",
        ))

    @property
    def name(self) -> str:
        return "cohere"

    def _get_headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "Cohere-Version": "2024-10-22",
        }

    async def _ensure_client(self) -> None:
        if self._async_client is not None:
            return
        try:
            import cohere
            self._async_client = cohere.AsyncClientV2(api_key=self._api_key)
            self._client = cohere.ClientV2(api_key=self._api_key)
        except ImportError:
            logger.warning("cohere SDK not installed; using httpx")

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
        """Send a chat request to Cohere."""
        start = time.monotonic()
        system_text, chat_history, current_message = convert_messages(messages, system_prompt)

        # Use v2 chat endpoint
        request_body: Dict[str, Any] = {
            "model": self._model,
            "messages": [],
            "temperature": temperature,
        }

        # Build messages array for v2 API
        if system_text:
            request_body["messages"].append({
                "role": "system",
                "content": system_text,
            })
        for entry in chat_history:
            role = "assistant" if entry["role"] == "CHATBOT" else "user"
            request_body["messages"].append({
                "role": role,
                "content": entry.get("message", entry.get("content", "")),
            })
        if current_message:
            request_body["messages"].append({
                "role": "user",
                "content": current_message,
            })

        if max_tokens:
            request_body["max_tokens"] = max_tokens
        if tools:
            request_body["tools"] = convert_tools(tools)
        if stop:
            request_body["stop_sequences"] = stop
        if kwargs.get("p") is not None:
            request_body["p"] = kwargs["p"]
        if kwargs.get("k") is not None:
            request_body["k"] = kwargs["k"]
        if kwargs.get("seed") is not None:
            request_body["seed"] = kwargs["seed"]

        async def _do_request() -> Dict[str, Any]:
            await self._ensure_client()
            if self._async_client is not None:
                response = await self._async_client.chat(**request_body)
                return self._serialize_v2_response(response)
            return await self._http_request(request_body)

        raw = await self._retry(_do_request)
        latency = (time.monotonic() - start) * 1000

        message = raw.get("message", {})
        content_blocks = message.get("content", [])
        text_parts = [b.get("text", "") for b in content_blocks if b.get("type") == "text"]

        tool_calls_raw = raw.get("tool_calls", [])
        tool_calls = None
        if tool_calls_raw:
            tool_calls = [
                {
                    "id": tc.get("id", str(uuid.uuid4())),
                    "name": tc.get("function", {}).get("name", ""),
                    "arguments": tc.get("function", {}).get("arguments", {}),
                    "type": "function",
                }
                for tc in tool_calls_raw
            ]

        usage = Usage(
            prompt_tokens=raw.get("usage", {}).get("tokens", {}).get("input_tokens", 0),
            completion_tokens=raw.get("usage", {}).get("tokens", {}).get("output_tokens", 0),
            total_tokens=(
                raw.get("usage", {}).get("tokens", {}).get("input_tokens", 0)
                + raw.get("usage", {}).get("tokens", {}).get("output_tokens", 0)
            ),
        )

        response = ModelResponse(
            content="\n".join(text_parts),
            finish_reason=map_finish_reason(raw.get("stop_reason")),
            usage=usage,
            cost=self._compute_cost(usage),
            model=self._model,
            provider="cohere",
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
        """Stream a Cohere chat response."""
        await self._ensure_client()
        system_text, chat_history, current_message = convert_messages(messages, system_prompt)

        request_body: Dict[str, Any] = {
            "model": self._model,
            "messages": [],
            "temperature": temperature,
        }
        if system_text:
            request_body["messages"].append({"role": "system", "content": system_text})
        for entry in chat_history:
            role = "assistant" if entry["role"] == "CHATBOT" else "user"
            request_body["messages"].append({
                "role": role,
                "content": entry.get("message", entry.get("content", "")),
            })
        if current_message:
            request_body["messages"].append({"role": "user", "content": current_message})
        if max_tokens:
            request_body["max_tokens"] = max_tokens
        if tools:
            request_body["tools"] = convert_tools(tools)
        if stop:
            request_body["stop_sequences"] = stop

        chunk_idx = 0
        try:
            if self._async_client is not None:
                stream = self._async_client.chat_stream(**request_body)
                async for event in stream:
                    chunk_idx += 1
                    if event.type == "content-delta":
                        delta = event.delta
                        yield StreamChunk(
                            delta_text=getattr(delta, "message", {}).get("content", {}).get("text", ""),
                            chunk_index=chunk_idx,
                        )
                    elif event.type == "message-end":
                        usage_data = getattr(event, "delta", {})
                        yield StreamChunk(
                            delta_text="",
                            finish_reason=FinishReason.STOP,
                            usage=Usage(
                                prompt_tokens=getattr(usage_data, "usage", {}).get("tokens", {}).get("input_tokens", 0),
                                completion_tokens=getattr(usage_data, "usage", {}).get("tokens", {}).get("output_tokens", 0),
                            ),
                            chunk_index=chunk_idx,
                        )
            else:
                # Fallback
                response = await self.generate(
                    messages, temperature, max_tokens, tools, stop,
                    system_prompt=system_prompt, **kwargs,
                )
                yield StreamChunk(
                    delta_text=response.content,
                    finish_reason=response.finish_reason,
                    usage=response.usage,
                    chunk_index=0,
                )
        except Exception as exc:
            self._record_error()
            await self._circuit_breaker.record_failure()
            raise

    async def embed(
        self,
        texts: List[str],
        input_type: str = "search_document",
        **kwargs: Any,
    ) -> List[List[float]]:
        """Generate embeddings using Cohere Embed."""
        await self._ensure_client()
        if self._async_client is not None:
            model = kwargs.get("model", "embed-english-v3.0")
            response = await self._async_client.embed(
                texts=texts,
                model=model,
                input_type=input_type,
                embedding_types=["float"],
            )
            return response.embeddings.float_
        # HTTP fallback
        result = await self._http_request({
            "model": kwargs.get("model", "embed-english-v3.0"),
            "texts": texts,
            "input_type": input_type,
            "embedding_types": ["float"],
        })
        return result.get("embeddings", {}).get("float", [])

    async def count_tokens(self, text: str) -> int:
        """Estimate token count for Cohere models."""
        # Cohere uses BPE tokenizer, ~4 chars per token
        return max(1, len(text) // 4)

    async def health_check(self) -> HealthStatus:
        """Verify connectivity to the Cohere API."""
        start = time.monotonic()
        try:
            await self._ensure_client()
            if self._async_client is not None:
                response = await self._async_client.chat(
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
                f"{self._base_url}/chat",
                headers=self._get_headers(),
                json=body,
            )
            if response.status_code == 429:
                retry_after = float(response.headers.get("retry-after", "5"))
                raise RateLimitError(retry_after=retry_after, provider="cohere", model=self._model)
            if response.status_code >= 500:
                from .base import ProviderUnavailableError
                raise ProviderUnavailableError(provider="cohere", model=self._model, status_code=response.status_code)
            response.raise_for_status()
            return response.json()

    def _serialize_v2_response(self, response: Any) -> Dict[str, Any]:
        """Serialize Cohere v2 SDK response."""
        message_data = {"role": "assistant", "content": []}
        if hasattr(response, "message") and response.message:
            msg = response.message
            if hasattr(msg, "content") and msg.content:
                for block in msg.content:
                    if hasattr(block, "type"):
                        block_dict = {"type": block.type}
                        if block.type == "text" and hasattr(block, "text"):
                            block_dict["text"] = block.text
                        message_data["content"].append(block_dict)

        tool_calls_data = []
        if hasattr(response, "message") and response.message and hasattr(response.message, "tool_calls"):
            for tc in response.message.tool_calls:
                tc_dict = {
                    "id": getattr(tc, "id", str(uuid.uuid4())),
                    "function": {
                        "name": tc.function.name if hasattr(tc, "function") else "",
                        "arguments": tc.function.arguments if hasattr(tc, "function") else {},
                    },
                }
                tool_calls_data.append(tc_dict)

        return {
            "id": getattr(response, "id", str(uuid.uuid4())),
            "message": message_data,
            "tool_calls": tool_calls_data,
            "finish_reason": getattr(response, "stop_reason", "COMPLETE"),
            "usage": {
                "tokens": {
                    "input_tokens": getattr(getattr(response, "usage", None), "tokens", type("", (), {"input_tokens": 0, "output_tokens": 0})()).input_tokens if hasattr(response, "usage") and hasattr(response.usage, "tokens") else 0,
                    "output_tokens": getattr(getattr(response, "usage", None), "tokens", type("", (), {"input_tokens": 0, "output_tokens": 0})()).output_tokens if hasattr(response, "usage") and hasattr(response.usage, "tokens") else 0,
                }
            },
        }

    @staticmethod
    def supported_models() -> List[str]:
        return list(COHERE_MODELS.keys())


def create_cohere_provider(
    model: str = "command-r-plus",
    api_key: Optional[str] = None,
    **kwargs: Any,
) -> CohereProvider:
    """Factory to create a configured Cohere provider."""
    return CohereProvider(api_key=api_key, model=model, **kwargs)
