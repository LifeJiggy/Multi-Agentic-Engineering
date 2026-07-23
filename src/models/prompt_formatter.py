"""
Prompt Formatter - Convert between model-specific message formats (OpenAI, Anthropic, Gemini, etc.).

This module provides the PromptFormatter class for translating messages between different
LLM provider formats, handling system prompts, function calls, vision content, and
provider-specific requirements.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Union

logger = logging.getLogger(__name__)


class MessageRole(Enum):
    """Standard message roles."""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    FUNCTION = "function"
    TOOL = "tool"


@dataclass
class ContentPart:
    """A part of a message content (text, image, etc.)."""

    type: str
    text: Optional[str] = None
    image_url: Optional[str] = None
    image_data: Optional[str] = None
    mime_type: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {"type": self.type}
        if self.text is not None:
            result["text"] = self.text
        if self.image_url is not None:
            result["image_url"] = {"url": self.image_url}
        if self.image_data is not None:
            result["source"] = {
                "type": "base64",
                "media_type": self.mime_type or "image/png",
                "data": self.image_data,
            }
        return result


@dataclass
class Message:
    """Standardized message format."""

    role: str
    content: Union[str, List[ContentPart]]
    name: Optional[str] = None
    function_call: Optional[Dict[str, Any]] = None
    tool_calls: Optional[List[Dict[str, Any]]] = None
    tool_call_id: Optional[str] = None

    def get_text(self) -> str:
        if isinstance(self.content, str):
            return self.content
        parts = []
        for part in self.content:
            if part.type == "text" and part.text:
                parts.append(part.text)
        return " ".join(parts)

    def has_images(self) -> bool:
        if isinstance(self.content, str):
            return False
        return any(p.type == "image_url" for p in self.content)

    def to_dict(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {"role": self.role}
        if isinstance(self.content, str):
            result["content"] = self.content
        else:
            result["content"] = [p.to_dict() for p in self.content]
        if self.name:
            result["name"] = self.name
        if self.function_call:
            result["function_call"] = self.function_call
        if self.tool_calls:
            result["tool_calls"] = self.tool_calls
        if self.tool_call_id:
            result["tool_call_id"] = self.tool_call_id
        return result


@dataclass
class FormattedPrompt:
    """Formatted prompt ready for a specific provider."""

    provider: str
    messages: List[Dict[str, Any]]
    system_prompt: Optional[str] = None
    extra_params: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "provider": self.provider,
            "messages": self.messages,
        }
        if self.system_prompt:
            result["system"] = self.system_prompt
        result.update(self.extra_params)
        return result


class MessageParser:
    """Parse various input formats into standardized messages."""

    @staticmethod
    def parse(
        input_data: Union[str, List[Dict[str, Any]], List[Message]],
    ) -> List[Message]:
        if isinstance(input_data, str):
            return [Message(role="user", content=input_data)]

        if isinstance(input_data, list) and input_data:
            if isinstance(input_data[0], Message):
                return input_data
            return [
                MessageParser._dict_to_message(msg) for msg in input_data
            ]

        return []

    @staticmethod
    def _dict_to_message(data: Dict[str, Any]) -> Message:
        content = data.get("content", "")
        if isinstance(content, list):
            content = [
                ContentPart(
                    type=p.get("type", "text"),
                    text=p.get("text"),
                    image_url=p.get("image_url", {}).get("url")
                    if isinstance(p.get("image_url"), dict)
                    else p.get("image_url"),
                    image_data=p.get("source", {}).get("data")
                    if isinstance(p.get("source"), dict)
                    else None,
                    mime_type=p.get("source", {}).get("media_type")
                    if isinstance(p.get("source"), dict)
                    else None,
                )
                for p in content
            ]

        return Message(
            role=data.get("role", "user"),
            content=content,
            name=data.get("name"),
            function_call=data.get("function_call"),
            tool_calls=data.get("tool_calls"),
            tool_call_id=data.get("tool_call_id"),
        )


class OpenAIFormatter:
    """Format messages for OpenAI API."""

    SYSTEM_ROLES = {"system", "developer"}
    SUPPORTED_ROLES = {"system", "user", "assistant", "function", "tool", "developer"}

    @staticmethod
    def format(
        messages: List[Message],
        system_prompt: Optional[str] = None,
    ) -> FormattedPrompt:
        formatted = []

        if system_prompt:
            formatted.append({"role": "system", "content": system_prompt})

        for msg in messages:
            formatted_msg: Dict[str, Any] = {"role": msg.role}

            if isinstance(msg.content, str):
                formatted_msg["content"] = msg.content
            elif isinstance(msg.content, list):
                formatted_msg["content"] = [
                    part.to_dict() for part in msg.content
                ]

            if msg.name:
                formatted_msg["name"] = msg.name
            if msg.function_call:
                formatted_msg["function_call"] = msg.function_call
            if msg.tool_calls:
                formatted_msg["tool_calls"] = msg.tool_calls
            if msg.tool_call_id:
                formatted_msg["tool_call_id"] = msg.tool_call_id

            formatted.append(formatted_msg)

        return FormattedPrompt(
            provider="openai",
            messages=formatted,
            system_prompt=system_prompt,
        )

    @staticmethod
    def extract_system(messages: List[Message]) -> Optional[str]:
        for msg in messages:
            if msg.role in OpenAIFormatter.SYSTEM_ROLES:
                return msg.get_text()
        return None


class AnthropicFormatter:
    """Format messages for Anthropic API."""

    @staticmethod
    def format(
        messages: List[Message],
        system_prompt: Optional[str] = None,
    ) -> FormattedPrompt:
        formatted = []
        extracted_system = system_prompt

        for msg in messages:
            if msg.role == "system":
                if not extracted_system:
                    extracted_system = msg.get_text()
                continue

            formatted_msg: Dict[str, Any] = {"role": msg.role}

            if isinstance(msg.content, str):
                formatted_msg["content"] = msg.content
            elif isinstance(msg.content, list):
                content_parts = []
                for part in msg.content:
                    if part.type == "text":
                        content_parts.append({"type": "text", "text": part.text})
                    elif part.type == "image_url":
                        content_parts.append({
                            "type": "image",
                            "source": {
                                "type": "url",
                                "url": part.image_url,
                            },
                        })
                    elif part.image_data:
                        content_parts.append({
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": part.mime_type or "image/png",
                                "data": part.image_data,
                            },
                        })
                formatted_msg["content"] = content_parts

            formatted.append(formatted_msg)

        return FormattedPrompt(
            provider="anthropic",
            messages=formatted,
            system_prompt=extracted_system,
        )


class GeminiFormatter:
    """Format messages for Google Gemini API."""

    @staticmethod
    def format(
        messages: List[Message],
        system_prompt: Optional[str] = None,
    ) -> FormattedPrompt:
        contents = []
        system_instruction = None

        if system_prompt:
            system_instruction = {"parts": [{"text": system_prompt}]}

        for msg in messages:
            if msg.role == "system":
                if not system_instruction:
                    system_instruction = {
                        "parts": [{"text": msg.get_text()}]
                    }
                continue

            role = "model" if msg.role == "assistant" else "user"
            parts = []

            if isinstance(msg.content, str):
                parts.append({"text": msg.content})
            elif isinstance(msg.content, list):
                for part in msg.content:
                    if part.type == "text":
                        parts.append({"text": part.text})
                    elif part.type == "image_url":
                        parts.append({
                            "inline_data": {
                                "mime_type": "image/jpeg",
                                "data": part.image_url,
                            }
                        })

            contents.append({"role": role, "parts": parts})

        extra_params = {}
        if system_instruction:
            extra_params["system_instruction"] = system_instruction

        return FormattedPrompt(
            provider="gemini",
            messages=contents,
            system_prompt=system_prompt,
            extra_params=extra_params,
        )


class CohereFormatter:
    """Format messages for Cohere API."""

    @staticmethod
    def format(
        messages: List[Message],
        system_prompt: Optional[str] = None,
    ) -> FormattedPrompt:
        chat_history = []
        preamble = system_prompt or ""

        for msg in messages:
            if msg.role == "system":
                if not preamble:
                    preamble = msg.get_text()
                continue

            role = "CHATBOT" if msg.role == "assistant" else "USER"
            chat_history.append({
                "role": role,
                "message": msg.get_text(),
            })

        return FormattedPrompt(
            provider="cohere",
            messages=chat_history,
            system_prompt=preamble,
            extra_params={"preamble": preamble},
        )


class MistralFormatter:
    """Format messages for Mistral API."""

    @staticmethod
    def format(
        messages: List[Message],
        system_prompt: Optional[str] = None,
    ) -> FormattedPrompt:
        formatted = []

        if system_prompt:
            formatted.append({"role": "system", "content": system_prompt})

        for msg in messages:
            if msg.role == "system":
                if not system_prompt:
                    formatted.insert(0, {
                        "role": "system",
                        "content": msg.get_text(),
                    })
                continue

            formatted_msg: Dict[str, Any] = {"role": msg.role}

            if isinstance(msg.content, str):
                formatted_msg["content"] = msg.content
            elif isinstance(msg.content, list):
                formatted_msg["content"] = [
                    part.to_dict() for part in msg.content
                ]

            formatted.append(formatted_msg)

        return FormattedPrompt(
            provider="mistral",
            messages=formatted,
            system_prompt=system_prompt,
        )


class DeepSeekFormatter:
    """Format messages for DeepSeek API."""

    @staticmethod
    def format(
        messages: List[Message],
        system_prompt: Optional[str] = None,
    ) -> FormattedPrompt:
        formatted = []

        if system_prompt:
            formatted.append({"role": "system", "content": system_prompt})

        for msg in messages:
            if msg.role == "system":
                if not system_prompt:
                    formatted.insert(0, {
                        "role": "system",
                        "content": msg.get_text(),
                    })
                continue

            formatted.append({
                "role": msg.role,
                "content": msg.get_text(),
            })

        return FormattedPrompt(
            provider="deepseek",
            messages=formatted,
            system_prompt=system_prompt,
        )


class OllamaFormatter:
    """Format messages for Ollama API."""

    @staticmethod
    def format(
        messages: List[Message],
        system_prompt: Optional[str] = None,
    ) -> FormattedPrompt:
        formatted = []

        if system_prompt:
            formatted.append({"role": "system", "content": system_prompt})

        for msg in messages:
            if msg.role == "system":
                if not system_prompt:
                    formatted.insert(0, {
                        "role": "system",
                        "content": msg.get_text(),
                    })
                continue

            formatted.append({
                "role": msg.role,
                "content": msg.get_text(),
            })

        return FormattedPrompt(
            provider="ollama",
            messages=formatted,
            system_prompt=system_prompt,
        )


class PromptFormatter:
    """
    Universal prompt formatter for converting between provider formats.

    Handles message normalization, system prompt extraction, function call
    formatting, and provider-specific requirements.
    """

    _formatters = {
        "openai": OpenAIFormatter,
        "anthropic": AnthropicFormatter,
        "gemini": GeminiFormatter,
        "cohere": CohereFormatter,
        "mistral": MistralFormatter,
        "deepseek": DeepSeekFormatter,
        "ollama": OllamaFormatter,
        "together": OpenAIFormatter,
        "grok": OpenAIFormatter,
        "qwen": OpenAIFormatter,
        "llama": OpenAIFormatter,
    }

    def __init__(self, default_provider: str = "openai"):
        self.default_provider = default_provider
        self._parser = MessageParser()
        logger.info("PromptFormatter initialized: default_provider=%s", default_provider)

    @classmethod
    def register_formatter(
        cls, provider: str, formatter: Any
    ) -> None:
        cls._formatters[provider] = formatter
        logger.info("Formatter registered for provider: %s", provider)

    def format(
        self,
        messages: Union[str, List[Dict[str, Any]], List[Message]],
        provider: Optional[str] = None,
        system_prompt: Optional[str] = None,
        **kwargs,
    ) -> FormattedPrompt:
        provider = provider or self.default_provider
        parsed = self._parser.parse(messages)
        formatter = self._formatters.get(provider)

        if not formatter:
            logger.warning(
                "No formatter for provider '%s', falling back to OpenAI", provider
            )
            formatter = OpenAIFormatter

        return formatter.format(parsed, system_prompt=system_prompt)

    def to_openai(
        self,
        messages: Union[str, List[Dict[str, Any]], List[Message]],
        system_prompt: Optional[str] = None,
    ) -> FormattedPrompt:
        parsed = self._parser.parse(messages)
        return OpenAIFormatter.format(parsed, system_prompt=system_prompt)

    def to_anthropic(
        self,
        messages: Union[str, List[Dict[str, Any]], List[Message]],
        system_prompt: Optional[str] = None,
    ) -> FormattedPrompt:
        parsed = self._parser.parse(messages)
        return AnthropicFormatter.format(parsed, system_prompt=system_prompt)

    def to_gemini(
        self,
        messages: Union[str, List[Dict[str, Any]], List[Message]],
        system_prompt: Optional[str] = None,
    ) -> FormattedPrompt:
        parsed = self._parser.parse(messages)
        return GeminiFormatter.format(parsed, system_prompt=system_prompt)

    def to_cohere(
        self,
        messages: Union[str, List[Dict[str, Any]], List[Message]],
        system_prompt: Optional[str] = None,
    ) -> FormattedPrompt:
        parsed = self._parser.parse(messages)
        return CohereFormatter.format(parsed, system_prompt=system_prompt)

    def to_mistral(
        self,
        messages: Union[str, List[Dict[str, Any]], List[Message]],
        system_prompt: Optional[str] = None,
    ) -> FormattedPrompt:
        parsed = self._parser.parse(messages)
        return MistralFormatter.format(parsed, system_prompt=system_prompt)

    def to_deepseek(
        self,
        messages: Union[str, List[Dict[str, Any]], List[Message]],
        system_prompt: Optional[str] = None,
    ) -> FormattedPrompt:
        parsed = self._parser.parse(messages)
        return DeepSeekFormatter.format(parsed, system_prompt=system_prompt)

    def to_ollama(
        self,
        messages: Union[str, List[Dict[str, Any]], List[Message]],
        system_prompt: Optional[str] = None,
    ) -> FormattedPrompt:
        parsed = self._parser.parse(messages)
        return OllamaFormatter.format(parsed, system_prompt=system_prompt)

    def extract_system_prompt(
        self,
        messages: Union[str, List[Dict[str, Any]], List[Message]],
    ) -> Optional[str]:
        parsed = self._parser.parse(messages)
        for msg in parsed:
            if msg.role == "system":
                return msg.get_text()
        return None

    def convert_between(
        self,
        messages: Union[str, List[Dict[str, Any]], List[Message]],
        source_provider: str,
        target_provider: str,
        system_prompt: Optional[str] = None,
    ) -> FormattedPrompt:
        parsed = self._parser.parse(messages)

        if not system_prompt:
            system_prompt = self.extract_system_prompt(messages)

        return self.format(
            parsed,
            provider=target_provider,
            system_prompt=system_prompt,
        )

    def format_with_functions(
        self,
        messages: Union[str, List[Dict[str, Any]]],
        functions: List[Dict[str, Any]],
        provider: Optional[str] = None,
        system_prompt: Optional[str] = None,
    ) -> FormattedPrompt:
        provider = provider or self.default_provider
        formatted = self.format(messages, provider=provider, system_prompt=system_prompt)

        if provider in ("openai", "together", "grok"):
            formatted.extra_params["functions"] = functions
            formatted.extra_params["function_call"] = "auto"
        elif provider == "anthropic":
            tools = []
            for func in functions:
                tools.append({
                    "name": func.get("name"),
                    "description": func.get("description"),
                    "input_schema": func.get("parameters", {}),
                })
            formatted.extra_params["tools"] = tools
        elif provider == "gemini":
            tools = []
            for func in functions:
                tools.append({
                    "function_declarations": [{
                        "name": func.get("name"),
                        "description": func.get("description"),
                        "parameters": func.get("parameters", {}),
                    }]
                })
            formatted.extra_params["tools"] = tools

        return formatted

    def truncate_messages(
        self,
        messages: List[Message],
        max_tokens: int,
        provider: Optional[str] = None,
    ) -> List[Message]:
        provider = provider or self.default_provider
        truncated = []
        current_tokens = 0

        system_msg = None
        for msg in messages:
            if msg.role == "system":
                system_msg = msg
                break

        if system_msg:
            truncated.append(system_msg)
            current_tokens += len(system_msg.get_text()) // 4

        for msg in reversed(messages):
            if msg.role == "system":
                continue

            msg_tokens = len(msg.get_text()) // 4
            if current_tokens + msg_tokens <= max_tokens:
                truncated.insert(-1 if system_msg else 0, msg)
                current_tokens += msg_tokens
            else:
                break

        return truncated

    def format_simple(
        self,
        prompt: str,
        provider: Optional[str] = None,
        system_prompt: Optional[str] = None,
    ) -> FormattedPrompt:
        return self.format(
            [{"role": "user", "content": prompt}],
            provider=provider,
            system_prompt=system_prompt,
        )

    def get_supported_providers(self) -> List[str]:
        return list(self._formatters.keys())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "default_provider": self.default_provider,
            "supported_providers": self.get_supported_providers(),
        }
