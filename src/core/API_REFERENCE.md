# Core API Reference

Complete reference for all public types, interfaces, and utilities in `src/core/`.

## Type Hierarchy

```mermaid
classDiagram
    direction TB

    class AgentState {
        <<enum>>
        IDLE
        PLANNING
        THINKING
        ACTING
        OBSERVING
        REFLECTING
        ERROR
        DONE
    }

    class LoopState {
        <<enum>>
        IDLE
        RUNNING
        PAUSED
        CHECKPOINTING
        ERROR
        COMPLETED
        ABORTED
    }

    class GraphNodeStatus {
        <<enum>>
        PENDING
        RUNNING
        COMPLETED
        FAILED
        SKIPPED
    }

    class ToolStatus {
        <<enum>>
        HEALTHY
        DEGRADED
        UNHEALTHY
        UNKNOWN
    }

    class ModelCapability {
        <<enum>>
        TEXT_GENERATION
        VISION
        CODE_GENERATION
        FUNCTION_CALLING
        STREAMING
        EMBEDDINGS
    }

    class SafetyLevel {
        <<enum>>
        LOW
        MEDIUM
        HIGH
        MAXIMUM
    }

    class TokenUsage {
        +prompt_tokens: int
        +completion_tokens: int
        +total_tokens: int
        +estimated_cost_usd: float
    }

    class ModelConfig {
        +model_id: str
        +provider: str
        +api_key_env: str
        +base_url: Optional~str~
        +max_context_window: int
        +supports_streaming: bool
        +supports_function_calling: bool
        +capabilities: List~ModelCapability~
        +cost_per_1k_input: float
        +cost_per_1k_output: float
    }

    class ToolConfig {
        +tool_id: str
        +name: str
        +description: str
        +capabilities: List~str~
        +timeout_seconds: float
        +max_retries: int
    }

    class AgentConfig {
        +agent_id: str
        +name: str
        +model_id: str
        +system_prompt: str
        +max_steps: int
        +token_budget: int
        +time_budget_seconds: float
        +tools: List~str~
        +temperature: float
    }

    class LoopConfig {
        +loop_id: str
        +max_iterations: int
        +token_budget: int
        +time_budget_seconds: float
        +checkpoint_interval: int
        +retry_max: int
        +circuit_breaker_threshold: int
    }

    class GraphConfig {
        +graph_id: str
        +name: str
        +description: str
        +max_concurrent_nodes: int
        +node_timeout_seconds: float
        +graph_timeout_seconds: float
        +retry_policy: str
    }

    class Event {
        +event_id: str
        +timestamp: datetime
        +source: str
        +event_type: str
        +data: Dict
    }

    class Checkpoint {
        +checkpoint_id: str
        +timestamp: datetime
        +state: Dict
        +metadata: Dict
    }

    class EvalResult {
        +task_id: str
        +score: float
        +metrics: Dict~str,float~
        +latency_ms: float
        +token_usage: Optional~TokenUsage~
        +timestamp: datetime
        +metadata: Dict
    }
```

## Interfaces

### ModelProvider

```python
class ModelProvider(Protocol):
    """Interface for invoking LLM models."""

    @property
    def model_id(self) -> str: ...

    @property
    def config(self) -> ModelConfig: ...

    async def generate(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> str:
        """Generate a completion from the model."""

    async def generate_stream(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        """Stream a completion from the model."""

    async def count_tokens(self, text: str) -> int:
        """Count tokens in the given text."""

    def estimate_cost(self, usage: TokenUsage) -> float:
        """Estimate cost in USD for the given token usage."""

    async def health_check(self) -> bool:
        """Check if the model provider is available."""
```

**Usage:**
```python
from src.core.interfaces import ModelProvider

async def call_model(provider: ModelProvider, task: str) -> str:
    messages = [{"role": "user", "content": task}]
    return await provider.generate(messages, temperature=0.3)

# Check availability before calling
if await provider.health_check():
    result = await call_model(provider, "Write a sorting algorithm")
```

### Agent

```python
class Agent(Protocol):
    """Interface for AI agents with lifecycle hooks."""

    @property
    def agent_id(self) -> str: ...

    @property
    def state(self) -> AgentState: ...

    @property
    def config(self) -> AgentConfig: ...

    async def init(self, context: Dict[str, Any]) -> None: ...
    async def think(self, observation: Dict[str, Any]) -> Dict[str, Any]: ...
    async def act(self, plan: Dict[str, Any]) -> Dict[str, Any]: ...
    async def observe(self, action_result: Dict[str, Any]) -> Dict[str, Any]: ...
    async def finish(self) -> Dict[str, Any]: ...
    async def run(self, task: str, **kwargs: Any) -> Dict[str, Any]: ...
    def on_event(self, handler: Callable[[Event], None]) -> None: ...
```

