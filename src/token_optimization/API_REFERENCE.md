# API Reference

## Module: `src.token_optimization`

### Class Diagram

```mermaid
classDiagram
    direction LR
    
    class ModelTokenizer {
        +__init__(default_model, cache_tiktoken_encodings)
        +count_tokens(text, model) TokenCount
        +count_tokens_batch(texts, model) BatchTokenCount
        +count_message_tokens(messages, model) int
        +count_system_prompt(system_prompt, model) int
        +estimate_messages_after_truncation(messages, max_tokens, model) List
        +encoding_name(model) str
        +context_window(model) int
        +tokens_remaining(used, model) int
        +get_stats(model) TokenStats
        +get_history(model, limit, since) List
        +register_model(model_id, family, context_window)
        +clear_history(model) int
        +hash_text(text) str
    }

    class TextCompressor {
        +__init__(default_strategy, max_history, importance_keywords)
        +set_token_counter(counter)
        +add_importance_keywords(keywords)
        +compress(text, target_tokens, strategy, ratio) CompressionResult
        +compress_messages(messages, target_tokens, strategy, preserve_system) List
        +truncate_to_tokens(text, max_tokens, from_end) str
        +sliding_window_compress(text, window_tokens, overlap_tokens, separator) str
        +get_stats() CompressionStats
        +get_history(strategy, limit) List
        +clear_history() int
    }

    class ResponseCache {
        +__init__(exact_max_size, semantic_max_size, semantic_threshold, default_ttl, invalidation_policy)
        +get(key, text, default) Any
        +set(key, value, text, ttl, token_count, model)
        +invalidate(key) bool
        +invalidate_by_model(model) int
        +clear() int
        +get_stats() Dict
        +combined_hit_rate() float
        +make_key(model, prompt, system, temperature) str
    }

    class BudgetTracker {
        +__init__(total_budget, prompt_budget, completion_budget, enforcement, alert_thresholds, session_id, cost_per_1k_input, cost_per_1k_output)
        +on_alert(callback)
        +on_abort(callback)
        +consume(prompt_tokens, completion_tokens, model, operation, request_id) BudgetSnapshot
        +consume_estimate(estimated_prompt_tokens, estimated_completion_tokens, model) bool
        +snapshot() BudgetSnapshot
        +prompt_snapshot() BudgetSnapshot
        +completion_snapshot() BudgetSnapshot
        +set_total_budget(budget)
        +set_prompt_budget(budget)
        +set_completion_budget(budget)
        +set_enforcement(mode)
        +reset()
        +total_cost() float
        +remaining_cost_estimate() float
        +get_history(budget_type, limit, since) List
        +get_alerts(level, limit) List
        +summary() Dict
    }

    class ModelCostEstimator {
        +__init__(custom_pricing, default_currency)
        +register_pricing(pricing)
        +get_pricing(model) Optional
        +list_models() List
        +list_by_tier(tier) List
        +cheapest_models(limit) List
        +estimate(model, prompt_tokens, completion_tokens) CostEstimate
        +estimate_from_text(model, prompt_text, estimated_output_tokens) CostEstimate
        +record_spend(model, prompt_tokens, completion_tokens) CostEstimate
        +compare(prompt_tokens, completion_tokens, models) CostComparison
        +analyze_budget_impact(model, prompt, completion, remaining_budget, token_budget_remaining) BudgetImpact
        +recommend(current_model, prompt, completion, remaining_budget, quality_threshold) List
        +total_spent() float
        +spend_by_model() Dict
        +get_estimate_history(model, limit) List
        +summary() Dict
    }

    class PromptOptimizer {
        +__init__(token_counter, max_optimization_history)
        +optimize(text, strategy, target_reduction_pct, preserve_keywords) OptimizationResult
        +batch_optimize(texts, strategy, preserve_keywords) List
        +detect_redundancy(text) RedundancyReport
        +remove_filler(text) str
        +remove_duplicates(text) str
        +score_efficiency(text) EfficiencyScore
        +optimize_few_shot_examples(instruction, examples, max_examples, token_budget) List
        +get_history(strategy, limit) List
        +clear_history() int
    }

    class SemanticDedup {
        +__init__(similarity_threshold, max_responses, hash_algorithm)
        +is_duplicate(text, threshold) DedupResult
        +add_response(text, response_id) DedupEntry
        +find_similar(text, limit) List
        +get_stats() DedupStats
        +cluster_responses(texts) List
        +clear()
        +remove_response(response_id) bool
        +export_index() Dict
        +import_index(data)
    }

    class TokenProfiler {
        +__init__(max_profiles, enable_detailed_tracking)
        +start_request(request_id, model, metadata) RequestContext
        +record_tokens(request_id, token_count, component, metadata)
        +record_cost(request_id, cost_usd, model)
        +end_request(request_id) ProfileReport
        +get_bottlenecks(top_n) List
        +get_optimization_suggestions() List
        +get_summary_stats() Dict
        +get_profiles_by_model(model, limit) List
        +export_profiles(format) str
    }

    class AdaptiveCompressor {
        +__init__(quality_threshold, min_compression_ratio, max_compression_ratio)
        +compress(text, context) AdaptiveResult
        +compress_conversation(messages, budget, preserve_system) List
        +set_quality_threshold(threshold)
        +set_importance_keywords(keywords)
        +get_stats() AdaptiveStats
        +get_history(limit) List
    }

    class CostOptimizer {
        +__init__(estimator, budget_tracker, profiler)
        +recommend_model(task_type, constraints) RoutingRecommendation
        +allocate_budget(total_budget, task_distribution) BudgetAllocation
        +forecast_cost(usage_pattern, horizon_days) CostForecast
        +get_savings_report() SavingsReport
        +track_savings(model, tokens_saved, cost_saved)
        +get_recommendations() List
        +analyze_usage_trends() Dict
    }
```

