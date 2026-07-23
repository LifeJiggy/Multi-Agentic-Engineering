"""
Knowledge loading subsystem.

Provides loaders for various knowledge sources: local files (Markdown, JSON,
YAML), HTTP URLs, and authenticated APIs. Supports batch loading with progress
tracking and configurable retry logic.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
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
    TypeVar,
    Union,
)
from urllib.parse import urlparse

from .base import (
    KnowledgeItem,
    KnowledgeMetadata,
    KnowledgeStatus,
    KnowledgeType,
    KnowledgeError,
    StoreError,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass
class LoaderConfig:
    """Configuration for knowledge loaders."""

    default_type: KnowledgeType = KnowledgeType.FACT
    default_status: KnowledgeStatus = KnowledgeStatus.DRAFT
    default_source: str = ""
    default_confidence: float = 1.0
    auto_validate: bool = False
    max_content_length: int = 100_000
    timeout_seconds: float = 30.0
    max_retries: int = 3
    retry_delay: float = 1.0
    follow_redirects: bool = True
    user_agent: str = "KnowledgeLoader/1.0"
    batch_size: int = 50
    encoding: str = "utf-8"

    def __post_init__(self) -> None:
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if self.max_retries < 0:
            raise ValueError("max_retries must be non-negative")


# ---------------------------------------------------------------------------
# Progress Tracking
# ---------------------------------------------------------------------------

@dataclass
class LoadProgress:
    """Tracks progress of a batch loading operation."""

    total: int = 0
    completed: int = 0
    failed: int = 0
    skipped: int = 0
    errors: List[Tuple[str, str]] = field(default_factory=list)  # (path, error)
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None

    @property
    def percent(self) -> float:
        if self.total == 0:
            return 100.0
        return (self.completed / self.total) * 100.0

    @property
    def is_complete(self) -> bool:
        return self.completed + self.failed + self.skipped >= self.total

    @property
    def duration_seconds(self) -> float:
        if self.started_at is None:
            return 0.0
        end = self.finished_at or datetime.now(timezone.utc)
        return (end - self.started_at).total_seconds()

    def summary(self) -> Dict[str, Any]:
        return {
            "total": self.total,
            "completed": self.completed,
            "failed": self.failed,
            "skipped": self.skipped,
            "percent": round(self.percent, 1),
            "duration_seconds": round(self.duration_seconds, 2),
            "errors": self.errors[:10],
        }


# ---------------------------------------------------------------------------
# Load Result
# ---------------------------------------------------------------------------

@dataclass
class LoadResult:
    """Result of loading a single knowledge item."""

    item: Optional[KnowledgeItem] = None
    source_path: str = ""
    success: bool = True
    error: Optional[str] = None
    warnings: List[str] = field(default_factory=list)

    @classmethod
    def ok(cls, item: KnowledgeItem, source: str = "") -> LoadResult:
        return cls(item=item, source_path=source, success=True)

    @classmethod
    def fail(cls, error: str, source: str = "") -> LoadResult:
        return cls(item=None, source_path=source, success=False, error=error)


# ---------------------------------------------------------------------------
# Abstract Base Loader
# ---------------------------------------------------------------------------

class BaseLoader(ABC):
    """Abstract base class for all knowledge loaders."""

    def __init__(self, config: Optional[LoaderConfig] = None) -> None:
        self.config = config or LoaderConfig()

    @abstractmethod
    def load(self, source: str) -> LoadResult:
        """Load knowledge from a single source."""

    @abstractmethod
    def can_handle(self, source: str) -> bool:
        """Check whether this loader can handle the given source."""

    def load_many(self, sources: Sequence[str]) -> List[LoadResult]:
        """Load knowledge from multiple sources sequentially."""
        results: List[LoadResult] = []
        for source in sources:
            try:
                result = self.load(source)
                results.append(result)
            except Exception as exc:
                logger.error("Failed to load %s: %s", source, exc)
                results.append(LoadResult.fail(str(exc), source))
        return results


# ---------------------------------------------------------------------------
# File Loaders
# ---------------------------------------------------------------------------

class MarkdownLoader(BaseLoader):
    """
    Loads knowledge from Markdown files.

    Supports front-matter metadata (YAML between --- delimiters) and
    extracts title from the first H1 heading if not present in front-matter.
    """

    def can_handle(self, source: str) -> bool:
        return source.lower().endswith((".md", ".markdown", ".mdx"))

    def load(self, source: str) -> LoadResult:
        try:
            path = Path(source)
            if not path.exists():
                return LoadResult.fail(f"File not found: {source}", source)
            if not path.is_file():
                return LoadResult.fail(f"Not a file: {source}", source)

            content = path.read_text(encoding=self.config.encoding)
            if len(content) > self.config.max_content_length:
                content = content[: self.config.max_content_length]
                logger.warning("Truncated content for %s", source)

            metadata_dict, body = self._parse_front_matter(content)
            title = metadata_dict.get("title", self._extract_title(body))
            tags = self._parse_tags(metadata_dict.get("tags", []))
            ktype = KnowledgeType.from_str(
                metadata_dict.get("type", str(self.config.default_type))
            )

            item = KnowledgeItem(
                id=str(metadata_dict.get("id", uuid.uuid4().hex)),
                title=title,
                content=body.strip(),
                knowledge_type=ktype,
                status=KnowledgeStatus.from_str(
                    metadata_dict.get("status", str(self.config.default_status))
                ),
                metadata=KnowledgeMetadata(
                    tags=tags,
                    source=metadata_dict.get("source", str(path)),
                    author=metadata_dict.get("author", ""),
                    confidence=float(
                        metadata_dict.get("confidence", self.config.default_confidence)
                    ),
                ),
            )

            warnings: List[str] = []
            if not item.content:
                warnings.append("Empty content")
            if not item.title:
                item.title = path.stem

            return LoadResult(item=item, source_path=source, warnings=warnings)

        except Exception as exc:
            logger.error("MarkdownLoader error for %s: %s", source, exc)
            return LoadResult.fail(str(exc), source)

    @staticmethod
    def _parse_front_matter(content: str) -> Tuple[Dict[str, Any], str]:
        """Extract YAML front-matter and body from Markdown."""
        match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", content, re.DOTALL)
        if not match:
            return {}, content
        yaml_text, body = match.group(1), match.group(2)
        try:
            import yaml
            metadata = yaml.safe_load(yaml_text) or {}
        except ImportError:
            metadata = {}
            logger.warning("PyYAML not installed; skipping front-matter parsing")
        except Exception as exc:
            metadata = {}
            logger.warning("Failed to parse front-matter: %s", exc)
        return metadata, body

    @staticmethod
    def _extract_title(body: str) -> str:
        """Extract the first H1 heading as title."""
        match = re.match(r"^#\s+(.+)$", body, re.MULTILINE)
        return match.group(1).strip() if match else ""

    @staticmethod
    def _parse_tags(tags: Any) -> List[str]:
        """Normalize tags from various formats."""
        if isinstance(tags, str):
            return [t.strip() for t in tags.split(",") if t.strip()]
        if isinstance(tags, list):
            return [str(t).strip() for t in tags if t]
        return []


class JsonKnowledgeLoader(BaseLoader):
    """
    Loads knowledge from JSON files.

    Supports two formats:
    1. Single object: a single KnowledgeItem dictionary
    2. Array of objects: multiple KnowledgeItem dictionaries
    """

    def can_handle(self, source: str) -> bool:
        return source.lower().endswith(".json")

    def load(self, source: str) -> LoadResult:
        try:
            path = Path(source)
            if not path.exists():
                return LoadResult.fail(f"File not found: {source}", source)

            raw = path.read_text(encoding=self.config.encoding)
            data = json.loads(raw)

            if isinstance(data, list):
                items = [self._parse_item(d, source) for d in data]
                if not items:
                    return LoadResult.fail("Empty array in JSON file", source)
                # Return the first item; batch loading handles arrays
                return LoadResult.ok(items[0], source)

            if isinstance(data, dict):
                item = self._parse_item(data, source)
                return LoadResult.ok(item, source)

            return LoadResult.fail(
                f"Expected JSON object or array, got {type(data).__name__}",
                source,
            )

        except json.JSONDecodeError as exc:
            return LoadResult.fail(f"Invalid JSON: {exc}", source)
        except Exception as exc:
            return LoadResult.fail(str(exc), source)

    def _parse_item(self, data: Dict[str, Any], source: str) -> KnowledgeItem:
        """Parse a single item dict, applying defaults for missing fields."""
        return KnowledgeItem.from_dict(data)


class YamlKnowledgeLoader(BaseLoader):
    """
    Loads knowledge from YAML files.

    Supports single-document and multi-document YAML. Requires PyYAML.
    """

    def can_handle(self, source: str) -> bool:
        return source.lower().endswith((".yaml", ".yml"))

    def load(self, source: str) -> LoadResult:
        try:
            import yaml
        except ImportError:
            return LoadResult.fail(
                "PyYAML is required for YAML loading. Install with: pip install pyyaml",
                source,
            )

        try:
            path = Path(source)
            if not path.exists():
                return LoadResult.fail(f"File not found: {source}", source)

            raw = path.read_text(encoding=self.config.encoding)
            documents = list(yaml.safe_load_all(raw))

            if not documents:
                return LoadResult.fail("Empty YAML file", source)

            first = documents[0]
            if isinstance(first, dict):
                item = KnowledgeItem.from_dict(first)
                return LoadResult.ok(item, source)
            elif isinstance(first, list) and first:
                item = KnowledgeItem.from_dict(first[0])
                return LoadResult.ok(item, source)

            return LoadResult.fail("Unrecognized YAML structure", source)

        except yaml.YAMLError as exc:
            return LoadResult.fail(f"Invalid YAML: {exc}", source)
        except Exception as exc:
            return LoadResult.fail(str(exc), source)


# ---------------------------------------------------------------------------
# URL / HTTP Loader
# ---------------------------------------------------------------------------

@dataclass
class HttpLoaderConfig(LoaderConfig):
    """Extended config for HTTP-based loaders."""

    headers: Dict[str, str] = field(default_factory=dict)
    auth_token: Optional[str] = None
    auth_type: str = "Bearer"  # Bearer, Basic, Token


class UrlKnowledgeLoader(BaseLoader):
    """
    Loads knowledge from HTTP/HTTPS URLs.

    Fetches content with configurable headers, auth, and retry logic.
    Attempts to parse the response as JSON, YAML, or Markdown.
    """

    def __init__(self, config: Optional[HttpLoaderConfig] = None) -> None:
        cfg = config or HttpLoaderConfig()
        super().__init__(cfg)
        self._http_config: HttpLoaderConfig = cfg

    def can_handle(self, source: str) -> bool:
        parsed = urlparse(source)
        return parsed.scheme in ("http", "https")

    def load(self, source: str) -> LoadResult:
        try:
            import urllib.request
            import urllib.error
            import ssl
        except ImportError:
            return LoadResult.fail("urllib not available", source)

        try:
            content = self._fetch_with_retry(source)
            if content is None:
                return LoadResult.fail(f"Failed to fetch URL: {source}", source)

            item = self._parse_response(content, source)
            return LoadResult.ok(item, source)

        except Exception as exc:
            logger.error("UrlKnowledgeLoader error for %s: %s", source, exc)
            return LoadResult.fail(str(exc), source)

    def _fetch_with_retry(self, url: str) -> Optional[str]:
        """Fetch URL content with exponential backoff retry."""
        import urllib.request
        import urllib.error
        import ssl

        headers = dict(self._http_config.headers)
        headers["User-Agent"] = self._http_config.user_agent

        if self._http_config.auth_token:
            auth_type = self._http_config.auth_type
            headers["Authorization"] = f"{auth_type} {self._http_config.auth_token}"

        ctx = ssl.create_default_context()

        for attempt in range(self._http_config.max_retries):
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(
                    req,
                    timeout=self._http_config.timeout_seconds,
                    context=ctx,
                ) as resp:
                    return resp.read().decode(self._http_config.encoding)

            except urllib.error.HTTPError as exc:
                if exc.code == 429:
                    delay = self._http_config.retry_delay * (2 ** attempt)
                    logger.warning(
                        "Rate limited on %s, retrying in %.1fs", url, delay
                    )
                    time.sleep(delay)
                    continue
                if exc.code >= 500:
                    delay = self._http_config.retry_delay * (2 ** attempt)
                    logger.warning(
                        "Server error %d on %s, retrying in %.1fs",
                        exc.code, url, delay,
                    )
                    time.sleep(delay)
                    continue
                logger.error("HTTP %d fetching %s", exc.code, url)
                return None

            except Exception as exc:
                delay = self._http_config.retry_delay * (2 ** attempt)
                logger.warning(
                    "Request error on %s (attempt %d): %s, retrying in %.1fs",
                    url, attempt + 1, exc, delay,
                )
                time.sleep(delay)

        return None

    def _parse_response(self, content: str, url: str) -> KnowledgeItem:
        """Attempt to parse fetched content as JSON, YAML, or plain text."""
        # Try JSON
        try:
            data = json.loads(content)
            if isinstance(data, dict):
                return KnowledgeItem.from_dict(data)
        except (json.JSONDecodeError, KeyError):
            pass

        # Try YAML
        try:
            import yaml
            data = yaml.safe_load(content)
            if isinstance(data, dict):
                return KnowledgeItem.from_dict(data)
        except ImportError:
            pass
        except Exception:
            pass

        # Fall back to plain text
        parsed_url = urlparse(url)
        title = parsed_url.path.split("/")[-1] or parsed_url.hostname or url

        return KnowledgeItem(
            title=title,
            content=content,
            knowledge_type=self.config.default_type,
            metadata=KnowledgeMetadata(
                source=url,
                confidence=self.config.default_confidence,
            ),
        )


# ---------------------------------------------------------------------------
# API Loader with Authentication
# ---------------------------------------------------------------------------

@dataclass
class ApiLoaderConfig(HttpLoaderConfig):
    """Configuration for API-based knowledge loading."""

    base_url: str = ""
    endpoint: str = ""
    api_key: Optional[str] = None
    api_key_header: str = "X-API-Key"
    query_params: Dict[str, str] = field(default_factory=dict)
    item_path: Optional[str] = None  # JSONPath-like to extract items from response


class ApiKnowledgeLoader(BaseLoader):
    """
    Loads knowledge from REST APIs with authentication support.

    Supports API key, Bearer token, and Basic auth. Can extract items
    from nested JSON responses using dot-notation paths.
    """

    def __init__(self, config: Optional[ApiLoaderConfig] = None) -> None:
        cfg = config or ApiLoaderConfig()
        super().__init__(cfg)
        self._api_config: ApiLoaderConfig = cfg

    def can_handle(self, source: str) -> bool:
        return source.startswith("api://") or self._api_config.base_url != ""

    def load(self, source: str) -> LoadResult:
        try:
            url = self._build_url(source)
            headers = self._build_headers()
            content = self._fetch(url, headers)
            if content is None:
                return LoadResult.fail(f"API request failed: {url}", source)

            data = json.loads(content)
            items = self._extract_items(data)
            if not items:
                return LoadResult.fail("No items found in API response", source)

            item = KnowledgeItem.from_dict(items[0])
            item.metadata.source = source
            return LoadResult.ok(item, source)

        except Exception as exc:
            logger.error("ApiKnowledgeLoader error for %s: %s", source, exc)
            return LoadResult.fail(str(exc), source)

    def load_all(self, source: str) -> List[LoadResult]:
        """Load all items from an API endpoint."""
        try:
            url = self._build_url(source)
            headers = self._build_headers()
            content = self._fetch(url, headers)
            if content is None:
                return [LoadResult.fail(f"API request failed: {url}", source)]

            data = json.loads(content)
            items = self._extract_items(data)
            results = []
            for item_data in items:
                try:
                    item = KnowledgeItem.from_dict(item_data)
                    item.metadata.source = source
                    results.append(LoadResult.ok(item, source))
                except Exception as exc:
                    results.append(LoadResult.fail(str(exc), source))
            return results

        except Exception as exc:
            return [LoadResult.fail(str(exc), source)]

    def _build_url(self, source: str) -> str:
        """Construct the full API URL."""
        if source.startswith("api://"):
            path = source[len("api://"):]
        else:
            path = source

        base = self._api_config.base_url.rstrip("/")
        endpoint = self._api_config.endpoint.lstrip("/")
        path = path.lstrip("/")

        parts = [p for p in [base, endpoint, path] if p]
        url = "/".join(parts)

        if self._api_config.query_params:
            qs = "&".join(f"{k}={v}" for k, v in self._api_config.query_params.items())
            url += f"?{qs}"

        return url

    def _build_headers(self) -> Dict[str, str]:
        """Build request headers with authentication."""
        headers = dict(self._api_config.headers)
        headers["User-Agent"] = self._api_config.user_agent
        headers["Accept"] = "application/json"

        if self._api_config.api_key:
            headers[self._api_config.api_key_header] = self._api_config.api_key
        elif self._api_config.auth_token:
            headers["Authorization"] = (
                f"{self._api_config.auth_type} {self._api_config.auth_token}"
            )

        return headers

    def _fetch(self, url: str, headers: Dict[str, str]) -> Optional[str]:
        """Make HTTP GET request."""
        import urllib.request
        import urllib.error
        import ssl

        ctx = ssl.create_default_context()
        req = urllib.request.Request(url, headers=headers)

        try:
            with urllib.request.urlopen(
                req, timeout=self._api_config.timeout_seconds, context=ctx
            ) as resp:
                return resp.read().decode(self._api_config.encoding)
        except Exception as exc:
            logger.error("API fetch failed for %s: %s", url, exc)
            return None

    def _extract_items(self, data: Any) -> List[Dict[str, Any]]:
        """Extract items from API response using optional item_path."""
        if self._api_config.item_path:
            result = data
            for key in self._api_config.item_path.split("."):
                if isinstance(result, dict) and key in result:
                    result = result[key]
                else:
                    return []
            if isinstance(result, list):
                return [i for i in result if isinstance(i, dict)]
            if isinstance(result, dict):
                return [result]
            return []

        if isinstance(data, list):
            return [i for i in data if isinstance(i, dict)]
        if isinstance(data, dict):
            return [data]
        return []


# ---------------------------------------------------------------------------
# Batch Loader
# ---------------------------------------------------------------------------

class BatchKnowledgeLoader:
    """
    Orchestrates loading knowledge from multiple sources with progress tracking.

    Supports mixed source types (files, URLs, APIs) and configurable
    post-processing hooks.
    """

    def __init__(
        self,
        config: Optional[LoaderConfig] = None,
        *,
        progress_callback: Optional[Callable[[LoadProgress], None]] = None,
        item_transform: Optional[Callable[[KnowledgeItem], KnowledgeItem]] = None,
    ) -> None:
        self.config = config or LoaderConfig()
        self._progress_callback = progress_callback
        self._item_transform = item_transform
        self._loaders: List[BaseLoader] = []
        self._register_default_loaders()
        logger.info("BatchKnowledgeLoader initialized with %d loaders", len(self._loaders))

    def _register_default_loaders(self) -> None:
        """Register the built-in loaders."""
        self._loaders = [
            MarkdownLoader(self.config),
            JsonKnowledgeLoader(self.config),
            YamlKnowledgeLoader(self.config),
            UrlKnowledgeLoader(HttpLoaderConfig(
                timeout_seconds=self.config.timeout_seconds,
                max_retries=self.config.max_retries,
                retry_delay=self.config.retry_delay,
                user_agent=self.config.user_agent,
            )),
            ApiKnowledgeLoader(ApiLoaderConfig(
                timeout_seconds=self.config.timeout_seconds,
                max_retries=self.config.max_retries,
                retry_delay=self.config.retry_delay,
                user_agent=self.config.user_agent,
            )),
        ]

    def register_loader(self, loader: BaseLoader) -> None:
        """Register an additional loader. Prepended to take priority."""
        self._loaders.insert(0, loader)

    def _get_loader(self, source: str) -> Optional[BaseLoader]:
        """Find the first loader that can handle the source."""
        for loader in self._loaders:
            if loader.can_handle(source):
                return loader
        return None

    def load(
        self,
        sources: Sequence[str],
        *,
        on_error: str = "continue",  # continue, skip, raise
    ) -> Tuple[List[KnowledgeItem], LoadProgress]:
        """
        Load knowledge from multiple sources.

        Returns a tuple of (items, progress). Items only contains
        successfully loaded items. Progress contains full statistics.
        """
        progress = LoadProgress(
            total=len(sources),
            started_at=datetime.now(timezone.utc),
        )

        items: List[KnowledgeItem] = []

        for i, source in enumerate(sources):
            loader = self._get_loader(source)
            if loader is None:
                progress.skipped += 1
                progress.errors.append((source, "No matching loader"))
                logger.warning("No loader for source: %s", source)
                self._emit_progress(progress)
                continue

            try:
                result = loader.load(source)
                if result.success and result.item is not None:
                    item = result.item
                    if self._item_transform:
                        item = self._item_transform(item)
                    items.append(item)
                    progress.completed += 1
                    if result.warnings:
                        for w in result.warnings:
                            logger.warning("Warning loading %s: %s", source, w)
                else:
                    progress.failed += 1
                    error_msg = result.error or "Unknown error"
                    progress.errors.append((source, error_msg))
                    logger.error("Failed to load %s: %s", source, error_msg)
                    if on_error == "raise":
                        raise StoreError(f"Loading failed for {source}: {error_msg}")

            except StoreError:
                raise
            except Exception as exc:
                progress.failed += 1
                progress.errors.append((source, str(exc)))
                logger.error("Exception loading %s: %s", source, exc)
                if on_error == "raise":
                    raise

            self._emit_progress(progress)

        progress.finished_at = datetime.now(timezone.utc)
        logger.info(
            "Batch load complete: %d/%d succeeded, %d failed, %d skipped",
            progress.completed, progress.total, progress.failed, progress.skipped,
        )
        return items, progress

    def load_from_directory(
        self,
        directory: str,
        *,
        pattern: str = "**/*",
        recursive: bool = True,
    ) -> Tuple[List[KnowledgeItem], LoadProgress]:
        """Load all matching knowledge files from a directory."""
        path = Path(directory)
        if not path.exists():
            return [], LoadProgress(
                total=0,
                started_at=datetime.now(timezone.utc),
                finished_at=datetime.now(timezone.utc),
            )

        glob_pattern = pattern if recursive else pattern.replace("**", "*")
        sources = [
            str(f) for f in path.glob(glob_pattern)
            if f.is_file() and self._is_knowledge_file(f)
        ]

        logger.info("Found %d knowledge files in %s", len(sources), directory)
        return self.load(sources)

    def _is_knowledge_file(self, path: Path) -> bool:
        """Check if a file is a supported knowledge format."""
        suffixes = (".md", ".markdown", ".mdx", ".json", ".yaml", ".yml")
        return path.suffix.lower() in suffixes

    def _emit_progress(self, progress: LoadProgress) -> None:
        """Invoke the progress callback if set."""
        if self._progress_callback:
            try:
                self._progress_callback(progress)
            except Exception as exc:
                logger.warning("Progress callback error: %s", exc)


# ---------------------------------------------------------------------------
# File Discovery
# ---------------------------------------------------------------------------

class KnowledgeFileDiscovery:
    """Discovers knowledge files across filesystem locations."""

    SUPPORTED_EXTENSIONS = {".md", ".markdown", ".mdx", ".json", ".yaml", ".yml"}

    def __init__(self, search_paths: Optional[Sequence[str]] = None) -> None:
        self._search_paths = [Path(p) for p in (search_paths or [])]

    def add_search_path(self, path: str) -> None:
        """Add a directory to search for knowledge files."""
        p = Path(path)
        if p.exists() and p.is_dir():
            self._search_paths.append(p)
        else:
            logger.warning("Search path does not exist or is not a dir: %s", path)

    def discover(self, pattern: str = "**/*") -> List[str]:
        """Find all knowledge files in registered search paths."""
        found: List[str] = []
        seen: set[str] = set()

        for search_path in self._search_paths:
            if not search_path.exists():
                continue
            for file_path in search_path.glob(pattern):
                if not file_path.is_file():
                    continue
                if file_path.suffix.lower() not in self.SUPPORTED_EXTENSIONS:
                    continue
                resolved = str(file_path.resolve())
                if resolved not in seen:
                    seen.add(resolved)
                    found.append(resolved)

        logger.info("Discovered %d knowledge files", len(found))
        return sorted(found)

    def discover_by_extension(self, extension: str) -> List[str]:
        """Find files matching a specific extension."""
        ext = extension if extension.startswith(".") else f".{extension}"
        return [
            f for f in self.discover()
            if f.lower().endswith(ext.lower())
        ]


# ---------------------------------------------------------------------------
# Validation Helpers
# ---------------------------------------------------------------------------

class LoadValidator:
    """Validates knowledge items after loading."""

    def __init__(
        self,
        *,
        require_title: bool = False,
        require_content: bool = True,
        max_content_length: int = 100_000,
        min_confidence: float = 0.0,
        max_confidence: float = 1.0,
        allowed_types: Optional[Set[KnowledgeType]] = None,
    ) -> None:
        self.require_title = require_title
        self.require_content = require_content
        self.max_content_length = max_content_length
        self.min_confidence = min_confidence
        self.max_confidence = max_confidence
        self.allowed_types = allowed_types

    def validate(self, item: KnowledgeItem) -> List[str]:
        """Return a list of validation errors. Empty means valid."""
        errors: List[str] = []

        if self.require_title and not item.title.strip():
            errors.append("Title is required but empty")

        if self.require_content and not item.content.strip():
            errors.append("Content is required but empty")

        if len(item.content) > self.max_content_length:
            errors.append(
                f"Content exceeds max length ({len(item.content)} > "
                f"{self.max_content_length})"
            )

        conf = item.metadata.confidence
        if conf < self.min_confidence or conf > self.max_confidence:
            errors.append(
                f"Confidence {conf} outside allowed range "
                f"[{self.min_confidence}, {self.max_confidence}]"
            )

        if self.allowed_types and item.knowledge_type not in self.allowed_types:
            errors.append(
                f"Type {item.knowledge_type} not in allowed types "
                f"{[str(t) for t in self.allowed_types]}"
            )

        return errors

    def validate_batch(self, items: Sequence[KnowledgeItem]) -> List[Tuple[str, List[str]]]:
        """Validate a batch. Returns list of (item_id, errors) for invalid items."""
        results: List[Tuple[str, List[str]]] = []
        for item in items:
            errors = self.validate(item)
            if errors:
                results.append((item.id, errors))
        return results
