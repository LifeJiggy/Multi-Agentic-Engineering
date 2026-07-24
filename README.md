# Multi-Agentic-Engineering

A production-grade engineering system for **Prompt Engineering**, **Agentic Systems**, **Loop Engineering**, and **Graph Orchestration** across 15+ AI tools and 15+ model providers.

> **[Purpose](purpose.md)** — Why this exists and who it's for
> **[Goal](goal.md)** — What we're building and success criteria
> **[Scope](scope.md)** — What's in and out of bounds
> **[Brain](brain.md)** — How the system makes decisions

```mermaid
graph TB
    subgraph "Multi-Agentic-Engineering"
        direction TB
        CORE[Core Layer]
        MEMORY[Memory System]
        STORAGE[Storage Layer]
        PROMPTS[Prompt Engineering]
        AGENTS[Agentic Systems]
        LOOPS[Loop Engineering]
        GRAPHS[Graph Orchestration]
        TOOLS[Tool Integrations]
        MODELS[Model Providers]
        CONTEXT[Context Management]
        RULES[Rule Engine]
        EVAL[Evaluation Framework]
        SERVER[API Server]
    end

    CORE --> MEMORY
    CORE --> STORAGE
    CORE --> RULES
    PROMPTS --> AGENTS
    AGENTS --> LOOPS
    LOOPS --> GRAPHS
    AGENTS --> TOOLS
    AGENTS --> MODELS
    AGENTS --> CONTEXT
    GRAPHS --> AGENTS
    EVAL --> PROMPTS
    EVAL --> AGENTS
    SERVER --> ALL[All Modules]
```

## What This Is

Multi-Agentic-Engineering is **not** a chatbot wrapper or a simple API client. It is a full engineering system — a framework for designing, building, testing, deploying, and continuously improving AI agent architectures at scale.

The system provides:
- **20 production modules** with 316 Python source files
- **80 documentation files** with Mermaid architecture diagrams
- **27 test files** covering unit, integration, and E2E scenarios
- **15 agentic tool integrations** (Claude Code, Codex, OpenCode, Cursor, Copilot, Aider, Cline, Continue, Windsurf, Sourcegraph, Devin, SWE-Agent, AutoCodeRover, OpenHands, Agentless)
- **15+ model provider adapters** (Claude, GPT, Gemini, Mistral, Llama, DeepSeek, Qwen, Cohere, Grok, Together AI, Ollama)

## Purpose

**For Users:** Ship production AI agent systems in days, not months. One interface for 15+ models, 15+ tools, 6 agent patterns, and full cost/safety observability.

**For Contributors:** Maintain a modular, well-documented, type-safe codebase where every module has clear interfaces, comprehensive tests, and Mermaid architecture diagrams.

```mermaid
graph LR
    subgraph "The Problem"
        P1[Fragmented APIs]
        P2[Months of Plumbing]
        P3[No Safety]
    end

    subgraph "The Solution"
        S1[Unified Interface]
        S2[Days to Production]
        S3[Built-in Safety]
    end

    P1 -->|Through Multi-Agentic-Engineering| S1
    P2 -->|Through Multi-Agentic-Engineering| S2
    P3 -->|Through Multi-Agentic-Engineering| S3
```

**Key value propositions:**
- **Unified:** One interface for 15+ models, 15+ tools, 6 agent patterns
- **Reliable:** Checkpoint/resume, circuit breakers, fallback chains, audit trails
- **Intelligent:** Cost tracking, self-evolution, pattern learning, performance analytics
- **Safe:** Injection detection, content filtering, PII protection, jailbreak prevention

See [purpose.md](purpose.md) for the full mission statement and value proposition.

## Goals

| Goal | User Impact | Contributor Impact |
|------|-------------|-------------------|
| **G1: Universal Orchestration** | Build agents across any model/tool | Clear interfaces, easy extension |
| **G2: Production Reliability** | Deploy with confidence | Error handling, logging, tests |
| **G3: Cost Intelligence** | Real-time cost tracking | Token counting, budget enforcement |
| **G4: Self-Improvement** | System learns from feedback | Version management, rollback |
| **G5: Safety by Design** | Injection/content/PII protection | Hook-based guardrails |
| **G6: Code Quality** | Consistent, reliable behavior | Type hints, docstrings, 80%+ coverage |
| **G7: Documentation** | Self-documenting system | Mermaid diagrams, API reference |
| **G8: Extensibility** | Add new capabilities easily | Protocol-based architecture |

