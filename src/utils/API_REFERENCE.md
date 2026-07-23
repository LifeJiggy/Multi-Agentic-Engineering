# API Reference

## Package Structure

```mermaid
graph TD
    A["src.utils"] --> B["parser"]
    A --> C["validator"]
    A --> D["tokenizer"]
    A --> E["text"]
    A --> F["crypto"]
    A --> G["logger"]
    A --> H["cache_utils"]
    A --> I["async_utils"]
    A --> J["format_utils"]
    A --> K["debug_utils"]

    B --> B1["JSONParser"]
    B --> B2["XMLParser"]
    B --> B3["MarkdownParser"]
    B --> B4["BatchParser"]

    C --> C1["InputValidator"]
    C --> C2["EmailValidator"]
    C --> C3["URLValidator"]
    C --> C4["RangeValidator"]

    D --> D1["TokenCounter"]
    D --> D2["TokenBudgetManager"]
    D --> D3["TokenAwarePromptBuilder"]

    E --> E1["TextSplitter"]
    E --> E2["TextCleaner"]
    E --> E3["TextSimilarity"]

    F --> F1["EncryptionManager"]
    F --> F2["Hasher"]
    F --> F3["HMACSigner"]
    F --> F4["TokenGenerator"]

    G --> G1["StructuredLogger"]
    G --> G2["PerformanceLogger"]
    G --> G3["AuditLogger"]

    H --> H1["LRUCache"]
    H --> H2["TTLCache"]
    H --> H3["DiskCache"]
    H --> H4["cache装饰器"]

    I --> I1["AsyncExecutor"]
    I --> I2["AsyncRetry"]
    I --> I3["AsyncQueue"]

    J --> J1["FormatConverter"]
    J --> J2["TemplateRenderer"]
    J --> J3["NumberFormatter"]

    K --> K1["DebugHelper"]
    K --> K2["Profiler"]
    K --> K3["MemoryTracker"]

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

---

## parser.py

### ParseResult

```python
@dataclass
class ParseResult:
    data: Any
    format: str
    warnings: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __bool__(self) -> bool: ...
```

### JSONParser

```python
class JSONParser:
    def __init__(
        self,
        schema: Optional[Dict[str, Any]] = None,
        strict: bool = True,
        custom_decoder: Optional[Callable[[str], Any]] = None,
    ) -> None: ...

    def parse(self, text: str) -> ParseResult: ...
    def parse_file(self, path: str, encoding: str = "utf-8") -> ParseResult: ...
    def parse_bytes(self, data: bytes, encoding: str = "utf-8") -> ParseResult: ...
    def stream_lines(self, source: Union[str, IOBase]) -> Iterator[ParseResult]: ...
    def stream_array(self, text: str) -> Iterator[ParseResult]: ...
```

### XMLParser

```python
class XMLParser:
    def __init__(self, default_namespace: Optional[str] = None) -> None: ...

    def parse(self, text: str) -> ParseResult: ...
    def parse_file(self, path: str, encoding: str = "utf-8") -> ParseResult: ...
    def find(self, root: Element, xpath: str) -> List[Element]: ...
    def find_one(self, root: Element, xpath: str) -> Optional[Element]: ...
    def find_text(self, root: Element, xpath: str, default: str = "") -> str: ...
    def to_dict(self, element: Element) -> Dict[str, Any]: ...
    def register_namespace(self, prefix: str, uri: str) -> None: ...
    def to_string(element: Element, encoding: str = "unicode") -> str: ...
```

### MarkdownParser

```python
class MarkdownParser:
    def extract_frontmatter(text: str) -> Frontmatter: ...
    def parse_tables(text: str) -> List[MarkdownTable]: ...
    def extract_code_blocks(text: str) -> List[CodeBlock]: ...
    def extract_headings(text: str) -> List[Tuple[int, str]]: ...
    def extract_links(text: str) -> List[Dict[str, str]]: ...
    def extract_images(text: str) -> List[Dict[str, str]]: ...
    def parse_document(self, text: str) -> Dict[str, Any]: ...
