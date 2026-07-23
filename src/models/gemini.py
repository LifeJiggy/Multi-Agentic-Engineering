"""Google Gemini provider adapter.

Supports Gemini 1.5 Pro, Gemini 1.5 Flash, Gemini Ultra, and the
Gemini 2.x series via the Google Generative AI API.  Handles multimodal
input, safety settings, system instructions, tool/function calling, and
streaming.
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

GEMINI_MODELS: Dict[str, ModelInfo] = {
    "gemini-2.0-flash": ModelInfo(
        model_id="gemini-2.0-flash",
        display_name="Gemini 2.0 Flash",
        provider="google",
        context_window=1_048_576,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.000075,
        cost_per_1k_output_tokens=0.0003,
        description="Fastest Gemini model",
        tags=["fast", "multimodal"],
    ),
    "gemini-2.0-flash-lite": ModelInfo(
        model_id="gemini-2.0-flash-lite",
        display_name="Gemini 2.0 Flash Lite",
        provider="google",
        context_window=1_048_576,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.0000375,
        cost_per_1k_output_tokens=0.00015,
        description="Most affordable Gemini model",
        tags=["fast", "cheap"],
    ),
    "gemini-1.5-pro": ModelInfo(
        model_id="gemini-1.5-pro",
        display_name="Gemini 1.5 Pro",
        provider="google",
        context_window=2_097_152,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.00125,
        cost_per_1k_output_tokens=0.005,
        description="Best Gemini model for complex reasoning",
        tags=["reasoning", "multimodal", "long-context"],
    ),
    "gemini-1.5-flash": ModelInfo(
        model_id="gemini-1.5-flash",
        display_name="Gemini 1.5 Flash",
        provider="google",
        context_window=1_048_576,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.000075,
        cost_per_1k_output_tokens=0.0003,
        description="Fast and cost-effective Gemini",
        tags=["fast", "multimodal"],
    ),
    "gemini-1.5-flash-8b": ModelInfo(
        model_id="gemini-1.5-flash-8b",
        display_name="Gemini 1.5 Flash 8B",
        provider="google",
        context_window=1_048_576,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=True,
        cost_per_1k_input_tokens=0.0000375,
        cost_per_1k_output_tokens=0.00015,
        description="Smallest Gemini model",
        tags=["fast", "cheap"],
    ),
    "gemini-pro": ModelInfo(
        model_id="gemini-pro",
        display_name="Gemini Pro",
        provider="google",
        context_window=32_768,
        max_output_tokens=8_192,
        supports_streaming=True,
        supports_tool_use=True,
        supports_vision=False,
        cost_per_1k_input_tokens=0.0005,
        cost_per_1k_output_tokens=0.0015,
        description="Legacy Gemini Pro",
        tags=["legacy"],
    ),
}


def list_gemini_models() -> List[ModelInfo]:
    return list(GEMINI_MODELS.values())


def get_gemini_model_info(model_id: str) -> Optional[ModelInfo]:
    return GEMINI_MODELS.get(model_id)


# ---------------------------------------------------------------------------
# Safety / content settings
# ---------------------------------------------------------------------------

DEFAULT_SAFETY_SETTINGS = [
    {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_MEDIUM_AND_ABOVE"},
    {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_MEDIUM_AND_ABOVE"},
    {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_MEDIUM_AND_ABOVE"},
    {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_MEDIUM_AND_ABOVE"},
]


def build_safety_settings(level: str = "medium") -> List[Dict[str, str]]:
    """Build safety settings at the given level."""
    thresholds = {
        "none": "BLOCK_NONE",
        "low": "BLOCK_LOW_AND_ABOVE",
        "medium": "BLOCK_MEDIUM_AND_ABOVE",
        "high": "BLOCK_ONLY_HIGH",
        "strict": "BLOCK_LOW_AND_ABOVE",
    }
    threshold = thresholds.get(level, "BLOCK_MEDIUM_AND_ABOVE")
    return [
        {"category": cat["category"], "threshold": threshold}
        for cat in DEFAULT_SAFETY_SETTINGS
    ]


# ---------------------------------------------------------------------------
# Message conversion
# ---------------------------------------------------------------------------

def convert_messages(
    messages: List[Message],
    system_prompt: Optional[str] = None,
) -> Tuple[Optional[str], List[Dict[str, Any]]]:
    """Convert to Gemini format.

    Returns (system_instruction, contents_list).
    """
    contents: List[Dict[str, Any]] = []

    for msg in messages:
        if msg.role == Role.SYSTEM:
            # Gemini system instructions are separate
            if system_prompt is None:
                system_prompt = _extract_text(msg.content)
            else:
                system_prompt += "\n\n" + _extract_text(msg.content)
            continue

        role = "model" if msg.role == Role.ASSISTANT else "user"
        parts = _content_to_gemini_parts(msg.content, msg.tool_calls)
        contents.append({"role": role, "parts": parts})

    # Ensure alternating user/model roles (Gemini requirement)
    if contents and contents[0]["role"] == "model":
        contents.insert(0, {"role": "user", "parts": [{"text": "[context]"}]})

    # Merge consecutive same-role messages
    merged: List[Dict[str, Any]] = []
    for entry in contents:
        if merged and merged[-1]["role"] == entry["role"]:
            merged[-1]["parts"].extend(entry["parts"])
        else:
            merged.append(entry)

    return system_prompt, merged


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


def _content_to_gemini_parts(
    content: Any,
    tool_calls: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Convert content to Gemini parts format."""
    parts: List[Dict[str, Any]] = []

    if isinstance(content, str):
        parts.append({"text": content})
    elif isinstance(content, list):
        for item in content:
            if isinstance(item, ContentPart):
                if item.type == ContentType.TEXT:
                    parts.append({"text": item.text or ""})
                elif item.type == ContentType.IMAGE_URL:
                    parts.append({
                        "inline_data": {
                            "mime_type": item.mime_type or "image/png",
                            "data": item.image_data or "",
                        }
                    })
                elif item.type == ContentType.IMAGE_BASE64:
                    parts.append({
                        "inline_data": {
                            "mime_type": item.mime_type or "image/png",
                            "data": item.image_data or "",
                        }
                    })
            elif isinstance(item, dict):
                if item.get("type") == "text":
                    parts.append({"text": item.get("text", "")})
                else:
                    parts.append(item)
    else:
        parts.append({"text": str(content)})

    # Add function call responses
    if tool_calls:
        for tc in tool_calls:
            parts.append({
                "functionCall": {
                    "name": tc.get("name", ""),
                    "args": tc.get("arguments", {}),
                }
            })

    if not parts:
        parts.append({"text": ""})

    return parts