## ModelTokenizer

### Constructor

```python
ModelTokenizer(
    default_model: str = "gpt-4o",
    cache_tiktoken_encodings: bool = True
)
```

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `default_model` | `str` | `"gpt-4o"` | Default model for token counting |
| `cache_tiktoken_encodings` | `bool` | `True` | Cache loaded tiktoken encodings |

### Methods

#### `count_tokens(text, model=None, **kwargs) -> TokenCount`

Count tokens for a single text string.

```python
tc = tokenizer.count_tokens("Hello, world!", model="gpt-4o")
print(tc.token_count, tc.character_count, tc.word_count)
```

#### `count_tokens_batch(texts, model=None, **kwargs) -> BatchTokenCount`

Count tokens for multiple texts in one call.

```python
batch = tokenizer.count_tokens_batch(
    ["Hello", "World", "Test"],
    model="gpt-4o"
)
print(batch.total_tokens, batch.segment_count)
```

#### `count_message_tokens(messages, model=None) -> int`

Estimate tokens for a chat message list with per-message overhead.

```python
messages = [
    {"role": "system", "content": "You are helpful."},
    {"role": "user", "content": "Hello!"},
]
total = tokenizer.count_message_tokens(messages, model="gpt-4o")
```

#### `context_window(model=None) -> int`

Return the context window size for a model.

```python
limit = tokenizer.context_window("gpt-4o")  # 128000
```

#### `tokens_remaining(used, model=None) -> int`

Calculate remaining tokens in the context window.

```python
remaining = tokenizer.tokens_remaining(5000, model="claude-3-opus")  # 195000
```

#### `register_model(model_id, family, context_window=128000)`

Register a custom model with its tokenizer family.

```python
tokenizer.register_model(
    "my-custom-model",
    ModelFamily.ANTHROPIC,
    context_window=200000
)
```

---

## TextCompressor

### Constructor