```

---

## validator.py

### Validator (Base)

```python
class Validator:
    def __init__(
        self,
        field_name: Optional[str] = None,
        message: str = "",
    ) -> None: ...

    def validate(self, value: Any) -> ValidationResult: ...
    def __call__(self, value: Any) -> ValidationResult: ...
```

### Built-in Validators

| Class | Constructor Parameters | Purpose |
|-------|----------------------|---------|
| `EmailValidator` | `field_name?, message?` | RFC-5322-ish email check |
| `URLValidator` | `allowed_schemes?, require_tld?, ...` | URL validation |
| `IPv4Validator` | `field_name?, message?` | IPv4 address |
| `IPv6Validator` | `field_name?, message?` | IPv6 address |
| `CIDRValidator` | `field_name?, message?` | CIDR notation |
| `TypeValidator` | `expected, field_name?, ...` | isinstance check |
| `RangeValidator` | `min_value?, max_value?, ...` | Numeric range |
| `LengthValidator` | `min_length?, max_length?, ...` | Container length |
| `RegexValidator` | `pattern, flags?, ...` | Regex match |
| `ChoicesValidator` | `choices, field_name?, ...` | Allowed values |
| `CollectionValidator` | `element_validator, ...` | Element-wise |
| `DictValidator` | `schema, required_keys?, ...` | Dict schema |
| `JSONSchemaValidator` | `schema, field_name?, ...` | JSON Schema |
| `CustomRule` | `fn, name?, ...` | Arbitrary callable |

### Composition Validators

```python
class AllValidator(Validator):
    """All validators must pass (AND)."""
    def __init__(self, validators: Sequence[Validator], **kwargs): ...

class AnyValidator(Validator):
    """At least one must pass (OR)."""
    def __init__(self, validators: Sequence[Validator], **kwargs): ...

class NotValidator(Validator):
    """Negates the inner validator."""
    def __init__(self, validator: Validator, **kwargs): ...
```

### InputValidator (Facade)

```python
class InputValidator:
    @staticmethod
    def email(value: str) -> ValidationResult: ...
    @staticmethod
    def url(value: str, ...) -> ValidationResult: ...
    @staticmethod
    def validate_all(data: Dict, rules: Dict[str, Validator]) -> ValidationReport: ...
    @staticmethod
    def chain(value: Any, validators: Sequence[Validator]) -> ValidationReport: ...
```

---

## tokenizer.py

### TokenCounter

```python
class TokenCounter:
    def __init__(
        self,
        backend: Union[str, BaseTokenizer] = "char",
        model_name: Optional[str] = None,
    ) -> None: ...

    def count(self, text: str) -> int: ...
    def count_batch(self, texts: Sequence[str]) -> List[int]: ...
    def truncate(self, text: str, max_tokens: int, suffix: str = "...") -> str: ...
    def fits(self, text: str, max_tokens: int) -> bool: ...
    def max_input_tokens(self) -> int: ...
    def available_for_response(self, prompt_tokens: int) -> int: ...
    def estimate_cost(self, input_tokens: int, output_tokens: int) -> float: ...
    def distribution(self, texts: Sequence[str]) -> Dict[str, Any]: ...
```

### TokenBudgetManager

```python
class TokenBudgetManager:
    def __init__(
        self,
        max_input_tokens: int = 8000,
        max_output_tokens: int = 4096,
        max_total_cost: float = 1.0,
        model_name: str = "gpt-4o",
    ) -> None: ...

    def can_afford(self, input_tokens: int, output_tokens: int) -> bool: ...
    def record(self, input_tokens: int, output_tokens: int) -> float: ...
    def available_for_input(self, output_estimate: int = 0) -> int: ...
    def summary(self) -> Dict[str, Any]: ...
