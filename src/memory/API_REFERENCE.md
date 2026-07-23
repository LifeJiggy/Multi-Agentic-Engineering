# Memory API Reference

## Class Hierarchy

```mermaid
classDiagram
    class BaseMemory {
        <<abstract>>
        +config: MemoryConfig
        +stats: MemoryStats
        +add_observer(observer: MemoryObserver)
        +remove_observer(observer: MemoryObserver)
        +store(key: str, value: Any, ...) MemoryEntry
        +retrieve(key: str) Optional[Any]
        +get_entry(key: str) Optional[MemoryEntry]
        +exists(key: str) bool
        +delete(key: str) bool
        +clear() int
        +keys() List[str]
        +values() List[Any]
        +items() List[MemoryEntry]
        +size_bytes() int
        +consolidate() List[MemoryEntry]
        +search(query, ...) List[MemorySearchResult]
        +to_dict() Dict
    }

    class WorkingMemory {
        +add_context(key, content, ...) MemoryEntry
        +add_user_message(content, ...) ConversationTurn
        +add_assistant_message(content, ...) ConversationTurn
        +add_system_instruction(content, ...) ConversationTurn
        +get_messages(include_system) List[Dict]
        +get_token_usage() Dict
        +get_recent_context(n_turns) List[Dict]
        +summarize_old_turns(max_age_turns) Optional[str]
        +reset()
        +total_tokens: int
        +available_tokens: int
        +utilization: float
        +conversation_turns: List[ConversationTurn]
    }

    class EpisodicMemory {
        +start_episode(...) Episode
        +add_step(...) EpisodeStep
        +complete_episode(...) Episode
        +fail_episode(...) Episode
        +get_episode(episode_id) Optional[Episode]
        +get_episodes_by_status(status) List[Episode]
        +get_episodes_by_tag(tag) List[Episode]
        +get_recent_episodes(limit) List[Episode]
        +get_successful_episodes() List[Episode]
        +get_failed_episodes() List[Episode]
        +search_by_time_range(start, end, ...) List[Episode]
        +get_lessons_learned(...) List[Dict]
        +archive_episode(episode_id) Optional[Episode]
        +delete_episode(episode_id) bool
        +get_cluster(cluster_id) Optional[EpisodeCluster]
        +list_clusters() List[EpisodeCluster]
        +stats: EpisodicStats
    }

    class SemanticMemory {
        +store_knowledge(...) SemanticEntry
        +retrieve_knowledge(key) Optional[SemanticEntry]
        +update_knowledge(...) Optional[SemanticEntry]
        +delete_knowledge(key) bool
        +search(query, ...) List[MemorySearchResult]
        +search_by_category(category, ...) List[SemanticEntry]
        +search_by_tag(tag, ...) List[SemanticEntry]
        +search_by_source(source, ...) List[SemanticEntry]
        +get_related(key, max_depth) List[SemanticEntry]
        +add_relation(key_a, key_b) bool
        +list_categories() List[str]
        +list_tags() List[str]
        +list_sources() List[str]
        +count_by_category() Dict[str, int]
    }

    class ProceduralMemory {
        +store_procedure(...) Procedure
        +get_procedure(procedure_id) Optional[Procedure]
        +get_procedure_by_name(name) Optional[Procedure]
        +update_procedure(...) Optional[Procedure]
        +delete_procedure(procedure_id) bool
        +activate_procedure(procedure_id) Optional[Procedure]
        +deprecate_procedure(procedure_id) Optional[Procedure]
        +start_execution(procedure_id, ...) Optional[ProcedureExecution]
        +record_step_result(...) Optional[ProcedureExecution]
        +complete_execution(...) Optional[ProcedureExecution]
        +search(query, ...) List[MemorySearchResult]
        +search_by_category(category) List[Procedure]
        +search_by_tag(tag) List[Procedure]
        +get_active_procedures() List[Procedure]
        +get_most_used(limit) List[Procedure]
        +get_highest_success_rate(...) List[Procedure]
        +get_execution_history(procedure_id) List[ProcedureExecution]
    }

    class MemoryManager {
        +working: WorkingMemory
        +episodic: EpisodicMemory
        +semantic: SemanticMemory
        +procedural: ProceduralMemory
        +metrics: MemoryMetrics
        +start()
        +stop()
        +store(key, value, tier, ...) MemoryEntry
        +retrieve(key, tier) Optional[Any]
        +search(query, tiers, ...) List[MemorySearchResult]
        +add_context(content, role, ...) MemoryEntry
        +add_user_message(content, ...) ConversationTurn
        +add_assistant_message(content, ...) ConversationTurn
        +get_messages(include_system) List[Dict]
        +start_episode(task_desc, ...) Episode
        +add_episode_step(...) EpisodeStep
        +complete_episode(outcome, lessons) Optional[Episode]
        +fail_episode(error, lessons) Optional[Episode]
        +store_knowledge(key, content, ...) SemanticEntry
        +search_knowledge(query, ...) List[MemorySearchResult]
        +store_procedure(id, name, ...) Procedure
        +search_procedures(query, ...) List[MemorySearchResult]
        +consolidate() Dict
        +get_stats() Dict
        +on(event, callback)
    }

    BaseMemory <|-- WorkingMemory
    BaseMemory <|-- EpisodicMemory
    BaseMemory <|-- SemanticMemory
    BaseMemory <|-- ProceduralMemory
    MemoryManager o-- WorkingMemory
    MemoryManager o-- EpisodicMemory
    MemoryManager o-- SemanticMemory
    MemoryManager o-- ProceduralMemory
```

