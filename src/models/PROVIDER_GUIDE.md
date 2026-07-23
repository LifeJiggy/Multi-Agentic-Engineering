# Provider Guide

## Overview

This guide covers all 15 supported model providers, their configuration, capabilities, and pricing. Use this reference to select the right provider for your use case.

## Provider Comparison Matrix

```mermaid
block-beta
    columns 4
    
    block:header:4
        columns 4
        H1["Provider"] H2["Type"] H3["Max Tokens"] H4["Cost Tier"]
    end
    
    block:openai:4
        columns 4
        O1["OpenAI"] O2["Cloud API"] O3["128K"] O4["$$$"]
    end
    
    block:anthropic:4
        columns 4
        A1["Anthropic"] A2["Cloud API"] A3["200K"] A4["$$$$"]
    end
    
    block:gemini:4
        columns 4
        G1["Gemini"] G2["Cloud API"] G3["1M"] G4["$$"]
    end
    
    block:cohere:4
        columns 4
        C1["Cohere"] C2["Cloud API"] C3["128K"] C4["$$"]
    end
    
    block:mistral:4
        columns 4
        M1["Mistral"] M2["Cloud API"] M3["128K"] M4["$$"]
    end
    
    block:ollama:4
        columns 4
        OL1["Ollama"] OL2["Local"] OL3["Variable"] OL4["$"]
    end
    
    block:together:4
        columns 4
        T1["Together"] T2["Cloud API"] T3["128K"] T4["$$"]
    end
    
    block:grok:4
        columns 4
        GR1["Grok"] GR2["Cloud API"] GR3["128K"] G4["$$$"]
    end
    
    block:deepseek:4
        columns 4
        D1["DeepSeek"] D2["Cloud API"] D3["128K"] D4["$"]
    end
    
    block:qwen:4
        columns 4
        Q1["Qwen"] Q2["Cloud API"] Q3["128K"] Q4["$"]
    end
    
    block:llama:4
        columns 4
        L1["Llama"] L2["Cloud/Local"] L3["Variable"] L4["$"]
    end
```

## Provider Configuration

### OpenAI

```mermaid
flowchart TD
    subgraph OpenAI Config
        A[API Key] --> B[Client Init]
        C[Organization] --> B
        D[Base URL] --> B
        E[Timeout] --> B
        
        B --> F{Request Type}
        F -->|Chat| G[chat.completions.create]
        F -->|Embeddings| H[embeddings.create]
        F -->|Images| I[images.generate]
    end
```

```python
# OpenAI Configuration
OPENAI_CONFIG = {
    "api_key": "sk-...",
    "organization": "org-...",  # Optional
    "base_url": "https://api.openai.com/v1",  # Custom endpoint
    "timeout": 30,
    "max_retries": 3,
    "models": {
        "gpt-4-turbo": {"max_tokens": 128000, "cost_per_1k": 0.03},
        "gpt-4o": {"max_tokens": 128000, "cost_per_1k": 0.005},
        "gpt-4o-mini": {"max_tokens": 128000, "cost_per_1k": 0.00015},
        "gpt-3.5-turbo": {"max_tokens": 16385, "cost_per_1k": 0.0005},
    }
}
```

### Anthropic

```mermaid
flowchart TD
    subgraph Anthropic Config
        A[API Key] --> B[Client Init]
        C[API Version] --> B
        D[Base URL] --> B
        
        B --> E{Request Type}
        E -->|Chat| F[messages.create]
        E -->|Tools| G[function_call]
        E -->|Vision| H[image content]
    end
```

```python
# Anthropic Configuration
ANTHROPIC_CONFIG = {
    "api_key": "sk-ant-...",
    "version": "2023-06-01",
    "base_url": "https://api.anthropic.com",
    "timeout": 60,
    "models": {
        "claude-3-5-sonnet": {"max_tokens": 200000, "cost_per_1k": 0.003},
        "claude-3-haiku": {"max_tokens": 200000, "cost_per_1k": 0.00025},
        "claude-3-opus": {"max_tokens": 200000, "cost_per_1k": 0.015},
    }
}
```

