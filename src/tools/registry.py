"""
Tool registry for discovering, versioning, and managing tool instances.

The :class:`ToolRegistry` is the system's single source of truth for which
tools are available.  It supports:

* registration / deregistration
* version management (multiple versions of the same tool coexist)
* capability-based discovery ("find me a tool that can ``read_file``")
* tag-based filtering
* health-check sweeps
* serialisable snapshots for persistence
"""

from __future__ import annotations

import asyncio
import copy
import enum
import logging
import time
from dataclasses import dataclass, field
from typing import (
    Any,
    Dict,
    FrozenSet,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
    Type,
)

from .base import (
    BaseTool,
    ToolCapability,
    ToolClass,
    ToolConfig,
    ToolError,
    ToolErrorCode,
    ToolNotFoundError,
    ToolResult,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Version helpers
# ---------------------------------------------------------------------------


def _parse_version(v: str) -> Tuple[int, ...]:
    """Parse a semver-ish string into a comparable tuple."""
    parts = v.split(".")
    out: List[int] = []
    for p in parts:
        try:
            out.append(int(p))
        except ValueError:
            out.append(0)
    return tuple(out)


# ---------------------------------------------------------------------------
# Tool entry (internal bookkeeping)
# ---------------------------------------------------------------------------


@dataclass
class _ToolEntry:
    """Internal wrapper that pairs a tool instance with metadata."""

    tool: BaseTool
    config: ToolConfig
    registered_at: float = field(default_factory=time.time)
    last_health_check: float = 0.0
    health_status: str = "unknown"
    tags: FrozenSet[str] = field(default_factory=frozenset)
    capabilities: List[ToolCapability] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.config.name

    @property
    def version(self) -> str:
        return self.config.version


# ---------------------------------------------------------------------------
# Discovery query
# ---------------------------------------------------------------------------


@dataclass
class DiscoveryQuery:
    """Structured query for capability-based tool discovery.

    All fields are optional; absent fields are treated as wildcards.
    """

    name: Optional[str] = None
    capability: Optional[str] = None
    tags: Optional[Set[str]] = None
    version_min: Optional[str] = None
    version_max: Optional[str] = None
    enabled_only: bool = True


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


class ToolRegistry:
    """Manages tool registration, versioning, and discovery.

    The registry is **not** thread-safe by itself; callers should wrap
    concurrent mutations in a ``Lock`` if needed.  All async methods are
    safe to ``await`` from the event loop.
    """

    def __init__(self) -> None:
        # name -> {version -> entry}
        self._tools: Dict[str, Dict[str, _ToolEntry]] = {}
        # capability_name -> set of (tool_name, version)
        self._cap_index: Dict[str, Set[Tuple[str, str]]] = {}
        # tag -> set of (tool_name, version)
        self._tag_index: Dict[str, Set[Tuple[str, str]]] = {}
        self._logger = logging.getLogger("tools.registry")

    # ---- registration ----

    def register(
        self,
        tool: BaseTool,
        *,
        tags: Optional[Set[str]] = None,
    ) -> None:
        """Register a tool, indexing its capabilities and tags.

        If a tool with the same name and version already exists it is
        replaced and a warning is logged.
        """
        config = tool.get_config()
        name = config.name
        version = config.version
        merged_tags = frozenset(config.tags | (tags or set()))
        capabilities = tool.get_capabilities()

        entry = _ToolEntry(
            tool=tool,
            config=config,
            tags=merged_tags,
            capabilities=capabilities,
        )

        # ---- index by name / version ----
        self._tools.setdefault(name, {})[version] = entry

        # ---- capability index ----
        for cap in capabilities:
            self._cap_index.setdefault(cap.name, set()).add((name, version))

        # ---- tag index ----
        for tag in merged_tags:
            self._tag_index.setdefault(tag, set()).add((name, version))

        self._logger.info(
            "Registered tool '%s' v%s (caps=%d, tags=%s)",
            name,
            version,
            len(capabilities),
            sorted(merged_tags) if merged_tags else "none",
        )

    def unregister(self, name: str, version: Optional[str] = None) -> int:
        """Remove tool(s).  Returns number of entries removed."""
        versions = self._tools.get(name)
        if versions is None:
            return 0

        if version is not None:
            entry = versions.pop(version, None)
            if entry is None:
                return 0
            self._remove_from_indexes(entry)
            return 1

        # remove all versions
        count = 0
        for entry in versions.values():
            self._remove_from_indexes(entry)
            count += 1
        del self._tools[name]
        return count

    def _remove_from_indexes(self, entry: _ToolEntry) -> None:
        key = (entry.name, entry.version)
        for cap in entry.capabilities:
            bucket = self._cap_index.get(cap.name)
            if bucket:
                bucket.discard(key)
        for tag in entry.tags:
            bucket = self._tag_index.get(tag)
            if bucket:
                bucket.discard(key)

    # ---- lookup ----

    def get(
        self,
        name: str,
        *,
        version: Optional[str] = None,
    ) -> Optional[BaseTool]:
        """Return a tool by name (latest version) or exact name+version."""
        versions = self._tools.get(name)
        if not versions:
            return None
        if version:
            entry = versions.get(version)
            return entry.tool if entry else None
        # latest version
        latest = max(versions.keys(), key=_parse_version)
        return versions[latest].tool

    def get_config(
        self, name: str, *, version: Optional[str] = None
    ) -> Optional[ToolConfig]:
        versions = self._tools.get(name)
        if not versions:
            return None
        if version:
            entry = versions.get(version)
            return entry.config if entry else None
        latest = max(versions.keys(), key=_parse_version)
        return versions[latest].config

    def has(self, name: str) -> bool:
        return name in self._tools

    def versions(self, name: str) -> List[str]:
        return sorted(self._tools.get(name, {}).keys(), key=_parse_version)

    def latest_version(self, name: str) -> Optional[str]:
        vs = self.versions(name)
        return vs[-1] if vs else None

    def list_all(self) -> List[Tuple[str, str]]:
        """Return ``[(name, version), ...]`` for every registered tool."""
        out: List[Tuple[str, str]] = []
        for name, versions in self._tools.items():
            for v in versions:
                out.append((name, v))
        return sorted(out)

    # ---- discovery ----

    def discover(self, query: DiscoveryQuery) -> List[BaseTool]:
        """Find tools matching *query*.

        Returns the **latest version** of each matching tool, in
        alphabetical order by name.
        """
        candidates: Set[Tuple[str, str]] = set()
        first = True

        def _intersect(pool: Set[Tuple[str, str]]) -> None:
            nonlocal candidates, first
            if first:
                candidates = set(pool)
                first = False
            else:
                candidates &= pool

        # ---- capability filter ----
        if query.capability:
            caps = self._cap_index.get(query.capability)
            if caps:
                _intersect(caps)
            else:
                return []

        # ---- tag filter ----
        if query.tags:
            for tag in query.tags:
                tag_set = self._tag_index.get(tag)
                if tag_set:
                    _intersect(tag_set)
                else:
                    return []

        # ---- name filter ----
        if query.name:
            name_set = set()
            for v_key in self._tools.get(query.name, {}):
                name_set.add((query.name, v_key))
            _intersect(name_set)

        # ---- scan all if no filters applied ----
        if first:
            for name, versions in self._tools.items():
                for v in versions:
                    candidates.add((name, v))

        # ---- version range filter ----
        if query.version_min:
            vmin = _parse_version(query.version_min)
            candidates = {
                (n, v)
                for (n, v) in candidates
                if _parse_version(v) >= vmin
            }
        if query.version_max:
            vmax = _parse_version(query.version_max)
            candidates = {
                (n, v)
                for (n, v) in candidates
                if _parse_version(v) <= vmax
            }

        # ---- enabled filter ----
        if query.enabled_only:
            candidates = {
                (n, v)
                for (n, v) in candidates
                if self._tools[n][v].config.enabled
            }

        # ---- pick latest version per name ----
        by_name: Dict[str, List[Tuple[str, str]]] = {}
        for n, v in candidates:
            by_name.setdefault(n, []).append((n, v))

        results: List[BaseTool] = []
        for name in sorted(by_name):
            latest = max(by_name[name], key=lambda t: _parse_version(t[1]))
            entry = self._tools[latest[0]][latest[1]]
            results.append(entry.tool)

        return results

    def discover_by_capability(self, capability: str) -> List[BaseTool]:
        """Shortcut: find tools offering *capability*."""
        return self.discover(DiscoveryQuery(capability=capability))

    def discover_by_tag(self, tag: str) -> List[BaseTool]:
        return self.discover(DiscoveryQuery(tags={tag}))

    # ---- health ----

    async def health_check(
        self, *, force: bool = False
    ) -> Dict[str, Dict[str, Any]]:
        """Run health checks on all registered tools.

        Results are cached for 60 seconds unless *force* is True.
        """
        now = time.time()
        results: Dict[str, Dict[str, Any]] = {}
        for name, versions in self._tools.items():
            for ver, entry in versions.items():
                key = f"{name}@{ver}"
                if (
                    not force
                    and entry.last_health_check
                    and (now - entry.last_health_check) < 60
                ):
                    results[key] = {"status": entry.health_status}
                    continue
                try:
                    health = await entry.tool.health_check()
                    entry.health_status = health.get("status", "unknown")
                    results[key] = health
                except Exception as exc:
                    entry.health_status = "error"
                    results[key] = {"status": "error", "error": str(exc)}
                entry.last_health_check = now
        return results

    # ---- snapshot / serialisation ----

    def snapshot(self) -> Dict[str, Any]:
        """Return a JSON-serialisable snapshot of the registry state."""
        tools: List[Dict[str, Any]] = []
        for name, versions in self._tools.items():
            for ver, entry in versions.items():
                tools.append(
                    {
                        "name": name,
                        "version": ver,
                        "enabled": entry.config.enabled,
                        "tags": sorted(entry.tags),
                        "capabilities": [
                            c.name for c in entry.capabilities
                        ],
                        "registered_at": entry.registered_at,
                        "health_status": entry.health_status,
                    }
                )
        return {
            "tool_count": len(tools),
            "tools": sorted(tools, key=lambda t: (t["name"], t["version"])),
        }

    def clear(self) -> None:
        """Remove all registrations and indexes."""
        self._tools.clear()
        self._cap_index.clear()
        self._tag_index.clear()
        self._logger.info("Registry cleared")

    def __len__(self) -> int:
        return sum(len(v) for v in self._tools.values())

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def __repr__(self) -> str:
        total = sum(len(v) for v in self._tools.values())
        return f"<ToolRegistry tools={len(self._tools)} versions={total}>"
