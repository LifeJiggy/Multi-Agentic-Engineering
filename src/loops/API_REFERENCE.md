# Loops API Reference

## Class Diagram

```mermaid
classDiagram
    class LoopEngine {
        +config: LoopConfig
        +loop_id: str
        +iteration: int
        +is_running: bool
        +is_paused: bool
        +run(step_fn, initial_state, termination_conditions) LoopResult
        +run_from_checkpoint(step_fn, checkpoint, termination_conditions) LoopResult
        +pause()
        +resume()
        +request_shutdown()
        +stop() LoopResult
        +add_event_handler(handler)
        +on(event, callback)
        +add_policy(policy)
        +get_step_history() List~StepOutcome~
        +get_current_state() Dict
        +set_state(state)
        +update_state(updates)
        +get_summary() Dict
    }

    class LoopConfig {
        +loop_id: Optional~str~
        +max_iterations: int
        +timeout_seconds: float
        +checkpoint_interval: int
        +step_timeout_seconds: float
        +token_budget: int
        +time_budget_seconds: float
        +pause_on_error: bool
        +auto_checkpoint: bool
        +emit_events: bool
        +debug_mode: bool
    }

    class LoopResult {
        +loop_id: str
        +termination_reason: LoopTerminationReason
        +final_state: Dict
        +total_iterations: int
        +total_elapsed_ms: float
        +step_outcomes: List~StepOutcome~
        +checkpoints_created: int
        +errors: List~str~
        +success: bool
        +avg_step_ms: float
        +to_dict() Dict
    }

    class StepOutcome {
        +iteration: int
        +result: StepResult
        +state: Dict
        +elapsed_ms: float
        +token_usage: Optional~Dict~
        +metadata: Dict
        +error: Optional~str~
        +timestamp: datetime
    }

    class StepResult {
        <<enumeration>>
        CONTINUE
        STOP
        PAUSE
        CHECKPOINT
        ERROR
    }

    class LoopTerminationReason {
        <<enumeration>>
        COMPLETED
        MAX_ITERATIONS
        TIMEOUT
        BUDGET_EXCEEDED
        USER_ABORT
        ERROR
        STEP_CONDITION
    }

    LoopEngine --> LoopConfig
    LoopEngine --> LoopResult
    LoopResult --> LoopTerminationReason
    LoopResult --> StepOutcome
    StepOutcome --> StepResult
```

## LoopEngine

### Constructor

```python
LoopEngine(
    config: Optional[LoopConfig] = None,
    policies: Optional[List[Any]] = None,
    observer: Optional[Any] = None,
    cost_tracker: Optional[Any] = None,
    checkpoint_manager: Optional[Any] = None,
    state_machine: Optional[Any] = None,
)
```

### Methods

#### `run(step_fn, initial_state, termination_conditions) -> LoopResult`

Run the loop with the given step function.

```python
async def my_step(state: Dict[str, Any], iteration: int) -> Tuple[StepResult, Dict[str, Any]]:
    # Do work...
    if done:
        return StepResult.STOP, state
    return StepResult.CONTINUE, state

engine = LoopEngine(config=LoopConfig(max_iterations=10))
result = await engine.run(my_step, initial_state={"counter": 0})
```

**Args:**
- `step_fn: StepFunction` — Async function `(state, iteration) -> (StepResult, new_state)`.
- `initial_state: Optional[Dict[str, Any]]` — Starting state dict.
- `termination_conditions: Optional[List[TerminationCondition]]` — Additional stop conditions.

**Returns:** `LoopResult` with final state, metadata, and termination reason.

#### `run_from_checkpoint(step_fn, checkpoint, termination_conditions) -> LoopResult`

Resume from a previously saved checkpoint.

```python
cp = await checkpoint_manager.get_latest(loop_id="my-loop")
result = await engine.run_from_checkpoint(my_step, cp)
```

#### `pause()`

Request the loop to pause after the current step completes.

#### `resume()`

Resume a paused loop.

#### `request_shutdown()`

Request graceful shutdown. The loop will finish the current step and exit.

#### `stop() -> LoopResult`

Immediately stop the loop and return the current result.

#### `add_event_handler(handler)`

Add a `LoopEventHandler` that receives lifecycle events.

#### `on(event, callback)`

Register a callback for a specific event name via the `SimpleEventHandler`.

#### `add_policy(policy)`

Add a policy to the execution pipeline.

#### `get_step_history() -> List[StepOutcome]`

Return the list of step outcomes from the current run.

#### `get_current_state() -> Dict[str, Any]`

Return a copy of the current loop state.

#### `set_state(state)`

Replace the current loop state entirely.

#### `update_state(updates)`

Merge updates into the current loop state.

#### `get_summary() -> Dict[str, Any]`

Return a summary of the loop's current status.

---

## LoopConfig

