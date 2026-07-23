"""Graph analytics for execution statistics, bottleneck detection, and optimization.

Provides comprehensive analysis of graph execution results including timing
statistics, critical path computation, bottleneck identification, parallelism
scoring, and actionable optimization suggestions.
"""

from __future__ import annotations

import logging
import statistics
from collections import defaultdict, deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


class AnalysisSeverity(Enum):
    """Severity levels for optimization suggestions."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


@dataclass
class NodeTimingStats:
    """Timing statistics for a single node across executions."""

    node_id: str
    execution_count: int = 0
    total_duration_ms: float = 0.0
    min_duration_ms: float = float("inf")
    max_duration_ms: float = 0.0
    durations: List[float] = field(default_factory=list)
    error_count: int = 0
    timeout_count: int = 0
    retry_count: int = 0

    @property
    def avg_duration_ms(self) -> float:
        """Compute average duration."""
        if not self.durations:
            return 0.0
        return sum(self.durations) / len(self.durations)

    @property
    def p50_duration_ms(self) -> float:
        """Compute 50th percentile duration."""
        if not self.durations:
            return 0.0
        sorted_d = sorted(self.durations)
        n = len(sorted_d)
        mid = n // 2
        if n % 2 == 0:
            return (sorted_d[mid - 1] + sorted_d[mid]) / 2
        return sorted_d[mid]

    @property
    def p95_duration_ms(self) -> float:
        """Compute 95th percentile duration."""
        if not self.durations:
            return 0.0
        sorted_d = sorted(self.durations)
        idx = int(len(sorted_d) * 0.95)
        return sorted_d[min(idx, len(sorted_d) - 1)]

    @property
    def p99_duration_ms(self) -> float:
        """Compute 99th percentile duration."""
        if not self.durations:
            return 0.0
        sorted_d = sorted(self.durations)
        idx = int(len(sorted_d) * 0.99)
        return sorted_d[min(idx, len(sorted_d) - 1)]

    @property
    def std_dev_ms(self) -> float:
        """Compute standard deviation of durations."""
        if len(self.durations) < 2:
            return 0.0
        return statistics.stdev(self.durations)

    @property
    def error_rate(self) -> float:
        """Compute error rate as a fraction."""
        if self.execution_count == 0:
            return 0.0
        return self.error_count / self.execution_count

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the stats to a dictionary."""
        return {
            "node_id": self.node_id,
            "execution_count": self.execution_count,
            "avg_duration_ms": round(self.avg_duration_ms, 2),
            "min_duration_ms": round(self.min_duration_ms, 2) if self.min_duration_ms != float("inf") else 0,
            "max_duration_ms": round(self.max_duration_ms, 2),
            "p50_duration_ms": round(self.p50_duration_ms, 2),
            "p95_duration_ms": round(self.p95_duration_ms, 2),
            "p99_duration_ms": round(self.p99_duration_ms, 2),
            "std_dev_ms": round(self.std_dev_ms, 2),
            "error_count": self.error_count,
            "error_rate": round(self.error_rate, 4),
            "timeout_count": self.timeout_count,
            "retry_count": self.retry_count,
        }


@dataclass
class CriticalPath:
    """Represents the critical (longest) path through the graph."""

    nodes: List[str]
    total_duration_ms: float
    parallelism_score: float
    bottleneck_node: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the critical path."""
        return {
            "nodes": self.nodes,
            "total_duration_ms": round(self.total_duration_ms, 2),
            "parallelism_score": round(self.parallelism_score, 4),
            "bottleneck_node": self.bottleneck_node,
        }


@dataclass
class BottleneckInfo:
    """Information about a detected bottleneck."""

    node_id: str
    severity: AnalysisSeverity
    description: str
    avg_duration_ms: float
    impact_score: float
    suggestion: str

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the bottleneck info."""
        return {
            "node_id": self.node_id,
            "severity": self.severity.value,
            "description": self.description,
            "avg_duration_ms": round(self.avg_duration_ms, 2),
            "impact_score": round(self.impact_score, 4),
            "suggestion": self.suggestion,
        }


