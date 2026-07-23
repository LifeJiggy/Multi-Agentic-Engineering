# Scheduling Guide

## Overview

The scheduling subsystem decides which tasks execute when. It combines dependency-aware topological ordering, configurable priority policies, resource constraint checking, and concurrency limiting to produce a safe, efficient execution plan.

## Scheduling Decision Flow

```mermaid
flowchart TD
    START[Dequeue Called] --> CAP{Has Capacity?<br/>running < max_concurrent}
    CAP -->|No| WAIT[Return None —<br/>wait for slot]
    CAP -->|Yes| READY[Get Ready Tasks<br/>dependencies satisfied]
    READY --> EMPTY{Any Ready?}
    EMPTY -->|No| BLOCKED[Return None —<br/>all blocked]
    EMPTY -->|Yes| ORDER[Apply Policy<br/>sort by strategy]
    ORDER --> TOP[Select Top Task]
    TOP --> DEPS{All Dependencies<br/>Completed?}
    DEPS -->|No| MOVE[Move to Blocked Queue]
    DEPS -->|Yes| RES{Has Resource Needs?}
    RES -->|No| DEQUEUE[Dequeue Task<br/>Start Execution]
    RES -->|Yes| CAN{Resources<br/>Available?}
    CAN -->|No| RESWAIT[Return None —<br/>wait for resources]
    CAN -->|Yes| ALLOC[Allocate Resources]
    ALLOC --> DEQUEUE
```

## Scheduling Strategies

```mermaid
graph TB
    subgraph "Strategy Selection"
        SS[TaskScheduler.__init__]
        SS --> FIFO[FIFO Policy]
        SS --> PRI[Priority Policy]
        SS --> DL[Deadline Policy]
        SS --> RR[Round Robin Policy]
        SS --> SF[Shortest First Policy]
        SS --> DA[Dependency Aware Policy]
    end

    subgraph "FIFO"
        FIFO --> F1[Sort by created_at]
    end

    subgraph "Priority"
        PRI --> P1[Sort by priority.value<br/>then created_at]
    end

    subgraph "Deadline"
        DL --> D1[Sort by sla_deadline<br/>No deadline = last]
    end

    subgraph "Round Robin"
        RR --> R1[Group by assigned_to]
        R1 --> R2[Interleave agents]
    end

    subgraph "Shortest First"
        SF --> S1[Sort by timeout_seconds<br/>then priority]
    end

    subgraph "Dependency Aware"
        DA --> DA1[Ready tasks first<br/>sorted by priority]
        DA1 --> DA2[Blocked tasks last]
    end
```

### Policy Comparison

```mermaid
graph LR
    subgraph "FIFO"
        A1[Task 1: created 10:00]
        A2[Task 2: created 10:01]
        A3[Task 3: created 10:02]
        A1 --> A2 --> A3
    end

    subgraph "Priority"
        B1[Task C: CRITICAL]
        B2[Task H: HIGH]
        B3[Task N: NORMAL]
        B1 --> B2 --> B3
    end

    subgraph "Deadline"
        C1[Task A: deadline 11:00]
        C2[Task B: deadline 12:00]
        C3[Task C: no deadline]
        C1 --> C2 --> C3
    end
```

## Priority Queue Implementation

```mermaid
classDiagram
    direction TB

    class PriorityDeque {
        -List~_PriorityEntry~ _heap
        -Dict~str,_PriorityEntry~ _index
        +push(task) void
        +pop() Task
        +peek() Task
        +remove(task_id) Task
        +contains(task_id) bool
        +size() int
        +clear() void
    }

    class _PriorityEntry {
        +int priority
        +datetime created_at
        +Task task
        +__lt__(other) bool
        +__eq__(other) bool
    }

    PriorityDeque --> _PriorityEntry
```

### Ordering Logic

```mermaid
flowchart TD
    A[Compare Two Tasks] --> B{Different priority?}
    B -->|Yes| C[Lower numeric value wins<br/>CRITICAL=0 > HIGH=1 > NORMAL=2]
    B -->|No| D{Different creation time?}
    D -->|Yes| E[Older task wins<br/>FIFO tiebreaker]
    D -->|No| F[Equal — maintain insertion order]
```

## Resource Allocation

```mermaid
sequenceDiagram
    participant Task
    participant Scheduler
    participant Pool as ResourcePool

    Task->>Scheduler: dequeue()
    Scheduler->>Pool: can_allocate(task.resources)
    
    alt Resources Available
        Pool-->>Scheduler: True
        Scheduler->>Pool: allocate(task.resources)
        Pool-->>Scheduler: True
        Scheduler-->>Task: Dequeued & Running
    else Resources Exhausted
        Pool-->>Scheduler: False
        Scheduler-->>Task: Return None (wait)
    end

    Note over Task,Pool: ... execution ...

    Task->>Scheduler: mark_completed()
    Scheduler->>Pool: release(task.resources)
    Pool-->>Scheduler: Released
    Scheduler->>Scheduler: Unblock dependents
```

### Resource Pool State

