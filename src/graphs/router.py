"""Conditional router for the Multi-Agent Engineering System.

Provides expression-based conditional routing with default/fallback paths,
dynamic routing, and support for complex branching logic in graph execution.
"""

from __future__ import annotations

import ast
import logging
import operator
import re
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

logger = logging.getLogger(__name__)


class RouteAction(Enum):
    """Actions a router can take when routing."""

    CONTINUE = "continue"
    SKIP = "skip"
    REPEAT = "repeat"
    EXIT = "exit"
    ERROR = "error"


class ComparisonOp(Enum):
    """Supported comparison operators for expressions."""

    EQ = "=="
    NEQ = "!="
    GT = ">"
    GTE = ">="
    LT = "<"
    LTE = "<="
    IN = "in"
    NOT_IN = "not in"
    CONTAINS = "contains"
    STARTS_WITH = "starts_with"
    ENDS_WITH = "ends_with"
    MATCHES = "matches"
    IS_NONE = "is_none"
    IS_NOT_NONE = "is_not_none"
    TYPE_IS = "type_is"


class LogicalOp(Enum):
    """Logical operators for combining conditions."""

    AND = "and"
    OR = "or"
    NOT = "not"


@dataclass
class RouteCondition:
    """A single condition for routing evaluation."""

    field_path: str
    operator: ComparisonOp
    value: Any = None
    case_sensitive: bool = True

    def evaluate(self, context: Dict[str, Any]) -> bool:
        """Evaluate this condition against a context.

        Args:
            context: The data context to evaluate against.

        Returns:
            True if the condition is satisfied.
        """
        actual = self._resolve_field(context)
        return self._compare(actual)

    def _resolve_field(self, context: Dict[str, Any]) -> Any:
        """Resolve a dot-notation field path against the context."""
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
        """Perform the comparison based on the operator."""
        expected = self.value
        if self.operator == ComparisonOp.EQ:
            if not self.case_sensitive and isinstance(actual, str) and isinstance(expected, str):
                return actual.lower() == expected.lower()
            return actual == expected
        elif self.operator == ComparisonOp.NEQ:
            return actual != expected
        elif self.operator == ComparisonOp.GT:
            return self._to_number(actual) > self._to_number(expected)
        elif self.operator == ComparisonOp.GTE:
            return self._to_number(actual) >= self._to_number(expected)
        elif self.operator == ComparisonOp.LT:
            return self._to_number(actual) < self._to_number(expected)
        elif self.operator == ComparisonOp.LTE:
            return self._to_number(actual) <= self._to_number(expected)
        elif self.operator == ComparisonOp.IN:
            return actual in expected if expected is not None else False
        elif self.operator == ComparisonOp.NOT_IN:
            return actual not in expected if expected is not None else True
        elif self.operator == ComparisonOp.CONTAINS:
            if isinstance(actual, str) and isinstance(expected, str):
                return expected in actual
            if isinstance(actual, (list, tuple, set)):
                return expected in actual
            return False
        elif self.operator == ComparisonOp.STARTS_WITH:
            return isinstance(actual, str) and isinstance(expected, str) and actual.startswith(expected)
        elif self.operator == ComparisonOp.ENDS_WITH:
            return isinstance(actual, str) and isinstance(expected, str) and actual.endswith(expected)
        elif self.operator == ComparisonOp.MATCHES:
            if isinstance(actual, str) and isinstance(expected, str):
                return bool(re.search(expected, actual))
            return False
        elif self.operator == ComparisonOp.IS_NONE:
            return actual is None
        elif self.operator == ComparisonOp.IS_NOT_NONE:
            return actual is not None
        elif self.operator == ComparisonOp.TYPE_IS:
            return isinstance(actual, expected) if isinstance(expected, type) else False
        return False

    @staticmethod
    def _to_number(value: Any) -> float:
        """Convert a value to a number for comparison."""
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value)
            except ValueError:
                return 0.0
        return 0.0


