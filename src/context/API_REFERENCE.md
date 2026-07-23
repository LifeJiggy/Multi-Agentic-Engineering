# Context Module API Reference

## Class Diagram

```mermaid
classDiagram
    class ContextWindowManager {
        -config: AssemblyConfig
        -slots: Dict~SlotType, ContentSlot~
        -budget: TokenBudget
        -eviction_engine: EvictionEngine
        +__init__(config: AssemblyConfig)
        +assemble() AssemblyResult
        +add_item(item: ContextItem) void
        +remove_item(item_id: str) void
        +set_slot(slot_type: SlotType, content: str) void
        +get_utilization() float
        +get_remaining_tokens() int
        +compress_overflow() AssemblyResult
        +reset() void
    }

    class ContextOptimizer {
        -scorer: RelevanceScorer
        -selector: ContentSelector
        -config: OptimizerConfig
        +__init__(config: OptimizerConfig)
        +optimize(items: List~ContextItem~, budget: int) OptimizedContext
        +score_relevance(item: ContextItem, query: str) float
        +select_content(candidates: List~ContextItem~, max_tokens: int) List~ContextItem~
        +estimate_tokens(text: str) int
        +calculate_priority_score(item: ContextItem) float
    }

    class MultiSourceRetriever {
        -sources: List~RetrievalSource~
        -merger: ResultMerger
        -deduplicator: ResultDeduplicator
        +__init__(sources: List~RetrievalSource~)
        +retrieve(query: str, config: RetrievalConfig) List~RetrievedResult~
        +add_source(source: RetrievalSource) void
        +remove_source(source_id: str) void
        +deduplicate(results: List~RetrievedResult~) List~RetrievedResult~
        +rank(results: List~RetrievedResult~) List~RetrievedResult~
    }

    class ConversationManager {
        -history: List~Turn~
        -summarizer: ConversationSummarizer
        -config: ConversationConfig
        -window_size: int
        +__init__(config: ConversationConfig)
        +add_turn(role: str, content: str) Turn
        +get_context_window(max_tokens: int) List~Turn~
        +summarize_history(max_tokens: int) str
        +get_recent(n: int) List~Turn~
        +clear() void
        +get_token_count() int
        +export_history() List~Turn~
    }

    class KnowledgeInjector {
        -injection_rules: List~InjectionRule~
        -formatter: ContextFormatter
        -template_registry: Dict~str, InjectionTemplate~
        +__init__(rules: List~InjectionRule~)
        +inject(context: str, knowledge: List~KnowledgeChunk~, query: str) str
        +format_chunk(chunk: KnowledgeChunk, style: FormatStyle) str
        +apply_rules(context: str, knowledge: List~KnowledgeChunk~) List~InjectionPlan~
        +select_strategy(query: str, knowledge: List~KnowledgeChunk~) InjectionStrategy
    }

    class ContextAssembler {
        -strategy: AssemblyStrategy
        -deduplicator: ContentDeduplicator
        -token_estimator: TokenEstimator
        +__init__(config: AssemblyConfig)
        +assemble(items: List~ContextItem~, budget: TokenBudget) AssembledContext
        +allocate_slots(items: List~ContextItem~) SlotAllocation
        +prioritize(items: List~ContextItem~) List~ContextItem~
        +deduplicate(items: List~ContextItem~) List~ContextItem~
    }

    class EvictionEngine {
        -policies: Dict~EvictionStrategy, EvictionPolicy~
        -active_strategy: EvictionStrategy
        +__init__(strategy: EvictionStrategy)
        +evict(items: List~EvictableItem~, token_budget: int) EvictionResult
        +score_items(items: List~EvictableItem~) List~ScoredItem~
        +summarize_evicted(items: List~EvictableItem~) str
    }

    class RAGPipeline {
        -chunker: TextChunker
        -embedder: Embedder
        -retriever: Retriever
        -reranker: Reranker
        +__init__(config: PipelineConfig)
        +query(query: str, top_k: int) PipelineResult
        +ingest(document: Document) IngestResult
        +batch_ingest(documents: List~Document~) BatchIngestResult
        +get_pipeline_metrics() PipelineMetrics
    }

    ContextWindowManager --> ContextOptimizer
    ContextWindowManager --> ContextAssembler
    ContextWindowManager --> EvictionEngine
    ContextWindowManager --> ConversationManager
    ContextWindowManager --> MultiSourceRetriever
    MultiSourceRetriever --> RAGPipeline
```

---

## ContextWindowManager

### Constructor

```python
ContextWindowManager(config: AssemblyConfig = AssemblyConfig())
```

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `config.strategy` | `AssemblyStrategy` | `PRIORITY_QUEUE` | Assembly strategy |
| `config.total_token_budget` | `int` | `8192` | Total context window size |
| `config.dedup_enabled` | `bool` | `True` | Enable content deduplication |
| `config.separator` | `str` | `"\n\n"` | Separator between context items |