def convert_tools(tools: List[ToolDefinition]) -> Dict[str, Any]:
    """Convert ToolDefinitions to Gemini function_declarations format."""
    declarations: List[Dict[str, Any]] = []
    for tool in tools:
        declarations.append({
            "name": tool.name,
            "description": tool.description,
            "parameters": {
                "type": "object",
                "properties": tool.parameters,
                "required": tool.required,
            },
        })
    return {"function_declarations": declarations}


def map_finish_reason(candidate: Dict[str, Any]) -> FinishReason:
    """Map Gemini finish reason to canonical enum."""
    finish = candidate.get("finishReason", "")
    mapping: Dict[str, FinishReason] = {
        "STOP": FinishReason.STOP,
        "MAX_TOKENS": FinishReason.LENGTH,
        "SAFETY": FinishReason.CONTENT_FILTER,
        "RECITATION": FinishReason.CONTENT_FILTER,
        "OTHER": FinishReason.UNKNOWN,
        "FINISH_REASON_UNSPECIFIED": FinishReason.UNKNOWN,
    }
    return mapping.get(finish, FinishReason.UNKNOWN)


# ---------------------------------------------------------------------------
# Gemini Provider
# ---------------------------------------------------------------------------

class GeminiProvider(BaseModelProvider):
    """Google Gemini / Generative AI provider.

    Supports the full Gemini family with multimodal input, system
    instructions, tool/function calling, safety controls, and streaming.
    """

    DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
    DEFAULT_MODEL = "gemini-2.0-flash"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = 120.0,
        max_retries: int = 3,
        safety_level: str = "medium",
        **kwargs: Any,
    ):
        resolved_key = api_key or os.environ.get("GOOGLE_API_KEY", "")
        if not resolved_key:
            raise ValueError(
                "Google API key required. Set GOOGLE_API_KEY or pass api_key."
            )
        resolved_model = model or os.environ.get("GEMINI_MODEL", self.DEFAULT_MODEL)
        super().__init__(
            api_key=resolved_key,
            model=resolved_model,
            base_url=base_url or self.DEFAULT_BASE_URL,
            timeout=timeout,
            max_retries=max_retries,
            **kwargs,
        )
        self._safety_level = safety_level
        self._client: Optional[Any] = None
        self._async_client: Optional[Any] = None
        self._model_info = GEMINI_MODELS.get(self._model, ModelInfo(
            model_id=self._model,
            display_name=self._model,
            provider="google",
        ))

    @property
    def name(self) -> str:
        return "google"

    def _get_headers(self) -> Dict[str, str]:
        return {"Content-Type": "application/json"}

    async def _ensure_client(self) -> None:
        if self._async_client is not None:
            return
        try:
            import google.generativeai as genai
            genai.configure(api_key=self._api_key)
            self._client = genai.GenerativeModel(self._model)
            self._async_client = genai
        except ImportError:
            logger.warning("google-generativeai SDK not installed; using httpx fallback")

    def _build_gen_config(
        self,
        temperature: float,
        max_tokens: Optional[int],
        tools: Optional[List[ToolDefinition]] = None,
        stop: Optional[List[str]] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        config: Dict[str, Any] = {
            "temperature": temperature,
            "safety_settings": build_safety_settings(self._safety_level),
        }
        if max_tokens:
            config["max_output_tokens"] = max_tokens
        if stop:
            config["stop_sequences"] = stop
        if kwargs.get("top_p") is not None:
            config["top_p"] = kwargs["top_p"]
        if kwargs.get("top_k") is not None:
            config["top_k"] = kwargs["top_k"]
        if kwargs.get("candidate_count") is not None:
            config["candidate_count"] = kwargs["candidate_count"]
        if kwargs.get("response_mime_type"):
            config["response_mime_type"] = kwargs["response_mime_type"]
        if kwargs.get("response_schema"):
            config["response_schema"] = kwargs["response_schema"]
        return config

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
        """Send a generate request to Gemini."""
        start = time.monotonic()
        system_text, contents = convert_messages(messages, system_prompt)

        request_body: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": self._build_gen_config(
                temperature, max_tokens, tools, stop, **kwargs
            ),
        }
        if system_text:
            request_body["systemInstruction"] = {"parts": [{"text": system_text}]}
        if tools:
            tool_config = convert_tools(tools)
            request_body["tools"] = [tool_config]

        async def _do_request() -> Dict[str, Any]:
            await self._ensure_client()
            if self._async_client is not None:
                model = self._async_client.GenerativeModel(self._model)
                gen_config = self._build_gen_config(temperature, max_tokens, tools, stop, **kwargs)
                response = await self._async_client.GenerativeModel.generate_content_async(
                    model,
                    contents=contents,
                    generation_config=gen_config,
                    safety_settings=build_safety_settings(self._safety_level),
                )
                return self._serialize_response(response)
            return await self._http_request(request_body)

        raw = await self._retry(_do_request)
        latency = (time.monotonic() - start) * 1000

        usage_meta = raw.get("usageMetadata", {})
        usage = Usage(
            prompt_tokens=usage_meta.get("promptTokenCount", 0),
            completion_tokens=usage_meta.get("candidatesTokenCount", 0),
            total_tokens=usage_meta.get("totalTokenCount", 0),
        )

        candidate = raw.get("candidates", [{}])[0] if raw.get("candidates") else {}
        content_parts = candidate.get("content", {}).get("parts", [])

        text_parts: List[str] = []
        tool_calls: List[Dict[str, Any]] = []
        for part in content_parts:
            if "text" in part:
                text_parts.append(part["text"])
            if "functionCall" in part:
                fc = part["functionCall"]
                tool_calls.append({
                    "id": str(uuid.uuid4()),
                    "name": fc.get("name", ""),
                    "arguments": fc.get("args", {}),
                    "type": "function",
                })

        finish = map_finish_reason(candidate)
        # Check for safety blocks
        block_reason = raw.get("promptFeedback", {}).get("blockReason")
        if block_reason:
            finish = FinishReason.CONTENT_FILTER

        response = ModelResponse(
            content="\n".join(text_parts),
            finish_reason=finish,
            usage=usage,
            cost=self._compute_cost(usage),
            model=self._model,
            provider="google",
            request_id=str(uuid.uuid4()),
            latency_ms=latency,
            tool_calls=tool_calls or None,
            metadata={
                "safety_ratings": candidate.get("safetyRatings", []),
                "block_reason": block_reason,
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
        """Stream a Gemini response."""
        system_text, contents = convert_messages(messages, system_prompt)
        gen_config = self._build_gen_config(temperature, max_tokens, tools, stop, **kwargs)

        await self._ensure_client()
        chunk_idx = 0
        try:
            if self._async_client is not None:
                model = self._async_client.GenerativeModel(self._model)
                stream = await model.generate_content_async(
                    contents=contents,
                    generation_config=gen_config,
                    safety_settings=build_safety_settings(self._safety_level),
                    stream=True,
                )
                async for chunk in stream:
                    chunk_idx += 1
                    text = ""
                    tool_calls = None
                    if chunk.candidates:
                        candidate = chunk.candidates[0]
                        parts = candidate.get("content", {}).get("parts", [])
                        text_parts = [p.get("text", "") for p in parts if "text" in p]
                        text = "\n".join(text_parts)

                        fc_parts = [p for p in parts if "functionCall" in p]
                        if fc_parts:
                            tool_calls = [
                                {
                                    "id": str(uuid.uuid4()),
                                    "name": p["functionCall"].get("name", ""),
                                    "arguments": p["functionCall"].get("args", {}),
                                    "type": "function",
                                }
                                for p in fc_parts
                            ]

                    finish = None
                    if chunk.candidates:
                        finish = map_finish_reason(chunk.candidates[0])

                    usage = None
                    if hasattr(chunk, "usage_metadata") and chunk.usage_metadata:
                        um = chunk.usage_metadata
                        usage = Usage(
                            prompt_tokens=getattr(um, "prompt_token_count", 0),
                            completion_tokens=getattr(um, "candidates_token_count", 0),
                            total_tokens=getattr(um, "total_token_count", 0),
                        )

                    yield StreamChunk(
                        delta_text=text,
                        delta_tool_calls=tool_calls,
                        finish_reason=finish,
                        usage=usage,
                        chunk_index=chunk_idx,
                    )
            else:
                # Fallback: non-streaming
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
        """Count tokens via the Gemini API or heuristic."""
        try:
            await self._ensure_client()
            if self._async_client is not None:
                model = self._async_client.GenerativeModel(self._model)
                result = await model.count_tokens_async(text)
                return result.total_tokens
        except Exception:
            pass
        # Heuristic: ~4 chars per token
        return max(1, len(text) // 4)

    async def health_check(self) -> HealthStatus:
        """Verify connectivity to the Gemini API."""
        start = time.monotonic()
        try:
            await self._ensure_client()
            if self._async_client is not None:
                model = self._async_client.GenerativeModel(self._model)
                response = await model.generate_content_async("Hi", generation_config={"max_output_tokens": 5})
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
            if "rate" in error_str or "429" in error_str or "quota" in error_str:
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
        """HTTP fallback when SDK is unavailable."""
        try:
            import httpx
        except ImportError:
            raise ImportError("httpx is required for HTTP fallback")

        url = (
            f"{self._base_url}/models/{self._model}:generateContent"
            f"?key={self._api_key}"
        )
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(url, json=body)
            if response.status_code == 429:
                retry_after = float(response.headers.get("retry-after", "5"))
                raise RateLimitError(
                    retry_after=retry_after,
                    provider="google",
                    model=self._model,
                )
            if response.status_code in (401, 403):
                from .base import AuthenticationError
                raise AuthenticationError(provider="google", model=self._model)
            if response.status_code >= 500:
                from .base import ProviderUnavailableError
                raise ProviderUnavailableError(
                    provider="google", model=self._model, status_code=response.status_code,
                )
            response.raise_for_status()
            return response.json()

    @staticmethod
    def supported_models() -> List[str]:
        return list(GEMINI_MODELS.keys())

    @staticmethod
    def get_model_info(model_id: str) -> Optional[ModelInfo]:
        return GEMINI_MODELS.get(model_id)

    @staticmethod
    def _serialize_response(response: Any) -> Dict[str, Any]:
        """Convert SDK response to dict."""
        try:
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": getattr(p, "text", "")}
                                for p in getattr(response, "candidates", [])[0].content.parts
                            ],
                            "role": "model",
                        },
                        "finishReason": getattr(
                            getattr(response, "candidates", [{}])[0],
                            "finish_reason", "STOP"
                        ),
                        "safetyRatings": getattr(
                            getattr(response, "candidates", [{}])[0],
                            "safety_ratings", []
                        ),
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": getattr(response, "usage_metadata", {}).get("prompt_token_count", 0),
                    "candidatesTokenCount": getattr(response, "usage_metadata", {}).get("candidates_token_count", 0),
                    "totalTokenCount": getattr(response, "usage_metadata", {}).get("total_token_count", 0),
                },
            }
        except Exception:
            return {"candidates": [], "usageMetadata": {}}


def create_gemini_provider(
    model: str = "gemini-2.0-flash",
    api_key: Optional[str] = None,
    **kwargs: Any,
) -> GeminiProvider:
    """Factory to create a configured Gemini provider."""
    return GeminiProvider(api_key=api_key, model=model, **kwargs)
