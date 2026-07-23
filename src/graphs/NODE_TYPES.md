# Node Types Documentation

## Node Type Comparison

| Feature | Agent | Tool | Condition | Merge | Transform |
|---------|-------|------|-----------|-------|-----------|
| **Purpose** | Delegate to LLM agent | Execute tool function | Branch routing | Combine parallel outputs | Data transformation |
| **Input** | Task string + context | Mapped parameters | Evaluation context | Multiple upstream outputs | Single data payload |
| **Output** | Agent response dict | Tool result dict | Branch selection | Merged data dict | Transformed data |
| **Timeout** | High (120s default) | Low (30s default) | Low (10s default) | Medium (60s default) | Low (10s default) |
| **Retries** | 2 default | 3 default | 0 default | 0 default | 0 default |
| **Parallel** | Yes | Yes | No (routing) | No (sync point) | Yes |
| **State** | Reads/writes global | Reads/writes global | Reads context | Reads upstream | Reads/writes global |

## Mermaid Comparison Matrix

```mermaid
graph TB
    subgraph "Agent Node"
        A1[Input: Task + Context] --> A2[Agent.run]
        A2 --> A3[Output: Response Dict]
    end

    subgraph "Tool Node"
        T1[Input: Mapped Params] --> T2[Tool.execute]
        T2 --> T3[Output: Result Dict]
    end

    subgraph "Condition Node"
        C1[Input: Context] --> C2[Evaluate Clauses]
        C2 --> C3[Output: Selected Branch]
    end

    subgraph "Merge Node"
        M1[Input: N Upstream Outputs] --> M2[Apply Strategy]
        M2 --> M3[Output: Combined Dict]
    end

    subgraph "Transform Node"
        TR1[Input: Data Payload] --> TR2[Apply Steps Seq]
        TR2 --> TR3[Output: Transformed Data]
    end

    style A2 fill:#c5cae9
    style T2 fill:#b2dfdb
    style C2 fill:#fff9c4
    style M2 fill:#f8bbd0
    style TR2 fill:#d1c4e9
```

## Agent Node

### Purpose

Wraps an agent instance (LLM-backed) as a graph node. Handles lifecycle management, task formatting, input/output mapping, and error recovery.

### Execution Flow

```mermaid
flowchart TD
    A[Receive Input Dict] --> B[Preprocess Hook]
    B --> C[Format Task Template]
    C --> D[Agent.init Context]
    D --> E[Agent.run Task]
    E --> F{Success?}
    F -->|Yes| G[Postprocess Hook]
    F -->|No| H{Retries Left?}
    H -->|Yes| I[Wait Retry Delay]
    I --> E
    H -->|No| J[on_error Hook]
    J --> K[Return Error Result]
    G --> L[Map Output Keys]
    L --> M[Return AgentNodeResult]

    style E fill:#c5cae9
    style M fill:#c8e6c9
    style K fill:#ffcdd2
```

### Configuration

```python
@dataclass
class AgentNodeConfig:
    node_id: str
    agent_id: str = ""                   # Agent identifier
    task_template: str = "{input}"       # Task format string
    input_key: str = "input"             # Key to extract from input
    output_key: str = "output"           # Key to place in output
    timeout_seconds: float = 120.0       # Execution timeout
    max_retries: int = 2                 # Retry attempts
    retry_delay: float = 1.0             # Delay between retries
    pass_full_context: bool = False      # Pass all input to agent
    context_keys: Optional[List[str]] = None  # Specific keys to pass
    preprocess: Optional[Callable] = None     # Input transform
    postprocess: Optional[Callable] = None    # Output transform
    on_error: Optional[Callable] = None       # Error fallback
```

### Result

```python
@dataclass
class AgentNodeResult:
    node_id: str
    agent_id: str
    success: bool
    output: Dict[str, Any]
    error: Optional[str]
    duration_ms: float
    retry_count: int
    token_usage: Optional[Dict[str, int]]
```

### Usage Example

```python
from src.graphs.nodes.agent import AgentNode, AgentNodeConfig

config = AgentNodeConfig(
    node_id="summarize",
    agent_id="summarizer-v2",
    task_template="Summarize the following document:\n{document}",
    input_key="document",
    output_key="summary",
    timeout_seconds=180,
    max_retries=3,
)

node = AgentNode(config, agent=my_agent)
result = await node.execute({"document": long_text})
```

