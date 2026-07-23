"""
JSON / XML / Markdown parsers for the Multi-Agent Engineering System.

Provides streaming, schema-validated JSON parsing, XPath-based XML querying,
and Markdown frontmatter extraction, table parsing, and code-block extraction.
"""

from __future__ import annotations

import io
import json
import re
import yaml
from dataclasses import dataclass, field
from typing import (
    Any,
    Callable,
    Dict,
    Iterator,
    List,
    Optional,
    Sequence,
    Tuple,
    Type,
    Union,
)

import xml.etree.ElementTree as ET
from xml.etree.ElementTree import Element, ParseError as XMLError

try:
    import jsonschema

    HAS_JSONSCHEMA = True
except ImportError:
    HAS_JSONSCHEMA = False

import logging

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class ParseResult:
    """Wrapper around a parsed output with metadata."""
    data: Any
    format: str
    warnings: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return self.data is not None


@dataclass
class MarkdownTable:
    """Structured representation of a Markdown table."""
    headers: List[str]
    rows: List[List[str]]
    alignment: List[str]  # 'left', 'center', 'right', 'none'

    def to_dicts(self) -> List[Dict[str, str]]:
        """Convert rows to list of dicts keyed by header."""
        return [dict(zip(self.headers, row)) for row in self.rows]

    def __len__(self) -> int:
        return len(self.rows)


@dataclass
class CodeBlock:
    """Extracted fenced code block."""
    language: str
    code: str
    line_start: int
    line_end: int


@dataclass
class Frontmatter:
    """YAML frontmatter parsed from a Markdown document."""
    data: Dict[str, Any]
    body: str
    raw: str


# ---------------------------------------------------------------------------
# JSON Parser
# ---------------------------------------------------------------------------

