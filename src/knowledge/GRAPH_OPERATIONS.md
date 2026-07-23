# Knowledge Graph Operations Guide

## Overview

The Knowledge Graph provides a powerful structure for representing and querying relationships between knowledge entries. This guide covers graph structure, traversal algorithms, path finding, subgraph extraction, and analytics.

## Graph Structure

```mermaid
graph TB
    subgraph "Knowledge Graph Structure"
        N1[Node: AI Concept]
        N2[Node: ML Fact]
        N3[Node: Neural Net Entity]
        N4[Node: Training Procedure]
        N5[Node: Gradient Rule]
        N6[Node: Backprop Pattern]

        E1[Edge: IS_A]
        E2[Edge: DEFINES]
        E3[Edge: IMPLEMENTS]
        E4[Edge: USES]
        E5[Edge: PRODUCES]
        E6[Edge: ENABLES]
    end

    N1 -->|IS_A| N2
    N2 -->|DEFINES| N3
    N3 -->|IMPLEMENTS| N4
    N4 -->|USES| N5
    N5 -->|PRODUCES| N6
    N6 -->|ENABLES| N4

    subgraph "Node Properties"
        P1[id: unique_identifier]
        P2[type: KnowledgeType]
        P3[confidence: float]
        P4[metadata: dict]
    end

    subgraph "Edge Properties"
        E_P1[weight: float]
        E_P2[relation_type: str]
        E_P3[direction: directed/undirected]
    end
```

## Graph Components

```mermaid
classDiagram
    class KnowledgeGraph {
        +str name
        +Dict~str, GraphNode~ nodes
        +Dict~str, GraphEdge~ edges
        +Dict~str, List~str~ adjacency
        +add_node(node: GraphNode) str
        +add_edge(edge: GraphEdge) str
        +remove_node(node_id: str) bool
        +remove_edge(edge_id: str) bool
        +get_node(node_id: str) GraphNode
        +get_edge(edge_id: str) GraphEdge
        +get_neighbors(node_id: str) List~GraphNode~
        +get_edges(node_id: str) List~GraphEdge~
        +node_count() int
        +edge_count() int
        +has_node(node_id: str) bool
        +has_edge(source: str, target: str) bool
    }

    class GraphNode {
        +str id
        +str label
        +KnowledgeType node_type
        +dict properties
        +float importance
        +datetime created_at
        +to_dict() dict
    }

    class GraphEdge {
        +str id
        +str source_id
        +str target_id
        +str relation_type
        +float weight
        +dict properties
        +bool directed
        +to_dict() dict
    }

    class GraphPath {
        +List~str~ node_ids
        +List~str~ edge_ids
        +float total_weight
        +int length
        +to_list() List~str~
    }

    class GraphMetrics {
        +int node_count
        +int edge_count
        +float density
        +float avg_degree
        +int components
        +dict centrality
        +dict clustering
    }
```

## Traversal Algorithms

### Breadth-First Search (BFS)

```mermaid
flowchart TD
    A[BFS Start] --> B[Initialize Queue with start node]
    B --> C[Mark start node as visited]
    C --> D{Queue empty?}
    D -->|No| E[Dequeue node]
    E --> F[Process node]
    F --> G[Get unvisited neighbors]
    G --> H[Mark neighbors as visited]
    H --> I[Enqueue neighbors]
    I --> D
    D -->|Yes| J[BFS Complete]
```

```python
def bfs_traversal(
    graph: KnowledgeGraph,
    start_id: str,
    max_depth: int = None,
    node_filter: Callable = None,
    edge_filter: Callable = None
) -> List[GraphNode]:
    """
    Perform breadth-first traversal from start node.
    
    Args:
        graph: Knowledge graph
        start_id: Starting node ID
        max_depth: Maximum traversal depth
        node_filter: Optional filter for nodes
        edge_filter: Optional filter for edges
    
    Returns:
        List of nodes in BFS order
    """
    from collections import deque
    
    visited = set()
    queue = deque([(start_id, 0)])
    result = []
    
    while queue:
        node_id, depth = queue.popleft()
        
        if node_id in visited:
            continue
            
        if max_depth and depth > max_depth:
            continue
            
        node = graph.get_node(node_id)
        if node and (not node_filter or node_filter(node)):
            visited.add(node_id)
            result.append(node)
            
            for neighbor in graph.get_neighbors(node_id):
                if neighbor.id not in visited:
                    edge = graph.get_edge(node_id, neighbor.id)
                    if not edge_filter or edge_filter(edge):
                        queue.append((neighbor.id, depth + 1))
    
    return result
```

