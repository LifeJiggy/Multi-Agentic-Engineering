"""Tests for src/agents/ — base, react, plan_execute, reflect, supervisor.

Covers: BaseAgent lifecycle, ReAct thought-action-observation,
PlanExecute decomposition, Reflect self-critique, Supervisor delegation.
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import pytest

from src.agents.base import (
    AgentConfig as BaseAgentConfig,
    AgentResult,
    AgentState as BaseAgentState,
    BaseAgent,
    BudgetEnforcer,
    CheckpointData,
    EventBus,
    EventPayload,
)
from src.agents.react import (
    ConcreteTool,
    OutputParser,
    ParsedStep,
    ReasoningTrace,
    ReActAgent,
    ReActPromptBuilder,
)
from src.agents.plan_execute import (
    ExecutionProgress,
    Plan,
    PlanParser,
    PlanStep,
    StepStatus,
)
from src.agents.reflect import (
    CritiqueEngine,
    CritiqueType,
    QualityReport,
    QualityScore,
    ScoringEngine,
)
from src.agents.supervisor import (
    AggregatedResult,
    DelegatedTask,
    TaskStatus,
    TaskDelegator,
    DelegationStrategy,
)

from tests.conftest import SimpleTestAgent, MockTool


# ===================================================================
# Marker
# ===================================================================

pytestmark = [pytest.mark.unit]


# ===================================================================
# Tests: AgentState enum
# ===================================================================

class TestAgentStateEnum:
    def test_terminal_states(self):
        assert BaseAgentState.COMPLETED.is_terminal
        assert BaseAgentState.FAILED.is_terminal
        assert BaseAgentState.CANCELLED.is_terminal

    def test_non_terminal(self):
        assert not BaseAgentState.IDLE.is_terminal
        assert not BaseAgentState.THINKING.is_terminal

    def test_active_states(self):
        assert BaseAgentState.THINKING.is_active
        assert BaseAgentState.ACTING.is_active
        assert BaseAgentState.OBSERVING.is_active

    def test_idle_not_active(self):
        assert not BaseAgentState.IDLE.is_active

    def test_terminal_not_active(self):
        assert not BaseAgentState.COMPLETED.is_active


# ===================================================================
# Tests: EventPayload
# ===================================================================

class TestEventPayload:
    def test_creation(self):
        payload = EventPayload(
            event_type="test",
            agent_id="agent1",
            timestamp=time.time(),
            data={"key": "value"},
        )
        assert payload.event_type == "test"
        assert payload.agent_id == "agent1"
        assert payload.data["key"] == "value"

    def test_frozen(self):
        payload = EventPayload(event_type="t", agent_id="a", timestamp=0.0, data={})
        with pytest.raises(AttributeError):
            payload.event_type = "changed"


# ===================================================================
# Tests: EventBus
# ===================================================================

class TestEventBus:
    def test_subscribe_and_emit(self):
        bus = EventBus()
        received = []
        bus.subscribe("test", lambda p: received.append(p))
        bus.emit(EventPayload(event_type="test", agent_id="a", timestamp=0.0, data={}))
        assert len(received) == 1

    def test_wildcard_subscribe(self):
        bus = EventBus()
        received = []
        bus.subscribe("*", lambda p: received.append(p))
        bus.emit(EventPayload(event_type="any", agent_id="a", timestamp=0.0, data={}))
        assert len(received) == 1

    def test_unsubscribe(self):
        bus = EventBus()
        received = []
        handler = lambda p: received.append(p)
        bus.subscribe("test", handler)
        bus.unsubscribe("test", handler)
        bus.emit(EventPayload(event_type="test", agent_id="a", timestamp=0.0, data={}))
        assert len(received) == 0

    def test_emit_count(self):
        bus = EventBus()
        bus.emit(EventPayload(event_type="t", agent_id="a", timestamp=0.0, data={}))
        bus.emit(EventPayload(event_type="t", agent_id="a", timestamp=0.0, data={}))
        assert bus.emit_count == 2

    def test_history(self):
        bus = EventBus()
        bus.emit(EventPayload(event_type="a", agent_id="a", timestamp=0.0, data={}))
        bus.emit(EventPayload(event_type="b", agent_id="a", timestamp=0.0, data={}))
        history = bus.history()
        assert len(history) == 2

    def test_history_filter(self):
        bus = EventBus()
        bus.emit(EventPayload(event_type="a", agent_id="a", timestamp=0.0, data={}))
        bus.emit(EventPayload(event_type="b", agent_id="a", timestamp=0.0, data={}))
        filtered = bus.history(event_type="a")
        assert len(filtered) == 1


# ===================================================================
# Tests: CheckpointData
# ===================================================================

class TestCheckpointData:
    def test_creation(self):
        cp = CheckpointData(
            agent_id="a1", agent_name="agent", state="IDLE",
            step=0, timestamp="2024-01-01T00:00:00",
            conversation_history=[], working_memory={},
        )
        assert cp.agent_id == "a1"

    def test_to_dict(self):
        cp = CheckpointData(
            agent_id="a1", agent_name="agent", state="IDLE",
            step=5, timestamp="2024-01-01T00:00:00",
            conversation_history=[{"role": "user", "content": "hi"}],
            working_memory={"key": "val"},
        )
        d = cp.to_dict()
        assert d["agent_id"] == "a1"
        assert d["step"] == 5

    def test_to_json_and_back(self):
        cp = CheckpointData(
            agent_id="a1", agent_name="agent", state="IDLE",
            step=0, timestamp="2024-01-01T00:00:00",
            conversation_history=[], working_memory={},
        )
        json_str = cp.to_json()
        restored = CheckpointData.from_json(json_str)
        assert restored.agent_id == cp.agent_id

    def test_save_and_load(self, checkpoint_dir):
        cp = CheckpointData(
            agent_id="a1", agent_name="agent", state="IDLE",
            step=0, timestamp="2024-01-01T00:00:00",
            conversation_history=[], working_memory={},
        )
        path = cp.save(checkpoint_dir / "test_cp.json")
        assert path.exists()
        restored = CheckpointData.load(path)
        assert restored.agent_id == "a1"


# ===================================================================
# Tests: BudgetEnforcer
# ===================================================================

class TestBudgetEnforcer:
    def test_within_budget(self):
        be = BudgetEnforcer(max_tokens=1000, max_time_seconds=60.0)
        be.start()
        be.record_tokens(500)
        assert be.check_token_budget() is True

    def test_exceeds_token_budget(self):
        be = BudgetEnforcer(max_tokens=100, max_time_seconds=60.0)
        be.start()
        be.record_tokens(200)
        assert be.check_token_budget() is False

    def test_step_budget(self):
        be = BudgetEnforcer(max_tokens=10000, max_time_seconds=60.0)
        be.start()
        for _ in range(5):
            be.increment_step()
        assert be.check_step_budget(10) is True
        assert be.check_step_budget(3) is False

    def test_tokens_remaining(self):
        be = BudgetEnforcer(max_tokens=1000, max_time_seconds=60.0)
        be.record_tokens(400)
        assert be.tokens_remaining == 600

    def test_report(self):
        be = BudgetEnforcer(max_tokens=1000, max_time_seconds=60.0, agent_id="test")
        be.start()
        be.record_tokens(100)
        be.increment_step()
        report = be.report()
        assert report["agent_id"] == "test"
        assert report["tokens_used"] == 100
        assert report["steps_taken"] == 1


# ===================================================================
# Tests: BaseAgent lifecycle
# ===================================================================

class TestBaseAgentLifecycle:
    def test_idle_state(self, simple_agent):
        assert simple_agent.state == BaseAgentState.IDLE

    def test_run_completes(self, simple_agent):
        result = simple_agent.run("Do something")
        assert result.success is True
        assert result.steps_taken == 3

    def test_conversation_history(self, simple_agent):
        simple_agent.run("Task")
        history = simple_agent.conversation_history
        assert len(history) > 0

    def test_working_memory(self, simple_agent):
        simple_agent.update_working_memory("key", "value")
        assert simple_agent.get_from_working_memory("key") == "value"

    def test_clear_working_memory(self, simple_agent):
        simple_agent.update_working_memory("k", "v")
        simple_agent.clear_working_memory()
        assert simple_agent.get_from_working_memory("k") is None

    def test_cancel(self, simple_agent):
        result = simple_agent.cancel()
        assert result.success is False
        assert "Cancelled" in result.error

    def test_events_emitted(self, simple_agent):
        bus = EventBus()
        agent = SimpleTestAgent(
            config=BaseAgentConfig(name="test", max_steps=5, max_tokens=50000),
            event_bus=bus,
            max_run_steps=2,
        )
        agent.run("Task")
        assert bus.emit_count > 0

    def test_status_summary(self, simple_agent):
        simple_agent.run("Task")
        summary = simple_agent.get_status_summary()
        assert "agent_id" in summary
        assert "state" in summary

    def test_repr(self, simple_agent):
        r = repr(simple_agent)
        assert "SimpleTestAgent" in r


# ===================================================================
# Tests: AgentResult
# ===================================================================

class TestAgentResult:
    def test_summary_success(self):
        result = AgentResult(
            agent_id="a1", agent_name="agent", success=True,
            output="done", state=BaseAgentState.COMPLETED,
            steps_taken=5, tokens_used=1000, elapsed_seconds=1.5,
        )
        assert "SUCCESS" in result.summary
        assert "agent" in result.summary

    def test_summary_failure(self):
        result = AgentResult(
            agent_id="a1", agent_name="agent", success=False,
            output=None, state=BaseAgentState.FAILED,
            steps_taken=0, tokens_used=0, elapsed_seconds=0.1,
            error="boom",
        )
        assert "FAILED" in result.summary

    def test_to_dict(self):
        result = AgentResult(
            agent_id="a1", agent_name="agent", success=True,
            output="ok", state=BaseAgentState.COMPLETED,
            steps_taken=1, tokens_used=100, elapsed_seconds=0.5,
        )
        d = result.to_dict()
        assert d["state"] == "COMPLETED"


# ===================================================================
# Tests: ReAct Agent
# ===================================================================

class TestOutputParser:
    def test_parse_thought_action(self):
        parser = OutputParser()
        text = "Thought: I need to search\nAction: search\nAction Input: python"
        step = parser.parse(text, step_number=1)
        assert "search" in step.thought.lower() or step.thought
        assert step.action == "search"

    def test_parse_final_answer(self):
        parser = OutputParser()
        text = "Thought: I have the answer\nFinal Answer: 42"
        step = parser.parse(text, step_number=1)
        assert step.is_final
        assert step.final_answer == "42"

    def test_parse_action_input_json(self):
        parser = OutputParser()
        text = 'Thought: need to search\nAction: search\nAction Input: {"query": "python"}'
        step = parser.parse(text, step_number=1)
        assert step.action_input is not None
        assert step.action_input.get("query") == "python"

    def test_validate_action_known(self):
        parser = OutputParser(available_tools=["search", "calc"])
        assert parser.validate_action("search") is True

    def test_validate_action_unknown(self):
        parser = OutputParser(available_tools=["search"])
        assert parser.validate_action("unknown_tool") is False

    def test_validate_action_none(self):
        parser = OutputParser()
        assert parser.validate_action(None) is False


class TestReasoningTrace:
    def test_empty_trace(self):
        trace = ReasoningTrace()
        assert trace.step_count == 0
        assert trace.has_final_answer is False

    def test_add_steps(self):
        trace = ReasoningTrace()
        trace.steps.append(ParsedStep(thought="think1", step_number=1))
        trace.steps.append(ParsedStep(thought="think2", action="search", step_number=2))
        assert trace.step_count == 2

    def test_final_answer(self):
        trace = ReasoningTrace()
        trace.steps.append(ParsedStep(thought="think", final_answer="42", step_number=1))
        assert trace.has_final_answer
        assert trace.final_answer == "42"

    def test_to_list(self):
        trace = ReasoningTrace()
        trace.steps.append(ParsedStep(thought="t", action="a", step_number=1))
        result = trace.to_list()
        assert len(result) == 1
        assert result[0]["thought"] == "t"

    def test_summary(self):
        trace = ReasoningTrace()
        trace.steps.append(ParsedStep(thought="t", final_answer="a", step_number=1))
        s = trace.summary()
        assert "1 steps" in s

    def test_total_tokens(self):
        trace = ReasoningTrace()
        trace.total_thinking_tokens = 100
        trace.total_action_tokens = 50
        trace.total_observation_tokens = 25
        assert trace.total_tokens == 175


class TestReActPromptBuilder:
    def test_build_system_prompt(self):
        tool = MockTool(name="search", description="Search the web")
        builder = ReActPromptBuilder(tools=[tool])
        prompt = builder.build_system_prompt()
        assert "search" in prompt.lower()
        assert "Thought" in prompt

    def test_build_initial_prompt(self):
        builder = ReActPromptBuilder(tools=[])
        prompt = builder.build_initial_prompt("Find python docs")
        assert "Find python docs" in prompt


class TestConcreteTool:
    def test_creation(self):
        tool = ConcreteTool(
            _name="echo", _description="Echo input",
            _func=lambda **kw: str(kw), _parameters={"text": {"type": "string"}},
        )
        assert tool.name == "echo"
        assert tool.description == "Echo input"

    def test_run(self):
        tool = ConcreteTool(
            _name="add", _description="Add",
            _func=lambda a=0, b=0: str(int(a) + int(b)),
        )
        result = tool.run(a="3", b="4")
        assert result == "7"

    def test_to_schema(self):
        tool = ConcreteTool(_name="t", _description="d", _func=lambda: "")
        schema = tool.to_schema()
        assert schema["name"] == "t"
        assert "parameters" in schema


# ===================================================================
# Tests: Plan-Execute
# ===================================================================

class TestPlanStep:
    def test_creation(self):
        step = PlanStep(step_id="s1", description="Do something")
        assert step.status == StepStatus.PENDING
        assert step.attempt_count == 0

    def test_mark_started(self):
        step = PlanStep(step_id="s1", description="test")
        step.mark_started()
        assert step.status == StepStatus.IN_PROGRESS
        assert step.attempt_count == 1

    def test_mark_completed(self):
        step = PlanStep(step_id="s1", description="test")
        step.mark_started()
        step.mark_completed("result")
        assert step.status == StepStatus.COMPLETED
        assert step.result == "result"

    def test_mark_failed(self):
        step = PlanStep(step_id="s1", description="test")
        step.mark_started()
        step.mark_failed("error")
        assert step.status == StepStatus.FAILED
        assert step.error == "error"

    def test_can_retry(self):
        step = PlanStep(step_id="s1", description="test", max_attempts=3)
        step.mark_started()
        step.mark_failed("err")
        assert step.can_retry() is True

    def test_cannot_retry_exhausted(self):
        step = PlanStep(step_id="s1", description="test", max_attempts=1)
        step.mark_started()
        step.mark_failed("err")
        assert step.can_retry() is False


class TestPlan:
    def test_empty_plan(self):
        plan = Plan(plan_id="p1", task="test")
        assert plan.total_steps == 0
        assert plan.is_complete is True

    def test_progress(self):
        plan = Plan(plan_id="p1", task="test", steps=[
            PlanStep(step_id="s1", description="a"),
            PlanStep(step_id="s2", description="b"),
        ])
        assert plan.progress_pct == 0.0
        plan.steps[0].mark_started()
        plan.steps[0].mark_completed("done")
        assert plan.progress_pct == 50.0

    def test_get_ready_steps(self):
        plan = Plan(plan_id="p1", task="test", steps=[
            PlanStep(step_id="s1", description="a"),
            PlanStep(step_id="s2", description="b", dependencies=["s1"]),
        ])
        ready = plan.get_ready_steps()
        assert len(ready) == 1
        assert ready[0].step_id == "s1"

    def test_to_dict(self):
        plan = Plan(plan_id="p1", task="test", steps=[
            PlanStep(step_id="s1", description="a"),
        ])
        d = plan.to_dict()
        assert d["plan_id"] == "p1"
        assert len(d["steps"]) == 1


class TestPlanParser:
    def test_parse_plan(self):
        parser = PlanParser()
        raw = "Step 1: Analyze data\nStep 2: Generate report\n  - depends on: step_1"
        plan = parser.parse_plan("test task", raw)
        assert plan.total_steps == 2
        assert plan.steps[0].description == "Analyze data"
        assert plan.steps[1].dependencies == ["step_1"]


# ===================================================================
# Tests: Reflect Agent
# ===================================================================

class TestCritiqueType:
    def test_all_types(self):
        types = list(CritiqueType)
        assert CritiqueType.ACCURACY in types
        assert CritiqueType.COMPLETENESS in types
        assert CritiqueType.OVERALL in types


class TestQualityScore:
    def test_weighted_score(self):
        qs = QualityScore(dimension=CritiqueType.ACCURACY, score=0.8, weight=2.0)
        assert qs.weighted_score == 1.6

    def test_zero_weight(self):
        qs = QualityScore(dimension=CritiqueType.CLARITY, score=0.9, weight=0.0)
        assert qs.weighted_score == 0.0


class TestQualityReport:
    def test_average_score(self):
        report = QualityReport(scores=[
            QualityScore(dimension=CritiqueType.ACCURACY, score=0.8, weight=1.0),
            QualityScore(dimension=CritiqueType.CLARITY, score=0.6, weight=1.0),
        ])
        assert abs(report.average_score - 0.7) < 0.01

    def test_empty_scores(self):
        report = QualityReport()
        assert report.average_score == 0.0

    def test_score_by_dimension(self):
        report = QualityReport(scores=[
            QualityScore(dimension=CritiqueType.ACCURACY, score=0.9),
            QualityScore(dimension=CritiqueType.CLARITY, score=0.7),
        ])
        by_dim = report.score_by_dimension
        assert by_dim["ACCURACY"] == 0.9
        assert by_dim["CLARITY"] == 0.7


class TestScoringEngine:
    def test_heuristic_scoring(self):
        engine = ScoringEngine()
        scores = engine.score("This is a moderately long output with some structure.\n\n- Item 1\n- Item 2")
        assert len(scores) > 0
        for s in scores:
            assert 0.0 <= s.score <= 1.0

    def test_empty_output(self):
        engine = ScoringEngine()
        scores = engine.score("")
        for s in scores:
            assert s.score == 0.0


class TestCritiqueEngine:
    def test_heuristic_critique_short_output(self):
        engine = CritiqueEngine()
        critiques = engine.critique("short", "write a long essay")
        assert len(critiques) > 0

    def test_heuristic_critique_good_output(self):
        engine = CritiqueEngine()
        long_output = "This is a well-structured response.\n\n- First point with detail\n- Second point with detail\n- Third point with detail\n\nConclusion follows logically."
        critiques = engine.critique(long_output, "describe something")
        assert len(critiques) >= 1


# ===================================================================
# Tests: Supervisor
# ===================================================================

class TestDelegatedTask:
    def test_creation(self):
        task = DelegatedTask(task_id="t1", description="do stuff")
        assert task.status == TaskStatus.PENDING
        assert task.retry_count == 0

    def test_terminal_status(self):
        task = DelegatedTask(task_id="t1", description="d")
        task.status = TaskStatus.COMPLETED
        assert task.is_terminal is True

    def test_can_retry(self):
        task = DelegatedTask(task_id="t1", description="d", max_retries=2)
        task.status = TaskStatus.FAILED
        assert task.can_retry() is True


class TestAggregatedResult:
    def test_success_count(self):
        from src.agents.base import AgentState as AS
        results = [
            AgentResult(agent_id="a", agent_name="a", success=True, output="ok",
                        state=AS.COMPLETED, steps_taken=1, tokens_used=10, elapsed_seconds=0.1),
            AgentResult(agent_id="b", agent_name="b", success=False, output=None,
                        state=AS.FAILED, steps_taken=0, tokens_used=0, elapsed_seconds=0.0, error="err"),
        ]
        agg = AggregatedResult(task_id="t1", results=results)
        assert agg.success_count == 1
        assert agg.failure_count == 1


class TestTaskDelegator:
    def test_skill_match(self):
        from tests.conftest import SimpleTestAgent
        from src.agents.supervisor import AgentProfile
        delegator = TaskDelegator(DelegationStrategy.SKILL_MATCH)
        agent = SimpleTestAgent(config=BaseAgentConfig(name="a1", max_steps=5, max_tokens=10000))
        profile = AgentProfile(agent_id="a1", agent_name="a", agent=agent, capabilities=["search"])
        task = DelegatedTask(task_id="t1", description="search", required_capabilities=["search"])
        result = delegator.assign(task, [profile])
        assert result is not None
        assert result.agent_id == "a1"

    def test_round_robin(self):
        from tests.conftest import SimpleTestAgent
        from src.agents.supervisor import AgentProfile
        delegator = TaskDelegator(DelegationStrategy.ROUND_ROBIN)
        agents = []
        for i in range(3):
            a = SimpleTestAgent(config=BaseAgentConfig(name=f"a{i}", max_steps=5, max_tokens=10000))
            agents.append(AgentProfile(agent_id=f"a{i}", agent_name=f"a{i}", agent=a))
        task = DelegatedTask(task_id="t1", description="test")
        first = delegator.assign(task, agents)
        second = delegator.assign(task, agents)
        assert first.agent_id != second.agent_id
