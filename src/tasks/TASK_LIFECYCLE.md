# Task Lifecycle

## Overview

A task progresses through a deterministic state machine from creation to a terminal state. This document describes the full lifecycle, state transitions, parallel execution, error handling, and retry logic.

## Lifecycle Sequence Diagram

```mermaid
sequenceDiagram
    participant Client
    participant Manager as TaskManager
    participant Store as InMemoryTaskStore
    participant Scheduler as TaskScheduler
    participant Listener as CompositeTaskListener
    participant Executor as TaskExecutor

    Client->>Manager: create_task("Build login page")
    Manager->>Store: save(task)
    Manager->>Listener: notify_created(task)
    Manager-->>Client: Task(id=abc123, status=PENDING)

    Client->>Manager: start_task(abc123)
    Manager->>Manager: _check_dependencies_met()
    Manager->>Store: save(task QUEUED)
    Manager->>Listener: notify_state_changed(PENDING→QUEUED)
    Manager->>Store: save(task RUNNING)
    Manager->>Listener: notify_state_changed(QUEUED→RUNNING)
    Manager-->>Client: Task(status=RUNNING)

    Executor->>Manager: execute(task)
    Note over Executor: Performing work...

    alt Success Path
        Executor->>Manager: complete_task(abc123, result)
        Manager->>Store: save(task COMPLETED)
        Manager->>Listener: notify_completed(task, result)
        Manager-->>Client: Task(status=COMPLETED)
    else Failure Path
        Executor->>Manager: fail_task(abc123, error)
        alt Retries Remain
            Manager->>Store: save(task PENDING, retry_count++)
            Manager-->>Client: Task(status=PENDING, retry_count=1)
        else No Retries Left
            Manager->>Store: save(task FAILED)
            Manager->>Listener: notify_failed(task, error)
            Manager-->>Client: Task(status=FAILED)
        end
    end
```

## State Transitions

```mermaid
stateDiagram-v2
    direction LR

    [*] --> PENDING

    PENDING --> QUEUED : enqueue
    QUEUED --> RUNNING : start

    RUNNING --> PAUSED : pause
    PAUSED --> RUNNING : resume

    RUNNING --> COMPLETED : complete_task
    RUNNING --> FAILED : fail_task
    RUNNING --> CANCELLED : cancel_task

    FAILED --> PENDING : retry (retry_count < max_retries)
    FAILED --> [*] : retries exhausted

    COMPLETED --> [*]
    CANCELLED --> [*]
```

### Transition Rules

| From | To | Trigger | Precondition |
|------|-----|---------|--------------|
| PENDING | QUEUED | `enqueue()` | None |
| PENDING | CANCELLED | `cancel_task()` | None |
| PENDING | BLOCKED | `block_task()` | None |
| QUEUED | RUNNING | `start_task()` | Dependencies met, resources available |
| QUEUED | CANCELLED | `cancel_task()` | None |
| RUNNING | PAUSED | `pause_task()` | None |
| RUNNING | COMPLETED | `complete_task()` | None |
| RUNNING | FAILED | `fail_task()` | None |
| RUNNING | CANCELLED | `cancel_task()` | None |
| PAUSED | RUNNING | `resume_task()` | None |
| BLOCKED | QUEUED | Dependency resolved | Upstream task completed |

## Parallel Execution

```mermaid
graph TB
    subgraph "Execution Waves"
        subgraph "Wave 1 — Independent Tasks"
            T1[Task A]
            T2[Task B]
            T3[Task C]
        end

        subgraph "Wave 2 — Dependent on Wave 1"
            T4[Task D<br/>depends on A, B]
            T5[Task E<br/>depends on B, C]
        end

        subgraph "Wave 3 — Dependent on Wave 2"
            T6[Task F<br/>depends on D, E]
        end
    end

    T1 --> T4
    T2 --> T4
    T2 --> T5
    T3 --> T5
    T4 --> T6
    T5 --> T6

    style T1 fill:#4caf50,color:#fff
    style T2 fill:#4caf50,color:#fff
    style T3 fill:#4caf50,color:#fff
    style T4 fill:#ff9800,color:#fff
    style T5 fill:#ff9800,color:#fff
    style T6 fill:#f44336,color:#fff
```

### Parallelism Rules

1. Tasks within the same wave (no inter-dependencies) execute concurrently.
2. A task cannot start until **all** its dependencies are in the COMPLETED state.
3. `max_concurrent` on the scheduler limits total parallel execution slots.
4. Resource constraints (`metadata.resources`) further gate execution.

