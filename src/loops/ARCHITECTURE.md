# Loops Architecture

## Overview

The loops module provides a deterministic, observable, and resumable loop execution engine for the Multi-Agent Engineering System. It orchestrates step functions through a lifecycle governed by a state machine, enforced by policies, tracked by cost budgets, and persisted via checkpoints.

## Core Components

```mermaid
classDiagram
    class LoopEngine {
        -LoopConfig _config
        -str _loop_id
        -int _iteration
        -bool _running
        -bool _paused
        -Dict _state
        -List~LoopEventHandler~ _event_handlers
        +run(step_fn, initial_state, termination_conditions) LoopResult
        +run_from_checkpoint(step_fn, checkpoint) LoopResult
        +pause()
        +resume()
        +request_shutdown()
        +stop() LoopResult
        +get_summary() Dict
        -_run_policies(phase, context) Dict
        -_check_budget() Optional~str~
        -_create_checkpoint() Optional~str~
        -_apply_step_timeout(coro) StepOutcome
    }

    class LoopStateMachine {
        -LoopState _state
        -Dict~LoopState,Set~ _valid_transitions
        -Dict~Tuple, List~GuardFunction~ _guards
        -List~TransitionHook~ _hooks
        -List~TransitionRecord~ _history
        +transition(from_state, to_state) TransitionRecord
        +can_transition(from_state, to_state) bool
        +add_guard(from, to, guard)
        +snapshot() Dict
        +restore(snapshot)
        +get_statistics() Dict
    }

    class CheckpointManager {
        -CheckpointBackend _backend_type
        -_JsonCheckpointBackend _backend
        -_SqliteCheckpointBackend _backend
        +save(loop_id, iteration, state) Checkpoint
        +load(checkpoint_id) Checkpoint
        +get_latest(loop_id) Checkpoint
        +prune(keep_count, loop_id) int
        +restore(checkpoint) Dict
        +get_statistics(loop_id) Dict
    }

    class LoopObserver {
        -List~LoopEvent~ _events
        -List~StepTimelineEntry~ _timeline
        -PerformanceMetrics _metrics
        -EventFilter _event_filter
        +on_step_start(loop_id, iteration, state)
        +on_step_end(loop_id, outcome)
        +get_metrics() PerformanceMetrics
        +get_timeline(limit) List~StepTimelineEntry~
        +export_events_json() str
    }

    class LoopCostTracker {
        -BudgetConfig _budget
        -Dict~str,ModelPricing~ _models
        -List~StepCost~ _step_costs
        -int _total_tokens
        -float _total_cost
        +record_usage(iteration, usage, model_id) StepCost
        +is_over_budget() bool
        +get_budget_usage() Dict
        +get_cost_breakdown() Dict
        +project_total_cost(iterations) float
        +estimate_cost(prompt, completion, model) float
    }

    class Policy {
        <<interface>>
        +on_step_pre(state, iteration) Dict
        +on_step_post(state, iteration, result) Dict
        +on_error(state, iteration, error) Dict
    }

    class BudgetPolicy {
        -LoopCostTracker tracker
        +on_step_pre() Dict
        +on_error() Dict
    }

    class RetryPolicy {
        -int max_retries
        -float backoff_base
        +on_error() Dict
    }

    class CircuitBreakerPolicy {
        -int failure_threshold
        -float recovery_timeout
        +on_step_post() Dict
        +on_error() Dict
    }

    LoopEngine --> LoopStateMachine : drives
    LoopEngine --> CheckpointManager : persists
    LoopEngine --> LoopObserver : notifies
    LoopEngine --> LoopCostTracker : budgets
    LoopEngine --> Policy : executes
    BudgetPolicy ..|> Policy
    RetryPolicy ..|> Policy
    CircuitBreakerPolicy ..|> Policy
```

## State Machine

The loop engine drives a `LoopStateMachine` through well-defined states:

