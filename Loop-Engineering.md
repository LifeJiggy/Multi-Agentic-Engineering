# Loop Engineering

The complete reference for the Loop Engineering pillar of Multi-Agentic-Engineering — covering loop lifecycle management, state machines, checkpointing, cost control, retry/circuit-breaker policies, and production-grade loop templates.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Architecture](#2-architecture)
3. [State Machine](#3-state-machine)
4. [Loop Engine](#4-loop-engine)
5. [Checkpoint System](#5-checkpoint-system)
6. [Observer Pattern](#6-observer-pattern)
7. [Cost Tracker](#7-cost-tracker)
8. [Retry Policy](#8-retry-policy)
9. [Circuit Breaker](#9-circuit-breaker)
10. [Budget Enforcement](#10-budget-enforcement)
11. [Loop Templates](#11-loop-templates)
12. [Parallel Loops](#12-parallel-loops)
13. [Loop Persistence](#13-loop-persistence)
14. [API Reference](#14-api-reference)
15. [Examples](#15-examples)

---

## 1. Overview

### What Loop Engineering Means

Loop Engineering is the discipline of designing, executing, monitoring, and recovering iterative computational workflows driven by LLM agents. In the Multi-Agentic-Engineering system, Loop Engineering governs every scenario where a model or agent must perform repeated work — refining code, researching a topic, debugging an issue, or converging on a solution through multiple attempts.

A loop is not a simple `for` loop. It is a stateful, observable, checkpointable, and policy-governed execution cycle. Each iteration can invoke different tools, produce different outputs, and trigger different decision paths. The loop engine manages all of this while enforcing budgets, recording metrics, and surviving crashes.

### Why Loop Engineering Matters

LLM agents are inherently non-deterministic. A single-pass call to a model may produce incorrect code, incomplete research, or a flawed analysis. Loop Engineering provides the infrastructure to:

- **Retry intelligently** — exponential backoff with jitter when calls fail
- **Converge gradually** — each iteration builds on the previous state
- **Control costs** — token budgets, time budgets, and cost alerts prevent runaway spending
- **Recover from failure** — checkpoints enable resumption from any point
- **Observe everything** — every step, transition, and metric is recorded for debugging
- **Enforce policies** — circuit breakers, rate limits, and guard functions keep loops safe

### Connection to Other Pillars

Loop Engineering sits between Agentic Systems and Graph Orchestration. Agents define *what* to do; loops define *how to iterate*; graphs define *how to compose* multiple loops and agents into complex workflows.

```mermaid
graph TB
    subgraph "Multi-Agentic-Engineering Pillars"
        PE["Prompt Engineering<br/><i>Template rendering, few-shot, CoT</i>"]
        AS["Agentic Systems<br/><i>ReAct, Plan-Execute, Reflect</i>"]
        LE["Loop Engineering<br/><i>Iteration, state, checkpoint, cost</i>"]
        GO["Graph Orchestration<br/><i>DAGs, parallel, conditional routing</i>"]
    end

    PE -->|"provides prompts to"| AS
    AS -->|"runs inside"| LE
    LE -->|"composes into"| GO
    GO -->|"feeds results back to"| PE

    subgraph "Loop Engineering Focus Areas"
        direction LR
        SM[State Machine]
        CP[Checkpoint System]
        CT[Cost Tracker]
        OBS[Observer]
        POL[Policies]
    end

    LE --- SM
    LE --- CP
    LE --- CT
    LE --- OBS
    LE --- POL

    style LE fill:#e8f5e9,stroke:#2e7d32,stroke-width:3px
    style PE fill:#e3f2fd,stroke:#1565c0
    style AS fill:#fff3e0,stroke:#ef6c00
    style GO fill:#fce4ec,stroke:#c62828
```

### When to Use Loop Engineering

| Scenario | Loop Type | Key Feature |
|----------|-----------|-------------|
| Code refinement | Reflect loop | Each iteration critiques and improves the previous output |
| Research gathering | Research loop | Each iteration explores a new source or angle |
| Debugging | Debug loop | Each iteration hypothesizes, tests, and narrows |
| Data processing | Batch loop | Each iteration processes a chunk with error handling |
| Multi-model comparison | Parallel loop | Multiple loops run concurrently, results merged |
| Long-running tasks | Persistent loop | Checkpoint + resume across process restarts |

---

## 2. Architecture

### Component Overview

The loop system is composed of six primary components that interact through well-defined interfaces:

```mermaid
classDiagram
    class LoopEngine {
        -LoopConfig config
        -LoopStateMachine state_machine
        -CheckpointManager checkpoint_mgr
        -LoopObserver observer
        -LoopCostTracker cost_tracker
        -List~Policy~ policies
        -int iteration
        -Dict state
        +run(step_fn, initial_state) LoopResult
        +run_from_checkpoint(step_fn, checkpoint) LoopResult
        +pause()
        +resume()
        +stop() LoopResult
        +request_shutdown()
        -_run_step(step_fn) StepOutcome
        -_check_budget() bool
        -_should_checkpoint() bool
        -_run_policies(phase, context) Dict
    }

    class LoopStateMachine {
        -LoopState current_state
        -Dict~LoopState, Set~ valid_transitions
        -List~GuardFunction~ guards
        -List~TransitionRecord~ history
        +transition(from, to) TransitionRecord
        +can_transition(from, to) bool
        +add_guard(from, to, guard)
        +snapshot() Dict
        +restore(snapshot)
    }

    class CheckpointManager {
        -CheckpointBackend backend
        -str base_dir
        +save(loop_id, iteration, state) Checkpoint
        +load(checkpoint_id) Checkpoint
        +get_latest(loop_id) Checkpoint
        +prune(keep_count) int
        +restore(checkpoint) Dict
    }

    class LoopObserver {
        -List~LoopEvent~ events
        -List~StepTimelineEntry~ timeline
        -PerformanceMetrics metrics
        -EventFilter filter
        +on_step_start(loop_id, iteration)
        +on_step_end(loop_id, outcome)
        +on_error(loop_id, iteration, error)
        +get_metrics() PerformanceMetrics
        +get_timeline(limit) List
    }

    class LoopCostTracker {
        -BudgetConfig budget
        -Dict~str, ModelPricing~ models
        -List~StepCost~ step_costs
        +record_usage(iteration, usage, model) StepCost
        +is_over_budget() bool
        +get_budget_usage() Dict
        +estimate_cost(prompt, completion, model) float
    }

    class Policy {
        <<interface>>
        +on_step_pre(state, iteration) Dict
        +on_step_post(state, iteration, result) Dict
        +on_error(state, iteration, error) Dict
    }

    LoopEngine --> LoopStateMachine : drives
    LoopEngine --> CheckpointManager : persists state
    LoopEngine --> LoopObserver : emits events to
    LoopEngine --> LoopCostTracker : enforces budgets via
    LoopEngine --> Policy : executes policies
```

### Data Flow: Request to Response

```mermaid
sequenceDiagram
    participant U as User/Agent
    participant E as LoopEngine
    participant SM as StateMachine
    participant STEP as step_fn
    participant CP as CheckpointManager
    participant OBS as Observer
    participant CT as CostTracker
    participant POL as Policies

    U->>E: run(step_fn, initial_state)
    E->>SM: transition(IDLE → RUNNING)
    E->>OBS: on_loop_start(loop_id)

    loop Each Iteration
        E->>SM: verify state is RUNNING
        E->>OBS: on_step_start(iteration)
        E->>POL: on_step_pre(state, iteration)
        POL-->>E: pre-checks passed

        alt Budget exceeded
            E->>CT: is_over_budget()
            CT-->>E: true
            E-->>U: LoopResult(BUDGET_EXCEEDED)
        else Within budget
            E->>STEP: step_fn(state, iteration)
            STEP-->>E: (StepResult, new_state)
            E->>POL: on_step_post(state, iteration, result)
            E->>CT: record_usage(iteration, usage)
            E->>OBS: on_step_end(iteration, outcome)

            alt StepResult.CONTINUE
                E->>E: increment iteration
            else StepResult.STOP
                E->>SM: transition(RUNNING → COMPLETED)
            else StepResult.ERROR
                E->>POL: on_error(state, iteration, error)
                POL-->>E: retry decision
            end

            alt Should checkpoint
                E->>SM: transition(RUNNING → CHECKPOINTING)
                E->>CP: save(loop_id, iteration, state)
                CP-->>E: checkpoint_id
                E->>OBS: on_checkpoint(checkpoint_id)
                E->>SM: transition(CHECKPOINTING → RUNNING)
            end
        end
    end

    E->>OBS: on_loop_end(loop_id, result)
    E-->>U: LoopResult(final_state, metadata)
```

### Module Structure

```
src/loops/
├── __init__.py              # Public API exports
├── engine.py                # Core LoopEngine — orchestrates everything
├── state_machine.py         # LoopStateMachine — lifecycle enforcement
├── checkpoint.py            # CheckpointManager + JSON/SQLite backends
├── observer.py              # LoopObserver — event streaming + metrics
├── cost_tracker.py          # LoopCostTracker — token/cost budgets
├── loop_builder.py          # Fluent LoopBuilder API
├── loop_analytics.py        # Post-run analytics and optimization
├── parallel_loops.py        # Concurrent loop execution + result merging
├── loop_persistence.py      # Long-running loop persistence layer
├── policies/
│   ├── __init__.py
│   ├── budget.py            # BudgetPolicy — enforcement
│   ├── retry.py             # RetryPolicy — backoff + jitter
│   └── circuit.py           # CircuitBreakerPolicy — failure isolation
└── templates/
    ├── __init__.py
    ├── research.py           # Research loop template
    ├── debug.py              # Debug loop template
    └── code_review.py        # Code review loop template
```

---

## 3. State Machine

### States

The loop lifecycle is governed by a finite state machine with seven states:

| State | Description | Active? | Checkpointable? |
|-------|-------------|---------|-----------------|
| `idle` | Created but not running. Initial state. | No | Yes |
| `running` | Actively executing step functions. | Yes | Yes |
| `paused` | Suspended by user or policy. Resumable. | No | Yes |
| `checkpointing` | Persisting state to durable storage. | Transient | N/A |
| `error` | Encountered an unrecoverable error. | No | Yes |
| `completed` | Finished successfully. Terminal. | No | Yes |
| `aborted` | Forcefully stopped. Terminal. | No | Yes |

### State Diagram

```mermaid
stateDiagram-v2
    [*] --> idle

    idle --> running : start()
    idle --> aborted : abort()

    running --> paused : pause()
    running --> checkpointing : checkpoint()
    running --> error : unhandled exception
    running --> completed : step_fn returns STOP
    running --> aborted : abort()

    paused --> running : resume()
    paused --> aborted : abort()

    checkpointing --> running : save succeeded
    checkpointing --> error : save failed

    error --> running : retry() succeeds
    error --> aborted : abort()

    completed --> idle : reset()
    aborted --> idle : reset()
```

### Transition Rules

Every transition is validated against a static allow-list. Invalid transitions raise `InvalidTransitionError`.

```mermaid
flowchart LR
    subgraph "Valid Transitions"
        IDLE["idle"] -->|start| RUNNING["running"]
        IDLE -->|abort| ABORTED["aborted"]

        RUNNING -->|pause| PAUSED["paused"]
        RUNNING -->|checkpoint| CHECKPOINTING["checkpointing"]
        RUNNING -->|error| ERROR["error"]
        RUNNING -->|done| COMPLETED["completed"]
        RUNNING -->|abort| ABORTED

        PAUSED -->|resume| RUNNING
        PAUSED -->|abort| ABORTED

        CHECKPOINTING -->|saved| RUNNING
        CHECKPOINTING -->|save_failed| ERROR
        CHECKPOINTING -->|abort| ABORTED

        ERROR -->|retry| RUNNING
        ERROR -->|abort| ABORTED

        COMPLETED -->|reset| IDLE
        ABORTED -->|reset| IDLE
    end

    style IDLE fill:#e8eaf6
    style RUNNING fill:#c8e6c9
    style PAUSED fill:#fff9c4
    style CHECKPOINTING fill:#e0f2f1
    style ERROR fill:#ffcdd2
    style COMPLETED fill:#e8f5e9
    style ABORTED fill:#f3e5f5
```

### Guard Functions

Guards are async functions that can approve or block a transition. They execute after allow-list validation but before the state change. Guards run in priority order (descending); if any returns `False`, the transition is blocked.

```mermaid
flowchart TD
    A["transition(from, to) called"] --> B{"from matches current state?"}
    B -->|No| C["StateMachineError"]
    B -->|Yes| D{"in allow-list?"}
    D -->|No| E["InvalidTransitionError"]
    D -->|Yes| F["Run guards (priority desc)"]
    F --> G{"All approve?"}
    G -->|No| H["GuardBlockedError"]
    G -->|Yes| I["Run before-hooks"]
    I --> J["Update state"]
    J --> K["Record transition"]
    K --> L["Run after-hooks"]
    L --> M["Notify listeners"]
```

### Built-in Guard Patterns

| Guard | Description | Example Use |
|-------|-------------|-------------|
| `min_time_in_state(seconds)` | Blocks if loop hasn't been in current state long enough | Prevent premature completion |
| `max_consecutive_errors(n)` | Blocks after N consecutive errors | Force abort on persistent failure |
| `require_metadata_keys(...)` | Requires specific keys in transition context | Ensure loop_id is set |
| `custom(name, func, priority)` | Arbitrary async function | Domain-specific validation |

### Transition Hooks

Hooks fire before or after transitions. They receive the old state, new state, and context, enabling side effects like logging, metrics collection, and persistence.

```mermaid
flowchart LR
    subgraph "Hook Phases"
        PRE["before-hooks"] --> STATE["State Update"] --> POST["after-hooks"]
    end

    PRE --> LOG1["Log transition start"]
    STATE --> RECORD["Record in history"]
    POST --> LOG2["Log transition end"]
    POST --> PERSIST["Persist if needed"]
    POST --> NOTIFY["Notify external systems"]
```

---

## 4. Loop Engine

### Core Loop Runner

The `LoopEngine` is the central orchestrator. It drives the state machine, executes step functions, runs policies, manages checkpoints, and emits events.

```mermaid
flowchart TD
    A["engine.run(step_fn, initial_state)"] --> B["Initialize state & start time"]
    B --> C{"iteration < max_iterations?"}
    C -->|No| TERM["MAX_ITERATIONS"]
    C -->|Yes| D{"elapsed < timeout?"}
    D -->|No| TERM2["TIMEOUT"]
    D -->|Yes| E{"budget exceeded?"}
    E -->|Yes| TERM3["BUDGET_EXCEEDED"]
    E -->|No| F{"termination condition met?"}
    F -->|Yes| TERM4["STEP_CONDITION"]
    F -->|No| G["on_step_start notification"]
    G --> H["Run step_pre policies"]
    H --> I["Apply step timeout"]
    I --> J["Execute step_fn(state, iteration)"]
    J --> K["Run step_post policies"]
    K --> L{"StepResult?"}

    L -->|CONTINUE| M{"Auto-checkpoint?"}
    M -->|Yes| S["Create checkpoint"]
    S --> T["Increment iteration"]
    M -->|No| T
    T --> C

    L -->|STOP| TERM5["COMPLETED"]
    L -->|PAUSE| N["Enter pause loop"]
    N -->|resume| G
    L -->|ERROR| P{"pause_on_error?"}
    P -->|Yes| N
    P -->|No| Q{"retry decision?"}
    Q -->|retry| H
    Q -->|abort| TERM6["ERROR"]

    TERM --> U["Build LoopResult"]
    TERM2 --> U
    TERM3 --> U
    TERM4 --> U
    TERM5 --> U
    TERM6 --> U
    U --> V["Transition to terminal state"]
    V --> W["Emit loop_end event"]
    W --> X["Return LoopResult"]
```

### Step Function Contract

Every step function must follow this exact contract:

```python
async def step_fn(state: Dict[str, Any], iteration: int) -> Tuple[StepResult, Dict[str, Any]]:
    """
    Args:
        state: The current loop state dictionary.
        iteration: The current iteration number (0-indexed).

    Returns:
        A tuple of (StepResult, new_state).
        StepResult can be CONTINUE, STOP, PAUSE, or ERROR.
        new_state replaces the current state entirely.
    """
    # Do work here...
    if done:
        return StepResult.STOP, state
    return StepResult.CONTINUE, updated_state
```

### StepResult Values

| Value | Meaning | Engine Behavior |
|-------|---------|-----------------|
| `CONTINUE` | Work is not done. Run another iteration. | Increment iteration, loop again |
| `STOP` | Work is complete. Exit gracefully. | Transition to COMPLETED |
| `PAUSE` | Temporarily suspend. Can resume later. | Transition to PAUSED |
| `CHECKPOINT` | Save state now, then continue. | Transition to CHECKPOINTING, then RUNNING |
| `ERROR` | An error occurred. Engine decides retry or abort. | Run error policies, retry or transition to ERROR |

### Termination Conditions

Beyond the built-in max_iterations and timeout, you can add custom termination conditions:

```python
from src.loops.engine import TerminationCondition

conditions = [
    TerminationCondition(
        name="convergence_check",
        check_fn=lambda state, iteration: state.get("convergence_score", 0) > 0.95,
        reason="Converged to threshold"
    ),
    TerminationCondition(
        name="max_errors",
        check_fn=lambda state, iteration: state.get("error_count", 0) >= 5,
        reason="Too many errors"
    ),
]

result = await engine.run(step_fn, initial_state, termination_conditions=conditions)
```

---

## 5. Checkpoint System

### Architecture

The checkpoint system provides durable persistence of loop state, enabling crash recovery and pause/resume across process restarts.

```mermaid
flowchart TB
    subgraph "CheckpointManager"
        SAVE["save(loop_id, iteration, state)"]
        LOAD["load(checkpoint_id)"]
        LATEST["get_latest(loop_id)"]
        PRUNE["prune(keep_count)"]
        LIST["list_checkpoints()"]
    end

    subgraph "Storage Backends"
        JSON["JSON Backend<br/>file-per-checkpoint<br/>JSON index file"]
        SQLITE["SQLite Backend<br/>single DB file<br/>WAL mode enabled"]
    end

    SAVE -->|"serialize state"| JSON
    SAVE -->|"INSERT INTO"| SQLITE
    LOAD -->|"read file"| JSON
    LOAD -->|"SELECT by id"| SQLITE
    LATEST -->|"query index"| JSON
    LATEST -->|"SELECT latest"| SQLITE
    PRUNE -->|"delete old files"| JSON
    PRUNE -->|"DELETE old rows"| SQLITE
```

### Auto-Checkpointing

The engine can automatically create checkpoints at configurable intervals:

```mermaid
flowchart TD
    A["LoopEngine running"] --> B{"iteration % checkpoint_interval == 0?"}
    B -->|No| C["Continue to next step"]
    B -->|Yes| D["transition(RUNNING → CHECKPOINTING)"]
    D --> E["checkpoint_mgr.save()"]
    E --> F{"Save succeeded?"}
    F -->|Yes| G["transition(CHECKPOINTING → RUNNING)"]
    G --> H["on_checkpoint event"]
    H --> C
    F -->|No| I["transition(CHECKPOINTING → ERROR)"]
    I --> J["Error handling"]
```

### JSON Backend Structure

```
checkpoints/
├── index.json                          # Master index
├── loop-abc123/
│   ├── iter_000_cp_a1b2.json          # Checkpoint files
│   ├── iter_005_cp_c3d4.json
│   └── iter_010_cp_e5f6.json
└── loop-def456/
    └── iter_020_cp_g7h8.json
```

### SQLite Backend Schema

```sql
CREATE TABLE checkpoints (
    checkpoint_id TEXT PRIMARY KEY,
    loop_id TEXT NOT NULL,
    iteration INTEGER NOT NULL,
    state TEXT NOT NULL,           -- JSON-serialized state
    metadata TEXT,                 -- JSON-serialized metadata
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    status TEXT DEFAULT 'active'   -- active | pruned | restored
);

CREATE INDEX idx_checkpoints_loop_id ON checkpoints(loop_id);
CREATE INDEX idx_checkpoints_iteration ON checkpoints(loop_id, iteration);
```

### Resume from Checkpoint

```mermaid
sequenceDiagram
    participant P as Process
    participant CM as CheckpointManager
    participant BE as Storage Backend
    participant E as LoopEngine

    Note over P: Process crashed or restarted
    P->>CM: Initialize CheckpointManager
    P->>CM: get_latest(loop_id="research-loop")
    CM->>BE: Query most recent checkpoint
    BE-->>CM: Checkpoint(iteration=47, state={...})
    CM-->>P: Checkpoint object

    P->>E: Create new LoopEngine
    P->>E: run_from_checkpoint(step_fn, checkpoint)
    E->>E: Restore state from checkpoint.data
    E->>E: Set iteration = checkpoint.iteration + 1
    E->>E: Continue execution from iteration 48
```

### Checkpoint Pruning

Old checkpoints are automatically pruned to prevent unbounded storage growth:

```python
cm = CheckpointManager(
    auto_prune=True,
    max_checkpoints=50,  # Keep at most 50 per loop_id
)
```

The pruning strategy keeps the most recent N checkpoints and the first checkpoint (for baseline comparison).

---

## 6. Observer Pattern

### Event Streaming

The observer provides real-time visibility into every aspect of loop execution. It records events, builds a step timeline, and computes performance metrics.

```mermaid
flowchart TB
    subgraph "LoopEngine Events"
        LS["loop_start"] --> SS1["step_start[0]"]
        SS1 --> SE1["step_end[0]"]
        SE1 --> SS2["step_start[1]"]
        SE2 --> CP1["checkpoint"]
        CP1 --> SS3["step_start[2]"]
        SE3 --> ERR["step_error"]
        ERR --> SS4["step_start[3]"]
        SE4 --> LE["loop_end"]
    end

    subgraph "LoopObserver"
        OBS["Event Collector"]
        MET["Metrics Aggregator"]
        TL["Timeline Builder"]
    end

    SS1 --> OBS
    SE1 --> OBS
    ERR --> OBS
    LE --> OBS

    OBS --> MET
    OBS --> TL
    OBS --> EXPORT["JSON Export"]
```

### Event Types

| Event | Payload | When Emitted |
|-------|---------|--------------|
| `loop_start` | loop_id, config | Engine starts |
| `loop_end` | loop_id, result | Engine terminates |
| `step_start` | loop_id, iteration, state | Before step_fn execution |
| `step_end` | loop_id, outcome | After step_fn returns |
| `step_error` | loop_id, iteration, error | On step_fn exception |
| `checkpoint` | loop_id, checkpoint_id | After checkpoint saved |
| `state_change` | loop_id, old_state, new_state | After state machine transition |
| `policy_trigger` | loop_id, policy_name, details | When a policy acts |
| `budget_alert` | loop_id, level, usage | Budget threshold crossed |

### Performance Metrics

The observer automatically computes:

```mermaid
flowchart LR
    subgraph "Raw Data"
        STEPS["Step outcomes"]
        TOKENS["Token counts"]
        ERRORS["Error records"]
        TIMESTAMPS["Timestamps"]
    end

    subgraph "Computed Metrics"
        AVG["avg_step_duration_ms"]
        P50["p50_duration_ms"]
        P90["p90_duration_ms"]
        P99["p99_duration_ms"]
        TP["throughput_steps_per_second"]
        ER["error_rate"]
        TT["total_tokens"]
        TC["total_cost_usd"]
    end

    STEPS --> AVG
    STEPS --> P50
    STEPS --> P90
    STEPS --> P99
    STEPS --> TP
    ERRORS --> ER
    TOKENS --> TT
    TOKENS --> TC
```

### Debug Mode

When `debug_mode=True`, the observer logs every state transition, every policy invocation, and every step timing at the DEBUG level:

```python
config = LoopConfig(debug_mode=True, emit_events=True)
observer = LoopObserver(debug_mode=True)
engine = LoopEngine(config=config, observer=observer)

result = await engine.run(my_step, {"x": 0})

# Full timeline with all details
for entry in observer.get_timeline(limit=50):
    print(f"Step {entry.iteration}: {entry.status} "
          f"({entry.duration_ms:.1f}ms) {entry.error or ''}")
```

### Event Filtering

Filter events to reduce noise:

```python
from src.loops.observer import EventFilter, EventType, EventSeverity

event_filter = EventFilter(
    event_types={EventType.STEP_END, EventType.STEP_ERROR},
    min_severity=EventSeverity.WARNING,
    loop_ids={"loop-1"},
)
observer = LoopObserver(event_filter=event_filter)
```

---

## 7. Cost Tracker

### Per-Iteration Token Counting

Every model call within a step function can be recorded against the cost tracker:

```mermaid
flowchart TB
    subgraph "step_fn execution"
        MODEL["Model API call"]
    end

    MODEL --> USAGE["Token usage<br/>prompt: 1200<br/>completion: 800"]
    USAGE --> RECORD["cost_tracker.record_usage()"]
    RECORD --> COMPUTE["Compute cost from model pricing"]
    COMPUTE --> ACCUMULATE["Accumulate totals"]
    ACCUMULATE --> CHECK{"Budget check"}
    CHECK -->|Under 50%| OK["INFO level — no action"]
    CHECK -->|50-75%| INFO["INFO alert"]
    CHECK -->|75-90%| WARN["WARNING alert"]
    CHECK -->|90-100%| CRIT["CRITICAL alert"]
    CHECK -->|Over 100%| EXC["EXCEEDED — trigger enforcement"]
```

### Model Pricing Registry

```python
from src.loops.cost_tracker import ModelPricing, LoopCostTracker

tracker = LoopCostTracker(
    budget=BudgetConfig(
        token_budget=500_000,
        cost_budget_usd=10.0,
        time_budget_seconds=3600.0,
        iteration_budget=100,
    ),
    models=[
        ModelPricing(
            model_id="claude-3-5-sonnet",
            input_per_million=3.00,
            output_per_million=15.00,
        ),
        ModelPricing(
            model_id="gpt-4o-mini",
            input_per_million=0.15,
            output_per_million=0.60,
        ),
    ],
)
```

### Cost Breakdown

```python
breakdown = tracker.get_cost_breakdown()
# {
#     "total_cost_usd": 2.37,
#     "by_model": {
#         "claude-3-5-sonnet": {"cost": 2.10, "iterations": 30},
#         "gpt-4o-mini": {"cost": 0.27, "iterations": 30},
#     },
#     "by_category": {
#         "generation": 2.37,
#         "embedding": 0.00,
#     },
#     "cost_per_iteration": 0.079,
# }
```

### Cost Projection

Before starting a loop, project the total cost:

```python
# Estimate: if 30 iterations cost $2.37, what will 100 iterations cost?
projected = tracker.project_total_cost(estimated_iterations=100)
# $7.90

# Or estimate based on token usage
remaining_budget = tracker.estimate_remaining_budget()
# {"tokens_remaining": 250000, "cost_remaining": 5.13, "iterations_remaining": 50}
```

---

## 8. Retry Policy

### Exponential Backoff with Jitter

The retry policy implements exponential backoff with jitter to prevent thundering herd problems:

```mermaid
flowchart TD
    A["Step fails"] --> B{"retry count < max_retries?"}
    B -->|No| C["Report failure to engine"]
    B -->|Yes| D["Compute delay"]
    D --> E["delay = base * 2^retry_count"]
    E --> F["Add jitter: delay += random(0, base)"]
    F --> G["Clamp to max_delay"]
    G --> H["Sleep for delay"]
    H --> I["Increment retry count"]
    I --> J["Retry step"]
    J --> K{"Succeeded?"}
    K -->|Yes| L["Reset retry count"]
    K -->|No| B
```

### Configuration

```python
from src.loops.policies.retry import RetryPolicy

policy = RetryPolicy(
    max_retries=3,           # Maximum retry attempts
    backoff_base=1.0,        # Base delay in seconds
    backoff_multiplier=2.0,  # Multiplier per retry
    max_delay=30.0,          # Maximum delay cap
    jitter=True,             # Add random jitter
    retryable_errors=(       # Only retry these error types
        TimeoutError,
        ConnectionError,
    ),
)
engine.add_policy(policy)
```

### Backoff Timeline Example

With `max_retries=4, backoff_base=1.0`:

| Retry | Delay (no jitter) | Delay (with jitter) |
|-------|--------------------|---------------------|
| 0 | 1.0s | 1.0 - 2.0s |
| 1 | 2.0s | 2.0 - 3.0s |
| 2 | 4.0s | 4.0 - 5.0s |
| 3 | 8.0s | 8.0 - 9.0s |

---

## 9. Circuit Breaker

### States

The circuit breaker protects the system from cascading failures by temporarily halting execution when too many consecutive errors occur.

```mermaid
stateDiagram-v2
    [*] --> CLOSED

    state CLOSED {
        [*] --> normal
        normal : Processing requests
        normal --> [*]
    }

    state OPEN {
        [*] --> rejecting
        rejecting : Rejecting all requests
        rejecting --> [*]
    }

    state HALF_OPEN {
        [*] --> probing
        probing : Allowing one probe request
        probing --> [*]
    }

    CLOSED --> OPEN : failure_count >= threshold
    OPEN --> HALF_OPEN : recovery_timeout elapsed
    HALF_OPEN --> CLOSED : probe succeeds
    HALF_OPEN --> OPEN : probe fails
```

### Configuration

```python
from src.loops.policies.circuit import CircuitBreakerPolicy

policy = CircuitBreakerPolicy(
    failure_threshold=5,       # Open after 5 consecutive failures
    recovery_timeout=30.0,     # Wait 30s before probing
    success_threshold=2,       # Close after 2 consecutive successes in HALF_OPEN
    half_open_max_probes=1,    # Allow 1 probe in HALF_OPEN
)
engine.add_policy(policy)
```

### Behavior in Each State

| State | Behavior | Transitions To |
|-------|----------|----------------|
| `CLOSED` | Steps execute normally. Failures are counted. | `OPEN` when `failure_count >= threshold` |
| `OPEN` | Steps are rejected without execution. `CircuitOpenError` raised. | `HALF_OPEN` after `recovery_timeout` |
| `HALF_OPEN` | One probe step is allowed. If it succeeds, close. If it fails, re-open. | `CLOSED` on success, `OPEN` on failure |

---

## 10. Budget Enforcement

### Budget Types

```mermaid
flowchart TB
    subgraph "Budget Dimensions"
        TOKEN["Token Budget<br/>Max total tokens across all iterations"]
        COST["Cost Budget<br/>Max total USD spent"]
        TIME["Time Budget<br/>Max wall-clock seconds"]
        ITER["Iteration Budget<br/>Max number of iterations"]
    end

    TOKEN --> ENFORCE["Enforcement Engine"]
    COST --> ENFORCE
    TIME --> ENFORCE
    ITER --> ENFORCE

    ENFORCE --> ACTIONS["Enforcement Actions"]
    ACTIONS --> A1["WARN at 50%"]
    ACTIONS --> A2["ALERT at 75%"]
    ACTIONS --> A3["CRITICAL at 90%"]
    ACTIONS --> A4["TERMINATE at 100%"]
```

### Enforcement Flow

```mermaid
flowchart TD
    A["step_pre policy check"] --> B{"Check token budget"}
    B -->|Under 50%| C["Pass — continue"]
    B -->|50-75%| D["Emit INFO alert"]
    B -->|75-90%| E["Emit WARNING alert"]
    B -->|90-100%| F["Emit CRITICAL alert"]
    B -->|Over 100%| G["Emit EXCEEDED alert"]
    D --> C
    E --> C
    F --> C
    G --> H["Return STOP to engine"]

    A --> I{"Check cost budget"}
    I -->|Under budget| C
    I -->|Over budget| H

    A --> J{"Check time budget"}
    J -->|Under budget| C
    J -->|Over budget| H

    A --> K{"Check iteration budget"}
    K -->|Under budget| C
    K -->|Over budget| H
```

### Alert Levels

| Level | Threshold | Action | Deduplicated? |
|-------|-----------|--------|---------------|
| `INFO` | 50% | Log event | Once per threshold |
| `WARNING` | 75% | Log + callback | Once per threshold |
| `CRITICAL` | 90% | Log + callback + checkpoint | Once per threshold |
| `EXCEEDED` | 100% | Terminate loop | Once per dimension |

### Combining Budget with Retry

When a retry policy and budget policy are both active, the budget policy runs first in `step_pre` to block execution if over budget, and the retry policy handles `error` to decide whether to retry:

```mermaid
flowchart LR
    subgraph "Policy Execution Order"
        PRE["step_pre"]
        POST["step_post"]
        ERR["error"]
    end

    PRE --> BP1["BudgetPolicy.on_step_pre"]
    BP1 --> BP2{"Budget OK?"}
    BP2 -->|No| STOP["Block execution"]
    BP2 -->|Yes| EXEC["Execute step_fn"]

    POST --> CB1["CircuitBreakerPolicy.on_step_post"]
    CB1 --> CB2{"Failure count?"}

    ERR --> RP1["RetryPolicy.on_error"]
    ERR --> BP3["BudgetPolicy.on_error"]
```

---

## 11. Loop Templates

### Research Loop

A research loop iterates over sources, extracts information, and converges on a comprehensive answer.

```mermaid
flowchart TD
    A["Research Loop Start"] --> B["Initialize: sources=[], findings=[]"]
    B --> C{"More sources to explore?"}
    C -->|No| D["Synthesize all findings"]
    D --> E["Return final research report"]

    C -->|Yes| F["Select next source"]
    F --> G["Extract information from source"]
    G --> H{"Information is relevant?"}
    H -->|No| I["Discard, continue"]
    H -->|Yes| J["Add to findings"]
    J --> K{"Convergence check"}
    K -->|Not converged| I
    K -->|Converged| D

    I --> C
    K -->|More needed| C
```

**Step function pattern:**

```python
async def research_step(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
    sources = state["unvisited_sources"]
    findings = state["findings"]

    if not sources or state.get("convergence_score", 0) > 0.95:
        return StepResult.STOP, state

    source = sources.pop(0)
    info = await extract_info(source)
    findings.append(info)

    new_state = {
        **state,
        "findings": findings,
        "unvisited_sources": sources,
        "convergence_score": compute_convergence(findings),
    }
    return StepResult.CONTINUE, new_state
```

### Code Review Loop

A code review loop iterates over files, identifies issues, and produces a prioritized review.

```mermaid
flowchart TD
    A["Code Review Loop Start"] --> B["Initialize: files=[], issues=[]"]
    B --> C{"More files to review?"}
    C -->|No| D["Prioritize all issues"]
    D --> E["Generate review report"]
    E --> F["Return review"]

    C -->|Yes| G["Load next file"]
    G --> H["Run lint + analysis"]
    H --> I["Identify issues"]
    I --> J["Add to issues list"]
    J --> C
```

**Step function pattern:**

```python
async def code_review_step(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
    files = state["unreviewed_files"]
    issues = state["issues"]

    if not files:
        return StepResult.STOP, state

    filepath = files.pop(0)
    content = await read_file(filepath)
    file_issues = await analyze_code(content, filepath)

    issues.extend(file_issues)
    new_state = {
        **state,
        "unreviewed_files": files,
        "issues": issues,
        "files_reviewed": state.get("files_reviewed", 0) + 1,
    }
    return StepResult.CONTINUE, new_state
```

### Debug Loop

A debug loop iteratively hypothesizes, tests, and narrows down the root cause of a bug.

```mermaid
flowchart TD
    A["Debug Loop Start"] --> B["Initialize: hypothesis, test_plan"]
    B --> C["Form hypothesis about root cause"]
    C --> D["Design test to validate hypothesis"]
    D --> E["Execute test"]
    E --> F{"Hypothesis confirmed?"}
    F -->|Yes| G["Root cause found"]
    G --> H["Return diagnosis"]

    F -->|No| I{"More hypotheses possible?"}
    I -->|Yes| J["Refine hypothesis based on test results"]
    J --> C
    I -->|No| K["Escalate: need more info"]
    K --> L["Return partial diagnosis"]
```

**Step function pattern:**

```python
async def debug_step(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
    hypothesis = state.get("current_hypothesis")
    test_results = state.get("test_results", [])

    if state.get("root_cause_found"):
        return StepResult.STOP, state

    if not hypothesis:
        hypothesis = await generate_hypothesis(state["symptoms"], test_results)
    else:
        result = await run_test(hypothesis)
        test_results.append(result)
        confirmed = await evaluate_result(hypothesis, result)

        if confirmed:
            return StepResult.STOP, {**state, "root_cause_found": True, "root_cause": hypothesis}

        hypothesis = await refine_hypothesis(hypothesis, result)

    new_state = {
        **state,
        "current_hypothesis": hypothesis,
        "test_results": test_results,
        "hypothesis_count": state.get("hypothesis_count", 0) + 1,
    }
    return StepResult.CONTINUE, new_state
```

---

## 12. Parallel Loops

### Running Multiple Loops Concurrently

The `parallel_loops` module enables running multiple loops simultaneously with automatic result merging.

```mermaid
flowchart TB
    subgraph "Parallel Loop Manager"
        INIT["Initialize N loops"]
        INIT --> SPAWN["Spawn all loops as async tasks"]
        SPAWN --> WAIT["Wait for all to complete"]
        WAIT --> MERGE["Merge results"]
    end

    subgraph "Loop 1: Research"
        L1S["Start"] --> L1R["Run iterations"]
        L1R --> L1C["Complete"]
    end

    subgraph "Loop 2: Code Analysis"
        L2S["Start"] --> L2R["Run iterations"]
        L2R --> L2C["Complete"]
    end

    subgraph "Loop 3: Test Generation"
        L3S["Start"] --> L3R["Run iterations"]
        L3R --> L3C["Complete"]
    end

    SPAWN --> L1S
    SPAWN --> L2S
    SPAWN --> L3S
    L1C --> MERGE
    L2C --> MERGE
    L3C --> MERGE
    MERGE --> OUTPUT["Combined Result"]
```

### Configuration

```python
from src.loops.parallel_loops import ParallelLoopManager

manager = ParallelLoopManager(
    max_concurrency=4,  # Max parallel loops
    merge_strategy="concatenate",  # How to combine results
)

result = await manager.run_parallel([
    {"engine": engine1, "step_fn": research_step, "initial_state": state1},
    {"engine": engine2, "step_fn": analysis_step, "initial_state": state2},
    {"engine": engine3, "step_fn": test_step, "initial_state": state3},
])
```

### Result Merging Strategies

| Strategy | Behavior | Use Case |
|----------|----------|----------|
| `concatenate` | Combine all final states into a list | Independent research tasks |
| `merge` | Deep-merge all final states into one dict | Complementary analysis |
| `select_best` | Pick the result with the highest score | Competing approaches |
| `custom` | User-provided merge function | Domain-specific logic |

### Shared Budget Across Parallel Loops

```mermaid
flowchart TB
    subgraph "Shared Budget"
        BUDGET["Total: 100K tokens"]
        BUDGET --> L1["Loop 1 allocation: 40K"]
        BUDGET --> L2["Loop 2 allocation: 35K"]
        BUDGET --> L3["Loop 3 allocation: 25K"]
    end

    subgraph "Cost Tracker"
        CT["Central cost tracker"]
        CT --> CHECK["Budget check per iteration"]
        CHECK --> ENFORCE["Enforce shared limit"]
    end

    L1 --> CT
    L2 --> CT
    L3 --> CT
```

---

## 13. Loop Persistence

### Saving and Loading State

Loop persistence enables saving the full loop state to disk and reloading it later — across process restarts, server reboots, or machine migrations.

```mermaid
flowchart TB
    subgraph "Save Path"
        A["Loop state + iteration + metadata"] --> B["Serialize to JSON"]
        B --> C["Write to storage backend"]
        C --> D["Checkpoint record created"]
    end

    subgraph "Load Path"
        E["Read checkpoint record"] --> F["Deserialize JSON"]
        F --> G["Restore state dict"]
        G --> H["Restore iteration counter"]
        H --> H2["Restore state machine state"]
        H2 --> I["Loop ready to resume"]
    end

    D --> E
```

### Crash Recovery

```mermaid
flowchart TD
    A["Process running loop"] --> B["Process crashes"]
    B --> C["Operator restarts process"]
    C --> D["Initialize CheckpointManager"]
    D --> E["Get latest checkpoint for loop_id"]
    E --> F{"Checkpoint exists?"}
    F -->|Yes| G["Restore state from checkpoint"]
    G --> H["Create new LoopEngine"]
    H --> I["Call run_from_checkpoint()"]
    I --> J["Loop continues from iteration N+1"]
    F -->|No| K["Start loop from scratch"]
    K --> L["Call run() with initial_state"]
```

### Persistence for Long-Running Loops

For loops that run for hours or days, persistence is critical:

```python
from src.loops.loop_persistence import LoopPersistenceLayer

persistence = LoopPersistenceLayer(
    checkpoint_manager=cm,
    auto_save_interval=60,  # Save every 60 seconds
    state_serializer=custom_serializer,
    state_deserializer=custom_deserializer,
)

# Attach to engine
engine = LoopEngine(config=config, checkpoint_manager=cm)
persistence.attach(engine)

# Now the engine auto-saves state every 60 seconds
# If the process crashes, the next startup can resume from the last save
```

---

## 14. API Reference

### LoopEngine

```python
class LoopEngine:
    def __init__(
        self,
        config: Optional[LoopConfig] = None,
        policies: Optional[List[Policy]] = None,
        observer: Optional[LoopObserver] = None,
        cost_tracker: Optional[LoopCostTracker] = None,
        checkpoint_manager: Optional[CheckpointManager] = None,
        state_machine: Optional[LoopStateMachine] = None,
    )

    async def run(
        self,
        step_fn: StepFunction,
        initial_state: Optional[Dict[str, Any]] = None,
        termination_conditions: Optional[List[TerminationCondition]] = None,
    ) -> LoopResult

    async def run_from_checkpoint(
        self,
        step_fn: StepFunction,
        checkpoint: Checkpoint,
        termination_conditions: Optional[List[TerminationCondition]] = None,
    ) -> LoopResult

    def pause(self) -> None
    def resume(self) -> None
    def request_shutdown(self) -> None
    def stop(self) -> LoopResult
    def add_event_handler(self, handler: LoopEventHandler) -> None
    def on(self, event: str, callback: Callable) -> None
    def add_policy(self, policy: Policy) -> None
    def get_step_history(self) -> List[StepOutcome]
    def get_current_state(self) -> Dict[str, Any]
    def set_state(self, state: Dict[str, Any]) -> None
    def update_state(self, updates: Dict[str, Any]) -> None
    def get_summary(self) -> Dict[str, Any]
```

### LoopConfig

```python
@dataclass
class LoopConfig:
    loop_id: Optional[str] = None
    max_iterations: int = 100
    timeout_seconds: float = 600.0
    checkpoint_interval: int = 5
    step_timeout_seconds: float = 60.0
    token_budget: int = 500_000
    cost_budget_usd: float = 10.0
    time_budget_seconds: float = 600.0
    iteration_budget: int = 100
    pause_on_error: bool = False
    auto_checkpoint: bool = True
    emit_events: bool = True
    debug_mode: bool = False
```

### LoopResult

```python
@dataclass
class LoopResult:
    loop_id: str
    termination_reason: LoopTerminationReason
    final_state: Dict[str, Any]
    total_iterations: int
    total_elapsed_ms: float
    step_outcomes: List[StepOutcome]
    checkpoints_created: int
    errors: List[str]
    metadata: Dict[str, Any]
    timestamp: datetime

    @property
    def success(self) -> bool: ...

    @property
    def avg_step_ms(self) -> float: ...
```

### LoopTerminationReason

| Value | Meaning |
|-------|---------|
| `COMPLETED` | step_fn returned STOP |
| `MAX_ITERATIONS` | Hit max_iterations limit |
| `TIMEOUT` | Exceeded total timeout |
| `BUDGET_EXCEEDED` | Token/cost/time budget exceeded |
| `USER_ABORT` | Operator called stop() or request_shutdown() |
| `ERROR` | Unrecoverable error after retry exhaustion |
| `STEP_CONDITION` | Custom termination condition matched |

### LoopStateMachine

```python
class LoopStateMachine:
    async def transition(self, from_state: LoopState, to_state: LoopState, metadata: Dict = None) -> TransitionRecord
    async def force_transition(self, to_state: LoopState, reason: str = "", metadata: Dict = None) -> TransitionRecord
    def can_transition(self, from_state: LoopState, to_state: LoopState) -> bool
    def add_guard(self, from_state: LoopState, to_state: LoopState, guard: GuardFunction) -> None
    def add_hook(self, hook: TransitionHook) -> None
    def snapshot(self) -> Dict
    def restore(self, snapshot: Dict) -> None
    def to_json(self) -> str
    def from_json(self, json_str: str) -> None
    def get_statistics(self) -> Dict
    def validate(self) -> List[str]
```

### CheckpointManager

```python
class CheckpointManager:
    def __init__(
        self,
        backend: CheckpointBackend = CheckpointBackend.JSON,
        base_dir: Optional[str] = None,
        db_path: Optional[str] = None,
        auto_prune: bool = True,
        max_checkpoints: int = 50,
    )

    async def save(self, loop_id: str, iteration: int, state: Dict, metadata: Dict = None) -> Checkpoint
    async def load(self, checkpoint_id: str) -> Checkpoint
    async def get_latest(self, loop_id: str) -> Optional[Checkpoint]
    async def get_by_iteration(self, iteration: int, loop_id: str) -> Optional[Checkpoint]
    async def list_checkpoints(self, loop_id: str = None, status: str = None, limit: int = 50) -> List[CheckpointMetadata]
    async def prune(self, keep_count: int = 10, loop_id: str = None) -> int
    async def restore(self, checkpoint: Checkpoint) -> Dict
    async def count(self, loop_id: str) -> int
    async def total_size(self, loop_id: str) -> int
    def export_checkpoint(self, checkpoint_id: str) -> str
    def import_checkpoint(self, json_str: str) -> Checkpoint
```

### LoopObserver

```python
class LoopObserver:
    def __init__(
        self,
        debug_mode: bool = False,
        max_events: int = 10_000,
        max_timeline: int = 1000,
        enable_metrics: bool = True,
        event_filter: Optional[EventFilter] = None,
    )

    async def on_step_start(self, loop_id: str, iteration: int, state: Dict) -> None
    async def on_step_end(self, loop_id: str, outcome: StepOutcome) -> None
    async def on_error(self, loop_id: str, iteration: int, error: Exception) -> None
    async def on_checkpoint(self, loop_id: str, checkpoint_id: str) -> None
    async def on_state_change(self, loop_id: str, old_state: str, new_state: str) -> None
    async def on_loop_start(self, loop_id: str) -> None
    async def on_loop_end(self, loop_id: str, result: LoopResult) -> None
    def get_metrics(self) -> PerformanceMetrics
    def get_timeline(self, limit: int = 100) -> List[StepTimelineEntry]
    def get_events(self, event_type: str = None, limit: int = 100) -> List[LoopEvent]
    def add_tokens(self, count: int) -> None
    def get_summary(self) -> Dict
    def create_child(self, loop_id: str) -> ChildLoopObserver
    def clear(self) -> None
    def export_events_json(self) -> str
```

### LoopCostTracker

```python
class LoopCostTracker:
    def __init__(
        self,
        budget: Optional[BudgetConfig] = None,
        models: Optional[List[ModelPricing]] = None,
    )

    def register_model(self, model: ModelPricing) -> None
    def record_usage(self, iteration: int, usage: Dict, model_id: str, metadata: Dict = None) -> StepCost
    def record_cost(self, iteration: int, cost: float, category: str, model_id: str = None, metadata: Dict = None) -> StepCost
    def is_over_budget(self) -> bool
    def get_budget_usage(self) -> Dict
    def get_cost_breakdown(self) -> Dict
    def get_token_breakdown(self) -> Dict
    def estimate_cost(self, prompt_tokens: int, completion_tokens: int, model_id: str) -> float
    def estimate_remaining_budget(self) -> Dict
    def get_alerts(self, level: str = None) -> List[BudgetAlert]
    def get_cost_per_iteration(self) -> float
    def project_total_cost(self, estimated_iterations: int) -> float
    def start(self) -> None
    def reset(self) -> None
    def snapshot(self) -> Dict
    def export_json(self) -> str
```

### Policies

```python
# BudgetPolicy
class BudgetPolicy(Policy):
    def __init__(self, cost_tracker: LoopCostTracker)
    async def on_step_pre(self, state, iteration) -> Dict
    async def on_error(self, state, iteration, error) -> Dict

# RetryPolicy
class RetryPolicy(Policy):
    def __init__(self, max_retries=3, backoff_base=1.0, backoff_multiplier=2.0,
                 max_delay=30.0, jitter=True, retryable_errors=None)
    async def on_error(self, state, iteration, error) -> Dict

# CircuitBreakerPolicy
class CircuitBreakerPolicy(Policy):
    def __init__(self, failure_threshold=5, recovery_timeout=30.0,
                 success_threshold=2, half_open_max_probes=1)
    async def on_step_post(self, state, iteration, result) -> Dict
    async def on_error(self, state, iteration, error) -> Dict
```

### Convenience Functions

```python
# Simple one-shot loop
result = await run_simple_loop(
    step_fn=my_step,
    initial_state={"x": 0},
    max_iterations=50,
    timeout_seconds=300.0,
)

# Loop with retry
result = await run_with_retry(
    step_fn=my_step,
    initial_state={},
    max_iterations=100,
    max_retries=3,
    retry_delay=1.0,
)

# Factory for reusable loop configuration
factory = create_loop_factory(
    policies=[budget_policy, retry_policy],
    observer=observer,
    cost_tracker=tracker,
    checkpoint_manager=cm,
)
engine = factory(max_iterations=50, timeout_seconds=300.0)
result = await engine.run(my_step, {})
```

---

## 15. Examples

### Example 1: Simple Iteration

```python
from src.loops.engine import LoopEngine, LoopConfig
from src.loops.state_machine import StepResult

async def counter_step(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
    count = state.get("count", 0) + 1
    print(f"Iteration {iteration}: count={count}")
    new_state = {**state, "count": count}
    if count >= 10:
        return StepResult.STOP, new_state
    return StepResult.CONTINUE, new_state

engine = LoopEngine(config=LoopConfig(max_iterations=20))
result = await engine.run(counter_step, initial_state={"count": 0})
print(f"Final count: {result.final_state['count']}, reason: {result.termination_reason}")
```

### Example 2: Retry on Failure

```python
from src.loops.policies.retry import RetryPolicy

async def flaky_step(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
    if iteration % 3 == 0 and iteration > 0:
        raise ConnectionError("API temporarily unavailable")
    return StepResult.CONTINUE, {**state, "last_ok": iteration}

retry_policy = RetryPolicy(max_retries=3, backoff_base=0.5)
engine = LoopEngine(policies=[retry_policy])
result = await engine.run(flaky_step, {})
```

### Example 3: Budget-Controlled Loop

```python
from src.loops.cost_tracker import LoopCostTracker, BudgetConfig, ModelPricing

tracker = LoopCostTracker(
    budget=BudgetConfig(token_budget=10_000, cost_budget_usd=0.50),
    models=[ModelPricing(model_id="gpt-4o-mini", input_per_million=0.15, output_per_million=0.60)],
)

async def token_heavy_step(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
    # Simulate token usage
    tracker.record_usage(iteration, {"prompt_tokens": 500, "completion_tokens": 200}, "gpt-4o-mini")
    return StepResult.CONTINUE, state

engine = LoopEngine(cost_tracker=tracker)
result = await engine.run(token_heavy_step, {})
print(f"Budget used: {tracker.get_budget_usage()}")
```

### Example 4: Pause and Resume

```python
import asyncio

async def long_step(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
    await asyncio.sleep(0.1)
    return StepResult.CONTINUE, {**state, "iteration": iteration}

engine = LoopEngine(config=LoopConfig(max_iterations=100))

async def run_with_pause():
    # Start loop in background
    task = asyncio.create_task(engine.run(long_step, {}))
    await asyncio.sleep(0.5)  # Let it run for a bit
    engine.pause()  # Request pause after current step
    await asyncio.sleep(0.2)
    engine.resume()  # Resume
    result = await task
    return result
```

### Example 5: Checkpoint and Recovery

```python
from src.loops.checkpoint import CheckpointManager, CheckpointBackend

cm = CheckpointManager(backend=CheckpointBackend.JSON, base_dir="./checkpoints")

async def checkpoint_step(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
    return StepResult.CONTINUE, {**state, "iteration": iteration}

engine = LoopEngine(config=LoopConfig(checkpoint_interval=5), checkpoint_manager=cm)
result = await engine.run(checkpoint_step, {"iteration": 0})

# Simulate crash recovery
latest = await cm.get_latest(loop_id=result.loop_id)
if latest:
    engine2 = LoopEngine(checkpoint_manager=cm)
    result2 = await engine2.run_from_checkpoint(checkpoint_step, latest)
```

### Example 6: Circuit Breaker Protection

```python
from src.loops.policies.circuit import CircuitBreakerPolicy

async def external_api_step(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
    if iteration > 5:
        raise TimeoutError("API is down")
    return StepResult.CONTINUE, state

cb_policy = CircuitBreakerPolicy(failure_threshold=3, recovery_timeout=10.0)
engine = LoopEngine(policies=[cb_policy])
result = await engine.run(external_api_step, {})
```

### Example 7: Debug Loop Template

```python
from src.loops.templates.debug import create_debug_loop

debug_loop = create_debug_loop(
    bug_description="The API returns 500 when user has no profile picture",
    codebase_path="./src",
    model_id="claude-3-5-sonnet",
)

result = await debug_loop.run(
    initial_state={
        "symptoms": ["500 error on GET /api/user/profile"],
        "error_logs": ["NullPointerError at UserService.getAvatar():42"],
    }
)
print(f"Root cause: {result.final_state.get('root_cause')}")
```

### Example 8: Research Loop Template

```python
from src.loops.templates.research import create_research_loop

research = create_research_loop(
    topic="Best practices for async Python in production",
    max_sources=20,
    model_id="gpt-4o",
)

result = await research.run(
    initial_state={
        "query": "async Python production best practices",
        "visited_urls": [],
        "findings": [],
    }
)
print(f"Findings: {len(result.final_state['findings'])}")
```

### Example 9: Parallel Loops

```python
from src.loops.parallel_loops import ParallelLoopManager

async def analysis_a(state, iteration):
    return StepResult.CONTINUE, {**state, "a_done": True}

async def analysis_b(state, iteration):
    return StepResult.CONTINUE, {**state, "b_done": True}

manager = ParallelLoopManager(max_concurrency=2, merge_strategy="merge")
result = await manager.run_parallel([
    {"engine": LoopEngine(), "step_fn": analysis_a, "initial_state": {}},
    {"engine": LoopEngine(), "step_fn": analysis_b, "initial_state": {}},
])
```

### Example 10: Custom Termination Conditions

```python
from src.loops.engine import TerminationCondition

convergence = TerminationCondition(
    name="convergence",
    check_fn=lambda state, i: state.get("score", 0) > 0.98,
    reason="Score converged above 0.98",
)

async def optimization_step(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
    score = state.get("score", 0) + 0.1 * (1 - state.get("score", 0))
    return StepResult.CONTINUE, {**state, "score": score}

engine = LoopEngine(config=LoopConfig(max_iterations=50))
result = await engine.run(optimization_step, {"score": 0.0}, [convergence])
```

### Example 11: Observer-Driven Monitoring

```python
from src.loops.observer import LoopObserver

observer = LoopObserver(enable_metrics=True)

async def monitored_step(state: Dict, iteration: int) -> Tuple[StepResult, Dict]:
    return StepResult.CONTINUE, state

engine = LoopEngine(observer=observer)
result = await engine.run(monitored_step, {}, termination_conditions=[])

metrics = observer.get_metrics()
print(f"Avg step: {metrics.avg_step_duration_ms:.1f}ms")
print(f"Throughput: {metrics.throughput_steps_per_second:.2f} steps/sec")
print(f"Error rate: {metrics.error_rate:.2%}")

# Export for external analysis
timeline_json = observer.export_timeline_json()
```

### Example 12: Fluent Builder API

```python
from src.loops.loop_builder import LoopBuilder

result = await (
    LoopBuilder()
    .with_step_fn(my_step)
    .with_max_iterations(100)
    .with_timeout(300)
    .with_checkpoint_interval(10)
    .with_budget(tokens=50_000, cost_usd=5.0)
    .with_retry(max_retries=3, backoff=1.0)
    .with_circuit_breaker(threshold=5, recovery=30)
    .with_observer(LoopObserver(debug_mode=True))
    .with_initial_state({"counter": 0})
    .build()
    .run()
)
```

### Example 13: State Machine with Custom Guards

```python
from src.loops.state_machine import LoopStateMachine, LoopState, AsyncGuardBuilder

sm = LoopStateMachine()

# Don't allow completion unless at least 30 seconds have elapsed
sm.add_guard(
    LoopState.RUNNING,
    LoopState.COMPLETED,
    AsyncGuardBuilder.min_time_in_state(30.0)
)

# Don't allow more than 10 consecutive errors before force-aborting
sm.add_guard(
    LoopState.ERROR,
    LoopState.RUNNING,
    AsyncGuardBuilder.max_consecutive_errors(10)
)

engine = LoopEngine(state_machine=sm)
```

### Example 14: Event-Driven Loop with Callbacks

```python
from src.loops.engine import LoopEngine, LoopConfig

engine = LoopEngine(config=LoopConfig(emit_events=True))

# Register event callbacks
engine.on("step_end", lambda loop_id, outcome: print(f"Step {outcome.iteration}: {outcome.result.value}"))
engine.on("checkpoint", lambda loop_id, cp_id: print(f"Checkpoint saved: {cp_id}"))
engine.on("budget_alert", lambda loop_id, alert: print(f"Budget alert: {alert.level}"))

result = await engine.run(my_step, {})
```

### Example 15: Full Production Loop

```python
from src.loops.engine import LoopEngine, LoopConfig
from src.loops.checkpoint import CheckpointManager, CheckpointBackend
from src.loops.observer import LoopObserver
from src.loops.cost_tracker import LoopCostTracker, BudgetConfig, ModelPricing
from src.loops.policies.retry import RetryPolicy
from src.loops.policies.circuit import CircuitBreakerPolicy
from src.loops.policies.budget import BudgetPolicy

# Configure all components
config = LoopConfig(
    loop_id="production-refinement",
    max_iterations=200,
    timeout_seconds=1800,
    checkpoint_interval=10,
    step_timeout_seconds=120,
    token_budget=200_000,
    cost_budget_usd=20.0,
    pause_on_error=True,
    auto_checkpoint=True,
    emit_events=True,
)

cp_manager = CheckpointManager(backend=CheckpointBackend.JSON, base_dir="./checkpoints")
observer = LoopObserver(enable_metrics=True)
cost_tracker = LoopCostTracker(
    budget=BudgetConfig(token_budget=200_000, cost_budget_usd=20.0),
    models=[ModelPricing("claude-3-5-sonnet", 3.0, 15.0)],
)

policies = [
    RetryPolicy(max_retries=3, backoff_base=1.0, jitter=True),
    CircuitBreakerPolicy(failure_threshold=5, recovery_timeout=60.0),
    BudgetPolicy(cost_tracker=cost_tracker),
]

# Assemble and run
engine = LoopEngine(
    config=config,
    policies=policies,
    observer=observer,
    cost_tracker=cost_tracker,
    checkpoint_manager=cp_manager,
)

result = await engine.run(my_step, {"iteration": 0})

# Post-run analysis
print(f"Terminated: {result.termination_reason.value}")
print(f"Iterations: {result.total_iterations}")
print(f"Elapsed: {result.total_elapsed_ms:.0f}ms")
print(f"Avg step: {result.avg_step_ms:.1f}ms")
print(f"Errors: {len(result.errors)}")
print(f"Checkpoints: {result.checkpoints_created}")

metrics = observer.get_metrics()
print(f"Throughput: {metrics.throughput_steps_per_second:.2f} steps/sec")
print(f"Error rate: {metrics.error_rate:.2%}")
print(f"Total tokens: {metrics.total_tokens}")
```

---

## Design Principles

1. **Deterministic execution** — Same input state + step function + policies = same sequence of outcomes.

2. **Observable** — Every state transition, step execution, and budget change is emitted as an event. Nothing happens silently.

3. **Resumable** — Checkpoints enable crash recovery and pause/resume without data loss.

4. **Policy-driven** — Budgets, retries, circuit breakers, and custom logic are injected as policies, not hardcoded into the engine.

5. **Async-first** — All I/O operations (checkpointing, observer notifications, policy hooks) are async for non-blocking execution.

6. **Fail-safe** — The engine always transitions to a terminal state. It never hangs indefinitely. Budgets, timeouts, and iteration limits are hard bounds.

7. **Composable** — Loops can be parallelized, nested inside graphs, or orchestrated by higher-level agents. Each loop is a self-contained unit.
