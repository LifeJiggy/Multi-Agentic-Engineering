"""
Prompt Template Engine for the Multi-Agent Engineering System.

Provides a full-featured template engine with Mustache/Handlebars-style
variable interpolation, conditional blocks, loops, nested composition,
validation, model-specific format adaptation, and template caching.

Example usage::

    engine = PromptEngine()
    engine.register_template("greeting", "Hello {{name}}, welcome to {{product}}!")
    result = engine.render("greeting", {"name": "Alice", "product": "MARS"})
    # result == "Hello Alice, welcome to MARS!"
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from enum import Enum
from typing import (
    Any,
    Callable,
    Dict,
    Iterator,
    List,
    Optional,
    Pattern,
    Set,
    Tuple,
    Union,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants & regex patterns
# ---------------------------------------------------------------------------

_VARIABLE_RE = re.compile(
    r"\{\{(\s*#if\s+|\s*#else\s*|\s*/if\s*|\s*#each\s+|\s*/each\s*|\s*#with\s+|\s*/with\s*|\s*#unless\s+|\s*/unless\s*|\s*!partial\s+|\s*!validate\s+)?\s*(.+?)\s*\}\}"
)
_SPLITTER_RE = re.compile(r"(\{\{.+?\}\})")
_IF_RE = re.compile(r"\{\{#if\s+([\w.]+)\s*\}\}")
_ELSE_RE = re.compile(r"\{\{#else\}\}")
_END_IF_RE = re.compile(r"\{\{#?/?if\}\}")
_EACH_RE = re.compile(r"\{\{#each\s+([\w.]+)\s*\}\}")
_END_EACH_RE = re.compile(r"\{\{/?each\}\}")
_WITH_RE = re.compile(r"\{\{#with\s+([\w.]+)\s*\}\}")
_END_WITH_RE = re.compile(r"\{\{/?with\}\}")
_UNLESS_RE = re.compile(r"\{\{#unless\s+([\w.]+)\s*\}\}")
_END_UNLESS_RE = re.compile(r"\{\{/?unless\}\}")
_PARTIAL_RE = re.compile(r"\{\{(?:!partial|>)\s*([\w.]+)\s*\}\}")
_VALIDATE_RE = re.compile(r"\{\{!validate\s+([\w.]+(?:\s+[\w.]+)*)\s*\}\}")
_VAR_RE = re.compile(r"\{\{([\w.]+)\}\}")
_NESTED_VAR_RE = re.compile(r"\{\{([\w.]+(?:\.[\w.]+)+)\}\}")


class ModelFormat(Enum):
    """Supported model-specific output formats."""

    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    AZURE = "azure"
    GEMINI = "gemini"
    MISTRAL = "mistral"
    LLAMA = "llama"
    GENERIC = "generic"


class TemplateNodeType(Enum):
    """Types of nodes in a parsed template AST."""

    TEXT = "text"
    VARIABLE = "variable"
    CONDITIONAL = "conditional"
    LOOP = "loop"
    WITH_SCOPE = "with_scope"
    UNLESS = "unless"
    PARTIAL = "partial"
    VALIDATE = "validate"


@dataclass
class TemplateVariable:
    """Metadata for a template variable."""

    name: str
    required: bool = True
    default: Any = None
    description: str = ""
    var_type: str = "str"
    validator: Optional[Callable[[Any], bool]] = None

    def validate(self, value: Any) -> bool:
        if self.validator is not None:
            return self.validator(value)
        return True


@dataclass
class ValidationError:
    """A validation error found during template rendering."""

    variable: str
    message: str
    expected_type: Optional[str] = None


@dataclass
class RenderResult:
    """Result of a template rendering operation."""

    content: str
    rendered: bool = True
    errors: List[ValidationError] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    variables_used: Set[str] = field(default_factory=set)
    partials_loaded: Set[str] = field(default_factory=set)
    render_time_ms: float = 0.0
    cache_hit: bool = False

    @property
    def success(self) -> bool:
        return self.rendered and len(self.errors) == 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "content": self.content,
            "rendered": self.rendered,
            "errors": [{"variable": e.variable, "message": e.message} for e in self.errors],
            "warnings": self.warnings,
            "variables_used": sorted(self.variables_used),
            "partials_loaded": sorted(self.partials_loaded),
            "render_time_ms": self.render_time_ms,
            "cache_hit": self.cache_hit,
        }


@dataclass
class TemplateDefinition:
    """A stored template definition with metadata."""

    name: str
    content: str
    version: int = 1
    description: str = ""
    variables: Dict[str, TemplateVariable] = field(default_factory=dict)
    tags: Set[str] = field(default_factory=set)
    model_format: ModelFormat = ModelFormat.GENERIC
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    checksum: str = ""
    compiled: Optional[str] = None

    def __post_init__(self) -> None:
        if not self.checksum:
            self.checksum = hashlib.sha256(self.content.encode()).hexdigest()

    def invalidate(self) -> None:
        self.checksum = hashlib.sha256(self.content.encode()).hexdigest()
        self.compiled = None
        self.updated_at = time.time()


# ---------------------------------------------------------------------------
# Template Cache (LRU with TTL)
# ---------------------------------------------------------------------------


class TemplateCache:
    """LRU template cache with TTL expiration and size limits."""

    def __init__(self, max_size: int = 256, ttl_seconds: float = 300.0) -> None:
        self._cache: OrderedDict[str, Tuple[str, float]] = OrderedDict()
        self._max_size = max_size
        self._ttl = ttl_seconds
        self._hits = 0
        self._misses = 0
        self._lock = threading.Lock()

    def get(self, key: str) -> Optional[str]:
        with self._lock:
            if key in self._cache:
                entry, ts = self._cache[key]
                if time.time() - ts < self._ttl:
                    self._cache.move_to_end(key)
                    self._hits += 1
                    return entry
                del self._cache[key]
            self._misses += 1
            return None

    def put(self, key: str, value: str) -> None:
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
            self._cache[key] = (value, time.time())
            while len(self._cache) > self._max_size:
                self._cache.popitem(last=False)

    def invalidate(self, key: Optional[str] = None) -> None:
        with self._lock:
            if key is not None:
                self._cache.pop(key, None)
            else:
                self._cache.clear()

    @property
    def stats(self) -> Dict[str, Any]:
        total = self._hits + self._misses
        return {
            "hits": self._hits,
            "misses": self._misses,
            "hit_rate": self._hits / total if total else 0.0,
            "size": len(self._cache),
            "max_size": self._max_size,
        }


# ---------------------------------------------------------------------------
# Template Parser – produces a lightweight AST
# ---------------------------------------------------------------------------


class _Node:
    """Base node in the template AST."""

    __slots__ = ("type",)

    def __init__(self, node_type: TemplateNodeType) -> None:
        self.type = node_type


class _TextNode(_Node):
    __slots__ = ("text",)

    def __init__(self, text: str) -> None:
        super().__init__(TemplateNodeType.TEXT)
        self.text = text


class _VarNode(_Node):
    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        super().__init__(TemplateNodeType.VARIABLE)
        self.name = name


class _IfNode(_Node):
    __slots__ = ("condition", "then_branch", "else_branch")

    def __init__(
        self,
        condition: str,
        then_branch: List[_Node],
        else_branch: Optional[List[_Node]] = None,
    ) -> None:
        super().__init__(TemplateNodeType.CONDITIONAL)
        self.condition = condition
        self.then_branch = then_branch
        self.else_branch = else_branch or []


class _EachNode(_Node):
    __slots__ = ("_iterable_name", "body")

    def __init__(self, iterable_name: str, body: List[_Node]) -> None:
        super().__init__(TemplateNodeType.LOOP)
        self._iterable_name = iterable_name
        self.body = body

    @property
    def iterable_name(self) -> str:
        return self._iterable_name


class _WithNode(_Node):
    __slots__ = ("scope_name", "body")

    def __init__(self, scope_name: str, body: List[_Node]) -> None:
        super().__init__(TemplateNodeType.WITH_SCOPE)
        self.scope_name = scope_name
        self.body = body


class _UnlessNode(_Node):
    __slots__ = ("condition", "body")

    def __init__(self, condition: str, body: List[_Node]) -> None:
        super().__init__(TemplateNodeType.UNLESS)
        self.condition = condition
        self.body = body


class _PartialNode(_Node):
    __slots__ = ("partial_name",)

    def __init__(self, partial_name: str) -> None:
        super().__init__(TemplateNodeType.PARTIAL)
        self.partial_name = partial_name


class _ValidateNode(_Node):
    __slots__ = ("variable_names",)

    def __init__(self, variable_names: List[str]) -> None:
        super().__init__(TemplateNodeType.VALIDATE)
        self.variable_names = variable_names


class TemplateParser:
    """Parses a template string into an AST of _Node objects."""

    def parse(self, template: str) -> List[_Node]:
        nodes, _ = self._parse_block(template, 0, len(template), end_tokens=set())
        return nodes

    def _parse_block(
        self,
        template: str,
        start: int,
        end: int,
        end_tokens: Set[str],
    ) -> Tuple[List[_Node], int]:
        nodes: List[_Node] = []
        pos = start

        while pos < end:
            match = _SPLITTER_RE.search(template, pos)
            if not match or match.start() >= end:
                text = template[pos:end]
                if text:
                    nodes.append(_TextNode(text))
                break

            if match.start() > pos:
                nodes.append(_TextNode(template[pos : match.start()]))

            tag = match.group(0)

            if tag in ("{{/if}}", "{{/each}}", "{{/with}}", "{{/unless}}"):
                pos = match.end()
                break

            if tag == "{{#else}}" and "{{#else}}" in end_tokens:
                pos = match.start()
                break

            pos = match.end()

            if_match = _IF_RE.match(tag)
            if if_match:
                condition = if_match.group(1)
                body, pos = self._parse_block(template, pos, end, end_tokens | {"{{/if}}", "{{#else}}"})
                else_branch: Optional[List[_Node]] = None
                if pos < end:
                    peek = _SPLITTER_RE.match(template, pos)
                    if peek and _ELSE_RE.match(peek.group(0)):
                        pos = peek.end()
                        else_branch, pos = self._parse_block(
                            template, pos, end, end_tokens | {"{{/if}}"}
                        )
                if pos < end:
                    end_match = _SPLITTER_RE.match(template, pos)
                    if end_match:
                        pos = end_match.end()
                nodes.append(_IfNode(condition, body, else_branch))
                continue

            each_match = _EACH_RE.match(tag)
            if each_match:
                iterable = each_match.group(1)
                body, pos = self._parse_block(template, pos, end, end_tokens | {"{{/each}}"})
                if pos < end:
                    end_match = _SPLITTER_RE.match(template, pos)
                    if end_match:
                        pos = end_match.end()
                nodes.append(_EachNode(iterable, body))
                continue

            with_match = _WITH_RE.match(tag)
            if with_match:
                scope = with_match.group(1)
                body, pos = self._parse_block(template, pos, end, end_tokens | {"{{/with}}"})
                if pos < end:
                    end_match = _SPLITTER_RE.match(template, pos)
                    if end_match:
                        pos = end_match.end()
                nodes.append(_WithNode(scope, body))
                continue

            unless_match = _UNLESS_RE.match(tag)
            if unless_match:
                condition = unless_match.group(1)
                body, pos = self._parse_block(
                    template, pos, end, end_tokens | {"{{/unless}}"}
                )
                if pos < end:
                    end_match = _SPLITTER_RE.match(template, pos)
                    if end_match:
                        pos = end_match.end()
                nodes.append(_UnlessNode(condition, body))
                continue

            partial_match = _PARTIAL_RE.match(tag)
            if partial_match:
                nodes.append(_PartialNode(partial_match.group(1)))
                continue

            validate_match = _VALIDATE_RE.match(tag)
            if validate_match:
                var_names = validate_match.group(1).split()
                nodes.append(_ValidateNode(var_names))
                continue

            var_match = _VAR_RE.match(tag)
            if var_match:
                nodes.append(_VarNode(var_match.group(1)))
                continue

            nodes.append(_TextNode(tag))

        return (nodes, pos)


# ---------------------------------------------------------------------------
# Template Renderer
# ---------------------------------------------------------------------------


class TemplateRenderer:
    """Renders a parsed AST against a context dictionary."""

    def __init__(self, partials: Optional[Dict[str, List[_Node]]] = None) -> None:
        self._partials = partials or {}
        self._variables_used: Set[str] = set()
        self._partials_loaded: Set[str] = set()
        self._errors: List[ValidationError] = []

    @property
    def variables_used(self) -> Set[str]:
        return self._variables_used

    @property
    def partials_loaded(self) -> Set[str]:
        return self._partials_loaded

    @property
    def errors(self) -> List[ValidationError]:
        return self._errors

    def render(self, nodes: List[_Node], context: Dict[str, Any]) -> str:
        self._variables_used = set()
        self._partials_loaded = set()
        self._errors = []
        return self._render_nodes(nodes, context)

    def _resolve(self, name: str, context: Dict[str, Any]) -> Any:
        self._variables_used.add(name)
        parts = name.split(".")
        current: Any = context
        for part in parts:
            if isinstance(current, dict):
                current = current.get(part)
            else:
                return None
            if current is None:
                return None
        return current

    def _to_bool(self, value: Any) -> bool:
        if value is None:
            return False
        if isinstance(value, bool):
            return value
        if isinstance(value, (list, dict, str)):
            return len(value) > 0
        if isinstance(value, (int, float)):
            return value != 0
        return bool(value)

    def _render_nodes(self, nodes: List[_Node], context: Dict[str, Any]) -> str:
        parts: List[str] = []
        for node in nodes:
            if node.type == TemplateNodeType.TEXT:
                parts.append(node.text)
            elif node.type == TemplateNodeType.VARIABLE:
                node_var = node  # type: _VarNode
                value = self._resolve(node_var.name, context)
                if value is None:
                    self._errors.append(
                        ValidationError(
                            variable=node_var.name,
                            message=f"Variable '{node_var.name}' is undefined",
                        )
                    )
                    parts.append("")
                else:
                    parts.append(self._format_value(value))
            elif node.type == TemplateNodeType.CONDITIONAL:
                node_if = node  # type: _IfNode
                value = self._resolve(node_if.condition, context)
                if self._to_bool(value):
                    parts.append(self._render_nodes(node_if.then_branch, context))
                elif node_if.else_branch:
                    parts.append(self._render_nodes(node_if.else_branch, context))
            elif node.type == TemplateNodeType.LOOP:
                node_each = node  # type: _EachNode
                iterable = self._resolve(node_each.iterable_name, context)
                if iterable is None:
                    self._errors.append(
                        ValidationError(
                            variable=node_each.iterable_name,
                            message=f"Iterable '{node_each.iterable_name}' is undefined",
                        )
                    )
                elif isinstance(iterable, (list, tuple)):
                    for idx, item in enumerate(iterable):
                        loop_ctx = dict(context)
                        if isinstance(item, dict):
                            loop_ctx.update(item)
                        else:
                            loop_ctx["item"] = item
                        loop_ctx["index"] = idx
                        loop_ctx["first"] = idx == 0
                        loop_ctx["last"] = idx == len(iterable) - 1
                        loop_ctx["length"] = len(iterable)
                        parts.append(self._render_nodes(node_each.body, loop_ctx))
                elif isinstance(iterable, dict):
                    for key, val in iterable.items():
                        loop_ctx = dict(context)
                        loop_ctx["key"] = key
                        loop_ctx["value"] = val
                        loop_ctx["item"] = val
                        parts.append(self._render_nodes(node_each.body, loop_ctx))
            elif node.type == TemplateNodeType.WITH_SCOPE:
                node_with = node  # type: _WithNode
                scope = self._resolve(node_with.scope_name, context)
                if isinstance(scope, dict):
                    inner_ctx = dict(context)
                    inner_ctx.update(scope)
                    parts.append(self._render_nodes(node_with.body, inner_ctx))
                else:
                    parts.append(self._render_nodes(node_with.body, context))
            elif node.type == TemplateNodeType.UNLESS:
                node_unless = node  # type: _UnlessNode
                value = self._resolve(node_unless.condition, context)
                if not self._to_bool(value):
                    parts.append(self._render_nodes(node_unless.body, context))
            elif node.type == TemplateNodeType.PARTIAL:
                node_partial = node  # type: _PartialNode
                if node_partial.partial_name in self._partials:
                    self._partials_loaded.add(node_partial.partial_name)
                    parts.append(
                        self._render_nodes(
                            self._partials[node_partial.partial_name], context
                        )
                    )
                else:
                    self._errors.append(
                        ValidationError(
                            variable=node_partial.partial_name,
                            message=f"Partial '{node_partial.partial_name}' not found",
                        )
                    )
            elif node.type == TemplateNodeType.VALIDATE:
                node_val = node  # type: _ValidateNode
                for var_name in node_val.variable_names:
                    value = self._resolve(var_name, context)
                    if value is None:
                        self._errors.append(
                            ValidationError(
                                variable=var_name,
                                message=f"Required variable '{var_name}' is missing",
                            )
                        )
        return "".join(parts)

    @staticmethod
    def _format_value(value: Any) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (list, tuple)):
            return ", ".join(str(v) for v in value)
        return str(value)


# ---------------------------------------------------------------------------
# Model-Specific Format Adapters
# ---------------------------------------------------------------------------


class ModelFormatAdapter:
    """Adapts rendered prompt text for a specific model format."""

    _ADAPTERS: Dict[ModelFormat, Callable[[str, str], str]] = {}

    @classmethod
    def register(
        cls, model_format: ModelFormat, adapter: Callable[[str, str], str]
    ) -> None:
        cls._ADAPTERS[model_format] = adapter

    @classmethod
    def adapt(cls, text: str, model_format: ModelFormat, role: str = "system") -> str:
        adapter = cls._ADAPTERS.get(model_format)
        if adapter:
            return adapter(text, role)
        return text

    @classmethod
    def format_message(
        cls, content: str, role: str, model_format: ModelFormat
    ) -> Dict[str, str]:
        if model_format == ModelFormat.ANTHROPIC:
            return {"role": role, "content": content}
        if model_format == ModelFormat.OPENAI:
            return {"role": role, "content": content}
        if model_format == ModelFormat.GEMINI:
            return {"role": role, "parts": [{"text": content}]}
        return {"role": role, "content": content}


def _openai_adapter(text: str, role: str) -> str:
    if role == "system":
        return f"System: {text}"
    return text


def _anthropic_adapter(text: str, role: str) -> str:
    if role == "system":
        return text
    return text


def _gemini_adapter(text: str, role: str) -> str:
    return text


ModelFormatAdapter.register(ModelFormat.OPENAI, _openai_adapter)
ModelFormatAdapter.register(ModelFormat.ANTHROPIC, _anthropic_adapter)
ModelFormatAdapter.register(ModelFormat.GEMINI, _gemini_adapter)


# ---------------------------------------------------------------------------
# PromptEngine – the main public API
# ---------------------------------------------------------------------------


class PromptEngine:
    """Full-featured prompt template engine.

    Provides template registration, parsing, rendering, caching,
    validation, nested composition via partials, and model-specific
    format adaptation.

    Args:
        cache_max_size: Maximum number of cached render results.
        cache_ttl: Cache entry TTL in seconds.
        default_model_format: Model format for unqualified renders.
    """

    def __init__(
        self,
        cache_max_size: int = 256,
        cache_ttl: float = 300.0,
        default_model_format: ModelFormat = ModelFormat.GENERIC,
    ) -> None:
        self._templates: Dict[str, TemplateDefinition] = {}
        self._parser = TemplateParser()
        self._cache = TemplateCache(max_size=cache_max_size, ttl_seconds=cache_ttl)
        self._partials: Dict[str, List[_Node]] = {}
        self._default_model_format = default_model_format
        self._render_count = 0
        self._lock = threading.Lock()
        logger.info(
            "PromptEngine initialised (cache=%d, ttl=%.0fs, format=%s)",
            cache_max_size,
            cache_ttl,
            default_model_format.value,
        )

    # -- Template management ------------------------------------------------

    def register_template(
        self,
        name: str,
        content: str,
        *,
        description: str = "",
        variables: Optional[Dict[str, TemplateVariable]] = None,
        tags: Optional[Set[str]] = None,
        model_format: Optional[ModelFormat] = None,
    ) -> TemplateDefinition:
        """Register or update a named template."""
        with self._lock:
            existing = self._templates.get(name)
            if existing:
                existing.content = content
                existing.version += 1
                existing.description = description or existing.description
                if variables:
                    existing.variables.update(variables)
                if tags:
                    existing.tags.update(tags)
                if model_format:
                    existing.model_format = model_format
                existing.invalidate()
                logger.info("Template '%s' updated to version %d", name, existing.version)
                self._cache.invalidate()
                return existing

            definition = TemplateDefinition(
                name=name,
                content=content,
                description=description,
                variables=variables or {},
                tags=tags or set(),
                model_format=model_format or self._default_model_format,
            )
            self._templates[name] = definition
            logger.info("Template '%s' registered (v%d)", name, definition.version)
            return definition

    def register_partial(self, name: str, content: str) -> None:
        """Register a reusable partial template for composition."""
        with self._lock:
            self._partials[name] = self._parser.parse(content)
            self._cache.invalidate()
            logger.debug("Partial '%s' registered", name)

    def get_template(self, name: str) -> Optional[TemplateDefinition]:
        return self._templates.get(name)

    def list_templates(self, tag: Optional[str] = None) -> List[str]:
        if tag:
            return [
                t.name
                for t in self._templates.values()
                if tag in t.tags
            ]
        return list(self._templates.keys())

    def delete_template(self, name: str) -> bool:
        removed = self._templates.pop(name, None)
        if removed:
            self._cache.invalidate()
            logger.info("Template '%s' deleted", name)
        return removed is not None

    def get_template_versions(self, name: str) -> List[int]:
        tpl = self._templates.get(name)
        return [tpl.version] if tpl else []

    # -- Rendering ----------------------------------------------------------

    def render(
        self,
        template_name: str,
        context: Optional[Dict[str, Any]] = None,
        *,
        model_format: Optional[ModelFormat] = None,
        use_cache: bool = True,
    ) -> RenderResult:
        """Render a registered template with the given context."""
        tpl = self._templates.get(template_name)
        if tpl is None:
            return RenderResult(
                content="",
                rendered=False,
                errors=[ValidationError(variable=template_name, message="Template not found")],
            )

        fmt = model_format or tpl.model_format
        cache_key = self._make_cache_key(template_name, context or {}, fmt)

        if use_cache:
            cached = self._cache.get(cache_key)
            if cached is not None:
                return RenderResult(
                    content=cached,
                    rendered=True,
                    cache_hit=True,
                )

        start = time.monotonic()
        rendered = self.render_string(tpl.content, context or {}, model_format=fmt)
        elapsed = (time.monotonic() - start) * 1000

        if use_cache and rendered.success:
            self._cache.put(cache_key, rendered.content)

        rendered.render_time_ms = elapsed
        self._render_count += 1
        return rendered

    def render_string(
        self,
        template_str: str,
        context: Dict[str, Any],
        *,
        model_format: Optional[ModelFormat] = None,
    ) -> RenderResult:
        """Render an inline template string without registration."""
        start = time.monotonic()
        fmt = model_format or self._default_model_format

        try:
            nodes = self._parser.parse(template_str)
        except Exception as exc:
            logger.error("Template parse error: %s", exc)
            return RenderResult(
                content="",
                rendered=False,
                errors=[ValidationError(variable="<parse>", message=str(exc))],
            )

        renderer = TemplateRenderer(partials=self._partials)
        try:
            content = renderer.render(nodes, context)
        except Exception as exc:
            logger.error("Template render error: %s", exc)
            return RenderResult(
                content="",
                rendered=False,
                errors=[ValidationError(variable="<render>", message=str(exc))],
            )

        content = ModelFormatAdapter.adapt(content, fmt)

        elapsed = (time.monotonic() - start) * 1000
        return RenderResult(
            content=content,
            rendered=True,
            errors=renderer.errors,
            variables_used=renderer.variables_used,
            partials_loaded=renderer.partials_loaded,
            render_time_ms=elapsed,
        )

    def render_template_string_with_defaults(
        self,
        template_str: str,
        defaults: Optional[Dict[str, Any]] = None,
        overrides: Optional[Dict[str, Any]] = None,
    ) -> RenderResult:
        """Render with default values merged under overrides."""
        ctx = dict(defaults or {})
        if overrides:
            ctx.update(overrides)
        return self.render_string(template_str, ctx)

    # -- Validation ---------------------------------------------------------

    def validate_template(self, template_str: str) -> List[ValidationError]:
        """Parse and validate a template string for structural issues."""
        errors: List[ValidationError] = []
        try:
            nodes = self._parser.parse(template_str)
        except Exception as exc:
            errors.append(ValidationError(variable="<parse>", message=str(exc)))
            return errors

        self._validate_nodes(nodes, errors)
        return errors

    def validate_context(
        self, template_name: str, context: Dict[str, Any]
    ) -> List[ValidationError]:
        """Validate that a context provides all required variables."""
        tpl = self._templates.get(template_name)
        if tpl is None:
            return [
                ValidationError(
                    variable=template_name, message="Template not found"
                )
            ]

        errors: List[ValidationError] = []
        for var_name, var_def in tpl.variables.items():
            if var_def.required and var_name not in context:
                errors.append(
                    ValidationError(
                        variable=var_name,
                        message=f"Required variable '{var_name}' not provided",
                        expected_type=var_def.var_type,
                    )
                )
            elif var_name in context:
                if not var_def.validate(context[var_name]):
                    errors.append(
                        ValidationError(
                            variable=var_name,
                            message=f"Variable '{var_name}' failed custom validation",
                            expected_type=var_def.var_type,
                        )
                    )
        return errors

    def _validate_nodes(self, nodes: List[_Node], errors: List[ValidationError]) -> None:
        for node in nodes:
            if node.type == TemplateNodeType.CONDITIONAL:
                node_if = node  # type: _IfNode
                self._validate_nodes(node_if.then_branch, errors)
                if node_if.else_branch:
                    self._validate_nodes(node_if.else_branch, errors)
            elif node.type == TemplateNodeType.LOOP:
                node_each = node  # type: _EachNode
                self._validate_nodes(node_each.body, errors)
            elif node.type == TemplateNodeType.WITH_SCOPE:
                node_with = node  # type: _WithNode
                self._validate_nodes(node_with.body, errors)
            elif node.type == TemplateNodeType.UNLESS:
                node_unless = node  # type: _UnlessNode
                self._validate_nodes(node_unless.body, errors)
            elif node.type == TemplateNodeType.PARTIAL:
                node_partial = node  # type: _PartialNode
                if node_partial.partial_name not in self._partials:
                    errors.append(
                        ValidationError(
                            variable=node_partial.partial_name,
                            message=f"Referenced partial '{node_partial.partial_name}' not registered",
                        )
                    )

    # -- Utilities ----------------------------------------------------------

    def extract_variables(self, template_str: str) -> Set[str]:
        """Extract all variable names from a template string."""
        return set(_VAR_RE.findall(template_str))

    def extract_required_variables(self, template_name: str) -> Set[str]:
        tpl = self._templates.get(template_name)
        if tpl is None:
            return set()
        return {name for name, var in tpl.variables.items() if var.required}

    def compute_cache_key(self, template_name: str, context: Dict[str, Any]) -> str:
        return self._make_cache_key(template_name, context, self._default_model_format)

    def _make_cache_key(
        self,
        template_name: str,
        context: Dict[str, Any],
        fmt: ModelFormat,
    ) -> str:
        ctx_str = repr(sorted(context.items()))
        raw = f"{template_name}:{fmt.value}:{ctx_str}"
        return hashlib.sha256(raw.encode()).hexdigest()

    def get_cache_stats(self) -> Dict[str, Any]:
        return self._cache.stats

    def clear_cache(self) -> None:
        self._cache.invalidate()
        logger.info("Template cache cleared")

    def export_template(self, name: str) -> Optional[Dict[str, Any]]:
        tpl = self._templates.get(name)
        if tpl is None:
            return None
        return {
            "name": tpl.name,
            "content": tpl.content,
            "version": tpl.version,
            "description": tpl.description,
            "tags": sorted(tpl.tags),
            "model_format": tpl.model_format.value,
            "checksum": tpl.checksum,
            "variables": {
                vn: {"required": vv.required, "default": vv.default, "type": vv.var_type}
                for vn, vv in tpl.variables.items()
            },
        }

    def import_template(self, data: Dict[str, Any]) -> TemplateDefinition:
        variables = {}
        for vn, vdata in data.get("variables", {}).items():
            variables[vn] = TemplateVariable(
                name=vn,
                required=vdata.get("required", True),
                default=vdata.get("default"),
                var_type=vdata.get("type", "str"),
            )
        fmt = ModelFormat(data.get("model_format", "generic"))
        return self.register_template(
            data["name"],
            data["content"],
            description=data.get("description", ""),
            variables=variables,
            tags=set(data.get("tags", [])),
            model_format=fmt,
        )

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "templates_registered": len(self._templates),
            "partials_registered": len(self._partials),
            "total_renders": self._render_count,
            "cache": self.get_cache_stats(),
        }