@dataclass
class OptimizationSuggestion:
    """An actionable optimization suggestion."""

    category: str
    severity: AnalysisSeverity
    title: str
    description: str
    affected_nodes: List[str]
    estimated_improvement: str
    implementation: str

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the suggestion."""
        return {
            "category": self.category,
            "severity": self.severity.value,
            "title": self.title,
            "description": self.description,
            "affected_nodes": self.affected_nodes,
            "estimated_improvement": self.estimated_improvement,
            "implementation": self.implementation,
        }


@dataclass
class GraphAnalysisResult:
    """Complete analysis result for a graph execution."""

    graph_id: str
    node_stats: Dict[str, NodeTimingStats] = field(default_factory=dict)
    critical_path: Optional[CriticalPath] = None
    bottlenecks: List[BottleneckInfo] = field(default_factory=list)
    suggestions: List[OptimizationSuggestion] = field(default_factory=list)
    execution_levels: List[List[str]] = field(default_factory=list)
    parallelism_score: float = 0.0
    total_executions: int = 0
    overall_success_rate: float = 0.0
    overall_avg_duration_ms: float = 0.0
    total_retries: int = 0
    summary: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the analysis result."""
        return {
            "graph_id": self.graph_id,
            "node_stats": {k: v.to_dict() for k, v in self.node_stats.items()},
            "critical_path": self.critical_path.to_dict() if self.critical_path else None,
            "bottlenecks": [b.to_dict() for b in self.bottlenecks],
            "suggestions": [s.to_dict() for s in self.suggestions],
            "execution_levels": self.execution_levels,
            "parallelism_score": round(self.parallelism_score, 4),
            "total_executions": self.total_executions,
            "overall_success_rate": round(self.overall_success_rate, 4),
            "overall_avg_duration_ms": round(self.overall_avg_duration_ms, 2),
            "total_retries": self.total_retries,
            "summary": self.summary,
        }


