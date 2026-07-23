"""
Knowledge graph subsystem.

Provides a graph-based representation of knowledge items and their
relationships. Supports BFS/DFS traversal, shortest path algorithms,
neighborhood queries, visualization export (DOT/JSON), and graph statistics.
"""

from __future__ import annotations

import json
import logging
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Dict,
    Iterator,
    List,
    Optional,
    Set,
    Sequence,
    Tuple,
    TypeVar,
    Union,
)

from .base import (
    BaseKnowledgeStore,
    EdgeType,
    GraphEdge,
    GraphNode,
    GraphPath,
    GraphQuery,
    InMemoryKnowledgeStore,
    KnowledgeItem,
    KnowledgeType,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")


# ---------------------------------------------------------------------------
# Traversal Strategies
# ---------------------------------------------------------------------------

class TraversalStrategy(Enum):
    BFS = auto()      # Breadth-first search
    DFS = auto()      # Depth-first search
    DIJKSTRA = auto() # Shortest path by weight

    def __str__(self) -> str:
        return self.name.lower()


# ---------------------------------------------------------------------------
# Graph Statistics
# ---------------------------------------------------------------------------

@dataclass
class GraphStats:
    """Statistics about the knowledge graph."""

    node_count: int = 0
    edge_count: int = 0
    connected_components: int = 0
    avg_degree: float = 0.0
    max_degree: int = 0
    density: float = 0.0
    type_distribution: Dict[str, int] = field(default_factory=dict)
    edge_type_distribution: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "node_count": self.node_count,
            "edge_count": self.edge_count,
            "connected_components": self.connected_components,
            "avg_degree": round(self.avg_degree, 2),
            "max_degree": self.max_degree,
            "density": round(self.density, 6),
            "type_distribution": dict(self.type_distribution),
            "edge_type_distribution": dict(self.edge_type_distribution),
        }


# ---------------------------------------------------------------------------
# Knowledge Graph
# ---------------------------------------------------------------------------

