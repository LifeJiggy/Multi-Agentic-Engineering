"""
Transformation hooks for the Multi-Agent Engineering System.

Provides hooks that transform data at various lifecycle points:
prompt transformation, response transformation, data format conversion,
and content normalization.
"""

from __future__ import annotations

import html
import json
import logging
import re
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Pattern,
    Set,
    Tuple,
    Union,
)

from .base import (
    BaseHook,
    HookContext,
    HookPriority,
    HookResult,
    LifecycleEvent,
)

logger = logging.getLogger(__name__)


@dataclass
class TransformResult:
    """Result of a transformation operation."""

    data: Any
    modified: bool = False
    transform_name: str = ""
    duration_ms: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)


class PromptTransformHook(BaseHook[Dict[str, Any]]):
    """Transforms prompts before API calls.

    Supports prefix/suffix injection, template rendering, variable
    substitution, prompt compression, and custom transformers.
    """

    def __init__(
        self,
        prefix: str = "",
        suffix: str = "",
        template_vars: Optional[Dict[str, str]] = None,
        compress_whitespace: bool = False,
        strip_trailing: bool = True,
        max_length: Optional[int] = None,
        truncation_strategy: str = "tail",
        custom_transformers: Optional[List[Callable[[str], str]]] = None,
        priority: HookPriority = HookPriority.LOW,
    ) -> None:
        super().__init__(name="PromptTransform", priority=priority)
        self._prefix = prefix
        self._suffix = suffix
        self._template_vars = template_vars or {}
        self._compress_whitespace = compress_whitespace
        self._strip_trailing = strip_trailing
        self._max_length = max_length
        self._truncation_strategy = truncation_strategy
        self._custom_transformers = custom_transformers or []
        self._transform_count: int = 0
        self._total_chars_removed: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _apply_prefix_suffix(self, prompt: str) -> str:
        """Apply prefix and suffix to the prompt."""
        if self._prefix:
            prompt = f"{self._prefix}\n\n{prompt}"
        if self._suffix:
            prompt = f"{prompt}\n\n{self._suffix}"
        return prompt

    def _apply_template_vars(self, prompt: str) -> str:
        """Substitute template variables in the prompt."""
        for var_name, var_value in self._template_vars.items():
            placeholder = f"{{{var_name}}}"
            if placeholder in prompt:
                prompt = prompt.replace(placeholder, var_value)
        return prompt

    def _compress_content_whitespace(self, prompt: str) -> str:
        """Compress excessive whitespace in the prompt."""
        prompt = re.sub(r"\n{3,}", "\n\n", prompt)
        prompt = re.sub(r"[ \t]+", " ", prompt)
        prompt = re.sub(r" *\n", "\n", prompt)
        return prompt.strip()

    def _truncate_prompt(self, prompt: str) -> str:
        """Truncate the prompt if it exceeds max length."""
        if self._max_length is None or len(prompt) <= self._max_length:
            return prompt

        self._total_chars_removed += len(prompt) - self._max_length

        if self._truncation_strategy == "tail":
            return prompt[: self._max_length]
        elif self._truncation_strategy == "head":
            return prompt[-self._max_length :]
        elif self._truncation_strategy == "middle":
            half = self._max_length // 2
            return prompt[:half] + "..." + prompt[-half:]
        else:
            return prompt[: self._max_length]

    def _apply_custom_transformers(self, prompt: str) -> str:
        """Apply custom transformation functions."""
        for transformer in self._custom_transformers:
            try:
                prompt = transformer(prompt)
            except Exception as exc:
                self._logger.warning("Custom transformer failed: %s", exc)
        return prompt

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Transform the prompt."""
        prompt = data.get("prompt", "")
        original_len = len(prompt)

        prompt = self._apply_prefix_suffix(prompt)
        prompt = self._apply_template_vars(prompt)
        if self._compress_whitespace:
            prompt = self._compress_content_whitespace(prompt)
        if self._strip_trailing:
            prompt = prompt.strip()
        prompt = self._truncate_prompt(prompt)
        prompt = self._apply_custom_transformers(prompt)

        modified = prompt != data.get("prompt", "")
        if modified:
            self._transform_count += 1

        return HookResult.ok(
            data={**data, "prompt": prompt},
            modified=modified,
            original_length=original_len,
            transformed_length=len(prompt),
        )

    @property
    def transform_stats(self) -> Dict[str, Any]:
        """Transformation statistics."""
        return {
            "total_transforms": self._transform_count,
            "total_chars_removed": self._total_chars_removed,
        }


class ResponseTransformHook(BaseHook[Dict[str, Any]]):
    """Transforms API responses before they reach the caller.

    Applies post-processing, content extraction, format normalization,
    and response enrichment.
    """

    def __init__(
        self,
        extract_json: bool = False,
        strip_html: bool = False,
        normalize_whitespace: bool = False,
        extract_code_blocks: bool = False,
        format_markdown: bool = False,
        max_content_length: Optional[int] = None,
        content_processors: Optional[List[Callable[[str], str]]] = None,
        enrichments: Optional[List[Callable[[Dict[str, Any]], Dict[str, Any]]]] = None,
        priority: HookPriority = HookPriority.LOW,
    ) -> None:
        super().__init__(name="ResponseTransform", priority=priority)
        self._extract_json = extract_json
        self._strip_html = strip_html
        self._normalize_whitespace = normalize_whitespace
        self._extract_code_blocks = extract_code_blocks
        self._format_markdown = format_markdown
        self._max_content_length = max_content_length
        self._content_processors = content_processors or []
        self._enrichments = enrichments or []
        self._transform_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def _extract_json_from_content(self, text: str) -> Optional[Any]:
        """Try to extract JSON from response content."""
        patterns = [
            r"```json\s*\n(.*?)\n\s*```",
            r"```\s*\n(.*?)\n\s*```",
            r"(\{.*\})",
            r"(\[.*\])",
        ]
        for pattern in patterns:
            match = re.search(pattern, text, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(1))
                except json.JSONDecodeError:
                    continue
        return None

    def _strip_html_tags(self, text: str) -> str:
        """Remove HTML tags and decode entities."""
        text = re.sub(r"<[^>]+>", "", text)
        text = html.unescape(text)
        text = re.sub(r"&[a-zA-Z]+;", " ", text)
        text = re.sub(r"&#\d+;", " ", text)
        return text

    def _normalize_content_whitespace(self, text: str) -> str:
        """Normalize excessive whitespace."""
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r" *\n", "\n", text)
        return text.strip()

    def _extract_code_blocks(self, text: str) -> List[Dict[str, str]]:
        """Extract code blocks with language information."""
        blocks = []
        pattern = r"```(\w*)\s*\n(.*?)\n\s*```"
        for match in re.finditer(pattern, text, re.DOTALL):
            lang = match.group(1) or "unknown"
            code = match.group(2)
            blocks.append({"language": lang, "code": code})
        return blocks

    def _format_markdown_content(self, text: str) -> str:
        """Basic markdown formatting normalization."""
        text = re.sub(r"^#{1,6}\s+", lambda m: m.group(0).strip() + " ", text, flags=re.MULTILINE)
        text = re.sub(r"\*\*\s+", "**", text)
        text = re.sub(r"\s+\*\*", "**", text)
        return text

    def _apply_content_processors(self, content: str) -> str:
        """Apply content processing functions."""
        for processor in self._content_processors:
            try:
                content = processor(content)
            except Exception as exc:
                self._logger.warning("Content processor failed: %s", exc)
        return content

    def _apply_enrichments(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Apply response enrichments."""
        result = dict(data)
        for enrichment in self._enrichments:
            try:
                result = enrichment(result)
            except Exception as exc:
                self._logger.warning("Enrichment failed: %s", exc)
        return result

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Transform the response data."""
        result = dict(data)
        modified = False

        content = result.get("content", "")
        if not isinstance(content, str):
            return HookResult.ok(data=result)

        if self._strip_html:
            new_content = self._strip_html_tags(content)
            if new_content != content:
                content = new_content
                modified = True

        if self._normalize_whitespace:
            new_content = self._normalize_content_whitespace(content)
            if new_content != content:
                content = new_content
                modified = True

        content = self._apply_content_processors(content)

        if self._max_content_length and len(content) > self._max_content_length:
            content = content[: self._max_content_length] + "\n... [truncated]"
            modified = True

        result["content"] = content

        if self._extract_json:
            json_data = self._extract_json_from_content(content)
            if json_data is not None:
                result["extracted_json"] = json_data
                modified = True

        if self._extract_code_blocks:
            blocks = self._extract_code_blocks(content)
            if blocks:
                result["code_blocks"] = blocks
                modified = True

        if self._format_markdown:
            new_content = self._format_markdown_content(content)
            if new_content != content:
                result["content"] = new_content
                modified = True

        result = self._apply_enrichments(result)

        if modified:
            self._transform_count += 1

        return HookResult.ok(data=result, modified=modified)

    @property
    def transform_stats(self) -> Dict[str, Any]:
        """Transformation statistics."""
        return {
            "total_transforms": self._transform_count,
        }


class DataTransformHook(BaseHook[Dict[str, Any]]):
    """General-purpose data transformation hook.

    Applies field mapping, renaming, type conversion, flattening,
    and custom transformations to data dictionaries.
    """

    def __init__(
        self,
        field_mapping: Optional[Dict[str, str]] = None,
        field_removals: Optional[List[str]] = None,
        field_defaults: Optional[Dict[str, Any]] = None,
        type_conversions: Optional[Dict[str, type]] = None,
        flatten_nested: bool = False,
        flatten_separator: str = ".",
        custom_mappers: Optional[List[Callable[[Dict[str, Any]], Dict[str, Any]]]] = None,
        priority: HookPriority = HookPriority.LOW,
    ) -> None:
        super().__init__(name="DataTransform", priority=priority)
        self._field_mapping = field_mapping or {}
        self._field_removals = field_removals or []
        self._field_defaults = field_defaults or {}
        self._type_conversions = type_conversions or {}
        self._flatten_nested = flatten_nested
        self._flatten_separator = flatten_separator
        self._custom_mappers = custom_mappers or []
        self._transform_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def _rename_fields(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Rename fields according to the mapping."""
        result = {}
        for key, value in data.items():
            new_key = self._field_mapping.get(key, key)
            result[new_key] = value
        return result

    def _remove_fields(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Remove specified fields."""
        return {k: v for k, v in data.items() if k not in self._field_removals}

    def _apply_defaults(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Apply default values for missing fields."""
        result = dict(data)
        for key, default in self._field_defaults.items():
            if key not in result or result[key] is None:
                result[key] = default
        return result

    def _apply_type_conversions(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Convert field types."""
        result = dict(data)
        for field_name, target_type in self._type_conversions.items():
            if field_name in result:
                try:
                    result[field_name] = target_type(result[field_name])
                except (ValueError, TypeError) as exc:
                    self._logger.warning(
                        "Type conversion failed for '%s': %s", field_name, exc
                    )
        return result

    def _flatten_dict(
        self, data: Dict[str, Any], parent_key: str = "", sep: str = "."
    ) -> Dict[str, Any]:
        """Flatten a nested dictionary."""
        items = {}
        for key, value in data.items():
            new_key = f"{parent_key}{sep}{key}" if parent_key else key
            if isinstance(value, dict):
                items.update(self._flatten_dict(value, new_key, sep))
            elif isinstance(value, list):
                for i, item in enumerate(value):
                    list_key = f"{new_key}{sep}{i}"
                    if isinstance(item, dict):
                        items.update(self._flatten_dict(item, list_key, sep))
                    else:
                        items[list_key] = item
            else:
                items[new_key] = value
        return items

    def _apply_custom_mappers(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Apply custom mapping functions."""
        result = dict(data)
        for mapper in self._custom_mappers:
            try:
                result = mapper(result)
            except Exception as exc:
                self._logger.warning("Custom mapper failed: %s", exc)
        return result

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Apply data transformations."""
        result = dict(data)

        result = self._rename_fields(result)
        result = self._remove_fields(result)
        result = self._apply_defaults(result)
        result = self._apply_type_conversions(result)

        if self._flatten_nested:
            result = self._flatten_dict(result, sep=self._flatten_separator)

        result = self._apply_custom_mappers(result)

        modified = result != data
        if modified:
            self._transform_count += 1

        return HookResult.ok(data=result, modified=modified)

    @property
    def transform_stats(self) -> Dict[str, Any]:
        """Transformation statistics."""
        return {
            "total_transforms": self._transform_count,
            "field_mappings": len(self._field_mapping),
            "field_removals": len(self._field_removals),
        }


class FormatConversionHook(BaseHook[Dict[str, Any]]):
    """Converts data between different formats.

    Supports JSON, markdown, HTML, CSV, and custom format conversions
    for request/response data.
    """

    def __init__(
        self,
        input_format: str = "json",
        output_format: str = "json",
        csv_delimiter: str = ",",
        markdown_table: bool = False,
        html_wrapper: bool = False,
        custom_formatters: Optional[Dict[str, Callable[[Any], str]]] = None,
        priority: HookPriority = HookPriority.LOW,
    ) -> None:
        super().__init__(name="FormatConversion", priority=priority)
        self._input_format = input_format
        self._output_format = output_format
        self._csv_delimiter = csv_delimiter
        self._markdown_table = markdown_table
        self._html_wrapper = html_wrapper
        self._custom_formatters = custom_formatters or {}
        self._conversion_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def _to_json(self, data: Any) -> str:
        """Convert data to JSON string."""
        return json.dumps(data, indent=2, default=str, ensure_ascii=False)

    def _to_markdown(self, data: Any) -> str:
        """Convert data to markdown format."""
        if isinstance(data, dict):
            lines = []
            for key, value in data.items():
                if isinstance(value, (dict, list)):
                    lines.append(f"**{key}:**\n```\n{json.dumps(value, indent=2, default=str)}\n```")
                else:
                    lines.append(f"**{key}:** {value}")
            return "\n\n".join(lines)
        if isinstance(data, list):
            if self._markdown_table and data and isinstance(data[0], dict):
                return self._list_to_markdown_table(data)
            return "\n".join(f"- {item}" for item in data)
        return str(data)

    def _list_to_markdown_table(self, items: List[Dict[str, Any]]) -> str:
        """Convert a list of dicts to a markdown table."""
        if not items:
            return ""
        headers = list(items[0].keys())
        lines = [
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join("---" for _ in headers) + " |",
        ]
        for item in items:
            row = [str(item.get(h, "")) for h in headers]
            lines.append("| " + " | ".join(row) + " |")
        return "\n".join(lines)

    def _to_html(self, data: Any) -> str:
        """Convert data to basic HTML."""
        if isinstance(data, dict):
            rows = []
            for key, value in data.items():
                escaped_value = html.escape(str(value))
                rows.append(f"<tr><td><strong>{html.escape(str(key))}</strong></td><td>{escaped_value}</td></tr>")
            table = "<table>\n" + "\n".join(rows) + "\n</table>"
            if self._html_wrapper:
                return f"<div class='data-output'>\n{table}\n</div>"
            return table
        if isinstance(data, list):
            items = "\n".join(f"<li>{html.escape(str(item))}</li>" for item in data)
            return f"<ul>\n{items}\n</ul>"
        return f"<p>{html.escape(str(data))}</p>"

    def _to_csv(self, data: Any) -> str:
        """Convert data to CSV format."""
        if isinstance(data, list) and data and isinstance(data[0], dict):
            headers = list(data[0].keys())
            lines = [self._csv_delimiter.join(headers)]
            for item in data:
                row = [str(item.get(h, "")) for h in headers]
                lines.append(self._csv_delimiter.join(row))
            return "\n".join(lines)
        if isinstance(data, dict):
            lines = [self._csv_delimiter.join(["key", "value"])]
            for key, value in data.items():
                lines.append(self._csv_delimiter.join([str(key), str(value)]))
            return "\n".join(lines)
        return str(data)

    def _apply_format(self, data: Any) -> str:
        """Apply the output format conversion."""
        formatter = self._custom_formatters.get(self._output_format)
        if formatter:
            return formatter(data)

        formatters = {
            "json": self._to_json,
            "markdown": self._to_markdown,
            "html": self._to_html,
            "csv": self._to_csv,
            "text": lambda d: str(d),
        }
        formatter_func = formatters.get(self._output_format)
        if formatter_func:
            return formatter_func(data)
        return str(data)

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Convert data format."""
        content = data.get("content", data)

        formatted = self._apply_format(content)
        modified = formatted != content

        if modified:
            self._conversion_count += 1

        result = {**data, "content": formatted, "format": self._output_format}

        return HookResult.ok(
            data=result,
            modified=modified,
            input_format=self._input_format,
            output_format=self._output_format,
        )

    @property
    def conversion_stats(self) -> Dict[str, Any]:
        """Conversion statistics."""
        return {
            "total_conversions": self._conversion_count,
            "input_format": self._input_format,
            "output_format": self._output_format,
        }


class ContentNormalizationHook(BaseHook[Dict[str, Any]]):
    """Normalizes content across different sources and formats.

    Handles Unicode normalization, whitespace standardization,
    encoding fixes, and text cleanup.
    """

    def __init__(
        self,
        unicode_normalization: str = "NFKC",
        normalize_line_endings: bool = True,
        line_ending: str = "\n",
        strip_bom: bool = True,
        normalize_quotes: bool = False,
        fix_encoding: bool = True,
        custom_normalizers: Optional[List[Callable[[str], str]]] = None,
        priority: HookPriority = HookPriority.LOW,
    ) -> None:
        super().__init__(name="ContentNormalization", priority=priority)
        self._unicode_normalization = unicode_normalization
        self._normalize_line_endings = normalize_line_endings
        self._line_ending = line_ending
        self._strip_bom = strip_bom
        self._normalize_quotes = normalize_quotes
        self._fix_encoding = fix_encoding
        self._custom_normalizers = custom_normalizers or []
        self._normalization_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def _normalize_unicode(self, text: str) -> str:
        """Apply Unicode normalization."""
        import unicodedata
        return unicodedata.normalize(self._unicode_normalization, text)

    def _normalize_line_endings_func(self, text: str) -> str:
        """Normalize line endings to the configured style."""
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if self._line_ending != "\n":
            text = text.replace("\n", self._line_ending)
        return text

    def _strip_byte_order_mark(self, text: str) -> str:
        """Strip BOM from the beginning of text."""
        if text and ord(text[0]) == 0xFEFF:
            return text[1:]
        return text

    def _normalize_quotes_func(self, text: str) -> str:
        """Normalize smart quotes to straight quotes."""
        replacements = {
            "\u201c": '"', "\u201d": '"',
            "\u2018": "'", "\u2019": "'",
            "\u2013": "-", "\u2014": "-",
            "\u2026": "...",
        }
        for smart, straight in replacements.items():
            text = text.replace(smart, straight)
        return text

    def _fix_encoding_issues(self, text: str) -> str:
        """Fix common encoding issues."""
        replacements = {
            "Ã©": "é", "Ã¨": "è", "Ã ": "à",
            "Ã¢": "â", "Ã¤": "ä", "Ã¶": "ö",
            "Ã¼": "ü", "Ã±": "ñ", "Ã§": "ç",
        }
        for broken, correct in replacements.items():
            text = text.replace(broken, correct)
        return text

    def _apply_custom_normalizers(self, text: str) -> str:
        """Apply custom normalization functions."""
        for normalizer in self._custom_normalizers:
            try:
                text = normalizer(text)
            except Exception as exc:
                self._logger.warning("Custom normalizer failed: %s", exc)
        return text

    def _normalize_string(self, text: str) -> str:
        """Apply all normalization steps to a string."""
        if self._strip_bom:
            text = self._strip_byte_order_mark(text)
        if self._unicode_normalization:
            text = self._normalize_unicode(text)
        if self._normalize_line_endings:
            text = self._normalize_line_endings_func(text)
        if self._normalize_quotes:
            text = self._normalize_quotes_func(text)
        if self._fix_encoding:
            text = self._fix_encoding_issues(text)
        text = self._apply_custom_normalizers(text)
        return text

    def _normalize_dict(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Recursively normalize all string values in a dict."""
        result = {}
        for key, value in data.items():
            if isinstance(value, str):
                result[key] = self._normalize_string(value)
            elif isinstance(value, dict):
                result[key] = self._normalize_dict(value)
            elif isinstance(value, list):
                result[key] = [
                    self._normalize_string(item) if isinstance(item, str)
                    else self._normalize_dict(item) if isinstance(item, dict)
                    else item
                    for item in value
                ]
            else:
                result[key] = value
        return result

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Normalize content data."""
        original = json.dumps(data, default=str)
        normalized = self._normalize_dict(data)
        new_json = json.dumps(normalized, default=str)

        modified = original != new_json
        if modified:
            self._normalization_count += 1

        return HookResult.ok(data=normalized, modified=modified)

    @property
    def normalization_stats(self) -> Dict[str, Any]:
        """Normalization statistics."""
        return {
            "total_normalizations": self._normalization_count,
            "unicode_form": self._unicode_normalization,
        }