class JSONParser:
    """Production-grade JSON parser with streaming, schema validation, and
    custom type coercion.

    Features
    --------
    * Streaming JSON line-by-line (JSONL / NDJSON).
    * JSON Schema validation via ``jsonschema`` (optional dependency).
    * Custom decoder hooks for ``datetime``, ``Decimal``, etc.
    * Tolerant mode that recovers from trailing commas / comments.
    """

    def __init__(
        self,
        schema: Optional[Dict[str, Any]] = None,
        strict: bool = True,
        custom_decoder: Optional[Callable[[str], Any]] = None,
    ) -> None:
        self.schema = schema
        self.strict = strict
        self.custom_decoder = custom_decoder
        if schema and not HAS_JSONSCHEMA:
            logger.warning(
                "jsonschema package not installed; schema validation disabled"
            )

    # -- core helpers -------------------------------------------------------

    def parse(self, text: str) -> ParseResult:
        """Parse a JSON string into Python objects.

        Parameters
        ----------
        text:
            Raw JSON text.

        Returns
        -------
        ParseResult
            Parsed data wrapped with metadata.

        Raises
        ------
        json.JSONDecodeError
            If the input is not valid JSON (and *strict* is ``True``).
        ValueError
            If schema validation fails.
        """
        warnings: List[str] = []
        if not self.strict:
            text, warn = self._tolerant_preprocess(text)
            warnings.extend(warn)

        data = json.loads(text)
        data = self._apply_custom_decoder(data)
        data = self._validate(data)

        return ParseResult(
            data=data,
            format="json",
            warnings=warnings,
            metadata={"length": len(text)},
        )

    def parse_file(self, path: str, encoding: str = "utf-8") -> ParseResult:
        """Read and parse a JSON file."""
        with open(path, "r", encoding=encoding) as fh:
            return self.parse(fh.read())

    def parse_bytes(self, data: bytes, encoding: str = "utf-8") -> ParseResult:
        """Parse JSON from raw bytes."""
        return self.parse(data.decode(encoding))

    # -- streaming ----------------------------------------------------------

    def stream_lines(self, source: Union[str, io.IOBase]) -> Iterator[ParseResult]:
        """Yield ``ParseResult`` for each line in a JSONL / NDJSON stream.

        Parameters
        ----------
        source:
            A file path **or** an open file-like object.
        """
        if isinstance(source, str):
            fh = open(source, "r", encoding="utf-8")  # noqa: SIM115
            should_close = True
        else:
            fh = source  # type: ignore[assignment]
            should_close = False

        try:
            for lineno, line in enumerate(fh, start=1):
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    yield self.parse(stripped)
                except json.JSONDecodeError as exc:
                    if self.strict:
                        raise
                    logger.warning("Skipping malformed line %d: %s", lineno, exc)
        finally:
            if should_close:
                fh.close()  # type: ignore[union-attr]

    def stream_array(self, text: str) -> Iterator[ParseResult]:
        """Incrementally parse a top-level JSON array using a character-by-character
        bracket counter so we don't need to hold the whole string in memory for
        the decoder.

        Yields one ``ParseResult`` per array element.
        """
        decoder = json.JSONDecoder()
        idx = 0
        length = len(text)

        # skip leading whitespace until '['
        while idx < length and text[idx] in " \t\n\r":
            idx += 1
        if idx >= length or text[idx] != "[":
            raise json.JSONDecodeError("Expected '['", text, idx)
        idx += 1

        while idx < length:
            while idx < length and text[idx] in " \t\n\r,":
                idx += 1
            if idx >= length or text[idx] == "]":
                break
            obj, end = decoder.raw_decode(text, idx)
            yield ParseResult(data=self._apply_custom_decoder(obj), format="json")
            idx = end

    # -- internal -----------------------------------------------------------

    @staticmethod
    def _tolerant_preprocess(text: str) -> Tuple[str, List[str]]:
        """Strip comments and trailing commas for non-strict parsing."""
        warnings: List[str] = []
        # single-line comments (not inside strings)
        cleaned = re.sub(r"//[^\n]*", "", text)
        # trailing commas before } or ]
        cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
        if cleaned != text:
            warnings.append("Tolerant mode applied: comments/trailing commas removed")
        return cleaned, warnings

    def _apply_custom_decoder(self, obj: Any) -> Any:
        """Recursively apply *custom_decoder* to leaf values."""
        if self.custom_decoder is None:
            return obj
        if isinstance(obj, dict):
            return {k: self._apply_custom_decoder(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self._apply_custom_decoder(v) for v in obj]
        return self.custom_decoder(obj)

    def _validate(self, data: Any) -> Any:
        """Validate *data* against the schema if one was provided."""
        if self.schema is None or not HAS_JSONSCHEMA:
            return data
        try:
            jsonschema.validate(instance=data, schema=self.schema)
        except jsonschema.ValidationError as exc:
            raise ValueError(f"Schema validation failed: {exc.message}") from exc
        return data


# ---------------------------------------------------------------------------
# XML Parser
# ---------------------------------------------------------------------------

class XMLParser:
    """XML parser with XPath querying, namespace support, and dict conversion.

    Uses the stdlib ``xml.etree.ElementTree`` so no extra dependencies are
    required.  For XPath 2.0+ consider swapping in ``lxml``.
    """

    def __init__(self, default_namespace: Optional[str] = None) -> None:
        self.default_namespace = default_namespace
        self._ns_map: Dict[str, str] = {}
        if default_namespace:
            self._ns_map["default"] = default_namespace

    # -- parsing ------------------------------------------------------------

    def parse(self, text: str) -> ParseResult:
        """Parse XML from a string.

        Returns
        -------
        ParseResult
            ``data`` is the root ``Element``.
        """
        try:
            root = ET.fromstring(text)
        except XMLError as exc:
            raise ValueError(f"Invalid XML: {exc}") from exc
        return ParseResult(
            data=root,
            format="xml",
            metadata={"tag": root.tag},
        )

    def parse_file(self, path: str, encoding: str = "utf-8") -> ParseResult:
        """Parse XML from a file path."""
        tree = ET.parse(path)  # noqa: S314 – trusted source
        return ParseResult(
            data=tree.getroot(),
            format="xml",
            metadata={"tag": tree.getroot().tag},
        )

    # -- XPath --------------------------------------------------------------

    def find(self, root: Element, xpath: str) -> List[Element]:
        """Return all elements matching *xpath*.

        Namespaces declared in ``self._ns_map`` are available as prefix in the
        expression (e.g. ``default:tag``).
        """
        if self._ns_map:
            return list(root.iterfind(xpath, self._ns_map))
        return list(root.iterfind(xpath))

    def find_one(self, root: Element, xpath: str) -> Optional[Element]:
        """Return the first matching element or ``None``."""
        results = self.find(root, xpath)
        return results[0] if results else None

    def find_text(self, root: Element, xpath: str, default: str = "") -> str:
        """Return the text content of the first match, or *default*."""
        el = self.find_one(root, xpath)
        return (el.text or "").strip() if el is not None else default

    def find_all_text(self, root: Element, xpath: str) -> List[str]:
        """Return text content of every matching element."""
        return [(el.text or "").strip() for el in self.find(root, xpath)]

    # -- conversion ---------------------------------------------------------

    def to_dict(self, element: Element) -> Dict[str, Any]:
        """Recursively convert an ``Element`` tree to a nested dict.

        Attributes are stored under an ``@attr`` key; child elements are keyed
        by tag name (lists when there are duplicates).
        """
        result: Dict[str, Any] = {}
        if element.attrib:
            result["@attributes"] = dict(element.attrib)
        text = (element.text or "").strip()
        children = list(element)
        if not children:
            result["#text"] = text
            return result
        for child in children:
            child_dict = self.to_dict(child)
            tag = child.tag
            if tag in result:
                if not isinstance(result[tag], list):
                    result[tag] = [result[tag]]
                result[tag].append(child_dict)
            else:
                result[tag] = child_dict
        return result

    # -- namespace helpers --------------------------------------------------

    def register_namespace(self, prefix: str, uri: str) -> None:
        """Register a namespace prefix for XPath queries."""
        self._ns_map[prefix] = uri

    # -- serialisation ------------------------------------------------------

    @staticmethod
    def to_string(element: Element, encoding: str = "unicode") -> str:
        """Serialize an ``Element`` back to a string."""
        return ET.tostring(element, encoding=encoding, method="xml")


# ---------------------------------------------------------------------------
# Markdown Parser
# ---------------------------------------------------------------------------

class MarkdownParser:
    """Markdown document parser with frontmatter extraction, table detection,
    and fenced-code-block extraction.

    This is a *structural* parser — it does not render Markdown to HTML.
    """

    # -- frontmatter --------------------------------------------------------

    @staticmethod
    def extract_frontmatter(text: str) -> Frontmatter:
        """Extract YAML frontmatter delimited by ``---``.

        Returns
        -------
        Frontmatter
            ``data`` is the parsed YAML dict, ``body`` is the remaining Markdown.
        """
        pattern = re.compile(
            r"^---\s*\n(.*?)\n---\s*\n(.*)", re.DOTALL
        )
        match = pattern.match(text)
        if not match:
            return Frontmatter(data={}, body=text, raw="")
        raw_fm = match.group(1)
        body = match.group(2)
        try:
            data = yaml.safe_load(raw_fm) or {}
        except yaml.YAMLError as exc:
            logger.warning("Failed to parse YAML frontmatter: %s", exc)
            data = {}
        return Frontmatter(data=data, body=body, raw=raw_fm)

    # -- tables -------------------------------------------------------------

    @staticmethod
    def parse_tables(text: str) -> List[MarkdownTable]:
        """Detect and parse Markdown tables into ``MarkdownTable`` objects."""
        tables: List[MarkdownTable] = []
        lines = text.splitlines()
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            # a table row starts and ends with '|'
            if line.startswith("|") and i + 1 < len(lines):
                separator = lines[i + 1].strip()
                if re.match(r"^\|[\s:|-]+\|$", separator):
                    # we have a table
                    headers = [
                        c.strip() for c in line.strip("|").split("|")
                    ]
                    alignment = [
                        MarkdownParser._parse_alignment(c)
                        for c in separator.strip("|").split("|")
                    ]
                    rows: List[List[str]] = []
                    j = i + 2
                    while j < len(lines):
                        row_line = lines[j].strip()
                        if not row_line.startswith("|"):
                            break
                        rows.append(
                            [c.strip() for c in row_line.strip("|").split("|")]
                        )
                        j += 1
                    tables.append(
                        MarkdownTable(headers=headers, rows=rows, alignment=alignment)
                    )
                    i = j
                    continue
            i += 1
        return tables

    @staticmethod
    def _parse_alignment(cell: str) -> str:
        cell = cell.strip()
        if cell.startswith(":") and cell.endswith(":"):
            return "center"
        if cell.endswith(":"):
            return "right"
        if cell.startswith(":"):
            return "left"
        return "none"

    # -- code blocks --------------------------------------------------------

    @staticmethod
    def extract_code_blocks(text: str) -> List[CodeBlock]:
        """Extract fenced code blocks (`````language``)."""
        pattern = re.compile(
            r"^```(\w*)\s*\n(.*?)^```", re.MULTILINE | re.DOTALL
        )
        blocks: List[CodeBlock] = []
        for match in pattern.finditer(text):
            lang = match.group(1) or ""
            code = match.group(2)
            line_start = text[: match.start()].count("\n") + 1
            line_end = line_start + code.count("\n") + 1
            blocks.append(
                CodeBlock(
                    language=lang,
                    code=code.rstrip("\n"),
                    line_start=line_start,
                    line_end=line_end,
                )
            )
        return blocks

    # -- headings ------------------------------------------------------------

    @staticmethod
    def extract_headings(text: str) -> List[Tuple[int, str]]:
        """Return ``(level, title)`` for every ATX heading."""
        headings: List[Tuple[int, str]] = []
        for match in re.finditer(r"^(#{1,6})\s+(.+)$", text, re.MULTILINE):
            headings.append((len(match.group(1)), match.group(2).strip()))
        return headings

    # -- links / images -----------------------------------------------------

    @staticmethod
    def extract_links(text: str) -> List[Dict[str, str]]:
        """Return a list of link dicts with ``text``, ``url``, and ``title``."""
        pattern = re.compile(
            r"\[([^\]]+)\]\(([^)\s]+)(?:\s+\"([^\"]*)\")?\)"
        )
        return [
            {"text": m.group(1), "url": m.group(2), "title": m.group(3) or ""}
            for m in pattern.finditer(text)
        ]

    @staticmethod
    def extract_images(text: str) -> List[Dict[str, str]]:
        """Return a list of image dicts with ``alt``, ``url``, and ``title``."""
        pattern = re.compile(
            r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"([^\"]*)\")?\)"
        )
        return [
            {"alt": m.group(1), "url": m.group(2), "title": m.group(3) or ""}
            for m in pattern.finditer(text)
        ]

    # -- inline formatting --------------------------------------------------

    @staticmethod
    def strip_inline_formatting(text: str) -> str:
        """Remove bold, italic, code, and link markup, returning plain text."""
        text = re.sub(r"```.*?```", "", text)          # inline code
        text = re.sub(r"`([^`]+)`", r"\1", text)       # single backtick
        text = re.sub(r"\*\*\*(.+?)\*\*\*", r"\1", text)  # bold+italic
        text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)       # bold
        text = re.sub(r"\*(.+?)\*", r"\1", text)           # italic
        text = re.sub(r"__(.+?)__", r"\1", text)           # bold underscore
        text = re.sub(r"_(.+?)_", r"\1", text)             # italic underscore
        text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)  # links
        return text

    # -- combined -----------------------------------------------------------

    def parse_document(self, text: str) -> Dict[str, Any]:
        """Full structural parse returning a dict with all extracted components.

        Keys: ``frontmatter``, ``body``, ``headings``, ``tables``,
        ``code_blocks``, ``links``, ``images``.
        """
        fm = self.extract_frontmatter(text)
        body = fm.body
        return {
            "frontmatter": fm.data,
            "body": body,
            "headings": self.extract_headings(body),
            "tables": self.parse_tables(body),
            "code_blocks": self.extract_code_blocks(body),
            "links": self.extract_links(body),
            "images": self.extract_images(body),
        }


