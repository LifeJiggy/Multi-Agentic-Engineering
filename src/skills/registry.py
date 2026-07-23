"""Skill registry and lookup for the Multi-Agent Engineering System.

This module provides skill registration, discovery, lookup by ID/name/trigger,
versioning, dependency resolution, and statistics tracking.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .base import (
    SkillDefinition,
    SkillMetadata,
    SkillStatus,
    SkillTrigger,
    compare_versions,
    is_version_compatible,
)

logger = logging.getLogger(__name__)


# --- Skill Statistics ---

class SkillStatistics:
    """Track statistics for skill usage and performance."""

    def __init__(self):
        """Initialize statistics tracker."""
        self._execution_counts: Dict[str, int] = defaultdict(int)
        self._success_counts: Dict[str, int] = defaultdict(int)
        self._failure_counts: Dict[str, int] = defaultdict(int)
        self._total_execution_time: Dict[str, float] = defaultdict(float)
        self._last_executed: Dict[str, datetime] = {}
        self._error_messages: Dict[str, List[str]] = defaultdict(list)

    def record_execution(
        self,
        skill_id: str,
        success: bool,
        execution_time: float,
        error_message: Optional[str] = None,
    ) -> None:
        """Record a skill execution."""
        self._execution_counts[skill_id] += 1
        self._total_execution_time[skill_id] += execution_time
        self._last_executed[skill_id] = datetime.utcnow()

        if success:
            self._success_counts[skill_id] += 1
        else:
            self._failure_counts[skill_id] += 1
            if error_message:
                self._error_messages[skill_id].append(error_message)
                if len(self._error_messages[skill_id]) > 100:
                    self._error_messages[skill_id] = self._error_messages[skill_id][-100:]

    def get_stats(self, skill_id: str) -> Dict[str, Any]:
        """Get statistics for a specific skill."""
        executions = self._execution_counts[skill_id]
        successes = self._success_counts[skill_id]
        failures = self._failure_counts[skill_id]
        total_time = self._total_execution_time[skill_id]

        avg_time = total_time / executions if executions > 0 else 0.0
        success_rate = successes / executions if executions > 0 else 0.0

        return {
            "skill_id": skill_id,
            "total_executions": executions,
            "successes": successes,
            "failures": failures,
            "success_rate": success_rate,
            "avg_execution_time": avg_time,
            "total_execution_time": total_time,
            "last_executed": self._last_executed.get(skill_id),
            "recent_errors": self._error_messages[skill_id][-5:],
        }

    def get_all_stats(self) -> Dict[str, Dict[str, Any]]:
        """Get statistics for all tracked skills."""
        all_ids = set(self._execution_counts.keys())
        return {skill_id: self.get_stats(skill_id) for skill_id in all_ids}

    def get_top_skills(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Get top skills by execution count."""
        stats = self.get_all_stats()
        sorted_stats = sorted(
            stats.values(),
            key=lambda s: s["total_executions"],
            reverse=True,
        )
        return sorted_stats[:limit]

    def get_least_used_skills(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Get least used skills by execution count."""
        stats = self.get_all_stats()
        sorted_stats = sorted(
            stats.values(),
            key=lambda s: s["total_executions"],
        )
        return sorted_stats[:limit]

    def get_slowest_skills(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Get slowest skills by average execution time."""
        stats = self.get_all_stats()
        sorted_stats = sorted(
            stats.values(),
            key=lambda s: s["avg_execution_time"],
            reverse=True,
        )
        return sorted_stats[:limit]

    def get_least_reliable_skills(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Get least reliable skills by failure rate."""
        stats = self.get_all_stats()
        executed = [s for s in stats.values() if s["total_executions"] > 0]
        sorted_stats = sorted(
            executed,
            key=lambda s: s["success_rate"],
        )
        return sorted_stats[:limit]

    def reset_stats(self, skill_id: Optional[str] = None) -> None:
        """Reset statistics for a skill or all skills."""
        if skill_id:
            self._execution_counts.pop(skill_id, None)
            self._success_counts.pop(skill_id, None)
            self._failure_counts.pop(skill_id, None)
            self._total_execution_time.pop(skill_id, None)
            self._last_executed.pop(skill_id, None)
            self._error_messages.pop(skill_id, None)
        else:
            self._execution_counts.clear()
            self._success_counts.clear()
            self._failure_counts.clear()
            self._total_execution_time.clear()
            self._last_executed.clear()
            self._error_messages.clear()


# --- Dependency Resolver ---

class DependencyResolver:
    """Resolve skill dependencies and detect circular dependencies."""

    def __init__(self):
        """Initialize the dependency resolver."""
        self._dependency_graph: Dict[str, Set[str]] = {}
        self._resolved_cache: Dict[str, List[str]] = {}

    def build_graph(self, skills: Dict[str, SkillDefinition]) -> None:
        """Build the dependency graph from skills."""
        self._dependency_graph.clear()
        self._resolved_cache.clear()

        for skill_id, skill in skills.items():
            deps = set(skill.metadata.dependencies)
            self._dependency_graph[skill_id] = deps

    def resolve_order(self, skill_id: str) -> List[str]:
        """Get the topological order of dependencies for a skill."""
        if skill_id in self._resolved_cache:
            return self._resolved_cache[skill_id]

        visited: Set[str] = set()
        order: List[str] = []
        self._resolve_dfs(skill_id, visited, order)
        self._resolved_cache[skill_id] = order
        return order

    def _resolve_dfs(
        self,
        skill_id: str,
        visited: Set[str],
        order: List[str],
        path: Optional[Set[str]] = None,
    ) -> None:
        """DFS traversal for dependency resolution."""
        if path is None:
            path = set()

        if skill_id in path:
            raise ValueError(f"Circular dependency detected: {skill_id} -> {list(path)}")

        if skill_id in visited:
            return

        path.add(skill_id)
        deps = self._dependency_graph.get(skill_id, set())

        for dep_id in deps:
            self._resolve_dfs(dep_id, visited, order, path.copy())

        visited.add(skill_id)
        order.append(skill_id)

    def detect_circular(self) -> List[List[str]]:
        """Detect all circular dependencies in the graph."""
        cycles = []
        visited: Set[str] = set()
        rec_stack: Set[str] = set()
        path: List[str] = []

        def dfs(node: str) -> None:
            visited.add(node)
            rec_stack.add(node)
            path.append(node)

            for dep in self._dependency_graph.get(node, set()):
                if dep not in visited:
                    dfs(dep)
                elif dep in rec_stack:
                    cycle_start = path.index(dep)
                    cycles.append(path[cycle_start:] + [dep])

            path.pop()
            rec_stack.remove(node)

        for node in self._dependency_graph:
            if node not in visited:
                dfs(node)

        return cycles

    def get_all_dependencies(self, skill_id: str) -> Set[str]:
        """Get all transitive dependencies of a skill."""
        all_deps: Set[str] = set()
        queue = [skill_id]

        while queue:
            current = queue.pop(0)
            deps = self._dependency_graph.get(current, set())
            for dep in deps:
                if dep not in all_deps:
                    all_deps.add(dep)
                    queue.append(dep)

        return all_deps

    def get_dependents(self, skill_id: str) -> Set[str]:
        """Get all skills that depend on the given skill."""
        dependents: Set[str] = set()
        for sid, deps in self._dependency_graph.items():
            if skill_id in deps:
                dependents.add(sid)
        return dependents

    def validate_dependencies(self, available_skills: Set[str]) -> Tuple[bool, List[str]]:
        """Validate that all dependencies are satisfied."""
        errors = []
        for skill_id, deps in self._dependency_graph.items():
            for dep in deps:
                if dep not in available_skills:
                    errors.append(f"Skill '{skill_id}' depends on '{dep}' which is not available")
        return len(errors) == 0, errors


# --- Skill Version Manager ---

class SkillVersionManager:
    """Manage skill versions and version-based lookups."""

    def __init__(self):
        """Initialize the version manager."""
        self._versions: Dict[str, Dict[str, SkillDefinition]] = defaultdict(dict)
        self._latest: Dict[str, str] = {}

    def register_version(self, skill: SkillDefinition) -> None:
        """Register a skill version."""
        name = skill.metadata.name
        version = skill.metadata.version

        self._versions[name][version] = skill

        if name not in self._latest:
            self._latest[name] = version
        else:
            current_latest = self._latest[name]
            if compare_versions(version, current_latest) > 0:
                self._latest[name] = version

    def get_latest(self, name: str) -> Optional[SkillDefinition]:
        """Get the latest version of a skill by name."""
        if name not in self._latest:
            return None
        return self._versions[name].get(self._latest[name])

    def get_version(self, name: str, version: str) -> Optional[SkillDefinition]:
        """Get a specific version of a skill."""
        return self._versions.get(name, {}).get(version)

    def get_compatible_version(
        self,
        name: str,
        required_version: str,
    ) -> Optional[SkillDefinition]:
        """Get a version compatible with the required version constraint."""
        versions = self._versions.get(name, {})
        for ver, skill in sorted(versions.items(), reverse=True):
            if is_version_compatible(required_version, ver):
                return skill
        return None

    def list_versions(self, name: str) -> List[str]:
        """List all versions of a skill by name."""
        versions = list(self._versions.get(name, {}).keys())
        return sorted(versions, reverse=True)

    def list_all_skills(self) -> Dict[str, List[str]]:
        """List all skills and their versions."""
        return {name: self.list_versions(name) for name in self._versions}

    def get_version_count(self) -> int:
        """Get total number of registered versions."""
        return sum(len(versions) for versions in self._versions.values())

    def remove_version(self, name: str, version: str) -> bool:
        """Remove a specific version of a skill."""
        if name in self._versions and version in self._versions[name]:
            del self._versions[name][version]
            if not self._versions[name]:
                del self._versions[name]
                self._latest.pop(name, None)
            elif self._latest.get(name) == version:
                self._latest[name] = max(self._versions[name].keys())
            return True
        return False


# --- Skill Registry ---

class SkillRegistry:
    """Central registry for managing skill registration and discovery."""

    def __init__(self):
        """Initialize the skill registry."""
        self._skills: Dict[str, SkillDefinition] = {}
        self._name_index: Dict[str, str] = {}
        self._tag_index: Dict[str, Set[str]] = defaultdict(set)
        self._trigger_index: Dict[str, Set[str]] = defaultdict(set)
        self._alias_index: Dict[str, str] = {}
        self._statistics = SkillStatistics()
        self._dependency_resolver = DependencyResolver()
        self._version_manager = SkillVersionManager()
        self._listeners: List[Callable[[str, SkillDefinition], None]] = []
        self._lock = asyncio.Lock()

    async def register(self, skill: SkillDefinition) -> bool:
        """Register a skill in the registry."""
        async with self._lock:
            skill_id = skill.skill_id
            name = skill.metadata.name

            if skill_id in self._skills:
                existing = self._skills[skill_id]
                if compare_versions(skill.version, existing.version) <= 0:
                    logger.warning(
                        f"Skill '{name}' version {skill.version} is not newer than "
                        f"existing version {existing.version}"
                    )
                    return False

                logger.info(f"Updating skill '{name}' from v{existing.version} to v{skill.version}")
                self._remove_from_indices(skill_id, existing)

            self._skills[skill_id] = skill
            self._add_to_indices(skill_id, skill)
            self._version_manager.register_version(skill)

            self._notify_listeners("registered", skill)
            logger.info(f"Registered skill '{name}' (id={skill_id}, v{skill.version})")
            return True

    async def unregister(self, skill_id: str) -> bool:
        """Unregister a skill from the registry."""
        async with self._lock:
            if skill_id not in self._skills:
                return False

            skill = self._skills[skill_id]
            self._remove_from_indices(skill_id, skill)
            del self._skills[skill_id]

            self._notify_listeners("unregistered", skill)
            logger.info(f"Unregistered skill '{skill.metadata.name}' (id={skill_id})")
            return True

    def _add_to_indices(self, skill_id: str, skill: SkillDefinition) -> None:
        """Add skill to all indices."""
        self._name_index[skill.metadata.name.lower()] = skill_id

        for tag in skill.tags:
            self._tag_index[tag.lower()].add(skill_id)

        for trigger in skill.triggers:
            self._trigger_index[trigger.pattern.lower()].add(skill_id)

        for alias in skill.aliases:
            self._alias_index[alias.lower()] = skill_id

    def _remove_from_indices(self, skill_id: str, skill: SkillDefinition) -> None:
        """Remove skill from all indices."""
        name_key = skill.metadata.name.lower()
        if self._name_index.get(name_key) == skill_id:
            del self._name_index[name_key]

        for tag in skill.tags:
            self._tag_index[tag.lower()].discard(skill_id)

        for trigger in skill.triggers:
            self._trigger_index[trigger.pattern.lower()].discard(skill_id)

        for alias in skill.aliases:
            if self._alias_index.get(alias.lower()) == skill_id:
                del self._alias_index[alias.lower()]

    async def get(self, skill_id: str) -> Optional[SkillDefinition]:
        """Get a skill by ID."""
        return self._skills.get(skill_id)

    async def get_by_name(self, name: str) -> Optional[SkillDefinition]:
        """Get a skill by name."""
        skill_id = self._name_index.get(name.lower())
        if skill_id:
            return self._skills.get(skill_id)

        latest = self._version_manager.get_latest(name)
        if latest:
            return self._skills.get(latest.skill_id)
        return None

    async def get_by_alias(self, alias: str) -> Optional[SkillDefinition]:
        """Get a skill by alias."""
        skill_id = self._alias_index.get(alias.lower())
        if skill_id:
            return self._skills.get(skill_id)
        return None

    async def find_by_trigger(self, text: str) -> List[SkillDefinition]:
        """Find all skills whose triggers match the given text."""
        matching_skills = []
        text_lower = text.lower()

        for skill_id, skill in self._skills.items():
            if skill.status != SkillStatus.ACTIVE:
                continue
            if skill.match_triggers(text):
                matching_skills.append(skill)

        return matching_skills

    async def find_by_tag(self, tag: str) -> List[SkillDefinition]:
        """Find all skills with a specific tag."""
        skill_ids = self._tag_index.get(tag.lower(), set())
        return [self._skills[sid] for sid in skill_ids if sid in self._skills]

    async def search(self, query: str) -> List[SkillDefinition]:
        """Search skills by name, description, or tags."""
        query_lower = query.lower()
        results = []

        for skill in self._skills.values():
            score = 0.0

            if query_lower in skill.metadata.name.lower():
                score += 1.0
            if query_lower in skill.metadata.description.lower():
                score += 0.5
            for tag in skill.tags:
                if query_lower in tag.lower():
                    score += 0.3

            if score > 0:
                results.append((score, skill))

        results.sort(key=lambda x: x[0], reverse=True)
        return [skill for _, skill in results]

    async def list_all(
        self,
        status: Optional[SkillStatus] = None,
        tag: Optional[str] = None,
    ) -> List[SkillDefinition]:
        """List all registered skills, optionally filtered."""
        skills = list(self._skills.values())

        if status:
            skills = [s for s in skills if s.status == status]

        if tag:
            tag_ids = self._tag_index.get(tag.lower(), set())
            skills = [s for s in skills if s.skill_id in tag_ids]

        return sorted(skills, key=lambda s: s.metadata.name)

    async def list_active(self) -> List[SkillDefinition]:
        """List all active skills."""
        return await self.list_all(status=SkillStatus.ACTIVE)

    async def update_status(self, skill_id: str, status: SkillStatus) -> bool:
        """Update the status of a skill."""
        async with self._lock:
            skill = self._skills.get(skill_id)
            if not skill:
                return False

            old_status = skill.status
            skill.metadata.status = status
            skill.metadata.updated_at = datetime.utcnow()

            logger.info(
                f"Updated skill '{skill.metadata.name}' status from "
                f"{old_status.value} to {status.value}"
            )
            return True

    async def get_dependencies(self, skill_id: str) -> List[SkillDefinition]:
        """Get all dependencies of a skill in resolution order."""
        self._dependency_resolver.build_graph(self._skills)
        try:
            order = self._dependency_resolver.resolve_order(skill_id)
            return [
                self._skills[sid]
                for sid in order
                if sid != skill_id and sid in self._skills
            ]
        except ValueError as e:
            logger.error(f"Dependency resolution failed: {e}")
            return []

    async def validate_dependencies(self) -> Tuple[bool, List[str]]:
        """Validate that all skill dependencies are satisfied."""
        available = set(self._skills.keys())
        self._dependency_resolver.build_graph(self._skills)
        return self._dependency_resolver.validate_dependencies(available)

    def get_statistics(self, skill_id: Optional[str] = None) -> Dict[str, Any]:
        """Get statistics for a skill or all skills."""
        if skill_id:
            return self._statistics.get_stats(skill_id)
        return self._statistics.get_all_stats()

    def record_execution(
        self,
        skill_id: str,
        success: bool,
        execution_time: float,
        error_message: Optional[str] = None,
    ) -> None:
        """Record a skill execution for statistics."""
        self._statistics.record_execution(skill_id, success, execution_time, error_message)

    def on_change(self, callback: Callable[[str, SkillDefinition], None]) -> None:
        """Register a callback for skill changes."""
        self._listeners.append(callback)

    def _notify_listeners(self, event: str, skill: SkillDefinition) -> None:
        """Notify all listeners of a skill change."""
        for listener in self._listeners:
            try:
                listener(event, skill)
            except Exception as e:
                logger.error(f"Error in listener: {e}")

    def get_skill_count(self) -> int:
        """Get total number of registered skills."""
        return len(self._skills)

    def get_version_info(self) -> Dict[str, List[str]]:
        """Get version information for all skills."""
        return self._version_manager.list_all_skills()

    def clear(self) -> None:
        """Clear the registry."""
        self._skills.clear()
        self._name_index.clear()
        self._tag_index.clear()
        self._trigger_index.clear()
        self._alias_index.clear()
        self._listeners.clear()
        self._statistics.reset_stats()
        logger.info("Registry cleared")

    def export_registry(self) -> Dict[str, Any]:
        """Export the entire registry state."""
        return {
            "skills": {
                skill_id: skill.to_dict()
                for skill_id, skill in self._skills.items()
            },
            "statistics": self._statistics.get_all_stats(),
            "versions": self._version_manager.list_all_skills(),
            "skill_count": len(self._skills),
        }

    def import_skills(self, data: Dict[str, Any]) -> int:
        """Import skills from exported data. Returns count of imported skills."""
        imported = 0
        skills_data = data.get("skills", {})

        for skill_id, skill_dict in skills_data.items():
            try:
                skill = SkillDefinition.from_dict(skill_dict)
                if skill.skill_id and skill.metadata.name:
                    self._skills[skill.skill_id] = skill
                    self._add_to_indices(skill.skill_id, skill)
                    self._version_manager.register_version(skill)
                    imported += 1
            except Exception as e:
                logger.error(f"Failed to import skill {skill_id}: {e}")

        logger.info(f"Imported {imported} skills")
        return imported


# --- Singleton Registry ---

_global_registry: Optional[SkillRegistry] = None


def get_global_registry() -> SkillRegistry:
    """Get the global skill registry instance."""
    global _global_registry
    if _global_registry is None:
        _global_registry = SkillRegistry()
    return _global_registry


def set_global_registry(registry: SkillRegistry) -> None:
    """Set the global skill registry instance."""
    global _global_registry
    _global_registry = registry


# --- Registry Factory ---

class RegistryFactory:
    """Factory for creating skill registries with different configurations."""

    @staticmethod
    def create_basic() -> SkillRegistry:
        """Create a basic registry with default settings."""
        return SkillRegistry()

    @staticmethod
    def create_with_statistics() -> SkillRegistry:
        """Create a registry with enhanced statistics tracking."""
        registry = SkillRegistry()
        registry.on_change(lambda event, skill: logger.info(f"Registry event: {event} for {skill.metadata.name}"))
        return registry

    @staticmethod
    def create_from_dict(data: Dict[str, Any]) -> SkillRegistry:
        """Create a registry from exported data."""
        registry = SkillRegistry()
        registry.import_skills(data)
        return registry


# --- Registry Observer ---

class RegistryObserver:
    """Observer pattern implementation for registry events."""

    def __init__(self, registry: SkillRegistry):
        """Initialize the observer."""
        self._registry = registry
        self._event_handlers: Dict[str, List[Callable]] = {
            "registered": [],
            "unregistered": [],
            "updated": [],
            "status_changed": [],
        }
        registry.on_change(self._on_change)

    def _on_change(self, event: str, skill: SkillDefinition) -> None:
        """Handle registry change events."""
        handlers = self._event_handlers.get(event, [])
        for handler in handlers:
            try:
                handler(skill)
            except Exception as e:
                logger.error(f"Error in observer handler: {e}")

    def on_registered(self, handler: Callable[[SkillDefinition], None]) -> None:
        """Register a handler for skill registration events."""
        self._event_handlers["registered"].append(handler)

    def on_unregistered(self, handler: Callable[[SkillDefinition], None]) -> None:
        """Register a handler for skill unregistration events."""
        self._event_handlers["unregistered"].append(handler)

    def on_updated(self, handler: Callable[[SkillDefinition], None]) -> None:
        """Register a handler for skill update events."""
        self._event_handlers["updated"].append(handler)

    def on_status_changed(self, handler: Callable[[SkillDefinition], None]) -> None:
        """Register a handler for skill status change events."""
        self._event_handlers["status_changed"].append(handler)


# --- Registry Utilities ---

def merge_registries(*registries: SkillRegistry) -> SkillRegistry:
    """Merge multiple registries into one."""
    merged = SkillRegistry()

    for registry in registries:
        skills = asyncio.get_event_loop().run_until_complete(registry.list_all())
        for skill in skills:
            asyncio.get_event_loop().run_until_complete(merged.register(skill))

    return merged


async def async_merge_registries(*registries: SkillRegistry) -> SkillRegistry:
    """Async version of merge_registries."""
    merged = SkillRegistry()

    for registry in registries:
        skills = await registry.list_all()
        for skill in skills:
            await merged.register(skill)

    return merged


def compare_registries(
    registry1: SkillRegistry,
    registry2: SkillRegistry,
) -> Dict[str, Any]:
    """Compare two registries and return differences."""
    skills1 = asyncio.get_event_loop().run_until_complete(registry1.list_all())
    skills2 = asyncio.get_event_loop().run_until_complete(registry2.list_all())

    ids1 = {s.skill_id for s in skills1}
    ids2 = {s.skill_id for s in skills2}

    only_in_1 = ids1 - ids2
    only_in_2 = ids2 - ids1
    common = ids1 & ids2

    return {
        "only_in_first": list(only_in_1),
        "only_in_second": list(only_in_2),
        "common": list(common),
        "total_first": len(skills1),
        "total_second": len(skills2),
    }


def get_registry_summary(registry: SkillRegistry) -> Dict[str, Any]:
    """Get a summary of registry contents."""
    skills = asyncio.get_event_loop().run_until_complete(registry.list_all())

    tag_counts: Dict[str, int] = {}
    status_counts: Dict[str, int] = {}
    author_counts: Dict[str, int] = {}

    for skill in skills:
        for tag in skill.tags:
            tag_counts[tag] = tag_counts.get(tag, 0) + 1

        status = skill.status.value
        status_counts[status] = status_counts.get(status, 0) + 1

        author = skill.metadata.author or "Unknown"
        author_counts[author] = author_counts.get(author, 0) + 1

    return {
        "total_skills": len(skills),
        "by_status": status_counts,
        "by_tag": dict(sorted(tag_counts.items(), key=lambda x: x[1], reverse=True)[:10]),
        "by_author": dict(sorted(author_counts.items(), key=lambda x: x[1], reverse=True)[:10]),
        "statistics": registry.get_statistics(),
    }


# --- Module Exports ---

__all__ = [
    "SkillStatistics",
    "DependencyResolver",
    "SkillVersionManager",
    "SkillRegistry",
    "RegistryFactory",
    "RegistryObserver",
    "get_global_registry",
    "set_global_registry",
    "merge_registries",
    "async_merge_registries",
    "compare_registries",
    "get_registry_summary",
]
