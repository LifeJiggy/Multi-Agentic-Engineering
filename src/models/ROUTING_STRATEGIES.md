# Routing Strategies

## Overview

The routing system intelligently selects providers based on multiple factors: cost, latency, availability, capabilities, and reliability. This document describes all routing algorithms and their implementation.

## Routing Architecture

```mermaid
flowchart TB
    subgraph Input
        REQ[Request]
        META[Request Metadata]
    end

    subgraph Routing Engine
        STRAT[Strategy Selector]
        COST[Cost Calculator]
        LAT[Latency Analyzer]
        CAP[Capability Matcher]
        HEALTH[Health Checker]
        FALLBACK[Fallback Manager]
    end

    subgraph Output
        PROV[Selected Provider]
        ALT[Alternative Providers]
    end

    REQ --> STRAT
    META --> STRAT
    STRAT --> COST
    STRAT --> LAT
    STRAT --> CAP
    STRAT --> HEALTH
    COST --> PROV
    LAT --> PROV
    CAP --> PROV
    HEALTH --> PROV
    PROV --> FALLBACK
    FALLBACK --> ALT
```

## Strategy Selection Flowchart

```mermaid
flowchart TD
    A[Incoming Request] --> B{Strategy Configured?}
    
    B -->|Cost-Aware| C[CostAwareStrategy]
    B -->|Latency-Aware| D[LatencyAwareStrategy]
    B -->|Round-Robin| E[RoundRobinStrategy]
    B -->|Capability| F[CapabilityStrategy]
    B -->|Weighted| G[WeightedStrategy]
    B -->|Random| H[RandomStrategy]
    B -->|Default| I[BalancedStrategy]
    
    C --> J[Calculate Provider Scores]
    D --> J
    E --> J
    F --> J
    G --> J
    H --> J
    I --> J
    
    J --> K[Apply Health Filter]
    K --> L[Apply Rate Limit Filter]
    L --> M[Apply Cost Limit Filter]
    M --> N[Select Top Provider]
    N --> O[Check Fallback Need]
    O -->|Primary OK| P[Return Primary]
    O -->|Primary Fails| Q[Activate Fallback]
    Q --> R[Return Fallback Provider]
```

## Cost-Aware Routing

```mermaid
flowchart TD
    A[Request] --> B[Get Token Estimate]
    B --> C[Calculate Cost per Provider]
    
    C --> D["Provider A: $0.03/1K tokens"]
    C --> E["Provider B: $0.02/1K tokens"]
    C --> F["Provider C: $0.01/1K tokens"]
    
    D --> G[Sort by Cost Ascending]
    E --> G
    F --> G
    
    G --> H{Daily Budget Remaining?}
    H -->|Yes| I[Select Cheapest]
    H -->|No| J[Return BudgetError]
    
    I --> K{Cost < Threshold?}
    K -->|Yes| L[Use Cheapest]
    K -->|No| M[Use Next Cheapest]
    M --> N{Still Over Budget?}
    N -->|Yes| O[Use Local/Fallback]
    N -->|No| L
```

### Cost Calculation Formula

```python
def calculate_cost(
    provider: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> float:
    """
    Calculate total cost for a request.
    
    Formula:
        cost = (prompt_tokens * input_price) + 
               (completion_tokens * output_price)
    
    Where prices are per 1K tokens.
    """
    rates = COST_RATES[provider][model]
    input_cost = (prompt_tokens / 1000) * rates["input"]
    output_cost = (completion_tokens / 1000) * rates["output"]
    return input_cost + output_cost
```

### Cost Rate Table

```mermaid
xychart-beta
    title Input Cost per 1K Tokens (USD)
    x-axis ["GPT-4", "Claude 3.5", "Gemini 1.5", "Mistral", "DeepSeek", "Qwen"]
    y-axis "Cost ($)" 0 --> 0.035
    bar [0.03, 0.03, 0.0125, 0.02, 0.00014, 0.000002]
```

## Latency-Aware Routing

```mermaid
flowchart TD
    A[Request] --> B[Get Recent Latency Stats]
    B --> C[Calculate Moving Average]
    
    C --> D["Provider A: avg 150ms"]
    C --> E["Provider B: avg 200ms"]
    C --> F["Provider C: avg 120ms"]
    
    D --> G[Apply Latency Weight]
    E --> G
    F --> G
    
    G --> H{Latency < SLO?}
    H -->|Yes| I[Select Fastest]
    H -->|No| J[Check Fallback]
    
    I --> K{Consistent Latency?}
    K -->|Yes| L[Use Provider]
    K -->|No| M[Apply Penalty]
    M --> N[Consider Alternative]
```

