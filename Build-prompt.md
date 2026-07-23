# Build Prompts — Advanced Claude Engineering System

These are the canonical prompts for building each module of the system. Each prompt follows the structure: **Role → Context → Task → Constraints → Output**.

---

## BP1: Core Interfaces

```
Role: Senior Software Engineer specializing in type-safe system design.

Context: Building the Advanced Claude Engineering System — a multi-agent framework
spanning prompt engineering, agentic systems, loop engineering, and graph orchestration
across 15+ tools and models.

Task: Design and implement the core interfaces in src/core/interfaces.ts that define:
- ModelProvider: model invocation, streaming, token counting
- Agent: lifecycle hooks (init, think, act, observe, finish), state management
- Tool: typed input/output, execution, validation
- Loop: state machine transitions, checkpoint, observer events
- Graph: node types, edge validation, execution trace

Constraints:
- TypeScript with strict typing (no any)
- Every interface must have JSDoc documentation
- Every method must define its error types
- Immutable data where possible (readonly, as const)
- No implementation logic — interfaces only

Output: src/core/interfaces.ts with complete type definitions.
```

---

## BP2: Model Provider

```
Role: AI/ML Engineer with deep experience integrating LLM APIs.

Context: Building model adapters for the Advanced Claude Engineering System.
Need to support Claude, GPT, Gemini, Mistral, Llama, DeepSeek, Qwen, and more.

Task: Implement src/models/{model_name}.py — a model provider adapter that:
- Connects to the model API with proper authentication
- Sends prompts with model-specific formatting
- Handles streaming responses
- Counts tokens using model-specific tokenizers
- Reports costs based on pricing data
- Handles rate limits and errors gracefully

Constraints:
- Follow the ModelProvider interface from src/core/interfaces.py
- Use async/await for all API calls
- Implement proper retry with exponential backoff
- Log all API calls for observability
- Validate inputs before sending to API
- Handle context window limits per model
- No hardcoded API keys — use environment variables

Output: Complete model adapter with tests.
```

---

## BP3: Prompt Engine

```
Role: Prompt Engineering Specialist with production experience.

Context: Building the prompt engineering system for the Advanced Claude Engineering System.
Must support templates, few-shot, CoT, and chaining across all models.

Task: Implement src/prompts/engine.py — the prompt template engine that:
- Parses mustache/handlebars-style templates
- Supports variable interpolation ({{variable}})
- Supports conditional blocks ({{#if condition}}...{{/if}})
- Supports loops ({{#each items}}...{{/each}})
- Composes nested templates
- Validates template syntax before rendering

Constraints:
- Template syntax must be model-agnostic
- Templates must be version-controlled (version field)
- Rendering must be deterministic (same inputs → same output)
- Token count estimation after rendering
- Template caching for repeated renders
- Comprehensive error messages for invalid templates

Output: Complete prompt engine with tests and example templates.
```

---

## BP4: Agent Implementation

```
Role: Agentic Systems Architect with experience in ReAct, Plan-Execute, and ToT patterns.

Context: Building agent patterns for the Advanced Claude Engineering System.
Each agent must follow the base agent lifecycle and be observable.

Task: Implement src/agents/{pattern}.py — an agent pattern that:
- Follows the Agent interface lifecycle (init → think → act → observe → finish)
- Implements the specific pattern logic (e.g., ReAct: Thought-Action-Observation)
- Emits events at each lifecycle stage
- Manages tool calls through the Tool interface
- Enforces budgets (max steps, tokens, time)
- Supports checkpoint and resume
- Logs all reasoning and actions

Constraints:
- Must be testable in isolation (mock tools, mock model)
- Must handle model errors gracefully (retry, fallback, abort)
- Must produce structured output (not raw text)
- Must emit observability events at each step
- Must enforce resource budgets
- Must be resumable from any checkpoint

Output: Complete agent implementation with unit tests.
```

---

## BP5: Loop Engine

```
Role: Systems Engineer specializing in deterministic state machines.

Context: Building loop engineering for the Advanced Claude Engineering System.
Loops must be observable, resumable, and budget-enforced.

Task: Implement src/loops/engine.py — the loop runner that:
- Runs a step function in a loop until termination
- Manages state transitions via state machine
- Emits events at each step (start, step, error, finish)
- Enforces max iterations, token budget, time budget
- Supports checkpoint and resume from any step
- Handles errors with configurable retry policies
- Tracks costs per iteration and total

Constraints:
- Loop state must be serializable (JSON)
- Step function must be pure (state in, state out)
- Observer pattern for extensibility (add observers without modifying engine)
- Circuit breaker for repeated failures
- Graceful shutdown support
- Deterministic execution (same state → same next state)

Output: Complete loop engine with state machine and tests.
```

---

