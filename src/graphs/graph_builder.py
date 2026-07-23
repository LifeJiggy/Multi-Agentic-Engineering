"""Graph builder with fluent API for programmatic graph construction.

Provides a chainable builder interface for constructing graph structures
without managing individual node and edge operations. Includes validation,
DSL export, and integration with the GraphEngine.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

from .dsl import GraphDSLParser, DSLGraphDefinition, DSLNodeDefinition, DSLEdgeDefinition
from .engine import (
    GraphEngine,
    GraphNode,
    ExecutionMode,
    RetryPolicy,
)
from .validator import GraphValidator, ValidationResult

logger = logging.getLogger(__name__)


@dataclass
class BuilderNodeConfig:
    """Configuration for a node added via the builder."""

    node_id: str
    node_type: str = "generic"
    executor: Optional[Callable[..., Any]] = None
    executor_name: Optional[str] = None
    parameters: Dict[str, Any] = field(default_factory=dict)
    timeout_seconds: Optional[float] = None
    retry_policy: Optional[RetryPolicy] = None
    max_retries: Optional[int] = None
    retry_delay_seconds: Optional[float] = None
    tags: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    depends_on: List[str] = field(default_factory=list)

    def to_dsl_node(self) -> DSLNodeDefinition:
        """Convert to a DSL node definition."""
        return DSLNodeDefinition(
            node_id=self.node_id,
            node_type=self.node_type,
            executor=self.executor_name,
            parameters=self.parameters,
            timeout_seconds=self.timeout_seconds,
            retry_policy=self.retry_policy.value if self.retry_policy else None,
            max_retries=self.max_retries,
            metadata=self.metadata,
            tags=self.tags,
            depends_on=self.depends_on,
        )


@dataclass
class BuilderEdgeConfig:
    """Configuration for an edge added via the builder."""

    source: str
    target: str
    condition: Optional[str] = None
    label: Optional[str] = None

    def to_dsl_edge(self) -> DSLEdgeDefinition:
        """Convert to a DSL edge definition."""
        return DSLEdgeDefinition(
            source=self.source,
            target=self.target,
            condition=self.condition,
            label=self.label,
        )


@dataclass
class BuilderValidationResult:
    """Result of builder validation."""

    is_valid: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    node_count: int = 0
    edge_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the result."""
        return {
            "is_valid": self.is_valid,
            "errors": self.errors,
            "warnings": self.warnings,
            "node_count": self.node_count,
            "edge_count": self.edge_count,
        }


