# Tasks API Reference

## Class Hierarchy

```mermaid
classDiagram
    direction TB

    class Task {
        +str task_id
        +str name
        +str description
        +TaskStatus status
        +TaskPriority priority
        +Set~str~ dependencies
        +Optional~str~ assigned_to
        +datetime created_at
        +datetime updated_at
        +Optional~datetime~ started_at
        +Optional~datetime~ completed_at
        +Optional~TaskResult~ result
        +Optional~str~ error
        +int retry_count
        +int max_retries
        +float timeout_seconds
        +Set~str~ tags
        +Dict~str,Any~ metadata
        +Optional~str~ group_id
        +Optional~str~ parent_task_id
        +Optional~datetime~ sla_deadline
        +to_dict() dict
        +from_dict(data) Task
        +fingerprint() str
        +is_terminal() bool
        +can_transition_to(target) bool
        +elapsed_seconds() Optional~float~
    }

    class TaskResult {
        +bool success
        +Dict~str,Any~ data
        +Optional~str~ error
        +Dict~str,float~ metrics
        +List~str~ artifacts
        +float duration_seconds
        +Dict~str,int~ token_usage
        +to_dict() dict
        +from_dict(data) TaskResult
    }

    class TaskEvent {
        +str event_id
        +str task_id
        +TaskEventType event_type
        +datetime timestamp
        +Optional~str~ old_value
        +Optional~str~ new_value
        +Optional~str~ actor
        +Dict~str,Any~ metadata
        +to_dict() dict
        +from_dict(data) TaskEvent
    }

    class TaskSummary {
        +str task_id
        +str name
        +TaskStatus status
        +TaskPriority priority
        +Optional~str~ assigned_to
        +float progress_pct
        +Optional~float~ elapsed_seconds
        +Optional~float~ sla_remaining_seconds
        +int retry_count
        +to_dict() dict
        +from_task(task, progress) TaskSummary
    }

    class GraphSnapshot {
        +Dict~str,TaskStatus~ nodes
        +List~DependencyEdge~ edges
        +ExecutionOrder topological_order
        +ParallelGroup parallel_groups
        +CriticalPath critical_path
        +bool has_cycle
        +Set~str~ cycle_nodes
        +to_dict() dict
    }

    Task --> TaskResult : has optional
    Task --> TaskEvent : emits
    Task --> TaskSummary : summarized as
    Task --> GraphSnapshot : part of
```

## Enums

### TaskStatus

| Value | Terminal | Description |
|-------|----------|-------------|
| `PENDING` | No | Created but not yet queued |
| `QUEUED` | No | Enqueued, awaiting execution slot |
| `RUNNING` | No | Currently being executed |
| `PAUSED` | No | Temporarily suspended |
| `BLOCKED` | No | Waiting on unmet dependencies |
| `COMPLETED` | Yes | Finished successfully |
| `FAILED` | Yes | Exhausted all retries |
| `CANCELLED` | Yes | Manually cancelled |

### TaskPriority

| Value | Numeric | Description |
|-------|---------|-------------|
| `CRITICAL` | 0 | Highest priority — execute first |
| `HIGH` | 1 | Urgent tasks |
| `NORMAL` | 2 | Default priority |
| `LOW` | 3 | Non-urgent tasks |
| `BACKGROUND` | 4 | Lowest priority |

### TaskEventType

| Value | Description |
|-------|-------------|
| `CREATED` | Task was created |
| `QUEUED` | Task entered the queue |
| `STARTED` | Task began execution |
| `PAUSED` | Task was paused |
| `RESUMED` | Task resumed from pause |
| `COMPLETED` | Task finished successfully |
| `FAILED` | Task failed |
| `CANCELLED` | Task was cancelled |
| `RETRYING` | Task is retrying after failure |
| `ASSIGNED` | Task was assigned to an agent |
| `UNASSIGNED` | Task assignment was removed |
| `DEPENDENCY_ADDED` | A dependency was added |
| `DEPENDENCY_REMOVED` | A dependency was removed |
| `PRIORITY_CHANGED` | Priority was updated |
| `PROGRESS_UPDATED` | Progress percentage changed |
| `SLA_WARNING` | SLA approaching deadline |
| `SLA_BREACHED` | SLA deadline exceeded |

