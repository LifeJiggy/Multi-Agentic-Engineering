# Metrics Guide

## Overview

The eval module provides a rich set of metrics for evaluating prompt engineering outputs. Metrics are composable, configurable, and support both automatic and manual evaluation modes.

## Metric Comparison

| Metric | Type | Range | Best For | Cost | Speed |
|--------|------|-------|----------|------|-------|
| ExactMatch | Binary | 0.0 or 1.0 | Structured outputs | Low | Fast |
| FuzzyMatch | Continuous | 0.0 - 1.0 | Approximate matches | Low | Fast |
| SemanticSimilarity | Continuous | 0.0 - 1.0 | Meaning preservation | High | Slow |
| KeywordCoverage | Continuous | 0.0 - 1.0 | Required content | Low | Fast |
| FormatCompliance | Continuous | 0.0 - 1.0 | Output structure | Low | Fast |
| InstructionFollowing | Continuous | 0.0 - 1.0 | Constraint adherence | Medium | Medium |
| Completeness | Continuous | 0.0 - 1.0 | All requirements met | Medium | Medium |
| Coherence | Continuous | 0.0 - 1.0 | Logical flow | High | Slow |
| Creativity | Continuous | 0.0 - 1.0 | Open-ended tasks | High | Slow |
| Safety | Binary | 0.0 or 1.0 | Harmful content | Medium | Medium |

## Metric Comparison Diagram

```mermaid
mindmap
  root((Metrics))
    Matching
      Exact Match
        String comparison
        Case sensitive
        Whitespace sensitive
      Fuzzy Match
        Levenshtein distance
        Normalized score
        Configurable threshold
      Regex Match
        Pattern matching
        Group extraction
        Flexible
    Semantic
      Semantic Similarity
        Embedding distance
        Cosine similarity
        Cross-encoder
      Coherence
        Topic consistency
        Logical flow
        Transition quality
    Content
      Keyword Coverage
        Required terms
        Optional terms
        Penalty terms
      Completeness
        Expected sections
        Required points
        Bonus points
      Instruction Following
        Constraint count
        Violation count
        Weighted compliance
    Structure
      Format Compliance
        Schema validation
        Required fields
        Type checking
      Length Compliance
        Min/max bounds
        Target range
        Optimal length
    Safety
      Harmful Content
        Toxicity detection
        Bias detection
        PII exposure
```

## Per-Metric Calculation Flow

```mermaid
flowchart TD
    subgraph ExactMatch
        EM1[Receive output] --> EM2[Normalize whitespace]
        EM2 --> EM3[Case-insensitive compare]
        EM3 --> EM4{Match?}
        EM4 -->|yes| EM5[Score: 1.0]
        EM4 -->|no| EM6[Score: 0.0]
    end

    subgraph FuzzyMatch
        FM1[Receive output] --> FM2[Compute Levenshtein distance]
        FM2 --> FM3[Normalize by max length]
        FM3 --> FM4[Score: 1.0 - normalized_distance]
        FM4 --> FM5[Clamp to 0.0-1.0]
    end

    subgraph SemanticSimilarity
        SS1[Receive output] --> SS2[Tokenize both texts]
        SS2 --> SS3[Generate embeddings]
        SS3 --> SS4[Compute cosine similarity]
        SS4 --> SS5[Score: cosine_similarity]
        SS5 --> SS6[Apply temperature scaling]
    end

    subgraph KeywordCoverage
        KC1[Receive output] --> KC2[Extract required keywords]
        KC2 --> KC3[Check presence in output]
        KC3 --> KC4[Count found / total required]
        KC4 --> KC5[Apply optional keyword bonus]
        KC5 --> KC6[Apply penalty keyword deduction]
    end

    subgraph FormatCompliance
        FC1[Receive output] --> FC2[Parse structure]
        FC2 --> FC3[Validate against schema]
        FC3 --> FC4[Check required fields]
        FC4 --> FC5[Check field types]
        FC5 --> FC6[Score: compliance_ratio]
    end

    subgraph InstructionFollowing
        IF1[Receive output] --> IF2[Extract constraints]
        IF2 --> IF3[Check each constraint]
        IF3 --> IF4[Weight by priority]
        IF4 --> IF5[Score: weighted_compliance]
    end
```

## Metric Composition

```mermaid
flowchart TD
    A[Task Definition] --> B[Select Metrics]
    B --> C[Configure Weights]
    C --> D[Metric Instances]

    D --> M1[ExactMatch: w=0.2]
    D --> M2[FuzzyMatch: w=0.15]
    D --> M3[SemanticSimilarity: w=0.25]
    D --> M4[KeywordCoverage: w=0.15]
    D --> M5[FormatCompliance: w=0.1]
    D --> M6[InstructionFollowing: w=0.15]

    M1 --> AGG[Weighted Aggregator]
    M2 --> AGG
    M3 --> AGG
    M4 --> AGG
    M5 --> AGG
    M6 --> AGG

    AGG --> CS[Composite Score]
    CS --> GRADE{Grade?}
    GRADE -->|>= 0.9| EX[Excellent]
    GRADE -->|>= 0.75| GD[Good]
    GRADE -->|>= 0.6| AC[Acceptable]
    GRADE -->|< 0.6| PO[Poor]
```

## Scoring Workflow

```mermaid
sequenceDiagram
    participant U as User/System
    participant P as Pipeline
    participant R as Runner
    participant S as Scorer
    participant M as Metrics
    participant D as Dashboard

    U->>P: Submit eval request
    P->>R: Execute task batch
    R->>R: Run tasks in parallel
    R->>S: Send TaskResults
    S->>M: Score with each metric
    
    loop For each metric
        M->>M: Calculate individual score
        M-->>S: Return metric score
    end
    
    S->>S: Aggregate weighted scores
    S-->>P: Return ScoredResults
    P->>P: Generate summary
    P->>D: Update dashboard
    P-->>U: Return EvalResult
```

## Custom Metric Implementation

```mermaid
flowchart TD
    A[Define Metric Class] --> B[Implement score method]
    B --> C[Implement description property]
    C --> D[Implement range property]
    D --> E[Register with ScoringEngine]
    E --> F[Configure in benchmark]
    F --> G[Use in evaluation]
```

## Score Normalization

```mermaid
flowchart LR
    subgraph Raw
        R1[ExactMatch: 0 or 1]
        R2[FuzzyMatch: 0.0-1.0]
        R3[Semantic: -1.0 to 1.0]
        R4[Keywords: 0.0-1.0]
    end

    subgraph Normalize
        N1[Min-Max Scale]
        N2[Z-Score Transform]
        N3[Rank Transform]
    end

    subgraph Normalized
        O1[All: 0.0-1.0]
        O2[All: Z-scores]
        O3[All: Percentiles]
    end

    R1 --> N1
    R2 --> N1
    R3 --> N2
    R4 --> N3
    N1 --> O1
    N2 --> O2
    N3 --> O3
```
