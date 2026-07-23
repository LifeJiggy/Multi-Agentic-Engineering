"""Tests for src/loops/ — engine, state_machine, checkpoint, cost_tracker.

Covers: LoopEngine run/stop, LoopStateMachine transitions,
CheckpointManager save/resume, LoopCostTracker budgets.
"""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.loops.engine import (
    LoopConfig,
    LoopEngine,
    LoopResult,
    LoopTerminationReason,
    SimpleEventHandler,
    StepOutcome,
    StepResult,
    create_loop_factory,
    run_simple_loop,
    run_with_retry,
)
from src.loops.state_machine import (
    DEFAULT_TRANSITIONS,
    AsyncGuardBuilder,
    GuardFunction,
    GuardBlockedError,
    InvalidTransitionError,
    LoopState,
    LoopStateMachine,
    StateMachineError,
    TransitionRecord,
    TransitionResult,
)
from src.loops.checkpoint import (
    Checkpoint,
    CheckpointBackend,
    CheckpointManager,
    CheckpointMetadata,
    CheckpointStatus,
    _JsonCheckpointBackend,
)
from src.loops.cost_tracker import (
    BudgetAlert,
    BudgetAlertLevel,
    BudgetConfig,
    CostTrackerError,
    LoopCostTracker,
    ModelPricing,
    StepCost,
    TokenUsage,
    create_cost_tracker_with_defaults,
)


# ===================================================================
# Marker
# ===================================================================

pytestmark = [pytest.mark.unit]


# ===================================================================
# Tests: StepResult & LoopTerminationReason enums
# ===================================================================

class TestStepResultEnum:
    def test_values(self):
        assert StepResult.CONTINUE.value == "continue"
        assert StepResult.STOP.value == "stop"
        assert StepResult.PAUSE.value == "pause"
        assert StepResult.CHECKPOINT.value == "checkpoint"
        assert StepResult.ERROR.value == "error"


class TestLoopTerminationReasonEnum:
    def test_all_values(self):
        reasons = list(LoopTerminationReason)
        assert LoopTerminationReason.COMPLETED in reasons
        assert LoopTerminationReason.TIMEOUT in reasons
        assert LoopTerminationReason.USER_ABORT in reasons


# ===================================================================
# Tests: LoopResult
# ===================================================================

class TestLoopResult:
    def test_success_property(self):
        result = LoopResult(
            loop_id="l1",
            termination_reason=LoopTerminationReason.COMPLETED,
            final_state={},
            total_iterations=5,
            total_elapsed_ms=100.0,
        )
        assert result.success is True

    def test_failure(self):
        result = LoopResult(
            loop_id="l1",
            termination_reason=LoopTerminationReason.ERROR,
            final_state={},
            total_iterations=3,
            total_elapsed_ms=50.0,
        )
        assert result.success is False

    def test_avg_step_ms(self):
        result = LoopResult(
            loop_id="l1",
            termination_reason=LoopTerminationReason.COMPLETED,
            final_state={},
            total_iterations=2,
            total_elapsed_ms=200.0,
            step_outcomes=[
                StepOutcome(iteration=0, result=StepResult.CONTINUE, state={}, elapsed_ms=100.0),
                StepOutcome(iteration=1, result=StepResult.STOP, state={}, elapsed_ms=100.0),
            ],
        )
        assert result.avg_step_ms == 100.0

    def test_to_dict(self):
        result = LoopResult(
            loop_id="l1",
            termination_reason=LoopTerminationReason.COMPLETED,
            final_state={"key": "val"},
            total_iterations=1,
            total_elapsed_ms=50.0,
        )
        d = result.to_dict()
        assert d["loop_id"] == "l1"
        assert d["success"] is True


# ===================================================================
# Tests: LoopEngine
# ===================================================================

class TestLoopEngineInit:
    def test_default_config(self):
        engine = LoopEngine()
        assert engine.config.max_iterations == 100

    def test_custom_config(self):
        cfg = LoopConfig(max_iterations=5, timeout_seconds=10.0)
        engine = LoopEngine(config=cfg)
        assert engine.config.max_iterations == 5

    def test_loop_id_auto_generated(self):
        engine = LoopEngine()
        assert engine.loop_id.startswith("loop-")


