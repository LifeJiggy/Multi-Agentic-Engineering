"""
Prompt Library — Template management, search, versioning, and sharing.

Provides a centralized repository for prompt templates with full-text search,
version control, category management, and template sharing capabilities.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)


class TemplateStatus(Enum):
    """Template lifecycle status."""
    DRAFT = "draft"
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    ARCHIVED = "archived"


class SharePermission(Enum):
    """Template sharing permission levels."""
    VIEW = "view"
    USE = "use"
    EDIT = "edit"
    ADMIN = "admin"


@dataclass
class VariableSpec:
    """Specification for a template variable."""
    name: str
    required: bool = True
    type: type = str
    default: Any = None
    description: str = ""
    validator: Optional[Callable[[Any], bool]] = None

    def validate(self, value: Any) -> bool:
        if value is None and self.required and self.default is None:
            return False
        if value is None:
            return True
        if not isinstance(value, self.type):
            try:
                value = self.type(value)
            except (ValueError, TypeError):
                return False
        if self.validator and not self.validator(value):
            return False
        return True


@dataclass
class TemplateVersion:
    """A specific version of a template."""
    version: str
    content: str
    variables: list[VariableSpec]
    created_at: datetime
    author: str
    changelog: str = ""
    checksum: str = ""

    def __post_init__(self) -> None:
        if not self.checksum:
            self.checksum = self._compute_checksum()

    def _compute_checksum(self) -> str:
        data = f"{self.content}{json.dumps([v.name for v in self.variables])}"
        return hashlib.sha256(data.encode()).hexdigest()[:16]


@dataclass
class Template:
    """A prompt template with metadata and versioning."""
    id: str
    name: str
    content: str
    category: str = "general"
    tags: list[str] = field(default_factory=list)
    variables: list[VariableSpec] = field(default_factory=list)
    description: str = ""
    author: str = "system"
    status: TemplateStatus = TemplateStatus.ACTIVE
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    version: str = "1.0.0"
    versions: list[TemplateVersion] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    usage_count: int = 0
    rating: float = 0.0
    rating_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "content": self.content,
            "category": self.category,
            "tags": self.tags,
            "description": self.description,
            "author": self.author,
            "status": self.status.value,
            "version": self.version,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "usage_count": self.usage_count,
            "rating": self.rating,
            "metadata": self.metadata,
        }

    def extract_variables(self) -> list[str]:
        pattern = r"\{\{\s*(\w+)\s*(?:\|[^\}]*)?\}\}"
        return list(set(re.findall(pattern, self.content)))

    def estimate_tokens(self) -> int:
        return len(self.content.split()) + len(self.content) // 4


@dataclass
class SearchResult:
    """A template search result with relevance scoring."""
    template: Template
    score: float
    match_highlights: list[str] = field(default_factory=list)
    match_type: str = "content"


@dataclass
class TemplateCollection:
    """A named collection of templates."""
    id: str
    name: str
    description: str
    template_ids: list[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    owner: str = "system"
    is_public: bool = False


class TemplateIndex:
    """Full-text search index for templates."""

    def __init__(self) -> None:
        self._index: dict[str, dict[str, float]] = {}
        self._doc_count: int = 0

    def add(self, template_id: str, text: str) -> None:
        tokens = self._tokenize(text)
        tf: dict[str, float] = {}
        for token in tokens:
            tf[token] = tf.get(token, 0) + 1.0
        max_tf = max(tf.values()) if tf else 1.0
        for token in tf:
            tf[token] /= max_tf
        self._index[template_id] = tf
        self._doc_count += 1

    def remove(self, template_id: str) -> None:
        self._index.pop(template_id, None)
        self._doc_count = max(0, self._doc_count - 1)

    def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
        query_tokens = self._tokenize(query)
        scores: dict[str, float] = {}
        for doc_id, tf_map in self._index.items():
            score = 0.0
            for token in query_tokens:
                if token in tf_map:
                    df = sum(1 for d in self._index.values() if token in d)
                    idf = 1.0 + (self._doc_count / (1.0 + df))
                    score += tf_map[token] * idf
            if score > 0:
                scores[doc_id] = score
        ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        return ranked[:top_k]

    def _tokenize(self, text: str) -> list[str]:
        text = text.lower()
        text = re.sub(r"[^\w\s]", " ", text)
        tokens = text.split()
        stop_words = {
            "the", "a", "an", "is", "are", "was", "were", "be", "been",
            "being", "have", "has", "had", "do", "does", "did", "will",
            "would", "could", "should", "may", "might", "can", "shall",
            "to", "of", "in", "for", "on", "with", "at", "by", "from",
        }
        return [t for t in tokens if t not in stop_words and len(t) > 1]


class PromptLibrary:
    """
    Centralized prompt template library with search, versioning, and sharing.

    Manages template storage, retrieval, version control, full-text search,
    category management, and cross-user template sharing.
    """

    def __init__(self, storage_path: Optional[Path] = None) -> None:
        self._templates: dict[str, Template] = {}
        self._categories: dict[str, set[str]] = {}
        self._index = TemplateIndex()
        self._collections: dict[str, TemplateCollection] = {}
        self._shares: dict[str, dict[str, SharePermission]] = {}
        self._storage_path = storage_path
        self._hooks: dict[str, list[Callable]] = {
            "before_register": [],
            "after_register": [],
            "before_update": [],
            "after_update": [],
            "on_search": [],
        }
        logger.info("PromptLibrary initialized (storage=%s)", storage_path)

    def register(
        self,
        template: Template,
        *,
        overwrite: bool = False,
    ) -> Template:
        if template.id in self._templates and not overwrite:
            raise ValueError(f"Template '{template.id}' already exists. Use overwrite=True.")

        self._run_hooks("before_register", template)

        if not template.versions:
            template.versions.append(TemplateVersion(
                version=template.version,
                content=template.content,
                variables=template.variables,
                created_at=template.created_at,
                author=template.author,
                changelog="Initial version",
            ))

        self._templates[template.id] = template
        self._index.add(template.id, f"{template.name} {template.content} {' '.join(template.tags)}")

        cat = template.category
        if cat not in self._categories:
            self._categories[cat] = set()
        self._categories[cat].add(template.id)

        self._run_hooks("after_register", template)
        logger.info("Registered template '%s' v%s", template.id, template.version)
        return template

    def get(self, template_id: str) -> Template:
        if template_id not in self._templates:
            raise KeyError(f"Template '{template_id}' not found")
        return self._templates[template_id]

    def get_version(self, template_id: str, version: str) -> TemplateVersion:
        template = self.get(template_id)
        for v in template.versions:
            if v.version == version:
                return v
        raise KeyError(f"Version '{version}' not found for template '{template_id}'")

    def update(
        self,
        template_id: str,
        *,
        content: Optional[str] = None,
        name: Optional[str] = None,
        tags: Optional[list[str]] = None,
        category: Optional[str] = None,
        description: Optional[str] = None,
        variables: Optional[list[VariableSpec]] = None,
        changelog: str = "",
        author: str = "system",
    ) -> Template:
        template = self.get(template_id)
        self._run_hooks("before_update", template)

        if content is not None:
            template.content = content
        if name is not None:
            template.name = name
        if tags is not None:
            template.tags = tags
        if category is not None:
            old_cat = template.category
            if old_cat in self._categories:
                self._categories[old_cat].discard(template_id)
            template.category = category
            if category not in self._categories:
                self._categories[category] = set()
            self._categories[category].add(template_id)
        if description is not None:
            template.description = description
        if variables is not None:
            template.variables = variables

        template.updated_at = datetime.now(timezone.utc)
        parts = template.version.split(".")
        parts[-1] = str(int(parts[-1]) + 1)
        template.version = ".".join(parts)

        template.versions.append(TemplateVersion(
            version=template.version,
            content=template.content,
            variables=template.variables,
            created_at=template.updated_at,
            author=author,
            changelog=changelog,
        ))

        self._index.remove(template_id)
        self._index.add(template_id, f"{template.name} {template.content} {' '.join(template.tags)}")

        self._run_hooks("after_update", template)
        logger.info("Updated template '%s' to v%s", template_id, template.version)
        return template

    def delete(self, template_id: str) -> None:
        template = self.get(template_id)
        cat = template.category
        if cat in self._categories:
            self._categories[cat].discard(template_id)
        self._index.remove(template_id)
        del self._templates[template_id]
        self._shares.pop(template_id, None)
        logger.info("Deleted template '%s'", template_id)

    def search(
        self,
        query: str,
        *,
        category: Optional[str] = None,
        tags: Optional[list[str]] = None,
        status: Optional[TemplateStatus] = None,
        top_k: int = 10,
    ) -> list[SearchResult]:
        self._run_hooks("on_search", query)
        raw_results = self._index.search(query, top_k=top_k * 3)
        results: list[SearchResult] = []
        for doc_id, score in raw_results:
            template = self._templates.get(doc_id)
            if template is None:
                continue
            if status and template.status != status:
                continue
            if category and template.category != category:
                continue
            if tags and not set(tags).intersection(set(template.tags)):
                continue
            highlights = self._find_highlights(template, query)
            results.append(SearchResult(
                template=template,
                score=score,
                match_highlights=highlights,
            ))
            if len(results) >= top_k:
                break
        return results

    def list_by_category(self, category: str) -> list[Template]:
        ids = self._categories.get(category, set())
        return [self._templates[tid] for tid in ids if tid in self._templates]

    def list_all(self, *, status: Optional[TemplateStatus] = None) -> list[Template]:
        templates = list(self._templates.values())
        if status:
            templates = [t for t in templates if t.status == status]
        return sorted(templates, key=lambda t: t.name)

    def list_categories(self) -> dict[str, int]:
        return {cat: len(ids) for cat, ids in self._categories.items()}

    def get_popular(self, top_k: int = 10) -> list[Template]:
        return sorted(
            self._templates.values(),
            key=lambda t: t.usage_count,
            reverse=True,
        )[:top_k]

    def get_recent(self, top_k: int = 10) -> list[Template]:
        return sorted(
            self._templates.values(),
            key=lambda t: t.updated_at,
            reverse=True,
        )[:top_k]

    def increment_usage(self, template_id: str) -> None:
        template = self.get(template_id)
        template.usage_count += 1

    def rate(self, template_id: str, score: float) -> None:
        if not 0.0 <= score <= 5.0:
            raise ValueError("Rating must be between 0.0 and 5.0")
        template = self.get(template_id)
        total = template.rating * template.rating_count
        template.rating_count += 1
        template.rating = (total + score) / template.rating_count

    def create_collection(
        self,
        name: str,
        template_ids: list[str],
        description: str = "",
        owner: str = "system",
    ) -> TemplateCollection:
        for tid in template_ids:
            self.get(tid)
        collection_id = f"col_{uuid.uuid4().hex[:12]}"
        collection = TemplateCollection(
            id=collection_id,
            name=name,
            description=description,
            template_ids=template_ids,
            owner=owner,
        )
        self._collections[collection_id] = collection
        logger.info("Created collection '%s' with %d templates", name, len(template_ids))
        return collection

    def get_collection(self, collection_id: str) -> TemplateCollection:
        if collection_id not in self._collections:
            raise KeyError(f"Collection '{collection_id}' not found")
        return self._collections[collection_id]

    def share_template(
        self,
        template_id: str,
        user_id: str,
        permission: SharePermission,
    ) -> None:
        self.get(template_id)
        if template_id not in self._shares:
            self._shares[template_id] = {}
        self._shares[template_id][user_id] = permission
        logger.info("Shared template '%s' with user '%s' (%s)", template_id, user_id, permission.value)

    def can_access(self, template_id: str, user_id: str, required: SharePermission) -> bool:
        if template_id not in self._shares:
            return True
        user_perm = self._shares[template_id].get(user_id)
        if user_perm is None:
            return False
        hierarchy = [
            SharePermission.VIEW,
            SharePermission.USE,
            SharePermission.EDIT,
            SharePermission.ADMIN,
        ]
        return hierarchy.index(user_perm) >= hierarchy.index(required)

    def export_template(self, template_id: str) -> str:
        template = self.get(template_id)
        return json.dumps(template.to_dict(), indent=2, default=str)

    def import_template(self, data: str, *, overwrite: bool = False) -> Template:
        raw = json.loads(data)
        template = Template(
            id=raw["id"],
            name=raw["name"],
            content=raw["content"],
            category=raw.get("category", "general"),
            tags=raw.get("tags", []),
            description=raw.get("description", ""),
            author=raw.get("author", "imported"),
            version=raw.get("version", "1.0.0"),
            metadata=raw.get("metadata", {}),
        )
        return self.register(template, overwrite=overwrite)

    def save_to_disk(self) -> None:
        if self._storage_path is None:
            logger.warning("No storage path configured, skipping save")
            return
        self._storage_path.mkdir(parents=True, exist_ok=True)
        data = {tid: t.to_dict() for tid, t in self._templates.items()}
        index_path = self._storage_path / "library.json"
        index_path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        logger.info("Saved %d templates to %s", len(data), self._storage_path)

    def load_from_disk(self) -> int:
        if self._storage_path is None:
            return 0
        index_path = self._storage_path / "library.json"
        if not index_path.exists():
            return 0
        data = json.loads(index_path.read_text(encoding="utf-8"))
        count = 0
        for raw in data.values():
            template = Template(
                id=raw["id"],
                name=raw["name"],
                content=raw["content"],
                category=raw.get("category", "general"),
                tags=raw.get("tags", []),
                description=raw.get("description", ""),
                author=raw.get("author", "system"),
                status=TemplateStatus(raw.get("status", "active")),
                version=raw.get("version", "1.0.0"),
                usage_count=raw.get("usage_count", 0),
                rating=raw.get("rating", 0.0),
                metadata=raw.get("metadata", {}),
            )
            self.register(template, overwrite=True)
            count += 1
        logger.info("Loaded %d templates from %s", count, self._storage_path)
        return count

    def register_hook(self, event: str, callback: Callable) -> None:
        if event in self._hooks:
            self._hooks[event].append(callback)

    def _run_hooks(self, event: str, *args: Any) -> None:
        for callback in self._hooks.get(event, []):
            try:
                callback(*args)
            except Exception:
                logger.exception("Hook '%s' failed", event)

    def _find_highlights(self, template: Template, query: str) -> list[str]:
        highlights = []
        query_lower = query.lower()
        for line in template.content.split("\n"):
            if query_lower in line.lower():
                highlights.append(line.strip()[:100])
        for tag in template.tags:
            if query_lower in tag.lower():
                highlights.append(f"tag:{tag}")
        return highlights[:5]

    def stats(self) -> dict[str, Any]:
        return {
            "total_templates": len(self._templates),
            "total_categories": len(self._categories),
            "total_collections": len(self._collections),
            "total_shares": sum(len(s) for s in self._shares.values()),
            "status_counts": {
                status.value: sum(
                    1 for t in self._templates.values() if t.status == status
                )
                for status in TemplateStatus
            },
            "avg_rating": (
                sum(t.rating for t in self._templates.values()) / len(self._templates)
                if self._templates else 0.0
            ),
        }


def create_builtin_library(storage_path: Optional[Path] = None) -> PromptLibrary:
    """Create a PromptLibrary pre-loaded with common built-in templates."""
    library = PromptLibrary(storage_path=storage_path)

    builtins = [
        Template(
            id="summarize",
            name="Summarize Text",
            content="Summarize the following text in {{length | default('3')}} sentences:\n\n{{text}}",
            category="text",
            tags=["summarize", "text", "extraction"],
            description="Generate a concise summary of input text",
            variables=[
                VariableSpec(name="text", required=True, type=str),
                VariableSpec(name="length", required=False, type=str, default="3"),
            ],
        ),
        Template(
            id="classify",
            name="Text Classification",
            content=(
                "Classify the following text into one of these categories: {{categories}}\n\n"
                "Text: {{text}}\n\nProvide the category and a confidence score (0-1)."
            ),
            category="analysis",
            tags=["classify", "text", "analysis"],
            description="Classify text into predefined categories",
            variables=[
                VariableSpec(name="text", required=True, type=str),
                VariableSpec(name="categories", required=True, type=str),
            ],
        ),
        Template(
            id="translate",
            name="Translation",
            content=(
                "Translate the following text to {{target_language}}:\n\n"
                "{{text}}\n\n"
                "Maintain the original tone and meaning."
            ),
            category="text",
            tags=["translate", "text", "language"],
            description="Translate text to a target language",
            variables=[
                VariableSpec(name="text", required=True, type=str),
                VariableSpec(name="target_language", required=True, type=str),
            ],
        ),
        Template(
            id="code_review",
            name="Code Review",
            content=(
                "Review the following {{language}} code for:\n"
                "1. Bugs and potential errors\n"
                "2. Performance issues\n"
                "3. Security vulnerabilities\n"
                "4. Code style and readability\n\n"
                "```{{language}}\n{{code}}\n```\n\n"
                "Provide specific, actionable feedback."
            ),
            category="code",
            tags=["review", "code", "quality"],
            description="Perform a code review with specific feedback",
            variables=[
                VariableSpec(name="code", required=True, type=str),
                VariableSpec(name="language", required=False, type=str, default="python"),
            ],
        ),
        Template(
            id="brainstorm",
            name="Brainstorm Ideas",
            content=(
                "Generate {{count | default('5')}} creative ideas for:\n\n"
                "{{topic}}\n\n"
                "Constraints: {{constraints | default('None')}}\n\n"
                "For each idea, provide:\n"
                "- Title\n"
                "- Brief description (2-3 sentences)\n"
                "- Key benefit\n"
                "- Potential challenge"
            ),
            category="creative",
            tags=["brainstorm", "creative", "ideas"],
            description="Generate creative ideas for a given topic",
            variables=[
                VariableSpec(name="topic", required=True, type=str),
                VariableSpec(name="count", required=False, type=str, default="5"),
                VariableSpec(name="constraints", required=False, type=str, default="None"),
            ],
        ),
        Template(
            id="explain",
            name="Explain Concept",
            content=(
                "Explain {{concept}} to a {{audience | default('general audience')}}.\n\n"
                "Use {{style | default('clear and simple')}} language.\n"
                "Include a real-world analogy if possible.\n"
                "Keep the explanation under {{max_length | default('200')}} words."
            ),
            category="education",
            tags=["explain", "teach", "concept"],
            description="Explain a concept at a specified audience level",
            variables=[
                VariableSpec(name="concept", required=True, type=str),
                VariableSpec(name="audience", required=False, type=str, default="general audience"),
                VariableSpec(name="style", required=False, type=str, default="clear and simple"),
                VariableSpec(name="max_length", required=False, type=str, default="200"),
            ],
        ),
        Template(
            id="extract_info",
            name="Information Extraction",
            content=(
                "Extract the following information from the text:\n"
                "{{fields}}\n\n"
                "Text:\n{{text}}\n\n"
                "Return the results as a structured JSON object."
            ),
            category="extraction",
            tags=["extract", "information", "structured"],
            description="Extract structured information from unstructured text",
            variables=[
                VariableSpec(name="text", required=True, type=str),
                VariableSpec(name="fields", required=True, type=str),
            ],
        ),
        Template(
            id="debate",
            name="Debate Arguments",
            content=(
                "Present arguments {{for_or_for | default('for')}} the following position:\n\n"
                "{{position}}\n\n"
                "Provide:\n"
                "- 3 strong arguments with evidence\n"
                "- 1 counter-argument from the opposing side\n"
                "- Your assessment of the strongest point"
            ),
            category="analysis",
            tags=["debate", "argument", "analysis"],
            description="Present structured debate arguments for a position",
            variables=[
                VariableSpec(name="position", required=True, type=str),
                VariableSpec(name="for_or_for", required=False, type=str, default="for"),
            ],
        ),
    ]

    for template in builtins:
        library.register(template)

    logger.info("Created built-in library with %d templates", len(builtins))
    return library
