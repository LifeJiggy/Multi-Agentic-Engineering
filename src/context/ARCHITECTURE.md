# Context Module Architecture

## Overview

The context module orchestrates how the multi-agent system assembles, manages, and delivers
relevant information within LLM token limits. It spans four layers: **assembly** (slot-based
composition), **RAG pipeline** (chunk→embed→retrieve→rerank), **summarization** (conversation
and document compression), and **memory** (working, episodic, semantic tiers with consolidation).

---

## High-Level Data Flow

```mermaid
flowchart TB
    subgraph Input["Input Layer"]
        UserQuery["User Query"]
        ConvHistory["Conversation History"]
        DocStore["Document Store"]
        MemStore["Memory Store"]
        ToolOutput["Tool Output"]
    end

    subgraph Assembly["Context Assembly"]
        SlotMgr["Slot Manager"]
        BudgetCalc["Token Budget Calculator"]
        Dedup["Content Deduplicator"]
        PriorityQ["Priority Queue"]
    end

    subgraph RAG["RAG Pipeline"]
        Chunker["Text Chunker"]
        Embedder["Embedder"]
        Retriever["Multi-Source Retriever"]
        Reranker["Reranker"]
    end

    subgraph Summarize["Summarization"]
        ConvSum["Conversation Summarizer"]
        DocSum["Document Summarizer"]
        Evictor["Eviction Engine"]
    end

    subgraph Memory["Memory Layer"]
        WorkingMem["Working Memory"]
        EpisodicMem["Episodic Memory"]
        SemanticMem["Semantic Memory"]
        Consolidator["Memory Consolidator"]
    end

    subgraph Output["Output"]
        AssembledCtx["Assembled Context"]
        TokenReport["Token Utilization Report"]
    end

    UserQuery --> SlotMgr
    ConvHistory --> ConvSum
    ConvSum --> SlotMgr
    DocStore --> Chunker
    Chunker --> Embedder
    Embedder --> Retriever
    Retriever --> Reranker
    Reranker --> SlotMgr
    MemStore --> SlotMgr
    ToolOutput --> SlotMgr
    WorkingMem --> SlotMgr
    EpisodicMem --> Consolidator
    SemanticMem --> Consolidator
    Consolidator --> SlotMgr
    SlotMgr --> BudgetCalc
    BudgetCalc --> Dedup
    Dedup --> PriorityQ
    PriorityQ --> Evictor
    Evictor --> AssembledCtx
    AssembledCtx --> TokenReport
```

---

## Class Diagram

```mermaid
classDiagram
    class ContextWindowManager {
        -config: AssemblyConfig
        -slot_registry: Dict~SlotType, ContentSlot~
        -budget: TokenBudget
        +assemble() AssemblyResult
        +add_slot(slot: ContentSlot) void
        +remove_slot(slot_type: SlotType) void
        +get_utilization() float
        +compress_overflow() AssemblyResult
    }

    class TokenBudget {
        +total: int
        +reserved: int
        +allocations: Dict~SourceType, Allocation~
        +remaining() int
        +can_fit(tokens: int) bool
        +allocate(source: SourceType, tokens: int) bool
        +release(source: SourceType) void
    }

    class ContextAssembler {
        -strategy: AssemblyStrategy
        -deduplicator: ContentDeduplicator
        -slot_allocator: SlotAllocator
        +build(items: List~ContextItem~) AssembledContext
        +prioritize(items: List~ContextItem~) List~ContextItem~
        +allocate_slots() SlotAllocation
    }

    class ContentDeduplicator {
        -similarity_threshold: float
        -hash_index: Set~str~
        +dedup(items: List~ContextItem~) List~ContextItem~
        +content_hash(content: str) str
        +is_near_duplicate(a: str, b: str) bool
    }

    class EvictionEngine {
        -strategies: Dict~EvictionStrategy, EvictionPolicy~
        +evict(items: List~EvictableItem~, budget: int) EvictionResult
        +summarize_and_evict(items: List~EvictableItem~) EvictionResult
        +score_item(item: EvictableItem) float
    }

    class RAGPipeline {
        -chunker: TextChunker
        -embedder: Embedder
        -retriever: MultiSourceRetriever
        -reranker: Reranker
        +query(q: str) PipelineResult
        +ingest(doc: Document) PipelineResult
        +batch_query(queries: List~str~) List~PipelineResult~
    }

    class ConversationSummarizer {
        -strategy: SummaryStrategy
        -config: SummaryConfig
        +summarize(messages: List~Message~) SummaryResult
        +incremental_update(existing: str, new: List~Message~) str
        +select_important(messages: List~Message~) List~Message~
    }

    class MemoryStore {
        +working: WorkingMemory
        +episodic: EpisodicMemory
        +semantic: SemanticMemory
        +consolidator: MemoryConsolidator
        +search(query: str) List~MemoryEntry~
        +store(entry: MemoryEntry) void
        +consolidate() ConsolidationResult
    }

    class ContextOptimizer {
        -scorer: RelevanceScorer
        -selector: ContentSelector
        +optimize(items: List~ContextItem~, budget: int) List~ContextItem~
        +score(item: ContextItem, query: str) float
        +select_top_k(items: List~ContextItem~, k: int) List~ContextItem~
    }

    ContextWindowManager --> TokenBudget
    ContextWindowManager --> ContextAssembler
    ContextAssembler --> ContentDeduplicator
    ContextWindowManager --> EvictionEngine
    RAGPipeline --> MemoryStore
    ContextWindowManager --> RAGPipeline
    ContextWindowManager --> ConversationSummarizer
    ContextWindowManager --> MemoryStore
    ContextWindowManager --> ContextOptimizer
```

