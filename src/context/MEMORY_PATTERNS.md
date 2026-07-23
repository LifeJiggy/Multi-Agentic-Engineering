# Memory Patterns Guide

## Memory Tier Architecture

```mermaid
flowchart TB
    subgraph WorkingMemory["Working Memory (Hot Tier)"]
        WM["Active conversation context<br/>Tool outputs in progress<br/>Scratch calculations<br/>Temporary state"]
        WMCap["Capacity: ~50 entries<br/>TTL: 10-30 minutes<br/>Access: O(1)"]
    end

    subgraph ShortTerm["Short-Term Memory (Warm Tier)"]
        STM["Recent session summaries<br/>Task progress notes<br/>User preference signals"]
        STMCap["Capacity: ~500 entries<br/>TTL: 1-24 hours<br/>Access: O(log n)"]
    end

    subgraph Episodic["Episodic Memory (Cool Tier)"]
        EM["Past interactions<br/>Task completions<br/>Error patterns<br/>Decision history"]
        EMCap["Capacity: ~10K entries<br/>TTL: Days-weeks<br/>Access: O(log n)"]
    end

    subgraph Semantic["Semantic Memory (Cold Tier)"]
        SM["Learned facts<br/>User preferences<br/>Domain knowledge<br/>API schemas"]
        SMCap["Capacity: ~50K entries<br/>TTL: Permanent (decayed)<br/>Access: O(log n)"]
    end

    subgraph Procedural["Procedural Memory (Cold Tier)"]
        PM["How-to sequences<br/>Workflow templates<br/>Tool usage patterns<br/>Troubleshooting playbooks"]
        PMCap["Capacity: ~5K entries<br/>TTL: Permanent<br/>Access: O(log n)"]
    end

    WorkingMemory -->|"Promote<br/>(every N turns)"| ShortTerm
    ShortTerm -->|"Consolidate<br/>(batch job)"| Episodic
    Episodic -->|"Extract patterns<br/>(batch job)"| Semantic
    Episodic -->|"Extract sequences<br/>(batch job)"| Procedural

    Semantic -->|"Decay<br/>(periodic)"| Semantic
    Episodic -->|"Decay<br/>(periodic)"| Episodic
```

---

## Consolidation Flow

```mermaid
flowchart TD
    Trigger{"Consolidation<br/>trigger?"}
    
    subgraph WorkingToShort["Working → Short-Term"]
        WMEntries["Working memory entries<br/>(older than N turns)"]
        Summarize["Summarize by topic<br/>cluster"]
        Promote["Promote summaries<br/>to short-term"]
        WMEntries --> Summarize --> Promote
    end

    subgraph ShortToEpisodic["Short-Term → Episodic"]
        STE["Short-term entries<br/>(older than TTL)"]
        Cluster["Cluster by session<br/>and topic"]
        Extract["Extract key events<br/>and decisions"]
        Compress["Compress clusters<br/>into episodes"]
        STE --> Cluster --> Extract --> Compress
    end

    subgraph EpisodicToSemantic["Episodic → Semantic"]
        EE["Episodic entries<br/>(high frequency patterns)"]
        Pattern["Pattern extraction<br/>(frequent items)"]
        FactGen["Generate declarative<br/>facts from patterns"]
        Validate["Validate against<br/>existing semantic memory"]
        EE --> Pattern --> FactGen --> Validate
    end

    subgraph EpisodicToProcedural["Episodic → Procedural"]
        EEP["Episodic entries<br/>(sequential patterns)"]
        SeqExtract["Extract ordered<br/>action sequences"]
        Template["Generate reusable<br/>procedure templates"]
        EEP --> SeqExtract --> Template
    end

    subgraph Decay["Decay Process"]
        Score["Score all entries by<br/>access recency × frequency"]
        Threshold{"Below<br/>threshold?"}
        Evict["Evict or compress<br/>low-score entries"]
        Score --> Threshold
        Threshold -->|Yes| Evict
        Threshold -->|No| Keep["Keep entry"]
    end

    Trigger -->|Working → Short| WorkingToShort
    Trigger -->|Short → Episodic| ShortToEpisodic
    Trigger -->|Episodic → Semantic| EpisodicToSemantic
    Trigger -->|Episodic → Procedural| EpisodicToProcedural
    Trigger -->|Periodic| Decay
```

