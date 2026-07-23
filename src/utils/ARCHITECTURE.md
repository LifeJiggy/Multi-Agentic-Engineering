# Utils Architecture

## Overview

The `utils` package provides the foundational infrastructure for the Multi-Agent
Engineering System. Every higher-level module (agents, tools, pipelines) depends
on these utilities for parsing, validation, tokenization, text processing,
caching, async orchestration, formatting, and debugging.

## Module Dependency Graph

```mermaid
graph TD
    subgraph "utils package"
        A["__init__.py"]
        B["parser.py"]
        C["validator.py"]
        D["tokenizer.py"]
        E["text.py"]
        F["crypto.py"]
        G["logger.py"]
        H["cache_utils.py"]
        I["async_utils.py"]
        J["format_utils.py"]
        K["debug_utils.py"]
    end

    A --> B
    A --> C
    A --> D
    A --> E
    A --> F
    A --> G
    A --> H
    A --> I
    A --> J
    A --> K

    D -->|"token counting"| B
    E -->|"text splitting"| D
    G -->|"structured logging"| F
    I -->|"retry/backoff"| G
    H -->|"cache logging"| G
    J -->|"format parsing"| B
    K -->|"profiling"| G
    K -->|"memory stats"| H

    style A fill:#e1f5fe
    style B fill:#fff3e0
    style C fill:#fff3e0
    style D fill:#fff3e0
    style E fill:#fff3e0
    style F fill:#fce4ec
    style G fill:#f3e5f5
    style H fill:#e8f5e9
    style I fill:#e8f5e9
    style J fill:#e8f5e9
    style K fill:#e8f5e9
```

## Class Diagram — All Utility Components

```mermaid
classDiagram
    class JSONParser {
        +schema: dict
        +strict: bool
        +parse(text): ParseResult
        +parse_file(path): ParseResult
        +stream_lines(source): Iterator~ParseResult~
        +stream_array(text): Iterator~ParseResult~
    }

    class XMLParser {
        +default_namespace: str
        +parse(text): ParseResult
        +find(root, xpath): List~Element~
        +to_dict(element): dict
        +to_string(element): str
    }

    class MarkdownParser {
        +extract_frontmatter(text): Frontmatter
        +parse_tables(text): List~MarkdownTable~
        +extract_code_blocks(text): List~CodeBlock~
        +parse_document(text): dict
    }

    class InputValidator {
        +validate_all(data, rules): ValidationReport
        +validate_each(items, validator): ValidationReport
        +chain(value, validators): ValidationReport
    }

    class TokenCounter {
        +tokenizer: BaseTokenizer
        +model_name: str
        +count(text): int
        +truncate(text, max_tokens): str
        +estimate_cost(input, output): float
    }

    class TokenBudgetManager {
        +max_input_tokens: int
        +max_total_cost: float
        +can_afford(input, output): bool
        +record(input, output): float
        +summary(): dict
    }

    class TextSplitter {
        +config: SplitConfig
        +split(text): List~str~
        +split_with_indices(text): List~tuple~
    }

    class TextCleaner {
        +add_step(fn): TextCleaner
        +clean(text): str
    }

    class TextSimilarity {
        +jaccard(a, b): float$
        +levenshtein_distance(a, b): int$
        +ngram_overlap(a, b, n): float$
    }

    class EncryptionManager {
        +encrypt(plaintext): EncryptedPayload
        +decrypt(payload): bytes
        +decrypt_to_str(payload): str
    }

    class Hasher {
        +sha256(data): str$
        +bcrypt_hash(password): str$
        +file_sha256(path): str$
    }

    class HMACSigner {
        +sign(data): str
        +verify(data, signature): bool
    }

    class TokenGenerator {
        +api_key(prefix): str$
        +session_id(): str$
        +numeric_code(length): str$
    }

    class StructuredLogger {
        +debug(msg): void
        +info(msg): void
        +error(msg): void
        +set_correlation_id(cid): void
        +child(suffix): StructuredLogger
    }

    class PerformanceLogger {
        +measure(operation): _TimingContext
        +__call__(operation): decorator
    }

    class LRUCache {
        +get(key): Any
        +put(key, value): void
        +evict(key): bool
        +stats(): CacheStats
    }

    class TTLCache {
        +get(key): Any
        +put(key, value, ttl): void
        +cleanup(): int
    }

    class AsyncExecutor {
        +run_coroutine(coro): Any
        +run_parallel(coro_list): List
        +with_timeout(coro, timeout): Any
    }

    class FormatConverter {
        +json_to_yaml(text): str
        +json_to_toml(data): str
        +csv_to_dicts(text): List~dict~
        +dicts_to_csv(data): str
    }

    class DebugHelper {
        +measure(func): TimingResult
        +profile(func): ProfileResult
        +trace_execution(func): TraceResult
        +memory_snapshot(): MemorySnapshot
    }

    JSONParser --> ParseResult
    XMLParser --> ParseResult
    MarkdownParser --> Frontmatter
    MarkdownParser --> MarkdownTable
    MarkdownParser --> CodeBlock
    InputValidator --> ValidationReport
    TokenCounter --> BaseTokenizer
    TokenBudgetManager --> TokenCounter
    EncryptionManager --> EncryptedPayload
    StructuredLogger --> PerformanceLogger
    LRUCache --> CacheStats
```