### Depth-First Search (DFS)

```mermaid
flowchart TD
    A[DFS Start] --> B[Push start node to stack]
    B --> C{Stack empty?}
    C -->|No| D[Pop node]
    D --> E{Node visited?}
    E -->|Yes| C
    E -->|No| F[Mark as visited]
    F --> G[Process node]
    G --> H[Get unvisited neighbors]
    H --> I[Push neighbors to stack]
    I --> C
    C -->|Yes| J[DFS Complete]
```

```python
def dfs_traversal(
    graph: KnowledgeGraph,
    start_id: str,
    max_depth: int = None,
    node_filter: Callable = None,
    edge_filter: Callable = None,
    use_recursion: bool = False
) -> List[GraphNode]:
    """
    Perform depth-first traversal from start node.
    
    Args:
        graph: Knowledge graph
        start_id: Starting node ID
        max_depth: Maximum traversal depth
        node_filter: Optional filter for nodes
        edge_filter: Optional filter for edges
        use_recursion: Use recursive implementation
    
    Returns:
        List of nodes in DFS order
    """
    if use_recursion:
        return _dfs_recursive(
            graph, start_id, set(), 0, 
            max_depth, node_filter, edge_filter
        )
    
    visited = set()
    stack = [(start_id, 0)]
    result = []
    
    while stack:
        node_id, depth = stack.pop()
        
        if node_id in visited:
            continue
            
        if max_depth and depth > max_depth:
            continue
            
        node = graph.get_node(node_id)
        if node and (not node_filter or node_filter(node)):
            visited.add(node_id)
            result.append(node)
            
            neighbors = graph.get_neighbors(node_id)
            for neighbor in reversed(neighbors):
                if neighbor.id not in visited:
                    edge = graph.get_edge(node_id, neighbor.id)
                    if not edge_filter or edge_filter(edge):
                        stack.append((neighbor.id, depth + 1))
    
    return result

def _dfs_recursive(
    graph: KnowledgeGraph,
    node_id: str,
    visited: set,
    depth: int,
    max_depth: int,
    node_filter: Callable,
    edge_filter: Callable
) -> List[GraphNode]:
    """Recursive DFS implementation."""
    if node_id in visited:
        return []
    
    if max_depth and depth > max_depth:
        return []
    
    node = graph.get_node(node_id)
    if not node or (node_filter and not node_filter(node)):
        return []
    
    visited.add(node_id)
    result = [node]
    
    for neighbor in graph.get_neighbors(node_id):
        edge = graph.get_edge(node_id, neighbor.id)
        if not edge_filter or edge_filter(edge):
            result.extend(
                _dfs_recursive(
                    graph, neighbor.id, visited,
                    depth + 1, max_depth,
                    node_filter, edge_filter
                )
            )
    
    return result
```

### Dijkstra's Algorithm

```mermaid
flowchart TD
    A[Dijkstra Start] --> B[Initialize distances to infinity]
    B --> C[Set start distance to 0]
    C --> D[Initialize priority queue]
    D --> E{Queue empty?}
    E -->|No| F[Extract min distance node]
    F --> G[Mark as visited]
    G --> H[For each unvisited neighbor]
    H --> I[Calculate tentative distance]
    I --> J{Tentative < current?}
    J -->|Yes| K[Update distance]
    J -->|No| L[Skip]
    K --> E
    L --> E
    E -->|Yes| M[Dijkstra Complete]
```

```python
import heapq
from typing import Dict, List, Tuple

def dijkstra_shortest_path(
    graph: KnowledgeGraph,
    start_id: str,
    end_id: str = None,
    weight_attribute: str = "weight"
) -> Tuple[Dict[str, float], Dict[str, str]]:
    """
    Find shortest paths using Dijkstra's algorithm.
    
    Args:
        graph: Knowledge graph
        start_id: Starting node ID
        end_id: Optional target node (if None, find all)
        weight_attribute: Edge weight attribute name
    
    Returns:
        Tuple of (distances dict, predecessors dict)
    """
    distances = {node_id: float('inf') for node_id in graph.nodes}
    predecessors = {node_id: None for node_id in graph.nodes}
    distances[start_id] = 0
    
    priority_queue = [(0, start_id)]
    visited = set()
    
    while priority_queue:
        current_dist, current_id = heapq.heappop(priority_queue)
        
        if current_id in visited:
            continue
            
        visited.add(current_id)
        
        if current_id == end_id:
            break
        
        for neighbor in graph.get_neighbors(current_id):
            if neighbor.id in visited:
                continue
                
            edge = graph.get_edge(current_id, neighbor.id)
            weight = getattr(edge, weight_attribute, 1.0)
            distance = current_dist + weight
            
            if distance < distances[neighbor.id]:
                distances[neighbor.id] = distance
                predecessors[neighbor.id] = current_id
                heapq.heappush(priority_queue, (distance, neighbor.id))
    
    return distances, predecessors

def reconstruct_path(
    predecessors: Dict[str, str],
    start_id: str,
    end_id: str
) -> List[str]:
    """Reconstruct path from predecessors dict."""
    path = []
    current = end_id
    
    while current is not None:
        path.append(current)
        current = predecessors[current]
    
    if path[-1] != start_id:
        return []  # No path exists
    
    return list(reversed(path))
```

