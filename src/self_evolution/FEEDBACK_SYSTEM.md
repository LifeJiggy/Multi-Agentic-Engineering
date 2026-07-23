# Feedback System

## Overview

The feedback system collects, analyzes, and stores feedback from multiple sources to drive the self-evolution process. It provides sentiment analysis, insight extraction, and knowledge accumulation capabilities.

## Feedback Collection Sequence

```mermaid
sequenceDiagram
    participant U as User/System
    participant F as FeedbackCollector
    participant Q as FeedbackQueue
    participant A as SentimentAnalyzer
    participant K as KnowledgeStore
    participant E as EvolutionEngine

    U->>F: submit_feedback()
    F->>F: validate_input()
    F->>Q: enqueue(feedback)
    
    loop Processing Loop
        Q->>A: dequeue_next()
        A->>A: analyze_sentiment()
        A->>A: extract_insights()
        A->>K: store_insight(insight)
    end
    
    E->>K: query_insights(pattern)
    K-->>E: relevant_insights
    E->>E: apply_knowledge()
    
    Note over F,Q: Async processing with backpressure
    Note over A,K: ML-based analysis pipeline
```

## Sentiment Analysis Pipeline

```mermaid
flowchart TD
    A[Raw Feedback] --> B[Preprocessing]
    B --> C[Tokenization]
    C --> D[Feature Extraction]
    
    D --> E{Analysis Type}
    E -->|Text| F[Text Sentiment]
    E -->|Numerical| G[Score Analysis]
    E -->|Categorical| H[Category Mapping]
    
    F --> I[Sentiment Scoring]
    G --> I
    H --> I
    
    I --> J[Confidence Calculation]
    J --> K{Confidence > Threshold?}
    
    K -->|Yes| L[High Confidence Result]
    K -->|No| M[Low Confidence Flag]
    
    L --> N[Insight Extraction]
    M --> O[Manual Review Queue]
    
    N --> P[Store Result]
    O --> P
    
    style A fill:#e3f2fd
    style L fill:#c8e6c9
    style M fill:#fff3e0
    style O fill:#ffcdd2
```

### Sentiment Categories

| Category | Score Range | Description |
|----------|-------------|-------------|
| Very Positive | 0.8 - 1.0 | Strong satisfaction |
| Positive | 0.6 - 0.8 | General satisfaction |
| Neutral | 0.4 - 0.6 | No strong sentiment |
| Negative | 0.2 - 0.4 | Dissatisfaction |
| Very Negative | 0.0 - 0.2 | Strong dissatisfaction |

## Knowledge Accumulation Flow

```mermaid
flowchart TD
    A[New Insight] --> B[Deduplication Check]
    B --> C{Duplicate?}
    
    C -->|Yes| D[Update Existing]
    C -->|No| E[Create Entry]
    
    D --> F[Increment Confidence]
    E --> G[Initialize Confidence]
    
    F --> H[Link Relationships]
    G --> H
    
    H --> I[Update Knowledge Graph]
    I --> J[Recompute Centrality]
    
    J --> K{Critical Knowledge?}
    K -->|Yes| L[Alert Evolution Engine]
    K -->|No| M[Store in Archive]
    
    L --> N[Trigger Evolution Cycle]
    M --> O[Update Index]
    
    style A fill:#e3f2fd
    style L fill:#fff3e0
    style N fill:#c8e6c9
```

### Knowledge Categories

```mermaid
flowchart LR
    subgraph Knowledge Types
        A[Success Patterns]
        B[Failure Patterns]
        C[User Preferences]
        D[System Behaviors]
        E[Error Signatures]
    end

    subgraph Storage
        F[Hot Cache]
        G[Warm Storage]
        H[Cold Archive]
    end

    A --> F
    B --> F
    C --> G
    D --> G
    E --> H
```

## Feedback Processing Pipeline

```mermaid
flowchart TD
    A[Feedback Ingestion] --> B[Validation]
    B --> C{Valid?}
    
    C -->|No| D[Reject with Reason]
    C -->|Yes| E[Normalization]
    
    E --> F[Enrichment]
    F --> G[Context Attachment]
    
    G --> H[Prioritization]
    H --> I{Priority?}
    
    I -->|Critical| J[Immediate Processing]
    I -->|High| K[Queue Priority]
    I -->|Normal| L[Standard Queue]
    
    J --> M[Analysis]
    K --> M
    L --> M
    
    M --> N[Insight Generation]
    N --> O[Quality Check]
    
    O --> P{Quality Pass?}
    P -->|Yes| Q[Store Insight]
    P -->|No| R[Refine or Discard]
    
    style D fill:#ffcdd2
    style J fill:#c8e6c9
    style R fill:#fff3e0
```

## Insight Aggregation

```mermaid
flowchart TD
    A[Multiple Insights] --> B[Group by Topic]
    B --> C[Group by Time Window]
    C --> D[Group by Source]
    
    D --> E[Aggregate Scores]
    E --> F[Compute Consensus]
    
    F --> G{Consensus Level}
    G -->|Strong| H[High Priority Insight]
    G -->|Moderate| I[Medium Priority Insight]
    G -->|Weak| J[Low Priority Insight]
    
    H --> K[Store Aggregated Insight]
    I --> K
    J --> L[Archive for Future]
    
    K --> M[Notify Evolution Engine]
    
    style H fill:#c8e6c9
    style I fill:#fff3e0
    style J fill:#e0e0e0
```

## Feedback Source Integration

```mermaid
flowchart TD
    subgraph Sources
        A[User Ratings]
        B[Error Logs]
        C[Task Outcomes]
        D[System Metrics]
        E[Manual Annotations]
    end

    subgraph Collection
        F[FeedbackCollector]
        G[Validation Layer]
        H[Normalization]
    end

    subgraph Processing
        I[Sentiment Analyzer]
        J[Pattern Extractor]
        K[Insight Generator]
    end

    subgraph Storage
        L[Knowledge Store]
        M[Analytics DB]
    end

    A --> F
    B --> F
    C --> F
    D --> F
    E --> F
    
    F --> G
    G --> H
    
    H --> I
    H --> J
    
    I --> K
    J --> K
    
    K --> L
    K --> M
```

## Retention and Archival

| Data Type | Retention | Archive After |
|-----------|-----------|---------------|
| Raw Feedback | 30 days | 90 days |
| Sentiment Scores | 90 days | 1 year |
| Insights | 1 year | 5 years |
| Aggregated Reports | 2 years | Permanent |
| Error Patterns | 6 months | 2 years |

## Performance Metrics

| Metric | Target | Measurement |
|--------|--------|-------------|
| Collection Latency | <100ms | P99 |
| Analysis Throughput | >1000/min | Sustained |
| Insight Accuracy | >85% | vs Human Label |
| Deduplication Rate | >95% | Unique Insights |
| Storage Efficiency | <1KB/Insight | Average Size |