# ---------------------------------------------------------------------------
# Markdown-to-plaintext converter
# ---------------------------------------------------------------------------

class MarkdownToText:
    """Convert Markdown to plain text by stripping all formatting."""

    @staticmethod
    def convert(text: str) -> str:
        """Strip Markdown formatting and return plain text."""
        # remove frontmatter
        text = re.sub(r"^---\s*\n.*?\n---\s*\n", "", text, flags=re.DOTALL)
        # remove fenced code blocks (keep content)
        text = re.sub(r"```(?:\w*)\s*\n(.*?)^```", r"\1", text, flags=re.MULTILINE | re.DOTALL)
        # remove inline code
        text = re.sub(r"`([^`]+)`", r"\1", text)
        # remove images
        text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
        # remove links (keep text)
        text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
        # remove headings (keep text)
        text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
        # remove bold / italic
        text = re.sub(r"\*\*\*(.+?)\*\*\*", r"\1", text)
        text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
        text = re.sub(r"\*(.+?)\*", r"\1", text)
        text = re.sub(r"__(.+?)__", r"\1", text)
        text = re.sub(r"_(.+?)_", r"\1", text)
        # remove blockquotes
        text = re.sub(r"^>\s?", "", text, flags=re.MULTILINE)
        # remove horizontal rules
        text = re.sub(r"^[-*_]{3,}\s*$", "", text, flags=re.MULTILINE)
        # collapse multiple blank lines
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()


