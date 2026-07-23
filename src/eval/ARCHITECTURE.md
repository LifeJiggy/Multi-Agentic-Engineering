# Eval Module Architecture

## Overview

The eval module provides a comprehensive evaluation pipeline for prompt engineering systems. It supports automated benchmarking, regression detection, and multi-dimensional quality assessment across prompt versions, model configurations, and task categories.

## Pipeline Architecture

```mermaid
classDiagram
    class EvalPipeline {
        -config: EvalConfig
        -registry: BenchmarkRegistry
        -runner: EvalRunner
        -reporter: EvalReporter
        -detector: RegressionDetector
        +run(benchmark_id: str) EvalResult
        +run_all() List~EvalResult~
        +compare(version_a: str, version_b: str) ComparisonResult
        +get_history(benchmark_id: str) List~EvalResult~
    }

    class EvalRunner {
        -executor: TaskExecutor
        -scorer: ScoringEngine
        -parallelism: int
        -timeout: float
        +execute_task(task: EvalTask) TaskResult
        +execute_batch(tasks: List~EvalTask~) BatchResult
        +retry(task: EvalTask, max_retries: int) TaskResult
    }

    class ScoringEngine {
        -metrics: Dict~str, Metric~
        -weights: Dict~str, float~
        +score(task_result: TaskResult) ScoredResult
        +composite_score(scores: Dict~str, float~) float
        +normalize(scores: Dict~str, float~) Dict~str, float~
        +get_metric(name: str) Metric
    }

    class BenchmarkRegistry {
        -benchmarks: Dict~str, Benchmark~
        -metadata: Dict~str, BenchmarkMetadata~
        +register(benchmark: Benchmark) None
        +get(benchmark_id: str) Benchmark
        +list_all() List~Benchmark~
        +filter_by_category(category: str) List~Benchmark~
        +filter_by_difficulty(difficulty: str) List~Benchmark~
    }

    class EvalReporter {
        -formatter: ReportFormatter
        -exporters: List~Exporter~
        +generate_report(results: List~EvalResult~) Report
        +export(report: Report, format: str) str
        +generate_trend_report(history: List~EvalResult~) TrendReport
        +generate_comparison_report(a: EvalResult, b: EvalResult) ComparisonReport
    }

    class RegressionDetector {
        -threshold: float
        -min_samples: int
        -significance_level: float
        +detect(result: EvalResult, baseline: List~EvalResult~) RegressionReport
        +is_significant(change: float, history: List~float~) bool
        +calculate_trend(history: List~float~) TrendInfo
        +alert(regression: RegressionReport) None
    }

    class Benchmark {
        +id: str
        +name: str
        +tasks: List~EvalTask~
        +metadata: BenchmarkMetadata
        +category: str
        +difficulty: str
        +add_task(task: EvalTask) None
        +get_tasks() List~EvalTask~
        +size() int
    }

    class EvalTask {
        +id: str
        +input: TaskInput
        +expected: ExpectedOutput
        +category: str
        +difficulty: str
        +tags: List~str~
        +validate() bool
        +to_dict() Dict
    }

    class TaskResult {
        +task_id: str
        +output: str
        +latency: float
        +token_usage: TokenUsage
        +metadata: Dict
        +success: bool
        +error: Optional~str~
    }

    class ScoredResult {
        +task_result: TaskResult
        +scores: Dict~str, float~
        +composite: float
        +grade: str
        +breakdown: Dict~str, ScoreBreakdown~
    }

    class EvalResult {
        +benchmark_id: str
        +version: str
        +timestamp: datetime
        +scored_results: List~ScoredResult~
        +summary: EvalSummary
        +metadata: Dict
        +mean_score: float
        +std_dev: float
    }

    EvalPipeline --> EvalRunner : uses
    EvalPipeline --> EvalReporter : uses
    EvalPipeline --> RegressionDetector : uses
    EvalPipeline --> BenchmarkRegistry : uses
    EvalRunner --> ScoringEngine : uses
    BenchmarkRegistry --> Benchmark : contains
    Benchmark --> EvalTask : contains
    EvalRunner ..> TaskResult : produces
    ScoringEngine ..> ScoredResult : produces
    EvalPipeline ..> EvalResult : produces
```

## Data Flow

