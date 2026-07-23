"""Graph template library with pre-built patterns.

Provides reusable graph templates for common orchestration patterns:
linear pipeline, map-reduce, supervisor/worker, fan-out/fan-in,
conditional routing, iterative refinement, and DAG composition.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from .engine import GraphEngine, ExecutionMode, RetryPolicy
from .dsl import GraphDSLParser, DSLGraphDefinition
from .graph_builder import GraphBuilder

logger = logging.getLogger(__name__)


@dataclass
class TemplateConfig:
    """Base configuration for all graph templates."""

    graph_id: Optional[str] = None
    name: Optional[str] = None
    description: str = ""
    variables: Dict[str, Any] = field(default_factory=dict)
    execution_mode: ExecutionMode = ExecutionMode.PARALLEL
    node_timeout: float = 120.0
    graph_timeout: float = 600.0
    max_concurrent: int = 8
    retry_policy: RetryPolicy = RetryPolicy.NONE
    max_retries: int = 3
    retry_delay: float = 1.0


@dataclass
class StepConfig:
    """Configuration for a single step in a pipeline template."""

    node_id: str
    executor: Optional[Callable[..., Any]] = None
    executor_name: str = ""
    node_type: str = "generic"
    parameters: Dict[str, Any] = field(default_factory=dict)
    timeout_seconds: Optional[float] = None
    tags: List[str] = field(default_factory=list)
    condition: Optional[str] = None


@dataclass
class WorkerConfig:
    """Configuration for a worker in a supervisor template."""

    worker_id: str
    executor: Optional[Callable[..., Any]] = None
    executor_name: str = ""
    parameters: Dict[str, Any] = field(default_factory=dict)
    timeout_seconds: float = 120.0
    tags: List[str] = field(default_factory=list)


@dataclass
class BranchConfig:
    """Configuration for a conditional branch."""

    name: str
    target_node_id: str
    condition: str = ""
    priority: int = 0
    is_default: bool = False


@dataclass
class TemplateResult:
    """Result of template instantiation."""

    template_name: str
    graph_id: str
    node_count: int
    edge_count: int
    builder: GraphBuilder
    execution_levels: List[List[str]]

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the result."""
        return {
            "template_name": self.template_name,
            "graph_id": self.graph_id,
            "node_count": self.node_count,
            "edge_count": self.edge_count,
            "execution_levels": self.execution_levels,
        }