## Usage Patterns Across Modules

### Pattern 1: Parser → Validator → Tokenizer Pipeline

```mermaid
flowchart LR
    A["Raw Input"] --> B["JSONParser.parse()"]
    B --> C["InputValidator.validate_all()"]
    C --> D["TokenCounter.count()"]
    D --> E["TokenBudgetManager.can_afford()"]
    E -->|"fits"| F["Send to LLM"]
    E -->|"exceeds"| G["TokenCounter.truncate()"]
    G --> F
```

**Example:**

```python
from src.utils import JSONParser, InputValidator, EmailValidator, TokenCounter

# Parse
result = JSONParser().parse('{"email": "user@example.com"}')

# Validate
report = InputValidator.validate_all(
    result.data,
    {"email": EmailValidator()},
)

# Tokenize
counter = TokenCounter(backend="tiktoken", model_name="gpt-4o")
tokens = counter.count(result.data["email"])
```

### Pattern 2: Crypto → Logger → Audit Trail

```mermaid
flowchart LR
    A["Plaintext"] --> B["EncryptionManager.encrypt()"]
    B --> C["EncryptedPayload"]
    C --> D["StructuredLogger.info()"]
    D --> E["AuditLogger.log_event()"]
```

### Pattern 3: Text → Split → Cache

```mermaid
flowchart LR
    A["Large Document"] --> B["TextSplitter.split()"]
    B --> C["LRUCache.put()"]
    C --> D["TokenCounter.count_batch()"]
```

### Pattern 4: Async Execution with Retry

```mermaid
flowchart TD
    A["AsyncExecutor"] --> B["semaphore.acquire()"]
    B --> C["Run coroutine"]
    C -->|"success"| D["Release semaphore"]
    C -->|"failure"| E["AsyncRetry.backoff()"]
    E -->|"retries left"| B
    E -->|"exhausted"| F["Raise exception"]
```

## External Dependencies

| Module | Optional Deps | Fallback |
|--------|--------------|----------|
| `parser.py` | `jsonschema`, `yaml` | Validation disabled |
| `crypto.py` | `cryptography`, `PyCryptodome`, `bcrypt` | stdlib-only (CTR+HMAC, sha256 mock) |
| `tokenizer.py` | `tiktoken` | Char tokenizer |
| `validator.py` | `jsonschema` | Schema validation disabled |
| `cache_utils.py` | `diskcache` | Pure in-memory only |
| `format_utils.py` | `pyyaml`, `toml`, `tomli` | Limited conversion |
| `async_utils.py` | (none) | stdlib `asyncio` only |
| `debug_utils.py` | `memory_profiler`, `line_profiler` | Reduced profiling |

## File Sizes

| File | Lines | Purpose |
|------|-------|---------|
| `parser.py` | 669 | JSON / XML / Markdown parsing |
| `validator.py` | 663 | Input validation and composition |
| `tokenizer.py` | 683 | Token counting and budgets |
| `text.py` | 731 | Text splitting, cleaning, similarity |
| `crypto.py` | 792 | Encryption, hashing, signing |
| `logger.py` | 743 | Structured logging, audit, perf |
| `cache_utils.py` | ~500 | LRU, TTL, disk caching |
| `async_utils.py` | ~500 | Async execution, concurrency |
| `format_utils.py` | ~500 | Format conversion, templates |
| `debug_utils.py` | ~500 | Profiling, tracing, memory |

## Design Principles

1. **Graceful degradation** — Every module provides stdlib-only fallbacks when
   optional C-extension packages are unavailable.
2. **Type safety** — All public APIs carry full `typing` annotations.
3. **Zero-arg factories** — Convenience functions (`parse_json`, `encrypt`,
   `count_tokens`) enable single-line usage without object construction.
4. **Composition over inheritance** — Validators compose via `AllValidator`,
   `AnyValidator`; text cleaners chain via `TextCleaner.add_step()`.
5. **Structured logging everywhere** — Every module logs through
   `StructuredLogger` with correlation-ID propagation.
