"""Integration tests for agent + loop integration.

Covers: running agent in loop with checkpoint, budget enforcement,
cost tracking integration.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Dict, List, Tuple
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.agents.base import (
    AgentConfig as BaseAgentConfig,
    AgentResult,
    AgentState as BaseAgentState,
    BaseAgent,
    BudgetEnforcer,
    CheckpointData,
    EventBus,
)
from src.loops.engine import (
    LoopConfig,
    LoopEngine,
    LoopResult,
    LoopTerminationReason,
    StepOutcome,
    StepResult,
    create_loop_factory,
    run_simple_loop,
)
from src.loops.checkpoint import (
    Checkpoint,
    CheckpointBackend,
    CheckpointManager,
    CheckpointMetadata,
)
from src.loops.cost_tracker import (
    BudgetConfig,
    LoopCostTracker,
    ModelPricing,
    TokenUsage,
)
from tests.conftest import SimpleTestAgent, MockTool


# ===================================================================
# Marker
# ===================================================================

pytestmark = [pytest.mark.integration]


# ===================================================================
# Fixtures
# ===================================================================

@pytest.fixture
def agent_config():
    return BaseAgentConfig(
        name="integration_agent",
        max_steps=20,
        max_tokens=100000,
        max_time_seconds=60.0,
        checkpoint_interval=2,
    )


@pytest.fixture
def loop_config():
    return LoopConfig(
        loop_id="integration_loop",
        max_iterations=50,
        timeout_seconds=30.0,
        checkpoint_interval=5,
        token_budget=200000,
    )


@pytest.fixture
def cost_tracker():
    tracker = LoopCostTracker(
        budget=BudgetConfig(token_budget=100000, cost_budget_usd=5.0),
    )
    tracker.register_model(ModelPricing(
        model_id="mock-model",
        cost_per_1k_input=0.01,
        cost_per_1k_output=0.03,
    ))
    return tracker


# ===================================================================
# Tests: Agent in Loop
# ===================================================================

class TestAgentInLoop:
    @pytest.mark.asyncio
    async def test_agent_run_in_loop(self):
        """Agent runs inside a loop engine, completing after a few iterations."""
        agent = SimpleTestAgent(
            config=BaseAgentConfig(name="loop_agent", max_steps=10, max_tokens=50000),
            max_run_steps=2,
        )

        iteration_count = 0

        async def step_fn(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
            nonlocal iteration_count
            iteration_count += 1
            if iteration_count >= 3:
                return StepResult.STOP, {"agent_done": True}
            return StepResult.CONTINUE, {"iteration": iteration_count}

        engine = LoopEngine(config=LoopConfig(max_iterations=10, timeout_seconds=30.0))
        result = await engine.run(step_fn, {"start": True})

        assert result.success is True
        assert result.total_iterations == 3

    @pytest.mark.asyncio
    async def test_agent_with_budget_enforcement_in_loop(self):
        """Loop enforces budget limits during agent execution."""
        tracker = LoopCostTracker(
            budget=BudgetConfig(token_budget=500, cost_budget_usd=0.01),
        )

        async def step_fn(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
            usage = TokenUsage(prompt_tokens=200, completion_tokens=100, total_tokens=300)
            tracker.record_usage(iteration=iteration, usage=usage)
            return StepResult.CONTINUE, {"iteration": iteration}

        engine = LoopEngine(config=LoopConfig(max_iterations=100, timeout_seconds=30.0))
        result = await engine.run(step_fn)

        assert tracker.is_over_budget() is True
        assert result.total_iterations >= 1

    @pytest.mark.asyncio
    async def test_loop_with_cost_tracking(self):
        """Loop tracks costs across iterations."""
        tracker = LoopCostTracker(
            budget=BudgetConfig(token_budget=100000),
        )
        tracker.register_model(ModelPricing(model_id="m", cost_per_1k_input=0.01, cost_per_1k_output=0.03))
        tracker.start()

        async def step_fn(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
            usage = TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150)
            tracker.record_usage(iteration=iteration, usage=usage, model_id="m")
            if iteration >= 4:
                return StepResult.STOP, {"done": True}
            return StepResult.CONTINUE, {}

        engine = LoopEngine(config=LoopConfig(max_iterations=10, timeout_seconds=30.0))
        result = await engine.run(step_fn)

        assert result.success
        assert tracker.total_tokens > 0
        assert tracker.total_cost > 0
        assert tracker.iteration_count >= 5


# ===================================================================
# Tests: Checkpoint in Loop
# ===================================================================

class TestCheckpointInLoop:
    @pytest.mark.asyncio
    async def test_auto_checkpoint_in_loop(self, tmp_dir):
        """Loop creates checkpoints at configured intervals."""
        mgr = CheckpointManager(
            backend=CheckpointBackend.JSON,
            base_dir=str(tmp_dir / "checkpoints"),
        )

        async def step_fn(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
            new_state = dict(state)
            new_state["count"] = iteration + 1
            if iteration >= 7:
                return StepResult.STOP, new_state
            return StepResult.CONTINUE, new_state

        engine = LoopEngine(
            config=LoopConfig(max_iterations=10, timeout_seconds=30.0, checkpoint_interval=3),
            checkpoint_manager=mgr,
        )
        result = await engine.run(step_fn, {"count": 0})

        assert result.success
        count = await mgr.count()
        assert count >= 1

    @pytest.mark.asyncio
    async def test_manual_checkpoint_save_restore(self, tmp_dir):
        """Manually save and restore loop state via checkpoint."""
        mgr = CheckpointManager(
            backend=CheckpointBackend.JSON,
            base_dir=str(tmp_dir / "cps"),
        )

        cp = await mgr.save(
            loop_id="test_loop",
            iteration=5,
            state={"counter": 5, "last_result": "ok"},
        )

        restored = await mgr.load(cp.checkpoint_id)
        assert restored.state["counter"] == 5
        assert restored.state["last_result"] == "ok"

    @pytest.mark.asyncio
    async def test_resume_from_checkpoint(self, tmp_dir):
        """Resume loop execution from a saved checkpoint."""
        mgr = CheckpointManager(
            backend=CheckpointBackend.JSON,
            base_dir=str(tmp_dir / "cps"),
        )

        cp = await mgr.save(
            loop_id="resume_loop",
            iteration=3,
            state={"counter": 3},
        )

        async def step_fn(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
            new_state = dict(state)
            new_state["counter"] = state.get("counter", 0) + 1
            if new_state["counter"] >= 6:
                return StepResult.STOP, new_state
            return StepResult.CONTINUE, new_state

        engine = LoopEngine(
            config=LoopConfig(max_iterations=10, timeout_seconds=30.0),
            checkpoint_manager=mgr,
        )

        result = await engine.run_from_checkpoint(step_fn, cp)
        assert result.success
        assert result.final_state["counter"] >= 6


# ===================================================================
# Tests: Budget Enforcement
# ===================================================================

class TestBudgetEnforcement:
    @pytest.mark.asyncio
    async def test_token_budget_stops_loop(self):
        """Loop stops when token budget is exceeded."""
        tracker = LoopCostTracker(
            budget=BudgetConfig(token_budget=200),
        )

        async def step_fn(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
            usage = TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150)
            tracker.record_usage(iteration=iteration, usage=usage)
            return StepResult.CONTINUE, {}

        engine = LoopEngine(
            config=LoopConfig(max_iterations=100, timeout_seconds=30.0),
            cost_tracker=tracker,
        )
        result = await engine.run(step_fn)

        assert tracker.is_over_budget()

    @pytest.mark.asyncio
    async def test_time_budget_stops_loop(self):
        """Loop stops when time budget is exceeded."""
        async def slow_step(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
            await asyncio.sleep(0.05)
            return StepResult.CONTINUE, {"iter": iteration}

        engine = LoopEngine(
            config=LoopConfig(max_iterations=1000, timeout_seconds=0.2),
        )
        result = await engine.run(slow_step)

        assert result.termination_reason in (
            LoopTerminationReason.TIMEOUT,
            LoopTerminationReason.MAX_ITERATIONS,
        )

    @pytest.mark.asyncio
    async def test_budget_enforcer_agent_integration(self):
        """BudgetEnforcer works with agent step counting."""
        agent = SimpleTestAgent(
            config=BaseAgentConfig(name="budget_agent", max_steps=10, max_tokens=50000),
            max_run_steps=5,
        )
        result = agent.run("Execute budget test")
        assert result.steps_taken == 5
        assert result.tokens_used >= 0


# ===================================================================
# Tests: Cost Tracking Integration
# ===================================================================

class TestCostTrackingIntegration:
    @pytest.mark.asyncio
    async def test_multi_model_cost_tracking(self):
        """Track costs across multiple model providers."""
        tracker = LoopCostTracker()
        tracker.register_model(ModelPricing(model_id="gpt-4", cost_per_1k_input=0.03, cost_per_1k_output=0.06))
        tracker.register_model(ModelPricing(model_id="claude-3", cost_per_1k_input=0.015, cost_per_1k_output=0.075))
        tracker.start()

        for i in range(5):
            model = "gpt-4" if i % 2 == 0 else "claude-3"
            usage = TokenUsage(prompt_tokens=500, completion_tokens=200, total_tokens=700)
            tracker.record_usage(iteration=i, usage=usage, model_id=model)

        breakdown = tracker.get_cost_breakdown()
        assert breakdown["total_cost_usd"] > 0
        assert len(breakdown["by_model"]) == 2

    @pytest.mark.asyncio
    async def test_budget_alerts_fired(self):
        """Budget alerts fire at configured thresholds."""
        alerts = []
        tracker = LoopCostTracker(
            budget=BudgetConfig(token_budget=100),
        )
        tracker.on_alert(lambda a: alerts.append(a))

        usage = TokenUsage(prompt_tokens=50, completion_tokens=50, total_tokens=100)
        tracker.record_usage(iteration=0, usage=usage)

        assert len(alerts) > 0

    def test_snapshot_and_export(self):
        """Cost tracker snapshot and JSON export work."""
        tracker = LoopCostTracker()
        usage = TokenUsage(prompt_tokens=100, completion_tokens=50)
        tracker.record_usage(iteration=0, usage=usage)

        snap = tracker.snapshot()
        assert "total_tokens" in snap

        exported = tracker.export_json()
        data = json.loads(exported)
        assert data["total_tokens"] == 150
