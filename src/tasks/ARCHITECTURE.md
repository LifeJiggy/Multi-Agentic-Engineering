# Tasks Module — Architecture

## Overview

The tasks module is the backbone of the Multi-Agent Engineering System. It manages the full lifecycle of discrete work units — from creation through scheduling, execution, tracking, and archival — across one or more concurrent agents.

## Component Architecture

```mermaid
classDiagram
    direction TB

    class TaskManager {
        +InMemoryTaskStore _store
        +CompositeTaskListener _listener
        +List~TaskEvent~ _event_log
        +create_task(name, **kwargs) Task
        +get_task(task_id) Task
        +start_task(task_id) Task
        +complete_task(task_id, result) Task
        +fail_task(task_id, error) Task
        +cancel_task(task_id) Task
        +search(**filters) List~Task~
        +snapshot() dict
    }

    class AsyncTaskManager {
        +TaskManager _manager
        +ThreadPoolExecutor _pool
        +create_task(name, **kwargs) Task
        +get_task(task_id) Task
        +start_task(task_id) Task
        +complete_task(task_id, result) Task
        +fail_task(task_id, error) Task
        +cancel_task(task_id) Task
    }

    class TaskScheduler {
        +SchedulingStrategy _strategy
        +SchedulePolicy _policy
        +ResourcePool _resource_pool
        +Dict pending
        +Dict running
        +Set completed_ids
        +enqueue(task) void
        +dequeue() Task
        +mark_completed(task_id) void
        +mark_failed(task_id, error) void
        +graph_snapshot() GraphSnapshot
    }

    class TaskTracker {
        +Dict _progress
        +Dict _milestones
        +Dict _estimates
        +update_progress(task_id, pct, msg) ProgressSnapshot
        +set_estimate(task_id, seconds) TimeEstimate
        +add_milestone(task_id, name, pct) Milestone
        +check_sla(task_id, task) SLAInfo
        +progress_report(tasks) ProgressReport
    }

    class DependencyResolver {
        +Dict~GraphNode~ _nodes
        +add_node(task_id, name, weight) GraphNode
        +add_edge(task_id, dep_id) void
        +detect_cycle() List
        +topological_sort() ExecutionOrder
        +parallel_groups() ParallelGroup
        +critical_path() CriticalPath
        +ready_tasks(completed) List~str~
    }

    class TaskQueue {
        +QueueOrdering _ordering
        +Deque _queue
        +Dict _index
        +enqueue(task) bool
        +dequeue() Task
        +dead_letter(task_id, reason) bool
        +enqueue_delayed(task, delay) void
        +metrics() QueueMetrics
    }

    class TaskHistory {
        +List~TaskEvent~ _events
        +List~AuditEntry~ _audits
        +record_event(event) void
        +record_audit(task_id, type, desc) AuditEntry
        +get_events(**filters) List~TaskEvent~
        +build_replay(task_id) List~ReplayRecord~
        +export(format) str
        +apply_retention() int
    }

    class WorkflowEngine {
        +TaskManager _manager
        +DependencyResolver _resolver
        +TaskScheduler _scheduler
        +execute_workflow(workflow) WorkflowResult
        +create_workflow_from_template(template) Workflow
    }

    class TaskAnalytics {
        +TaskHistory _history
        +TaskTracker _tracker
        +completion_rate(filters) float
        +avg_duration(status) float
        +bottleneck_analysis() List~Bottleneck~
        +performance_report() PerformanceReport
    }

    class ResourceManager {
        +Dict~ResourcePool~ _pools
        +acquire(task_id, needs) bool
        +release(task_id) void
        +utilization() Dict~str, float~
        +wait_queue() List~str~
    }

    class TaskTemplate {
        +str name
        +str description
        +List~TaskSpec~ task_specs
        +List~DependencySpec~ dependency_specs
        +instantiate(**params) List~Task~
    }

    TaskManager --> InMemoryTaskStore : owns
    TaskManager --> CompositeTaskListener : notifies
    AsyncTaskManager --> TaskManager : wraps sync
    TaskScheduler --> ResourcePool : checks availability
    TaskScheduler --> SchedulePolicy : orders tasks
    TaskTracker --> TaskManager : observes
    TaskQueue --> TaskHistory : records events
    WorkflowEngine --> TaskManager : creates tasks
    WorkflowEngine --> DependencyResolver : resolves DAG
    WorkflowEngine --> TaskScheduler : dispatches work
    TaskAnalytics --> TaskHistory : queries events
    TaskAnalytics --> TaskTracker : reads progress
    ResourceManager --> ResourcePool : manages pools
    TaskTemplate --> TaskManager : instantiates via
```

## State Machine — Task Lifecycle

