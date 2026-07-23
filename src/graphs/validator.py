"""Graph validation for the Multi-Agent Engineering System.

Provides comprehensive graph structure and semantic validation including
cycle detection, type checking, required field validation, edge validation,
and custom rule support.
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict, deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


class Severity(Enum):
    """Severity levels for validation issues."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class ValidationCategory(Enum):
    """Categories of validation checks."""

    STRUCTURE = "structure"
    TYPE = "type"
    EDGE = "edge"
    SEMANTIC = "semantic"
    CONFIG = "config"
    SECURITY = "security"
    PERFORMANCE = "performance"
    CUSTOM = "custom"


@dataclass
class ValidationIssue:
    """A single validation issue found during graph checking."""

    message: str
    severity: Severity = Severity.ERROR
    category: ValidationCategory = ValidationCategory.STRUCTURE
    node_id: Optional[str] = None
    edge_source: Optional[str] = None
    edge_target: Optional[str] = None
    rule_id: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the issue to a dictionary."""
        result: Dict[str, Any] = {
            "message": self.message,
            "severity": self.severity.value,
            "category": self.category.value,
        }
        if self.node_id:
            result["node_id"] = self.node_id
        if self.edge_source and self.edge_target:
            result["edge"] = f"{self.edge_source} -> {self.edge_target}"
        if self.rule_id:
            result["rule_id"] = self.rule_id
        if self.details:
            result["details"] = self.details
        return result


@dataclass
class ValidationResult:
    """Aggregated result of graph validation."""

    issues: List[ValidationIssue] = field(default_factory=list)
    is_valid: bool = True
    nodes_checked: int = 0
    edges_checked: int = 0
    rules_applied: int = 0

    @property
    def error_count(self) -> int:
        """Count of error-severity issues."""
        return sum(1 for i in self.issues if i.severity == Severity.ERROR)

    @property
    def warning_count(self) -> int:
        """Count of warning-severity issues."""
        return sum(1 for i in self.issues if i.severity == Severity.WARNING)

    @property
    def info_count(self) -> int:
        """Count of info-severity issues."""
        return sum(1 for i in self.issues if i.severity == Severity.INFO)

    @property
    def errors(self) -> List[ValidationIssue]:
        """Return only error-severity issues."""
        return [i for i in self.issues if i.severity == Severity.ERROR]

    @property
    def warnings(self) -> List[ValidationIssue]:
        """Return only warning-severity issues."""
        return [i for i in self.issues if i.severity == Severity.WARNING]

    def add_issue(self, issue: ValidationIssue) -> None:
        """Add an issue and update validity."""
        self.issues.append(issue)
        if issue.severity == Severity.ERROR:
            self.is_valid = False

    def merge(self, other: "ValidationResult") -> None:
        """Merge another result into this one."""
        self.issues.extend(other.issues)
        if not other.is_valid:
            self.is_valid = False
        self.nodes_checked = max(self.nodes_checked, other.nodes_checked)
        self.edges_checked = max(self.edges_checked, other.edges_checked)
        self.rules_applied += other.rules_applied

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the result to a dictionary."""
        return {
            "is_valid": self.is_valid,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "info_count": self.info_count,
            "nodes_checked": self.nodes_checked,
            "edges_checked": self.edges_checked,
            "rules_applied": self.rules_applied,
            "issues": [i.to_dict() for i in self.issues],
        }

    def summary(self) -> str:
        """Return a human-readable summary string."""
        status = "VALID" if self.is_valid else "INVALID"
        parts = [
            f"Validation: {status}",
            f"  Nodes checked: {self.nodes_checked}",
            f"  Edges checked: {self.edges_checked}",
            f"  Rules applied: {self.rules_applied}",
            f"  Errors: {self.error_count}",
            f"  Warnings: {self.warning_count}",
            f"  Info: {self.info_count}",
        ]
        return "\n".join(parts)


