# Memory System Architecture

## Overview

The memory module implements a **4-tier cognitive memory architecture** inspired by human memory systems. Each tier serves a distinct purpose in the agent's information lifecycle, from immediate context retention to long-term knowledge persistence.

## System Architecture

### Class Diagram — 4-Tier Memory Hierarchy

```mermaid
classDiagram
    class BaseMemory {
        <<abstract>>
        +config: MemoryConfig
        +stats: MemoryStats
        +store(key, value, ...) MemoryEntry
        +retrieve(key) Any
        +search(query, ...) List~MemorySearchResult~
        +consolidate() List~MemoryEntry~
        +delete(key) bool
        +exists(key) bool
        #_entries: Dict~str, MemoryEntry~
        #_access_order: List~str~
        #_access_frequency: Dict~str, int~
        #_notify_store(entry)
        #_notify_retrieve(entry)
        #_notify_evict(entry)
        #_evict()
    }

    class WorkingMemory {
        -_working_config: WorkingMemoryConfig
        -_context_buffer: OrderedDict
        -_token_usage: Dict~str, int~
        -_total_tokens: int
        -_conversation_turns: List~ConversationTurn~
        +add_context(key, content, ...) MemoryEntry
        +add_user_message(content) ConversationTurn
        +add_assistant_message(content) ConversationTurn
        +get_messages() List~Dict~
        +get_token_usage() Dict
        +available_tokens: int
        +utilization: float
        -_enforce_budget()
        -_enforce_token_budget()
    }

    class EpisodicMemory {
        -_episodes: Dict~str, Episode~
        -_clusters: Dict~str, EpisodeCluster~
        -_temporal_index: List~Tuple~
        -_status_index: Dict
        +start_episode(...) Episode
        +add_step(...) EpisodeStep
        +complete_episode(...) Episode
        +fail_episode(...) Episode
        +search_by_time_range(...) List~Episode~
        +get_lessons_learned() List~Dict
        -_try_cluster(episode)
        -_compute_similarity(a, b) float
    }

    class SemanticMemory {
        -_entries_map: Dict~str, SemanticEntry~
        -_category_index: Dict~str, Set~
        -_embedding_fn: Callable
        -_keyword_index: KeywordIndex
        -_embedding_cache: Dict
        +store_knowledge(...) SemanticEntry
        +retrieve_knowledge(key) SemanticEntry
        +update_knowledge(...) SemanticEntry
        +search(query, ...) List~MemorySearchResult~
        +search_by_category(cat) List~SemanticEntry~
        +get_related(key) List~SemanticEntry~
        +add_relation(key_a, key_b) bool
        -_vector_search(query, limit) List~Tuple~
    }

    class ProceduralMemory {
        -_procedures: Dict~str, Procedure~
        -_executions: Dict~str, ProcedureExecution~
        -_category_index: Dict
        -_status_index: Dict
        +store_procedure(...) Procedure
        +get_procedure(id) Procedure
        +update_procedure(...) Procedure
        +start_execution(id) ProcedureExecution
        +record_step_result(...) ProcedureExecution
        +complete_execution(...) ProcedureExecution
        +search(query, ...) List~MemorySearchResult~
        +get_most_used() List~Procedure~
    }

    class MemoryManager {
        -_working: WorkingMemory
        -_episodic: EpisodicMemory
        -_semantic: SemanticMemory
        -_procedural: ProceduralMemory
        -_metrics: MemoryMetrics
        -_consolidation_timer: Timer
        +store(key, value, tier) MemoryEntry
        +retrieve(key, tier) Any
        +search(query, tiers) List~MemorySearchResult~
        +start_episode(desc) Episode
        +complete_episode(outcome) Episode
        +store_knowledge(key, content) SemanticEntry
        +store_procedure(id, name) Procedure
        +consolidate() Dict
        +get_stats() Dict
    }

    BaseMemory <|-- WorkingMemory
    BaseMemory <|-- EpisodicMemory
    BaseMemory <|-- SemanticMemory
    BaseMemory <|-- ProceduralMemory
    MemoryManager *-- WorkingMemory
    MemoryManager *-- EpisodicMemory
    MemoryManager *-- SemanticMemory
    MemoryManager *-- ProceduralMemory
```

### Data Flow — Memory Read/Write Paths

