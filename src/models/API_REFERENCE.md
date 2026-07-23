# Models API Reference

## Overview

This document describes the complete API for the Models module, including class hierarchy, method signatures, configuration options, and usage examples.

## Class Hierarchy

```mermaid
classDiagram
    class ModelManager {
        +generate(provider, prompt, options) Response
        +stream(provider, prompt, options) Stream
        +count_tokens(provider, text) int
        +get_provider_status() Dict
        +reset_stats() None
        +configure(provider, config) None
    }

    class ProviderRegistry {
        +register(provider) None
        +get(name) Provider
        +list_providers() List~str~
        +is_available(name) bool
        +get_healthy_providers() List~str~
        +unregister(name) None
    }

    class BaseProvider {
        <<abstract>>
        +generate(prompt, options) Response
        +stream(prompt, options) Stream
        +count_tokens(text) int
        +health_check() HealthStatus
        +get_capabilities() Capabilities
        +get_models() List~Model~
    }

    class ModelRouter {
        +route(request) Provider
        +add_fallback(provider, fallback) None
        +set_strategy(strategy) None
        +get_route_cost(provider) float
        +get_route_latency(provider) float
    }

    class HealthMonitor {
        +register(provider, check_fn) None
        +check_all() Dict~str, HealthStatus~
        +get_status(provider) HealthStatus
        +get_history(provider) List~HealthRecord~
    }

    class CostTracker {
        +record(provider, tokens, model) None
        +get_total(provider) float
        +get_daily(provider) float
        +check_limit(provider) bool
        +reset() None
        +set_limit(provider, limit) None
    }

    class StreamingHandler {
        +process(chunk) Chunk
        +aggregate(chunks) Response
        +parse_sse(raw) Chunk
        +handle_timeout() Response
        +cancel() None
    }

    class PromptFormatter {
        +format(messages, provider) List
        +to_openai(messages) List
        +to_anthropic(messages) List
        +to_gemini(messages) List
        +to_cohere(messages) List
    }

    class ModelBenchmark {
        +run_benchmark(provider, models, prompts) Dict
        +compare(results) ComparisonReport
        +measure_latency(provider, prompt) LatencyResult
        +measure_throughput(provider, prompt) ThroughputResult
    }

    ModelManager --> ProviderRegistry
    ModelManager --> ModelRouter
    ModelManager --> HealthMonitor
    ModelManager --> CostTracker
    ProviderRegistry --> BaseProvider
    ModelRouter --> ProviderRegistry
    HealthMonitor --> BaseProvider
    CostTracker --> ModelManager
```

## Module Exports

```python
# src/models/__init__.py exports
__all__ = [
    # Core classes
    "ModelManager",
    "ProviderRegistry",
    "ModelRouter",
    "HealthMonitor",
    "CostTracker",
    
    # Provider classes
    "OpenAIProvider",
    "AnthropicProvider",
    "GeminiProvider",
    "CohereProvider",
    "MistralProvider",
    "OllamaProvider",
    "TogetherProvider",
    "GrokProvider",
    "DeepSeekProvider",
    "QwenProvider",
    "LlamaProvider",
    
    # Utilities
    "StreamingHandler",
    "PromptFormatter",
    "ModelBenchmark",
    "FallbackManager",
    
    # Types
    "Response",
    "Stream",
    "Chunk",
    "HealthStatus",
    "Capabilities",
    "Model",
]
```

## ModelManager

### Constructor

```python
class ModelManager:
    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        auto_discover: bool = True,
        enable_health_monitoring: bool = True,
        enable_cost_tracking: bool = True,
    ):
        """
        Initialize the ModelManager.

        Args:
            config: Configuration dictionary with provider settings.
            auto_discover: If True, automatically discover available providers.
            enable_health_monitoring: If True, enable periodic health checks.
            enable_cost_tracking: If True, track token usage and costs.
        """
```

### Methods

#### generate()

