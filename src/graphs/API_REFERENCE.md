# Graphs API Reference

## Class Hierarchy

```mermaid
classDiagram
    class GraphEngine {
        +GraphConfig config
        +int node_count
        +bool is_empty
        +List execution_trace
        +GraphExecutionResult execution_result
        +add_node(node_id, executor, **kwargs) GraphNode
        +remove_node(node_id) void
        +add_edge(source_id, target_id) void
        +remove_edge(source_id, target_id) void
        +get_node(node_id) GraphNode
        +get_all_nodes() Dict
        +get_root_nodes() List~str~
        +get_leaf_nodes() List~str~
        +get_downstream(node_id) Set~str~
        +get_upstream(node_id) Set~str~
        +topological_sort() List~str~
        +get_execution_levels() List~List~str~~
        +validate() List~str~
        +execute(input_data, **kwargs) GraphExecutionResult
        +execute_node(node_id, input_data) NodeExecutionRecord
        +subgraph(node_ids) GraphEngine
        +clone() GraphEngine
        +reset() void
        +cancel() void
        +on_event(handler) void
        +to_dict() Dict
    }

    class GraphNode {
        +str node_id
        +Callable executor
        +GraphNodeStatus status
        +List~str~ edges_out
        +List~str~ edges_in
        +Dict metadata
        +List~str~ tags
        +add_edge_out(target) void
        +add_edge_in(source) void
        +remove_edge_out(target) void
        +remove_edge_in(source) void
        +reset() void
    }

    class GraphDSLParser {
        +str base_dir
        +parse_string(content, format) DSLGraphDefinition
        +parse_file(file_path) DSLGraphDefinition
        +parse_dict(data) DSLGraphDefinition
        +to_yaml(graph_def) str
        +to_json(graph_def) str
        +from_yaml_string(content) DSLGraphDefinition$
        +from_json_string(content) DSLGraphDefinition$
        +from_file(file_path) DSLGraphDefinition$
    }

    class GraphValidator {
        +bool strict
        +int rule_count
        +add_rule(rule) void
        +remove_rule(rule_id) bool
        +validate(graph_data, **kwargs) ValidationResult
        +validate_nodes_only(nodes) ValidationResult
        +validate_edges_only(nodes, edges) ValidationResult
        +detect_cycles(nodes, edges) List~List~str~~
        +find_reachable(nodes, edges, start) Set~str~
        +find_isolated_nodes(nodes, edges) List~str~
        +find_orphan_nodes(nodes, edges) List~str~
        +find_dead_end_nodes(nodes, edges) List~str~
        +compute_node_depths(nodes, edges) Dict
    }

    class ParallelExecutor {
        +ExecutorState state
        +int max_concurrency
        +int active_task_count
        +int available_slots
        +execute_batch(tasks, **kwargs) BatchResult
        +execute_with_barriers(stages, **kwargs) BatchResult
        +execute_map(func, items, **kwargs) List
        +execute_reduce(func, items, initial) Any
        +execute_map_reduce(map_fn, reduce_fn, items, **kwargs) Any
        +pause() void
        +resume() void
        +cancel_all() void
        +on_event(handler) void
    }

    class ConditionalRouter {
        +str name
        +int rule_count
        +bool has_default
        +List route_history
        +add_rule(rule) void
        +remove_rule(rule_id) bool
        +add_default(node_id, action) void
        +route(context) RoutingResult
        +route_async(context) RoutingResult
        +evaluate_expression(expr, context) Any
        +add_condition_rule(**kwargs) RouteRule
        +add_multi_condition_rule(**kwargs) RouteRule
        +reset() void
        +to_dict() Dict
    }

    class GraphState {
        +bool initialized
        +Set global_keys
        +Set node_ids
        +int change_count
        +int snapshot_count
        +initialize(initial_state) void
        +register_node(node_id) void
        +get_global(key, default) Any
        +set_global(key, value) void
        +get_node(node_id, key, default) Any
        +set_node(node_id, key, value) void
        +get_edge(source, target, key) Any
        +set_edge(source, target, key, value) void
        +create_snapshot(label) StateSnapshot
        +restore_snapshot(snapshot) void
        +get_change_log(**kwargs) List~StateChange~
        +reset() void
        +to_dict() Dict
    }

    GraphEngine --> GraphNode
    GraphEngine --> GraphState
    GraphEngine --> ParallelExecutor
    GraphEngine --> ConditionalRouter
```

## GraphEngine

### Constructor

```python
GraphEngine(
    config: Optional[GraphConfig] = None,
    *,
    execution_mode: ExecutionMode = ExecutionMode.PARALLEL,
    default_retry_policy: RetryPolicy = RetryPolicy.NONE,
    default_max_retries: int = 3,
    default_retry_delay: float = 1.0,
)
```

