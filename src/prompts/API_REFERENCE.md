# API Reference — Prompts Module

> Version 1.0.0 | Last updated: 2026-07-21

---

## Module Overview

The `src.prompts` module exposes a public API for building, rendering,
optimizing, and executing LLM prompts. All public interfaces are accessible
through the `PromptEngine` facade.

---

## Class Diagram

```mermaid
classDiagram
    class PromptEngine {
        +__init__(config: EngineConfig)
        +build_prompt(template_id: str, variables: dict) Prompt
        +execute(prompt: Prompt, config: ExecutionConfig) PromptResult
        +optimize(prompt: Prompt, constraints: OptimizationConstraints) OptimizedPrompt
        +validate(prompt: Prompt) ValidationResult
        +batch_execute(prompts: list~Prompt~, config: ExecutionConfig) list~PromptResult~
        +register_hook(event: str, callback: Callable) void
        +unregister_hook(event: str, callback: Callable) void
        +get_template_library() TemplateLibrary
        +get_chain_executor() ChainExecutor
        +get_optimizer() PromptOptimizer
        +get_safety() SafetyInterceptor
    }

    class EngineConfig {
        +template_dir: str
        +enable_safety: bool
        +enable_optimization: bool
        +max_chain_steps: int
        +timeout: int
        +log_level: str
    }

    class Prompt {
        +id: str
        +content: str
        +role: str
        +variables: dict
        +metadata: PromptMetadata
        +token_count: int
        +template_id: Optional~str~
        +to_message() Message
        +to_messages() list~Message~
        +clone(overrides: dict) Prompt
    }

    class PromptMetadata {
        +template_id: str
        +version: str
        +rendered_at: datetime
        +optimization_score: Optional~float~
        +safety_score: Optional~float~
        +tags: list~str~
    }

    class PromptResult {
        +prompt: Prompt
        +response: str
        +usage: TokenUsage
        +latency_ms: float
        +model: str
        +metadata: dict
        +is_error: bool
        +error: Optional~str~
    }

    class TokenUsage {
        +prompt_tokens: int
        +completion_tokens: int
        +total_tokens: int
        +estimated_cost: float
    }

    class ValidationState {
        +is_safe: bool
        +violations: list~Violation~
        +warnings: list~str~
        +score: float
    }

    class OptimizedPrompt {
        +original: Prompt
        +optimized: Prompt
        +improvements: list~Improvement~
        +quality_score: float
        +token_savings: int
        +optimization_strategy: str
    }

    PromptEngine --> EngineConfig
    PromptEngine ..> Prompt
    PromptEngine ..> PromptResult
    PromptEngine ..> OptimizedPrompt
    PromptEngine ..> ValidationState
    Prompt --> PromptMetadata
    PromptResult --> TokenUsage
    OptimizedPrompt --> Prompt
```

---

## PromptEngine

### Constructor

```python
PromptEngine(config: EngineConfig | None = None) -> PromptEngine
```

Create a new prompt engine instance.

```python
from src.prompts import PromptEngine, EngineConfig

engine = PromptEngine(EngineConfig(
    template_dir="./templates",
    enable_safety=True,
    enable_optimization=True,
    max_chain_steps=20,
    timeout=30,
    log_level="INFO",
))
```

### build_prompt

```python
build_prompt(
    template_id: str,
    variables: dict[str, Any] | None = None,
    overrides: dict | None = None,
) -> Prompt
```

Build a prompt from a registered template.

**Parameters:**

| Name | Type | Description |
|---|---|---|
| `template_id` | `str` | Registered template identifier |
| `variables` | `dict` | Template variables |
| `overrides` | `dict` | Override prompt metadata |

**Returns:** `Prompt` — The rendered prompt object.

**Raises:**
- `TemplateNotFoundError` — Template ID not registered
- `RenderError` — Template rendering failed
- `ValidationError` — Missing required variables

### execute

```python
execute(
    prompt: Prompt,
    config: ExecutionConfig | None = None,
) -> PromptResult
```

Execute a prompt against an LLM provider.

**Parameters:**

| Name | Type | Description |
|---|---|---|
| `prompt` | `Prompt` | The prompt to execute |
| `config` | `ExecutionConfig` | Execution configuration override |