```python
TextCompressor(
    default_strategy: CompressionStrategy = CompressionStrategy.HYBRID,
    max_history: int = 500,
    importance_keywords: Optional[List[str]] = None
)
```

### Methods

#### `compress(text, target_tokens=None, strategy=None, ratio=0.5) -> CompressionResult`

Compress text using the specified strategy.

```python
result = compressor.compress(
    long_text,
    target_tokens=2000,
    strategy=CompressionStrategy.HYBRID
)
print(result.compressed_text, result.percentage_saved)
```

#### `compress_messages(messages, target_tokens, strategy=None, preserve_system=True) -> List[Dict]`

Compress a chat message list to fit within a token budget.

```python
compressed = compressor.compress_messages(
    messages,
    target_tokens=4000,
    preserve_system=True
)
```

#### `truncate_to_tokens(text, max_tokens, from_end=True) -> str`

Hard-truncate text to fit within a token limit.

```python
short = compressor.truncate_to_tokens(text, 500, from_end=True)
```

### Enum: CompressionStrategy

| Value | Description |
|-------|-------------|
| `SUMMARIZE` | Extractive summarization via sentence scoring |
| `SLIDING_WINDOW` | Keep most recent N tokens |
| `IMPORTANCE` | Score by keyword density and keep best |
| `TRUNCATE` | Hard truncation to token budget |
| `HYBRID` | Sliding window then importance scoring |

---

## ResponseCache

### Constructor

```python
ResponseCache(
    exact_max_size: int = 1024,
    semantic_max_size: int = 512,
    semantic_threshold: float = 0.85,
    default_ttl: Optional[float] = 3600.0,
    invalidation_policy: InvalidationPolicy = InvalidationPolicy.TTL_AND_LRU
)
```

### Methods

#### `get(key, text=None, default=None) -> Any`

Look up a cached value. Checks exact match first, then semantic match.

```python
value = cache.get(cache_key, text=query_text, default=None)
```

#### `set(key, value, text=None, ttl=None, token_count=0, model="")`

Store a value in both exact and semantic caches.

```python
cache.set(
    key=cache_key,
    value=response,
    text=query_text,
    ttl=3600,
    token_count=150,
    model="gpt-4o"
)
```

#### `make_key(model, prompt, system=None, temperature=0.0) -> str`

Generate a deterministic cache key from request parameters.

```python
key = cache.make_key(
    model="gpt-4o",
    prompt="What is Python?",
    system="You are helpful.",
    temperature=0.0
)
```

---

## BudgetTracker

### Constructor

```python
BudgetTracker(
    total_budget: int = 500000,
    prompt_budget: Optional[int] = None,
    completion_budget: Optional[int] = None,
    enforcement: EnforcementMode = EnforcementMode.WARN,
    alert_thresholds: Optional[List[float]] = None,
    session_id: Optional[str] = None,
    cost_per_1k_input: float = 0.0,
    cost_per_1k_output: float = 0.0
)
```

### Methods

#### `consume(prompt_tokens, completion_tokens, model="", operation="", request_id="") -> BudgetSnapshot`

Record consumed tokens and check budget thresholds.

```python
snapshot = budget.consume(
    prompt_tokens=1500,
    completion_tokens=500,
    model="gpt-4o",
    operation="chat",
    request_id="req_123"
)
print(snapshot.utilization_pct, snapshot.remaining)
```

#### `consume_estimate(estimated_prompt_tokens, estimated_completion_tokens) -> bool`

Check whether a hypothetical consumption would fit within budget (dry run).

```python
fits = budget.consume_estimate(5000, 2000)
if not fits:
    print("Request would exceed budget")
```

#### `on_alert(callback)`

Register a callback for budget alerts.

```python
budget.on_alert(lambda alert: print(f"Alert: {alert.level.value} - {alert.message}"))
```

### Enum: EnforcementMode