### Methods

#### `assemble() -> AssemblyResult`

Assembles all registered items into the final context string within token budget.

```python
result = manager.assemble()
print(result.context)       # The assembled context string
print(result.token_count)   # Total tokens used
print(result.items_used)    # Number of items included
print(result.items_skipped) # Number of items dropped
print(result.slot_usage)    # Per-slot token breakdown
```

#### `add_item(item: ContextItem) -> None`

Adds a context item to the assembly pool.

```python
from src.context.manager import ContextItem, SourceType, ContentPriority

item = ContextItem(
    content="Important document snippet",
    source_type=SourceType.RETRIEVED_DOCUMENT,
    priority=ContentPriority.HIGH,
    token_count=150,
    metadata={"source": "knowledge_base", "doc_id": "doc_123"},
    pinned=False,
)
manager.add_item(item)
```

#### `set_slot(slot_type: SlotType, content: str) -> None`

Directly sets content for a specific slot (overwrites existing).

```python
from src.context.assembly import SlotType

manager.set_slot(SlotType.SYSTEM_PROMPT, "You are a helpful assistant.")
manager.set_slot(SlotType.CURRENT_QUERY, "What is RAG?")
```

#### `get_utilization() -> float`

Returns context window utilization as a fraction (0.0 to 1.0).

```python
util = manager.get_utilization()  # e.g. 0.73 means 73% full
```

#### `compress_overflow() -> AssemblyResult`

Triggers compression when context exceeds budget (summarizes low-priority items).

```python
result = manager.compress_overflow()
if result.compressed_items:
    print(f"Compressed {len(result.compressed_items)} items")
```

---

## ContextOptimizer

### Constructor

```python
ContextOptimizer(config: OptimizerConfig = OptimizerConfig())
```

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `config.max_tokens` | `int` | `8192` | Maximum output tokens |
| `config.scoring_weights` | `Dict[str, float]` | See below | Weights for scoring dimensions |
| `config.min_relevance` | `float` | `0.2` | Minimum relevance score to include |
| `config.diversity_penalty` | `float` | `0.1` | Penalty for content overlap |

**Default scoring weights**:
```python
{
    "relevance": 0.40,
    "priority": 0.25,
    "recency": 0.15,
    "frequency": 0.10,
    "diversity": 0.10,
}
```

### Methods

#### `optimize(items, budget) -> OptimizedContext`

Core method: selects, scores, and orders content items for maximum context quality.

```python
optimizer = ContextOptimizer()
result = optimizer.optimize(items=items, budget=8192)
print(result.selected_items)    # Selected and ordered items
print(result.total_tokens)      # Token count of selected items
print(result.scores)            # Per-item relevance scores
print(result.dropped_items)     # Items that didn't fit
```

#### `score_relevance(item, query) -> float`

Scores a single item's relevance to a query (0.0 to 1.0).

```python
score = optimizer.score_relevance(
    item=context_item,
    query="What is the capital of France?"
)
```

#### `select_content(candidates, max_tokens) -> List[ContextItem]`

Greedy selection of items that fit within the token budget.

```python
selected = optimizer.select_content(candidates=all_items, max_tokens=4096)
```

---

## MultiSourceRetriever

### Constructor

```python
MultiSourceRetriever(sources: List[RetrievalSource] = [])
```

Each `RetrievalSource` is a dataclass:
```python
@dataclass
class RetrievalSource:
    source_id: str          # Unique identifier
    name: str               # Human-readable name
    source_type: SourceType # VECTOR_STORE | DOCUMENT_DB | API | CACHE
    weight: float = 1.0     # Weight in fusion scoring
    enabled: bool = True
    config: Dict[str, Any] = field(default_factory=dict)
```

### Methods

#### `retrieve(query, config) -> List[RetrievedResult]`

Queries all enabled sources in parallel, merges, deduplicates, and ranks results.

```python
retriever = MultiSourceRetriever(sources=[
    RetrievalSource(source_id="kb", name="Knowledge Base", source_type=SourceType.VECTOR_STORE, weight=0.6),
    RetrievalSource(source_id="docs", name="Documentation", source_type=SourceType.DOCUMENT_DB, weight=0.3),
    RetrievalSource(source_id="cache", name="Cache", source_type=SourceType.CACHE, weight=0.1),
])

results = retriever.retrieve(
    query="How to configure context windows?",
    config=RetrievalConfig(top_k=10, final_k=5)
)
for r in results:
    print(f"{r.source_id}: {r.content[:80]}... (score={r.score:.3f})")
```

