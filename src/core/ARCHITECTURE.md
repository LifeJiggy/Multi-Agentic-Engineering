# Core Module Architecture

The `src/core/` module is the foundational layer of the Multi-Agent Engineering (MAE) System. It defines all interfaces, types, configuration management, and pluggable registries that every other module depends on.

## Component Overview

```mermaid
classDiagram
    class ModelProvider {
        <<interface>>
        +model_id: str
        +config: ModelConfig
        +generate(messages, temperature, max_tokens) str
        +generate_stream(messages, temperature, max_tokens) AsyncIterator~str~
        +count_tokens(text) int
        +estimate_cost(usage) float
        +health_check() bool
    }

    class Agent {
        <<interface>>
        +agent_id: str
        +state: AgentState
        +config: AgentConfig
        +init(context) None
        +think(observation) dict
        +act(plan) dict
        +observe(action_result) dict
        +finish() dict
        +run(task) dict
        +on_event(handler) None
    }

    class Tool {
        <<interface>>
        +tool_id: str
        +name: str
        +description: str
        +status: ToolStatus
        +execute(input_data) dict
        +validate_input(input_data) bool
        +get_schema() dict
        +health_check() bool
    }

    class Loop {
        <<interface>>
        +loop_id: str
        +state: LoopState
        +config: LoopConfig
        +step(state) dict
        +should_continue(state) bool
        +checkpoint() Checkpoint
        +resume(checkpoint) None
        +on_event(handler) None
    }

    class Graph {
        <<interface>>
        +graph_id: str
        +config: GraphConfig
        +validate() bool
        +execute(input_data) dict
        +get_node(node_id) GraphNode
        +get_execution_trace() list
    }

    class GraphNode {
        <<interface>>
        +node_id: str
        +status: GraphNodeStatus
        +execute(input_data) dict
        +validate() bool
    }

    class Memory {
        <<interface>>
        +store(key, value, metadata) None
        +retrieve(key) Optional~Any~
        +search(query, limit) list
        +consolidate() None
    }

    class Evaluator {
        <<interface>>
        +metric_name: str
        +score(prediction, reference, context) float
        +batch_score(predictions, references, contexts) list
    }

    class Registry {
        +name: str
        +register(key, item, **metadata) None
        +get(key) Optional~Any~
        +has(key) bool
        +list_keys() list
        +unregister(key) bool
        +clear() None
    }

    class ConfigManager {
        +environment: str
        +is_loaded: bool
        +add_source(path, format, priority, watch) None
        +load() dict
        +get(key, default, required) Any
        +validate(schema_name) list
        +export(format) str
        +snapshot() dict
    }

    Agent --> ModelProvider : uses
    Agent --> Tool : uses
    Loop --> Agent : orchestrates
    Loop --> Memory : checkpoints to
    Graph --> GraphNode : contains
    Graph --> Tool : nodes may use
    Evaluator --> Agent : scores output
    ConfigManager --> Registry : populates
```

## Data Flow

```mermaid
flowchart LR
    subgraph Input Layer
        A[User Task] --> B[ConfigManager]
        B --> C[Agent Config]
        B --> D[Model Config]
        B --> E[Tool Config]
    end

    subgraph Core Engine
        C --> F[Agent]
        D --> G[ModelProvider]
        E --> H[Tool Registry]
        F -->|init| I[Loop]
        I -->|step| J{Continue?}
        J -->|yes| F
        J -->|no| K[Result]
        F -->|calls| H
        H -->|executes| L[Tool]
        L -->|returns| F
        F -->|stores| M[Memory]
    end

    subgraph Orchestration
        K --> N[Graph]
        N --> O[GraphNode A]
        N --> P[GraphNode B]
        N --> Q[GraphNode C]
        O --> P
        P --> Q
        Q --> R[Evaluator]
        R --> S[EvalResult]
    end

    subgraph Cross-Cutting
        F -->|emits| T[Event Bus]
        I -->|emits| T
        L -->|emits| T
        T --> U[Event History]
    end
```

## Dependency Graph

```mermaid
flowchart TD
    types["types.py<br/>Shared type definitions"]
    interfaces["interfaces.py<br/>Protocol definitions"]
    config["config.py<br/>Configuration management"]
    registry["registry.py<br/>Component registries"]
    events["events.py<br/>Event bus &amp; pub/sub"]
    exceptions["exceptions.py<br/>Exception hierarchy"]
    serialization["serialization.py<br/>JSON serialization"]
    middleware["middleware.py<br/>Middleware chain"]

    types --> interfaces
    types --> config
    interfaces --> registry
    config --> registry
    types --> events
    events --> middleware
    types --> exceptions
    exceptions --> middleware
    types --> serialization
    serialization --> config
    serialization --> events

    style types fill:#4a90d9,color:#fff
    style interfaces fill:#7b68ee,color:#fff
    style config fill:#2ecc71,color:#fff
    style registry fill:#e67e22,color:#fff
    style events fill:#e74c3c,color:#fff
    style exceptions fill:#9b59b6,color:#fff
    style serialization fill:#1abc9c,color:#fff
    style middleware fill:#f39c12,color:#fff
```

## Module Responsibilities

| Module | Purpose | Key Types |
|--------|---------|-----------|
| `types.py` | Shared enums, dataclasses, and constants | `AgentState`, `LoopState`, `ModelConfig`, `Event`, `Checkpoint` |
| `interfaces.py` | Protocol definitions for all pluggable components | `ModelProvider`, `Agent`, `Tool`, `Loop`, `Graph`, `Memory`, `Evaluator` |
| `config.py` | YAML/JSON/TOML config loading, validation, hot-reload | `ConfigManager`, `ConfigSchema`, `ConfigWatcher` |
| `registry.py` | Named component registries for dependency lookup | `Registry`, `model_registry`, `tool_registry`, `agent_registry` |
| `events.py` | Async publish/subscribe event bus | `EventBus`, `EventType`, `EventFilter` |
| `exceptions.py` | Typed exception hierarchy with error codes | `MAEError`, `ModelError`, `AgentError`, `ToolError` |
| `serialization.py` | JSON serialization with custom encoders | `JSONEncoder`, `DataclassSerializer`, `SchemaValidator` |
| `middleware.py` | Composable middleware chain for cross-cutting concerns | `Middleware`, `MiddlewareChain`, `LoggingMiddleware` |

## Design Principles

1. **Protocol-First**: All core interfaces are `typing.Protocol` — implementations don't need to inherit from a base class, enabling duck-typing and third-party compatibility.

2. **Configuration-Driven**: Every component is configured through `ConfigManager`, supporting environment variables, YAML/JSON files, and programmatic overrides.

3. **Event-Observable**: Agents, Loops, and Tools emit events through the `EventBus`, enabling monitoring, logging, and debugging without coupling components.

4. **Registry-Based Lookup**: Components are discovered through typed registries (`model_registry`, `tool_registry`, etc.), enabling plugin-style extensibility.

5. **Layered Exceptions**: Every module has its own exception subclass with error codes and recovery suggestions, allowing callers to handle errors at the right granularity.
