# Graphs Module Architecture

## Overview

The `src/graphs/` module provides a complete DAG-based graph orchestration engine for multi-agent workflows. It handles graph construction, DSL parsing, validation, parallel execution, conditional routing, state management, visualization, and debugging.

## System Architecture

```mermaid
classDiagram
    class GraphEngine {
        +GraphConfig config
        +Dict~str, GraphNode~ _nodes
        +ExecutionMode _execution_mode
        +add_node(node_id, executor) GraphNode
        +add_edge(source_id, target_id) void
        +execute(input_data) GraphExecutionResult
        +topological_sort() List~str~
        +get_execution_levels() List~List~str~~
        +validate() List~str~
        +subgraph(node_ids) GraphEngine
        +clone() GraphEngine
        -_has_cycle() bool
        -_execute_node(node, input_data, timeout) NodeExecutionRecord
        -_resolve_inputs(node_id, completed_outputs) Dict
    }

    class GraphNode {
        +str node_id
        +Callable executor
        +GraphNodeStatus status
        +List~str~ _edges_out
        +List~str~ _edges_in
        +add_edge_out(target_node_id) void
        +add_edge_in(source_node_id) void
        +reset() void
    }

    class GraphDSLParser {
        +str _base_dir
        +bool _strict
        +parse_string(content, format) DSLGraphDefinition
        +parse_file(file_path) DSLGraphDefinition
        +parse_dict(data) DSLGraphDefinition
        +to_yaml(graph_def) str
        +to_json(graph_def) str
        -_parse_nodes(raw_nodes, interpolator) Dict
        -_parse_edges(raw_edges, raw_nodes) List
        -_validate(graph_def) void
    }

    class DSLGraphDefinition {
        +str graph_id
        +str name
        +Dict~str, DSLNodeDefinition~ nodes
        +List~DSLEdgeDefinition~ edges
        +Dict variables
        +get_node(node_id) DSLNodeDefinition
        +get_edges_from(node_id) List
        +get_edges_to(node_id) List
        +to_dict() Dict
    }

    class GraphValidator {
        +bool _strict
        +List~ValidationRule~ _rules
        +validate(graph_data) ValidationResult
        +detect_cycles(nodes, edges) List~List~str~~
        +find_reachable(nodes, edges, start) Set~str~
        +find_isolated_nodes(nodes, edges) List~str~
        +compute_node_depths(nodes, edges) Dict~str, int~
    }

    class ParallelExecutor {
        +int _max_concurrency
        +ExecutorState _state
        +execute_batch(tasks) BatchResult
        +execute_with_barriers(stages) BatchResult
        +execute_map(func, items) List
        +execute_reduce(func, items) Any
        +execute_map_reduce(map_fn, reduce_fn, items) Any
        +cancel_all() void
    }

    class ConditionalRouter {
        +List~RouteRule~ _rules
        +str _default_node_id
        +route(context) RoutingResult
        +add_rule(rule) void
        +add_default(node_id) void
        +evaluate_expression(expr, context) Any
    }

    class GraphState {
        +StateScope_ _global_scope
        +Dict~str, StateScope_~ _node_scopes
        +get_global(key) Any
        +set_global(key, value) void
        +get_node(node_id, key) Any
        +set_node(node_id, key, value) void
        +create_snapshot() StateSnapshot
        +restore_snapshot(snapshot) void
    }

    class GraphVisualizer {
        +RenderFormat _format
        +render_mermaid(graph) str
        +render_text(graph) str
        +render_html(graph) str
        +overlay_execution_trace(trace) void
    }

    class GraphDebugger {
        +DebugState _state
        +set_breakpoint(bp) void
        +step() DebugEvent
        +continue_execution() DebugEvent
        +inspect_state(node_id) StateInspection
    }

    GraphEngine *-- GraphNode : contains
    GraphEngine --> ParallelExecutor : uses
    GraphEngine --> ConditionalRouter : uses
    GraphEngine --> GraphState : manages
    GraphEngine --> GraphVisualizer : renders with
    GraphDSLParser --> DSLGraphDefinition : produces
    GraphValidator --> ValidationRule : applies
    GraphDebugger --> GraphEngine : debugs
```

## Data Flow: Graph Execution

```mermaid
flowchart TD
    subgraph Input
        A[DSL YAML/JSON] --> B[GraphDSLParser]
        B --> C[DSLGraphDefinition]
    end

    subgraph Validation
        C --> D[GraphValidator]
        D -->|valid| E[GraphEngine]
        D -->|invalid| F[ValidationError]
    end

    subgraph Execution
        E --> G{ExecutionMode?}
        G -->|Sequential| H[Topological Sort]
        G -->|Parallel| I[Level Computation]
        G -->|Adaptive| J{Has Parallelism?}
        J -->|Yes| I
        J -->|No| H
        H --> K[Execute Node 1 by 1]
        I --> L[Execute Level N Concurrently]
        K --> M[Resolve Inputs from Upstream]
        L --> M
        M --> N[Apply Retry Policy]
        N --> O[Enforce Timeout]
        O --> P{Success?}
        P -->|Yes| Q[Record Output]
        P -->|No| R[Retry or Record Error]
        Q --> S[Next Node / Level]
        R --> S
    end

    subgraph Output
        S --> T[GraphExecutionResult]
        T --> U[State Snapshots]
        T --> V[Execution Trace]
        T --> W[Performance Metrics]
    end

    subgraph Routing
        E --> X[ConditionalRouter]
        X --> Y[RouteResult]
        Y --> Z[Branch Execution]
    end

    style A fill:#e1f5fe
    style T fill:#c8e6c9
    style F fill:#ffcdd2
```