### Method Signatures

#### `add_node(node_id, executor, **kwargs) -> GraphNode`

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `node_id` | `str` | required | Unique node identifier |
| `executor` | `Callable` | required | Async or sync callable |
| `metadata` | `Dict[str, Any]` | `None` | Arbitrary metadata |
| `timeout_seconds` | `Optional[float]` | `None` | Per-node timeout override |
| `retry_policy` | `Optional[RetryPolicy]` | `None` | Retry policy override |
| `max_retries` | `Optional[int]` | `None` | Max retry attempts |
| `retry_delay_seconds` | `Optional[float]` | `None` | Delay between retries |
| `tags` | `Optional[List[str]]` | `None` | Categorization tags |

**Raises**: `ValueError` if node ID already exists.

#### `add_edge(source_id, target_id) -> None`

**Raises**: `KeyError` if either node doesn't exist. `ValueError` if the edge would create a cycle.

#### `execute(input_data, *, execution_mode) -> GraphExecutionResult`

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `input_data` | `Optional[Dict[str, Any]]` | `None` | Initial data for root nodes |
| `execution_mode` | `Optional[ExecutionMode]` | `None` | Override execution mode |

**Returns**: `GraphExecutionResult` with outputs, timing, errors.

#### `subgraph(node_ids) -> GraphEngine`

Extract a subgraph containing only the specified nodes and their internal edges.

#### `clone() -> GraphEngine`

Deep copy of the graph with same structure and configuration.

### Enums

#### ExecutionMode

| Value | Description |
|-------|-------------|
| `SEQUENTIAL` | One node at a time in topological order |
| `PARALLEL` | Independent nodes at each level run concurrently |
| `ADAPTIVE` | Auto-selects based on graph structure |

#### RetryPolicy

| Value | Description |
|-------|-------------|
| `NONE` | No retries |
| `FIXED` | Fixed delay between retries |
| `EXPONENTIAL` | Exponential backoff (delay * 2^attempt) |
| `LINEAR` | Linear backoff (delay * (attempt + 1)) |

### Data Classes

#### GraphExecutionResult

```python
@dataclass
class GraphExecutionResult:
    graph_id: str
    success: bool
    output_data: Dict[str, Any]
    node_records: Dict[str, NodeExecutionRecord]
    total_duration_ms: float
    total_nodes_executed: int
    total_retries: int
    errors: List[str]
    execution_order: List[str]
```

#### NodeExecutionRecord

```python
@dataclass
class NodeExecutionRecord:
    node_id: str
    status: GraphNodeStatus
    start_time: Optional[float]
    end_time: Optional[float]
    duration_ms: Optional[float]
    input_data: Dict[str, Any]
    output_data: Dict[str, Any]
    error: Optional[str]
    retry_count: int
    timeout_triggered: bool
```

### Exceptions

| Exception | Description |
|-----------|-------------|
| `DAGValidationError` | Graph structure is invalid (cycles, missing nodes) |
| `NodeTimeoutError` | Node exceeded its timeout. Has `node_id`, `timeout_seconds` |
| `GraphTimeoutError` | Entire graph exceeded timeout. Has `graph_id`, `timeout_seconds` |

---

## GraphDSLParser

### Constructor

```python
GraphDSLParser(
    base_dir: Optional[str] = None,
    *,
    strict: bool = True,
    allow_unknown_types: bool = False,
)
```

### Methods

| Method | Returns | Description |
|--------|---------|-------------|
| `parse_string(content, format="yaml")` | `DSLGraphDefinition` | Parse from string |
| `parse_file(file_path)` | `DSLGraphDefinition` | Parse from file |
| `parse_dict(data)` | `DSLGraphDefinition` | Parse from dict |
| `to_yaml(graph_def)` | `str` | Serialize to YAML |
| `to_json(graph_def, indent=2)` | `str` | Serialize to JSON |

### Class Methods

| Method | Description |
|--------|-------------|
| `GraphDSLParser.from_yaml_string(content, **kwargs)` | Convenience parser |
| `GraphDSLParser.from_json_string(content, **kwargs)` | Convenience parser |
| `GraphDSLParser.from_file(file_path, **kwargs)` | Convenience parser |

### Data Classes

#### DSLGraphDefinition

