"""Graph execution engine for the Multi-Agent Engineering System.

Provides DAG-based graph execution with topological ordering, per-node and
graph-level timeouts, retry policies, event emission, and execution tracing.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from ..core.types import (
    Event,
    GraphConfig,
    GraphNodeStatus,
)

logger = logging.getLogger(__name__)


class ExecutionMode(Enum):
    """Execution modes for graph nodes."""

    SEQUENTIAL = "sequential"
    PARALLEL = "parallel"
    ADAPTIVE = "adaptive"


class RetryPolicy(Enum):
    """Retry policies for failed node execution."""

    NONE = "none"
    FIXED = "fixed"
    EXPONENTIAL = "exponential"
    LINEAR = "linear"


@dataclass
class NodeExecutionRecord:
    """Records execution metadata for a single node invocation."""

    node_id: str
    status: GraphNodeStatus = GraphNodeStatus.PENDING
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    duration_ms: Optional[float] = None
    input_data: Dict[str, Any] = field(default_factory=dict)
    output_data: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    retry_count: int = 0
    timeout_triggered: bool = False

    def mark_running(self) -> None:
        """Mark the node as currently running."""
        self.status = GraphNodeStatus.RUNNING
        self.start_time = time.monotonic()

    def mark_completed(self, output: Dict[str, Any]) -> None:
        """Mark the node as successfully completed."""
        self.end_time = time.monotonic()
        self.duration_ms = (self.end_time - (self.start_time or self.end_time)) * 1000
        self.output_data = output
        self.status = GraphNodeStatus.COMPLETED

    def mark_failed(self, error: str, timeout: bool = False) -> None:
        """Mark the node as failed with an error message."""
        self.end_time = time.monotonic()
        self.duration_ms = (self.end_time - (self.start_time or self.end_time)) * 1000
        self.error = error
        self.timeout_triggered = timeout
        self.status = GraphNodeStatus.FAILED

    def mark_skipped(self) -> None:
        """Mark the node as skipped."""
        self.end_time = time.monotonic()
        self.status = GraphNodeStatus.SKIPPED

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the record to a dictionary."""
        return {
            "node_id": self.node_id,
            "status": self.status.value,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "duration_ms": self.duration_ms,
            "error": self.error,
            "retry_count": self.retry_count,
            "timeout_triggered": self.timeout_triggered,
            "output_keys": list(self.output_data.keys()),
        }


@dataclass
class GraphExecutionResult:
    """Result of a complete graph execution."""

    graph_id: str
    success: bool
    output_data: Dict[str, Any] = field(default_factory=dict)
    node_records: Dict[str, NodeExecutionRecord] = field(default_factory=dict)
    total_duration_ms: float = 0.0
    total_nodes_executed: int = 0
    total_retries: int = 0
    errors: List[str] = field(default_factory=list)
    execution_order: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the result to a dictionary."""
        return {
            "graph_id": self.graph_id,
            "success": self.success,
            "output_data": self.output_data,
            "node_records": {k: v.to_dict() for k, v in self.node_records.items()},
            "total_duration_ms": self.total_duration_ms,
            "total_nodes_executed": self.total_nodes_executed,
            "total_retries": self.total_retries,
            "errors": self.errors,
            "execution_order": self.execution_order,
        }


class DAGValidationError(Exception):
    """Raised when the graph structure is invalid."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.details = details or {}


class NodeTimeoutError(Exception):
    """Raised when a node exceeds its execution timeout."""

    def __init__(self, node_id: str, timeout_seconds: float) -> None:
        self.node_id = node_id
        self.timeout_seconds = timeout_seconds
        super().__init__(f"Node '{node_id}' exceeded timeout of {timeout_seconds}s")


class GraphTimeoutError(Exception):
    """Raised when the entire graph exceeds its execution timeout."""

    def __init__(self, graph_id: str, timeout_seconds: float) -> None:
        self.graph_id = graph_id
        self.timeout_seconds = timeout_seconds
        super().__init__(f"Graph '{graph_id}' exceeded timeout of {timeout_seconds}s")


