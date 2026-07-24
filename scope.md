# Scope — Multi-Agentic-Engineering

## Who This Is For

**For Users:** Understand what the system does and doesn't do, so you can plan your integration correctly.

**For Contributors:** Understand boundaries and extension points, so you can contribute without breaking the architecture.

---

## Scope Statement

Multi-Agentic-Engineering is a **server-side Python framework** for building and orchestrating AI agents. It provides the infrastructure layer — not the application layer.

```mermaid
graph TB
    subgraph "FRAMEWORK BOUNDARY"
        direction TB
        IN[What We Build]
        OUT[What Others Build]
    end

    IN --> |Provides| API[REST API]
    IN --> |Provides| SDK[Python/TS SDKs]
    IN --> |Provides| AGENTS[Agent Framework]
    IN --> |Provides| EVAL[Evaluation Tools]

    OUT --> |Application Layer| UI[Chatbot UI]
    OUT --> |Application Layer| DASH[Admin Dashboard]
    OUT --> |Infrastructure| K8S[Kubernetes]
    OUT --> |Infrastructure| CI[CI/CD Pipeline]
    OUT --> |Domain| BIZ[Business Logic]
```

---

## What's In Scope

### Core Framework (20 Modules)

```mermaid
graph TB
    subgraph "IN SCOPE"
        direction TB
        subgraph "Foundation"
            C[core/]
            M[memory/]
            S[storage/]
            U[utils/]
        end
        subgraph "Intelligence"
            MD[models/]
            PR[prompts/]
            AG[agents/]
            LP[loops/]
            GR[graphs/]
            TL[tools/]
        end
        subgraph "Governance"
            RU[rules/]
            SK[skills/]
            TS[tasks/]
            KN[knowledge/]
        end
        subgraph "Optimization"
            TK[token_optimization/]
            SE[self_evolution/]
            HK[hooks/]
        end
        subgraph "Operations"
            EV[eval/]
            SV[server/]
            CT[context/]
        end
    end
```

### In Scope: Detailed Breakdown

```mermaid
graph LR
    subgraph "Agent Patterns"
        A1[ReAct]
        A2[Plan-Execute]
        A3[Reflect]
        A4[Tree-of-Thought]
        A5[MCTS]
        A6[Supervisor]
    end

    subgraph "Model Providers"
        M1[Claude]
        M2[GPT]
        M3[Gemini]
        M4[Mistral]
        M5[Llama]
        M6[DeepSeek]
        M7[Qwen]
        M8[Cohere]
        M9[Grok]
        M10[Together]
        M11[Ollama]
    end

    subgraph "Tool Adapters"
        T1[Claude Code]
        T2[Codex]
        T3[OpenCode]
        T4[Cursor]
        T5[Copilot]
        T6[Aider]
        T7[Cline]
        T8[Continue]
        T9[Windsurf]
        T10[Sourcegraph]
        T11[Devin]
        T12[SWE-Agent]
        T13[AutoCodeRover]
        T14[OpenHands]
        T15[Agentless]
    end

    subgraph "Storage Backends"
        ST1[SQLite]
        ST2[PostgreSQL]
        ST3[Redis]
        ST4[Vector Store]
        ST5[File System]
    end
```

| Category | Included | Excluded |
|----------|----------|----------|
| **Agent Patterns** | ReAct, Plan-Execute, Reflect, ToT, MCTS, Supervisor | Custom domain-specific agents |
| **Model Providers** | Claude, GPT, Gemini, Mistral, Llama, DeepSeek, Qwen, Cohere, Grok, Together, Ollama | Fine-tuning, training, hosting |
| **Tool Adapters** | Claude Code, Codex, OpenCode, Cursor, Copilot, Aider, Cline, Continue, Windsurf, Sourcegraph, Devin, SWE-Agent, AutoCodeRover, OpenHands, Agentless | Custom IDE plugins |
| **Storage Backends** | SQLite, PostgreSQL, Redis, Vector (Chroma/Qdrant/Pinecone), File | MongoDB, DynamoDB, Cassandra |
| **Prompt Patterns** | Templates, Few-Shot, CoT, Persona, Chaining, Safety | Domain-specific prompt libraries |
| **Evaluation** | Relevance, Accuracy, Safety, Latency metrics; Benchmarks; Regression | Human evaluation, A/B testing UI |
| **API Server** | REST endpoints, WebSocket, Auth, Rate Limiting | GraphQL, gRPC |
| **SDKs** | Python (sync+async), TypeScript | Go, Rust, Java SDKs |

