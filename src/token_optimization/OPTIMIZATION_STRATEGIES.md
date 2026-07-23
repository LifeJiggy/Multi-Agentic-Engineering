# Optimization Strategies

## Overview

The token optimization module employs multiple complementary strategies to reduce token usage, lower costs, and maintain response quality. Each strategy targets a different phase of the request lifecycle and can be composed together for maximum savings.

## Strategy Taxonomy

```mermaid
flowchart TD
    A[Token Optimization] --> B[Compression Strategies]
    A --> C[Caching Strategies]
    A --> D[Budget Strategies]
    A --> E[Routing Strategies]
    A --> F[Deduplication Strategies]
    
    B --> B1[Summarization]
    B --> B2[Sliding Window]
    B --> B3[Importance-Based]
    B --> B4[Hybrid]
    B --> B5[Adaptive]
    
    C --> C1[Exact Match]
    C --> C2[Semantic Similarity]
    C --> C3[Response Dedup]
    
    D --> D1[Per-Request Limits]
    D --> D2[Per-Session Limits]
    D --> D3[Cost Ceilings]
    D --> D4[Alert Thresholds]
    
    E --> E1[Task-Based Routing]
    E --> E2[Cost-Based Routing]
    E --> E3[Quality-Tier Routing]
    
    F --> F1[Hash-Based Exact Dedup]
    F --> F2[Semantic Near-Dedup]
    F --> F3[Response Clustering]

    style A fill:#1565C0,color:#fff
    style B fill:#42A5F5,color:#fff
    style C fill:#66BB6A,color:#fff
    style D fill:#FFA726,color:#fff
    style E fill:#AB47BC,color:#fff
    style F fill:#EF5350,color:#fff
```

## 1. Compression Strategies

### Summarization (Extractive)

Extractive summarization scores sentences by TF-IDF-like keyword frequency and retains the highest-scoring sentences.

```mermaid
flowchart TD
    A[Input Text] --> B[Split into Sentences]
    B --> C[Tokenize Each Sentence]
    C --> D[Compute Word Frequencies]
    D --> E[Calculate TF-IDF Scores]
    E --> F[Add Position Bonus]
    F --> G[Rank Sentences]
    G --> H{Target Count}
    H -->|Keep Top N| I[Selected Sentences]
    I --> J[Joined Summary]

    style A fill:#E3F2FD
    style J fill:#E8F5E9
```

**When to use**: Long-form content where key information is distributed across sentences. Preserves factual content better than truncation.

### Sliding Window

Keeps the most recent N tokens from a conversation, discarding older context.

```mermaid
flowchart LR
    A[Full Conversation<br/>10000 tokens] --> B[Window Size<br/>4000 tokens]
    B --> C[Keep Last 4000]
    C --> D[Result<br/>4000 tokens]
    
    A -->|Discard| E[Older Context<br/>6000 tokens]

    style A fill:#FFCDD2
    style C fill:#C8E6C9
    style E fill:#FFCDD2
```

**When to use**: Multi-turn conversations where recent context matters most. Quick and predictable compression.

### Importance-Based

Scores sentences by keyword density, structural signals (headers, lists), and length. Retains the most "important" sentences.

```mermaid
flowchart TD
    A[Input Text] --> B[Split Sentences]
    B --> C[For Each Sentence]
    C --> D[Keyword Density Score]
    C --> E[Length Score]
    C --> F[Structure Score<br/>headers, lists, colons]
    D --> G[Combined Score]
    E --> G
    F --> G
    G --> H[Rank by Score]
    H --> I[Keep Top N by Score]
    I --> J[Ordered Result]

    style A fill:#E3F2FD
    style D fill:#FFF9C4
    style F fill:#FFF9C4
    style J fill:#E8F5E9
```

**When to use**: Content with clear informational hierarchy. Preserves technical requirements, action items, and key findings.

### Hybrid Compression

Combines sliding window with importance-based selection for robust compression.

```mermaid
flowchart TD
    A[Input Text] --> B[Sliding Window<br/>Keep recent tokens]
    B --> C{Within Budget?}
    C -->|Yes| D[Done - Return]
    C -->|No| E[Importance Scoring<br/>on windowed text]
    E --> F[Select Top Sentences]
    F --> G[Result]

    style A fill:#E3F2FD
    style B fill:#BBDEFB
    style E fill:#FFF9C4
    style G fill:#E8F5E9
```

**When to use**: Default strategy for most scenarios. Provides the best balance of speed and quality.

### Adaptive Compression

Adjusts compression aggressiveness based on content importance and context availability.