## Data Types

### MemoryEntry

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `key` | `str` | required | Unique identifier |
| `value` | `Any` | required | Stored value |
| `memory_type` | `MemoryType` | required | Tier classification |
| `priority` | `MemoryPriority` | `NORMAL` | Eviction priority (1-10) |
| `created_at` | `datetime` | `utcnow()` | Creation timestamp |
| `updated_at` | `datetime` | `utcnow()` | Last modification timestamp |
| `accessed_at` | `Optional[datetime]` | `None` | Last access timestamp |
| `access_count` | `int` | `0` | Total access count |
| `ttl_seconds` | `Optional[float]` | `None` | Time-to-live in seconds |
| `tags` | `Set[str]` | `set()` | Categorization tags |
| `metadata` | `Dict[str, Any]` | `{}` | Arbitrary metadata |
| `embedding` | `Optional[List[float]]` | `None` | Vector embedding |
| `source` | `str` | `""` | Origin description |
| `version` | `int` | `1` | Version counter |
| `checksum` | `Optional[str]` | auto | SHA-256 content hash |

### MemorySearchResult

| Field | Type | Description |
|-------|------|-------------|
| `entry` | `MemoryEntry` | Matched memory entry |
| `score` | `float` | Relevance score (0.0-1.0) |
| `distance` | `Optional[float]` | Vector distance (if applicable) |
| `explanation` | `str` | Human-readable match reason |

### MemoryConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `memory_type` | `MemoryType` | required | Tier classification |
| `max_entries` | `int` | `1000` | Maximum entries before eviction |
| `max_size_bytes` | `int` | `10MB` | Maximum memory size |
| `default_ttl_seconds` | `Optional[float]` | `None` | Default entry TTL |
| `eviction_strategy` | `MemoryEvictionStrategy` | `LRU` | Eviction algorithm |
| `eviction_threshold` | `float` | `0.8` | Size trigger for eviction |
| `enable_embeddings` | `bool` | `False` | Enable vector search |
| `embedding_dimensions` | `int` | `1536` | Embedding vector size |
| `consolidation_interval_seconds` | `float` | `300.0` | Auto-consolidation interval |
| `auto_consolidate` | `bool` | `True` | Enable auto-consolidation |
| `track_access_patterns` | `bool` | `True` | Track access frequency |
| `enable_versioning` | `bool` | `True` | Track entry versions |
| `max_versions` | `int` | `10` | Maximum version history |

### Enums

| Enum | Values | Description |
|------|--------|-------------|
| `MemoryType` | `WORKING`, `EPISODIC`, `SEMANTIC`, `PROCEDURAL` | Tier classification |
| `MemoryPriority` | `LOW(1)`, `NORMAL(5)`, `HIGH(8)`, `CRITICAL(10)` | Eviction priority |
| `MemoryEvictionStrategy` | `LRU`, `LFU`, `TTL`, `PRIORITY`, `COMPOSITE` | Eviction algorithm |
| `EpisodeStatus` | `ACTIVE`, `COMPLETED`, `FAILED`, `ARCHIVED` | Episode lifecycle |
| `ProcedureStatus` | `DRAFT`, `ACTIVE`, `DEPRECATED`, `ARCHIVED` | Procedure lifecycle |
| `StepType` | `ACTION`, `DECISION`, `PARALLEL`, `LOOP`, `CONDITIONAL`, `SUBPROCEDURE` | Step classification |
| `SearchMode` | `VECTOR`, `KEYWORD`, `HYBRID` | Semantic search mode |
| `RetrievalMode` | `TEMPORAL`, `IMPORTANCE`, `SIMILARITY`, `RECENCY`, `FREQUENCY` | Episodic search mode |