---

## Usage Patterns by Tier

### Working Memory

```mermaid
flowchart LR
    subgraph Patterns["Working Memory Patterns"]
        scratch["Scratch Pad<br/>temporary calculations"]
        buffer["Input Buffer<br/>pending tool outputs"]
        focus["Focus Stack<br/>current task state"]
        cache["Query Cache<br/>recent retrieval results"]
    end

    subgraph Lifecycle["Lifecycle"]
        create["Create on<br/>new interaction"]
        update["Update on<br/>each turn"]
        promote["Promote on<br/>consolidation trigger"]
        discard["Discard on<br/>session end"]
    end

    Patterns --> Lifecycle
```

**Typical usage**:
- Store the current query and its partial processing state
- Cache tool outputs until the next turn uses them
- Hold scratch calculations during multi-step reasoning
- Buffer incoming data from streaming responses

### Short-Term Memory

```mermaid
flowchart LR
    subgraph Patterns["Short-Term Patterns"]
        session["Session Summary<br/>compressed session state"]
        prefs["Detected Preferences<br/>inferred from behavior"]
        progress["Task Progress<br/>completed sub-steps"]
        errors["Recent Errors<br/>last few failures"]
    end

    subgraph Retrieval["Retrieval"]
        turn["By recent turn"]
        topic["By topic"]
        task["By task ID"]
    end

    Patterns --> Retrieval
```

**Typical usage**:
- Summarized form of the last 2-3 conversation turns
- Detected user preferences (e.g., "prefers concise answers")
- Progress on the current multi-step task
- Recent error messages for retry logic

### Episodic Memory

```mermaid
flowchart LR
    subgraph Patterns["Episodic Patterns"]
        interaction["Interaction Records<br/>full turn history"]
        decision["Decision Points<br/>chosen options and reasons"]
        outcome["Task Outcomes<br/>success/failure + context"]
        feedback["User Feedback<br/>corrections and preferences"]
    end

    subgraph Retrieval["Retrieval"]
        semantic["Semantic Search<br/>(embedding similarity)"]
        temporal["Temporal Search<br/>(date range)"]
        contextual["Contextual Search<br/>(related episodes)"]
    end

    Patterns --> Retrieval
```

**Typical usage**:
- "Last time the user asked about X, we discussed Y and concluded Z"
- "This task failed before because of W — try V instead"
- "User corrected this error pattern twice — always apply fix F"

### Semantic Memory

```mermaid
flowchart LR
    subgraph Patterns["Semantic Patterns"]
        facts["Learned Facts<br/>domain knowledge"]
        prefs["User Preferences<br/>confirmed settings"]
        schemas["API Schemas<br/>endpoint structures"]
        rules["Business Rules<br/>domain constraints"]
    end

    subgraph Retrieval["Retrieval"]
        key["By key/label"]
        semantic_search["By semantic<br/>similarity"]
        tag["By tags"]
    end

    Patterns --> Retrieval
```

**Typical usage**:
- "The user's project uses Python 3.12 with uv, ruff, and pyright"
- "This API returns paginated results with cursor-based navigation"
- "The codebase follows Google style docstrings"

### Procedural Memory

```mermaid
flowchart LR
    subgraph Patterns["Procedural Patterns"]
        workflows["Workflow Templates<br/>step sequences"]
        troubleshoot["Troubleshooting<br/>diagnostic trees"]
        tool_usage["Tool Usage Patterns<br/>effective tool combos"]
        conventions["Code Conventions<br/>project-specific rules"]
    end

    subgraph Retrieval["Retrieval"]
        trigger_match["Trigger Keyword<br/>match"]
        context_match["Context Pattern<br/>match"]
        goal_match["Goal-based<br/>match"]
    end

    Patterns --> Retrieval
```

**Typical usage**:
- "When debugging type errors: (1) check imports, (2) run pyright, (3) inspect stubs"
- "When the user says 'deploy': build → test → lint → tag → push"
- "For this project: always use `uv run` not `python` directly"

---

## Cross-Tier Search

