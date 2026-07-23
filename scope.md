# Scope — Multi-Agentic-Engineering

## Scope Statement

Multi-Agentic-Engineering is a **server-side Python framework** for building and orchestrating AI agents. It provides the infrastructure layer — not the application layer.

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

### In Scope: Detailed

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

### Interfaces & Contracts

The system defines clear interfaces for extension:

```mermaid
classDiagram
    class ModelProvider {
        <<protocol>>
        +generate(messages) str
        +generate_stream(messages) AsyncIterator
        +count_tokens(text) int
        +health_check() bool
    }
    class Agent {
        <<protocol>>
        +init(context) void
        +think(observation) dict
        +act(plan) dict
        +observe(result) dict
        +finish() dict
    }
    class Tool {
        <<protocol>>
        +execute(input) dict
        +validate_input(input) bool
        +get_schema() dict
        +health_check() bool
    }
    class Loop {
        <<protocol>>
        +step(state) dict
        +should_continue(state) bool
        +checkpoint() Checkpoint
        +resume(checkpoint) void
    }
    class Graph {
        <<protocol>>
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
```

## What's NOT In Scope

### Explicit Exclusions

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

### Boundary Decisions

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

## Scope Control

### Change Request Process

1. **New Module** — Must serve 3+ existing modules
2. **New Model Provider** — Must implement `ModelProvider` protocol
3. **New Tool Adapter** — Must implement `Tool` protocol
4. **New Agent Pattern** — Must follow `BaseAgent` lifecycle
5. **New Metric** — Must integrate with `EvalPipeline`

### Dependencies

| Dependency | Type | Purpose |
|------------|------|---------|
| Python 3.11+ | Runtime | Core language |
| FastAPI | Optional | API server |
| httpx | Optional | HTTP client |
| pydantic | Optional | Data validation |
| tiktoken | Optional | OpenAI token counting |
| aiofiles | Optional | Async file I/O |

All optional dependencies have fallback implementations using stdlib only.

### Quality Gates

Every module must pass:
- [ ] Type hints on all public APIs
- [ ] Docstrings on all classes and public methods
- [ ] Unit tests with 80%+ coverage
- [ ] No hardcoded values (all configurable)
- [ ] Structured logging
- [ ] Error handling with custom exceptions
- [ ] Thread safety where applicable
- [ ] Documentation with Mermaid diagrams