```python
def generate(
    self,
    provider: str,
    prompt: Union[str, List[Dict[str, str]]],
    *,
    model: Optional[str] = None,
    system_prompt: Optional[str] = None,
    temperature: float = 0.7,
    max_tokens: Optional[int] = None,
    top_p: float = 1.0,
    stop: Optional[List[str]] = None,
    **kwargs,
) -> Response:
    """
    Generate a completion from the specified provider.

    Args:
        provider: Provider name (e.g., "openai", "anthropic").
        prompt: String prompt or list of message dictionaries.
        model: Model name (defaults to provider's default model).
        system_prompt: System prompt to prepend.
        temperature: Sampling temperature (0.0 to 2.0).
        max_tokens: Maximum tokens to generate.
        top_p: Nucleus sampling parameter.
        stop: List of stop sequences.
        **kwargs: Additional provider-specific options.

    Returns:
        Response object with generated text and metadata.

    Raises:
        ProviderNotFoundError: If provider is not registered.
        RateLimitError: If rate limit is exceeded.
        AuthenticationError: If API key is invalid.
        TimeoutError: If request times out.
    """
```

#### stream()

```python
def stream(
    self,
    provider: str,
    prompt: Union[str, List[Dict[str, str]]],
    *,
    model: Optional[str] = None,
    system_prompt: Optional[str] = None,
    temperature: float = 0.7,
    max_tokens: Optional[int] = None,
    timeout: float = 60.0,
    **kwargs,
) -> StreamingHandler:
    """
    Stream a completion from the specified provider.

    Args:
        provider: Provider name.
        prompt: String prompt or message list.
        model: Model name.
        system_prompt: System prompt.
        temperature: Sampling temperature.
        max_tokens: Maximum tokens to generate.
        timeout: Stream timeout in seconds.
        **kwargs: Additional provider-specific options.

    Returns:
        StreamingHandler for iterating over chunks.
    """
```

#### count_tokens()

```python
def count_tokens(
    self,
    provider: str,
    text: str,
    model: Optional[str] = None,
) -> int:
    """
    Count tokens in the given text.

    Args:
        provider: Provider name.
        text: Text to tokenize.
        model: Model name (some models have different tokenizers).

    Returns:
        Number of tokens.
    """
```

#### get_provider_status()

```python
def get_provider_status(self) -> Dict[str, Dict[str, Any]]:
    """
    Get status of all registered providers.

    Returns:
        Dictionary mapping provider names to status info:
        {
            "openai": {
                "available": True,
                "healthy": True,
                "latency_ms": 120,
                "requests_today": 150,
                "cost_today": 12.50,
            }
        }
    """
```

#### reset_stats()

```python
def reset_stats(self) -> None:
    """
    Reset all statistics (costs, request counts, latencies).
    """
```

## ProviderRegistry

### Methods

#### register()

```python
def register(
    self,
    provider: BaseProvider,
    name: Optional[str] = None,
) -> None:
    """
    Register a provider.

    Args:
        provider: Provider instance.
        name: Optional name override (defaults to provider.name).
    """
```

#### get()

```python
def get(self, name: str) -> BaseProvider:
    """
    Get a registered provider by name.

    Args:
        name: Provider name.

    Returns:
        Provider instance.

    Raises:
        ProviderNotFoundError: If provider is not registered.
    """
```

#### list_providers()

```python
def list_providers(self) -> List[str]:
    """
    List all registered provider names.

    Returns:
        List of provider names.
    """
```

#### is_available()

```python
def is_available(self, name: str) -> bool:
    """
    Check if a provider is available and healthy.

    Args:
        name: Provider name.

    Returns:
        True if provider is registered and healthy.
    """
```

#### get_healthy_providers()

```python
def get_healthy_providers(self) -> List[str]:
    """
    Get list of healthy providers.

    Returns:
        List of provider names that passed health check.
    """
```

## BaseProvider (Abstract)