class GraphBuilder:
    """Fluent API for constructing graphs programmatically.

    Supports chainable method calls for adding nodes, wiring edges,
    configuring execution, and exporting to DSL or GraphEngine.

    Example:
        >>> graph = (
        ...     GraphBuilder("my-pipeline", name="Data Pipeline")
        ...     .add_node("fetch", fetch_executor, node_type="tool")
        ...     .add_node("process", process_executor, node_type="agent")
        ...     .add_node("output", output_executor, node_type="transform")
        ...     .edge("fetch", "process")
        ...     .edge("process", "output")
        ...     .execution_mode(ExecutionMode.PARALLEL)
        ...     .validate()
        ... )
        >>> engine = graph.build()
        >>> result = await engine.execute({"input": "data"})
    """

    def __init__(
        self,
        graph_id: Optional[str] = None,
        *,
        name: Optional[str] = None,
        description: str = "",
        version: str = "1.0",
    ) -> None:
        self._graph_id = graph_id or f"graph-{uuid.uuid4().hex[:8]}"
        self._name = name or "Unnamed Graph"
        self._description = description
        self._version = version
        self._nodes: Dict[str, BuilderNodeConfig] = {}
        self._edges: List[BuilderEdgeConfig] = []
        self._variables: Dict[str, Any] = {}
        self._metadata: Dict[str, Any] = {}
        self._config: Dict[str, Any] = {}
        self._execution_mode: ExecutionMode = ExecutionMode.PARALLEL
        self._default_retry_policy: RetryPolicy = RetryPolicy.NONE
        self._default_max_retries: int = 3
        self._default_retry_delay: float = 1.0
        self._node_timeout: Optional[float] = None
        self._graph_timeout: Optional[float] = None
        self._max_concurrent: int = 8
        self._validation_result: Optional[BuilderValidationResult] = None
        self._build_history: List[str] = []

    @property
    def graph_id(self) -> str:
        """Return the graph ID."""
        return self._graph_id

    @property
    def name(self) -> str:
        """Return the graph name."""
        return self._name

    @property
    def node_count(self) -> int:
        """Return the number of nodes."""
        return len(self._nodes)

    @property
    def edge_count(self) -> int:
        """Return the number of edges."""
        return len(self._edges)

    @property
    def nodes(self) -> Dict[str, BuilderNodeConfig]:
        """Return a copy of all node configurations."""
        return dict(self._nodes)

    @property
    def edges(self) -> List[BuilderEdgeConfig]:
        """Return a copy of all edge configurations."""
        return list(self._edges)

    def add_node(
        self,
        node_id: str,
        executor: Optional[Callable[..., Any]] = None,
        *,
        node_type: str = "generic",
        executor_name: Optional[str] = None,
        parameters: Optional[Dict[str, Any]] = None,
        timeout_seconds: Optional[float] = None,
        retry_policy: Optional[RetryPolicy] = None,
        max_retries: Optional[int] = None,
        retry_delay_seconds: Optional[float] = None,
        tags: Optional[List[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> GraphBuilder:
        """Add a node to the graph.

        Args:
            node_id: Unique node identifier.
            executor: Callable executor for the node.
            node_type: Node type (agent, tool, condition, merge, transform).
            executor_name: Name for DSL export (used when executor is not serializable).
            parameters: Node parameters.
            timeout_seconds: Per-node timeout override.
            retry_policy: Retry policy override.
            max_retries: Maximum retry attempts.
            retry_delay_seconds: Delay between retries.
            tags: Tags for categorization.
            metadata: Arbitrary metadata.

        Returns:
            self for method chaining.

        Raises:
            ValueError: If node_id already exists.
        """
        if node_id in self._nodes:
            raise ValueError(f"Node '{node_id}' already exists in the builder")

        config = BuilderNodeConfig(
            node_id=node_id,
            node_type=node_type,
            executor=executor,
            executor_name=executor_name or node_id,
            parameters=parameters or {},
            timeout_seconds=timeout_seconds,
            retry_policy=retry_policy,
            max_retries=max_retries,
            retry_delay_seconds=retry_delay_seconds,
            tags=tags or [],
            metadata=metadata or {},
        )
        self._nodes[node_id] = config
        self._build_history.append(f"add_node({node_id!r})")
        logger.debug("Builder: added node '%s' (type=%s)", node_id, node_type)
        return self

    def add_agent(
        self,
        node_id: str,
        executor: Callable[..., Any],
        *,
        agent_id: str = "",
        task_template: str = "{input}",
        timeout_seconds: float = 120.0,
        max_retries: int = 2,
        **kwargs: Any,
    ) -> GraphBuilder:
        """Convenience method to add an agent node.

        Args:
            node_id: Unique node identifier.
            executor: Agent executor callable.
            agent_id: Agent identifier for tracking.
            task_template: Task format template.
            timeout_seconds: Execution timeout.
            max_retries: Maximum retry attempts.
            **kwargs: Additional keyword arguments for add_node.

        Returns:
            self for method chaining.
        """
        params = {
            "agent_id": agent_id,
            "task_template": task_template,
            **kwargs.pop("parameters", {}),
        }
        return self.add_node(
            node_id,
            executor,
            node_type="agent",
            parameters=params,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            **kwargs,
        )

    def add_tool(
        self,
        node_id: str,
        executor: Callable[..., Any],
        *,
        tool_id: str = "",
        input_mapping: Optional[Dict[str, str]] = None,
        static_params: Optional[Dict[str, Any]] = None,
        timeout_seconds: float = 30.0,
        max_retries: int = 3,
        **kwargs: Any,
    ) -> GraphBuilder:
        """Convenience method to add a tool node.

        Args:
            node_id: Unique node identifier.
            executor: Tool executor callable.
            tool_id: Tool identifier for tracking.
            input_mapping: Input key mapping.
            static_params: Fixed parameters.
            timeout_seconds: Execution timeout.
            max_retries: Maximum retry attempts.

        Returns:
            self for method chaining.
        """
        params = {
            "tool_id": tool_id,
            "input_mapping": input_mapping or {},
            "static_params": static_params or {},
            **kwargs.pop("parameters", {}),
        }
        return self.add_node(
            node_id,
            executor,
            node_type="tool",
            parameters=params,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            **kwargs,
        )

    def add_condition(
        self,
        node_id: str,
        executor: Optional[Callable[..., Any]] = None,
        *,
        branches: Optional[List[Dict[str, Any]]] = None,
        default_target: Optional[str] = None,
        **kwargs: Any,
    ) -> GraphBuilder:
        """Convenience method to add a condition node.

        Args:
            node_id: Unique node identifier.
            executor: Optional condition evaluator.
            branches: List of branch definitions.
            default_target: Default branch target.

        Returns:
            self for method chaining.
        """
        params = {
            "branches": branches or [],
            "default_target": default_target,
            **kwargs.pop("parameters", {}),
        }
        return self.add_node(
            node_id,
            executor,
            node_type="condition",
            parameters=params,
            **kwargs,
        )

    def add_merge(
        self,
        node_id: str,
        executor: Optional[Callable[..., Any]] = None,
        *,
        strategy: str = "merge_dict",
        wait_for_all: bool = True,
        **kwargs: Any,
    ) -> GraphBuilder:
        """Convenience method to add a merge node.

        Args:
            node_id: Unique node identifier.
            executor: Optional merge executor.
            strategy: Merge strategy name.
            wait_for_all: Whether to wait for all inputs.

        Returns:
            self for method chaining.
        """
        params = {
            "strategy": strategy,
            "wait_for_all": wait_for_all,
            **kwargs.pop("parameters", {}),
        }
        return self.add_node(
            node_id,
            executor,
            node_type="merge",
            parameters=params,
            **kwargs,
        )

    def add_transform(
        self,
        node_id: str,
        executor: Optional[Callable[..., Any]] = None,
        *,
        steps: Optional[List[Dict[str, Any]]] = None,
        **kwargs: Any,
    ) -> GraphBuilder:
        """Convenience method to add a transform node.

        Args:
            node_id: Unique node identifier.
            executor: Optional transform executor.
            steps: List of transform step definitions.

        Returns:
            self for method chaining.
        """
        params = {
            "steps": steps or [],
            **kwargs.pop("parameters", {}),
        }
        return self.add_node(
            node_id,
            executor,
            node_type="transform",
            parameters=params,
            **kwargs,
        )

    def remove_node(self, node_id: str) -> GraphBuilder:
        """Remove a node and all connected edges.

        Args:
            node_id: The node to remove.

        Returns:
            self for method chaining.

        Raises:
            KeyError: If the node does not exist.
        """
        if node_id not in self._nodes:
            raise KeyError(f"Node '{node_id}' not found in builder")

        del self._nodes[node_id]
        self._edges = [
            e for e in self._edges
            if e.source != node_id and e.target != node_id
        ]
        self._build_history.append(f"remove_node({node_id!r})")
        logger.debug("Builder: removed node '%s'", node_id)
        return self

    def edge(
        self,
        source: str,
        target: str,
        *,
        condition: Optional[str] = None,
        label: Optional[str] = None,
    ) -> GraphBuilder:
        """Add a directed edge between two nodes.

        Args:
            source: Source node ID.
            target: Target node ID.
            condition: Optional condition expression.
            label: Optional edge label.

        Returns:
            self for method chaining.

        Raises:
            KeyError: If source or target node does not exist.
        """
        if source not in self._nodes:
            raise KeyError(f"Source node '{source}' not found in builder")
        if target not in self._nodes:
            raise KeyError(f"Target node '{target}' not found in builder")
        if source == target:
            raise ValueError("Self-loops are not allowed")

        for existing in self._edges:
            if existing.source == source and existing.target == target:
                logger.warning(
                    "Edge '%s' -> '%s' already exists, skipping",
                    source, target,
                )
                return self

        self._edges.append(BuilderEdgeConfig(
            source=source,
            target=target,
            condition=condition,
            label=label,
        ))
        self._build_history.append(f"edge({source!r}, {target!r})")
        logger.debug("Builder: added edge '%s' -> '%s'", source, target)
        return self

    def edges_from(self, source: str, targets: List[str], **kwargs: Any) -> GraphBuilder:
        """Add multiple edges from a single source node.

        Args:
            source: Source node ID.
            targets: List of target node IDs.

        Returns:
            self for method chaining.
        """
        for target in targets:
            self.edge(source, target, **kwargs)
        return self

    def edges_to(self, sources: List[str], target: str, **kwargs: Any) -> GraphBuilder:
        """Add multiple edges to a single target node.

        Args:
            sources: List of source node IDs.
            target: Target node ID.

        Returns:
            self for method chaining.
        """
        for source in sources:
            self.edge(source, target, **kwargs)
        return self

    def chain(self, *node_ids: str) -> GraphBuilder:
        """Create a linear chain of edges between nodes.

        Args:
            node_ids: Ordered sequence of node IDs to connect.

        Returns:
            self for method chaining.
        """
        for i in range(len(node_ids) - 1):
            self.edge(node_ids[i], node_ids[i + 1])
        return self

    def depends_on(self, node_id: str, *upstream_ids: str) -> GraphBuilder:
        """Declare that a node depends on upstream nodes (adds edges).

        Args:
            node_id: The downstream node.
            *upstream_ids: Upstream node IDs.

        Returns:
            self for method chaining.
        """
        for upstream_id in upstream_ids:
            self.edge(upstream_id, node_id)
        return self

    def execution_mode(self, mode: ExecutionMode) -> GraphBuilder:
        """Set the execution mode.

        Args:
            mode: The execution mode to use.

        Returns:
            self for method chaining.
        """
        self._execution_mode = mode
        return self

    def sequential(self) -> GraphBuilder:
        """Set sequential execution mode.

        Returns:
            self for method chaining.
        """
        self._execution_mode = ExecutionMode.SEQUENTIAL
        return self

    def parallel(self) -> GraphBuilder:
        """Set parallel execution mode.

        Returns:
            self for method chaining.
        """
        self._execution_mode = ExecutionMode.PARALLEL
        return self

    def adaptive(self) -> GraphBuilder:
        """Set adaptive execution mode.

        Returns:
            self for method chaining.
        """
        self._execution_mode = ExecutionMode.ADAPTIVE
        return self

    def retry_policy(
        self,
        policy: RetryPolicy,
        *,
        max_retries: int = 3,
        delay: float = 1.0,
    ) -> GraphBuilder:
        """Set the default retry policy for all nodes.

        Args:
            policy: Retry policy type.
            max_retries: Maximum retry attempts.
            delay: Base delay between retries.

        Returns:
            self for method chaining.
        """
        self._default_retry_policy = policy
        self._default_max_retries = max_retries
        self._default_retry_delay = delay
        return self

    def timeouts(
        self,
        *,
        node_timeout: Optional[float] = None,
        graph_timeout: Optional[float] = None,
    ) -> GraphBuilder:
        """Set timeout configuration.

        Args:
            node_timeout: Default timeout per node in seconds.
            graph_timeout: Total graph timeout in seconds.

        Returns:
            self for method chaining.
        """
        if node_timeout is not None:
            self._node_timeout = node_timeout
        if graph_timeout is not None:
            self._graph_timeout = graph_timeout
        return self

    def concurrency(self, max_concurrent: int) -> GraphBuilder:
        """Set maximum concurrent node execution.

        Args:
            max_concurrent: Maximum number of parallel nodes.

        Returns:
            self for method chaining.
        """
        self._max_concurrent = max_concurrent
        return self

    def variable(self, name: str, value: Any) -> GraphBuilder:
        """Set a DSL variable for interpolation.

        Args:
            name: Variable name.
            value: Variable value.

        Returns:
            self for method chaining.
        """
        self._variables[name] = value
        return self

    def variables(self, vars_dict: Dict[str, Any]) -> GraphBuilder:
        """Set multiple DSL variables.

        Args:
            vars_dict: Dictionary of variable name-value pairs.

        Returns:
            self for method chaining.
        """
        self._variables.update(vars_dict)
        return self

    def metadata(self, key: str, value: Any) -> GraphBuilder:
        """Set a metadata entry.

        Args:
            key: Metadata key.
            value: Metadata value.

        Returns:
            self for method chaining.
        """
        self._metadata[key] = value
        return self

    def config(self, key: str, value: Any) -> GraphBuilder:
        """Set a configuration entry.

        Args:
            key: Config key.
            value: Config value.

        Returns:
            self for method chaining.
        """
        self._config[key] = value
        return self

    def validate(self) -> GraphBuilder:
        """Validate the current graph structure.

        Checks for:
        - Missing nodes referenced by edges
        - Cycles in the graph
        - Missing root nodes (entry points)
        - Missing leaf nodes (exit points)

        Returns:
            self for method chaining.

        Raises:
            ValueError: If validation fails in strict mode.
        """
        errors: List[str] = []
        warnings: List[str] = []
        node_ids = set(self._nodes.keys())

        edge_sources = set()
        edge_targets = set()
        for edge in self._edges:
            if edge.source not in node_ids:
                errors.append(f"Edge references unknown source node '{edge.source}'")
            if edge.target not in node_ids:
                errors.append(f"Edge references unknown target node '{edge.target}'")
            if edge.source == edge.target:
                errors.append(f"Self-loop detected on node '{edge.source}'")
            edge_sources.add(edge.source)
            edge_targets.add(edge.target)

        if not self._nodes:
            errors.append("Graph has no nodes")

        root_nodes = node_ids - edge_targets
        if not root_nodes and self._nodes:
            errors.append("Graph has no root nodes (possible cycle)")

        leaf_nodes = node_ids - edge_sources
        if not leaf_nodes and self._nodes:
            warnings.append("Graph has no leaf nodes (all nodes have outgoing edges)")

        if errors:
            cycles = self._detect_cycles()
            for cycle in cycles:
                errors.append(f"Cycle detected: {' -> '.join(cycle)} -> {cycle[0]}")

        self._validation_result = BuilderValidationResult(
            is_valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            node_count=len(self._nodes),
            edge_count=len(self._edges),
        )

        self._build_history.append("validate()")
        logger.info(
            "Builder validation: %s (errors=%d, warnings=%d)",
            "valid" if self._validation_result.is_valid else "invalid",
            len(errors),
            len(warnings),
        )

        if errors:
            raise ValueError(
                f"Graph validation failed with {len(errors)} error(s): "
                + "; ".join(errors)
            )

        return self

    def _detect_cycles(self) -> List[List[str]]:
        """Detect cycles using DFS."""
        adjacency: Dict[str, List[str]] = {
            nid: [] for nid in self._nodes
        }
        for edge in self._edges:
            if edge.source in adjacency:
                adjacency[edge.source].append(edge.target)

        WHITE, GRAY, BLACK = 0, 1, 2
        color: Dict[str, int] = {nid: WHITE for nid in self._nodes}
        parent: Dict[str, Optional[str]] = {nid: None for nid in self._nodes}
        cycles: List[List[str]] = []

        def dfs(node_id: str) -> None:
            color[node_id] = GRAY
            for neighbor in adjacency.get(node_id, []):
                if color.get(neighbor) == GRAY:
                    cycle = [neighbor, node_id]
                    current = node_id
                    while parent.get(current) is not None and parent[current] != neighbor:
                        current = parent[current]  # type: ignore[assignment]
                        cycle.append(current)
                    cycle.reverse()
                    cycles.append(cycle)
                elif color.get(neighbor) == WHITE:
                    parent[neighbor] = node_id
                    dfs(neighbor)
            color[node_id] = BLACK

        for nid in self._nodes:
            if color.get(nid) == WHITE:
                dfs(nid)

        return cycles

    def build(self) -> GraphEngine:
        """Build a GraphEngine from the current configuration.

        Returns:
            A configured GraphEngine ready for execution.

        Raises:
            ValueError: If the graph is invalid.
        """
        if not self._validation_result or not self._validation_result.is_valid:
            self.validate()

        from ..core.types import GraphConfig

        config = GraphConfig(
            graph_id=self._graph_id,
            name=self._name,
            description=self._description,
            max_concurrent_nodes=self._max_concurrent,
            node_timeout_seconds=self._node_timeout or 120.0,
            graph_timeout_seconds=self._graph_timeout or 600.0,
        )

        engine = GraphEngine(
            config=config,
            execution_mode=self._execution_mode,
            default_retry_policy=self._default_retry_policy,
            default_max_retries=self._default_max_retries,
            default_retry_delay=self._default_retry_delay,
        )

        for node_id, node_config in self._nodes.items():
            if node_config.executor is None:
                raise ValueError(
                    f"Node '{node_id}' has no executor; "
                    "provide a callable or use to_dsl() for DSL export"
                )
            engine.add_node(
                node_id,
                node_config.executor,
                metadata=node_config.metadata,
                timeout_seconds=node_config.timeout_seconds,
                retry_policy=node_config.retry_policy,
                max_retries=node_config.max_retries,
                retry_delay_seconds=node_config.retry_delay_seconds,
                tags=node_config.tags,
            )

        for edge in self._edges:
            engine.add_edge(edge.source, edge.target)

        self._build_history.append("build()")
        logger.info(
            "Built GraphEngine '%s' with %d nodes and %d edges",
            self._graph_id, self.node_count, self.edge_count,
        )
        return engine

    def to_dsl(self) -> DSLGraphDefinition:
        """Export the graph as a DSLGraphDefinition.

        Returns:
            A DSLGraphDefinition suitable for serialization to YAML/JSON.
        """
        nodes = {}
        for node_id, config in self._nodes.items():
            nodes[node_id] = config.to_dsl_node()

        edges = [edge.to_dsl_edge() for edge in self._edges]

        graph_def = DSLGraphDefinition(
            graph_id=self._graph_id,
            name=self._name,
            description=self._description,
            version=self._version,
            nodes=nodes,
            edges=edges,
            variables=self._variables,
            metadata=self._metadata,
            config=self._config,
        )

        self._build_history.append("to_dsl()")
        return graph_def

    def to_yaml(self) -> str:
        """Export the graph as a YAML string.

        Returns:
            YAML string representation.
        """
        parser = GraphDSLParser()
        return parser.to_yaml(self.to_dsl())

    def to_json(self, indent: int = 2) -> str:
        """Export the graph as a JSON string.

        Args:
            indent: JSON indentation level.

        Returns:
            JSON string representation.
        """
        parser = GraphDSLParser()
        return parser.to_json(self.to_dsl(), indent=indent)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the builder state to a dictionary.

        Returns:
            Dictionary representation of the graph.
        """
        return {
            "graph_id": self._graph_id,
            "name": self._name,
            "description": self._description,
            "version": self._version,
            "nodes": {
                nid: {
                    "type": cfg.node_type,
                    "executor_name": cfg.executor_name,
                    "parameters": cfg.parameters,
                    "timeout_seconds": cfg.timeout_seconds,
                    "tags": cfg.tags,
                }
                for nid, cfg in self._nodes.items()
            },
            "edges": [
                {
                    "source": e.source,
                    "target": e.target,
                    "condition": e.condition,
                    "label": e.label,
                }
                for e in self._edges
            ],
            "variables": self._variables,
            "metadata": self._metadata,
            "config": self._config,
            "execution_mode": self._execution_mode.value,
        }

    def clone(self) -> GraphBuilder:
        """Create a deep copy of the builder.

        Returns:
            A new GraphBuilder with the same configuration.
        """
        cloned = GraphBuilder(
            graph_id=f"{self._graph_id}-clone",
            name=self._name,
            description=self._description,
            version=self._version,
        )
        cloned._nodes = {
            nid: BuilderNodeConfig(
                node_id=cfg.node_id,
                node_type=cfg.node_type,
                executor=cfg.executor,
                executor_name=cfg.executor_name,
                parameters=dict(cfg.parameters),
                timeout_seconds=cfg.timeout_seconds,
                retry_policy=cfg.retry_policy,
                max_retries=cfg.max_retries,
                retry_delay_seconds=cfg.retry_delay_seconds,
                tags=list(cfg.tags),
                metadata=dict(cfg.metadata),
                depends_on=list(cfg.depends_on),
            )
            for nid, cfg in self._nodes.items()
        }
        cloned._edges = [
            BuilderEdgeConfig(
                source=e.source,
                target=e.target,
                condition=e.condition,
                label=e.label,
            )
            for e in self._edges
        ]
        cloned._variables = dict(self._variables)
        cloned._metadata = dict(self._metadata)
        cloned._config = dict(self._config)
        cloned._execution_mode = self._execution_mode
        cloned._default_retry_policy = self._default_retry_policy
        cloned._default_max_retries = self._default_max_retries
        cloned._default_retry_delay = self._default_retry_delay
        cloned._node_timeout = self._node_timeout
        cloned._graph_timeout = self._graph_timeout
        cloned._max_concurrent = self._max_concurrent
        return cloned

    def get_node_ids(self) -> List[str]:
        """Return all node IDs in insertion order."""
        return list(self._nodes.keys())

    def get_root_nodes(self) -> List[str]:
        """Return node IDs with no incoming edges."""
        targets = {e.target for e in self._edges}
        return [nid for nid in self._nodes if nid not in targets]

    def get_leaf_nodes(self) -> List[str]:
        """Return node IDs with no outgoing edges."""
        sources = {e.source for e in self._edges}
        return [nid for nid in self._nodes if nid not in sources]

    def get_downstream(self, node_id: str) -> Set[str]:
        """Return all nodes reachable downstream from a node."""
        if node_id not in self._nodes:
            raise KeyError(f"Node '{node_id}' not found in builder")
        adjacency: Dict[str, List[str]] = {nid: [] for nid in self._nodes}
        for edge in self._edges:
            adjacency[edge.source].append(edge.target)
        visited: Set[str] = set()
        queue = [node_id]
        while queue:
            current = queue.pop(0)
            for neighbor in adjacency[current]:
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)
        return visited

    def get_upstream(self, node_id: str) -> Set[str]:
        """Return all nodes upstream from a node."""
        if node_id not in self._nodes:
            raise KeyError(f"Node '{node_id}' not found in builder")
        adjacency: Dict[str, List[str]] = {nid: [] for nid in self._nodes}
        for edge in self._edges:
            adjacency[edge.target].append(edge.source)
        visited: Set[str] = set()
        queue = [node_id]
        while queue:
            current = queue.pop(0)
            for neighbor in adjacency[current]:
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)
        return visited

    def get_validation_result(self) -> Optional[BuilderValidationResult]:
        """Return the last validation result."""
        return self._validation_result

    def get_build_history(self) -> List[str]:
        """Return the build operation history."""
        return list(self._build_history)

    @classmethod
    def from_dsl(cls, graph_def: DSLGraphDefinition) -> GraphBuilder:
        """Create a builder from a DSL graph definition.

        Args:
            graph_def: The parsed DSL graph definition.

        Returns:
            A configured GraphBuilder.
        """
        builder = cls(
            graph_id=graph_def.graph_id,
            name=graph_def.name,
            description=graph_def.description,
            version=graph_def.version,
        )
        for nid, node_def in graph_def.nodes.items():
            builder.add_node(
                nid,
                node_type=node_def.node_type,
                executor_name=node_def.executor,
                parameters=node_def.parameters,
                timeout_seconds=node_def.timeout_seconds,
                tags=node_def.tags,
                metadata=node_def.metadata,
            )
        for edge_def in graph_def.edges:
            builder.edge(
                edge_def.source,
                edge_def.target,
                condition=edge_def.condition,
                label=edge_def.label,
            )
        builder._variables = dict(graph_def.variables)
        builder._metadata = dict(graph_def.metadata)
        builder._config = dict(graph_def.config)
        return builder

    @classmethod
    def from_yaml(cls, yaml_content: str) -> GraphBuilder:
        """Create a builder from a YAML string.

        Args:
            yaml_content: YAML graph definition string.

        Returns:
            A configured GraphBuilder.
        """
        parser = GraphDSLParser()
        graph_def = parser.parse_string(yaml_content, format="yaml")
        return cls.from_dsl(graph_def)

    @classmethod
    def from_json(cls, json_content: str) -> GraphBuilder:
        """Create a builder from a JSON string.

        Args:
            json_content: JSON graph definition string.

        Returns:
            A configured GraphBuilder.
        """
        parser = GraphDSLParser()
        graph_def = parser.parse_string(json_content, format="json")
        return cls.from_dsl(graph_def)

    def __repr__(self) -> str:
        return (
            f"GraphBuilder(id={self._graph_id!r}, "
            f"name={self._name!r}, "
            f"nodes={self.node_count}, "
            f"edges={self.edge_count})"
        )

    def __len__(self) -> int:
        return self.node_count

    def __contains__(self, node_id: str) -> bool:
        return node_id in self._nodes
