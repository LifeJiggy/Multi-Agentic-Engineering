"""DAG-based task dependency resolution for the Multi-Agent Engineering System.

Provides :class:`DependencyResolver` which builds a directed acyclic graph
from task dependencies, computes topological ordering, detects cycles,
identifies the critical path, and enumerates parallel execution groups.
"""

from __future__ import annotations

import collections
import logging
import threading
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import (
    Any,
    Callable,
    Deque,
    Dict,
    FrozenSet,
    Iterator,
    List,
    Optional,
    Set,
    Tuple,
)

from .base import (
    CriticalPath,
    DependencyEdge,
    DependencyGraph,
    ExecutionOrder,
    GraphSnapshot,
    MAX_DEPENDENCY_DEPTH,
    ParallelGroup,
    Task,
    TaskStatus,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class DependencyError(Exception):
    """Base exception for dependency operations."""


class CycleDetectedError(DependencyError):
    """Raised when the dependency graph contains a cycle."""

    def __init__(self, cycle: List[str]) -> None:
        self.cycle = cycle
        path = " -> ".join(cycle)
        super().__init__(f"Dependency cycle detected: {path}")


class DepthLimitExceededError(DependencyError):
    """Raised when dependency chain depth exceeds the configured limit."""


class MissingDependencyError(DependencyError):
    """Raised when a referenced dependency does not exist in the graph."""


# ---------------------------------------------------------------------------
# Graph node
# ---------------------------------------------------------------------------


@dataclass
class GraphNode:
    """Lightweight node inside the dependency resolver."""

    task_id: str
    name: str = ""
    dependencies: Set[str] = field(default_factory=set)
    dependents: Set[str] = field(default_factory=set)
    weight: float = 1.0  # estimated duration for critical-path analysis
    status: TaskStatus = TaskStatus.PENDING

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "name": self.name,
            "dependencies": sorted(self.dependencies),
            "dependents": sorted(self.dependents),
            "weight": self.weight,
            "status": self.status.value,
        }


# ---------------------------------------------------------------------------
# DependencyResolver
# ---------------------------------------------------------------------------