class GraphTemplates:
    """Pre-built graph template library.

    Provides factory methods for common graph orchestration patterns.
    Each template returns a GraphBuilder that can be further customized
    or built into a GraphEngine.

    Example:
        >>> templates = GraphTemplates()
        >>> pipeline = templates.linear_pipeline(
        ...     steps=[
        ...         StepConfig(node_id="fetch", executor=fetch_fn),
        ...         StepConfig(node_id="process", executor=process_fn),
        ...         StepConfig(node_id="output", executor=output_fn),
        ...     ],
        ...     config=TemplateConfig(name="My Pipeline"),
        ... )
        >>> engine = pipeline.builder.build()
    """

    def __init__(self) -> None:
        self._templates: Dict[str, Callable[..., TemplateResult]] = {
            "linear_pipeline": self.linear_pipeline,
            "map_reduce": self.map_reduce,
            "supervisor": self.supervisor,
            "fan_out": self.fan_out,
            "conditional": self.conditional,
            "iterative": self.iterative,
            "diamond": self.diamond,
            "scatter_gather": self.scatter_gather,
        }

    @property
    def available_templates(self) -> List[str]:
        """Return list of available template names."""
        return list(self._templates.keys())

    def get_template(self, name: str) -> Optional[Callable[..., TemplateResult]]:
        """Get a template function by name."""
        return self._templates.get(name)

    def instantiate(
        self,
        template_name: str,
        **kwargs: Any,
    ) -> Optional[TemplateResult]:
        """Instantiate a template by name with given arguments.

        Args:
            template_name: Name of the template.
            **kwargs: Arguments to pass to the template function.

        Returns:
            TemplateResult or None if template not found.
        """
        template_fn = self._templates.get(template_name)
        if template_fn is None:
            logger.warning("Template '%s' not found", template_name)
            return None
        return template_fn(**kwargs)

    def linear_pipeline(
        self,
        *,
        steps: List[StepConfig],
        config: Optional[TemplateConfig] = None,
        preprocessor: Optional[Callable] = None,
        postprocessor: Optional[Callable] = None,
    ) -> TemplateResult:
        """Create a linear pipeline graph.

        Executes steps sequentially: step_1 → step_2 → ... → step_N.

        ```mermaid
        graph LR
            INPUT([input]) --> S1[step_1]
            S1 --> S2[step_2]
            S2 --> S3[step_3]
            S3 --> OUTPUT([output])
        ```

        Args:
            steps: Ordered list of step configurations.
            config: Optional template configuration.
            preprocessor: Optional entry node executor.
            postprocessor: Optional exit node executor.

        Returns:
            TemplateResult with the configured builder.
        """
        config = config or TemplateConfig()
        graph_id = config.graph_id or f"pipeline-{uuid.uuid4().hex[:8]}"
        builder = GraphBuilder(
            graph_id=graph_id,
            name=config.name or "Linear Pipeline",
            description=config.description,
        )

        node_ids: List[str] = []

        if preprocessor:
            pre_id = "_preprocess"
            builder.add_node(pre_id, preprocessor, node_type="tool", tags=["_internal"])
            node_ids.append(pre_id)

        for step in steps:
            builder.add_node(
                step.node_id,
                step.executor,
                node_type=step.node_type,
                executor_name=step.executor_name,
                parameters=step.parameters,
                timeout_seconds=step.timeout_seconds or config.node_timeout,
                tags=step.tags,
            )
            node_ids.append(step.node_id)

        if postprocessor:
            post_id = "_postprocess"
            builder.add_node(post_id, postprocessor, node_type="tool", tags=["_internal"])
            node_ids.append(post_id)

        builder.chain(*node_ids)
        builder.execution_mode(config.execution_mode)
        builder.timeouts(
            node_timeout=config.node_timeout,
            graph_timeout=config.graph_timeout,
        )
        builder.concurrency(config.max_concurrent)
        builder.retry_policy(config.retry_policy, max_retries=config.max_retries, delay=config.retry_delay)
        builder.variables(config.variables)

        logger.info(
            "Created linear pipeline '%s' with %d steps",
            graph_id, len(steps),
        )

        return TemplateResult(
            template_name="linear_pipeline",
            graph_id=graph_id,
            node_count=len(node_ids),
            edge_count=max(0, len(node_ids) - 1),
            builder=builder,
            execution_levels=[[nid] for nid in node_ids],
        )

    def map_reduce(
        self,
        *,
        map_step: StepConfig,
        reduce_step: StepConfig,
        items: Optional[List[str]] = None,
        worker_count: int = 4,
        config: Optional[TemplateConfig] = None,
        splitter: Optional[Callable] = None,
        combiner: Optional[Callable] = None,
    ) -> TemplateResult:
        """Create a map-reduce graph pattern.

        ```mermaid
        graph TD
            INPUT([input]) --> SPLIT[split]
            SPLIT --> W1[worker_1]
            SPLIT --> W2[worker_2]
            SPLIT --> W3[worker_3]
            SPLIT --> W4[worker_4]
            W1 --> MERGE[combine]
            W2 --> MERGE
            W3 --> MERGE
            W4 --> MERGE
            MERGE --> OUTPUT([output])
        ```

        Args:
            map_step: Configuration for the map (worker) step.
            reduce_step: Configuration for the reduce (combine) step.
            items: Optional list of item IDs for parallel workers.
            worker_count: Number of parallel workers.
            config: Optional template configuration.
            splitter: Optional splitter function before map.
            combiner: Optional combiner function after reduce.

        Returns:
            TemplateResult with the configured builder.
        """
        config = config or TemplateConfig()
        graph_id = config.graph_id or f"mapreduce-{uuid.uuid4().hex[:8]}"
        builder = GraphBuilder(
            graph_id=graph_id,
            name=config.name or "Map-Reduce",
            description=config.description,
        )

        node_ids: List[str] = []

        if splitter:
            split_id = "_split"
            builder.add_node(split_id, splitter, node_type="tool", tags=["_internal"])
            node_ids.append(split_id)

        worker_ids: List[str] = []
        effective_workers = items or [f"worker_{i}" for i in range(worker_count)]
        for i, worker_name in enumerate(effective_workers):
            wid = f"{map_step.node_id}_{worker_name}" if len(effective_workers) <= 10 else f"map_{i}"
            builder.add_node(
                wid,
                map_step.executor,
                node_type=map_step.node_type,
                executor_name=map_step.executor_name,
                parameters={**map_step.parameters, "worker_index": i, "worker_name": worker_name},
                timeout_seconds=map_step.timeout_seconds or config.node_timeout,
                tags=map_step.tags,
            )
            worker_ids.append(wid)

        if node_ids:
            builder.edges_to(node_ids, worker_ids[0])
            for wid in worker_ids:
                builder.edge(node_ids[-1], wid)

        builder.add_node(
            reduce_step.node_id,
            reduce_step.executor,
            node_type="merge",
            executor_name=reduce_step.executor_name,
            parameters={**reduce_step.parameters, "strategy": "concat"},
            timeout_seconds=reduce_step.timeout_seconds or config.node_timeout,
            tags=reduce_step.tags,
        )
        builder.edges_to(worker_ids, reduce_step.node_id)
        node_ids.extend(worker_ids)
        node_ids.append(reduce_step.node_id)

        if combiner:
            combine_id = "_combine"
            builder.add_node(combine_id, combiner, node_type="tool", tags=["_internal"])
            builder.edge(reduce_step.node_id, combine_id)
            node_ids.append(combine_id)

        builder.execution_mode(ExecutionMode.PARALLEL)
        builder.timeouts(
            node_timeout=config.node_timeout,
            graph_timeout=config.graph_timeout,
        )
        builder.concurrency(config.max_concurrent)
        builder.retry_policy(config.retry_policy, max_retries=config.max_retries, delay=config.retry_delay)
        builder.variables(config.variables)

        logger.info(
            "Created map-reduce '%s' with %d workers",
            graph_id, len(worker_ids),
        )

        return TemplateResult(
            template_name="map_reduce",
            graph_id=graph_id,
            node_count=len(node_ids),
            edge_count=len(node_ids) - 1,
            builder=builder,
            execution_levels=[node_ids[:1], worker_ids, [reduce_step.node_id]],
        )

    def supervisor(
        self,
        *,
        supervisor_executor: Optional[Callable] = None,
        workers: List[WorkerConfig],
        config: Optional[TemplateConfig] = None,
        aggregator: Optional[Callable] = None,
    ) -> TemplateResult:
        """Create a supervisor/worker graph pattern.

        ```mermaid
        graph TD
            INPUT([input]) --> SUPER[supervisor]
            SUPER --> W1[worker_1]
            SUPER --> W2[worker_2]
            SUPER --> W3[worker_3]
            W1 --> AGG[aggregate]
            W2 --> AGG
            W3 --> AGG
            AGG --> OUTPUT([output])
        ```

        Args:
            supervisor_executor: Supervisor node executor.
            workers: List of worker configurations.
            config: Optional template configuration.
            aggregator: Optional aggregation function after workers.

        Returns:
            TemplateResult with the configured builder.
        """
        config = config or TemplateConfig()
        graph_id = config.graph_id or f"supervisor-{uuid.uuid4().hex[:8]}"
        builder = GraphBuilder(
            graph_id=graph_id,
            name=config.name or "Supervisor Pattern",
            description=config.description,
        )

        sup_id = "supervisor"
        builder.add_node(
            sup_id,
            supervisor_executor,
            node_type="agent",
            timeout_seconds=config.node_timeout,
        )

        worker_ids: List[str] = []
        for worker in workers:
            builder.add_node(
                worker.worker_id,
                worker.executor,
                node_type="tool",
                executor_name=worker.executor_name,
                parameters=worker.parameters,
                timeout_seconds=worker.timeout_seconds or config.node_timeout,
                tags=worker.tags,
            )
            builder.edge(sup_id, worker.worker_id)
            worker_ids.append(worker.worker_id)

        agg_id = "aggregate"
        if aggregator:
            builder.add_node(
                agg_id,
                aggregator,
                node_type="merge",
                timeout_seconds=config.node_timeout,
            )
        else:
            builder.add_node(
                agg_id,
                executor=None,
                node_type="merge",
                timeout_seconds=config.node_timeout,
            )

        builder.edges_to(worker_ids, agg_id)

        builder.execution_mode(ExecutionMode.PARALLEL)
        builder.timeouts(
            node_timeout=config.node_timeout,
            graph_timeout=config.graph_timeout,
        )
        builder.concurrency(config.max_concurrent)
        builder.retry_policy(config.retry_policy, max_retries=config.max_retries, delay=config.retry_delay)
        builder.variables(config.variables)

        logger.info(
            "Created supervisor '%s' with %d workers",
            graph_id, len(workers),
        )

        return TemplateResult(
            template_name="supervisor",
            graph_id=graph_id,
            node_count=1 + len(workers) + 1,
            edge_count=len(workers) + len(workers),
            builder=builder,
            execution_levels=[[sup_id], worker_ids, [agg_id]],
        )

    def fan_out(
        self,
        *,
        source_executor: Optional[Callable] = None,
        fan_executors: List[Tuple[str, Optional[Callable], str]],
        sink_executor: Optional[Callable] = None,
        config: Optional[TemplateConfig] = None,
    ) -> TemplateResult:
        """Create a fan-out/fan-in graph pattern.

        ```mermaid
        graph TD
            INPUT([input]) --> SOURCE[source]
            SOURCE --> F1[fan_1]
            SOURCE --> F2[fan_2]
            SOURCE --> F3[fan_3]
            F1 --> SINK[sink]
            F2 --> SINK
            F3 --> SINK
            SINK --> OUTPUT([output])
        ```

        Args:
            source_executor: Entry point executor.
            fan_executors: List of (node_id, executor, node_type) tuples.
            sink_executor: Exit point executor.
            config: Optional template configuration.

        Returns:
            TemplateResult with the configured builder.
        """
        config = config or TemplateConfig()
        graph_id = config.graph_id or f"fanout-{uuid.uuid4().hex[:8]}"
        builder = GraphBuilder(
            graph_id=graph_id,
            name=config.name or "Fan-Out/Fan-In",
            description=config.description,
        )

        source_id = "source"
        builder.add_node(source_id, source_executor, node_type="tool", timeout_seconds=config.node_timeout)

        fan_ids: List[str] = []
        for node_id, executor, node_type in fan_executors:
            builder.add_node(
                node_id, executor,
                node_type=node_type,
                timeout_seconds=config.node_timeout,
            )
            builder.edge(source_id, node_id)
            fan_ids.append(node_id)

        sink_id = "sink"
        builder.add_node(sink_id, sink_executor, node_type="merge", timeout_seconds=config.node_timeout)
        builder.edges_to(fan_ids, sink_id)

        builder.execution_mode(ExecutionMode.PARALLEL)
        builder.timeouts(
            node_timeout=config.node_timeout,
            graph_timeout=config.graph_timeout,
        )
        builder.concurrency(config.max_concurrent)
        builder.retry_policy(config.retry_policy, max_retries=config.max_retries, delay=config.retry_delay)
        builder.variables(config.variables)

        return TemplateResult(
            template_name="fan_out",
            graph_id=graph_id,
            node_count=1 + len(fan_ids) + 1,
            edge_count=len(fan_ids) * 2,
            builder=builder,
            execution_levels=[[source_id], fan_ids, [sink_id]],
        )

    def conditional(
        self,
        *,
        condition_executor: Optional[Callable] = None,
        branches: List[BranchConfig],
        default_executor: Optional[Callable] = None,
        config: Optional[TemplateConfig] = None,
    ) -> TemplateResult:
        """Create a conditional routing graph pattern.

        ```mermaid
        graph TD
            INPUT([input]) --> ROUTER{router}
            ROUTER -->|condition_1| B1[branch_1]
            ROUTER -->|condition_2| B2[branch_2]
            ROUTER -->|default| B3[default]
            B1 --> MERGE[merge]
            B2 --> MERGE
            B3 --> MERGE
            MERGE --> OUTPUT([output])
        ```

        Args:
            condition_executor: Router node executor.
            branches: List of branch configurations.
            default_executor: Default branch executor.
            config: Optional template configuration.

        Returns:
            TemplateResult with the configured builder.
        """
        config = config or TemplateConfig()
        graph_id = config.graph_id or f"conditional-{uuid.uuid4().hex[:8]}"
        builder = GraphBuilder(
            graph_id=graph_id,
            name=config.name or "Conditional Routing",
            description=config.description,
        )

        router_id = "router"
        builder.add_condition(
            router_id,
            condition_executor,
            branches=[
                {
                    "name": b.name,
                    "condition": b.condition,
                    "target": b.target_node_id,
                    "priority": b.priority,
                    "default": b.is_default,
                }
                for b in branches
            ],
            timeout_seconds=config.node_timeout,
        )

        branch_ids: List[str] = []
        for branch in branches:
            if branch.target_node_id not in [b.target_node_id for b in branches[:branches.index(branch)]]:
                executor = default_executor if branch.is_default else None
                builder.add_node(
                    branch.target_node_id,
                    executor,
                    node_type="agent",
                    timeout_seconds=config.node_timeout,
                )
                builder.edge(router_id, branch.target_node_id)
                branch_ids.append(branch.target_node_id)

        merge_id = "merge"
        builder.add_merge(
            merge_id,
            strategy="first",
            timeout_seconds=config.node_timeout,
        )
        builder.edges_to(branch_ids, merge_id)

        builder.execution_mode(config.execution_mode)
        builder.timeouts(
            node_timeout=config.node_timeout,
            graph_timeout=config.graph_timeout,
        )
        builder.concurrency(config.max_concurrent)
        builder.retry_policy(config.retry_policy, max_retries=config.max_retries, delay=config.retry_delay)
        builder.variables(config.variables)

        return TemplateResult(
            template_name="conditional",
            graph_id=graph_id,
            node_count=1 + len(branch_ids) + 1,
            edge_count=len(branch_ids) + len(branch_ids),
            builder=builder,
            execution_levels=[[router_id], branch_ids, [merge_id]],
        )

    def iterative(
        self,
        *,
        init_executor: Optional[Callable] = None,
        step_executor: Optional[Callable] = None,
        check_executor: Optional[Callable] = None,
        max_iterations: int = 10,
        config: Optional[TemplateConfig] = None,
    ) -> TemplateResult:
        """Create an iterative refinement graph pattern.

        ```mermaid
        graph LR
            INPUT([input]) --> INIT[init]
            INIT --> STEP[step]
            STEP --> CHECK{check}
            CHECK -->|continue| STEP
            CHECK -->|done| OUTPUT([output])
        ```

        Note: This creates the logical structure. Actual iteration
        is handled by the executor via the condition node's routing.

        Args:
            init_executor: Initialization step executor.
            step_executor: Iteration step executor.
            check_executor: Convergence check executor.
            max_iterations: Maximum iteration count.
            config: Optional template configuration.

        Returns:
            TemplateResult with the configured builder.
        """
        config = config or TemplateConfig()
        graph_id = config.graph_id or f"iterative-{uuid.uuid4().hex[:8]}"
        builder = GraphBuilder(
            graph_id=graph_id,
            name=config.name or "Iterative Refinement",
            description=config.description or f"Max {max_iterations} iterations",
        )

        init_id = "init"
        builder.add_node(init_id, init_executor, node_type="tool", timeout_seconds=config.node_timeout)

        step_id = "step"
        builder.add_node(
            step_executor,
            step_executor,
            node_type="agent",
            timeout_seconds=config.node_timeout,
            parameters={"max_iterations": max_iterations},
        )
        builder.edge(init_id, step_id)

        check_id = "check"
        builder.add_condition(
            check_id,
            check_executor,
            branches=[
                {
                    "name": "continue",
                    "condition": f"iteration < {max_iterations}",
                    "target": step_id,
                    "priority": 10,
                },
                {
                    "name": "done",
                    "default": True,
                    "target": "_output",
                    "priority": 0,
                },
            ],
            timeout_seconds=10.0,
        )
        builder.edge(step_id, check_id)
        builder.edge(check_id, step_id)

        out_id = "_output"
        builder.add_node(out_id, executor=None, node_type="transform", tags=["_internal"])

        builder.execution_mode(ExecutionMode.SEQUENTIAL)
        builder.timeouts(
            node_timeout=config.node_timeout,
            graph_timeout=config.graph_timeout,
        )
        builder.concurrency(config.max_concurrent)
        builder.retry_policy(config.retry_policy, max_retries=config.max_retries, delay=config.retry_delay)
        builder.variables(config.variables)

        return TemplateResult(
            template_name="iterative",
            graph_id=graph_id,
            node_count=4,
            edge_count=4,
            builder=builder,
            execution_levels=[[init_id], [step_id], [check_id], [out_id]],
        )

    def diamond(
        self,
        *,
        top_executor: Optional[Callable] = None,
        left_executor: Optional[Callable] = None,
        right_executor: Optional[Callable] = None,
        bottom_executor: Optional[Callable] = None,
        config: Optional[TemplateConfig] = None,
    ) -> TemplateResult:
        """Create a diamond (A → B,C → D) graph pattern.

        ```mermaid
        graph TD
            INPUT([input]) --> TOP[top]
            TOP --> LEFT[left]
            TOP --> RIGHT[right]
            LEFT --> BOTTOM[bottom]
            RIGHT --> BOTTOM
            BOTTOM --> OUTPUT([output])
        ```

        Args:
            top_executor: Entry point executor.
            left_executor: Left branch executor.
            right_executor: Right branch executor.
            bottom_executor: Exit point executor.
            config: Optional template configuration.

        Returns:
            TemplateResult with the configured builder.
        """
        config = config or TemplateConfig()
        graph_id = config.graph_id or f"diamond-{uuid.uuid4().hex[:8]}"
        builder = GraphBuilder(
            graph_id=graph_id,
            name=config.name or "Diamond Pattern",
            description=config.description,
        )

        builder.add_node("top", top_executor, node_type="tool", timeout_seconds=config.node_timeout)
        builder.add_node("left", left_executor, node_type="agent", timeout_seconds=config.node_timeout)
        builder.add_node("right", right_executor, node_type="agent", timeout_seconds=config.node_timeout)
        builder.add_node("bottom", bottom_executor, node_type="merge", timeout_seconds=config.node_timeout)

        builder.edge("top", "left")
        builder.edge("top", "right")
        builder.edge("left", "bottom")
        builder.edge("right", "bottom")

        builder.execution_mode(ExecutionMode.PARALLEL)
        builder.timeouts(
            node_timeout=config.node_timeout,
            graph_timeout=config.graph_timeout,
        )
        builder.concurrency(config.max_concurrent)
        builder.retry_policy(config.retry_policy, max_retries=config.max_retries, delay=config.retry_delay)
        builder.variables(config.variables)

        return TemplateResult(
            template_name="diamond",
            graph_id=graph_id,
            node_count=4,
            edge_count=4,
            builder=builder,
            execution_levels=[["top"], ["left", "right"], ["bottom"]],
        )

    def scatter_gather(
        self,
        *,
        scatter_executor: Optional[Callable] = None,
        worker_executors: List[Tuple[str, Optional[Callable]]],
        gather_executor: Optional[Callable] = None,
        config: Optional[TemplateConfig] = None,
    ) -> TemplateResult:
        """Create a scatter-gather pattern with named workers.

        Args:
            scatter_executor: Scatter point executor.
            worker_executors: List of (worker_id, executor) tuples.
            gather_executor: Gather/merge point executor.
            config: Optional template configuration.

        Returns:
            TemplateResult with the configured builder.
        """
        config = config or TemplateConfig()
        graph_id = config.graph_id or f"scatter-{uuid.uuid4().hex[:8]}"
        builder = GraphBuilder(
            graph_id=graph_id,
            name=config.name or "Scatter-Gather",
            description=config.description,
        )

        scatter_id = "scatter"
        builder.add_node(scatter_id, scatter_executor, node_type="tool", timeout_seconds=config.node_timeout)

        worker_ids: List[str] = []
        for wid, wexec in worker_executors:
            builder.add_node(wid, wexec, node_type="agent", timeout_seconds=config.node_timeout)
            builder.edge(scatter_id, wid)
            worker_ids.append(wid)

        gather_id = "gather"
        builder.add_node(gather_id, gather_executor, node_type="merge", timeout_seconds=config.node_timeout)
        builder.edges_to(worker_ids, gather_id)

        builder.execution_mode(ExecutionMode.PARALLEL)
        builder.timeouts(
            node_timeout=config.node_timeout,
            graph_timeout=config.graph_timeout,
        )
        builder.concurrency(config.max_concurrent)
        builder.retry_policy(config.retry_policy, max_retries=config.max_retries, delay=config.retry_delay)
        builder.variables(config.variables)

        return TemplateResult(
            template_name="scatter_gather",
            graph_id=graph_id,
            node_count=1 + len(worker_ids) + 1,
            edge_count=len(worker_ids) * 2,
            builder=builder,
            execution_levels=[[scatter_id], worker_ids, [gather_id]],
        )

    def from_dsl(self, yaml_content: str) -> TemplateResult:
        """Create a template from a YAML DSL definition.

        Args:
            yaml_content: YAML graph definition string.

        Returns:
            TemplateResult with the configured builder.
        """
        parser = GraphDSLParser()
        graph_def = parser.parse_string(yaml_content, format="yaml")
        builder = GraphBuilder.from_dsl(graph_def)

        levels = self._compute_levels(graph_def)

        return TemplateResult(
            template_name="custom_dsl",
            graph_id=graph_def.graph_id,
            node_count=len(graph_def.nodes),
            edge_count=len(graph_def.edges),
            builder=builder,
            execution_levels=levels,
        )

    def _compute_levels(self, graph_def: DSLGraphDefinition) -> List[List[str]]:
        """Compute execution levels from a DSL graph definition."""
        from collections import deque

        node_ids = set(graph_def.nodes.keys())
        in_degree: Dict[str, int] = {nid: 0 for nid in node_ids}
        for edge in graph_def.edges:
            if edge.target in in_degree:
                in_degree[edge.target] += 1

        levels: List[List[str]] = []
        remaining = set(node_ids)
        while remaining:
            current_level = sorted(nid for nid in remaining if in_degree.get(nid, 0) == 0)
            if not current_level:
                break
            levels.append(current_level)
            for nid in current_level:
                remaining.discard(nid)
                for edge in graph_def.edges:
                    if edge.source == nid and edge.target in in_degree:
                        in_degree[edge.target] -= 1
        return levels