### Latency Tracking

```python
@dataclass
class LatencyRecord:
    """Track latency for a provider."""
    provider: str
    model: str
    timestamp: float
    latency_ms: float
    success: bool
    tokens: int

class LatencyTracker:
    """Track and analyze provider latencies."""
    
    def __init__(self, window_size: int = 100):
        self.records: Dict[str, deque] = defaultdict(
            lambda: deque(maxlen=window_size)
        )
    
    def record(self, provider: str, latency_ms: float, success: bool):
        """Record a latency measurement."""
        self.records[provider].append({
            "latency_ms": latency_ms,
            "success": success,
            "timestamp": time.time(),
        })
    
    def get_average(self, provider: str) -> float:
        """Get average latency for a provider."""
        records = self.records[provider]
        if not records:
            return float("inf")
        return sum(r["latency_ms"] for r in records) / len(records)
    
    def get_p95(self, provider: str) -> float:
        """Get 95th percentile latency."""
        records = self.records[provider]
        if not records:
            return float("inf")
        latencies = sorted(r["latency_ms"] for r in records)
        idx = int(len(latencies) * 0.95)
        return latencies[idx]
    
    def get_success_rate(self, provider: str) -> float:
        """Get success rate for a provider."""
        records = self.records[provider]
        if not records:
            return 0.0
        successes = sum(1 for r in records if r["success"])
        return successes / len(records)
```

## Round-Robin Routing

```mermaid
flowchart TD
    A[Request] --> B[Get Provider Pool]
    B --> C[Get Current Index]
    
    C --> D["Index 0: Provider A"]
    C --> E["Index 1: Provider B"]
    C --> F["Index 2: Provider C"]
    
    D --> G{Provider A Healthy?}
    E --> H{Provider B Healthy?}
    F --> I{Provider C Healthy?}
    
    G -->|Yes| J[Select Provider A]
    G -->|No| K[Skip to Next]
    
    H -->|Yes| L[Select Provider B]
    H -->|No| M[Skip to Next]
    
    I -->|Yes| N[Select Provider C]
    I -->|No| O[Wrap Around]
    
    J --> P[Increment Index]
    L --> P
    N --> P
    K --> H
    M --> I
    O --> D
    P --> Q[Return Provider]
```

## Capability-Based Routing

```mermaid
flowchart TD
    A[Request] --> B[Extract Required Capabilities]
    
    B --> C{Need Vision?}
    B --> D{Need Code?}
    B --> E{Need Long Context?}
    B --> F{Need Function Calling?}
    
    C -->|Yes| G[Filter: Vision Capable]
    D -->|Yes| H[Filter: Code Optimized]
    E -->|Yes| I[Filter: Long Context]
    F -->|Yes| J[Filter: Function Calling]
    
    G --> K[Intersection Filter]
    H --> K
    I --> K
    J --> K
    
    K --> L{Providers Match?}
    L -->|Yes| M[Rank by Score]
    L -->|No| N[Relax Constraints]
    N --> O[Best Partial Match]
    
    M --> P[Return Top Provider]
    O --> P
```

### Capability Matrix

```mermaid
quadrantChart
    title Provider Capabilities
    x-axis Limited --> Full
    y-axis Low Quality --> High Quality
    quadrant-1 Best Overall
    quadrant-2 Specialized
    quadrant-3 Basic
    quadrant-4 Cost-Effective
    OpenAI: [0.9, 0.9]
    Anthropic: [0.85, 0.95]
    Gemini: [0.95, 0.8]
    Cohere: [0.6, 0.65]
    Mistral: [0.7, 0.75]
    DeepSeek: [0.5, 0.7]
    Qwen: [0.55, 0.65]
```

## Weighted Routing

```mermaid
flowchart TD
    A[Request] --> B[Get Weight Config]
    
    B --> C["Cost Weight: 0.4"]
    B --> D["Latency Weight: 0.3"]
    B --> E["Quality Weight: 0.2"]
    B --> F["Reliability Weight: 0.1"]
    
    C --> G[Calculate Weighted Score]
    D --> G
    E --> G
    F --> G
    
    G --> H["Score = (cost * 0.4) + (latency * 0.3) + (quality * 0.2) + (reliability * 0.1)"]
    
    H --> I[Sort Providers by Score]
    I --> J[Select Highest Score]
    J --> K[Return Provider]
```

### Weight Configuration