## Method Signatures

### BaseMemory

```python
def store(
    self,
    key: str,
    value: Any,
    priority: MemoryPriority = MemoryPriority.NORMAL,
    ttl_seconds: Optional[float] = None,
    tags: Optional[Set[str]] = None,
    metadata: Optional[Dict[str, Any]] = None,
    source: str = "",
) -> MemoryEntry

def retrieve(self, key: str) -> Optional[Any]
def get_entry(self, key: str) -> Optional[MemoryEntry]
def exists(self, key: str) -> bool
def delete(self, key: str) -> bool
def clear(self) -> int
def keys(self) -> List[str]
def values(self) -> List[Any]
def items(self) -> List[MemoryEntry]
def size_bytes(self) -> int
def consolidate(self) -> List[MemoryEntry]
def add_observer(self, observer: MemoryObserver) -> None
def remove_observer(self, observer: MemoryObserver) -> None
```

### WorkingMemory

```python
def add_context(
    self,
    key: str,
    content: str,
    priority: MemoryPriority = MemoryPriority.NORMAL,
    role: str = "system",
    metadata: Optional[Dict[str, Any]] = None,
) -> MemoryEntry

def add_user_message(
    self,
    content: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> ConversationTurn

def add_assistant_message(
    self,
    content: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> ConversationTurn

def add_system_instruction(
    self,
    content: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> ConversationTurn

def get_messages(self, include_system: bool = True) -> List[Dict[str, str]]
def get_token_usage(self) -> Dict[str, Any]
def get_recent_context(self, n_turns: int = 10) -> List[Dict[str, Any]]
def summarize_old_turns(self, max_age_turns: int = 20) -> Optional[str]
def reset(self) -> None
```

### EpisodicMemory

```python
def start_episode(
    self,
    episode_id: str,
    task_description: str,
    importance: float = 0.5,
    tags: Optional[Set[str]] = None,
    metadata: Optional[Dict[str, Any]] = None,
    context_snapshot: Optional[Dict[str, Any]] = None,
) -> Episode

def add_step(
    self,
    episode_id: str,
    action: str,
    input_data: Dict[str, Any],
    output_data: Dict[str, Any],
    success: bool = True,
    error: Optional[str] = None,
    tool_used: Optional[str] = None,
    model_used: Optional[str] = None,
    tokens_used: int = 0,
    cost_usd: float = 0.0,
    duration_ms: Optional[float] = None,
) -> EpisodeStep

def complete_episode(
    self,
    episode_id: str,
    outcome: str,
    lessons: Optional[List[str]] = None,
) -> Episode

def fail_episode(
    self,
    episode_id: str,
    error: str,
    lessons: Optional[List[str]] = None,
) -> Episode

def get_episode(self, episode_id: str) -> Optional[Episode]
def get_episodes_by_status(self, status: EpisodeStatus) -> List[Episode]
def get_episodes_by_tag(self, tag: str) -> List[Episode]
def get_recent_episodes(self, limit: int = 10) -> List[Episode]
def get_successful_episodes(self) -> List[Episode]
def get_failed_episodes(self) -> List[Episode]
def search_by_time_range(self, start: datetime, end: datetime, ...) -> List[Episode]
def get_lessons_learned(self, ...) -> List[Dict[str, Any]]
def archive_episode(self, episode_id: str) -> Optional[Episode]
def delete_episode(self, episode_id: str) -> bool
```

### SemanticMemory

```python
def store_knowledge(
    self,
    key: str,
    content: str,
    category: str = "general",
    source: str = "",
    confidence: float = 1.0,
    tags: Optional[Set[str]] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> SemanticEntry

def retrieve_knowledge(self, key: str) -> Optional[SemanticEntry]

def update_knowledge(
    self,
    key: str,
    content: Optional[str] = None,
    category: Optional[str] = None,
    confidence: Optional[float] = None,
    tags: Optional[Set[str]] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> Optional[SemanticEntry]

def delete_knowledge(self, key: str) -> bool

def search(
    self,
    query: str,
    limit: int = 10,
    memory_type: Optional[MemoryType] = None,
    tags: Optional[Set[str]] = None,
    min_priority: Optional[MemoryPriority] = None,
    mode: SearchMode = SearchMode.HYBRID,
    category: Optional[str] = None,
    min_confidence: float = 0.0,
) -> List[MemorySearchResult]

def search_by_category(self, category: str, limit: int = 50) -> List[SemanticEntry]
def search_by_tag(self, tag: str, limit: int = 50) -> List[SemanticEntry]
def search_by_source(self, source: str, limit: int = 50) -> List[SemanticEntry]
def get_related(self, key: str, max_depth: int = 2) -> List[SemanticEntry]
def add_relation(self, key_a: str, key_b: str) -> bool
def list_categories(self) -> List[str]
def list_tags(self) -> List[str]
def list_sources(self) -> List[str]
def count_by_category(self) -> Dict[str, int]
```