# ---------------------------------------------------------------------------
# Batch parsing helper
# ---------------------------------------------------------------------------

class BatchParser:
    """Parse multiple documents in a batch, collecting results and errors."""

    def __init__(self, parser: Union[JSONParser, XMLParser, MarkdownParser]) -> None:
        self._parser = parser

    def parse_many(
        self, texts: List[str], strict: bool = True,
    ) -> Tuple[List[ParseResult], List[Tuple[int, str]]]:
        """Parse a list of texts.

        Returns
        -------
        (results, errors)
            *results* has one ``ParseResult`` per successfully parsed text.
            *errors* has ``(index, message)`` tuples for failures.
        """
        results: List[ParseResult] = []
        errors: List[Tuple[int, str]] = []
        for idx, text in enumerate(texts):
            try:
                results.append(self._parser.parse(text))
            except Exception as exc:
                if strict:
                    raise
                errors.append((idx, str(exc)))
                logger.warning("Batch parse error at index %d: %s", idx, exc)
        return results, errors

    def parse_files(
        self, paths: List[str], encoding: str = "utf-8",
    ) -> Tuple[List[ParseResult], List[Tuple[str, str]]]:
        """Parse a list of file paths.

        Returns
        -------
        (results, errors)
            *errors* has ``(path, message)`` tuples for failures.
        """
        results: List[ParseResult] = []
        errors: List[Tuple[str, str]] = []
        for path in paths:
            try:
                results.append(self._parser.parse_file(path, encoding))
            except Exception as exc:
                errors.append((path, str(exc)))
                logger.warning("File parse error %s: %s", path, exc)
        return results, errors


# ---------------------------------------------------------------------------
# Convenience wrappers
# ---------------------------------------------------------------------------

def parse_json(text: str, **kwargs: Any) -> ParseResult:
    """One-shot JSON parse."""
    return JSONParser(**kwargs).parse(text)


def parse_xml(text: str, **kwargs: Any) -> ParseResult:
    """One-shot XML parse."""
    return XMLParser(**kwargs).parse(text)


def parse_markdown(text: str) -> Dict[str, Any]:
    """One-shot Markdown structural parse."""
    return MarkdownParser().parse_document(text)


def markdown_to_text(text: str) -> str:
    """One-shot Markdown-to-plaintext conversion."""
    return MarkdownToText.convert(text)