---

## Interfaces & Contracts

```mermaid
classDiagram
    class ModelProvider {
        <<protocol>>
        +model_id: str
        +config: ModelConfig
        +generate(messages) str
        +generate_stream(messages) AsyncIterator
        +count_tokens(text) int
        +estimate_cost(usage) float
        +health_check() bool
    }

    class Agent {
        <<protocol>>
        +agent_id: str
        +state: AgentState
        +config: AgentConfig
        +init(context) void
        +think(observation) dict
        +act(plan) dict
        +observe(result) dict
        +finish() dict
        +run(task) dict
    }

    class Tool {
        <<protocol>>
        +tool_id: str
        +name: str
        +description: str
        +status: ToolStatus
        +execute(input) dict
        +validate_input(input) bool
        +get_schema() dict
        +health_check() bool
    }

    class Loop {
        <<protocol>>
        +loop_id: str
        +state: LoopState
        +config: LoopConfig
        +step(state) dict
        +should_continue(state) bool
        +checkpoint() Checkpoint
        +resume(checkpoint) void
    }

    class Graph {
        <<protocol>>
        +graph_id: str
        +config: GraphConfig
        +validate() bool
        +execute(input) dict
        +get_node(id) GraphNode
        +get_execution_trace() list
    }

    class Memory {
        <<protocol>>
        +store(key, value) void
        +retrieve(key) Any
        +search(query) list
        +consolidate() void
    }

    class Evaluator {
        <<protocol>>
        +metric_name: str
        +score(prediction, reference) float
        +batch_score(predictions, references) list
    }
```

---

## What's NOT In Scope

### Explicit Exclusions

```mermaid
graph TB
    subgraph "EXCLUDED"
        direction TB
        EX1[Frontend/UI]
        EX2[Model Training]
        EX3[Infrastructure]
        EX4[Model Hosting]
        EX5[IDE Integration]
        EX6[Mobile]
        EX7[Real-time Collaboration]
        EX8[Multi-tenancy]
        EX9[Billing/Payments]
        EX10[User Management]
    end

    subgraph "Reasons"
        R1[Framework only]
        R2[Uses existing models]
        R3[No Docker/K8s in framework]
        R4[Connects to hosted APIs]
        R5[Adapters exist, no plugins]
        R6[Server-side only]
        R7[Single-tenant design]
        R8[Add at application layer]
        R9[Cost tracking only]
        R10[API key auth only]
    end

    EX1 --> R1
    EX2 --> R2
    EX3 --> R3
    EX4 --> R4
    EX5 --> R5
    EX6 --> R6
    EX7 --> R7
    EX8 --> R8
    EX9 --> R9
    EX10 --> R10
```

| Category | Reason |
|----------|--------|
| **Frontend/UI** | Framework only; no chatbot, dashboard, or admin UI |
| **Model Training** | Uses existing models; no fine-tuning or training |
| **Infrastructure** | No Docker, Kubernetes, CI/CD in the framework itself |
| **Model Hosting** | Connects to hosted APIs; does not run models |
| **IDE Integration** | Adapters exist; no IDE plugins or extensions |
| **Mobile** | Server-side only |
| **Real-time Collaboration** | Single-tenant design |
| **Multi-tenancy** | Single-tenant; add at application layer |
| **Billing/Payments** | Cost tracking only; no payment processing |
| **User Management** | API key auth only; no user registration/login |

---

## Scope Control

### Change Request Process

```mermaid
graph TB
    REQ[Change Request] --> TYPE{Type?}

    TYPE -->|New Module| M1[Must serve 3+ existing modules]
    TYPE -->|New Provider| M2[Must implement ModelProvider protocol]
    TYPE -->|New Tool| M3[Must implement Tool protocol]
    TYPE -->|New Pattern| M4[Must follow BaseAgent lifecycle]
    TYPE -->|New Metric| M5[Must integrate with EvalPipeline]

    M1 --> APPROVE{Approved?}
    M2 --> APPROVE
    M3 --> APPROVE
    M4 --> APPROVE
    M5 --> APPROVE

    APPROVE -->|Yes| IMPLEMENT[Implement]
    APPROVE -->|No| REJECT[Reject with Rationale]

    IMPLEMENT --> TEST[Write Tests]
    TEST --> DOC[Write Documentation]
    DOC --> REVIEW[Code Review]
    REVIEW --> MERGE[Merge]
```

