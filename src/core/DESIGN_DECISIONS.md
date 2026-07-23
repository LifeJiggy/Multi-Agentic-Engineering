# Design Decisions

This document records the architectural decisions behind the core module, including rationale, tradeoffs, and alternatives considered.

## Agent Pattern Selection

```mermaid
flowchart TD
    Start[Need an Agent?] --> Q1{Task is deterministic?}
    Q1 -->|Yes| Q2{Has branching logic?}
    Q1 -->|No| Q3{Multi-step reasoning?}

    Q2 -->|No| R1[Simple Loop]
    Q2 -->|Yes| R2[Graph / DAG]

    Q3 -->|No| R4[Single Agent]
    Q3 -->|Yes| Q5{Needs coordination?}

    Q5 -->|No| R3[ReAct Agent]
    Q5 -->|Yes| Q6{Parallelizable?}

    Q6 -->|No| R5[Loop with Agent]
    Q6 -->|Yes| R6[Graph with Agent Nodes]

    style R1 fill:#2ecc71,color:#fff
    style R2 fill:#3498db,color:#fff
    style R3 fill:#e67e22,color:#fff
    style R4 fill:#9b59b6,color:#fff
    style R5 fill:#e74c3c,color:#fff
    style R6 fill:#1abc9c,color:#fff
```

### Decision: Protocol over ABC

```mermaid
flowchart TD
    subgraph "Why Protocol?"
        A[Protocol] --> B[Structural subtyping]
        A --> C[No inheritance required]
        A --> D[Third-party compatible]
        A --> E[Runtime checkable]
    end

    subgraph "Why NOT ABC?"
        F[ABC] --> G[Requires explicit inheritance]
        F --> H[Cannot wrap existing classes]
        F --> I[Breaks composition over inheritance]
        F --> J[Tight coupling to base class]
    end

    B --> K[Decision: Use Protocol]
    D --> K
    G --> K
    I --> K

    style K fill:#2ecc71,color:#fff
```

**Rationale:**
- Protocols enable **structural subtyping** — any class with the right methods satisfies the interface without inheriting from a base.
- Third-party libraries (e.g., `langchain`, `autogen`) can be wrapped without modification.
- `@runtime_checkable` allows `isinstance()` checks when needed for debugging.
- The tradeoff is less self-documenting than ABC, but the gain in flexibility is worth it for a plugin-oriented system.

**Alternative considered:** ABC with abstract methods — rejected because it forces all implementations to inherit from `src.core`, breaking composition patterns.

### Decision: Configuration Layering

```mermaid
flowchart TD
    A[Base config YAML] --> M[Deep Merge]
    B[Environment YAML] --> M
    C[.env file] --> M
    D[MAE_* env vars] --> M
    E[Programmatic overrides] --> M

    M --> F[Final Config]

    subgraph "Priority (highest wins)"
        P1[5: Programmatic overrides]
        P2[4: MAE_* env vars]
        P3[3: .env file]
        P4[2: Environment YAML]
        P5[1: Base YAML]
    end

    E --> P1
    D --> P2
    C --> P3
    B --> P4
    A --> P5

    style F fill:#2ecc71,color:#fff
```

**Rationale:**
- Environment-specific configs override base configs, enabling per-environment deployments.
- `.env` and `MAE_*` environment variables provide secrets injection without config file changes.
- Programmatic overrides allow test fixtures and programmatic configuration.
- Deep merge ensures nested structures (e.g., `agents.planner.model_id`) are merged correctly.

### Decision: Event-Driven Observability

```mermaid
flowchart TD
    subgraph "Tight Coupling (Rejected)"
        T1[Agent] -->|direct call| L1[Logger]
        T1 -->|direct call| M1[Metrics]
        T1 -->|direct call| A1[Alerting]
    end

    subgraph "Event Bus (Chosen)"
        T2[Agent] -->|emit event| E[EventBus]
        E -->|dispatch| L2[Logger]
        E -->|dispatch| M2[Metrics]
        E -->|dispatch| A2[Alerting]
        E -->|dispatch| U[User Handlers]
    end

    style E fill:#e74c3c,color:#fff
```