**Returns:** `PromptResult` — Execution result with response and metadata.

### optimize

```python
optimize(
    prompt: Prompt,
    constraints: OptimizationConstraints | None = None,
) -> OptimizedPrompt
```

Optimize a prompt for quality and token efficiency.

**Parameters:**

| Name | Type | Description |
|---|---|---|
| `prompt` | `Prompt` | The prompt to optimize |
| `constraints` | `OptimizationConstraints` | Optimization constraints |

**Returns:** `OptimizedPrompt` — Optimized prompt with improvement details.

### validate

```python
validate(prompt: Prompt) -> ValidationState
```

Validate a prompt for safety and quality issues.

**Returns:** `ValidationState` — Validation results with safety scores.

### batch_execute

```python
batch_execute(
    prompts: list[Prompt],
    config: ExecutionConfig | None = None,
) -> list[PromptResult]
```

Execute multiple prompts concurrently.

---

## API Call Flow

```mermaid
flowchart TD
    A[Client Code] --> B[PromptEngine.build_prompt]
    B --> C{Template exists?}
    C -- No --> D[TemplateNotFoundError]
    C -- Yes --> E[TemplateLibrary.get]
    E --> F[TemplateRenderer.render]
    F --> G{Render success?}
    G -- No --> H[RenderError]
    G -- Yes --> I[Return Prompt object]

    A --> J[PromptEngine.execute]
    J --> K[SafetyInterceptor.check]
    K --> L{Safe?}
    L -- No --> M[SafetyViolationError]
    L -- Yes --> N[PromptOptimizer.optimize]
    N --> O[LLM Provider]
    O --> P[SafetyInterceptor.check_response]
    P --> Q{Safe?}
    Q -- No --> R[Filter / Block]
    Q -- Yes --> S[Return PromptResult]

    A --> T[PromptEngine.execute via Chain]
    T --> U[ChainExecutor.execute]
    U --> V[For each step]
    V --> W[Resolve dependencies]
    W --> X[Execute step]
    X --> Y{More steps?}
    Y -- Yes --> V
    Y -- No --> Z[Return ChainResult]
```

---

## Error Handling Flow

```mermaid
flowchart TD
    E[Error Occurs] --> F{Error Type}
    F -->|TemplateError| G[Log + Return TemplateError]
    F -->|RenderError| H[Log + Return RenderError]
    F -->|SafetyError| I[Log violation + Return SafetyError]
    F -->|ChainError| J{Retries remaining?}
    J -- Yes --> K[Retry with backoff]
    K --> L{Success?}
    L -- Yes --> M[Continue chain]
    L -- No --> J
    J -- No --> N{Fallback template?}
    N -- Yes --> O[Execute fallback]
    N -- No --> P[Mark step failed]
    P --> Q{Error handler registered?}
    Q -- Yes --> R[Execute handler]
    Q -- No --> S[Abort chain]
    F -->|TimeoutError| T[Cancel step + Log]
    F -->|TokenLimitError| U[Auto-compress + Retry]
```

---

## Template Syntax Reference

### Variable Interpolation

```
{{ variable }}
{{ object.property }}
{{ list[0] }}
{{ dict['key'] }}
{{ variable | filter }}
{{ variable | filter(arg) }}
```

### Control Flow

```
{% if condition %}...{% endif %}
{% if condition %}...{% elif other %}...{% else %}...{% endif %}
{% for item in items %}...{% endfor %}
{% set variable = expression %}
{% include 'template_name' %}
{% extends 'base_layout' %}
{% block name %}...{% endblock %}
```

### Built-in Functions

```
{{ range(1, 10) }}
{{ len(list) }}
{{ join(list, ', ') }}
{{ dict(key='value') }}
{{ now() }}
{{ caller() }}
```

---

## Chain Configuration

### ChainDefinition

```python
ChainDefinition(
    id: str,
    name: str,
    steps: list[ChainStep],
    variables: dict[str, Any] | None = None,
    error_handlers: list[ErrorHandler] | None = None,
    max_retries: int = 3,
    timeout: int = 300,
)
```

### ChainStep

