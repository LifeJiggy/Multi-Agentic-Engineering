# DSL Guide

## Overview

The Graph DSL (Domain-Specific Language) allows you to define graph structures declaratively in YAML or JSON. The `GraphDSLParser` translates these definitions into executable graph structures with full support for variable interpolation, imports, conditional nodes, and parallel branches.

## DSL Structure

```mermaid
flowchart TD
    A[DSL Definition File<br/>YAML or JSON] --> B[GraphDSLParser]
    B --> C[Variable Interpolation<br/>${var} syntax]
    C --> D[Import Resolution<br/>include/import directives]
    D --> E[Node Parsing<br/>type, executor, params]
    D --> F[Edge Parsing<br/>source → target]
    E --> G[depends_on → edges<br/>auto-edge generation]
    F --> G
    G --> H[Validation<br/>cycle, type, structure checks]
    H --> I[DSLGraphDefinition<br/>ready for execution]

    style A fill:#e8eaf6
    style I fill:#c8e6c9
```

## YAML Syntax Reference

### Minimal Graph

```yaml
graph_id: my-graph
name: Simple Pipeline
nodes:
  start:
    type: generic
    executor: process_input
  end:
    type: generic
    executor: format_output
edges:
  - source: start
    target: end
```

### Full Graph Definition

```yaml
graph_id: advanced-pipeline
name: Advanced Processing Pipeline
description: Multi-stage data processing with branching
version: "1.0"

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

nodes:
  fetch_data:
    type: tool
    executor: http_fetch
    parameters:
      url: "${base_url}/v1/data"
      batch_size: ${batch_size}
      timeout: 30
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
      task: "Summarize the following: {input}"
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
  - source: validate
    target: process_b
    condition: "valid == true"
  - source: process_a
    target: merge_results
  - source: process_b
    target: merge_results
  - source: merge_results
    target: format_output
```

## JSON Syntax Reference

```json
{
  "graph_id": "json-graph",
  "name": "JSON Definition",
  "variables": {
    "model": "gpt-4",
    "batch_size": 50
  },
  "nodes": {
    "fetch": {
      "type": "tool",
      "executor": "http_fetch",
      "parameters": {
        "url": "${base_url}/data",
        "batch_size": "${batch_size}"
      },
      "timeout_seconds": 60
    },
    "process": {
      "type": "agent",
      "executor": "summarizer",
      "depends_on": ["fetch"],
      "parameters": {
        "model": "${model}"
      }
    },
    "output": {
      "type": "transform",
      "depends_on": ["process"],
      "steps": [
        {
          "operation": "pick",
          "params": {"fields": ["result"]}
        }
      ]
    }
  },
  "edges": [
    {"source": "fetch", "target": "process"},
    {"source": "process", "target": "output"}
  ]
}
```

## Variable Interpolation

The DSL supports three forms of variable references:

| Syntax | Description | Example |
|--------|-------------|---------|
| `${var_name}` | Variable from the `variables` section | `${model}` |
| `${var_name\|default}` | Variable with fallback default | `${timeout\|30}` |
| `${env:VAR_NAME}` | Environment variable | `${env:API_KEY}` |

### Nested Interpolation

```yaml
variables:
  api_host: api.example.com
  api_port: 443
  endpoint: "https://${api_host}:${api_port}/v1"

nodes:
  fetch:
    parameters:
      url: "${endpoint}/data"
```

### Default Values

```yaml
variables:
  # model has no default; will warn if missing
  # batch_size has a default of 50
  batch_size: 50

nodes:
  process:
    parameters:
      batch_size: ${batch_size|50}
      max_tokens: ${max_tokens|1024}
```

## Node Types

```mermaid
graph LR
    subgraph "Node Type Comparison"
        A[Agent] -->|"Delegates to"| B[LLM Agent]
        C[Tool] -->|"Delegates to"| D[Tool Instance]
        E[Condition] -->|"Evaluates"| F[Boolean Logic]
        G[Merge] -->|"Combines"| H[Parallel Outputs]
        I[Transform] -->|"Processes"| J[Data Pipeline]
    end

    subgraph "Execution Flow"
        K[Receive Input] --> L{Node Type}
        L -->|Agent| M[Format Task → Agent.run]
        L -->|Tool| N[Map Params → Tool.execute]
        L -->|Condition| O[Evaluate Clauses → Select Branch]
        L -->|Merge| P[Collect Inputs → Apply Strategy]
        L -->|Transform| Q[Apply Steps Sequentially]
        M --> R[Return Output]
        N --> R
        O --> R
        P --> R
        Q --> R
    end
```

### Agent Node

```yaml
nodes:
  summarize:
    type: agent
    executor: summarizer_agent
    parameters:
      model: ${model}
      task_template: "Summarize: {input}"
      input_key: input
      output_key: summary
    timeout_seconds: 120
    max_retries: 2
```

### Tool Node

