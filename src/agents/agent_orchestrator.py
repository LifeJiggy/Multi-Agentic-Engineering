"""
Agent Orchestrator Module

Provides orchestration capabilities for managing multiple agents,
including task delegation, result aggregation, conflict resolution,
and workload distribution.
"""

import asyncio
import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import (
    Any, Callable, Dict, List, Optional, Set, Tuple, Union
)

logger = logging.getLogger(__name__)


class DelegationStrategy(Enum):
    """Task delegation strategies."""
    ROUND_ROBIN = "round_robin"
    LOAD_BALANCED = "load_balanced"
    SKILL_BASED = "skill_based"
    COST_OPTIMIZED = "cost_optimized"
    PRIORITY_BASED = "priority_based"


class ConflictResolution(Enum):
    """Conflict resolution strategies."""
    FIRST_WINS = "first_wins"
    LAST_WINS = "last_wins"
    VOTE = "vote"
    MERGE = "merge"
    ESCALATE = "escalate"


class TaskPriority(Enum):
    """Task priority levels."""
    LOW = 0
    MEDIUM = 1
    HIGH = 2
    CRITICAL = 3


class TaskStatus(Enum):
    """Task execution status."""
    PENDING = "pending"
    ASSIGNED = "assigned"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class Task:
    """Represents a task to be executed."""
    task_id: str
    description: str
    priority: TaskPriority = TaskPriority.MEDIUM
    required_skills: List[str] = field(default_factory=list)
    max_agents: int = 1
    timeout_seconds: int = 300
    dependencies: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class TaskResult:
    """Result of task execution."""
    task_id: str
    agent_id: str
    status: TaskStatus
    result: Optional[Any] = None
    error: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentWorkload:
    """Tracks agent workload."""
    agent_id: str
    current_tasks: int = 0
    completed_tasks: int = 0
    failed_tasks: int = 0
    total_time_seconds: float = 0.0
    skills: List[str] = field(default_factory=list)
    cost_per_task: float = 1.0


@dataclass
class OrchestrationConfig:
    """Configuration for the orchestrator."""
    strategy: DelegationStrategy = DelegationStrategy.ROUND_ROBIN
    conflict_resolution: ConflictResolution = ConflictResolution.FIRST_WINS
    max_concurrent_tasks: int = 10
    task_timeout_seconds: int = 300
    enable_caching: bool = True
    cache_ttl_seconds: int = 3600


class OrchestratorError(Exception):
    """Base orchestrator error."""
    pass


class TaskAssignmentError(OrchestratorError):
    """Error assigning task to agent."""
    def __init__(self, task_id: str, message: str):
        self.task_id = task_id
        super().__init__(f"Task {task_id}: {message}")


class AggregationError(OrchestratorError):
    """Error aggregating results."""
    def __init__(self, message: str):
        super().__init__(f"Aggregation error: {message}")