```mermaid
graph TB
    ROOT[Multi-Agentic-Engineering] --> G1[Universal Orchestration]
    ROOT --> G2[Production Reliability]
    ROOT --> G3[Cost Intelligence]
    ROOT --> G4[Self-Improvement]
    ROOT --> G5[Safety by Design]

    G1 --> G1A[15+ Models]
    G1 --> G1B[15+ Tools]
    G1 --> G1C[6 Patterns]

    G2 --> G2A[Checkpoint]
    G2 --> G2B[Fallback]
    G2 --> G2C[Circuit Breaker]

    G3 --> G3A[Token Tracking]
    G3 --> G3B[Cost Estimation]
    G3 --> G3C[Budget Enforcement]

    G4 --> G4A[Feedback]
    G4 --> G4B[Optimization]
    G4 --> G4C[Learning]

    G5 --> G5A[Injection]
    G5 --> G5B[Filtering]
    G5 --> G5C[PII Protection]
```

See [goal.md](goal.md) for detailed success criteria and measurable outcomes.

## Scope

### In Scope

| Category | Included |
|----------|----------|
| Agent Patterns | ReAct, Plan-Execute, Reflect, ToT, MCTS, Supervisor |
| Model Providers | Claude, GPT, Gemini, Mistral, Llama, DeepSeek, Qwen, Cohere, Grok, Together, Ollama |
| Tool Adapters | Claude Code, Codex, OpenCode, Cursor, Copilot, Aider, Cline, Continue, Windsurf, Sourcegraph, Devin, SWE-Agent, AutoCodeRover, OpenHands, Agentless |
| Storage | SQLite, PostgreSQL, Redis, Vector (Chroma/Qdrant/Pinecone), File |
| Evaluation | Relevance, Accuracy, Safety, Latency metrics; Benchmarks; Regression |
| API | REST endpoints, WebSocket, Auth, Rate Limiting |
| SDKs | Python (sync+async), TypeScript |

### Out of Scope

| Category | Excluded | Reason |
|----------|----------|--------|
| Frontend/UI | Chatbot, dashboard | Framework only |
| Model Training | Fine-tuning, training | Uses existing models |
| Infrastructure | Docker, Kubernetes | Application layer |
| Model Hosting | GPU infrastructure | Connects to hosted APIs |
| IDE Integration | Plugins, extensions | Adapters exist |

```mermaid
graph TB
    subgraph "Framework Boundary"
        IN[What We Build]
        OUT[What Others Build]
    end

    IN --> |Provides| API[REST API]
    IN --> |Provides| SDK[Python/TS SDKs]
    IN --> |Provides| AGENTS[Agent Framework]

    OUT --> |Application Layer| UI[Chatbot UI]
    OUT --> |Infrastructure| K8S[Kubernetes]
    OUT --> |Domain| BIZ[Business Logic]
```

See [scope.md](scope.md) for detailed scope boundaries, quality gates, and change request process.

## Architecture

### Four Pillars

```mermaid
graph LR
    subgraph "Pillar 1: Prompt Engineering"
        P1[Template Engine]
        P2[Few-Shot Manager]
        P3[Chain-of-Thought]
        P4[Prompt Chaining]
        P5[Safety Layer]
        P6[A/B Testing]
    end

    subgraph "Pillar 2: Agentic Systems"
        A1[ReAct Agent]
        A2[Plan-Execute]
        A3[Reflect Agent]
        A4[Tree-of-Thought]
        A5[MCTS Agent]
        A6[Supervisor]
    end

    subgraph "Pillar 3: Loop Engineering"
        L1[State Machine]
        L2[Checkpoint System]
        L3[Budget Enforcement]
        L4[Circuit Breaker]
        L5[Cost Tracking]
        L6[Loop Observer]
    end

    subgraph "Pillar 4: Graph Orchestration"
        G1[DAG Engine]
        G2[Parallel Executor]
        G3[Conditional Router]
        G4[Node Types]
        G5[Graph DSL]
        G6[Graph Debugger]
    end
```

### How the Four Pillars Connect