```python
ChainStep(
    id: str,
    template_id: str,
    depends_on: list[str] | None = None,
    transform: Callable | None = None,
    condition: Callable | None = None,
    timeout: int = 60,
    retries: int = 0,
    fallback_template_id: str | None = None,
)
```

### Example Chain

```python
from src.prompts.chains import ChainDefinition, ChainStep

analysis_chain = ChainDefinition(
    id="document-analysis",
    name="Document Analysis Pipeline",
    steps=[
        ChainStep(
            id="extract",
            template_id="extraction-prompt",
            timeout=30,
        ),
        ChainStep(
            id="analyze",
            template_id="analysis-prompt",
            depends_on=["extract"],
            timeout=60,
        ),
        ChainStep(
            id="summarize",
            template_id="summary-prompt",
            depends_on=["analyze"],
            condition=lambda state: state["analyze"]["quality"] > 0.7,
        ),
    ],
    variables={"document": ""},
    max_retries=2,
)
```

---

## OptimizationConstraints

```python
OptimizationConstraints(
    max_tokens: int | None = None,
    target_quality_score: float | None = None,
    preserve_structure: bool = True,
    preserve_examples: bool = True,
    strategies: list[str] | None = None,
    max_iterations: int = 5,
)
```

### Available Strategies

| Strategy | Description |
|---|---|
| `redundancy_elimination` | Remove duplicate instructions |
| `instruction_consolidation` | Merge related instructions |
| `example_pruning` | Remove low-value examples |
| `structural_simplification` | Simplify complex template structures |
| `token_compression` | Compress verbose text |

---

## ExecutionConfig

```python
ExecutionConfig(
    model: str | None = None,
    temperature: float = 0.7,
    max_tokens: int = 1024,
    top_p: float = 1.0,
    frequency_penalty: float = 0.0,
    presence_penalty: float = 0.0,
    stop: list[str] | None = None,
    timeout: int = 60,
    retry_count: int = 3,
    retry_delay: float = 1.0,
    enable_safety: bool = True,
    enable_optimization: bool = False,
)
```

---

## Safety API

### SafetyInterceptor

```python
class SafetyInterceptor:
    def check(self, prompt: Prompt) -> ValidationState:
        """Check prompt for safety violations."""
    
    def check_response(self, response: str) -> ValidationState:
        """Check LLM response for safety violations."""
    
    def add_detector(self, detector: SafetyDetector) -> None:
        """Register a custom safety detector."""
    
    def add_filter(self, filter: ContentFilter) -> None:
        """Register a content filter."""
    
    def get_violations(self, prompt: Prompt) -> list[Violation]:
        """Get detailed violation list for a prompt."""
```

### InjectionDetector

```python
class InjectionDetector:
    def detect(self, text: str) -> list[Threat]:
        """Detect injection attempts in text."""
    
    def score_risk(self, text: str) -> float:
        """Score 0.0-1.0 risk level."""
    
    def add_pattern(self, pattern: InjectionPattern) -> None:
        """Register a custom injection pattern."""
```

### ContentFilter

```python
class ContentFilter:
    def filter(self, text: str) -> FilterResult:
        """Filter text against configured categories."""
    
    def is_safe(self, text: str) -> bool:
        """Quick boolean safety check."""
```

---

## Error Types

| Error | Description |
|---|---|
| `TemplateNotFoundError` | Template ID not registered |
| `RenderError` | Template rendering failed |
| `ValidationError` | Prompt validation failed |
| `SafetyViolationError` | Safety check detected violations |
| `ChainExecutionError` | Chain step execution failed |
| `OptimizationError` | Optimization process failed |
| `TokenLimitError` | Token budget exceeded |
| `TimeoutError` | Execution timed out |

---

## Events and Hooks

Register callbacks for prompt lifecycle events:

```python
engine.register_hook("before_render", lambda template, vars: ...)
engine.register_hook("after_render", lambda prompt: ...)
engine.register_hook("before_execute", lambda prompt: ...)
engine.register_hook("after_execute", lambda result: ...)
engine.register_hook("on_safety_violation", lambda violation: ...)
engine.register_hook("on_optimization", lambda optimization: ...)
```