#### `add_source(source) / remove_source(source_id)`

```python
retriever.add_source(RetrievalSource(
    source_id="api",
    name="External API",
    source_type=SourceType.API,
    weight=0.2
))
retriever.remove_source("cache")
```

#### `deduplicate(results) -> List[RetrievedResult]`

Removes near-duplicate results across sources using configurable similarity.

```python
deduped = retriever.deduplicate(results)
```

#### `rank(results) -> List[RetrievedResult]`

Re-ranks merged results by weighted fusion score.

```python
ranked = retriever.rank(results)
```

---

## ConversationManager

### Constructor

```python
ConversationManager(config: ConversationConfig = ConversationConfig())
```

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `config.max_history_turns` | `int` | `100` | Maximum turns to retain |
| `config.summary_threshold` | `int` | `20` | Turns before auto-summarizing |
| `config.preserve_system` | `bool` | `True` | Always keep system messages |
| `config.preserve_last_n` | `int` | `3` | Always keep last N turns |
| `config.summary_strategy` | `SummaryStrategy` | `SLIDING_WINDOW` | Summarization strategy |

### Methods

#### `add_turn(role, content) -> Turn`

Adds a message to conversation history.

```python
mgr = ConversationManager()
mgr.add_turn("system", "You are a coding assistant.")
mgr.add_turn("user", "Write a Python function to sort a list.")
mgr.add_turn("assistant", "Here is a quicksort implementation...")
```

Returns a `Turn` dataclass:
```python
@dataclass
class Turn:
    turn_id: int
    role: str
    content: str
    timestamp: float
    token_count: int
    metadata: Dict[str, Any]
```

#### `get_context_window(max_tokens) -> List[Turn]`

Returns the optimal subset of turns to include in the context window.

```python
window = mgr.get_context_window(max_tokens=4096)
for turn in window:
    print(f"{turn.role}: {turn.content[:60]}...")
```

#### `summarize_history(max_tokens) -> str`

Summarizes older turns to fit within the token budget.

```python
summary = mgr.summarize_history(max_tokens=1024)
print(summary)  # "Earlier conversation covered: Python sorting algorithms..."
```

#### `get_token_count() -> int`

Total tokens across all turns.

```python
total = mgr.get_token_count()
```

---

## KnowledgeInjector

### Constructor

```python
KnowledgeInjector(rules: List[InjectionRule] = [])
```

Each `InjectionRule`:
```python
@dataclass
class InjectionRule:
    rule_id: str
    pattern: str                          # Regex pattern for context matching
    injection_point: InjectionPoint       # BEFORE_QUERY | AFTER_CONTEXT | INLINE | SECTION
    template: str                         # Jinja2 template string
    priority: int = 5
    max_tokens: int = 2048
    conditions: Dict[str, Any] = field(default_factory=dict)
```

### Methods

#### `inject(context, knowledge, query) -> str`

Injects knowledge chunks into the context string following active rules.

```python
injector = KnowledgeInjector(rules=[
    InjectionRule(
        rule_id="code_example",
        pattern=r"(?i)(example|show me|how to)",
        injection_point=InjectionPoint.INLINE,
        template="Here is a relevant example:\n{{ chunk.content }}\n",
        priority=8,
    )
])

result = injector.inject(
    context="User wants to learn about sorting algorithms.",
    knowledge=[KnowledgeChunk(content="def quicksort(arr): ...", relevance=0.9)],
    query="Show me a Python sorting example"
)
```

#### `format_chunk(chunk, style) -> FormatStyle`

Formats a knowledge chunk for injection.

```python
from src.context.knowledge_injector import FormatStyle

formatted = injector.format_chunk(
    chunk=knowledge_chunk,
    style=FormatStyle.BLOCK_QUOTE  # | INLINE | NUMBERED | CODE_BLOCK | COLLAPSED
)
```

#### `apply_rules(context, knowledge) -> List[InjectionPlan]`

Returns the injection plan without executing it.

```python
plans = injector.apply_rules(context, knowledge)
for plan in plans:
    print(f"Rule {plan.rule_id}: inject at {plan.injection_point}, {plan.tokens} tokens")
```

#### `select_strategy(query, knowledge) -> InjectionStrategy`

Selects the optimal injection strategy based on query and knowledge characteristics.

```python
strategy = injector.select_strategy(query, knowledge)
# Returns: InjectionStrategy.PREPEND | INLINE | APPEND | SECTIONED | LAZY
```

---

## Configuration Options

### AssemblyConfig

