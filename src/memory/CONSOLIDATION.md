# Memory Consolidation Guide

## Overview

Memory consolidation is the process of maintaining memory health across all tiers: cleaning expired entries, merging duplicates, promoting high-value knowledge, and optimizing storage. The system supports periodic, on-demand, threshold-based, and hybrid consolidation strategies.

## Consolidation Process Flowchart

```mermaid
flowchart TB
    Start[Consolidation Trigger] --> T{Trigger Type}
    
    T -->|Periodic| PT[Timer Fires - default 300s]
    T -->|On-Demand| OD[manager.consolidate called]
    T -->|Threshold| TH[Entry count exceeds threshold]
    T -->|Hybrid| HY[Periodic + Threshold combined]
    
    PT --> Phase1
    OD --> Phase1
    TH --> Phase1
    HY --> Phase1
    
    subgraph Phase1["Phase 1: Expired Entry Cleanup"]
        P1A[Scan all tiers for expired entries] --> P1B[Remove TTL-expired entries]
        P1B --> P1C[Update access statistics]
    end
    
    Phase1 --> Phase2
    
    subgraph Phase2["Phase 2: Duplicate Detection"]
        P2A[Compute checksums for all entries] --> P2B[Group entries by checksum]
        P2B --> P2C{Duplicate groups found?}
        P2C -->|Yes| P2D[Merge duplicates - keep highest priority]
        P2C -->|No| P2E[Skip merge phase]
    end
    
    Phase2 --> Phase3
    
    subgraph Phase3["Phase 3: Knowledge Promotion"]
        P3A[Scan completed episodes] --> P3B{Has lessons_learned?}
        P3B -->|Yes| P3C[Promote lessons to Semantic memory]
        P3B -->|No| P3D[Skip promotion]
        P3C --> P3E[Store with source=episode:id]
    end
    
    Phase3 --> Phase4
    
    subgraph Phase4["Phase 4: Procedure Optimization"]
        P4A[Analyze execution history] --> P4B{Repeated pattern detected?}
        P4B -->|Yes| P4C[Create/update procedural entry]
        P4B -->|No| P4D[Skip optimization]
    end
    
    Phase4 --> Phase5
    
    subgraph Phase5["Phase 5: Memory Health Check"]
        P5A[Compute hit rates per tier] --> P5B[Calculate storage efficiency]
        P5B --> P5C[Generate optimization recommendations]
        P5C --> P5D[Log consolidation report]
    end
    
    Phase5 --> Done[Consolidation Complete]
```

## Merge Strategies

```mermaid
flowchart LR
    subgraph Input["Duplicate Entries"]
        E1[Entry A - checksum X]
        E2[Entry B - checksum X]
    end
    
    subgraph Strategy["Merge Strategy"]
        S{Select Strategy}
        S -->|Priority| PS[Keep highest priority entry]
        S -->|Recency| RS[Keep most recently updated]
        S -->|Frequency| FS[Keep most accessed]
        S -->|Union| US[Merge all tags + metadata]
    end
    
    subgraph Output["Merged Result"]
        M[Merged Entry]
        M --> MT[Union of tags]
        M --> MM[Merge of metadata]
        M --> MP[Max priority]
        M --> MA[Max access count]
        M --> MV[Increment version]
    end
    
    E1 --> Strategy
    E2 --> Strategy
    PS --> Output
    RS --> Output
    FS --> Output
    US --> Output
    
    style Strategy fill:#fff9c4
```

### Merge Rules Detail

| Source Field | Merge Rule | Example |
|-------------|-----------|---------|
| `priority` | Take maximum | `HIGH(8)` + `NORMAL(5)` → `HIGH(8)` |
| `access_count` | Take maximum | `15` + `8` → `15` |
| `accessed_at` | Take most recent | `2024-01-01` + `2024-01-02` → `2024-01-02` |
| `tags` | Set union | `{a, b}` + `{b, c}` → `{a, b, c}` |
| `metadata` | Dict merge (later wins) | `{x: 1}` + `{x: 2, y: 3}` → `{x: 2, y: 3}` |
| `version` | Increment from max | `v3` + `v5` → `v6` |
| `checksum` | Recompute from merged | Recalculated |

## Promotion Paths

```mermaid
flowchart TB
    subgraph Working["Working Memory"]
        W1[Context Entries]
        W2[Conversation Buffer]
        W3[System Instructions]
    end
    
    subgraph Episodic["Episodic Memory"]
        E1[Active Episodes]
        E2[Completed Episodes]
        E3[Failed Episodes]
    end
    
    subgraph Semantic["Semantic Memory"]
        S1[Facts]
        S2[Knowledge]
        S3[Lessons Learned]
    end
    
    subgraph Procedural["Procedural Memory"]
        P1[Workflows]
        P2[Patterns]
        P3[Optimized Procedures]
    end
    
    W1 -->|on_episode_start| E1
    E1 -->|on_step| E2
    E2 -->|lessons_extracted| S3
    E3 -->|failure_lessons| S3
    S3 -->|pattern_detected| P2
    S1 -->|repeated_query| P1
    
    subgraph PromotionRules["Promotion Rules"]
        R1["Working → Episodic\nWhen agent starts a new episode"]
        R2["Episodic → Semantic\nWhen episode completes with lessons"]
        R3["Semantic → Procedural\nWhen patterns emerge from repeated knowledge"]
    end
    
    R1 -.-> E1
    R2 -.-> S3
    R3 -.-> P2
    
    style Working fill:#e1f5fe
    style Episodic fill:#f3e5f5
    style Semantic fill:#e8f5e9
    style Procedural fill:#fff3e0
```

### Promotion Triggers