| Change Type | Requirement |
|-------------|-------------|
| **New Module** | Must serve 3+ existing modules |
| **New Model Provider** | Must implement `ModelProvider` protocol |
| **New Tool Adapter** | Must implement `Tool` protocol |
| **New Agent Pattern** | Must follow `BaseAgent` lifecycle |
| **New Metric** | Must integrate with `EvalPipeline` |

---

## Dependencies

```mermaid
graph TB
    subgraph "Runtime"
        PY[Python 3.11+]
    end

    subgraph "Optional Dependencies"
        FAST[FastAPI]
        HTTP[httpx]
        PYD[pydantic]
        TIK[tiktoken]
        AF[aiofiles]
    end

    subgraph "Fallback Implementations"
        FB1[stdlib http.client]
        FB2[stdlib json]
        FB3[stdlib hashlib]
        FB4[stdlib sqlite3]
        FB5[stdlib logging]
    end

    PY --> FAST
    PY --> HTTP
    PY --> PYD
    PY --> TIK
    PY --> AF

    FAST -.->|Not installed| FB1
    HTTP -.->|Not installed| FB2
    TIK -.->|Not installed| FB3
```

| Dependency | Type | Purpose | Fallback |
|------------|------|---------|----------|
| Python 3.11+ | Runtime | Core language | Required |
| FastAPI | Optional | API server | None (server won't start) |
| httpx | Optional | HTTP client | stdlib http.client |
| pydantic | Optional | Data validation | Manual validation |
| tiktoken | Optional | OpenAI token counting | Character-based estimation |
| aiofiles | Optional | Async file I/O | stdlib open() |

---

## Quality Gates

```mermaid
graph TB
    subgraph "Quality Gates"
        Q1[Type Hints]
        Q2[Docstrings]
        Q3[Unit Tests]
        Q4[Integration Tests]
        Q5[No Hardcoding]
        Q6[Structured Logging]
        Q7[Error Handling]
        Q8[Thread Safety]
        Q9[Documentation]
        Q10[Mermaid Diagrams]
    end

    Q1 --> |Check| T1[mypy --strict]
    Q2 --> |Check| T2[pydocstyle]
    Q3 --> |Check| T3[pytest --cov=80]
    Q4 --> |Check| T4[pytest -m integration]
    Q5 --> |Check| T5[No magic numbers]
    Q6 --> |Check| T6[logging.getLogger]
    Q7 --> |Check| T7[Custom exceptions]
    Q8 --> |Check| T8[threading.RLock]
    Q9 --> |Check| T9[4 .md files per module]
    Q10 --> |Check| T10[classDiagram/graph]
```

Every module must pass:
- [ ] Type hints on all public APIs
- [ ] Docstrings on all classes and public methods
- [ ] Unit tests with 80%+ coverage
- [ ] No hardcoded values (all configurable)
- [ ] Structured logging
- [ ] Error handling with custom exceptions
- [ ] Thread safety where applicable
- [ ] Documentation with Mermaid diagrams

---

## Scope Boundaries

```mermaid
graph TB
    subgraph "Framework Scope"
        FS[Multi-Agentic-Engineering]
    end

    subgraph "Integration Points"
        IP1[External APIs]
        IP2[External Databases]
        IP3[External Tools]
        IP4[External Models]
    end

    subgraph "What We Provide"
        WP1[Standardized Interfaces]
        WP2[Adapter Patterns]
        WP3[Configuration Options]
        WP4[Extension Points]
    end

    subgraph "What We Don't Provide"
        WN1[API Keys]
        WN2[Database Setup]
        WN3[Tool Installation]
        WN4[Model Training]
    end

    FS --> IP1
    FS --> IP2
    FS --> IP3
    FS --> IP4

    IP1 --> WP1
    IP2 --> WP2
    IP3 --> WP3
    IP4 --> WP4

    IP1 -.->|User provides| WN1
    IP2 -.->|User provides| WN2
    IP3 -.->|User provides| WN3
    IP4 -.->|User provides| WN4
```

---

## Scope Metrics

| Dimension | Current | Target |
|-----------|---------|--------|
| Modules | 20 | 20 |
| Source Files | 316 | 300+ |
| Source Lines | 157,843 | 150K+ |
| Documentation Files | 80 | 80+ |
| Test Files | 27 | 25+ |
| Model Providers | 15 | 15+ |
| Tool Adapters | 15 | 15+ |
| Agent Patterns | 6 | 6 |
| Storage Backends | 5 | 5+ |
| Hook Types | 12 | 10+ |
| Rule Types | 10 | 10+ |
| Metric Types | 4 | 4+ |