### Gemini

```mermaid
flowchart TD
    subgraph Gemini Config
        A[API Key] --> B[Client Init]
        C[Project ID] --> B
        D[Location] --> B
        
        B --> E{Request Type}
        E -->|Chat| F[generateContent]
        E -->|Embeddings| G[embedContent]
        E -->|Vision| H[multimodal input]
    end
```

```python
# Gemini Configuration
GEMINI_CONFIG = {
    "api_key": "AIza...",
    "project_id": "your-project",
    "location": "us-central1",
    "models": {
        "gemini-1.5-pro": {"max_tokens": 1000000, "cost_per_1k": 0.00125},
        "gemini-1.5-flash": {"max_tokens": 1000000, "cost_per_1k": 0.000075},
        "gemini-pro": {"max_tokens": 8192, "cost_per_1k": 0.0005},
    }
}
```

### Cohere

```mermaid
flowchart TD
    subgraph Cohere Config
        A[API Key] --> B[Client Init]
        C[Base URL] --> B
        
        B --> E{Request Type}
        E -->|Chat| F[chat]
        E -->|Generate| G[generate]
        E -->|Embed| H[embed]
    end
```

```python
# Cohere Configuration
COHERE_CONFIG = {
    "api_key": "...",
    "base_url": "https://api.cohere.ai",
    "models": {
        "command-r-plus": {"max_tokens": 128000, "cost_per_1k": 0.003},
        "command-r": {"max_tokens": 128000, "cost_per_1k": 0.00015},
    }
}
```

### Mistral

```mermaid
flowchart TD
    subgraph Mistral Config
        A[API Key] --> B[Client Init]
        C[Base URL] --> B
        
        B --> E{Request Type}
        E -->|Chat| F[chat.complete]
        E -->|Embed| G[embeddings]
    end
```

```python
# Mistral Configuration
MISTRAL_CONFIG = {
    "api_key": "...",
    "base_url": "https://api.mistral.ai",
    "models": {
        "mistral-large": {"max_tokens": 128000, "cost_per_1k": 0.002},
        "mistral-medium": {"max_tokens": 32000, "cost_per_1k": 0.0027},
        "mistral-small": {"max_tokens": 32000, "cost_per_1k": 0.001},
    }
}
```

### Ollama (Local)

```mermaid
flowchart TD
    subgraph Ollama Config
        A[Base URL] --> B[Client Init]
        C[Model Name] --> B
        
        B --> E{Request Type}
        E -->|Chat| F[chat]
        E -->|Generate| G[generate]
        E -->|Pull| H[pull model]
    end
```

```python
# Ollama Configuration
OLLAMA_CONFIG = {
    "base_url": "http://localhost:11434",
    "models": {
        "llama3": {"max_tokens": 8192, "cost_per_1k": 0},
        "mistral": {"max_tokens": 8192, "cost_per_1k": 0},
        "codellama": {"max_tokens": 16384, "cost_per_1k": 0},
    }
}
```

### Together

```mermaid
flowchart TD
    subgraph Together Config
        A[API Key] --> B[Client Init]
        C[Base URL] --> B
        
        B --> E{Request Type}
        E -->|Chat| F[chat.complete]
        E -->|Models| G[list models]
    end
```

```python
# Together Configuration
TOGETHER_CONFIG = {
    "api_key": "...",
    "base_url": "https://api.together.xyz",
    "models": {
        "meta-llama/Llama-3-70b": {"max_tokens": 128000, "cost_per_1k": 0.0009},
        "mistralai/Mixtral-8x7B": {"max_tokens": 32000, "cost_per_1k": 0.0006},
    }
}
```

### Grok

