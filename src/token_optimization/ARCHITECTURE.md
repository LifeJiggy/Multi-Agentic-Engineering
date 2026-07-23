# Token Optimization Architecture

## Overview

The token optimization module provides a comprehensive pipeline for tracking, reducing, caching, budgeting, and optimizing token usage across multi-model LLM interactions. It is designed as a modular subsystem where each component operates independently but composes into a unified cost-optimization pipeline.

## Component Architecture

### Core Components

| Component | Module | Responsibility |
|-----------|--------|----------------|
| **ModelTokenizer** | `counter.py` | Model-aware token counting, tokenization history, batch counting |
| **TextCompressor** | `compressor.py` | Multi-strategy text compression (summarize, sliding window, importance, hybrid) |
| **ResponseCache** | `cache.py` | Two-layer cache (exact + semantic) with TTL and LRU eviction |
| **BudgetTracker** | `budget.py` | Per-request/session budget enforcement with alert thresholds |
| **ModelCostEstimator** | `estimator.py` | Per-model pricing, cost estimation, comparison, and recommendations |
| **PromptOptimizer** | `optimizer.py` | Token-saving rewrites, redundancy removal, efficiency scoring |
| **SemanticDedup** | `deduplication.py` | Response deduplication (semantic + hash-based) |
| **TokenProfiler** | `token_profiler.py` | Detailed token usage profiling and bottleneck identification |
| **AdaptiveCompressor** | `adaptive_compression.py` | Context-aware adaptive compression with quality preservation |
| **CostOptimizer** | `cost_optimizer.py` | Model/task routing, budget allocation, cost forecasting |

### Class Diagram

```mermaid
classDiagram
    class ModelTokenizer {
        +count_tokens(text, model) TokenCount
        +count_tokens_batch(texts, model) BatchTokenCount
        +count_message_tokens(messages, model) int
        +context_window(model) int
        +get_stats(model) TokenStats
        +register_model(model_id, family, ctx)
        -_encoding_cache: Dict
        -_model_family_map: Dict
        -_context_window_map: Dict
    }

    class TextCompressor {
        +compress(text, target_tokens, strategy) CompressionResult
        +compress_messages(messages, target_tokens) List
        +truncate_to_tokens(text, max_tokens) str
        +sliding_window_compress(text, window_tokens) str
        +get_stats() CompressionStats
        -_compress_summarize() str
        -_compress_sliding_window() str
        -_compress_importance() str
        -_compress_hybrid() str
    }

    class ResponseCache {
        +get(key, text, default) Any
        +set(key, value, text, ttl) None
        +invalidate(key) bool
        +get_stats() Dict
        +make_key(model, prompt, system) str
        -_exact: ExactMatchCache
        -_semantic: SemanticCache
    }

    class ExactMatchCache {
        +get(key, default) Any
        +set(key, value, ttl) None
        +has(key) bool
        +delete(key) bool
        +get_or_set(key, factory) Any
        +get_stats() CacheStats
        -_cache: OrderedDict
    }

    class SemanticCache {
        +get(query, default) SemanticSimilarity
        +set(key, value, text) None
        +delete(key) bool
        +get_stats() CacheStats
        -_similarity(a, b) float
        -_compute_ngrams(text) Set
        -_ngram_index: Dict
    }

    class BudgetTracker {
        +consume(prompt_tokens, completion_tokens) BudgetSnapshot
        +consume_estimate(prompt, completion) bool
        +snapshot() BudgetSnapshot
        +total_cost() float
        +summary() Dict
        +on_alert(callback) None
        +on_abort(callback) None
        +reset() None
        -_total_consumed: int
        -_enforcement: EnforcementMode
    }

    class ModelCostEstimator {
        +estimate(model, prompt, completion) CostEstimate
        +compare(prompt, completion, models) CostComparison
        +analyze_budget_impact(model, prompt, completion, budget) BudgetImpact
        +recommend(model, prompt, completion, budget) List
        +record_spend(model, prompt, completion) CostEstimate
        +register_pricing(pricing) None
        -_pricing: Dict
        -_total_spent: float
    }

    class PromptOptimizer {
        +optimize(text, strategy, target_reduction) OptimizationResult
        +detect_redundancy(text) RedundancyReport
        +score_efficiency(text) EfficiencyScore
        +optimize_few_shot_examples(instruction, examples) List
        +batch_optimize(texts) List
        -_optimize_full() Tuple
        -_optimize_redundancy() Tuple
    }

    class SemanticDedup {
        +is_duplicate(text, threshold) DedupResult
        +add_response(text, response_id) None
        +get_stats() DedupStats
        +cluster_responses(texts) List
        -_compute_embedding(text) List
        -_similarity(a, b) float
        -_hash_response(text) str
    }

    class TokenProfiler {
        +start_request(request_id) RequestContext
        +record_tokens(request_id, tokens, component) None
        +end_request(request_id) ProfileReport
        +get_bottlenecks() List
        +get_optimization_suggestions() List
        -_active_requests: Dict
        -_completed_profiles: List
    }

    class AdaptiveCompressor {
        +compress(text, context) AdaptiveResult
        +compress_conversation(messages, budget) List
        +set_quality_threshold(threshold) None
        +get_stats() AdaptiveStats
        -_assess_importance(text) float
        -_select_strategy(importance, budget) Strategy
        -_quality_preserve(original, compressed) bool
    }

    class CostOptimizer {
        +recommend_model(task_type, constraints) RoutingRecommendation
        +allocate_budget(total, tasks) BudgetAllocation
        +forecast_cost(usage_pattern) CostForecast
        +get_savings_report() SavingsReport
        +track_savings(model, tokens, actual_cost) None
        -_task_history: Dict
        -_savings: List
    }

    ModelTokenizer --> TokenCount : produces
    ModelTokenizer --> BatchTokenCount : produces
    TextCompressor --> CompressionResult : produces
    ResponseCache --> ExactMatchCache : contains
    ResponseCache --> SemanticCache : contains
    ExactMatchCache --> CacheEntry : stores
    BudgetTracker --> BudgetSnapshot : produces
    BudgetTracker --> BudgetAlert : emits
    ModelCostEstimator --> CostEstimate : produces
    ModelCostEstimator --> CostComparison : produces
    PromptOptimizer --> OptimizationResult : produces
    SemanticDedup --> DedupResult : produces
    TokenProfiler --> ProfileReport : produces
    AdaptiveCompressor --> AdaptiveResult : produces
    CostOptimizer --> RoutingRecommendation : produces
```