class KnowledgeGraph:
    """
    In-memory knowledge graph with nodes, edges, and traversal algorithms.

    Supports multiple traversal strategies, neighborhood queries,
    path finding, visualization export, and incremental updates.
    """

    def __init__(self) -> None:
        self._nodes: Dict[str, GraphNode] = {}
        self._edges: Dict[str, List[GraphEdge]] = defaultdict(list)  # source -> edges
        self._reverse_edges: Dict[str, List[GraphEdge]] = defaultdict(list)  # target -> edges
        self._edge_index: Dict[Tuple[str, str, str], GraphEdge] = {}  # (src, tgt, type) -> edge
        self._stats = GraphStats()
        logger.info("KnowledgeGraph initialized")

    @property
    def stats(self) -> GraphStats:
        self._compute_stats()
        return self._stats

    # -- Node Operations ----------------------------------------------------

    def add_node(self, node: GraphNode) -> None:
        """Add a node to the graph."""
        self._nodes[node.item_id] = node
        self._stats.node_count = len(self._nodes)
        logger.debug("Added node: %s", node.item_id)

    def remove_node(self, node_id: str) -> bool:
        """Remove a node and all its edges."""
        if node_id not in self._nodes:
            return False

        del self._nodes[node_id]

        # Remove outgoing edges
        out_edges = self._edges.pop(node_id, [])
        for edge in out_edges:
            self._reverse_edges[edge.target_id] = [
                e for e in self._reverse_edges[edge.target_id]
                if e.source_id != node_id
            ]
            key = (edge.source_id, edge.target_id, str(edge.edge_type))
            self._edge_index.pop(key, None)

        # Remove incoming edges
        in_edges = self._reverse_edges.pop(node_id, [])
        for edge in in_edges:
            self._edges[edge.source_id] = [
                e for e in self._edges[edge.source_id]
                if e.target_id != node_id
            ]
            key = (edge.source_id, edge.target_id, str(edge.edge_type))
            self._edge_index.pop(key, None)

        self._stats.node_count = len(self._nodes)
        logger.debug("Removed node: %s", node_id)
        return True

    def get_node(self, node_id: str) -> Optional[GraphNode]:
        """Get a node by ID."""
        return self._nodes.get(node_id)

    def has_node(self, node_id: str) -> bool:
        return node_id in self._nodes

    def list_nodes(self) -> List[GraphNode]:
        """Return all nodes."""
        return list(self._nodes.values())

    def get_nodes_by_type(self, node_type: KnowledgeType) -> List[GraphNode]:
        """Get all nodes of a specific type."""
        return [n for n in self._nodes.values() if n.node_type == node_type]

    # -- Edge Operations ----------------------------------------------------

    def add_edge(self, edge: GraphEdge) -> bool:
        """
        Add a directed edge to the graph.

        Returns True if the edge was added, False if it already exists.
        """
        if edge.source_id not in self._nodes or edge.target_id not in self._nodes:
            logger.warning(
                "Cannot add edge: node not found (%s -> %s)",
                edge.source_id, edge.target_id,
            )
            return False

        key = (edge.source_id, edge.target_id, str(edge.edge_type))
        if key in self._edge_index:
            return False

        self._edges[edge.source_id].append(edge)
        self._reverse_edges[edge.target_id].append(edge)
        self._edge_index[key] = edge
        self._stats.edge_count = len(self._edge_index)
        return True

    def add_relationship(
        self,
        source_id: str,
        target_id: str,
        edge_type: EdgeType = EdgeType.RELATED_TO,
        weight: float = 1.0,
    ) -> bool:
        """Convenience method to add a relationship between two nodes."""
        edge = GraphEdge(
            source_id=source_id,
            target_id=target_id,
            edge_type=edge_type,
            weight=weight,
        )
        return self.add_edge(edge)

    def remove_edge(
        self,
        source_id: str,
        target_id: str,
        edge_type: Optional[EdgeType] = None,
    ) -> bool:
        """Remove an edge (or all edges of a type between two nodes)."""
        removed = False

        if edge_type is not None:
            key = (source_id, target_id, str(edge_type))
            edge = self._edge_index.pop(key, None)
            if edge:
                self._edges[source_id] = [
                    e for e in self._edges[source_id]
                    if not (e.target_id == target_id and e.edge_type == edge_type)
                ]
                self._reverse_edges[target_id] = [
                    e for e in self._reverse_edges[target_id]
                    if not (e.source_id == source_id and e.edge_type == edge_type)
                ]
                removed = True
        else:
            # Remove all edges between source and target
            edges_to_remove = [
                e for e in self._edges.get(source_id, [])
                if e.target_id == target_id
            ]
            for edge in edges_to_remove:
                key = (edge.source_id, edge.target_id, str(edge.edge_type))
                self._edge_index.pop(key, None)
                self._edges[source_id] = [
                    e for e in self._edges[source_id] if e is not edge
                ]
                self._reverse_edges[target_id] = [
                    e for e in self._reverse_edges[target_id] if e is not edge
                ]
                removed = True

        if removed:
            self._stats.edge_count = len(self._edge_index)
        return removed

    def get_edges_from(self, node_id: str) -> List[GraphEdge]:
        """Get all outgoing edges from a node."""
        return list(self._edges.get(node_id, []))

    def get_edges_to(self, node_id: str) -> List[GraphEdge]:
        """Get all incoming edges to a node."""
        return list(self._reverse_edges.get(node_id, []))

    def get_neighbors(
        self,
        node_id: str,
        *,
        direction: str = "both",  # out, in, both
        edge_types: Optional[List[EdgeType]] = None,
    ) -> List[GraphNode]:
        """Get neighboring nodes with optional filtering."""
        neighbor_ids: Set[str] = set()

        if direction in ("out", "both"):
            for edge in self._edges.get(node_id, []):
                if edge_types and edge.edge_type not in edge_types:
                    continue
                neighbor_ids.add(edge.target_id)

        if direction in ("in", "both"):
            for edge in self._reverse_edges.get(node_id, []):
                if edge_types and edge.edge_type not in edge_types:
                    continue
                neighbor_ids.add(edge.source_id)

        return [
            self._nodes[nid]
            for nid in neighbor_ids
            if nid in self._nodes
        ]

    # -- Traversal ----------------------------------------------------------

    def bfs(
        self,
        start_id: str,
        *,
        max_depth: int = 5,
        filter_fn: Optional[Callable[[GraphNode], bool]] = None,
    ) -> List[Tuple[GraphNode, int]]:
        """
        Breadth-first traversal from a starting node.

        Returns list of (node, depth) tuples in visit order.
        """
        if start_id not in self._nodes:
            return []

        visited: Set[str] = {start_id}
        queue: deque[Tuple[str, int]] = deque([(start_id, 0)])
        result: List[Tuple[GraphNode, int]] = []

        while queue:
            node_id, depth = queue.popleft()
            node = self._nodes[node_id]

            if filter_fn and not filter_fn(node):
                continue

            result.append((node, depth))

            if depth >= max_depth:
                continue

            for edge in self._edges.get(node_id, []):
                if edge.target_id not in visited:
                    visited.add(edge.target_id)
                    queue.append((edge.target_id, depth + 1))

        return result

    def dfs(
        self,
        start_id: str,
        *,
        max_depth: int = 5,
        filter_fn: Optional[Callable[[GraphNode], bool]] = None,
    ) -> List[Tuple[GraphNode, int]]:
        """
        Depth-first traversal from a starting node.

        Returns list of (node, depth) tuples in visit order.
        """
        if start_id not in self._nodes:
            return []

        visited: Set[str] = set()
        result: List[Tuple[GraphNode, int]] = []

        def _dfs(node_id: str, depth: int) -> None:
            if node_id in visited or depth > max_depth:
                return

            visited.add(node_id)
            node = self._nodes[node_id]

            if filter_fn and not filter_fn(node):
                return

            result.append((node, depth))

            for edge in self._edges.get(node_id, []):
                _dfs(edge.target_id, depth + 1)

        _dfs(start_id, 0)
        return result

    def shortest_path(
        self,
        start_id: str,
        end_id: str,
        *,
        strategy: TraversalStrategy = TraversalStrategy.DIJKSTRA,
    ) -> Optional[GraphPath]:
        """
        Find the shortest path between two nodes.

        For DIJKSTRA, uses edge weights. For BFS, uses hop count.
        """
        if start_id not in self._nodes or end_id not in self._nodes:
            return None

        if strategy == TraversalStrategy.BFS:
            return self._bfs_shortest_path(start_id, end_id)
        elif strategy == TraversalStrategy.DIJKSTRA:
            return self._dijkstra(start_id, end_id)
        else:
            return self._bfs_shortest_path(start_id, end_id)

    def _bfs_shortest_path(self, start_id: str, end_id: str) -> Optional[GraphPath]:
        """BFS-based shortest path (unweighted)."""
        if start_id == end_id:
            return GraphPath(nodes=[start_id], total_weight=0.0)

        visited: Set[str] = {start_id}
        queue: deque[Tuple[str, List[str]]] = deque([(start_id, [start_id])])

        while queue:
            current, path = queue.popleft()

            for edge in self._edges.get(current, []):
                if edge.target_id == end_id:
                    full_path = path + [end_id]
                    return GraphPath(
                        nodes=full_path,
                        edges=self._path_edges(full_path),
                        total_weight=len(full_path) - 1,
                    )

                if edge.target_id not in visited:
                    visited.add(edge.target_id)
                    queue.append((edge.target_id, path + [edge.target_id]))

        return None

    def _dijkstra(self, start_id: str, end_id: str) -> Optional[GraphPath]:
        """Dijkstra's algorithm for weighted shortest path."""
        import heapq

        distances: Dict[str, float] = {start_id: 0.0}
        predecessors: Dict[str, Optional[str]] = {start_id: None}
        visited: Set[str] = set()
        heap: List[Tuple[float, str]] = [(0.0, start_id)]

        while heap:
            dist, current = heapq.heappop(heap)

            if current in visited:
                continue
            visited.add(current)

            if current == end_id:
                path = self._reconstruct_path(predecessors, end_id)
                return GraphPath(
                    nodes=path,
                    edges=self._path_edges(path),
                    total_weight=dist,
                )

            for edge in self._edges.get(current, []):
                neighbor = edge.target_id
                new_dist = dist + edge.weight

                if neighbor not in distances or new_dist < distances[neighbor]:
                    distances[neighbor] = new_dist
                    predecessors[neighbor] = current
                    heapq.heappush(heap, (new_dist, neighbor))

        return None

    def _reconstruct_path(
        self, predecessors: Dict[str, Optional[str]], end_id: str
    ) -> List[str]:
        """Reconstruct path from Dijkstra predecessors."""
        path: List[str] = []
        current: Optional[str] = end_id
        while current is not None:
            path.append(current)
            current = predecessors.get(current)
        path.reverse()
        return path

    def _path_edges(self, path: List[str]) -> List[GraphEdge]:
        """Get the edges along a path."""
        edges: List[GraphEdge] = []
        for i in range(len(path) - 1):
            for edge in self._edges.get(path[i], []):
                if edge.target_id == path[i + 1]:
                    edges.append(edge)
                    break
        return edges

    # -- Queries ------------------------------------------------------------

    def get_related(
        self,
        node_id: str,
        *,
        max_depth: int = 2,
        edge_types: Optional[List[EdgeType]] = None,
        limit: int = 50,
    ) -> List[Tuple[GraphNode, float]]:
        """
        Get related nodes with relevance scores.

        Score decreases with distance. Closer nodes are more related.
        """
        if node_id not in self._nodes:
            return []

        visited: Dict[str, float] = {node_id: 1.0}
        queue: deque[Tuple[str, float, int]] = deque([(node_id, 1.0, 0)])
        results: List[Tuple[GraphNode, float]] = []

        while queue and len(results) < limit:
            current_id, score, depth = queue.popleft()

            if depth > 0 and current_id in self._nodes:
                results.append((self._nodes[current_id], score))

            if depth >= max_depth:
                continue

            for edge in self._edges.get(current_id, []):
                if edge_types and edge.edge_type not in edge_types:
                    continue
                neighbor_id = edge.target_id
                new_score = score * 0.5 * edge.weight  # Decay factor

                if neighbor_id not in visited or new_score > visited.get(neighbor_id, 0):
                    visited[neighbor_id] = new_score
                    queue.append((neighbor_id, new_score, depth + 1))

        results.sort(key=lambda x: x[1], reverse=True)
        return results[:limit]

    def find_all_paths(
        self,
        start_id: str,
        end_id: str,
        *,
        max_depth: int = 5,
        max_paths: int = 10,
    ) -> List[GraphPath]:
        """Find all paths between two nodes up to max_depth."""
        if start_id not in self._nodes or end_id not in self._nodes:
            return []

        paths: List[GraphPath] = []

        def _dfs_paths(
            current: str, target: str, path: List[str], depth: int
        ) -> None:
            if len(paths) >= max_paths:
                return
            if depth > max_depth:
                return
            if current == target and depth > 0:
                edges = self._path_edges(path + [target])
                total_weight = sum(e.weight for e in edges)
                paths.append(GraphPath(
                    nodes=path + [target],
                    edges=edges,
                    total_weight=total_weight,
                ))
                return

            for edge in self._edges.get(current, []):
                if edge.target_id not in path:
                    _dfs_paths(edge.target_id, target, path + [current], depth + 1)

        _dfs_paths(start_id, end_id, [], 0)
        return paths

    def get_subgraph(
        self,
        node_ids: Set[str],
        *,
        include_edges: bool = True,
    ) -> KnowledgeGraph:
        """Extract a subgraph containing only the specified nodes."""
        subgraph = KnowledgeGraph()

        for nid in node_ids:
            node = self._nodes.get(nid)
            if node:
                subgraph.add_node(node)

        if include_edges:
            for nid in node_ids:
                for edge in self._edges.get(nid, []):
                    if edge.target_id in node_ids:
                        subgraph.add_edge(edge)

        return subgraph

    # -- Statistics ---------------------------------------------------------

    def _compute_stats(self) -> None:
        """Compute graph statistics."""
        self._stats.node_count = len(self._nodes)
        self._stats.edge_count = len(self._edge_index)

        if not self._nodes:
            self._stats.avg_degree = 0.0
            self._stats.max_degree = 0
            self._stats.density = 0.0
            self._stats.connected_components = 0
            return

        # Degree computation
        degrees: Dict[str, int] = defaultdict(int)
        for nid in self._nodes:
            out_deg = len(self._edges.get(nid, []))
            in_deg = len(self._reverse_edges.get(nid, []))
            degrees[nid] = out_deg + in_deg

        self._stats.max_degree = max(degrees.values()) if degrees else 0
        self._stats.avg_degree = (
            sum(degrees.values()) / len(degrees) if degrees else 0
        )

        # Density
        n = len(self._nodes)
        max_edges = n * (n - 1)
        self._stats.density = (
            len(self._edge_index) / max_edges if max_edges > 0 else 0.0
        )

        # Connected components (undirected)
        self._stats.connected_components = self._count_components()

        # Type distributions
        type_dist: Dict[str, int] = defaultdict(int)
        for node in self._nodes.values():
            type_dist[str(node.node_type)] += 1
        self._stats.type_distribution = dict(type_dist)

        edge_dist: Dict[str, int] = defaultdict(int)
        for edge in self._edge_index.values():
            edge_dist[str(edge.edge_type)] += 1
        self._stats.edge_type_distribution = dict(edge_dist)

    def _count_components(self) -> int:
        """Count connected components using BFS."""
        visited: Set[str] = set()
        count = 0

        for node_id in self._nodes:
            if node_id in visited:
                continue
            count += 1
            queue: deque[str] = deque([node_id])
            while queue:
                current = queue.popleft()
                if current in visited:
                    continue
                visited.add(current)
                for edge in self._edges.get(current, []):
                    if edge.target_id not in visited:
                        queue.append(edge.target_id)
                for edge in self._reverse_edges.get(current, []):
                    if edge.source_id not in visited:
                        queue.append(edge.source_id)

        return count

    # -- Visualization Export -----------------------------------------------

    def export_dot(self, *, title: str = "Knowledge Graph") -> str:
        """Export the graph as a DOT (Graphviz) string."""
        lines = [
            f'digraph "{title}" {{',
            "  rankdir=LR;",
            "  node [shape=box, style=filled, fontsize=10];",
            "",
        ]

        # Node colors by type
        colors = {
            "fact": "#90EE90",
            "procedure": "#87CEEB",
            "pattern": "#DDA0DD",
            "rule": "#FFB6C1",
            "example": "#FFD700",
        }

        for node in self._nodes.values():
            color = colors.get(str(node.node_type), "#FFFFFF")
            label = node.label or node.item_id[:12]
            lines.append(
                f'  "{node.item_id}" '
                f'[label="{label}", fillcolor="{color}"];'
            )

        lines.append("")

        # Edges
        edge_labels = {
            "related_to": "",
            "depends_on": "depends",
            "supersedes": "supercedes",
            "contradicts": "!!!",
            "exemplifies": "ex.",
            "derived_from": "derived",
            "tagged_as": "tag",
        }

        for edge in self._edge_index.values():
            label = edge_labels.get(str(edge.edge_type), str(edge.edge_type))
            style = "dashed" if edge.edge_type == EdgeType.CONTRADICTS else "solid"
            lines.append(
                f'  "{edge.source_id}" -> "{edge.target_id}" '
                f'[label="{label}", style="{style}", penwidth={edge.weight:.1f}];'
            )

        lines.append("}")
        return "\n".join(lines)

    def export_json(self) -> Dict[str, Any]:
        """Export the graph as a JSON-serializable dictionary."""
        return {
            "nodes": [n.to_dict() for n in self._nodes.values()],
            "edges": [e.to_dict() for e in self._edge_index.values()],
            "stats": self._stats.to_dict(),
            "metadata": {
                "exported_at": datetime.now(timezone.utc).isoformat(),
                "node_count": len(self._nodes),
                "edge_count": len(self._edge_index),
            },
        }

    def export_mermaid(self, *, title: str = "Knowledge Graph") -> str:
        """Export the graph as a Mermaid diagram string."""
        lines = [f"graph LR"]

        # Node style map
        shapes = {
            "fact": "{",
            "procedure": "[",
            "pattern": "(({",
            "rule": "[/",
            "example": "[",
        }
        close_shapes = {
            "fact": "}",
            "procedure": "]",
            "pattern": "}))",
            "rule": "\\]",
            "example": "]",
        }

        for node in self._nodes.values():
            ntype = str(node.node_type)
            shape = shapes.get(ntype, "[")
            close = close_shapes.get(ntype, "]")
            label = (node.label or node.item_id[:12]).replace('"', "'")
            safe_id = node.item_id.replace("-", "_").replace(".", "_")
            lines.append(f"  {safe_id}{shape}{label}{close}")

        lines.append("")

        for edge in self._edge_index.values():
            src = edge.source_id.replace("-", "_").replace(".", "_")
            tgt = edge.target_id.replace("-", "_").replace(".", "_")
            label = str(edge.edge_type).replace("_", " ")
            if edge.edge_type == EdgeType.CONTRADICTS:
                lines.append(f"  {src} -.->|{label}| {tgt}")
            else:
                lines.append(f"  {src} -->|{label}| {tgt}")

        return "\n".join(lines)

    # -- Bulk Operations ----------------------------------------------------

    def build_from_store(
        self,
        store: BaseKnowledgeStore,
        *,
        relationship_key: str = "relationships",
    ) -> int:
        """
        Build the graph from a knowledge store.

        Creates nodes for all items and edges based on the 'relationships'
        field of each item's metadata.
        """
        items = store.list_all(limit=100_000)
        node_count = 0
        edge_count = 0

        for item in items:
            node = GraphNode(
                item_id=item.id,
                label=item.title,
                node_type=item.knowledge_type,
                attributes={
                    "status": str(item.status),
                    "confidence": item.metadata.confidence,
                    "tags": item.metadata.tags,
                },
            )
            self.add_node(node)
            node_count += 1

            # Create edges from relationships
            for related_id in item.relationships:
                if related_id in self._nodes:
                    self.add_relationship(
                        item.id, related_id, EdgeType.RELATED_TO
                    )
                    edge_count += 1

        logger.info(
            "Graph built from store: %d nodes, %d edges", node_count, edge_count
        )
        return node_count

    def clear(self) -> None:
        """Clear all nodes and edges."""
        self._nodes.clear()
        self._edges.clear()
        self._reverse_edges.clear()
        self._edge_index.clear()
        self._stats = GraphStats()

    # -- Serialization ------------------------------------------------------

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the entire graph."""
        return self.export_json()

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> KnowledgeGraph:
        """Deserialize a graph from a dictionary."""
        graph = cls()
        for node_data in data.get("nodes", []):
            graph.add_node(GraphNode.from_dict(node_data))
        for edge_data in data.get("edges", []):
            graph.add_edge(GraphEdge.from_dict(edge_data))
        return graph

    def __len__(self) -> int:
        """Number of nodes in the graph."""
        return len(self._nodes)

    def __contains__(self, node_id: str) -> bool:
        return node_id in self._nodes

    def __repr__(self) -> str:
        return (
            f"KnowledgeGraph(nodes={len(self._nodes)}, "
            f"edges={len(self._edge_index)})"
        )