## Path Finding

```mermaid
flowchart TD
    subgraph "Path Finding Operations"
        A[Find Path Request] --> B{Path Type}
        B -->|Shortest| C[Dijkstra]
        B -->|All Paths| D[DFS with Backtracking]
        B -->|K Shortest| E[Yen's Algorithm]
        B -->|Strongest| F[Maximum Weight Path]
    end

    C --> G[Return shortest path]
    D --> H[Return all paths]
    E --> I[Return k shortest paths]
    F --> J[Return strongest path]
```

```python
def find_all_paths(
    graph: KnowledgeGraph,
    start_id: str,
    end_id: str,
    max_depth: int = 10,
    node_filter: Callable = None,
    edge_filter: Callable = None
) -> List[GraphPath]:
    """
    Find all paths between two nodes.
    
    Args:
        graph: Knowledge graph
        start_id: Starting node ID
        end_id: Target node ID
        max_depth: Maximum path length
        node_filter: Optional node filter
        edge_filter: Optional edge filter
    
    Returns:
        List of all paths found
    """
    all_paths = []
    
    def dfs_paths(
        current_id: str,
        target_id: str,
        path: List[str],
        visited: Set[str],
        depth: int
    ):
        if depth > max_depth:
            return
        
        if current_id == target_id:
            all_paths.append(GraphPath(
                node_ids=path.copy(),
                total_weight=calculate_path_weight(graph, path)
            ))
            return
        
        node = graph.get_node(current_id)
        if not node or (node_filter and not node_filter(node)):
            return
        
        visited.add(current_id)
        path.append(current_id)
        
        for neighbor in graph.get_neighbors(current_id):
            if neighbor.id not in visited:
                edge = graph.get_edge(current_id, neighbor.id)
                if not edge_filter or edge_filter(edge):
                    dfs_paths(
                        neighbor.id, target_id,
                        path, visited, depth + 1
                    )
        
        path.pop()
        visited.remove(current_id)
    
    dfs_paths(start_id, end_id, [], set(), 0)
    return all_paths

def find_k_shortest_paths(
    graph: KnowledgeGraph,
    start_id: str,
    end_id: str,
    k: int = 3
) -> List[GraphPath]:
    """
    Find k shortest paths using Yen's algorithm.
    
    Args:
        graph: Knowledge graph
        start_id: Starting node ID
        end_id: Target node ID
        k: Number of paths to find
    
    Returns:
        List of k shortest paths
    """
    paths = []
    
    # Find first shortest path
    distances, predecessors = dijkstra_shortest_path(
        graph, start_id, end_id
    )
    first_path = reconstruct_path(predecessors, start_id, end_id)
    
    if not first_path:
        return []
    
    paths.append(GraphPath(
        node_ids=first_path,
        total_weight=calculate_path_weight(graph, first_path)
    ))
    
    for i in range(1, k):
        for j in range(len(paths[-1].node_ids) - 1):
            spur_node = paths[-1].node_ids[j]
            root_path = paths[-1].node_ids[:j + 1]
            
            # Temporarily remove edges
            removed_edges = []
            for path in paths:
                if path.node_ids[:j + 1] == root_path:
                    edge = graph.get_edge(
                        path.node_ids[j], path.node_ids[j + 1]
                    )
                    if edge:
                        removed_edges.append(edge)
                        graph.remove_edge(edge.id)
            
            # Find spur path
            spur_distances, spur_predecessors = dijkstra_shortest_path(
                graph, spur_node, end_id
            )
            spur_path = reconstruct_path(
                spur_predecessors, spur_node, end_id
            )
            
            # Restore removed edges
            for edge in removed_edges:
                graph.add_edge(edge)
            
            if spur_path:
                total_path = root_path[:-1] + spur_path
                if total_path not in [p.node_ids for p in paths]:
                    paths.append(GraphPath(
                        node_ids=total_path,
                        total_weight=calculate_path_weight(
                            graph, total_path
                        )
                    ))
    
    return sorted(paths, key=lambda p: p.total_weight)[:k]
```