---

## TaskManager API

```mermaid
classDiagram
    direction LR

    class TaskManager {
        +create_task(name, **kwargs) Task
        +create_tasks_bulk(specs) List~Task~
        +get_task(task_id) Task
        +get_tasks(task_ids) List~Task~
        +task_exists(task_id) bool
        +list_tasks() List~Task~
        +list_by_status(*statuses) List~Task~
        +list_by_assignee(assignee) List~Task~
        +list_by_priority(priority) List~Task~
        +list_by_group(group_id) List~Task~
        +list_by_tag(tag) List~Task~
        +list_pending() List~Task~
        +list_running() List~Task~
        +list_completed() List~Task~
        +list_failed() List~Task~
        +list_cancelled() List~Task~
        +search(**filters) List~Task~
        +summaries(task_ids) List~TaskSummary~
        +count_by_status() dict
        +stats() dict
        +start_task(task_id) Task
        +pause_task(task_id) Task
        +resume_task(task_id) Task
        +complete_task(task_id, result) Task
        +fail_task(task_id, error) Task
        +cancel_task(task_id) Task
        +cancel_tasks(task_ids) List~Task~
        +cancel_all() int
        +assign_task(task_id, agent_id) Task
        +unassign_task(task_id) Task
        +add_dependency(task_id, dep_id) Task
        +remove_dependency(task_id, dep_id) Task
        +add_tag(task_id, tag) Task
        +remove_tag(task_id, tag) Task
        +set_priority(task_id, priority) Task
        +set_metadata(task_id, key, value) Task
        +delete_task(task_id) bool
        +purge() int
        +snapshot() dict
    }
```

### Creation

```python
manager = TaskManager()

# Basic creation
task = manager.create_task("Build login page")

# Full creation with all options
task = manager.create_task(
    "Deploy to staging",
    description="Deploy the latest build to staging environment",
    priority=TaskPriority.HIGH,
    dependencies={"task-id-1", "task-id-2"},
    assigned_to="agent-1",
    timeout_seconds=600.0,
    max_retries=5,
    tags={"deploy", "staging"},
    metadata={"environment": "staging", "region": "us-east-1"},
    group_id="deploy-group-1",
    parent_task_id=None,
    sla_deadline=datetime(2026, 7, 22, tzinfo=timezone.utc),
)

# Bulk creation
tasks = manager.create_tasks_bulk([
    {"name": "Task 1", "priority": TaskPriority.HIGH},
    {"name": "Task 2", "priority": TaskPriority.LOW},
    {"name": "Task 3", "dependencies": {"task-1-id"}},
])
```

### Queries

```python
# Single task
task = manager.get_task("abc123")

# Multi-criteria search
results = manager.search(
    name_contains="deploy",
    statuses=[TaskStatus.PENDING, TaskStatus.QUEUED],
    priorities=[TaskPriority.HIGH, TaskPriority.CRITICAL],
    assignees=["agent-1", "agent-2"],
    tags=["deploy", "production"],
    group_id="deploy-group-1",
    created_after=datetime(2026, 7, 1, tzinfo=timezone.utc),
    created_before=datetime(2026, 7, 31, tzinfo=timezone.utc),
)

# Dashboard summaries
summaries = manager.summaries()
```

### State Transitions

```python
# Start a task
task = manager.start_task("abc123")

# Pause and resume
manager.pause_task("abc123")
manager.resume_task("abc123")

# Complete with result
result = TaskResult(success=True, data={"url": "/login"})
manager.complete_task("abc123", result)

# Fail (auto-retries if retries remain)
manager.fail_task("abc123", "Connection timeout")

# Cancel
manager.cancel_task("abc123")
```

---

## Scheduling API

