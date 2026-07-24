# Graph Orchestration

The fourth pillar of Multi-Agentic-Engineering — a production DAG-based orchestration engine for composing agents, tools, and data transformations into complex multi-agent workflows with parallel execution, conditional routing, and full observability.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Architecture](#2-architecture)
3. [Graph DSL](#3-graph-dsl)
4. [DAG Execution](#4-dag-execution)
5. [Node Types](#5-node-types)
6. [Parallel Executor](#6-parallel-executor)
7. [Conditional Router](#7-conditional-router)
8. [Graph State](#8-graph-state)
9. [Graph Validation](#9-graph-validation)
10. [Graph Visualization](#10-graph-visualization)
11. [Graph Debugger](#11-graph-debugger)
12. [Graph Templates](#12-graph-templates)
13. [Error Recovery](#13-error-recovery)
14. [API Reference](#14-api-reference)
15. [Examples](#15-examples)

---

## 1. Overview

Graph Orchestration is the structural backbone of multi-agent workflows in Multi-Agentic-Engineering. While Prompt Engineering shapes individual interactions and Agentic Systems define agent behavior patterns, Graph Orchestration answers a different question: *how do multiple agents, tools, and data processors coordinate into a coherent workflow?*

Graph Orchestration provides:

- **Declarative workflow definition** via YAML/JSON DSL — describe what to run, not how
- **Automatic parallelism** — independent nodes execute concurrently without manual threading
- **Conditional branching** — data-driven routing without hard-coded if/else chains
- **State management** — scoped state across nodes with snapshots and rollback
- **Validation before execution** — cycle detection, type checking, and structural verification
- **Full observability** — execution traces, performance heatmaps, and step-through debugging

### How Graph Orchestration Connects to the Four Pillars

```mermaid
graph TB
    subgraph "Multi-Agentic-Engineering: Four Pillars"
        direction LR

        PE[Prompt Engineering<br/>Templates, Few-Shot, CoT]
        AS[Agentic Systems<br/>ReAct, Plan-Execute, Reflect]
        LE[Loop Engineering<br/>State Machine, Checkpoint, Budget]
        GO[Graph Orchestration<br/>DAG, Parallel, Routing]

        PE -->|"shapes prompts<br/>for each node"| AS
        AS -->|"agents become<br/>node executors"| GO
        LE -->|"loops embed<br/>inside graph nodes"| GO
        GO -->|"orchestrates the<br/>full workflow"| OUTPUT[Multi-Agent Output]
    end

    subgraph "Foundation"
        CORE[Core Layer]
        MEM[Memory System]
        STOR[Storage Layer]
    end

    CORE --> PE
    CORE --> AS
    CORE --> LE
    CORE --> GO
    MEM --> GO
    STOR --> GO

    style GO fill:#1a237e,stroke:#0d47a1,color:#fff,stroke-width:3px
    style AS fill:#283593,stroke:#1565c0,color:#fff
    style PE fill:#3949ab,stroke:#1976d2,color:#fff
    style LE fill:#3f51b5,stroke:#1e88e5,color:#fff
```

### Why Graph Orchestration Matters

Without a graph layer, multi-agent systems devolve into ad-hoc script chains. Each new agent or tool call requires manual orchestration code — threading data between calls, handling parallelism, managing error propagation. This scales poorly:

| Without Graph Orchestration | With Graph Orchestration |
|---|---|
| Hard-coded agent call sequences | Declarative YAML graph definitions |
| Manual thread management for parallelism | Automatic topological-level concurrency |
| Scattered error handling per call site | Per-node retry policies and fallback paths |
| No visibility into execution order | Full execution trace and visualization |
| Copy-paste pipelines | Reusable graph templates |

---

## 2. Architecture

### System Class Diagram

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
        +on_event(handler) void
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
        +Dict metadata
        +List~str~ tags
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
        +Semaphore _semaphore
        +execute_batch(tasks) BatchResult
        +execute_with_barriers(stages) BatchResult
        +execute_map(func, items) List
        +cancel_all() void
        +pause() void
        +resume() void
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
        +create_snapshot(label) StateSnapshot
        +restore_snapshot(snapshot) void
    }

    class GraphVisualizer {
        +RenderFormat _format
        +render_mermaid(graph) str
        +render_text(graph) str
        +render_html(graph) str
        +overlay_execution_trace(trace) void
        +render_heatmap(metrics) str
    }

    class GraphDebugger {
        +DebugState _state
        +List~Breakpoint~ _breakpoints
        +set_breakpoint(bp) void
        +step() DebugEvent
        +continue_execution() DebugEvent
        +inspect_state(node_id) StateInspection
        +replay(from_snapshot) List~DebugEvent~
    }

    GraphEngine *-- GraphNode : contains N
    GraphEngine --> ParallelExecutor : uses
    GraphEngine --> ConditionalRouter : uses
    GraphEngine --> GraphState : manages
    GraphEngine --> GraphVisualizer : renders with
    GraphDSLParser --> DSLGraphDefinition : produces
    GraphValidator --> ValidationRule : applies N
    GraphDebugger --> GraphEngine : debugs
    GraphDebugger --> GraphState : inspects
```

### Data Flow: Graph Execution Pipeline

```mermaid
flowchart TD
    subgraph Input["Input Phase"]
        A[DSL YAML/JSON File] --> B[GraphDSLParser]
        B -->|variable interpolation| C[DSLGraphDefinition]
    end

    subgraph Validation["Validation Phase"]
        C --> D[GraphValidator]
        D -->|"valid structure"| E[GraphEngine]
        D -->|"cycle / type error"| F[ValidationError + Suggestions]
    end

    subgraph Execution["Execution Phase"]
        E --> G{ExecutionMode?}
        G -->|Sequential| H[Topological Sort<br/>nodes execute 1-by-1]
        G -->|Parallel| I[Level Computation<br/>independent nodes grouped]
        G -->|Adaptive| J{Has Parallelism?}
        J -->|Yes| I
        J -->|No| H
        H --> K[Resolve Inputs from<br/>Upstream Node Outputs]
        I --> L[Semaphore Acquire<br/>for each concurrent node]
        L --> K
        K --> M[Apply Retry Policy<br/>on failure]
        M --> N[Enforce Per-Node Timeout]
        N --> O{Node Success?}
        O -->|Yes| P[Record Output to<br/>GraphState]
        O -->|No + Retries Left| M
        O -->|No + Exhausted| Q[Record Error +<br/>Continue or Abort]
        P --> R{More Nodes?}
        Q --> R
        R -->|Yes| K
        R -->|No| S[Collect Final Outputs]
    end

    subgraph Routing["Routing Phase"]
        E --> T[ConditionalRouter]
        T --> U[RouteResult]
        U -->|branch A| V[Execute Branch A Subgraph]
        U -->|branch B| W[Execute Branch B Subgraph]
    end

    subgraph Output["Output Phase"]
        S --> X[GraphExecutionResult]
        X --> Y[Execution Trace Log]
        X --> Z[Performance Metrics]
        X --> AA[State Snapshots]
    end

    style A fill:#e1f5fe
    style X fill:#c8e6c9
    style F fill:#ffcdd2
    style Q fill:#ffcdd2
```

---

## 3. Graph DSL

The Graph DSL (Domain-Specific Language) lets you define graph structures declaratively. The `GraphDSLParser` translates YAML or JSON definitions into executable `DSLGraphDefinition` objects with full support for variable interpolation, imports, and shorthand syntax.

### DSL Structure Overview

```mermaid
flowchart TD
    A[DSL Definition File<br/>YAML or JSON] --> B[GraphDSLParser]
    B --> C[Variable Interpolation<br/>${var} syntax resolved]
    C --> D[Import Resolution<br/>include/import directives]
    D --> E[Node Parsing<br/>type, executor, parameters]
    D --> F[Edge Parsing<br/>source, target, conditions]
    E --> G["depends_on → edges<br/>(auto-edge generation)"]
    F --> G
    G --> H[Structural Validation<br/>cycles, types, references]
    H --> I[DSLGraphDefinition<br/>ready for GraphEngine]
    I --> J[GraphEngine.from_definition]
    J --> K[Executable DAG]

    style A fill:#e8eaf6
    style K fill:#c8e6c9
```

### Minimal YAML Example

```yaml
graph_id: hello-pipeline
name: Hello Pipeline
nodes:
  fetch:
    type: tool
    executor: http_fetch
  process:
    type: agent
    executor: summarizer
    depends_on: [fetch]
  output:
    type: transform
    steps:
      - operation: pick
        params:
          fields: [summary]
    depends_on: [process]
edges:
  - source: fetch
    target: process
  - source: process
    target: output
```

### Full YAML Example with All Features

```yaml
graph_id: advanced-pipeline
name: Advanced Processing Pipeline
description: Multi-stage data processing with branching and parallelism
version: "2.0"

variables:
  model: gpt-4
  batch_size: 100
  base_url: https://api.example.com
  max_retries: 3

metadata:
  author: team-alpha
  environment: production

config:
  max_concurrent_nodes: 4
  node_timeout_seconds: 120
  graph_timeout_seconds: 600
  retry_policy: exponential

imports:
  - ./subgraphs/preprocessing.yaml

nodes:
  fetch_data:
    type: tool
    executor: http_fetch
    parameters:
      url: "${base_url}/v1/data"
      batch_size: ${batch_size}
    timeout_seconds: 60
    retry_policy: exponential
    max_retries: 3
    tags: [io, external]

  validate:
    type: condition
    executor: schema_validator
    parameters:
      schema: "${base_url}/schemas/input.json"
    depends_on: [fetch_data]

  process_a:
    type: agent
    executor: summarizer
    parameters:
      model: ${model}
      task: "Summarize: {input}"
    depends_on: [validate]
    timeout_seconds: 120

  process_b:
    type: agent
    executor: classifier
    parameters:
      model: ${model}
    depends_on: [validate]
    timeout_seconds: 90

  merge_results:
    type: merge
    strategy: merge_dict
    depends_on: [process_a, process_b]
    wait_for_all: true

  format_output:
    type: transform
    steps:
      - operation: pick
        params:
          fields: [summary, classification, confidence]
      - operation: cast
        params:
          types:
            confidence: float
    depends_on: [merge_results]

edges:
  - source: fetch_data
    target: validate
  - source: validate
    target: process_a
    condition: "valid == true"
    label: "valid path"
  - source: validate
    target: process_b
    condition: "valid == true"
    label: "valid path"
  - source: process_a
    target: merge_results
  - source: process_b
    target: merge_results
  - source: merge_results
    target: format_output
```

### Variable Interpolation

| Syntax | Description | Example |
|--------|-------------|---------|
| `${var_name}` | Variable from `variables` section | `${model}` |
| `${var_name\|default}` | Variable with fallback default | `${timeout\|30}` |
| `${env:VAR_NAME}` | Environment variable | `${env:API_KEY}` |

```yaml
variables:
  api_host: api.example.com
  api_port: 443

nodes:
  fetch:
    parameters:
      url: "https://${api_host}:${api_port}/v1/data"
      timeout: ${timeout|30}
```

### JSON Syntax

```json
{
  "graph_id": "json-pipeline",
  "name": "JSON Definition",
  "variables": { "model": "gpt-4", "batch_size": 50 },
  "nodes": {
    "fetch": {
      "type": "tool",
      "executor": "http_fetch",
      "parameters": { "url": "${base_url}/data" },
      "timeout_seconds": 60
    },
    "process": {
      "type": "agent",
      "executor": "summarizer",
      "depends_on": ["fetch"],
      "parameters": { "model": "${model}" }
    }
  },
  "edges": [
    { "source": "fetch", "target": "process" }
  ]
}
```

### Shorthand Syntax

```yaml
# Edge shorthand — auto-expands to multiple edge entries
edges:
  - "fetch -> validate -> process -> output"

# depends_on — auto-generates edges from dependencies
nodes:
  process:
    type: agent
    executor: analyzer
    depends_on: [fetch, validate]
    # Generates: fetch → process and validate → process
```

### Import Resolution

```yaml
graph_id: main-pipeline
imports:
  - ./subgraphs/preprocessing.yaml
  - ./subgraphs/analysis.yaml

variables:
  model: gpt-4
  batch_size: 100

nodes:
  start:
    type: tool
    executor: loader
  # Nodes from imported files merge here
  # Connect via same graph_id references
```

Import rules:
- Relative paths resolve from the importing file's directory
- Absolute paths are supported directly
- Circular imports are detected and rejected
- Duplicate node IDs cause errors in strict mode

---

## 4. DAG Execution

The execution engine transforms a graph definition into an ordered sequence of node executions using topological sort and level-based parallelism.

### Execution Engine Flowchart

```mermaid
flowchart TD
    START([Graph Execution Start]) --> LOAD[Load GraphDefinition]
    LOAD --> VALIDATE[Validate Structure]
    VALIDATE -->|invalid| ERROR[Return ValidationError]
    VALIDATE -->|valid| CONFIG[Load Execution Config]
    CONFIG --> MODE{ExecutionMode?}

    MODE -->|Sequential| TOPO[Topological Sort<br/>Kahn's Algorithm]
    MODE -->|Parallel| LEVELS[Compute Execution Levels<br/>BFS Depth Assignment]
    MODE -->|Adaptive| ANALYZE{Graph Has<br/>Parallelizable Nodes?}
    ANALYZE -->|Yes| LEVELS
    ANALYZE -->|No| TOPO

    TOPO --> SEQ_LOOP[For Each Node in Order]
    SEQ_LOOP --> RESOLVE[Resolve Inputs from<br/>Completed Node Outputs]
    RESOLVE --> RETRY_CHECK{Retry Needed?}
    RETRY_CHECK -->|Yes| WAIT[Wait Delay * 2^attempt]
    WAIT --> RESOLVE
    RETRY_CHECK -->|No| TIMEOUT[Wrap in asyncio.wait_for]
    TIMEOUT --> EXEC[Execute Node Executor]
    EXEC --> RESULT{Success?}
    RESULT -->|Yes| RECORD[Record Output to<br/>CompletedOutputs Map]
    RECORD --> NEXTSEQ{More Nodes?}
    RESULT -->|No + Retries| RETRY_CHECK
    RESULT -->|No + Exhausted| ERR_RECORD[Record Error + Mark Failed]
    ERR_RECORD --> NEXTSEQ
    NEXTSEQ -->|Yes| SEQ_LOOP
    NEXTSEQ -->|No| COLLECT

    LEVELS --> LVL_LOOP[For Each Level]
    LVL_LOOP --> SEM[Acquire Semaphore<br/>max_concurrency slots]
    SEM --> PAR_RESOLVE[Resolve Inputs from<br/>CompletedOutputs]
    PAR_RESOLVE --> PAR_EXEC[Execute Node<br/>via asyncio.create_task]
    PAR_EXEC --> PAR_RESULT{Success?}
    PAR_RESULT -->|Yes| PAR_RECORD[Record Output]
    PAR_RESULT -->|No + Retries| PAR_RETRY[Retry with Backoff]
    PAR_RECORD --> BARRIER{All Nodes in<br/>Level Complete?}
    BARRIER -->|Yes| NEXTLVL{More Levels?}
    BARRIER -->|No| SEM
    NEXTLVL -->|Yes| LVL_LOOP

    COLLECT[Collect All Node Outputs] --> RESULT_DATA[Build GraphExecutionResult]
    NEXTLVL -->|No| RESULT_DATA
    RESULT_DATA --> TRACE[Log Execution Trace]
    TRACE --> METRICS[Compute Metrics<br/>duration, retries, tokens]
    METRICS --> SNAP[Capture State Snapshot]
    SNAP --> DONE([Return GraphExecutionResult])

    style START fill:#e1f5fe
    style DONE fill:#c8e6c9
    style ERROR fill:#ffcdd2
```

### Topological Sort (Kahn's Algorithm)

The engine uses Kahn's algorithm for topological sorting, which also detects cycles:

```python
def topological_sort(self) -> List[str]:
    in_degree = {node_id: 0 for node_id in self._nodes}
    for node_id, node in self._nodes.items():
        for target in node.edges_out:
            in_degree[target] += 1

    queue = deque([nid for nid, deg in in_degree.items() if deg == 0])
    order = []

    while queue:
        current = queue.popleft()
        order.append(current)
        for target in self._nodes[current].edges_out:
            in_degree[target] -= 1
            if in_degree[target] == 0:
                queue.append(target)

    if len(order) != len(self._nodes):
        raise DAGValidationError("Cycle detected")

    return order
```

### Execution Levels for Parallelism

```mermaid
graph TD
    subgraph "Level 0 (Root Nodes)"
        A[fetch_a]
        B[fetch_b]
    end

    subgraph "Level 1 (After Level 0)"
        C[validate_a]
        D[process_b]
    end

    subgraph "Level 2 (After Level 1)"
        E[merge_results]
    end

    subgraph "Level 3 (Leaf)"
        F[output]
    end

    A --> C
    B --> D
    A --> E
    C --> E
    D --> E
    E --> F

    style A fill:#bbdefb
    style B fill:#bbdefb
    style C fill:#c8e6c9
    style D fill:#c8e6c9
    style E fill:#fff9c4
    style F fill:#f8bbd0
```

Nodes at the same level share no dependency edges and can execute concurrently.

### Timeout Enforcement

Each node has a per-node timeout and the entire graph has a graph-level timeout:

- **Per-node timeout**: `asyncio.wait_for(node_executor(), timeout=node.timeout_seconds)`
- **Graph timeout**: wrapping the entire execution in `asyncio.wait_for(graph_coro(), timeout=graph_timeout_seconds)`
- On timeout, the node is marked as `TIMEOUT` and the error is recorded

### Execution Modes

| Mode | Behavior | When to Use |
|------|----------|-------------|
| `SEQUENTIAL` | Nodes execute one at a time in topological order | Debugging, small graphs, when order matters strictly |
| `PARALLEL` | Independent nodes at each level execute concurrently | Production, large graphs, I/O-bound nodes |
| `ADAPTIVE` | Auto-selects parallel when beneficial, sequential otherwise | Default, mixed workloads |

---

## 5. Node Types

The graph system supports five specialized node types, each designed for a specific role in the workflow.

### Node Type Comparison

```mermaid
graph TB
    subgraph "Agent Node"
        A1[Input: Task + Context] --> A2["Agent.run()"]
        A2 --> A3[Output: Response Dict]
    end

    subgraph "Tool Node"
        T1[Input: Mapped Params] --> T2["Tool.execute()"]
        T2 --> T3[Output: Result Dict]
    end

    subgraph "Condition Node"
        C1[Input: Evaluation Context] --> C2[Evaluate Branch Clauses]
        C2 --> C3[Output: Selected Branch ID]
    end

    subgraph "Merge Node"
        M1[Input: N Upstream Outputs] --> M2[Apply Merge Strategy]
        M2 --> M3[Output: Combined Dict]
    end

    subgraph "Transform Node"
        TR1[Input: Data Payload] --> TR2[Apply Pipeline Steps]
        TR2 --> TR3[Output: Transformed Data]
    end

    style A2 fill:#c5cae9
    style T2 fill:#b2dfdb
    style C2 fill:#fff9c4
    style M2 fill:#f8bbd0
    style TR2 fill:#d1c4e9
```

### Agent Node

Wraps an LLM-backed agent as a graph node. Handles task formatting, context passing, and output mapping.

```yaml
nodes:
  summarize:
    type: agent
    executor: summarizer_agent
    parameters:
      model: gpt-4
      task_template: "Summarize the following:\n{document}"
      input_key: document
      output_key: summary
    timeout_seconds: 120
    max_retries: 2
```

Execution flow: receive input → format task template → `Agent.run()` → map output keys → return result.

```mermaid
flowchart TD
    A[Receive Input Dict] --> B[Format Task Template]
    B --> C[Initialize Agent Context]
    C --> D[Agent.run Task]
    D --> E{Success?}
    E -->|Yes| F[Map Output Keys]
    E -->|No| G{Retries Left?}
    G -->|Yes| H[Wait + Retry]
    H --> D
    G -->|No| I[Return Error]
    F --> J[Return AgentNodeResult]
    style D fill:#c5cae9
    style J fill:#c8e6c9
```

### Tool Node

Wraps a tool instance (API call, file operation, computation) with parameter mapping and input validation.

```yaml
nodes:
  fetch:
    type: tool
    executor: http_client
    parameters:
      url: "https://api.example.com/data"
      method: GET
    input_mapping:
      search: params.query
      limit: params.max_results
    output_mapping:
      results: data.items
      status: response.code
    static_params:
      timeout: 30
      retries: 3
```

```mermaid
flowchart TD
    A[Receive Input Dict] --> B[Input Mapping<br/>Map keys per input_mapping]
    B --> C[Merge Static Params]
    C --> D[Validate Input Schema]
    D -->|Valid| E[Tool.execute]
    D -->|Invalid| F[Return Validation Error]
    E --> G{Success?}
    G -->|Yes| H[Output Mapping]
    G -->|No| I{Retries Left?}
    I -->|Yes| J[Wait + Retry]
    J --> E
    I -->|No| F
    H --> K[Return ToolNodeResult]
    style E fill:#b2dfdb
    style K fill:#c8e6c9
```

### Condition Node

Evaluates boolean expressions to route execution to downstream branches.

```yaml
nodes:
  classify:
    type: condition
    parameters:
      branches:
        - name: critical
          clauses:
            - field: severity
              op: gte
              value: 9
          target: urgent_handler
          priority: 10
        - name: warning
          clauses:
            - field: severity
              op: gte
              value: 5
          target: warning_handler
          priority: 5
        - name: info
          default: true
          target: info_handler
          priority: 0
      default_target: info_handler
```

```mermaid
flowchart TD
    A[Receive Context] --> B[Evaluate Branch 1]
    B --> C{Branch 1 Match?}
    C -->|Yes| D[Add to Selected]
    C -->|No| E[Evaluate Branch 2]
    D --> E
    E --> F{Branch 2 Match?}
    F -->|Yes| G[Add to Selected]
    F -->|No| H[More Branches?]
    G --> H
    H -->|Yes| B
    H -->|No| I{Any Selected?}
    I -->|Yes| J[Return Selected Branch IDs]
    I -->|No| K[Return Default Branch]
    style J fill:#fff9c4
```

### Merge Node

Synchronizes parallel branches by collecting and combining outputs using configurable strategies.

```yaml
nodes:
  combine:
    type: merge
    strategy: merge_dict
    parameters:
      wait_for_all: true
      allow_partial: false
      key_prefix: true
      deduplicate: false
    depends_on: [branch_a, branch_b, branch_c]
```

| Strategy | Input | Output | Use Case |
|----------|-------|--------|----------|
| `MERGE_DICT` | `List[Dict]` | `Dict` | Combining agent outputs |
| `CONCAT` | `List[List]` | `List` | Aggregating search results |
| `UNION` | `List[Set]` | `Set` | Combining unique tags |
| `FIRST` | `List[Any]` | `Any` | Fastest-result-wins |
| `LAST` | `List[Any]` | `Any` | Latest-writer-wins |
| `GROUP_BY` | `List[Dict]` | `Dict[str, List]` | Categorizing outputs |

```mermaid
flowchart TD
    A[Collect N Upstream Outputs] --> B{Wait for All?}
    B -->|Yes| C[Gather All Inputs]
    B -->|No| D[Threshold Reached?]
    C --> E[Apply Strategy]
    D --> E
    E --> F{Strategy Type}
    F -->|MERGE_DICT| G[Deep Merge Dicts]
    F -->|CONCAT| H[Concatenate Lists]
    F -->|FIRST| I[Take First Non-None]
    F -->|CUSTOM| J[Custom Merger Function]
    G --> K[Optional: Filter None + Dedup]
    H --> K
    I --> K
    J --> K
    K --> L[Return Merged Result]
    style E fill:#f8bbd0
    style L fill:#c8e6c9
```

### Transform Node

Applies a sequential pipeline of data transformation steps.

```yaml
nodes:
  clean_data:
    type: transform
    steps:
      - operation: pick
        params:
          fields: [name, email, score]
      - operation: filter
        params:
          field: score
          op: gte
          value: 0.5
      - operation: sort
        params:
          field: score
          order: desc
      - operation: cast
        params:
          types:
            score: float
```

| Operation | Description | Key Params |
|-----------|-------------|------------|
| `map_fields` | Remap field values | `mapping: Dict[str, str]` |
| `filter` | Filter list items | `field, op, value` |
| `rename` | Rename dictionary keys | `mapping: Dict[str, str]` |
| `pick` | Select specific fields | `fields: List[str]` |
| `omit` | Exclude specific fields | `fields: List[str]` |
| `flatten` | Flatten nested structures | `separator: str` |
| `group` | Group items by key | `key: str` |
| `sort` | Sort items | `field, order` |
| `aggregate` | Compute aggregations | `field, function` |
| `cast` | Type conversion | `types: Dict[str, type]` |
| `template` | String template | `template: str` |
| `custom` | Custom function | `func: Callable` |

---

## 6. Parallel Executor

The `ParallelExecutor` manages concurrent node execution with bounded concurrency via semaphores, synchronization barriers for multi-stage workflows, and graceful cancellation.

### Semaphore-Based Concurrency

```mermaid
graph TB
    subgraph "ParallelExecutor"
        SEM[Semaphore<br/>max_concurrency=8]
        QUEUE[Task Queue]
        ACTIVE[Active Tasks<br/>up to 8]
    end

    subgraph "Level 0: 3 nodes"
        N1[node_a]
        N2[node_b]
        N3[node_c]
    end

    subgraph "Level 1: 2 nodes"
        N4[node_d]
        N5[node_e]
    end

    subgraph "Level 2: 1 node"
        N6[node_f]
    end

    N1 --> SEM
    N2 --> SEM
    N3 --> SEM
    SEM --> ACTIVE
    ACTIVE -->|slot freed| SEM

    N4 --> SEM
    N5 --> SEM

    N6 --> SEM

    QUEUE -.->|waiting| SEM
```

### Execution Flow

```mermaid
flowchart TD
    A[execute_batch called] --> B[Create asyncio.Semaphore<br/>max_concurrency]
    B --> C[Create Task Definitions]
    C --> D[Wrap Each in semaphore-guarded coroutine]
    D --> E[asyncio.gather with return_exceptions]
    E --> F[Collect Results]
    F --> G{Any Failed?}
    G -->|Yes| H[Mark Failed Tasks]
    G -->|No| I[All Success]
    H --> J[Build BatchResult]
    I --> J
    J --> K[Return BatchResult<br/>with success_rate]
```

### Barrier Groups for Synchronization

Barriers ensure all nodes in a stage complete before the next stage begins:

```mermaid
graph LR
    subgraph "Stage 1: Fetch"
        A1[fetch_a]
        A2[fetch_b]
        A3[fetch_c]
    end

    BARRIER1["--- Barrier 1 ---"]

    subgraph "Stage 2: Process"
        B1[process_a]
        B2[process_b]
    end

    BARRIER2["--- Barrier 2 ---"]

    subgraph "Stage 3: Merge"
        C1[merge_all]
    end

    A1 --> BARRIER1
    A2 --> BARRIER1
    A3 --> BARRIER1
    BARRIER1 --> B1
    BARRIER1 --> B2
    B1 --> BARRIER2
    B2 --> BARRIER2
    BARRIER2 --> C1
```

```python
# Execute with barrier groups
stages = [
    [TaskDefinition("fetch_a", fetch_a_coro),
     TaskDefinition("fetch_b", fetch_b_coro),
     TaskDefinition("fetch_c", fetch_c_coro)],
    [TaskDefinition("process_a", process_a_coro),
     TaskDefinition("process_b", process_b_coro)],
    [TaskDefinition("merge_all", merge_coro)],
]
result = await executor.execute_with_barriers(stages)
```

### Map-Reduce

```python
# Map: process each item concurrently (bounded by semaphore)
results = await executor.execute_map(process_item, items)

# Reduce: aggregate results
total = await executor.execute_reduce(aggregate_fn, results, initial=0)

# Combined: map then reduce
final = await executor.execute_map_reduce(process_item, aggregate_fn, items)
```

### Partial Completion

When some tasks in a batch fail, the executor supports partial results:

```mermaid
graph TD
    A[Batch of 5 Tasks] --> B[Execute All]
    B --> C[3 Succeeded]
    B --> D[2 Failed]
    C --> E[BatchResult.success_rate = 0.6]
    D --> F[BatchResult.failures = [...]]
    E --> G{allow_partial?}
    G -->|Yes| H[Return Partial Results]
    G -->|No| I[Return Error]
```

---

## 7. Conditional Router

The `ConditionalRouter` evaluates priority-ordered rules with safe expression evaluation (AST-based, no `eval()`) to select execution branches.

### Routing Flowchart

```mermaid
flowchart TD
    A[Receive Context Dict] --> B[Sort Rules by Priority<br/>descending]
    B --> C[Get Next Rule]
    C --> D[Evaluate Rule Conditions]
    D --> E{All Conditions Met?}
    E -->|Yes| F[Check Rule Action Type]
    E -->|No| G[Next Rule?]
    G -->|Yes| C
    G -->|No| H[No Rule Matched]

    F --> I{Action Type}
    I -->|GOTO| J[Return Target Node ID]
    I -->|CONDITIONAL_GOTO| K[Evaluate Target Expression]
    I -->|SKIP| L[Skip N Nodes]
    I -->|ABORT| M[Return Abort Signal]
    I -->|RETRY| N[Return Retry Signal]
    I -->|CUSTOM| O[Execute Custom Function]

    H --> P{Default Route?}
    P -->|Yes| Q[Return Default Target]
    P -->|No| R[Return No Route]

    K --> J

    style J fill:#c8e6c9
    style Q fill:#fff9c4
    style R fill:#ffcdd2
```

### Expression Evaluation

The router uses AST-based safe evaluation — no `eval()` or `exec()`:

```mermaid
graph LR
    A["score > 0.8"] --> B[Tokenize]
    B --> C[Parse to AST]
    C --> D[Walk AST Nodes]
    D --> E{Node Type}
    E -->|CompareOp| F[Apply Comparison]
    E -->|BoolOp| G[Apply AND/OR]
    E -->|UnaryOp| H[Apply NOT]
    E -->|FieldAccess| I[Dot-Notation Lookup]
    E -->|Literal| J[Parse Literal]
    F --> K[Return Boolean]
    G --> K
    H --> K
```

### Comparison Operators

| Operator | Syntax | Example |
|----------|--------|---------|
| `EQ` | `field == value` | `status == "active"` |
| `NEQ` | `field != value` | `status != "error"` |
| `GT` | `field > value` | `score > 0.8` |
| `GTE` | `field >= value` | `count >= 10` |
| `LT` | `field < value` | `latency < 100` |
| `LTE` | `field <= value` | `errors <= 3` |
| `CONTAINS` | `field contains value` | `message contains "error"` |
| `STARTS_WITH` | `field starts_with value` | `path starts_with "/api"` |
| `ENDS_WITH` | `field ends_with value` | `file ends_with ".json"` |
| `MATCHES` | `field matches regex` | `email matches "^[a-z]+"` |
| `IN` | `field in [values]` | `status in ["active", "pending"]` |

### Dynamic Routing Example

```python
router = ConditionalRouter(name="severity-router")
router.add_condition_rule(
    rule_id="urgent",
    target="fast_track",
    field="severity",
    operator=ComparisonOperator.GTE,
    value=8,
    priority=10,
)
router.add_condition_rule(
    rule_id="normal",
    target="standard_track",
    priority=0,
)
router.add_default("standard_track")

result = router.route({"severity": 9, "status": "open"})
# result.target_node_id == "fast_track"
```

---

## 8. Graph State

`GraphState` manages scoped state across the graph execution lifecycle, with support for key locking, snapshots, change logging, and state transformers.

### State Scope Diagram

```mermaid
graph TB
    subgraph "Global Scope"
        GS[Shared across all nodes<br/>session-level data]
    end

    subgraph "Node Scopes"
        NS1["node_a scope<br/>isolated per node"]
        NS2["node_b scope<br/>isolated per node"]
        NS3["node_c scope<br/>isolated per node"]
    end

    subgraph "Edge Scopes"
        ES1["a→b scope<br/>per source-target pair"]
        ES2["b→c scope<br/>per source-target pair"]
    end

    GS -->|read/write| NS1
    GS -->|read/write| NS2
    GS -->|read/write| NS3
    NS1 -->|write| ES1
    ES1 -->|read| NS2
    NS2 -->|write| ES2
    ES2 -->|read| NS3

    GS -.->|snapshot| SNAP[StateSnapshot<br/>point-in-time capture]

    style GS fill:#e1f5fe
    style NS1 fill:#c8e6c9
    style NS2 fill:#c8e6c9
    style NS3 fill:#c8e6c9
    style SNAP fill:#fff9c4
```

### State Operations

| Operation | Scope | Thread Safety | Description |
|-----------|-------|---------------|-------------|
| `get_global(key)` | GLOBAL | Lock-guarded | Read from shared state |
| `set_global(key, value)` | GLOBAL | Lock-guarded | Write to shared state |
| `get_node(node_id, key)` | NODE | Per-node lock | Read from node-local state |
| `set_node(node_id, key, value)` | NODE | Per-node lock | Write to node-local state |
| `get_edge(src, tgt, key)` | EDGE | Per-edge lock | Read from edge state |
| `set_edge(src, tgt, key, value)` | EDGE | Per-edge lock | Write to edge state |

### Snapshots

```mermaid
sequenceDiagram
    participant Engine as GraphEngine
    participant State as GraphState
    participant Snap as Snapshot Store

    Engine->>State: set_global("progress", 50)
    State->>State: Record change
    Engine->>State: create_snapshot("before_merge")
    State->>Snap: Store full state copy
    State-->>Engine: StateSnapshot(label="before_merge")

    Engine->>State: set_global("progress", 100)
    Engine->>State: set_global("status", "error")

    Engine->>State: restore_snapshot(snapshot)
    State->>Snap: Load snapshot
    State->>State: Overwrite current state
    State-->>Engine: State restored to "before_merge"
```

### State Transformers

Register transformers for automatic state processing:

```python
state = GraphState()

# Register a transformer that runs on every set_global
state.add_transformer(
    key_pattern="*",
    transformer=lambda value: value.strip() if isinstance(value, str) else value
)

# Register a key-specific transformer
state.add_transformer(
    key_pattern="score",
    transformer=lambda v: max(0.0, min(1.0, float(v)))
)
```

---

## 9. Graph Validation

The `GraphValidator` runs a configurable pipeline of validation rules before execution, catching structural errors, type mismatches, and potential performance issues.

### Validation Flowchart

```mermaid
flowchart TD
    A[Receive Graph Data] --> B[Initialize Validation Rules]
    B --> C[Run RequiredFieldRule<br/>check mandatory fields]
    C --> D[Run TypeCheckRule<br/>validate node types]
    D --> E[Run EdgeValidationRule<br/>check edge references]
    E --> F[Run CycleDetection<br/>Kahn's + DFS]
    F --> G{Cycles Found?}
    G -->|Yes| H[Add ERROR: Cycles Detected]
    G -->|No| I[Run ConfigValidationRule]
    H --> I
    I --> J[Run PerformanceRule<br/>depth, fan-out, node count]
    J --> K[Run SecurityRule<br/>scan for suspicious patterns]
    K --> L[Run IsolationCheck<br/>find isolated/orphan nodes]
    L --> M[Compile ValidationResult]
    M --> N{Any ERROR Issues?}
    N -->|Yes| O[is_valid = False]
    N -->|No| P[is_valid = True]
    O --> Q[Return ValidationResult]
    P --> Q

    style H fill:#ffcdd2
    style Q fill:#c8e6c9
```

### Built-in Validation Rules

| Rule | Category | What It Checks |
|------|----------|----------------|
| `RequiredFieldRule` | TYPE | `graph_id`, `nodes`, `edges` present; each node has `type` |
| `TypeCheckRule` | TYPE | Node types in allowed set (agent, tool, condition, merge, transform) |
| `EdgeValidationRule` | EDGE | Edge source/target references exist; no duplicate edges |
| `CycleDetection` | STRUCTURE | Graph is a DAG; no cycles via Kahn's algorithm |
| `ConfigValidationRule` | CONFIG | `max_concurrent_nodes > 0`, timeouts positive, retry policy valid |
| `PerformanceRule` | PERFORMANCE | Graph depth < 50, max fan-out < 100, total nodes < 500 |
| `SecurityRule` | SECURITY | No suspicious executor names, no embedded secrets in parameters |
| `IsolationCheck` | STRUCTURE | Finds isolated nodes (no edges), orphan nodes (no incoming), dead-end nodes (no outgoing) |

### Custom Validation Rule

```python
from src.graphs.validator import ValidationRule, ValidationIssue, Severity, ValidationCategory

class MaxAgentCountRule(ValidationRule):
    rule_id = "max_agent_count"
    category = ValidationCategory.PERFORMANCE
    severity = Severity.WARNING

    def check(self, nodes, edges, config=None):
        issues = []
        agent_count = sum(1 for n in nodes.values() if n.get("type") == "agent")
        if agent_count > 10:
            issues.append(ValidationIssue(
                rule_id=self.rule_id,
                severity=self.severity,
                category=self.category,
                message=f"Graph has {agent_count} agent nodes (recommended max: 10)",
                node_id=None,
            ))
        return issues

validator = GraphValidator()
validator.add_rule(MaxAgentCountRule())
result = validator.validate(graph_data)
```

### Validation Result

| Field | Type | Description |
|-------|------|-------------|
| `issues` | `List[ValidationIssue]` | All found issues |
| `is_valid` | `bool` | False if any ERROR-severity issues |
| `nodes_checked` | `int` | Number of nodes examined |
| `edges_checked` | `int` | Number of edges examined |
| `rules_applied` | `int` | Number of validation rules executed |

---

## 10. Graph Visualization

`GraphVisualizer` renders graph structures as Mermaid, plain text, HTML, or JSON — with optional execution trace overlays and performance heatmaps.

### Render Format Options

```mermaid
graph LR
    subgraph "Input"
        G[GraphEngine]
    end

    subgraph "Render Formats"
        M[Mermaid<br/>for docs + READMEs]
        T[Text<br/>for terminal output]
        H[HTML<br/>for interactive views]
        J[JSON<br/>for programmatic use]
    end

    subgraph "Overlays"
        ET[Execution Trace<br/>show order + timing]
        PH[Performance Heatmap<br/>color-code by duration]
        ERR[Error Highlighting<br/>red nodes for failures]
    end

    G --> M
    G --> T
    G --> H
    G --> J
    ET --> M
    PH --> M
    ERR --> M
    ET --> T
    PH --> H
```

### Mermaid Output Example

```mermaid
graph TD
    A[fetch_data] -->|60s| B{validate}
    B -->|valid| C[process_a<br/>120s]
    B -->|valid| D[process_b<br/>90s]
    C --> E[merge_results]
    D --> E
    E --> F[format_output]

    style A fill:#c8e6c9
    style C fill:#ffcdd2
    style D fill:#fff9c4
    style E fill:#f8bbd0
    style F fill:#c8e6c9
```

### Execution Trace Overlay

Colors and labels indicate node execution status and duration:

| Color | Meaning |
|-------|---------|
| Green (`#c8e6c9`) | Completed successfully, fast (< avg) |
| Yellow (`#fff9c4`) | Completed successfully, slow (> avg) |
| Red (`#ffcdd2`) | Failed or timed out |
| Blue (`#bbdefb`) | Pending (not yet executed) |
| Gray (`#e0e0e0`) | Skipped (not in execution path) |

### Performance Heatmap

```python
visualizer = GraphVisualizer()
visualizer.overlay_execution_trace(execution_result.execution_order)
heatmap = visualizer.render_heatmap(execution_result.node_records)
# Returns Mermaid string with duration-based color coding
```

---

## 11. Graph Debugger

`GraphDebugger` provides step-through debugging with breakpoints, state inspection, and execution replay for diagnosing complex graph workflows.

### Debugger Architecture

```mermaid
graph TB
    subgraph "GraphDebugger"
        BS[DebugState<br/>IDLE | PAUSED | RUNNING | STOPPED]
        BP[Breakpoints<br/>by node, condition, state change]
        LOG[Event Log<br/>all debug events]
    end

    subgraph "Breakpoint Types"
        NB[Node Breakpoint<br/>pause before/after specific node]
        CB[Condition Breakpoint<br/>pause when expression is true]
        SB[State Breakpoint<br/>pause when state key changes]
    end

    subgraph "Debug Operations"
        STEP[step()<br/>execute one node]
        CONT[continue_execution()<br/>run until next breakpoint]
        INSPECT[inspect_state(node_id)<br/>view node's state]
        REPLAY[replay(from_snapshot)<br/>re-execute from checkpoint]
    end

    BS --> NB
    BS --> CB
    BS --> SB
    NB --> STEP
    CB --> CONT
    SB --> INSPECT
    LOG --> REPLAY

    style BS fill:#e1f5fe
    style STEP fill:#c8e6c9
    style CONT fill:#c8e6c9
```

### Debug Session Flow

```mermaid
sequenceDiagram
    participant User
    participant Debugger as GraphDebugger
    participant Engine as GraphEngine
    participant State as GraphState

    User->>Debugger: set_breakpoint(node="process_b")
    User->>Debugger: continue_execution()
    Debugger->>Engine: execute(starting from checkpoint)
    Engine->>Engine: execute node "fetch_data"
    Engine->>Engine: execute node "validate"
    Engine-->>Debugger: breakpoint hit: "process_b"
    Debugger-->>User: Paused at process_b

    User->>Debugger: inspect_state("process_b")
    Debugger->>State: get_node("process_b", "*")
    State-->>Debugger: {input: {...}, config: {...}}
    Debugger-->>User: StateInspection

    User->>Debugger: step()
    Debugger->>Engine: execute_node("process_b")
    Engine-->>Debugger: node complete
    Debugger-->>User: Step completed

    User->>Debugger: continue_execution()
    Engine->>Engine: execute remaining nodes
    Engine-->>Debugger: execution complete
    Debugger-->>User: Finished
```

### Breakpoint Types

| Type | Trigger | Use Case |
|------|---------|----------|
| Node Breakpoint | Before/after specific node | Inspect data flowing through a node |
| Condition Breakpoint | Expression evaluates to true | Pause when `severity > 8` |
| State Breakpoint | State key changes | Pause when `error_count` is set |

---

## 12. Graph Templates

Pre-built graph templates for common multi-agent workflow patterns.

### Pipeline Template

A linear chain of nodes — each step feeds the next.

```mermaid
graph LR
    A[Input] --> B[Step 1] --> C[Step 2] --> D[Step 3] --> E[Output]
```

```python
from src.graphs.templates import LinearPipeline

pipeline = LinearPipeline(
    steps=["fetch", "validate", "process", "output"],
    executor_factory=lambda step: create_executor(step),
)
graph = pipeline.build()
result = await graph.execute({"input": "raw data"})
```

### Map-Reduce Template

Fan out to parallel workers, then merge results.

```mermaid
graph TD
    A[Input] --> W1[Worker 1]
    A --> W2[Worker 2]
    A --> W3[Worker 3]
    W1 --> M[Merge]
    W2 --> M
    W3 --> M
    M --> B[Reduce] --> O[Output]
```

```python
from src.graphs.templates import MapReduceGraph

graph = MapReduceGraph(
    map_executor=process_item,
    reduce_executor=aggregate_results,
    max_workers=8,
)
result = await graph.execute({"items": [1, 2, 3, 4, 5]})
```

### Supervisor Template

A coordinator agent delegates work to worker agents and collects results.

```mermaid
graph TD
    S[Supervisor Agent] --> W1[Worker Agent 1]
    S --> W2[Worker Agent 2]
    S --> W3[Worker Agent 3]
    W1 --> M[Result Collector]
    W2 --> M
    W3 --> M
    M --> S
```

```python
from src.graphs.templates import SupervisorGraph

graph = SupervisorGraph(
    supervisor_agent="coordinator",
    worker_agents=["analyst_1", "analyst_2", "analyst_3"],
    collect_strategy="merge_dict",
)
result = await graph.execute({"task": "Analyze quarterly report"})
```

### Fan-Out Template

A single input fans out to many parallel branches, each producing an output.

```mermaid
graph TD
    A[Input] --> B1[Branch 1]
    A --> B2[Branch 2]
    A --> B3[Branch 3]
    A --> B4[Branch 4]
    B1 --> MERGE[Collect All]
    B2 --> MERGE
    B3 --> MERGE
    B4 --> MERGE
```

```yaml
# Fan-out YAML pattern
nodes:
  input:
    type: tool
    executor: data_loader
  branch_1:
    type: agent
    executor: analyzer_en
    depends_on: [input]
  branch_2:
    type: agent
    executor: analyzer_zh
    depends_on: [input]
  branch_3:
    type: agent
    executor: analyzer_es
    depends_on: [input]
  branch_4:
    type: agent
    executor: analyzer_fr
    depends_on: [input]
  collect:
    type: merge
    strategy: merge_dict
    depends_on: [branch_1, branch_2, branch_3, branch_4]
```

### Conditional Router Template

Route execution based on data-driven conditions.

```mermaid
graph TD
    A[Input] --> R{Router}
    R -->|priority >= 8| FAST[Fast Track]
    R -->|priority >= 4| NORMAL[Normal Track]
    R -->|priority < 4| SLOW[Slow Track]
    FAST --> M[Merge]
    NORMAL --> M
    SLOW --> M
    M --> O[Output]
```

---

## 13. Error Recovery

The graph engine provides per-node error handlers, fallback paths, and graph-level retry policies for robust workflow execution.

### Error Recovery Flowchart

```mermaid
flowchart TD
    A[Node Execution Fails] --> B{Error Type?}
    B -->|Timeout| C[Record NodeTimeoutError]
    B -->|Exception| D[Record Exception]
    B -->|Validation| E[Record Validation Error]

    C --> F{Retries Left?}
    D --> F
    E --> F

    F -->|Yes + FIXED| G[Wait fixed_delay]
    F -->|Yes + EXPONENTIAL| H[Wait delay * 2^attempt]
    F -->|Yes + LINEAR| I[Wait delay * attempt+1]
    F -->|No| J{on_error Handler?}

    G --> K[Retry Node Execution]
    H --> K
    I --> K
    K --> L{Success?}
    L -->|Yes| M[Record Success]
    L -->|No| F

    J -->|Yes| N[Execute on_error Callback]
    J -->|No| O{Fallback Path?}

    N --> P[Return Fallback Result]
    O -->|Yes| Q[Route to Fallback Node]
    O -->|No| R[Mark Node as Failed]
    R --> S{Graph-level Strategy?}
    S -->|Continue| T[Skip Node, Propagate Error]
    S -->|Abort| U[Halt Graph Execution]
    S -->|Graceful| V[Return Partial Results]

    M --> W[Continue Normal Execution]
    P --> W
    Q --> W

    style C fill:#ffcdd2
    style D fill:#ffcdd2
    style M fill:#c8e6c9
    style U fill:#ffcdd2
```

### Per-Node Error Handlers

```python
async def my_error_handler(node_id, error, input_data):
    """Called when a node fails after all retries."""
    return {
        "fallback": True,
        "output": {"error": str(error), "degraded": True},
    }

config = AgentNodeConfig(
    node_id="critical_step",
    agent_id="main_agent",
    on_error=my_error_handler,  # Returns fallback result
)
```

### Retry Policies

| Policy | Formula | Example (delay=1s) |
|--------|---------|---------------------|
| `NONE` | No retries | — |
| `FIXED` | `delay` | 1s, 1s, 1s |
| `EXPONENTIAL` | `delay * 2^attempt` | 1s, 2s, 4s |
| `LINEAR` | `delay * (attempt + 1)` | 1s, 2s, 3s |

### Graph-Level Retry

```python
from src.graphs.engine import GraphEngine, RetryPolicy

engine = GraphEngine(
    default_retry_policy=RetryPolicy.EXPONENTIAL,
    default_max_retries=3,
    default_retry_delay=1.0,
)
```

### Fallback Paths in YAML

```yaml
nodes:
  primary:
    type: agent
    executor: main_agent
    max_retries: 3
    retry_policy: exponential

  fallback:
    type: agent
    executor: backup_agent
    parameters:
      degraded: true

edges:
  - source: primary
    target: next_step
    condition: "success == true"
  - source: primary
    target: fallback
    condition: "success == false"
  - source: fallback
    target: next_step
```

---

## 14. API Reference

### GraphEngine

```python
class GraphEngine:
    def __init__(
        self,
        config: Optional[GraphConfig] = None,
        *,
        execution_mode: ExecutionMode = ExecutionMode.PARALLEL,
        default_retry_policy: RetryPolicy = RetryPolicy.NONE,
        default_max_retries: int = 3,
        default_retry_delay: float = 1.0,
    ): ...

    def add_node(self, node_id: str, executor: Callable, **kwargs) -> GraphNode: ...
    def remove_node(self, node_id: str) -> None: ...
    def add_edge(self, source_id: str, target_id: str) -> None: ...
    def remove_edge(self, source_id: str, target_id: str) -> None: ...
    def get_node(self, node_id: str) -> GraphNode: ...
    def get_all_nodes(self) -> Dict[str, GraphNode]: ...
    def get_root_nodes(self) -> List[str]: ...
    def get_leaf_nodes(self) -> List[str]: ...
    def get_downstream(self, node_id: str) -> Set[str]: ...
    def get_upstream(self, node_id: str) -> Set[str]: ...
    def topological_sort(self) -> List[str]: ...
    def get_execution_levels(self) -> List[List[str]]: ...
    def validate(self) -> List[str]: ...
    def execute(self, input_data: Optional[Dict] = None, **kwargs) -> GraphExecutionResult: ...
    def subgraph(self, node_ids: List[str]) -> GraphEngine: ...
    def clone(self) -> GraphEngine: ...
    def reset(self) -> None: ...
    def cancel(self) -> None: ...
    def on_event(self, handler: Callable) -> None: ...
    def to_dict(self) -> Dict: ...
```

### GraphDSLParser

```python
class GraphDSLParser:
    def __init__(self, base_dir: Optional[str] = None, *, strict: bool = True): ...
    def parse_string(self, content: str, format: str = "yaml") -> DSLGraphDefinition: ...
    def parse_file(self, file_path: str) -> DSLGraphDefinition: ...
    def parse_dict(self, data: Dict) -> DSLGraphDefinition: ...
    def to_yaml(self, graph_def: DSLGraphDefinition) -> str: ...
    def to_json(self, graph_def: DSLGraphDefinition) -> str: ...
    @classmethod
    def from_yaml_string(cls, content: str, **kwargs) -> DSLGraphDefinition: ...
    @classmethod
    def from_file(cls, file_path: str, **kwargs) -> DSLGraphDefinition: ...
```

### GraphValidator

```python
class GraphValidator:
    def __init__(self, *, strict: bool = True): ...
    def validate(self, graph_data: Dict, **kwargs) -> ValidationResult: ...
    def add_rule(self, rule: ValidationRule) -> None: ...
    def detect_cycles(self, nodes: Dict, edges: List) -> List[List[str]]: ...
    def find_reachable(self, nodes: Dict, edges: List, start: str) -> Set[str]: ...
    def find_isolated_nodes(self, nodes: Dict, edges: List) -> List[str]: ...
    def compute_node_depths(self, nodes: Dict, edges: List) -> Dict[str, int]: ...
```

### ParallelExecutor

```python
class ParallelExecutor:
    def __init__(self, max_concurrency: int = 8, **kwargs): ...
    def execute_batch(self, tasks: List[TaskDefinition], **kwargs) -> BatchResult: ...
    def execute_with_barriers(self, stages: List[List[TaskDefinition]], **kwargs) -> BatchResult: ...
    def execute_map(self, func: Callable, items: List, **kwargs) -> List: ...
    def execute_reduce(self, func: Callable, items: List, initial: Any = None) -> Any: ...
    def execute_map_reduce(self, map_fn: Callable, reduce_fn: Callable, items: List) -> Any: ...
    def pause(self) -> None: ...
    def resume(self) -> None: ...
    def cancel_all(self) -> None: ...
```

### ConditionalRouter

```python
class ConditionalRouter:
    def __init__(self, name: Optional[str] = None, **kwargs): ...
    def add_rule(self, rule: RouteRule) -> None: ...
    def remove_rule(self, rule_id: str) -> bool: ...
    def add_default(self, node_id: str, action: str = "goto") -> None: ...
    def route(self, context: Dict) -> RoutingResult: ...
    def evaluate_expression(self, expr: str, context: Dict) -> Any: ...
    def add_condition_rule(self, **kwargs) -> RouteRule: ...
    def reset(self) -> None: ...
```

### GraphState

```python
class GraphState:
    def __init__(self, *, transformer: Optional[StateTransformer] = None, max_snapshots: int = 50): ...
    def initialize(self, initial_state: Dict) -> None: ...
    def register_node(self, node_id: str) -> None: ...
    def get_global(self, key: str, default: Any = None) -> Any: ...
    def set_global(self, key: str, value: Any) -> None: ...
    def get_node(self, node_id: str, key: str, default: Any = None) -> Any: ...
    def set_node(self, node_id: str, key: str, value: Any) -> None: ...
    def get_edge(self, source: str, target: str, key: str) -> Any: ...
    def set_edge(self, source: str, target: str, key: str, value: Any) -> None: ...
    def create_snapshot(self, label: str = "") -> StateSnapshot: ...
    def restore_snapshot(self, snapshot: StateSnapshot) -> None: ...
    def get_change_log(self, **kwargs) -> List[StateChange]: ...
    def reset(self) -> None: ...
```

### Key Enums

| Enum | Values |
|------|--------|
| `ExecutionMode` | `SEQUENTIAL`, `PARALLEL`, `ADAPTIVE` |
| `RetryPolicy` | `NONE`, `FIXED`, `EXPONENTIAL`, `LINEAR` |
| `GraphNodeStatus` | `PENDING`, `RUNNING`, `COMPLETED`, `FAILED`, `TIMEOUT`, `SKIPPED`, `CANCELLED` |
| `MergeStrategy` | `MERGE_DICT`, `CONCAT`, `UNION`, `INTERSECT`, `FIRST`, `LAST`, `ZIP`, `CHAIN`, `GROUP_BY`, `CUSTOM` |
| `RenderFormat` | `MERMAID`, `TEXT`, `HTML`, `JSON` |
| `ComparisonOperator` | `EQ`, `NEQ`, `GT`, `GTE`, `LT`, `LTE`, `CONTAINS`, `STARTS_WITH`, `ENDS_WITH`, `MATCHES`, `IN`, `NOT_IN` |

### Exceptions

| Exception | When | Key Fields |
|-----------|------|------------|
| `DAGValidationError` | Cycles, missing nodes | `cycles: List[List[str]]` |
| `NodeTimeoutError` | Node exceeded timeout | `node_id`, `timeout_seconds` |
| `GraphTimeoutError` | Entire graph exceeded timeout | `graph_id`, `timeout_seconds` |
| `DSLParseError` | Invalid YAML/JSON syntax | `line`, `column` |
| `DSLValidationError` | Structural issues in DSL | `errors: List[str]` |
| `DSLImportError` | Import resolution failure | `path`, `reason` |

---

## 15. Examples

### Example 1: Simple Linear Pipeline

Fetch → Process → Output.

```yaml
graph_id: simple-pipeline
nodes:
  fetch:
    type: tool
    executor: http_fetch
    parameters:
      url: "https://api.example.com/data"
  process:
    type: agent
    executor: summarizer
    depends_on: [fetch]
  output:
    type: transform
    steps:
      - operation: pick
        params: { fields: [summary] }
    depends_on: [process]
edges:
  - source: fetch
    target: process
  - source: process
    target: output
```

### Example 2: Parallel Fan-Out / Fan-In

One input fans to three parallel workers, results merge.

```yaml
graph_id: fan-out
nodes:
  loader:
    type: tool
    executor: data_loader
  text_worker:
    type: agent
    executor: text_analyzer
    depends_on: [loader]
  image_worker:
    type: agent
    executor: image_analyzer
    depends_on: [loader]
  audio_worker:
    type: agent
    executor: audio_analyzer
    depends_on: [loader]
  merge:
    type: merge
    strategy: merge_dict
    depends_on: [text_worker, image_worker, audio_worker]
edges:
  - source: loader
    target: text_worker
  - source: loader
    target: image_worker
  - source: loader
    target: audio_worker
  - source: text_worker
    target: merge
  - source: image_worker
    target: merge
  - source: audio_worker
    target: merge
```

### Example 3: Conditional Branching

Route to different handlers based on severity.

```yaml
graph_id: severity-router
nodes:
  ingest:
    type: tool
    executor: event_ingester
  route:
    type: condition
    depends_on: [ingest]
    parameters:
      branches:
        - name: critical
          clauses:
            - { field: severity, op: gte, value: 9 }
          target: pagerduty_alert
          priority: 10
        - name: warning
          clauses:
            - { field: severity, op: gte, value: 5 }
          target: slack_notify
          priority: 5
        - name: info
          default: true
          target: log_only
      default_target: log_only
  pagerduty_alert:
    type: tool
    executor: pagerduty
  slack_notify:
    type: tool
    executor: slack_post
  log_only:
    type: tool
    executor: file_logger
edges:
  - source: ingest
    target: route
  - source: route
    target: pagerduty_alert
    condition: "severity >= 9"
  - source: route
    target: slack_notify
    condition: "severity >= 5 and severity < 9"
  - source: route
    target: log_only
```

### Example 4: Map-Reduce

Process a list of items in parallel, aggregate results.

```python
from src.graphs.engine import GraphEngine
from src.graphs.executor import ParallelExecutor

engine = GraphEngine()

async def process_item(item):
    return {"result": item * 2, "original": item}

async def aggregate(results):
    total = sum(r["result"] for r in results)
    return {"total": total, "count": len(results)}

engine.add_node("process", process_item)
engine.add_node("aggregate", aggregate)
engine.add_edge("process", "aggregate")

result = await engine.execute({"items": [1, 2, 3, 4, 5]})
# result.output_data == {"total": 30, "count": 5}
```

### Example 5: Supervisor Pattern

Coordinator agent dispatches to worker agents.

```yaml
graph_id: supervisor-pattern
nodes:
  coordinator:
    type: agent
    executor: supervisor_agent
    parameters:
      task: "Analyze this document from three perspectives"
  legal_analysis:
    type: agent
    executor: legal_agent
    depends_on: [coordinator]
  financial_analysis:
    type: agent
    executor: finance_agent
    depends_on: [coordinator]
  technical_analysis:
    type: agent
    executor: tech_agent
    depends_on: [coordinator]
  collect:
    type: merge
    strategy: concat
    depends_on: [legal_analysis, financial_analysis, technical_analysis]
edges:
  - source: coordinator
    target: legal_analysis
  - source: coordinator
    target: financial_analysis
  - source: coordinator
    target: technical_analysis
  - source: legal_analysis
    target: collect
  - source: financial_analysis
    target: collect
  - source: technical_analysis
    target: collect
```

### Example 6: Data Transformation Pipeline

Clean, transform, and format data between agent steps.

```yaml
graph_id: etl-pipeline
nodes:
  raw_fetch:
    type: tool
    executor: database_query
    parameters:
      query: "SELECT * FROM events WHERE date > '${start_date}'"
  clean:
    type: transform
    steps:
      - operation: pick
        params:
          fields: [id, name, timestamp, value]
      - operation: filter
        params:
          field: value
          op: gt
          value: 0
      - operation: cast
        params:
          types:
            value: float
            timestamp: datetime
    depends_on: [raw_fetch]
  analyze:
    type: agent
    executor: trend_analyzer
    depends_on: [clean]
  format:
    type: transform
    steps:
      - operation: template
        params:
          template: "Report: {analysis} | Period: {period}"
    depends_on: [analyze]
edges:
  - source: raw_fetch
    target: clean
  - source: clean
    target: analyze
  - source: analyze
    target: format
```

### Example 7: Error Recovery with Fallback

Primary agent fails, fallback agent takes over.

```yaml
graph_id: resilient-pipeline
nodes:
  primary:
    type: agent
    executor: gpt4_agent
    max_retries: 2
    retry_policy: exponential
    timeout_seconds: 30
  fallback:
    type: agent
    executor: haiku_agent
    parameters:
      degraded_mode: true
  next_step:
    type: tool
    executor: result_processor
edges:
  - source: primary
    target: next_step
    condition: "success == true"
  - source: primary
    target: fallback
    condition: "success == false"
  - source: fallback
    target: next_step
```

### Example 8: Multi-Stage with Barriers

Three stages with synchronization barriers between them.

```python
from src.graphs.executor import ParallelExecutor, TaskDefinition

executor = ParallelExecutor(max_concurrency=4)

stage1 = [
    TaskDefinition("fetch_a", fetch_a_coro, barrier_group="stage1"),
    TaskDefinition("fetch_b", fetch_b_coro, barrier_group="stage1"),
    TaskDefinition("fetch_c", fetch_c_coro, barrier_group="stage1"),
]
stage2 = [
    TaskDefinition("process_a", process_a_coro, barrier_group="stage2"),
    TaskDefinition("process_b", process_b_coro, barrier_group="stage2"),
]
stage3 = [
    TaskDefinition("merge", merge_coro, barrier_group="stage3"),
]

result = await executor.execute_with_barriers([stage1, stage2, stage3])
```

### Example 9: DSL with Imports

Composable graph from multiple files.

```yaml
# main-graph.yaml
graph_id: main-analysis
name: Multi-Modal Analysis Pipeline

imports:
  - ./graphs/text-analysis.yaml
  - ./graphs/image-analysis.yaml
  - ./graphs/audio-analysis.yaml

variables:
  model: gpt-4
  max_items: 50

nodes:
  input:
    type: tool
    executor: multi_modal_loader
    parameters:
      max_items: ${max_items}
  combine:
    type: merge
    strategy: merge_dict
    depends_on: [text_analyze, image_analyze, audio_analyze]
  report:
    type: transform
    steps:
      - operation: template
        params:
          template: "Analysis complete: {combine}"
    depends_on: [combine]

edges:
  - source: input
    target: text_analyze
  - source: input
    target: image_analyze
  - source: input
    target: audio_analyze
  - source: text_analyze
    target: combine
  - source: image_analyze
    target: combine
  - source: audio_analyze
    target: combine
  - source: combine
    target: report
```

### Example 10: Graph with State Snapshots

Save state at key points for debugging and replay.

```python
from src.graphs.engine import GraphEngine
from src.graphs.state import GraphState

engine = GraphEngine()
state = GraphState(max_snapshots=100)

engine.add_node("step1", step1_coro)
engine.add_node("step2", step2_coro)
engine.add_node("step3", step3_coro)
engine.add_edge("step1", "step2")
engine.add_edge("step2", "step3")

# Execute and capture snapshots
state.initialize({"counter": 0})
snap_before = state.create_snapshot("before_execution")

result = await engine.execute({"counter": 0})

# If step3 fails, restore and retry from step2
snap_mid = state.create_snapshot("after_step2")
state.restore_snapshot(snap_mid)
# Re-execute step3 with corrected input
```

### Example 11: Conditional Edge Routing

Edges with conditions for fine-grained flow control.

```yaml
graph_id: smart-routing
nodes:
  classify:
    type: agent
    executor: intent_classifier
  route_api:
    type: tool
    executor: api_handler
  route_db:
    type: tool
    executor: database_handler
  route_file:
    type: tool
    executor: file_handler
  respond:
    type: agent
    executor: response_generator
edges:
  - source: classify
    target: route_api
    condition: "intent == 'api_call'"
    label: "API intent"
  - source: classify
    target: route_db
    condition: "intent == 'query'"
    label: "DB query"
  - source: classify
    target: route_file
    condition: "intent == 'upload'"
    label: "File operation"
  - source: route_api
    target: respond
  - source: route_db
    target: respond
  - source: route_file
    target: respond
```

### Example 12: Validation Before Execution

Validate graph structure before running.

```python
from src.graphs.dsl import GraphDSLParser
from src.graphs.validator import GraphValidator
from src.graphs.engine import GraphEngine

# Parse
parser = GraphDSLParser(base_dir="./graphs")
graph_def = parser.parse_file("pipeline.yaml")

# Validate
validator = GraphValidator(strict=True)
result = validator.validate(graph_def.to_dict())

if not result.is_valid:
    for issue in result.issues:
        print(f"[{issue.severity}] {issue.message}")
else:
    # Build and execute
    engine = GraphEngine.from_definition(graph_def)
    output = await engine.execute({"input": "data"})
```

---

## See Also

- [Multi-Agentic-Engineering](Multi-Agentic-Engineering.md) — the four pillars overview
- [src/graphs/ARCHITECTURE.md](src/graphs/ARCHITECTURE.md) — internal module architecture
- [src/graphs/NODE_TYPES.md](src/graphs/NODE_TYPES.md) — detailed node type documentation
- [src/graphs/DSL_GUIDE.md](src/graphs/DSL_GUIDE.md) — full DSL syntax reference
- [src/graphs/API_REFERENCE.md](src/graphs/API_REFERENCE.md) — complete API reference