## Subgraph Extraction

```mermaid
flowchart TD
    A[Subgraph Request] --> B{Extraction Type}
    B -->|Node-based| C[Extract by node IDs]
    B -->|Type-based| C2[Extract by node types]
    B -->|Neighborhood| D[Extract k-hop neighborhood]
    B -->|Community| E[Extract community]
    B -->|Ego| F[Extract ego network]
    
    C --> G[Merge nodes]
    C2 --> G
    D --> G
    E --> G
    F --> G
    
    G --> H[Include edges between nodes]
    H --> I[Return subgraph]
```

```python
def extract_subgraph(
    graph: KnowledgeGraph,
    node_ids: List[str],
    include_edges: bool = True,
    include_isolated: bool = False
) -> KnowledgeGraph:
    """
    Extract subgraph containing specified nodes.
    
    Args:
        graph: Source graph
        node_ids: Nodes to include
        include_edges: Include edges between nodes
        include_isolated: Include nodes with no edges
    
    Returns:
        Extracted subgraph
    """
    subgraph = KnowledgeGraph(name=f"subgraph_{len(graph.nodes)}")
    
    node_set = set(node_ids)
    
    # Add nodes
    for node_id in node_ids:
        node = graph.get_node(node_id)
        if node:
            subgraph.add_node(node)
    
    # Add edges
    if include_edges:
        for edge in graph.edges.values():
            if (edge.source_id in node_set and 
                edge.target_id in node_set):
                subgraph.add_edge(edge)
    
    # Remove isolated nodes if requested
    if not include_isolated:
        isolated = [
            node_id for node_id in subgraph.nodes
            if not subgraph.get_edges(node_id)
        ]
        for node_id in isolated:
            subgraph.remove_node(node_id)
    
    return subgraph

def extract_neighborhood(
    graph: KnowledgeGraph,
    center_id: str,
    hops: int = 2,
    node_types: List[KnowledgeType] = None,
    max_nodes: int = 100
) -> KnowledgeGraph:
    """
    Extract k-hop neighborhood around a center node.
    
    Args:
        graph: Source graph
        center_id: Center node ID
        hops: Number of hops
        node_types: Filter by node types
        max_nodes: Maximum nodes in result
    
    Returns:
        Extracted neighborhood subgraph
    """
    visited = set()
    queue = deque([(center_id, 0)])
    node_ids = []
    
    while queue and len(node_ids) < max_nodes:
        node_id, depth = queue.popleft()
        
        if node_id in visited or depth > hops:
            continue
        
        node = graph.get_node(node_id)
        if node:
            if not node_types or node.node_type in node_types:
                visited.add(node_id)
                node_ids.append(node_id)
                
                if depth < hops:
                    for neighbor in graph.get_neighbors(node_id):
                        if neighbor.id not in visited:
                            queue.append((neighbor.id, depth + 1))
    
    return extract_subgraph(graph, node_ids)

def extract_ego_network(
    graph: KnowledgeGraph,
    ego_id: str,
    max_depth: int = 1
) -> KnowledgeGraph:
    """
    Extract ego network (ego + alters + alter-alter ties).
    
    Args:
        graph: Source graph
        ego_id: Ego node ID
        max_depth: Depth of alter connections
    
    Returns:
        Ego network subgraph
    """
    ego = graph.get_node(ego_id)
    if not ego:
        return KnowledgeGraph(name="empty")
    
    alters = set()
    queue = deque([(ego_id, 0)])
    visited = {ego_id}
    
    while queue:
        node_id, depth = queue.popleft()
        
        if depth >= max_depth:
            continue
        
        for neighbor in graph.get_neighbors(node_id):
            if neighbor.id not in visited:
                visited.add(neighbor.id)
                alters.add(neighbor.id)
                queue.append((neighbor.id, depth + 1))
    
    node_ids = [ego_id] + list(alters)
    return extract_subgraph(graph, node_ids)
```

## Graph Analytics