| Value | Behavior |
|-------|----------|
| `WARN` | Log warnings when limits are exceeded |
| `SOFT_ABORT` | Flag abort but continue processing |
| `HARD_ABORT` | Raise `BudgetExceededError` immediately |
| `NONE` | No enforcement |

---

## ModelCostEstimator

### Constructor

```python
ModelCostEstimator(
    custom_pricing: Optional[Dict[str, ModelPricing]] = None,
    default_currency: str = "USD"
)
```

### Methods

#### `estimate(model, prompt_tokens, completion_tokens) -> CostEstimate`

Estimate the cost of a model invocation.

```python
cost = estimator.estimate("gpt-4o", prompt_tokens=1000, completion_tokens=500)
print(f"${cost.total_cost:.6f}")
```

#### `compare(prompt_tokens, completion_tokens, models=None) -> CostComparison`

Compare costs across multiple models.

```python
comparison = estimator.compare(1000, 500, models=["gpt-4o", "gpt-4o-mini", "claude-3-haiku"])
print(f"Cheapest: {comparison.cheapest_model}")
print(f"Savings: {comparison.savings_pct:.1f}%")
```

#### `recommend(current_model, prompt_tokens, completion_tokens, remaining_budget_usd) -> List[OptimizationRecommendation]`

Generate cost-optimization recommendations.

```python
recs = estimator.recommend("gpt-4o", 5000, 2000, remaining_budget_usd=10.0)
for rec in recs:
    print(f"{rec.category}: {rec.estimated_savings_pct:.1f}% savings")
```

---

## PromptOptimizer

### Constructor

```python
PromptOptimizer(
    token_counter: Optional[Callable[[str], int]] = None,
    max_optimization_history: int = 500
)
```

### Methods

#### `optimize(text, strategy=OptimizationStrategy.FULL, target_reduction_pct=20.0, preserve_keywords=None) -> OptimizationResult`

Optimize a prompt using the specified strategy.

```python
result = optimizer.optimize(
    verbose_prompt,
    strategy=OptimizationStrategy.FULL,
    preserve_keywords=["API", "endpoint"]
)
print(f"Saved {result.tokens_saved} tokens ({result.savings_pct:.1f}%)")
```

#### `detect_redundancy(text) -> RedundancyReport`

Analyze text for redundancy patterns.

```python
report = optimizer.detect_redundancy(text)
print(f"Severity: {report.severity}")
print(f"Filler tokens: {report.total_filler_tokens}")
```

#### `score_efficiency(text) -> EfficiencyScore`

Score the token efficiency of a prompt.

```python
score = optimizer.score_efficiency(text)
print(f"Score: {score.overall_score}/100 ({score.rating})")
for suggestion in score.suggestions:
    print(f"  - {suggestion}")
```

### Enum: OptimizationStrategy

| Value | Description |
|-------|-------------|
| `REDUNDANCY_REMOVAL` | Remove filler words and duplicate sentences |
| `COMPRESSION` | Whitespace and sentence merging |
| `FEW_SHOT_OPTIMIZATION` | Select best few-shot examples |
| `INSTRUCTION_CONDENSING` | Condense verbose instructions |
| `STRUCTURAL` | Auto-structure with lists/numbering |
| `FULL` | Apply all strategies sequentially |

---

## Convenience Functions

| Function | Signature | Description |
|----------|-----------|-------------|
| `count_tokens_simple` | `(text, model) -> int` | One-off token count |
| `estimate_prompt_tokens` | `(system, user_msgs, assistant_msgs, model) -> int` | Full prompt estimate |
| `auto_compress` | `(text, max_tokens, strategy, token_counter) -> str` | One-shot compression |
| `compress_conversation` | `(messages, max_tokens, token_counter) -> List` | One-shot conversation compress |
| `quick_estimate` | `(model, prompt_tokens, completion_tokens) -> float` | Quick cost estimate |
| `find_cheapest_model` | `(prompt_tokens, completion_tokens, min_context_window, tier) -> Optional` | Find cheapest model |
| `optimize_prompt` | `(text, target_tokens, strategy, token_counter) -> str` | One-shot prompt optimization |
| `detect_and_report` | `(text) -> RedundancyReport` | One-shot redundancy analysis |
| `score_prompt` | `(text) -> EfficiencyScore` | One-shot efficiency scoring |
| `create_response_cache` | `(max_size, ttl, semantic_threshold) -> ResponseCache` | Factory for ResponseCache |
| `create_budget_tracker` | `(total_tokens, max_cost_usd, input_price, output_price, enforcement, session_id) -> BudgetTracker` | Factory for BudgetTracker |

