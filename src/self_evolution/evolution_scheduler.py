"""
Evolution Scheduler Module

Manages scheduling of evolution tasks with priority-based execution,
resource-aware scheduling, and task lifecycle management.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set
from queue import PriorityQueue
import threading

logger = logging.getLogger(__name__)


class TaskStatus(Enum):
    """Status of an evolution task."""
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    BLOCKED = "blocked"


class Priority(Enum):
    """Task priority levels."""
    CRITICAL = 0
    HIGH = 1
    MEDIUM = 2
    LOW = 3
    BACKGROUND = 4
    
    def __lt__(self, other: Priority) -> bool:
        return self.value < other.value


class ResourceType(Enum):
    """Types of resources."""
    CPU = "cpu"
    MEMORY = "memory"
    STORAGE = "storage"
    NETWORK = "network"
    API_CALLS = "api_calls"


@dataclass
class ResourceLimit:
    """Resource constraints for scheduling."""
    cpu_percent: float = 80.0
    memory_mb: int = 1024
    storage_mb: int = 512
    max_concurrent_tasks: int = 3
    api_calls_per_minute: int = 60
    timeout_seconds: int = 300


@dataclass
class ResourceEstimate:
    """Estimated resource requirements for a task."""
    cpu_percent: float = 0.0
    memory_mb: int = 0
    storage_mb: int = 0
    estimated_duration_seconds: float = 0.0
    api_calls_needed: int = 0
    
    def fits_within(self, limit: ResourceLimit) -> bool:
        """Check if estimate fits within resource limits."""
        return (
            self.cpu_percent <= limit.cpu_percent
            and self.memory_mb <= limit.memory_mb
            and self.storage_mb <= limit.storage_mb
        )


@dataclass
class EvolutionTask:
    """Represents an evolution task."""
    task_id: str
    task_type: str
    priority: Priority
    target: str
    created_at: datetime = field(default_factory=datetime.now)
    scheduled_at: Optional[datetime] = None
    deadline: Optional[datetime] = None
    status: TaskStatus = TaskStatus.PENDING
    dependencies: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    resource_estimate: Optional[ResourceEstimate] = None
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    
    def __lt__(self, other: EvolutionTask) -> bool:
        """Compare tasks by priority."""
        return self.priority < other.priority


@dataclass
class TaskResult:
    """Result of task execution."""
    task_id: str
    success: bool
    duration_seconds: float
    output: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    timestamp: datetime = field(default_factory=datetime.now)


@dataclass
class SchedulerState:
    """Current state of the scheduler."""
    total_scheduled: int = 0
    total_completed: int = 0
    total_failed: int = 0
    total_cancelled: int = 0
    running_tasks: int = 0
    queued_tasks: int = 0
    last_cycle_at: Optional[datetime] = None


class EvolutionScheduler:
    """
    Manages scheduling and execution of evolution tasks.
    
    Provides priority-based scheduling, resource-aware execution,
    and comprehensive task lifecycle management.
    """
    
    def __init__(
        self,
        max_concurrent: int = 3,
        resource_limit: Optional[ResourceLimit] = None,
        queue_size_limit: int = 100,
        task_timeout: int = 300,
    ):
        """
        Initialize the evolution scheduler.
        
        Args:
            max_concurrent: Maximum concurrent tasks
            resource_limit: Resource constraints
            queue_size_limit: Maximum queue size
            task_timeout: Default task timeout in seconds
        """
        self.max_concurrent = max_concurrent
        self.resource_limit = resource_limit or ResourceLimit(
            max_concurrent_tasks=max_concurrent
        )
        self.queue_size_limit = queue_size_limit
        self.task_timeout = task_timeout
        
        self._tasks: Dict[str, EvolutionTask] = {}
        self._queue: PriorityQueue[EvolutionTask] = PriorityQueue()
        self._running: Dict[str, EvolutionTask] = {}
        self._completed: List[TaskResult] = []
        self._cancelled: Set[str] = set()
        
        self._task_counter = 0
        self._lock = threading.Lock()
        self._handlers: Dict[str, Callable] = {}
        
        self._state = SchedulerState()
        
        logger.info(
            f"EvolutionScheduler initialized with max_concurrent={max_concurrent}"
        )
    
    def register_handler(
        self, task_type: str, handler: Callable[[EvolutionTask], Dict[str, Any]]
    ) -> None:
        """
        Register a handler for a task type.
        
        Args:
            task_type: The task type to handle
            handler: Callable that executes the task
        """
        self._handlers[task_type] = handler
        logger.debug(f"Registered handler for {task_type}")
    
    def schedule_task(self, task: EvolutionTask) -> str:
        """
        Schedule a task for execution.
        
        Args:
            task: The task to schedule
            
        Returns:
            Task ID
        """
        with self._lock:
            if task.task_id in self._tasks:
                raise ValueError(f"Task {task.task_id} already exists")
            
            if self._queue.qsize() >= self.queue_size_limit:
                raise RuntimeError("Queue size limit reached")
            
            task.status = TaskStatus.QUEUED
            self._tasks[task.task_id] = task
            self._queue.put(task)
            self._state.total_scheduled += 1
            self._state.queued_tasks = self._queue.qsize()
            
            logger.info(
                f"Scheduled task {task.task_id} "
                f"(priority={task.priority.name}, type={task.task_type})"
            )
            
            return task.task_id
    
    def create_and_schedule(
        self,
        task_type: str,
        priority: Priority,
        target: str,
        deadline: Optional[datetime] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Create and schedule a new task.
        
        Args:
            task_type: Type of task
            priority: Task priority
            target: Target of the task
            deadline: Optional deadline
            metadata: Optional metadata
            
        Returns:
            Task ID
        """
        self._task_counter += 1
        task_id = f"task_{self._task_counter:06d}"
        
        task = EvolutionTask(
            task_id=task_id,
            task_type=task_type,
            priority=priority,
            target=target,
            deadline=deadline,
            metadata=metadata or {},
        )
        
        return self.schedule_task(task)
    
    def prioritize_tasks(self) -> List[EvolutionTask]:
        """
        Get tasks ordered by priority.
        
        Returns:
            List of tasks in priority order
        """
        tasks = []
        while not self._queue.empty():
            tasks.append(self._queue.get())
        
        for task in tasks:
            self._queue.put(task)
        
        return sorted(tasks, key=lambda t: t.priority.value)
    
    def execute_due_tasks(self) -> List[TaskResult]:
        """
        Execute all tasks that are due.
        
        Returns:
            List of task execution results
        """
        results: List[TaskResult] = []
        
        with self._lock:
            available_slots = self.max_concurrent - len(self._running)
            
            if available_slots <= 0:
                return results
            
            due_tasks = self._get_due_tasks(available_slots)
            
            for task in due_tasks:
                self._start_task(task)
        
        for task_id in list(self._running.keys()):
            task = self._running[task_id]
            if self._is_task_complete(task):
                result = self._complete_task(task)
                results.append(result)
        
        return results
    
    def _get_due_tasks(self, max_count: int) -> List[EvolutionTask]:
        """Get tasks that are due for execution."""
        due_tasks: List[EvolutionTask] = []
        
        temp_queue: PriorityQueue[EvolutionTask] = PriorityQueue()
        
        while not self._queue.empty() and len(due_tasks) < max_count:
            task = self._queue.get()
            
            if task.task_id in self._cancelled:
                continue
            
            if task.status != TaskStatus.QUEUED:
                continue
            
            if task.deadline and task.deadline < datetime.now():
                task.status = TaskStatus.CANCELLED
                self._cancelled.add(task.task_id)
                logger.warning(f"Task {task.task_id} expired (past deadline)")
                continue
            
            if not self._check_dependencies(task):
                task.status = TaskStatus.BLOCKED
                temp_queue.put(task)
                continue
            
            if not self._check_resources(task):
                temp_queue.put(task)
                continue
            
            due_tasks.append(task)
        
        while not self._queue.empty():
            task = self._queue.get()
            if task.task_id not in self._cancelled:
                temp_queue.put(task)
        
        while not temp_queue.empty():
            self._queue.put(temp_queue.get())
        
        return due_tasks
    
    def _check_dependencies(self, task: EvolutionTask) -> bool:
        """Check if task dependencies are satisfied."""
        for dep_id in task.dependencies:
            if dep_id in self._running:
                return False
            dep_task = self._tasks.get(dep_id)
            if dep_task and dep_task.status != TaskStatus.COMPLETED:
                return False
        return True
    
    def _check_resources(self, task: EvolutionTask) -> bool:
        """Check if resources are available for the task."""
        if len(self._running) >= self.resource_limit.max_concurrent_tasks:
            return False
        
        if task.resource_estimate:
            if not task.resource_estimate.fits_within(self.resource_limit):
                return False
        
        return True
    
    def _start_task(self, task: EvolutionTask) -> None:
        """Start task execution."""
        task.status = TaskStatus.RUNNING
        task.scheduled_at = datetime.now()
        self._running[task.task_id] = task
        self._state.running_tasks = len(self._running)
        self._state.queued_tasks = self._queue.qsize()
        
        logger.info(f"Started task {task.task_id}")
    
    def _is_task_complete(self, task: EvolutionTask) -> bool:
        """Check if a running task is complete."""
        if task.scheduled_at is None:
            return False
        
        elapsed = (datetime.now() - task.scheduled_at).total_seconds()
        
        if elapsed > task.task_timeout:
            task.status = TaskStatus.FAILED
            task.error = "Task timed out"
            return True
        
        if task.handler_result is not None:
            return True
        
        return False
    
    def _complete_task(self, task: EvolutionTask) -> TaskResult:
        """Complete a task and record its result."""
        duration = 0.0
        if task.scheduled_at:
            duration = (datetime.now() - task.scheduled_at).total_seconds()
        
        success = task.status != TaskStatus.FAILED
        
        result = TaskResult(
            task_id=task.task_id,
            success=success,
            duration_seconds=duration,
            output=task.result,
            error=task.error,
        )
        
        task.status = TaskStatus.COMPLETED if success else TaskStatus.FAILED
        self._completed.append(result)
        
        if task.task_id in self._running:
            del self._running[task.task_id]
        
        self._state.running_tasks = len(self._running)
        self._state.total_completed += 1 if success else 0
        self._state.total_failed += 0 if success else 1
        
        logger.info(
            f"Task {task.task_id} {'completed' if success else 'failed'} "
            f"in {duration:.1f}s"
        )
        
        return result
    
    def cancel_task(self, task_id: str) -> bool:
        """
        Cancel a task.
        
        Args:
            task_id: ID of the task to cancel
            
        Returns:
            True if cancelled successfully
        """
        with self._lock:
            if task_id in self._running:
                task = self._running[task_id]
                task.status = TaskStatus.CANCELLED
                del self._running[task_id]
                self._cancelled.add(task_id)
                self._state.running_tasks = len(self._running)
                logger.info(f"Cancelled running task {task_id}")
                return True
            
            if task_id in self._tasks:
                task = self._tasks[task_id]
                if task.status == TaskStatus.QUEUED:
                    task.status = TaskStatus.CANCELLED
                    self._cancelled.add(task_id)
                    self._state.total_cancelled += 1
                    logger.info(f"Cancelled queued task {task_id}")
                    return True
            
            return False
    
    def estimate_resources(
        self, task: EvolutionTask
    ) -> ResourceEstimate:
        """
        Estimate resource requirements for a task.
        
        Args:
            task: The task to estimate
            
        Returns:
            ResourceEstimate
        """
        base_estimates = {
            "prompt_optimization": ResourceEstimate(
                cpu_percent=30.0,
                memory_mb=256,
                estimated_duration_seconds=60,
                api_calls_needed=10,
            ),
            "agent_tuning": ResourceEstimate(
                cpu_percent=40.0,
                memory_mb=512,
                estimated_duration_seconds=120,
                api_calls_needed=20,
            ),
            "pattern_extraction": ResourceEstimate(
                cpu_percent=50.0,
                memory_mb=1024,
                estimated_duration_seconds=180,
                api_calls_needed=5,
            ),
            "performance_analysis": ResourceEstimate(
                cpu_percent=35.0,
                memory_mb=256,
                estimated_duration_seconds=90,
                api_calls_needed=0,
            ),
        }
        
        estimate = base_estimates.get(
            task.task_type,
            ResourceEstimate(
                cpu_percent=20.0,
                memory_mb=128,
                estimated_duration_seconds=60,
                api_calls_needed=5,
            ),
        )
        
        if "complex" in task.metadata.get("tags", []):
            estimate.cpu_percent *= 1.5
            estimate.memory_mb = int(estimate.memory_mb * 1.5)
            estimate.estimated_duration_seconds *= 2
        
        task.resource_estimate = estimate
        return estimate
    
    def get_task(self, task_id: str) -> Optional[EvolutionTask]:
        """Get a task by ID."""
        return self._tasks.get(task_id)
    
    def get_running_tasks(self) -> List[EvolutionTask]:
        """Get all currently running tasks."""
        return list(self._running.values())
    
    def get_queued_tasks(self) -> List[EvolutionTask]:
        """Get all queued tasks."""
        tasks = []
        temp: List[EvolutionTask] = []
        
        while not self._queue.empty():
            task = self._queue.get()
            tasks.append(task)
            temp.append(task)
        
        for task in temp:
            self._queue.put(task)
        
        return tasks
    
    def get_completed_results(self) -> List[TaskResult]:
        """Get all completed task results."""
        return self._completed.copy()
    
    def get_state(self) -> SchedulerState:
        """Get current scheduler state."""
        self._state.running_tasks = len(self._running)
        self._state.queued_tasks = self._queue.qsize()
        return self._state
    
    def clear_queue(self) -> int:
        """Clear all pending tasks from the queue."""
        count = 0
        while not self._queue.empty():
            task = self._queue.get()
            task.status = TaskStatus.CANCELLED
            self._cancelled.add(task.task_id)
            count += 1
        
        self._state.queued_tasks = 0
        self._state.total_cancelled += count
        
        logger.info(f"Cleared {count} tasks from queue")
        return count
    
    def get_statistics(self) -> Dict[str, Any]:
        """Get scheduler statistics."""
        return {
            "state": {
                "total_scheduled": self._state.total_scheduled,
                "total_completed": self._state.total_completed,
                "total_failed": self._state.total_failed,
                "total_cancelled": self._state.total_cancelled,
                "running": self._state.running_tasks,
                "queued": self._state.queued_tasks,
            },
            "handlers_registered": list(self._handlers.keys()),
            "queue_size_limit": self.queue_size_limit,
            "max_concurrent": self.max_concurrent,
        }
    
    def reset(self) -> None:
        """Reset the scheduler to initial state."""
        self._tasks.clear()
        self._running.clear()
        self._completed.clear()
        self._cancelled.clear()
        
        while not self._queue.empty():
            self._queue.get()
        
        self._state = SchedulerState()
        logger.info("Scheduler reset")