### ProceduralMemory

```python
def store_procedure(
    self,
    procedure_id: str,
    name: str,
    description: str,
    steps: Optional[List[ProcedureStep]] = None,
    category: str = "general",
    tags: Optional[Set[str]] = None,
    input_schema: Optional[Dict[str, Any]] = None,
    output_schema: Optional[Dict[str, Any]] = None,
    prerequisites: Optional[List[str]] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> Procedure

def get_procedure(self, procedure_id: str) -> Optional[Procedure]
def get_procedure_by_name(self, name: str) -> Optional[Procedure]

def update_procedure(
    self,
    procedure_id: str,
    name: Optional[str] = None,
    description: Optional[str] = None,
    steps: Optional[List[ProcedureStep]] = None,
    category: Optional[str] = None,
    tags: Optional[Set[str]] = None,
) -> Optional[Procedure]

def delete_procedure(self, procedure_id: str) -> bool
def activate_procedure(self, procedure_id: str) -> Optional[Procedure]
def deprecate_procedure(self, procedure_id: str) -> Optional[Procedure]

def start_execution(
    self,
    procedure_id: str,
    input_data: Optional[Dict[str, Any]] = None,
) -> Optional[ProcedureExecution]

def record_step_result(
    self,
    execution_id: str,
    step_index: int,
    success: bool,
    output: Optional[Dict[str, Any]] = None,
    error: Optional[str] = None,
    duration_ms: Optional[float] = None,
) -> Optional[ProcedureExecution]

def complete_execution(
    self,
    execution_id: str,
    success: bool,
    output_data: Optional[Dict[str, Any]] = None,
) -> Optional[ProcedureExecution]

def search(
    self,
    query: str,
    limit: int = 10,
    memory_type: Optional[MemoryType] = None,
    tags: Optional[Set[str]] = None,
    min_priority: Optional[MemoryPriority] = None,
    category: Optional[str] = None,
    status: Optional[ProcedureStatus] = None,
) -> List[MemorySearchResult]

def search_by_category(self, category: str) -> List[Procedure]
def search_by_tag(self, tag: str) -> List[Procedure]
def get_active_procedures(self) -> List[Procedure]
def get_most_used(self, limit: int = 10) -> List[Procedure]
def get_highest_success_rate(self, min_executions: int = 5, limit: int = 10) -> List[Procedure]
def get_execution_history(self, procedure_id: str) -> List[ProcedureExecution]
def list_categories(self) -> List[str]
def list_tags(self) -> List[str]
```

### MemoryManager

```python
def __init__(
    self,
    config: Optional[MemoryManagerConfig] = None,
    working_config: Optional[WorkingMemoryConfig] = None,
    token_counter: Optional[Callable[[str], int]] = None,
    embedding_fn: Optional[Callable[[str], List[float]]] = None,
)

def start(self) -> None
def stop(self) -> None

def store(
    self,
    key: str,
    value: Any,
    tier: MemoryTier = MemoryTier.WORKING,
    priority: MemoryPriority = MemoryPriority.NORMAL,
    ttl_seconds: Optional[float] = None,
    tags: Optional[Set[str]] = None,
    metadata: Optional[Dict[str, Any]] = None,
    source: str = "",
) -> MemoryEntry

def retrieve(self, key: str, tier: Optional[MemoryTier] = None) -> Optional[Any]

def search(
    self,
    query: str,
    tiers: Optional[List[MemoryTier]] = None,
    limit: int = 10,
    tags: Optional[Set[str]] = None,
    min_priority: Optional[MemoryPriority] = None,
) -> List[MemorySearchResult]

def consolidate(self) -> Dict[str, Any]
def get_stats(self) -> Dict[str, Any]
def on(self, event: str, callback: Callable[[str, Dict[str, Any]], None]) -> None
```

## Usage Examples

### Working Memory — Basic Usage

