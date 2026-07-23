# State Machine Guide

## Overview

`LoopStateMachine` enforces valid lifecycle transitions for loops in the Multi-Agent Engineering System. It validates every transition against an allow-list, runs guard functions that can approve or block transitions, fires hooks before and after state changes, and maintains a full transition history for auditing.

## State Definitions

The machine recognizes seven states:

| State | Description |
|-------|-------------|
| `idle` | Initial state. Loop is created but not running. |
| `running` | Loop is actively executing steps. |
| `paused` | Loop is temporarily suspended. Can resume. |
| `checkpointing` | Loop is saving its state to durable storage. |
| `error` | Loop encountered an error. Can retry or abort. |
| `completed` | Loop finished successfully. Terminal state. |
| `aborted` | Loop was forcefully stopped. Terminal state. |

## State Diagram

```mermaid
stateDiagram-v2
    [*] --> idle

    state idle {
        [*] --> waiting
        waiting : Waiting for start()
        waiting --> [*]
    }

    state running {
        [*] --> stepping
        stepping : Executing step_fn
        stepping --> [*]
    }

    state paused {
        [*] --> suspended
        suspended : Awaiting resume()
        suspended --> [*]
    }

    state checkpointing {
        [*] --> saving
        saving : Persisting state
        saving --> [*]
    }

    state error {
        [*] --> fault
        fault : Error state
        fault --> [*]
    }

    state completed {
        [*] --> finished
        finished : Terminal
        finished --> [*]
    }

    state aborted {
        [*] --> cancelled
        cancelled : Terminal
        cancelled --> [*]
    }

    idle --> running : start
    idle --> aborted : abort

    running --> paused : pause
    running --> checkpointing : checkpoint
    running --> error : error
    running --> completed : done
    running --> aborted : abort

    paused --> running : resume
    paused --> aborted : abort

    checkpointing --> running : saved
    checkpointing --> error : save failed
    checkpointing --> aborted : abort

    error --> running : retry
    error --> idle : reset
    error --> aborted : abort

    completed --> idle : reset
    aborted --> idle : reset
```

## Transition Rules

### Allow-List

Every transition must be in the configured allow-list. The default configuration:

```mermaid
flowchart LR
    IDLE -->|start| RUNNING
    IDLE -->|abort| ABORTED

    RUNNING -->|pause| PAUSED
    RUNNING -->|checkpoint| CHECKPOINTING
    RUNNING -->|error| ERROR
    RUNNING -->|done| COMPLETED
    RUNNING -->|abort| ABORTED

    PAUSED -->|resume| RUNNING
    PAUSED -->|abort| ABORTED
    PAUSED -->|error| ERROR

    CHECKPOINTING -->|saved| RUNNING
    CHECKPOINTING -->|save_failed| ERROR
    CHECKPOINTING -->|abort| ABORTED

    ERROR -->|retry| RUNNING
    ERROR -->|reset| IDLE
    ERROR -->|abort| ABORTED

    COMPLETED -->|reset| IDLE
    ABORTED -->|reset| IDLE
```

### Invalid Transitions

Attempting an invalid transition raises `InvalidTransitionError`:

```python
from src.loops.state_machine import LoopStateMachine, LoopState, InvalidTransitionError

sm = LoopStateMachine()
# Can't go directly from idle to completed
try:
    await sm.transition(LoopState.IDLE, LoopState.COMPLETED)
except InvalidTransitionError as e:
    print(e)  # "Invalid transition: idle -> completed. Valid targets: ['running', 'aborted']"
```

### State Mismatch

If the expected `from_state` doesn't match the current state, `StateMachineError` is raised:

```python
sm = LoopStateMachine()
# Current state is idle, but we say "from running"
try:
    await sm.transition(LoopState.RUNNING, LoopState.PAUSED)
except StateMachineError as e:
    print(e)  # "Cannot transition: expected running, current state is idle"
```

## Guard Functions

Guards are async functions that can approve or block a transition. They run after validation but before the state change.

```mermaid
flowchart TD
    A[transition called] --> B[Validate from_state matches current]
    B -->|mismatch| C[StateMachineError]
    B -->|match| D[Check allow-list]
    D -->|invalid| E[InvalidTransitionError]
    D -->|valid| F[Run guards in priority order]
    F --> G{All guards approve?}
    G -->|no| H[GuardBlockedError]
    G -->|yes| I[Run before-hooks]
    I --> J[Update state]
    J --> K[Record transition]
    K --> L[Run after-hooks]
    L --> M[Notify listeners]
```

