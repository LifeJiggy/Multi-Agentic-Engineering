"""Supervisor agent implementation for the Multi-Agent Engineering System.

Implements a coordination agent that manages multiple sub-agents,
delegates tasks, aggregates results, and resolves conflicts between
agent outputs.
"""

from __future__ import annotations

import abc
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Protocol,
    Sequence,
    Tuple,
    Union,
)

from src.agents.base import (
    AgentConfig,
    AgentResult,
    AgentState,
    BaseAgent,
    CheckpointData,
    EventPayload,
)

logger = logging.getLogger(__name__)


class TaskStatus(Enum):
    """Status of a delegated task."""

    PENDING = auto()
    ASSIGNED = auto()
    RUNNING = auto()
    COMPLETED = auto()
    FAILED = auto()
    CANCELLED = auto()
    RETRYING = auto()


class DelegationStrategy(Enum):
    """Strategy for delegating tasks to agents."""

    ROUND_ROBIN = auto()
    LOAD_BALANCED = auto()
    SKILL_MATCH = auto()
    PRIORITY = auto()
    VOTE = auto()


@dataclass
class DelegatedTask:
    """A task delegated to a sub-agent."""

    task_id: str
    description: str
    assigned_agent: Optional[str] = None
    status: TaskStatus = TaskStatus.PENDING
    result: Optional[AgentResult] = None
    priority: int = 0
    required_capabilities: List[str] = field(default_factory=list)
    dependencies: List[str] = field(default_factory=list)
    max_retries: int = 2
    retry_count: int = 0
    timeout_seconds: float = 300.0
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def duration(self) -> Optional[float]:
        if self.start_time is None:
            return None
        end = self.end_time or time.time()
        return end - self.start_time

    @property
    def is_terminal(self) -> bool:
        return self.status in {
            TaskStatus.COMPLETED,
            TaskStatus.FAILED,
            TaskStatus.CANCELLED,
        }

    def can_retry(self) -> bool:
        return self.status == TaskStatus.FAILED and self.retry_count < self.max_retries

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "description": self.description[:200],
            "assigned_agent": self.assigned_agent,
            "status": self.status.name,
            "priority": self.priority,
            "retry_count": self.retry_count,
            "duration": self.duration,
            "has_result": self.result is not None,
        }


@dataclass
class AgentProfile:
    """Profile describing a sub-agent's capabilities."""

    agent_id: str
    agent_name: str
    agent: BaseAgent
    capabilities: List[str] = field(default_factory=list)
    current_load: int = 0
    max_concurrent: int = 1
    total_tasks_completed: int = 0
    total_tasks_failed: int = 0
    avg_duration: float = 0.0

    @property
    def is_available(self) -> bool:
        return self.current_load < self.max_concurrent

    @property
    def success_rate(self) -> float:
        total = self.total_tasks_completed + self.total_tasks_failed
        if total == 0:
            return 1.0
        return self.total_tasks_completed / total

    def matches_capabilities(self, required: List[str]) -> bool:
        if not required:
            return True
        return all(cap in self.capabilities for cap in required)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "agent_name": self.agent_name,
            "capabilities": self.capabilities,
            "current_load": self.current_load,
            "is_available": self.is_available,
            "success_rate": round(self.success_rate, 3),
            "total_completed": self.total_tasks_completed,
        }


@dataclass
class ConflictResolution:
    """Resolution for conflicting results from multiple agents."""

    task_id: str
    conflicting_results: List[AgentResult]
    resolution_strategy: str
    resolved_output: Any
    confidence: float
    reasoning: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "strategy": self.resolution_strategy,
            "confidence": round(self.confidence, 3),
            "result_count": len(self.conflicting_results),
            "reasoning": self.reasoning[:200],
        }


@dataclass
class AggregatedResult:
    """Result aggregated from multiple sub-agent outputs."""

    task_id: str
    results: List[AgentResult] = field(default_factory=list)
    conflicts: List[ConflictResolution] = field(default_factory=list)
    final_output: Any = None
    consensus_score: float = 0.0
    execution_summary: Dict[str, Any] = field(default_factory=dict)

    @property
    def success_count(self) -> int:
        return sum(1 for r in self.results if r.success)

    @property
    def failure_count(self) -> int:
        return sum(1 for r in self.results if not r.success)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "success_count": self.success_count,
            "failure_count": self.failure_count,
            "consensus_score": round(self.consensus_score, 3),
            "conflicts_resolved": len(self.conflicts),
            "execution_summary": self.execution_summary,
        }