| Field | Type | Description |
|-------|------|-------------|
| `graph_id` | `str` | Unique graph identifier |
| `name` | `str` | Human-readable name |
| `description` | `str` | Graph description |
| `version` | `str` | Version string |
| `nodes` | `Dict[str, DSLNodeDefinition]` | Node definitions |
| `edges` | `List[DSLEdgeDefinition]` | Edge definitions |
| `variables` | `Dict[str, Any]` | Template variables |
| `imports` | `List[str]` | Import paths |
| `metadata` | `Dict[str, Any]` | Arbitrary metadata |
| `config` | `Dict[str, Any]` | Graph configuration |

#### DSLNodeDefinition

| Field | Type | Description |
|-------|------|-------------|
| `node_id` | `str` | Node identifier |
| `node_type` | `str` | Node type (agent, tool, etc.) |
| `executor` | `Optional[str]` | Executor name/path |
| `parameters` | `Dict[str, Any]` | Node parameters |
| `timeout_seconds` | `Optional[float]` | Timeout |
| `retry_policy` | `Optional[str]` | Retry policy |
| `max_retries` | `Optional[int]` | Max retries |
| `condition` | `Optional[str]` | Condition expression |
| `metadata` | `Dict[str, Any]` | Metadata |
| `tags` | `List[str]` | Tags |
| `depends_on` | `List[str]` | Upstream dependencies |

#### DSLEdgeDefinition

| Field | Type | Description |
|-------|------|-------------|
| `source` | `str` | Source node ID |
| `target` | `str` | Target node ID |
| `condition` | `Optional[str]` | Condition expression |
| `label` | `Optional[str]` | Edge label |

---

## GraphValidator

### Constructor

```python
GraphValidator(*, strict: bool = True)
```

### Methods

| Method | Returns | Description |
|--------|---------|-------------|
| `validate(graph_data, **kwargs)` | `ValidationResult` | Run all rules |
| `validate_nodes_only(nodes)` | `ValidationResult` | Validate nodes only |
| `validate_edges_only(nodes, edges)` | `ValidationResult` | Validate edges only |
| `detect_cycles(nodes, edges)` | `List[List[str]]` | Find all cycles |
| `find_reachable(nodes, edges, start)` | `Set[str]` | BFS reachability |
| `find_isolated_nodes(nodes, edges)` | `List[str]` | No edges at all |
| `find_orphan_nodes(nodes, edges)` | `List[str]` | No incoming edges |
| `find_dead_end_nodes(nodes, edges)` | `List[str]` | No outgoing edges |
| `compute_node_depths(nodes, edges)` | `Dict[str, int]` | Longest path depth |

### Built-in Rules

| Rule | Category | Description |
|------|----------|-------------|
| `RequiredFieldRule` | TYPE | Checks required fields present |
| `TypeCheckRule` | TYPE | Validates node types against allowed set |
| `EdgeValidationRule` | EDGE | Validates edge references and uniqueness |
| `ConfigValidationRule` | CONFIG | Validates graph configuration values |
| `PerformanceRule` | PERFORMANCE | Checks depth, fan-out, node count |
| `SecurityRule` | SECURITY | Scans for suspicious patterns |

### Custom Rules

```python
from src.graphs.validator import ValidationRule, ValidationIssue, Severity, ValidationCategory

class MyCustomRule(ValidationRule):
    rule_id = "my_rule"
    category = ValidationCategory.CUSTOM
    severity = Severity.WARNING

    def check(self, nodes, edges, config=None):
        issues = []
        # Custom logic here
        return issues

validator.add_rule(MyCustomRule())
```

### ValidationResult

| Field | Type | Description |
|-------|------|-------------|
| `issues` | `List[ValidationIssue]` | All found issues |
| `is_valid` | `bool` | False if any ERROR issues |
| `nodes_checked` | `int` | Nodes examined |
| `edges_checked` | `int` | Edges examined |
| `rules_applied` | `int` | Rules executed |

---

## ParallelExecutor

### Constructor

```python
ParallelExecutor(
    max_concurrency: int = 8,
    *,
    default_timeout: Optional[float] = None,
    default_max_retries: int = 0,
)
```

### Methods

| Method | Returns | Description |
|--------|---------|-------------|
| `execute_batch(tasks, **kwargs)` | `BatchResult` | Run all tasks concurrently |
| `execute_with_barriers(stages, **kwargs)` | `BatchResult` | Stage-based execution |
| `execute_map(func, items, **kwargs)` | `List` | Bounded-concurrency map |
| `execute_reduce(func, items, initial)` | `Any` | Sequential reduce |
| `execute_map_reduce(map_fn, reduce_fn, items)` | `Any` | Map then reduce |
| `pause()` | `void` | Pause executor |
| `resume()` | `void` | Resume executor |
| `cancel_all()` | `void` | Cancel all active tasks |

### TaskDefinition