```mermaid
graph TB
    subgraph "Prompt Engineering"
        PE[Render Templates]
        PE2[Few-Shot Selection]
        PE3[Chain-of-Thought]
        PE4[Safety Filtering]
    end

    subgraph "Agentic Systems"
        AS[Think]
        AS2[Act]
        AS3[Observe]
        AS4[Reflect]
    end

    subgraph "Loop Engineering"
        LE[Execute Step]
        LE2[Check Budget]
        LE3[Checkpoint]
        LE4[Retry on Error]
    end

    subgraph "Graph Orchestration"
        GO[Route]
        GO2[Fan-Out]
        GO3[Merge]
        GO4[Conditional]
    end

    PE --> AS
    PE2 --> AS
    PE3 --> AS
    PE4 --> AS
    AS --> LE
    AS2 --> LE
    AS3 --> LE
    AS4 --> LE
    LE --> GO
    LE2 --> GO
    GO --> AS
```

### Module Map

```mermaid
graph TB
    subgraph "Foundation"
        CORE[core/ - 8 files]
        TYPES[types.py - Shared types]
        INTERFACES[interfaces.py - Protocols]
        REGISTRY[registry.py - Component registry]
        CONFIG[config.py - Configuration]
        EVENTS[events.py - Event system]
        EXCEPTIONS[exceptions.py - Error hierarchy]
        SERIAL[serialization.py - JSON handling]
        MW[middleware.py - Middleware chain]
    end

    subgraph "Memory & Storage"
        MEM[memory/ - 10 files]
        STOR[storage/ - 11 files]
        CTX[context/ - 18 files]
    end

    subgraph "Intelligence"
        MDL[models/ - 19 files]
        PRM[prompts/ - 18 files]
        AGT[agents/ - 18 files]
        LPS[loops/ - 15 files]
        GRF[graphs/ - 20 files]
        TLL[tools/ - 27 files]
    end

    subgraph "Governance"
        RUL[rules/ - 10 files]
        SKL[skills/ - 10 files]
        TSK[tasks/ - 11 files]
        KNO[knowledge/ - 10 files]
    end

    subgraph "Optimization"
        TKO[token_optimization/ - 10 files]
        SEV[self_evolution/ - 11 files]
        HVK[hooks/ - 12 files]
    end

    subgraph "Operations"
        EVL[eval/ - 14 files]
        SRV[server/ - 14 files]
        UTL[utils/ - 10 files]
    end

    CORE --> MEM
    CORE --> STOR
    MEM --> CTX
    MDL --> AGT
    PRM --> AGT
    AGT --> LPS
    LPS --> GRF
    AGT --> TLL
    GRF --> AGT
    RUL --> AGT
    SKL --> AGT
    TSK --> AGT
    KNO --> CTX
    TKO --> PRM
    TKO --> AGT
    SEV --> EVL
    HVK --> AGT
    EVL --> PRM
    EVL --> AGT
    SRV --> ALL[All Modules]
```

## Quick Start

```bash
# Clone and setup
git clone https://github.com/LifeJiggy/Multi-Agentic-Engineering.git
cd Multi-Agentic-Engineering
pip install -e ".[dev]"

# Configure models
cp configs/models.example.yaml configs/models.yaml
# Edit with your API keys

# Run tests
pytest tests/ -v

# Start API server
uvicorn src.server.app:app --reload

# Run evaluation
python scripts/benchmark.py --suite standard
```

## Module Reference

### Core Foundation

```mermaid
graph LR
    subgraph "core/"
        T[types.py]
        I[interfaces.py]
        R[registry.py]
        C[config.py]
        E[events.py]
        EX[exceptions.py]
        S[serialization.py]
        M[middleware.py]
    end

    T --> I
    I --> R
    R --> C
    C --> E
    E --> EX
    EX --> S
    S --> M
```

| Module | Files | Purpose | Key Classes |
|--------|-------|---------|-------------|
| `core/` | 8 | Shared types, interfaces, registry, config, events, exceptions, serialization, middleware | `ModelProvider`, `Agent`, `Tool`, `Loop`, `Graph`, `EventBus` |
| `memory/` | 10 | 4-tier memory system (working, episodic, semantic, procedural) + extensions | `WorkingMemory`, `EpisodicMemory`, `SemanticMemory`, `ProceduralMemory`, `MemoryManager` |
| `storage/` | 11 | Persistence backends (SQLite, Postgres, Redis, Vector, File) + cache, composite, encrypted | `BaseStorage`, `SQLiteStorage`, `PostgresStorage`, `RedisStorage`, `VectorStorage` |
| `utils/` | 10 | Parsing, validation, tokenization, text processing, crypto, logging, caching, async, formatting, debugging | `Parser`, `Validator`, `TokenCounter`, `TextSplitter`, `EncryptionManager`, `StructuredLogger` |

### Memory System

