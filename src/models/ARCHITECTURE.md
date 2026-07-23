# Models Architecture

## System Overview

The Models module provides a unified abstraction layer for interacting with multiple LLM providers. It implements provider lifecycle management, request routing with intelligent fallbacks, cost tracking, and health monitoring.

## High-Level Architecture

```mermaid
graph TB
    subgraph Client Layer
        APP[Application]
        API[API Gateway]
    end

    subgraph Models Module
        MM[ModelManager]
        REG[ProviderRegistry]
        ROUTER[ModelRouter]
        HEALTH[HealthMonitor]
        COST[CostTracker]
    end

    subgraph Providers
        OAI[OpenAI]
        ANT[Anthropic]
        GEM[Gemini]
        COH[Cohere]
        MIS[Mistral]
        OLL[Ollama]
        TGT[Together]
        GRO[Grok]
        DPK[DeepSeek]
        QWN[Qwen]
        LLA[Llama]
        MR[ModelRouter]
    end

    subgraph Infra
        CACHE[Cache]
        METRICS[Metrics]
        CONFIG[Config Store]
    end

    APP --> API
    API --> MM
    MM --> REG
    MM --> ROUTER
    MM --> HEALTH
    MM --> COST
    REG --> OAI
    REG --> ANT
    REG --> GEM
    REG --> COH
    REG --> MIS
    REG --> OLL
    REG --> TGT
    REG --> GRO
    REG --> DPK
    REG --> QWN
    REG --> LLA
    ROUTER --> CACHE
    MM --> METRICS
    MM --> CONFIG
```

## Class Diagram

```mermaid
classDiagram
    class ModelManager {
        -registry: ProviderRegistry
        -router: ModelRouter
        -health_monitor: HealthMonitor
        -cost_tracker: CostTracker
        -config: Dict
        +generate(provider, prompt, options) Response
        +stream(provider, prompt, options) Stream
        +count_tokens(provider, text) int
        +get_provider_status() Dict
        +reset_stats() None
    }

    class ProviderRegistry {
        -providers: Dict~str, Provider~
        -health_cache: Dict~str, HealthStatus~
        +register(provider) None
        +get(name) Provider
        +list_providers() List~str~
        +is_available(name) bool
        +get_healthy_providers() List~str~
    }

    class BaseProvider {
        <<abstract>>
        -api_key: str
        -config: Dict
        -rate_limiter: RateLimiter
        +generate(prompt, options) Response
        +stream(prompt, options) Stream
        +count_tokens(text) int
        +health_check() HealthStatus
        +get_capabilities() Capabilities
    }

    class OpenAIProvider {
        -client: OpenAI
        +generate(prompt, options) Response
        +stream(prompt, options) Stream
        +count_tokens(text) int
    }

    class AnthropicProvider {
        -client: Anthropic
        +generate(prompt, options) Response
        +stream(prompt, options) Stream
        +count_tokens(text) int
    }

    class ModelRouter {
        -strategy: RoutingStrategy
        -fallback_chain: List~str~
        -cost_weights: Dict~str, float~
        -latency_weights: Dict~str, float~
        +route(request) Provider
        +add_fallback(provider, fallback) None
        +set_strategy(strategy) None
        +get_route_cost(provider) float
    }

    class HealthMonitor {
        -checks: Dict~str, HealthCheck~
        -history: List~HealthRecord~
        +register(provider, check_fn) None
        +check_all() Dict~str, HealthStatus~
        +get_status(provider) HealthStatus
        +get_history(provider) List~HealthRecord~
    }

    class CostTracker {
        -records: List~CostRecord~
        -limits: Dict~str, float~
        +record(provider, tokens, model) None
        +get_total(provider) float
        +get_daily(provider) float
        +check_limit(provider) bool
        +reset() None
    }

    class StreamingHandler {
        -buffer: List~Chunk~
        -timeout: float
        +process(chunk) Chunk
        +aggregate(chunks) Response
        +parse_sse(raw) Chunk
        +handle_timeout() Response
    }

    class PromptFormatter {
        -formatters: Dict~str, Formatter~
        +format(messages, provider) List
        +to_openai(messages) List
        +to_anthropic(messages) List
        +to_gemini(messages) List
    }

    class ModelBenchmark {
        -results: List~BenchmarkResult~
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
    BaseProvider <|-- OpenAIProvider
    BaseProvider <|-- AnthropicProvider
    ModelRouter --> ProviderRegistry
    HealthMonitor --> BaseProvider
    CostTracker --> ModelManager
```

## Data Flow: Request Routing