class DependencyResolver:
    """Manages a directed acyclic graph of task dependencies.

    The resolver is the single source of truth for dependency relationships.
    Other subsystems (scheduler, tracker) query it to determine execution
    readiness, parallelism, and critical path.
    """

    def __init__(self, max_depth: int = MAX_DEPENDENCY_DEPTH) -> None:
        self._nodes: Dict[str, GraphNode] = {}
        self._max_depth = max_depth
        self._lock = threading.RLock()
        self._topo_cache: Optional[List[str]] = None
        self._topo_cache_version = 0
        self._version = 0

    # -- Graph construction ------------------------------------------------

    def add_node(
        self,
        task_id: str,
        name: str = "",
        weight: float = 1.0,
        dependencies: Optional[Set[str]] = None,
    ) -> GraphNode:
        """Add a node (task) to the dependency graph."""
        with self._lock:
            existing = self._nodes.get(task_id)
            if existing:
                if name:
                    existing.name = name
                if weight != 1.0:
                    existing.weight = weight
                if dependencies:
                    existing.dependencies.update(dependencies)
                self._invalidate_cache()
                return existing
            node = GraphNode(
                task_id=task_id, name=name, weight=weight,
                dependencies=dependencies or set(),
            )
            self._nodes[task_id] = node
            for dep_id in (dependencies or set()):
                dep_node = self._ensure_node(dep_id)
                dep_node.dependents.add(task_id)
            self._invalidate_cache()
            return node

    def add_nodes_from_tasks(self, tasks: List[Task]) -> None:
        """Bulk-add tasks to the graph."""
        for task in tasks:
            self.add_node(
                task.task_id,
                name=task.name,
                weight=task.timeout_seconds,
                dependencies=task.dependencies,
            )

    def remove_node(self, task_id: str) -> bool:
        """Remove a node and all its edges."""
        with self._lock:
            node = self._nodes.pop(task_id, None)
            if node is None:
                return False
            for dep_id in node.dependencies:
                dep = self._nodes.get(dep_id)
                if dep:
                    dep.dependents.discard(task_id)
            for dependent_id in node.dependents:
                dep = self._nodes.get(dependent_id)
                if dep:
                    dep.dependencies.discard(task_id)
            self._invalidate_cache()
            return True

    def add_edge(self, task_id: str, dependency_id: str) -> None:
        """Declare that *task_id* depends on *dependency_id*."""
        with self._lock:
            node = self._ensure_node(task_id)
            dep_node = self._ensure_node(dependency_id)
            node.dependencies.add(dependency_id)
            dep_node.dependents.add(task_id)
            self._invalidate_cache()

    def remove_edge(self, task_id: str, dependency_id: str) -> None:
        with self._lock:
            node = self._nodes.get(task_id)
            dep_node = self._nodes.get(dependency_id)
            if node:
                node.dependencies.discard(dependency_id)
            if dep_node:
                dep_node.dependents.discard(task_id)
            self._invalidate_cache()

    def set_node_status(self, task_id: str, status: TaskStatus) -> None:
        with self._lock:
            node = self._nodes.get(task_id)
            if node:
                node.status = status

    def update_node_weight(self, task_id: str, weight: float) -> None:
        with self._lock:
            node = self._nodes.get(task_id)
            if node:
                node.weight = weight
                self._invalidate_cache()

    def _ensure_node(self, task_id: str) -> GraphNode:
        if task_id not in self._nodes:
            self._nodes[task_id] = GraphNode(task_id=task_id)
        return self._nodes[task_id]

    def _invalidate_cache(self) -> None:
        self._topo_cache = None
        self._version += 1

    # -- Cycle detection ---------------------------------------------------

    def detect_cycle(self) -> Optional[List[str]]:
        """Return the first cycle found (as a list of node ids), or None."""
        with self._lock:
            return self._dfs_cycle_detect()

    def has_cycle(self) -> bool:
        return self.detect_cycle() is not None

    def _dfs_cycle_detect(self) -> Optional[List[str]]:
        WHITE, GRAY, BLACK = 0, 1, 2
        color: Dict[str, int] = {nid: WHITE for nid in self._nodes}
        parent: Dict[str, Optional[str]] = {nid: None for nid in self._nodes}

        for start in self._nodes:
            if color[start] != WHITE:
                continue
            stack: Deque[Tuple[str, bool]] = deque()
            stack.append((start, False))
            while stack:
                node_id, processing = stack.pop()
                if processing:
                    color[node_id] = BLACK
                    continue
                if color[node_id] == GRAY:
                    continue
                color[node_id] = GRAY
                stack.append((node_id, True))
                for dep_id in self._nodes[node_id].dependencies:
                    if dep_id not in self._nodes:
                        continue
                    if color[dep_id] == GRAY:
                        cycle = [dep_id, node_id]
                        cur = node_id
                        while cur != dep_id:
                            cur = parent.get(cur) or dep_id
                            cycle.append(cur)
                        cycle.reverse()
                        return cycle
                    if color[dep_id] == WHITE:
                        parent[dep_id] = node_id
                        stack.append((dep_id, False))
        return None

    # -- Topological sort --------------------------------------------------

    def topological_sort(self) -> ExecutionOrder:
        """Kahn's algorithm: return tasks in dependency-safe execution order.

        Raises :class:`CycleDetectedError` if a cycle exists.
        """
        with self._lock:
            cycle = self._dfs_cycle_detect()
            if cycle:
                raise CycleDetectedError(cycle)
            in_degree: Dict[str, int] = {
                nid: len(node.dependencies) for nid, node in self._nodes.items()
            }
            queue: Deque[str] = deque(
                nid for nid, deg in in_degree.items() if deg == 0
            )
            order: List[str] = []
            while queue:
                nid = queue.popleft()
                order.append(nid)
                for dep_id in self._nodes[nid].dependents:
                    in_degree[dep_id] -= 1
                    if in_degree[dep_id] == 0:
                        queue.append(dep_id)
            self._topo_cache = order
            self._topo_cache_version = self._version
            return list(order)

    def _cached_topo(self) -> List[str]:
        if self._topo_cache is not None and self._topo_cache_version == self._version:
            return self._topo_cache
        return self.topological_sort()

    # -- Parallel execution groups -----------------------------------------

    def parallel_groups(self) -> ParallelGroup:
        """Partition tasks into layers where each layer can run in parallel."""
        order = self._cached_topo()
        depth: Dict[str, int] = {}
        for nid in order:
            node = self._nodes.get(nid)
            if not node:
                continue
            if not node.dependencies:
                depth[nid] = 0
            else:
                max_dep_depth = 0
                for dep_id in node.dependencies:
                    max_dep_depth = max(max_dep_depth, depth.get(dep_id, 0))
                depth[nid] = max_dep_depth + 1
        layers: Dict[int, Set[str]] = defaultdict(set)
        for nid, d in depth.items():
            layers[d].add(nid)
        return [layers[i] for i in sorted(layers.keys())]

    def max_parallelism(self) -> int:
        """Maximum number of tasks that can run simultaneously."""
        groups = self.parallel_groups()
        return max((len(g) for g in groups), default=0)

    # -- Critical path analysis --------------------------------------------

    def critical_path(self) -> CriticalPath:
        """Longest weighted path through the dependency graph.

        Uses a forward pass to compute earliest-finish times and backtracks
        to extract the critical path.
        """
        order = self._cached_topo()
        earliest: Dict[str, float] = {}
        predecessor: Dict[str, Optional[str]] = {}

        for nid in order:
            node = self._nodes.get(nid)
            if not node:
                continue
            max_finish = 0.0
            pred: Optional[str] = None
            for dep_id in node.dependencies:
                dep_finish = earliest.get(dep_id, 0.0)
                dep_weight = self._nodes[dep_id].weight if dep_id in self._nodes else 0.0
                finish = dep_finish + dep_weight
                if finish > max_finish:
                    max_finish = finish
                    pred = dep_id
            earliest[nid] = max_finish + node.weight
            predecessor[nid] = pred

        if not earliest:
            return []

        end_node = max(earliest, key=lambda n: earliest[n])
        path: List[str] = [end_node]
        cur = end_node
        while predecessor.get(cur):
            cur = predecessor[cur]
            path.append(cur)
        path.reverse()
        return path

    def critical_path_duration(self) -> float:
        """Total weight of the critical path."""
        path = self.critical_path()
        return sum(
            self._nodes[nid].weight
            for nid in path
            if nid in self._nodes
        )

    # -- Ready / blocked queries -------------------------------------------

    def ready_tasks(self, completed_ids: Optional[Set[str]] = None) -> List[str]:
        """Return task ids whose dependencies are all satisfied."""
        done = completed_ids or set()
        ready: List[str] = []
        for nid, node in self._nodes.items():
            if node.status not in (TaskStatus.PENDING, TaskStatus.QUEUED):
                continue
            if node.dependencies.issubset(done):
                ready.append(nid)
        return ready

    def blocked_tasks(self, completed_ids: Optional[Set[str]] = None) -> List[str]:
        done = completed_ids or set()
        blocked: List[str] = []
        for nid, node in self._nodes.items():
            if node.status not in (TaskStatus.PENDING, TaskStatus.QUEUED):
                continue
            if not node.dependencies.issubset(done):
                blocked.append(nid)
        return blocked

    def downstream_tasks(self, task_id: str) -> Set[str]:
        """All tasks that transitively depend on the given task."""
        visited: Set[str] = set()
        queue: Deque[str] = deque()
        node = self._nodes.get(task_id)
        if node:
            queue.extend(node.dependents)
        while queue:
            nid = queue.popleft()
            if nid in visited:
                continue
            visited.add(nid)
            n = self._nodes.get(nid)
            if n:
                queue.extend(n.dependents)
        return visited

    def upstream_tasks(self, task_id: str) -> Set[str]:
        """All tasks that the given task transitively depends on."""
        visited: Set[str] = set()
        queue: Deque[str] = deque()
        node = self._nodes.get(task_id)
        if node:
            queue.extend(node.dependencies)
        while queue:
            nid = queue.popleft()
            if nid in visited:
                continue
            visited.add(nid)
            n = self._nodes.get(nid)
            if n:
                queue.extend(n.dependencies)
        return visited

    # -- Depth validation --------------------------------------------------

    def validate_depth(self) -> List[str]:
        """Return task ids whose dependency chain exceeds ``max_depth``."""
        order = self._cached_topo()
        depth: Dict[str, int] = {}
        violations: List[str] = []
        for nid in order:
            node = self._nodes.get(nid)
            if not node:
                continue
            if not node.dependencies:
                depth[nid] = 0
            else:
                max_dep_depth = max(depth.get(d, 0) for d in node.dependencies)
                depth[nid] = max_dep_depth + 1
            if depth[nid] > self._max_depth:
                violations.append(nid)
        return violations

    # -- Snapshot ----------------------------------------------------------

    def snapshot(self) -> GraphSnapshot:
        """Build a full graph snapshot."""
        nodes: Dict[str, TaskStatus] = {}
        edges: List[DependencyEdge] = []
        for nid, node in self._nodes.items():
            nodes[nid] = node.status
            for dep in node.dependencies:
                edges.append((nid, dep))
        order: ExecutionOrder = []
        has_cycle = False
        cycle_nodes: Set[str] = set()
        try:
            order = self.topological_sort()
        except CycleDetectedError as exc:
            has_cycle = True
            cycle_nodes = set(exc.cycle)
        return GraphSnapshot(
            nodes=nodes,
            edges=edges,
            topological_order=order,
            parallel_groups=self.parallel_groups(),
            critical_path=self.critical_path(),
            has_cycle=has_cycle,
            cycle_nodes=cycle_nodes,
        )

    # -- Queries -----------------------------------------------------------

    def node_count(self) -> int:
        return len(self._nodes)

    def edge_count(self) -> int:
        return sum(len(n.dependencies) for n in self._nodes.values())

    def get_node(self, task_id: str) -> Optional[GraphNode]:
        return self._nodes.get(task_id)

    def all_node_ids(self) -> FrozenSet[str]:
        return frozenset(self._nodes.keys())

    def __len__(self) -> int:
        return len(self._nodes)

    def __contains__(self, task_id: str) -> bool:
        return task_id in self._nodes

    # -- Visualisation (ASCII) ---------------------------------------------

    def visualize(self, width: int = 80) -> str:
        """Return an ASCII representation of the dependency graph."""
        lines: List[str] = []
        sep = "-" * width
        lines.append(f"Dependency Graph ({len(self._nodes)} nodes, {self.edge_count()} edges)")
        lines.append(sep)

        cycle = self.detect_cycle()
        if cycle:
            lines.append(f"  ** CYCLE DETECTED: {' -> '.join(cycle)} **")
            lines.append(sep)

        groups = self.parallel_groups()
        for i, group in enumerate(groups):
            lines.append(f"  Layer {i}:")
            for nid in sorted(group):
                node = self._nodes[nid]
                deps = ", ".join(sorted(node.dependencies)) or "(none)"
                lines.append(f"    {node.name or nid:<30} deps=[{deps}]")
            lines.append("")

        cp = self.critical_path()
        if cp:
            lines.append(f"  Critical path ({len(cp)} nodes, "
                         f"duration={self.critical_path_duration():.1f}):")
            path_names = [self._nodes[nid].name or nid for nid in cp]
            lines.append(f"    {' -> '.join(path_names)}")
        lines.append(sep)
        return "\n".join(lines)

    # -- Export ------------------------------------------------------------

    def to_dict(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "nodes": {nid: node.to_dict() for nid, node in self._nodes.items()},
                "node_count": len(self._nodes),
                "edge_count": self.edge_count(),
                "has_cycle": self.has_cycle(),
                "critical_path": self.critical_path(),
                "parallel_groups": [sorted(g) for g in self.parallel_groups()],
                "max_parallelism": self.max_parallelism(),
            }

    def export_edges(self) -> List[Tuple[str, str]]:
        """Return all edges as (task_id, dependency_id) pairs."""
        edges: List[Tuple[str, str]] = []
        for nid, node in self._nodes.items():
            for dep in node.dependencies:
                edges.append((nid, dep))
        return edges


__all__ = [
    "DependencyResolver",
    "GraphNode",
    "DependencyError",
    "CycleDetectedError",
    "DepthLimitExceededError",
    "MissingDependencyError",
]