```python
from src.memory.working import WorkingMemory, WorkingMemoryConfig
from src.memory.base import MemoryPriority

wm = WorkingMemory(WorkingMemoryConfig(max_tokens=8192))

# Add context
wm.add_context("user_prefs", '{"theme": "dark"}', role="system", priority=MemoryPriority.HIGH)

# Conversation turns
wm.add_user_message("What's the weather?")
wm.add_assistant_message("It's sunny, 72°F.")

# Get messages for LLM
messages = wm.get_messages()
# [{"role": "system", "content": "..."}, {"role": "user", ...}, ...]

# Token usage
usage = wm.get_token_usage()
# {"total_tokens": 42, "available_tokens": 8150, "utilization": 0.005}
```

### Episodic Memory — Task Recording

```python
from src.memory.episodic import EpisodicMemory, RetrievalMode

em = EpisodicMemory()

# Start episode
ep = em.start_episode("ep_001", "Deploy v2.1 to production", importance=0.9, tags={"deploy"})

# Add steps
em.add_step("ep_001", "run_tests", {"suite": "all"}, {"passed": 42, "failed": 0})
em.add_step("ep_001", "build_docker", {"tag": "v2.1"}, {"image": "app:v2.1"})
em.add_step("ep_001", "deploy_k8s", {"namespace": "prod"}, {"status": "running"})

# Complete
em.complete_episode("ep_001", "Deployed successfully", lessons=["Always run full test suite first"])

# Search by importance
results = em.search("deploy", mode=RetrievalMode.IMPORTANCE)

# Get lessons
lessons = em.get_lessons_learned(tags={"deploy"})
```

### Semantic Memory — Knowledge Store

```python
from src.memory.semantic import SemanticMemory, SearchMode

sm = SemanticMemory(embedding_fn=my_embedding_fn)

# Store knowledge
sm.store_knowledge("python_gil", "The GIL prevents true thread parallelism",
                   category="python", confidence=0.95, tags={"threading"})

sm.store_knowledge("asyncio_coro", "asyncio uses cooperative multitasking",
                   category="python", confidence=0.9, tags={"async"})

# Vector search
results = sm.search("python concurrency", mode=SearchMode.VECTOR, limit=5)

# Hybrid search
results = sm.search("threading", mode=SearchMode.HYBRID, category="python")

# Relations
sm.add_relation("python_gil", "asyncio_coro")
related = sm.get_related("python_gil")
```

### Procedural Memory — Workflow Storage

```python
from src.memory.procedural import ProceduralMemory, ProcedureStep, StepType

pm = ProceduralMemory()

# Create procedure
steps = [
    ProcedureStep("s1", StepType.ACTION, "Pull latest code", tool="git", action="pull"),
    ProcedureStep("s2", StepType.ACTION, "Run tests", tool="pytest"),
    ProcedureStep("s3", StepType.CONDITIONAL, "Tests pass?",
                  conditions=[{"field": "s2.output.passed", "op": ">", "value": 0}],
                  branches={"true": "s4", "false": "s5"}),
    ProcedureStep("s4", StepType.ACTION, "Build Docker image", tool="docker"),
    ProcedureStep("s5", StepType.ACTION, "Report failure", tool="slack"),
]

proc = pm.store_procedure("deploy_v2", "Deploy Application", "Standard deploy",
                          steps=steps, category="devops", tags={"ci/cd"})

# Execute
exec = pm.start_execution("deploy_v2", {"branch": "main"})
pm.record_step_result(exec.execution_id, 0, True, output={"status": "ok"})
pm.complete_execution(exec.execution_id, True, {"deployed": "v2.1"})

# Query
procs = pm.get_highest_success_rate(min_executions=5)
```

### MemoryManager — Unified Interface

```python
from src.memory.manager import MemoryManager, MemoryManagerConfig, MemoryTier

manager = MemoryManager()
manager.start()

# Store in specific tier
manager.store("key", {"data": 1}, tier=MemoryTier.WORKING)
manager.store_knowledge("fact", "Water boils at 100°C", category="science")

# Cross-tier search
results = manager.search("boiling point", limit=5)

# Episode lifecycle
ep = manager.start_episode("Test feature X", importance=0.7)
manager.add_episode_step("tested", {"feature": "X"}, {"result": "pass"})
manager.complete_episode("Feature X tested", lessons=["Works correctly"])

# Stats
stats = manager.get_stats()
# {"working": {...}, "episodic": {...}, "semantic": {...}, "procedural": {...}, "manager": {...}}

manager.stop()
```