**Usage:**
```python
from src.core.types import AgentState, Event

async def run_agent(agent: Agent, task: str) -> Dict:
    # Register event listener
    agent.on_event(lambda e: print(f"[{e.event_type}] {e.data}"))

    # Full lifecycle
    result = await agent.run(task)
    assert agent.state == AgentState.DONE
    return result
```

### Tool

```python
class Tool(Protocol):
    """Interface for tools that agents can use."""

    @property
    def tool_id(self) -> str: ...

    @property
    def name(self) -> str: ...

    @property
    def description(self) -> str: ...

    @property
    def status(self) -> ToolStatus: ...

    async def execute(self, input_data: Dict[str, Any]) -> Dict[str, Any]: ...
    async def validate_input(self, input_data: Dict[str, Any]) -> bool: ...
    def get_schema(self) -> Dict[str, Any]: ...
    async def health_check(self) -> bool: ...
```

**Usage:**
```python
from src.core.types import ToolStatus

async def safe_execute(tool: Tool, data: Dict) -> Optional[Dict]:
    if tool.status != ToolStatus.HEALTHY:
        raise RuntimeError(f"Tool {tool.name} is {tool.status.value}")
    if not await tool.validate_input(data):
        raise ValueError(f"Invalid input for {tool.name}")
    return await tool.execute(data)

# Inspect tool schema for LLM function calling
schema = tool.get_schema()
print(schema)  # {"parameters": {...}, "returns": {...}}
```

### Loop

```python
class Loop(Protocol):
    """Interface for deterministic agent loops."""

    @property
    def loop_id(self) -> str: ...

    @property
    def state(self) -> LoopState: ...

    @property
    def config(self) -> LoopConfig: ...

    async def step(self, state: Dict[str, Any]) -> Dict[str, Any]: ...
    def should_continue(self, state: Dict[str, Any]) -> bool: ...
    async def checkpoint(self) -> Checkpoint: ...
    async def resume(self, checkpoint: Checkpoint) -> None: ...
    def on_event(self, handler: Callable[[Event], None]) -> None: ...
```

**Usage:**
```python
from src.core.types import LoopState

async def run_loop(loop: Loop, initial_state: Dict) -> Dict:
    current = initial_state
    while loop.should_continue(current):
        current = await loop.step(current)
        # Periodic checkpointing
        cp = await loop.checkpoint()
        print(f"Saved checkpoint: {cp.checkpoint_id}")
    return current
```

### Graph

```python
class Graph(Protocol):
    """Interface for workflow graphs."""

    @property
    def graph_id(self) -> str: ...

    @property
    def config(self) -> GraphConfig: ...

    async def validate(self) -> bool: ...
    async def execute(self, input_data: Dict[str, Any]) -> Dict[str, Any]: ...
    async def get_node(self, node_id: str) -> GraphNode: ...
    def get_execution_trace(self) -> List[Dict[str, Any]]: ...
```

**Usage:**
```python
async def run_workflow(graph: Graph, task: Dict) -> Dict:
    if not await graph.validate():
        raise ValueError("Graph has cycles or invalid nodes")
    result = await graph.execute(task)
    trace = graph.get_execution_trace()
    print(f"Completed {len(trace)} node executions")
    return result
```

### Memory

```python
class Memory(Protocol):
    """Interface for agent memory systems."""

    async def store(self, key: str, value: Any,
                    metadata: Optional[Dict[str, Any]] = None) -> None: ...
    async def retrieve(self, key: str) -> Optional[Any]: ...
    async def search(self, query: str, limit: int = 10) -> List[Dict[str, Any]]: ...
    async def consolidate(self) -> None: ...
```

**Usage:**
```python
async def use_memory(memory: Memory) -> None:
    await memory.store("decision_1", {"action": "search", "reason": "need info"})
    result = await memory.retrieve("decision_1")
    similar = await memory.search("search decisions", limit=5)
```

### Evaluator

```python
class Evaluator(Protocol):
    """Interface for evaluation metrics."""

    @property
    def metric_name(self) -> str: ...

    async def score(self, prediction: str, reference: str,
                    context: Optional[Dict[str, Any]] = None) -> float: ...
    async def batch_score(self, predictions: List[str], references: List[str],
                          contexts: Optional[List[Dict[str, Any]]] = None) -> List[float]: ...
```

**Usage:**
```python
from src.core.types import EvalResult

async def evaluate(evaluator: Evaluator, prediction: str, reference: str) -> EvalResult:
    score = await evaluator.score(prediction, reference)
    return EvalResult(
        task_id="eval_001",
        score=score,
        metrics={evaluator.metric_name: score},
    )
```

