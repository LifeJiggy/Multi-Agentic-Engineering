"""Anthropic Claude provider adapter.

Supports Claude 3 Opus, Claude 3.5 Sonnet, Claude 3 Haiku, and newer
releases via the Anthropic Messages API.  Handles system-prompt
separation, tool-use round-trips, vision payloads, and streaming.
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
    TokenLimitError,
    ToolDefinition,
    Usage,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Model registry constants
# ---------------------------------------------------------------------------

ANTHROPIC_MODELS: Dict[str, ModelInfo] = {
    "claude-3-opus-20240229": ModelInfo(
        model_id="claude-3-opus-20240229",
        display_name="Claude 3 Opus",
        provider="anthropic",
        context_window=200_000,
        max_output_tokens=4096,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.015,
        cost_per_1k_output_tokens=0.075,
        description="Most capable Claude model for complex tasks",
        tags=["flagship", "reasoning", "vision"],
    ),
    "claude-3-5-sonnet-20241022": ModelInfo(
        model_id="claude-3-5-sonnet-20241022",
        display_name="Claude 3.5 Sonnet",
        provider="anthropic",
        context_window=200_000,
        max_output_tokens=8192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.003,
        cost_per_1k_output_tokens=0.015,
        description="Best balance of speed and intelligence",
        tags=["balanced", "fast", "vision"],
    ),
    "claude-3-haiku-20240307": ModelInfo(
        model_id="claude-3-haiku-20240307",
        display_name="Claude 3 Haiku",
        provider="anthropic",
        context_window=200_000,
        max_output_tokens=4096,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.00025,
        cost_per_1k_output_tokens=0.00125,
        description="Fastest and most affordable Claude model",
        tags=["fast", "cheap"],
    ),
    "claude-3-5-haiku-20241022": ModelInfo(
        model_id="claude-3-5-haiku-20241022",
        display_name="Claude 3.5 Haiku",
        provider="anthropic",
        context_window=200_000,
        max_output_tokens=8192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.001,
        cost_per_1k_output_tokens=0.005,
        description="Fastest Claude with improved capability",
        tags=["fast", "cost-effective"],
    ),
    "claude-sonnet-4-20250514": ModelInfo(
        model_id="claude-sonnet-4-20250514",
        display_name="Claude Sonnet 4",
        provider="anthropic",
        context_window=200_000,
        max_output_tokens=16384,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.003,
        cost_per_1k_output_tokens=0.015,
        description="Latest Sonnet with extended output",
        tags=["latest", "balanced", "vision"],
    ),
    "claude-opus-4-20250514": ModelInfo(
        model_id="claude-opus-4-20250514",
        display_name="Claude Opus 4",
        provider="anthropic",
        context_window=200_000,
        max_output_tokens=32768,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.015,
        cost_per_1k_output_tokens=0.075,
        description="Most capable Claude model",
        tags=["flagship", "reasoning", "vision", "latest"],
    ),
}


def list_claude_models() -> List[ModelInfo]:
    return list(ANTHROPIC_MODELS.values())


def get_claude_model_info(model_id: str) -> Optional[ModelInfo]:
    return ANTHROPIC_MODELS.get(model_id)


# ---------------------------------------------------------------------------
# Anthropic message conversion
# ---------------------------------------------------------------------------

def convert_messages(
    messages: List[Message],
    system_prompt: Optional[str] = None,
) -> Tuple[Optional[str], List[Dict[str, Any]]]:
    """Convert internal messages to Anthropic API format.

    Returns (system_text, messages_list).
    """
    system_text = system_prompt or ""
    converted: List[Dict[str, Any]] = []

    for msg in messages:
        if msg.role == Role.SYSTEM:
            # Merge all system messages into the system block
            if system_text:
                system_text += "\n\n"
            if isinstance(msg.content, str):
                system_text += msg.content
            elif isinstance(msg.content, list):
                for part in msg.content:
                    if part.text:
                        system_text += part.text + "\n"
            continue

        role = "assistant" if msg.role == Role.ASSISTANT else "user"
        content = _convert_content(msg.content)
        entry: Dict[str, Any] = {"role": role, "content": content}

        if msg.tool_calls and msg.role == Role.ASSISTANT:
            # Anthropic expects tool_use blocks inline in assistant content
            tool_use_blocks: List[Dict[str, Any]] = []
            for tc in msg.tool_calls:
                tool_use_blocks.append({
                    "type": "tool_use",
                    "id": tc.get("id", str(uuid.uuid4())),
                    "name": tc.get("name", ""),
                    "input": tc.get("arguments", {}),
                })
            if isinstance(entry["content"], str):
                entry["content"] = [{"type": "text", "text": entry["content"]} + b for b in tool_use_blocks] if False else [
                    {"type": "text", "text": entry["content"]},
                    *tool_use_blocks,
                ]
            elif isinstance(entry["content"], list):
                entry["content"].extend(tool_use_blocks)

        if msg.tool_call_id and msg.role == Role.TOOL:
            # Tool results become user messages with tool_result blocks
            entry = {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": msg.tool_call_id,
                        "content": msg.content if isinstance(msg.content, str) else str(msg.content),
                    }
                ],
            }

        converted.append(entry)

    # Ensure conversation starts with user (Anthropic requirement)
    if converted and converted[0]["role"] != "user":
        converted.insert(0, {"role": "user", "content": [{"type": "text", "text": "[context]"}]})

    return system_text or None, converted


def _convert_content(content: Any) -> Any:
    """Normalize message content to Anthropic's expected shape."""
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
                        "type": "image",
                        "source": {
                            "type": "url",
                            "url": item.image_url or "",
                        },
                    })
                elif item.type == ContentType.IMAGE_BASE64:
                    parts.append({
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": item.mime_type or "image/png",
                            "data": item.image_data or "",
                        },
                    })
            elif isinstance(item, dict):
                parts.append(item)
            else:
                parts.append({"type": "text", "text": str(item)})
        return parts
    return str(content)