```python
WEIGHT_CONFIGS = {
    "balanced": {
        "cost": 0.25,
        "latency": 0.25,
        "quality": 0.25,
        "reliability": 0.25,
    },
    "cost_optimized": {
        "cost": 0.5,
        "latency": 0.2,
        "quality": 0.2,
        "reliability": 0.1,
    },
    "performance": {
        "cost": 0.1,
        "latency": 0.4,
        "quality": 0.4,
        "reliability": 0.1,
    },
    "reliability": {
        "cost": 0.1,
        "latency": 0.2,
        "quality": 0.2,
        "reliability": 0.5,
    },
}
```

## Fallback Decision Tree

```mermaid
flowchart TD
    A[Primary Provider Selected] --> B[Send Request]
    
    B --> C{Response Success?}
    C -->|Yes| D[Return Response]
    C -->|No| E{Error Type}
    
    E -->|Rate Limit| F[Check Rate Limit]
    E -->|Timeout| G[Check Timeout]
    E -->|Auth Error| H[Check Auth]
    E -->|Server Error| I[Check Server]
    E -->|Network Error| J[Check Network]
    
    F --> F1{Retry After?}
    F1 -->|Yes| F2[Wait and Retry]
    F1 -->|No| F3[Move to Fallback]
    
    G --> G1{Timeout < Max?}
    G1 -->|Yes| G2[Retry with Longer Timeout]
    G1 -->|No| G3[Move to Fallback]
    
    H --> H1[Refresh API Key]
    H1 --> H2{Key Valid?}
    H2 -->|Yes| H3[Retry]
    H2 -->|No| H4[Move to Fallback]
    
    I --> I1{5xx Error?}
    I1 -->|Yes| I2[Wait 5s]
    I2 --> I3[Retry]
    I1 -->|No| I4[Move to Fallback]
    
    J --> J1{Network Available?}
    J1 -->|Yes| J2[Retry]
    J1 -->|No| J3[Queue for Later]
    
    F3 --> K[Select Next Provider]
    G3 --> K
    H4 --> K
    I4 --> K
    
    K --> L{More Providers?}
    L -->|Yes| B
    L -->|No| M[Return Error]
    
    F2 --> C
    G2 --> C
    H3 --> C
    I3 --> C
    J2 --> C
```

## Fallback Chain Configuration

```python
FALLBACK_CHAINS = {
    "default": [
        {"provider": "openai", "weight": 1.0},
        {"provider": "anthropic", "weight": 0.9},
        {"provider": "gemini", "weight": 0.8},
        {"provider": "mistral", "weight": 0.7},
        {"provider": "deepseek", "weight": 0.6},
    ],
    "cost_optimized": [
        {"provider": "deepseek", "weight": 1.0},
        {"provider": "qwen", "weight": 0.9},
        {"provider": "ollama", "weight": 0.8},
        {"provider": "together", "weight": 0.7},
        {"provider": "mistral", "weight": 0.6},
    ],
    "performance": [
        {"provider": "anthropic", "weight": 1.0},
        {"provider": "openai", "weight": 0.95},
        {"provider": "gemini", "weight": 0.85},
        {"provider": "grok", "weight": 0.75},
        {"provider": "mistral", "weight": 0.65},
    ],
}
```

## Circuit Breaker Pattern

```mermaid
stateDiagram-v2
    [*] --> Closed
    Closed --> Open: Failure Threshold Exceeded
    Open --> HalfOpen: Timeout Expired
    HalfOpen --> Closed: Probe Success
    HalfOpen --> Open: Probe Failure
    
    state Closed {
        [*] --> Normal
        Normal --> CountFailures: Request Fails
        CountFailures --> Normal: Request Succeeds
    }
    
    state Open {
        [*] --> Rejecting
        Rejecting --> WaitTimeout: Wait Period
    }
    
    state HalfOpen {
        [*] --> Probing
        Probing --> Testing: Send Probe
    }
```

### Circuit Breaker Implementation

```python
class CircuitBreaker:
    """Circuit breaker for provider failure handling."""
    
    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: float = 60.0,
        half_open_max: int = 3,
    ):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.half_open_max = half_open_max
        
        self.state = "closed"
        self.failure_count = 0
        self.last_failure_time = 0
        self.half_open_count = 0
    
    def can_execute(self) -> bool:
        """Check if request can be executed."""
        if self.state == "closed":
            return True
        
        if self.state == "open":
            if time.time() - self.last_failure_time > self.recovery_timeout:
                self.state = "half_open"
                self.half_open_count = 0
                return True
            return False
        
        if self.state == "half_open":
            return self.half_open_count < self.half_open_max
        
        return False
    
    def record_success(self):
        """Record a successful request."""
        if self.state == "half_open":
            self.state = "closed"
            self.failure_count = 0
        elif self.state == "closed":
            self.failure_count = max(0, self.failure_count - 1)
    
    def record_failure(self):
        """Record a failed request."""
        self.failure_count += 1
        self.last_failure_time = time.time()
        
        if self.state == "half_open":
            self.state = "open"
        elif self.failure_count >= self.failure_threshold:
            self.state = "open"
```