```mermaid
flowchart TD
    subgraph "Centrality Measures"
        A1[Degree Centrality]
        A2[Betweenness Centrality]
        A3[Closeness Centrality]
        A4[Eigenvector Centrality]
    end

    subgraph "Community Detection"
        B1[Louvain Method]
        B2[Girvan-Newman]
        B3[Label Propagation]
    end

    subgraph "Other Analytics"
        C1[Clustering Coefficient]
        C2[Graph Density]
        C3[Connected Components]
        C4[Diameter]
    end
```

```python
def calculate_centrality(
    graph: KnowledgeGraph,
    centrality_type: str = "degree"
) -> Dict[str, float]:
    """
    Calculate node centrality measures.
    
    Args:
        graph: Knowledge graph
        centrality_type: Type of centrality
            - "degree": Number of connections
            - "betweenness": Bridge importance
            - "closeness": Average distance to others
            - "eigenvector": Connection to important nodes
    
    Returns:
        Dict mapping node IDs to centrality scores
    """
    centrality = {}
    n = len(graph.nodes)
    
    if centrality_type == "degree":
        for node_id in graph.nodes:
            neighbors = graph.get_neighbors(node_id)
            centrality[node_id] = len(neighbors) / (n - 1) if n > 1 else 0
    
    elif centrality_type == "betweenness":
        centrality = _betweenness_centrality(graph)
    
    elif centrality_type == "closeness":
        for node_id in graph.nodes:
            distances, _ = dijkstra_shortest_path(graph, node_id)
            reachable = [d for d in distances.values() if d < float('inf')]
            if reachable:
                centrality[node_id] = (len(reachable) - 1) / sum(reachable)
            else:
                centrality[node_id] = 0
    
    elif centrality_type == "eigenvector":
        centrality = _eigenvector_centrality(graph)
    
    return centrality

def _betweenness_centrality(graph: KnowledgeGraph) -> Dict[str, float]:
    """Calculate betweenness centrality."""
    centrality = {node_id: 0.0 for node_id in graph.nodes}
    
    for node_id in graph.nodes:
        distances, predecessors = dijkstra_shortest_path(graph, node_id)
        
        for target_id in graph.nodes:
            if target_id == node_id:
                continue
            
            path = reconstruct_path(predecessors, node_id, target_id)
            for intermediate in path[1:-1]:
                centrality[intermediate] += 1
    
    n = len(graph.nodes)
    if n > 2:
        factor = 1 / ((n - 1) * (n - 2))
        centrality = {k: v * factor for k, v in centrality.items()}
    
    return centrality

def _eigenvector_centrality(
    graph: KnowledgeGraph,
    iterations: int = 100,
    tolerance: float = 1e-6
) -> Dict[str, float]:
    """Calculate eigenvector centrality via power iteration."""
    centrality = {node_id: 1.0 / len(graph.nodes) for node_id in graph.nodes}
    
    for _ in range(iterations):
        new_centrality = {}
        
        for node_id in graph.nodes:
            neighbors = graph.get_neighbors(node_id)
            score = sum(centrality.get(n.id, 0) for n in neighbors)
            new_centrality[node_id] = score
        
        # Normalize
        norm = sum(v ** 2 for v in new_centrality.values()) ** 0.5
        if norm > 0:
            new_centrality = {k: v / norm for k, v in new_centrality.items()}
        
        # Check convergence
        diff = sum(
            abs(new_centrality[k] - centrality[k]) 
            for k in centrality
        )
        if diff < tolerance:
            break
        
        centrality = new_centrality
    
    return centrality

def detect_communities(
    graph: KnowledgeGraph,
    method: str = "louvain"
) -> List[List[str]]:
    """
    Detect communities in the graph.
    
    Args:
        graph: Knowledge graph
        method: Detection method
            - "louvain": Modularity optimization
            - "girvan-newman": Edge betweenness
            - "label_propagation": Label propagation
    
    Returns:
        List of communities (each is list of node IDs)
    """
    if method == "louvain":
        return _louvain_communities(graph)
    elif method == "girvan-newman":
        return _girvan_newman_communities(graph)
    elif method == "label_propagation":
        return _label_propagation_communities(graph)
    else:
        raise ValueError(f"Unknown method: {method}")

def _louvain_communities(graph: KnowledgeGraph) -> List[List[str]]:
    """Simple Louvain community detection."""
    # Initialize each node as its own community
    communities = {node_id: [node_id] for node_id in graph.nodes}
    improved = True
    
    while improved:
        improved = False
        
        for node_id in graph.nodes:
            best_community = communities[node_id]
            best_gain = 0
            
            for neighbor in graph.get_neighbors(node_id):
                neighbor_community = communities[neighbor.id]
                
                if neighbor_community == best_community:
                    continue
                
                gain = _modularity_gain(
                    graph, node_id, best_community, neighbor_community
                )
                
                if gain > best_gain:
                    best_gain = gain
                    best_community = neighbor_community
            
            if best_gain > 0:
                communities[node_id].remove(node_id)
                best_community.append(node_id)
                communities[node_id] = best_community
                improved = True
    
    # Merge duplicate communities
    unique_communities = []
    seen = set()
    for community in communities.values():
        key = tuple(sorted(community))
        if key not in seen:
            seen.add(key)
            unique_communities.append(community)
    
    return unique_communities

def _modularity_gain(
    graph: KnowledgeGraph,
    node_id: str,
    current_community: List[str],
    target_community: List[str]
) -> float:
    """Calculate modularity gain for moving node."""
    # Simplified calculation
    m = graph.edge_count()
    if m == 0:
        return 0
    
    ki = len(graph.get_neighbors(node_id))
    
    # Edges to current community
    sigma_current = sum(
        1 for n in graph.get_neighbors(node_id)
        if n.id in current_community
    )
    
    # Edges to target community
    sigma_target = sum(
        1 for n in graph.get_neighbors(node_id)
        if n.id in target_community
    )
    
    return (sigma_target - sigma_current) / m

def calculate_clustering_coefficient(
    graph: KnowledgeGraph
) -> Dict[str, float]:
    """
    Calculate clustering coefficient for each node.
    
    Args:
        graph: Knowledge graph
    
    Returns:
        Dict mapping node IDs to clustering coefficients
    """
    coefficients = {}
    
    for node_id in graph.nodes:
        neighbors = graph.get_neighbors(node_id)
        k = len(neighbors)
        
        if k < 2:
            coefficients[node_id] = 0.0
            continue
        
        neighbor_ids = {n.id for n in neighbors}
        triangles = 0
        
        for i, n1 in enumerate(neighbors):
            for n2 in neighbors[i + 1:]:
                if graph.has_edge(n1.id, n2.id):
                    triangles += 1
        
        coefficients[node_id] = (2 * triangles) / (k * (k - 1))
    
    return coefficients

def calculate_graph_metrics(graph: KnowledgeGraph) -> GraphMetrics:
    """
    Calculate comprehensive graph metrics.
    
    Args:
        graph: Knowledge graph
    
    Returns:
        GraphMetrics with all computed metrics
    """
    n = len(graph.nodes)
    m = len(graph.edges)
    
    density = (2 * m) / (n * (n - 1)) if n > 1 else 0
    
    degrees = [len(graph.get_neighbors(nid)) for nid in graph.nodes]
    avg_degree = sum(degrees) / n if n > 0 else 0
    
    components = _count_connected_components(graph)
    
    centrality = {
        "degree": calculate_centrality(graph, "degree"),
        "betweenness": calculate_centrality(graph, "betweenness")
    }
    
    clustering = calculate_clustering_coefficient(graph)
    
    return GraphMetrics(
        node_count=n,
        edge_count=m,
        density=density,
        avg_degree=avg_degree,
        components=components,
        centrality=centrality,
        clustering=clustering
    )

def _count_connected_components(graph: KnowledgeGraph) -> int:
    """Count connected components using BFS."""
    visited = set()
    components = 0
    
    for node_id in graph.nodes:
        if node_id not in visited:
            components += 1
            queue = deque([node_id])
            
            while queue:
                current = queue.popleft()
                if current in visited:
                    continue
                
                visited.add(current)
                for neighbor in graph.get_neighbors(current):
                    if neighbor.id not in visited:
                        queue.append(neighbor.id)
    
    return components
```

## Graph Algorithms Summary

| Algorithm | Purpose | Complexity | Use Case |
|-----------|---------|------------|----------|
| BFS | Level-order traversal | O(V + E) | Shortest path (unweighted) |
| DFS | Deep traversal | O(V + E) | Cycle detection, topological sort |
| Dijkstra | Weighted shortest path | O((V + E) log V) | Weighted path finding |
| Betweenness | Bridge detection | O(V * (V + E)) | Identifying critical nodes |
| Louvain | Community detection | O(V log V) | Finding clusters |
| Clustering Coefficient | Triangle counting | O(V * d²) | Measuring connectivity |