## Module Dependency Graph

```mermaid
graph TD
    __init__["__init__.py<br/>Public API & Exports"]
    engine["engine.py<br/>GraphEngine, GraphNode"]
    dsl["dsl.py<br/>GraphDSLParser, VariableInterpolator"]
    validator["validator.py<br/>GraphValidator, ValidationRule"]
    executor["executor.py<br/>ParallelExecutor, Barrier"]
    router["router.py<br/>ConditionalRouter, RouteRule"]
    state["state.py<br/>GraphState, StateTransformer"]
    visualizer["visualizer.py<br/>GraphVisualizer, RenderFormat"]
    debugger["debugger.py<br/>GraphDebugger, Breakpoint"]
    nodes["nodes/<br/>Agent, Tool, Condition, Merge, Transform"]
    templates["templates/<br/>Pipeline, MapReduce, Supervisor"]

    __init__ --> engine
    __init__ --> dsl
    __init__ --> validator
    __init__ --> executor
    __init__ --> router
    __init__ --> state
    __init__ --> visualizer
    __init__ --> debugger
    __init__ --> nodes
    __init__ --> templates

    engine --> executor
    engine --> state
    engine --> router
    dsl --> validator
    visualizer --> engine
    debugger --> engine
    debugger --> state

    nodes --> engine
    templates --> engine
    templates --> executor
    templates --> state
```

## Core Components

### GraphEngine (`engine.py`)

The central orchestrator. Manages a DAG of `GraphNode` instances, computes execution order via topological sort, handles timeouts and retries, and supports three execution modes:

- **Sequential** - Nodes execute one at a time in topological order
- **Parallel** - Independent nodes at the same DAG level execute concurrently
- **Adaptive** - Automatically selects parallel when beneficial, sequential otherwise

### GraphNode

Represents a single unit of work. Wraps an arbitrary callable executor with metadata for timeout, retry policy, and edge connectivity.

### GraphDSLParser (`dsl.py`)

Parses YAML/JSON graph definitions into `DSLGraphDefinition` objects. Supports variable interpolation (`${var}`), imports/includes, shorthand syntax, and strict/lenient parsing modes.

### GraphValidator (`validator.py`)

Runs a configurable pipeline of validation rules: required fields, type checking, edge validation, cycle detection, config validation, performance heuristics, and security scanning. Returns a `ValidationResult` with categorized issues.

### ParallelExecutor (`executor.py`)

Semaphore-based concurrent task runner. Supports batch execution, barrier groups for synchronization, map/reduce primitives, and graceful cancellation.

### ConditionalRouter (`router.py`)

Evaluates priority-ordered rules with comparison operators, regex matching, dot-notation field access, and safe expression evaluation (AST-based, no `eval()`).

### GraphState (`state.py`)

Manages scoped state: global shared, node-local, edge-scoped, and session. Supports key locking, snapshots with rollback, change logging, and state transformers.

### GraphVisualizer (`visualizer.py`)

Renders graphs as Mermaid, text, HTML, or JSON. Supports execution trace overlays and performance heatmaps.

### GraphDebugger (`debugger.py`)

Step-through debugging with breakpoints (by node, condition, state change), state inspection, and event replay.

### Node Types (`nodes/`)

| Node | Purpose | Key Config |
|------|---------|------------|
| `AgentNode` | Wraps an agent instance | task_template, agent_id |
| `ToolNode` | Wraps a tool instance | input_mapping, static_params |
| `ConditionNode` | Evaluates boolean logic | branches, evaluator |
| `MergeNode` | Combines parallel outputs | strategy, wait_for_all |
| `TransformNode` | Data transformation pipeline | steps, operations |

### Graph Templates (`templates/`)

Pre-built patterns: `LinearPipeline`, `MapReduceGraph`, `SupervisorGraph` with worker management.

## Error Handling Hierarchy

```mermaid
graph TD
    E[Exception] --> DVE[DAGValidationError]
    E --> NTE[NodeTimeoutError]
    E --> GTE[GraphTimeoutError]
    E --> DSPE[DSLParseError]
    E --> DSLVE[DSLValidationError]
    E --> DSLIE[DSLImportError]

    DVE -->|structure| Cycles["Cycle detected"]
    DVE -->|structure| MissingNodes["Missing nodes"]
    NTE -->|per-node| TimeoutExceeded["Timeout exceeded"]
    GTE -->|graph-level| GraphTimeout["Graph timeout"]
    DSPE -->|parse| SyntaxError["Syntax error"]
```

## Extension Points

1. **Custom Node Types** - Implement any callable as a node executor
2. **Custom Validation Rules** - Subclass `ValidationRule` and register with `GraphValidator`
3. **Custom Route Conditions** - Add rules to `ConditionalRouter` with any comparison logic
4. **Custom Merge Strategies** - Provide `custom_merger` callable to `MergeNode`
5. **Custom Transform Steps** - Use `TransformOp.CUSTOM` with a callable
6. **Event Handlers** - Register handlers on `GraphEngine.on_event()` for observability
7. **State Transformers** - Register on `StateTransformer` for key-specific transformations