def convert_tools(tools: List[ToolDefinition]) -> List[Dict[str, Any]]:
    """Convert ToolDefinitions to Anthropic tool format."""
    result: List[Dict[str, Any]] = []
    for tool in tools:
        entry: Dict[str, Any] = {
            "name": tool.name,
            "description": tool.description,
            "input_schema": {
                "type": "object",
                "properties": tool.parameters,
                "required": tool.required,
            },
        }
        if tool.strict:
            entry["input_schema"]["additionalProperties"] = False
        result.append(entry)
    return result


def parse_tool_calls(content_blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Extract tool calls from Anthropic response content blocks."""
    calls: List[Dict[str, Any]] = []
    for block in content_blocks:
        if block.get("type") == "tool_use":
            calls.append({
                "id": block["id"],
                "name": block["name"],
                "arguments": block.get("input", {}),
                "type": "function",
            })
    return calls


def extract_text(content_blocks: List[Dict[str, Any]]) -> str:
    """Concatenate text blocks from Anthropic response."""
    parts: List[str] = []
    for block in content_blocks:
        if block.get("type") == "text":
            parts.append(block.get("text", ""))
    return "\n".join(parts)


def map_finish_reason(stop_reason: Optional[str]) -> FinishReason:
    """Map Anthropic stop_reason to canonical FinishReason."""
    mapping: Dict[str, FinishReason] = {
        "end_turn": FinishReason.STOP,
        "stop_sequence": FinishReason.STOP,
        "max_tokens": FinishReason.LENGTH,
        "tool_use": FinishReason.TOOL_CALL,
        "content_filter": FinishReason.CONTENT_FILTER,
    }
    return mapping.get(stop_reason or "", FinishReason.UNKNOWN)


# ---------------------------------------------------------------------------
# Claude Provider
# ---------------------------------------------------------------------------

class ClaudeProvider(BaseModelProvider):
    """Anthropic Claude API provider.

    Handles the full Claude message lifecycle including system prompt
    extraction, multi-modal payloads, tool-use, and streaming.
    """

    API_VERSION = "2023-06-01"
    DEFAULT_BASE_URL = "https://api.anthropic.com"
    DEFAULT_MODEL = "claude-3-5-sonnet-20241022"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = 120.0,
        max_retries: int = 3,
        **kwargs: Any,
    ):
        resolved_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        if not resolved_key:
            raise ValueError(
                "Anthropic API key required. Set ANTHROPIC_API_KEY or pass api_key."
            )
        resolved_model = model or os.environ.get("CLAUDE_MODEL", self.DEFAULT_MODEL)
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
        self._model_info = ANTHROPIC_MODELS.get(self._model, ModelInfo(
            model_id=self._model,
            display_name=self._model,
            provider="anthropic",
        ))

    @property
    def name(self) -> str:
        return "anthropic"

    def _get_headers(self) -> Dict[str, str]:
        return {
            "x-api-key": self._api_key,
            "anthropic-version": self.API_VERSION,
            "content-type": "application/json",
        }

    async def _ensure_client(self) -> None:
        """Lazy-import and cache the Anthropic SDK client."""
        if self._async_client is not None:
            return
        try:
            import anthropic
            self._async_client = anthropic.AsyncAnthropic(
                api_key=self._api_key,
                base_url=self._base_url,
                timeout=self._timeout,
                max_retries=0,  # we handle retries ourselves
            )
            self._client = anthropic.Anthropic(
                api_key=self._api_key,
                base_url=self._base_url,
                timeout=self._timeout,
                max_retries=0,
            )
        except ImportError:
            logger.warning(
                "anthropic SDK not installed; falling back to httpx for API calls"
            )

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
        """Send a messages request to Claude."""
        start = time.monotonic()
        effective_max = max_tokens or self._model_info.max_output_tokens

        system_text, converted_messages = convert_messages(messages, system_prompt)
        request_body: Dict[str, Any] = {
            "model": self._model,
            "messages": converted_messages,
            "max_tokens": effective_max,
            "temperature": temperature,
        }
        if system_text:
            request_body["system"] = system_text
        if tools:
            request_body["tools"] = convert_tools(tools)
            if kwargs.get("tool_choice"):
                request_body["tool_choice"] = kwargs["tool_choice"]
        if stop:
            request_body["stop_sequences"] = stop
        if kwargs.get("top_p") is not None:
            request_body["top_p"] = kwargs["top_p"]
        if kwargs.get("top_k") is not None:
            request_body["top_k"] = kwargs["top_k"]
        if kwargs.get("metadata"):
            request_body["metadata"] = kwargs["metadata"]

        async def _do_request() -> Dict[str, Any]:
            await self._ensure_client()
            if self._async_client is not None:
                response = await self._async_client.messages.create(**request_body)
                return _serialize_anthropic_response(response)
            return await self._http_request(request_body)

        raw = await self._retry(_do_request)
        latency = (time.monotonic() - start) * 1000

        usage = Usage(
            prompt_tokens=raw.get("usage", {}).get("input_tokens", 0),
            completion_tokens=raw.get("usage", {}).get("output_tokens", 0),
            total_tokens=(
                raw.get("usage", {}).get("input_tokens", 0)
                + raw.get("usage", {}).get("output_tokens", 0)
            ),
            cached_tokens=raw.get("usage", {}).get("cache_read_input_tokens", 0),
        )

        content_text = extract_text(raw.get("content", []))
        tool_calls = parse_tool_calls(raw.get("content", [])) or None

        response = ModelResponse(
            content=content_text,
            finish_reason=map_finish_reason(raw.get("stop_reason")),
            usage=usage,
            cost=self._compute_cost(usage),
            model=self._model,
            provider="anthropic",
            request_id=raw.get("request_id", str(uuid.uuid4())),
            latency_ms=latency,
            tool_calls=tool_calls,
            metadata={"stop_reason": raw.get("stop_reason")},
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
        """Stream Claude response chunks."""
        await self._ensure_client()
        effective_max = max_tokens or self._model_info.max_output_tokens
        system_text, converted_messages = convert_messages(messages, system_prompt)

        request_body: Dict[str, Any] = {
            "model": self._model,
            "messages": converted_messages,
            "max_tokens": effective_max,
            "temperature": temperature,
        }
        if system_text:
            request_body["system"] = system_text
        if tools:
            request_body["tools"] = convert_tools(tools)
        if stop:
            request_body["stop_sequences"] = stop

        chunk_idx = 0
        accumulated_tool_calls: List[Dict[str, Any]] = []
        current_tool_id = ""
        current_tool_name = ""
        current_tool_input = ""

        try:
            if self._async_client is not None:
                async with self._async_client.messages.stream(**request_body) as stream:
                    async for event in stream:
                        chunk_idx += 1
                        if event.type == "content_block_start":
                            block = event.content_block
                            if block.type == "tool_use":
                                current_tool_id = block.id
                                current_tool_name = block.name
                                current_tool_input = ""
                        elif event.type == "content_block_delta":
                            delta = event.delta
                            if delta.type == "text_delta":
                                yield StreamChunk(
                                    delta_text=delta.text,
                                    chunk_index=chunk_idx,
                                )
                            elif delta.type == "input_json_delta":
                                current_tool_input += delta.partial_json
                        elif event.type == "content_block_stop":
                            if current_tool_id:
                                try:
                                    parsed_input = json.loads(current_tool_input) if current_tool_input else {}
                                except json.JSONDecodeError:
                                    parsed_input = {}
                                accumulated_tool_calls.append({
                                    "id": current_tool_id,
                                    "name": current_tool_name,
                                    "arguments": parsed_input,
                                    "type": "function",
                                })
                                current_tool_id = ""
                                current_tool_name = ""
                                current_tool_input = ""
                        elif event.type == "message_stop":
                            pass
                        elif event.type == "message_delta":
                            delta = getattr(event, "delta", {})
                            stop_reason = getattr(delta, "stop_reason", None)
                            yield StreamChunk(
                                delta_text="",
                                finish_reason=map_finish_reason(stop_reason),
                                chunk_index=chunk_idx,
                            )
            else:
                # Fallback: use non-streaming generate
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

    async def count_tokens(self, text: str) -> int:
        """Estimate token count for Claude models.

        Uses the anthropic count_tokens endpoint if available, otherwise
        falls back to a 4-char heuristic.
        """
        try:
            await self._ensure_client()
            if self._client is not None:
                result = self._client.messages.count_tokens(
                    model=self._model,
                    messages=[{"role": "user", "content": text}],
                )
                return result.input_tokens
        except Exception:
            pass
        # Heuristic: ~4 characters per token for English
        return max(1, len(text) // 4)

    async def health_check(self) -> HealthStatus:
        """Verify connectivity to the Anthropic API."""
        start = time.monotonic()
        try:
            await self._ensure_client()
            if self._async_client is not None:
                response = await self._async_client.messages.create(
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
            # No SDK — do a lightweight HTTP check
            return await super().health_check()
        except Exception as exc:
            latency = (time.monotonic() - start) * 1000
            await self._circuit_breaker.record_failure()
            error_str = str(exc).lower()
            status = ProviderStatus.UNHEALTHY
            if "rate" in error_str or "429" in error_str:
                status = ProviderStatus.DEGRADED
            elif "auth" in error_str or "401" in error_str or "403" in error_str:
                status = ProviderStatus.UNHEALTHY
            return HealthStatus(
                status=status,
                latency_ms=latency,
                last_check=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
                error_message=str(exc),
            )

    def estimate_cost(self, usage: Usage) -> CostInfo:
        """Compute cost based on Claude model pricing."""
        info = self._model_info
        input_rate = info.cost_per_1k_input_tokens
        output_rate = info.cost_per_1k_output_tokens
        cached_rate = input_rate * 0.1  # 90% discount for cache reads

        return CostInfo(
            input_cost_usd=(usage.prompt_tokens - usage.cached_tokens) / 1000 * input_rate,
            output_cost_usd=usage.completion_tokens / 1000 * output_rate,
            cached_input_cost_usd=usage.cached_tokens / 1000 * cached_rate,
        )

    def _compute_cost(self, usage: Usage) -> CostInfo:
        return self.estimate_cost(usage)

    async def _http_request(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """Fallback HTTP request using httpx when SDK is unavailable."""
        try:
            import httpx
        except ImportError:
            raise ImportError("Either anthropic SDK or httpx is required")

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(
                f"{self._base_url}/v1/messages",
                headers=self._get_headers(),
                json=body,
            )
            if response.status_code == 429:
                retry_after = float(response.headers.get("retry-after", "5"))
                raise RateLimitError(
                    retry_after=retry_after,
                    provider="anthropic",
                    model=self._model,
                )
            if response.status_code in (401, 403):
                from .base import AuthenticationError
                raise AuthenticationError(provider="anthropic", model=self._model)
            if response.status_code == 400:
                raise InvalidRequestError(
                    message=response.text[:500],
                    provider="anthropic",
                    model=self._model,
                    status_code=400,
                )
            if response.status_code >= 500:
                from .base import ProviderUnavailableError
                raise ProviderUnavailableError(
                    provider="anthropic",
                    model=self._model,
                    status_code=response.status_code,
                )
            response.raise_for_status()
            return response.json()

    @staticmethod
    def supported_models() -> List[str]:
        return list(ANTHROPIC_MODELS.keys())

    @staticmethod
    def get_model_info(model_id: str) -> Optional[ModelInfo]:
        return ANTHROPIC_MODELS.get(model_id)


def _serialize_anthropic_response(response: Any) -> Dict[str, Any]:
    """Convert an Anthropic SDK Message object to a plain dict."""
    content_blocks: List[Dict[str, Any]] = []
    for block in response.content:
        block_dict: Dict[str, Any] = {"type": block.type}
        if hasattr(block, "text"):
            block_dict["text"] = block.text
        if hasattr(block, "id"):
            block_dict["id"] = block.id
        if hasattr(block, "name"):
            block_dict["name"] = block.name
        if hasattr(block, "input"):
            block_dict["input"] = block.input
        if hasattr(block, "partial_json"):
            block_dict.setdefault("partial_json", block.partial_json)
        content_blocks.append(block_dict)

    return {
        "id": getattr(response, "id", ""),
        "type": getattr(response, "type", "message"),
        "role": getattr(response, "role", "assistant"),
        "content": content_blocks,
        "model": getattr(response, "model", ""),
        "stop_reason": getattr(response, "stop_reason", None),
        "usage": {
            "input_tokens": getattr(response.usage, "input_tokens", 0),
            "output_tokens": getattr(response.usage, "output_tokens", 0),
            "cache_read_input_tokens": getattr(
                getattr(response, "usage", None), "cache_read_input_tokens", 0
            ),
            "cache_creation_input_tokens": getattr(
                getattr(response, "usage", None), "cache_creation_input_tokens", 0
            ),
        },
        "request_id": getattr(response, "request_id", str(uuid.uuid4())),
    }


def create_claude_provider(
    model: str = "claude-3-5-sonnet-20241022",
    api_key: Optional[str] = None,
    **kwargs: Any,
) -> ClaudeProvider:
    """Factory function to create a configured Claude provider."""
    return ClaudeProvider(api_key=api_key, model=model, **kwargs)