def create_scheduler(
    config: Optional[Dict[str, Any]] = None,
) -> EvolutionScheduler:
    """
    Factory function to create an EvolutionScheduler.
    
    Args:
        config: Optional configuration dictionary
        
    Returns:
        Configured EvolutionScheduler instance
    """
    config = config or {}
    
    resource_limit = ResourceLimit(
        cpu_percent=config.get("cpu_percent", 80.0),
        memory_mb=config.get("memory_mb", 1024),
        max_concurrent_tasks=config.get("max_concurrent", 3),
    )
    
    return EvolutionScheduler(
        max_concurrent=config.get("max_concurrent", 3),
        resource_limit=resource_limit,
        queue_size_limit=config.get("queue_size_limit", 100),
        task_timeout=config.get("task_timeout", 300),
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    scheduler = create_scheduler({
        "max_concurrent": 2,
        "queue_size_limit": 10,
    })
    
    def dummy_handler(task: EvolutionTask) -> Dict[str, Any]:
        time.sleep(0.1)
        return {"status": "success", "task_type": task.task_type}
    
    scheduler.register_handler("prompt_optimization", dummy_handler)
    scheduler.register_handler("agent_tuning", dummy_handler)
    
    task_ids = []
    for i in range(5):
        task_id = scheduler.create_and_schedule(
            task_type="prompt_optimization" if i % 2 == 0 else "agent_tuning",
            priority=Priority.HIGH if i < 2 else Priority.MEDIUM,
            target=f"agent_{i}",
        )
        task_ids.append(task_id)
    
    print(f"Scheduled {len(task_ids)} tasks")
    print(f"State: {scheduler.get_state()}")
    
    results = scheduler.execute_due_tasks()
    print(f"Executed {len(results)} tasks")
    
    print(f"\nStatistics: {scheduler.get_statistics()}")
