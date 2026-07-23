"""
Knowledge Injector for Multi-Agent Engineering System.

Injects relevant knowledge into prompts with context-aware placement,
formatting control, and rule-based injection strategies.
"""

from __future__ import annotations

import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class InjectionPoint(Enum):
    """Where to inject knowledge in the context."""
    BEFORE_QUERY = auto()
    AFTER_CONTEXT = auto()
    INLINE = auto()
    SECTION = auto()
    APPEND = auto()
    REPLACEMENT = auto()


class InjectionStrategy(Enum):
    """Strategies for selecting how to inject knowledge."""
    PREPEND = auto()
    INLINE = auto()
    APPEND = auto()
    SECTIONED = auto()
    LAZY = auto()
    CONDITIONAL = auto()


class FormatStyle(Enum):
    """Formatting styles for knowledge chunks."""
    PLAIN = auto()
    BLOCK_QUOTE = auto()
    NUMBERED = auto()
    CODE_BLOCK = auto()
    COLLAPSED = auto()
    INLINE = auto()
    SEPARATOR = auto()


class ChunkType(Enum):
    """Types of knowledge chunks."""
    CODE = auto()
    DOCUMENTATION = auto()
    EXAMPLE = auto()
    REFERENCE = auto()
    SUMMARY = auto()
    FACT = auto()
    PROCEDURE = auto()
    WARNING = auto()