```mermaid
flowchart TD
    A[Input Text + Context] --> B[Assess Content Importance]
    B --> C{Importance Score}
    C -->|High > 0.8| D[Minimal Compression<br/>Ratio 0.9]
    C -->|Medium 0.4-0.8| E[Moderate Compression<br/>Ratio 0.6]
    C -->|Low < 0.4| F[Aggressive Compression<br/>Ratio 0.3]
    D --> G[Quality Check]
    E --> G
    F --> G
    G -->|Pass| H[Return Compressed]
    G -->|Fail| I[Increase Ratio<br/>Retry]

    style D fill:#C8E6C9
    style E fill:#FFF9C4
    style F fill:#FFCDD2
    style H fill:#E8F5E9
```

## Before/After: Token Usage

### Example: Summarization

```mermaid
flowchart LR
    subgraph Before
        direction TB
        A1["The system requires a comprehensive analysis of the<br/>performance metrics. The database queries must be<br/>optimized for the new schema. The caching layer needs<br/>to be validated. The API endpoints should be tested<br/>thoroughly. The deployment pipeline is ready."<br/>Tokens: ~95]
    end
    
    subgraph After
        direction TB
        A2["System requires comprehensive performance analysis.<br/>Database queries must be optimized for new schema.<br/>Caching layer needs validation."<br/>Tokens: ~42]
    end
    
    Before -->|55% reduction| After

    style Before fill:#FFCDD2
    style After fill:#C8E6C9
```

### Example: Sliding Window on Conversation

```mermaid
flowchart LR
    subgraph Before
        direction TB
        B1["[Turn 1] ... 2000 tokens<br/>[Turn 2] ... 1500 tokens<br/>[Turn 3] ... 1800 tokens<br/>[Turn 4] ... 1200 tokens<br/>[Turn 5] ... 1500 tokens<br/>Total: 8000 tokens"]
    end
    
    subgraph After
        direction TB
        B2["[Turn 4] ... 1200 tokens<br/>[Turn 5] ... 1500 tokens<br/>Total: 2700 tokens"]
    end
    
    Before -->|66% reduction| After

    style Before fill:#FFCDD2
    style After fill:#C8E6C9
```

### Example: Few-Shot Optimization

```mermaid
flowchart LR
    subgraph Before
        direction TB
        C1["Instruction: 500 tokens<br/>Example 1: 200 tokens<br/>Example 2: 180 tokens<br/>Example 3: 220 tokens<br/>Example 4: 190 tokens<br/>Example 5: 210 tokens<br/>Total: 1500 tokens"]
    end
    
    subgraph After
        direction TB
        C2["Instruction: 500 tokens<br/>Example 1: 200 tokens (most relevant)<br/>Example 3: 220 tokens (diverse)<br/>Example 5: 210 tokens (diverse)<br/>Total: 1130 tokens"]
    end
    
    Before -->|25% reduction| After

    style Before fill:#FFCDD2
    style After fill:#C8E6C9
```

## 2. Caching Strategies

```mermaid
flowchart TD
    A[Incoming Query] --> B{Exact Match<br/>in Cache?}
    B -->|Hit| C[Return Cached<br/>0 tokens consumed]
    B -->|Miss| D{Semantic Match<br/>in Cache?}
    D -->|Hit| E[Return Semantic Match<br/>0 tokens consumed<br/>Promote to Exact]
    D -->|Miss| F[Process via LLM<br/>Full token cost]
    F --> G[Store in Both Caches]
    G --> H[Return Response]

    style C fill:#4CAF50,color:#fff
    style E fill:#2196F3,color:#fff
    style F fill:#f44336,color:#fff
```

### Cache Hit Rate Impact

| Hit Rate | Token Savings | Cost Impact |
|----------|--------------|-------------|
| 0% | None | Full cost |
| 25% | ~25% fewer API calls | ~25% cost reduction |
| 50% | ~50% fewer API calls | ~50% cost reduction |
| 75% | ~75% fewer API calls | ~75% cost reduction |
| 90%+ | Near-zero marginal cost | Minimal ongoing cost |

## 3. Budget Strategies

```mermaid
flowchart TD
    A[Request Arrives] --> B[Pre-flight Budget Check]
    B --> C{Estimated Cost<br/>vs Remaining Budget}
    C -->|Fits| D[Proceed with Request]
    C -->|Tight| E[Alert at Threshold]
    C -->|Exceeds| F{Enforcement Mode}
    
    F -->|WARN| G[Log Warning<br/>Proceed Anyway]
    F -->|SOFT_ABORT| H[Flag Abort<br/>Use Cached/Fallback]
    F -->|HARD_ABORT| I[Raise Exception<br/>Request Denied]
    
    E --> J{Above 50%?}
    J -->|Yes| K[INFO Alert]
    J -->|No| L[Continue]
    E --> M{Above 75%?}
    M -->|Yes| N[WARNING Alert]
    E --> O{Above 90%?}
    O -->|Yes| P[CRITICAL Alert]

    style D fill:#4CAF50,color:#fff
    style G fill:#FFC107
    style H fill:#FF9800
    style I fill:#f44336,color:#fff
```