---

## Slot-Based Assembly Model

The context window is divided into typed slots with fixed or flexible allocations.
Each slot has a priority, a token ceiling, and an insertion order.

| Slot Type | Default Allocation | Priority | Required |
|-----------|-------------------|----------|----------|
| SYSTEM_PROMPT | 15% | Critical | Yes |
| PERSONA | 5% | High | No |
| INSTRUCTIONS | 10% | High | No |
| TOOLS | 10% | Medium | No |
| MEMORY | 10% | Medium | No |
| RETRIEVED_DOCS | 25% | Medium | No |
| HISTORY | 30% | Low-Medium | No |
| WORKING_STATE | 5% | Medium | No |
| CURRENT_QUERY | 10% | High | Yes |
| OUTPUT_FORMAT | 3% | Low | No |

```mermaid
flowchart LR
    subgraph ContextWindow["Context Window (8K tokens)"]
        direction TB
        SP["SYSTEM_PROMPT<br/>1200 tok"]
        P["PERSONA<br/>400 tok"]
        INSTR["INSTRUCTIONS<br/>800 tok"]
        TOOLS["TOOLS<br/>800 tok"]
        MEM["MEMORY<br/>800 tok"]
        RET["RETRIEVED_DOCS<br/>2000 tok"]
        HIST["HISTORY<br/>2400 tok"]
        WS["WORKING_STATE<br/>400 tok"]
        Q["CURRENT_QUERY<br/>800 tok"]
        OF["OUTPUT_FORMAT<br/>240 tok"]
    end
    SP --> P --> INSTR --> TOOLS --> MEM --> RET --> HIST --> WS --> Q --> OF
```

---

## Token Budget Flow

```mermaid
flowchart TD
    A["Total Token Budget<br/>(e.g. 8192)"] --> B["Reserve Output Tokens<br/>(e.g. 512)"]
    B --> C["Available for Input<br/>(e.g. 7680)"]
    C --> D{"Priority Queue<br/>Selection"}
    D -->|"Critical + Required"| E["Force-include regardless<br/>of budget pressure"]
    D -->|"High Priority"| F["Fill first, track<br/>remaining budget"]
    D -->|"Medium Priority"| G["Fill if budget<br/>allows"]
    D -->|"Low Priority"| H["Fill with leftover<br/>budget only"]
    E --> I{"Total exceeds<br/>available?"}
    F --> I
    G --> I
    H --> I
    I -->|Yes| J["Eviction Engine<br/>removes lowest priority"]
    I -->|No| K["Assemble final<br/>context"]
    J --> L{"Still over<br/>budget?"}
    L -->|Yes| M["Summarize overflow<br/>items"]
    L -->|No| K
    M --> K
    K --> N["Output assembled<br/>context + token report"]
```

---

## Eviction Pipeline

When the assembled context exceeds the token budget, the eviction engine runs:

```mermaid
flowchart LR
    subgraph Strategies["Eviction Strategies"]
        LRU["LRU — Least Recently Used"]
        LFU["LFU — Least Frequently Used"]
        Priority["Priority-Based"]
        Summary["Summary-Based"]
        TokenAware["Token-Aware"]
        Hybrid["Hybrid"]
    end

    subgraph Process["Eviction Process"]
        Score["Score all evictable items"]
        Sort["Sort by eviction score (ascending)"]
        Select["Select items to evict"]
        Compact["Optionally summarize before eviction"]
        Free["Free token budget"]
    end

    Strategies --> Score --> Sort --> Select --> Compact --> Free
```

The **Hybrid** strategy combines age penalty, idle penalty, access frequency, and
priority into a composite eviction score:

```
eviction_score = priority + age_penalty + idle_penalty - freq_bonus
```

Items with `pinned=True` are never evicted.

---

## Memory Tier Architecture