class ValidationRule:
    """Base class for custom validation rules."""

    rule_id: str = "base_rule"
    category: ValidationCategory = ValidationCategory.CUSTOM
    severity: Severity = Severity.ERROR
    description: str = ""

    def check(
        self,
        nodes: Dict[str, Any],
        edges: List[Dict[str, str]],
        config: Optional[Dict[str, Any]] = None,
    ) -> List[ValidationIssue]:
        """Run the validation rule and return any issues found.

        Args:
            nodes: Dictionary of node_id -> node_definition.
            edges: List of edge dicts with 'source' and 'target' keys.
            config: Optional graph configuration.

        Returns:
            List of ValidationIssue instances.
        """
        return []


class RequiredFieldRule(ValidationRule):
    """Validates that required fields are present on nodes."""

    rule_id = "required_fields"
    category = ValidationCategory.TYPE
    description = "Checks that nodes have all required fields"

    def __init__(self, required_fields: Optional[List[str]] = None) -> None:
        self._required_fields = required_fields or ["node_type"]

    def check(
        self,
        nodes: Dict[str, Any],
        edges: List[Dict[str, str]],
        config: Optional[Dict[str, Any]] = None,
    ) -> List[ValidationIssue]:
        issues: List[ValidationIssue] = []
        for node_id, node_data in nodes.items():
            if not isinstance(node_data, dict):
                issues.append(ValidationIssue(
                    message=f"Node '{node_id}' is not a valid mapping",
                    severity=Severity.ERROR,
                    category=self.category,
                    node_id=node_id,
                    rule_id=self.rule_id,
                ))
                continue
            for field_name in self._required_fields:
                if field_name not in node_data:
                    issues.append(ValidationIssue(
                        message=f"Node '{node_id}' is missing required field '{field_name}'",
                        severity=Severity.ERROR,
                        category=self.category,
                        node_id=node_id,
                        rule_id=self.rule_id,
                    ))
        return issues


class TypeCheckRule(ValidationRule):
    """Validates node types against an allowed set."""

    rule_id = "type_check"
    category = ValidationCategory.TYPE
    description = "Validates that node types are in the allowed set"

    def __init__(self, allowed_types: Optional[Set[str]] = None) -> None:
        self._allowed_types = allowed_types or {
            "generic", "agent", "tool", "condition", "merge",
            "transform", "router", "subgraph", "start", "end",
        }

    def check(
        self,
        nodes: Dict[str, Any],
        edges: List[Dict[str, str]],
        config: Optional[Dict[str, Any]] = None,
    ) -> List[ValidationIssue]:
        issues: List[ValidationIssue] = []
        for node_id, node_data in nodes.items():
            if not isinstance(node_data, dict):
                continue
            node_type = node_data.get("type", node_data.get("node_type", "generic"))
            if node_type not in self._allowed_types:
                issues.append(ValidationIssue(
                    message=(
                        f"Node '{node_id}' has unknown type '{node_type}'. "
                        f"Allowed: {sorted(self._allowed_types)}"
                    ),
                    severity=Severity.WARNING,
                    category=self.category,
                    node_id=node_id,
                    rule_id=self.rule_id,
                    details={"node_type": node_type, "allowed": sorted(self._allowed_types)},
                ))
        return issues


class EdgeValidationRule(ValidationRule):
    """Validates edges reference existing nodes and have no duplicates."""

    rule_id = "edge_validation"
    category = ValidationCategory.EDGE
    description = "Validates edge references and uniqueness"

    def check(
        self,
        nodes: Dict[str, Any],
        edges: List[Dict[str, str]],
        config: Optional[Dict[str, Any]] = None,
    ) -> List[ValidationIssue]:
        issues: List[ValidationIssue] = []
        node_ids = set(nodes.keys())
        seen_edges: Set[Tuple[str, str]] = set()

        for i, edge in enumerate(edges):
            source = edge.get("source", "")
            target = edge.get("target", "")

            if not source:
                issues.append(ValidationIssue(
                    message=f"Edge at index {i} has no source",
                    severity=Severity.ERROR,
                    category=self.category,
                    rule_id=self.rule_id,
                ))
                continue
            if not target:
                issues.append(ValidationIssue(
                    message=f"Edge at index {i} has no target",
                    severity=Severity.ERROR,
                    category=self.category,
                    rule_id=self.rule_id,
                ))
                continue

            if source not in node_ids:
                issues.append(ValidationIssue(
                    message=f"Edge references unknown source node '{source}'",
                    severity=Severity.ERROR,
                    category=self.category,
                    edge_source=source,
                    edge_target=target,
                    rule_id=self.rule_id,
                ))
            if target not in node_ids:
                issues.append(ValidationIssue(
                    message=f"Edge references unknown target node '{target}'",
                    severity=Severity.ERROR,
                    category=self.category,
                    edge_source=source,
                    edge_target=target,
                    rule_id=self.rule_id,
                ))

            edge_pair = (source, target)
            if edge_pair in seen_edges:
                issues.append(ValidationIssue(
                    message=f"Duplicate edge: '{source}' -> '{target}'",
                    severity=Severity.WARNING,
                    category=self.category,
                    edge_source=source,
                    edge_target=target,
                    rule_id=self.rule_id,
                ))
            seen_edges.add(edge_pair)

            if source == target:
                issues.append(ValidationIssue(
                    message=f"Self-loop detected on node '{source}'",
                    severity=Severity.ERROR,
                    category=self.category,
                    edge_source=source,
                    edge_target=target,
                    rule_id=self.rule_id,
                ))

        return issues