---

## Tool Node

### Purpose

Wraps a tool instance (API call, file operation, computation) as a graph node. Handles parameter mapping, input validation, timeout enforcement, and error recovery.

### Execution Flow

```mermaid
flowchart TD
    A[Receive Input Dict] --> B[Input Mapping]
    B --> C[Merge Static Params]
    C --> D[Preprocess Hook]
    D --> E{Validate Input?}
    E -->|Yes| F[Tool.validate_input]
    E -->|No| G[Tool.execute]
    F -->|Valid| G
    F -->|Invalid| H[Return Error]
    G --> I{Success?}
    I -->|Yes| J[Postprocess Hook]
    I -->|No| K{Retries Left?}
    K -->|Yes| L[Wait Retry Delay]
    L --> G
    K -->|No| M[on_error Hook]
    M --> H
    J --> N[Output Mapping]
    N --> O[Return ToolNodeResult]

    style G fill:#b2dfdb
    style O fill:#c8e6c9
    style H fill:#ffcdd2
```

### Configuration

```python
@dataclass
class ToolNodeConfig:
    node_id: str
    tool_id: str = ""                             # Tool identifier
    input_mapping: Optional[Dict[str, str]] = None # Map input keys to param names
    output_mapping: Optional[Dict[str, str]] = None # Map tool output keys
    static_params: Dict[str, Any] = field(default_factory=dict)  # Fixed parameters
    timeout_seconds: float = 30.0                  # Execution timeout
    max_retries: int = 3                           # Retry attempts
    retry_delay: float = 0.5                       # Delay between retries
    validate_input: bool = True                    # Run input validation
    on_error: Optional[Callable] = None            # Error fallback
    preprocess: Optional[Callable] = None          # Input transform
    postprocess: Optional[Callable] = None         # Output transform
```

### Result

```python
@dataclass
class ToolNodeResult:
    node_id: str
    tool_id: str
    success: bool
    output: Dict[str, Any]
    error: Optional[str]
    duration_ms: float
    retry_count: int
    input_params: Dict[str, Any]
```

### Usage Example

```python
from src.graphs.nodes.tool import ToolNode, ToolNodeConfig

config = ToolNodeConfig(
    node_id="fetch_data",
    tool_id="http_client",
    input_mapping={
        "url": "endpoint",
        "search": "query",
    },
    static_params={
        "method": "GET",
        "timeout": 30,
    },
    output_mapping={
        "body": "response_data",
        "status": "http_status",
    },
)

node = ToolNode(config, tool=http_client)
result = await node.execute({"url": "https://api.example.com", "search": "test"})
```

---

## Condition Node

### Purpose

Evaluates boolean expressions to determine which downstream branch(es) to activate. Supports complex logic with AND/OR/NOT, field comparisons, regex matching, and custom evaluators.

### Execution Flow

```mermaid
flowchart TD
    A[Receive Context Dict] --> B[Load Branch Definitions]
    B --> C[Evaluate Branch 1 Condition]
    C --> D{Branch 1 Match?}
    D -->|Yes| E[Add to Selected Branches]
    D -->|No| F[Evaluate Branch 2 Condition]
    E --> F
    F --> G{Branch 2 Match?}
    G -->|Yes| H[Add to Selected Branches]
    G -->|No| I[More Branches?]
    H --> I
    I -->|Yes| C
    I -->|No| J{Any Branch Selected?}
    J -->|Yes| K[Return Selected Branches]
    J -->|No| L[Return Default Branch]

    style K fill:#fff9c4
    style L fill:#fff9c4
```

### Condition Operators

| Operator | Description | Example |
|----------|-------------|---------|
| `eq` | Equals | `score eq 100` |
| `ne` | Not equals | `status ne "error"` |
| `gt` | Greater than | `score gt 0.8` |
| `gte` | Greater or equal | `count gte 10` |
| `lt` | Less than | `latency lt 100` |
| `lte` | Less or equal | `errors lte 3` |
| `contains` | Contains substring | `message contains "error"` |
| `starts_with` | String starts with | `path starts_with "/api"` |
| `ends_with` | String ends with | `file ends_with ".json"` |
| `regex` | Regex match | `email regex "^[a-z]+@"` |
| `is_empty` | Empty string/list/dict | `name is_empty` |
| `is_not_empty` | Not empty | `results is_not_empty` |
| `in` | Membership | `status in ["active", "pending"]` |
| `not_in` | Not membership | `role not_in ["admin"]` |
| `type_is` | Type check | `value type_is int` |