```mermaid
graph TB
    subgraph "4-Tier Memory"
        W[Working Memory<br/>Short-term context buffer]
        E[Episodic Memory<br/>Session history]
        S[Semantic Memory<br/>Facts & knowledge]
        P[Procedural Memory<br/>Learned patterns]
    end

    W --> |Ages| E
    E --> |Consolidates| S
    S --> |Extracts| P
    P --> |Generates| RULES[Rules]
    RULES --> |Applies| W

    MGR[Memory Manager] --> W
    MGR --> E
    MGR --> S
    MGR --> P
```

### Storage Backends

```mermaid
graph TB
    subgraph "Storage Layer"
        BASE[BaseStorage Interface]
        BASE --> SQLITE[SQLite<br/>Lightweight, file-based]
        BASE --> PG[PostgreSQL<br/>Production, concurrent]
        BASE --> REDIS[Redis<br/>Cache, sessions]
        BASE --> VECTOR[Vector Store<br/>Semantic search]
        BASE --> FILE[File System<br/>Local, portable]
        BASE --> CACHE[Cache Storage<br/>LRU/LFU/TTL]
        BASE --> COMPOSITE[Composite<br/>Multi-backend]
        BASE --> ENCRYPTED[Encrypted<br/>AES-256]
    end
```

### Intelligence Layer

```mermaid
graph TB
    subgraph "models/ - 19 files"
        MDL[ModelRegistry]
        MDL --> CLAUDE[Claude Provider]
        MDL --> OPENAI[OpenAI Provider]
        MDL --> GEMINI[Gemini Provider]
        MDL --> MISTRAL[Mistral Provider]
        MDL --> LLAMA[Llama Provider]
        MDL --> DEEPSEEK[DeepSeek Provider]
        MDL --> QWEN[Qwen Provider]
        MDL --> COHERE[Cohere Provider]
        MDL --> GROK[Grok Provider]
        MDL --> TOGETHER[Together Provider]
        MDL --> OLLAMA[Ollama Provider]
        ROUTER[Model Router] --> MDL
        FALLBACK[Fallback Chain] --> ROUTER
    end

    subgraph "prompts/ - 18 files"
        ENG[PromptEngine]
        ENG --> TPL[Templates]
        ENG --> FS[Few-Shot]
        ENG --> COT[Chain-of-Thought]
        ENG --> CHAIN[Chains]
        ENG --> SAFETY[Safety]
        ENG --> OPT[Optimizer]
    end

    subgraph "agents/ - 18 files"
        BASE2[BaseAgent]
        BASE2 --> REACT[ReAct]
        BASE2 --> PLAN[Plan-Execute]
        BASE2 --> REFLECT[Reflect]
        BASE2 --> TOT[Tree-of-Thought]
        BASE2 --> MCTS[MCTS]
        BASE2 --> SUP[Supervisor]
    end

    subgraph "loops/ - 15 files"
        ENG2[LoopEngine]
        ENG2 --> SM[State Machine]
        ENG2 --> CP[Checkpoint]
        ENG2 --> OBS[Observer]
        ENG2 --> COST[Cost Tracker]
        ENG2 --> POL[Policies]
    end

    subgraph "graphs/ - 20 files"
        GE[GraphEngine]
        GE --> DSL[DSL Parser]
        GE --> VAL[Validator]
        GE --> EXEC[Parallel Executor]
        GE --> ROUT[Conditional Router]
        GE --> ST[State Manager]
    end

    subgraph "tools/ - 27 files"
        REG[ToolRegistry]
        REG --> ADAPTERS[15 Adapters]
        REG --> BUILTINS[5 Builtins]
        EXE[ToolExecutor] --> REG
    end
```

