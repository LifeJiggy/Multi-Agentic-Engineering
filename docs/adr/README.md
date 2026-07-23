# Architecture Decision Records — Advanced Claude Engineering System

## Table of Contents

- [1. Overview](#1-overview)
- [2. ADR Template](#2-adr-template)
- [3. ADR Index](#3-adr-index)
- [4. ADR-001: Model Abstraction Layer](#4-adr-001-model-abstraction-layer)
- [5. ADR-002: Agent Lifecycle and Patterns](#5-adr-002-agent-lifecycle-and-patterns)
- [6. ADR-003: Graph DSL Design](#6-adr-003-graph-dsl-design)
- [7. ADR-004: Memory Tier Architecture](#7-adr-004-memory-tier-architecture)
- [8. ADR-005: Evaluation Framework](#8-adr-005-evaluation-framework)
- [9. Superseded ADRs](#9-superseded-adrs)
- [10. Creating New ADRs](#10-creating-new-adrs)

---

## 1. Overview

Architecture Decision Records (ADRs) capture important architectural decisions along with their context and consequences. Each ADR documents a single decision, is immutable once accepted, and provides the rationale for why the system was built this way.

**When to create a new ADR:**

- Choosing between two or more fundamentally different approaches
- Deciding on a new technology, library, or framework
- Establishing a new pattern or convention
- Reversing a previous decision
- Addressing a significant technical trade-off

**ADR Lifecycle:**

```
Proposed → Accepted → [Superseded by new ADR]
```

- **Proposed:** Under review, not yet accepted
- **Accepted:** Decision is final and implemented
- **Superseded:** Replaced by a newer ADR (never deleted)

---

## 2. ADR Template

Use this template when creating new ADRs. Save files as `docs/adr/NNNN-title-slug.md`.

```markdown
# ADR-NNNN: Title

## Status

Proposed | Accepted | Superseded by [ADR-XXXX](#adr-xxxx-title)

## Date

YYYY-MM-DD

## Context

What is the issue that we're seeing that is motivating this decision or change?

## Decision

What is the change that we're proposing and/or doing?

## Consequences

### Positive
- [benefit 1]
- [benefit 2]

### Negative
- [drawback 1]
- [drawback 2]

### Risks
- [risk 1 and mitigation]

## Alternatives Considered

### Alternative 1: [Name]
[Description and why it was rejected]

### Alternative 2: [Name]
[Description and why it was rejected]

## References

- [Link to related documentation]
- [Link to external resources]
```

---

## 3. ADR Index

| ADR | Title | Status | Date |
|-----|-------|--------|------|
| [ADR-001](#adr-001-model-abstraction-layer) | Model Abstraction Layer | Accepted | 2025-01-15 |
| [ADR-002](#adr-002-agent-lifecycle-and-patterns) | Agent Lifecycle and Patterns | Accepted | 2025-02-01 |
| [ADR-003](#adr-003-graph-dsl-design) | Graph DSL Design | Accepted | 2025-02-15 |
| [ADR-004](#adr-004-memory-tier-architecture) | Memory Tier Architecture | Accepted | 2025-03-01 |
| [ADR-005](#adr-005-evaluation-framework) | Evaluation Framework | Accepted | 2025-03-15 |

---

## 4. ADR-001: Model Abstraction Layer

### Status

Accepted

### Date

2025-01-15

### Context

The system must support 15+ model providers (Anthropic Claude, OpenAI GPT, Google Gemini, Mistral, Meta Llama, DeepSeek, Alibaba Qwen, Cohere, xAI Grok, Together AI, Ollama, and more). Each provider has a different API surface, authentication method, request format, response format, error handling, and feature set (tool use, JSON mode, streaming, vision). We need a way to:

1. Use any model provider through a unified interface
2. Handle provider-specific quirks without polluting core code
3. Add new providers without modifying existing code
4. Support provider-specific features when needed
5. Enable routing, fallback, and cost optimization across providers

### Decision

Use the **Adapter Pattern** with a **per-provider adapter class** rather than a unified abstraction layer (like LiteLLM) or a single monolithic provider class.

Each provider gets its own adapter class (`ClaudeAdapter`, `OpenAIAdapter`, `GeminiAdapter`, etc.) that implements a shared `ModelProvider` interface. A `ModelRegistry` provides dynamic registration and lookup. A `ModelRouter` handles task-type-to-model mapping and cost optimization. A `FallbackChain` handles automatic failover.

### Consequences

**Positive:**
- Native SDK access: Each adapter uses the provider's official SDK, providing full feature parity (tool use format, streaming, JSON mode, vision)
- Isolation: Provider-specific quirks (e.g., Claude's tool_use format vs OpenAI's function_calling) are contained within adapters
- Extensibility: Adding a new provider requires only a new adapter class, no changes to core code
- Testability: Each adapter can be tested independently with provider-specific test cases
- Feature parity: Provider-specific features (e.g., Claude's extended thinking, GPT's response_format) are accessible through the adapter

**Negative:**
- Code duplication: Common logic (token counting, error handling) must be replicated across adapters or extracted to shared base classes
- Maintenance burden: Each adapter must be updated when the provider's API changes
- Learning curve: Developers must understand both the interface and the provider-specific adapter

**Risks:**
- Provider API changes may break adapters → Mitigated by versioned SDK dependencies and automated integration tests
- Too many adapters may become unmanageable → Mitigated by standardized adapter template and shared base class utilities

### Alternatives Considered

**Alternative 1: LiteLLM Unified Abstraction**
LiteLLM provides a single API that wraps 100+ providers. However, it abstracts away provider-specific features (tool use format, JSON mode, streaming behavior) and adds a dependency layer that limits our control. We rejected this because we need native SDK access for provider-specific features and full control over error handling and retry logic.

**Alternative 2: Single Monolithic Provider Class**
A single `ModelProvider` class with provider-specific branches (if/else or strategy pattern). This was rejected because it would create a god class violating SRP, making it difficult to maintain as providers are added or changed.

**Alternative 3: Plugin System with Dynamic Loading**
Load provider adapters dynamically from external packages. This was rejected for the initial version due to complexity, but is noted as a future enhancement (Phase 12).

### References

- [Model Provider Source](../../src/models/)
- [Model Registry API](../api/reference.md#11-model-endpoints)
- [Feature Catalog](../../features.md#f6-multi-model-support)

---

## 5. ADR-002: Agent Lifecycle and Patterns

### Status

Accepted

### Date

2025-02-01

### Context

The system needs to support 5 core agent patterns (ReAct, Plan-Execute, Reflect, Tree-of-Thought, MCTS) plus a Supervisor for multi-agent coordination. Each pattern has a fundamentally different loop structure:

- **ReAct:** Flat Thought-Action-Observation loop
- **Plan-Execute:** Plan decomposition → sequential execution → re-planning
- **Reflect:** Generate → Critique → Refine loop
- **Tree-of-Thought:** Branching parallel reasoning with evaluation and pruning
- **MCTS:** Simulate → Evaluate → Backprop cycle with UCB exploration

We need to decide how to structure agent implementations to support these diverse patterns while sharing common infrastructure (lifecycle hooks, memory, tool access, budgeting).

### Decision

Implement each agent pattern as a **separate class** inheriting from a `BaseAgent`, rather than using a single agent class with a strategy pattern. The `BaseAgent` provides lifecycle hooks and shared infrastructure, while each pattern class implements its unique loop structure.

### Consequences

**Positive:**
- Clean separation: Each pattern's unique loop logic is self-contained and easy to understand
- SRP compliance: Each class has a single responsibility (one agent pattern)
- Testability: Each pattern can be tested independently with pattern-specific test cases
- Extensibility: Adding a new pattern requires only a new class, not modifying existing patterns
- Lifecycle hooks: Common infrastructure (init, think, act, observe, finish) is shared via the base class

**Negative:**
- Code duplication: Some lifecycle hook logic is repeated across pattern classes
- Multiple classes to maintain: 5+ agent classes instead of one
- Inconsistent API surface: Different patterns may expose different method signatures

**Risks:**
- Lifecycle hook duplication → Mitigated by extracting common logic to base class methods that pattern classes call via `super()`
- Inconsistent API → Mitigated by strict interface contract in `BaseAgent`

### Alternatives Considered

**Alternative 1: Single Agent with Strategy Pattern**
One `Agent` class that takes a strategy object implementing the loop logic. This was rejected because the loop structure itself differs between patterns (flat loop vs branching tree vs simulate-evaluate-backprop), making a single interface awkward. The strategy pattern works best when the algorithm interface is the same but the implementation varies — here, the interface itself varies.

**Alternative 2: Function-Based Agents**
Each pattern as a standalone function rather than a class. This was rejected because agents need stateful lifecycle management (init, think, act, observe, finish hooks), memory, and tool access — state that is naturally encapsulated in a class.

**Alternative 3: Code Generation**
Auto-generate agent classes from pattern specifications. This was rejected as premature optimization — the 5 patterns are well-understood and don't benefit from generation.

### References

- [Agent Framework Source](../../src/agents/)
- [Agent Patterns API](../api/reference.md#82-create-agent)
- [Feature Catalog](../../features.md#f2-agentic-system-architecture)

---

## 6. ADR-003: Graph DSL Design

### Status

Accepted

### Date

2025-02-15

### Context

The graph orchestration layer needs a way to define DAG-based workflows. Key requirements:

1. Declare nodes and edges in a human-readable format
2. Validate graphs at definition time (before execution)
3. Support variable interpolation between nodes
4. Enable conditional routing and parallel execution
5. Allow graph reuse through import/include
6. Be version-controllable and diffable

We need to decide between a declarative DSL (YAML/JSON), a programmatic DSL (Python), or a hybrid approach.

### Decision

Use **YAML/JSON as the primary graph definition format** with a Python `GraphDefinition` class for programmatic construction and validation. YAML is the default for hand-authored graphs; JSON is used for API interchange. The Python class provides the same expressiveness for programmatic graph construction.

### Consequences

**Positive:**
- Human readability: YAML is easy to read, write, and understand without code
- Validation: Graphs can be validated at definition time before execution
- Version control: YAML files are easy to diff, merge, and track in git
- Non-developer access: Product managers and designers can understand and modify graph definitions
- Serialization: JSON/YAML are natively serializable for API responses and storage
- Interchange: JSON format enables cross-language graph sharing

**Negative:**
- Limited expressiveness: Complex logic (loops, dynamic node creation) is harder in YAML than Python
- Template syntax: Variable interpolation in YAML requires a template engine (Mustache-style)
- Type safety: YAML lacks compile-time type checking (mitigated by Pydantic validation)

**Risks:**
- YAML syntax errors may be hard to debug → Mitigated by clear error messages with line numbers in the DSL parser
- Complex graphs may be unwieldy in YAML → Mitigated by supporting Python GraphDefinition class for complex cases

### Alternatives Considered

**Alternative 1: Pure Python DSL**
Define graphs entirely in Python code (e.g., `graph.add_node("parse", type="tool", ...)`). This was rejected because it loses human readability, version control diffability, and non-developer accessibility. However, the Python `GraphDefinition` class is available as an alternative for programmatic graph construction.

**Alternative 2: Custom Graph Language**
Design a purpose-built graph language with its own syntax. This was rejected because it would require building a parser, IDE support, and documentation from scratch — YAML/JSON provides these capabilities out of the box.

**Alternative 3: Visual Graph Editor**
Build a drag-and-drop graph editor with JSON export. This was noted as a future enhancement (Phase 12) but was not chosen as the primary definition format because it adds significant UI complexity.

### References

- [Graph DSL Source](../../src/graphs/dsl.py)
- [Graph API](../api/reference.md#9-graph-endpoints)
- [Graph Templates](../../src/graphs/templates/)
- [Feature Catalog](../../features.md#f4-graph-orchestration)

---

## 7. ADR-004: Memory Tier Architecture

### Status

Accepted

### Date

2025-03-01

### Context

Agents need memory to maintain context across iterations and sessions. The requirements are:

1. **Working memory:** Fast, token-budget-aware context buffer for the current loop iteration
2. **Episodic memory:** Session history with retrieval for pattern recognition across past interactions
3. **Semantic memory:** Vector-backed knowledge store for domain knowledge and learned facts
4. **Memory consolidation:** Periodic compression and organization of stored memories
5. **Persistence:** Memory must survive process restarts
6. **Scalability:** Must work for both single-agent and multi-agent scenarios

Key trade-offs: speed vs. capacity, simplicity vs. richness, cost vs. quality.

### Decision

Implement a **four-tier memory architecture** with clear separation of concerns:

| Tier | Purpose | Backend | Access Pattern |
|------|---------|---------|----------------|
| Working | Current loop context buffer | In-memory (Python dict/list) | Read/write every step |
| Episodic | Session history with retrieval | SQLite | Write every interaction, read by similarity |
| Semantic | Domain knowledge store | Vector DB (Chroma/Pinecone/Qdrant) | Read by semantic search, write on learning |
| Procedural | Learned procedures | SQLite | Read by pattern match, write on discovery |

Each tier has a dedicated implementation class and a `MemoryManager` that coordinates consolidation and lifecycle.

### Consequences

**Positive:**
- Speed: Working memory is in-memory for sub-millisecond access
- Capacity: Episodic and semantic tiers store unlimited history
- Retrieval quality: Vector-backed semantic search finds relevant memories by meaning, not just keywords
- Persistence: SQLite and vector DB survive process restarts
- Cost control: Working memory eviction keeps token costs manageable
- Scalability: Each tier can be backed by different infrastructure as scale demands

**Negative:**
- Complexity: Four tiers to implement, test, and maintain
- Consistency: Cross-tier queries require merging results from different backends
- Consolidation overhead: Periodic memory compression consumes tokens and compute
- Storage cost: Vector DB for semantic memory adds infrastructure cost

**Risks:**
- Memory consolidation may lose important information → Mitigated by configurable consolidation policies with importance scoring
- Cross-tier consistency issues → Mitigated by clear read/write ownership rules (each tier owns its data)
- Vector DB dependency → Mitigated by Chroma as default (embedded, no external service) with Pinecone/Qdrant as optional upgrades

### Alternatives Considered

**Alternative 1: Single-tier In-Memory Only**
Store all memory in Python objects in memory. This was rejected because it loses persistence (memory is lost on restart) and cannot scale beyond single-process deployments.

**Alternative 2: Database-only (No Vector Search)**
Use SQLite for all memory tiers. This was rejected because semantic search is critical for finding relevant past interactions and domain knowledge — keyword search alone is insufficient for this use case.

**Alternative 3: External Memory Service (e.g., Mem0, Zep)**
Use a dedicated memory service. This was rejected for the initial version because it adds an external dependency and cost. The system's memory tiers provide the same functionality with full control. External services may be added as optional integrations in future phases.

### References

- [Memory Source](../../src/memory/)
- [Context Management](../../src/context/)
- [Memory API](../api/reference.md#13-memory-endpoints)
- [Feature Catalog](../../features.md#f8-context-memory-management)

---

## 8. ADR-005: Evaluation Framework

### Status

Accepted

### Date

2025-03-15

### Context

The system needs to evaluate the quality of prompts, agents, tools, and models. Requirements:

1. **Automated evaluation:** Run benchmarks without manual intervention
2. **Multiple metrics:** Relevance, accuracy, safety, latency
3. **Cross-model comparison:** Compare the same prompt/agent across different models
4. **Regression detection:** Detect quality drops when prompts or agents are updated
5. **Cost analysis:** Track token usage and API costs per evaluation
6. **Custom benchmarks:** Allow users to define their own evaluation tasks
7. **Reporting:** Generate human-readable and machine-readable reports

Key trade-offs: evaluation depth vs. speed, metric richness vs. simplicity, automation vs. human oversight.

### Decision

Build a **pipeline-based evaluation framework** with pluggable metrics, standardized benchmark suites, and regression detection. The pipeline orchestrates: test case selection → execution → metric scoring → comparison → reporting.

Use a **metric registry** pattern where each metric is a pluggable class implementing a standard interface. This allows adding new metrics without modifying the pipeline.

### Consequences

**Positive:**
- Extensibility: New metrics can be added as plug-in classes without modifying core pipeline
- Automation: Full pipeline runs without manual intervention
- Comparability: Standardized benchmarks enable fair cross-model and cross-version comparison
- Regression safety: Automated detection prevents quality drops from reaching production
- Cost awareness: Every evaluation includes token and cost tracking

**Negative:**
- Pipeline complexity: Orchestrating multi-step evaluation requires careful state management
- Metric subjectivity: Some metrics (relevance, quality) require LLM-as-judge, introducing variability
- Benchmark maintenance: Test cases must be kept up-to-date as models improve
- Cost: Running comprehensive evaluations consumes significant API tokens

**Risks:**
- LLM-as-judge metrics may be unreliable → Mitigated by using multiple judge models and calibration against human ratings
- Benchmark staleness → Mitigated by versioned benchmarks and automated freshness checks
- High evaluation costs → Mitigated by configurable sample sizes and incremental evaluation (only re-evaluate changed prompts)

### Alternatives Considered

**Alternative 1: Manual Evaluation Only**
Rely on human evaluators for all quality assessment. This was rejected because it doesn't scale, is slow, and introduces inconsistency between evaluators. Manual evaluation is retained as a calibration mechanism for automated metrics.

**Alternative 2: Third-Party Evaluation Service**
Use an external evaluation platform (e.g., Braintrust, LangSmith). This was rejected because it adds cost, dependency, and limits control over evaluation logic. The system's built-in framework provides the same capabilities with full control.

**Alternative 3: Simple Pass/Fail Testing**
Use binary pass/fail assertions instead of multi-metric scoring. This was rejected because it doesn't capture the nuance of prompt quality — a prompt can be partially correct, have varying safety levels, or be accurate but slow. Multi-metric scoring provides actionable insights.

### References

- [Eval Framework Source](../../src/eval/)
- [Eval API](../api/reference.md#10-evaluation-endpoints)
- [Feature Catalog](../../features.md#f9-evaluation-testing)

---

## 9. Superseded ADRs

None yet. This section will list ADRs that have been replaced by newer decisions.

---

## 10. Creating New ADRs

### Process

1. Create a new file: `docs/adr/NNNN-title-slug.md`
   - Use the next sequential number (NNNN)
   - Use lowercase kebab-case for the title slug
2. Fill in the [ADR Template](#2-adr-template)
3. Add the ADR to the [Index](#3-adr-index)
4. Submit a pull request for review
5. After approval, update status to "Accepted"

### Naming Convention

```
docs/adr/0001-model-abstraction-layer.md
docs/adr/0002-agent-lifecycle.md
docs/adr/0003-graph-dsl.md
```

### Quality Checklist

Before submitting an ADR:

- [ ] Context section clearly explains the problem
- [ ] Decision section states what will be done (not what was considered)
- [ ] Consequences section covers positive, negative, and risks
- [ ] At least two alternatives are considered and rejected with rationale
- [ ] References link to relevant source code and documentation
- [ ] Status is set to "Proposed" (changes to "Accepted" after review)
