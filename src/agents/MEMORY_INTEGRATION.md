# Memory Integration

This document describes how agents integrate with the memory system, including working, episodic, and semantic memory usage patterns.

## Agent-Memory Integration Overview

```mermaid
flowchart TB
    subgraph Agent["Agent System"]
        A[Agent Core]
        B[Working Memory]
        C[Context Window]
    end

    subgraph MemorySystem["Memory System"]
        D[Memory Manager]
        E[Episodic Store]
        F[Semantic Store]
        G[Procedural Store]
    end

    subgraph Operations["Operations"]
        H[Store]
        I[Retrieve]
        J[Update]
        K[Forget]
    end

    A <-->|read/write| B
    B <-->|flush/load| D
    A <-->|query| C
    C <-->|populate| D

    D <--> E
    D <--> F
    D <--> G

    D --> H
    D --> I
    D --> J
    D --> K

    E -->|episodes| I
    F -->|facts| I
    G -->|skills| I

    style A fill:#e1f5fe
    style D fill:#fff9c4
    style E fill:#c8e6c9
    style F fill:#c8e6c9
    style G fill:#c8e6c9
```

## Memory Types

### Working Memory

```mermaid
flowchart LR
    subgraph WorkingMemory["Working Memory"]
        A[Current Task]
        B[Recent Observations]
        C[Active Thoughts]
        D[Pending Actions]
    end

    subgraph Context["Context Management"]
        E[Token Counter]
        F[Priority Queue]
        G[Eviction Policy]
    end

    A --> E
    B --> E
    C --> E
    D --> E

    E --> F
    F --> G

    G -->|evict| H[Archive to Episodic]

    style WorkingMemory fill:#e3f2fd
    style Context fill:#fff3e0
```

**Working Memory Characteristics:**
-容量: ~8K-32K tokens (model dependent)
- 生命周期: Single task execution
- 访问速度: Instant (in context)
- 用途: 当前推理、工具调用、临时存储

### Episodic Memory

```mermaid
flowchart TB
    subgraph EpisodicStore["Episodic Memory Store"]
        A[Episode Index]
        B[Episode Data]
        C[Timestamp Index]
        D[Task Type Index]
    end

    subgraph Episode["Episode Structure"]
        E[Task Description]
        F[Actions Taken]
        G[Outcomes]
        H[Reflections]
        I[Metadata]
    end

    A --> B
    C --> B
    D --> B

    B --> E
    B --> F
    B --> G
    B --> H
    B --> I

    subgraph Retrieval["Retrieval Patterns"]
        J[Similarity Search]
        K[Temporal Search]
        L[Task-Based Search]
    end

    J --> B
    K --> B
    L --> B

    style EpisodicStore fill:#e8f5e9
    style Episode fill:#f3e5f5
    style Retrieval fill:#fff3e0
```

**Episodic Memory Structure:**
```python
@dataclass
class Episode:
    episode_id: str
    timestamp: datetime
    task_description: str
    actions: List[ActionRecord]
    outcome: Outcome
    reflections: List[Reflection]
    metadata: Dict[str, Any]
    embedding: Optional[List[float]] = None
    importance: float = 0.5
    access_count: int = 0
    last_accessed: Optional[datetime] = None
```

### Semantic Memory

```mermaid
flowchart TB
    subgraph SemanticStore["Semantic Memory Store"]
        A[Knowledge Graph]
        B[Fact Store]
        C[Concept Index]
        D[Relation Map]
    end

    subgraph Knowledge["Knowledge Structure"]
        E[Entities]
        F[Relations]
        G[Properties]
        H[Rules]
    end

    A --> E
    A --> F
    B --> G
    C --> H

    E --> D
    F --> D

    subgraph Usage["Usage Patterns"]
        I[Fact Lookup]
        J[Reasoning Support]
        K[Context Enrichment]
    end

    I --> B
    J --> A
    K --> C

    style SemanticStore fill:#fce4ec
    style Knowledge fill:#e8eaf6
    style Usage fill:#e0f7fa
```

**Semantic Memory Structure:**
```python
@dataclass
class SemanticFact:
    fact_id: str
    subject: str
    predicate: str
    object: str
    confidence: float
    source: str
    created_at: datetime
    updated_at: datetime
    embedding: Optional[List[float]] = None
    references: List[str] = field(default_factory=list)
```

## Context Assembly Flow