```python
@dataclass
class TaskDefinition:
    task_id: str
    coroutine: Callable[..., Awaitable[Any]]
    args: tuple = ()
    kwargs: Dict[str, Any] = field(default_factory=dict)
    priority: int = 0
    timeout_seconds: Optional[float] = None
    max_retries: int = 0
    retry_delay_seconds: float = 1.0
    barrier_group: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
```

### BatchResult

| Property | Type | Description |
|----------|------|-------------|
| `success_rate` | `float` | Completed / total |
| `all_succeeded` | `bool` | All completed successfully |
| `has_failures` | `bool` | Any tasks failed |

---

## ConditionalRouter

### Constructor

```python
ConditionalRouter(
    name: Optional[str] = None,
    *,
    evaluator: Optional[ExpressionEvaluator] = None,
)
```

### Methods

| Method | Returns | Description |
|--------|---------|-------------|
| `add_rule(rule)` | `void` | Add routing rule |
| `remove_rule(rule_id)` | `bool` | Remove rule by ID |
| `add_default(node_id, action)` | `void` | Set fallback route |
| `route(context)` | `RoutingResult` | Evaluate and select target |
| `route_async(context)` | `RoutingResult` | Async version |
| `evaluate_expression(expr, context)` | `Any` | Safe expression eval |
| `add_condition_rule(...)` | `RouteRule` | Convenience single-condition |
| `add_multi_condition_rule(...)` | `RouteRule` | Convenience multi-condition |
| `reset()` | `void` | Clear all rules |

### Comparison Operators

| Operator | Value | Description |
|----------|-------|-------------|
| `EQ` | `==` | Equal |
| `NEQ` | `!=` | Not equal |
| `GT` | `>` | Greater than |
| `GTE` | `>=` | Greater or equal |
| `LT` | `<` | Less than |
| `LTE` | `<=` | Less or equal |
| `IN` | `in` | Membership test |
| `NOT_IN` | `not in` | Not membership |
| `CONTAINS` | `contains` | Substring / element |
| `STARTS_WITH` | `starts_with` | String prefix |
| `ENDS_WITH` | `ends_with` | String suffix |
| `MATCHES` | `matches` | Regex match |
| `IS_NONE` | `is_none` | None check |
| `IS_NOT_NONE` | `is_not_none` | Not-None check |

---

## GraphState

### Constructor

```python
GraphState(
    *,
    transformer: Optional[StateTransformer] = None,
    max_snapshots: int = 50,
    max_history: int = 500,
)
```

### Methods

| Method | Returns | Description |
|--------|---------|-------------|
| `initialize(initial_state)` | `void` | Initialize global state |
| `register_node(node_id)` | `void` | Create node-local scope |
| `get_global(key, default)` | `Any` | Read global state |
| `set_global(key, value)` | `void` | Write global state |
| `get_node(node_id, key, default)` | `Any` | Read node-local state |
| `set_node(node_id, key, value)` | `void` | Write node-local state |
| `get_edge(source, target, key)` | `Any` | Read edge state |
| `set_edge(source, target, key, value)` | `void` | Write edge state |
| `create_snapshot(label)` | `StateSnapshot` | Capture point-in-time |
| `restore_snapshot(snapshot)` | `void` | Restore from snapshot |
| `diff_snapshots(a, b)` | `Dict` | Compare two snapshots |
| `get_change_log(**kwargs)` | `List[StateChange]` | Query change history |
| `reset()` | `void` | Clear all state |

### State Scopes

| Scope | Description |
|-------|-------------|
| `GLOBAL` | Shared across all nodes |
| `NODE` | Isolated per node |
| `EDGE` | Per source→target pair |
| `SESSION` | Per execution session |

---

## Node Types Quick Reference

| Node Type | Config Class | Result Class | Key Parameters |
|-----------|-------------|--------------|----------------|
| Agent | `AgentNodeConfig` | `AgentNodeResult` | agent_id, task_template |
| Tool | `ToolNodeConfig` | `ToolNodeResult` | tool_id, input_mapping |
| Condition | - | `ConditionResult` | branches, clauses |
| Merge | `MergeNodeConfig` | `MergeResult` | strategy, wait_for_all |
| Transform | `TransformConfig` | - | steps, operations |

## Graph Configuration Options

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `graph_id` | `str` | auto-generated | Unique identifier |
| `name` | `str` | "Unnamed Graph" | Human-readable name |
| `description` | `str` | "" | Description |
| `max_concurrent_nodes` | `int` | 8 | Parallel execution limit |
| `node_timeout_seconds` | `float` | 120 | Default node timeout |
| `graph_timeout_seconds` | `float` | 600 | Total graph timeout |
| `retry_policy` | `str` | "none" | Default retry policy |
