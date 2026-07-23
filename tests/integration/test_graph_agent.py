"""Integration tests for graph + agent integration.

Covers: graph with agent nodes, parallel execution, conditional routing.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.agents.base import (
    AgentConfig as BaseAgentConfig,
    AgentResult,
    AgentState as BaseAgentState,
    BaseAgent,
)
from src.core.types import GraphConfig, GraphNodeStatus
from src.graphs.engine import (
    ExecutionMode,
    NodeExecutionRecord,
    RetryPolicy,
)
from src.graphs.dsl import DSLParser, DSLNodeDefinition
from src.graphs.router import ComparisonOp, RouteAction, RouteCondition
from src.graphs.state import GraphStateManager, StateScope
from src.graphs.validator import GraphValidator
from tests.conftest import SimpleTestAgent, MockTool


# ===================================================================
# Marker
# ===================================================================

pytestmark = [pytest.mark.integration]


# ===================================================================
# Fixtures
# ===================================================================

@pytest.fixture
def mock_agent():
    return SimpleTestAgent(
        config=BaseAgentConfig(name="graph_agent", max_steps=5, max_tokens=10000),
        max_run_steps=2,
    )


@pytest.fixture
def graph_config():
    return GraphConfig(
        graph_id="integration_graph",
        name="agent_pipeline",
        max_concurrent_nodes=4,
        node_timeout_seconds=30.0,
        graph_timeout_seconds=120.0,
    )


# ===================================================================
# Tests: Graph with Agent Nodes
# ===================================================================

class TestGraphAgentNodes:
    def test_node_execution_record_lifecycle(self):
        """Full lifecycle of a node execution record."""
        rec = NodeExecutionRecord(node_id="agent_1")
        assert rec.status == GraphNodeStatus.PENDING

        rec.mark_running()
        assert rec.status == GraphNodeStatus.RUNNING
        assert rec.start_time is not None

        rec.mark_completed({"output": "Agent completed task"})
        assert rec.status == GraphNodeStatus.COMPLETED
        assert rec.duration_ms is not None
        assert rec.duration_ms >= 0
        assert rec.output_data["output"] == "Agent completed task"

    def test_node_failure_recording(self):
        """Failed node execution is properly recorded."""
        rec = NodeExecutionRecord(node_id="agent_2")
        rec.mark_running()
        rec.mark_failed("Agent crashed", timeout=True)
        assert rec.status == GraphNodeStatus.FAILED
        assert rec.error == "Agent crashed"
        assert rec.timeout_triggered is True

    def test_node_skipped(self):
        """Skipped nodes are recorded correctly."""
        rec = NodeExecutionRecord(node_id="agent_3")
        rec.mark_skipped()
        assert rec.status == GraphNodeStatus.SKIPPED


# ===================================================================
# Tests: Graph DSL + Agent Integration
# ===================================================================

class TestGraphDSLAgentIntegration:
    def test_parse_graph_with_agent_nodes(self):
        """Parse a graph definition containing agent-type nodes."""
        definition = {
            "graph_id": "agent_graph",
            "nodes": [
                {"node_id": "planner", "type": "agent", "parameters": {"agent_type": "plan_execute"}},
                {"node_id": "executor", "type": "agent", "parameters": {"agent_type": "react"}},
                {"node_id": "reviewer", "type": "agent", "parameters": {"agent_type": "reflect"}},
            ],
            "edges": [
                {"source": "planner", "target": "executor"},
                {"source": "executor", "target": "reviewer"},
            ],
        }
        parser = DSLParser()
        schema = parser.parse(json.dumps(definition), format="json")
        assert schema.graph_id == "agent_graph"
        assert len(schema.nodes) == 3
        assert len(schema.edges) == 2

    def test_parse_graph_with_conditional_edges(self):
        """Parse a graph with conditional routing edges."""
        definition = {
            "graph_id": "conditional_graph",
            "nodes": [
                {"node_id": "start", "type": "generic"},
                {"node_id": "high_priority", "type": "agent"},
                {"node_id": "low_priority", "type": "agent"},
            ],
            "edges": [
                {"source": "start", "target": "high_priority", "condition": {"field": "priority", "op": ">=", "value": 8}},
                {"source": "start", "target": "low_priority", "condition": {"field": "priority", "op": "<", "value": 8}},
            ],
        }
        parser = DSLParser()
        schema = parser.parse(json.dumps(definition), format="json")
        assert len(schema.edges) == 2


# ===================================================================
# Tests: Conditional Routing
# ===================================================================

class TestConditionalRouting:
    def test_route_by_priority(self):
        """Route tasks based on priority level."""
        high_priority_cond = RouteCondition(
            field_path="priority",
            operator=ComparisonOp.GTE,
            value=8,
        )
        low_priority_cond = RouteCondition(
            field_path="priority",
            operator=ComparisonOp.LT,
            value=8,
        )

        high_task = {"priority": 9, "task": "urgent fix"}
        low_task = {"priority": 3, "task": "cleanup"}

        assert high_priority_cond.evaluate(high_task) is True
        assert low_priority_cond.evaluate(high_task) is False
        assert high_priority_cond.evaluate(low_task) is False
        assert low_priority_cond.evaluate(low_task) is True

    def test_route_by_content_type(self):
        """Route based on content type."""
        code_cond = RouteCondition(
            field_path="content_type",
            operator=ComparisonOp.EQ,
            value="code",
        )
        doc_cond = RouteCondition(
            field_path="content_type",
            operator=ComparisonOp.EQ,
            value="documentation",
        )

        code_task = {"content_type": "code", "file": "main.py"}
        doc_task = {"content_type": "documentation", "file": "README.md"}

        assert code_cond.evaluate(code_task) is True
        assert doc_cond.evaluate(code_task) is False
        assert code_cond.evaluate(doc_task) is False
        assert doc_cond.evaluate(doc_task) is True

    def test_route_by_tag_containment(self):
        """Route based on tag membership."""
        urgent_cond = RouteCondition(
            field_path="tags",
            operator=ComparisonOp.CONTAINS,
            value="urgent",
        )

        assert urgent_cond.evaluate({"tags": ["urgent", "bug"]}) is True
        assert urgent_cond.evaluate({"tags": ["enhancement"]}) is False


# ===================================================================
# Tests: Graph State with Agents
# ===================================================================

class TestGraphStateWithAgents:
    def test_shared_state_between_nodes(self):
        """Nodes can share state through the graph state manager."""
        mgr = GraphStateManager()

        # Node 1 writes output
        mgr.set_global("step1_output", "analysis complete")

        # Node 2 reads Node 1's output
        output = mgr.get_global("step1_output")
        assert output == "analysis complete"

    def test_node_scoped_state(self):
        """Each agent node has its own scoped state."""
        mgr = GraphStateManager()

        mgr.set_node("agent_1", "memory", {"task": "analyze"})
        mgr.set_node("agent_2", "memory", {"task": "synthesize"})

        assert mgr.get_node("agent_1", "memory")["task"] == "analyze"
        assert mgr.get_node("agent_2", "memory")["task"] == "synthesize"

    def test_state_transformation(self):
        """State transformations track changes across agent steps."""
        mgr = GraphStateManager()

        mgr.set_global("step", 0)
        mgr.set_global("step", 1)
        mgr.set_global("step", 2)

        snap = mgr.create_snapshot()
        assert snap.global_state["step"] == 2

    def test_state_diff(self):
        """State diff shows changes between snapshots."""
        mgr = GraphStateManager()

        mgr.set_global("counter", 0)
        snap1 = mgr.create_snapshot()

        mgr.set_global("counter", 5)
        mgr.set_global("new_key", "value")
        snap2 = mgr.create_snapshot()

        assert snap2.global_state["counter"] == 5
        assert snap2.global_state["new_key"] == "value"
        assert snap1.global_state["counter"] == 0


# ===================================================================
# Tests: Graph Validation with Agent Graphs
# ===================================================================

class TestGraphValidationWithAgents:
    def test_valid_linear_pipeline(self):
        """Linear agent pipeline is valid."""
        validator = GraphValidator()
        nodes = {"plan": {}, "execute": {}, "review": {}}
        edges = [("plan", "execute"), ("execute", "review")]
        result = validator.validate(nodes, edges)
        assert result.is_valid

    def test_diamond_pattern_valid(self):
        """Diamond DAG pattern is valid."""
        validator = GraphValidator()
        nodes = {"start": {}, "left": {}, "right": {}, "merge": {}}
        edges = [("start", "left"), ("start", "right"), ("left", "merge"), ("right", "merge")]
        result = validator.validate(nodes, edges)
        assert result.is_valid

    def test_cycle_in_agent_graph(self):
        """Cycle detection in agent graph."""
        validator = GraphValidator()
        nodes = {"a": {}, "b": {}, "c": {}}
        edges = [("a", "b"), ("b", "c"), ("c", "a")]
        result = validator.validate(nodes, edges)
        assert not result.is_valid


# ===================================================================
# Tests: Parallel Agent Execution Concept
# ===================================================================

class TestParallelAgentExecution:
    @pytest.mark.asyncio
    async def test_parallel_task_execution(self):
        """Multiple agents can execute tasks concurrently."""
        results = []

        async def run_agent(agent_id: str, task: str) -> str:
            await asyncio.sleep(0.01)
            return f"Agent {agent_id} completed: {task}"

        tasks = [
            run_agent("agent_1", "task_a"),
            run_agent("agent_2", "task_b"),
            run_agent("agent_3", "task_c"),
        ]

        completed = await asyncio.gather(*tasks)
        assert len(completed) == 3
        for result in completed:
            assert "completed" in result

    @pytest.mark.asyncio
    async def test_parallel_with_different_speeds(self):
        """Parallel agents with different execution speeds."""
        async def fast_agent():
            await asyncio.sleep(0.01)
            return "fast_done"

        async def slow_agent():
            await asyncio.sleep(0.05)
            return "slow_done"

        results = await asyncio.gather(fast_agent(), slow_agent())
        assert "fast_done" in results
        assert "slow_done" in results


# ===================================================================
# Tests: Multi-Agent Supervisor Pattern
# ===================================================================

class TestSupervisorPattern:
    def test_supervisor_delegates_to_agents(self):
        """Supervisor correctly delegates tasks."""
        from src.agents.supervisor import (
            DelegatedTask,
            TaskStatus,
            TaskDelegator,
            DelegationStrategy,
        )
        from src.agents.supervisor import AgentProfile

        delegator = TaskDelegator(DelegationStrategy.SKILL_MATCH)

        agents = []
        for i in range(3):
            agent = SimpleTestAgent(
                config=BaseAgentConfig(name=f"worker_{i}", max_steps=5, max_tokens=10000),
                max_run_steps=1,
            )
            profile = AgentProfile(
                agent_id=f"worker_{i}",
                agent_name=f"Worker {i}",
                agent=agent,
                capabilities=["general"],
            )
            agents.append(profile)

        task = DelegatedTask(task_id="t1", description="general task")
        assigned = delegator.assign(task, agents)
        assert assigned is not None
        assert assigned.agent_id in [a.agent_id for a in agents]

    def test_skill_based_delegation(self):
        """Tasks are delegated to agents with matching skills."""
        from src.agents.supervisor import (
            DelegatedTask,
            TaskDelegator,
            DelegationStrategy,
        )
        from src.agents.supervisor import AgentProfile

        delegator = TaskDelegator(DelegationStrategy.SKILL_MATCH)

        code_agent = SimpleTestAgent(
            config=BaseAgentConfig(name="coder", max_steps=5, max_tokens=10000),
            max_run_steps=1,
        )
        doc_agent = SimpleTestAgent(
            config=BaseAgentConfig(name="doc_writer", max_steps=5, max_tokens=10000),
            max_run_steps=1,
        )

        profiles = [
            AgentProfile(agent_id="coder", agent_name="Coder", agent=code_agent, capabilities=["code"]),
            AgentProfile(agent_id="doc", agent_name="Doc Writer", agent=doc_agent, capabilities=["documentation"]),
        ]

        code_task = DelegatedTask(
            task_id="t1",
            description="write code",
            required_capabilities=["code"],
        )
        assigned = delegator.assign(code_task, profiles)
        assert assigned.agent_id == "coder"
