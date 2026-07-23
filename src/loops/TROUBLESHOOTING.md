# Troubleshooting Guide

## Decision Tree: Common Issues

```mermaid
flowchart TD
    START[Loop not working] --> Q1{Does it start at all?}
    Q1 -->|No| Q2{StateMachineError?}
    Q2 -->|Yes| FIX1[Check from_state matches current state]
    Q2 -->|No| FIX2[Verify step_fn is async and accepts state, iteration]
    Q1 -->|Yes| Q3{Stuck in a loop?}
    Q3 -->|Yes| Q4{step_fn returns CONTINUE?}
    Q4 -->|Yes| FIX3[Return STOP when done, check termination logic]
    Q4 -->|No| FIX5[Check if pause/resume is being called]
    Q3 -->|No| Q5{Exits immediately?}
    Q5 -->|Yes| Q6{max_iterations=0?}
    Q6 -->|Yes| FIX4[Set max_iterations > 0]
    Q6 -->|No| Q7{timeout_seconds too short?}
    Q7 -->|Yes| FIX6[Increase timeout_seconds]
    Q7 -->|No| FIX7[Check termination_conditions]
    Q5 -->|No| Q8{Errors on each step?}
    Q8 -->|Yes| Q9{TimeoutError?}
    Q9 -->|Yes| FIX8[Increase step_timeout_seconds or optimize step_fn]
    Q9 -->|No| Q10{Budget exceeded?}
    Q10 -->|Yes| FIX9[Increase token_budget or reduce step token usage]
    Q10 -->|No| FIX10[Check step_fn exception, enable debug_mode]
    Q8 -->|No| Q11{Checkpoints failing?}
    Q11 -->|Yes| FIX11[Check storage permissions, verify base_dir]
    Q11 -->|No| Q12{Observer not receiving events?}
    Q12 -->|Yes| FIX12[Check emit_events=True, verify observer attachment]
    Q12 -->|No| FIX13[Review state machine guards and hooks]
```

## Debugging Workflow

### Step 1: Enable Debug Mode

```python
from src.loops.engine import LoopEngine, LoopConfig

config = LoopConfig(
    debug_mode=True,
    emit_events=True,
)
engine = LoopEngine(config=config)
```

Debug mode enables verbose logging for every step, transition, and event.

### Step 2: Attach Observer

```python
from src.loops.observer import LoopObserver

observer = LoopObserver(debug_mode=True)
engine = LoopEngine(config=config, observer=observer)

# After run
print(observer.get_summary())
print(observer.get_timeline_dicts(limit=20))
```

### Step 3: Check State Machine

```python
stats = engine._state_machine.get_statistics()
print(f"Current state: {stats['current_state']}")
print(f"Total transitions: {stats['total_transitions']}")
print(f"Guard blocks: {stats['guard_blocks']}")
print(f"Time in states: {stats['time_in_states']}")
```

### Step 4: Review Step History

```python
for outcome in engine.get_step_history():
    print(f"Step {outcome.iteration}: {outcome.result.value} "
          f"({outcome.elapsed_ms:.1f}ms)"
          f"{f' ERROR: {outcome.error}' if outcome.error else ''}")
```

### Step 5: Check Budget Status

```python
if engine._cost_tracker:
    usage = engine._cost_tracker.get_budget_usage()
    for category, data in usage.items():
        print(f"{category}: {data['percent']}% used ({data['used']}/{data['budget']})")
```

---

## Performance Profiling

```mermaid
flowchart TD
    subgraph Profiling
        A[Start timing] --> B[Run loop with observer]
        B --> C[Collect metrics]
        C --> D{Analyze}
    end

    subgraph Analysis
        D --> E[Avg step duration]
        D --> F[P50/P90/P99 latencies]
        D --> G[Throughput steps/sec]
        D --> H[Error rate]
        D --> I[Token usage per step]
    end

    subgraph Optimization
        E --> J{Slow steps?}
        J -->|yes| K[Profile step_fn internals]
        J -->|no| L[Loop overhead is fine]
        F --> M{High P99?}
        M -->|yes| N[Investigate outlier iterations]
        M -->|no| O[Consistent performance]
        G --> P{Low throughput?}
        P -->|yes| Q[Check async/await, reduce I/O]
        P -->|no| R[Good throughput]
    end
```

### Quick Profile

```python
import time
from src.loops.engine import LoopEngine, LoopConfig
from src.loops.observer import LoopObserver

observer = LoopObserver(enable_metrics=True)
engine = LoopEngine(
    config=LoopConfig(max_iterations=100, debug_mode=True),
    observer=observer,
)

result = await engine.run(my_step, {})

# Performance summary
metrics = observer.get_metrics()
print(f"Avg step: {metrics.avg_step_duration_ms:.1f}ms")
print(f"P50: {metrics.p50_duration_ms:.1f}ms")
print(f"P90: {metrics.p90_duration_ms:.1f}ms")
print(f"P99: {metrics.p99_duration_ms:.1f}ms")
print(f"Throughput: {metrics.throughput_steps_per_second:.2f} steps/sec")
print(f"Error rate: {metrics.error_rate:.2%}")
print(f"Total tokens: {metrics.total_tokens}")
```

### Identifying Slow Steps

```python
# Get the slowest steps from the timeline
timeline = observer.get_timeline(limit=100)
timeline.sort(key=lambda e: e.duration_ms or 0, reverse=True)

for entry in timeline[:10]:
    print(f"Step {entry.iteration}: {entry.duration_ms:.1f}ms - {entry.status}")
```

---

## Cost Optimization