| Source Tier | Target Tier | Trigger | Condition |
|------------|------------|---------|-----------|
| Working | Episodic | `start_episode()` called | New episode created |
| Episodic | Semantic | `complete_episode()` with lessons | `lessons_learned` non-empty |
| Episodic | Semantic | `fail_episode()` with lessons | `lessons_learned` non-empty |
| Semantic | Procedural | Pattern detection | Same query hits N times |
| All | Evicted | TTL/capacity exceeded | Eviction strategy fires |

## Memory Health Metrics

```mermaid
flowchart TB
    subgraph Metrics["Health Metrics"]
        H1[Hit Rate - per tier]
        H2[Eviction Count]
        H3[Average Entry Age]
        H4[Storage Utilization]
        H5[Consolidation Frequency]
        H6[Promotion Count]
    end
    
    subgraph Scoring["Health Score Calculation"]
        SC[Score = weighted sum]
        SC --> WF["Hit Rate Weight: 0.3"]
        SC --> WE["Eviction Rate Weight: 0.2"]
        SC --> WA["Age Distribution Weight: 0.2"]
        SC --> WS["Storage Efficiency Weight: 0.15"]
        SC --> WP["Promotion Rate Weight: 0.15"]
    end
    
    subgraph Recommendations["Optimization Recommendations"]
        R1{Hit rate < 0.5?}
        R1 -->|Yes| RA[Reduce max_entries or adjust TTL]
        R1 -->|No| R1B[Healthy]
        
        R2{Eviction rate > 20%?}
        R2 -->|Yes| RB[Increase capacity or adjust strategy]
        R2 -->|No| R2B[Healthy]
        
        R3{Avg age > 7 days?}
        R3 -->|Yes| RC[Enable more aggressive consolidation]
        R3 -->|No| R3B[Healthy]
        
        R4{Storage > 80%?}
        R4 -->|Yes| RD[Increase max_size_bytes or compress]
        R4 -->|No| R4B[Healthy]
    end
    
    H1 --> SC
    H2 --> SC
    H3 --> SC
    H4 --> SC
    H5 --> SC
    H6 --> SC
    
    SC --> R1
    SC --> R2
    SC --> R3
    SC --> R4
```

### Health Score Thresholds

| Metric | Healthy | Warning | Critical |
|--------|---------|---------|----------|
| Hit Rate | > 0.7 | 0.4 - 0.7 | < 0.4 |
| Eviction Rate | < 5% per cycle | 5% - 20% | > 20% |
| Avg Entry Age | < 24h (working) | 24h - 7d | > 7d |
| Storage Utilization | < 60% | 60% - 80% | > 80% |
| Consolidation Lag | < 60s | 60s - 300s | > 300s |
| Promotion Rate | > 0 (active) | 0 (stale) | N/A |

## Consolidation Configuration

### MemoryManagerConfig

```python
from src.memory.manager import MemoryManagerConfig, ConsolidationStrategy

config = MemoryManagerConfig(
    consolidation_strategy=ConsolidationStrategy.HYBRID,
    consolidation_interval_seconds=300.0,   # 5 minutes
    consolidation_threshold=0.8,            # 80% capacity triggers
    enable_auto_promote=True,               # Auto-promote lessons
    promotion_threshold=3,                  # Min access count to promote
    enable_cross_tier_search=True,
    max_search_results=50,
    enable_memory_compression=True,
    compression_threshold_entries=10000,
    enable_memory_persistence=True,
    persistence_path="./data/memory",
    enable_metrics=True,
)
```

### Consolidation Strategy Selection

```mermaid
flowchart TD
    Q1{Deployment Type?}
    Q1 -->|Long-running agent| H[Hybrid - recommended]
    Q1 -->|Short-lived script| OD[On-Demand only]
    Q1 -->|Batch processing| P[Periodic - short interval]
    Q1 -->|Memory-constrained| T[Threshold-based]
    
    H --> HC[Periodic + threshold trigger]
    OD --> ODC[Manual consolidate() calls]
    P --> PC[Timer-based, e.g., every 60s]
    T --> TC[Trigger at 70% capacity]
    
    style H fill:#c8e6c9
    style OD fill:#bbdefb
    style P fill:#d1c4e9
    style T fill:#ffccbc
```

## Best Practices

### 1. Consolidation Frequency

- **Short tasks (< 5 min)**: Use on-demand consolidation at task end
- **Medium tasks (5-60 min)**: Use periodic at 5-minute intervals
- **Long-running agents**: Use hybrid (periodic + threshold)

### 2. Promotion Discipline

- Only promote to semantic when lessons are **actionable** and **generalizable**
- Avoid promoting one-off observations that won't apply to future tasks
- Use `confidence` to weight the reliability of promoted knowledge

### 3. Eviction Strategy Tuning

| Scenario | Recommended Strategy | Rationale |
|----------|---------------------|-----------|
| Chat bots | `TOKEN_AWARE` | Respect LLM context window |
| Research agents | `COMPOSITE` | Balance recency and importance |
| Knowledge bases | `LRU` | Keep recently accessed facts hot |
| Procedure stores | `LFU` | Keep most-used procedures active |

### 4. Monitoring

Track these metrics in production:

```python
stats = manager.get_stats()
# Monitor:
# - working.hit_rate: should stay > 0.6
# - episodic.completed_episodes: growth indicates progress
# - semantic.total_entries: should grow slowly
# - procedural.avg_success_rate: should improve over time
# - manager.total_consolidations: periodic activity
# - manager.total_promotions: knowledge transfer happening
```

### 5. Memory Persistence

Enable persistence for long-running deployments:

```python
config = MemoryManagerConfig(
    enable_memory_persistence=True,
    persistence_path="./data/memory",
)
```

This serializes memory state to disk, allowing recovery after restarts. Consolidation includes persistence flushing.