### Composition Patterns

#### Multi-Branch Router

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

#### Fallback Chain

```mermaid
graph LR
    INPUT([input]) --> C1{severity >= 9?}
    C1 -->|Yes| URGENT[urgent_handler]
    C1 -->|No| C2{severity >= 5?}
    C2 -->|Yes| WARNING[warning_handler]
    C2 -->|No| C3{severity >= 1?}
    C3 -->|Yes| INFO[info_handler]
    C3 -->|No| NONE[no_op]
```

---

## Merge Node

### Purpose

Synchronizes parallel branches by collecting outputs from multiple upstream nodes and combining them into a single output using configurable strategies.

### Execution Flow

```mermaid
flowchart TD
    A[Receive Inputs from N Upstream Nodes] --> B{Wait for All?}
    B -->|Yes| C[Collect All Inputs]
    B -->|No| D[Wait for Threshold]
    C --> E{Input Count Check}
    D --> E
    E -->|Expected| F[Apply Merge Strategy]
    E -->|Partial OK| F
    E -->|Missing| G{Allow Partial?}
    G -->|Yes| F
    G -->|No| H[Return Error]
    F --> I{Strategy}
    I -->|MERGE_DICT| J[Dict Merge]
    I -->|CONCAT| K[List Concatenation]
    I -->|UNION| L[Set Union]
    I -->|INTERSECT| M[Set Intersection]
    I -->|FIRST| N[Take First]
    I -->|LAST| O[Take Last]
    I -->|ZIP| P[Zip Lists]
    I -->|CHAIN| Q[Chain Iterables]
    I -->|GROUP_BY| R[Group by Key]
    I -->|CUSTOM| S[Custom Merger]
    J --> T[Optional: Filter None]
    K --> T
    L --> T
    M --> T
    N --> T
    O --> T
    P --> T
    Q --> T
    R --> T
    S --> T
    T --> U[Optional: Deduplicate]
    U --> V[Optional: Sort Keys]
    V --> W[Return MergeResult]

    style F fill:#f8bbd0
    style W fill:#c8e6c9
```

### Merge Strategies

| Strategy | Description | Input Type | Output Type |
|----------|-------------|------------|-------------|
| `MERGE_DICT` | Deep merge dictionaries | `List[Dict]` | `Dict` |
| `CONCAT` | Concatenate lists | `List[List]` | `List` |
| `UNION` | Set union of elements | `List[Set/List]` | `Set` |
| `INTERSECT` | Set intersection | `List[Set/List]` | `Set` |
| `FIRST` | Take first non-None | `List[Any]` | `Any` |
| `LAST` | Take last non-None | `List[Any]` | `Any` |
| `ZIP` | Zip lists element-wise | `List[List]` | `List[Tuple]` |
| `CHAIN` | Chain iterables | `List[Iterable]` | `List` |
| `GROUP_BY` | Group items by key | `List[Dict]` | `Dict[str, List]` |
| `CUSTOM` | Custom merger function | `Any` | `Any` |

### Configuration

```python
@dataclass
class MergeNodeConfig:
    node_id: str
    strategy: MergeStrategy = MergeStrategy.MERGE_DICT
    expected_inputs: Optional[int] = None
    timeout_seconds: float = 60.0
    wait_for_all: bool = True
    allow_partial: bool = False
    partial_threshold: float = 0.5
    key_prefix: bool = True
    custom_merger: Optional[Callable] = None
    filter_none: bool = True
    deduplicate: bool = False
    sort_keys: bool = False
```

### Composition Patterns

#### Fan-Out / Fan-In

```mermaid
graph TD
    INPUT([input]) --> A[process_a]
    INPUT --> B[process_b]
    INPUT --> C[process_c]
    A --> MERGE[merge_results]
    B --> MERGE
    C --> MERGE
    MERGE --> OUTPUT([output])

    style MERGE fill:#f8bbd0
```