class MatchType(Enum):
    """How a rule matched."""
    PATTERN = auto()
    KEYWORD = auto()
    SEMANTIC = auto()
    EXACT = auto()


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class KnowledgeChunk:
    """A piece of knowledge to be injected."""
    content: str
    relevance: float = 0.5
    chunk_type: ChunkType = ChunkType.DOCUMENTATION
    source: str = ""
    token_count: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)
    chunk_id: str = ""
    tags: List[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.token_count == 0:
            self.token_count = max(1, len(self.content) // 4)


@dataclass
class InjectionRule:
    """A rule that determines when and how to inject knowledge."""
    rule_id: str
    pattern: str
    injection_point: InjectionPoint
    template: str
    priority: int = 5
    max_tokens: int = 2048
    enabled: bool = True
    conditions: Dict[str, Any] = field(default_factory=dict)
    chunk_types: List[ChunkType] = field(default_factory=list)
    min_relevance: float = 0.3
    regex: Optional[re.Pattern] = None

    def __post_init__(self) -> None:
        if self.regex is None:
            try:
                self.regex = re.compile(self.pattern, re.IGNORECASE)
            except re.error:
                self.regex = None


@dataclass
class InjectionPlan:
    """A plan for injecting knowledge at a specific point."""
    rule_id: str
    injection_point: InjectionPoint
    formatted_content: str
    tokens: int
    priority: int
    chunk_ids: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class InjectionTemplate:
    """A reusable template for knowledge injection."""
    template_id: str
    template: str
    description: str = ""
    default_format: FormatStyle = FormatStyle.BLOCK_QUOTE
    max_tokens: int = 2048
    variables: List[str] = field(default_factory=list)


@dataclass
class InjectionConfig:
    """Configuration for knowledge injection."""
    max_injection_tokens: int = 2048
    max_chunks_per_injection: int = 5
    default_format: FormatStyle = FormatStyle.BLOCK_QUOTE
    enable_rule_matching: bool = True
    enable_auto_formatting: bool = True
    min_relevance_threshold: float = 0.3
    deduplicate_injections: bool = True
    injection_separator: str = "\n\n"
    section_header_prefix: str = "## "
    enable_metadata: bool = True
    compress_large_chunks: bool = True
    compress_threshold_tokens: int = 512


@dataclass
class InjectionResult:
    """Result of a knowledge injection operation."""
    injected_context: str
    injections_made: int
    total_tokens_injected: int
    rules_applied: List[str]
    chunks_used: List[str]
    injection_time_ms: float
    metadata: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Formatter
# ---------------------------------------------------------------------------

class ContextFormatter:
    """Formats knowledge chunks for injection into context."""

    def __init__(self, config: InjectionConfig) -> None:
        self.config = config

    def format(
        self,
        chunk: KnowledgeChunk,
        style: FormatStyle,
        index: Optional[int] = None,
    ) -> str:
        """Format a knowledge chunk using the specified style."""
        if style == FormatStyle.PLAIN:
            return self._format_plain(chunk)
        elif style == FormatStyle.BLOCK_QUOTE:
            return self._format_block_quote(chunk)
        elif style == FormatStyle.NUMBERED:
            return self._format_numbered(chunk, index or 1)
        elif style == FormatStyle.CODE_BLOCK:
            return self._format_code_block(chunk)
        elif style == FormatStyle.COLLAPSED:
            return self._format_collapsed(chunk)
        elif style == FormatStyle.INLINE:
            return self._format_inline(chunk)
        elif style == FormatStyle.SEPARATOR:
            return self._format_separator(chunk)
        return self._format_plain(chunk)

    def _format_plain(self, chunk: KnowledgeChunk) -> str:
        return chunk.content.strip()

    def _format_block_quote(self, chunk: KnowledgeChunk) -> str:
        lines = chunk.content.strip().split("\n")
        quoted = "\n".join(f"> {line}" for line in lines)
        header = f"[{chunk.chunk_type.name}]"
        if chunk.source:
            header += f" Source: {chunk.source}"
        return f"{header}\n{quoted}"

    def _format_numbered(self, chunk: KnowledgeChunk, index: int) -> str:
        lines = chunk.content.strip().split("\n")
        if len(lines) == 1:
            return f"{index}. {lines[0]}"
        numbered = "\n".join(f"   {i + 1}. {line}" for i, line in enumerate(lines))
        return f"{index}. {lines[0]}\n{numbered}"

    def _format_code_block(self, chunk: KnowledgeChunk) -> str:
        lang = chunk.metadata.get("language", "")
        return f"```{lang}\n{chunk.content.strip()}\n```"

    def _format_collapsed(self, chunk: KnowledgeChunk) -> str:
        preview = chunk.content[:100].replace("\n", " ")
        return f"<details><summary>{preview}...</summary>\n\n{chunk.content.strip()}\n\n</details>"

    def _format_inline(self, chunk: KnowledgeChunk) -> str:
        content = chunk.content.strip().replace("\n", " ")
        if len(content) > 200:
            content = content[:200] + "..."
        return content

    def _format_separator(self, chunk: KnowledgeChunk) -> str:
        sep = "---"
        return f"{sep}\n{chunk.content.strip()}\n{sep}"

    def compress_chunk(self, chunk: KnowledgeChunk, max_tokens: int) -> KnowledgeChunk:
        """Compress a chunk to fit within token limit."""
        if chunk.token_count <= max_tokens:
            return chunk

        max_chars = max_tokens * 4
        content = chunk.content
        if len(content) <= max_chars:
            return chunk

        lines = content.split("\n")
        compressed_lines: List[str] = []
        char_count = 0
        for line in lines:
            if char_count + len(line) > max_chars:
                compressed_lines.append("...")
                break
            compressed_lines.append(line)
            char_count += len(line) + 1

        compressed_content = "\n".join(compressed_lines)
        return KnowledgeChunk(
            content=compressed_content,
            relevance=chunk.relevance,
            chunk_type=chunk.chunk_type,
            source=chunk.source,
            token_count=max(1, len(compressed_content) // 4),
            metadata={**chunk.metadata, "compressed": True},
            chunk_id=chunk.chunk_id + "_compressed",
            tags=chunk.tags,
        )


# ---------------------------------------------------------------------------
# Rule Engine
# ---------------------------------------------------------------------------

class RuleEngine:
    """Matches injection rules against context and query."""

    def __init__(self, rules: List[InjectionRule]) -> None:
        self._rules = {r.rule_id: r for r in rules if r.enabled}
        logger.info("RuleEngine initialized with %d rules", len(self._rules))

    def match(
        self,
        context: str,
        query: str,
        chunks: List[KnowledgeChunk],
    ) -> List[Tuple[InjectionRule, MatchType]]:
        """Find all rules that match the context and query."""
        matches: List[Tuple[InjectionRule, MatchType]] = []
        combined_text = f"{context} {query}".lower()

        for rule in self._rules.values():
            if rule.regex:
                if rule.regex.search(combined_text):
                    matches.append((rule, MatchType.PATTERN))
                    continue

            if rule.pattern.lower() in combined_text:
                matches.append((rule, MatchType.EXACT))
                continue

            keywords = rule.pattern.lower().split()
            matched_keywords = sum(1 for kw in keywords if kw in combined_text)
            if matched_keywords >= len(keywords) * 0.5:
                matches.append((rule, MatchType.KEYWORD))

        matches.sort(key=lambda m: m[0].priority, reverse=True)
        return matches

    def get_rules_by_point(
        self,
        injection_point: InjectionPoint,
    ) -> List[InjectionRule]:
        """Get all rules for a specific injection point."""
        return [
            r for r in self._rules.values()
            if r.injection_point == injection_point and r.enabled
        ]


# ---------------------------------------------------------------------------
# KnowledgeInjector
# ---------------------------------------------------------------------------

class KnowledgeInjector:
    """Injects relevant knowledge into prompts with context-aware placement.

    Supports rule-based injection, multiple formatting styles, chunk compression,
    and deduplication of injected content.
    """

    def __init__(
        self,
        rules: Optional[List[InjectionRule]] = None,
        config: Optional[InjectionConfig] = None,
        templates: Optional[Dict[str, InjectionTemplate]] = None,
    ) -> None:
        self.config = config or InjectionConfig()
        self._rules = rules or []
        self._rule_engine = RuleEngine(self._rules)
        self._formatter = ContextFormatter(self.config)
        self._templates = templates or {}
        self._injection_history: List[str] = []
        self._dedup_hashes: set[str] = set()

        logger.info(
            "KnowledgeInjector initialized: %d rules, %d templates",
            len(self._rules),
            len(self._templates),
        )

    def inject(
        self,
        context: str,
        knowledge: List[KnowledgeChunk],
        query: str = "",
    ) -> str:
        """Inject knowledge chunks into the context string.

        Args:
            context: The existing context string.
            knowledge: Knowledge chunks to inject.
            query: The user query for relevance matching.

        Returns:
            The context with injected knowledge.
        """
        start = time.time()

        if not knowledge:
            return context

        # Filter by relevance
        relevant = [
            k for k in knowledge
            if k.relevance >= self.config.min_relevance_threshold
        ]
        if not relevant:
            logger.debug("No chunks above relevance threshold")
            return context

        # Compress large chunks if needed
        if self.config.compress_large_chunks:
            relevant = [
                self._formatter.compress_chunk(k, self.config.compress_threshold_tokens)
                for k in relevant
            ]

        # Match rules
        plans = self.apply_rules(context, relevant, query)

        # Execute injection
        result = self._execute_injection(context, plans, relevant)

        elapsed = (time.time() - start) * 1000
        logger.info(
            "Injected %d chunks (%d rules applied) in %.1fms",
            len(plans),
            len(set(p.rule_id for p in plans)),
            elapsed,
        )

        return result

    def apply_rules(
        self,
        context: str,
        knowledge: List[KnowledgeChunk],
        query: str = "",
    ) -> List[InjectionPlan]:
        """Create an injection plan without executing it.

        Args:
            context: The existing context string.
            knowledge: Knowledge chunks available for injection.
            query: The user query.

        Returns:
            List of InjectionPlan objects describing the planned injections.
        """
        plans: List[InjectionPlan] = []

        if self.config.enable_rule_matching:
            matches = self._rule_engine.match(context, query, knowledge)
            for rule, match_type in matches:
                applicable_chunks = self._filter_chunks_for_rule(rule, knowledge)
                if not applicable_chunks:
                    continue

                plan = self._create_plan(rule, applicable_chunks, match_type)
                if plan and plan.tokens <= rule.max_tokens:
                    plans.append(plan)

        if not plans:
            plan = self._create_default_plan(knowledge)
            if plan:
                plans.append(plan)

        plans.sort(key=lambda p: p.priority, reverse=True)
        return plans

    def format_chunk(
        self,
        chunk: KnowledgeChunk,
        style: FormatStyle,
        index: Optional[int] = None,
    ) -> str:
        """Format a knowledge chunk for injection.

        Args:
            chunk: The knowledge chunk to format.
            style: The formatting style to use.
            index: Optional index for numbered formatting.

        Returns:
            Formatted string ready for injection.
        """
        return self._formatter.format(chunk, style, index)

    def select_strategy(
        self,
        query: str,
        knowledge: List[KnowledgeChunk],
    ) -> InjectionStrategy:
        """Select the optimal injection strategy based on query and knowledge.

        Args:
            query: The user query.
            knowledge: Available knowledge chunks.

        Returns:
            The recommended injection strategy.
        """
        if not knowledge:
            return InjectionStrategy.LAZY

        avg_relevance = sum(k.relevance for k in knowledge) / len(knowledge)
        has_code = any(k.chunk_type == ChunkType.CODE for k in knowledge)
        has_docs = any(k.chunk_type == ChunkType.DOCUMENTATION for k in knowledge)
        total_tokens = sum(k.token_count for k in knowledge)

        if total_tokens > self.config.max_injection_tokens * 0.8:
            return InjectionStrategy.SECTIONED

        if has_code and has_docs:
            return InjectionStrategy.SECTIONED

        if avg_relevance > 0.7:
            return InjectionStrategy.INLINE

        if len(knowledge) <= 2:
            return InjectionStrategy.PREPEND

        if total_tokens < self.config.max_injection_tokens * 0.3:
            return InjectionStrategy.APPEND

        return InjectionStrategy.CONDITIONAL

    def add_rule(self, rule: InjectionRule) -> None:
        """Add an injection rule at runtime."""
        self._rules.append(rule)
        self._rule_engine = RuleEngine(self._rules)

    def remove_rule(self, rule_id: str) -> bool:
        """Remove an injection rule by ID."""
        before = len(self._rules)
        self._rules = [r for r in self._rules if r.rule_id != rule_id]
        if len(self._rules) < before:
            self._rule_engine = RuleEngine(self._rules)
            return True
        return False

    def add_template(self, template: InjectionTemplate) -> None:
        """Add a reusable injection template."""
        self._templates[template.template_id] = template

    def get_template(self, template_id: str) -> Optional[InjectionTemplate]:
        """Get a template by ID."""
        return self._templates.get(template_id)

    def render_template(
        self,
        template_id: str,
        variables: Dict[str, str],
    ) -> str:
        """Render a template with the given variables.

        Args:
            template_id: The template to render.
            variables: Template variables.

        Returns:
            Rendered template string.

        Raises:
            KeyError: If template_id is not found.
        """
        template = self._templates.get(template_id)
        if not template:
            raise KeyError(f"Template not found: {template_id}")

        result = template.template
        for key, value in variables.items():
            result = result.replace(f"{{{{{key}}}}}", value)
        return result

    def _filter_chunks_for_rule(
        self,
        rule: InjectionRule,
        chunks: List[KnowledgeChunk],
    ) -> List[KnowledgeChunk]:
        """Filter chunks that are applicable to a specific rule."""
        filtered = []
        for chunk in chunks:
            if chunk.relevance < rule.min_relevance:
                continue
            if rule.chunk_types and chunk.chunk_type not in rule.chunk_types:
                continue
            filtered.append(chunk)
        return filtered[:self.config.max_chunks_per_injection]

    def _create_plan(
        self,
        rule: InjectionRule,
        chunks: List[KnowledgeChunk],
        match_type: MatchType,
    ) -> Optional[InjectionPlan]:
        """Create an injection plan from a rule and matching chunks."""
        if not chunks:
            return None

        formatted_parts: List[str] = []
        total_tokens = 0

        for i, chunk in enumerate(chunks):
            if total_tokens + chunk.token_count > rule.max_tokens:
                break
            style = self._select_format_style(chunk)
            formatted = self._formatter.format(chunk, style, i + 1)
            formatted_parts.append(formatted)
            total_tokens += max(1, len(formatted) // 4)

        if not formatted_parts:
            return None

        combined = rule.template
        for i, part in enumerate(formatted_parts):
            combined = combined.replace(f"{{{{chunk_{i + 1}}}}}", part)
            combined = combined.replace(f"{{{{ chunk.content }}}}", part)

        # Remove any unfilled placeholders
        combined = re.sub(r"\{\{.*?\}\}", "", combined)

        return InjectionPlan(
            rule_id=rule.rule_id,
            injection_point=rule.injection_point,
            formatted_content=combined.strip(),
            tokens=total_tokens,
            priority=rule.priority,
            chunk_ids=[c.chunk_id for c in chunks if c.chunk_id],
            metadata={"match_type": match_type.name},
        )

    def _create_default_plan(
        self,
        chunks: List[KnowledgeChunk],
    ) -> Optional[InjectionPlan]:
        """Create a default injection plan when no rules match."""
        if not chunks:
            return None

        sorted_chunks = sorted(chunks, key=lambda c: c.relevance, reverse=True)
        top_chunks = sorted_chunks[:self.config.max_chunks_per_injection]

        parts: List[str] = []
        total_tokens = 0

        for i, chunk in enumerate(top_chunks):
            if total_tokens + chunk.token_count > self.config.max_injection_tokens:
                break
            style = self._select_format_style(chunk)
            formatted = self._formatter.format(chunk, style, i + 1)
            parts.append(formatted)
            total_tokens += max(1, len(formatted) // 4)

        if not parts:
            return None

        content = self.config.injection_separator.join(parts)

        return InjectionPlan(
            rule_id="default",
            injection_point=InjectionPoint.BEFORE_QUERY,
            formatted_content=content,
            tokens=total_tokens,
            priority=1,
            chunk_ids=[c.chunk_id for c in top_chunks if c.chunk_id],
        )

    def _execute_injection(
        self,
        context: str,
        plans: List[InjectionPlan],
        chunks: List[KnowledgeChunk],
    ) -> str:
        """Execute injection plans to produce the final context."""
        sections: Dict[InjectionPoint, List[str]] = defaultdict(list)

        for plan in plans:
            if self.config.deduplicate_injections:
                content_hash = hash(plan.formatted_content)
                if content_hash in self._dedup_hashes:
                    continue
                self._dedup_hashes.add(content_hash)

            sections[plan.injection_point].append(plan.formatted_content)
            self._injection_history.append(plan.rule_id)

        result_parts: List[str] = []

        # Before query injections
        before = sections.get(InjectionPoint.BEFORE_QUERY, [])
        if before:
            result_parts.extend(before)

        # Original context
        result_parts.append(context)

        # After context injections
        after = sections.get(InjectionPoint.AFTER_CONTEXT, [])
        if after:
            result_parts.extend(after)

        # Inline injections (merged into context)
        inline = sections.get(InjectionPoint.INLINE, [])
        if inline:
            result_parts.extend(inline)

        # Section injections
        section = sections.get(InjectionPoint.SECTION, [])
        if section:
            header = self.config.section_header_prefix + "Relevant Knowledge"
            result_parts.append(header)
            result_parts.extend(section)

        # Append injections
        append = sections.get(InjectionPoint.APPEND, [])
        if append:
            result_parts.extend(append)

        return self.config.injection_separator.join(
            p for p in result_parts if p
        )

    def _select_format_style(self, chunk: KnowledgeChunk) -> FormatStyle:
        """Select the best format style for a chunk type."""
        style_map = {
            ChunkType.CODE: FormatStyle.CODE_BLOCK,
            ChunkType.DOCUMENTATION: FormatStyle.BLOCK_QUOTE,
            ChunkType.EXAMPLE: FormatStyle.CODE_BLOCK,
            ChunkType.REFERENCE: FormatStyle.NUMBERED,
            ChunkType.SUMMARY: FormatStyle.PLAIN,
            ChunkType.FACT: FormatStyle.INLINE,
            ChunkType.PROCEDURE: FormatStyle.NUMBERED,
            ChunkType.WARNING: FormatStyle.SEPARATOR,
        }
        return style_map.get(chunk.chunk_type, self.config.default_format)

    def get_injection_history(self) -> List[str]:
        """Get the history of applied rule IDs."""
        return list(self._injection_history)

    def reset_dedup(self) -> None:
        """Reset the deduplication cache."""
        self._dedup_hashes.clear()

    def get_rules(self) -> List[InjectionRule]:
        """Get all registered rules."""
        return list(self._rules)

    def get_statistics(self) -> Dict[str, Any]:
        """Get injection statistics."""
        return {
            "total_rules": len(self._rules),
            "enabled_rules": sum(1 for r in self._rules if r.enabled),
            "total_templates": len(self._templates),
            "injections_made": len(self._injection_history),
            "unique_rules_applied": len(set(self._injection_history)),
        }