```mermaid
flowchart TD
    A[New Task] --> B[Query Memory System]
    B --> C{Memory Types}
    C -->|Episodic| D[Retrieve Similar Episodes]
    C -->|Semantic| E[Retrieve Relevant Facts]
    C -->|Procedural| F[Retrieve Applicable Skills]

    D --> G[Rank by Relevance]
    E --> G
    F --> G

    G --> H[Select Top K]
    H --> I[Token Budget Check]
    I -->|Within Budget| J[Assemble Context]
    I -->|Over Budget| K[Priority Filtering]
    K --> L[Evict Low Priority]
    L --> I

    J --> M[Add System Prompt]
    M --> N[Add Task Description]
    N --> O[Add Retrieved Memory]
    O --> P[Add Working Memory]
    P --> Q[Final Context]

    style A fill:#e1f5fe
    style Q fill:#c8e6c9
    style K fill:#ffcdd2
```

### Context Assembly Algorithm

```python
class ContextAssembler:
    def assemble(
        self,
        task: str,
        max_tokens: int,
        memory: MemorySystem
    ) -> Context:
        """
        Assemble context for agent execution.

        1. Retrieve relevant episodic memories
        2. Retrieve relevant semantic facts
        3. Rank and filter by relevance and token budget
        4. Assemble final context
        """
        # Step 1: Retrieve memories
        episodes = memory.episodic.search(task, limit=10)
        facts = memory.semantic.search(task, limit=20)
        
        # Step 2: Rank by relevance
        ranked_episodes = self._rank(episodes, task)
        ranked_facts = self._rank(facts, task)
        
        # Step 3: Token budget allocation
        budget = TokenBudget(max_tokens)
        budget.allocate("system", 0.2)
        budget.allocate("task", 0.1)
        budget.allocate("episodes", 0.3)
        budget.allocate("facts", 0.2)
        budget.allocate("working", 0.2)
        
        # Step 4: Assemble
        return self._build_context(
            task, ranked_episodes, ranked_facts, budget
        )
```

## Memory Usage Patterns

### Pattern 1: Learning from Experience

```mermaid
sequenceDiagram
    participant Agent
    participant Working
    participant Episodic
    participant Semantic

    Agent->>Working: Execute task
    Working->>Working: Store observations
    
    alt Task Complete
        Agent->>Episodic: Store episode
        Agent->>Semantic: Extract facts
        Agent->>Semantic: Update knowledge
    else Task Failed
        Agent->>Episodic: Store failure episode
        Agent->>Semantic: Record what not to do
    end
    
    Agent->>Working: Clear for next task
```

### Pattern 2: Contextual Retrieval

```mermaid
sequenceDiagram
    participant Agent
    participant Query
    participant Episodic
    participant Semantic

    Agent->>Query: New task arrives
    Query->>Episodic: Find similar past tasks
    Query->>Semantic: Find relevant facts
    
    Episodic-->>Query: Similar episodes
    Semantic-->>Query: Relevant facts
    
    Query->>Query: Merge and rank
    Query-->>Agent: Assembled context
    
    Agent->>Agent: Execute with context
```

### Pattern 3: Memory Consolidation

```mermaid
flowchart TD
    A[Trigger: Time/Count Threshold] --> B[Scan Working Memory]
    B --> C[Identify Important Items]
    C --> D{Item Type}
    D -->|Episode| E[Store in Episodic]
    D -->|Fact| F[Store in Semantic]
    D -->|Skill| G[Store in Procedural]
    D -->|Noise| H[Discard]
    E --> I[Update Indexes]
    F --> I
    G --> I
    I --> J[Compress Old Memories]
    J --> K[Update Embeddings]

    style A fill:#fff9c4
    style H fill:#ffcdd2
    style K fill:#c8e6c9
```

## Memory-Enhanced Agent Execution

```mermaid
flowchart TB
    subgraph Before["Before Execution"]
        A[Task Input] --> B[Memory Query]
        B --> C[Context Assembly]
        C --> D[Enhanced Prompt]
    end

    subgraph During["During Execution"]
        D --> E[Agent Processing]
        E --> F{Tool Call?}
        F -->|Yes| G[Execute Tool]
        G --> H[Store Result]
        H --> E
        F -->|No| I[Generate Response]
        I --> J[Store Thought]
        J --> E
    end

    subgraph After["After Execution"]
        E --> K[Task Complete]
        K --> L[Store Episode]
        L --> M[Extract Facts]
        M --> N[Update Semantic]
        N --> O[Consolidate Memory]
    end

    style Before fill:#e3f2fd
    style During fill:#fff3e0
    style After fill:#e8f5e9
```

## Memory Query Interface

