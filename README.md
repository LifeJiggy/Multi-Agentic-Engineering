# Multi-Agentic-Engineering

A production-grade engineering system for **Prompt Engineering**, **Agentic Systems**, **Loop Engineering**, and **Graph Orchestration** across 15+ AI tools and 15+ model providers.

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
- **20 production modules** with 316 Python source files (157,843 lines)
- **80 documentation files** with Mermaid architecture diagrams (27,232 lines)
- **27 test files** covering unit, integration, and E2E scenarios (5,101 lines)
- **15 agentic tool integrations** (Claude Code, Codex, OpenCode, Cursor, Copilot, Aider, Cline, Continue, Windsurf, Sourcegraph, Devin, SWE-Agent, AutoCodeRover, OpenHands, Agentless)
- **15+ model provider adapters** (Claude, GPT, Gemini, Mistral, Llama, DeepSeek, Qwen, Cohere, Grok, Together AI, Ollama)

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
        RE --> LOADER[Rule Loader]
        RE --> VALID[Validator]
        RE --> GUARD[Guardrails]
        RE --> POL[Policies]
        RE --> AUDIT[Audit Trail]
    end

    subgraph "skills/ - 10 files"
        SR[SkillRegistry]
        SR --> MATCH[Matcher]
        SR --> COMP[Composer]
        SR --> EXEC[Executor]
        SR --> DISC[Discovery]
    end

    subgraph "tasks/ - 11 files"
        TM[TaskManager]
        TM --> SCHED[Scheduler]
        TM --> TRACK[Tracker]
        TM --> DEP[Dependency Resolver]
        TM --> QUEUE[Queue]
    end

    subgraph "knowledge/ - 10 files"
        KG[KnowledgeGraph]
        KG --> LOAD[Loader]
        KG --> IDX[Indexer]
        KG --> RET[Retriever]
        KG --> UPD[Updater]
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
    subgraph "Cloud Providers"
        M1[Anthropic<br/>Claude 3.5/4]
        M2[OpenAI<br/>GPT-4/4o]
        M3[Google<br/>Gemini Pro/Ultra]
        M4[Mistral<br/>Large/Medium/Small]
        M5[Cohere<br/>Command R+]
        M6[xAI<br/>Grok-1/2]
    end

    subgraph "Open Source"
        M7[Meta<br/>Llama 3]
        M8[DeepSeek<br/>V2/Coder]
        M9[Alibaba<br/>Qwen]
    end

    subgraph "Aggregators"
        M10[Together AI<br/>100+ models]
        M11[Ollama<br/>Local deployment]
    end

    REG[Model Registry] --> M1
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

    ROUTER[Model Router] --> REG
    FALLBACK[Fallback Chain] --> ROUTER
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
    participant P as Prompt Engine
    participant A as Agent
    participant T as Tool
    participant M as Model
    participant L as Loop
    participant G as Graph

    U->>S: Request
    S->>P: Render Prompt
    P->>A: Execute Agent
    A->>L: Run Loop
    L->>A: Step (Think/Act/Observe)
    A->>T: Call Tool
    T-->>A: Tool Result
    A->>M: Generate Response
    M-->>A: Model Output
    A-->>L: Loop Continue?
    L-->>A: Next Step or Done
    A-->>P: Agent Result
    P-->>S: Final Output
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

| File | Purpose |
|------|---------|
| `README.md` | This file — project overview |
| `goal.md` | Project goals and success criteria |
| `scope.md` | Scope boundaries and exclusions |
| `purpose.md` | Mission statement and value proposition |
| `brain.md` | System intelligence and decision framework |
| `rules.md` | Development rules and standards |
| `features.md` | Feature catalog |
| `skills.md` | Skill definitions |
| `Build-plan.md` | 12-phase development roadmap |
| `Build-prompt.md` | Build prompt templates |
| `File-structure.md` | Complete directory layout |

## License

MIT