**Rationale:**
- Agents, Loops, and Tools emit events without knowing who listens.
- Monitoring, logging, and alerting are added/removed without modifying core components.
- Event history enables post-hoc debugging and audit trails.
- The tradeoff is slightly more complex debugging (events are fire-and-forget), mitigated by the event history buffer.

### Decision: Registry Pattern for Discovery

```mermaid
flowchart LR
    subgraph "Static (Rejected)"
        S1[Import all modules] --> S2[Hardcoded mapping]
        S2 --> S3[Fragile, tight coupling]
    end

    subgraph "Registry (Chosen)"
        R1[Plugin module] -->|register| R2[Registry]
        R3[Plugin module] -->|register| R2
        R4[Plugin module] -->|register| R2
        R2 -->|lookup by name| R5[Consumer]
        R2 -->|list all| R6[Dashboard]
    end

    style R2 fill:#e67e22,color:#fff
```

**Rationale:**
- Plugins self-register on import, keeping the core module agnostic to implementations.
- Model providers, tools, and agents are discovered at runtime.
- Metadata attached to registrations enables capability queries ("which tools support streaming?").
- The tradeoff is no compile-time checking of registrations — mitigated by validation on startup.

### Decision: Typed Exception Hierarchy

```mermaid
flowchart TD
    E[MAEError] --> E1[ModelError]
    E --> E2[AgentError]
    E --> E3[ToolError]
    E --> E4[GraphError]
    E --> E5[StorageError]
    E --> E6[ConfigError]
    E --> E7[SerializationError]

    E1 --> E11[ModelNotFoundError]
    E1 --> E12[ModelTimeoutError]
    E1 --> E13[ModelRateLimitError]

    E2 --> E21[AgentConfigError]
    E2 --> E22[AgentStateError]
    E2 --> E23[AgentBudgetExceededError]

    E3 --> E31[ToolNotFoundError]
    E3 --> E32[ToolExecutionError]
    E3 --> E33[ToolValidationError]

    style E fill:#9b59b6,color:#fff
```

**Rationale:**
- Callers can catch at the right granularity (`except ModelError` vs `except MAEError`).
- Each exception carries an `error_code`, `context` dict, and `recovery_hint` string.
- Error codes enable programmatic handling (e.g., retry on `MODEL_RATE_LIMIT`).
- Recovery hints provide actionable guidance for operators and developers.

### Decision: Middleware Chain Composition

```mermaid
flowchart TD
    subgraph "Individual Middleware"
        M1[LoggingMiddleware]
        M2[MetricsMiddleware]
        M3[AuthMiddleware]
        M4[RateLimitMiddleware]
    end

    subgraph "Chain Composition"
        M1 --> C[MiddlewareChain]
        M2 --> C
        M3 --> C
        M4 --> C
        C --> H[Handler]
    end

    subgraph "Execution Order"
        O1[Request → M3 → M4 → M1 → M2 → Handler]
        O2[Response ← M2 ← M1 ← M4 ← M3 ← Handler]
    end

    C --> O1
    C --> O2

    style C fill:#f39c12,color:#fff
```

**Rationale:**
- Cross-cutting concerns (logging, auth, rate limiting) are composed, not scattered.
- Priority-based ordering ensures auth runs before rate limiting.
- Each middleware can short-circuit (return early) or transform the request/response.
- The tradeoff is debugging complexity — mitigated by logging middleware and chain inspection.

## Type System Design

### Dataclass vs Pydantic vs TypedDict

| Criteria | Dataclass | Pydantic | TypedDict |
|----------|-----------|----------|-----------|
| Runtime validation | No | Yes | No |
| Serialization | Manual | Built-in | No |
| Dependency | stdlib | pydantic | stdlib |
| Performance | Fast | Medium | Fast |
| IDE support | Excellent | Good | Excellent |

**Decision:** `dataclasses` with custom serialization utilities. Pydantic was rejected to avoid a heavy dependency. The custom `serialization.py` module provides JSON conversion for dataclasses, enums, and datetime objects.

### Dict[str, Any] vs Strongly Typed Returns

The interfaces use `Dict[str, Any]` for method returns rather than strongly typed result objects. This is intentional:
- Agents and tools are heterogeneous — their results vary by implementation.
- Strongly typed returns would require a separate type for every method of every interface.
- The tradeoff is weaker type safety, mitigated by documentation and runtime validation in `serialization.py`.
