# Agent Patterns Guide

This document describes the different agent patterns available, their use cases, and decision criteria for selecting the appropriate pattern.

## Pattern Comparison

```mermaid
graph LR
    subgraph "Pattern Comparison Matrix"
        direction TB
        T[Task Complexity] --> P1[ReAct]
        T --> P2[PlanExecute]
        T --> P3[Reflect]
        T --> P4[TreeOfThought]
        T --> P5[MCTS]
        T --> P6[Supervisor]

        P1 --> |Simple| E1[Good]
        P2 --> |Complex| E2[Excellent]
        P3 --> |Quality| E3[Excellent]
        P4 --> |Creative| E4[Excellent]
        P5 --> |Optimal| E5[Excellent]
        P6 --> |Multi-agent| E6[Excellent]
    end
```

| Pattern | Complexity | Latency | Quality | Best For |
|---------|-----------|---------|---------|----------|
| ReAct | Low | Low | Medium | Simple Q&A, factual queries |
| PlanExecute | High | Medium | High | Multi-step tasks, workflows |
| Reflect | Medium | High | Very High | Content generation, analysis |
| TreeOfThought | High | Very High | Very High | Creative tasks, problem solving |
| MCTS | Very High | Very High | Optimal | Strategic planning, games |
| Supervisor | Variable | Variable | High | Complex multi-agent tasks |

## ReAct Pattern

**Thought-Observation-Action loop for simple reasoning tasks.**

```mermaid
flowchart TD
    A[Receive Task] --> B[Thought: Analyze task]
    B --> C[Action: Select tool]
    C --> D[Execute tool]
    D --> E[Observation: Get result]
    E --> F{Sufficient?}
    F -->|No| B
    F -->|Yes| G[Return Answer]

    style A fill:#e1f5fe
    style G fill:#c8e6c9
    style F fill:#fff9c4
```

### When to Use
- Simple factual questions
- Tasks requiring 1-3 tool calls
- Quick responses needed
- Limited context required

### Implementation Notes
```python
# ReAct is ideal for straightforward tasks
# Example flow:
# 1. "What's the weather in Tokyo?"
# 2. Thought: Need to check weather API
# 3. Action: call_weather_api(city="Tokyo")
# 4. Observation: {temp: 22, condition: "sunny"}
# 5. Answer: "It's 22°C and sunny in Tokyo"
```

## Plan-Execute Pattern

**Create a plan first, then execute step by step.**

```mermaid
flowchart TD
    A[Receive Task] --> B[Analyze Requirements]
    B --> C[Create Plan]
    C --> D[Execute Step 1]
    D --> E[Validate Step 1]
    E --> F{More Steps?}
    F -->|Yes| G[Execute Next Step]
    G --> E
    F -->|No| H{Plan Viable?}
    H -->|No| I[Replan]
    I --> C
    H -->|Yes| J[Return Results]

    style A fill:#e1f5fe
    style J fill:#c8e6c9
    style I fill:#ffcdd2
```

### When to Use
- Complex multi-step tasks
- Tasks requiring coordination
- Predictable execution paths
- Need for progress tracking

### Implementation Notes
```python
# Plan-Execute excels at structured tasks
# Example flow:
# 1. Task: "Research competitors and create report"
# 2. Plan:
#    - Step 1: Identify top 5 competitors
#    - Step 2: Gather data on each
#    - Step 3: Analyze strengths/weaknesses
#    - Step 4: Create comparison report
# 3. Execute each step sequentially
# 4. Replan if obstacles encountered
```

## Reflect Pattern

**Generate, critique, and revise for high-quality output.**

```mermaid
flowchart TD
    A[Receive Task] --> B[Generate Initial Response]
    B --> C[Self-Critique]
    C --> D{Satisfactory?}
    D -->|No| E[Identify Issues]
    E --> F[Revise Response]
    F --> C
    D -->|Yes| G[Return Final Response]

    style A fill:#e1f5fe
    style G fill:#c8e6c9
    style D fill:#fff9c4
```

### When to Use
- Content generation (writing, code)
- Quality is paramount
- Time is available for iteration
- Complex analysis required

### Implementation Notes
```python
# Reflect pattern produces highest quality output
# Example flow:
# 1. Task: "Write a technical blog post about AI"
# 2. Generate: Initial draft
# 3. Critique: "Needs more examples, tone is too formal"
# 4. Revise: Add examples, adjust tone
# 5. Critique: "Better, but conclusion is weak"
# 6. Revise: Strengthen conclusion
# 7. Final: Publication-ready article
```

## Tree of Thoughts Pattern

**Explore multiple reasoning paths, evaluate, and select best.**

```mermaid
flowchart TD
    A[Receive Task] --> B[Generate Thought Options]
    B --> C[Evaluate Each Option]
    C --> D[Select Best Path]
    D --> E[Generate Next Thoughts]
    E --> F[Evaluate Paths]
    F --> G{Goal Reached?}
    G -->|No| E
    G -->|Yes| H[Return Best Solution]

    style A fill:#e1f5fe
    style H fill:#c8e6c9
    style D fill:#fff9c4
```

### When to Use
- Creative problem solving
- Multiple valid approaches exist
- Need to avoid local optima
- Complex reasoning required

### Implementation Notes
```python
# Tree of Thoughts explores solution space
# Example flow:
# 1. Task: "Design a caching strategy"
# 2. Branch 1: LRU cache
# 3. Branch 2: LFU cache
# 4. Branch 3: Time-based expiration
# 5. Evaluate: cost, performance, complexity
# 6. Select: LRU + time-based hybrid
# 7. Refine: Add cache invalidation
```

## MCTS Pattern

**Monte Carlo Tree Search for optimal decision making.**