class TestLoopEngineRun:
    @pytest.mark.asyncio
    async def test_simple_run(self):
        async def step_fn(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
            return StepResult.STOP, {"done": True}

        engine = LoopEngine(config=LoopConfig(max_iterations=10, timeout_seconds=30.0))
        result = await engine.run(step_fn, {"start": True})
        assert result.success is True
        assert result.total_iterations == 1

    @pytest.mark.asyncio
    async def test_max_iterations(self):
        async def step_fn(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
            return StepResult.CONTINUE, state

        engine = LoopEngine(config=LoopConfig(max_iterations=3, timeout_seconds=30.0))
        result = await engine.run(step_fn)
        assert result.termination_reason == LoopTerminationReason.MAX_ITERATIONS
        assert result.total_iterations == 3

    @pytest.mark.asyncio
    async def test_state_updates(self):
        async def step_fn(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
            new_state = dict(state)
            new_state["count"] = state.get("count", 0) + 1
            if new_state["count"] >= 3:
                return StepResult.STOP, new_state
            return StepResult.CONTINUE, new_state

        engine = LoopEngine(config=LoopConfig(max_iterations=10, timeout_seconds=30.0))
        result = await engine.run(step_fn, {"count": 0})
        assert result.final_state["count"] == 3

    @pytest.mark.asyncio
    async def test_stop_signal(self):
        call_count = 0

        async def step_fn(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
            nonlocal call_count
            call_count += 1
            if call_count >= 2:
                return StepResult.STOP, state
            return StepResult.CONTINUE, state

        engine = LoopEngine(config=LoopConfig(max_iterations=100, timeout_seconds=30.0))
        result = await engine.run(step_fn)
        assert result.termination_reason == LoopTerminationReason.COMPLETED
        assert call_count == 2

    @pytest.mark.asyncio
    async def test_error_termination(self):
        async def failing_step(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
            raise ValueError("step failed")

        engine = LoopEngine(config=LoopConfig(max_iterations=10, timeout_seconds=30.0))
        result = await engine.run(failing_step)
        assert result.termination_reason == LoopTerminationReason.ERROR


class TestLoopEngineControl:
    def test_request_shutdown(self):
        engine = LoopEngine()
        engine.request_shutdown()
        assert engine._shutdown_requested is True

    def test_pause_and_resume(self):
        engine = LoopEngine()
        engine.pause()
        assert engine.is_paused is True
        engine.resume()
        assert engine.is_paused is False

    def test_get_step_history(self):
        engine = LoopEngine()
        assert engine.get_step_history() == []

    def test_get_current_state(self):
        engine = LoopEngine()
        engine.set_state({"key": "val"})
        assert engine.get_current_state() == {"key": "val"}

    def test_update_state(self):
        engine = LoopEngine()
        engine.set_state({"a": 1})
        engine.update_state({"b": 2})
        state = engine.get_current_state()
        assert state["a"] == 1
        assert state["b"] == 2

    def test_get_summary(self):
        engine = LoopEngine()
        summary = engine.get_summary()
        assert "loop_id" in summary
        assert "iteration" in summary


class TestSimpleEventHandler:
    @pytest.mark.asyncio
    async def test_event_handler_callbacks(self):
        handler = SimpleEventHandler()
        called = []

        async def on_start(loop_id):
            called.append(("start", loop_id))

        handler.on("on_loop_start", on_start)
        await handler.on_loop_start("test_loop")
        assert ("start", "test_loop") in called


# ===================================================================
# Tests: State Machine
# ===================================================================

class TestLoopStateMachine:
    @pytest.mark.asyncio
    async def test_initial_state(self):
        sm = LoopStateMachine()
        assert sm.current_state == LoopState.IDLE

    @pytest.mark.asyncio
    async def test_valid_transition(self):
        sm = LoopStateMachine()
        await sm.transition(LoopState.IDLE, LoopState.RUNNING)
        assert sm.current_state == LoopState.RUNNING

    @pytest.mark.asyncio
    async def test_invalid_transition(self):
        sm = LoopStateMachine()
        with pytest.raises(InvalidTransitionError):
            await sm.transition(LoopState.IDLE, LoopState.COMPLETED)

    @pytest.mark.asyncio
    async def test_wrong_from_state(self):
        sm = LoopStateMachine()
        with pytest.raises(StateMachineError):
            await sm.transition(LoopState.RUNNING, LoopState.IDLE)

    @pytest.mark.asyncio
    async def test_can_transition(self):
        sm = LoopStateMachine()
        assert sm.can_transition(LoopState.IDLE, LoopState.RUNNING) is True
        assert sm.can_transition(LoopState.IDLE, LoopState.COMPLETED) is False

    @pytest.mark.asyncio
    async def test_history(self):
        sm = LoopStateMachine()
        await sm.transition(LoopState.IDLE, LoopState.RUNNING)
        assert sm.history_length == 1
        assert sm.history[0].to_state == LoopState.RUNNING

    @pytest.mark.asyncio
    async def test_force_transition(self):
        sm = LoopStateMachine()
        await sm.force_transition(LoopState.COMPLETED, reason="test")
        assert sm.current_state == LoopState.COMPLETED

    @pytest.mark.asyncio
    async def test_reset(self):
        sm = LoopStateMachine()
        await sm.transition(LoopState.IDLE, LoopState.RUNNING)
        sm.reset()
        assert sm.current_state == LoopState.IDLE
        assert sm.history_length == 0

    @pytest.mark.asyncio
    async def test_snapshot_and_restore(self):
        sm = LoopStateMachine()
        await sm.transition(LoopState.IDLE, LoopState.RUNNING)
        snap = sm.snapshot()
        sm2 = LoopStateMachine()
        sm2.restore(snap)
        assert sm2.current_state == LoopState.RUNNING

    @pytest.mark.asyncio
    async def test_to_json_and_back(self):
        sm = LoopStateMachine()
        await sm.transition(LoopState.IDLE, LoopState.RUNNING)
        json_str = sm.to_json()
        sm2 = LoopStateMachine()
        sm2.from_json(json_str)
        assert sm2.current_state == LoopState.RUNNING

    @pytest.mark.asyncio
    async def test_listeners(self):
        sm = LoopStateMachine()
        changes = []
        sm.add_listener(lambda old, new, rec: changes.append((old.value, new.value)))
        await sm.transition(LoopState.IDLE, LoopState.RUNNING)
        assert len(changes) == 1
        assert changes[0] == ("idle", "running")

    @pytest.mark.asyncio
    async def test_add_guard_blocks(self):
        sm = LoopStateMachine()

        async def blocking_guard(from_s, to_s, ctx):
            return False

        sm.add_guard(
            LoopState.IDLE, LoopState.RUNNING,
            GuardFunction(name="blocker", func=blocking_guard),
        )
        with pytest.raises(GuardBlockedError):
            await sm.transition(LoopState.IDLE, LoopState.RUNNING)

    @pytest.mark.asyncio
    async def test_add_valid_transition(self):
        sm = LoopStateMachine()
        sm.add_valid_transition(LoopState.IDLE, LoopState.COMPLETED)
        await sm.transition(LoopState.IDLE, LoopState.COMPLETED)
        assert sm.current_state == LoopState.COMPLETED

    def test_get_valid_transitions(self):
        sm = LoopStateMachine()
        vt = sm.get_valid_transitions()
        assert "idle" in vt
        assert "running" in vt["idle"]

    def test_get_statistics(self):
        sm = LoopStateMachine()
        stats = sm.get_statistics()
        assert stats["current_state"] == "idle"
        assert stats["total_transitions"] == 0

    def test_state_name(self):
        sm = LoopStateMachine()
        assert sm.state_name == "idle"


# ===================================================================
# Tests: Checkpoint Manager
# ===================================================================

class TestCheckpointManager:
    @pytest.mark.asyncio
    async def test_save_and_load_json(self, tmp_dir):
        mgr = CheckpointManager(
            backend=CheckpointBackend.JSON,
            base_dir=str(tmp_dir / "checkpoints"),
        )
        cp = await mgr.save(
            loop_id="loop1", iteration=5,
            state={"step": 5, "result": "ok"},
        )
        assert cp.checkpoint_id
        loaded = await mgr.load(cp.checkpoint_id)
        assert loaded.state["step"] == 5

    @pytest.mark.asyncio
    async def test_save_and_load_sqlite(self, tmp_dir):
        mgr = CheckpointManager(
            backend=CheckpointBackend.SQLITE,
            db_path=str(tmp_dir / "test.db"),
        )
        cp = await mgr.save(
            loop_id="loop1", iteration=3,
            state={"key": "value"},
        )
        loaded = await mgr.load(cp.checkpoint_id)
        assert loaded.state["key"] == "value"

    @pytest.mark.asyncio
    async def test_list_checkpoints(self, tmp_dir):
        mgr = CheckpointManager(
            backend=CheckpointBackend.JSON,
            base_dir=str(tmp_dir / "cps"),
        )
        await mgr.save(loop_id="l1", iteration=1, state={"a": 1})
        await mgr.save(loop_id="l1", iteration=2, state={"a": 2})
        listed = await mgr.list_checkpoints(loop_id="l1")
        assert len(listed) == 2

    @pytest.mark.asyncio
    async def test_delete_checkpoint(self, tmp_dir):
        mgr = CheckpointManager(
            backend=CheckpointBackend.JSON,
            base_dir=str(tmp_dir / "cps"),
        )
        cp = await mgr.save(loop_id="l1", iteration=1, state={})
        deleted = await mgr.delete(cp.checkpoint_id)
        assert deleted is True

    @pytest.mark.asyncio
    async def test_get_latest(self, tmp_dir):
        mgr = CheckpointManager(
            backend=CheckpointBackend.JSON,
            base_dir=str(tmp_dir / "cps"),
        )
        await mgr.save(loop_id="l1", iteration=1, state={"v": 1})
        await mgr.save(loop_id="l1", iteration=2, state={"v": 2})
        latest = await mgr.get_latest(loop_id="l1")
        assert latest is not None
        assert latest.state["v"] == 2

    @pytest.mark.asyncio
    async def test_count(self, tmp_dir):
        mgr = CheckpointManager(
            backend=CheckpointBackend.JSON,
            base_dir=str(tmp_dir / "cps"),
        )
        await mgr.save(loop_id="l1", iteration=1, state={})
        await mgr.save(loop_id="l1", iteration=2, state={})
        count = await mgr.count(loop_id="l1")
        assert count == 2

    @pytest.mark.asyncio
    async def test_statistics(self, tmp_dir):
        mgr = CheckpointManager(
            backend=CheckpointBackend.JSON,
            base_dir=str(tmp_dir / "cps"),
        )
        await mgr.save(loop_id="l1", iteration=1, state={"data": "x" * 100})
        stats = await mgr.get_statistics()
        assert stats["active_checkpoints"] >= 1

    @pytest.mark.asyncio
    async def test_prune(self, tmp_dir):
        mgr = CheckpointManager(
            backend=CheckpointBackend.JSON,
            base_dir=str(tmp_dir / "cps"),
            auto_prune=False,
            max_checkpoints=100,
        )
        for i in range(5):
            await mgr.save(loop_id="l1", iteration=i, state={"i": i})
        pruned = mgr.prune(keep_count=2, loop_id="l1")
        assert pruned >= 2


class TestCheckpointMetadata:
    def test_creation(self):
        meta = CheckpointMetadata(loop_id="l1", iteration=5)
        assert meta.loop_id == "l1"
        assert meta.iteration == 5
        assert meta.status == CheckpointStatus.ACTIVE

    def test_to_dict(self):
        meta = CheckpointMetadata(loop_id="l1", iteration=5)
        d = meta.to_dict()
        assert d["loop_id"] == "l1"

    def test_from_dict(self):
        d = {"loop_id": "l1", "iteration": 3, "status": "active"}
        meta = CheckpointMetadata.from_dict(d)
        assert meta.loop_id == "l1"


# ===================================================================
# Tests: Cost Tracker
# ===================================================================

class TestLoopCostTracker:
    def test_record_usage(self):
        tracker = LoopCostTracker()
        usage = TokenUsage(prompt_tokens=1000, completion_tokens=500)
        tracker.record_usage(iteration=0, usage=usage)
        assert tracker.total_tokens == 1500

    def test_cost_estimation(self):
        tracker = LoopCostTracker()
        tracker.register_model(ModelPricing(model_id="gpt-4", cost_per_1k_input=0.03, cost_per_1k_output=0.06))
        usage = TokenUsage(prompt_tokens=1000, completion_tokens=500, model_id="gpt-4")
        step = tracker.record_usage(iteration=0, usage=usage, model_id="gpt-4")
        assert step.total_cost > 0

    def test_budget_check(self):
        tracker = LoopCostTracker(budget=BudgetConfig(token_budget=100))
        usage = TokenUsage(prompt_tokens=50, completion_tokens=50, total_tokens=100)
        tracker.record_usage(iteration=0, usage=usage)
        assert tracker.is_over_budget() is True

    def test_not_over_budget(self):
        tracker = LoopCostTracker(budget=BudgetConfig(token_budget=10000))
        usage = TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150)
        tracker.record_usage(iteration=0, usage=usage)
        assert tracker.is_over_budget() is False

    def test_budget_usage(self):
        tracker = LoopCostTracker(budget=BudgetConfig(token_budget=1000))
        usage = TokenUsage(prompt_tokens=200, completion_tokens=100, total_tokens=300)
        tracker.record_usage(iteration=0, usage=usage)
        usage_pct = tracker.get_budget_usage()
        assert usage_pct["tokens"]["percent"] == 30.0

    def test_cost_breakdown(self):
        tracker = LoopCostTracker()
        tracker.register_model(ModelPricing(model_id="gpt-4", cost_per_1k_input=0.03, cost_per_1k_output=0.06))
        usage = TokenUsage(prompt_tokens=1000, completion_tokens=500)
        tracker.record_usage(iteration=0, usage=usage, model_id="gpt-4")
        breakdown = tracker.get_cost_breakdown()
        assert breakdown["total_cost_usd"] > 0

    def test_token_breakdown(self):
        tracker = LoopCostTracker()
        usage = TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150)
        tracker.record_usage(iteration=0, usage=usage)
        tb = tracker.get_token_breakdown()
        assert tb["input_tokens"] == 100
        assert tb["output_tokens"] == 50

    def test_alerts(self):
        tracker = LoopCostTracker(budget=BudgetConfig(token_budget=100))
        alerts = []
        tracker.on_alert(lambda a: alerts.append(a))
        usage = TokenUsage(prompt_tokens=50, completion_tokens=50, total_tokens=100)
        tracker.record_usage(iteration=0, usage=usage)
        assert len(alerts) > 0

    def test_estimate_remaining(self):
        tracker = LoopCostTracker(budget=BudgetConfig(token_budget=1000))
        usage = TokenUsage(prompt_tokens=200, completion_tokens=100, total_tokens=300)
        tracker.record_usage(iteration=0, usage=usage)
        remaining = tracker.estimate_remaining_budget()
        assert remaining["tokens_remaining"] == 700

    def test_snapshot(self):
        tracker = LoopCostTracker()
        usage = TokenUsage(prompt_tokens=100, completion_tokens=50)
        tracker.record_usage(iteration=0, usage=usage)
        snap = tracker.snapshot()
        assert "budget" in snap
        assert "total_tokens" in snap

    def test_reset(self):
        tracker = LoopCostTracker()
        usage = TokenUsage(prompt_tokens=100, completion_tokens=50)
        tracker.record_usage(iteration=0, usage=usage)
        tracker.reset()
        assert tracker.total_tokens == 0
        assert tracker.total_cost == 0.0

    def test_default_pricing(self):
        tracker = create_cost_tracker_with_defaults()
        assert "gpt-4" in tracker.snapshot()["models"]
        assert "claude-3-opus" in tracker.snapshot()["models"]