### Adding Guards

```python
from src.loops.state_machine import LoopStateMachine, LoopState, GuardFunction

sm = LoopStateMachine()

# Guard that blocks if loop has been running less than 10 seconds
async def min_runtime(from_state, to_state, context):
    from datetime import datetime
    entered_at = context.get("state_entered_at")
    if entered_at is None:
        return True
    elapsed = (datetime.utcnow() - entered_at).total_seconds()
    return elapsed >= 10.0

sm.add_guard(
    from_state=LoopState.RUNNING,
    to_state=LoopState.COMPLETED,
    guard=GuardFunction(
        name="min_runtime",
        func=min_runtime,
        priority=10,
        description="Require at least 10s runtime",
    ),
)
```

### Built-in Guard Builders

`AsyncGuardBuilder` provides factory methods for common guard patterns:

```python
from src.loops.state_machine import AsyncGuardBuilder, LoopState

sm = LoopStateMachine()

# Block transition if loop hasn't been in current state for N seconds
sm.add_guard(
    LoopState.RUNNING, LoopState.COMPLETED,
    AsyncGuardBuilder.min_time_in_state(30.0)
)

# Block transition after N consecutive errors
sm.add_guard(
    LoopState.RUNNING, LoopState.ERROR,
    AsyncGuardBuilder.max_consecutive_errors(5)
)

# Require specific metadata keys in transition context
sm.add_guard(
    LoopState.IDLE, LoopState.RUNNING,
    AsyncGuardBuilder.require_metadata_keys("loop_id", "config")
)

# Custom guard
sm.add_guard(
    LoopState.RUNNING, LoopState.COMPLETED,
    AsyncGuardBuilder.custom(
        name="require_results",
        func=my_guard_fn,
        priority=5,
    ),
)
```

### Guard Execution Order

Guards are sorted by `priority` (descending). If any guard returns `False`, the transition is blocked immediately and remaining guards are skipped.

```mermaid
flowchart LR
    G1[Guard Priority=10] -->|pass| G2[Guard Priority=5]
    G2 -->|pass| G3[Guard Priority=0]
    G2 -->|block| STOP[Blocked]
    G3 -->|pass| PROCEED[Transition executes]
    G3 -->|block| STOP
```

## Transition Hooks

Hooks run before or after transitions. They are async functions that receive the old and new states plus context.

```python
from src.loops.state_machine import LoopStateMachine, LoopState, TransitionHook

sm = LoopStateMachine()

async def log_transition(from_state, to_state, context):
    print(f"Transitioning: {from_state.value} -> {to_state.value}")

sm.add_hook(TransitionHook(
    name="logger",
    func=log_transition,
    phase="after",  # "before" or "after"
    priority=0,
))
```

```mermaid
flowchart TD
    A[transition called] --> B[Run guards]
    B -->|approved| C[Run before-hooks]
    C --> D[Update state]
    D --> E[Record transition]
    E --> F[Run after-hooks]
    F --> G[Notify listeners]
```

**Hook phases:**
- `before`: Runs after guards pass, before state changes. Use for logging, metrics setup.
- `after`: Runs after state changes. Use for cleanup, notifications, persistence.

## Transition History

Every transition attempt is recorded in the history, including failed ones:

```python
sm = LoopStateMachine()
await sm.transition(LoopState.IDLE, LoopState.RUNNING)

# Query history
for record in sm.history:
    print(f"{record.from_state.value} -> {record.to_state.value} at {record.timestamp}")

# Get transitions involving a specific state
running_transitions = sm.get_transitions_for(LoopState.RUNNING)

# Get transitions since a specific time
from datetime import datetime, timedelta
recent = sm.get_history_since(datetime.utcnow() - timedelta(hours=1))
```

### TransitionRecord Fields

| Field | Type | Description |
|-------|------|-------------|
| `transition_id` | str | Unique 12-char hex ID |
| `from_state` | LoopState | Source state |
| `to_state` | LoopState | Target state |
| `timestamp` | datetime | When the transition occurred |
| `guard_results` | List[Dict] | Results from each guard |
| `metadata` | Dict | Custom metadata |
| `error` | Optional[str] | Error message if failed |
| `duration_ms` | float | Time taken for the transition |