## Data Flow: Request Lifecycle

The following diagram shows how token data flows through the system during a typical LLM request lifecycle.

```mermaid
flowchart TD
    A[Incoming Request] --> B{Cache Lookup}
    B -->|Exact Hit| C[Return Cached Response]
    B -->|Semantic Hit| D[Return Semantic Match]
    B -->|Miss| E[Token Profiling Start]
    
    E --> F[Token Counter<br/>count_tokens]
    F --> G{Budget Check<br/>BudgetTracker.consume_estimate}
    G -->|Over Budget| H[Alert / Abort / Downgrade]
    G -->|Within Budget| I[Prompt Optimization<br/>PromptOptimizer.optimize]
    
    I --> J{Cost Analysis<br/>ModelCostEstimator.estimate}
    J --> K[Adaptive Compression<br/>AdaptiveCompressor.compress]
    K --> L[Model Selection<br/>CostOptimizer.recommend_model]
    
    L --> M[API Call to LLM Provider]
    M --> N[Response Deduplication<br/>SemanticDedup.is_duplicate]
    
    N -->|Duplicate| O[Return Existing Response]
    N -->|Unique| P[Record Spend<br/>BudgetTracker.consume]
    
    P --> Q[Cache Store<br/>ResponseCache.set]
    Q --> R[Profile Report<br/>TokenProfiler.end_request]
    R --> S[Return Response]
    
    H --> T[Switch to Cheaper Model]
    T --> I

    style A fill:#4CAF50,color:#fff
    style C fill:#2196F3,color:#fff
    style D fill:#2196F3,color:#fff
    style O fill:#2196F3,color:#fff
    style S fill:#4CAF50,color:#fff
    style H fill:#f44336,color:#fff
```

## Cost Optimization Pipeline

The cost optimization pipeline chains multiple strategies to minimize token expenditure while preserving response quality.