```python
class MemoryQuery:
    """Interface for querying memory system."""
    
    def search_episodic(
        self,
        query: str,
        limit: int = 10,
        time_range: Optional[TimeRange] = None,
        task_type: Optional[str] = None,
        min_importance: float = 0.0
    ) -> List[Episode]:
        """
        Search episodic memory.
        
        Args:
            query: Search query
            limit: Maximum results
            time_range: Optional time filter
            task_type: Optional task type filter
            min_importance: Minimum importance threshold
            
        Returns:
            List of matching episodes
        """
    
    def search_semantic(
        self,
        query: str,
        limit: int = 20,
        entity: Optional[str] = None,
        relation: Optional[str] = None,
        min_confidence: float = 0.5
    ) -> List[SemanticFact]:
        """
        Search semantic memory.
        
        Args:
            query: Search query
            limit: Maximum results
            entity: Optional entity filter
            relation: Optional relation filter
            min_confidence: Minimum confidence threshold
            
        Returns:
            List of matching facts
        """
    
    def store_episode(
        self,
        episode: Episode
    ) -> str:
        """
        Store a new episode.
        
        Args:
            episode: Episode to store
            
        Returns:
            Episode ID
        """
    
    def store_fact(
        self,
        fact: SemanticFact
    ) -> str:
        """
        Store a new semantic fact.
        
        Args:
            fact: Fact to store
            
        Returns:
            Fact ID
        """
    
    def forget(
        self,
        predicate: Callable[[Any], bool],
        memory_type: Optional[MemoryType] = None
    ) -> int:
        """
        Forget memories matching predicate.
        
        Args:
            predicate: Function to test memories
            memory_type: Optional type filter
            
        Returns:
            Number of memories forgotten
        """
```

## Performance Optimization

### Embedding Cache

```mermaid
flowchart LR
    A[Query] --> B{In Cache?}
    B -->|Yes| C[Return Cached]
    B -->|No| D[Compute Embedding]
    D --> E[Store in Cache]
    E --> F[Return Embedding]

    style B fill:#fff9c4
    style C fill:#c8e6c9
```

### Batch Operations

```python
class MemoryBatch:
    """Batch operations for memory system."""
    
    async def batch_store(
        self,
        items: List[Union[Episode, SemanticFact]]
    ) -> List[str]:
        """Store multiple items efficiently."""
    
    async def batch_search(
        self,
        queries: List[str],
        limit: int = 10
    ) -> List[List[SearchResult]]:
        """Search multiple queries efficiently."""
    
    async def batch_update(
        self,
        updates: List[MemoryUpdate]
    ) -> int:
        """Apply multiple updates efficiently."""
```

## Memory Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Created
    Created --> Active : Store
    Active --> Accessed : Query
    Accessed --> Active : Use
    Active --> Consolidated : Consolidate
    Consolidated --> Active : Retrieve
    Active --> Decayed : Time Passes
    Decayed --> Archived : Threshold
    Archived --> Forgotten : Cleanup
    Forgotten --> [*]
```

### Memory Decay

```python
class MemoryDecay:
    """Memory importance decay over time."""
    
    def calculate_decay(
        self,
        memory: Memory,
        current_time: datetime
    ) -> float:
        """
        Calculate current importance after decay.
        
        Decay function: importance * e^(-λ * days)
        where λ is the decay rate based on memory type
        """
        days_since_access = (
            current_time - memory.last_accessed
        ).days
        
        decay_rate = self._get_decay_rate(memory.type)
        return memory.importance * math.exp(
            -decay_rate * days_since_access
        )
    
    def _get_decay_rate(self, memory_type: MemoryType) -> float:
        """Get decay rate for memory type."""
        rates = {
            MemoryType.WORKING: 1.0,      # Fast decay
            MemoryType.EPISODIC: 0.1,     # Medium decay
            MemoryType.SEMANTIC: 0.01,    # Slow decay
            MemoryType.PROCEDURAL: 0.001  # Very slow decay
        }
        return rates.get(memory_type, 0.1)
```

## Integration Points

### With Agent Patterns

| Pattern | Memory Usage |
|---------|-------------|
| ReAct | Light episodic for similar past queries |
| PlanExecute | Episodic for plan templates, semantic for facts |
| Reflect | Episodic for past critiques, semantic for quality criteria |
| TreeOfThought | Semantic for evaluation criteria |
| MCTS | Episodic for simulation outcomes |
| Supervisor | All types for worker coordination |

### With Tool System

```mermaid
flowchart LR
    A[Tool Call] --> B[Store Result]
    B --> C{Result Type}
    C -->|Data| D[Store in Episodic]
    C -->|Knowledge| E[Store in Semantic]
    C -->|Procedure| F[Store in Procedural]

    G[Tool Selection] --> H[Query Memory]
    H --> I[Find Successful Patterns]
    I --> J[Select Best Tool]

    style A fill:#e1f5fe
    style J fill:#c8e6c9
```