```python
@dataclass
class AssemblyConfig:
    strategy: AssemblyStrategy = AssemblyStrategy.PRIORITY_QUEUE
    total_token_budget: int = 8192
    system_prompt_tokens: int = 1024
    history_tokens: int = 2048
    retrieved_tokens: int = 2048
    query_tokens: int = 512
    reserved_tokens: int = 512
    dedup_enabled: bool = True
    dedup_similarity_threshold: float = 0.80
    min_content_length: int = 10
    enable_compression: bool = False
    compression_ratio: float = 0.5
    separator: str = "\n\n"
```

### RetrievalConfig

```python
@dataclass
class RetrievalConfig:
    mode: RetrievalMode = RetrievalMode.HYBRID
    top_k: int = 20
    final_k: int = 5
    similarity_threshold: float = 0.3
    semantic_weight: float = 0.7
    keyword_weight: float = 0.3
    use_reranking: bool = True
    rerank_top_k: int = 5
    dedup_results: bool = True
    score_threshold: float = 0.1
```

### OptimizerConfig

```python
@dataclass
class OptimizerConfig:
    max_tokens: int = 8192
    scoring_weights: Dict[str, float] = field(default_factory=lambda: {
        "relevance": 0.40,
        "priority": 0.25,
        "recency": 0.15,
        "frequency": 0.10,
        "diversity": 0.10,
    })
    min_relevance: float = 0.2
    diversity_penalty: float = 0.1
    enable_compression: bool = False
```

---

## Integration Examples

### Basic Context Assembly

```python
from src.context.manager import ContextWindowManager, ContextItem, SourceType, ContentPriority
from src.context.assembly import SlotType

manager = ContextWindowManager()

# Set fixed slots
manager.set_slot(SlotType.SYSTEM_PROMPT, "You are a helpful coding assistant.")
manager.set_slot(SlotType.CURRENT_QUERY, "Explain async/await in Python.")

# Add dynamic items
manager.add_item(ContextItem(
    content="Async/await allows writing asynchronous code that reads like synchronous code...",
    source_type=SourceType.RETRIEVED_DOCUMENT,
    priority=ContentPriority.HIGH,
    token_count=200,
))

manager.add_item(ContextItem(
    content="Earlier you asked about event loops and coroutines...",
    source_type=SourceType.CONVERSATION_HISTORY,
    priority=ContentPriority.MEDIUM,
    token_count=100,
))

result = manager.assemble()
print(f"Context assembled: {result.token_count} tokens, {result.items_used} items")
```

### Multi-Source RAG Query

```python
from src.context.multi_source_retriever import MultiSourceRetriever, RetrievalSource, SourceType

retriever = MultiSourceRetriever(sources=[
    RetrievalSource("kb", "Knowledge Base", SourceType.VECTOR_STORE, weight=0.5),
    RetrievalSource("docs", "Docs", SourceType.DOCUMENT_DB, weight=0.3),
    RetrievalSource("wiki", "Wiki", SourceType.API, weight=0.2),
])

results = retriever.retrieve(
    query="How to handle context overflow in LLM applications?",
    config=RetrievalConfig(top_k=15, final_k=5, use_reranking=True),
)

for r in results:
    print(f"[{r.source_id}] score={r.score:.3f}: {r.content[:100]}...")
```

### Conversation with Automatic Summarization

```python
from src.context.conversation_manager import ConversationManager, ConversationConfig

mgr = ConversationManager(config=ConversationConfig(
    summary_threshold=15,
    preserve_last_n=3,
))

# Simulate a long conversation
for i in range(25):
    mgr.add_turn("user", f"Question {i} about topic {i % 5}")
    mgr.add_turn("assistant", f"Detailed answer about topic {i % 5}...")

# Get optimized context window
window = mgr.get_context_window(max_tokens=2048)
print(f"Context window: {len(window)} turns, {mgr.get_token_count()} tokens")

# Get summary of older turns
summary = mgr.summarize_history(max_tokens=512)
print(f"Summary: {summary[:200]}...")
```

### Knowledge Injection Pipeline

```python
from src.context.knowledge_injector import KnowledgeInjector, InjectionRule, InjectionPoint

injector = KnowledgeInjector(rules=[
    InjectionRule("code_ref", r"(?i)(code|implement|write)", InjectionPoint.BEFORE_QUERY,
                  "Relevant code reference:\n{{ chunk.content }}\n\n", priority=9),
    InjectionRule("doc_ref", r"(?i)(explain|describe|what)", InjectionPoint.AFTER_CONTEXT,
                  "\n\nAdditional context: {{ chunk.content }}", priority=7),
])

context = "Write a function to validate email addresses."
knowledge = [
    KnowledgeChunk(content="import re\nEMAIL_RE = re.compile(r'^[a-z]+@')", relevance=0.95),
    KnowledgeChunk(content="RFC 5322 defines the standard for email formats.", relevance=0.7),
]

result = injector.inject(context, knowledge, "Write a function to validate email addresses")
print(result)
```
