# Agentic Systems — Pillar II of Multi-Agentic-Engineering

The Agentic Systems pillar is the autonomous decision-making engine of Multi-Agentic-Engineering. It provides six production-grade agent patterns — ReAct, Plan-Execute, Reflect, Tree-of-Thought, MCTS, and Supervisor — each built on a shared `BaseAgent` abstraction with integrated memory, tools, model routing, safety guardrails, and cost enforcement.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Architecture](#2-architecture)
3. [Agent Lifecycle](#3-agent-lifecycle)
4. [ReAct Agent](#4-react-agent)
5. [Plan-Execute Agent](#5-plan-execute-agent)
6. [Reflect Agent](#6-reflect-agent)
7. [Tree-of-Thought Agent](#7-tree-of-thought-agent)
8. [MCTS Agent](#8-mcts-agent)
9. [Supervisor Agent](#9-supervisor-agent)
10. [Agent Patterns](#10-agent-patterns)
11. [Memory Integration](#11-memory-integration)
12. [Tool Integration](#12-tool-integration)
13. [Model Integration](#13-model-integration)
14. [API Reference](#14-api-reference)
15. [Examples](#15-examples)

---

## 1. Overview

### What Agentic Systems Means in This System

In Multi-Agentic-Engineering, "Agentic Systems" refers to autonomous agents that observe their environment, reason about goals, take actions through tools, and iterate until the task is complete or a budget is exhausted. Every agent inherits from `BaseAgent`, which provides a uniform lifecycle (`init → think → act → observe → finish`), integrated memory access, tool calling, model routing, and checkpoint/resume capabilities.

The system provides **six distinct agent patterns**, each optimized for different task characteristics:

| Pattern | Core Idea | Optimal Task Profile |
|---------|-----------|---------------------|
| ReAct | Thought-Action-Observation loop | Tool-heavy, iterative reasoning |
| Plan-Execute | Decompose → execute sequentially | Structured multi-step workflows |
| Reflect | Generate → critique → revise | Quality-critical output |
| Tree-of-Thought | Parallel reasoning branches | Complex creative/analytical problems |
| MCTS | Simulate → evaluate → backprop | Decision-space exploration |
| Supervisor | Delegate → aggregate | Multi-agent coordination |

### Why It Matters

Without a unified agent abstraction, developers must rebuild lifecycle management, tool calling, memory, error handling, and cost tracking for every new agent type. The Agentic Systems pillar eliminates this duplication:

1. **One base class** for all agent patterns — shared lifecycle, state management, and configuration.
2. **Pluggable tools and models** — register tools once, use them from any pattern.
3. **Integrated memory** — working, episodic, and semantic memory available to every agent.
4. **Budget enforcement** — token and cost limits enforced at every iteration.
5. **Checkpoint/resume** — any agent can be paused, serialized, and resumed later.

### Connection to the Other Pillars

```mermaid
graph TB
    subgraph "Multi-Agentic-Engineering — Four Pillars"
        direction LR
        PE["1. Prompt Engineering<br/>Templates, few-shot, CoT,<br/>persona, chaining, safety"]
        AS["2. Agentic Systems<br/>ReAct, Plan-Execute, Reflect,<br/>ToT, MCTS, Supervisor"]
        LE["3. Loop Engineering<br/>State machine, checkpoint,<br/>observer, cost tracker, policies"]
        GO["4. Graph Orchestration<br/>DSL parser, parallel executor,<br/>conditional router, state manager"]
    end

    PE -->|"renders prompts for"| AS
    AS -->|"runs inside loops of"| LE
    LE -->|"orchestrates via"| GO
    GO -->|"calls agents from"| AS

    style AS fill:#4fc3f7,stroke:#0288d1,stroke-width:3px,color:#000
    style PE fill:#e3f2fd,stroke:#90caf9
    style LE fill:#e8f5e9,stroke:#a5d6a7
    style GO fill:#fff3e0,stroke:#ffcc80
```

**Prompt Engineering** provides the templates, few-shot examples, and chain-of-thought structures that agents use when calling models. **Loop Engineering** provides the state machine, checkpoint, and budget enforcement that govern agent execution. **Graph Orchestration** provides the DAG engine that coordinates multiple agents into multi-agent workflows. The Agentic Systems pillar sits at the center, consuming prompts, running inside loops, and being orchestrated by graphs.

---

## 2. Architecture

### Agent Class Hierarchy

The system defines a clear inheritance hierarchy: one abstract `BaseAgent` and six concrete pattern implementations.

```mermaid
classDiagram
    class BaseAgent {
        +str agent_id
        +str agent_type
        +AgentState state
        +MemorySystem memory
        +ToolRegistry tools
        +AgentConfig config
        +execute(task) AgentResult
        +think(observation) Thought
        +act(thought) Action
        +reflect(outcome) Reflection
        +get_state() AgentState
        +reset()
        +get_history() List~Message~
    }

    class ReActAgent {
        +int max_iterations
        +float confidence_threshold
        +execute(task) AgentResult
        +_reason_cycle(observation) Action
        +_should_stop(thoughts) bool
    }

    class PlanExecuteAgent {
        +Plan current_plan
        +List~PlanStep~ step_history
        +int max_replans
        +execute(task) AgentResult
        +_create_plan(task) Plan
        +_execute_step(step) StepResult
        +_replan(plan, result) Plan
    }

    class ReflectAgent {
        +List~Reflection~ reflections
        +int max_reflections
        +float quality_threshold
        +execute(task) AgentResult
        +_initial_response(task) Response
        +_self_critique(response) Critique
        +_revise(response, critique) Response
    }

    class TreeOfThoughtAgent {
        +int branch_factor
        +int max_depth
        +EvalFunction evaluator
        +execute(task) AgentResult
        +_generate_thoughts(state) List~Thought~
        +_evaluate_thoughts(thoughts) List~float~
        +_select_best(thoughts, scores) Thought
    }

    class MCTSAgent {
        +int num_simulations
        +float exploration_weight
        +MCTSNode root
        +execute(task) AgentResult
        +_select(node) MCTSNode
        +_expand(node) MCTSNode
        +_simulate(node) float
        +_backpropagate(node, reward)
    }

    class SupervisorAgent {
        +List~BaseAgent~ workers
        +DelegationStrategy strategy
        +execute(task) AgentResult
        +_analyze_task(task) TaskAnalysis
        +_delegate(subtask, worker) SubtaskResult
        +_aggregate(results) AgentResult
    }

    BaseAgent <|-- ReActAgent
    BaseAgent <|-- PlanExecuteAgent
    BaseAgent <|-- ReflectAgent
    BaseAgent <|-- TreeOfThoughtAgent
    BaseAgent <|-- MCTSAgent
    BaseAgent <|-- SupervisorAgent
    SupervisorAgent o-- BaseAgent : manages N workers
```

### Data Flow of Agent Execution

Every agent execution follows a common data flow: the task enters, the agent assembles context from memory, calls the model for reasoning, invokes tools, observes results, and iterates until completion or budget exhaustion.

```mermaid
sequenceDiagram
    participant U as User / Caller
    participant A as BaseAgent
    participant M as MemorySystem
    participant MDL as Model Router
    participant T as ToolRegistry
    participant B as Budget Enforcer

    U->>A: execute(task)
    A->>B: check_budget(initial)
    B-->>A: budget_ok

    A->>M: query(task, limit=20)
    M-->>A: relevant_episodes + facts

    A->>A: assemble_context(episodes, facts, task)

    loop Iteration (max_iterations)
        A->>B: check_budget(step)
        B-->>A: budget_remaining

        A->>MDL: generate(prompt)
        MDL-->>A: thought / action

        alt Tool Call
            A->>T: execute(tool_name, params)
            T-->>A: tool_result
            A->>M: store_observation(tool_result)
        else Final Answer
            A-->>U: AgentResult(answer, steps, cost)
        end

        A->>A: evaluate_stopping_condition()
    end
```

### Supporting Types

```mermaid
classDiagram
    class AgentResult {
        +str answer
        +List~Step~ steps
        +float confidence
        +Dict metadata
        +bool success
        +str error
    }

    class AgentState {
        +str status
        +int step_count
        +float total_cost
        +List~Message~ messages
        +Dict context
    }

    class Thought {
        +str content
        +float confidence
        +List~str~ reasoning
        +Dict metadata
    }

    class Action {
        +str tool_name
        +Dict parameters
        +str description
        +int priority
    }

    class Reflection {
        +str assessment
        +List~str~ issues
        +List~str~ suggestions
        +float quality_score
    }

    class Message {
        +str role
        +str content
        +str timestamp
        +Dict metadata
    }
```

---

## 3. Agent Lifecycle

Every agent follows the same lifecycle: `Idle → Planning → Executing → Thinking → Reflecting → Completed/Failed`. This lifecycle is governed by a state machine that enforces valid transitions and enables checkpoint/resume.

### Lifecycle State Diagram

```mermaid
stateDiagram-v2
    [*] --> Idle

    Idle --> Planning : execute(task)
    Planning --> Executing : plan_created

    Executing --> Thinking : observation_received
    Thinking --> Executing : action_decided

    Executing --> Reflecting : task_complete
    Reflecting --> Executing : revision_needed
    Reflecting --> Completed : satisfied

    Executing --> Error : failure
    Error --> Retrying : retry_possible
    Retrying --> Executing : retry
    Error --> Failed : max_retries

    Completed --> Idle : reset()
    Failed --> Idle : reset()

    Executing --> Paused : user_pause
    Paused --> Executing : user_resume
```

### State Transitions

| State | Description | Entry Condition | Exit Condition |
|-------|-------------|----------------|----------------|
| `Idle` | Agent ready for new task | Initial state or after reset | Task received |
| `Planning` | Creating execution plan | Task received | Plan complete |
| `Executing` | Performing actions | Plan ready | Step complete or error |
| `Thinking` | Processing observations | Observation received | Decision made |
| `Reflecting` | Evaluating outcomes | Task complete | Satisfied or revision needed |
| `Completed` | Task successfully finished | Satisfactory outcome | Reset called |
| `Failed` | Task could not be completed | Unrecoverable error | Reset called |
| `Error` | Temporary failure state | Execution error | Retry or fail |
| `Retrying` | Attempting recovery | Error with retries left | Retry execution |
| `Paused` | User-initiated pause | User pause request | User resume request |

### Checkpoint and Resume

The agent state is periodically serialized to the checkpoint backend (JSON file or SQLite), enabling resume after crashes or intentional pauses.

```mermaid
sequenceDiagram
    participant A as Agent
    participant C as CheckpointManager
    participant B as Backend (JSON/SQLite)

    Note over A: Execution starts
    A->>C: save(loop_id, iteration, state)
    C->>B: write(checkpoint_data)
    B-->>C: checkpoint_id

    Note over A: Agent runs steps...

    A->>C: save(loop_id, iteration, state)
    C->>B: write(checkpoint_data)
    B-->>C: checkpoint_id

    Note over A: Crash / Pause

    A->>C: get_latest(loop_id)
    C->>B: read(checkpoint_id)
    B-->>C: checkpoint_data
    C-->>A: restored_state

    Note over A: Resume execution
```

**Checkpoint data includes:**
- Agent state (status, step_count, total_cost)
- Conversation history (messages)
- Working memory snapshot
- Current plan state (for Plan-Execute agents)
- Tool call history
- Random seed (for reproducibility)

### Budget Enforcement

Budget limits are checked at every iteration to prevent runaway costs.

```mermaid
flowchart TD
    A[Step Start] --> B{Token Budget?}
    B -->|Under| C{Cost Budget?}
    B -->|Over| D[HALT: Token Limit]
    C -->|Under| E{Time Budget?}
    C -->|Over| F[HALT: Cost Limit]
    E -->|Under| G[Execute Step]
    E -->|Over| H[HALT: Time Limit]

    G --> I[Record Usage]
    I --> J{Budget Warning?}
    J -->|No| K[Continue]
    J -->|Yes| L[Log Warning]
    L --> K

    style D fill:#ffcdd2
    style F fill:#ffcdd2
    style H fill:#ffcdd2
    style G fill:#c8e6c9
```

**Budget configuration:**

```python
@dataclass
class BudgetConfig:
    max_tokens: int = 100_000          # Total token budget
    max_cost_usd: float = 5.00         # Total cost budget
    max_iterations: int = 50           # Maximum steps
    max_time_seconds: int = 600        # Maximum wall time
    warning_threshold: float = 0.8     # Warn at 80% usage
```

---

## 4. ReAct Agent

The ReAct (Reasoning + Acting) agent implements a Thought-Action-Observation loop. At each step, the agent reasons about the current state, decides on a tool call, executes the tool, and observes the result. This pattern is ideal for tasks requiring iterative tool use with reasoning between calls.

### When to Use

- Tasks requiring multiple tool calls (web search, code execution, database queries)
- Simple to moderate reasoning depth (3-10 iterations)
- Quick response needed (2-5 second latency)
- Limited context requirements

### Thought-Action-Observation Loop

```mermaid
flowchart TD
    START[Task Received] --> T1

    T1["Thought 1: I need to find X"] --> A1["Action: search_web(X)"]
    A1 --> O1["Observation: Found data D1"]
    O1 --> T2

    T2["Thought 2: Based on D1, I need Y"] --> A2["Action: query_db(Y)"]
    A2 --> O2["Observation: Found data D2"]
    O2 --> T3

    T3["Thought 3: I have enough info"] --> A3["Action: generate_answer(D1, D2)"]
    A3 --> O3["Observation: Answer generated"]
    O3 --> DONE["Return Answer"]

    style T1 fill:#e3f2fd
    style T2 fill:#e3f2fd
    style T3 fill:#e3f2fd
    style A1 fill:#fff3e0
    style A2 fill:#fff3e0
    style A3 fill:#fff3e0
    style O1 fill:#e8f5e9
    style O2 fill:#e8f5e9
    style O3 fill:#e8f5e9
    style DONE fill:#c8e6c9
```

### Reasoning Trace

Each reasoning cycle produces a structured trace:

```mermaid
sequenceDiagram
    participant A as ReActAgent
    participant MDL as Model
    participant T as Tool
    participant M as Memory

    A->>MDL: prompt + task + history
    MDL-->>A: Thought: "I need to check weather"

    A->>MDL: prompt + thought
    MDL-->>A: Action: {tool: "weather", params: {city: "Tokyo"}}

    A->>T: execute("weather", {city: "Tokyo"})
    T-->>A: {temp: 22, condition: "sunny"}

    A->>M: store_observation("weather: 22C sunny")

    A->>MDL: prompt + thought + action + observation
    MDL-->>A: Thought: "Got the weather, now answer"

    A->>MDL: prompt + full_trace
    MDL-->>A: Final: "It's 22°C and sunny in Tokyo"
```

### Stopping Conditions

The ReAct agent stops when any of these conditions is met:

1. **Confidence threshold** — the latest thought has confidence >= `confidence_threshold` (default 0.8)
2. **Max iterations** — `max_iterations` reached (default 10)
3. **Final answer detected** — the model generates a concluding response without a tool call
4. **Budget exhausted** — token or cost budget exceeded

### Implementation

```python
class ReActAgent(BaseAgent):
    def __init__(
        self,
        agent_id: str,
        config: Optional[AgentConfig] = None,
        tools: Optional[ToolRegistry] = None,
        memory: Optional[MemorySystem] = None,
        max_iterations: int = 10,
        confidence_threshold: float = 0.8
    ) -> None:
        super().__init__(agent_id, "react", config, tools, memory)
        self.max_iterations = max_iterations
        self.confidence_threshold = confidence_threshold

    async def execute(self, task: str) -> AgentResult:
        self.state.status = AgentStatus.EXECUTING
        observations = [task]

        for i in range(self.max_iterations):
            observation = "\n".join(observations)
            thought = await self.think(observation)

            if thought.confidence >= self.confidence_threshold:
                return self._build_result(thought.content, True)

            action = await self.act(thought)

            if action.tool_name == "final_answer":
                return self._build_result(action.parameters["answer"], True)

            result = await self.tools.execute(action.tool_name, action.parameters)
            observations.append(f"Observation: {result}")

        return self._build_result("Max iterations reached", False)
```

---

## 5. Plan-Execute Agent

The Plan-Execute agent decomposes a complex task into ordered steps, executes each step sequentially, and replans when a step fails. This pattern is ideal for structured workflows where the sequence of operations matters.

### When to Use

- Complex multi-step tasks (research → analysis → report)
- Tasks requiring coordination between steps
- Predictable execution paths
- Progress tracking needed

### Plan Creation and Execution Flow

```mermaid
flowchart TD
    START[Task Received] --> ANALYZE[Analyze Requirements]
    ANALYZE --> PLAN[Create Plan]

    PLAN --> S1[Step 1: Gather Data]
    S1 --> V1{Validate Step 1}
    V1 -->|Success| S2[Step 2: Analyze Data]
    V1 -->|Failure| R1[Replan]

    S2 --> V2{Validate Step 2}
    V2 -->|Success| S3[Step 3: Generate Report]
    V2 -->|Failure| R1

    S3 --> V3{Validate Step 3}
    V3 -->|Success| S4[Step 4: Review]
    V3 -->|Failure| R1

    S4 --> COMPLETE[Task Complete]

    R1 --> CHECK_REPLAN{Replans Left?}
    CHECK_REPLAN -->|Yes| PLAN
    CHECK_REPLAN -->|No| FAIL[Task Failed]

    style PLAN fill:#e3f2fd
    style COMPLETE fill:#c8e6c9
    style FAIL fill:#ffcdd2
    style R1 fill:#fff3e0
```

### Plan Structure

```python
@dataclass
class Plan:
    goal: str
    steps: List[PlanStep]
    current_step: int
    replan_count: int
    context: Dict[str, Any]

@dataclass
class PlanStep:
    step_id: int
    description: str
    tool_name: Optional[str]
    parameters: Dict[str, Any]
    depends_on: List[int]
    status: str  # pending, executing, completed, failed
    result: Optional[StepResult]
```

### Re-planning on Failure

When a step fails, the agent analyzes the failure, considers what information was gained, and generates a revised plan that accounts for the obstacle.

```mermaid
sequenceDiagram
    participant A as PlanExecuteAgent
    participant MDL as Model
    participant T as Tool

    A->>A: create_plan(task)
    Note over A: Plan: [Gather, Analyze, Report]

    A->>T: execute step 1 (Gather)
    T-->>A: success(data)

    A->>T: execute step 2 (Analyze)
    T-->>A: failure("API rate limited")

    A->>MDL: replan_prompt(plan, failure_context)
    MDL-->>A: new_plan
    Note over A: Revised: [Gather, Wait, Retry Analyze, Report]

    A->>T: execute revised step 2 (Wait 60s)
    T-->>A: success

    A->>T: execute revised step 3 (Analyze)
    T-->>A: success(analysis)
```

---

## 6. Reflect Agent

The Reflect agent generates an initial response, critiques it, and iteratively revises until a quality threshold is met. This pattern produces the highest quality output but at higher latency and cost.

### When to Use

- Content generation (writing, code review, analysis)
- Quality is paramount
- Time and budget allow for iteration
- Complex analysis requiring self-critique

### Reflection Loop

```mermaid
flowchart TD
    START[Task Received] --> GEN[Generate Initial Response]
    GEN --> CRITIQUE[Self-Critique]
    CRITIQUE --> SCORE{Quality Score}
    SCORE -->|>= threshold| FINAL[Return Final Response]
    SCORE -->|< threshold| ISSUES[Identify Issues]
    ISSUES --> REVISE[Revise Response]
    REVISE --> CRITIQUE

    GEN --> R1[Response v1]
    CRITIQUE --> C1[Critique v1]
    ISSUES --> I1[Issues: too vague, missing examples]
    REVISE --> R2[Response v2]
    CRITIQUE --> C2[Critique v2]
    ISSUES --> I2[Issues: conclusion weak]
    REVISE --> R3[Response v3]
    CRITIQUE --> C3[Critique v3]
    SCORE -->|0.95| FINAL

    style GEN fill:#e3f2fd
    style CRITIQUE fill:#fff3e0
    style REVISE fill:#fce4ec
    style FINAL fill:#c8e6c9
```

### Quality Scoring

Each critique produces a quality score on a 0-1 scale:

```mermaid
graph LR
    subgraph "Quality Dimensions"
        ACC[Accuracy: 0-1]
        CLAR[Clarity: 0-1]
        COMP[Completeness: 0-1]
        TONE[Tone: 0-1]
        DEPTH[Depth: 0-1]
    end

    subgraph "Scoring"
        ACC --> AVG[Weighted Average]
        CLAR --> AVG
        COMP --> AVG
        TONE --> AVG
        DEPTH --> AVG
        AVG --> SCORE[Quality Score]
    end

    SCORE --> THRESHOLD{>= 0.9?}
    THRESHOLD -->|Yes| STOP[Stop]
    THRESHOLD -->|No| REVISE[Revise]
```

### Iteration Tracking

The Reflect agent tracks all revisions to enable learning from the refinement process:

| Iteration | Quality Score | Issues Found | Key Change |
|-----------|--------------|--------------|------------|
| v1 | 0.62 | 3 issues | Initial draft |
| v2 | 0.78 | 2 issues | Added examples |
| v3 | 0.88 | 1 issue | Improved clarity |
| v4 | 0.93 | 0 issues | Final polish |

---

## 7. Tree-of-Thought Agent

The Tree-of-Thought (ToT) agent explores multiple reasoning branches in parallel, evaluates each branch, and selects the best path. This pattern avoids local optima by maintaining multiple hypotheses simultaneously.

### When to Use

- Complex reasoning with multiple valid approaches
- Creative problem-solving
- Tasks where exploring alternatives is valuable
- Budget allows for parallel exploration

### Tree Search Structure

```mermaid
graph TD
    ROOT["Task: Design a caching strategy"] --> B1["Branch 1: LRU Cache"]
    ROOT --> B2["Branch 2: LFU Cache"]
    ROOT --> B3["Branch 3: TTL-based"]

    B1 --> B1A["LRU + size limit"]
    B1 --> B1B["LRU + time window"]
    B2 --> B2A["LFU + frequency threshold"]
    B2 --> B2B["LFU + adaptive window"]
    B3 --> B3A["TTL + sliding window"]
    B3 --> B3B["TTL + event-driven invalidation"]

    B1A --> E1A["Score: 0.72"]
    B1B --> E1B["Score: 0.81"]
    B2A --> E2A["Score: 0.68"]
    B2B --> E2B["Score: 0.75"]
    B3A --> E3A["Score: 0.65"]
    B3B --> E3B["Score: 0.70"]

    E1B --> BEST["Best: LRU + time window (0.81)"]
    E2B --> BEST

    style ROOT fill:#e3f2fd
    style BEST fill:#c8e6c9
    style E1B fill:#c8e6c9
    style E2B fill:#a5d6a7
```

### Parallel Branch Exploration

```mermaid
sequenceDiagram
    participant T as TreeOfThoughtAgent
    participant MDL as Model
    participant E as Evaluator

    T->>MDL: generate 3 thoughts for state
    MDL-->>T: [thought_1, thought_2, thought_3]

    par Evaluate branches
        T->>E: evaluate(thought_1)
        E-->>T: score_1 = 0.72
    and
        T->>E: evaluate(thought_2)
        E-->>T: score_2 = 0.81
    and
        T->>E: evaluate(thought_3)
        E-->>T: score_3 = 0.65
    end

    T->>T: select_best(thoughts, scores)
    Note over T: Selected: thought_2 (0.81)

    T->>MDL: generate 3 thoughts from thought_2
    MDL-->>T: [next_1, next_2, next_3]
```

### Branch Pruning

To manage budget, the ToT agent prunes low-scoring branches:

```python
def _prune_branches(
    self,
    branches: List[Branch],
    scores: List[float],
    budget_remaining: float
) -> List[Branch]:
    """Keep top-k branches based on score and budget."""
    ranked = sorted(zip(branches, scores), key=lambda x: -x[1])

    # Keep top branch_factor branches
    top_k = ranked[:self.branch_factor]

    # Further prune if budget is tight
    if budget_remaining < 0.3:
        top_k = top_k[:1]  # Greedy: keep only best

    return [branch for branch, _ in top_k]
```

---

## 8. MCTS Agent

The Monte Carlo Tree Search (MCTS) agent explores a decision space through repeated simulations. Each simulation involves selecting a node, expanding it with new children, simulating a random rollout, and backpropagating the result. MCTS provides theoretically optimal exploration with finite budgets.

### When to Use

- Strategic planning with many possible decisions
- Games and puzzles
- Optimal path finding in large search spaces
- When exploration budget (simulations) is available

### MCTS Cycle

```mermaid
graph TD
    subgraph "MCTS Simulation Cycle"
        SELECT["1. Select<br/>UCB1 traversal"] --> EXPAND["2. Expand<br/>Add child node"]
        EXPAND --> SIMULATE["3. Simulate<br/>Random rollout"]
        SIMULATE --> BACKPROP["4. Backpropagate<br/>Update node values"]
    end

    SELECT -->|UCB1| NODE_A["Node A<br/>Q=0.6 N=10"]
    NODE_A --> NODE_B["Node B<br/>Q=0.4 N=3"]
    NODE_B --> NODE_C["Node C<br/>Q=0.7 N=1"]
    NODE_C --> NEW["New Node<br/>Q=0 N=0"]

    BACKPROP -->|"reward=0.8"| NODE_C
    BACKPROP -->|"updated"| NODE_B
    BACKPROP -->|"updated"| NODE_A

    style SELECT fill:#e3f2fd
    style EXPAND fill:#fff3e0
    style SIMULATE fill:#fce4ec
    style BACKPROP fill:#e8f5e9
```

### UCB1 Exploration

The UCB1 (Upper Confidence Bound) formula balances exploitation (high reward) with exploration (low visit count):

```mermaid
graph LR
    subgraph "UCB1 Formula"
        F["UCB1(i) = Q(i)/N(i) + c * sqrt(ln(N) / N(i))"]
    end

    subgraph "Components"
        Q["Q(i): Total reward for node i"]
        N["N(i): Visit count for node i"]
        C["c: Exploration constant (default √2)"]
        PARENT["N: Parent visit count"]
    end

    Q --> F
    N --> F
    C --> F
    PARENT --> F

    F --> DECISION{Select highest UCB1}
    DECISION --> HIGH["High UCB1: Explore"]
    DECISION --> LOW["Low UCB1: Exploit"]
```

### MCTS Node Structure

```python
@dataclass
class MCTSNode:
    state: DecisionState
    parent: Optional['MCTSNode']
    children: List['MCTSNode']
    visits: int
    total_value: float
    action: Optional[Action]

    @property
    def q_value(self) -> float:
        return self.total_value / self.visits if self.visits > 0 else 0.0

    def ucb1(self, exploration_weight: float) -> float:
        if self.visits == 0:
            return float('inf')
        exploitation = self.q_value
        exploration = exploration_weight * math.sqrt(
            math.log(self.parent.visits) / self.visits
        )
        return exploitation + exploration
```

### Simulation Budget

```mermaid
graph TD
    START["100 simulations"] --> S1["Sim 1-20: Explore broadly"]
    S1 --> S2["Sim 21-50: Focus on promising branches"]
    S2 --> S3["Sim 51-80: Deepen best paths"]
    S3 --> S4["Sim 81-100: Refine final decision"]

    S4 --> RESULT["Return best path"]

    style START fill:#e3f2fd
    style RESULT fill:#c8e6c9
```

---

## 9. Supervisor Agent

The Supervisor agent orchestrates multiple specialized worker agents. It analyzes the task, decomposes it into subtasks, delegates each subtask to the most appropriate worker, and aggregates the results.

### When to Use

- Large complex tasks requiring different skills
- Parallel execution of independent subtasks
- Tasks where specialization improves quality
- Scalability across multiple workers

### Supervisor Pattern

```mermaid
graph TD
    TASK["Complex Task:<br/>Build a complete web application"] --> SUPERVISOR["Supervisor Agent"]

    SUPERVISOR --> DECOMPOSE["Decompose into Subtasks"]
    DECOMPOSE --> S1["Subtask 1: UI Components"]
    DECOMPOSE --> S2["Subtask 2: API Endpoints"]
    DECOMPOSE --> S3["Subtask 3: Database Schema"]
    DECOMPOSE --> S4["Subtask 4: Deployment Config"]

    S1 --> W1["Worker 1: Frontend Agent"]
    S2 --> W2["Worker 2: Backend Agent"]
    S3 --> W3["Worker 3: Database Agent"]
    S4 --> W4["Worker 4: DevOps Agent"]

    W1 --> COLLECT["Collect Results"]
    W2 --> COLLECT
    W3 --> COLLECT
    W4 --> COLLECT

    COLLECT --> AGGREGATE["Aggregate & Validate"]
    AGGREGATE --> FINAL["Final Result"]

    style SUPERVISOR fill:#e3f2fd
    style AGGREGATE fill:#fff3e0
    style FINAL fill:#c8e6c9
```

### Delegation Strategies

```mermaid
graph TB
    subgraph "Delegation Strategies"
        RS[ROUND_ROBIN] --> RS_DESC["Distribute tasks evenly<br/>across all workers"]
        LB[LOAD_BALANCED] --> LB_DESC["Route to least busy worker<br/>based on current load"]
        SK[SKILL_BASED] --> SK_DESC["Match subtask requirements<br/>to worker capabilities"]
        CO[COST_OPTIMIZED] --> CO_DESC["Route to cheapest worker<br/>that meets quality bar"]
    end

    TASK_TYPE[Task Type] --> RS
    TASK_TYPE --> LB
    TASK_TYPE --> SK
    TASK_TYPE --> CO
```

| Strategy | When to Use | Trade-off |
|----------|-------------|-----------|
| `ROUND_ROBIN` | Equal worker capability | Simple, may overload one worker |
| `LOAD_BALANCED` | Variable task sizes | Better utilization, needs monitoring |
| `SKILL_BASED` | Specialized workers | Best quality, requires skill metadata |
| `COST_OPTIMIZED` | Budget constraints | Lowest cost, may sacrifice speed |

### Result Aggregation

```mermaid
sequenceDiagram
    participant S as Supervisor
    participant W1 as Worker 1
    participant W2 as Worker 2
    participant W3 as Worker 3

    S->>W1: execute(subtask_1)
    S->>W2: execute(subtask_2)
    S->>W3: execute(subtask_3)

    par Parallel Execution
        W1-->>S: result_1 (success)
        W2-->>S: result_2 (success)
        W3-->>S: result_3 (partial)
    end

    S->>S: validate_results([r1, r2, r3])
    Note over S: r3 partial — retry or fill gaps

    S->>W3: execute(subtask_3, revised_params)
    W3-->>S: result_3_revised (success)

    S->>S: merge_results([r1, r2, r3_revised])
    S-->>S: final_result
```

---

## 10. Agent Patterns

This section compares all six patterns across key dimensions to help select the right pattern for any task.

### Pattern Comparison Matrix

```mermaid
graph TB
    subgraph "Pattern Comparison"
        direction LR

        subgraph "ReAct"
            R1[Tool Calls: Many]
            R2[Iterations: 3-10]
            R3[Memory: Low]
            R4[Latency: Medium]
            R5[Cost: Low]
        end

        subgraph "Plan-Execute"
            P1[Tool Calls: Few]
            P2[Iterations: 1 plan + N exec]
            P3[Memory: High]
            P4[Latency: High]
            P5[Cost: Medium]
        end

        subgraph "Reflect"
            RE1[Tool Calls: None]
            RE2[Iterations: 2-5]
            RE3[Memory: Medium]
            RE4[Latency: Medium]
            RE5[Cost: Medium-High]
        end

        subgraph "Tree-of-Thought"
            T1[Tool Calls: None]
            T2[Iterations: 2^N branches]
            T3[Memory: High]
            T4[Latency: High]
            T5[Cost: High]
        end

        subgraph "MCTS"
            M1[Tool Calls: Varies]
            M2[Iterations: 100-1000]
            M3[Memory: High]
            M4[Latency: Very High]
            M5[Cost: Very High]
        end

        subgraph "Supervisor"
            S1[Tool Calls: Delegated]
            S2[Iterations: Continuous]
            S3[Memory: Medium]
            S4[Latency: Variable]
            S5[Cost: Variable]
        end
    end
```

### Pattern Selection Decision Tree

```mermaid
flowchart TD
    START[New Task] --> Q1{Multiple skills needed?}

    Q1 -->|Yes| SUPERVISOR["Supervisor"]
    Q1 -->|No| Q2{Quality critical?<br/>Needs self-critique?}

    Q2 -->|Yes| REFLECT["Reflect"]
    Q2 -->|No| Q3{Complex reasoning?<br/>Multiple valid paths?}

    Q3 -->|Yes| Q4{Budget for exploration?}
    Q3 -->|No| Q5{Needs tools?<br/>Iterative reasoning?}

    Q4 -->|Yes| Q5
    Q4 -->|No| REACT["ReAct"]

    Q5 -->|Yes| REACT
    Q5 -->|No| Q6{Strategic planning?<br/>Large decision space?}

    Q6 -->|Yes| Q7{Budget for simulations?}
    Q6 -->|No| REACT

    Q7 -->|Yes| MCTS["MCTS"]
    Q7 -->|No| TOT["Tree-of-Thought"]

    style SUPERVISOR fill:#c8e6c9
    style REFLECT fill:#c8e6c9
    style MCTS fill:#c8e6c9
    style TOT fill:#c8e6c9
    style REACT fill:#c8e6c9
```

### Combining Patterns

Patterns can be composed for complex workflows:

```mermaid
graph LR
    subgraph "Supervisor + ReAct"
        SUP1[Supervisor] --> W1[Worker 1: ReAct]
        SUP1 --> W2[Worker 2: ReAct]
        SUP1 --> W3[Worker 3: ReAct]
    end

    subgraph "PlanExecute + Reflect"
        PE1[PlanExecute] --> S1[Step 1: Reflect]
        PE1 --> S2[Step 2: Reflect]
    end

    subgraph "TreeOfThought + MCTS"
        TOT1[TreeOfThought] --> MCTS1[MCTS Evaluator]
    end
```

| Combination | Use Case | Example |
|-------------|----------|---------|
| Supervisor + ReAct | Parallel research tasks | Multi-source fact gathering |
| PlanExecute + Reflect | High-quality sequential tasks | Report generation with review |
| TreeOfThought + MCTS | Complex optimization | Resource allocation |
| ReAct + Reflect | Quick but quality responses | Technical Q&A with verification |
| Supervisor + PlanExecute | Large project execution | Full-stack application build |

---

## 11. Memory Integration

Agents integrate with the four-tier memory system (working, short-term, long-term, episodic) to maintain context, learn from experience, and improve over time.

### Memory Flow in Agent Execution

```mermaid
flowchart TB
    subgraph "Before Execution"
        A[Task Input] --> B[Memory Query]
        B --> C[Retrieve Relevant Episodes]
        B --> D[Retrieve Relevant Facts]
        C --> E[Assemble Context]
        D --> E
    end

    subgraph "During Execution"
        E --> F[Agent Processing]
        F --> G{Tool Call?}
        G -->|Yes| H[Execute Tool]
        H --> I[Store Result in Working Memory]
        I --> F
        G -->|No| J[Generate Response]
        J --> K[Store Thought in Working Memory]
        K --> F
    end

    subgraph "After Execution"
        F --> L[Task Complete]
        L --> M[Store Episode]
        M --> N[Extract Facts]
        N --> O[Update Semantic Memory]
        O --> P[Consolidate Memory]
    end

    style Before fill:#e3f2fd
    style During fill:#fff3e0
    style After fill:#e8f5e9
```

### Working Memory in Context Window

Working memory maps directly to the model's context window. The agent manages this limited resource through priority-based eviction:

```python
class WorkingMemoryManager:
    def __init__(self, max_tokens: int = 32000):
        self.max_tokens = max_tokens
        self.token_counter = TokenCounter()
        self.priority_queue = []

    def add(self, item: MemoryItem, priority: float):
        """Add item to working memory with priority."""
        self.priority_queue.append((priority, item))
        self._evict_if_needed()

    def _evict_if_needed(self):
        """Evict lowest-priority items when over budget."""
        while self.token_counter.total > self.max_tokens:
            self.priority_queue.sort(key=lambda x: x[0])
            _, evicted = self.priority_queue.pop(0)
            self._archive_to_episodic(evicted)

    def get_context(self) -> str:
        """Return working memory as context string."""
        items = sorted(self.priority_queue, key=lambda x: -x[0])
        return "\n".join(item.content for _, item in items)
```

### Episodic Memory for Learning

Each completed task generates an episode that captures what happened, what worked, and what failed:

```mermaid
graph TD
    subgraph "Episode Structure"
        EP["Episode"] --> TASK["Task Description"]
        EP --> ACTIONS["Actions Taken"]
        EP --> OUTCOMES["Outcomes"]
        EP --> REFLECTIONS["Reflections"]
        EP --> METADATA["Metadata"]
    end

    subgraph "Episode Usage"
        SEARCH["Search by Similarity"] --> EP
        SEARCH2["Search by Task Type"] --> EP
        SEARCH3["Search by Time Range"] --> EP
    end

    SEARCH --> CONTEXT["Enrich Context for New Task"]
    SEARCH2 --> CONTEXT
    SEARCH3 --> CONTEXT
```

### Semantic Memory for Facts

Facts extracted from task execution are stored in semantic memory for cross-task knowledge sharing:

```python
@dataclass
class SemanticFact:
    fact_id: str
    subject: str        # e.g., "Python"
    predicate: str      # e.g., "is faster than"
    object: str         # e.g., "JavaScript for ML"
    confidence: float   # 0.0 - 1.0
    source: str         # origin episode_id
    created_at: datetime
    embedding: Optional[List[float]] = None
```

---

## 12. Tool Integration

Agents call external tools through the ToolRegistry, which handles tool discovery, parameter validation, execution, and result parsing.

### Tool Execution Flow

```mermaid
sequenceDiagram
    participant A as Agent
    participant TC as Tool Caller
    participant TR as Tool Registry
    participant V as Validator
    participant E as Executor
    participant R as Result Parser

    A->>TC: call_tool(name, params)
    TC->>TR: lookup(name)
    TR-->>TC: tool_schema
    TC->>V: validate(params, schema)
    alt Invalid Parameters
        V-->>TC: ValidationError
        TC-->>A: error_response
    else Valid Parameters
        V-->>TC: validated_params
        TC->>E: execute(tool, params)
        alt Execution Success
            E-->>TC: raw_result
            TC->>R: parse(raw_result)
            R-->>TC: parsed_result
            TC-->>A: success_response
        else Execution Error
            E-->>TC: error
            TC-->>A: error_response
        end
    end
```

### Tool Registry Architecture

```mermaid
classDiagram
    class ToolRegistry {
        +Dict~str, Tool~ _tools
        +register(name, func, schema, desc)
        +unregister(name)
        +get(name) Tool
        +list_tools() List~ToolInfo~
        +validate_params(name, params) bool
        +execute(name, params) Any
    }

    class Tool {
        +str name
        +str description
        +Dict schema
        +Callable func
        +ToolConfig config
        +execute(params) Any
    }

    class ToolConfig {
        +int timeout_seconds
        +int max_retries
        +bool sandboxed
        +Dict permissions
    }

    class ToolResult {
        +bool success
        +Any data
        +str error
        +float execution_time
        +Dict metadata
    }

    ToolRegistry --> Tool
    Tool --> ToolConfig
    Tool --> ToolResult
```

### Sandboxing and Retry

```mermaid
flowchart TD
    A[Tool Call] --> B{Sandboxed?}
    B -->|Yes| C[Run in Sandbox]
    B -->|No| D[Run Directly]

    C --> E{Success?}
    D --> E

    E -->|Yes| F[Return Result]
    E -->|No| G{Retries Left?}
    G -->|Yes| H[Wait + Backoff]
    G -->|No| I[Return Error]

    H --> A

    C --> J[Resource Limits]
    J --> K[CPU: 2 cores]
    J --> L[Memory: 512MB]
    J --> M[Time: 30s]
    J --> N[Network: Restricted]

    style C fill:#fff3e0
    style J fill:#fce4ec
    style F fill:#c8e6c9
    style I fill:#ffcdd2
```

### Built-in Tool Categories

| Category | Tools | Use Case |
|----------|-------|----------|
| Search | `web_search`, `code_search`, `grep` | Information retrieval |
| File I/O | `read_file`, `write_file`, `list_dir` | File system operations |
| Execution | `bash`, `python_exec`, `docker_run` | Code execution |
| Analysis | `analyze_code`, `parse_json`, `extract_data` | Data processing |
| Communication | `send_email`, `post_slack`, `create_issue` | External services |

---

## 13. Model Integration

Agents use models through the Model Router, which handles provider selection, fallback chains, streaming, and cost tracking.

### Model Router Diagram

```mermaid
flowchart TD
    REQUEST[Agent Request] --> CLASSIFY[Classify Task Type]
    CLASSIFY --> COST[Cost Analysis]
    CLASSIFY --> LATENCY[Latency Analysis]
    CLASSIFY --> QUALITY[Quality Analysis]

    COST --> RANK[Rank Models]
    LATENCY --> RANK
    QUALITY --> RANK

    RANK --> SELECT[Select Best Model]
    SELECT --> CALL[Call Model Provider]

    CALL --> HEALTH{Provider Healthy?}
    HEALTH -->|Yes| RESPONSE[Model Response]
    HEALTH -->|No| FALLBACK[Next Model in Chain]
    FALLBACK --> CALL

    RESPONSE --> VALIDATE[Validate Output]
    VALIDATE -->|Valid| RETURN[Return to Agent]
    VALIDATE -->|Invalid| RETRY[Retry or Fallback]

    style SELECT fill:#e3f2fd
    style FALLBACK fill:#fff3e0
    style RETURN fill:#c8e6c9
```

### Provider Routing Rules

| Task Type | Primary | Fallback 1 | Fallback 2 |
|-----------|---------|------------|------------|
| Code Generation | Claude 3.5 Sonnet | GPT-4o | DeepSeek Coder |
| Complex Reasoning | Claude 3.5 Opus | GPT-4 Turbo | Gemini Ultra |
| Fast Generation | GPT-4o Mini | Claude Haiku | Mistral Small |
| Local/Privacy | Llama 3 70B | Ollama | DeepSeek |
| Cost-Sensitive | GPT-3.5 Turbo | Claude Haiku | Mistral Small |
| Vision | GPT-4o | Claude 3.5 Sonnet | Gemini Pro |

### Streaming Support

```mermaid
sequenceDiagram
    participant A as Agent
    participant R as Model Router
    participant P as Provider
    participant U as User

    A->>R: generate_stream(prompt)
    R->>P: stream_completion(prompt)

    loop Streaming
        P-->>R: token_chunk
        R-->>A: token_chunk
        A-->>U: token_chunk
    end

    P-->>R: finish_reason
    R-->>A: final_response
    A-->>U: complete
```

---

## 14. API Reference

### Core Classes

```python
class BaseAgent(ABC):
    """Abstract base class for all agents."""

    def __init__(
        self,
        agent_id: str,
        agent_type: str,
        config: Optional[AgentConfig] = None,
        tools: Optional[ToolRegistry] = None,
        memory: Optional[MemorySystem] = None,
    ) -> None: ...

    @abstractmethod
    async def execute(self, task: str) -> AgentResult: ...

    @abstractmethod
    async def think(self, observation: str) -> Thought: ...

    @abstractmethod
    async def act(self, thought: Thought) -> Action: ...

    @abstractmethod
    async def reflect(self, outcome: Outcome) -> Reflection: ...

    def get_state(self) -> AgentState: ...
    def reset(self) -> None: ...
    def get_history(self) -> List[Message]: ...
```

### Configuration

```python
@dataclass
class AgentConfig:
    model_name: str = "gpt-4"
    temperature: float = 0.7
    max_tokens: int = 4096
    max_steps: int = 20
    confidence_threshold: float = 0.8
    timeout_seconds: int = 300
    retry_attempts: int = 3
    tool_config: Dict[str, Any] = field(default_factory=dict)
    memory_config: Dict[str, Any] = field(default_factory=dict)
    custom_instructions: Optional[str] = None
```

### Enums

```python
class AgentType(Enum):
    REACT = "react"
    PLAN_EXECUTE = "plan_execute"
    REFLECT = "reflect"
    TREE_OF_THOUGHT = "tree_of_thought"
    MCTS = "mcts"
    SUPERVISOR = "supervisor"

class DelegationStrategy(Enum):
    ROUND_ROBIN = "round_robin"
    LOAD_BALANCED = "load_balanced"
    SKILL_BASED = "skill_based"
    COST_OPTIMIZED = "cost_optimized"

class AgentStatus(Enum):
    IDLE = "idle"
    PLANNING = "planning"
    EXECUTING = "executing"
    THINKING = "thinking"
    REFLECTING = "reflecting"
    COMPLETED = "completed"
    FAILED = "failed"
    ERROR = "error"
```

### Error Types

```python
class AgentError(Exception):
    """Base agent error."""
    pass

class ToolError(AgentError):
    """Tool execution error."""
    def __init__(self, tool_name: str, message: str): ...

class ValidationError(AgentError):
    """Parameter validation error."""
    def __init__(self, field: str, message: str): ...

class TimeoutError(AgentError):
    """Execution timeout error."""
    pass

class MaxIterationsError(AgentError):
    """Maximum iterations exceeded."""
    def __init__(self, max_iter: int): ...
```

---

## 15. Examples

### Example 1: Simple ReAct — Weather Query

```python
agent = ReActAgent(
    agent_id="weather-bot",
    tools=tool_registry,
    max_iterations=3,
    confidence_threshold=0.9
)

result = await agent.execute("What's the weather in Tokyo?")
# Thought: Need to check weather API
# Action: call_weather_api(city="Tokyo")
# Observation: {temp: 22, condition: "sunny"}
# Thought: Got the data, answer is clear
# Final: "It's 22°C and sunny in Tokyo today."
```

### Example 2: ReAct — Multi-Tool Research

```python
agent = ReActAgent(
    agent_id="researcher",
    tools=tool_registry,
    max_iterations=10
)

result = await agent.execute(
    "Compare the market cap of Apple and Microsoft"
)
# Thought: Need Apple market cap
# Action: web_search("Apple market cap 2024")
# Observation: Apple: $3.0T
# Thought: Now need Microsoft
# Action: web_search("Microsoft market cap 2024")
# Observation: Microsoft: $2.8T
# Thought: Have both, can compare
# Final: "Apple ($3.0T) is slightly larger than Microsoft ($2.8T)"
```

### Example 3: Plan-Execute — Report Generation

```python
agent = PlanExecuteAgent(
    agent_id="report-writer",
    tools=tool_registry,
    max_replans=2
)

result = await agent.execute(
    "Research our top 3 competitors and create a comparison report"
)
# Plan:
#   Step 1: Identify competitors (web_search)
#   Step 2: Gather data on each (web_search + parse)
#   Step 3: Analyze strengths/weaknesses (analysis)
#   Step 4: Generate report (write_file)
# Executed all 4 steps successfully
```

### Example 4: Plan-Execute with Re-plan

```python
agent = PlanExecuteAgent(
    agent_id="adaptive-writer",
    tools=tool_registry,
    max_replans=3
)

result = await agent.execute("Download data from API X and analyze it")
# Plan: [Download, Analyze, Report]
# Step 1: Download → FAILED (API rate limited)
# Replan: [Wait 60s, Retry Download, Analyze, Report]
# Step 1 (revised): Wait → SUCCESS
# Step 2 (revised): Download → SUCCESS
# ... continued with revised plan
```

### Example 5: Reflect — High-Quality Writing

```python
agent = ReflectAgent(
    agent_id="writer",
    tools=tool_registry,
    max_reflections=4,
    quality_threshold=0.9
)

result = await agent.execute(
    "Write a technical blog post about LLM fine-tuning"
)
# v1: Initial draft (score: 0.65)
#   Critique: "Too abstract, needs concrete examples"
# v2: Added examples (score: 0.78)
#   Critique: "Good examples, but conclusion is weak"
# v3: Strengthened conclusion (score: 0.87)
#   Critique: "Almost there, intro could be more engaging"
# v4: Revised intro (score: 0.92)
# Final: Publication-ready article
```

### Example 6: Reflect — Code Review

```python
agent = ReflectAgent(
    agent_id="code-reviewer",
    tools=tool_registry,
    max_reflections=3,
    quality_threshold=0.85
)

result = await agent.execute(
    "Review this Python function for bugs and improvements"
)
# v1: Found 3 issues (score: 0.60)
# v2: Found 2 more subtle issues (score: 0.75)
# v3: Final review with severity ratings (score: 0.88)
# Final: Comprehensive code review with 5 findings
```

### Example 7: Tree-of-Thought — Architecture Design

```python
agent = TreeOfThoughtAgent(
    agent_id="architect",
    tools=tool_registry,
    branch_factor=3,
    max_depth=4
)

result = await agent.execute(
    "Design a real-time notification system"
)
# Branch 1: WebSocket-based → Score: 0.72
# Branch 2: Server-Sent Events → Score: 0.68
# Branch 3: Polling + Long Poll → Score: 0.61
# Branch 1 deeper: WS + Redis pub/sub → Score: 0.85
# Branch 1 deeper: WS + Kafka → Score: 0.81
# Best path: WebSocket + Redis pub/sub
```

### Example 8: Tree-of-Thought — Algorithm Selection

```python
agent = TreeOfThoughtAgent(
    agent_id="algo-selector",
    tools=tool_registry,
    branch_factor=3,
    max_depth=3
)

result = await agent.execute(
    "Choose the best sorting algorithm for our use case: large dataset, mostly sorted, memory constrained"
)
# Branch 1: QuickSort → Score: 0.65 (bad for mostly sorted)
# Branch 2: MergeSort → Score: 0.70 (memory issues)
# Branch 3: TimSort → Score: 0.88 (optimal for this case)
# Best: TimSort (Python's built-in)
```

### Example 9: MCTS — Resource Allocation

```python
agent = MCTSAgent(
    agent_id="allocator",
    tools=tool_registry,
    num_simulations=50,
    exploration_weight=1.414
)

result = await agent.execute(
    "Allocate $10K budget across 3 marketing channels for maximum ROI"
)
# After 50 simulations:
# Channel A (Social): $4,200 — projected ROI 3.2x
# Channel B (Search): $3,800 — projected ROI 2.8x
# Channel C (Email): $2,000 — projected ROI 4.1x
# Total projected return: $28,400
```

### Example 10: Supervisor — Full-Stack Development

```python
supervisor = SupervisorAgent(
    agent_id="project-lead",
    workers=[
        ReActAgent("frontend", tools=frontend_tools),
        ReActAgent("backend", tools=backend_tools),
        ReActAgent("database", tools=db_tools),
        ReActAgent("devops", tools=infra_tools),
    ],
    strategy=DelegationStrategy.SKILL_BASED
)

result = await supervisor.execute(
    "Build a task management app with user auth, REST API, and CI/CD"
)
# Decomposed into 4 subtasks:
#   Frontend → React UI components
#   Backend → REST API with auth
#   Database → PostgreSQL schema
#   DevOps → Docker + GitHub Actions
# All executed in parallel, results aggregated
```

### Example 11: Supervisor — Parallel Research

```python
supervisor = SupervisorAgent(
    agent_id="research-lead",
    workers=[
        ReActAgent("researcher-1", tools=search_tools),
        ReActAgent("researcher-2", tools=search_tools),
        ReActAgent("researcher-3", tools=search_tools),
    ],
    strategy=DelegationStrategy.LOAD_BALANCED
)

result = await supervisor.execute(
    "Research the state of AI agents in 2024 from 3 different angles"
)
# Worker 1: Academic papers and research
# Worker 2: Industry applications and products
# Worker 3: Open-source tools and frameworks
# Aggregated into comprehensive research summary
```

### Example 12: Pattern Selection in Practice

```python
# Simple Q&A → ReAct
agent = ReActAgent("qa", tools=tools)
result = await agent.execute("What is the capital of France?")

# Complex workflow → Plan-Execute
agent = PlanExecuteAgent("workflow", tools=tools)
result = await agent.execute("Migrate database schema and update all API endpoints")

# Quality content → Reflect
agent = ReflectAgent("content", tools=tools)
result = await agent.execute("Write a comprehensive API documentation")

# Strategic decisions → MCTS
agent = MCTSAgent("strategy", tools=tools, num_simulations=100)
result = await agent.execute("Determine optimal pricing strategy for 5 product tiers")

# Multi-agent coordination → Supervisor
supervisor = SupervisorAgent("orchestrator", workers=[...])
result = await supervisor.execute("Build a complete microservices architecture")
```

### Example 13: Checkpoint and Resume

```python
agent = PlanExecuteAgent("long-task", tools=tools)

# Start execution
result = await agent.execute("Process 1000 records and generate report")

# If interrupted, resume from checkpoint
state = agent.get_state()
checkpoint = CheckpointManager.save(agent.agent_id, state)

# Later, resume
restored_state = CheckpointManager.load(checkpoint.id)
agent.restore(restored_state)
result = await agent.execute_resume()  # Continues from where it stopped
```

### Example 14: Custom Agent Pattern

```python
class RAGAgent(BaseAgent):
    """Custom agent combining retrieval with ReAct reasoning."""

    def __init__(self, agent_id, vector_store, **kwargs):
        super().__init__(agent_id, "rag", **kwargs)
        self.vector_store = vector_store

    async def execute(self, task: str) -> AgentResult:
        # Retrieve relevant documents
        docs = await self.vector_store.search(task, top_k=5)
        context = "\n".join(d.content for d in docs)

        # Use ReAct loop with retrieved context
        react = ReActAgent(
            f"{self.agent_id}-react",
            config=self.config,
            tools=self.tools,
            memory=self.memory
        )
        return await react.execute(
            f"Context:\n{context}\n\nTask: {task}"
        )
```

### Example 15: Cost-Aware Agent Execution

```python
config = AgentConfig(
    model_name="gpt-4",
    max_tokens=4096,
    max_steps=20,
    timeout_seconds=120
)

budget = BudgetConfig(
    max_tokens=50_000,
    max_cost_usd=2.00,
    max_iterations=15,
    max_time_seconds=300
)

agent = ReActAgent(
    agent_id="cost-aware",
    config=config,
    tools=tool_registry,
    budget=budget
)

result = await agent.execute("Research and summarize AI safety trends")
# Agent tracks costs at each step:
# Step 1: 1,200 tokens ($0.018)
# Step 2: 2,400 tokens ($0.036)
# ...
# Step 8: 800 tokens ($0.012) — Budget 80% used, warning
# Step 9: 600 tokens ($0.009) — Completes within budget
# Total: 12,800 tokens ($0.19) — Under budget
```

---

## Appendix: Performance Characteristics

| Pattern | Tokens Used | Latency | Success Rate | Cost |
|---------|------------|---------|--------------|------|
| ReAct | Low (1-5K) | Fast (2-5s) | Medium (85%) | Low ($0.01-0.05) |
| PlanExecute | Medium (3-10K) | Medium (5-15s) | High (92%) | Medium ($0.05-0.15) |
| Reflect | High (5-15K) | Slow (8-20s) | Very High (97%) | Medium ($0.10-0.30) |
| TreeOfThought | Very High (10-50K) | Slow (15-30s) | Very High (95%) | High ($0.20-1.00) |
| MCTS | Very High (20-100K) | Very Slow (30-60s) | Optimal (99%) | Very High ($0.50-2.00) |
| Supervisor | Variable (5-30K) | Variable (10-30s) | High (90%) | Variable ($0.10-0.50) |