## Error Handling Flow

```mermaid
flowchart TD
    A[Task Starts Execution] --> B{Execution Succeeds?}
    B -->|Yes| C[Mark COMPLETED]
    B -->|No| D[Capture Error Message]
    D --> E{retry_count < max_retries?}
    E -->|Yes| F[Increment retry_count]
    F --> G[Transition to PENDING]
    G --> H[Re-enter Scheduler Queue]
    H --> I{Dependencies Still Met?}
    I -->|Yes| J[Schedule for Re-execution]
    I -->|No| K[Wait for Dependencies]
    E -->|No| L{max_retries Exceeded}
    L --> M[Transition to FAILED]
    M --> N[Record completed_at Timestamp]
    N --> O[Notify Listeners: on_task_failed]
    C --> P[Record completed_at Timestamp]
    P --> Q[Notify Listeners: on_task_completed]
    Q --> R[Unblock Dependent Tasks]
```

### Retry Behavior

```mermaid
sequenceDiagram
    participant Client
    participant Manager
    participant Executor

    Client->>Manager: start_task(t1)
    Manager-->>Executor: execute(task)
    Executor->>Manager: fail_task(t1, "timeout")
    Note over Manager: retry_count: 0→1, status: PENDING

    Client->>Manager: start_task(t1)
    Manager-->>Executor: execute(task)
    Executor->>Manager: fail_task(t1, "network error")
    Note over Manager: retry_count: 1→2, status: PENDING

    Client->>Manager: start_task(t1)
    Manager-->>Executor: execute(task)
    Executor->>Manager: fail_task(t1, "decode error")
    Note over Manager: retry_count: 2, max_retries: 2
    Note over Manager: Transition to FAILED (terminal)
```

## Cancellation Flow

```mermaid
sequenceDiagram
    participant Client
    participant Manager
    participant Store
    participant Listener

    Client->>Manager: cancel_task(t1)
    Manager->>Manager: validate_transition(RUNNING→CANCELLED)
    Manager->>Store: save(task CANCELLED, completed_at=now)
    Manager->>Listener: notify_cancelled(task)
    Manager-->>Client: Task(status=CANCELLED)
```

## SLA Monitoring During Lifecycle

```mermaid
graph LR
    subgraph "SLA States"
        OT[ON_TRACK<br/>sufficient time]
        AR[AT_RISK<br/>< 20% time remaining]
        BR[BREACHED<br/>deadline exceeded]
    end

    subgraph "Triggers"
        UP[Progress Update] --> CHECK[check_sla]
        CHECK --> OT
        CHECK --> AR
        CHECK --> BR
    end

    AR --> WARN[on_sla_warning]
    BR --> BREACH[on_sla_breach]

    style OT fill:#4caf50,color:#fff
    style AR fill:#ff9800,color:#fff
    style BR fill:#f44336,color:#fff
```

## Batch Operations

```mermaid
flowchart LR
    subgraph "Bulk Create"
        BC[create_tasks_bulk] --> VC{validate each}
        VC -->|valid| CT[create_task]
        VC -->|invalid| CE[collect error]
    end

    subgraph "Bulk Start"
        BS[start_tasks] --> SD{for each task_id}
        SD --> ST[start_task]
        ST -->|success| SR[add to result]
        ST -->|error| SW[log warning]
    end

    subgraph "Bulk Cancel"
        BX[cancel_tasks] --> XC{for each task_id}
        XC --> CT2[cancel_task]
        CT2 -->|success| XR[add to result]
        CT2 -->|error| XW[log warning]
    end
```

## Event Notification

Every state transition emits a `TaskEvent` that is:

1. Appended to the manager's in-memory event log.
2. Broadcast to all registered `TaskListener` instances via `CompositeTaskListener`.

```mermaid
flowchart TD
    A[State Transition] --> B[Emit TaskEvent]
    B --> C[Append to Event Log]
    B --> D[Notify CompositeTaskListener]
    D --> E[Listener 1.on_task_state_changed]
    D --> F[Listener 2.on_task_state_changed]
    D --> G[Listener N.on_task_state_changed]
```

## Terminal States

Once a task reaches a terminal state, no further transitions are possible:

- **COMPLETED** — Task finished successfully. Result stored.
- **FAILED** — Task exhausted all retries. Error message stored.
- **CANCELLED** — Task was manually cancelled.

Only terminal tasks can be deleted via `delete_task()` or bulk-purged via `purge()`.