```mermaid
flowchart TD
    Query["Search Query"] --> Plan["Search Plan<br/>(which tiers to query)"]

    Plan --> WM["Working Memory<br/>O(1) key lookup"]
    Plan --> STM["Short-Term Memory<br/>O(log n) index scan"]
    Plan --> EM["Episodic Memory<br/>semantic + temporal search"]
    Plan --> SM["Semantic Memory<br/>key + semantic search"]
    Plan --> PM["Procedural Memory<br/>trigger + context search"]

    WM --> Merge["Result Merging<br/>(weighted by tier priority)"]
    STM --> Merge
    EM --> Merge
    SM --> Merge
    PM --> Merge

    Merge --> Rank["Rank by<br/>relevance × recency × tier"]
    Rank --> Dedup["Deduplicate<br/>cross-tier duplicates"]
    Dedup --> Output["Ranked results<br/>with tier annotations"]
```

**Tier priority in search** (higher = more recent/relevant):
| Tier | Base Priority | Recency Weight | Frequency Weight |
|------|--------------|----------------|------------------|
| Working | 1.0 | 0.5 | 0.1 |
| Short-Term | 0.8 | 0.3 | 0.2 |
| Episodic | 0.6 | 0.2 | 0.3 |
| Semantic | 0.5 | 0.1 | 0.4 |
| Procedural | 0.5 | 0.0 | 0.5 |

---

## Memory Entry Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Created: New interaction

    Created --> Active: Added to<br/>working memory
    Active --> Promoted: Consolidation<br/>trigger
    Active --> Discarded: Session end<br/>or low priority

    Promoted --> Summarized: Summarization<br/>step
    Summarized --> Stored: Stored in<br/>short-term/episodic

    Stored --> FrequentlyAccessed: High access<br/>rate
    Stored --> RarelyAccessed: Low access<br/>rate
    FrequentlyAccessed --> Strengthened: Access count<br/>increases
    Strengthened --> FrequentlyAccessed: Continued<br/>access

    RarelyAccessed --> Decaying: Access score<br/>drops below threshold
    Decaying --> Evicted: Below minimum<br/>threshold
    Decaying --> Compressed: Summarized to<br/>save space

    FrequentlyAccessed --> Extracted: Pattern<br/>extraction
    Extracted --> SemanticFact: Stored as<br/>declarative fact
    Extracted --> ProceduralTemplate: Stored as<br/>procedure template

    Evicted --> [*]
    Compressed --> Stored
    SemanticFact --> [*]
    ProceduralTemplate --> [*]
    Discarded --> [*]
```

---

## Decay and Forgetting

```mermaid
flowchart TD
    Entry["Memory Entry"] --> CalcScore["Calculate retention score"]
    
    CalcScore --> Components["Score Components"]
    Components --> Recency["Recency: 1 / (1 + age_hours × decay_rate)"]
    Components --> Frequency["Frequency: log(1 + access_count)"]
    Components --> Relevance["Relevance: relevance_score × 1.0"]
    Components --> Importance["Importance: priority × 1.5"]

    Recency --> Combine["Combined Score<br/>= α·recency + β·frequency + γ·relevance + δ·importance"]
    Frequency --> Combine
    Relevance --> Combine
    Importance --> Combine

    Combine --> Threshold{"score <<br/>minimum_threshold?"}
    Threshold -->|Yes| Action{"Action?"}
    Threshold -->|No| Keep["Keep entry"]

    Action -->|Compress| Compress["Summarize to<br/>reduce size"]
    Action -->|Evict| Evict["Remove from<br/>memory"]
    Action -->|Demote| Demote["Move to<br/>lower tier"]

    Compress --> StoreBack["Store compressed<br/>version"]
```

**Decay rates by tier**:
- Working: fast (λ=0.1) — entries expire in minutes
- Short-Term: medium (λ=0.01) — entries last hours
- Episodic: slow (λ=0.001) — entries last days
- Semantic: very slow (λ=0.0001) — entries last indefinitely (decayed)

---

## Memory Consolidation Patterns

### Topic-Based Clustering

```mermaid
flowchart TD
    Entries["Raw working memory entries"] --> Embed["Embed each entry"]
    Embed --> Cluster["DBSCAN / HDBSCAN<br/>clustering"]
    Cluster --> Topic1["Cluster: Python<br/>(3 entries)"]
    Cluster --> Topic2["Cluster: RAG<br/>(2 entries)"]
    Cluster --> Topic3["Cluster: Testing<br/>(4 entries)"]
    Topic1 --> Summarize1["Summarize: 'Discussed<br/>Python async patterns,<br/>decorator syntax, and<br/>type hints'"]
    Topic2 --> Summarize2["Summarize: 'Explored RAG<br/>pipeline design and<br/>chunking strategies'"]
    Topic3 --> Summarize3["Summarize: 'Reviewed testing<br/>approaches: pytest,<br/>mocking, fixtures'"]
