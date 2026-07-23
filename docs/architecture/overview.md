# System Architecture — Advanced Claude Engineering System

## Table of Contents

- [1. Overview](#1-overview)
- [2. High-Level Architecture](#2-high-level-architecture)
- [3. Core Modules](#3-core-modules)
  - [3.1 Core Abstractions Layer](#31-core-abstractions-layer)
  - [3.2 Model Provider Layer](#32-model-provider-layer)
  - [3.3 Prompt Engineering Layer](#33-prompt-engineering-layer)
  - [3.4 Agent Framework Layer](#34-agent-framework-layer)
  - [3.5 Loop Engineering Layer](#35-loop-engineering-layer)
  - [3.6 Graph Orchestration Layer](#36-graph-orchestration-layer)
  - [3.7 Tool Integration Layer](#37-tool-integration-layer)
  - [3.8 Memory and Context Layer](#38-memory-and-context-layer)
  - [3.9 Evaluation Framework Layer](#39-evaluation-framework-layer)
  - [3.10 Production Infrastructure Layer](#310-production-infrastructure-layer)
- [4. Data Flow](#4-data-flow)
- [5. Component Interactions](#5-component-interactions)
- [6. Design Decisions](#6-design-decisions)
- [7. Technology Choices](#7-technology-choices)
- [8. Cross-References](#8-cross-references)

---

## 1. Overview

The Advanced Claude Engineering System is a unified production-grade framework for building, testing, deploying, and orchestrating AI agents across 15+ model providers and 15 agentic tools. It is not a chatbot wrapper — it is an engineering system for agent architectures spanning four pillars: Prompt Engineering, Agentic Systems, Loop Engineering, and Graph Orchestration.

**Design Goals:**

- Multi-model prompt engineering with unified templates across Claude, GPT, Gemini, Mistral, Llama, DeepSeek, Qwen, and 10+ other models
- Five core agent patterns (ReAct, Plan-Execute, Reflect, Tree-of-Thought, MCTS) with a Supervisor for multi-agent coordination
- Deterministic, observable, resumable agent loops with state machines and checkpoints
- DAG-based graph workflows with parallel execution, conditional routing, and error recovery
- Production observability, cost tracking, rate limiting, fallback routing, and safety guardrails

---

## 2. High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                        PRODUCTION INFRASTRUCTURE                        │
│  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────────┐ │
│  │ API      │ │ Auth &   │ │ Rate     │ │ Circuit  │ │ Observability│ │
│  │ Server   │ │ RBAC     │ │ Limiter  │ │ Breaker  │ │ (OTel/Prom)  │ │
│  └──────────┘ └──────────┘ └──────────┘ └──────────┘ └──────────────┘ │
└────────────────────────────────┬────────────────────────────────────────┘
                                 │
┌────────────────────────────────▼────────────────────────────────────────┐
│                         ORCHESTRATION LAYER                             │
│  ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────────┐  │
│  │  Graph Engine    │  │  Loop Engine     │  │  Agent Supervisor    │  │
│  │  (DAG/DSL)      │  │  (State Machine) │  │  (Multi-Agent)       │  │
│  └────────┬─────────┘  └────────┬─────────┘  └──────────┬───────────┘  │
└───────────┼─────────────────────┼────────────────────────┼─────────────┘
            │                     │                        │
┌───────────▼─────────────────────▼────────────────────────▼─────────────┐
│                          AGENT LAYER                                    │
│  ┌──────┐ ┌───────────┐ ┌─────────┐ ┌────────────┐ ┌──────────────┐  │
│  │ReAct│ │Plan-Exec  │ │Reflect  │ │Tree-of-Tht │ │   MCTS       │  │
│  └──┬───┘ └─────┬─────┘ └────┬────┘ └──────┬─────┘ └──────┬───────┘  │
│     └───────────┴────────────┴──────────────┴──────────────┘          │
└────────────────────────────────┬────────────────────────────────────────┘
                                 │
┌────────────────────────────────▼────────────────────────────────────────┐
│                     SUPPORT SERVICES LAYER                              │
│  ┌────────────┐ ┌────────────┐ ┌────────────┐ ┌────────────────────┐  │
│  │  Prompt    │ │  Tool      │ │  Memory    │ │  Knowledge & RAG   │  │
│  │  Engine    │ │  Registry  │ │  System    │ │  Pipeline          │  │
│  └────────────┘ └────────────┘ └────────────┘ └────────────────────┘  │
└────────────────────────────────┬────────────────────────────────────────┘
                                 │
┌────────────────────────────────▼────────────────────────────────────────┐
│                        MODEL PROVIDER LAYER                             │
│  ┌───────┐ ┌───────┐ ┌────────┐ ┌─────────┐ ┌───────┐ ┌──────────┐  │
│  │Claude │ │ GPT   │ │Gemini  │ │Mistral  │ │Llama  │ │10+ others│  │
│  │Adapter│ │Adapter│ │Adapter │ │Adapter  │ │Adapter│ │(Ollama)  │  │
│  └───┬───┘ └───┬───┘ └────┬───┘ └────┬────┘ └───┬───┘ └────┬─────┘  │
│      └─────────┴──────────┴──────────┴──────────┴──────────┘         │
│                        Model Router + Fallback Chain                   │
└────────────────────────────────────────────────────────────────────────┘
                                 │
┌────────────────────────────────▼────────────────────────────────────────┐
│                         STORAGE LAYER                                   │
│  ┌─────────┐ ┌────────────┐ ┌───────┐ ┌────────────┐ ┌────────────┐  │
│  │SQLite/  │ │Redis Cache │ │Vector │ │File System │ │ PostgreSQL │  │
│  │Postgres │ │            │ │Store  │ │            │ │ (Optional) │  │
│  └─────────┘ └────────────┘ └───────┘ └────────────┘ └────────────┘  │
└────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Core Modules

### 3.1 Core Abstractions Layer

**Location:** `src/core/`

The foundation layer defines all shared interfaces, types, and the registry pattern used throughout the system.

| Component | File | Purpose |
|-----------|------|---------|
| `interfaces.py` | `src/core/interfaces.py` | Abstract base classes for `Agent`, `Tool`, `ModelProvider`, `Loop`, `Graph` |
| `types.py` | `src/core/types.py` | Shared type definitions (enums, dataclasses, type aliases) |
| `registry.py` | `src/core/registry.py` | Dynamic registration and lookup for models, tools, agents |
| `config.py` | `src/core/config.py` | Configuration management (YAML, env vars, JSON schema validation) |

**Key Interfaces:**

```python
class ModelProvider(ABC):
    """Unified interface for all model providers."""
    async def complete(self, messages: list[Message], **kwargs) -> Completion
    async def embed(self, texts: list[str]) -> list[Vector]
    def health_check(self) -> bool

class Agent(ABC):
    """Base agent with lifecycle hooks."""
    async def init(self, config: AgentConfig) -> None
    async def think(self, state: AgentState) -> Thought
    async def act(self, thought: Thought, tools: list[Tool]) -> Action
    async def observe(self, action: Action, result: ToolResult) -> Observation
    async def finish(self, state: AgentState) -> AgentResult

class Loop(ABC):
    """Deterministic agent loop with state machine."""
    async def run(self, initial_state: LoopState) -> LoopResult
    async def checkpoint(self) -> Checkpoint
    async def resume(self, checkpoint: Checkpoint) -> LoopResult

class Graph(ABC):
    """DAG-based workflow engine."""
    async def execute(self, inputs: GraphInputs) -> GraphOutputs
    def validate(self) -> ValidationResult
    def visualize(self) -> str
```

**Design Decision:** The adapter/registry pattern is used everywhere so that new models, tools, and agents can be registered at runtime without modifying core code. This supports the 15+ model providers and 15 agentic tools without creating a monolithic switch statement.

---

### 3.2 Model Provider Layer

**Location:** `src/models/`

Provides a unified abstraction over 15+ model providers, with per-provider adapters handling format differences, context window limits, and provider-specific quirks.

| Component | Purpose |
|-----------|---------|
| `base.py` | Abstract `ModelProvider` with token counting and cost estimation |
| `claude.py` | Anthropic Claude adapter (3.5, 4 series) |
| `openai.py` | OpenAI GPT adapter (GPT-4, GPT-4o, o1) |
| `gemini.py` | Google Gemini adapter (Pro, Ultra) |
| `mistral.py` | Mistral adapter (Large, Medium, Small) |
| `llama.py` | Meta Llama 3 adapter |
| `deepseek.py` | DeepSeek V3 adapter |
| `qwen.py` | Alibaba Qwen 2.5 adapter |
| `cohere.py` | Cohere Command R+ adapter |
| `grok.py` | xAI Grok adapter |
| `together.py` | Together AI adapter (aggregates 100+ models) |
| `ollama.py` | Ollama local models adapter |
| `registry.py` | Model registry with capability metadata |
| `router.py` | Task-type to model routing with cost/quality optimization |
| `fallback.py` | Automatic fallback chain on provider failure or rate-limit |

**Model Router Logic:**

```
Input Task → Task Classifier → Model Candidates → Cost/Quality Optimizer → Selected Model
                                                              ↓
                                                    Fallback Chain (if primary fails)
```

**Technology Choice:** Each adapter uses the provider's native SDK (Anthropic SDK, OpenAI SDK, Google AI SDK) rather than a unified abstraction like LiteLLM. This was chosen because:
1. Native SDKs provide access to provider-specific features (tool use format, JSON mode, streaming)
2. Adapter pattern isolates provider-specific quirks without polluting core code
3. The router and fallback chain provide the unified experience on top

---

### 3.3 Prompt Engineering Layer

**Location:** `src/prompts/`

Handles prompt template management, few-shot examples, chain-of-thought patterns, prompt chaining, optimization, and safety.

| Sub-module | Purpose |
|------------|---------|
| `engine.py` | Template engine with Mustache/Handlebars-style variable interpolation |
| `templates/system.py` | System prompt templates with persona and tone configuration |
| `templates/few_shot.py` | Dynamic few-shot example selection via vector similarity search |
| `templates/cot.py` | Chain-of-thought templates (step-by-step, self-consistency, decomposition) |
| `templates/persona.py` | Persona and domain expertise configuration |
| `chains/sequential.py` | Sequential prompt chains with state passing between steps |
| `chains/conditional.py` | Conditional prompt chains with branch logic |
| `chains/recursive.py` | Recursive prompt chains with depth limits |
| `optimizer/ab_test.py` | A/B testing framework with statistical significance |
| `optimizer/regression.py` | Regression detection across prompt versions |
| `optimizer/tuner.py` | Auto-tuning with feedback loops |
| `safety/injection.py` | Prompt injection detection (SQL, prompt, code injection) |
| `safety/filter.py` | Output content filtering |
| `safety/jailbreak.py` | Jailbreak attempt detection and blocking |

**Prompt Chaining Flow:**

```
Prompt A (with vars) → Output A
        ↓
Prompt B (with vars + Output A) → Output B
        ↓
Conditional Branch ──→ Prompt C1 (if condition) → Output C1
                   └──→ Prompt C2 (else)        → Output C2
        ↓
Merge → Final Output
```

**Safety Layer:** All user inputs pass through injection detection before reaching any prompt template. System prompt boundaries are enforced at the template engine level. Outputs pass through content filtering before returning to users.

---

### 3.4 Agent Framework Layer

**Location:** `src/agents/`

Implements five core agent patterns plus a Supervisor for multi-agent coordination, each with lifecycle hooks, observable state transitions, and checkpoint/resume capability.

| Agent Pattern | File | Use Case |
|---------------|------|----------|
| **ReAct** | `react.py` | Tool-using tasks requiring Thought-Action-Observation loops |
| **Plan-Execute** | `plan_execute.py` | Structured workflows with step decomposition and re-planning |
| **Reflect** | `reflect.py` | Quality-critical output requiring self-critique and refinement |
| **Tree-of-Thought** | `tree_of_thought.py` | Complex reasoning with parallel reasoning branches |
| **MCTS** | `mcts.py` | Decision-space exploration using Monte Carlo Tree Search |
| **Supervisor** | `supervisor.py` | Multi-agent coordination with task delegation and aggregation |

**Agent Lifecycle:**

```
init() → think() → act() → observe() → [reflect()] → [think()...] → finish()
  │         │        │         │              │
  ▼         ▼        ▼         ▼              ▼
 Hook    Hook     Hook      Hook           Hook
(emit)  (emit)   (emit)    (emit)         (emit)
```

**Agent Memory System:**

- **Working Memory** (`agents/memory/working.py`): In-loop context buffer with token-budget-aware eviction. Stores the current conversation context and recent tool results.
- **Episodic Memory** (`agents/memory/episodic.py`): Session history with vector-backed retrieval. Stores past agent interactions for pattern recognition.
- **Semantic Memory** (`agents/memory/semantic.py`): Vector-backed knowledge store for domain knowledge and learned facts.

**Design Decision:** Each agent pattern is a separate class inheriting from `BaseAgent`, not a single agent with a strategy pattern. This is because the loop structure itself differs between patterns (ReAct is a flat loop, Tree-of-Thought is a branching tree, MCTS has simulate-evaluate-backprop). Trying to unify them under one class would require complex conditional logic that violates SRP.

---

### 3.5 Loop Engineering Layer

**Location:** `src/loops/`

Provides deterministic, observable, resumable agent loops with state machines, checkpoint systems, and safety enforcement.

| Component | Purpose |
|-----------|---------|
| `engine.py` | Core loop runner with configurable step function |
| `state_machine.py` | State transitions: idle → planning → executing → reflecting → error → done |
| `checkpoint.py` | JSON and SQLite checkpoint backends with auto-checkpointing |
| `observer.py` | Real-time event streaming and performance metrics |
| `cost_tracker.py` | Per-iteration token counting, per-model cost estimation, budget enforcement |
| `policies/retry.py` | Exponential backoff with jitter |
| `policies/circuit.py` | Circuit breaker with configurable thresholds |
| `policies/budget.py` | Token, time, and iteration budget enforcement |
| `templates/research.py` | Pre-built research loop pattern |
| `templates/code_review.py` | Pre-built code review loop pattern |
| `templates/debug.py` | Pre-built debug loop pattern |

**Loop State Machine:**

```
         ┌──────────┐
         │   idle   │
         └────┬─────┘
              │ start
         ┌────▼─────┐
    ┌───►│ planning │◄──────────┐
    │    └────┬─────┘           │
    │         │ plan_ready      │ re-plan
    │    ┌────▼──────┐    ┌─────┴──────┐
    │    │executing  │───►│ reflecting  │
    │    └────┬──────┘    └─────┬──────┘
    │         │ error            │ continue
    │    ┌────▼─────┐           │
    └────┤  error   │           │
         └────┬─────┘           │
              │ recover/abort   │
         ┌────▼─────┐           │
         │   done   │◄──────────┘
         └──────────┘
```

**Safety Enforcement:**

- Max iteration count (configurable per loop)
- Token budget enforcement (per-iteration and cumulative)
- Time budget enforcement (wall-clock timeout)
- Output validation at each step
- Automatic abort on safety violation
- Circuit breaker prevents cascading failures

---

### 3.6 Graph Orchestration Layer

**Location:** `src/graphs/`

DAG-based workflow engine with declarative DSL, parallel execution, conditional routing, and error recovery.

| Component | Purpose |
|-----------|---------|
| `engine.py` | DAG definition, validation, topological sort execution |
| `dsl.py` | YAML/JSON graph definition parser |
| `validator.py` | Graph validation (cycle detection, type checking, edge validation) |
| `executor.py` | Semaphore-based parallel branch execution with synchronization barriers |
| `router.py` | Expression-based conditional routing with default/fallback paths |
| `state.py` | Scoped graph state (node-local vs shared) with state snapshots and rollback |
| `visualizer.py` | Mermaid diagram generation and text-based rendering |
| `debugger.py` | Step-through execution, breakpoints, state inspection, replay |

**Node Types:**

| Node Type | File | Purpose |
|-----------|------|---------|
| Agent | `nodes/agent.py` | Delegates to an agent instance |
| Tool | `nodes/tool.py` | Executes a tool with parameters |
| Condition | `nodes/condition.py` | Evaluates expression for branching |
| Merge | `nodes/merge.py` | Synchronizes parallel branches |
| Transform | `nodes/transform.py` | Data transformation between nodes |

**Graph Definition Example (YAML DSL):**

```yaml
name: research_pipeline
nodes:
  - id: classify
    type: condition
    expression: "input.query_type == 'technical'"
  - id: tech_research
    type: agent
    agent: react_researcher
    inputs: { query: "{{ input.query }}" }
  - id: general_research
    type: agent
    agent: plan_execute_researcher
    inputs: { query: "{{ input.query }}" }
  - id: synthesize
    type: agent
    agent: reflect_synthesizer
    inputs: { findings: "{{ merge.tech_results + merge.general_results }}" }
edges:
  - from: classify
    to: tech_research
    condition: "input.query_type == 'technical'"
  - from: classify
    to: general_research
    condition: "input.query_type != 'technical'"
  - from: tech_research
    to: synthesize
  - from: general_research
    to: synthesize
```

**Error Recovery:**

- Per-node error handlers with configurable retry policies
- Fallback paths for failed nodes (alternative agent or skip)
- Graph-level retry with exponential backoff
- Partial result recovery (continue with available results)
- State rollback on failure for transactional-like behavior

---

### 3.7 Tool Integration Layer

**Location:** `src/tools/`

Unified integration framework for 15 agentic coding tools, each wrapped in an adapter providing consistent input/output schemas.

**15 Tool Adapters:**

| # | Tool | Adapter | Type |
|---|------|---------|------|
| 1 | Claude Code | `claude_code.py` | CLI Agent (Anthropic) |
| 2 | Codex | `codex.py` | CLI Agent (OpenAI) |
| 3 | OpenCode | `opencode.py` | Multi-model CLI Agent |
| 4 | Cursor | `cursor.py` | IDE-integrated Agent |
| 5 | GitHub Copilot | `copilot.py` | IDE Agent |
| 6 | Aider | `aider.py` | Terminal Pair Programmer |
| 7 | Cline | `cline.py` | VS Code Autonomous Agent |
| 8 | Continue | `continue_dev.py` | Open-source IDE Agent |
| 9 | Windsurf | `windsurf.py` | Codeium IDE Agent |
| 10 | Sourcegraph Agent | `sourcegraph.py` | Code Intelligence |
| 11 | Devin | `devin.py` | Autonomous Engineer |
| 12 | SWE-Agent | `swe_agent.py` | Research Coding Agent |
| 13 | AutoCodeRover | `auto_coder.py` | Program Repair Agent |
| 14 | OpenHands | `openhands.py` | Open-source Dev Agent |
| 15 | Agentless | `agentless.py` | Baseline Approach |

**Built-in Tools:** `file_ops.py`, `shell.py`, `web.py`, `api.py`, `db.py`

**Tool Executor:** Sandboxed execution environment with timeout enforcement, output validation, and resource cleanup.

**Tool Selection Logic:**

```
Task Type → Classifier → Capability Match → Cost-Aware Ranking → Selected Tool
                                                         ↓
                                              Fallback Tool Chain
```

---

### 3.8 Memory and Context Layer

**Location:** `src/memory/`, `src/context/`

Multi-tier memory system and context window management.

**Memory Tiers:**

| Tier | Component | Purpose | Backend |
|------|-----------|---------|---------|
| Working | `memory/working.py` | In-loop context buffer with eviction | In-memory |
| Episodic | `memory/episodic.py` | Session history with retrieval | SQLite |
| Semantic | `memory/semantic.py` | Knowledge store with vector search | Vector DB (Chroma/Pinecone/Qdrant) |
| Procedural | `memory/procedural.py` | Learned procedures and patterns | SQLite |

**Context Management:**

- **Context Manager** (`context/manager.py`): Token-aware context assembly with priority-based content selection
- **RAG Pipeline** (`context/rag/`): Configurable document chunking, embedding generation, semantic retrieval, reranking
- **Summarizer** (`context/summarizer/`): Conversation and document summarization with key point extraction
- **Memory Consolidation** (`context/memory/consolidation.py`): Periodic compression and organization of stored memories

---

### 3.9 Evaluation Framework Layer

**Location:** `src/eval/`

Comprehensive evaluation pipeline for prompts, agents, tools, and models.

| Component | Purpose |
|-----------|---------|
| `pipeline.py` | Eval pipeline orchestrator |
| `metrics/relevance.py` | Relevance scoring (semantic similarity, keyword match) |
| `metrics/accuracy.py` | Accuracy scoring (fact checking, correctness) |
| `metrics/safety.py` | Safety scoring (harmful content detection) |
| `metrics/latency.py` | Latency measurement (P50, P95, P99) |
| `benchmarks/prompts.py` | Standardized prompt evaluation tasks |
| `benchmarks/agents.py` | Agent performance benchmarks |
| `benchmarks/tools.py` | Tool capability evaluation |
| `regression.py` | Regression detection across versions |
| `reporter.py` | Evaluation result reporting and dashboards |

---

### 3.10 Production Infrastructure Layer

**Location:** `src/server/`

REST API server with authentication, rate limiting, observability, and deployment automation.

| Component | Purpose |
|-----------|---------|
| `app.py` | FastAPI application with OpenAPI spec |
| `routes/prompts.py` | Prompt management CRUD and execution |
| `routes/agents.py` | Agent execution and monitoring |
| `routes/graphs.py` | Graph definition, execution, and debugging |
| `routes/eval.py` | Evaluation pipeline triggering and results |
| `middleware/auth.py` | JWT-based authentication and RBAC |
| `middleware/rate_limit.py` | Per-user, per-model, per-tool rate limiting |
| `middleware/logging_mw.py` | Request/response logging with correlation IDs |

---

## 4. Data Flow

### 4.1 Request Lifecycle

```
User Request
    │
    ▼
┌─────────────┐     ┌──────────────┐     ┌──────────────┐
│ API Server  │────►│ Auth & Rate  │────►│ Route        │
│ (FastAPI)   │     │ Limiter      │     │ Dispatcher   │
└─────────────┘     └──────────────┘     └──────┬───────┘
                                                 │
                    ┌────────────────────────────┤
                    │                            │
               ┌────▼──────┐              ┌──────▼──────┐
               │ Prompt    │              │ Agent       │
               │ Request   │              │ Request     │
               └────┬──────┘              └──────┬──────┘
                    │                            │
               ┌────▼──────────┐          ┌──────▼────────┐
               │ Safety Layer  │          │ Agent Loop    │
               │ (injection    │          │ (state machine│
               │  detection)   │          │  + checkpoint)│
               └────┬──────────┘          └──────┬────────┘
                    │                            │
               ┌────▼──────────┐          ┌──────▼────────┐
               │ Template      │          │ Tool Calls    │
               │ Engine        │          │ (sandboxed)   │
               └────┬──────────┘          └──────┬────────┘
                    │                            │
               ┌────▼──────────┐          ┌──────▼────────┐
               │ Model Router  │          │ Model Router  │
               │ → Provider    │          │ → Provider    │
               └────┬──────────┘          └──────┬────────┘
                    │                            │
               ┌────▼──────────┐          ┌──────▼────────┐
               │ Output Filter │          │ Output Filter │
               └────┬──────────┘          └──────┬────────┘
                    │                            │
                    └─────────────┬──────────────┘
                                  │
                           ┌──────▼──────┐
                           │ Response    │
                           │ + Metrics   │
                           └─────────────┘
```

### 4.2 Graph Execution Flow

```
Graph Definition (YAML/JSON)
    │
    ▼
┌─────────────────┐
│ DSL Parser      │──── Validation ────► Error Report
└────────┬────────┘
         │
    ┌────▼─────────┐
    │ Topological   │
    │ Sort          │
    └────┬─────────┘
         │
    ┌────▼─────────┐    ┌──────────────┐
    │ Parallel      │───►│ Node Execute │
    │ Executor      │    │ (agent/tool/ │
    │ (semaphore)   │    │  condition)  │
    └────┬─────────┘    └──────┬───────┘
         │                     │
         │         ┌───────────▼───────────┐
         │         │ State Update          │
         │         │ (scoped to node)      │
         │         └───────────┬───────────┘
         │                     │
         │    ┌────────────────▼────────────────┐
         │    │ Next Nodes (check edge rules)   │
         │    └────────────────┬────────────────┘
         │                     │
         │              ┌──────▼──────┐
         └─────────────►│ All Done?   │── No ──► Loop
                        └──────┬──────┘
                               │ Yes
                        ┌──────▼──────┐
                        │ Merge Node  │
                        │ (aggregate) │
                        └──────┬──────┘
                               │
                        ┌──────▼──────┐
                        │ Graph Result│
                        └─────────────┘
```

---

## 5. Component Interactions

### 5.1 Module Dependency Matrix

| Consumes → | Core | Models | Prompts | Agents | Loops | Graphs | Tools | Memory | Eval |
|------------|:----:|:------:|:-------:|:------:|:-----:|:------:|:-----:|:------:|:----:|
| **Core** | — | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| **Models** | ✓ | — | ✓ | ✓ | — | — | — | — | ✓ |
| **Prompts** | ✓ | ✓ | — | ✓ | ✓ | ✓ | — | ✓ | — |
| **Agents** | ✓ | ✓ | ✓ | — | ✓ | ✓ | ✓ | ✓ | — |
| **Loops** | ✓ | — | — | ✓ | — | ✓ | ✓ | — | ✓ |
| **Graphs** | ✓ | — | — | ✓ | ✓ | — | ✓ | — | ✓ |
| **Tools** | ✓ | — | — | ✓ | — | — | — | — | — |
| **Memory** | ✓ | — | ✓ | ✓ | — | — | — | — | — |
| **Eval** | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | — | — |

### 5.2 Cross-Module Communication

**Event System:** Modules communicate through an event bus using lifecycle hooks. Each module emits events that other modules can subscribe to.

```python
# Hook registration example
hooks.register("agent.on_tool_use", log_tool_usage)
hooks.register("loop.on_iteration", update_cost_tracker)
hooks.register("graph.on_node_complete", update_visualizer)
```

**State Passing:** Graph nodes pass state through the shared `GraphState` object. Loop iterations pass state through `LoopState`. Agent steps pass state through `AgentState`.

**Shared Storage:** The storage layer (`src/storage/`) is shared across all modules for persistence. SQLite for structured data, Redis for caching, vector stores for embeddings.

---

## 6. Design Decisions

### 6.1 Adapter Pattern for Model Providers

**Decision:** Use per-provider adapter classes rather than a unified abstraction (e.g., LiteLLM).

**Rationale:**
- Native SDKs provide access to provider-specific features (tool use format, JSON mode, streaming)
- Adapter pattern isolates provider-specific quirks without polluting core code
- The router and fallback chain provide the unified experience on top

**Trade-off:** More adapter code to maintain, but better feature parity with each provider.

### 6.2 Separate Agent Classes per Pattern

**Decision:** Each agent pattern (ReAct, Plan-Execute, Reflect, ToT, MCTS) is a separate class rather than a strategy pattern on a single Agent class.

**Rationale:**
- The loop structure itself differs between patterns (flat loop vs. branching tree vs. simulate-evaluate-backprop)
- Trying to unify under one class would require complex conditional logic violating SRP
- Each pattern has unique lifecycle requirements

**Trade-off:** Some code duplication in lifecycle hooks, but much cleaner separation of concerns.

### 6.3 YAML/JSON DSL for Graph Definitions

**Decision:** Use declarative YAML/JSON for graph definitions rather than a Python DSL.

**Rationale:**
- Declarative definitions are easier to validate, visualize, and serialize
- Non-developers can understand and modify graph definitions
- Version control and diff are simpler with data files
- The graph engine can validate at definition time before execution

**Trade-off:** Less expressive than a Python DSL, but the trade-off favors safety and clarity.

### 6.4 SQLite as Default Storage

**Decision:** Use SQLite as the default storage backend with PostgreSQL as an optional upgrade.

**Rationale:**
- Zero-configuration for development and small deployments
- Sufficient for single-node production deployments
- Easy migration path to PostgreSQL for horizontal scaling
- Redis for caching layer handles high-throughput reads

**Trade-off:** SQLite has concurrency limitations under heavy write loads, but the system's primary bottleneck is LLM API latency, not storage.

### 6.5 Safety Layer as Middleware

**Decision:** Implement safety (injection detection, output filtering, jailbreak prevention) as middleware rather than in each module.

**Rationale:**
- Centralized safety rules are easier to audit and update
- Single point of enforcement prevents bypasses
- Reduces code duplication across modules
- Safety policies can be updated without touching module code

**Trade-off:** Slight performance overhead from middleware layer, but the security benefit far outweighs it.

---

## 7. Technology Choices

| Layer | Technology | Rationale |
|-------|------------|-----------|
| **Core Language** | Python 3.11+ | AI/ML ecosystem, async support, type hints, rapid development |
| **API Server** | FastAPI | Native async, OpenAPI spec generation, Pydantic validation |
| **Model SDKs** | Anthropic SDK, OpenAI SDK, Google AI SDK | Native provider access with feature parity |
| **Vector DB** | Chroma (default), Pinecone, Qdrant | Chroma for simplicity, Pinecone for scale, Qdrant for self-hosted |
| **Storage** | SQLite (default), PostgreSQL | SQLite for zero-config, PostgreSQL for production scale |
| **Cache** | Redis | High-throughput caching for responses and embeddings |
| **Observability** | OpenTelemetry + Prometheus + Grafana | Industry standard, vendor-neutral, rich ecosystem |
| **Testing** | pytest + Hypothesis | pytest for standard testing, Hypothesis for property-based testing |
| **CI/CD** | GitHub Actions + Docker + Kubernetes | GitHub Actions for CI, Docker for containerization, K8s for orchestration |
| **Monitoring** | Prometheus + Grafana + Sentry | Metrics + dashboards + error tracking |
| **TypeScript SDK** | Hono (TS) | Lightweight, fast, type-safe for TypeScript consumers |

**Why not use LangChain/LangGraph?**
- The system provides its own agent patterns, loop engine, and graph orchestrator with full control
- LangChain adds abstraction overhead and dependency complexity
- The system needs fine-grained control over lifecycle hooks, checkpoints, and cost tracking
- Custom implementation allows integration with 15+ tools that LangChain does not support

---

## 8. Cross-References

| Document | Description |
|----------|-------------|
| [API Reference](../api/reference.md) | Complete REST API documentation with all endpoints |
| [Getting Started](../tutorials/getting_started.md) | Step-by-step installation and first-use guide |
| [Prompt Cookbook](../cookbook/README.md) | 20+ prompt patterns with templates and tips |
| [Examples Index](../examples/README.md) | Worked examples across all system capabilities |
| [Architecture Decision Records](../adr/README.md) | Key ADRs documenting architectural choices |
| [Feature Catalog](../../features.md) | Complete feature list with specifications |
| [Build Plan](../../Build-plan.md) | 12-phase development roadmap |
| [File Structure](../../File-structure.md) | Complete directory layout and module organization |
| [Rules](../../rules.md) | Development standards and constraints |
| [Skills](../../skills.md) | Skill definitions and registry |