## ConfigManager

```python
class ConfigManager:
    """Configuration management with multi-source loading and hot-reload."""

    def __init__(
        self,
        base_dir: Optional[str] = None,
        environment: Optional[str] = None,
        auto_expand_env: bool = True,
    ) -> None: ...

    def add_source(self, path: str, format: Optional[ConfigFormat] = None,
                   priority: int = 0, watch: bool = False) -> None: ...
    def add_env_source(self, prefix: str = "MAE_") -> None: ...
    def set_override(self, key: str, value: Any) -> None: ...
    def set_overrides(self, data: Dict[str, Any]) -> None: ...
    def load(self) -> Dict[str, Any]: ...
    def get(self, key: str, default: Any = None, required: bool = False) -> Any: ...
    def get_typed(self, key: str, expected_type: Type[T],
                  default: Optional[T] = None) -> T: ...
    def get_section(self, section: str) -> Dict[str, Any]: ...
    def validate(self, schema_name: Optional[str] = None) -> List[ConfigValidation]: ...
    def export(self, format: ConfigFormat = ConfigFormat.YAML) -> str: ...
    def snapshot(self) -> Dict[str, Any]: ...
    def on_change(self, callback: Callable[[Dict[str, Any]], None]) -> None: ...
    def start_watching(self) -> None: ...
    def stop_watching(self) -> None: ...
```

## Registry

```python
class Registry:
    """Generic registry for storing and retrieving named components."""

    def __init__(self, name: str = "default") -> None: ...
    def register(self, key: str, item: Any, **metadata: Any) -> None: ...
    def get(self, key: str) -> Optional[Any]: ...
    def has(self, key: str) -> bool: ...
    def list_keys(self) -> List[str]: ...
    def list_items(self) -> Dict[str, Any]: ...
    def get_metadata(self, key: str) -> Dict[str, Any]: ...
    def unregister(self, key: str) -> bool: ...
    def clear(self) -> None: ...
```

**Global registries:**
- `model_registry` — registered `ModelProvider` instances
- `tool_registry` — registered `Tool` instances
- `agent_registry` — registered `Agent` factory/configs
- `graph_registry` — registered `Graph` workflow definitions
- `prompt_registry` — registered prompt templates

## New Core Utilities

### EventBus (`events.py`)

```python
class EventBus:
    """Async publish/subscribe event bus with filtering and history."""

    def __init__(self, max_history: int = 1000) -> None: ...
    async def publish(self, event: Event) -> None: ...
    def subscribe(self, event_type: str, handler: Callable) -> str: ...
    def subscribe_many(self, event_types: List[str], handler: Callable) -> str: ...
    def unsubscribe(self, subscription_id: str) -> bool: ...
    def add_filter(self, filter_fn: Callable[[Event], bool]) -> str: ...
    def get_history(self, event_type: Optional[str] = None,
                    limit: int = 50) -> List[Event]: ...
    async def shutdown(self) -> None: ...
```

### Exception Hierarchy (`exceptions.py`)

```
MAEError (base)
├── ModelError
│   ├── ModelNotFoundError
│   ├── ModelTimeoutError
│   ├── ModelRateLimitError
│   └── ModelAuthError
├── AgentError
│   ├── AgentConfigError
│   ├── AgentStateError
│   └── AgentBudgetExceededError
├── ToolError
│   ├── ToolNotFoundError
│   ├── ToolExecutionError
│   └── ToolValidationError
├── GraphError
│   ├── GraphCycleError
│   ├── GraphNodeError
│   └── GraphTimeoutError
├── StorageError
│   ├── StorageNotFoundError
│   └── StorageCorruptionError
├── ConfigError
│   ├── ConfigNotFoundError
│   └── ConfigValidationError
└── SerializationError
    ├── SerializationTypeError
    └── SerializationSchemaError
```

### Middleware (`middleware.py`)

```python
class Middleware(Protocol):
    """Interface for composable middleware."""

    async def process_request(self, request: Dict[str, Any]) -> Dict[str, Any]: ...
    async def process_response(self, response: Dict[str, Any]) -> Dict[str, Any]: ...
    async def handle_error(self, error: Exception) -> Optional[Dict[str, Any]]: ...

class MiddlewareChain:
    """Manages ordered middleware stack with compose/execute."""

    def __init__(self) -> None: ...
    def add(self, middleware: Middleware, priority: int = 0) -> None: ...
    def remove(self, middleware: Middleware) -> bool: ...
    async def execute(self, request: Dict[str, Any],
                      handler: Callable) -> Dict[str, Any]: ...
    def compose(self, *middlewares: Middleware) -> MiddlewareChain: ...
```