---

## Configuration Examples

### Basic Setup

```python
from src.token_optimization import (
    ModelTokenizer, TextCompressor, ResponseCache,
    BudgetTracker, ModelCostEstimator, PromptOptimizer,
)

# Initialize components
tokenizer = ModelTokenizer(default_model="gpt-4o")
compressor = TextCompressor()
cache = ResponseCache(exact_max_size=2048, semantic_threshold=0.85)
budget = BudgetTracker(total_budget=1000000, enforcement=EnforcementMode.WARN)
estimator = ModelCostEstimator()
optimizer = PromptOptimizer()
```

### With Custom Pricing

```python
from src.token_optimization import ModelCostEstimator, ModelPricing, CostTier

estimator = ModelCostEstimator(
    custom_pricing={
        "my-model": ModelPricing(
            model_id="my-model",
            input_per_1k_tokens=0.001,
            output_per_1k_tokens=0.003,
            tier=CostTier.STANDARD,
            context_window=128000,
            provider="custom",
        )
    }
)
```

### With Budget Callbacks

```python
from src.token_optimization import BudgetTracker, BudgetAlertLevel

budget = BudgetTracker(total_budget=500000)

@budget.on_alert
def handle_alert(alert):
    if alert.level == BudgetAlertLevel.CRITICAL:
        notify_team(f"Budget critical: {alert.message}")

@budget.on_abort
def handle_abort(budget_type, limit, consumed):
    log.error(f"Budget exceeded: {budget_type} {consumed}/{limit}")
```

### Full Integration Pipeline

```python
from src.token_optimization import (
    ModelTokenizer, TextCompressor, ResponseCache,
    BudgetTracker, ModelCostEstimator, PromptOptimizer,
    EnforcementMode, CompressionStrategy,
)

# Initialize
tokenizer = ModelTokenizer(default_model="gpt-4o")
compressor = TextCompressor(default_strategy=CompressionStrategy.HYBRID)
cache = ResponseCache()
budget = BudgetTracker(total_budget=500000, enforcement=EnforcementMode.WARN)
estimator = ModelCostEstimator()
optimizer = PromptOptimizer()

def process_request(prompt: str, model: str = "gpt-4o") -> str:
    # 1. Check cache
    key = cache.make_key(model, prompt)
    cached = cache.get(key, text=prompt)
    if cached is not None:
        return cached
    
    # 2. Optimize prompt
    opt_result = optimizer.optimize(prompt)
    optimized = opt_result.optimized
    
    # 3. Check budget
    token_count = tokenizer.count_tokens(optimized, model=model)
    if not budget.consume_estimate(token_count.token_count, 1000):
        # Downgrade model
        model = "gpt-4o-mini"
    
    # 4. Estimate cost
    cost = estimator.estimate(model, token_count.token_count, 1000)
    print(f"Estimated cost: ${cost.total_cost:.6f}")
    
    # 5. Make API call (placeholder)
    response = f"Response to: {optimized}"
    
    # 6. Record spend
    budget.consume(token_count.token_count, len(response.split()), model=model)
    estimator.record_spend(model, token_count.token_count, len(response.split()))
    
    # 7. Cache response
    cache.set(key, response, text=prompt, token_count=token_count.token_count, model=model)
    
    return response
```