@dataclass
class RouteRule:
    """A complete routing rule with conditions and target."""

    rule_id: str
    target_node_id: str
    conditions: List[RouteCondition] = field(default_factory=list)
    logical_op: LogicalOp = LogicalOp.AND
    priority: int = 0
    action: RouteAction = RouteAction.CONTINUE
    metadata: Dict[str, Any] = field(default_factory=dict)

    def evaluate(self, context: Dict[str, Any]) -> bool:
        """Evaluate all conditions in this rule.

        Args:
            context: The data context.

        Returns:
            True if the rule matches based on its conditions.
        """
        if not self.conditions:
            return True
        results = [cond.evaluate(context) for cond in self.conditions]
        if self.logical_op == LogicalOp.AND:
            return all(results)
        elif self.logical_op == LogicalOp.OR:
            return any(results)
        elif self.logical_op == LogicalOp.NOT:
            return not all(results)
        return False


@dataclass
class RoutingResult:
    """Result of a routing evaluation."""

    selected_node: Optional[str] = None
    action: RouteAction = RouteAction.CONTINUE
    matched_rule: Optional[str] = None
    is_default: bool = False
    evaluation_trace: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the routing result."""
        return {
            "selected_node": self.selected_node,
            "action": self.action.value,
            "matched_rule": self.matched_rule,
            "is_default": self.is_default,
            "trace_count": len(self.evaluation_trace),
        }


class ExpressionEvaluator:
    """Safe expression evaluator for routing conditions.

    Supports arithmetic, comparisons, boolean logic, and field access
    without using eval() for security.
    """

    _SAFE_OPERATORS = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
        ast.Pow: operator.pow,
        ast.USub: operator.neg,
        ast.Eq: operator.eq,
        ast.NotEq: operator.ne,
        ast.Gt: operator.gt,
        ast.GtE: operator.ge,
        ast.Lt: operator.lt,
        ast.LtE: operator.le,
        ast.In: lambda a, b: a in b,
        ast.NotIn: lambda a, b: a not in b,
        ast.And: lambda a, b: a and b,
        ast.Or: lambda a, b: a or b,
        ast.Not: operator.not_,
    }

    def __init__(self, context: Optional[Dict[str, Any]] = None) -> None:
        self._context = context or {}

    def set_context(self, context: Dict[str, Any]) -> None:
        """Set or update the evaluation context."""
        self._context = context

    def evaluate(self, expression: str) -> Any:
        """Evaluate an expression safely.

        Args:
            expression: A string expression to evaluate.

        Returns:
            The result of the evaluation.
        """
        try:
            tree = ast.parse(expression, mode="eval")
            return self._eval_node(tree.body)
        except Exception as exc:
            logger.warning("Expression evaluation failed for '%s': %s", expression, exc)
            raise ValueError(f"Cannot evaluate expression: {exc}") from exc

    def _eval_node(self, node: ast.AST) -> Any:
        """Recursively evaluate an AST node."""
        if isinstance(node, ast.Constant):
            return node.value
        elif isinstance(node, ast.Name):
            if node.id in ("True", "False", "None"):
                return {"True": True, "False": False, "None": None}[node.id]
            return self._context.get(node.id)
        elif isinstance(node, ast.Attribute):
            obj = self._eval_node(node.value)
            if isinstance(obj, dict):
                return obj.get(node.attr)
            return getattr(obj, node.attr, None)
        elif isinstance(node, ast.Subscript):
            obj = self._eval_node(node.value)
            key = self._eval_node(node.slice)
            if isinstance(obj, dict):
                return obj.get(key)
            if isinstance(obj, (list, tuple)):
                return obj[key] if isinstance(key, int) else None
            return None
        elif isinstance(node, ast.BinOp):
            op_type = type(node.op)
            if op_type not in self._SAFE_OPERATORS:
                raise ValueError(f"Unsupported binary operator: {op_type.__name__}")
            left = self._eval_node(node.left)
            right = self._eval_node(node.right)
            return self._SAFE_OPERATORS[op_type](left, right)
        elif isinstance(node, ast.UnaryOp):
            op_type = type(node.op)
            if op_type not in self._SAFE_OPERATORS:
                raise ValueError(f"Unsupported unary operator: {op_type.__name__}")
            operand = self._eval_node(node.operand)
            return self._SAFE_OPERATORS[op_type](operand)
        elif isinstance(node, ast.Compare):
            left = self._eval_node(node.left)
            for op, comparator in zip(node.ops, node.comparators):
                right = self._eval_node(comparator)
                op_type = type(op)
                if op_type not in self._SAFE_OPERATORS:
                    raise ValueError(f"Unsupported comparison: {op_type.__name__}")
                result = self._SAFE_OPERATORS[op_type](left, right)
                if not result:
                    return False
                left = right
            return True
        elif isinstance(node, ast.BoolOp):
            op_type = type(node.op)
            if op_type not in self._SAFE_OPERATORS:
                raise ValueError(f"Unsupported boolean operator: {op_type.__name__}")
            values = [self._eval_node(v) for v in node.values]
            result = values[0]
            for v in values[1:]:
                result = self._SAFE_OPERATORS[op_type](result, v)
            return result
        elif isinstance(node, ast.Call):
            func = self._eval_node(node.func)
            args = [self._eval_node(a) for a in node.args]
            if callable(func):
                return func(*args)
            raise ValueError(f"Object is not callable: {func}")
        elif isinstance(node, ast.List):
            return [self._eval_node(e) for e in node.elts]
        elif isinstance(node, ast.Dict):
            return {
                self._eval_node(k): self._eval_node(v)
                for k, v in zip(node.keys, node.values)
            }
        raise ValueError(f"Unsupported AST node: {type(node).__name__}")


class ConditionalRouter:
    """Routes graph execution based on conditional expressions.

    Features:
        - Multiple routing rules with priority ordering
        - Default/fallback paths
        - Expression-based conditions
        - Dynamic routing with runtime-evaluated targets
        - Case-sensitive/insensitive string matching
        - Regex pattern matching
        - Nested field access via dot notation
        - Evaluation tracing for debugging

    Example:
        >>> router = ConditionalRouter(name="task_router")
        >>> router.add_rule(RouteRule(
        ...     rule_id="high_priority",
        ...     target_node_id="urgent_handler",
        ...     conditions=[RouteCondition("priority", ComparisonOp.GTE, 8)],
        ... ))
        >>> router.add_default("standard_handler")
        >>> result = router.route({"priority": 9})
        >>> print(result.selected_node)  # "urgent_handler"
    """

    def __init__(
        self,
        name: Optional[str] = None,
        *,
        evaluator: Optional[ExpressionEvaluator] = None,
    ) -> None:
        self._name = name or f"router-{uuid.uuid4().hex[:8]}"
        self._rules: List[RouteRule] = []
        self._default_node_id: Optional[str] = None
        self._default_action: RouteAction = RouteAction.CONTINUE
        self._evaluator = evaluator or ExpressionEvaluator()
        self._route_history: List[RoutingResult] = []
        self._custom_evaluators: Dict[str, Callable[[Dict[str, Any]], Any]] = {}

    @property
    def name(self) -> str:
        """Return the router name."""
        return self._name

    @property
    def rule_count(self) -> int:
        """Return the number of routing rules."""
        return len(self._rules)

    @property
    def has_default(self) -> bool:
        """Return True if a default path is configured."""
        return self._default_node_id is not None

    @property
    def route_history(self) -> List[RoutingResult]:
        """Return the routing history."""
        return list(self._route_history)

    def add_rule(self, rule: RouteRule) -> None:
        """Add a routing rule.

        Rules are evaluated in priority order (highest first).
        If multiple rules match, the highest-priority one is selected.

        Args:
            rule: The routing rule to add.
        """
        self._rules.append(rule)
        self._rules.sort(key=lambda r: r.priority, reverse=True)
        logger.debug("Added rule '%s' to router '%s'", rule.rule_id, self._name)

    def remove_rule(self, rule_id: str) -> bool:
        """Remove a routing rule by ID.

        Args:
            rule_id: The ID of the rule to remove.

        Returns:
            True if the rule was found and removed.
        """
        before = len(self._rules)
        self._rules = [r for r in self._rules if r.rule_id != rule_id]
        return len(self._rules) < before

    def add_default(
        self,
        node_id: str,
        action: RouteAction = RouteAction.CONTINUE,
    ) -> None:
        """Set the default routing target.

        Args:
            node_id: The node to route to when no rules match.
            action: The action to take with the default route.
        """
        self._default_node_id = node_id
        self._default_action = action
        logger.debug("Set default route for '%s' to '%s'", self._name, node_id)

    def clear_default(self) -> None:
        """Remove the default routing target."""
        self._default_node_id = None
        self._default_action = RouteAction.CONTINUE

    def register_evaluator(
        self,
        name: str,
        func: Callable[[Dict[str, Any]], Any],
    ) -> None:
        """Register a custom field evaluator.

        Args:
            name: The field name this evaluator handles.
            func: Function that receives context and returns a value.
        """
        self._custom_evaluators[name] = func

    def _resolve_context(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """Resolve custom evaluators in the context."""
        resolved = dict(context)
        for field_name, evaluator_func in self._custom_evaluators.items():
            try:
                resolved[field_name] = evaluator_func(context)
            except Exception as exc:
                logger.warning("Custom evaluator '%s' failed: %s", field_name, exc)
                resolved[field_name] = None
        return resolved

    def route(self, context: Dict[str, Any]) -> RoutingResult:
        """Evaluate rules and select a routing target.

        Args:
            context: The data context for evaluation.

        Returns:
            A RoutingResult with the selected target and evaluation trace.
        """
        resolved_context = self._resolve_context(context)
        result = RoutingResult()

        for rule in self._rules:
            trace_entry: Dict[str, Any] = {
                "rule_id": rule.rule_id,
                "target": rule.target_node_id,
            }
            try:
                matches = rule.evaluate(resolved_context)
                trace_entry["matched"] = matches
                result.evaluation_trace.append(trace_entry)
                if matches:
                    result.selected_node = rule.target_node_id
                    result.action = rule.action
                    result.matched_rule = rule.rule_id
                    break
            except Exception as exc:
                trace_entry["error"] = str(exc)
                result.evaluation_trace.append(exc)  # type: ignore[arg-type]
                logger.warning(
                    "Rule '%s' evaluation error: %s", rule.rule_id, exc
                )

        if result.selected_node is None and self._default_node_id is not None:
            result.selected_node = self._default_node_id
            result.action = self._default_action
            result.is_default = True
            result.evaluation_trace.append({
                "rule_id": "__default__",
                "target": self._default_node_id,
                "matched": True,
            })

        self._route_history.append(result)
        logger.debug(
            "Router '%s' selected '%s' (default=%s)",
            self._name, result.selected_node, result.is_default,
        )
        return result

    async def route_async(self, context: Dict[str, Any]) -> RoutingResult:
        """Asynchronous version of route for use in async graph execution.

        Args:
            context: The data context for evaluation.

        Returns:
            A RoutingResult with the selected target.
        """
        return self.route(context)

    def get_rules_for_target(self, target_node_id: str) -> List[RouteRule]:
        """Get all rules that route to a specific target.

        Args:
            target_node_id: The target node ID.

        Returns:
            List of matching rules.
        """
        return [r for r in self._rules if r.target_node_id == target_node_id]

    def evaluate_expression(self, expression: str, context: Dict[str, Any]) -> Any:
        """Evaluate an arbitrary expression against a context.

        Args:
            expression: The expression string.
            context: The data context.

        Returns:
            The result of the expression evaluation.
        """
        self._evaluator.set_context(context)
        return self._evaluator.evaluate(expression)

    def add_condition_rule(
        self,
        rule_id: str,
        target_node_id: str,
        field_path: str,
        op: ComparisonOp,
        value: Any,
        *,
        priority: int = 0,
        case_sensitive: bool = True,
    ) -> RouteRule:
        """Convenience method to add a single-condition rule.

        Args:
            rule_id: Unique rule identifier.
            target_node_id: Target node for the route.
            field_path: Dot-notation field to check.
            op: Comparison operator.
            value: Value to compare against.
            priority: Rule priority (higher = checked first).
            case_sensitive: Whether string comparisons are case-sensitive.

        Returns:
            The created RouteRule.
        """
        rule = RouteRule(
            rule_id=rule_id,
            target_node_id=target_node_id,
            conditions=[
                RouteCondition(
                    field_path=field_path,
                    operator=op,
                    value=value,
                    case_sensitive=case_sensitive,
                )
            ],
            priority=priority,
        )
        self.add_rule(rule)
        return rule

    def add_multi_condition_rule(
        self,
        rule_id: str,
        target_node_id: str,
        conditions: List[Tuple[str, ComparisonOp, Any]],
        *,
        logical_op: LogicalOp = LogicalOp.AND,
        priority: int = 0,
    ) -> RouteRule:
        """Convenience method to add a multi-condition rule.

        Args:
            rule_id: Unique rule identifier.
            target_node_id: Target node for the route.
            conditions: List of (field_path, operator, value) tuples.
            logical_op: How to combine conditions.
            priority: Rule priority.

        Returns:
            The created RouteRule.
        """
        rule = RouteRule(
            rule_id=rule_id,
            target_node_id=target_node_id,
            conditions=[
                RouteCondition(field_path=f, operator=o, value=v)
                for f, o, v in conditions
            ],
            logical_op=logical_op,
            priority=priority,
        )
        self.add_rule(rule)
        return rule

    def clear_history(self) -> None:
        """Clear the routing history."""
        self._route_history.clear()

    def reset(self) -> None:
        """Reset the router: clear rules, defaults, and history."""
        self._rules.clear()
        self._default_node_id = None
        self._default_action = RouteAction.CONTINUE
        self._route_history.clear()

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the router configuration."""
        return {
            "name": self._name,
            "rules": [
                {
                    "rule_id": r.rule_id,
                    "target_node_id": r.target_node_id,
                    "priority": r.priority,
                    "action": r.action.value,
                    "conditions": [
                        {
                            "field": c.field_path,
                            "operator": c.operator.value,
                            "value": c.value,
                        }
                        for c in r.conditions
                    ],
                }
                for r in self._rules
            ],
            "default_node_id": self._default_node_id,
            "default_action": self._default_action.value,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ConditionalRouter":
        """Create a router from a dictionary definition.

        Args:
            data: Dictionary with keys: name, rules, default_node_id, etc.

        Returns:
            A configured ConditionalRouter.
        """
        router = cls(name=data.get("name"))
        for rule_data in data.get("rules", []):
            conditions = []
            for cond_data in rule_data.get("conditions", []):
                conditions.append(RouteCondition(
                    field_path=cond_data["field"],
                    operator=ComparisonOp(cond_data["operator"]),
                    value=cond_data.get("value"),
                ))
            router.add_rule(RouteRule(
                rule_id=rule_data["rule_id"],
                target_node_id=rule_data["target_node_id"],
                conditions=conditions,
                priority=rule_data.get("priority", 0),
                action=RouteAction(rule_data.get("action", "continue")),
            ))
        if data.get("default_node_id"):
            router.add_default(
                data["default_node_id"],
                RouteAction(data.get("default_action", "continue")),
            )
        return router