```mermaid
graph TB
    subgraph "Resource Pool Snapshot"
        CAP[Capacities<br/>gpu: 4<br/>cpu: 16<br/>memory: 64GB]
        ALLOC[Allocated<br/>gpu: 2<br/>cpu: 10<br/>memory: 40GB]
        AVAIL[Available<br/>gpu: 2<br/>cpu: 6<br/>memory: 24GB]
    end

    CAP --> ALLOC
    ALLOC --> AVAIL

    subgraph "Task Request"
        TR[Task needs<br/>gpu: 1, cpu: 4]
    end

    TR --> CHECK{can_allocate?}
    CHECK -->|gpu: 2>=1, cpu: 6>=4| YES[Allocate]
    CHECK -->|insufficient| NO[Wait]
```

## Dependency-Aware Scheduling

```mermaid
graph TB
    subgraph "Dependency Graph"
        A[Task A]
        B[Task B]
        C[Task C<br/>depends on A]
        D[Task D<br/>depends on A, B]
        E[Task E<br/>depends on C, D]
    end

    A --> C
    A --> D
    B --> D
    C --> E
    D --> E

    subgraph "Scheduling State"
        S1[Pending: A, B]
        S2[Running: —]
        S3[Blocked: C, D, E]
    end

    subgraph "After A completes"
        S4[Pending: B]
        S5[Running: —]
        S6[Blocked: D, E]
        S7[Ready: C]
    end

    subgraph "After B and C complete"
        S8[Pending: —]
        S9[Running: —]
        S10[Blocked: —]
        S11[Ready: D]
        S12[After D: Ready: E]
    end
```

## Concurrency Control

```mermaid
flowchart LR
    subgraph "Max Concurrent = 3"
        R1[Running Slot 1]
        R2[Running Slot 2]
        R3[Running Slot 3]
    end

    subgraph "Queue"
        W1[Waiting Task 1]
        W2[Waiting Task 2]
        W3[Waiting Task 3]
    end

    R1 -->|completes| FREE[Slot Freed]
    FREE --> PICK[Dequeue Next Ready]
    PICK --> W1
    W1 --> R1
```

## Deadline Management

```mermaid
flowchart TD
    subgraph "SLA Deadline Tracking"
        CT[Current Time]
        DL[SLA Deadline]
        REM[Remaining = DL - CT]

        REM -->|> 80% time left| OT[ON_TRACK]
        REM -->|20-80% time left| OT2[ON_TRACK]
        REM -->|< 20% time left| AR[AT_RISK]
        REM -->|<= 0| BR[BREACHED]
    end

    AR --> WA[on_sla_warning]
    BR --> BA[on_sla_breach]

    subgraph "Priority Boost"
        AR --> BOOST[Boost priority to CRITICAL]
        BR --> URGENT[Move to front of queue]
    end
```

## Scheduling Loop

```mermaid
sequenceDiagram
    participant Loop as SchedulingLoop
    participant Scheduler
    participant Callback

    Loop->>Loop: start()
    loop Every interval_seconds
        Loop->>Scheduler: dequeue()
        alt Task Ready
            Scheduler-->>Loop: Task
            Loop->>Callback: callback(task)
            alt Callback Succeeds
                Callback-->>Loop: result
            else Callback Fails
                Callback-->>Loop: Exception
                Loop->>Scheduler: mark_failed(task_id, error)
            end
        else No Task Ready
            Scheduler-->>Loop: None
        end
        Loop->>Loop: wait(interval_seconds)
    end
```

## Dead Letter Queue

```mermaid
flowchart TD
    T[Task Execution] --> F{Failed?}
    F -->|Yes| R{Retries Remaining?}
    R -->|Yes| RETRY[Increment retry_count<br/>Re-enter Pending]
    R -->|No| DLQ[Move to Dead Letter Queue]
    DLQ --> MAN[Manual Inspection Required]
    MAN --> DECIDE{Action?}
    DECIDE -->|Requeue| RE[retry_dead_letter]
    DECIDE -->|Discard| DISCARD[Remove permanently]

    style DLQ fill:#f44336,color:#fff
    style RETRY fill:#ff9800,color:#fff
```

## Visualization

The scheduler provides an ASCII visualization for debugging:

```
Scheduler [PRIORITY]
------------------------------------
  Pending:     5
  Running:     2 / 8
  Blocked:     3
  Done:        12
------------------------------------
  RUNNING:
    Build authentication       [HIGH]
    Run integration tests      [NORMAL]
  BLOCKED:
    Deploy to staging          waiting_on=build-auth,run-tests
    E2E smoke tests            waiting_on=run-tests
    Performance benchmarks     waiting_on=build-auth
  PENDING:
    Update documentation       [NORMAL]
    Code review                [LOW]
------------------------------------
```

## Configuration Examples

### High-Throughput Pipeline

```python
scheduler = TaskScheduler(
    strategy=SchedulingStrategy.SHORTEST_FIRST,
    max_concurrent=16,
)
```

### SLA-Critical Pipeline

```python
pool = ResourcePool(capacities={"gpu": 8, "cpu": 32})
scheduler = TaskScheduler(
    strategy=SchedulingStrategy.DEADLINE,
    resource_pool=pool,
    max_concurrent=4,
)
```

### Fair Multi-Agent Distribution

```python
scheduler = TaskScheduler(
    strategy=SchedulingStrategy.ROUND_ROBIN,
    max_concurrent=8,
)
```

### DAG-Heavy Workload

```python
scheduler = TaskScheduler(
    strategy=SchedulingStrategy.DEPENDENCY_AWARE,
    max_concurrent=16,
)
```
