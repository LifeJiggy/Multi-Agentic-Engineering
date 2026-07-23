# Skills — Advanced Claude Engineering System

## Skill Registry

Skills are reusable knowledge modules that encapsulate domain expertise, workflows, and tool configurations for specific engineering tasks.

---

### S1: Prompt Engineering Skill

**Purpose:** Design, optimize, and evaluate prompts across all supported models.

**Sub-skills:**
- `prompt-design` — Create prompts from requirements (system, user, few-shot, CoT)
- `prompt-optimize` — Improve prompts via A/B testing and regression detection
- `prompt-evaluate` — Score prompts against benchmark tasks
- `prompt-safety` — Audit prompts for injection vulnerabilities and jailbreak risks
- `prompt-chain` — Compose multi-step prompt pipelines

**Trigger patterns:**
- "Create a system prompt for..."
- "Optimize this prompt for accuracy"
- "Chain these prompts into a pipeline"
- "Evaluate prompt quality"
- "Check prompt for injection risks"

---

### S2: Agent Design Skill

**Purpose:** Design, implement, and test agent patterns for specific task types.

**Sub-skills:**
- `agent-react` — Build ReAct agents for tool-using tasks
- `agent-plan-execute` — Build Plan-Execute agents for structured workflows
- `agent-reflect` — Build Reflect agents for quality-critical output
- `agent-tree-of-thought` — Build ToT agents for complex reasoning
- `agent-mcts` — Build MCTS agents for decision-space exploration
- `agent-supervisor` — Build Supervisor agents for multi-agent coordination

**Trigger patterns:**
- "Design a ReAct agent for..."
- "Build a plan-execute workflow"
- "Create a self-critiquing agent"
- "Orchestrate multiple agents"

---

### S3: Loop Engineering Skill

**Purpose:** Design, implement, and debug deterministic agent loops.

**Sub-skills:**
- `loop-design` — Define loop structure, state machine, and termination
- `loop-checkpoint` — Implement checkpoint and resume mechanisms
- `loop-budget` — Configure token, time, and iteration budgets
- `loop-observe` — Set up loop monitoring and event streaming
- `loop-debug` — Debug loop behavior with step-through tools

**Trigger patterns:**
- "Design a research loop for..."
- "Implement checkpoint/resume for this loop"
- "Set up cost tracking for this agent"
- "Debug why this loop isn't terminating"
- "Add retry logic with circuit breaker"

---

### S4: Graph Orchestration Skill

**Purpose:** Design and implement DAG-based workflows with parallel execution.

**Sub-skills:**
- `graph-design` — Design graph structure and node responsibilities
- `graph-define` — Write graph definitions in YAML/JSON DSL
- `graph-optimize` — Optimize graph execution (parallelism, caching)
- `graph-debug` — Debug graph execution with step-through and state inspection
- `graph-visualize` — Generate graph diagrams and execution traces

**Trigger patterns:**
- "Design a graph workflow for..."
- "Write a graph definition for multi-agent pipeline"
- "Optimize this graph for parallel execution"
- "Debug why this graph node is failing"
- "Generate a diagram of this workflow"

---

### S5: Tool Integration Skill

**Purpose:** Integrate and configure the 15 agentic tools.

**Sub-skills:**
- `tool-configure` — Set up and configure a specific tool
- `tool-select` — Choose the right tool for a given task type
- `tool-benchmark` — Evaluate tool performance on standard tasks
- `tool-route` — Route tasks to optimal tool chains

**Trigger patterns:**
- "Configure Claude Code for this project"
- "Select the best tool for code review"
- "Benchmark tools on this task set"
- "Route this task to the optimal tool chain"

**Tool-specific sub-skills:**
- `tool-claude-code` — Claude Code CLI configuration and usage
- `tool-codex` — OpenAI Codex CLI configuration and usage
- `tool-opencode` — OpenCode multi-model configuration
- `tool-cursor` — Cursor IDE integration patterns
- `tool-copilot` — GitHub Copilot integration patterns
- `tool-aider` — Aider terminal workflow
- `tool-cline` — Cline VS Code agent workflow
- `tool-continue` — Continue open-source agent workflow
- `tool-windsurf` — Windsurf IDE agent workflow
- `tool-sourcegraph` — Sourcegraph code intelligence
- `tool-devin` — Devin autonomous engineer workflow
- `tool-swe-agent` — SWE-Agent research workflow
- `tool-auto-coder` — AutoCodeRover repair workflow
- `tool-openhands` — OpenHands dev agent workflow
- `tool-agentless` — Agentless baseline comparison