```mermaid
classDiagram
    direction LR

    class TaskScheduler {
        +SchedulingStrategy strategy
        +int max_concurrent
        +enqueue(task) void
        +enqueue_many(tasks) int
        +dequeue() Task
        +peek() Task
        +mark_completed(task_id) void
        +mark_failed(task_id, error) void
        +remove(task_id) bool
        +size() int
        +running_count() int
        +is_empty() bool
        +has_capacity() bool
        +pending_tasks() List~Task~
        +running_tasks() List~Task~
        +blocked_tasks() List~Task~
        +graph_snapshot() GraphSnapshot
        +resource_snapshot() dict
        +snapshot() dict
        +visualize() str
    }

    class SchedulingLoop {
        +start() void
        +stop(timeout) void
    }

    class ResourcePool {
        +Dict capacities
        +available(resource) int
        +can_allocate(needs) bool
        +allocate(needs) bool
        +release(needs) void
        +snapshot() dict
    }

    TaskScheduler --> ResourcePool
    SchedulingLoop --> TaskScheduler
```

### Scheduler Usage

```python
from src.tasks.scheduler import (
    TaskScheduler, SchedulingStrategy, ResourcePool, SchedulingLoop
)

# Create with priority strategy
scheduler = TaskScheduler(
    strategy=SchedulingStrategy.PRIORITY,
    max_concurrent=8,
)

# Configure resource constraints
pool = ResourcePool(capacities={"gpu": 4, "cpu": 16})
scheduler = TaskScheduler(
    strategy=SchedulingStrategy.DEADLINE,
    resource_pool=pool,
    max_concurrent=4,
)

# Enqueue tasks
scheduler.enqueue(task)

# Dequeue next ready task
next_task = scheduler.dequeue()

# Mark completion
scheduler.mark_completed(next_task.task_id)

# Background scheduling loop
loop = SchedulingLoop(
    scheduler=scheduler,
    callback=execute_task,
    interval_seconds=0.5,
    auto_start=True,
)
```

---

## Dependency API

```mermaid
classDiagram
    direction LR

    class DependencyResolver {
        +add_node(task_id, name, weight) GraphNode
        +add_nodes_from_tasks(tasks) void
        +remove_node(task_id) bool
        +add_edge(task_id, dep_id) void
        +remove_edge(task_id, dep_id) void
        +detect_cycle() List~str~
        +has_cycle() bool
        +topological_sort() ExecutionOrder
        +parallel_groups() ParallelGroup
        +max_parallelism() int
        +critical_path() CriticalPath
        +critical_path_duration() float
        +ready_tasks(completed_ids) List~str~
        +blocked_tasks(completed_ids) List~str~
        +downstream_tasks(task_id) Set~str~
        +upstream_tasks(task_id) Set~str~
        +validate_depth() List~str~
        +snapshot() GraphSnapshot
        +export_edges() List~Edge~
    }

    class GraphNode {
        +str task_id
        +str name
        +Set~str~ dependencies
        +Set~str~ dependents
        +float weight
        +TaskStatus status
    }

    DependencyResolver --> GraphNode
```

### Dependency Usage

```python
from src.tasks.dependency import DependencyResolver

resolver = DependencyResolver()

# Build graph
resolver.add_node("A", name="Setup", weight=10)
resolver.add_node("B", name="Build", weight=20, dependencies={"A"})
resolver.add_node("C", name="Test", weight=15, dependencies={"B"})
resolver.add_node("D", name="Deploy", weight=5, dependencies={"C"})

# Check for cycles
if resolver.has_cycle():
    cycle = resolver.detect_cycle()
    print(f"Cycle: {' -> '.join(cycle)}")

# Get execution order
order = resolver.topological_sort()

# Get parallel groups
groups = resolver.parallel_groups()
# Layer 0: {"A"}
# Layer 1: {"B"}
# Layer 2: {"C"}
# Layer 3: {"D"}

# Critical path
cp = resolver.critical_path()
duration = resolver.critical_path_duration()
```

---

## Queue API

```mermaid
classDiagram
    direction LR

    class TaskQueue {
        +QueueOrdering ordering
        +enqueue(task) bool
        +enqueue_many(tasks) int
        +dequeue() Task
        +peek() Task
        +complete(task_id) bool
        +requeue(task_id) bool
        +dead_letter(task_id, reason) bool
        +retry_dead_letter(task_id) Task
        +enqueue_delayed(task, delay_seconds) void
        +process_delayed() List~Task~
        +size() int
        +is_empty() bool
        +contains(task_id) bool
        +pending_task_ids() List~str~
        +dead_letter_size() int
        +dead_letter_tasks() List~Tuple~
        +metrics() QueueMetrics
        +purge() int
        +purge_delayed() int
        +clear_dead_letter() int
        +visualize() str
    }

    class RedisTaskQueue {
        +bool is_distributed
        +enqueue(task) bool
        +dequeue() Task
        +size() int
        +metrics() QueueMetrics
        +purge() int
        +close() void
    }
```

