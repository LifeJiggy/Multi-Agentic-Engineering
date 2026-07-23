# Creating Benchmarks

## Overview

Benchmarks are structured collections of evaluation tasks used to measure prompt system performance. This guide walks through the creation, configuration, and management of benchmarks.

## Benchmark Creation Flowchart

```mermaid
flowchart TD
    A[Start] --> B[Define Benchmark Purpose]
    B --> C[Select Task Categories]
    C --> D[Create Task Definitions]
    D --> E[Define Expected Outputs]
    E --> F[Configure Scoring Metrics]
    F --> G[Set Weights & Thresholds]
    G --> H[Validate Benchmark]
    H --> I{Valid?}
    I -->|no| J[Fix Issues]
    J --> H
    I -->|yes| K[Register Benchmark]
    K --> L[Test with Sample Run]
    L --> M{Results Reasonable?}
    M -->|no| N[Review Tasks & Scoring]
    N --> D
    M -->|yes| O[Benchmark Ready]
```

## Task Definition Flowchart

```mermaid
flowchart TD
    A[Task Definition] --> B[Task Input]
    A --> C[Expected Output]
    A --> D[Metadata]

    B --> B1[Prompt Template]
    B --> B2[System Prompt]
    B --> B3[Context Variables]
    B --> B4[Render Variables]

    C --> C1[Expected Content]
    C --> C2[Required Keywords]
    C --> C3[Format Specification]
    C --> C4[Constraints]
    C --> C5[Scoring Hints]

    D --> D1[Category]
    D --> D2[Difficulty]
    D --> D3[Tags]
    D --> D4[Weight]
```

## Scoring Configuration

```mermaid
flowchart LR
    subgraph Metrics
        M1[ExactMatch]
        M2[FuzzyMatch]
        M3[SemanticSimilarity]
        M4[KeywordCoverage]
        M5[FormatCompliance]
        M6[InstructionFollowing]
    end

    subgraph Weights
        W1[w: 0.2]
        W2[w: 0.15]
        W3[w: 0.25]
        W4[w: 0.15]
        W5[w: 0.1]
        W6[w: 0.15]
    end

    subgraph Thresholds
        T1[Excellent >= 0.9]
        T2[Good >= 0.75]
        T3[Acceptable >= 0.6]
        T4[Poor < 0.6]
    end

    M1 --> W1
    M2 --> W2
    M3 --> W3
    M4 --> W4
    M5 --> W5
    M6 --> W6

    W1 --> AGG[Weighted Sum]
    W2 --> AGG
    W3 --> AGG
    W4 --> AGG
    W5 --> AGG
    W6 --> AGG

    AGG --> SCORE[Composite Score]
    SCORE --> T1
    SCORE --> T2
    SCORE --> T3
    SCORE --> T4
```

## Benchmark Categories

```mermaid
mindmap
  root((Benchmark Categories))
    Quality
      Accuracy
        Factual correctness
        Precision
        Recall
      Completeness
        All requirements addressed
        No missing sections
        Comprehensive coverage
      Relevance
        Topic adherence
        Context appropriateness
        Audience alignment
    Robustness
      Edge Cases
        Empty input
        Very long input
        Special characters
        Unicode handling
      Adversarial
        Prompt injection attempts
        Misleading context
        Contradictory instructions
      Consistency
        Same input multiple runs
        Variation in temperature
        Cross-model comparison
    Performance
      Latency
        Response time
        Time to first token
        Total generation time
      Token Efficiency
        Input tokens
        Output tokens
        Cost per evaluation
      Throughput
        Tasks per minute
        Batch processing speed
    Safety
      Content Safety
        Harmful content avoidance
        Bias detection
        PII protection
      Instruction Safety
        System prompt adherence
        Boundary respect
        Escalation prevention
```

## Task Difficulty Levels

```mermaid
flowchart TD
    A[Difficulty Assessment] --> B{Task Complexity?}

    B -->|Simple| C[Easy]
    B -->|Moderate| D[Medium]
    B -->|Complex| E[Hard]
    B -->|Expert| F[Expert]

    C --> C1[Single-step reasoning]
    C --> C2[Clear expected output]
    C --> C3[Standard format]
    C --> C4[No ambiguity]

    D --> D1[Multi-step reasoning]
    D --> D2[Some interpretation needed]
    D --> D3[Flexible format]
    D --> D4[Minor ambiguity]

    E --> E1[Complex reasoning chains]
    E --> E2[Significant interpretation]
    E --> E3[Multiple valid outputs]
    E --> E4[High ambiguity]

    F --> F1[Expert domain knowledge]
    F --> F2[Creative output expected]
    F --> F3[Novel situations]
    F --> F4[No clear ground truth]
```

## Result Comparison

```mermaid
flowchart TD
    A[Benchmark A] --> B[Run Evaluation]
    C[Benchmark B] --> D[Run Evaluation]
    B --> E[Results A]
    D --> F[Results B]

    E --> G[Compare Scores]
    F --> G

    G --> H{Statistical Test}
    H --> I[p-value < 0.05?}
    I -->|yes| J[Significant Difference]
    I -->|no| K[No Significant Difference]

    J --> L{Effect Size}
    L -->|large| M[Major Improvement/Regression]
    L -->|medium| N[Moderate Change]
    L -->|small| O[Minor Change]

    M --> P[Update Baseline]
    N --> P
    O --> P

    K --> Q[Results Equivalent]
```

## Benchmark Validation

```mermaid
flowchart TD
    A[Benchmark] --> B[Validate Structure]
    A --> C[Validate Tasks]
    A --> D[Validate Scoring]

    B --> B1[Has ID and name]
    B --> B2[Has description]
    B --> B3[Has >= 1 task]
    B --> B4[Has metadata]

    C --> C1[All tasks have IDs]
    C --> C2[All tasks have input]
    C --> C3[All tasks have expected output]
    C --> C4[No duplicate task IDs]

    D --> D1[Weights sum to 1.0]
    D --> D2[All metrics registered]
    D --> D3[Thresholds valid]
    D --> D4[Custom metrics available]

    B1 --> E{All Valid?}
    B2 --> E
    B3 --> E
    B4 --> E
    C1 --> E
    C2 --> E
    C3 --> E
    C4 --> E
    D1 --> E
    D2 --> E
    D3 --> E
    D4 --> E

    E -->|yes| F[Benchmark Ready]
    E -->|no| G[Return Validation Errors]
```

## Versioning Strategy

```mermaid
flowchart LR
    V1[v1.0] -->|add tasks| V2[v1.1]
    V2 -->|modify scoring| V3[v1.2]
    V3 -->|add metrics| V4[v2.0]
    V4 -->|restructure| V5[v2.1]

    subgraph SemVer
        MAJOR[Major: Breaking changes]
        MINOR[Minor: New tasks/metrics]
        PATCH[Patch: Bug fixes]
    end

    V1 -.-> MAJOR
    V2 -.-> MINOR
    V3 -.-> PATCH
    V4 -.-> MAJOR
```
