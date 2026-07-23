"""
Template Renderer — Advanced template rendering with filters, helpers, and partials.

Provides a full-featured template engine with variable interpolation, custom
filters, helper functions, partial templates, layout inheritance, and recursive
template support.
"""

from __future__ import annotations

import html
import json
import logging
import math
import re
import textwrap
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)


class RenderError(Exception):
    """Raised when template rendering fails."""
    pass


class TemplateSyntaxError(RenderError):
    """Raised when template syntax is invalid."""
    pass


class UnknownFilterError(RenderError):
    """Raised when an unknown filter is used."""
    pass


class MissingVariableError(RenderError):
    """Raised when a required variable is missing."""
    pass


class MissingPartialError(RenderError):
    """Raised when a referenced partial cannot be found."""
    pass


@dataclass
class VariableSpec:
    """Specification for a template variable."""
    name: str
    required: bool = True
    type: type = str
    default: Any = None
    description: str = ""
    validator: Optional[Callable[[Any], bool]] = None


@dataclass
class TemplateNode:
    """AST node for a parsed template."""
    node_type: str
    content: str = ""
    children: list["TemplateNode"] = field(default_factory=list)
    variable: str = ""
    filter_chain: list[tuple[str, list[Any]]] = field(default_factory=list)
    args: list[Any] = field(default_factory=list)
    negate: bool = False


@dataclass
class RenderContext:
    """Context for template rendering."""
    variables: dict[str, Any]
    filters: dict[str, Callable]
    helpers: dict[str, Callable]
    partials: dict[str, str]
    layouts: dict[str, str]
    blocks: dict[str, str]
    parent_context: Optional["RenderContext"] = None
    depth: int = 0

    def resolve(self, name: str) -> Any:
        if name in self.variables:
            return self.variables[name]
        if "." in name:
            parts = name.split(".")
            obj = self.variables.get(parts[0])
            for part in parts[1:]:
                if isinstance(obj, dict):
                    obj = obj.get(part)
                elif hasattr(obj, part):
                    obj = getattr(obj, part)
                else:
                    return None
            return obj
        if "[" in name and "]" in name:
            match = re.match(r"(\w+)\[(.+)\]", name)
            if match:
                container = self.variables.get(match.group(1))
                key = match.group(2).strip("'\"")
                if isinstance(container, (dict, list)):
                    return container[key]
        return None