class ConfigValidationRule(ValidationRule):
    """Validates graph-level configuration values."""

    rule_id = "config_validation"
    category = ValidationCategory.CONFIG
    description = "Validates graph configuration parameters"

    def check(
        self,
        nodes: Dict[str, Any],
        edges: List[Dict[str, str]],
        config: Optional[Dict[str, Any]] = None,
    ) -> List[ValidationIssue]:
        issues: List[ValidationIssue] = []
        if config is None:
            return issues

        max_concurrent = config.get("max_concurrent_nodes")
        if max_concurrent is not None:
            if not isinstance(max_concurrent, int) or max_concurrent < 1:
                issues.append(ValidationIssue(
                    message=f"max_concurrent_nodes must be a positive integer, got {max_concurrent}",
                    severity=Severity.ERROR,
                    category=self.category,
                    rule_id=self.rule_id,
                ))

        timeout = config.get("node_timeout_seconds")
        if timeout is not None:
            if not isinstance(timeout, (int, float)) or timeout <= 0:
                issues.append(ValidationIssue(
                    message=f"node_timeout_seconds must be positive, got {timeout}",
                    severity=Severity.ERROR,
                    category=self.category,
                    rule_id=self.rule_id,
                ))

        graph_timeout = config.get("graph_timeout_seconds")
        if graph_timeout is not None:
            if not isinstance(graph_timeout, (int, float)) or graph_timeout <= 0:
                issues.append(ValidationIssue(
                    message=f"graph_timeout_seconds must be positive, got {graph_timeout}",
                    severity=Severity.ERROR,
                    category=self.category,
                    rule_id=self.rule_id,
                ))

        retry_policy = config.get("retry_policy")
        if retry_policy is not None:
            valid_policies = {"none", "fixed", "exponential", "linear"}
            if retry_policy not in valid_policies:
                issues.append(ValidationIssue(
                    message=f"Invalid retry_policy '{retry_policy}'. Must be one of: {sorted(valid_policies)}",
                    severity=Severity.WARNING,
                    category=self.category,
                    rule_id=self.rule_id,
                ))

        return issues