| Module | Files | Purpose | Key Classes |
|--------|-------|---------|-------------|
| `models/` | 19 | 15 model provider adapters + registry, router, fallback, manager, streaming, benchmark, formatter | `ClaudeProvider`, `OpenAIProvider`, `GeminiProvider`, `ModelRouter`, `FallbackChain` |
| `prompts/` | 18 | Template engine, few-shot, CoT, persona, chains (sequential/conditional/recursive), optimization, safety | `PromptEngine`, `FewShotManager`, `SequentialChain`, `InjectionDetector`, `OutputFilter` |
| `agents/` | 18 | 6 agent patterns (ReAct, Plan-Execute, Reflect, ToT, MCTS, Supervisor) + patterns + memory integration | `ReActAgent`, `PlanExecuteAgent`, `ReflectAgent`, `TreeOfThoughtAgent`, `SupervisorAgent` |
| `loops/` | 15 | Loop engine, state machine, checkpoint, observer, cost tracker, policies (retry/circuit/budget), templates | `LoopEngine`, `LoopStateMachine`, `CheckpointManager`, `CircuitBreaker`, `RetryPolicy` |
| `graphs/` | 20 | DAG engine, DSL parser, validator, parallel executor, conditional router, state, visualizer, debugger, nodes | `GraphEngine`, `GraphDSLParser`, `ParallelExecutor`, `ConditionalRouter`, `AgentNode` |
| `tools/` | 27 | 15 tool adapters + 5 builtins + executor, registry, composer, analytics, cache, security | `ToolExecutor`, `ToolRegistry`, `ToolComposer`, `FileOpsTool`, `ShellTool` |

### Governance & Knowledge

```mermaid
graph TB
    subgraph "rules/ - 10 files"
        RE[RuleEngine]
        RE --> LOADER[Rule Loader<br/>YAML/JSON]
        RE --> VALID[Validator<br/>Input/Output]
        RE --> GUARD[Guardrails<br/>Injection/Content/PII]
        RE --> POL[Policies<br/>Budget/Timeout/Retry]
        RE --> AUDIT[Audit Trail<br/>Logging/Compliance]
        RE --> DYN[Dynamic Rules<br/>Pattern→Rule]
        RE --> COMP2[Composite Rules<br/>AND/OR/NOT]
    end

    subgraph "skills/ - 10 files"
        SR[SkillRegistry]
        SR --> MATCH[Matcher<br/>TF-IDF + Semantic]
        SR --> COMP[Composer<br/>Chain/Merge/Parallel]
        SR --> EXEC[Executor<br/>Async + Retry]
        SR --> DISC[Discovery<br/>File/API/Remote]
        SR --> VER[Versioning<br/>Compatibility]
        SR --> SEC[Security<br/>Permissions/Sandbox]
    end

    subgraph "tasks/ - 11 files"
        TM[TaskManager]
        TM --> SCHED[Scheduler<br/>Priority Queue]
        TM --> TRACK[Tracker<br/>Progress/SLA]
        TM --> DEP[Dependency Resolver<br/>DAG + Topo Sort]
        TM --> QUEUE[Queue<br/>In-Memory/Redis]
        TM --> WF[Workflow Engine<br/>Orchestration]
        TM --> RES[ResourceManager<br/>Concurrency/Pools]
    end

    subgraph "knowledge/ - 10 files"
        KG[KnowledgeGraph<br/>Nodes + Edges]
        KG --> LOAD[Loader<br/>File/URL/API]
        KG --> IDX[Indexer<br/>Full-Text + Semantic]
        KG --> RET[Retriever<br/>Hybrid Search]
        KG --> UPD[Updater<br/>Version + Merge]
        KG --> FUS[Fusion<br/>Multi-Source]
        KG --> REAS[Reasoner<br/>Inference/Implication]
    end
```

| Module | Files | Purpose | Key Classes |
|--------|-------|---------|-------------|
| `rules/` | 10 | Rule engine, loader, validator, guardrails, policies, audit + composite, dynamic, analytics, compliance | `RuleEngine`, `InjectionGuard`, `ContentFilter`, `BudgetPolicy`, `ComplianceEngine` |
| `skills/` | 10 | Skill loading, registry, matching, composition, execution + analytics, discovery, versioning, security | `SkillRegistry`, `SkillMatcher`, `SkillComposer`, `SkillExecutor`, `SkillDiscovery` |
| `tasks/` | 11 | Task manager, scheduler, tracker, dependency resolver, queue, history + workflow engine, analytics, resources | `TaskManager`, `TaskScheduler`, `DependencyResolver`, `WorkflowEngine`, `ResourceManager` |
| `knowledge/` | 10 | Knowledge loading, indexing, retrieval, updating, graph + fusion, temporal, reasoning, export | `KnowledgeGraph`, `HybridRetriever`, `KnowledgeFusion`, `KnowledgeReasoner` |

### Optimization & Operations