```mermaid
flowchart TD
    A[Incoming Request] --> B{Routing Strategy}
    
    B -->|Cost-Aware| C[Calculate Cost per Provider]
    B -->|Latency-Aware| D[Check Recent Latencies]
    B -->|Round-Robin| E[Next Provider in Pool]
    B -->|Capability| F[Match Required Capabilities]
    
    C --> G[Select Cheapest Provider]
    D --> H[Select Fastest Provider]
    E --> I[Select Current Provider]
    F --> J[Select Best-Match Provider]
    
    G --> K{Health Check}
    H --> K
    I --> K
    J --> K
    
    K -->|Healthy| L[Route to Provider]
    K -->|Unhealthy| M[Select Next in Fallback Chain]
    M --> K
    
    L --> N{Rate Limit OK?}
    N -->|Yes| O[Send Request to Provider]
    N -->|No| M
    
    O --> P{Response OK?}
    P -->|Success| Q[Return Response]
    P -->|Error| R{Retryable?}
    R -->|Yes| M
    R -->|No| S[Return Error]
    
    Q --> T[Record Metrics]
    T --> U[Update Cost Tracker]
    U --> V[Log to Metrics Store]
```

## Fallback Chain Diagram

```mermaid
flowchart LR
    subgraph Primary
        P1[OpenAI GPT-4]
        P2[Claude 3.5]
        P3[Gemini Pro]
    end
    
    subgraph Secondary
        S1[Mistral Large]
        S2[Cohere Command]
        S3[Together LLaMA]
    end
    
    subgraph Tertiary
        T1[DeepSeek Chat]
        T2[Qwen Turbo]
        T3[Ollama Local]
    end
    
    P1 -->|Rate Limited| P2
    P1 -->|Error| P3
    P2 -->|Rate Limited| P3
    P2 -->|Error| S1
    P3 -->|Rate Limited| S1
    P3 -->|Error| S2
    
    S1 -->|Rate Limited| S2
    S1 -->|Error| S3
    S2 -->|Rate Limited| S3
    S2 -->|Error| T1
    S3 -->|Rate Limited| T1
    S3 -->|Error| T2
    
    T1 -->|Rate Limited| T2
    T1 -->|Error| T3
    T2 -->|Rate Limited| T3
```

## Health Monitoring

```mermaid
sequenceDiagram
    participant MM as ModelManager
    participant HM as HealthMonitor
    participant P as Provider
    participant MT as Metrics Store

    loop Every 60s
        MM->>HM: check_all()
        HM->>P: health_check()
        P-->>HM: HealthStatus
        HM->>MT: record(status, latency)
    end

    Note over MM: On request failure
    MM->>HM: get_status(provider)
    HM-->>MM: HealthStatus
    alt Status Healthy
        MM->>P: retry_request()
    else Status Unhealthy
        MM->>MM: route_to_fallback()
    end
```

## Cost Tracking Flow

```mermaid
flowchart TD
    A[Request Complete] --> B[Extract Token Usage]
    B --> C[Calculate Cost]
    C --> D{Within Daily Limit?}
    D -->|Yes| E[Record Cost]
    D -->|No| F[Block Request]
    E --> G[Update Aggregates]
    G --> H[Check Alerts]
    H --> I{Threshold Exceeded?}
    I -->|Yes| J[Send Alert]
    I -->|No| K[Done]
    J --> K
    F --> L[Return Limit Error]
```

## Provider Capabilities Matrix

| Capability | OpenAI | Anthropic | Gemini | Cohere | Mistral | Ollama | Together | Grok | DeepSeek | Qwen | Llama |
|-----------|--------|-----------|--------|--------|---------|--------|----------|------|----------|------|-------|
| Text Gen | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Code Gen | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Vision | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Streaming | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Function Call | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ | ✗ |
| JSON Mode | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ |
| Long Context | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Local | ✗ | ✗ | ✗ | ✗ | ✗ | ✓ | ✗ | ✗ | ✗ | ✗ | ✓ |

## Module Dependencies

```mermaid
graph LR
    __init__ --> base
    __init__ --> openai
    __init__ --> claude
    __init__ --> gemini
    __init__ --> cohere
    __init__ --> mistral
    __init__ --> ollama
    __init__ --> together
    __init__ --> grok
    __init__ --> deepseek
    __init__ --> qwen
    __init__ --> llama
    __init__ --> registry
    __init__ --> router
    __init__ --> fallback
    
    base --> openai
    base --> claude
    base --> gemini
    base --> cohere
    base --> mistral
    base --> ollama
    base --> together
    base --> grok
    base --> deepseek
    base --> qwen
    base --> llama
    
    registry --> base
    router --> registry
    fallback --> router
    fallback --> registry
```

## Configuration Hierarchy

```mermaid
flowchart TD
    A[Environment Variables] --> D[Final Config]
    B[Config File] --> D
    C[Runtime Overrides] --> D
    
    A --> A1[PROVIDER_API_KEY]
    A --> A2[DEFAULT_PROVIDER]
    A --> A3[COST_LIMIT_DAILY]
    
    B --> B1[models/config.yaml]
    B --> B2[models/providers.json]
    
    C --> C1[Per-Request Options]
    C --> C2[Manager Overrides]
```