```mermaid
flowchart TB
    subgraph Agent["Agent Execution Loop"]
        A1[Agent Action] --> A2{Memory Operation?}
    end

    subgraph WritePath["Write Path"]
        A2 -->|Store| W1[MemoryManager.store]
        W1 --> W2{Target Tier}
        W2 -->|Working| W3[WorkingMemory.add_context]
        W2 -->|Episodic| W4[EpisodicMemory.start_episode / add_step]
        W2 -->|Semantic| W5[SemanticMemory.store_knowledge]
        W2 -->|Procedural| W6[ProceduralMemory.store_procedure]
        W3 --> W7[Update Entry + Index]
        W4 --> W7
        W5 --> W7
        W6 --> W7
        W7 --> W8[Notify Observers]
        W8 --> W9{Should Evict?}
        W9 -->|Yes| W10[Run Eviction Strategy]
        W9 -->|No| W11[Done]
    end

    subgraph ReadPath["Read Path"]
        A2 -->|Retrieve| R1[MemoryManager.retrieve]
        R1 --> R2{Tier Specified?}
        R2 -->|Yes| R3[Query Specific Tier]
        R2 -->|No| R4[Fan-Out All Tiers]
        R3 --> R5{Found?}
        R4 --> R5
        R5 -->|Yes| R6[Update Access Stats]
        R5 -->|No| R7[Return None]
        R6 --> R8[Return Value]
    end

    subgraph SearchPath["Search Path"]
        A2 -->|Search| S1[MemoryManager.search]
        S1 --> S2[Query Each Tier]
        S2 --> S3[Merge + Rank Results]
        S3 --> S4[Return Top-K]
    end

    A2 --> WritePath
    A2 --> ReadPath
    A2 --> SearchPath
```

### Memory Lifecycle State Diagram

```mermaid
stateDiagram-v2
    [*] --> Created: Agent stores entry

    Created --> Active: Entry in working set

    Active --> Accessed: Agent retrieves entry
    Accessed --> Active: Entry touched (LRU updated)

    Active --> Consolidating: Periodic consolidation trigger
    Consolidating --> Active: Dedup merged, no promotion needed
    Consolidating --> Promoted: High-value knowledge extracted
    Promoted --> SemanticLongTerm: Lesson learned → Semantic tier
    Promoted --> ProceduralLongTerm: Pattern identified → Procedural tier

    Active --> Compressed: Age threshold exceeded
    Compressed --> Active: Decompressed on demand

    Active --> Expired: TTL elapsed
    Expired --> Evicted: Eviction strategy runs

    Active --> Evicted: Capacity exceeded / LRU / LFU
    Evicted --> [*]

    Promoted --> Archived: Episode completed + stored
    Archived --> [*]

    note right of Active
        Entries cycle between
        Active and Accessed
        during normal operation
    end note

    note right of Consolidating
        Consolidation runs on
        configurable interval
        (default 300s)
    end note
```

## Architectural Principles

### Tier Separation
Each tier is a self-contained `BaseMemory` subclass with its own config, indexing, and eviction logic. The `MemoryManager` orchestrates cross-tier operations but never reaches into tier internals.

### Observer Pattern
All memory operations emit events through the `MemoryObserver` protocol. Observers can track access patterns, trigger external persistence, or feed analytics without coupling to memory internals.

### Pluggable Embedding Backends
Semantic memory accepts any `Callable[[str], List[float]]` as an embedding function. The default is `None` (keyword-only search), but OpenAI, local sentence-transformers, or custom models can be injected at construction time.

### Eviction Strategies
Each tier independently configures its eviction strategy:
- **Working**: Composite (priority + recency + frequency)
- **Episodic**: Composite with importance weighting
- **Semantic**: LRU with category-aware preservation
- **Procedural**: LFU (least frequently used procedures deprecated first)

### Consolidation Pipeline
Consolidation runs periodically or on-demand and performs:
1. Expired entry cleanup across all tiers
2. Duplicate detection via checksum comparison
3. Knowledge promotion: episodic lessons → semantic store
4. Procedure optimization: repeated patterns → procedural memory

## File Structure

```
src/memory/
├── __init__.py              # Package exports
├── base.py                  # BaseMemory, MemoryEntry, MemoryConfig, MemoryObserver
├── working.py               # WorkingMemory — short-term context buffer
├── episodic.py              # EpisodicMemory — session history & episodes
├── semantic.py              # SemanticMemory — vector-backed knowledge
├── procedural.py            # ProceduralMemory — learned procedures
├── manager.py               # MemoryManager — orchestrator
├── vector_memory.py         # VectorMemory — embedding-based similarity search
├── compressed_memory.py     # CompressedMemory — auto-summarizing storage
├── shared_memory.py         # SharedMemory — multi-agent concurrent access
├── memory_analytics.py      # MemoryAnalytics — usage patterns & health
├── ARCHITECTURE.md          # This file
├── MEMORY_TIERS.md          # Tier comparison & decision guide
├── API_REFERENCE.md         # API documentation
└── CONSOLIDATION.md         # Consolidation strategies & tuning
```
