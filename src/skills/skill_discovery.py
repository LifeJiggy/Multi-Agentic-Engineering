"""
Skill Discovery — Find skills from multiple sources, recommend, and browse.

Provides SkillDiscovery for scanning filesystem paths, querying registries,
discovering remote skills, and generating skill recommendations.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

SKILL_FILENAME = "SKILL.md"


class DiscoverySource(Enum):
    """Sources from which skills can be discovered."""

    FILESYSTEM = "filesystem"
    REGISTRY = "registry"
    REMOTE = "remote"
    BUILTIN = "builtin"
    MARKETPLACE = "marketplace"


class SkillStatus(Enum):
    """Status of a discovered skill."""

    AVAILABLE = "available"
    INSTALLED = "installed"
    UPDATE_AVAILABLE = "update_available"
    DEPRECATED = "deprecated"
    INCOMPATIBLE = "incompatible"


@dataclass
class DiscoveredSkill:
    """A skill found by the discovery process."""

    skill_id: str = ""
    name: str = ""
    description: str = ""
    version: str = "0.0.0"
    source: DiscoverySource = DiscoverySource.FILESYSTEM
    path: Optional[Path] = None
    url: Optional[str] = None
    tags: list[str] = field(default_factory=list)
    status: SkillStatus = SkillStatus.AVAILABLE
    checksum: str = ""
    discovered_at: float = field(default_factory=time.time)
    metadata: dict = field(default_factory=dict)

    @property
    def is_local(self) -> bool:
        """True if the skill is available on the local filesystem."""
        return self.path is not None and self.path.exists()

    @property
    def display_name(self) -> str:
        """Human-readable display name."""
        return self.name.replace("-", " ").replace("_", " ").title()


@dataclass
class DiscoveryResult:
    """Result of a discovery scan."""

    source: DiscoverySource = DiscoverySource.FILESYSTEM
    skills: list[DiscoveredSkill] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    scan_duration_ms: float = 0.0
    scanned_paths: int = 0
    timestamp: float = field(default_factory=time.time)


@dataclass
class SkillRecommendation:
    """A recommended skill with reasoning."""

    skill: DiscoveredSkill = field(default_factory=DiscoveredSkill)
    relevance_score: float = 0.0
    reasons: list[str] = field(default_factory=list)


class SkillDiscovery:
    """Discover skills from multiple sources and generate recommendations."""

    def __init__(
        self,
        search_paths: Optional[list[Path]] = None,
        builtin_path: Optional[Path] = None,
        cache_ttl: float = 300.0,
    ) -> """Initialize skill discovery.

        Args:
            search_paths: Directories to scan for SKILL.md files.
            builtin_path: Path to built-in skills directory.
            cache_ttl: Cache time-to-live in seconds.
        """
        self._search_paths = search_paths or []
        self._builtin_path = builtin_path
        self._cache_ttl = cache_ttl
        self._cache: dict[str, DiscoveryResult] = {}
        self._cache_timestamps: dict[str, float] = {}
        self._installed: dict[str, DiscoveredSkill] = {}
        self._marketplace_index: dict[str, dict] = {}
        logger.info(
            "SkillDiscovery initialized (paths=%d, builtin=%s)",
            len(self._search_paths),
            self._builtin_path,
        )

    def add_search_path(self, path: Path) -> None:
        """Add a directory to search for skills."""
        if path not in self._search_paths:
            self._search_paths.append(path)
            self._invalidate_cache(str(path))
            logger.debug("Added search path: %s", path)

    def remove_search_path(self, path: Path) -> None:
        """Remove a directory from the search list."""
        if path in self._search_paths:
            self._search_paths.remove(path)
            self._invalidate_cache(str(path))
            logger.debug("Removed search path: %s", path)

    def discover_filesystem(self, force: bool = False) -> DiscoveryResult:
        """Scan filesystem paths for SKILL.md files.

        Args:
            force: If True, bypass cache.

        Returns:
            DiscoveryResult with found skills and metadata.
        """
        cache_key = "filesystem"
        if not force and self._is_cache_valid(cache_key):
            return self._cache[cache_key]

        start = time.time()
        result = DiscoveryResult(source=DiscoverySource.FILESYSTEM)
        seen_ids: set[str] = set()

        for search_path in self._search_paths:
            if not search_path.exists():
                result.errors.append(f"Path does not exist: {search_path}")
                continue

            result.scanned_paths += 1
            for skill_file in self._find_skill_files(search_path):
                try:
                    skill = self._parse_skill_file(
                        skill_file, DiscoverySource.FILESYSTEM
                    )
                    if skill and skill.skill_id not in seen_ids:
                        result.skills.append(skill)
                        seen_ids.add(skill.skill_id)
                except Exception as exc:
                    result.errors.append(
                        f"Error parsing {skill_file}: {exc}"
                    )

        result.scan_duration_ms = (time.time() - start) * 1000
        self._cache[cache_key] = result
        self._cache_timestamps[cache_key] = time.time()

        logger.info(
            "Filesystem discovery: %d skills found in %.1fms (%d errors)",
            len(result.skills),
            result.scan_duration_ms,
            len(result.errors),
        )
        return result

    def discover_builtin(self, force: bool = False) -> DiscoveryResult:
        """Discover built-in skills.

        Args:
            force: If True, bypass cache.

        Returns:
            DiscoveryResult with built-in skills.
        """
        cache_key = "builtin"
        if not force and self._is_cache_valid(cache_key):
            return self._cache[cache_key]

        start = time.time()
        result = DiscoveryResult(source=DiscoverySource.BUILTIN)

        if not self._builtin_path or not self._builtin_path.exists():
            result.errors.append(
                f"Builtin path not found: {self._builtin_path}"
            )
            result.scan_duration_ms = (time.time() - start) * 1000
            return result

        for skill_file in self._find_skill_files(self._builtin_path):
            try:
                skill = self._parse_skill_file(
                    skill_file, DiscoverySource.BUILTIN
                )
                if skill:
                    skill.status = SkillStatus.INSTALLED
                    result.skills.append(skill)
            except Exception as exc:
                result.errors.append(f"Error parsing {skill_file}: {exc}")

        result.scan_duration_ms = (time.time() - start) * 1000
        self._cache[cache_key] = result
        self._cache_timestamps[cache_key] = time.time()

        logger.info("Builtin discovery: %d skills found", len(result.skills))
        return result

    def discover_all(self, force: bool = False) -> DiscoveryResult:
        """Run all discovery sources and merge results.

        Args:
            force: If True, bypass all caches.

        Returns:
            Merged DiscoveryResult.
        """
        combined = DiscoveryResult(source=DiscoverySource.FILESYSTEM)
        seen_ids: set[str] = set()

        filesystem = self.discover_filesystem(force=force)
        builtin = self.discover_builtin(force=force)

        for result in [filesystem, builtin]:
            combined.errors.extend(result.errors)
            combined.scanned_paths += result.scanned_paths
            for skill in result.skills:
                if skill.skill_id not in seen_ids:
                    combined.skills.append(skill)
                    seen_ids.add(skill.skill_id)

        combined.scan_duration_ms = (
            filesystem.scan_duration_ms + builtin.scan_duration_ms
        )
        logger.info(
            "Combined discovery: %d unique skills from %d sources",
            len(combined.skills),
            2,
        )
        return combined

    def search(
        self,
        query: str,
        tags: Optional[list[str]] = None,
        source: Optional[DiscoverySource] = None,
        status: Optional[SkillStatus] = None,
    ) -> list[DiscoveredSkill]:
        """Search discovered skills by query, tags, source, or status.

        Args:
            query: Search string (matched against name and description).
            tags: Filter by these tags (AND logic).
            source: Filter by discovery source.
            status: Filter by skill status.

        Returns:
            Matching skills sorted by relevance.
        """
        result = self.discover_all()
        candidates = result.skills
        if source:
            candidates = [s for s in candidates if s.source == source]
        if status:
            candidates = [s for s in candidates if s.status == status]
        if tags:
            candidates = [
                s for s in candidates if all(t in s.tags for t in tags)
            ]

        if query:
            scored = []
            query_lower = query.lower()
            for skill in candidates:
                score = self._compute_search_score(skill, query_lower)
                if score > 0:
                    scored.append((score, skill))
            scored.sort(key=lambda x: x[0], reverse=True)
            return [s for _, s in scored]

        return candidates

    def recommend(
        self,
        context: str,
        tags: Optional[list[str]] = None,
        limit: int = 5,
    ) -> list[SkillRecommendation]:
        """Generate skill recommendations based on context.

        Args:
            context: Description of what the user wants to do.
            tags: Optional tag hints to bias recommendations.
            limit: Maximum recommendations to return.

        Returns:
            Ranked list of SkillRecommendation.
        """
        result = self.discover_all()
        recommendations: list[SkillRecommendation] = []
        context_lower = context.lower()

        for skill in result.skills:
            score, reasons = self._compute_recommendation_score(
                skill, context_lower, tags or []
            )
            if score > 0.1:
                recommendations.append(
                    SkillRecommendation(
                        skill=skill,
                        relevance_score=score,
                        reasons=reasons,
                    )
                )

        recommendations.sort(key=lambda r: r.relevance_score, reverse=True)
        return recommendations[:limit]

    def get_installed(self) -> list[DiscoveredSkill]:
        """Get all installed skills."""
        return list(self._installed.values())

    def mark_installed(self, skill: DiscoveredSkill) -> None:
        """Mark a skill as installed."""
        skill.status = SkillStatus.INSTALLED
        self._installed[skill.skill_id] = skill
        logger.info("Marked skill as installed: %s", skill.skill_id)

    def check_updates(self) -> list[tuple[DiscoveredSkill, str]]:
        """Check for available updates to installed skills.

        Returns:
            List of (skill, new_version) tuples.
        """
        updates = []
        available = self.discover_all()
        available_map = {s.skill_id: s for s in available.skills}

        for sid, installed in self._installed.items():
            if sid in available_map:
                latest = available_map[sid]
                if self._version_gt(latest.version, installed.version):
                    updates.append((installed, latest.version))

        return updates

    def register_marketplace(
        self, skills: list[dict[str, Any]]
    ) -> None:
        """Register skills in the marketplace index.

        Args:
            skills: List of skill metadata dicts with at least 'id' and 'name'.
        """
        for skill_data in skills:
            sid = skill_data.get("id", "")
            if sid:
                self._marketplace_index[sid] = skill_data
        logger.info(
            "Registered %d marketplace skills", len(skills)
        )

    def search_marketplace(self, query: str) -> list[dict]:
        """Search the marketplace index."""
        query_lower = query.lower()
        results = []
        for sid, data in self._marketplace_index.items():
            name = data.get("name", "").lower()
            desc = data.get("description", "").lower()
            if query_lower in name or query_lower in desc:
                results.append(data)
        return results

    def get_statistics(self) -> dict[str, Any]:
        """Get discovery statistics."""
        result = self.discover_all()
        source_counts: dict[str, int] = defaultdict(int)
        tag_counts: dict[str, int] = defaultdict(int)
        for skill in result.skills:
            source_counts[skill.source.value] += 1
            for tag in skill.tags:
                tag_counts[tag] += 1

        return {
            "total_skills": len(result.skills),
            "by_source": dict(source_counts),
            "by_tag": dict(tag_counts),
            "installed": len(self._installed),
            "marketplace_indexed": len(self._marketplace_index),
            "search_paths": len(self._search_paths),
            "last_scan_ms": result.scan_duration_ms,
        }

    def _find_skill_files(self, base_path: Path) -> list[Path]:
        """Recursively find SKILL.md files under a base path."""
        found = []
        try:
            for item in base_path.rglob(SKILL_FILENAME):
                if item.is_file():
                    found.append(item)
        except PermissionError as exc:
            logger.warning("Permission denied scanning %s: %s", base_path, exc)
        return found

    def _parse_skill_file(
        self,
        path: Path,
        source: DiscoverySource,
    ) -> Optional[DiscoveredSkill]:
        """Parse a SKILL.md file into a DiscoveredSkill."""
        try:
            raw = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            logger.warning("Cannot read %s: %s", path, exc)
            return None

        frontmatter, body = self._extract_frontmatter(raw)
        if not frontmatter:
            return None

        skill_id = frontmatter.get("name", path.parent.name)
        if not skill_id:
            return None

        checksum = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
        return DiscoveredSkill(
            skill_id=skill_id,
            name=frontmatter.get("name", skill_id),
            description=frontmatter.get("description", ""),
            version=frontmatter.get("version", "0.0.0"),
            source=source,
            path=path,
            tags=frontmatter.get("tags", []),
            checksum=checksum,
            metadata=frontmatter,
        )

    @staticmethod
    def _extract_frontmatter(raw: str) -> tuple[dict, str]:
        """Extract YAML frontmatter and body from markdown."""
        if not raw.startswith("---"):
            return {}, raw

        parts = raw.split("---", 2)
        if len(parts) < 3:
            return {}, raw

        fm_text = parts[1].strip()
        body = parts[2].strip()
        frontmatter: dict[str, Any] = {}

        for line in fm_text.split("\n"):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if ":" in line:
                key, _, value = line.partition(":")
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key == "tags":
                    if value.startswith("["):
                        try:
                            frontmatter[key] = json.loads(value)
                        except json.JSONDecodeError:
                            frontmatter[key] = [
                                t.strip().strip('"')
                                for t in value.strip("[]").split(",")
                            ]
                    else:
                        frontmatter[key] = [t.strip() for t in value.split(",")]
                elif key == "triggers":
                    frontmatter[key] = {}
                else:
                    frontmatter[key] = value

        return frontmatter, body

    @staticmethod
    def _compute_search_score(
        skill: DiscoveredSkill, query_lower: str
    ) -> float:
        """Compute a relevance score for search results."""
        score = 0.0
        name_lower = skill.name.lower()
        desc_lower = skill.description.lower()

        if query_lower == name_lower:
            score += 1.0
        elif query_lower in name_lower:
            score += 0.7
        if query_lower in desc_lower:
            score += 0.3
        for tag in skill.tags:
            if query_lower in tag.lower():
                score += 0.2
        return score

    def _compute_recommendation_score(
        self,
        skill: DiscoveredSkill,
        context_lower: str,
        hint_tags: list[str],
    ) -> tuple[float, list[str]]:
        """Compute recommendation score with reasoning."""
        score = 0.0
        reasons: list[str] = []

        desc_lower = skill.description.lower()
        name_lower = skill.name.lower()

        context_words = set(context_lower.split())
        desc_words = set(desc_lower.split())
        overlap = context_words & desc_words
        if overlap:
            word_score = len(overlap) / max(len(context_words), 1)
            score += word_score * 0.5
            reasons.append(f"Keyword overlap: {', '.join(list(overlap)[:3])}")

        if skill.status == SkillStatus.INSTALLED:
            score += 0.2
            reasons.append("Already installed")

        for tag in skill.tags:
            if tag.lower() in [t.lower() for t in hint_tags]:
                score += 0.3
                reasons.append(f"Tag match: {tag}")

        if skill.skill_id in context_lower or name_lower in context_lower:
            score += 0.8
            reasons.append("Direct name match")

        return min(score, 1.0), reasons

    def _is_cache_valid(self, key: str) -> bool:
        """Check if a cache entry is still valid."""
        if key not in self._cache:
            return False
        ts = self._cache_timestamps.get(key, 0)
        return (time.time() - ts) < self._cache_ttl

    def _invalidate_cache(self, pattern: str = "") -> None:
        """Invalidate cache entries matching a pattern."""
        if not pattern:
            self._cache.clear()
            self._cache_timestamps.clear()
            return
        keys_to_remove = [k for k in self._cache if pattern in k]
        for key in keys_to_remove:
            self._cache.pop(key, None)
            self._cache_timestamps.pop(key, None)

    @staticmethod
    def _version_gt(v1: str, v2: str) -> bool:
        """Check if version v1 is greater than v2."""
        try:
            parts1 = [int(p) for p in v1.split(".")]
            parts2 = [int(p) for p in v2.split(".")]
            return parts1 > parts2
        except (ValueError, AttributeError):
            return False