class PerformanceRule(ValidationRule):
    """Checks for performance-related concerns in the graph structure."""

    rule_id = "performance"
    category = ValidationCategory.PERFORMANCE
    description = "Identifies performance concerns in graph structure"

    def __init__(self, max_depth: int = 50, max_nodes: int = 500) -> None:
        self._max_depth = max_depth
        self._max_nodes = max_nodes

    def check(
        self,
        nodes: Dict[str, Any],
        edges: List[Dict[str, str]],
        config: Optional[Dict[str, Any]] = None,
    ) -> List[ValidationIssue]:
        issues: List[ValidationIssue] = []
        if len(nodes) > self._max_nodes:
            issues.append(ValidationIssue(
                message=f"Graph has {len(nodes)} nodes, exceeding recommended maximum of {self._max_nodes}",
                severity=Severity.WARNING,
                category=self.category,
                rule_id=self.rule_id,
            ))

        adjacency: Dict[str, List[str]] = defaultdict(list)
        in_degree: Dict[str, int] = {nid: 0 for nid in nodes}
        for edge in edges:
            src, tgt = edge.get("source", ""), edge.get("target", "")
            if src in nodes and tgt in nodes:
                adjacency[src].append(tgt)
                in_degree[tgt] = in_degree.get(tgt, 0) + 1

        max_path_len = self._compute_longest_path(nodes, adjacency, in_degree)
        if max_path_len > self._max_depth:
            issues.append(ValidationIssue(
                message=f"Longest path has {max_path_len} nodes, exceeding recommended max depth of {self._max_depth}",
                severity=Severity.WARNING,
                category=self.category,
                rule_id=self.rule_id,
            ))

        fan_out: Dict[str, int] = {nid: len(adjacency.get(nid, [])) for nid in nodes}
        for nid, count in fan_out.items():
            if count > 20:
                issues.append(ValidationIssue(
                    message=f"Node '{nid}' has {count} outgoing edges (high fan-out)",
                    severity=Severity.INFO,
                    category=self.category,
                    node_id=nid,
                    rule_id=self.rule_id,
                ))

        return issues

    def _compute_longest_path(
        self,
        nodes: Dict[str, Any],
        adjacency: Dict[str, List[str]],
        in_degree: Dict[str, int],
    ) -> int:
        """Compute the longest path in the DAG using DP on topological order."""
        in_deg = dict(in_degree)
        queue = deque(nid for nid, deg in in_deg.items() if deg == 0)
        dist: Dict[str, int] = {nid: 0 for nid in nodes}
        topo_order: List[str] = []
        while queue:
            current = queue.popleft()
            topo_order.append(current)
            for neighbor in adjacency.get(current, []):
                if neighbor in dist:
                    dist[neighbor] = max(dist[neighbor], dist[current] + 1)
                if neighbor in in_deg:
                    in_deg[neighbor] -= 1
                    if in_deg[neighbor] == 0:
                        queue.append(neighbor)
        return max(dist.values()) if dist else 0


class SecurityRule(ValidationRule):
    """Checks for potential security concerns in node definitions."""

    rule_id = "security"
    category = ValidationCategory.SECURITY
    description = "Identifies security concerns in graph definitions"

    _SUSPICIOUS_PATTERNS = [
        (re.compile(r"eval\s*\(", re.IGNORECASE), "eval() usage detected"),
        (re.compile(r"exec\s*\(", re.IGNORECASE), "exec() usage detected"),
        (re.compile(r"__import__\s*\(", re.IGNORECASE), "__import__() usage detected"),
        (re.compile(r"subprocess", re.IGNORECASE), "subprocess reference detected"),
        (re.compile(r"shell\s*=\s*True", re.IGNORECASE), "shell=True detected"),
    ]

    def check(
        self,
        nodes: Dict[str, Any],
        edges: List[Dict[str, str]],
        config: Optional[Dict[str, Any]] = None,
    ) -> List[ValidationIssue]:
        issues: List[ValidationIssue] = []
        for node_id, node_data in nodes.items():
            if not isinstance(node_data, dict):
                continue
            node_str = str(node_data)
            for pattern, description in self._SUSPICIOUS_PATTERNS:
                if pattern.search(node_str):
                    issues.append(ValidationIssue(
                        message=f"Node '{node_id}': {description}",
                        severity=Severity.WARNING,
                        category=self.category,
                        node_id=node_id,
                        rule_id=self.rule_id,
                    ))
        return issues