## 4. Model Routing Strategy

```mermaid
flowchart TD
    A[Task Analysis] --> B{Complexity Score}
    B -->|< 0.3 Simple| C[Budget Tier<br/>gpt-4o-mini, haiku-3.5<br/>$0.00015-0.001/1k]
    B -->|0.3-0.7 Medium| D[Standard Tier<br/>gpt-4o, sonnet-3.5<br/>$0.003-0.015/1k]
    B -->|> 0.7 Complex| E[Premium Tier<br/>gpt-4-turbo, opus<br/>$0.015-0.075/1k]
    
    C --> F[Quality Check]
    D --> F
    E --> F
    
    F -->|Meets Quality| G[Return Response]
    F -->|Below Threshold| H[Upgrade Model]
    H --> D

    style C fill:#C8E6C9
    style D fill:#FFF9C4
    style E fill:#FFCDD2
```

## Strategy Selection Decision Tree

```mermaid
flowchart TD
    START[Select Strategy] --> Q1{Input Type?}
    
    Q1 -->|Single Text| Q2{Text Length?}
    Q1 -->|Conversation| Q3{Token Budget?}
    Q1 -->|Batch| Q4[Batch Optimization]
    
    Q2 -->|< 1000 tokens| Q5[No Compression Needed]
    Q2 -->|1000-5000 tokens| Q6{Content Type?}
    Q2 -->|> 5000 tokens| Q7[Summarize + Compress]
    
    Q6 -->|Technical/Code| Q8[Importance-Based]
    Q6 -->|Narrative/Chat| Q9[Sliding Window]
    Q6 -->|Mixed| Q10[Hybrid]
    
    Q3 -->|Generous > 50% free| Q11[Minimal Compression]
    Q3 -->|Moderate 20-50% free| Q12[Hybrid Compression]
    Q3 -->|Tight < 20% free| Q13[Aggressive Compression]
    Q3 -->|Exhausted| Q14[Truncate + Cache Lookup]
    
    Q4 --> Q15[Per-Item Optimization]

    style START fill:#1565C0,color:#fff
    style Q5 fill:#4CAF50,color:#fff
    style Q14 fill:#f44336,color:#fff
```

## Combining Strategies for Maximum Savings

The following diagram shows how multiple strategies stack to achieve cumulative savings.

```mermaid
flowchart LR
    subgraph Baseline
        A[100% Token Cost]
    end
    
    subgraph Step1
        B[Prompt Optimization<br/>-15%]
    end
    
    subgraph Step2
        C[Cache Hits<br/>-30%]
    end
    
    subgraph Step3
        D[Model Routing<br/>-20%]
    end
    
    subgraph Step4
        E[Compression<br/>-25%]
    end
    
    subgraph Step5
        F[Response Dedup<br/>-10%]
    end
    
    A --> B
    B --> C
    C --> D
    D --> E
    E --> F
    
    F --> G[Final: ~20% of Original Cost]

    style A fill:#f44336,color:#fff
    style G fill:#4CAF50,color:#fff
```

### Cumulative Savings Table

| Strategy Applied | Cumulative Savings | Remaining Cost |
|-----------------|-------------------|----------------|
| Baseline | 0% | 100% |
| + Prompt Optimization | 15% | 85% |
| + Cache Hits | 45% | 55% |
| + Model Routing | 56% | 44% |
| + Compression | 67% | 33% |
| + Response Dedup | 70% | 30% |

## Quality Preservation

All compression strategies include quality gates to ensure compressed output remains useful:

```mermaid
flowchart TD
    A[Compressed Output] --> B[Quality Metrics]
    B --> C[Information Density Check]
    B --> D[Coherence Check]
    B --> E[Keyword Preservation Check]
    
    C --> F{All Checks Pass?}
    D --> F
    E --> F
    
    F -->|Yes| G[Accept Compression]
    F -->|No| H[Increase Token Budget<br/>by 10%]
    H --> I[Re-compress with<br/>Higher Budget]
    I --> B

    style G fill:#4CAF50,color:#fff
    style H fill:#FF9800
```

## Performance Benchmarks

| Strategy | Latency (p95) | Memory | Token Reduction |
|----------|--------------|--------|-----------------|
| Summarization | ~15ms | O(n) | 30-60% |
| Sliding Window | ~1ms | O(1) | 40-80% |
| Importance-Based | ~10ms | O(n) | 25-50% |
| Hybrid | ~18ms | O(n) | 35-65% |
| Adaptive | ~20ms | O(n) | 20-70% |
| Exact Cache Hit | < 1ms | O(k) | 100% |
| Semantic Cache Hit | ~5ms | O(k) | 100% |