class GraphNode:
    """Represents a single node in the execution graph."""

    def __init__(
        self,
        node_id: str,
        executor: Callable[..., Any],
        *,
        metadata: Optional[Dict[str, Any]] = None,
        timeout_seconds: Optional[float] = None,
        retry_policy: RetryPolicy = RetryPolicy.NONE,
        max_retries: int = 0,
        retry_delay_seconds: float = 1.0,
        tags: Optional[List[str]] = None,
    ) -> None:
        self.node_id = node_id
        self.executor = executor
        self.metadata = metadata or {}
        self.timeout_seconds = timeout_seconds
        self.retry_policy = retry_policy
        self.max_retries = max_retries
        self.retry_delay_seconds = retry_delay_seconds
        self.tags = tags or []
        self.status: GraphNodeStatus = GraphNodeStatus.PENDING
        self._edges_out: List[str] = []
        self._edges_in: List[str] = []

    @property
    def edges_out(self) -> List[str]:
        """Return the list of downstream node IDs."""
        return list(self._edges_out)

    @property
    def edges_in(self) -> List[str]:
        """Return the list of upstream node IDs."""
        return list(self._edges_in)

    def add_edge_out(self, target_node_id: str) -> None:
        """Add an outgoing edge to a downstream node."""
        if target_node_id not in self._edges_out:
            self._edges_out.append(target_node_id)

    def add_edge_in(self, source_node_id: str) -> None:
        """Add an incoming edge from an upstream node."""
        if source_node_id not in self._edges_in:
            self._edges_in.append(source_node_id)

    def remove_edge_out(self, target_node_id: str) -> None:
        """Remove an outgoing edge."""
        self._edges_out = [e for e in self._edges_out if e != target_node_id]

    def remove_edge_in(self, source_node_id: str) -> None:
        """Remove an incoming edge."""
        self._edges_in = [e for e in self._edges_in if e != source_node_id]

    def reset(self) -> None:
        """Reset the node to pending status."""
        self.status = GraphNodeStatus.PENDING


