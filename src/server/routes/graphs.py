"""
Graph management API routes.

Provides CRUD operations, execution, status monitoring, and visualization
endpoints for directed acyclic graph (DAG) workflows.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from pydantic import BaseModel, Field

from ..schemas.requests import (
    GraphCreateRequest,
    GraphExecuteRequest,
    GraphUpdateRequest,
)
from ..schemas.responses import (
    GraphResponse,
    GraphStatusResponse,
    PaginatedResponse,
    StatusResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter()


# ---------------------------------------------------------------------------
# In-memory stores
# ---------------------------------------------------------------------------

_graph_store: dict[str, dict[str, Any]] = {}
_graph_executions: dict[str, dict[str, Any]] = {}
_node_executions: dict[str, list[dict[str, Any]]] = defaultdict(list)


# ---------------------------------------------------------------------------
# DAG validation helpers
# ---------------------------------------------------------------------------

def _validate_dag(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> list[str]:
    """Validate that the graph is a valid DAG (no cycles, all refs valid).

    Returns a list of error messages (empty if valid).
    """
    errors: list[str] = []
    node_ids = {n["id"] for n in nodes}

    for edge in edges:
        if edge["source"] not in node_ids:
            errors.append(f"Edge references unknown source node: {edge['source']}")
        if edge["target"] not in node_ids:
            errors.append(f"Edge references unknown target node: {edge['target']}")
        if edge["source"] == edge["target"]:
            errors.append(f"Self-loop detected on node: {edge['source']}")

    # Cycle detection via Kahn's algorithm
    if not errors:
        in_degree: dict[str, int] = {n["id"]: 0 for n in nodes}
        adjacency: dict[str, list[str]] = defaultdict(list)
        for edge in edges:
            adjacency[edge["source"]].append(edge["target"])
            in_degree[edge["target"]] += 1

        queue = deque(nid for nid, deg in in_degree.items() if deg == 0)
        visited = 0

        while queue:
            node = queue.popleft()
            visited += 1
            for neighbor in adjacency[node]:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

        if visited != len(nodes):
            errors.append("Cycle detected in graph")

    return errors


def _topological_sort(
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
) -> list[str]:
    """Return node IDs in topological order."""
    in_degree: dict[str, int] = {n["id"]: 0 for n in nodes}
    adjacency: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        adjacency[edge["source"]].append(edge["target"])
        in_degree[edge["target"]] += 1

    queue = deque(nid for nid, deg in in_degree.items() if deg == 0)
    order: list[str] = []

    while queue:
        node = queue.popleft()
        order.append(node)
        for neighbor in adjacency[node]:
            in_degree[neighbor] -= 1
            if in_degree[neighbor] == 0:
                queue.append(neighbor)

    return order


# ---------------------------------------------------------------------------
# Graph CRUD
# ---------------------------------------------------------------------------

@router.post(
    "",
    response_model=GraphResponse,
    status_code=201,
    summary="Create a new graph",
)
async def create_graph(body: GraphCreateRequest) -> GraphResponse:
    """Create a new directed acyclic graph.

    Validates that the graph contains no cycles and all edge references
    point to valid nodes.
    """
    nodes = [n.model_dump() for n in (body.nodes or [])]
    edges = [e.model_dump() for e in (body.edges or [])]

    validation_errors = _validate_dag(nodes, edges)
    if validation_errors:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid graph: {'; '.join(validation_errors)}",
        )

    graph_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    graph = {
        "id": graph_id,
        "name": body.name,
        "description": body.description or "",
        "nodes": nodes,
        "edges": edges,
        "metadata": body.metadata or {},
        "creator": body.creator or "anonymous",
        "version": 1,
        "created_at": now,
        "updated_at": now,
        "is_active": True,
        "execution_count": 0,
    }

    _graph_store[graph_id] = graph
    logger.info(
        "Created graph %s (name=%s, nodes=%d, edges=%d)",
        graph_id, body.name, len(nodes), len(edges),
    )
    return GraphResponse(**graph)


@router.get(
    "",
    response_model=PaginatedResponse,
    summary="List graphs",
)
async def list_graphs(
    search: str | None = Query(None),
    creator: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> PaginatedResponse:
    """List all graphs with optional search and filtering."""
    items = list(_graph_store.values())

    if search:
        q = search.lower()
        items = [
            g for g in items
            if q in g.get("name", "").lower()
            or q in g.get("description", "").lower()
        ]

    if creator:
        items = [g for g in items if g.get("creator") == creator]

    items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    total = len(items)
    page = items[offset: offset + limit]

    return PaginatedResponse(
        items=[GraphResponse(**g).model_dump() for g in page],
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + limit) < total,
    )


@router.get(
    "/{graph_id}",
    response_model=GraphResponse,
    summary="Get graph by ID",
)
async def get_graph(graph_id: str) -> GraphResponse:
    """Retrieve a graph with all nodes and edges."""
    graph = _graph_store.get(graph_id)
    if not graph:
        raise HTTPException(status_code=404, detail=f"Graph {graph_id} not found")
    return GraphResponse(**graph)


@router.put(
    "/{graph_id}",
    response_model=GraphResponse,
    summary="Update a graph",
)
async def update_graph(graph_id: str, body: GraphUpdateRequest) -> GraphResponse:
    """Update graph definition.

    If nodes or edges are changed, the new structure is validated for DAG integrity.
    """
    graph = _graph_store.get(graph_id)
    if not graph:
        raise HTTPException(status_code=404, detail=f"Graph {graph_id} not found")

    update_data = body.model_dump(exclude_unset=True)

    # Validate if nodes/edges changed
    new_nodes = update_data.get("nodes", graph["nodes"])
    new_edges = update_data.get("edges", graph["edges"])

    if "nodes" in update_data or "edges" in update_data:
        node_dicts = [n.model_dump() if hasattr(n, "model_dump") else n for n in new_nodes]
        edge_dicts = [e.model_dump() if hasattr(e, "model_dump") else e for e in new_edges]
        validation_errors = _validate_dag(node_dicts, edge_dicts)
        if validation_errors:
            raise HTTPException(
                status_code=422,
                detail=f"Invalid graph: {'; '.join(validation_errors)}",
            )
        update_data["nodes"] = node_dicts
        update_data["edges"] = edge_dicts

    graph.update(update_data)
    graph["version"] = graph.get("version", 1) + 1
    graph["updated_at"] = datetime.now(timezone.utc).isoformat()

    logger.info("Updated graph %s (version=%d)", graph_id, graph["version"])
    return GraphResponse(**graph)


@router.delete(
    "/{graph_id}",
    response_model=StatusResponse,
    summary="Delete a graph",
)
async def delete_graph(graph_id: str) -> StatusResponse:
    """Soft-delete a graph."""
    graph = _graph_store.get(graph_id)
    if not graph:
        raise HTTPException(status_code=404, detail=f"Graph {graph_id} not found")

    graph["is_active"] = False
    graph["updated_at"] = datetime.now(timezone.utc).isoformat()
    logger.info("Soft-deleted graph %s", graph_id)
    return StatusResponse(status="ok", message=f"Graph {graph_id} deactivated")


# ---------------------------------------------------------------------------
# Graph Execution
# ---------------------------------------------------------------------------

async def _execute_node(
    node: dict[str, Any], context: dict[str, Any]
) -> dict[str, Any]:
    """Simulate execution of a single graph node."""
    node_id = node["id"]
    node_type = node.get("type", "unknown")
    start = time.monotonic()

    # Simulate work
    await asyncio.sleep(0.1)

    elapsed_ms = (time.monotonic() - start) * 1000
    result = {
        "node_id": node_id,
        "node_type": node_type,
        "status": "completed",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_ms": round(elapsed_ms, 2),
        "output": f"Node {node_id} ({node_type}) completed",
    }

    context[node_id] = result
    return result


async def _execute_graph(execution_id: str, graph: dict[str, Any]) -> None:
    """Execute a graph in topological order."""
    exec_record = _graph_executions.get(execution_id)
    if not exec_record:
        return

    exec_record["status"] = "running"
    exec_record["started_at"] = datetime.now(timezone.utc).isoformat()

    nodes = graph["nodes"]
    edges = graph["edges"]
    topo_order = _topological_sort(nodes, edges)
    node_map = {n["id"]: n for n in nodes}

    context: dict[str, Any] = {}
    results: list[dict[str, Any]] = []

    try:
        for node_id in topo_order:
            node = node_map[node_id]
            result = await _execute_node(node, context)
            results.append(result)
            _node_executions[execution_id].append(result)

        exec_record["status"] = "completed"
        exec_record["completed_at"] = datetime.now(timezone.utc).isoformat()
        exec_record["results"] = results

        graph["execution_count"] = graph.get("execution_count", 0) + 1
        logger.info("Graph execution %s completed (%d nodes)", execution_id, len(results))

    except Exception as e:
        exec_record["status"] = "failed"
        exec_record["completed_at"] = datetime.now(timezone.utc).isoformat()
        exec_record["error"] = str(e)
        logger.exception("Graph execution %s failed", execution_id)


@router.post(
    "/{graph_id}/execute",
    response_model=dict[str, Any],
    status_code=202,
    summary="Execute a graph",
)
async def execute_graph(
    graph_id: str,
    body: GraphExecuteRequest,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    """Execute a graph workflow asynchronously.

    Returns an execution ID for status polling.
    """
    graph = _graph_store.get(graph_id)
    if not graph:
        raise HTTPException(status_code=404, detail=f"Graph {graph_id} not found")

    if not graph.get("is_active"):
        raise HTTPException(status_code=410, detail="Graph is deactivated")

    execution_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    exec_record = {
        "id": execution_id,
        "graph_id": graph_id,
        "graph_name": graph["name"],
        "status": "pending",
        "input": body.input or {},
        "parameters": body.parameters or {},
        "created_at": now,
        "started_at": None,
        "completed_at": None,
        "results": None,
        "error": None,
    }

    _graph_executions[execution_id] = exec_record
    background_tasks.add_task(_execute_graph, execution_id, graph)

    logger.info("Queued graph execution %s (graph=%s)", execution_id, graph_id)
    return {
        "execution_id": execution_id,
        "status": "pending",
        "graph_id": graph_id,
        "status_url": f"/api/v1/graphs/executions/{execution_id}/status",
    }


@router.get(
    "/executions/{execution_id}/status",
    response_model=GraphStatusResponse,
    summary="Get graph execution status",
)
async def get_graph_execution_status(execution_id: str) -> GraphStatusResponse:
    """Poll the status of a graph execution."""
    exec_record = _graph_executions.get(execution_id)
    if not exec_record:
        raise HTTPException(status_code=404, detail=f"Execution {execution_id} not found")

    return GraphStatusResponse(
        execution_id=exec_record["id"],
        graph_id=exec_record["graph_id"],
        graph_name=exec_record["graph_name"],
        status=exec_record["status"],
        created_at=exec_record["created_at"],
        started_at=exec_record.get("started_at"),
        completed_at=exec_record.get("completed_at"),
        results=exec_record.get("results"),
        error=exec_record.get("error"),
    )


@router.get(
    "/executions",
    response_model=PaginatedResponse,
    summary="List graph executions",
)
async def list_graph_executions(
    graph_id: str | None = Query(None),
    status: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> PaginatedResponse:
    """List all graph executions with optional filtering."""
    items = list(_graph_executions.values())

    if graph_id:
        items = [e for e in items if e.get("graph_id") == graph_id]
    if status:
        items = [e for e in items if e.get("status") == status]

    items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    total = len(items)
    page = items[offset: offset + limit]

    return PaginatedResponse(
        items=page,
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + limit) < total,
    )


# ---------------------------------------------------------------------------
# Graph Visualization
# ---------------------------------------------------------------------------

@router.get(
    "/{graph_id}/visualization",
    response_model=dict[str, Any],
    summary="Get graph visualization data",
)
async def get_graph_visualization(graph_id: str) -> dict[str, Any]:
    """Return graph structure formatted for visualization libraries.

    Provides nodes and edges in a format compatible with D3.js, Cytoscape,
    or other graph visualization tools.
    """
    graph = _graph_store.get(graph_id)
    if not graph:
        raise HTTPException(status_code=404, detail=f"Graph {graph_id} not found")

    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])

    # Build visualization format
    viz_nodes = []
    for node in nodes:
        viz_nodes.append({
            "id": node["id"],
            "label": node.get("name", node["id"]),
            "type": node.get("type", "unknown"),
            "data": node.get("data", {}),
        })

    viz_edges = []
    for edge in edges:
        viz_edges.append({
            "source": edge["source"],
            "target": edge["target"],
            "label": edge.get("label", ""),
            "weight": edge.get("weight", 1.0),
        })

    # Compute layout hints
    topo_order = _topological_sort(nodes, edges)
    node_positions: dict[str, dict[str, float]] = {}
    layers: dict[str, int] = {}

    # Assign layers by longest path from any source
    in_degree = {n["id"]: 0 for n in nodes}
    adjacency = defaultdict(list)
    for edge in edges:
        adjacency[edge["source"]].append(edge["target"])
        in_degree[edge["target"]] += 1

    # BFS layering
    queue = deque()
    for nid, deg in in_degree.items():
        if deg == 0:
            queue.append((nid, 0))
            layers[nid] = 0

    while queue:
        node_id, layer = queue.popleft()
        for neighbor in adjacency[node_id]:
            new_layer = layer + 1
            if neighbor not in layers or new_layer > layers[neighbor]:
                layers[neighbor] = new_layer
            in_degree[neighbor] -= 1
            if in_degree[neighbor] == 0:
                queue.append((neighbor, layers[neighbor] + 1))

    max_layer = max(layers.values()) if layers else 0
    layer_counts: dict[int, int] = defaultdict(int)
    layer_indices: dict[str, int] = defaultdict(int)

    for nid, layer in layers.items():
        layer_counts[layer] += 1

    for nid, layer in layers.items():
        x = layer / max(max_layer, 1)
        y = layer_indices[nid] / max(layer_counts[layer] - 1, 1)
        node_positions[nid] = {"x": x, "y": y}
        layer_indices[nid] += 1

    for viz_node in viz_nodes:
        pos = node_positions.get(viz_node["id"], {"x": 0, "y": 0})
        viz_node["position"] = pos
        viz_node["layer"] = layers.get(viz_node["id"], 0)

    return {
        "graph_id": graph_id,
        "name": graph["name"],
        "nodes": viz_nodes,
        "edges": viz_edges,
        "stats": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "max_depth": max_layer,
            "topo_order": topo_order,
        },
    }


# ---------------------------------------------------------------------------
# Graph Validation
# ---------------------------------------------------------------------------

@router.post(
    "/validate",
    response_model=dict[str, Any],
    summary="Validate a graph definition",
)
async def validate_graph(body: dict[str, Any]) -> dict[str, Any]:
    """Validate a graph definition without storing it."""
    nodes = body.get("nodes", [])
    edges = body.get("edges", [])

    errors = _validate_dag(nodes, edges)
    topo_order = _topological_sort(nodes, edges) if not errors else []

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "topological_order": topo_order,
    }


@router.get(
    "/stats/overview",
    response_model=dict[str, Any],
    summary="Graph statistics",
)
async def graph_stats() -> dict[str, Any]:
    """Return aggregate statistics about stored graphs."""
    graphs = list(_graph_store.values())
    executions = list(_graph_executions.values())

    total_nodes = sum(len(g.get("nodes", [])) for g in graphs)
    total_edges = sum(len(g.get("edges", [])) for g in graphs)

    exec_by_status: dict[str, int] = {}
    for e in executions:
        s = e.get("status", "unknown")
        exec_by_status[s] = exec_by_status.get(s, 0) + 1

    return {
        "total_graphs": len(graphs),
        "active_graphs": sum(1 for g in graphs if g.get("is_active")),
        "total_nodes": total_nodes,
        "total_edges": total_edges,
        "total_executions": len(executions),
        "executions_by_status": exec_by_status,
        "avg_nodes_per_graph": round(total_nodes / max(len(graphs), 1), 1),
    }
