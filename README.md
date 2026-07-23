# Multi-Agentic-Engineering

A production-grade engineering system for building, orchestrating, and optimizing AI agents across 15+ tools and 15+ model providers.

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
git clone <repo-url>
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

| Module | Files | Purpose | Key Classes |
|--------|-------|---------|-------------|
| `core/` | 8 | Shared types, interfaces, registry, config, events, exceptions, serialization, middleware | `ModelProvider`, `Agent`, `Tool`, `Loop`, `Graph`, `EventBus` |
| `memory/` | 10 | 4-tier memory system (working, episodic, semantic, procedural) + extensions | `WorkingMemory`, `EpisodicMemory`, `SemanticMemory`, `ProceduralMemory`, `MemoryManager` |
| `storage/` | 11 | Persistence backends (SQLite, Postgres, Redis, Vector, File) + cache, composite, encrypted | `BaseStorage`, `SQLiteStorage`, `PostgresStorage`, `RedisStorage`, `VectorStorage` |
| `utils/` | 10 | Parsing, validation, tokenization, text processing, crypto, logging, caching, async, formatting, debugging | `Parser`, `Validator`, `TokenCounter`, `TextSplitter`, `EncryptionManager`, `StructuredLogger` |

### Intelligence Layer

| Module | Files | Purpose | Key Classes |
|--------|-------|---------|-------------|
| `models/` | 19 | 15 model provider adapters + registry, router, fallback, manager, streaming, benchmark, formatter | `ClaudeProvider`, `OpenAIProvider`, `GeminiProvider`, `ModelRouter`, `FallbackChain` |
| `prompts/` | 18 | Template engine, few-shot, CoT, persona, chains (sequential/conditional/recursive), optimization, safety | `PromptEngine`, `FewShotManager`, `SequentialChain`, `InjectionDetector`, `OutputFilter` |
| `agents/` | 18 | 6 agent patterns (ReAct, Plan-Execute, Reflect, ToT, MCTS, Supervisor) + patterns + memory integration | `ReActAgent`, `PlanExecuteAgent`, `ReflectAgent`, `TreeOfThoughtAgent`, `SupervisorAgent` |
| `loops/` | 15 | Loop engine, state machine, checkpoint, observer, cost tracker, policies (retry/circuit/budget), templates | `LoopEngine`, `LoopStateMachine`, `CheckpointManager`, `CircuitBreaker`, `RetryPolicy` |
| `graphs/` | 20 | DAG engine, DSL parser, validator, parallel executor, conditional router, state, visualizer, debugger, nodes | `GraphEngine`, `GraphDSLParser`, `ParallelExecutor`, `ConditionalRouter`, `AgentNode` |
| `tools/` | 27 | 15 tool adapters + 5 builtins + executor, registry, composer, analytics, cache, security | `ToolExecutor`, `ToolRegistry`, `ToolComposer`, `FileOpsTool`, `ShellTool` |

### Governance & Knowledge

| Module | Files | Purpose | Key Classes |
|--------|-------|---------|-------------|
| `rules/` | 10 | Rule engine, loader, validator, guardrails, policies, audit + composite, dynamic, analytics, compliance | `RuleEngine`, `InjectionGuard`, `ContentFilter`, `BudgetPolicy`, `ComplianceEngine` |
| `skills/` | 10 | Skill loading, registry, matching, composition, execution + analytics, discovery, versioning, security | `SkillRegistry`, `SkillMatcher`, `SkillComposer`, `SkillExecutor`, `SkillDiscovery` |
| `tasks/` | 11 | Task manager, scheduler, tracker, dependency resolver, queue, history + workflow engine, analytics, resources | `TaskManager`, `TaskScheduler`, `DependencyResolver`, `WorkflowEngine`, `ResourceManager` |
| `knowledge/` | 10 | Knowledge loading, indexing, retrieval, updating, graph + fusion, temporal, reasoning, export | `KnowledgeGraph`, `HybridRetriever`, `KnowledgeFusion`, `KnowledgeReasoner` |

### Optimization & Operations

| Module | Files | Purpose | Key Classes |
|--------|-------|---------|-------------|
| `token_optimization/` | 10 | Counter, compressor, cache, budget, estimator, optimizer + deduplication, profiler, adaptive, cost optimizer | `TokenCounter`, `TextCompressor`, `BudgetTracker`, `CostOptimizer` |
| `self_evolution/` | 11 | Evolution engine, feedback, optimizer, knowledge, metrics, rules, versioning + adaptive, patterns, analysis | `EvolutionEngine`, `FeedbackCollector`, `AutoOptimizer`, `PerformanceAnalyzer` |
| `hooks/` | 12 | Pre/post call, error, agent start/finish, tool use hooks + validation, transformation, monitoring, security | `HookRegistry`, `ValidationHook`, `MetricsHook`, `AuthHook`, `InjectionGuardHook` |
| `context/` | 18 | Context manager, assembly, eviction, RAG pipeline (chunk/embed/retrieve/rerank), summarizer, memory store | `ContextManager`, `RAGPipeline`, `DocumentChunker`, `ConversationSummarizer` |
| `eval/` | 14 | Eval pipeline, metrics (relevance/accuracy/safety/latency), benchmarks, regression, reporter + dashboard, automation | `EvalPipeline`, `RelevanceMetric`, `AccuracyMetric`, `RegressionDetector` |
| `server/` | 14 | FastAPI app, routes (prompts/agents/graphs/eval), middleware (auth/rate-limit/logging), schemas + websocket, background tasks | `FastAPI App`, `JWTAuth`, `RateLimiter`, `WebSocketHandler` |

## 15 Agentic Tools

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

## 15+ Model Providers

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