```mermaid
graph TB
    subgraph "token_optimization/ - 10 files"
        TC[TokenCounter]
        TC --> COMPRESS[Compressor]
        TC --> CACHE[Cache]
        TC --> BUDGET[Budget Tracker]
        TC --> EST[Cost Estimator]
        TC --> OPT[Optimizer]
    end

    subgraph "self_evolution/ - 11 files"
        EE[EvolutionEngine]
        EE --> FB[Feedback]
        EE --> AUTO[Auto-Optimizer]
        EE --> MET[Metrics]
        EE --> VER[Versioning]
    end

    subgraph "hooks/ - 12 files"
        HR[HookRegistry]
        HR --> PRE[Pre-Call]
        HR --> POST[Post-Call]
        HR --> ERR[On Error]
        HR --> AG[Agent Hooks]
        HR --> TL[Tool Hooks]
    end

    subgraph "context/ - 18 files"
        CM[ContextManager]
        CM --> ASSEMBLE[Assembly]
        CM --> EVICT[Eviction]
        CM --> RAG[RAG Pipeline]
        CM --> SUM[Summarizer]
        CM --> MEM[Memory Store]
    end

    subgraph "eval/ - 14 files"
        EP[EvalPipeline]
        EP --> MET2[Metrics]
        EP --> BENCH[Benchmarks]
        EP --> REG[Regression]
        EP --> REP[Reporter]
    end

    subgraph "server/ - 14 files"
        APP[FastAPI App]
        APP --> ROUTES[Routes]
        APP --> MW2[Middleware]
        APP --> SCHEMA[Schemas]
        APP --> WS[WebSocket]
    end
```

| Module | Files | Purpose | Key Classes |
|--------|-------|---------|-------------|
| `token_optimization/` | 10 | Counter, compressor, cache, budget, estimator, optimizer + deduplication, profiler, adaptive, cost optimizer | `TokenCounter`, `TextCompressor`, `BudgetTracker`, `CostOptimizer` |
| `self_evolution/` | 11 | Evolution engine, feedback, optimizer, knowledge, metrics, rules, versioning + adaptive, patterns, analysis | `EvolutionEngine`, `FeedbackCollector`, `AutoOptimizer`, `PerformanceAnalyzer` |
| `hooks/` | 12 | Pre/post call, error, agent start/finish, tool use hooks + validation, transformation, monitoring, security | `HookRegistry`, `ValidationHook`, `MetricsHook`, `AuthHook`, `InjectionGuardHook` |
| `context/` | 18 | Context manager, assembly, eviction, RAG pipeline (chunk/embed/retrieve/rerank), summarizer, memory store | `ContextManager`, `RAGPipeline`, `DocumentChunker`, `ConversationSummarizer` |
| `eval/` | 14 | Eval pipeline, metrics (relevance/accuracy/safety/latency), benchmarks, regression, reporter + dashboard, automation | `EvalPipeline`, `RelevanceMetric`, `AccuracyMetric`, `RegressionDetector` |
| `server/` | 14 | FastAPI app, routes (prompts/agents/graphs/eval), middleware (auth/rate-limit/logging), schemas + websocket, background tasks | `FastAPI App`, `JWTAuth`, `RateLimiter`, `WebSocketHandler` |

## 15 Agentic Tools

```mermaid
graph TB
    subgraph "CLI Agents"
        T1[Claude Code<br/>Anthropic CLI]
        T2[Codex<br/>OpenAI CLI]
        T3[OpenCode<br/>Multi-model CLI]
    end

    subgraph "IDE Agents"
        T4[Cursor<br/>IDE-integrated]
        T5[Copilot<br/>GitHub IDE]
        T6[Cline<br/>VS Code]
        T7[Continue<br/>Open-source IDE]
        T8[Windsurf<br/>Codeium IDE]
    end

    subgraph "Terminal Agents"
        T9[Aider<br/>Pair Programmer]
        T10[Devin<br/>Autonomous Engineer]
        T11[SWE-Agent<br/>Research Coding]
        T12[AutoCodeRover<br/>Program Repair]
        T13[OpenHands<br/>Dev Agent]
    end

    subgraph "Code Intelligence"
        T14[Sourcegraph<br/>Code Search]
        T15[Agentless<br/>Baseline]
    end

    REG[Tool Registry] --> T1
    REG --> T2
    REG --> T3
    REG --> T4
    REG --> T5
    REG --> T6
    REG --> T7
    REG --> T8
    REG --> T9
    REG --> T10
    REG --> T11
    REG --> T12
    REG --> T13
    REG --> T14
    REG --> T15
```