class TaskDelegator:
    """Handles task assignment to sub-agents."""

    def __init__(
        self,
        strategy: DelegationStrategy = DelegationStrategy.SKILL_MATCH,
    ) -> None:
        self._strategy = strategy
        self._round_robin_index = 0

    def assign(
        self,
        task: DelegatedTask,
        agents: List[AgentProfile],
    ) -> Optional[AgentProfile]:
        available = [a for a in agents if a.is_available]
        if not available:
            return None

        if self._strategy == DelegationStrategy.ROUND_ROBIN:
            return self._round_robin(available)
        elif self._strategy == DelegationStrategy.SKILL_MATCH:
            return self._skill_match(task, available)
        elif self._strategy == DelegationStrategy.LOAD_BALANCED:
            return self._load_balanced(available)
        elif self._strategy == DelegationStrategy.PRIORITY:
            return self._priority_match(task, available)
        elif self._strategy == DelegationStrategy.VOTE:
            return self._best_available(available)
        return available[0]

    def _round_robin(self, agents: List[AgentProfile]) -> AgentProfile:
        idx = self._round_robin_index % len(agents)
        self._round_robin_index += 1
        return agents[idx]

    def _skill_match(self, task: DelegatedTask, agents: List[AgentProfile]) -> AgentProfile:
        scored = []
        for agent in agents:
            score = 0.0
            if agent.matches_capabilities(task.required_capabilities):
                score += 10.0
            matching = sum(1 for c in task.required_capabilities if c in agent.capabilities)
            score += matching * 2.0
            score += agent.success_rate * 5.0
            score -= agent.current_load * 1.0
            scored.append((score, agent))
        scored.sort(key=lambda x: x[0], reverse=True)
        return scored[0][1]

    def _load_balanced(self, agents: List[AgentProfile]) -> AgentProfile:
        return min(agents, key=lambda a: a.current_load)

    def _priority_match(self, task: DelegatedTask, agents: List[AgentProfile]) -> AgentProfile:
        if task.priority >= 8:
            return max(agents, key=lambda a: a.success_rate)
        return self._load_balanced(agents)

    def _best_available(self, agents: List[AgentProfile]) -> AgentProfile:
        return max(agents, key=lambda a: a.success_rate)