```mermaid
flowchart TB
    subgraph Working["Working Memory"]
        WM["Current conversation state,<br/>active tool outputs,<br/>short-lived scratch"]
        WMCapacity["Capacity: ~50 items"]
    end

    subgraph Episodic["Episodic Memory"]
        EM["Past interactions,<br/>task completions,<br/>session events"]
        EMCapacity["Capacity: ~10K items"]
    end

    subgraph Semantic["Semantic Memory"]
        SM["Learned facts,<br/>user preferences,<br/>domain knowledge"]
        SMCapacity["Capacity: ~50K items"]
    end

    subgraph Procedural["Procedural Memory"]
        PM["How-to sequences,<br/>workflows,<br/>tool usage patterns"]
        PMCapacity["Capacity: ~5K items"]
    end

    WM -->|"Consolidation<br/>(every N turns)"| EM
    EM -->|"Pattern extraction<br/>(batch)"| SM
    EM -->|"Sequence extraction<br/>(batch)"| PM
    SM -->|"Relevance decay<br/>(periodic)"| SM

    subgraph Consolidator["Consolidation Engine"]
        CM["Promotes high-frequency<br/>working → episodic"]
        CS["Extracts semantic facts<br/>from episodic clusters"]
        CP["Identifies procedural<br/>patterns from sequences"]
        CR["Decays low-access<br/>entries across tiers"]
    end

    WM --> CM
    EM --> CS
    EM --> CP
    SM --> CR
```

---

## RAG Pipeline Integration

```mermaid
flowchart TD
    Query["User Query"] --> Plan["Query Planner"]
    Plan -->|"Embed query"| Embed["Embed Query<br/>(same model as docs)"]
    Plan -->|"Extract keywords"| KW["Keyword Extraction"]

    Embed --> Semantic["Semantic Search<br/>(vector similarity)"]
    KW --> Keyword["Keyword Search<br/>(BM25 / TF-IDF)"]

    Semantic --> Combine["Result Merging<br/>(weighted scores)"]
    Keyword --> Combine

    Combine --> Filter["Metadata Filter<br/>(date, source, type)"]
    Filter --> Dedup["Cross-source<br/>Deduplication"]
    Dedup --> Rerank["Cross-encoder Reranker"]
    Rerank --> Select["Top-K Selection"]
    Select --> Format["Context Formatting"]
```

---

## Module Dependencies

```mermaid
graph TD
    manager["manager.py<br/>ContextWindowManager"]
    assembly["assembly.py<br/>ContextAssembler"]
    eviction["eviction.py<br/>EvictionEngine"]
    optimizer["context_optimizer.py<br/>ContextOptimizer"]
    conv_mgr["conversation_manager.py<br/>ConversationManager"]
    multi_ret["multi_source_retriever.py<br/>MultiSourceRetriever"]
    inj["knowledge_injector.py<br/>KnowledgeInjector"]

    pipeline["rag/pipeline.py"]
    chunker["rag/chunker.py"]
    embedder["rag/embedder.py"]
    retriever["rag/retriever.py"]
    reranker["rag/reranker.py"]

    mem_store["memory/store.py"]
    mem_vector["memory/vector.py"]
    mem_consolidation["memory/consolidation.py"]
    mem_sqlite["memory/sqlite_backend.py"]

    conv_sum["summarizer/conversation.py"]
    doc_sum["summarizer/document.py"]

    manager --> assembly
    manager --> eviction
    manager --> optimizer
    manager --> conv_mgr
    manager --> multi_ret
    manager --> inj
    multi_ret --> retriever
    multi_ret --> embedder
    pipeline --> chunker
    pipeline --> embedder
    pipeline --> retriever
    pipeline --> reranker
    conv_mgr --> conv_sum
    optimizer --> assembly
    inj --> mem_store
    mem_store --> mem_vector
    mem_store --> mem_sqlite
    mem_consolidation --> mem_store
```

---

## Configuration Hierarchy

```mermaid
flowchart TD
    Global["Global Config<br/>context_config.yaml"] --> Manager["Manager Config<br/>token limits, budgets"]
    Global --> RAG["RAG Config<br/>chunk sizes, embedding model"]
    Global --> Memory["Memory Config<br/>tier sizes, TTLs"]
    Global --> Summarizer["Summarizer Config<br/>strategies, ratios"]
    Global --> Eviction["Eviction Config<br/>strategies, thresholds"]

    Manager --> Assembly["Assembly Config<br/>slots, priorities"]
    RAG --> Chunking["Chunking Config<br/>strategy, overlap"]
    RAG --> Retrieval["Retrieval Config<br/>top_k, thresholds"]
    Memory --> Consolidation["Consolidation Config<br/>promote threshold, decay rate"]
```

---

## Error Handling and Recovery

| Failure Point | Recovery Strategy |
|---|---|
| Embedding service timeout | Fall back to keyword-only retrieval |
| Token count mismatch | Re-estimate with conservative multiplier |
| Eviction leaves critical content out | Pin critical slots, retry eviction |
| Consolidation produces duplicate facts | Dedup with semantic similarity check |
| Retrieval returns zero results | Broaden query, try alternate chunker |
| Context exceeds hard limit | Force truncate low-priority slots |

---

## Performance Characteristics

- **Assembly**: O(n log n) for priority sorting, O(n²) for deduplication (similarity check)
- **Eviction**: O(n) for LRU/LFU, O(n log n) for priority-based, O(n) for token-aware
- **RAG Retrieval**: O(n·d) for brute-force vector search, O(log n) for ANN indices
- **Summarization**: O(n) incremental, O(n log n) importance-based
- **Memory Consolidation**: O(n·k) where k = average cluster size