| # | Tool | Type | Adapter |
|---|------|------|---------|
| 1 | Claude Code | CLI Agent (Anthropic) | `adapters/claude_code.py` |
| 2 | Codex | CLI Agent (OpenAI) | `adapters/codex.py` |
| 3 | OpenCode | Multi-model CLI Agent | `adapters/opencode.py` |
| 4 | Cursor | IDE-integrated Agent | `adapters/cursor.py` |
| 5 | GitHub Copilot | IDE Agent | `adapters/copilot.py` |
| 6 | Aider | Terminal Pair Programmer | `adapters/aider.py` |
| 7 | Cline | VS Code Autonomous Agent | `adapters/cline.py` |
| 8 | Continue | Open-source IDE Agent | `adapters/continue_dev.py` |
| 9 | Windsurf | Codeium IDE Agent | `adapters/windsurf.py` |
| 10 | Sourcegraph Agent | Code Intelligence | `adapters/sourcegraph.py` |
| 11 | Devin | Autonomous Engineer | `adapters/devin.py` |
| 12 | SWE-Agent | Research Coding Agent | `adapters/swe_agent.py` |
| 13 | AutoCodeRover | Program Repair Agent | `adapters/auto_coder.py` |
| 14 | OpenHands | Open-source Dev Agent | `adapters/openhands.py` |
| 15 | Agentless | Baseline Approach | `adapters/agentless.py` |

### Tool Adapter Pattern

```mermaid
classDiagram
    class Tool {
        <<protocol>>
        +execute(input) dict
        +validate_input(input) bool
        +get_schema() dict
        +health_check() bool
    }

    class ToolExecutor {
        +run(tool, input) ToolResult
        +timeout: float
        +retry_count: int
    }

    class ToolRegistry {
        +register(tool) void
        +get(name) Tool
        +list() list
    }

    class ClaudeCodeAdapter {
        +execute(input) dict
        +connect() void
    }

    class CodexAdapter {
        +execute(input) dict
        +connect() void
    }

    Tool <|.. ClaudeCodeAdapter
    Tool <|.. CodexAdapter
    ToolExecutor --> Tool
    ToolRegistry --> Tool
```

## 15+ Model Providers

```mermaid
graph TB
    subgraph "Model Layer"
        ROUTER[Model Router] --> REG[Model Registry]
        REG --> FALLBACK[Fallback Chain]
    end

    subgraph "Cloud Providers"
        M1[Claude 3.5/4]
        M2[GPT-4/4o]
        M3[Gemini Pro/Ultra]
        M4[Mistral Large]
        M5[Command R+]
        M6[Grok-1/2]
    end

    subgraph "Open Source"
        M7[Llama 3 70B/8B]
        M8[DeepSeek V2/Coder]
        M9[Qwen Turbo/Plus]
    end

    subgraph "Aggregators"
        M10[Together AI]
        M11[Ollama Local]
    end

    REG --> M1
    REG --> M2
    REG --> M3
    REG --> M4
    REG --> M5
    REG --> M6
    REG --> M7
    REG --> M8
    REG --> M9
    REG --> M10
    REG --> M11

    subgraph "Routing Logic"
        TASK[Task Type] --> COST[Cost Analysis]
        TASK --> QUAL[Quality Needs]
        TASK --> LAT[Latency Needs]
        COST --> PICK[Select Model]
        QUAL --> PICK
        LAT --> PICK
        PICK --> HEALTH{Healthy?}
        HEALTH -->|Yes| USE[Use Model]
        HEALTH -->|No| NEXT[Next in Chain]
        NEXT --> PICK
    end

    subgraph "Cost Tiers"
        CT1[$0.25/1M - Haiku]
        CT2[$0.15/1M - GPT-4o Mini]
        CT3[$3/1M - Sonnet]
        CT4[$10/1M - GPT-4 Turbo]
        CT5[$15/1M - Opus]
    end
```

| Provider | Models | Adapter |
|----------|--------|---------|
| Anthropic | Claude 3.5/4 Opus, Sonnet, Haiku | `claude.py` |
| OpenAI | GPT-4, GPT-4o, GPT-4 Turbo, GPT-3.5 | `openai.py` |
| Google | Gemini Pro, Gemini Ultra | `gemini.py` |
| Mistral | Mistral Large, Medium, Small | `mistral.py` |
| Meta | Llama 3 70B, Llama 3 8B | `llama.py` |
| DeepSeek | DeepSeek V2, DeepSeek Coder | `deepseek.py` |
| Alibaba | Qwen Turbo, Plus, Max | `qwen.py` |
| Cohere | Command R+, Command R | `cohere.py` |
| xAI | Grok-1, Grok-2 | `grok.py` |
| Together AI | Open-source models via API | `together.py` |
| Ollama | Local model deployment | `ollama.py` |