```mermaid
stateDiagram-v2
    [*] --> idle

    idle --> running : start()
    idle --> aborted : abort()

    running --> paused : pause()
    running --> checkpointing : checkpoint()
    running --> error : error()
    running --> completed : done()
    running --> aborted : abort()

    paused --> running : resume()
    paused --> aborted : abort()

    checkpointing --> running : checkpoint saved
    checkpointing --> error : save failed
    checkpointing --> aborted : abort()

    error --> running : retry()
    error --> idle : reset()
    error --> aborted : abort()

    completed --> idle : reset()
    aborted --> idle : reset()
```

**Transition rules:**
- Every transition is validated against a static allow-list.
- Guard functions can approve or block transitions (e.g., minimum time in state).
- Hooks fire before and after each transition for side effects.

## Checkpoint Flow

```mermaid
sequenceDiagram
    participant E as LoopEngine
    participant CM as CheckpointManager
    participant BE as Storage Backend
    participant O as Observer

    E->>E: should_checkpoint(iteration)?
    alt Auto-checkpoint interval reached
        E->>CM: save(loop_id, iteration, state)
        CM->>BE: serialize + persist
        BE-->>CM: checkpoint_id
        CM-->>E: Checkpoint object
        E->>O: on_checkpoint(checkpoint_id)
    end

    Note over E: On resume from crash
    E->>CM: get_latest(loop_id)
    CM->>BE: query most recent
    BE-->>CM: checkpoint data
    CM-->>E: Checkpoint object
    E->>E: restore state from checkpoint
    E->>E: continue run(step_fn, restored_state)
```

**Storage backends:**
- **JSON** — file-per-checkpoint with a JSON index. Simple, portable.
- **SQLite** — single DB with WAL mode. Better for concurrent access and large histories.

## Observer / Event System

```mermaid
flowchart LR
    subgraph LoopEngine
        S1[step_start] --> S2[execute step_fn]
        S2 --> S3[step_end]
        S3 --> S4{result?}
        S4 -->|CONTINUE| S1
        S4 -->|STOP| DONE[loop_end]
        S4 -->|PAUSE| WAIT[pause]
        WAIT -->|resume| S1
        S4 -->|ERROR| ERR[error handler]
        ERR -->|retry| S1
        ERR -->|abort| DONE
    end

    S1 -->|notify| OBS[LoopObserver]
    S3 -->|notify| OBS
    ERR -->|notify| OBS
    DONE -->|notify| OBS
    OBS --> MET[PerformanceMetrics]
    OBS --> TL[StepTimeline]
    OBS --> HANDLERS[Event Handlers]
```

**Event types emitted:** `loop_start`, `loop_end`, `step_start`, `step_end`, `step_error`, `checkpoint`, `state_change`, `policy_trigger`, `budget_alert`.

## Cost Tracking and Budgets

```mermaid
flowchart TB
    subgraph BudgetConfig
        TB[token_budget]
        CB[cost_budget_usd]
        TiB[time_budget_seconds]
        IB[iteration_budget]
    end

    subgraph LoopCostTracker
        R[record_usage] --> C[compute cost]
        C --> A[accumulate totals]
        A --> CH{check budgets}
        CH -->|exceeded| ALERT[BudgetAlert]
        CH -->|ok| NEXT[next iteration]
    end

    subgraph AlertLevels
        INFO[INFO 50%]
        WARN[WARNING 75%]
        CRIT[CRITICAL 90%]
        EXC[EXCEEDED 100%]
    end

    CH --> INFO
    CH --> WARN
    CH --> CRIT
    CH --> EXC
    ALERT --> CALLBACK[alert callbacks]
```

**Key design decisions:**
- Per-step cost is computed from registered `ModelPricing` entries.
- Budget checks run after every `record_usage` call.
- Alerts fire once per threshold per category (deduplicated).
- `is_over_budget()` is called by the engine's main loop to enforce termination.

## Data Flow: Loop Execution

