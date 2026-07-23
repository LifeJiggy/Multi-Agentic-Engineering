"""Condition node for graph-based orchestration.

Evaluates expressions to determine branching paths in a graph,
supporting complex boolean logic, field comparisons, and custom evaluators.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class ConditionOperator(Enum):
    """Supported comparison operators."""

    EQUALS = "eq"
    NOT_EQUALS = "ne"
    GREATER_THAN = "gt"
    GREATER_EQUAL = "gte"
    LESS_THAN = "lt"
    LESS_EQUAL = "lte"
    CONTAINS = "contains"
    NOT_CONTAINS = "not_contains"
    STARTS_WITH = "starts_with"
    ENDS_WITH = "ends_with"
    MATCHES_REGEX = "regex"
    IS_EMPTY = "is_empty"
    IS_NOT_EMPTY = "is_not_empty"
    IN = "in"
    NOT_IN = "not_in"
    TYPE_IS = "type_is"
    AND = "and"
    OR = "or"
    NOT = "not"


@dataclass
class ConditionClause:
    """A single condition clause for evaluation."""

    field_path: str
    operator: ConditionOperator
    value: Any = None
    case_sensitive: bool = True
    negate: bool = False

    def evaluate(self, context: Dict[str, Any]) -> bool:
        """Evaluate this clause against a context.

        Args:
            context: Data context for field resolution.

        Returns:
            True if the clause is satisfied.
        """
        actual = self._resolve_field(context)
        result = self._compare(actual)
        return not result if self.negate else result

    def _resolve_field(self, context: Dict[str, Any]) -> Any:
        """Resolve a dot-notation field path."""
        parts = self.field_path.split(".")
        current: Any = context
        for part in parts:
            if isinstance(current, dict):
                current = current.get(part)
            elif isinstance(current, (list, tuple)):
                try:
                    current = current[int(part)]
                except (ValueError, IndexError):
                    return None
            else:
                return None
        return current

    def _compare(self, actual: Any) -> bool:
        """Perform the comparison."""
        expected = self.value
        if self.operator == ConditionOperator.EQUALS:
            if not self.case_sensitive and isinstance(actual, str) and isinstance(expected, str):
                return actual.lower() == expected.lower()
            return actual == expected
        elif self.operator == ConditionOperator.NOT_EQUALS:
            return actual != expected
        elif self.operator == ConditionOperator.GREATER_THAN:
            return self._to_num(actual) > self._to_num(expected)
        elif self.operator == ConditionOperator.GREATER_EQUAL:
            return self._to_num(actual) >= self._to_num(expected)
        elif self.operator == ConditionOperator.LESS_THAN:
            return self._to_num(actual) < self._to_num(expected)
        elif self.operator == ConditionOperator.LESS_EQUAL:
            return self._to_num(actual) <= self._to_num(expected)
        elif self.operator == ConditionOperator.CONTAINS:
            if isinstance(actual, str) and isinstance(expected, str):
                needle = expected if self.case_sensitive else expected.lower()
                haystack = actual if self.case_sensitive else actual.lower()
                return needle in haystack
            if isinstance(actual, (list, tuple, set)):
                return expected in actual
            return False
        elif self.operator == ConditionOperator.NOT_CONTAINS:
            if isinstance(actual, str) and isinstance(expected, str):
                needle = expected if self.case_sensitive else expected.lower()
                haystack = actual if self.case_sensitive else actual.lower()
                return needle not in haystack
            if isinstance(actual, (list, tuple, set)):
                return expected not in actual
            return True
        elif self.operator == ConditionOperator.STARTS_WITH:
            return isinstance(actual, str) and isinstance(expected, str) and actual.startswith(expected)
        elif self.operator == ConditionOperator.ENDS_WITH:
            return isinstance(actual, str) and isinstance(expected, str) and actual.endswith(expected)
        elif self.operator == ConditionOperator.MATCHES_REGEX:
            if isinstance(actual, str) and isinstance(expected, str):
                flags = 0 if self.case_sensitive else re.IGNORECASE
                return bool(re.search(expected, actual, flags))
            return False
        elif self.operator == ConditionOperator.IS_EMPTY:
            if actual is None:
                return True
            if isinstance(actual, (str, list, dict, tuple, set)):
                return len(actual) == 0
            return False
        elif self.operator == ConditionOperator.IS_NOT_EMPTY:
            if actual is None:
                return False
            if isinstance(actual, (str, list, dict, tuple, set)):
                return len(actual) > 0
            return True
        elif self.operator == ConditionOperator.IN:
            return actual in expected if expected is not None else False
        elif self.operator == ConditionOperator.NOT_IN:
            return actual not in expected if expected is not None else True
        elif self.operator == ConditionOperator.TYPE_IS:
            if isinstance(expected, str):
                type_map = {
                    "str": str, "int": int, "float": float,
                    "bool": bool, "list": list, "dict": dict,
                    "none": type(None),
                }
                expected_type = type_map.get(expected.lower())
                if expected_type:
                    return isinstance(actual, expected_type)
            if isinstance(expected, type):
                return isinstance(actual, expected)
            return False
        return False

    @staticmethod
    def _to_num(value: Any) -> float:
        """Convert to number."""
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value)
            except ValueError:
                return 0.0
        return 0.0


@dataclass
class ConditionBranch:
    """A branch with conditions and target node."""

    branch_id: str
    target_node_id: str
    clauses: List[ConditionClause] = field(default_factory=list)
    logical_op: str = "and"
    priority: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def evaluate(self, context: Dict[str, Any]) -> bool:
        """Evaluate all clauses in this branch."""
        if not self.clauses:
            return True
        results = [clause.evaluate(context) for clause in self.clauses]
        if self.logical_op == "and":
            return all(results)
        elif self.logical_op == "or":
            return any(results)
        elif self.logical_op == "not":
            return not all(results)
        return False


@dataclass
class ConditionResult:
    """Result of condition evaluation."""

    selected_branch: Optional[str] = None
    target_node_id: Optional[str] = None
    is_default: bool = False
    evaluation_trace: List[Dict[str, Any]] = field(default_factory=list)
    values: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the result."""
        return {
            "selected_branch": self.selected_branch,
            "target_node_id": self.target_node_id,
            "is_default": self.is_default,
            "trace_count": len(self.evaluation_trace),
            "values": self.values,
        }