```

### Importance-Based Selection

```mermaid
flowchart LR
    Entry["Entry"] --> Score["Score = priority × relevance × (1 + access_count)"]
    Score --> Gate{"score >= threshold?"}
    Gate -->|Yes| Promote["Promote to<br/>next tier"]
    Gate -->|No| Stay["Stay in current tier<br/>(may decay)"]
```

### Sequential Pattern Extraction

```mermaid
flowchart TD
    Seq["Sequential entries<br/>(ordered by timestamp)"] --> Identify["Identify repeated<br/>action sequences"]
    Identify --> Pattern1["Pattern: create → lint → test → commit"]
    Identify --> Pattern2["Pattern: search → read → edit → verify"]
    Pattern1 --> Template1["Template: 'Standard development<br/>workflow: $1 → $2 → $3 → $4'"]
    Pattern2 --> Template2["Template: 'Edit workflow:<br/>search for $1, read context,<br/>edit, verify change'"]
    Template1 --> Store["Store in procedural memory"]
    Template2 --> Store
```

---

## Cross-Tier Association Links

```mermaid
flowchart LR
    subgraph Working["Working Memory"]
        W1["Current query about<br/>async patterns"]
        W2["Tool output: Python docs"]
    end

    subgraph Episodic["Episodic Memory"]
        E1["Session: 'Discussed async<br/>patterns on July 15'"]
        E2["Session: 'Debugged event<br/>loop issue on July 10'"]
    end

    subgraph Semantic["Semantic Memory"]
        S1["Fact: User prefers<br/>asyncio over threading"]
        S2["Fact: Project uses<br/>Python 3.12"]
    end

    subgraph Procedural["Procedural Memory"]
        P1["Template: Debug async code<br/>→ check event loop → ..."]
    end

    W1 -->|"related_to"| E1
    W1 -->|"related_to"| E2
    E1 -->|"implies"| S1
    E2 -->|"verified_by"| S2
    E2 -->|"triggers"| P1
    S1 -->|"context_for"| W1
```

---

## Usage Pattern Decision Matrix

| Scenario | Primary Tier | Secondary Tier | Action |
|----------|-------------|----------------|--------|
| New user message | Working | Short-Term | Create entry, check recent context |
| Multi-turn response | Working | Working | Update current state |
| Session end | Working → Short-Term | — | Summarize and promote |
| New session start | Short-Term | Episodic | Load relevant summaries |
| Recurring question | Episodic | Semantic | Recall past answers |
| Learned user preference | Semantic | — | Store as fact |
| Repeated task sequence | Procedural | — | Extract as template |
| Context overflow | Working | — | Evict lowest priority |
| Error retry | Episodic | Procedural | Recall past error + fix |
| Cross-session continuity | Episodic | Semantic | Load relevant episodes |

---

## Storage Backend Options

```mermaid
flowchart TD
    subgraph InMemory["In-Memory Backend"]
        Dict["Python dict / OrderedDict"]
        Fast["O(1) access"]
        Volatile["Lost on restart"]
    end

    subgraph SQLite["SQLite Backend"]
        File["File-based storage"]
        Indexed["Indexed columns"]
        Durable["Persists across sessions"]
    end

    subgraph Vector["Vector Store Backend"]
        Embed["Embedding-based storage"]
        Semantic["Semantic similarity search"]
        Scalable["Handles large volumes"]
    end

    subgraph Hybrid["Hybrid Backend"]
        Hot["In-Memory for working"]
        Warm["SQLite for short-term/episodic"]
        Cold["Vector store for semantic/procedural"]
        Router["Tier-aware router"]
    end

    Dict -->|"Working Memory"| Hot
    SQLite -->|"Short-Term + Episodic"| Warm
    Embed -->|"Semantic + Procedural"| Cold
    Router --> Hot
    Router --> Warm
    Router --> Cold
```