```

---

## text.py

### TextSplitter

```python
class TextSplitter:
    def __init__(self, config: Optional[SplitConfig] = None) -> None: ...
    def split(self, text: str) -> List[str]: ...
    def split_with_indices(self, text: str) -> List[Tuple[str, int, int]]: ...
```

### SplitConfig

```python
@dataclass
class SplitConfig:
    mode: SplitMode = SplitMode.SENTENCE
    chunk_size: int = 512
    chunk_overlap: int = 64
    separators: Optional[List[str]] = None
    keep_separator: bool = True
    strip_whitespace: bool = True
```

### TextSimilarity

```python
class TextSimilarity:
    @staticmethod
    def jaccard(a: str, b: str) -> float: ...
    @staticmethod
    def levenshtein_distance(a: str, b: str) -> int: ...
    @staticmethod
    def levenshtein_similarity(a: str, b: str) -> float: ...
    @staticmethod
    def ngram_overlap(a: str, b: str, n: int = 2) -> float: ...
    @staticmethod
    def longest_common_subsequence(a: str, b: str) -> str: ...
```

### String Helpers

```python
def truncate(text: str, max_length: int, suffix: str = "...") -> str: ...
def word_count(text: str) -> int: ...
def slugify(text: str, separator: str = "-") -> str: ...
def camel_to_snake(name: str) -> str: ...
def snake_to_camel(name: str) -> str: ...
def render_template(template: str, variables: Dict[str, Any]) -> str: ...
def extract_keywords(text: str, top_n: int = 10) -> List[Tuple[str, float]]: ...
def extractive_summary(text: str, sentence_count: int = 3) -> str: ...
```

---

## crypto.py

### EncryptionManager

```python
class EncryptionManager:
    def __init__(
        self,
        password: Optional[str] = None,
        salt: Optional[bytes] = None,
    ) -> None: ...

    @classmethod
    def from_key(cls, key: bytes) -> EncryptionManager: ...

    def encrypt(
        self,
        plaintext: Union[str, bytes],
        associated_data: Optional[bytes] = None,
    ) -> EncryptedPayload: ...

    def decrypt(
        self,
        payload: EncryptedPayload,
        associated_data: Optional[bytes] = None,
    ) -> bytes: ...
```

### Hasher

```python
class Hasher:
    @staticmethod
    def sha256(data: Union[str, bytes]) -> str: ...
    @staticmethod
    def sha512(data: Union[str, bytes]) -> str: ...
    @staticmethod
    def bcrypt_hash(password: str, rounds: int = 12) -> str: ...
    @staticmethod
    def bcrypt_verify(password: str, hashed: str) -> bool: ...
    @staticmethod
    def file_sha256(path: str, chunk_size: int = 8192) -> str: ...
```

### TokenGenerator

```python
class TokenGenerator:
    @staticmethod
    def api_key(prefix: str = "sk", length: int = 48) -> str: ...
    @staticmethod
    def session_id(length: int = 32) -> str: ...
    @staticmethod
    def numeric_code(length: int = 6) -> str: ...
    @staticmethod
    def uuid_token() -> str: ...
    @staticmethod
    def timestamped_token(prefix: str = "tok") -> str: ...
```

---

## logger.py

### StructuredLogger

```python
class StructuredLogger:
    def __init__(
        self,
        name: str = "app",
        level: str = "INFO",
        json_format: bool = False,
        log_file: Optional[str] = None,
        max_bytes: int = 10_485_760,
        backup_count: int = 5,
    ) -> None: ...

    def set_correlation_id(self, cid: str) -> None: ...
    def set_request_id(self, rid: str) -> None: ...
    def set_user_id(self, uid: str) -> None: ...
    def set_context(self, **kwargs: Any) -> None: ...
    def debug(self, msg: str, **kwargs: Any) -> None: ...
    def info(self, msg: str, **kwargs: Any) -> None: ...
    def warning(self, msg: str, **kwargs: Any) -> None: ...
    def error(self, msg: str, exc_info: bool = False, **kwargs: Any) -> None: ...
    def child(self, suffix: str) -> StructuredLogger: ...