class ConditionEvaluator:
    """Evaluates complex boolean expressions from a DSL-like string.

    Supports syntax like:
        - "field == value"
        - "field > 10 and status == 'active'"
        - "count > 0 or has_data == true"
    """

    _OPERATORS = {
        "==": ConditionOperator.EQUALS,
        "!=": ConditionOperator.NOT_EQUALS,
        ">": ConditionOperator.GREATER_THAN,
        ">=": ConditionOperator.GREATER_EQUAL,
        "<": ConditionOperator.LESS_THAN,
        "<=": ConditionOperator.LESS_EQUAL,
        "contains": ConditionOperator.CONTAINS,
        "not_contains": ConditionOperator.NOT_CONTAINS,
        "starts_with": ConditionOperator.STARTS_WITH,
        "ends_with": ConditionOperator.ENDS_WITH,
        "matches": ConditionOperator.MATCHES_REGEX,
        "in": ConditionOperator.IN,
        "not_in": ConditionOperator.NOT_IN,
        "is_empty": ConditionOperator.IS_EMPTY,
        "is_not_empty": ConditionOperator.IS_NOT_EMPTY,
    }

    def __init__(self) -> None:
        self._custom_fields: Dict[str, Callable[[Dict[str, Any]], Any]] = {}

    def register_field(self, name: str, resolver: Callable[[Dict[str, Any]], Any]) -> None:
        """Register a custom field resolver."""
        self._custom_fields[name] = resolver

    def evaluate_expression(
        self, expression: str, context: Dict[str, Any]
    ) -> bool:
        """Evaluate a boolean expression string.

        Args:
            expression: The expression to evaluate.
            context: Data context.

        Returns:
            The boolean result.
        """
        expression = expression.strip()
        if not expression:
            return True

        parts = re.split(r'\s+(and|or)\s+', expression, flags=re.IGNORECASE)
        results: List[bool] = []
        current_op = "and"

        for part in parts:
            part = part.strip()
            if part.lower() in ("and", "or"):
                current_op = part.lower()
                continue
            clause_result = self._evaluate_clause(part, context)
            results.append(clause_result)

        if not results:
            return True
        final = results[0]
        op_idx = 0
        for i in range(1, len(results)):
            if i - 1 < len(parts):
                for p in parts:
                    if p.strip().lower() in ("and", "or"):
                        op_idx += 1
                        break
            if op_idx % 2 == 1:
                final = final and results[i]
            else:
                final = final or results[i]
        return final

    def _evaluate_clause(self, clause_str: str, context: Dict[str, Any]) -> bool:
        """Evaluate a single comparison clause."""
        for op_str, op in sorted(self._OPERATORS.items(), key=lambda x: -len(x[0])):
            if f" {op_str} " in clause_str:
                parts = clause_str.split(f" {op_str} ", 1)
                if len(parts) == 2:
                    field_name = parts[0].strip()
                    raw_value = parts[1].strip()
                    actual = self._resolve_field_name(field_name, context)
                    expected = self._parse_value(raw_value)
                    condition = ConditionClause(
                        field_path=field_name,
                        operator=op,
                        value=expected,
                    )
                    return condition.evaluate(context)

        if clause_str.lower().startswith("not "):
            inner = clause_str[4:].strip()
            return not self._evaluate_clause(inner, context)

        actual = self._resolve_field_name(clause_str, context)
        return bool(actual)

    def _resolve_field_name(self, name: str, context: Dict[str, Any]) -> Any:
        """Resolve a field name from context."""
        if name in self._custom_fields:
            return self._custom_fields[name](context)
        parts = name.split(".")
        current: Any = context
        for part in parts:
            if isinstance(current, dict):
                current = current.get(part)
            else:
                return None
        return current

    def _parse_value(self, raw: str) -> Any:
        """Parse a raw value string into a Python type."""
        if raw.lower() in ("true", "yes"):
            return True
        if raw.lower() in ("false", "no"):
            return False
        if raw.lower() in ("none", "null"):
            return None
        if (raw.startswith("'") and raw.endswith("'")) or (raw.startswith('"') and raw.endswith('"')):
            return raw[1:-1]
        try:
            return int(raw)
        except ValueError:
            pass
        try:
            return float(raw)
        except ValueError:
            pass
        if raw.startswith("[") and raw.endswith("]"):
            inner = raw[1:-1].strip()
            if inner:
                return [self._parse_value(v.strip()) for v in inner.split(",")]
            return []
        return raw