class GraphAnalytics:
    """Analytics engine for graph execution statistics and optimization.

    Collects execution records, computes timing statistics, detects bottlenecks,
    identifies critical paths, and generates optimization suggestions.

    Example:
        >>> analytics = GraphAnalytics("my-graph")
        >>> analytics.record_execution(result)
        >>> analytics.record_execution(result2)
        >>> analysis = analytics.analyze()
        >>> print(analysis.summary)
    """

    def __init__(
        self,
        graph_id: str = "unknown",
        *,
        slow_node_threshold_ms: float = 5000.0,
        high_error_rate_threshold: float = 0.1,
        bottleneck_impact_threshold: float = 0.3,
    ) -> None:
        self._graph_id = graph_id
        self._slow_threshold = slow_node_threshold_ms
        self._error_rate_threshold = high_error_rate_threshold
        self._bottleneck_threshold = bottleneck_impact_threshold
        self._node_stats: Dict[str, NodeTimingStats] = {}
        self._execution_records: List[Dict[str, Any]] = []
        self._node_connections: Dict[str, Set[str]] = defaultdict(set)
        self._node_reverse_connections: Dict[str, Set[str]] = defaultdict(set)

    @property
    def graph_id(self) -> str:
        """Return the graph ID."""
        return self._graph_id

    @property
    def total_executions(self) -> int:
        """Return the total number of recorded executions."""
        return len(self._execution_records)

    def set_graph_structure(
        self,
        nodes: Dict[str, Any],
        edges: List[Dict[str, str]],
    ) -> None:
        """Set the graph structure for topology analysis.

        Args:
            nodes: Dictionary of node definitions.
            edges: List of edge dicts with 'source' and 'target'.
        """
        self._node_connections.clear()
        self._node_reverse_connections.clear()
        for edge in edges:
            source = edge.get("source", "")
            target = edge.get("target", "")
            if source and target:
                self._node_connections[source].add(target)
                self._node_reverse_connections[target].add(source)

    def record_execution(self, result: Any) -> None:
        """Record a graph execution result for analysis.

        Args:
            result: A GraphExecutionResult or compatible dict/object.
        """
        if hasattr(result, "to_dict"):
            result_dict = result.to_dict()
        elif isinstance(result, dict):
            result_dict = result
        else:
            logger.warning("Cannot record execution of type %s", type(result).__name__)
            return

        self._execution_records.append(result_dict)
        node_records = result_dict.get("node_records", {})

        for node_id, record in node_records.items():
            if node_id not in self._node_stats:
                self._node_stats[node_id] = NodeTimingStats(node_id=node_id)

            stats = self._node_stats[node_id]
            stats.execution_count += 1

            duration = record.get("duration_ms")
            if duration is not None:
                stats.durations.append(duration)
                stats.total_duration_ms += duration
                stats.min_duration_ms = min(stats.min_duration_ms, duration)
                stats.max_duration_ms = max(stats.max_duration_ms, duration)

            status = record.get("status", "")
            if status == "failed":
                stats.error_count += 1
            elif status == "timed_out":
                stats.timeout_count += 1

            retries = record.get("retry_count", 0)
            stats.retry_count += retries

        logger.debug(
            "Recorded execution #%d for graph '%s'",
            len(self._execution_records), self._graph_id,
        )

    def analyze(self) -> GraphAnalysisResult:
        """Perform comprehensive analysis of all recorded executions.

        Returns:
            A GraphAnalysisResult with statistics, critical path,
            bottlenecks, and suggestions.
        """
        result = GraphAnalysisResult(graph_id=self._graph_id)

        result.node_stats = dict(self._node_stats)
        result.total_executions = len(self._execution_records)
        result.execution_levels = self._compute_execution_levels()

        self._compute_overall_stats(result)
        result.critical_path = self._compute_critical_path(result)
        result.bottlenecks = self._detect_bottlenecks(result)
        result.parallelism_score = self._compute_parallelism_score(result)
        result.suggestions = self._generate_suggestions(result)
        result.summary = self._generate_summary(result)

        logger.info(
            "Analysis complete for '%s': %d bottlenecks, %d suggestions",
            self._graph_id, len(result.bottlenecks), len(result.suggestions),
        )
        return result

    def _compute_overall_stats(self, result: GraphAnalysisResult) -> None:
        """Compute overall execution statistics."""
        all_durations: List[float] = []
        total_success = 0
        total_retries = 0

        for record in self._execution_records:
            duration = record.get("total_duration_ms", 0)
            if duration > 0:
                all_durations.append(duration)
            if record.get("success", False):
                total_success += 1
            total_retries += record.get("total_retries", 0)

        if all_durations:
            result.overall_avg_duration_ms = sum(all_durations) / len(all_durations)

        if self._execution_records:
            result.overall_success_rate = total_success / len(self._execution_records)

        result.total_retries = total_retries

    def _compute_execution_levels(self) -> List[List[str]]:
        """Compute parallel execution levels via topological sort."""
        all_nodes = set(self._node_stats.keys())
        for targets in self._node_connections.values():
            all_nodes.update(targets)

        in_degree: Dict[str, int] = {nid: 0 for nid in all_nodes}
        for source, targets in self._node_connections.items():
            for target in targets:
                if target in in_degree:
                    in_degree[target] += 1

        levels: List[List[str]] = []
        remaining = set(all_nodes)
        while remaining:
            current_level = sorted(nid for nid in remaining if in_degree.get(nid, 0) == 0)
            if not current_level:
                break
            levels.append(current_level)
            for nid in current_level:
                remaining.discard(nid)
                for neighbor in self._node_connections.get(nid, set()):
                    if neighbor in in_degree:
                        in_degree[neighbor] -= 1
        return levels

    def _compute_critical_path(self, result: GraphAnalysisResult) -> Optional[CriticalPath]:
        """Compute the critical (longest) path through the graph."""
        if not result.node_stats:
            return None

        longest_path: List[str] = []
        max_duration = 0.0

        for level in result.execution_levels:
            for node_id in level:
                stats = result.node_stats.get(node_id)
                if not stats:
                    continue

                upstream_paths = self._get_upstream_paths(node_id)
                if not upstream_paths:
                    path_duration = stats.avg_duration_ms
                    path_nodes = [node_id]
                else:
                    best_upstream = max(upstream_paths, key=lambda p: p[1])
                    path_duration = best_upstream[1] + stats.avg_duration_ms
                    path_nodes = best_upstream[0] + [node_id]

                if path_duration > max_duration:
                    max_duration = path_duration
                    longest_path = path_nodes

        if not longest_path:
            return None

        bottleneck = longest_path[0]
        bottleneck_stats = result.node_stats.get(bottleneck)
        if bottleneck_stats:
            for node_id in longest_path:
                stats = result.node_stats.get(node_id)
                if stats and stats.avg_duration_ms > bottleneck_stats.avg_duration_ms:
                    bottleneck = node_id
                    bottleneck_stats = stats

        return CriticalPath(
            nodes=longest_path,
            total_duration_ms=max_duration,
            parallelism_score=self._compute_path_parallelism(longest_path),
            bottleneck_node=bottleneck,
        )

    def _get_upstream_paths(self, node_id: str) -> List[Tuple[List[str], float]]:
        """Get all paths from root nodes to the given node with cumulative durations."""
        if node_id not in self._node_reverse_connections or not self._node_reverse_connections[node_id]:
            stats = self._node_stats.get(node_id)
            duration = stats.avg_duration_ms if stats else 0.0
            return [([node_id], duration)]

        paths: List[Tuple[List[str], float]] = []
        for upstream_id in self._node_reverse_connections[node_id]:
            upstream_paths = self._get_upstream_paths(upstream_id)
            for path_nodes, path_duration in upstream_paths:
                if node_id not in path_nodes:
                    stats = self._node_stats.get(node_id)
                    duration = stats.avg_duration_ms if stats else 0.0
                    paths.append((path_nodes + [node_id], path_duration + duration))

        return paths if paths else [([node_id], 0.0)]

    def _compute_path_parallelism(self, path: List[str]) -> float:
        """Compute parallelism score for a path (ratio of nodes that could run in parallel)."""
        if len(path) <= 1:
            return 0.0
        levels = self._compute_execution_levels()
        parallel_count = sum(1 for level in levels if len(level) > 1)
        return parallel_count / max(len(levels), 1)

    def _detect_bottlenecks(self, result: GraphAnalysisResult) -> List[BottleneckInfo]:
        """Detect bottleneck nodes based on timing and error rates."""
        bottlenecks: List[BottleneckInfo] = []
        if not result.node_stats:
            return bottlenecks

        all_avg_durations = [
            s.avg_duration_ms for s in result.node_stats.values()
            if s.execution_count > 0
        ]
        if not all_avg_durations:
            return bottlenecks

        overall_avg = sum(all_avg_durations) / len(all_avg_durations)

        for node_id, stats in result.node_stats.items():
            if stats.execution_count == 0:
                continue

            avg_ms = stats.avg_duration_ms
            impact_score = avg_ms / max(overall_avg * len(all_avg_durations), 1)

            if avg_ms > self._slow_threshold:
                bottlenecks.append(BottleneckInfo(
                    node_id=node_id,
                    severity=AnalysisSeverity.HIGH,
                    description=(
                        f"Node averages {avg_ms:.0f}ms, exceeding slow threshold "
                        f"of {self._slow_threshold:.0f}ms"
                    ),
                    avg_duration_ms=avg_ms,
                    impact_score=impact_score,
                    suggestion=self._suggest_slow_node(node_id, stats),
                ))
            elif avg_ms > overall_avg * 2:
                bottlenecks.append(BottleneckInfo(
                    node_id=node_id,
                    severity=AnalysisSeverity.MEDIUM,
                    description=(
                        f"Node averages {avg_ms:.0f}ms, significantly above "
                        f"graph average of {overall_avg:.0f}ms"
                    ),
                    avg_duration_ms=avg_ms,
                    impact_score=impact_score,
                    suggestion=self._suggest_slow_node(node_id, stats),
                ))

            if stats.error_rate > self._error_rate_threshold:
                bottlenecks.append(BottleneckInfo(
                    node_id=node_id,
                    severity=AnalysisSeverity.HIGH,
                    description=(
                        f"Node has {stats.error_rate:.1%} error rate "
                        f"({stats.error_count}/{stats.execution_count} failures)"
                    ),
                    avg_duration_ms=avg_ms,
                    impact_score=stats.error_rate,
                    suggestion=(
                        f"Investigate failure causes for node '{node_id}'. "
                        "Consider adding fallback logic or increasing retries."
                    ),
                ))

            if stats.timeout_count > 0:
                timeout_rate = stats.timeout_count / stats.execution_count
                if timeout_rate > 0.2:
                    bottlenecks.append(BottleneckInfo(
                        node_id=node_id,
                        severity=AnalysisSeverity.CRITICAL,
                        description=(
                            f"Node times out in {timeout_rate:.1%} of executions "
                            f"({stats.timeout_count}/{stats.execution_count})"
                        ),
                        avg_duration_ms=avg_ms,
                        impact_score=timeout_rate,
                        suggestion=(
                            f"Increase timeout for node '{node_id}' or optimize "
                            "its execution to reduce duration."
                        ),
                    ))

        bottlenecks.sort(key=lambda b: b.impact_score, reverse=True)
        return bottlenecks

    def _suggest_slow_node(self, node_id: str, stats: NodeTimingStats) -> str:
        """Generate a suggestion for a slow node."""
        suggestions = []
        if stats.std_dev_ms > stats.avg_duration_ms * 0.5:
            suggestions.append(
                "High variance suggests inconsistent performance; "
                "check for intermittent external dependencies."
            )
        if stats.retry_count > 0:
            avg_retries = stats.retry_count / max(stats.execution_count, 1)
            suggestions.append(
                f"Average {avg_retries:.1f} retries per execution; "
                "optimize retry policy or fix root cause of failures."
            )
        if stats.avg_duration_ms > 30000:
            suggestions.append(
                "Consider splitting into smaller sub-tasks or "
                "adding parallel processing within the node."
            )
        if not suggestions:
            suggestions.append(
                "Profile the node's execution to identify the slowest operations."
            )
        return " ".join(suggestions)

    def _compute_parallelism_score(self, result: GraphAnalysisResult) -> float:
        """Compute overall parallelism score for the graph."""
        if not result.execution_levels:
            return 0.0

        total_nodes = sum(len(level) for level in result.execution_levels)
        parallel_nodes = sum(len(level) for level in result.execution_levels if len(level) > 1)

        if total_nodes == 0:
            return 0.0

        level_count = len(result.execution_levels)
        theoretical_max_parallel = total_nodes
        actual_parallel = parallel_nodes

        return actual_parallel / max(theoretical_max_parallel, 1)

    def _generate_suggestions(self, result: GraphAnalysisResult) -> List[OptimizationSuggestion]:
        """Generate actionable optimization suggestions."""
        suggestions: List[OptimizationSuggestion] = []

        if result.critical_path and result.critical_path.bottleneck_node:
            bn = result.critical_path.bottleneck_node
            bn_stats = result.node_stats.get(bn)
            if bn_stats and bn_stats.avg_duration_ms > self._slow_threshold:
                suggestions.append(OptimizationSuggestion(
                    category="critical_path",
                    severity=AnalysisSeverity.HIGH,
                    title="Optimize critical path bottleneck",
                    description=(
                        f"Node '{bn}' is on the critical path with avg duration "
                        f"{bn_stats.avg_duration_ms:.0f}ms. Optimizing it will "
                        "directly reduce total execution time."
                    ),
                    affected_nodes=[bn],
                    estimated_improvement="Direct reduction in total graph execution time",
                    implementation=(
                        "Profile node execution, consider caching, "
                        "parallelizing internal operations, or using a faster model."
                    ),
                ))

        for node_id, stats in result.node_stats.items():
            if stats.execution_count < 2:
                continue

            if stats.error_rate > 0.05:
                suggestions.append(OptimizationSuggestion(
                    category="reliability",
                    severity=AnalysisSeverity.HIGH,
                    title=f"Improve reliability of node '{node_id}'",
                    description=(
                        f"Error rate of {stats.error_rate:.1%} indicates "
                        "unreliable execution."
                    ),
                    affected_nodes=[node_id],
                    estimated_improvement="Reduced failures and retries",
                    implementation=(
                        "Add input validation, implement fallback logic, "
                        "and review error logs for root causes."
                    ),
                ))

            if stats.p95_duration_ms > stats.avg_duration_ms * 3:
                suggestions.append(OptimizationSuggestion(
                    category="latency",
                    severity=AnalysisSeverity.MEDIUM,
                    title=f"Reduce tail latency for node '{node_id}'",
                    description=(
                        f"P95 latency ({stats.p95_duration_ms:.0f}ms) is "
                        f"{stats.p95_duration_ms / max(stats.avg_duration_ms, 1):.1f}x "
                        "the average, indicating occasional slow executions."
                    ),
                    affected_nodes=[node_id],
                    estimated_improvement="More predictable execution times",
                    implementation=(
                        "Investigate outlier executions, consider timeout tuning, "
                        "and add circuit-breaker patterns for external calls."
                    ),
                ))

        if result.execution_levels:
            sequential_nodes = [
                level[0] for level in result.execution_levels
                if len(level) == 1
            ]
            if len(sequential_nodes) > len(result.execution_levels) * 0.7:
                suggestions.append(OptimizationSuggestion(
                    category="parallelism",
                    severity=AnalysisSeverity.MEDIUM,
                    title="Increase parallel execution opportunities",
                    description=(
                        f"Only {len(result.execution_levels) - sum(1 for l in result.execution_levels if len(l) > 1)} "
                        "of execution levels have parallel nodes. The graph is mostly sequential."
                    ),
                    affected_nodes=sequential_nodes[:5],
                    estimated_improvement="Reduced total execution time via concurrency",
                    implementation=(
                        "Review node dependencies to identify nodes that can run "
                        "independently. Remove unnecessary dependencies or split "
                        "large nodes into smaller parallelizable units."
                    ),
                ))

        if result.total_retries > 0:
            retry_nodes = [
                nid for nid, s in result.node_stats.items()
                if s.retry_count > 0
            ]
            suggestions.append(OptimizationSuggestion(
                category="efficiency",
                severity=AnalysisSeverity.LOW,
                title="Reduce retry overhead",
                description=(
                    f"Total retries across all nodes: {result.total_retries}. "
                    "Retries add latency and resource consumption."
                ),
                affected_nodes=retry_nodes,
                estimated_improvement="Reduced execution overhead",
                implementation=(
                    "Fix root causes of failures instead of relying on retries. "
                    "Use circuit breakers for external dependencies."
                ),
            ))

        suggestions.sort(key=lambda s: (
            {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}[s.severity.value],
        ))
        return suggestions

    def _generate_summary(self, result: GraphAnalysisResult) -> str:
        """Generate a human-readable summary of the analysis."""
        lines = [
            f"Graph Analysis: {self._graph_id}",
            f"  Total executions analyzed: {result.total_executions}",
            f"  Overall success rate: {result.overall_success_rate:.1%}",
            f"  Average execution time: {result.overall_avg_duration_ms:.0f}ms",
            f"  Total retries: {result.total_retries}",
            f"  Parallelism score: {result.parallelism_score:.2f}",
            f"  Execution levels: {len(result.execution_levels)}",
        ]

        if result.critical_path:
            cp = result.critical_path
            lines.append(f"  Critical path: {' -> '.join(cp.nodes)}")
            lines.append(f"    Duration: {cp.total_duration_ms:.0f}ms")
            if cp.bottleneck_node:
                lines.append(f"    Bottleneck: {cp.bottleneck_node}")

        if result.bottlenecks:
            lines.append(f"  Bottlenecks detected: {len(result.bottlenecks)}")
            for bn in result.bottlenecks[:3]:
                lines.append(f"    [{bn.severity.value}] {bn.node_id}: {bn.description}")

        if result.suggestions:
            lines.append(f"  Optimization suggestions: {len(result.suggestions)}")
            for sug in result.suggestions[:3]:
                lines.append(f"    [{sug.severity.value}] {sug.title}")

        return "\n".join(lines)

    def get_node_stats(self, node_id: str) -> Optional[NodeTimingStats]:
        """Get timing stats for a specific node."""
        return self._node_stats.get(node_id)

    def get_top_slow_nodes(self, limit: int = 5) -> List[NodeTimingStats]:
        """Return the slowest nodes by average duration."""
        stats = [s for s in self._node_stats.values() if s.execution_count > 0]
        stats.sort(key=lambda s: s.avg_duration_ms, reverse=True)
        return stats[:limit]

    def get_top_error_nodes(self, limit: int = 5) -> List[NodeTimingStats]:
        """Return nodes with highest error rates."""
        stats = [s for s in self._node_stats.values() if s.execution_count > 0]
        stats.sort(key=lambda s: s.error_rate, reverse=True)
        return stats[:limit]

    def get_duration_distribution(self) -> Dict[str, List[float]]:
        """Return duration distributions per node."""
        return {
            nid: list(stats.durations)
            for nid, stats in self._node_stats.items()
            if stats.durations
        }

    def clear(self) -> None:
        """Clear all recorded data."""
        self._node_stats.clear()
        self._execution_records.clear()
        logger.debug("Analytics cleared for graph '%s'", self._graph_id)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the analytics state."""
        return {
            "graph_id": self._graph_id,
            "total_executions": self.total_executions,
            "node_count": len(self._node_stats),
            "node_stats": {k: v.to_dict() for k, v in self._node_stats.items()},
        }

    def __repr__(self) -> str:
        return (
            f"GraphAnalytics(graph_id={self._graph_id!r}, "
            f"executions={self.total_executions}, "
            f"nodes_analyzed={len(self._node_stats)})"
        )