class GraphValidator:
    """Comprehensive graph validator with pluggable rule support.

    Provides cycle detection, type checking, required field validation,
    edge validation, and custom rule composition.

    Example:
        >>> validator = GraphValidator()
        >>> result = validator.validate(graph_data)
        >>> if not result.is_valid:
        ...     print(result.summary())
    """

    def __init__(self, *, strict: bool = True) -> None:
        self._strict = strict
        self._rules: List[ValidationRule] = [
            RequiredFieldRule(),
            TypeCheckRule(),
            EdgeValidationRule(),
            ConfigValidationRule(),
            PerformanceRule(),
            SecurityRule(),
        ]

    @property
    def strict(self) -> bool:
        """Return whether strict mode is enabled."""
        return self._strict

    @strict.setter
    def strict(self, value: bool) -> None:
        """Set strict mode."""
        self._strict = value

    @property
    def rule_count(self) -> int:
        """Return the number of registered rules."""
        return len(self._rules)

    def add_rule(self, rule: ValidationRule) -> None:
        """Add a custom validation rule.

        Args:
            rule: The validation rule to add.
        """
        self._rules.append(rule)
        logger.debug("Added validation rule: %s", rule.rule_id)

    def remove_rule(self, rule_id: str) -> bool:
        """Remove a validation rule by ID.

        Args:
            rule_id: The ID of the rule to remove.

        Returns:
            True if the rule was found and removed.
        """
        before = len(self._rules)
        self._rules = [r for r in self._rules if r.rule_id != rule_id]
        return len(self._rules) < before

    def clear_rules(self) -> None:
        """Remove all registered rules."""
        self._rules.clear()

    def get_rules(self) -> List[ValidationRule]:
        """Return a copy of the registered rules list."""
        return list(self._rules)

    def detect_cycles(
        self,
        nodes: Dict[str, Any],
        edges: List[Dict[str, str]],
    ) -> List[List[str]]:
        """Detect cycles in the graph using DFS.

        Args:
            nodes: Dictionary of node definitions.
            edges: List of edge dicts.

        Returns:
            List of cycles, where each cycle is a list of node IDs.
        """
        adjacency: Dict[str, List[str]] = defaultdict(list)
        for edge in edges:
            src = edge.get("source", "")
            tgt = edge.get("target", "")
            if src in nodes and tgt in nodes:
                adjacency[src].append(tgt)

        WHITE, GRAY, BLACK = 0, 1, 2
        color: Dict[str, int] = {nid: WHITE for nid in nodes}
        parent: Dict[str, Optional[str]] = {nid: None for nid in nodes}
        cycles: List[List[str]] = []

        def _dfs(node_id: str) -> None:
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
                    _dfs(neighbor)
            color[node_id] = BLACK

        for nid in nodes:
            if color.get(nid) == WHITE:
                _dfs(nid)

        return cycles

    def find_reachable(
        self,
        nodes: Dict[str, Any],
        edges: List[Dict[str, str]],
        start: str,
    ) -> Set[str]:
        """Find all nodes reachable from a starting node.

        Args:
            nodes: Dictionary of node definitions.
            edges: List of edge dicts.
            start: The starting node ID.

        Returns:
            Set of reachable node IDs.
        """
        adjacency: Dict[str, List[str]] = defaultdict(list)
        for edge in edges:
            src = edge.get("source", "")
            tgt = edge.get("target", "")
            if src in nodes:
                adjacency[src].append(tgt)

        visited: Set[str] = set()
        queue = deque([start])
        while queue:
            current = queue.popleft()
            if current in visited:
                continue
            visited.add(current)
            for neighbor in adjacency.get(current, []):
                if neighbor not in visited and neighbor in nodes:
                    queue.append(neighbor)
        return visited

    def find_isolated_nodes(
        self,
        nodes: Dict[str, Any],
        edges: List[Dict[str, str]],
    ) -> List[str]:
        """Find nodes with no incoming or outgoing edges.

        Args:
            nodes: Dictionary of node definitions.
            edges: List of edge dicts.

        Returns:
            List of isolated node IDs.
        """
        connected: Set[str] = set()
        for edge in edges:
            connected.add(edge.get("source", ""))
            connected.add(edge.get("target", ""))
        return [nid for nid in nodes if nid not in connected]

    def find_orphan_nodes(
        self,
        nodes: Dict[str, Any],
        edges: List[Dict[str, str]],
    ) -> List[str]:
        """Find nodes with no incoming edges (not reachable from any other node).

        Args:
            nodes: Dictionary of node definitions.
            edges: List of edge dicts.

        Returns:
            List of orphan node IDs.
        """
        has_incoming: Set[str] = set()
        for edge in edges:
            has_incoming.add(edge.get("target", ""))
        return [nid for nid in nodes if nid not in has_incoming]

    def find_dead_end_nodes(
        self,
        nodes: Dict[str, Any],
        edges: List[Dict[str, str]],
    ) -> List[str]:
        """Find nodes with no outgoing edges (terminal nodes).

        Args:
            nodes: Dictionary of node definitions.
            edges: List of edge dicts.

        Returns:
            List of dead-end node IDs.
        """
        has_outgoing: Set[str] = set()
        for edge in edges:
            has_outgoing.add(edge.get("source", ""))
        return [nid for nid in nodes if nid not in has_outgoing]

    def compute_node_depths(
        self,
        nodes: Dict[str, Any],
        edges: List[Dict[str, str]],
    ) -> Dict[str, int]:
        """Compute the depth (longest path from any root) for each node.

        Args:
            nodes: Dictionary of node definitions.
            edges: List of edge dicts.

        Returns:
            Dictionary mapping node_id to depth.
        """
        in_degree: Dict[str, int] = {nid: 0 for nid in nodes}
        adjacency: Dict[str, List[str]] = defaultdict(list)
        for edge in edges:
            src = edge.get("source", "")
            tgt = edge.get("target", "")
            if src in nodes and tgt in nodes:
                adjacency[src].append(tgt)
                in_degree[tgt] += 1

        depths: Dict[str, int] = {nid: 0 for nid in nodes}
        queue = deque(nid for nid, deg in in_degree.items() if deg == 0)
        while queue:
            current = queue.popleft()
            for neighbor in adjacency.get(current, []):
                depths[neighbor] = max(depths[neighbor], depths[current] + 1)
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)
        return depths

    def validate(
        self,
        graph_data: Dict[str, Any],
        *,
        extra_rules: Optional[List[ValidationRule]] = None,
    ) -> ValidationResult:
        """Run all validation rules against the graph definition.

        Args:
            graph_data: The raw graph definition dictionary.
            extra_rules: Additional rules to apply for this validation run.

        Returns:
            A ValidationResult with all found issues.
        """
        result = ValidationResult()
        nodes = graph_data.get("nodes", {})
        edges_raw = graph_data.get("edges", [])
        config = graph_data.get("config", {})

        edges: List[Dict[str, str]] = []
        for e in edges_raw:
            if isinstance(e, dict):
                edges.append(e)
            elif isinstance(e, str) and "->" in e:
                parts = e.split("->", 1)
                edges.append({"source": parts[0].strip(), "target": parts[1].strip()})

        result.nodes_checked = len(nodes)
        result.edges_checked = len(edges)

        cycles = self.detect_cycles(nodes, edges)
        for cycle in cycles:
            result.add_issue(ValidationIssue(
                message=f"Cycle detected: {' -> '.join(cycle)} -> {cycle[0]}",
                severity=Severity.ERROR,
                category=ValidationCategory.STRUCTURE,
                rule_id="cycle_detection",
                details={"cycle": cycle},
            ))

        all_rules = list(self._rules)
        if extra_rules:
            all_rules.extend(extra_rules)

        for rule in all_rules:
            result.rules_applied += 1
            try:
                issues = rule.check(nodes, edges, config)
                for issue in issues:
                    result.add_issue(issue)
            except Exception as exc:
                logger.exception("Rule '%s' failed during execution", rule.rule_id)
                result.add_issue(ValidationIssue(
                    message=f"Rule '{rule.rule_id}' raised an exception: {exc}",
                    severity=Severity.WARNING,
                    category=ValidationCategory.CUSTOM,
                    rule_id=rule.rule_id,
                ))

        logger.info(
            "Validation complete: %s (errors=%d, warnings=%d)",
            "valid" if result.is_valid else "invalid",
            result.error_count,
            result.warning_count,
        )
        return result

    def validate_nodes_only(
        self,
        nodes: Dict[str, Any],
    ) -> ValidationResult:
        """Validate only node definitions without edge checks.

        Args:
            nodes: Dictionary of node definitions.

        Returns:
            A ValidationResult.
        """
        return self.validate({"nodes": nodes, "edges": [], "config": {}})

    def validate_edges_only(
        self,
        nodes: Dict[str, Any],
        edges: List[Dict[str, str]],
    ) -> ValidationResult:
        """Validate only edges against known nodes.

        Args:
            nodes: Dictionary of node definitions.
            edges: List of edge dicts.

        Returns:
            A ValidationResult.
        """
        return self.validate({"nodes": nodes, "edges": edges, "config": {}})