```mermaid
flowchart LR
    subgraph Pre-Request
        A1[Token Counting] --> A2[Budget Validation]
        A2 --> A3[Prompt Optimization]
        A3 --> A4[Cost Estimation]
    end
    
    subgraph Routing
        B1{Task Complexity?}
        B1 -->|Simple| B2[Budget Model<br/>gpt-4o-mini / haiku]
        B1 -->|Medium| B3[Standard Model<br/>gpt-4o / sonnet]
        B1 -->|Complex| B4[Premium Model<br/>gpt-4-turbo / opus]
    end
    
    subgraph Compression
        C1[Adaptive Compressor]
        C1 --> C2{Context Importance}
        C2 -->|Low| C3[Aggressive Compression]
        C2 -->|Medium| C4[Moderate Compression]
        C2 -->|High| C5[Minimal Compression]
    end
    
    subgraph Post-Request
        D1[Response Deduplication]
        D1 --> D2[Cache Storage]
        D2 --> D3[Spend Recording]
        D3 --> D4[Profiling Report]
    end
    
    A4 --> B1
    B2 --> C1
    B3 --> C1
    B4 --> C1
    C3 --> D1
    C4 --> D1
    C5 --> D1

    style A1 fill:#E8F5E9
    style B1 fill:#FFF3E0
    style C1 fill:#E3F2FD
    style D1 fill:#F3E5F5
```

## Thread Safety Model

All components use `threading.RLock()` for reentrant locking:

```mermaid
flowchart TD
    A[Thread 1 Request] --> B[Acquire Lock]
    B --> C[Read/Write State]
    C --> D[Release Lock]
    
    E[Thread 2 Request] --> F[Wait for Lock]
    D --> F
    F --> G[Acquire Lock]
    G --> H[Read/Write State]
    H --> I[Release Lock]
    
    J[Background Cleanup] --> K[Acquire Lock]
    K --> L[Evict Expired Entries]
    L --> M[Release Lock]

    style A fill:#4CAF50,color:#fff
    style E fill:#FF9800,color:#fff
    style J fill:#9C27B0,color:#fff
```

## Module Dependencies

```mermaid
flowchart TD
    subgraph Core
        counter.py[ModelTokenizer]
        compressor.py[TextCompressor]
        cache.py[ResponseCache]
        budget.py[BudgetTracker]
        estimator.py[ModelCostEstimator]
        optimizer.py[PromptOptimizer]
    end
    
    subgraph Extended
        deduplication.py[SemanticDedup]
        token_profiler.py[TokenProfiler]
        adaptive_compression.py[AdaptiveCompressor]
        cost_optimizer.py[CostOptimizer]
    end
    
    counter.py --> budget.py
    counter.py --> compressor.py
    counter.py --> estimator.py
    counter.py --> optimizer.py
    estimator.py --> budget.py
    estimator.py --> cost_optimizer.py
    compressor.py --> adaptive_compression.py
    cache.py --> deduplication.py
    budget.py --> cost_optimizer.py

    style Core fill:#E3F2FD
    style Extended fill:#FFF3E0
```

## Configuration Hierarchy

Configuration flows from defaults to environment overrides to runtime settings:

```mermaid
flowchart LR
    A[Default Config<br/>module defaults] --> B[Environment<br/>env vars / .env]
    B --> C[Runtime Config<br/>constructor args]
    C --> D[Per-Request<br/>method kwargs]
    
    A -->|lowest priority| E[Final Config]
    B --> E
    C --> E
    D -->|highest priority| E

    style A fill:#E8F5E9
    style D fill:#f44336,color:#fff
    style E fill:#2196F3,color:#fff
```

## Error Handling Strategy

| Component | Error Type | Handling |
|-----------|-----------|----------|
| BudgetTracker | BudgetExceededError | Raise on HARD_ABORT, flag on SOFT_ABORT |
| ModelCostEstimator | Unknown model | Fall back to conservative pricing estimate |
| ResponseCache | Cache corruption | Evict entry, log warning, return miss |
| TextCompressor | Token counter failure | Fall back to heuristic estimation |
| ModelTokenizer | tiktoken unavailable | Fall back to character-based estimation |

## Performance Characteristics

- **Token counting**: O(n) where n = text length; cached tiktoken encodings
- **Cache lookup**: O(1) exact match, O(k) semantic where k = n-gram index candidates
- **Compression**: O(n log n) for importance scoring, O(n) for sliding window
- **Budget tracking**: O(1) per consume call, O(1) threshold checking
- **Cost estimation**: O(m) where m = number of models compared
- **Deduplication**: O(d) where d = number of stored responses for semantic matching