```mermaid
flowchart TD
    A[LoopEngine.run] --> B[Initialize state & start time]
    B --> C{Max iterations?}
    C -->|yes| TERM[MAX_ITERATIONS]
    C -->|no| D{Timeout?}
    D -->|yes| TERM2[TIMEOUT]
    D -->|no| E{Budget exceeded?}
    E -->|yes| TERM3[BUDGET_EXCEEDED]
    E -->|no| F{Termination condition?}
    F -->|yes| TERM4[STEP_CONDITION]
    F -->|no| G[on_step_start notification]
    G --> H[Run step_pre policies]
    H --> I[Apply step timeout]
    I --> J[Execute step_fn]
    J --> K[Run step_post policies]
    K --> L{Step result}
    L -->|CONTINUE| M{Auto-checkpoint?}
    L -->|STOP| TERM5[COMPLETED]
    L -->|PAUSE| N[Enter pause loop]
    L -->|ERROR| O{pause_on_error?}
    L -->|error exception| P[Run error policies]
    P --> Q{retry decision?}
    Q -->|yes| H
    Q -->|no| R{pause_on_error?}
    R -->|yes| N
    R -->|no| TERM6[ERROR]
    M -->|yes| S[Create checkpoint]
    S --> T[Increment iteration]
    M -->|no| T
    T --> C
    N -->|resume| G
    N -->|shutdown| TERM7[USER_ABORT]
    O -->|yes| N
    O -->|no| TERM6

    TERM --> U[Build LoopResult]
    TERM2 --> U
    TERM3 --> U
    TERM4 --> U
    TERM5 --> U
    TERM6 --> U
    TERM7 --> U
    U --> V[Transition state machine to terminal]
    V --> W[Emit loop_end event]
    W --> X[Return LoopResult]
```

## Policy System

Policies are pluggable hooks that intercept the step lifecycle:

```mermaid
flowchart LR
    subgraph StepLifecycle
        PRE[step_pre] --> EXEC[execute step_fn]
        EXEC --> POST[step_post]
        POST --> ERR[error handling]
    end

    subgraph Policies
        BP[BudgetPolicy]
        RP[RetryPolicy]
        CB[CircuitBreakerPolicy]
        CP[CustomPolicy]
    end

    PRE --> BP
    PRE --> RP
    POST --> CB
    POST --> CP
    ERR --> BP
    ERR --> RP
```

**Policy phases:**
| Phase | When | Use case |
|-------|------|----------|
| `step_pre` | Before step execution | Budget checks, state validation |
| `step_post` | After step execution | Circuit breaker tracking, metrics |
| `error` | On step error | Retry decisions, alerting |

## Module Structure

```
src/loops/
├── __init__.py          # Public API exports
├── engine.py            # Core LoopEngine
├── state_machine.py     # LoopStateMachine
├── checkpoint.py        # CheckpointManager + backends
├── observer.py          # LoopObserver + metrics
├── cost_tracker.py      # LoopCostTracker + budgets
├── loop_builder.py      # Fluent LoopBuilder API
├── loop_analytics.py    # Analytics & optimization
├── parallel_loops.py    # Parallel loop execution
├── loop_persistence.py  # Long-running loop persistence
├── policies/
│   ├── __init__.py
│   ├── budget.py        # BudgetPolicy
│   ├── retry.py         # RetryPolicy
│   └── circuit.py       # CircuitBreakerPolicy
└── templates/
    ├── __init__.py
    ├── research.py      # Research loop template
    ├── debug.py         # Debug loop template
    └── code_review.py   # Code review loop template
```

## Design Principles

1. **Deterministic execution** — The same input state + step function + policies produces the same sequence of outcomes.
2. **Observable** — Every state transition, step execution, and budget change is emitted as an event.
3. **Resumable** — Checkpoints enable crash recovery and pause/resume without data loss.
4. **Policy-driven** — Budgets, retries, circuit breakers, and custom logic are injected as policies, not hardcoded.
5. **Async-first** — All I/O operations (checkpointing, observer notifications, policy hooks) are async.
