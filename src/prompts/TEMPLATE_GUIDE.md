# Template Guide

> Version 1.0.0 | Last updated: 2026-07-21

---

## Overview

Templates are the foundation of the Prompt Engineering System. They provide a
structured, reusable way to define prompts with dynamic content, conditional
logic, loops, and composable partials.

---

## Template Rendering Flow

```mermaid
flowchart TD
    A[Receive Template String] --> B[Tokenize Template]
    B --> C{Parse Success?}
    C -- Yes --> D[Build AST]
    C -- No --> E[Return Parse Error]
    D --> F[Resolve Variables]
    F --> G[Execute Filters]
    G --> H[Resolve Partials]
    H --> I{Has Layout?}
    I -- Yes --> J[Apply Layout Inheritance]
    I -- No --> K[Render Final Output]
    J --> K
    K --> L[Post-process Output]
    L --> M[Validate Result]
    M --> N{Valid?}
    N -- Yes --> O[Return Rendered String]
    N -- No --> P[Return Validation Error]
```

---

## Variable Interpolation

```mermaid
flowchart LR
    subgraph "Template"
        T["Hello {{name}}, your score is {{score | round(2)}}"]
    end

    subgraph "Context"
        C1["name: 'Alice'"]
        C2["score: 9.876"]
    end

    subgraph "Rendering"
        R1["Resolve variable 'name' → 'Alice'"]
        R2["Resolve variable 'score' → 9.876"]
        R3["Apply filter 'round(2)' → 9.88"]
    end

    subgraph "Output"
        O["Hello Alice, your score is 9.88"]
    end

    T --> R1
    T --> R2
    C1 --> R1
    C2 --> R2
    R2 --> R3
    R1 --> O
    R3 --> O
```

---

## Syntax Reference

### Variable Interpolation

```
{{ variable_name }}
{{ object.property }}
{{ list[0] }}
{{ dict['key'] }}
```

### Filters

Filters transform variables using pipe syntax. Multiple filters chain left-to-right.

```
{{ text | upper }}
{{ text | truncate(100) }}
{{ text | default('N/A') }}
{{ list | join(', ') }}
{{ number | round(2) }}
{{ text | regex_replace('\\s+', ' ') }}
```

### Conditional Blocks

```
{% if condition %}
  Output when condition is true
{% elif alternative %}
  Output when alternative is true
{% else %}
  Default output
{% endif %}
```

### Loops

```
{% for item in items %}
  {{ item.name }}: {{ item.value }}
{% endfor %}

{% for item in items %}
  {{ loop.index }}. {{ item }}
{% if not loop.last %}, {% endif %}
{% endfor %}
```

### Partials (Include Other Templates)

```
{% partial 'header' %}
This is the main content area.
{% partial 'footer' %}
```

### Layout Inheritance

```jinja2
{# base_layout.j2 #}
<html>
  <head><title>{% block title %}Default{% endblock %}</title></head>
  <body>{% block content %}{% endblock %}</body>
</html>
```

```jinja2
{# child_template.j2 #}
{% extends 'base_layout.j2' %}
{% block title %}My Page{% endblock %}
{% block content %}
  <h1>Hello {{ name }}</h1>
{% endblock %}
```

---

## Composition Patterns

### Pattern: Role-Content Composition

Combine system instructions with user content:

```
{% set system_prompt %}
You are a helpful assistant specializing in {{ domain }}.
Always respond in {{ language | default('English') }}.
{% endset %}

{% set user_prompt %}
{{ user_query }}

Context: {{ context | default('None') }}
{% endset %}

{{ compose_role('system', system_prompt) }}
{{ compose_role('user', user_prompt) }}
```

### Pattern: Few-Shot Example Injection

Dynamically select examples based on task type:

```
{% set examples = select_examples(task_type, max_shots=3) %}
{% for example in examples %}
{{ compose_role('user', example.input) }}
{{ compose_role('assistant', example.output) }}
{% endfor %}

{{ compose_role('user', current_query) }}
```

### Pattern: Chain-of-Thought Prompting

```
{{ compose_role('system', 'You are a careful reasoning assistant.') }}
{{ compose_role('user', question) }}

{{ compose_role('assistant', 'Let me think step by step.') }}

{% for step in reasoning_steps %}
Step {{ loop.index }}: {{ step }}
{% endfor %}
```

### Pattern: Multi-Turn Conversation

```
{% for turn in conversation_history %}
{{ compose_role(turn.role, turn.content) }}
{% endfor %}
{{ compose_role('user', current_input) }}
```

### Pattern: Conditional Chain-of-Thought

```
{% if requires_reasoning %}
Let me break this down:
1. First, I need to identify the key components...
2. Then, I'll analyze the relationships...
3. Finally, I'll synthesize my answer...
{% endif %}
{{ compose_role('user', query) }}
```

---

## Built-in Filters Reference

| Filter | Input | Output | Description |
|---|---|---|---|
| `upper` | `str` | `str` | Convert to uppercase |
| `lower` | `str` | `str` | Convert to lowercase |
| `capitalize` | `str` | `str` | Capitalize first letter |
| `truncate(n)` | `str` | `str` | Truncate to n characters |
| `wrap(n)` | `str` | `str` | Wrap at n characters |
| `default(val)` | `any` | `any` | Default if None/empty |
| `join(sep)` | `list` | `str` | Join list with separator |
| `split(sep)` | `str` | `list` | Split string |
| `round(n)` | `float` | `float` | Round to n decimals |
| `json` | `any` | `str` | JSON serialize |
| `regex_replace(p, r)` | `str` | `str` | Regex replacement |
| `word_count` | `str` | `int` | Count words |
| `token_estimate` | `str` | `int` | Estimate token count |
| `dedent` | `str` | `str` | Remove common indentation |
| `strip` | `str` | `str` | Strip whitespace |
| `md_code_block` | `str` | `str` | Wrap in markdown code block |

---

## Advanced Features

### Template Variables with Defaults and Validation

```python
from src.prompts.template_renderer import VariableSpec

variables = [
    VariableSpec(name="task", required=True, type=str),
    VariableSpec(name="temperature", required=False, type=float, default=0.7),
    VariableSpec(name="max_tokens", required=False, type=int, default=1024),
]
```

### Custom Filters

```python
renderer = TemplateRenderer()

@renderer.filter("summarize")
def summarize_filter(text: str, max_sentences: int = 3) -> str:
    sentences = text.split('. ')
    return '. '.join(sentences[:max_sentences]) + '.'

renderer.register_filter("summarize", summarize_filter)
```

### Custom Helpers

```python
@renderer.helper("format_examples")
def format_examples(examples: list[dict], separator: str = "\n\n") -> str:
    parts = []
    for ex in examples:
        parts.append(f"Input: {ex['input']}\nOutput: {ex['output']}")
    return separator.join(parts)
```

---

## Template Validation

Templates are validated before rendering:

```mermaid
flowchart TD
    A[Template String] --> B[Syntax Validation]
    B --> C{Syntax OK?}
    C -- No --> D[SyntaxError]
    C -- Yes --> E[Variable Check]
    E --> F{All required vars present?}
    F -- No --> G[MissingVariableError]
    F -- Yes --> H[Filter Check]
    H --> I{All filters exist?}
    I -- No --> J[UnknownFilterError]
    I -- Yes --> K[Partial Check]
    K --> L{All partials resolvable?}
    L -- No --> M[MissingPartialError]
    L -- Yes --> N[Valid Template]
```
