# Memory Tiers — Detailed Documentation

## Tier Comparison

| Dimension | Working | Episodic | Semantic | Procedural |
|-----------|---------|----------|----------|------------|
| **Purpose** | Current task context | Past experiences | Facts & knowledge | How-to patterns |
| **Capacity** | ~500 entries | ~1000 episodes | ~10K entries | ~5K procedures |
| **TTL** | 30 min default | No expiry | No expiry | No expiry |
| **Access Pattern** | High-frequency O(1) | Temporal/recency | Vector similarity | Name/category lookup |
| **Eviction** | Composite (priority+LRU) | Composite (importance) | LRU | LFU |
| **Indexing** | OrderedDict + token map | Temporal + status + tag | Category + embedding + keyword | Category + status + name |
| **Consolidation** | Token budget enforcement | Episode clustering | Knowledge dedup | Execution history pruning |
| **Cross-Tier Promotion** | → Episodic (on episode end) | → Semantic (lessons) | — | ← Semantic (patterns) |

### Mermaid Comparison Diagram

```mermaid
flowchart LR
    subgraph Working["Working Memory"]
        W1[Short-term Context]
        W2[Conversation Buffer]
        W3[Token Budget]
        W1 --- W2 --- W3
    end

    subgraph Episodic["Episodic Memory"]
        E1[Session Episodes]
        E2[Step History]
        E3[Outcome Tracking]
        E1 --- E2 --- E3
    end

    subgraph Semantic["Semantic Memory"]
        S1[Facts & Knowledge]
        S2[Vector Embeddings]
        S3[Keyword Index]
        S1 --- S2 --- S3
    end

    subgraph Procedural["Procedural Memory"]
        P1[Learned Procedures]
        P2[Action Sequences]
        P3[Execution Stats]
        P1 --- P2 --- P3
    end

    Working -->|promote lessons| Episodic
    Episodic -->|extract knowledge| Semantic
    Semantic -->|identify patterns| Procedural
    Procedural -->|feedback| Working

    style Working fill:#e1f5fe,stroke:#0288d1
    style Episodic fill:#f3e5f5,stroke:#7b1fa2
    style Semantic fill:#e8f5e9,stroke:#388e3c
    style Procedural fill:#fff3e0,stroke:#f57c00
```

## Use Case Decision Tree

```mermaid
flowchart TD
    Start[New Memory Operation] --> Q1{What are you storing?}

    Q1 -->|Current task context| Q2{Token budget critical?}
    Q2 -->|Yes| W1[Working Memory — token-aware eviction]
    Q2 -->|No| W2[Working Memory — priority eviction]

    Q1 -->|Past experience / episode| Q3{Need temporal queries?}
    Q3 -->|Yes| E1[Episodic Memory — temporal index]
    Q3 -->|No| E2[Episodic Memory — importance search]

    Q1 -->|Fact / knowledge / concept| Q4{Have embeddings?}
    Q4 -->|Yes| S1[Semantic Memory — vector search]
    Q4 -->|No| S2[Semantic Memory — keyword search]

    Q1 -->|Workflow / procedure / recipe| Q5{Need execution tracking?}
    Q5 -->|Yes| P1[Procedural Memory — with execution history]
    Q5 -->|No| P2[Procedural Memory — draft procedures]

    W1 --> Done[Memory Stored]
    W2 --> Done
    E1 --> Done
    E2 --> Done
    S1 --> Done
    S2 --> Done
    P1 --> Done
    P2 --> Done

    Start --> Q6{Multi-agent shared state?}
    Q6 -->|Yes| Shared[SharedMemory — concurrent access]
    Q6 -->|No| Continue[Use single-agent tier]

    Start --> Q7{Storage efficiency critical?}
    Q7 -->|Yes| Compressed[CompressedMemory — auto-summarize]
    Q7 -->|No| Continue

    Start --> Q8{Need analytics?}
    Q8 -->|Yes| Analytics[MemoryAnalytics — usage patterns]
    Q8 -->|No| Continue

    style W1 fill:#e1f5fe
    style W2 fill:#e1f5fe
    style E1 fill:#f3e5f5
    style E2 fill:#f3e5f5
    style S1 fill:#e8f5e9
    style S2 fill:#e8f5e9
    style P1 fill:#fff3e0
    style P2 fill:#fff3e0
```

## Per-Tier Data Flow Diagrams

### Working Memory Data Flow

```mermaid
flowchart TB
    subgraph Input["Input Sources"]
        U[User Message] 
        A[Assistant Response]
        S[System Instruction]
        C[Context Injection]
    end

    subgraph WM["Working Memory"]
        TB[Token Budget Enforcer]
        CB[Context Buffer - OrderedDict]
        CT[Conversation Turns]
        TU[Token Usage Map]
    end

    subgraph Eviction["Eviction Pipeline"]
        EV{Over Budget?}
        TA[Token-Aware Evict]
        PR[Priority Evict]
        SL[Sliding Window Evict]
    end

    U -->|add_user_message| CT
    A -->|add_assistant_message| CT
    S -->|add_system_instruction| CB
    C -->|add_context| CB

    CB --> TB
    TB --> TU
    TU --> EV
    EV -->|Yes| TA
    EV -->|Yes| PR
    EV -->|Yes| SL
    EV -->|No| OK[Ready for Query]

    CT --> OK
```