---

### S6: Model Management Skill

**Purpose:** Select, configure, and optimize model usage across providers.

**Sub-skills:**
- `model-select` — Choose model based on task requirements and constraints
- `model-configure` — Set up model provider with API keys and options
- `model-route` — Route requests to optimal model based on cost/quality
- `model-fallback` — Configure fallback chains for provider failures
- `model-benchmark` — Evaluate model performance on standardized tasks

**Trigger patterns:**
- "Which model should I use for..."
- "Configure Claude for this use case"
- "Set up fallback from GPT-4 to Claude"
- "Benchmark models on this task set"

---

### S7: Context & Memory Skill

**Purpose:** Manage context windows, memory systems, and knowledge retrieval.

**Sub-skills:**
- `context-assemble` — Assemble context within token budget
- `rag-configure` — Set up RAG pipeline (chunking, embedding, retrieval)
- `memory-manage` — Configure memory tiers and consolidation
- `summarize` — Summarize conversations or documents

**Trigger patterns:**
- "Assemble context for this query within 8K tokens"
- "Set up RAG for these documents"
- "Configure memory for long-running agent"
- "Summarize this conversation"

---

### S8: Evaluation Skill

**Purpose:** Evaluate prompts, agents, tools, and models against benchmarks.

**Sub-skills:**
- `eval-run` — Run evaluation pipeline on target
- `eval-compare` — Compare results across versions
- `eval-report` — Generate evaluation reports
- `eval-regress` — Detect performance regressions

**Trigger patterns:**
- "Evaluate this prompt against the benchmark"
- "Compare agent versions A and B"
- "Generate an eval report for this model"
- "Check for regressions in this prompt update"

---

### S9: Production Deployment Skill

**Purpose:** Deploy, monitor, and operate the system in production.

**Sub-skills:**
- `deploy` — Deploy system to target environment
- `monitor` — Set up observability and alerting
- `secure` — Configure authentication, RBAC, and audit
- `scale` — Optimize for performance and cost at scale

**Trigger patterns:**
- "Deploy this to production"
- "Set up monitoring for this service"
- "Configure RBAC for this API"
- "Optimize this for high throughput"

---

### S10: Safety & Security Skill

**Purpose:** Ensure system safety, prevent misuse, and enforce policies.

**Sub-skills:**
- `safety-audit` — Audit system for safety vulnerabilities
- `injection-detect` — Detect and block prompt injection
- `output-filter` — Filter harmful or policy-violating outputs
- `jailbreak-prevent` — Detect and prevent jailbreak attempts

**Trigger patterns:**
- "Audit this system for safety issues"
- "Test for prompt injection vulnerabilities"
- "Filter this output for harmful content"
- "Check if this prompt can be jailbroken"

---

## Skill Loading Rules

1. **Match trigger patterns** against user request
2. **Load sub-skills** based on specific task requirements
3. **Combine skills** when task spans multiple domains
4. **Prefer specific skills** over generic ones
5. **Never load a skill** not listed above — infer from context

## Skill Composition

Skills can be composed for complex tasks:

| Task Pattern | Skills Composed |
|-------------|-----------------|
| Build agent for code review | S2 (agent-design) + S1 (prompt-engineering) + S3 (loop-engineering) |
| Multi-agent research pipeline | S4 (graph-orchestration) + S2 (agent-design) + S7 (context-memory) |
| Evaluate and deploy prompt system | S8 (evaluation) + S9 (production-deploy) + S1 (prompt-engineering) |
| Security audit of agent system | S10 (safety-security) + S2 (agent-design) + S5 (tool-integration) |
| Cross-model comparison | S6 (model-management) + S8 (evaluation) + S1 (prompt-engineering) |