```python
@dataclass
class LoopConfig:
    loop_id: Optional[str] = None          # Auto-generated if None
    max_iterations: int = 100              # Maximum steps
    timeout_seconds: float = 600.0         # Total timeout
    checkpoint_interval: int = 5           # Checkpoint every N steps
    step_timeout_seconds: float = 60.0     # Per-step timeout
    token_budget: int = 500000             # Max tokens
    time_budget_seconds: float = 600.0     # Max total time
    pause_on_error: bool = False           # Pause instead of stop on error
    auto_checkpoint: bool = True           # Auto-create checkpoints
    emit_events: bool = True               # Emit lifecycle events
    debug_mode: bool = False               # Verbose logging
```

---

## LoopResult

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
```

**Properties:**
- `success: bool` — `True` if termination reason is `COMPLETED`.
- `avg_step_ms: float` — Average step duration in milliseconds.

---

## LoopStateMachine

```python
class LoopStateMachine(
    initial_state: LoopState = LoopState.IDLE,
    valid_transitions: Optional[Dict[LoopState, Set[LoopState]]] = None,
    enable_history: bool = True,
    max_history: int = 1000,
)
```

### Methods

| Method | Signature | Description |
|--------|-----------|-------------|
| `transition` | `(from_state, to_state, metadata) -> TransitionRecord` | Execute a guarded transition |
| `force_transition` | `(to_state, reason, metadata) -> TransitionRecord` | Bypass guards and validation |
| `can_transition` | `(from_state, to_state) -> bool` | Check if transition is valid |
| `add_guard` | `(from_state, to_state, guard)` | Add a guard function |
| `remove_guard` | `(from_state, to_state, guard_name) -> bool` | Remove a named guard |
| `add_hook` | `(hook: TransitionHook)` | Add before/after hook |
| `remove_hook` | `(hook_name) -> bool` | Remove a named hook |
| `add_listener` | `(listener)` | Add sync transition listener |
| `add_async_listener` | `(listener)` | Add async transition listener |
| `snapshot` | `() -> Dict` | Serialize current state |
| `restore` | `(snapshot: Dict)` | Restore from snapshot |
| `to_json` | `() -> str` | Serialize to JSON string |
| `from_json` | `(json_str: str)` | Restore from JSON string |
| `get_statistics` | `() -> Dict` | Get transition statistics |
| `validate` | `() -> List[str]` | Validate configuration |
| `get_valid_transitions` | `() -> Dict[str, List[str]]` | Get all valid transitions |
| `get_time_in_state` | `(state) -> float` | Total seconds in a state |
| `get_history_since` | `(since) -> List[TransitionRecord]` | Filter history by time |
| `get_transitions_for` | `(state) -> List[TransitionRecord]` | Filter history by state |
| `reset` | `(new_state)` | Reset machine and clear history |

---

## CheckpointManager

```python
class CheckpointManager(
    backend: CheckpointBackend = CheckpointBackend.JSON,
    base_dir: Optional[str] = None,
    db_path: Optional[str] = None,
    auto_prune: bool = True,
    max_checkpoints: int = 50,
    auto_checkpoint_interval: int = 0,
)
```

### Methods

| Method | Signature | Description |
|--------|-----------|-------------|
| `save` | `(loop_id, iteration, state, ...) -> Checkpoint` | Save a checkpoint |
| `load` | `(checkpoint_id) -> Checkpoint` | Load by ID |
| `delete` | `(checkpoint_id) -> bool` | Delete a checkpoint |
| `get_latest` | `(loop_id) -> Optional[Checkpoint]` | Get most recent |
| `get_by_iteration` | `(iteration, loop_id) -> Optional[Checkpoint]` | Get by iteration |
| `list_checkpoints` | `(loop_id, status, limit) -> List[CheckpointMetadata]` | List with filters |
| `prune` | `(keep_count, loop_id) -> int` | Prune old checkpoints |
| `restore` | `(checkpoint) -> Dict` | Restore state from checkpoint |
| `count` | `(loop_id) -> int` | Count checkpoints |
| `total_size` | `(loop_id) -> int` | Total bytes used |
| `get_statistics` | `(loop_id) -> Dict` | Get stats |
| `export_checkpoint` | `(checkpoint_id) -> str` | Export as JSON |
| `import_checkpoint` | `(json_str) -> Checkpoint` | Import from JSON |
| `on_checkpoint` | `(callback)` | Register sync callback |
| `on_checkpoint_async` | `(callback)` | Register async callback |

---

## LoopObserver

```python
class LoopObserver(
    debug_mode: bool = False,
    max_events: int = 10000,
    max_timeline: int = 1000,
    enable_metrics: bool = True,
    event_filter: Optional[EventFilter] = None,
)
```

### Methods

| Method | Signature | Description |
|--------|-----------|-------------|
| `on_step_start` | `(loop_id, iteration, state)` | Record step start |
| `on_step_end` | `(loop_id, outcome)` | Record step end |
| `on_error` | `(loop_id, iteration, error)` | Record error |
| `on_checkpoint` | `(loop_id, checkpoint_id)` | Record checkpoint |
| `on_state_change` | `(loop_id, old_state, new_state)` | Record state change |
| `on_loop_start` | `(loop_id)` | Record loop start |
| `on_loop_end` | `(loop_id, result)` | Record loop end |
| `get_metrics` | `() -> PerformanceMetrics` | Get aggregated metrics |
| `get_metrics_dict` | `() -> Dict` | Get metrics as dict |
| `get_timeline` | `(limit) -> List[StepTimelineEntry]` | Get step timeline |
| `get_events` | `(event_type, loop_id, limit) -> List[LoopEvent]` | Get events |
| `add_tokens` | `(count)` | Record token usage |
| `get_summary` | `() -> Dict` | Full summary |
| `create_child` | `(loop_id) -> ChildLoopObserver` | Create scoped observer |
| `clear` | `()` | Clear all data |
| `export_events_json` | `() -> str` | Export events as JSON |
| `export_timeline_json` | `() -> str` | Export timeline as JSON |

---

## LoopCostTracker

```python
class LoopCostTracker(
    budget: Optional[BudgetConfig] = None,
    models: Optional[List[ModelPricing]] = None,
)
```

### Methods

| Method | Signature | Description |
|--------|-----------|-------------|
| `register_model` | `(model: ModelPricing)` | Register pricing |
| `record_usage` | `(iteration, usage, model_id, metadata) -> StepCost` | Record token usage |
| `record_cost` | `(iteration, cost, category, model_id, metadata) -> StepCost` | Record direct cost |
| `is_over_budget` | `(check_tokens, check_cost, check_time, check_iterations) -> bool` | Check budget |
| `get_budget_usage` | `() -> Dict` | Get usage percentages |
| `get_cost_breakdown` | `() -> Dict` | Detailed cost breakdown |
| `get_token_breakdown` | `() -> Dict` | Detailed token breakdown |
| `estimate_cost` | `(prompt_tokens, completion_tokens, model_id) -> float` | Estimate cost |
| `estimate_remaining_budget` | `() -> Dict` | Remaining budget |
| `get_alerts` | `(level) -> List[BudgetAlert]` | Get alerts |
| `get_cost_per_iteration` | `() -> float` | Average cost/iteration |
| `project_total_cost` | `(estimated_iterations) -> float` | Project total cost |
| `start` | `()` | Record start time |
| `reset` | `()` | Clear all data |
| `snapshot` | `() -> Dict` | Serialize state |
| `export_json` | `() -> str` | Export as JSON |

---

## Policy Configuration

### BudgetPolicy

```python
from src.loops.policies.budget import BudgetPolicy