### Queue Usage

```python
from src.tasks.queue import TaskQueue, QueueOrdering, create_task_queue

# In-memory queue with priority ordering
queue = TaskQueue(
    ordering=QueueOrdering.PRIORITY,
    max_retries=3,
    max_size=10000,
)

queue.enqueue(task)
ready_task = queue.dequeue()

# Delayed execution
queue.enqueue_delayed(task, delay_seconds=30.0)
queue.process_delayed()  # moves due tasks to main queue

# Dead letter
queue.dead_letter(task.task_id, reason="timeout after 3 retries")

# Factory pattern
queue = create_task_queue(backend="memory", ordering=QueueOrdering.DEADLINE)
```

---

## Tracker API

```mermaid
classDiagram
    direction LR

    class TaskTracker {
        +update_progress(task_id, pct, msg) ProgressSnapshot
        +get_progress(task_id) ProgressSnapshot
        +get_progress_history(task_id) List~ProgressSnapshot~
        +get_latest_percentage(task_id) float
        +set_estimate(task_id, seconds) TimeEstimate
        +record_actual_time(task_id, seconds) TimeEstimate
        +get_estimate(task_id) TimeEstimate
        +average_variance_pct() float
        +add_milestone(task_id, name, pct) Milestone
        +get_milestones(task_id) List~Milestone~
        +check_sla(task_id, task) SLAInfo
        +check_sla_batch(tasks) List~SLAInfo~
        +estimate_completion_time(task_id) datetime
        +progress_report(tasks) ProgressReport
    }
```

### Tracker Usage

```python
from src.tasks.tracker import TaskTracker

tracker = TaskTracker()

# Set time estimate
tracker.set_estimate("task-1", 120.0)

# Update progress
tracker.update_progress("task-1", 0.3, "Phase 1 complete")
tracker.update_progress("task-1", 0.7, "Phase 2 complete")

# Add milestones
tracker.add_milestone("task-1", "phase-1", 0.3)
tracker.add_milestone("task-1", "phase-2", 0.7)

# Check SLA
sla_info = tracker.check_sla("task-1", task)

# Generate report
report = tracker.progress_report(tasks=[task1, task2, task3])
```

---

## History API

```mermaid
classDiagram
    direction LR

    class TaskHistory {
        +record_event(event) void
        +record_audit(task_id, type, desc) AuditEntry
        +record_task_state_change(task, old, new) void
        +record_task_completed(task, result) void
        +record_task_failed(task, error) void
        +get_events(**filters) List~TaskEvent~
        +get_audits(**filters) List~AuditEntry~
        +get_task_timeline(task_id) List~dict~
        +event_count(task_id) int
        +audit_count(task_id) int
        +task_ids() FrozenSet~str~
        +actor_summary() dict
        +build_replay(task_id) List~ReplayRecord~
        +replay(task_id, callback) int
        +export(format) str
        +export_audits(format) str
        +export_full(format) str
        +import_events(data, format) int
        +apply_retention() int
        +snapshot() dict
        +clear() Tuple~int,int~
    }
```

### History Usage

```python
from src.tasks.history import TaskHistory, RetentionPolicy, HistoryExportFormat

history = TaskHistory(
    retention=RetentionPolicy(max_age_days=90),
)

# Record events
history.record_event(event)
history.record_audit("task-1", "created", "Task created for login page")

# Query
events = history.get_events(task_id="task-1", limit=50)
audits = history.get_audits(actor="user-1")

# Timeline
timeline = history.get_task_timeline("task-1")

# Export
json_export = history.export(format=HistoryExportFormat.JSON)
csv_export = history.export_audits(format=HistoryExportFormat.CSV)
```