### Episodic Memory Data Flow

```mermaid
flowchart TB
    subgraph Lifecycle["Episode Lifecycle"]
        SE[start_episode] --> AS[add_step × N]
        AS --> CE[complete_episode]
        AS --> FE[fail_episode]
    end

    subgraph Storage["Storage Layers"]
        EL[Episode Lookup Map]
        TI[Temporal Index]
        SI[Status Index]
        TGI[Tag Index]
        CL[Cluster Index]
    end

    subgraph Retrieval["Retrieval Modes"]
        TM[Temporal Search]
        IM[Importance Search]
        SM[Similarity Search]
        RM[Recency Search]
        FM[Frequency Search]
    end

    SE --> EL
    SE --> TI
    SE --> SI
    AS --> EL
    CE --> SI
    FE --> SI

    EL --> TM
    EL --> IM
    TI --> RM
    SI --> FM
    CL --> SM
```

### Semantic Memory Data Flow

```mermaid
flowchart TB
    subgraph Store["Store Path"]
        SK[store_knowledge] --> EM[Generate Embedding]
        SK --> KW[Update Keyword Index]
        SK --> CI[Update Category Index]
        SK --> TI[Update Tag Index]
    end

    subgraph Search["Search Path"]
        Q[Query] --> VM{Search Mode}
        VM -->|Vector| VE[Embedding Search]
        VM -->|Keyword| KI[Keyword Index Search]
        VM -->|Hybrid| HY[Both + Merge]
        VE --> RR[Rank Results]
        KI --> RR
        HY --> RR
    end

    subgraph Indexes["Indexes"]
        EC[Embedding Cache]
        KX[KeywordIndex - TF-IDF]
        CX[Category Index]
        TX[Tag Index]
        SX[Source Index]
    end

    EM --> EC
    KW --> KX
    CI --> CX
    TI --> TX

    Q --> VE
    Q --> KI
    VE -.-> EC
    KI -.-> KX
```

### Procedural Memory Data Flow

```mermaid
flowchart TB
    subgraph Definition["Procedure Definition"]
        SP[store_procedure] --> PS[Procedure Steps]
        PS --> AT[Action Steps]
        PS --> DC[Decision Steps]
        PS --> PL[Parallel Steps]
        PS --> LP[Loop Steps]
    end

    subgraph Execution["Execution Tracking"]
        SE[start_execution] --> SR[step_results × N]
        SR --> CE[complete_execution]
        CE --> PR[Update Procedure Stats]
    end

    subgraph Lookup["Lookup Paths"]
        NI[Name Index]
        CI[Category Index]
        TGI[Tag Index]
        SI[Status Index]
    end

    SP --> NI
    SP --> CI
    SP --> TGI
    SP --> SI

    SE --> SR
    SR --> PR
```

## Integration Patterns

### Pattern 1: Agent Conversation Loop

```python
from src.memory.manager import MemoryManager

manager = MemoryManager()
manager.start()

# Add system instruction
manager.add_context("You are a helpful coding assistant.", priority=CRITICAL)

# Conversation turns are auto-tracked
manager.add_user_message("Fix this bug in auth.py")
manager.add_assistant_message("I found the issue...")
messages = manager.get_messages()
```

### Pattern 2: Experience Recording

```python
# Start an episode for a task
episode = manager.start_episode("Fix authentication bug", importance=0.8)

# Record steps
manager.add_episode_step("searched", {"file": "auth.py"}, {"found": "null check"})
manager.add_episode_step("fixed", {"file": "auth.py"}, {"patch": "..."})

# Complete with lessons
manager.complete_episode("Bug fixed", lessons=["Always check null before decode"])
```

### Pattern 3: Knowledge Accumulation

```python
# Store domain knowledge
manager.store_knowledge("python_gil", "The GIL prevents true thread parallelism",
                        category="python", confidence=0.95)

# Search later
results = manager.search_knowledge("python threading", limit=5)
```

### Pattern 4: Procedure Learning

```python
# Store a learned procedure
manager.store_procedure(
    "deploy_v2", "Deploy to Production",
    "Standard deployment procedure",
    steps=[...], category="devops"
)

# Retrieve and execute
procs = manager.search_procedures("deploy", category="devops")
```

### Pattern 5: Cross-Tier Search

```python
# Search across all tiers
results = manager.search("authentication bug fix", limit=10)
# Returns results from working, episodic, semantic, and procedural

# Search specific tiers
results = manager.search("auth", tiers=[MemoryTier.EPISODIC, MemoryTier.SEMANTIC])
```