```python
from abc import ABC, abstractmethod
from typing import AsyncIterator, Dict, List, Optional, Union

class BaseProvider(ABC):
    """Abstract base class for all providers."""

    name: str
    config: Dict[str, Any]

    @abstractmethod
    async def generate(
        self,
        prompt: Union[str, List[Dict[str, str]]],
        *,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> Response:
        """Generate a completion."""
        ...

    @abstractmethod
    async def stream(
        self,
        prompt: Union[str, List[Dict[str, str]]],
        *,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> AsyncIterator[Chunk]:
        """Stream a completion."""
        ...

    @abstractmethod
    def count_tokens(self, text: str) -> int:
        """Count tokens in text."""
        ...

    @abstractmethod
    async def health_check(self) -> HealthStatus:
        """Check provider health."""
        ...

    @abstractmethod
    def get_capabilities(self) -> Capabilities:
        """Get provider capabilities."""
        ...

    def get_models(self) -> List[Model]:
        """Get available models."""
        return self.config.get("models", [])
```

## StreamingHandler

### Constructor

```python
class StreamingHandler:
    def __init__(
        self,
        stream: AsyncIterator[Chunk],
        timeout: float = 60.0,
        buffer_size: int = 100,
    ):
        """
        Initialize streaming handler.

        Args:
            stream: Async iterator of chunks.
            timeout: Timeout in seconds.
            buffer_size: Maximum buffer size.
        """
```

### Methods

#### process()

```python
async def process(self, chunk: Chunk) -> Chunk:
    """
    Process a single chunk.

    Args:
        chunk: Raw chunk from provider.

    Returns:
        Processed chunk.
    """
```

#### aggregate()

```python
async def aggregate(self) -> Response:
    """
    Aggregate all chunks into a complete response.

    Returns:
        Complete Response object.
    """
```

#### parse_sse()

```python
@staticmethod
def parse_sse(raw: str) -> Optional[Chunk]:
    """
    Parse Server-Sent Events format.

    Args:
        raw: Raw SSE string.

    Returns:
        Parsed Chunk or None if no data.
    """
```

#### handle_timeout()

```python
async def handle_timeout(self) -> Response:
    """
    Handle stream timeout.

    Returns:
        Partial response from buffered chunks.
    """
```

#### cancel()

```python
def cancel(self) -> None:
    """Cancel the stream."""
```

## PromptFormatter

### Methods

#### format()

```python
@staticmethod
def format(
    messages: List[Dict[str, str]],
    provider: str,
) -> List[Dict[str, Any]]:
    """
    Format messages for a specific provider.

    Args:
        messages: List of message dicts with 'role' and 'content'.
        provider: Target provider name.

    Returns:
        Formatted messages list.
    """
```

#### to_openai()

```python
@staticmethod
def to_openai(messages: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    """
    Format messages for OpenAI API.

    Args:
        messages: Standard message format.

    Returns:
        OpenAI-formatted messages.
    """
```

#### to_anthropic()

```python
@staticmethod
def to_anthropic(
    messages: List[Dict[str, str]],
    system_prompt: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Format messages for Anthropic API.

    Args:
        messages: Standard message format.
        system_prompt: Optional system prompt.

    Returns:
        Anthropic-formatted request body.
    """
```

#### to_gemini()

```python
@staticmethod
def to_gemini(messages: List[Dict[str, str]]) -> Dict[str, Any]:
    """
    Format messages for Gemini API.

    Args:
        messages: Standard message format.

    Returns:
        Gemini-formatted request body.
    """
```

## Configuration Options

### Global Configuration

```python
GLOBAL_CONFIG = {
    # Default provider
    "default_provider": "openai",
    
    # Fallback chain
    "fallback_chain": [
        "openai",
        "anthropic",
        "gemini",
        "mistral",
        "deepseek",
    ],
    
    # Cost limits
    "cost_limits": {
        "daily": 100.00,
        "monthly": 2000.00,
    },
    
    # Health monitoring
    "health_check_interval": 60,  # seconds
    "health_check_timeout": 10,  # seconds
    
    # Request defaults
    "defaults": {
        "temperature": 0.7,
        "max_tokens": 4096,
        "timeout": 30,
    },
    
    # Logging
    "log_requests": True,
    "log_responses": False,  # Caution: may contain sensitive data
    
    # Caching
    "cache_enabled": True,
    "cache_ttl": 3600,  # seconds
}
```