### Model Routing Logic

```mermaid
graph TB
    REQ[Incoming Request] --> CLASSIFY{Classify Task}
    CLASSIFY -->|Code Generation| CODE[Claude/GPT-4]
    CLASSIFY -->|Reasoning| REASON[Claude Opus/GPT-4 Turbo]
    CLASSIFY -->|Fast Response| FAST[GPT-4o Mini/Claude Haiku]
    CLASSIFY -->|Cost Sensitive| CHEAP[GPT-3.5/Claude Haiku]
    CLASSIFY -->|Local/Privacy| LOCAL[Llama/Ollama]

    CODE --> COST{Within Budget?}
    REASON --> COST
    FAST --> COST
    CHEAP --> COST
    LOCAL --> COST

    COST -->|Yes| EXECUTE[Execute]
    COST -->|No| FALLBACK2[Fallback Model]
    FALLBACK2 --> EXECUTE

    EXECUTE --> HEALTH{Healthy?}
    HEALTH -->|Yes| DONE[Response]
    HEALTH -->|No| NEXT[Next Provider]
    NEXT --> EXECUTE
```

## Data Flow

```mermaid
sequenceDiagram
    participant U as User/API
    participant S as Server
    participant R as Rules/Safety
    participant P as Prompt Engine
    participant A as Agent
    participant L as Loop
    participant T as Tool
    participant M as Model
    participant K as Knowledge
    participant EV as Eval

    U->>S: Request
    S->>R: Validate Input
    R->>R: Check Injection
    R->>R: Check Policy
    R-->>S: Safe/Blocked

    S->>P: Render Prompt
    P->>K: Retrieve Knowledge
    K-->>P: Relevant Context
    P->>P: Few-Shot Selection
    P->>P: Chain-of-Thought
    P->>A: Execute Agent

    A->>L: Run Loop
    loop Each Step
        L->>A: Think
        A->>M: Generate
        M-->>A: Output
        A->>T: Call Tool
        T-->>A: Result
        L->>L: Check Budget
        L->>L: Checkpoint
    end

    A-->>S: Final Result
    S->>R: Validate Output
    R->>R: Content Filter
    R->>R: PII Redact
    R-->>S: Clean Output

    S->>EV: Log Metrics
    EV->>EV: Track Cost
    EV->>EV: Record Latency
    S-->>U: Response
```

## Technology Stack

| Layer | Technology |
|-------|------------|
| **Core** | Python 3.11+, TypeScript 5+ |
| **Models** | Anthropic SDK, OpenAI SDK, Google AI SDK, Together AI, Ollama |
| **Vector DB** | Chroma, Pinecone, Qdrant, In-Memory |
| **Storage** | SQLite, PostgreSQL, Redis, File System |
| **Server** | FastAPI, WebSocket, JWT Auth |
| **Observability** | Structured Logging, Metrics, Tracing |
| **Testing** | pytest, asyncio, mocking |
| **SDKs** | Python (sync+async), TypeScript (Zod schemas) |

## Project Files

### Core Documentation

| File | Lines | Purpose |
|------|-------|---------|
| `README.md` | 850+ | This file — project overview with Mermaid diagrams |
| `Multi-Agentic-Engineering.md` | 1,026 | Comprehensive system overview with Mermaid diagrams |
| `goal.md` | 886 | Goals for users and contributors with success criteria |
| `scope.md` | 922 | Scope boundaries, quality gates, and change process |
| `purpose.md` | 1,107 | Mission statement and value proposition |
| `brain.md` | 242 | System intelligence and decision framework |

### Four Pillar Documentation

| File | Lines | Purpose |
|------|-------|---------|
| `Prompt-Engineering.md` | 1,281 | Template engine, few-shot, CoT, chains, safety, optimization |
| `Agentic-Systems.md` | 1,478 | ReAct, Plan-Execute, Reflect, ToT, MCTS, Supervisor agents |
| `Loop-Engineering.md` | 1,551 | State machine, checkpoints, policies, cost tracking |
| `Graph-Orchestration.md` | 1,960 | DAG engine, DSL, nodes, parallel execution, visualization |

### Technical Reference

| File | Lines | Purpose |
|------|-------|---------|
| `File-structure.md` | 447 | Complete directory layout with Mermaid dependency graph |
| `skills.md` | 174 | Skill definitions and trigger patterns |

## License

MIT