```mermaid
flowchart TD
    subgraph Grok Config
        A[API Key] --> B[Client Init]
        C[Base URL] --> B
        
        B --> E{Request Type}
        E -->|Chat| F[chat.complete]
        E -->|Search| G[real-time data]
    end
```

```python
# Grok Configuration
GROK_CONFIG = {
    "api_key": "...",
    "base_url": "https://api.x.ai",
    "models": {
        "grok-2": {"max_tokens": 128000, "cost_per_1k": 0.003},
        "grok-2-mini": {"max_tokens": 128000, "cost_per_1k": 0.0003},
    }
}
```

### DeepSeek

```mermaid
flowchart TD
    subgraph DeepSeek Config
        A[API Key] --> B[Client Init]
        C[Base URL] --> B
        
        B --> E{Request Type}
        E -->|Chat| F[chat.complete]
        E -->|Code| G[code completion]
    end
```

```python
# DeepSeek Configuration
DEEPSEEK_CONFIG = {
    "api_key": "...",
    "base_url": "https://api.deepseek.com",
    "models": {
        "deepseek-chat": {"max_tokens": 128000, "cost_per_1k": 0.00014},
        "deepseek-coder": {"max_tokens": 128000, "cost_per_1k": 0.00014},
    }
}
```

### Qwen

```mermaid
flowchart TD
    subgraph Qwen Config
        A[API Key] --> B[Client Init]
        C[Base URL] --> B
        
        B --> E{Request Type}
        E -->|Chat| F[chat.complete]
        E -->|Vision| G[multimodal]
    end
```

```python
# Qwen Configuration
QWEN_CONFIG = {
    "api_key": "...",
    "base_url": "https://dashscope.aliyuncs.com",
    "models": {
        "qwen-turbo": {"max_tokens": 128000, "cost_per_1k": 0.000002},
        "qwen-plus": {"max_tokens": 128000, "cost_per_1k": 0.000004},
        "qwen-max": {"max_tokens": 128000, "cost_per_1k": 0.00004},
    }
}
```

### Llama (via various providers)

```mermaid
flowchart TD
    subgraph Llama Config
        A[Provider Selection] --> B{Host}
        B -->|Local| C[Ollama]
        B -->|Cloud| D[Together/Replicate]
        
        C --> E[Client Init]
        D --> E
        
        E --> F{Request Type}
        F -->|Chat| G[chat.complete]
        F -->|Complete| H[text.complete]
    end
```

```python
# Llama Configuration
LLAMA_CONFIG = {
    "providers": {
        "ollama": {"base_url": "http://localhost:11434"},
        "together": {"api_key": "...", "base_url": "https://api.together.xyz"},
        "replicate": {"api_token": "..."},
    },
    "models": {
        "llama-3-70b": {"max_tokens": 128000, "cost_per_1k": 0.0009},
        "llama-3-8b": {"max_tokens": 8192, "cost_per_1k": 0.0001},
    }
}
```

## Capability Matrix

```mermaid
quadrantChart
    title Provider Capability vs Cost
    x-axis Low Cost --> High Cost
    y-axis Low Capability --> High Capability
    quadrant-1 Premium Powerhouses
    quadrant-2 Budget Champions
    quadrant-3 Niche Players
    quadrant-4 Sweet Spot
    OpenAI: [0.7, 0.95]
    Anthropic: [0.8, 0.98]
    Gemini: [0.5, 0.9]
    Cohere: [0.4, 0.6]
    Mistral: [0.4, 0.7]
    Ollama: [0.05, 0.5]
    Together: [0.3, 0.7]
    Grok: [0.6, 0.75]
    DeepSeek: [0.1, 0.65]
    Qwen: [0.1, 0.7]
```

## Cost Comparison

```mermaid
pie title Cost per 1K Tokens (Input)
    "OpenAI GPT-4 Turbo" : 30
    "Anthropic Claude 3.5" : 30
    "Gemini 1.5 Pro" : 12.5
    "Mistral Large" : 20
    "DeepSeek Chat" : 1.4
    "Qwen Turbo" : 0.2
    "Ollama Local" : 0
```