policy = BudgetPolicy(cost_tracker=tracker)
engine.add_policy(policy)
```

Intercepts `step_pre` to check budgets, and `error` to track error costs.

### RetryPolicy

```python
from src.loops.policies.retry import RetryPolicy

policy = RetryPolicy(max_retries=3, backoff_base=1.0)
engine.add_policy(policy)
```

Intercepts `error` to decide whether to retry.

### CircuitBreakerPolicy

```python
from src.loops.policies.circuit import CircuitBreakerPolicy

policy = CircuitBreakerPolicy(failure_threshold=5, recovery_timeout=30.0)
engine.add_policy(policy)
```

Intercepts `step_post` and `error` to track failures and open the circuit when threshold is reached.

---

## Observer Interface

The observer interface (`LoopEventHandler`) defines the contract:

```python
class LoopEventHandler(Protocol):
    async def on_step_start(self, loop_id: str, iteration: int, state: Dict[str, Any]) -> None: ...
    async def on_step_end(self, loop_id: str, outcome: StepOutcome) -> None: ...
    async def on_checkpoint(self, loop_id: str, checkpoint_id: str) -> None: ...
    async def on_error(self, loop_id: str, iteration: int, error: Exception) -> None: ...
    async def on_state_change(self, loop_id: str, old_state: str, new_state: str) -> None: ...
    async def on_loop_start(self, loop_id: str) -> None: ...
    async def on_loop_end(self, loop_id: str, result: LoopResult) -> None: ...
```

### EventFilter

```python
from src.loops.observer import EventFilter, EventType, EventSeverity

event_filter = EventFilter(
    event_types={EventType.STEP_END, EventType.STEP_ERROR},
    min_severity=EventSeverity.WARNING,
    loop_ids={"loop-1", "loop-2"},
    exclude_types={EventType.CUSTOM},
)
observer = LoopObserver(event_filter=event_filter)
```

---

## Convenience Functions

### `run_simple_loop`

```python
result = await run_simple_loop(
    step_fn=my_step,
    initial_state={"x": 0},
    max_iterations=50,
    timeout_seconds=300.0,
)
```

### `run_with_retry`

```python
result = await run_with_retry(
    step_fn=my_step,
    initial_state={},
    max_iterations=100,
    max_retries=3,
    retry_delay=1.0,
)
```

### `create_loop_factory`

```python
factory = create_loop_factory(
    policies=[budget_policy, retry_policy],
    observer=observer,
    cost_tracker=tracker,
    checkpoint_manager=cp_manager,
)

engine = factory(max_iterations=50, timeout_seconds=300.0)
result = await engine.run(my_step, {})
```