#### Cascade Merge

```mermaid
graph LR
    A --> M1[merge_1]
    B --> M1
    M1 --> M2[merge_2]
    C --> M2
    M2 --> OUTPUT([output])
```

---

## Transform Node

### Purpose

Applies a pipeline of data transformation steps between graph nodes. Supports field mapping, filtering, sorting, aggregation, type casting, and custom transforms.

### Execution Flow

```mermaid
flowchart TD
    A[Receive Data] --> B[Initialize Pipeline]
    B --> C[Get Next Step]
    C --> D{Step Condition Met?}
    D -->|Yes| E[Apply Operation]
    D -->|No| F[Skip Step]
    E --> G{More Steps?}
    F --> G
    G -->|Yes| C
    G -->|No| H[Return Transformed Data]

    style E fill:#d1c4e9
    style H fill:#c8e6c9
```

### Transform Operations

| Operation | Description | Key Params |
|-----------|-------------|------------|
| `map_fields` | Remap field values | `mapping: Dict[str, str]` |
| `filter` | Filter list items | `field, op, value` |
| `rename` | Rename dictionary keys | `mapping: Dict[str, str]` |
| `pick` | Select specific fields | `fields: List[str]` |
| `omit` | Exclude specific fields | `fields: List[str]` |
| `flatten` | Flatten nested structures | `separator: str` |
| `unflatten` | Expand dot-notation keys | `separator: str` |
| `group` | Group items by key | `key: str` |
| `sort` | Sort items | `field, order` |
| `aggregate` | Compute aggregations | `field, function` |
| `cast` | Type conversion | `types: Dict[str, type]` |
| `default` | Set default values | `defaults: Dict[str, Any]` |
| `split` | Split string to list | `field, separator` |
| `join` | Join list to string | `field, separator` |
| `template` | String template | `template: str` |
| `custom` | Custom function | `func: Callable` |
| `chain` | Chain sub-operations | `steps: List[TransformStep]` |

### Composition Patterns

#### ETL Pipeline

```mermaid
graph LR
    RAW([raw data]) --> PICK[pick fields]
    PICK --> FILTER[filter invalid]
    FILTER --> RENAME[rename keys]
    RENAME --> CAST[type cast]
    CAST --> CLEAN([clean data])
```

#### Data Enrichment

```mermaid
graph TD
    INPUT([input]) --> T1[Pick core fields]
    T1 --> T2[Add defaults]
    T2 --> T3[Flatten nested]
    T3 --> T4[Sort by priority]
    T4 --> OUTPUT([enriched data])
```

---

## Composition Patterns

### Linear Pipeline

```yaml
nodes:
  fetch:
    type: tool
    executor: http_fetch
  validate:
    type: tool
    executor: schema_check
    depends_on: [fetch]
  process:
    type: agent
    executor: analyzer
    depends_on: [validate]
  output:
    type: transform
    steps: [...]
    depends_on: [process]
```

### Parallel Fan-Out

```yaml
nodes:
  input:
    type: tool
    executor: loader
  worker_a:
    type: agent
    executor: text_processor
    depends_on: [input]
  worker_b:
    type: agent
    executor: image_processor
    depends_on: [input]
  worker_c:
    type: agent
    executor: audio_processor
    depends_on: [input]
  merge:
    type: merge
    strategy: merge_dict
    depends_on: [worker_a, worker_b, worker_c]
```

### Conditional Branching

```yaml
nodes:
  classify:
    type: condition
    parameters:
      branches:
        - name: urgent
          clauses:
            - { field: priority, op: gte, value: 8 }
          target: fast_track
        - name: normal
          default: true
          target: standard_track
  fast_track:
    type: agent
    executor: urgent_handler
  standard_track:
    type: agent
    executor: normal_handler
```

### Supervisor Pattern

```yaml
nodes:
  supervisor:
    type: agent
    executor: coordinator
    parameters:
      task: "Dispatch work to workers"
  worker_1:
    type: tool
    executor: task_runner
    depends_on: [supervisor]
  worker_2:
    type: tool
    executor: task_runner
    depends_on: [supervisor]
  results:
    type: merge
    strategy: concat
    depends_on: [worker_1, worker_2]
```