```mermaid
flowchart TD
    A[High cost per iteration] --> B{Which token type?}
    B -->|Input tokens high| C[Prompt is too long]
    C --> C1[Trim context window]
    C --> C2[Use prompt caching]
    C --> C3[Reduce conversation history]
    B -->|Output tokens high| D[Model generates too much]
    D --> D1[Add output token limit]
    D --> D2[Use shorter instructions]
    D --> D3[Switch to cheaper model]
    B -->|Both high| E[Model too powerful for task]
    E --> E1[Downgrade model]
    E --> E2[Batch similar requests]

    F[Cost exceeds budget] --> G{Which budget?}
    G -->|Token budget| H[Increase token_budget or reduce usage]
    G -->|Cost budget| I[Switch to cheaper model]
    G -->|Time budget| J[Optimize step_fn performance]
    G -->|Iteration budget| K[Increase iteration_budget]
```

### Cost Analysis

```python
cost_tracker = engine._cost_tracker
if cost_tracker:
    breakdown = cost_tracker.get_cost_breakdown()
    print(f"Total cost: ${breakdown['total_cost_usd']:.4f}")
    print(f"By model: {breakdown['by_model']}")

    token_breakdown = cost_tracker.get_token_breakdown()
    print(f"Avg tokens/iteration: {token_breakdown['avg_per_iteration']}")
    print(f"By model: {token_breakdown['by_model']}")

    # Project future cost
    estimated = cost_tracker.project_total_cost(estimated_iterations=200)
    print(f"Projected total (200 iterations): ${estimated:.4f}")
```

### Budget Alerts

```python
from src.loops.cost_tracker import BudgetAlertLevel

# Register alert handler
def on_budget_alert(alert):
    print(f"ALERT [{alert.level.value}]: {alert.message}")
    print(f"  Usage: {alert.usage_percent:.1f}% ({alert.current_usage}/{alert.budget_limit})")

cost_tracker.on_alert(on_budget_alert)

# Check remaining budget
remaining = cost_tracker.estimate_remaining_budget()
print(f"Tokens remaining: {remaining['tokens_remaining']}")
print(f"Cost remaining: ${remaining['cost_remaining']:.4f}")
```

---

## Common Error Messages

### "Cannot transition: expected X, current state is Y"

The engine expected the state machine to be in state X, but it's in state Y.

**Fix:** Check for race conditions. If you called `pause()` or `resume()` externally, the state may have changed. Use `sm.can_transition()` before calling `transition()`.

### "Invalid transition: X -> Y"

The transition from X to Y is not in the allow-list.

**Fix:** Check `sm.get_valid_transitions()` to see allowed targets. If you need a custom transition, modify `valid_transitions` in the constructor.

### "Guard blocked transition X -> Y"

A guard function returned `False`.

**Fix:** Check the guard's logic. The `TransitionRecord` in history contains `guard_results` with details.

### "Step timeout exceeded"

The step function took longer than `step_timeout_seconds`.

**Fix:** Increase `step_timeout_seconds` in `LoopConfig`, or optimize the step function.

### "Checkpoint creation failed"

Storage backend error.

**Fix:** Verify `base_dir` exists and is writable. For SQLite, check `db_path` permissions.

### "Token budget exceeded"

The cost tracker reported budget exceeded.

**Fix:** Increase `token_budget` in `BudgetConfig`, or reduce token usage per step.

---

## Logging Configuration

```python
import logging

# Enable debug logging for the loops module
logging.basicConfig(level=logging.DEBUG)
logging.getLogger("src.loops").setLevel(logging.DEBUG)

# Or specific components
logging.getLogger("src.loops.engine").setLevel(logging.DEBUG)
logging.getLogger("src.loops.state_machine").setLevel(logging.DEBUG)
logging.getLogger("src.loops.checkpoint").setLevel(logging.DEBUG)
```

---

## Recovery from Crash

```mermaid
flowchart TD
    A[Process crashed] --> B[Restart application]
    B --> C[Initialize CheckpointManager]
    C --> D[Get latest checkpoint]
    D --> E{Checkpoint found?}
    E -->|Yes| F[Restore state from checkpoint]
    F --> G[Create new LoopEngine]
    G --> H[Run from checkpoint]
    H --> I[Loop continues from last checkpoint]
    E -->|No| J[Start fresh]
    J --> K[Run with initial state]
```

```python
from src.loops.checkpoint import CheckpointManager, CheckpointBackend

# After crash
cp_manager = CheckpointManager(
    backend=CheckpointBackend.JSON,
    base_dir="./checkpoints",
)

# Find where we left off
latest = await cp_manager.get_latest(loop_id="my-loop")
if latest:
    print(f"Resuming from iteration {latest.iteration}")
    engine = LoopEngine(config=LoopConfig(max_iterations=200))
    result = await engine.run_from_checkpoint(my_step, latest)
else:
    print("No checkpoint found, starting fresh")
    engine = LoopEngine(config=LoopConfig(max_iterations=200))
    result = await engine.run(my_step, {"counter": 0})
```

---

## Checklist: Before Running a Loop

| Check | Item |
|-------|------|
| 1 | `step_fn` is async and accepts `(state, iteration)` |
| 2 | `step_fn` returns `(StepResult, new_state)` |
| 3 | `max_iterations` is set appropriately |
| 4 | `timeout_seconds` accounts for expected execution time |
| 5 | `step_timeout_seconds` is generous enough for slow steps |
| 6 | Budget limits match your requirements |
| 7 | Checkpoint manager is configured if persistence is needed |
| 8 | Observer is attached if monitoring is required |
| 9 | State machine guards don't block intended transitions |
| 10 | Policies are registered in the correct order |