class TemplateParser:
    """Parses template strings into AST nodes."""

    TAG_PATTERN = re.compile(
        r"\{%(.*?)%\}|\{\{(.*?)\}\}|(\{#.*?#\})",
        re.DOTALL,
    )
    VARIABLE_PATTERN = re.compile(r"^(\w+(?:\.\w+)*(?:\[[^\]]+\])*)\s*(?:\|\s*(.+))?$")
    FILTER_PATTERN = re.compile(r"(\w+)(?:\(([^)]*)\))?")

    def parse(self, template: str) -> list[TemplateNode]:
        nodes: list[TemplateNode] = []
        last_end = 0

        for match in self.TAG_PATTERN.finditer(template):
            if match.start() > last_end:
                text = template[last_end:match.start()]
                if text:
                    nodes.append(TemplateNode(node_type="text", content=text))

            if match.group(3):
                last_end = match.end()
                continue

            if match.group(1):
                tag_content = match.group(1).strip()
                nodes.extend(self._parse_tag(tag_content))
            elif match.group(2):
                expr = match.group(2).strip()
                nodes.append(self._parse_variable(expr))

            last_end = match.end()

        if last_end < len(template):
            text = template[last_end:]
            if text:
                nodes.append(TemplateNode(node_type="text", content=text))

        return nodes

    def _parse_tag(self, content: str) -> list[TemplateNode]:
        nodes: list[TemplateNode] = []

        if content.startswith("if "):
            condition = content[3:].strip()
            negate = False
            if condition.startswith("not "):
                condition = condition[4:].strip()
                negate = True
            nodes.append(TemplateNode(
                node_type="if",
                variable=condition,
                negate=negate,
            ))
        elif content.startswith("elif "):
            condition = content[5:].strip()
            nodes.append(TemplateNode(node_type="elif", variable=condition))
        elif content == "else":
            nodes.append(TemplateNode(node_type="else"))
        elif content == "endif":
            nodes.append(TemplateNode(node_type="endif"))
        elif content.startswith("for "):
            match = re.match(r"for\s+(\w+)(?:\s*,\s*(\w+))?\s+in\s+(.+)", content)
            if match:
                var_name = match.group(1)
                index_name = match.group(2) or "loop_index"
                iterable = match.group(3).strip()
                nodes.append(TemplateNode(
                    node_type="for",
                    variable=iterable,
                    args=[var_name, index_name],
                ))
            else:
                raise TemplateSyntaxError(f"Invalid for loop syntax: {content}")
        elif content == "endfor":
            nodes.append(TemplateNode(node_type="endfor"))
        elif content.startswith("set "):
            match = re.match(r"set\s+(\w+)\s*=\s*(.+)", content)
            if match:
                nodes.append(TemplateNode(
                    node_type="set",
                    variable=match.group(1),
                    content=match.group(2).strip(),
                ))
        elif content.startswith("include "):
            partial_name = content[8:].strip().strip("'\"")
            nodes.append(TemplateNode(
                node_type="include",
                variable=partial_name,
            ))
        elif content.startswith("extends "):
            layout_name = content[8:].strip().strip("'\"")
            nodes.append(TemplateNode(
                node_type="extends",
                variable=layout_name,
            ))
        elif content.startswith("block "):
            block_name = content[6:].strip()
            nodes.append(TemplateNode(
                node_type="block",
                variable=block_name,
            ))
        elif content == "endblock":
            nodes.append(TemplateNode(node_type="endblock"))
        elif content.startswith("partial "):
            partial_name = content[8:].strip().strip("'\"")
            nodes.append(TemplateNode(
                node_type="partial",
                variable=partial_name,
            ))
        elif content.startswith("macro "):
            match = re.match(r"macro\s+(\w+)\(([^)]*)\)", content)
            if match:
                nodes.append(TemplateNode(
                    node_type="macro",
                    variable=match.group(1),
                    args=[a.strip() for a in match.group(2).split(",") if a.strip()],
                ))
        elif content == "endmacro":
            nodes.append(TemplateNode(node_type="endmacro"))
        elif content.startswith("call "):
            match = re.match(r"call\s+(\w+)\(([^)]*)\)", content)
            if match:
                nodes.append(TemplateNode(
                    node_type="call",
                    variable=match.group(1),
                    args=[a.strip() for a in match.group(2).split(",") if a.strip()],
                ))
        else:
            nodes.append(TemplateNode(node_type="text", content="{{" + content + "}}"))

        return nodes

    def _parse_variable(self, expr: str) -> TemplateNode:
        match = self.VARIABLE_PATTERN.match(expr)
        if not match:
            return TemplateNode(node_type="variable", variable=expr)

        var_name = match.group(1)
        filter_expr = match.group(2)

        filter_chain: list[tuple[str, list[Any]]] = []
        if filter_expr:
            for fm in self.FILTER_PATTERN.finditer(filter_expr):
                filter_name = fm.group(1)
                args_str = fm.group(2)
                args: list[Any] = []
                if args_str:
                    for arg in args_str.split(","):
                        arg = arg.strip()
                        if arg.startswith("'") and arg.endswith("'"):
                            args.append(arg[1:-1])
                        elif arg.startswith('"') and arg.endswith('"'):
                            args.append(arg[1:-1])
                        else:
                            try:
                                args.append(int(arg))
                            except ValueError:
                                try:
                                    args.append(float(arg))
                                except ValueError:
                                    args.append(arg)
                filter_chain.append((filter_name, args))

        return TemplateNode(
            node_type="variable",
            variable=var_name,
            filter_chain=filter_chain,
        )