```mermaid
flowchart TD
    A[Benchmark Registry] -->|load tasks| B[Eval Runner]
    B -->|execute task| C[Task Executor]
    C -->|call model| D[Prompt System]
    D -->|raw output| C
    C -->|TaskResult| E[Scoring Engine]
    E -->|apply metrics| F[Metric Calculators]
    F -->|scores| E
    E -->|ScoredResult| G[Aggregate Results]
    G -->|EvalResult| H[Regression Detector]
    H -->|compare vs baseline| I{Regression?}
    I -->|yes| J[Alert Manager]
    I -->|no| K[Store Result]
    G -->|EvalResult| L[Eval Reporter]
    L -->|format| M[Report Generator]
    M -->|output| N[Dashboard / Export]

    subgraph Metrics
        F
        F1[Exact Match]
        F2[Fuzzy Match]
        F3[Semantic Similarity]
        F4[Keyword Coverage]
        F5[Format Compliance]
        F6[Task-Specific Custom]
    end

    subgraph Benchmarks
        A
        A1[Quality Assessment]
        A2[Robustness Testing]
        A3[Edge Cases]
        A4[Regression Suite]
        A5[Performance Benchmarks]
    end
```

## Metrics Subsystem

```mermaid
flowchart LR
    subgraph Input
        TR[TaskResult]
        EX[ExpectedOutput]
    end

    subgraph MetricPipeline
        EX --> M1[ExactMatchMetric]
        EX --> M2[FuzzyMatchMetric]
        EX --> M3[SemanticSimilarityMetric]
        EX --> M4[KeywordCoverageMetric]
        EX --> M5[FormatComplianceMetric]
        EX --> M6[CustomMetric]
        TR --> M1
        TR --> M2
        TR --> M3
        TR --> M4
        TR --> M5
        TR --> M6
    end

    subgraph Composition
        M1 --> W[Weighted Aggregator]
        M2 --> W
        M3 --> W
        M4 --> W
        M5 --> W
        M6 --> W
        W --> CS[Composite Score]
        CS --> GR[Grade Assignment]
    end

    subgraph Output
        GR --> SR[ScoredResult]
    end
```

## Benchmark Configuration

```mermaid
classDiagram
    class EvalConfig {
        +project_root: str
        +output_dir: str
        +log_level: str
        +parallelism: int
        +timeout: float
        +max_retries: int
        +model_config: ModelConfig
        +scoring_config: ScoringConfig
        +regression_config: RegressionConfig
    }

    class ModelConfig {
        +provider: str
        +model_name: str
        +temperature: float
        +max_tokens: int
        +top_p: float
        +frequency_penalty: float
        +presence_penalty: float
    }

    class ScoringConfig {
        +weights: Dict~str, float~
        +thresholds: ScoreThresholds
        +custom_metrics: List~str~
        +normalize_scores: bool
    }

    class RegressionConfig {
        +enabled: bool
        +threshold: float
        +min_samples: int
        +significance_level: float
        +alert_channels: List~str~
    }

    class ScoreThresholds {
        +excellent: float
        +good: float
        +acceptable: float
        +poor: float
    }

    EvalConfig --> ModelConfig
    EvalConfig --> ScoringConfig
    EvalConfig --> RegressionConfig
    ScoringConfig --> ScoreThresholds
```

## Regression Detection Flow

```mermaid
flowchart TD
    A[New EvalResult] --> B[Load Baseline History]
    B --> C{History Length >= min_samples?}
    C -->|no| D[Store as New Baseline]
    C -->|yes| E[Calculate Mean & StdDev]
    E --> F[Compare New Score to Baseline]
    F --> G{Score < Threshold?}
    G -->|no| H[No Regression]
    G -->|yes| I[Run Statistical Test]
    I --> J{Significant?}
    J -->|no| K[Minor Fluctuation]
    J -->|yes| L[Classify Regression]
    L --> M{Severity?}
    M -->|critical| N[Immediate Alert]
    M -->|major| O[Standard Alert]
    M -->|minor| P[Log Warning]
    N --> Q[Store Regression Record]
    O --> Q
    P --> Q
    Q --> R[Update Trend]
    R --> S[Notify Stakeholders]
```

## Module Dependencies

```mermaid
flowchart TD
    EV[eval module] --> CORE[core module]
    EV --> PROMPTS[prompts module]
    EV --> MODELS[models module]

    EV --> EVAL_DASH[eval_dashboard.py]
    EV --> AUTO_EVAL[automated_eval.py]
    EV --> COMPARATOR[eval_comparator.py]
    EV --> GENERATOR[eval_generator.py]

    EVAL_DASH --> CORE
    AUTO_EVAL --> EV
    AUTO_EVAL --> CORE
    COMPARATOR --> EV
    GENERATOR --> CORE

    subgraph External
        MATPLOTLIB[matplotlib]
        NUMPY[numpy]
        SCIPY[scipy]
        YAML[pyyaml]
    end

    EVAL_DASH -.-> MATPLOTLIB
    COMPARATOR -.-> NUMPY
    COMPARATOR -.-> SCIPY
    AUTO_EVAL -.-> YAML
```