```mermaid
flowchart TD
    A[Receive Task] --> B[Initialize Root Node]
    B --> C[Select Promising Node]
    C --> D[Expand Node]
    D --> E[Simulate Outcome]
    E --> F[Backpropagate Result]
    F --> G{Budget Remaining?}
    G -->|Yes| C
    G -->|No| H[Return Best Path]

    style A fill:#e1f5fe
    style H fill:#c8e6c9
    style C fill:#fff9c4
```

### When to Use
- Strategic planning
- Games and puzzles
- Optimal path finding
- When exploration budget allows

### Implementation Notes
```python
# MCTS finds optimal solutions through simulation
# Example flow:
# 1. Task: "Find optimal resource allocation"
# 2. Select: Current best allocation
# 3. Expand: Generate alternative allocations
# 4. Simulate: Run allocation forward
# 5. Backpropagate: Update node values
# 6. Repeat for N simulations
# 7. Return allocation with highest value
```

## Supervisor Pattern

**Orchestrate multiple specialized agents.**

```mermaid
flowchart TD
    A[Receive Task] --> B[Analyze Task]
    B --> C[Decompose into Subtasks]
    C --> D[Assign to Workers]
    D --> E[Worker 1: Subtask A]
    D --> F[Worker 2: Subtask B]
    D --> G[Worker N: Subtask N]
    E --> H[Collect Results]
    F --> H
    G --> H
    H --> I[Aggregate Results]
    I --> J{Complete?}
    J -->|No| K[Reassign Tasks]
    K --> D
    J -->|Yes| L[Return Final Result]

    style A fill:#e1f5fe
    style L fill:#c8e6c9
    style D fill:#fff9c4
```

### When to Use
- Large complex tasks
- Parallel execution needed
- Different skills required
- Scalability important

### Implementation Notes
```python
# Supervisor orchestrates specialized workers
# Example flow:
# 1. Task: "Build a complete web application"
# 2. Decompose:
#    - Frontend agent: UI components
#    - Backend agent: API endpoints
#    - Database agent: Schema design
#    - DevOps agent: Deployment config
# 3. Execute in parallel
# 4. Integrate results
# 5. Final validation
```

## Pattern Selection Decision Tree

```mermaid
flowchart TD
    Start[New Task] --> Q1{Multiple agents needed?}
    Q1 -->|Yes| Supervisor
    Q1 -->|No| Q2{Quality critical?}
    Q2 -->|Yes| Q3{Time constrained?}
    Q2 -->|No| Q4{Complex reasoning?}
    Q3 -->|No| Q5{Creative task?}
    Q3 -->|Yes| Reflect
    Q5 -->|Yes| TreeOfThought
    Q5 -->|No| Q6{Strategic planning?}
    Q6 -->|Yes| MCTS
    Q6 -->|No| PlanExecute
    Q4 -->|Yes| Q7{Need optimal solution?}
    Q4 -->|No| Q8{Simple Q&A?}
    Q7 -->|Yes| MCTS
    Q7 -->|No| ReAct
    Q8 -->|Yes| ReAct
    Q8 -->|No| PlanExecute

    style Start fill:#e1f5fe
    style Supervisor fill:#c8e6c9
    style Reflect fill:#c8e6c9
    style TreeOfThought fill:#c8e6c9
    style MCTS fill:#c8e6c9
    style PlanExecute fill:#c8e6c9
    style ReAct fill:#c8e6c9
```

## Combining Patterns

Patterns can be combined for optimal results:

```mermaid
flowchart LR
    subgraph "Supervisor + ReAct"
        A[Supervisor] --> B[Worker 1: ReAct]
        A --> C[Worker 2: ReAct]
        A --> D[Worker 3: ReAct]
    end

    subgraph "PlanExecute + Reflect"
        E[PlanExecute] --> F[Step 1: Reflect]
        E --> G[Step 2: Reflect]
        E --> H[Step 3: Reflect]
    end

    subgraph "TreeOfThought + MCTS"
        I[TreeOfThought] --> J[MCTS Evaluator]
    end
```

### Common Combinations

| Combination | Use Case |
|-------------|----------|
| Supervisor + ReAct | Parallel research tasks |
| PlanExecute + Reflect | High-quality sequential tasks |
| TreeOfThought + MCTS | Complex optimization |
| ReAct + Reflect | Quick but quality responses |
| Supervisor + PlanExecute | Large project execution |

## Performance Characteristics

| Pattern | Tokens Used | Latency | Success Rate | Cost |
|---------|------------|---------|--------------|------|
| ReAct | Low | Fast | Medium | Low |
| PlanExecute | Medium | Medium | High | Medium |
| Reflect | High | Slow | Very High | High |
| TreeOfThought | Very High | Very Slow | Very High | Very High |
| MCTS | Very High | Very Slow | Optimal | Very High |
| Supervisor | Variable | Variable | High | Variable |

## Implementation Guidelines

### Pattern Selection Criteria

1. **Task Complexity**: Simple tasks → ReAct; Complex → PlanExecute/Supervisor
2. **Quality Requirements**: Standard → ReAct; High → Reflect; Critical → TreeOfThought/MCTS
3. **Time Constraints**: Urgent → ReAct; Normal → PlanExecute; Flexible → Reflect/TreeOfThought
4. **Budget**: Limited → ReAct; Moderate → PlanExecute; Unlimited → MCTS/TreeOfThought

### Error Handling by Pattern

- **ReAct**: Retry tool calls, fallback to direct answer
- **PlanExecute**: Replan on failure, skip non-critical steps
- **Reflect**: Add critique about failure, revise approach
- **TreeOfThought**: Explore alternative branches
- **MCTS**: Continue simulation with adjusted parameters
- **Supervisor**: Reassign to different worker