```yaml
nodes:
  fetch:
    type: tool
    executor: http_client
    parameters:
      url: "https://api.example.com/data"
      method: GET
      headers:
        Authorization: "Bearer ${env:API_TOKEN}"
    input_mapping:
      query: params.search
    output_mapping:
      results: data.items
    timeout_seconds: 30
```

### Condition Node

```yaml
nodes:
  check_quality:
    type: condition
    executor: quality_checker
    parameters:
      branches:
        - name: high_quality
          condition: "score > 0.8"
          target: accept
        - name: low_quality
          condition: "score < 0.3"
          target: reject
        - name: review_needed
          default: true
          target: human_review
```

### Merge Node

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

### Transform Node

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
            name: str
```

## Conditional Nodes and Edges

### Conditional Edge Routing

```yaml
edges:
  - source: validate
    target: process_a
    condition: "valid == true and priority == 'high'"
    label: "high-priority valid"
  - source: validate
    target: process_b
    condition: "valid == true and priority != 'high'"
    label: "standard valid"
  - source: validate
    target: error_handler
    condition: "valid == false"
    label: "validation failed"
```

### Inline Condition Nodes

```yaml
nodes:
  router:
    type: condition
    parameters:
      rules:
        - id: urgent
          target: fast_track
          conditions:
            - field: priority
              op: gte
              value: 8
          priority: 10
        - id: normal
          target: standard_track
          priority: 0
      default_target: standard_track
```

## Parallel Branches

```mermaid
graph TD
    START([start]) --> A[fetch_data]
    A --> B1[process_text]
    A --> B2[process_images]
    A --> B3[process_audio]
    B1 --> MERGE[combine_results]
    B2 --> MERGE
    B3 --> MERGE
    MERGE --> OUTPUT([output])

    style B1 fill:#bbdefb
    style B2 fill:#bbdefb
    style B3 fill:#bbdefb
    style MERGE fill:#c8e6c9
```

```yaml
nodes:
  start:
    type: tool
    executor: data_loader

  process_text:
    type: agent
    executor: text_analyzer
    depends_on: [start]

  process_images:
    type: agent
    executor: image_analyzer
    depends_on: [start]

  process_audio:
    type: agent
    executor: audio_analyzer
    depends_on: [start]

  combine_results:
    type: merge
    strategy: merge_dict
    wait_for_all: true
    depends_on: [process_text, process_images, process_audio]

  output:
    type: transform
    steps:
      - operation: pick
        params:
          fields: [text_result, image_result, audio_result]
    depends_on: [combine_results]
```

## Import / Include Directives

Compose graphs from multiple files:

```yaml
graph_id: main-pipeline
name: Main Pipeline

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
  # Nodes from imported files are merged here
  # Use same graph_id references to connect
```

### Import Path Resolution

- **Relative paths** resolve from the importing file's directory
- **Absolute paths** are supported directly
- **Circular imports** are detected and rejected
- **Duplicate node IDs** from imports cause an error in strict mode

## Shorthand Syntax

### Edge Shorthand

```yaml
edges:
  - "fetch -> process -> output"
```

Equivalent to:

```yaml
edges:
  - source: fetch
    target: process
  - source: process
    target: output
```

### depends_on Shorthand

```yaml
nodes:
  process:
    type: agent
    executor: analyzer
    depends_on: [fetch, validate]
```

Auto-generates edges: `fetch → process` and `validate → process`.

## Parser Configuration

```python
from src.graphs.dsl import GraphDSLParser

# Strict mode (default) - raises on any validation error
parser = GraphDSLParser(
    base_dir="/path/to/graphs",
    strict=True,
    allow_unknown_types=False,
)

# Lenient mode - logs warnings instead of raising
parser = GraphDSLParser(
    strict=False,
    allow_unknown_types=True,
)

# Parse from string
graph_def = parser.parse_string(yaml_content, format="yaml")

# Parse from file
graph_def = parser.parse_file("pipeline.yaml")

# Parse from dict
graph_def = parser.parse_dict(raw_dict)

# Serialize
yaml_str = parser.to_yaml(graph_def)
json_str = parser.to_json(graph_def)
```

## Error Handling

| Exception | When | Details |
|-----------|------|---------|
| `DSLParseError` | Invalid YAML/JSON syntax | Includes line/column info |
| `DSLValidationError` | Structural issues (cycles, missing refs) | List of all errors |
| `DSLImportError` | Import resolution failure | Path + reason |

## Best Practices

1. **Use variables** for all configurable values (URLs, models, timeouts)
2. **Use depends_on** for simple linear chains; use explicit edges for complex DAGs
3. **Set appropriate timeouts** on I/O-bound nodes (tool nodes) vs compute-bound nodes (agent nodes)
4. **Use merge nodes** at convergence points of parallel branches
5. **Validate early** - parse and validate in development before deploying
6. **Version your graphs** using the `version` field for backward compatibility
7. **Tag nodes** for filtering and selective execution