class GraphEngine:
    """Core graph execution engine supporting DAG execution with timeouts.

    Features:
        - Topological sorting for correct execution order
        - Per-node timeout enforcement
        - Graph-level timeout
        - Configurable retry policies (fixed, exponential, linear)
        - Event emission for observability
        - Full execution trace recording
        - Parallel execution of independent nodes
        - Partial completion handling

    Example:
        >>> engine = GraphEngine(config)
        >>> engine.add_node("fetch", fetch_executor)
        >>> engine.add_node("process", process_executor)
        >>> engine.add_edge("fetch", "process")
        >>> result = await engine.execute({"input": "data"})
    """

    def __init__(
        self,
        config: Optional[GraphConfig] = None,
        *,
        execution_mode: ExecutionMode = ExecutionMode.PARALLEL,
        default_retry_policy: RetryPolicy = RetryPolicy.NONE,
        default_max_retries: int = 3,
        default_retry_delay: float = 1.0,
    ) -> None:
        self._config = config or GraphConfig(
            graph_id=f"graph-{uuid.uuid4().hex[:8]}",
            name="Unnamed Graph",
        )
        self._nodes: Dict[str, GraphNode] = {}
        self._execution_mode = execution_mode
        self._default_retry_policy = default_retry_policy
        self._default_max_retries = default_max_retries
        self._default_retry_delay = default_retry_delay
        self._event_handlers: List[Callable[[Event], None]] = []
        self._execution_trace: List[Dict[str, Any]] = []
        self._execution_result: Optional[GraphExecutionResult] = None
        self._cancelled: bool = False

    @property
    def config(self) -> GraphConfig:
        """Return the graph configuration."""
        return self._config

    @property
    def node_count(self) -> int:
        """Return the number of nodes in the graph."""
        return len(self._nodes)

    @property
    def is_empty(self) -> bool:
        """Return True if the graph has no nodes."""
        return len(self._nodes) == 0

    @property
    def execution_trace(self) -> List[Dict[str, Any]]:
        """Return the execution trace from the last run."""
        return list(self._execution_trace)

    @property
    def execution_result(self) -> Optional[GraphExecutionResult]:
        """Return the result of the last execution."""
        return self._execution_result

    def on_event(self, handler: Callable[[Event], None]) -> None:
        """Register an event handler for graph lifecycle events."""
        self._event_handlers.append(handler)

    def remove_event_handler(self, handler: Callable[[Event], None]) -> None:
        """Remove a registered event handler."""
        self._event_handlers = [h for h in self._event_handlers if h is not handler]

    def _emit_event(self, event_type: str, data: Optional[Dict[str, Any]] = None) -> None:
        """Emit an event to all registered handlers."""
        event = Event(
            source=f"graph:{self._config.graph_id}",
            event_type=event_type,
            data=data or {},
        )
        for handler in self._event_handlers:
            try:
                handler(event)
            except Exception:
                logger.exception("Event handler error for %s", event_type)

    def add_node(
        self,
        node_id: str,
        executor: Callable[..., Any],
        *,
        metadata: Optional[Dict[str, Any]] = None,
        timeout_seconds: Optional[float] = None,
        retry_policy: Optional[RetryPolicy] = None,
        max_retries: Optional[int] = None,
        retry_delay_seconds: Optional[float] = None,
        tags: Optional[List[str]] = None,
    ) -> GraphNode:
        """Add a node to the graph.

        Args:
            node_id: Unique identifier for the node.
            executor: Callable that performs the node's work.
            metadata: Optional metadata dictionary.
            timeout_seconds: Per-node timeout override.
            retry_policy: Retry policy override.
            max_retries: Maximum retry attempts override.
            retry_delay_seconds: Delay between retries override.
            tags: Optional tags for categorization.

        Returns:
            The created GraphNode instance.

        Raises:
            ValueError: If a node with the same ID already exists.
        """
        if node_id in self._nodes:
            raise ValueError(f"Node '{node_id}' already exists in the graph")

        node = GraphNode(
            node_id=node_id,
            executor=executor,
            metadata=metadata,
            timeout_seconds=timeout_seconds,
            retry_policy=retry_policy or self._default_retry_policy,
            max_retries=max_retries if max_retries is not None else self._default_max_retries,
            retry_delay_seconds=retry_delay_seconds if retry_delay_seconds is not None else self._default_retry_delay,
            tags=tags,
        )
        self._nodes[node_id] = node
        logger.debug("Added node '%s' to graph '%s'", node_id, self._config.graph_id)
        self._emit_event("node_added", {"node_id": node_id})
        return node

    def remove_node(self, node_id: str) -> None:
        """Remove a node and all its connected edges from the graph.

        Args:
            node_id: The ID of the node to remove.

        Raises:
            KeyError: If the node does not exist.
        """
        if node_id not in self._nodes:
            raise KeyError(f"Node '{node_id}' not found in graph")

        node = self._nodes[node_id]
        for target_id in node.edges_out:
            if target_id in self._nodes:
                self._nodes[target_id].remove_edge_in(node_id)
        for source_id in node.edges_in:
            if source_id in self._nodes:
                self._nodes[source_id].remove_edge_out(node_id)

        del self._nodes[node_id]
        logger.debug("Removed node '%s' from graph '%s'", node_id, self._config.graph_id)
        self._emit_event("node_removed", {"node_id": node_id})

    def add_edge(self, source_id: str, target_id: str) -> None:
        """Add a directed edge between two nodes.

        Args:
            source_id: The source node ID.
            target_id: The target node ID.

        Raises:
            KeyError: If either node does not exist.
            ValueError: If adding the edge would create a cycle.
        """
        if source_id not in self._nodes:
            raise KeyError(f"Source node '{source_id}' not found in graph")
        if target_id not in self._nodes:
            raise KeyError(f"Target node '{target_id}' not found in graph")
        if source_id == target_id:
            raise ValueError("Self-loops are not allowed")

        self._nodes[source_id].add_edge_out(target_id)
        self._nodes[target_id].add_edge_in(source_id)

        if self._has_cycle():
            self._nodes[source_id].remove_edge_out(target_id)
            self._nodes[target_id].remove_edge_in(source_id)
            raise ValueError(
                f"Adding edge '{source_id}' -> '{target_id}' would create a cycle"
            )

        logger.debug("Added edge '%s' -> '%s'", source_id, target_id)
        self._emit_event("edge_added", {"source": source_id, "target": target_id})

    def remove_edge(self, source_id: str, target_id: str) -> None:
        """Remove a directed edge between two nodes.

        Args:
            source_id: The source node ID.
            target_id: The target node ID.
        """
        if source_id in self._nodes:
            self._nodes[source_id].remove_edge_out(target_id)
        if target_id in self._nodes:
            self._nodes[target_id].remove_edge_in(source_id)
        self._emit_event("edge_removed", {"source": source_id, "target": target_id})

    def get_node(self, node_id: str) -> GraphNode:
        """Retrieve a node by its ID.

        Args:
            node_id: The node ID to look up.

        Returns:
            The GraphNode instance.

        Raises:
            KeyError: If the node does not exist.
        """
        if node_id not in self._nodes:
            raise KeyError(f"Node '{node_id}' not found in graph")
        return self._nodes[node_id]

    def get_all_nodes(self) -> Dict[str, GraphNode]:
        """Return a copy of all nodes in the graph."""
        return dict(self._nodes)

    def get_root_nodes(self) -> List[str]:
        """Return node IDs with no incoming edges (entry points)."""
        return [nid for nid, node in self._nodes.items() if not node.edges_in]

    def get_leaf_nodes(self) -> List[str]:
        """Return node IDs with no outgoing edges (exit points)."""
        return [nid for nid, node in self._nodes.items() if not node.edges_out]

    def get_downstream(self, node_id: str) -> Set[str]:
        """Return all nodes reachable downstream from the given node."""
        if node_id not in self._nodes:
            raise KeyError(f"Node '{node_id}' not found in graph")
        visited: Set[str] = set()
        queue = deque([node_id])
        while queue:
            current = queue.popleft()
            for neighbor in self._nodes[current].edges_out:
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)
        return visited

    def get_upstream(self, node_id: str) -> Set[str]:
        """Return all nodes upstream from the given node."""
        if node_id not in self._nodes:
            raise KeyError(f"Node '{node_id}' not found in graph")
        visited: Set[str] = set()
        queue = deque([node_id])
        while queue:
            current = queue.popleft()
            for neighbor in self._nodes[current].edges_in:
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)
        return visited

    def reset(self) -> None:
        """Reset all nodes to pending status and clear execution state."""
        for node in self._nodes.values():
            node.reset()
        self._execution_trace.clear()
        self._execution_result = None
        self._cancelled = False
        logger.debug("Graph '%s' reset", self._config.graph_id)

    def cancel(self) -> None:
        """Request cancellation of the current execution."""
        self._cancelled = True
        self._emit_event("execution_cancelled", {"graph_id": self._config.graph_id})
        logger.info("Execution cancelled for graph '%s'", self._config.graph_id)

    def _has_cycle(self) -> bool:
        """Detect cycles using Kahn's algorithm (BFS-based topological sort)."""
        in_degree: Dict[str, int] = {nid: len(node.edges_in) for nid, node in self._nodes.items()}
        queue = deque(nid for nid, deg in in_degree.items() if deg == 0)
        visited_count = 0
        while queue:
            current = queue.popleft()
            visited_count += 1
            for neighbor in self._nodes[current].edges_out:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)
        return visited_count != len(self._nodes)

    def topological_sort(self) -> List[str]:
        """Return node IDs in topological order.

        Returns:
            List of node IDs in a valid execution order.

        Raises:
            DAGValidationError: If the graph contains a cycle.
        """
        in_degree: Dict[str, int] = {nid: len(node.edges_in) for nid, node in self._nodes.items()}
        queue = deque(nid for nid, deg in in_degree.items() if deg == 0)
        order: List[str] = []
        while queue:
            current = queue.popleft()
            order.append(current)
            for neighbor in self._nodes[current].edges_out:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)
        if len(order) != len(self._nodes):
            missing = set(self._nodes.keys()) - set(order)
            raise DAGValidationError(
                "Graph contains a cycle",
                details={"cycle_nodes": list(missing)},
            )
        return order

    def get_execution_levels(self) -> List[List[str]]:
        """Compute parallel execution levels for the DAG.

        Returns:
            A list of levels where each level contains node IDs that can
            execute concurrently.
        """
        in_degree: Dict[str, int] = {nid: len(node.edges_in) for nid, node in self._nodes.items()}
        levels: List[List[str]] = []
        remaining = set(self._nodes.keys())
        while remaining:
            current_level = [nid for nid in remaining if in_degree.get(nid, 0) == 0]
            if not current_level:
                raise DAGValidationError("Cannot compute execution levels; cycle detected")
            levels.append(sorted(current_level))
            for nid in current_level:
                remaining.discard(nid)
                for neighbor in self._nodes[nid].edges_out:
                    if neighbor in in_degree:
                        in_degree[neighbor] -= 1
        return levels

    def validate(self) -> List[str]:
        """Validate the graph structure and return any issues found.

        Returns:
            List of validation error messages. Empty if valid.
        """
        issues: List[str] = []
        if not self._nodes:
            issues.append("Graph has no nodes")
            return issues
        try:
            self.topological_sort()
        except DAGValidationError as exc:
            issues.append(str(exc))
        root_nodes = self.get_root_nodes()
        if not root_nodes:
            issues.append("Graph has no root nodes (no entry points)")
        leaf_nodes = self.get_leaf_nodes()
        if not leaf_nodes:
            issues.append("Graph has no leaf nodes (no exit points)")
        for nid, node in self._nodes.items():
            if node.executor is None:
                issues.append(f"Node '{nid}' has no executor")
        return issues

    async def _execute_node_with_timeout(
        self,
        node: GraphNode,
        input_data: Dict[str, Any],
        timeout: float,
    ) -> Dict[str, Any]:
        """Execute a node with timeout enforcement."""
        try:
            result = await asyncio.wait_for(
                self._run_node_executor(node, input_data),
                timeout=timeout,
            )
            return result
        except asyncio.TimeoutError:
            raise NodeTimeoutError(node.node_id, timeout)

    async def _run_node_executor(
        self,
        node: GraphNode,
        input_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Invoke the node executor, handling both sync and async callables."""
        executor = node.executor
        if asyncio.iscoroutinefunction(executor):
            result = await executor(input_data)
        else:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(None, executor, input_data)
        if not isinstance(result, dict):
            result = {"result": result}
        return result

    def _compute_retry_delay(self, policy: RetryPolicy, attempt: int, base_delay: float) -> float:
        """Compute the delay before the next retry attempt."""
        if policy == RetryPolicy.FIXED:
            return base_delay
        elif policy == RetryPolicy.EXPONENTIAL:
            return base_delay * (2 ** attempt)
        elif policy == RetryPolicy.LINEAR:
            return base_delay * (attempt + 1)
        return 0.0

    async def _execute_node(
        self,
        node: GraphNode,
        input_data: Dict[str, Any],
        node_timeout: float,
    ) -> NodeExecutionRecord:
        """Execute a single node with retry logic and timeout."""
        record = NodeExecutionRecord(node_id=node.node_id, input_data=input_data)
        record.mark_running()
        node.status = GraphNodeStatus.RUNNING

        max_attempts = 1 + (node.max_retries if node.retry_policy != RetryPolicy.NONE else 0)
        last_error: Optional[str] = None

        for attempt in range(max_attempts):
            if self._cancelled:
                record.mark_skipped()
                node.status = GraphNodeStatus.SKIPPED
                return record

            record.retry_count = attempt
            try:
                timeout = node.timeout_seconds or node_timeout
                output = await self._execute_node_with_timeout(node, input_data, timeout)
                record.mark_completed(output)
                node.status = GraphNodeStatus.COMPLETED
                return record
            except NodeTimeoutError as exc:
                last_error = str(exc)
                record.timeout_triggered = True
                logger.warning(
                    "Node '%s' timed out (attempt %d/%d)",
                    node.node_id, attempt + 1, max_attempts,
                )
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "Node '%s' failed (attempt %d/%d): %s",
                    node.node_id, attempt + 1, max_attempts, last_error,
                )

            if attempt < max_attempts - 1:
                delay = self._compute_retry_delay(
                    node.retry_policy, attempt, node.retry_delay_seconds
                )
                if delay > 0:
                    await asyncio.sleep(delay)

        record.mark_failed(last_error or "Unknown error")
        node.status = GraphNodeStatus.FAILED
        return record

    def _resolve_inputs(
        self,
        node_id: str,
        completed_outputs: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Merge outputs from all upstream nodes into a single input dict."""
        merged: Dict[str, Any] = {"_node_id": node_id, "_graph_id": self._config.graph_id}
        node = self._nodes[node_id]
        for source_id in node.edges_in:
            if source_id in completed_outputs:
                source_output = completed_outputs[source_id]
                for key, value in source_output.items():
                    if key.startswith("_"):
                        continue
                    merge_key = f"{source_id}.{key}"
                    merged[merge_key] = value
                    merged[key] = value
        return merged

    async def _execute_sequential(
        self,
        input_data: Dict[str, Any],
        graph_timeout: float,
    ) -> GraphExecutionResult:
        """Execute the graph in strict topological order (one node at a time)."""
        order = self.topological_sort()
        result = GraphExecutionResult(graph_id=self._config.graph_id, success=True)
        completed_outputs: Dict[str, Dict[str, Any]] = {}
        graph_start = time.monotonic()

        for node_id in order:
            if self._cancelled:
                break
            elapsed = (time.monotonic() - graph_start) * 1000
            if elapsed >= graph_timeout * 1000:
                result.errors.append(
                    f"Graph timeout after {graph_timeout}s at node '{node_id}'"
                )
                result.success = False
                break

            node = self._nodes[node_id]
            node_input = self._resolve_inputs(node_id, completed_outputs)
            if not node_input or len(node_input) == 2:
                node_input.update(input_data)

            remaining_timeout = max(0.1, graph_timeout - (time.monotonic() - graph_start))
            record = await self._execute_node(node, node_input, remaining_timeout)
            result.node_records[node_id] = record
            result.execution_order.append(node_id)
            result.total_retries += record.retry_count

            if record.status == GraphNodeStatus.COMPLETED:
                completed_outputs[node_id] = record.output_data
                result.output_data.update(record.output_data)
            elif record.status == GraphNodeStatus.FAILED:
                result.errors.append(f"Node '{node_id}' failed: {record.error}")
                result.success = False
                break

        result.total_nodes_executed = len(result.node_records)
        result.total_duration_ms = (time.monotonic() - graph_start) * 1000
        return result

    async def _execute_parallel(
        self,
        input_data: Dict[str, Any],
        graph_timeout: float,
    ) -> GraphExecutionResult:
        """Execute the graph with parallel execution of independent nodes."""
        levels = self.get_execution_levels()
        result = GraphExecutionResult(graph_id=self._config.graph_id, success=True)
        completed_outputs: Dict[str, Dict[str, Any]] = {}
        graph_start = time.monotonic()

        for level in levels:
            if self._cancelled:
                break
            elapsed = (time.monotonic() - graph_start) * 1000
            if elapsed >= graph_timeout * 1000:
                result.errors.append("Graph timeout exceeded during parallel execution")
                result.success = False
                break

            remaining_timeout = max(0.1, graph_timeout - (time.monotonic() - graph_start))
            tasks: Dict[str, asyncio.Task[NodeExecutionRecord]] = {}
            for node_id in level:
                node = self._nodes[node_id]
                node_input = self._resolve_inputs(node_id, completed_outputs)
                if not node_input or len(node_input) == 2:
                    node_input.update(input_data)
                task = asyncio.create_task(
                    self._execute_node(node, node_input, remaining_timeout),
                    name=f"node:{node_id}",
                )
                tasks[node_id] = task

            node_results = await asyncio.gather(
                *tasks.values(), return_exceptions=True
            )
            for node_id, result_or_exc in zip(tasks.keys(), node_results):
                if isinstance(result_or_exc, Exception):
                    record = NodeExecutionRecord(node_id=node_id)
                    record.mark_failed(str(result_or_exc))
                    result.node_records[node_id] = record
                    result.errors.append(f"Node '{node_id}' exception: {result_or_exc}")
                    result.success = False
                else:
                    result.node_records[node_id] = result_or_exc
                    result.execution_order.append(node_id)
                    result.total_retries += result_or_exc.retry_count
                    if result_or_exc.status == GraphNodeStatus.COMPLETED:
                        completed_outputs[node_id] = result_or_exc.output_data
                        result.output_data.update(result_or_exc.output_data)
                    elif result_or_exc.status == GraphNodeStatus.FAILED:
                        result.errors.append(f"Node '{node_id}' failed: {result_or_exc.error}")
                        result.success = False

        result.total_nodes_executed = len(result.node_records)
        result.total_duration_ms = (time.monotonic() - graph_start) * 1000
        return result

    async def execute(
        self,
        input_data: Optional[Dict[str, Any]] = None,
        *,
        execution_mode: Optional[ExecutionMode] = None,
    ) -> GraphExecutionResult:
        """Execute the entire graph.

        Args:
            input_data: Initial input data to pass to root nodes.
            execution_mode: Override the execution mode for this run.

        Returns:
            A GraphExecutionResult with outputs, timing, and error info.

        Raises:
            DAGValidationError: If the graph structure is invalid before execution.
        """
        issues = self.validate()
        if issues:
            raise DAGValidationError(
                "Graph validation failed",
                details={"issues": issues},
            )

        self.reset()
        input_data = input_data or {}
        mode = execution_mode or self._execution_mode
        graph_timeout = self._config.graph_timeout_seconds

        logger.info(
            "Executing graph '%s' (mode=%s, nodes=%d, timeout=%ds)",
            self._config.graph_id, mode.value, self.node_count, graph_timeout,
        )
        self._emit_event("execution_started", {
            "graph_id": self._config.graph_id,
            "mode": mode.value,
            "node_count": self.node_count,
        })

        graph_start = time.monotonic()
        try:
            if mode == ExecutionMode.SEQUENTIAL:
                result = await asyncio.wait_for(
                    self._execute_sequential(input_data, graph_timeout),
                    timeout=graph_timeout,
                )
            elif mode == ExecutionMode.PARALLEL:
                result = await asyncio.wait_for(
                    self._execute_parallel(input_data, graph_timeout),
                    timeout=graph_timeout,
                )
            elif mode == ExecutionMode.ADAPTIVE:
                levels = self.get_execution_levels()
                has_parallelism = any(len(level) > 1 for level in levels)
                if has_parallelism:
                    result = await asyncio.wait_for(
                        self._execute_parallel(input_data, graph_timeout),
                        timeout=graph_timeout,
                    )
                else:
                    result = await asyncio.wait_for(
                        self._execute_sequential(input_data, graph_timeout),
                        timeout=graph_timeout,
                    )
            else:
                raise ValueError(f"Unknown execution mode: {mode}")
        except asyncio.TimeoutError:
            result = GraphExecutionResult(
                graph_id=self._config.graph_id,
                success=False,
                errors=[f"Graph-level timeout after {graph_timeout}s"],
                total_duration_ms=(time.monotonic() - graph_start) * 1000,
            )
        except Exception as exc:
            result = GraphExecutionResult(
                graph_id=self._config.graph_id,
                success=False,
                errors=[f"Unexpected error: {exc}"],
                total_duration_ms=(time.monotonic() - graph_start) * 1000,
            )
            logger.exception("Graph execution failed")

        self._execution_trace = [r.to_dict() for r in result.node_records.values()]
        self._execution_result = result

        status = "completed" if result.success else "failed"
        self._emit_event("execution_finished", {
            "graph_id": self._config.graph_id,
            "status": status,
            "duration_ms": result.total_duration_ms,
            "nodes_executed": result.total_nodes_executed,
        })

        logger.info(
            "Graph '%s' %s (%.1fms, %d nodes)",
            self._config.graph_id, status, result.total_duration_ms, result.total_nodes_executed,
        )
        return result

    async def execute_node(
        self,
        node_id: str,
        input_data: Optional[Dict[str, Any]] = None,
    ) -> NodeExecutionRecord:
        """Execute a single node in isolation (useful for debugging).

        Args:
            node_id: The node to execute.
            input_data: Input data for the node.

        Returns:
            The execution record for the node.
        """
        node = self.get_node(node_id)
        input_data = input_data or {}
        timeout = node.timeout_seconds or self._config.node_timeout_seconds
        return await self._execute_node(node, input_data, timeout)

    def subgraph(self, node_ids: List[str]) -> "GraphEngine":
        """Extract a subgraph containing only the specified nodes and their internal edges.

        Args:
            node_ids: The IDs of nodes to include.

        Returns:
            A new GraphEngine containing only the specified subgraph.
        """
        sub = GraphEngine(
            config=GraphConfig(
                graph_id=f"{self._config.graph_id}-sub",
                name=f"{self._config.name} Subgraph",
                node_timeout_seconds=self._config.node_timeout_seconds,
                graph_timeout_seconds=self._config.graph_timeout_seconds,
            ),
        )
        for nid in node_ids:
            if nid not in self._nodes:
                raise KeyError(f"Node '{nid}' not found in graph")
            node = self._nodes[nid]
            sub.add_node(
                nid,
                node.executor,
                metadata=node.metadata,
                timeout_seconds=node.timeout_seconds,
                retry_policy=node.retry_policy,
                max_retries=node.max_retries,
                tags=node.tags,
            )
        for nid in node_ids:
            node = self._nodes[nid]
            for target_id in node.edges_out:
                if target_id in node_ids:
                    sub.add_edge(nid, target_id)
        return sub

    def clone(self) -> "GraphEngine":
        """Create a deep copy of the graph.

        Returns:
            A new GraphEngine with the same structure and configuration.
        """
        cloned = GraphEngine(
            config=GraphConfig(
                graph_id=f"{self._config.graph_id}-clone",
                name=self._config.name,
                description=self._config.description,
                max_concurrent_nodes=self._config.max_concurrent_nodes,
                node_timeout_seconds=self._config.node_timeout_seconds,
                graph_timeout_seconds=self._config.graph_timeout_seconds,
                retry_policy=self._config.retry_policy,
            ),
            execution_mode=self._execution_mode,
            default_retry_policy=self._default_retry_policy,
            default_max_retries=self._default_max_retries,
            default_retry_delay=self._default_retry_delay,
        )
        for nid, node in self._nodes.items():
            cloned.add_node(
                nid,
                node.executor,
                metadata=dict(node.metadata),
                timeout_seconds=node.timeout_seconds,
                retry_policy=node.retry_policy,
                max_retries=node.max_retries,
                retry_delay_seconds=node.retry_delay_seconds,
                tags=list(node.tags),
            )
        for nid, node in self._nodes.items():
            for target_id in node.edges_out:
                cloned.add_edge(nid, target_id)
        return cloned

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the graph structure to a dictionary."""
        nodes_dict = {}
        for nid, node in self._nodes.items():
            nodes_dict[nid] = {
                "metadata": node.metadata,
                "timeout_seconds": node.timeout_seconds,
                "retry_policy": node.retry_policy.value,
                "max_retries": node.max_retries,
                "tags": node.tags,
                "edges_out": node.edges_out,
                "edges_in": node.edges_in,
            }
        return {
            "graph_id": self._config.graph_id,
            "name": self._config.name,
            "description": self._config.description,
            "nodes": nodes_dict,
            "execution_mode": self._execution_mode.value,
        }

    def __repr__(self) -> str:
        return (
            f"GraphEngine(id={self._config.graph_id!r}, "
            f"nodes={self.node_count}, mode={self._execution_mode.value})"
        )

    def __len__(self) -> int:
        return self.node_count

    def __contains__(self, node_id: str) -> bool:
        return node_id in self._nodes