## Serialization

### Snapshot / Restore

```python
sm = LoopStateMachine()
await sm.transition(LoopState.IDLE, LoopState.RUNNING)
await sm.transition(LoopState.RUNNING, LoopState.PAUSED)

# Create snapshot
snapshot = sm.snapshot()
print(snapshot["current_state"])  # "paused"

# Save to JSON
json_str = sm.to_json()

# Restore
sm2 = LoopStateMachine()
sm2.from_json(json_str)
assert sm2.current_state == LoopState.PAUSED
```

### Snapshot Structure

```json
{
  "current_state": "paused",
  "history": [
    {
      "transition_id": "a1b2c3d4e5f6",
      "from_state": "idle",
      "to_state": "running",
      "timestamp": "2025-01-15T10:30:00",
      "guard_results": [],
      "metadata": {},
      "error": null,
      "duration_ms": 0.5
    }
  ],
  "time_in_states": {
    "idle": 120.5,
    "running": 300.2,
    "paused": 0
  },
  "state_entry_data": {
    "running": {},
    "paused": {}
  },
  "valid_transitions": {
    "idle": ["running", "aborted"],
    "running": ["paused", "checkpointing", "error", "completed", "aborted"]
  },
  "snapshot_time": "2025-01-15T11:00:00"
}
```

## Statistics and Metrics

```python
sm = LoopStateMachine()
# ... run some transitions ...
stats = sm.get_statistics()

print(f"Total transitions: {stats['total_transitions']}")
print(f"Guard blocks: {stats['guard_blocks']}")
print(f"Avg duration: {stats['average_duration_ms']}ms")
print(f"Time in states: {stats['time_in_states']}")
print(f"States visited: {stats['unique_states_visited']}")
```

```mermaid
flowchart LR
    subgraph Statistics
        TT[total_transitions]
        TB[guard_blocks]
        AD[average_duration_ms]
        TS[time_in_states]
        US[unique_states_visited]
        TC[transition_counts]
    end

    subgraph Output
        REPORT[get_statistics Dict]
    end

    TT --> REPORT
    TB --> REPORT
    AD --> REPORT
    TS --> REPORT
    US --> REPORT
    TC --> REPORT
```

## Force Transitions

Bypass all guards and validation for emergency situations:

```python
sm = LoopStateMachine()
await sm.force_transition(
    LoopState.ERROR,
    reason="Emergency shutdown",
    metadata={"triggered_by": "operator"}
)
```

**Warning:** `force_transition` skips all safety checks. Use only when the normal transition paths are blocked and you need to recover the machine.

## Custom Transition Graphs

Override the default transitions for specialized use cases:

```python
from src.loops.state_machine import LoopStateMachine, LoopState

# Allow direct completion from idle (for instant-complete loops)
custom = {
    LoopState.IDLE: {LoopState.RUNNING, LoopState.COMPLETED, LoopState.ABORTED},
    LoopState.RUNNING: {LoopState.PAUSED, LoopState.CHECKPOINTING, LoopState.ERROR, LoopState.COMPLETED, LoopState.ABORTED},
    LoopState.PAUSED: {LoopState.RUNNING, LoopState.ABORTED, LoopState.ERROR},
    LoopState.CHECKPOINTING: {LoopState.RUNNING, LoopState.ERROR, LoopState.ABORTED},
    LoopState.ERROR: {LoopState.RUNNING, LoopState.ABORTED, LoopState.IDLE},
    LoopState.COMPLETED: {LoopState.IDLE},
    LoopState.ABORTED: {LoopState.IDLE},
}

sm = LoopStateMachine(valid_transitions=custom)
assert sm.can_transition(LoopState.IDLE, LoopState.COMPLETED)
```

## Validation

```python
sm = LoopStateMachine()
issues = sm.validate()
# Returns list of issues, e.g.:
# ["States never visited: ['checkpointing', 'error']"]
```

**Validation checks:**
- Unknown source or target states in transitions.
- States that have never been visited (after at least one transition).

## Error Handling

| Exception | When |
|-----------|------|
| `StateMachineError` | `from_state` doesn't match current state |
| `InvalidTransitionError` | Transition not in allow-list |
| `GuardBlockedError` | Guard function returned `False` |

All three inherit from `StateMachineError`. Catch the base class for generic handling.