### Per-Provider Configuration

```python
PROVIDER_CONFIGS = {
    "openai": {
        "api_key": "env:OPENAI_API_KEY",
        "organization": "env:OPENAI_ORG_ID",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o",
        "timeout": 30,
        "max_retries": 3,
        "rate_limit": {
            "rpm": 500,
            "tpm": 150000,
        },
    },
    "anthropic": {
        "api_key": "env:ANTHROPIC_API_KEY",
        "version": "2023-06-01",
        "base_url": "https://api.anthropic.com",
        "default_model": "claude-3-5-sonnet-20241022",
        "timeout": 60,
        "max_retries": 3,
        "rate_limit": {
            "rpm": 1000,
            "tpm": 100000,
        },
    },
    # ... additional providers
}
```

## Response Object

```python
@dataclass
class Response:
    """Response from a model provider."""
    
    text: str
    """Generated text."""
    
    model: str
    """Model that generated the response."""
    
    provider: str
    """Provider name."""
    
    usage: TokenUsage
    """Token usage statistics."""
    
    finish_reason: str
    """Reason for completion (stop, length, etc.)."""
    
    latency_ms: float
    """Response latency in milliseconds."""
    
    metadata: Dict[str, Any]
    """Provider-specific metadata."""
    
    cached: bool = False
    """Whether response was cached."""

@dataclass
class TokenUsage:
    """Token usage statistics."""
    
    prompt_tokens: int
    """Tokens in the prompt."""
    
    completion_tokens: int
    """Tokens in the completion."""
    
    total_tokens: int
    """Total tokens used."""
    
    estimated_cost: float
    """Estimated cost in USD."""

@dataclass
class Chunk:
    """A single streaming chunk."""
    
    text: str
    """Chunk text."""
    
    index: int
    """Chunk index."""
    
    finish_reason: Optional[str]
    """Finish reason if final chunk."""
    
    usage: Optional[TokenUsage]
    """Usage if available in this chunk."""
```

## Error Types

```python
class ModelError(Exception):
    """Base error for model operations."""
    pass

class ProviderNotFoundError(ModelError):
    """Provider is not registered."""
    pass

class AuthenticationError(ModelError):
    """API key is invalid or missing."""
    pass

class RateLimitError(ModelError):
    """Rate limit exceeded."""
    def __init__(self, retry_after: float = 60.0):
        self.retry_after = retry_after

class TimeoutError(ModelError):
    """Request timed out."""
    pass

class QuotaExceededError(ModelError):
    """Cost quota exceeded."""
    pass

class ProviderUnavailableError(ModelError):
    """Provider is temporarily unavailable."""
    pass
```

## Usage Examples

### Basic Generation

```python
from src.models import ModelManager

manager = ModelManager()

# Simple generation
response = manager.generate(
    provider="openai",
    prompt="Explain quantum computing in simple terms.",
    model="gpt-4o",
    temperature=0.7,
)
print(response.text)
```

### Streaming

```python
async for chunk in manager.stream(
    provider="anthropic",
    prompt="Write a story about a robot.",
    model="claude-3-5-sonnet-20241022",
):
    print(chunk.text, end="", flush=True)
```

### Multi-Provider with Fallback

```python
from src.models import ModelManager

manager = ModelManager(config={
    "fallback_chain": ["openai", "anthropic", "gemini"],
})

# Automatically falls back if primary fails
response = manager.generate(
    provider="openai",
    prompt="Hello!",
)
```

### Token Counting

```python
count = manager.count_tokens(
    provider="openai",
    text="This is a test.",
    model="gpt-4o",
)
print(f"Token count: {count}")
```

### Health Monitoring

```python
status = manager.get_provider_status()
for provider, info in status.items():
    print(f"{provider}: {'Healthy' if info['healthy'] else 'Unhealthy'}")
```