class ConditionNode:
    """Graph node that evaluates conditions to determine the next path.

    Features:
        - Multiple conditional branches with priority ordering
        - Default/fallback path
        - Expression string evaluation
        - Custom field resolvers
        - Evaluation tracing

    Example:
        >>> node = ConditionNode("branch_router")
        >>> node.add_branch(ConditionBranch(
        ...     branch_id="high",
        ...     target_node_id="urgent_handler",
        ...     clauses=[ConditionClause("priority", ConditionOperator.GREATER_THAN, 8)],
        ... ))
        >>> node.set_default("standard_handler")
        >>> result = node.execute({"priority": 9})
    """

    def __init__(
        self,
        node_id: str,
        *,
        evaluator: Optional[ConditionEvaluator] = None,
    ) -> None:
        self._node_id = node_id
        self._branches: List[ConditionBranch] = []
        self._default_target: Optional[str] = None
        self._evaluator = evaluator or ConditionEvaluator()
        self._execution_count = 0
        self._last_result: Optional[ConditionResult] = None
        self._expression_branches: List[Tuple[str, str, int]] = []

    @property
    def node_id(self) -> str:
        """Return the node identifier."""
        return self._node_id

    @property
    def branch_count(self) -> int:
        """Return the number of branches."""
        return len(self._branches) + len(self._expression_branches)

    @property
    def has_default(self) -> bool:
        """Return True if a default path is configured."""
        return self._default_target is not None

    def add_branch(self, branch: ConditionBranch) -> None:
        """Add a conditional branch.

        Args:
            branch: The branch configuration.
        """
        self._branches.append(branch)
        self._branches.sort(key=lambda b: b.priority, reverse=True)

    def remove_branch(self, branch_id: str) -> bool:
        """Remove a branch by ID."""
        before = len(self._branches)
        self._branches = [b for b in self._branches if b.branch_id != branch_id]
        return len(self._branches) < before

    def set_default(self, target_node_id: str) -> None:
        """Set the default routing target."""
        self._default_target = target_node_id

    def clear_default(self) -> None:
        """Remove the default routing target."""
        self._default_target = None

    def add_expression_branch(
        self,
        branch_id: str,
        target_node_id: str,
        expression: str,
        priority: int = 0,
    ) -> None:
        """Add a branch defined by an expression string.

        Args:
            branch_id: Unique branch identifier.
            target_node_id: Target node for this branch.
            expression: Boolean expression string.
            priority: Branch priority (higher checked first).
        """
        self._expression_branches.append((branch_id, target_node_id, expression))
        self._expression_branches.sort(key=lambda x: x[2])

    def register_field(self, name: str, resolver: Callable[[Dict[str, Any]], Any]) -> None:
        """Register a custom field resolver with the evaluator."""
        self._evaluator.register_field(name, resolver)

    def execute(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Evaluate conditions and select a branch.

        Args:
            input_data: Data context for evaluation.

        Returns:
            Dictionary with 'branch', 'target_node', 'is_default', and 'trace'.
        """
        result = ConditionResult()

        for branch in self._branches:
            trace_entry: Dict[str, Any] = {
                "branch_id": branch.branch_id,
                "target": branch.target_node_id,
            }
            try:
                matches = branch.evaluate(input_data)
                trace_entry["matched"] = matches
                result.evaluation_trace.append(trace_entry)
                if matches:
                    result.selected_branch = branch.branch_id
                    result.target_node_id = branch.target_node_id
                    break
            except Exception as exc:
                trace_entry["error"] = str(exc)
                result.evaluation_trace.append(trace_entry)
                logger.warning("Branch '%s' evaluation error: %s", branch.branch_id, exc)

        if result.selected_branch is None:
            for branch_id, target_id, expression in self._expression_branches:
                trace_entry = {
                    "branch_id": branch_id,
                    "target": target_id,
                    "expression": expression,
                }
                try:
                    matches = self._evaluator.evaluate_expression(expression, input_data)
                    trace_entry["matched"] = matches
                    result.evaluation_trace.append(trace_entry)
                    if matches:
                        result.selected_branch = branch_id
                        result.target_node_id = target_id
                        break
                except Exception as exc:
                    trace_entry["error"] = str(exc)
                    result.evaluation_trace.append(trace_entry)

        if result.selected_branch is None and self._default_target:
            result.selected_branch = "__default__"
            result.target_node_id = self._default_target
            result.is_default = True
            result.evaluation_trace.append({
                "branch_id": "__default__",
                "target": self._default_target,
                "matched": True,
            })

        result.values = {
            "branch": result.selected_branch,
            "target_node": result.target_node_id,
            "is_default": result.is_default,
        }

        self._execution_count += 1
        self._last_result = result

        logger.debug(
            "ConditionNode '%s' selected branch '%s' -> '%s'",
            self._node_id, result.selected_branch, result.target_node_id,
        )
        return result.values

    def get_stats(self) -> Dict[str, Any]:
        """Return execution statistics."""
        return {
            "node_id": self._node_id,
            "branch_count": self.branch_count,
            "execution_count": self._execution_count,
            "last_result": self._last_result.to_dict() if self._last_result else None,
        }

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the node configuration."""
        return {
            "node_id": self._node_id,
            "branches": [
                {
                    "branch_id": b.branch_id,
                    "target_node_id": b.target_node_id,
                    "priority": b.priority,
                    "clause_count": len(b.clauses),
                }
                for b in self._branches
            ],
            "default_target": self._default_target,
            "expression_branches": [
                {"branch_id": bid, "target": tid, "expression": expr}
                for bid, tid, expr in self._expression_branches
            ],
        }

    def __repr__(self) -> str:
        return (
            f"ConditionNode(id={self._node_id!r}, branches={self.branch_count}, "
            f"default={self._default_target!r})"
        )