## Latency Benchmarks

```mermaid
xychart-beta
    title Average Response Latency (seconds)
    x-axis ["OpenAI", "Anthropic", "Gemini", "Cohere", "Mistral", "DeepSeek", "Qwen"]
    y-axis "Latency (s)" 0 --> 5
    bar [1.2, 1.5, 0.9, 1.8, 1.4, 2.1, 2.5]
```

## Provider Selection Decision Tree

```mermaid
flowchart TD
    Start[Need LLM] --> Q1{Budget?}
    
    Q1 -->|Free/Local| Q2{Hardware?}
    Q2 -->|GPU Available| Ollama[Ollama + Llama]
    Q2 -->|CPU Only| Q3[Qwen API - Free Tier]
    
    Q1 -->|Low Budget| Q4{Primary Use?}
    Q4 -->|Code| DeepSeek[DeepSeek Coder]
    Q4 -->|General| Qwen[Qwen API]
    Q4 -->|Research| Together[Together AI]
    
    Q1 -->|Medium Budget| Q5{Need Vision?}
    Q5 -->|Yes| Gemini[Gemini 1.5]
    Q5 -->|No| Q6{Need Real-time?}
    Q6 -->|Yes| Grok[Grok 2]
    Q6 -->|No| Mistral[Mistral Large]
    
    Q1 -->|High Budget| Q7{Need Long Context?}
    Q7 -->|Yes >100K| Gemini2[Gemini 1.5 Pro]
    Q7 -->|No| Q8{Need Best Quality?}
    Q8 -->|Yes| Anthropic[Claude 3.5]
    Q8 -->|No| OpenAI[OpenAI GPT-4]
```

## Rate Limits by Provider

| Provider | Free Tier | Paid Tier | Enterprise |
|----------|-----------|-----------|------------|
| OpenAI | 3 RPM | 500 RPM | Custom |
| Anthropic | 1 RPM | 1000 RPM | Custom |
| Gemini | 60 RPM | 600 RPM | Custom |
| Cohere | 10 RPM | 1000 RPM | Custom |
| Mistral | 30 RPM | 1000 RPM | Custom |
| Together | 20 RPM | 1000 RPM | Custom |
| Grok | 1 RPM | 60 RPM | Custom |
| DeepSeek | 10 RPM | 1000 RPM | Custom |
| Qwen | 10 RPM | 1000 RPM | Custom |
| Ollama | Unlimited | N/A | N/A |

## Error Handling Patterns

```mermaid
flowchart TD
    A[Request Error] --> B{Error Type}
    
    B -->|Rate Limit 429| C[Wait + Retry]
    C --> D[Exponential Backoff]
    D --> E{Retries Left?}
    E -->|Yes| F[Try Fallback Provider]
    E -->|No| G[Return RateLimitError]
    
    B -->|Auth 401| H[Refresh API Key]
    H --> I{Key Valid?}
    I -->|Yes| J[Retry Request]
    I -->|No| K[Return AuthError]
    
    B -->|Timeout| L[Increase Timeout]
    L --> M[Retry Request]
    
    B -->|Server 500| N[Wait 5s]
    N --> O[Retry with Fallback]
    
    B -->|Network| P[Check Connectivity]
    P --> Q[Retry After 30s]
```

## Adding a New Provider

```mermaid
flowchart TD
    A[New Provider] --> B[Create Provider Class]
    B --> C[Extend BaseProvider]
    C --> D[Implement Required Methods]
    D --> E[generate]
    D --> F[stream]
    D --> G[count_tokens]
    D --> H[health_check]
    D --> I[get_capabilities]
    
    E --> J[Add to Registry]
    F --> J
    G --> J
    H --> J
    I --> J
    
    J --> K[Add Configuration]
    K --> L[Add to Fallback Chain]
    L --> M[Write Tests]
    M --> N[Update Documentation]
```