## BP6: Graph Engine

```
Role: Workflow Orchestration Engineer with DAG execution experience.

Context: Building graph orchestration for the Advanced Claude Engineering System.
Graphs define multi-agent workflows with parallel execution and conditional routing.

Task: Implement src/graphs/engine.py — the graph execution engine that:
- Parses graph definitions from YAML/JSON DSL
- Validates graph structure (DAG check, cycle detection)
- Executes nodes in topological order
- Supports parallel execution of independent branches
- Routes conditionally based on node output
- Manages shared and scoped state between nodes
- Handles per-node errors with fallback paths
- Supports graph-level retry policies

Constraints:
- Graph definition must be declarative (no code in YAML)
- Execution must be traceable (node-level logging)
- Must enforce timeout per node and per graph
- Must support partial completion (some nodes fail, others succeed)
- Must be debuggable (step-through, breakpoints)
- Must generate execution trace for visualization

Output: Complete graph engine with DSL parser and tests.
```

---

## BP7: Tool Adapter

```
Role: Integration Engineer with experience connecting diverse tool APIs.

Context: Building tool adapters for the 15 agentic tools in the Advanced
Claude Engineering System. Each tool must present a unified interface.

Task: Implement src/tools/adapters/{tool_name}.py — a tool adapter that:
- Connects to the tool via its CLI, API, or SDK
- Translates unified tool calls to tool-specific format
- Translates tool responses back to unified format
- Declares tool capabilities (what it can do)
- Reports health status
- Tracks usage metrics

Constraints:
- Must implement the Tool interface from src/core/interfaces.py
- Must handle tool-specific authentication
- Must enforce timeouts on tool execution
- Must validate tool output against expected schema
- Must clean up resources after execution
- Must be independently testable

Output: Complete tool adapter with tests and capability declaration.
```

---

## BP8: Evaluation Pipeline

```
Role: ML Engineer specializing in model and system evaluation.

Context: Building evaluation framework for the Advanced Claude Engineering System.
Must evaluate prompts, agents, tools, and models against benchmarks.

Task: Implement src/eval/pipeline.py — the evaluation pipeline that:
- Loads benchmark tasks from configuration
- Runs target (prompt/agent/tool/model) against tasks
- Scores results using configured metrics
- Compares results across versions
- Detects regressions with statistical significance
- Generates evaluation reports

Constraints:
- Evaluation must be reproducible (fixed random seeds)
- Results must be persisted (SQLite/JSON)
- Must support parallel evaluation of independent tasks
- Must produce structured output (machine-readable)
- Must generate human-readable reports
- Must detect and alert on regressions

Output: Complete evaluation pipeline with metrics and tests.
```

---

## BP9: API Server

```
Role: Backend Engineer with FastAPI production experience.

Context: Building the API server for the Advanced Claude Engineering System.
Must expose all system capabilities via RESTful API.

Task: Implement src/server/app.py and routes — the API server that:
- Exposes endpoints for prompt management, agent execution, graph operations
- Authenticates requests (JWT)
- Enforces rate limits per user/key
- Validates request/response schemas
- Logs all requests with correlation IDs
- Handles errors consistently
- Serves OpenAPI documentation

Constraints:
- Use FastAPI with Pydantic models
- Async endpoints for all operations
- Proper HTTP status codes
- Request/response validation via Pydantic
- Rate limiting with Redis-backed counters
- CORS configuration
- Health check endpoint

Output: Complete API server with routes, middleware, and tests.
```

---

## BP10: Full System Integration

```
Role: Systems Architect integrating all components.

Context: All modules of the Advanced Claude Engineering System are implemented.
Need to integrate them into a cohesive, working system.

Task: Integrate all modules:
- Wire model providers into agent implementations
- Wire agents into loop engine
- Wire loops into graph engine
- Wire tools into agent tool-calling
- Wire context manager into agent memory
- Wire evaluation pipeline against all components
- Wire API server to all components
- Configure logging, monitoring, and tracing

Constraints:
- Integration must be testable (integration test suite)
- No circular dependencies between modules
- Configuration-driven wiring (not hardcoded)
- Graceful degradation when components fail
- Performance benchmarks pass (latency, throughput)
- All safety guardrails active

Output: Integrated system with integration tests and benchmarks.
```

---

## Prompt Usage Guide

1. **Select the build prompt** matching your current phase/module
2. **Customize the Context** section with your specific requirements
3. **Adjust Constraints** based on your project standards
4. **Run the prompt** against your chosen agent/model
5. **Review output** against the constraints checklist
6. **Iterate** if output doesn't meet requirements

## Prompt Versioning

| Version | Date | Changes |
|---------|------|---------|
| 1.0 | 2025-07-21 | Initial build prompt set |

Update this table when prompts are modified.