```mermaid
stateDiagram-v2
    [*] --> PENDING

    PENDING --> QUEUED : enqueue
    PENDING --> CANCELLED : cancel
    PENDING --> BLOCKED : block

    QUEUED --> RUNNING : start
    QUEUED --> CANCELLED : cancel
    QUEUED --> BLOCKED : block

    RUNNING --> PAUSED : pause
    RUNNING --> COMPLETED : complete
    RUNNING --> FAILED : fail
    RUNNING --> CANCELLED : cancel

    PAUSED --> RUNNING : resume
    PAUSED --> CANCELLED : cancel
    PAUSED --> BLOCKED : block

    BLOCKED --> QUEUED : unblock
    BLOCKED --> CANCELLED : cancel

    FAILED --> PENDING : retry (retries remain)

    COMPLETED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

## Dependency Graph — Execution Flow

```mermaid
graph LR
    subgraph "Layer 0 (Ready)"
        A[Task A]
        B[Task B]
    end

    subgraph "Layer 1"
        C[Task C] --> A
        C --> B
        D[Task D] --> A
    end

    subgraph "Layer 2"
        E[Task E] --> C
        E --> D
        F[Task F] --> C
    end

    subgraph "Layer 3"
        G[Task G] --> E
        G --> F
    end

    style A fill:#4caf50,color:#fff
    style B fill:#4caf50,color:#fff
    style C fill:#ff9800,color:#fff
    style D fill:#ff9800,color:#fff
    style E fill:#f44336,color:#fff
    style F fill:#f44336,color:#fff
    style G fill:#9c27b0,color:#fff
```

## Module Dependency Graph

```mermaid
graph TD
    base[base.py<br/>Task, TaskStatus, TaskPriority, TaskResult, TaskEvent]
    manager[manager.py<br/>TaskManager, AsyncTaskManager]
    scheduler[scheduler.py<br/>TaskScheduler, SchedulingLoop, ResourcePool]
    tracker[tracker.py<br/>TaskTracker, ProgressSnapshot, SLAInfo]
    queue[queue.py<br/>TaskQueue, RedisTaskQueue]
    dependency[dependency.py<br/>DependencyResolver, GraphNode]
    history[history.py<br/>TaskHistory, AuditEntry, ReplayRecord]
    init[__init__.py<br/>Public API]

    base --> manager
    base --> scheduler
    base --> tracker
    base --> queue
    base --> dependency
    base --> history
    manager --> init
    scheduler --> init
    tracker --> init
    queue --> init
    dependency --> init
    history --> init

    style base fill:#1976d2,color:#fff
    style init fill:#388e3c,color:#fff
```

## Scheduling Strategy Comparison

| Strategy | Use Case | Ordering | Fairness |
|---|---|---|---|
| **FIFO** | Simple workloads | Creation time | High |
| **PRIORITY** | Critical-path optimization | Priority level, then creation time | Medium |
| **DEADLINE** | SLA-sensitive pipelines | Earliest deadline first | Low |
| **ROUND_ROBIN** | Multi-agent fair share | Agent rotation | High |
| **SHORTEST_FIRST** | Throughput optimization | Estimated duration | Low |
| **DEPENDENCY_AWARE** | DAG workloads | Ready-first, then priority | High |

## Resource Allocation Model

```mermaid
graph LR
    subgraph "Task Request"
        T[Task<br/>metadata.resources]
    end

    subgraph "Resource Pool"
        RP[ResourcePool<br/>capacities]
        AL[Allocated<br/>per-resource]
        AV[Available<br/>= capacity - allocated]
    end

    subgraph "Scheduling Decision"
        SD{can_allocate?}
        DEQ[Dequeue &<br/>Allocate]
        WAIT[Wait in<br/>Pending Queue]
    end

    T --> SD
    SD -->|Yes| DEQ
    SD -->|No| WAIT
    DEQ --> AL
    AL --> AV
```

## Thread Safety Model

All mutable state in the tasks module is protected by `threading.RLock` or `threading.Lock`:

- **TaskManager** — `RLock` guards the store and event log
- **TaskScheduler** — `Lock` guards pending/running/blocked queues
- **TaskTracker** — `Lock` guards progress history and milestones
- **TaskQueue** — `RLock` guards the queue and index
- **DependencyResolver** — `RLock` guards the node map and topo cache
- **TaskHistory** — `RLock` guards events and audits

The `AsyncTaskManager` wraps the synchronous `TaskManager` in a `ThreadPoolExecutor`, providing async entry points without duplicating synchronization logic.

## Key Design Decisions

1. **Separation of concerns** — Manager owns lifecycle, Scheduler owns execution order, Tracker owns progress/SLA, Queue owns buffering.
2. **Protocol-based interfaces** — `TaskStore`, `TaskListener`, `TaskScheduler`, `TaskExecutor` are runtime-checkable protocols for swappable backends.
3. **Event-driven observation** — Listeners receive notifications on lifecycle events without coupling subsystems.
4. **DAG-first scheduling** — `DependencyResolver` computes topological order and parallel groups; the scheduler respects them.
5. **Dead-letter resilience** — Failed tasks go through retry → dead-letter → manual inspection.
