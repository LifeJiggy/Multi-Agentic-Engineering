# Data Flow Documentation

This document traces how data moves through the MAE System core components, from initial configuration loading through request processing to final evaluation.

## Request Lifecycle

```mermaid
sequenceDiagram
    participant User as User / Caller
    participant CM as ConfigManager
    participant Reg as Registry
    participant Agent as Agent
    participant Model as ModelProvider
    participant Tool as Tool
    participant Loop as Loop
    participant Mem as Memory
    participant Eval as Evaluator
    participant Bus as EventBus

    User->>CM: load configuration
    CM->>CM: parse sources (YAML/JSON/env)
    CM->>CM: merge layers (base → env → override)
    CM->>CM: expand environment variables
    CM->>CM: validate against schemas
    CM-->>User: ConfigManager ready

    User->>Reg: register components
    Reg->>Reg: store agent/tool/model instances
    Reg-->>User: registries populated

    User->>Agent: run(task)
    Agent->>Bus: emit AGENT_START
    Agent->>CM: get agent config
    CM-->>Agent: AgentConfig
    Agent->>Mem: load prior context
    Mem-->>Agent: context dict

    loop Reasoning Loop
        Agent->>Agent: think(observation)
        Agent->>Bus: emit AGENT_THINK
        Agent->>Model: generate(messages)
        Model-->>Agent: completion text
        Agent->>Agent: act(plan)
        Agent->>Bus: emit TOOL_CALL
        Agent->>Tool: execute(input_data)
        Tool-->>Agent: result dict
        Agent->>Agent: observe(result)
        Agent->>Bus: emit AGENT_OBSERVE
        Agent->>Mem: store(intermediate)
        alt Max steps reached
            Agent->>Loop: should_continue → false
        else Goal not met
            Agent->>Loop: should_continue → true
        end
    end

    Agent->>Agent: finish()
    Agent->>Bus: emit AGENT_FINISH
    Agent->>Mem: store(final_output)
    Agent-->>User: result dict

    User->>Eval: score(prediction, reference)
    Eval-->>User: EvalResult
```

## Configuration Loading and Validation

```mermaid
flowchart TD
    A[Start] --> B[Create ConfigManager]
    B --> C[Add Sources]
    C --> C1[.env file - priority 0]
    C --> C2[yaml config - priority 10]
    C --> C3[env vars MAE_* - priority 20]
    C --> C4[programmatic overrides - priority 30]

    C1 --> D[Sort by Priority]
    C2 --> D
    C3 --> D
    C4 --> D

    D --> E[Load each source]
    E --> F{Source exists?}
    F -->|No| G[Log warning, skip]
    F -->|Yes| H[Parse format]
    H --> H1{Format?}
    H1 -->|YAML| I1[yaml.safe_load]
    H1 -->|JSON| I2[json.loads]
    H1 -->|ENV| I3[parse key=value]
    H1 -->|TOML| I4[tomllib.loads]

    I1 --> J[Deep merge into result]
    I2 --> J
    I3 --> J
    I4 --> J

    G --> K{More sources?}
    J --> K
    K -->|Yes| E
    K -->|No| L[Expand env vars ${VAR:default}]

    L --> M[Apply env overrides]
    M --> N[Apply programmatic overrides]
    N --> O[Compute checksum]
    O --> P[Validate against schemas]
    P --> Q{Errors?}
    Q -->|Yes| R[Return ConfigValidation list]
    Q -->|No| S[Store merged config]
    S --> T[Notify change callbacks]
    T --> U[Return config dict]
```

## Data Transformation Pipeline

```mermaid
flowchart LR
    subgraph "Input Processing"
        A[Raw Task String] --> B[Tokenize]
        B --> C[Apply Template]
        C --> D[System Prompt + User Task]
    end

    subgraph "Model Interaction"
        D --> E[Message List]
        E --> F[Token Count Check]
        F --> G{Within Budget?}
        G -->|No| H[Truncate / Summarize]
        G -->|Yes| I[Send to Model]
        H --> I
        I --> J[Raw Completion]
    end

    subgraph "Output Processing"
        J --> K[Parse Response]
        K --> L[Extract Tool Calls]
        L --> M[Validate Tool Schema]
        M --> N[Serialize Arguments]
        N --> O[Tool Execution]
        O --> P[Parse Tool Result]
        P --> Q[Store in Memory]
    end

    subgraph "Evaluation"
        Q --> R[Format EvalResult]
        R --> S[Compute Metrics]
        S --> T[Update Token Usage]
        T --> U[Store Checkpoint]
    end
```

## Event Flow Pattern

```mermaid
flowchart TD
    subgraph "Event Sources"
        A1[Agent.start] -->|AGENT_START| E[EventBus]
        A2[Agent.think] -->|AGENT_THINK| E
        A3[Agent.act] -->|TOOL_CALL| E
        A4[Agent.observe] -->|AGENT_OBSERVE| E
        A5[Agent.finish] -->|AGENT_FINISH| E
        L1[Loop.step] -->|LOOP_STEP| E
        L2[Loop.checkpoint] -->|LOOP_CHECKPOINT| E
        T1[Tool.execute] -->|TOOL_START| E
        T2[Tool.execute complete] -->|TOOL_COMPLETE| E
        T3[Tool.error] -->|TOOL_ERROR| E
    end

    E --> F1[Logging Handler]
    E --> F2[Metrics Handler]
    E --> F3[Alerting Handler]
    E --> F4[History Buffer]
    E --> F5[Custom Handlers]

    F1 --> G1[Write to log file]
    F2 --> G2[Increment counters]
    F3 --> G3[Check thresholds]
    F4 --> G4[Ring buffer storage]
    F5 --> G5[User-defined logic]
```

## Middleware Execution Order

```mermaid
flowchart TD
    A[Incoming Request] --> B[Middleware Chain Entry]
    B --> C[AuthMiddleware]
    C --> D[RateLimitMiddleware]
    D --> E[LoggingMiddleware]
    E --> F[MetricsMiddleware]
    F --> G[Core Handler]
    G --> H[F MetricsMiddleware]
    H --> I[F LoggingMiddleware]
    I --> J[F RateLimitMiddleware]
    J --> K[F AuthMiddleware]
    K --> L[Response to Caller]

    style C fill:#e74c3c,color:#fff
    style D fill:#e67e22,color:#fff
    style E fill:#3498db,color:#fff
    style F fill:#2ecc71,color:#fff
    style G fill:#9b59b6,color:#fff
```

## Serialization Flow

```mermaid
flowchart LR
    A[dataclass instance] --> B[DataclassSerializer]
    B --> C{Field type?}
    C -->|primitive| D[Direct JSON]
    C -->|Enum| E[e.value]
    C -->|datetime| F[ISO 8601 string]
    C -->|nested dataclass| G[Recursive serialize]
    C -->|list| H[Map over items]
    C -->|dict| I[Map over values]
    C -->|UUID| J[str conversion]
    C -->|bytes| K[Base64 encode]
    C -->|set| L[Convert to list]
    D --> M[JSON dict]
    E --> M
    F --> M
    G --> M
    H --> M
    I --> M
    J --> M
    K --> M
    L --> M
    M --> N[json.dumps with custom encoder]
```
