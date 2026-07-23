"""Tasks module — task management for the Multi-Agent Engineering System."""

from .base import (
    Task,
    TaskStatus,
    TaskPriority,
    TaskResult,
    TaskEvent,
    TaskEventType,
    TaskBatch,
    TaskSummary,
    TaskValidationError,
    GraphSnapshot,
    PriorityDeque,
    create_task,
    clone_task,
    validate_task,
    validate_transition,
)
from .manager import (
    TaskManager,
    AsyncTaskManager,
    InMemoryTaskStore,
    CompositeTaskListener,
)
from .scheduler import (
    TaskScheduler,
    SchedulingLoop,
    ResourcePool,
    SchedulingStrategy,
)
from .tracker import (
    TaskTracker,
    ProgressSnapshot,
    Milestone,
    TimeEstimate,
    SLAInfo,
    SLAStatus,
    ProgressReport,
)
from .dependency import (
    DependencyResolver,
    GraphNode,
    CycleDetectedError,
)
from .queue import (
    TaskQueue,
    RedisTaskQueue,
    QueueOrdering,
    QueueMetrics,
)
from .history import (
    TaskHistory,
    AuditEntry,
    ReplayRecord,
    RetentionPolicy,
    HistoryExportFormat,
)

__all__ = [
    # base
    "Task", "TaskStatus", "TaskPriority", "TaskResult",
    "TaskEvent", "TaskEventType", "TaskBatch", "TaskSummary",
    "TaskValidationError", "GraphSnapshot", "PriorityDeque",
    "create_task", "clone_task", "validate_task", "validate_transition",
    # manager
    "TaskManager", "AsyncTaskManager", "InMemoryTaskStore", "CompositeTaskListener",
    # scheduler
    "TaskScheduler", "SchedulingLoop", "ResourcePool", "SchedulingStrategy",
    # tracker
    "TaskTracker", "ProgressSnapshot", "Milestone", "TimeEstimate",
    "SLAInfo", "SLAStatus", "ProgressReport",
    # dependency
    "DependencyResolver", "GraphNode", "CycleDetectedError",
    # queue
    "TaskQueue", "RedisTaskQueue", "QueueOrdering", "QueueMetrics",
    # history
    "TaskHistory", "AuditEntry", "ReplayRecord",
    "RetentionPolicy", "HistoryExportFormat",
]