class AgentOrchestrator:
    """
    Orchestrates multiple agents for complex task execution.
    
    Features:
    - Multiple delegation strategies
    - Task dependency management
    - Result aggregation
    - Conflict resolution
    - Workload monitoring
    """
    
    def __init__(self, config: Optional[OrchestrationConfig] = None):
        """
        Initialize the orchestrator.
        
        Args:
            config: Orchestration configuration
        """
        self.config = config or OrchestrationConfig()
        
        self._agents: Dict[str, Any] = {}
        self._workloads: Dict[str, AgentWorkload] = {}
        self._tasks: Dict[str, Task] = {}
        self._task_results: Dict[str, List[TaskResult]] = defaultdict(list)
        self._task_queue: List[Task] = []
        self._running_tasks: Set[str] = set()
        self._completed_tasks: Set[str] = set()
        
        self._delegation_index = 0
        self._result_cache: Dict[str, Any] = {}
        
        self._aggregators: Dict[str, Callable] = {}
        self._validators: Dict[str, Callable] = {}
        
        logger.info("AgentOrchestrator initialized")
    
    def register_agent(
        self,
        agent_id: str,
        agent: Any,
        skills: Optional[List[str]] = None,
        cost_per_task: float = 1.0
    ) -> None:
        """
        Register an agent for orchestration.
        
        Args:
            agent_id: Unique agent identifier
            agent: Agent instance
            skills: Agent capabilities
            cost_per_task: Cost per task execution
        """
        self._agents[agent_id] = agent
        self._workloads[agent_id] = AgentWorkload(
            agent_id=agent_id,
            skills=skills or [],
            cost_per_task=cost_per_task
        )
        
        logger.info(
            f"Registered agent {agent_id} with skills: {skills}"
        )
    
    def unregister_agent(self, agent_id: str) -> bool:
        """
        Unregister an agent.
        
        Args:
            agent_id: Agent to unregister
            
        Returns:
            True if unregistered, False if not found
        """
        if agent_id in self._agents:
            del self._agents[agent_id]
            del self._workloads[agent_id]
            logger.info(f"Unregistered agent {agent_id}")
            return True
        return False
    
    def submit_task(
        self,
        task: Union[Task, Dict[str, Any]]
    ) -> str:
        """
        Submit a task for execution.
        
        Args:
            task: Task to execute
            
        Returns:
            Task ID
        """
        if isinstance(task, dict):
            task = self._dict_to_task(task)
        
        if not task.task_id:
            task.task_id = str(uuid.uuid4())
        
        self._tasks[task.task_id] = task
        
        if self._can_execute(task):
            self._task_queue.append(task)
            self._task_queue.sort(
                key=lambda t: t.priority.value,
                reverse=True
            )
        else:
            logger.debug(
                f"Task {task.task_id} queued waiting for dependencies"
            )
        
        logger.info(f"Submitted task {task.task_id}")
        return task.task_id
    
    def _dict_to_task(self, data: Dict[str, Any]) -> Task:
        """Convert dictionary to Task."""
        priority_str = data.get("priority", "medium")
        try:
            priority = TaskPriority[priority_str.upper()]
        except KeyError:
            priority = TaskPriority.MEDIUM
        
        return Task(
            task_id=data.get("task_id", ""),
            description=data.get("description", ""),
            priority=priority,
            required_skills=data.get("required_skills", []),
            max_agents=data.get("max_agents", 1),
            timeout_seconds=data.get("timeout_seconds", 300),
            dependencies=data.get("dependencies", []),
            metadata=data.get("metadata", {})
        )
    
    def _can_execute(self, task: Task) -> bool:
        """Check if task dependencies are met."""
        return all(
            dep in self._completed_tasks
            for dep in task.dependencies
        )
    
    def assign_task(self, task_id: str) -> Optional[str]:
        """
        Assign a task to the best available agent.
        
        Args:
            task_id: Task to assign
            
        Returns:
            Assigned agent ID or None
            
        Raises:
            TaskAssignmentError: If assignment fails
        """
        task = self._tasks.get(task_id)
        if task is None:
            raise TaskAssignmentError(task_id, "Task not found")
        
        agent_id = self._select_agent(task)
        if agent_id is None:
            logger.warning(f"No suitable agent for task {task_id}")
            return None
        
        self._workloads[agent_id].current_tasks += 1
        self._running_tasks.add(task_id)
        
        logger.info(f"Assigned task {task_id} to agent {agent_id}")
        return agent_id
    
    def _select_agent(self, task: Task) -> Optional[str]:
        """Select best agent based on strategy."""
        available = [
            (aid, w) for aid, w in self._workloads.items()
            if w.current_tasks < self.config.max_concurrent_tasks
        ]
        
        if not available:
            return None
        
        if self.config.strategy == DelegationStrategy.ROUND_ROBIN:
            return self._select_round_robin(available)
        elif self.config.strategy == DelegationStrategy.LOAD_BALANCED:
            return self._select_load_balanced(available)
        elif self.config.strategy == DelegationStrategy.SKILL_BASED:
            return self._select_skill_based(available, task)
        elif self.config.strategy == DelegationStrategy.COST_OPTIMIZED:
            return self._select_cost_optimized(available)
        elif self.config.strategy == DelegationStrategy.PRIORITY_BASED:
            return self._select_priority_based(available)
        
        return available[0][0] if available else None
    
    def _select_round_robin(
        self,
        available: List[Tuple[str, AgentWorkload]]
    ) -> str:
        """Round-robin selection."""
        idx = self._delegation_index % len(available)
        self._delegation_index += 1
        return available[idx][0]
    
    def _select_load_balanced(
        self,
        available: List[Tuple[str, AgentWorkload]]
    ) -> str:
        """Select agent with lowest workload."""
        return min(available, key=lambda x: x[1].current_tasks)[0]
    
    def _select_skill_based(
        self,
        available: List[Tuple[str, AgentWorkload]],
        task: Task
    ) -> Optional[str]:
        """Select agent with best skill match."""
        if not task.required_skills:
            return self._select_load_balanced(available)
        
        def skill_match(item: Tuple[str, AgentWorkload]) -> int:
            _, workload = item
            return len(
                set(task.required_skills) & set(workload.skills)
            )
        
        best = max(available, key=skill_match)
        return best[0] if skill_match(best) > 0 else None
    
    def _select_cost_optimized(
        self,
        available: List[Tuple[str, AgentWorkload]]
    ) -> str:
        """Select cheapest agent."""
        return min(available, key=lambda x: x[1].cost_per_task)[0]
    
    def _select_priority_based(
        self,
        available: List[Tuple[str, AgentWorkload]]
    ) -> str:
        """Select agent with fewest completed tasks (fairness)."""
        return min(available, key=lambda x: x[1].completed_tasks)[0]
    
    async def execute_task(
        self,
        task_id: str,
        agent_id: str
    ) -> TaskResult:
        """
        Execute a task with the assigned agent.
        
        Args:
            task_id: Task to execute
            agent_id: Agent to execute with
            
        Returns:
            TaskResult
        """
        task = self._tasks.get(task_id)
        agent = self._agents.get(agent_id)
        
        if task is None or agent is None:
            return TaskResult(
                task_id=task_id,
                agent_id=agent_id,
                status=TaskStatus.FAILED,
                error="Task or agent not found"
            )
        
        result = TaskResult(
            task_id=task_id,
            agent_id=agent_id,
            status=TaskStatus.RUNNING,
            started_at=datetime.now()
        )
        
        try:
            if hasattr(agent, 'execute'):
                agent_result = await agent.execute(task.description)
            else:
                agent_result = {"task": task.description}
            
            result.status = TaskStatus.COMPLETED
            result.result = agent_result
            result.completed_at = datetime.now()
            
            self._workloads[agent_id].completed_tasks += 1
            self._completed_tasks.add(task_id)
            self._running_tasks.discard(task_id)
            
        except Exception as e:
            result.status = TaskStatus.FAILED
            result.error = str(e)
            result.completed_at = datetime.now()
            
            self._workloads[agent_id].failed_tasks += 1
            self._running_tasks.discard(task_id)
            
            logger.error(f"Task {task_id} failed: {e}")
        
        self._task_results[task_id].append(result)
        
        elapsed = (result.completed_at - result.started_at).total_seconds()
        self._workloads[agent_id].total_time_seconds += elapsed
        self._workloads[agent_id].current_tasks -= 1
        
        return result
    
    def get_results(self, task_id: str) -> List[TaskResult]:
        """Get all results for a task."""
        return self._task_results.get(task_id, [])
    
    def aggregate_results(
        self,
        task_id: str,
        aggregator: Optional[str] = None
    ) -> Any:
        """
        Aggregate results from multiple agents.
        
        Args:
            task_id: Task to aggregate results for
            aggregator: Aggregation strategy name
            
        Returns:
            Aggregated result
        """
        results = self._task_results.get(task_id, [])
        
        if not results:
            return None
        
        completed = [
            r for r in results
            if r.status == TaskStatus.COMPLETED
        ]
        
        if not completed:
            return {"error": "No completed results"}
        
        if aggregator and aggregator in self._aggregators:
            return self._aggregators[aggregator](completed)
        
        if len(completed) == 1:
            return completed[0].result
        
        return self._default_aggregation(completed)
    
    def _default_aggregation(
        self,
        results: List[TaskResult]
    ) -> Dict[str, Any]:
        """Default result aggregation."""
        return {
            "results": [r.result for r in results],
            "count": len(results),
            "agents": [r.agent_id for r in results]
        }
    
    def register_aggregator(
        self,
        name: str,
        func: Callable[[List[TaskResult]], Any]
    ) -> None:
        """Register a custom aggregator."""
        self._aggregators[name] = func
        logger.info(f"Registered aggregator: {name}")
    
    def resolve_conflicts(
        self,
        task_id: str,
        strategy: Optional[ConflictResolution] = None
    ) -> Any:
        """
        Resolve conflicts between multiple results.
        
        Args:
            task_id: Task with conflicting results
            strategy: Resolution strategy
            
        Returns:
            Resolved result
        """
        strategy = strategy or self.config.conflict_resolution
        results = self._task_results.get(task_id, [])
        
        if not results:
            return None
        
        if strategy == ConflictResolution.FIRST_WINS:
            return results[0].result
        elif strategy == ConflictResolution.LAST_WINS:
            return results[-1].result
        elif strategy == ConflictResolution.VOTE:
            return self._vote_resolution(results)
        elif strategy == ConflictResolution.MERGE:
            return self._merge_resolution(results)
        else:
            return results[0].result
    
    def _vote_resolution(
        self,
        results: List[TaskResult]
    ) -> Any:
        """Majority vote resolution."""
        result_counts: Dict[str, int] = defaultdict(int)
        result_map: Dict[str, Any] = {}
        
        for r in results:
            key = str(r.result)
            result_counts[key] += 1
            result_map[key] = r.result
        
        winner = max(result_counts, key=result_counts.get)
        return result_map[winner]
    
    def _merge_resolution(
        self,
        results: List[TaskResult]
    ) -> Dict[str, Any]:
        """Merge all results."""
        merged = {}
        for r in results:
            if isinstance(r.result, dict):
                merged.update(r.result)
            else:
                merged[str(r.agent_id)] = r.result
        return merged
    
    def get_workload(self, agent_id: str) -> Optional[AgentWorkload]:
        """Get agent workload info."""
        return self._workloads.get(agent_id)
    
    def get_all_workloads(self) -> Dict[str, AgentWorkload]:
        """Get all agent workloads."""
        return dict(self._workloads)
    
    def get_queue_status(self) -> Dict[str, Any]:
        """Get task queue status."""
        return {
            "queued": len(self._task_queue),
            "running": len(self._running_tasks),
            "completed": len(self._completed_tasks),
            "total": len(self._tasks)
        }
    
    def cancel_task(self, task_id: str) -> bool:
        """
        Cancel a task.
        
        Args:
            task_id: Task to cancel
            
        Returns:
            True if cancelled
        """
        if task_id in self._tasks:
            self._tasks[task_id] = None
            self._running_tasks.discard(task_id)
            self._task_queue = [
                t for t in self._task_queue
                if t.task_id != task_id
            ]
            logger.info(f"Cancelled task {task_id}")
            return True
        return False
    
    def clear_completed(self) -> int:
        """Clear completed tasks. Returns count cleared."""
        count = len(self._completed_tasks)
        self._completed_tasks.clear()
        return count
    
    def get_stats(self) -> Dict[str, Any]:
        """Get orchestration statistics."""
        total_tasks = len(self._tasks)
        completed = len(self._completed_tasks)
        running = len(self._running_tasks)
        
        agent_stats = {}
        for aid, workload in self._workloads.items():
            agent_stats[aid] = {
                "current_tasks": workload.current_tasks,
                "completed": workload.completed_tasks,
                "failed": workload.failed_tasks,
                "avg_time": (
                    workload.total_time_seconds /
                    max(workload.completed_tasks, 1)
                )
            }
        
        return {
            "total_tasks": total_tasks,
            "completed": completed,
            "running": running,
            "queued": len(self._task_queue),
            "agents": len(self._agents),
            "agent_stats": agent_stats,
            "strategy": self.config.strategy.value
        }