class ResultAggregator:
    """Aggregates results from multiple agents."""

    def __init__(
        self,
        llm_fn: Optional[Callable[[str], str]] = None,
    ) -> None:
        self._llm_fn = llm_fn

    def aggregate(
        self,
        task: DelegatedTask,
        results: List[AgentResult],
    ) -> AggregatedResult:
        successful = [r for r in results if r.success]
        failed = [r for r in results if not r.success]

        agg = AggregatedResult(
            task_id=task.task_id,
            results=results,
        )

        if not successful:
            agg.final_output = None
            agg.consensus_score = 0.0
            return agg

        if len(successful) == 1:
            agg.final_output = successful[0].output
            agg.consensus_score = 1.0
            return agg

        outputs = [r.output for r in successful]
        if self._all_same(outputs):
            agg.final_output = outputs[0]
            agg.consensus_score = 1.0
        elif self._llm_fn:
            agg = self._llm_aggregate(task, results, agg)
        else:
            agg.final_output = outputs[0]
            agg.consensus_score = self._compute_similarity(outputs)

        agg.execution_summary = {
            "total_results": len(results),
            "successful": len(successful),
            "failed": len(failed),
            "avg_duration": sum(r.elapsed_seconds for r in results) / max(1, len(results)),
            "total_tokens": sum(r.tokens_used for r in results),
        }
        return agg

    def _all_same(self, outputs: List[Any]) -> bool:
        if not outputs:
            return True
        first = str(outputs[0])
        return all(str(o) == first for o in outputs[1:])

    def _compute_similarity(self, outputs: List[Any]) -> float:
        strings = [str(o) for o in outputs]
        if len(strings) < 2:
            return 1.0
        similarities = []
        for i in range(len(strings)):
            for j in range(i + 1, len(strings)):
                words_i = set(strings[i].lower().split())
                words_j = set(strings[j].lower().split())
                if not words_i and not words_j:
                    similarities.append(1.0)
                    continue
                union = words_i | words_j
                intersection = words_i & words_j
                similarities.append(len(intersection) / max(1, len(union)))
        return sum(similarities) / max(1, len(similarities))

    def _llm_aggregate(
        self,
        task: DelegatedTask,
        results: List[AgentResult],
        agg: AggregatedResult,
    ) -> AggregatedResult:
        outputs_text = []
        for i, r in enumerate([r for r in results if r.success]):
            outputs_text.append(f"Agent {i + 1} ({r.agent_name}):\n{str(r.output)[:500]}")

        prompt = (
            f"Task: {task.description}\n\n"
            f"Multiple agents provided these results:\n\n"
            + "\n\n".join(outputs_text) + "\n\n"
            "Synthesize the best combined result. Respond with JSON:\n"
            '{"output": "<combined result>", "confidence": <0.0-1.0>,'
            ' "reasoning": "<synthesis reasoning>"}'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            agg.final_output = parsed.get("output", "")
            agg.consensus_score = float(parsed.get("confidence", 0.5))
            return agg
        except Exception as exc:
            logger.warning("LLM aggregation failed: %s", exc)
            agg.final_output = results[0].output if results else None
            agg.consensus_score = 0.5
            return agg


class ConflictResolver:
    """Resolves conflicts between different agent outputs."""

    def __init__(
        self,
        llm_fn: Optional[Callable[[str], str]] = None,
    ) -> None:
        self._llm_fn = llm_fn

    def resolve(
        self,
        task: DelegatedTask,
        results: List[AgentResult],
    ) -> ConflictResolution:
        successful = [r for r in results if r.success]
        if len(successful) < 2:
            return ConflictResolution(
                task_id=task.task_id,
                conflicting_results=results,
                resolution_strategy="single_result",
                resolved_output=successful[0].output if successful else None,
                confidence=1.0,
            )

        if self._llm_fn:
            return self._llm_resolve(task, successful)
        return self._heuristic_resolve(task, successful)

    def _heuristic_resolve(
        self,
        task: DelegatedTask,
        results: List[AgentResult],
    ) -> ConflictResolution:
        best = max(results, key=lambda r: r.tokens_used)
        return ConflictResolution(
            task_id=task.task_id,
            conflicting_results=results,
            resolution_strategy="longest_output",
            resolved_output=best.output,
            confidence=0.6,
            reasoning=f"Selected longest output from {best.agent_name}",
        )

    def _llm_resolve(
        self,
        task: DelegatedTask,
        results: List[AgentResult],
    ) -> ConflictResolution:
        outputs_text = []
        for i, r in enumerate(results):
            outputs_text.append(
                f"Agent {i + 1} ({r.agent_name}, tokens={r.tokens_used}):\n"
                f"{str(r.output)[:400]}"
            )

        prompt = (
            f"Task: {task.description}\n\n"
            f"Conflicting results from agents:\n\n"
            + "\n\n".join(outputs_text) + "\n\n"
            "Resolve the conflict. Respond with JSON:\n"
            '{"resolved_output": "<best result>", "confidence": <0.0-1.0>,'
            ' "reasoning": "<why this result is best>"}'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            return ConflictResolution(
                task_id=task.task_id,
                conflicting_results=results,
                resolution_strategy="llm_mediated",
                resolved_output=parsed.get("resolved_output"),
                confidence=float(parsed.get("confidence", 0.5)),
                reasoning=parsed.get("reasoning", ""),
            )
        except Exception as exc:
            logger.warning("LLM conflict resolution failed: %s", exc)
            return self._heuristic_resolve(task, results)


class SupervisorAgent(BaseAgent):
    """Supervisor agent for multi-agent coordination.

    Manages sub-agent registration, task delegation, result aggregation,
    and conflict resolution.
    """

    DEFAULT_CONFIG = AgentConfig(
        name="supervisor_agent",
        max_steps=100,
        max_tokens=120000,
        max_time_seconds=900.0,
        temperature=0.5,
        checkpoint_interval=10,
    )

    def __init__(
        self,
        config: Optional[AgentConfig] = None,
        llm_fn: Optional[Callable[[str], str]] = None,
        delegation_strategy: DelegationStrategy = DelegationStrategy.SKILL_MATCH,
    ) -> None:
        super().__init__(config or self.DEFAULT_CONFIG)
        self._llm_fn = llm_fn
        self._agents: Dict[str, AgentProfile] = {}
        self._tasks: Dict[str, DelegatedTask] = {}
        self._results: Dict[str, AggregatedResult] = {}
        self._delegator = TaskDelegator(delegation_strategy)
        self._aggregator = ResultAggregator(llm_fn=llm_fn)
        self._resolver = ConflictResolver(llm_fn=llm_fn)
        self._phase: str = "plan"

    @property
    def agents(self) -> List[AgentProfile]:
        return list(self._agents.values())

    @property
    def tasks(self) -> Dict[str, DelegatedTask]:
        return dict(self._tasks)

    @property
    def results(self) -> Dict[str, AggregatedResult]:
        return dict(self._results)

    def register_agent(
        self,
        agent: BaseAgent,
        capabilities: Optional[List[str]] = None,
        max_concurrent: int = 1,
    ) -> None:
        profile = AgentProfile(
            agent_id=agent.config.agent_id,
            agent_name=agent.config.name,
            agent=agent,
            capabilities=capabilities or [],
            max_concurrent=max_concurrent,
        )
        self._agents[agent.config.agent_id] = profile
        self._emit_event("agent_registered", profile.to_dict())

    def unregister_agent(self, agent_id: str) -> None:
        self._agents.pop(agent_id, None)

    def create_task(
        self,
        description: str,
        required_capabilities: Optional[List[str]] = None,
        priority: int = 5,
        dependencies: Optional[List[str]] = None,
    ) -> DelegatedTask:
        task_id = f"task_{uuid.uuid4().hex[:8]}"
        task = DelegatedTask(
            task_id=task_id,
            description=description,
            required_capabilities=required_capabilities or [],
            priority=priority,
            dependencies=dependencies or [],
        )
        self._tasks[task_id] = task
        self._emit_event("task_created", task.to_dict())
        return task

    def delegate_task(self, task_id: str) -> bool:
        task = self._tasks.get(task_id)
        if task is None:
            return False

        agent_list = list(self._agents.values())
        agent = self._delegator.assign(task, agent_list)
        if agent is None:
            logger.warning("No available agent for task %s", task_id)
            return False

        task.assigned_agent = agent.agent_id
        task.status = TaskStatus.ASSIGNED
        agent.current_load += 1
        self._emit_event("task_delegated", {"task_id": task_id, "agent": agent.agent_id})
        return True

    def execute_task(self, task_id: str) -> Optional[AggregatedResult]:
        task = self._tasks.get(task_id)
        if task is None or task.assigned_agent is None:
            return None

        agent_profile = self._agents.get(task.assigned_agent)
        if agent_profile is None:
            return None

        task.status = TaskStatus.RUNNING
        task.start_time = time.time()
        self._emit_event("task_started", task.to_dict())

        try:
            agent_result = agent_profile.agent.run(task.description)
            task.end_time = time.time()
            agent_profile.current_load = max(0, agent_profile.current_load - 1)

            if agent_result.success:
                task.status = TaskStatus.COMPLETED
                agent_profile.total_tasks_completed += 1
                if agent_profile.total_tasks_completed > 0:
                    durations = [task.duration or 0]
                    agent_profile.avg_duration = (
                        sum(durations) / len(durations)
                    )
            else:
                task.status = TaskStatus.FAILED
                agent_profile.total_tasks_failed += 1

            task.result = agent_result
            agg = AggregatedResult(
                task_id=task_id,
                results=[agent_result],
                final_output=agent_result.output,
                consensus_score=1.0 if agent_result.success else 0.0,
            )
            self._results[task_id] = agg
            self._emit_event("task_completed", {"task_id": task_id, "success": agent_result.success})
            return agg

        except Exception as exc:
            task.status = TaskStatus.FAILED
            task.end_time = time.time()
            agent_profile.current_load = max(0, agent_profile.current_load - 1)
            agent_profile.total_tasks_failed += 1
            logger.error("Task %s execution failed: %s", task_id, exc)
            self._emit_event("task_failed", {"task_id": task_id, "error": str(exc)})
            return None

    def execute_all_tasks(self) -> Dict[str, AggregatedResult]:
        results = {}
        ready_tasks = self._get_ready_tasks()
        for task in ready_tasks:
            if self.delegate_task(task.task_id):
                result = self.execute_task(task.task_id)
                if result:
                    results[task.task_id] = result
        return results

    def execute_with_redundancy(
        self,
        task_id: str,
        agent_ids: Optional[List[str]] = None,
    ) -> AggregatedResult:
        task = self._tasks.get(task_id)
        if task is None:
            return AggregatedResult(task_id=task_id)

        agents_to_use = []
        if agent_ids:
            agents_to_use = [self._agents[aid] for aid in agent_ids if aid in self._agents]
        else:
            agents_to_use = [a for a in self._agents.values() if a.is_available]

        all_results = []
        for agent_profile in agents_to_use[:3]:
            task.assigned_agent = agent_profile.agent_id
            result = self.execute_task(task_id)
            if result and result.results:
                all_results.extend(result.results)

        if len(all_results) > 1:
            has_conflicts = not self._all_outputs_match(all_results)
            agg = self._aggregator.aggregate(task, all_results)
            if has_conflicts:
                conflict = self._resolver.resolve(task, all_results)
                agg.conflicts.append(conflict)
            return agg

        if all_results:
            return AggregatedResult(
                task_id=task_id,
                results=all_results,
                final_output=all_results[0].output,
                consensus_score=1.0,
            )
        return AggregatedResult(task_id=task_id)

    def _all_outputs_match(self, results: List[AgentResult]) -> bool:
        outputs = [str(r.output) for r in results if r.success]
        if len(outputs) < 2:
            return True
        return all(o == outputs[0] for o in outputs[1:])

    def _get_ready_tasks(self) -> List[DelegatedTask]:
        completed_ids = {
            tid for tid, t in self._tasks.items()
            if t.status == TaskStatus.COMPLETED
        }
        ready = []
        for task in self._tasks.values():
            if task.status != TaskStatus.PENDING:
                continue
            if all(dep in completed_ids for dep in task.dependencies):
                ready.append(task)
        ready.sort(key=lambda t: t.priority, reverse=True)
        return ready

    def on_init(self) -> None:
        self._phase = "plan"
        self._emit_event("supervisor_init", {"agent_count": len(self._agents)})

    def think(self, observation: str) -> str:
        if self._phase == "plan":
            return self._plan_decomposition(observation)
        return f"Executing {len([t for t in self._tasks.values() if not t.is_terminal])} remaining tasks."

    def _plan_decomposition(self, task: str) -> str:
        if self._llm_fn:
            agents_desc = "\n".join(
                f"- {a.agent_name}: {a.capabilities}" for a in self._agents.values()
            )
            prompt = (
                f"Task: {task}\n\n"
                f"Available agents:\n{agents_desc}\n\n"
                "Decompose this task into sub-tasks for the available agents.\n"
                'Respond with JSON array:\n'
                '[{"description": "<task>", "required_capabilities": ["<cap>"],'
                ' "priority": <1-10>}]'
            )
            try:
                raw = self._llm_fn(prompt)
                parsed = json.loads(raw)
                for item in parsed if isinstance(parsed, list) else []:
                    self.create_task(
                        description=item.get("description", ""),
                        required_capabilities=item.get("required_capabilities", []),
                        priority=item.get("priority", 5),
                    )
                return f"Created {len(parsed) if isinstance(parsed, list) else 0} sub-tasks"
            except Exception as exc:
                logger.warning("LLM decomposition failed: %s", exc)

        self.create_task(description=task)
        return "Created single task"

    def act(self, thought: str) -> str:
        if self._phase == "plan":
            self._phase = "execute"
            results = self.execute_all_tasks()
            return json.dumps(
                {tid: r.to_dict() for tid, r in results.items()},
                indent=2,
            )
        return thought

    def observe(self, action_result: str) -> str:
        return action_result

    def should_continue(self) -> bool:
        if super().should_continue() is False:
            return False
        if self._phase == "execute":
            pending = [t for t in self._tasks.values() if not t.is_terminal]
            return len(pending) > 0
        return True

    def run(self, initial_input: str, context: Optional[Dict[str, Any]] = None) -> AgentResult:
        result = super().run(initial_input, context)
        result.metadata["agent_profiles"] = [a.to_dict() for a in self._agents.values()]
        result.metadata["task_summary"] = {
            tid: t.to_dict() for tid, t in self._tasks.items()
        }
        result.metadata["aggregated_results"] = {
            rid: r.to_dict() for rid, r in self._results.items()
        }
        return result

    def get_task_result(self, task_id: str) -> Optional[AggregatedResult]:
        return self._results.get(task_id)

    def get_available_agents(self) -> List[AgentProfile]:
        return [a for a in self._agents.values() if a.is_available]

    def get_agent_stats(self) -> Dict[str, Dict[str, Any]]:
        stats = {}
        for aid, profile in self._agents.items():
            stats[aid] = profile.to_dict()
        return stats

    def cancel_task(self, task_id: str) -> bool:
        task = self._tasks.get(task_id)
        if task and not task.is_terminal:
            task.status = TaskStatus.CANCELLED
            if task.assigned_agent and task.assigned_agent in self._agents:
                self._agents[task.assigned_agent].current_load = max(
                    0, self._agents[task.assigned_agent].current_load - 1
                )
            return True
        return False

    def _default_llm_fn(self, prompt: str) -> str:
        raise NotImplementedError("No LLM function provided.")

    def __repr__(self) -> str:
        return (
            f"SupervisorAgent(id={self._config.agent_id!r}, "
            f"agents={len(self._agents)}, "
            f"tasks={len(self._tasks)})"
        )