## Rate Limiting Strategy

```mermaid
flowchart TD
    A[Request] --> B[Check Rate Limit]
    
    B --> C{Within Limit?}
    C -->|Yes| D[Process Request]
    C -->|No| E{Can Queue?}
    
    E -->|Yes| F[Add to Queue]
    E -->|No| G[Return RateLimitError]
    
    F --> H[Wait for Slot]
    H --> I{Timeout?}
    I -->|No| D
    I -->|Yes| G
    
    D --> J[Update Rate Counter]
    J --> K[Check Queue]
    K --> L{Queue Has Items?}
    L -->|Yes| H
    L -->|No| M[Done]
```

### Token Bucket Implementation

```python
class TokenBucket:
    """Token bucket rate limiter."""
    
    def __init__(self, capacity: int, refill_rate: float):
        """
        Args:
            capacity: Maximum tokens in bucket.
            refill_rate: Tokens per second refill rate.
        """
        self.capacity = capacity
        self.refill_rate = refill_rate
        self.tokens = capacity
        self.last_refill = time.time()
    
    def consume(self, tokens: int = 1) -> bool:
        """Try to consume tokens."""
        self._refill()
        
        if self.tokens >= tokens:
            self.tokens -= tokens
            return True
        return False
    
    def _refill(self):
        """Refill tokens based on elapsed time."""
        now = time.time()
        elapsed = now - self.last_refill
        self.tokens = min(
            self.capacity,
            self.tokens + elapsed * self.refill_rate
        )
        self.last_refill = now
    
    def wait_time(self, tokens: int = 1) -> float:
        """Calculate wait time for tokens."""
        self._refill()
        if self.tokens >= tokens:
            return 0.0
        needed = tokens - self.tokens
        return needed / self.refill_rate
```

## Multi-Factor Scoring

```mermaid
flowchart TD
    A[Request] --> B[Extract Features]
    
    B --> C[Cost Score]
    B --> D[Latency Score]
    B --> E[Quality Score]
    B --> F[Reliability Score]
    B --> G[Capability Score]
    
    C --> H[Normalize Scores]
    D --> H
    E --> H
    F --> H
    G --> H
    
    H --> I[Apply Weights]
    
    I --> J["Final Score = Σ(weight_i * score_i)"]
    
    J --> K[Rank Providers]
    K --> L[Select Top Provider]
    L --> M[Validate Selection]
    M --> N{Valid?}
    N -->|Yes| O[Return Provider]
    N -->|No| P[Select Next]
    P --> O
```

### Score Normalization

```python
def normalize_scores(scores: Dict[str, float]) -> Dict[str, float]:
    """Normalize scores to 0-1 range using min-max scaling."""
    if not scores:
        return {}
    
    min_score = min(scores.values())
    max_score = max(scores.values())
    range_score = max_score - min_score
    
    if range_score == 0:
        return {k: 1.0 for k in scores}
    
    return {
        k: (v - min_score) / range_score
        for k, v in scores.items()
    }
```

## Request Routing Example

```mermaid
sequenceDiagram
    participant Client
    participant Router
    participant CostCalc
    participant LatencyTrack
    participant HealthMon
    participant Provider1
    participant Provider2

    Client->>Router: route(request)
    Router->>CostCalc: calculate_costs()
    CostCalc-->>Router: cost_scores
    Router->>LatencyTrack: get_latencies()
    LatencyTrack-->>Router: latency_scores
    Router->>HealthMon: check_health()
    HealthMon-->>Router: health_status
    
    Router->>Router: compute_final_scores()
    Router->>Router: select_provider()
    
    Router->>Provider1: generate()
    Provider1-->>Router: error (rate limited)
    
    Router->>Router: activate_fallback()
    Router->>Provider2: generate()
    Provider2-->>Router: success
    
    Router->>LatencyTrack: record_latency()
    Router-->>Client: Response
```

## Strategy Selection Guide

| Scenario | Recommended Strategy | Rationale |
|----------|---------------------|-----------|
| Cost-sensitive | CostAware | Minimizes token spend |
| Latency-critical | LatencyAware | Meets SLO requirements |
| High availability | Weighted + Fallback | Balances multiple factors |
| Load distribution | Round-Robin | Even provider utilization |
| Specific capability | Capability | Ensures required features |
| Development/Testing | Random | Tests all providers |
| Production default | Balanced | Best overall performance |
