# Worked Examples — Advanced Claude Engineering System

## Table of Contents

- [1. Overview](#1-overview)
- [2. Examples by Category](#2-examples-by-category)
  - [2.1 Prompt Engineering](#21-prompt-engineering)
  - [2.2 Agent Patterns](#22-agent-patterns)
  - [2.3 Loop Engineering](#23-loop-engineering)
  - [2.4 Graph Orchestration](#24-graph-orchestration)
  - [2.5 Tool Integrations](#25-tool-integrations)
  - [2.6 Multi-Model Workflows](#26-multi-model-workflows)
  - [2.7 Memory and Context](#27-memory-and-context)
  - [2.8 Evaluation](#28-evaluation)
  - [2.9 Production Patterns](#29-production-patterns)
  - [2.10 Safety and Security](#210-safety-and-security)
- [3. Difficulty Levels](#3-difficulty-levels)
- [4. Prerequisites Matrix](#4-prerequisites-matrix)
- [5. Running Examples](#5-running-examples)
- [6. Contributing Examples](#6-contributing-examples)

---

## 1. Overview

This document indexes 20+ worked examples demonstrating the Advanced Claude Engineering System. Each example includes complete code, explanations, and expected outputs. Examples are organized by category and difficulty level.

**Difficulty Levels:**

| Level | Icon | Description |
|-------|------|-------------|
| Beginner | `🟢` | No prior system knowledge required. Single-component examples. |
| Intermediate | `🟡` | Requires basic system setup. Multi-component integration. |
| Advanced | `🔴` | Requires deep system knowledge. Complex multi-step workflows. |

---

## 2. Examples by Category

### 2.1 Prompt Engineering

| # | Example | Difficulty | Description | File |
|---|---------|------------|-------------|------|
| 1 | Hello World Prompt | `🟢` | Create and execute your first prompt with variable interpolation | `examples/prompts/hello_world.py` |
| 2 | Few-Shot Code Review | `🟢` | Build a code review prompt with dynamic few-shot examples | `examples/prompts/few_shot_review.py` |
| 3 | Chain-of-Thought Reasoning | `🟡` | Implement step-by-step reasoning with CoT templates | `examples/prompts/cot_reasoning.py` |
| 4 | Persona-Based Prompts | `🟡` | Configure domain expert personas with tone and style | `examples/prompts/persona_expert.py` |
| 5 | Prompt Chaining Pipeline | `🟡` | Chain multiple prompts with conditional branching | `examples/prompts/chaining_pipeline.py` |
| 6 | Prompt A/B Testing | `🔴` | Run statistical A/B tests between prompt versions | `examples/prompts/ab_testing.py` |

**Example 1: Hello World Prompt**

```python
from src.prompts.engine import PromptEngine

engine = PromptEngine()

# Create template
template = engine.create(
    name="hello-world",
    template="You are a helpful assistant. Answer concisely:\n\n{{question}}",
    variables=["question"]
)

# Render with variables
rendered = engine.render(template.id, {"question": "What is ReAct?"})

# Execute
result = await engine.execute(
    template.id,
    variables={"question": "What is ReAct?"},
    model="claude-3.5-sonnet"
)
print(result.completion)
```

**Example 3: Chain-of-Thought Reasoning**

```python
from src.prompts.templates.cot import CoTTemplate

cot = CoTTemplate(
    name="math-reasoner",
    task_template="Solve this math problem step by step:\n\n{{problem}}",
    steps=[
        "Identify the known values",
        "Set up the equation",
        "Solve step by step",
        "Verify the answer"
    ],
    verification=True
)

result = await cot.execute(
    variables={"problem": "If a train travels 60 mph for 2.5 hours, then 80 mph for 1.5 hours, what is the total distance?"},
    model="claude-3.5-sonnet"
)
# Output includes step-by-step reasoning and verification
```

---

### 2.2 Agent Patterns

| # | Example | Difficulty | Description | File |
|---|---------|------------|-------------|------|
| 7 | ReAct File Explorer | `🟢` | Simple ReAct agent that searches and reads files | `examples/agents/react_file_explorer.py` |
| 8 | Plan-Execute Project Setup | `🟡` | Agent that plans and executes project scaffolding | `examples/agents/plan_execute_setup.py` |
| 9 | Reflect Code Writer | `🟡` | Self-critiquing code generation agent | `examples/agents/reflect_writer.py` |
| 10 | Tree-of-Thought Strategist | `🔴` | Multi-branch reasoning for strategic decisions | `examples/agents/tot_strategist.py` |
| 11 | MCTS Game Solver | `🔴` | Monte Carlo Tree Search for decision optimization | `examples/agents/mcts_solver.py` |
| 12 | Supervisor Multi-Agent | `🔴` | Coordinate multiple specialized agents | `examples/agents/supervisor_team.py` |

**Example 7: ReAct File Explorer**

```python
from src.agents.react import ReActAgent
from src.models.registry import ModelRegistry

registry = ModelRegistry()
model = registry.get("claude-3.5-sonnet")

agent = ReActAgent(
    model=model,
    tools=["file_ops", "shell"],
    max_iterations=15,
    token_budget=80000
)

result = await agent.execute(
    task="Find all TODO comments in the Python codebase and summarize them",
    context={"workspace": "/path/to/project"}
)

for step in result.trace:
    print(f"Step {step.number}: {step.thought}")
    print(f"  Action: {step.action}")
    print(f"  Result: {step.observation[:100]}...")
```

**Example 12: Supervisor Multi-Agent**

```python
from src.agents.supervisor import SupervisorAgent
from src.agents.react import ReActAgent

# Create specialized agents
researcher = ReActAgent(model=model, tools=["web", "file_ops"], name="researcher")
coder = ReActAgent(model=model, tools=["file_ops", "shell"], name="coder")
reviewer = ReActAgent(model=model, tools=["file_ops"], name="reviewer")

# Supervisor coordinates them
supervisor = SupervisorAgent(
    model=model,
    agents=[researcher, coder, reviewer],
    strategy="delegated"  # or "sequential", "parallel"
)

result = await supervisor.execute(
    task="Research the best HTTP library for Python, implement a REST API client, then review the code for security issues"
)
# Supervisor automatically:
# 1. Delegates research to researcher agent
# 2. Passes findings to coder agent
# 3. Sends code to reviewer agent
# 4. Aggregates results
```

---

### 2.3 Loop Engineering

| # | Example | Difficulty | Description | File |
|---|---------|------------|-------------|------|
| 13 | Basic Loop with Checkpoint | `🟢` | Create a resumable agent loop with checkpoints | `examples/loops/basic_checkpoint.py` |
| 14 | Cost-Tracked Research Loop | `🟡` | Loop with per-iteration cost tracking and budget enforcement | `examples/loops/cost_tracked.py` |
| 15 | Circuit Breaker Loop | `🔴` | Loop with circuit breaker for external API failures | `examples/loops/circuit_breaker.py` |

**Example 13: Basic Loop with Checkpoint**

```python
from src.loops.engine import LoopEngine
from src.agents.react import ReActAgent

agent = ReActAgent(model=model, tools=["web", "file_ops"])
loop = LoopEngine(
    agent=agent,
    max_iterations=20,
    checkpoint_interval=5
)

# Run loop
result = await loop.run(
    initial_state={"task": "Research prompt engineering best practices"}
)

# Later, resume from checkpoint
checkpoints = await loop.list_checkpoints()
resumed = await loop.resume(checkpoints[-1].id)
```

---

### 2.4 Graph Orchestration

| # | Example | Difficulty | Description | File |
|---|---------|------------|-------------|------|
| 16 | Linear Pipeline | `🟢` | Simple sequential pipeline: parse → analyze → report | `examples/graphs/linear_pipeline.py` |
| 17 | Map-Reduce Analysis | `🟡` | Parallel document analysis with merge | `examples/graphs/map_reduce.py` |
| 18 | Conditional Routing | `🟡` | Route tasks based on content type | `examples/graphs/conditional_routing.py` |
| 19 | Supervisor Graph | `🔴` | Multi-agent graph with supervisor coordination | `examples/graphs/supervisor_graph.py` |

**Example 16: Linear Pipeline**

```python
from src.graphs.engine import GraphEngine
from src.graphs.dsl import GraphDefinition

graph = GraphDefinition.from_yaml("""
name: analyze-and-report
nodes:
  - id: parse
    type: tool
    tool: file_ops
    config: { operation: read, path: "{{ input.file_path }}" }
  - id: analyze
    type: agent
    agent_id: agent_analyzer
    inputs: { content: "{{ parse.content }}" }
  - id: report
    type: agent
    agent_id: agent_reporter
    inputs: { analysis: "{{ analyze.result }}" }
edges:
  - from: parse
    to: analyze
  - from: analyze
    to: report
""")

engine = GraphEngine()
result = await engine.execute(graph, inputs={"file_path": "data/report.csv"})
print(result.node_results["report"]["result"])
```

**Example 18: Conditional Routing**

```python
from src.graphs.engine import GraphEngine
from src.graphs.dsl import GraphDefinition

graph = GraphDefinition.from_yaml("""
name: content-router
nodes:
  - id: classify
    type: condition
    expression: "input.content_type"
  - id: python_review
    type: agent
    agent_id: agent_python_expert
    inputs: { code: "{{ input.content }}" }
  - id: js_review
    type: agent
    agent_id: agent_js_expert
    inputs: { code: "{{ input.content }}" }
  - id: generic_review
    type: agent
    agent_id: agent_general_reviewer
    inputs: { content: "{{ input.content }}" }
edges:
  - from: classify
    to: python_review
    condition: "input.content_type == 'python'"
  - from: classify
    to: js_review
    condition: "input.content_type == 'javascript'"
  - from: classify
    to: generic_review
    condition: "input.content_type not in ['python', 'javascript']"
""")

engine = GraphEngine()
result = await engine.execute(graph, inputs={
    "content": "def add(a, b): return a + b",
    "content_type": "python"
})
```

---

### 2.5 Tool Integrations

| # | Example | Difficulty | Description | File |
|---|---------|------------|-------------|------|
| 20 | Claude Code Integration | `🟢` | Use Claude Code CLI as an agent tool | `examples/tools/claude_code.py` |
| 21 | Multi-Tool Chain | `🟡` | Chain file_ops → shell → web for complex tasks | `examples/tools/multi_tool_chain.py` |

---

### 2.6 Multi-Model Workflows

| # | Example | Difficulty | Description | File |
|---|---------|------------|-------------|------|
| 22 | Model Comparison | `🟡` | Run same prompt across multiple models and compare | `examples/models/comparison.py` |
| 23 | Fallback Chain | `🟡` | Configure automatic model fallback on failure | `examples/models/fallback_chain.py` |

---

### 2.7 Memory and Context

| # | Example | Difficulty | Description | File |
|---|---------|------------|-------------|------|
| 24 | RAG Pipeline | `🟡` | Build a retrieval-augmented generation pipeline | `examples/memory/rag_pipeline.py` |
| 25 | Long-Running Agent Memory | `🔴` | Agent with episodic memory across sessions | `examples/memory/long_running.py` |

---

### 2.8 Evaluation

| # | Example | Difficulty | Description | File |
|---|---------|------------|-------------|------|
| 26 | Prompt Evaluation | `🟡` | Evaluate a prompt against a benchmark suite | `examples/eval/prompt_eval.py` |
| 27 | Cross-Model Benchmark | `🔴` | Benchmark multiple models on the same task set | `examples/eval/cross_model.py` |

---

### 2.9 Production Patterns

| # | Example | Difficulty | Description | File |
|---|---------|------------|-------------|------|
| 28 | API Server Setup | `🟢` | Configure and deploy the API server | `examples/production/api_setup.py` |
| 29 | Monitoring Dashboard | `🟡` | Set up Prometheus + Grafana monitoring | `examples/production/monitoring.py` |

---

### 2.10 Safety and Security

| # | Example | Difficulty | Description | File |
|---|---------|------------|-------------|------|
| 30 | Injection Detection | `🟡` | Test and configure prompt injection detection | `examples/safety/injection_detection.py` |
| 31 | Output Filtering | `🟡` | Configure content filtering for agent outputs | `examples/safety/output_filtering.py` |

---

## 3. Difficulty Levels

### Beginner (`🟢`)

Single-component examples that demonstrate one feature in isolation.

**Prerequisites:**
- Python 3.11+
- System installed and configured
- At least one model API key

**Time:** 15-30 minutes each

### Intermediate (`🟡`)

Multi-component examples that integrate two or more system features.

**Prerequisites:**
- All beginner prerequisites
- Understanding of core concepts (agents, prompts, graphs)
- Familiarity with the API reference

**Time:** 30-60 minutes each

### Advanced (`🔴`)

Complex multi-step workflows combining multiple system layers.

**Prerequisites:**
- All intermediate prerequisites
- Deep understanding of agent patterns and graph orchestration
- Production deployment experience

**Time:** 60-120 minutes each

---

## 4. Prerequisites Matrix

| Example | Python | API Key | Docker | PostgreSQL | Redis | Ollama |
|---------|:------:|:-------:|:------:|:----------:|:-----:|:------:|
| 1-6 (Prompts) | ✓ | ✓ | | | | |
| 7-12 (Agents) | ✓ | ✓ | | | | |
| 13-15 (Loops) | ✓ | ✓ | | | | |
| 16-19 (Graphs) | ✓ | ✓ | | | | |
| 20-21 (Tools) | ✓ | ✓ | ✓ | | | |
| 22-23 (Models) | ✓ | ✓ (2+) | | | | ✓* |
| 24-25 (Memory) | ✓ | ✓ | | | ✓ | |
| 26-27 (Eval) | ✓ | ✓ (2+) | | | | |
| 28-29 (Production) | ✓ | ✓ | ✓ | ✓ | ✓ | |
| 30-31 (Safety) | ✓ | ✓ | | | | |

*\* Ollama only needed for local model examples*

---

## 5. Running Examples

### 5.1 Quick Start

```bash
# Install the system
pip install -e ".[dev]"

# Set up configuration
cp configs/models.example.yaml configs/models.yaml
# Edit with your API keys

# Run a simple example
python examples/prompts/hello_world.py

# Run with verbose output
python examples/prompts/hello_world.py --verbose
```

### 5.2 Run All Examples

```bash
# Run all beginner examples
python -m examples.run --level beginner

# Run all examples for a category
python -m examples.run --category prompts

# Run a specific example
python -m examples.run --example 7
```

### 5.3 Expected Output

Each example prints structured output showing:

1. **Configuration** — What was set up
2. **Execution** — Step-by-step progress
3. **Result** — Final output
4. **Metrics** — Tokens used, cost, duration

---

## 6. Contributing Examples

To add a new example:

1. Create a file in the appropriate `examples/` subdirectory
2. Follow the naming convention: `descriptive_name.py`
3. Include a module docstring explaining the example
4. Add the example to this index with difficulty and description
5. Ensure the example runs standalone with `python examples/path/to/example.py`
6. Include expected output in comments

**Example Template:**

```python
"""
Example N: [Title]
Difficulty: [🟢/🟡/🔴]
Description: [One-line description]

Prerequisites:
- [List prerequisites]

Expected Output:
- [What the user should see]
"""

import asyncio
from src.models.registry import ModelRegistry

async def main():
    registry = ModelRegistry()
    model = registry.get("claude-3.5-sonnet")

    # Example code here
    result = await model.complete(
        messages=[{"role": "user", "content": "Hello!"}]
    )
    print(result.content)

if __name__ == "__main__":
    asyncio.run(main())
```
