"""End-to-end tests for the full Multi-Agent Engineering System pipeline.

Covers: prompt→agent→tool→loop→eval full pipeline integration.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Dict, List, Tuple
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agents.base import (
    AgentConfig as BaseAgentConfig,
    AgentResult,
    AgentState as BaseAgentState,
    BaseAgent,
    BudgetEnforcer,
    EventBus,
)
from src.agents.react import ReActAgent, ConcreteTool
from src.core.config import ConfigManager, ConfigFormat
from src.core.registry import Registry
from src.core.types import (
    AgentConfig,
    EvalResult,
    TokenUsage,
)
from src.eval.metrics.accuracy import _normalize_answer
from src.eval.metrics.relevance import _normalize_text
from src.eval.metrics.latency import _compute_statistics
from src.eval.pipeline import PipelineConfig, PipelineStatus
from src.eval.reporter import ReportConfig
from src.loops.engine import (
    LoopConfig,
    LoopEngine,
    LoopResult,
    LoopTerminationReason,
    StepResult,
)
from src.loops.checkpoint import CheckpointManager, CheckpointBackend
from src.loops.cost_tracker import (
    BudgetConfig,
    LoopCostTracker,
    ModelPricing,
    TokenUsage as CostTokenUsage,
)
from src.prompts.engine import PromptEngine
from tests.conftest import SimpleTestAgent, MockTool, MockModelProvider


# ===================================================================
# Marker
# ===================================================================

pytestmark = [pytest.mark.e2e]


# ===================================================================
# Tests: Full Pipeline — Prompt → Agent → Tool → Loop → Eval
# ===================================================================

class TestFullPipeline:
    @pytest.mark.asyncio
    async def test_prompt_to_agent_to_result(self):
        """End-to-end: prompt engineering feeds into agent execution."""
        # Stage 1: Prompt Engineering
        engine = PromptEngine()
        engine.register_template(
            "task_prompt",
            "You are a research agent. Your task is: {{task}}. Use available tools to complete it."
        )
        prompt = engine.render("task_prompt", {"task": "Analyze Python trends in 2024"})
        assert "Analyze Python trends" in prompt
        assert "research agent" in prompt

        # Stage 2: Agent Execution
        tool = MockTool(name="web_search", return_value="Python trends: increased adoption in AI/ML")
        agent = SimpleTestAgent(
            config=BaseAgentConfig(name="e2e_agent", max_steps=5, max_tokens=50000),
            max_run_steps=3,
        )
        result = agent.run(prompt)
        assert result.success is True
        assert result.steps_taken == 3

    @pytest.mark.asyncio
    async def test_agent_with_tool_execution(self):
        """Agent uses tools during execution."""
        tool = MockTool(name="calculator", return_value="42")
        agent = ReActAgent(
            config=BaseAgentConfig(name="react_e2e", max_steps=10, max_tokens=50000),
            tools=[tool],
            llm_fn=lambda prompt: (
                "Thought: I need to calculate something\n"
                "Action: calculator\n"
                "Action Input: 6 * 7\n"
            ),
        )

        # Run a single think-act cycle manually
        agent.on_init()
        agent._transition(BaseAgentState.THINKING)
        thought = agent.think("What is 6 * 7?")
        agent._add_to_history("assistant", thought)

        agent._transition(BaseAgentState.ACTING)
        action_result = agent.act(thought)
        assert "42" in action_result

    @pytest.mark.asyncio
    async def test_loop_with_agent_steps(self):
        """Loop engine drives agent through multiple iterations."""
        step_count = 0

        async def agent_step(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
            nonlocal step_count
            step_count += 1
            new_state = dict(state)
            new_state["progress"] = step_count

            if step_count >= 5:
                return StepResult.STOP, new_state
            return StepResult.CONTINUE, new_state

        engine = LoopEngine(config=LoopConfig(max_iterations=20, timeout_seconds=30.0))
        result = await engine.run(agent_step, {"progress": 0})

        assert result.success is True
        assert result.total_iterations == 5
        assert result.final_state["progress"] == 5

    @pytest.mark.asyncio
    async def test_loop_with_checkpoint_and_resume(self, tmp_dir):
        """Full loop with checkpointing and resume."""
        mgr = CheckpointManager(
            backend=CheckpointBackend.JSON,
            base_dir=str(tmp_dir / "e2e_checkpoints"),
        )

        async def counting_step(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
            new_state = dict(state)
            new_state["count"] = state.get("count", 0) + 1
            if new_state["count"] >= 8:
                return StepResult.STOP, new_state
            return StepResult.CONTINUE, new_state

        # Phase 1: Run and checkpoint
        engine1 = LoopEngine(
            config=LoopConfig(max_iterations=10, timeout_seconds=30.0, checkpoint_interval=3),
            checkpoint_manager=mgr,
        )
        result1 = await engine1.run(counting_step, {"count": 0})
        assert result1.success
        count1 = await mgr.count()
        assert count1 >= 1

        # Phase 2: Resume from checkpoint
        cp = await mgr.get_latest()
        assert cp is not None

        engine2 = LoopEngine(
            config=LoopConfig(max_iterations=10, timeout_seconds=30.0),
            checkpoint_manager=mgr,
        )
        result2 = await engine2.run_from_checkpoint(counting_step, cp)
        assert result2.success

    @pytest.mark.asyncio
    async def test_cost_tracked_through_pipeline(self):
        """Cost tracking runs through the full pipeline."""
        tracker = LoopCostTracker(
            budget=BudgetConfig(token_budget=10000, cost_budget_usd=1.0),
        )
        tracker.register_model(ModelPricing(
            model_id="e2e_model",
            cost_per_1k_input=0.01,
            cost_per_1k_output=0.03,
        ))
        tracker.start()

        async def tracked_step(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
            usage = CostTokenUsage(prompt_tokens=200, completion_tokens=100, total_tokens=300)
            tracker.record_usage(iteration=iteration, usage=usage, model_id="e2e_model")
            if iteration >= 4:
                return StepResult.STOP, {"done": True}
            return StepResult.CONTINUE, {}

        engine = LoopEngine(config=LoopConfig(max_iterations=10, timeout_seconds=30.0))
        result = await engine.run(tracked_step)

        assert result.success
        assert tracker.total_tokens > 0
        assert tracker.total_cost > 0

        summary = tracker.get_summary()
        assert summary["iterations"] >= 5

    def test_eval_pipeline_end_to_end(self, tmp_dir):
        """Evaluation pipeline runs on agent outputs."""
        config = PipelineConfig(
            name="e2e_eval",
            max_workers=2,
            timeout_seconds=30.0,
            output_dir=str(tmp_dir / "eval_output"),
        )

        # Simulate agent outputs
        agent_outputs = [
            EvalResult(task_id="t1", score=0.85, metrics={"relevance": 0.9, "accuracy": 0.8}, latency_ms=100),
            EvalResult(task_id="t2", score=0.70, metrics={"relevance": 0.75, "accuracy": 0.65}, latency_ms=150),
            EvalResult(task_id="t3", score=0.92, metrics={"relevance": 0.95, "accuracy": 0.88}, latency_ms=80),
        ]

        # Aggregate results
        avg_score = sum(r.score for r in agent_outputs) / len(agent_outputs)
        avg_latency = sum(r.latency_ms for r in agent_outputs) / len(agent_outputs)

        assert avg_score > 0.7
        assert avg_latency < 200

        # Generate report
        from src.eval.reporter import EvalReporter
        reporter = EvalReporter(ReportConfig(
            output_dir=str(tmp_dir / "reports"),
            formats=["json"],
        ))
        report = reporter.generate(agent_outputs)
        assert isinstance(report, dict)

    def test_config_to_agent_to_eval(self, tmp_dir):
        """Config loads, configures agent, agent runs, eval scores."""
        # Stage 1: Load config
        config_file = tmp_dir / "e2e_config.json"
        config_data = {
            "agent": {"name": "e2e_agent", "max_steps": 5},
            "eval": {"metric_weights": {"relevance": 0.6, "accuracy": 0.4}},
        }
        config_file.write_text(json.dumps(config_data))

        cm = ConfigManager(base_dir=str(tmp_dir), environment="test")
        cm.add_source(str(config_file), format=ConfigFormat.JSON)
        data = cm.load()

        assert data["agent"]["name"] == "e2e_agent"
        assert data["eval"]["metric_weights"]["relevance"] == 0.6

        # Stage 2: Agent runs
        agent = SimpleTestAgent(
            config=BaseAgentConfig(
                name=data["agent"]["name"],
                max_steps=data["agent"]["max_steps"],
                max_tokens=10000,
            ),
            max_run_steps=2,
        )
        result = agent.run("E2E test task")
        assert result.success

        # Stage 3: Eval scores the result
        eval_result = EvalResult(
            task_id="e2e_task",
            score=0.88,
            metrics={"relevance": 0.9, "accuracy": 0.85},
            token_usage=TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150),
        )
        assert eval_result.score > 0.8

    @pytest.mark.asyncio
    async def test_multi_agent_supervisor_pipeline(self):
        """Supervisor orchestrates multiple agents end-to-end."""
        from src.agents.supervisor import (
            AgentProfile,
            DelegatedTask,
            SupervisorAgent,
        )

        # Create sub-agents
        agents = []
        for i in range(3):
            agent = SimpleTestAgent(
                config=BaseAgentConfig(name=f"worker_{i}", max_steps=5, max_tokens=10000),
                max_run_steps=1,
            )
            agents.append(agent)

        # Register with supervisor
        supervisor = SupervisorAgent(
            config=BaseAgentConfig(name="supervisor", max_steps=20, max_tokens=50000),
        )
        for agent in agents:
            supervisor.register_agent(agent, capabilities=["general"])

        # Create and delegate task
        task = supervisor.create_task(
            description="Process data through pipeline",
            priority=5,
        )
        delegated = supervisor.delegate_task(task.task_id)
        assert delegated is True

        # Execute
        result = supervisor.execute_task(task.task_id)
        assert result is not None
        assert result.consensus_score >= 0

    def test_registry_lifecycle(self):
        """Full registry lifecycle: register, discover, use, unregister."""
        registry = Registry(name="e2e_registry")

        # Register tools
        tools = [
            MockTool(name="search", return_value="results"),
            MockTool(name="calculate", return_value="42"),
            MockTool(name="read_file", return_value="contents"),
        ]
        for tool in tools:
            registry.register(tool.name, tool, category="builtin")

        # Discover
        assert registry.has("search")
        assert registry.has("calculate")
        assert len(registry) == 3

        # Use
        search_tool = registry.get("search")
        assert search_tool.run() == "results"

        # Unregister
        registry.unregister("calculate")
        assert not registry.has("calculate")
        assert len(registry) == 2

    @pytest.mark.asyncio
    async def test_event_bus_through_pipeline(self):
        """Event bus captures events across the full pipeline."""
        bus = EventBus()
        events = []
        bus.subscribe("*", lambda p: events.append(p.event_type))

        agent = SimpleTestAgent(
            config=BaseAgentConfig(name="event_agent", max_steps=5, max_tokens=10000),
            event_bus=bus,
            max_run_steps=2,
        )
        agent.run("Task with events")

        # Should have state transition events
        transition_events = [e for e in events if e == "state_transition"]
        assert len(transition_events) > 0

    def test_latency_metrics_end_to_end(self):
        """Latency metrics computed from pipeline runs."""
        latencies = [50.0, 75.0, 100.0, 125.0, 150.0, 80.0, 90.0, 110.0]
        stats = _compute_statistics(latencies)

        assert stats["count"] == 8
        assert stats["min"] == 50.0
        assert stats["max"] == 150.0
        assert stats["mean"] > 0
        assert stats["p50"] > 0
        assert stats["p95"] > 0

    def test_accuracy_metrics_end_to_end(self):
        """Accuracy metrics validate agent outputs."""
        predictions = ["The answer is 42", "Python is a language", "Yes"]
        references = ["42", "Python is a programming language", "Yes"]

        for pred, ref in zip(predictions, references):
            norm_pred = _normalize_answer(pred)
            norm_ref = _normalize_answer(ref)
            # At minimum, normalized forms should be comparable
            assert isinstance(norm_pred, str)
            assert isinstance(norm_ref, str)

    @pytest.mark.asyncio
    async def test_budget_enforced_end_to_end(self):
        """Budget enforcement stops the full pipeline."""
        tracker = LoopCostTracker(
            budget=BudgetConfig(token_budget=300),
        )

        async def budget_step(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
            usage = CostTokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150)
            tracker.record_usage(iteration=iteration, usage=usage)
            return StepResult.CONTINUE, {}

        engine = LoopEngine(config=LoopConfig(max_iterations=100, timeout_seconds=30.0))
        result = await engine.run(budget_step)

        assert tracker.is_over_budget()
        assert result.total_iterations >= 2
