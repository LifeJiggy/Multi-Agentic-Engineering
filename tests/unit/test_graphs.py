"""Tests for src/graphs/ — engine, dsl, validator, router, state, nodes.

Covers: graph engine execution, DSL parsing, cycle detection validation,
conditional routing, state scoping, agent/tool/condition/merge nodes.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core.types import GraphConfig, GraphNodeStatus
from src.graphs.engine import (
    ExecutionMode,
    NodeExecutionRecord,
    RetryPolicy,
)
from src.graphs.dsl import (
    DSLNodeDefinition,
    DSLGraphDefinition,
    DSLParseError,
    DSLValidationError,
)
from src.graphs.validator import (
    Severity,
    ValidationCategory,
    ValidationIssue,
    ValidationResult,
)
from src.graphs.router import (
    ComparisonOp,
    RouteAction,
    RouteCondition,
)
from src.graphs.state import (
    StateChange,
    StateChangeType,
    StateScope,
    StateSnapshot,
)


# ===================================================================
# Marker
# ===================================================================

pytestmark = [pytest.mark.unit]


# ===================================================================
# Tests: Engine Enums
# ===================================================================

class TestExecutionModeEnum:
    def test_values(self):
        assert ExecutionMode.SEQUENTIAL.value == "sequential"
        assert ExecutionMode.PARALLEL.value == "parallel"
        assert ExecutionMode.ADAPTIVE.value == "adaptive"


class TestRetryPolicyEnum:
    def test_values(self):
        assert RetryPolicy.NONE.value == "none"
        assert RetryPolicy.EXPONENTIAL.value == "exponential"


# ===================================================================
# Tests: NodeExecutionRecord
# ===================================================================

class TestNodeExecutionRecord:
    def test_initial_status(self):
        rec = NodeExecutionRecord(node_id="n1")
        assert rec.status == GraphNodeStatus.PENDING

    def test_mark_running(self):
        rec = NodeExecutionRecord(node_id="n1")
        rec.mark_running()
        assert rec.status == GraphNodeStatus.RUNNING
        assert rec.start_time is not None

    def test_mark_completed(self):
        rec = NodeExecutionRecord(node_id="n1")
        rec.mark_running()
        rec.mark_completed({"output": "done"})
        assert rec.status == GraphNodeStatus.COMPLETED
        assert rec.output_data["output"] == "done"
        assert rec.duration_ms is not None
        assert rec.duration_ms >= 0

    def test_mark_failed(self):
        rec = NodeExecutionRecord(node_id="n1")
        rec.mark_running()
        rec.mark_failed("error occurred")
        assert rec.status == GraphNodeStatus.FAILED
        assert rec.error == "error occurred"

    def test_mark_timeout(self):
        rec = NodeExecutionRecord(node_id="n1")
        rec.mark_running()
        rec.mark_failed("timed out", timeout=True)
        assert rec.timeout_triggered is True

    def test_mark_skipped(self):
        rec = NodeExecutionRecord(node_id="n1")
        rec.mark_skipped()
        assert rec.status == GraphNodeStatus.SKIPPED


# ===================================================================
# Tests: Graph DSL
# ===================================================================

class TestDSLNodeDefinition:
    def test_creation(self):
        node = DSLNodeDefinition(node_id="n1", node_type="agent")
        assert node.node_id == "n1"
        assert node.node_type == "agent"

    def test_defaults(self):
        node = DSLNodeDefinition(node_id="n1")
        assert node.executor is None
        assert node.parameters == {}
        assert node.timeout_seconds is None


class TestDSLGraphDefinition:
    def test_creation(self):
        schema = DSLGraphDefinition(
            graph_id="g1",
            nodes={"n1": DSLNodeDefinition(node_id="n1")},
            edges=[],
        )
        assert schema.graph_id == "g1"
        assert len(schema.nodes) == 1


class TestGraphDSLParser:
    def test_parse_json_graph(self):
        from src.graphs.dsl import GraphDSLParser
        definition = {
            "graph_id": "test_graph",
            "nodes": [
                {"node_id": "start", "type": "generic"},
                {"node_id": "end", "type": "generic"},
            ],
            "edges": [
                {"source": "start", "target": "end"},
            ],
        }
        parser = GraphDSLParser()
        schema = parser.parse(json.dumps(definition), format="json")
        assert schema.graph_id == "test_graph"
        assert len(schema.nodes) == 2

    def test_parse_invalid_json(self):
        from src.graphs.dsl import GraphDSLParser
        parser = GraphDSLParser()
        with pytest.raises(DSLParseError):
            parser.parse("not valid json {{{", format="json")

    def test_variable_interpolation(self):
        from src.graphs.dsl import GraphDSLParser
        definition = {
            "graph_id": "test",
            "variables": {"model": "gpt-4"},
            "nodes": [
                {"node_id": "n1", "parameters": {"model": "{{model}}"}},
            ],
            "edges": [],
        }
        parser = GraphDSLParser()
        schema = parser.parse(json.dumps(definition), format="json")
        assert schema.nodes[0].parameters["model"] == "gpt-4"


# ===================================================================
# Tests: Validator
# ===================================================================

class TestValidationIssue:
    def test_creation(self):
        issue = ValidationIssue(message="Missing node", severity=Severity.ERROR)
        assert issue.severity == Severity.ERROR
        assert issue.message == "Missing node"

    def test_to_dict(self):
        issue = ValidationIssue(
            message="Cycle detected",
            severity=Severity.ERROR,
            category=ValidationCategory.STRUCTURE,
            node_id="n1",
        )
        d = issue.to_dict()
        assert d["severity"] == "error"
        assert d["category"] == "structure"
        assert d["node_id"] == "n1"


class TestValidationResult:
    def test_valid_graph(self):
        result = ValidationResult(is_valid=True, nodes_checked=3, edges_checked=2)
        assert result.is_valid
        assert result.nodes_checked == 3

    def test_invalid_graph(self):
        result = ValidationResult(
            is_valid=False,
            issues=[ValidationIssue(message="error")],
        )
        assert not result.is_valid
        assert len(result.issues) == 1


class TestGraphValidator:
    def test_valid_dag(self):
        from src.graphs.validator import GraphValidator
        validator = GraphValidator()
        nodes = {"a": {}, "b": {}, "c": {}}
        edges = [("a", "b"), ("b", "c")]
        result = validator.validate(nodes, edges)
        assert result.is_valid

    def test_cycle_detection(self):
        from src.graphs.validator import GraphValidator
        validator = GraphValidator()
        nodes = {"a": {}, "b": {}, "c": {}}
        edges = [("a", "b"), ("b", "c"), ("c", "a")]
        result = validator.validate(nodes, edges)
        assert not result.is_valid
        cycle_issues = [i for i in result.issues if "cycle" in i.message.lower() or "circular" in i.message.lower()]
        assert len(cycle_issues) > 0

    def test_missing_node_reference(self):
        from src.graphs.validator import GraphValidator
        validator = GraphValidator()
        nodes = {"a": {}, "b": {}}
        edges = [("a", "nonexistent")]
        result = validator.validate(nodes, edges)
        assert not result.is_valid

    def test_self_loop(self):
        from src.graphs.validator import GraphValidator
        validator = GraphValidator()
        nodes = {"a": {}}
        edges = [("a", "a")]
        result = validator.validate(nodes, edges)
        assert not result.is_valid

    def test_empty_graph_valid(self):
        from src.graphs.validator import GraphValidator
        validator = GraphValidator()
        result = validator.validate({}, [])
        assert result.is_valid

    def test_single_node(self):
        from src.graphs.validator import GraphValidator
        validator = GraphValidator()
        result = validator.validate({"start": {}}, [])
        assert result.is_valid


class TestValidatorEnumValues:
    def test_severity_values(self):
        assert Severity.ERROR.value == "error"
        assert Severity.WARNING.value == "warning"
        assert Severity.INFO.value == "info"

    def test_category_values(self):
        assert ValidationCategory.STRUCTURE.value == "structure"
        assert ValidationCategory.TYPE.value == "type"
        assert ValidationCategory.SECURITY.value == "security"


# ===================================================================
# Tests: Router
# ===================================================================

class TestRouteCondition:
    def test_eq_condition(self):
        cond = RouteCondition(field_path="status", operator=ComparisonOp.EQ, value="active")
        assert cond.evaluate({"status": "active"}) is True
        assert cond.evaluate({"status": "inactive"}) is False

    def test_gt_condition(self):
        cond = RouteCondition(field_path="score", operator=ComparisonOp.GT, value=0.5)
        assert cond.evaluate({"score": 0.8}) is True
        assert cond.evaluate({"score": 0.3}) is False

    def test_contains_condition(self):
        cond = RouteCondition(field_path="tags", operator=ComparisonOp.CONTAINS, value="urgent")
        assert cond.evaluate({"tags": ["urgent", "low"]}) is True
        assert cond.evaluate({"tags": ["low"]}) is False

    def test_in_condition(self):
        cond = RouteCondition(field_path="level", operator=ComparisonOp.IN, value=["high", "critical"])
        assert cond.evaluate({"level": "high"}) is True
        assert cond.evaluate({"level": "low"}) is False

    def test_is_none_condition(self):
        cond = RouteCondition(field_path="error", operator=ComparisonOp.IS_NONE)
        assert cond.evaluate({"error": None}) is True
        assert cond.evaluate({"error": "bad"}) is False


class TestRouteActionEnum:
    def test_values(self):
        assert RouteAction.CONTINUE.value == "continue"
        assert RouteAction.SKIP.value == "skip"
        assert RouteAction.EXIT.value == "exit"


class TestComparisonOpEnum:
    def test_all_operators(self):
        ops = list(ComparisonOp)
        assert ComparisonOp.EQ in ops
        assert ComparisonOp.GT in ops
        assert ComparisonOp.CONTAINS in ops


# ===================================================================
# Tests: State Management
# ===================================================================

class TestStateScope:
    def test_values(self):
        assert StateScope.GLOBAL.value == "global"
        assert StateScope.NODE.value == "node"
        assert StateScope.SESSION.value == "session"


class TestStateChangeType:
    def test_values(self):
        assert StateChangeType.CREATE.value == "create"
        assert StateChangeType.UPDATE.value == "update"
        assert StateChangeType.DELETE.value == "delete"


class TestStateChange:
    def test_creation(self):
        change = StateChange(
            change_type=StateChangeType.CREATE,
            scope=StateScope.GLOBAL,
            key="counter",
            new_value=0,
        )
        assert change.key == "counter"
        assert change.new_value == 0

    def test_to_dict(self):
        change = StateChange(
            change_type=StateChangeType.UPDATE,
            scope=StateScope.NODE,
            node_id="n1",
            key="result",
            old_value="old",
            new_value="new",
        )
        d = change.to_dict()
        assert d["change_type"] == "update"
        assert d["node_id"] == "n1"


class TestStateSnapshot:
    def test_creation(self):
        snap = StateSnapshot(
            global_state={"counter": 5},
            node_states={"n1": {"result": "ok"}},
        )
        assert snap.global_state["counter"] == 5

    def test_to_dict(self):
        snap = StateSnapshot(global_state={"a": 1})
        d = snap.to_dict()
        assert d["global_state"]["a"] == 1


class TestGraphStateManager:
    def test_set_and_get_global(self):
        from src.graphs.state import GraphStateManager
        mgr = GraphStateManager()
        mgr.set_global("key", "value")
        assert mgr.get_global("key") == "value"

    def test_set_and_get_node(self):
        from src.graphs.state import GraphStateManager
        mgr = GraphStateManager()
        mgr.set_node("n1", "result", "ok")
        assert mgr.get_node("n1", "result") == "ok"

    def test_delete_global(self):
        from src.graphs.state import GraphStateManager
        mgr = GraphStateManager()
        mgr.set_global("k", "v")
        mgr.delete_global("k")
        assert mgr.get_global("k") is None

    def test_snapshot(self):
        from src.graphs.state import GraphStateManager
        mgr = GraphStateManager()
        mgr.set_global("x", 1)
        snap = mgr.create_snapshot()
        assert snap.global_state["x"] == 1

    def test_restore_snapshot(self):
        from src.graphs.state import GraphStateManager
        mgr = GraphStateManager()
        mgr.set_global("x", 1)
        snap = mgr.create_snapshot()
        mgr.set_global("x", 2)
        mgr.restore_snapshot(snap)
        assert mgr.get_global("x") == 1


# ===================================================================
# Tests: GraphConfig
# ===================================================================

class TestGraphConfig:
    def test_creation(self):
        cfg = GraphConfig(graph_id="g1", name="pipeline")
        assert cfg.graph_id == "g1"
        assert cfg.max_concurrent_nodes == 4
        assert cfg.retry_policy == "none"

    def test_custom_values(self):
        cfg = GraphConfig(
            graph_id="g1", name="p",
            max_concurrent_nodes=8,
            node_timeout_seconds=60.0,
            graph_timeout_seconds=300.0,
            retry_policy="exponential",
        )
        assert cfg.max_concurrent_nodes == 8
        assert cfg.retry_policy == "exponential"