class TemplateRenderer:
    """
    Advanced template renderer with filters, helpers, partials,
    layout inheritance, and recursive template support.

    Supports:
    - Variable interpolation with dot notation and bracket access
    - Filter chaining (pipe syntax)
    - Custom filters and helper functions
    - Partial templates and includes
    - Layout inheritance (extends/block)
    - Conditional blocks (if/elif/else)
    - Loops (for/endfor)
    - Variable assignment (set)
    - Macros and callable blocks
    - Recursive template rendering
    """

    def __init__(self) -> None:
        self._filters: dict[str, Callable] = {}
        self._helpers: dict[str, Callable] = {}
        self._partials: dict[str, str] = {}
        self._layouts: dict[str, str] = {}
        self._macros: dict[str, TemplateNode] = {}
        self._parser = TemplateParser()
        self._max_depth = 50
        self._register_builtin_filters()
        self._register_builtin_helpers()
        logger.info("TemplateRenderer initialized")

    def render(self, template: str, context: dict[str, Any]) -> str:
        render_ctx = RenderContext(
            variables=context,
            filters=self._filters,
            helpers=self._helpers,
            partials=self._partials,
            layouts=self._layouts,
            blocks={},
        )
        try:
            nodes = self._parser.parse(template)
            extends_node = self._find_extends(nodes)
            if extends_node:
                return self._render_with_layout(extends_node, nodes, render_ctx)
            return self._render_nodes(nodes, render_ctx)
        except RenderError:
            raise
        except Exception as e:
            raise RenderError(f"Template rendering failed: {e}") from e

    def register_filter(self, name: str, fn: Callable) -> None:
        self._filters[name] = fn
        logger.debug("Registered filter '%s'", name)

    def register_helper(self, name: str, fn: Callable) -> None:
        self._helpers[name] = fn
        logger.debug("Registered helper '%s'", name)

    def register_partial(self, name: str, content: str) -> None:
        self._partials[name] = content
        logger.debug("Registered partial '%s'", name)

    def register_layout(self, name: str, content: str) -> None:
        self._layouts[name] = content
        logger.debug("Registered layout '%s'", name)

    def register_macro(self, name: str, node: TemplateNode) -> None:
        self._macros[name] = node
        logger.debug("Registered macro '%s'", name)

    def _render_nodes(self, nodes: list[TemplateNode], ctx: RenderContext) -> str:
        output_parts: list[str] = []
        i = 0
        while i < len(nodes):
            node = nodes[i]

            if node.node_type == "text":
                output_parts.append(node.content)

            elif node.node_type == "variable":
                value = self._resolve_variable(node, ctx)
                output_parts.append(self._to_string(value))

            elif node.node_type == "set":
                value = self._evaluate_expression(node.content, ctx)
                ctx.variables[node.variable] = value

            elif node.node_type == "include":
                partial_content = self._get_partial(node.variable, ctx)
                partial_nodes = self._parser.parse(partial_content)
                output_parts.append(self._render_nodes(partial_nodes, ctx))

            elif node.node_type == "partial":
                partial_content = self._get_partial(node.variable, ctx)
                partial_nodes = self._parser.parse(partial_content)
                output_parts.append(self._render_nodes(partial_nodes, ctx))

            elif node.node_type == "if":
                condition_result = self._evaluate_condition(node, ctx)
                block_nodes, i = self._extract_if_block(nodes, i)
                rendered = self._render_if_block(block_nodes, condition_result, ctx)
                output_parts.append(rendered)
                continue

            elif node.node_type == "for":
                loop_output = self._render_for_loop(nodes, i, ctx)
                output_parts.append(loop_output)
                i = self._find_matching_endfor(nodes, i)
                i += 1
                continue

            elif node.node_type == "macro":
                self._macros[node.variable] = node

            elif node.node_type == "call":
                if node.variable in self._macros:
                    macro_node = self._macros[node.variable]
                    macro_ctx = RenderContext(
                        variables=dict(ctx.variables),
                        filters=ctx.filters,
                        helpers=ctx.helpers,
                        partials=ctx.partials,
                        layouts=ctx.layouts,
                        blocks=ctx.blocks,
                        parent_context=ctx,
                        depth=ctx.depth + 1,
                    )
                    for idx, arg_name in enumerate(macro_node.args):
                        if idx < len(node.args):
                            macro_ctx.variables[arg_name] = self._evaluate_expression(
                                node.args[idx], ctx
                            )
                    macro_body = self._extract_block_content(
                        nodes, nodes.index(macro_node), "endmacro"
                    )
                    output_parts.append(self._render_nodes(macro_body, macro_ctx))

            i += 1

        return "".join(output_parts)

    def _render_with_layout(
        self,
        extends_node: TemplateNode,
        child_nodes: list[TemplateNode],
        ctx: RenderContext,
    ) -> str:
        layout_name = extends_node.variable
        layout_content = self._layouts.get(layout_name)
        if not layout_content:
            raise MissingPartialError(f"Layout '{layout_name}' not found")

        blocks: dict[str, str] = {}
        block_nodes = self._extract_blocks(child_nodes)
        for block_name, block_content in block_nodes.items():
            block_render_ctx = RenderContext(
                variables=dict(ctx.variables),
                filters=ctx.filters,
                helpers=ctx.helpers,
                partials=ctx.partials,
                layouts=ctx.layouts,
                blocks=blocks,
                parent_context=ctx,
                depth=ctx.depth + 1,
            )
            nodes = self._parser.parse(block_content)
            blocks[block_name] = self._render_nodes(nodes, block_render_ctx)

        ctx.blocks = blocks
        layout_nodes = self._parser.parse(layout_content)
        return self._render_nodes(layout_nodes, ctx)

    def _resolve_variable(self, node: TemplateNode, ctx: RenderContext) -> Any:
        value = ctx.resolve(node.variable)
        for filter_name, filter_args in node.filter_chain:
            fn = ctx.filters.get(filter_name)
            if fn is None:
                raise UnknownFilterError(f"Unknown filter: {filter_name}")
            args = []
            for arg in filter_args:
                if isinstance(arg, str) and arg in ctx.variables:
                    args.append(ctx.variables[arg])
                else:
                    args.append(arg)
            try:
                value = fn(value, *args)
            except Exception as e:
                raise RenderError(f"Filter '{filter_name}' failed: {e}") from e
        return value

    def _evaluate_condition(self, node: TemplateNode, ctx: RenderContext) -> bool:
        var_name = node.variable
        value = ctx.resolve(var_name)
        if value is None:
            result = False
        elif isinstance(value, bool):
            result = value
        elif isinstance(value, (int, float)):
            result = value != 0
        elif isinstance(value, str):
            result = bool(value.strip())
        elif isinstance(value, (list, dict)):
            result = bool(value)
        else:
            result = value is not None

        if node.negate:
            result = not result
        return result

    def _evaluate_expression(self, expr: str, ctx: RenderContext) -> Any:
        expr = expr.strip()

        if (expr.startswith("'") and expr.endswith("'")) or \
           (expr.startswith('"') and expr.endswith('"')):
            return expr[1:-1]

        try:
            return int(expr)
        except ValueError:
            pass

        try:
            return float(expr)
        except ValueError:
            pass

        if expr == "true" or expr == "True":
            return True
        if expr == "false" or expr == "False":
            return False
        if expr == "none" or expr == "None":
            return None

        value = ctx.resolve(expr)
        if value is not None:
            return value

        if "(" in expr and expr.endswith(")"):
            func_name = expr[:expr.index("(")]
            args_str = expr[expr.index("(") + 1:-1]
            helper = ctx.helpers.get(func_name)
            if helper:
                args = self._parse_args(args_str, ctx)
                return helper(*args)

        return expr

    def _parse_args(self, args_str: str, ctx: RenderContext) -> list[Any]:
        if not args_str.strip():
            return []
        args = []
        for arg in args_str.split(","):
            arg = arg.strip()
            if arg.startswith("'") and arg.endswith("'"):
                args.append(arg[1:-1])
            elif arg.startswith('"') and arg.endswith('"'):
                args.append(arg[1:-1])
            else:
                try:
                    args.append(int(arg))
                except ValueError:
                    try:
                        args.append(float(arg))
                    except ValueError:
                        value = ctx.resolve(arg)
                        args.append(value if value is not None else arg)
        return args

    def _render_if_block(
        self, block_nodes: list[tuple[str, list[TemplateNode]]],
        initial_condition: bool, ctx: RenderContext,
    ) -> str:
        rendered = False
        for branch_type, branch_nodes in block_nodes:
            if branch_type == "if" and not rendered:
                if initial_condition:
                    output = self._render_nodes(branch_nodes, ctx)
                    rendered = True
                    return output
            elif branch_type == "elif" and not rendered:
                node = branch_nodes[0] if branch_nodes else None
                if node:
                    cond = self._evaluate_condition(node, ctx)
                    if cond:
                        rest = branch_nodes[1:] if len(branch_nodes) > 1 else []
                        return self._render_nodes(rest, ctx)
            elif branch_type == "else" and not rendered:
                return self._render_nodes(branch_nodes, ctx)
        return ""

    def _render_for_loop(
        self, nodes: list[TemplateNode], start_idx: int, ctx: RenderContext
    ) -> str:
        for_node = nodes[start_idx]
        iterable = ctx.resolve(for_node.variable)
        if iterable is None:
            return ""
        if isinstance(iterable, dict):
            iterable = list(iterable.items())

        var_name = for_node.args[0] if for_node.args else "item"
        index_name = for_node.args[1] if len(for_node.args) > 1 else "loop_index"

        loop_nodes, end_idx = self._extract_for_body(nodes, start_idx)

        parts: list[str] = []
        for idx, item in enumerate(iterable):
            loop_ctx = RenderContext(
                variables=dict(ctx.variables),
                filters=ctx.filters,
                helpers=ctx.helpers,
                partials=ctx.partials,
                layouts=ctx.layouts,
                blocks=ctx.blocks,
                parent_context=ctx,
                depth=ctx.depth + 1,
            )
            loop_ctx.variables[var_name] = item
            loop_ctx.variables[index_name] = idx
            loop_ctx.variables["loop_length"] = len(iterable)
            loop_ctx.variables["loop_first"] = idx == 0
            loop_ctx.variables["loop_last"] = idx == len(iterable) - 1
            loop_ctx.variables["loop_index"] = idx
            parts.append(self._render_nodes(loop_nodes, loop_ctx))

        return "".join(parts)

    def _extract_if_block(
        self, nodes: list[TemplateNode], start_idx: int
    ) -> tuple[list[tuple[str, list[TemplateNode]]], int]:
        branches: list[tuple[str, list[TemplateNode]]] = []
        current_type = "if"
        current_nodes: list[TemplateNode] = []
        depth = 0
        i = start_idx

        while i < len(nodes):
            node = nodes[i]
            if node.node_type == "if":
                depth += 1
                if depth == 1:
                    current_type = "if"
                    current_nodes = []
                    i += 1
                    continue
            elif node.node_type == "endif":
                depth -= 1
                if depth == 0:
                    if current_nodes:
                        branches.append((current_type, current_nodes))
                    return branches, i
            elif node.node_type in ("elif", "else") and depth == 1:
                if current_nodes:
                    branches.append((current_type, current_nodes))
                current_type = node.node_type
                current_nodes = []
                i += 1
                continue

            if depth >= 1:
                current_nodes.append(node)
            i += 1

        if current_nodes:
            branches.append((current_type, current_nodes))
        return branches, i

    def _extract_for_body(
        self, nodes: list[TemplateNode], start_idx: int
    ) -> tuple[list[TemplateNode], int]:
        body_nodes: list[TemplateNode] = []
        depth = 0
        i = start_idx

        while i < len(nodes):
            node = nodes[i]
            if node.node_type == "for":
                depth += 1
                if depth > 1:
                    body_nodes.append(node)
            elif node.node_type == "endfor":
                depth -= 1
                if depth == 0:
                    return body_nodes, i
            elif node.node_type == "if":
                depth += 1
                body_nodes.append(node)
            elif node.node_type == "endif":
                depth -= 1
                body_nodes.append(node)
            else:
                if depth >= 1:
                    body_nodes.append(node)
            i += 1

        return body_nodes, i

    def _find_extends(self, nodes: list[TemplateNode]) -> Optional[TemplateNode]:
        for node in nodes:
            if node.node_type == "extends":
                return node
        return None

    def _extract_blocks(self, nodes: list[TemplateNode]) -> dict[str, str]:
        blocks: dict[str, str] = {}
        i = 0
        while i < len(nodes):
            if nodes[i].node_type == "block":
                block_name = nodes[i].variable
                block_content: list[TemplateNode] = []
                depth = 1
                i += 1
                while i < len(nodes) and depth > 0:
                    if nodes[i].node_type == "block":
                        depth += 1
                    elif nodes[i].node_type == "endblock":
                        depth -= 1
                        if depth == 0:
                            break
                    block_content.append(nodes[i])
                    i += 1
                blocks[block_name] = "".join(
                    self._node_to_text(n) for n in block_content
                )
            i += 1
        return blocks

    def _extract_block_content(
        self, nodes: list[TemplateNode], start_idx: int, end_token: str
    ) -> list[TemplateNode]:
        content: list[TemplateNode] = []
        depth = 0
        i = start_idx + 1
        while i < len(nodes):
            node = nodes[i]
            if node.node_type == end_token:
                if depth == 0:
                    return content
                depth -= 1
            content.append(node)
            i += 1
        return content

    def _node_to_text(self, node: TemplateNode) -> str:
        if node.node_type == "text":
            return node.content
        return ""

    def _get_partial(self, name: str, ctx: RenderContext) -> str:
        if name in ctx.partials:
            return ctx.partials[name]
        raise MissingPartialError(f"Partial '{name}' not found")

    def _to_string(self, value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (list, tuple)):
            return ", ".join(self._to_string(v) for v in value)
        if isinstance(value, dict):
            return json.dumps(value)
        return str(value)

    def _register_builtin_filters(self) -> None:
        self._filters["upper"] = lambda v: str(v).upper() if v else ""
        self._filters["lower"] = lambda v: str(v).lower() if v else ""
        self._filters["capitalize"] = lambda v: str(v).capitalize() if v else ""
        self._filters["title"] = lambda v: str(v).title() if v else ""
        self._filters["strip"] = lambda v: str(v).strip() if v else ""
        self._filters["truncate"] = lambda v, n=100: str(v)[:int(n)] if v else ""
        self._filters["default"] = lambda v, d="": v if v else d
        self._filters["join"] = lambda v, sep=", ": sep.join(str(i) for i in v) if v else ""
        self._filters["split"] = lambda v, sep=" ": str(v).split(sep) if v else []
        self._filters["round"] = lambda v, n=0: round(float(v), int(n)) if v else 0
        self._filters["int"] = lambda v: int(v) if v else 0
        self._filters["float"] = lambda v: float(v) if v else 0.0
        self._filters["length"] = lambda v: len(v) if v else 0
        self._filters["reverse"] = lambda v: list(reversed(v)) if v else []
        self._filters["sort"] = lambda v: sorted(v) if v else []
        self._filters["unique"] = lambda v: list(dict.fromkeys(v)) if v else []
        self._filters["first"] = lambda v: v[0] if v and len(v) > 0 else None
        self._filters["last"] = lambda v: v[-1] if v and len(v) > 0 else None
        self._filters["json"] = lambda v, indent=None: json.dumps(
            v, indent=int(indent) if indent else None, default=str
        )
        self._filters["md_code_block"] = lambda v, lang="": f"```{lang}\n{v}\n```" if v else ""
        self._filters["word_count"] = lambda v: len(str(v).split()) if v else 0
        self._filters["char_count"] = lambda v: len(str(v)) if v else 0
        self._filters["escape_html"] = lambda v: html.escape(str(v)) if v else ""
        self._filters["url_encode"] = lambda v: __import__("urllib.parse", fromlist=["quote"]).quote(str(v)) if v else ""
        self._filters["regex_replace"] = lambda v, p="", r="": re.sub(p, r, str(v)) if v else ""
        self._filters["wrap"] = lambda v, w=80: textwrap.fill(str(v), width=int(w)) if v else ""
        self._filters["dedent"] = lambda v: textwrap.dedent(str(v)) if v else ""
        self._filters["indent"] = lambda v, n=2: textwrap.indent(str(v), " " * int(n)) if v else ""
        self._filters["map"] = lambda v, f="": [str(i) for i in v] if v else []

    def _register_builtin_helpers(self) -> None:
        self._helpers["now"] = lambda: datetime.now(timezone.utc).isoformat()
        self._helpers["uuid"] = lambda: str(uuid.uuid4())
        self._helpers["range"] = lambda *args: list(range(*[int(a) for a in args]))
        self._helpers["len"] = lambda v: len(v) if v else 0
        self._helpers["min"] = lambda *args: min(args) if args else 0
        self._helpers["max"] = lambda *args: max(args) if args else 0
        self._helpers["sum"] = lambda v: sum(v) if v else 0
        self._helpers["abs"] = lambda v: abs(v) if v else 0
        self._helpers["ceil"] = lambda v: math.ceil(v) if v else 0
        self._helpers["floor"] = lambda v: math.floor(v) if v else 0
        self._helpers["coalesce"] = lambda *args: next((a for a in args if a is not None), None)
        self._helpers["ternary"] = lambda cond, t, f: t if cond else f