```

### Factory Functions

```python
def create_logger(name: str = "app", level: str = "INFO", ...) -> StructuredLogger: ...
def get_logger(name: str = "app") -> StructuredLogger: ...
def async_measure(logger: StructuredLogger, operation: str, **extra) -> Callable: ...
```

---

## cache_utils.py

### LRUCache

```python
class LRUCache(Generic[K, V]):
    def __init__(self, max_size: int = 128) -> None: ...
    def get(self, key: K) -> Optional[V]: ...
    def put(self, key: K, value: V) -> None: ...
    def evict(self, key: K) -> bool: ...
    def clear(self) -> None: ...
    def stats(self) -> CacheStats: ...
```

### TTLCache

```python
class TTLCache(Generic[K, V]):
    def __init__(self, max_size: int = 256, default_ttl: float = 300.0) -> None: ...
    def get(self, key: K) -> Optional[V]: ...
    def put(self, key: K, value: V, ttl: Optional[float] = None) -> None: ...
    def cleanup(self) -> int: ...
```

### Cache Decorators

```python
@lru_cache_result(maxsize=128)
def expensive_fn(x: int) -> int: ...

@ttl_cache(ttl=60.0)
def api_call(endpoint: str) -> dict: ...
```

---

## async_utils.py

### AsyncExecutor

```python
class AsyncExecutor:
    def __init__(self, max_concurrent: int = 10) -> None: ...
    async def run_coroutine(self, coro: Coroutine) -> Any: ...
    async def run_parallel(self, coros: List[Coroutine]) -> List[Any]: ...
    async def run_with_timeout(self, coro: Coroutine, timeout: float) -> Any: ...
```

### AsyncRetry

```python
class AsyncRetry:
    def __init__(
        self,
        max_retries: int = 3,
        base_delay: float = 1.0,
        max_delay: float = 60.0,
        backoff_factor: float = 2.0,
    ) -> None: ...

    async def execute(self, coro_factory: Callable) -> Any: ...
```

---

## format_utils.py

### FormatConverter

```python
class FormatConverter:
    @staticmethod
    def json_to_yaml(text: str) -> str: ...
    @staticmethod
    def yaml_to_json(text: str) -> str: ...
    @staticmethod
    def json_to_toml(data: dict) -> str: ...
    @staticmethod
    def toml_to_json(text: str) -> str: ...
    @staticmethod
    def csv_to_dicts(text: str) -> List[dict]: ...
    @staticmethod
    def dicts_to_csv(data: List[dict], delimiter: str = ",") -> str: ...
    @staticmethod
    def dicts_to_json(data: List[dict], indent: int = 2) -> str: ...
```

### NumberFormatter

```python
class NumberFormatter:
    @staticmethod
    def format_bytes(n: int) -> str: ...
    @staticmethod
    def format_number(n: float, precision: int = 2) -> str: ...
    @staticmethod
    def format_duration(seconds: float) -> str: ...
    @staticmethod
    def format_percentage(value: float, total: float) -> str: ...
    @staticmethod
    def format_compact(n: int) -> str: ...
```

---

## debug_utils.py

### DebugHelper

```python
class DebugHelper:
    def __init__(self, name: str = "debug") -> None: ...
    def measure(self, func: Callable) -> TimingResult: ...
    def profile(self, func: Callable, sort_by: str = "cumulative") -> ProfileResult: ...
    def trace_execution(self, func: Callable, max_depth: int = 5) -> TraceResult: ...
    def memory_snapshot(self) -> MemorySnapshot: ...
    def breakpoint_here(self, condition: bool = True) -> None: ...
```
