# Eval API Reference

## Class Diagram

```mermaid
classDiagram
    class EvalPipeline {
        +config: EvalConfig
        +registry: BenchmarkRegistry
        +runner: EvalRunner
        +reporter: EvalReporter
        +detector: RegressionDetector
        +__init__(config_path: str)
        +run(benchmark_id: str, version: str) EvalResult
        +run_all(version: str) List~EvalResult~
        +compare(version_a: str, version_b: str) ComparisonResult
        +get_history(benchmark_id: str, limit: int) List~EvalResult~
        +add_benchmark(benchmark: Benchmark) None
        +get_benchmark(benchmark_id: str) Benchmark
        +export_results(results: List~EvalResult~], format: str) str
    }

    class EvalRunner {
        +executor: TaskExecutor
        +scorer: ScoringEngine
        +parallelism: int
        +timeout: float
        +max_retries: int
        +__init__(scorer: ScoringEngine, config: RunnerConfig)
        +execute_task(task: EvalTask) TaskResult
        +execute_batch(tasks: List~EvalTask~) BatchResult
        +execute_benchmark(benchmark: Benchmark) BenchmarkResult
        +retry(task: EvalTask, retries: int) TaskResult
        +cancel() None
        +get_progress() ProgressInfo
    }

    class ScoringEngine {
        +metrics: Dict~str, Metric~
        +weights: Dict~str, float~
        +normalizer: ScoreNormalizer
        +__init__(config: ScoringConfig)
        +score(task_result: TaskResult, expected: ExpectedOutput) ScoredResult
        +composite_score(scores: Dict~str, float~) float
        +normalize(scores: Dict~str, float~) Dict~str, float~
        +register_metric(name: str, metric: Metric) None
        +get_metric(name: str) Metric
        +set_weights(weights: Dict~str, float~]) None
        +get_grading_thresholds() ScoreThresholds
    }

    class BenchmarkRegistry {
        +benchmarks: Dict~str, Benchmark~
        +metadata: Dict~str, BenchmarkMetadata~
        +__init__(storage_path: Optional~str~)
        +register(benchmark: Benchmark) None
        +get(benchmark_id: str) Benchmark
        +get_or_create(benchmark_id: str, **kwargs) Benchmark
        +list_all() List~Benchmark~
        +list_by_category(category: str) List~Benchmark~
        +list_by_difficulty(difficulty: str) List~Benchmark~
        +search(query: str) List~Benchmark~
        +delete(benchmark_id: str) None
        +import_benchmark(path: str) Benchmark
        +export_benchmark(benchmark_id: str, path: str) None
        +load_defaults() None
    }

    class Benchmark {
        +id: str
        +name: str
        +description: str
        +tasks: List~EvalTask~
        +metadata: BenchmarkMetadata
        +category: str
        +difficulty: str
        +version: str
        +created_at: datetime
        +updated_at: datetime
        +__init__(id: str, name: str, description: str)
        +add_task(task: EvalTask) None
        +add_tasks(tasks: List~EvalTask~) None
        +remove_task(task_id: str) None
        +get_task(task_id: str) EvalTask
        +get_tasks(category: str) List~EvalTask~
        +get_tasks_by_difficulty(difficulty: str) List~EvalTask~
        +size() int
        +to_dict() Dict
        +from_dict(data: Dict) Benchmark
        +validate() List~str~
        +clone(new_id: str) Benchmark
    }

    class EvalTask {
        +id: str
        +input: TaskInput
        +expected: ExpectedOutput
        +category: str
        +difficulty: str
        +tags: List~str~
        +metadata: Dict
        +__init__(id: str, input: TaskInput, expected: ExpectedOutput)
        +validate() bool
        +to_dict() Dict
        +from_dict(data: Dict) EvalTask
        +matches_filter(filters: Dict) bool
        +clone(new_id: str) EvalTask
    }

    class TaskInput {
        +prompt: str
        +context: Optional~str~
        +variables: Dict~str, Any~
        +system_prompt: Optional~str~
        +__init__(prompt: str, **kwargs)
        +render() str
        +to_dict() Dict
        +from_dict(data: Dict) TaskInput
    }

    class ExpectedOutput {
        +content: Optional~str~
        +keywords: List~str~
        +format: Optional~Dict~
        +constraints: List~Constraint~
        +scoring_hints: Dict~str, Any~
        +__init__(**kwargs)
        +validate_against(output: str) ValidationResult
        +to_dict() Dict
        +from_dict(data: Dict) ExpectedOutput
    }

    class TaskResult {
        +task_id: str
        +output: str
        +latency: float
        +token_usage: TokenUsage
        +metadata: Dict
        +success: bool
        +error: Optional~str~
        +raw_response: Optional~Dict~
        +__init__(task_id: str, output: str, latency: float)
        +to_dict() Dict
    }

    class ScoredResult {
        +task_result: TaskResult
        +scores: Dict~str, float~
        +composite: float
        +grade: str
        +breakdown: Dict~str, ScoreBreakdown~
        +passed: bool
        +__init__(task_result: TaskResult, scores: Dict~str, float~)
        +get_score(metric: str) float
        +get_breakdown(metric: str) ScoreBreakdown
        +to_dict() Dict
    }

    class EvalResult {
        +benchmark_id: str
        +version: str
        +timestamp: datetime
        +scored_results: List~ScoredResult~
        +summary: EvalSummary
        +metadata: Dict
        +duration: float
        +__init__(benchmark_id: str, version: str)
        +add_scored_result(result: ScoredResult) None
        +compute_summary() EvalSummary
        +mean_score() float
        +std_dev() float
        +percentile(p: float) float
        +pass_rate() float
        +to_dict() Dict
        +from_dict(data: Dict) EvalResult
    }

    class EvalSummary {
        +total_tasks: int
        +passed_tasks: int
        +mean_score: float
        +std_dev: float
        +median_score: float
        +min_score: float
        +max_score: float
        +percentile_25: float
        +percentile_75: float
        +pass_rate: float
        +metric_means: Dict~str, float~
        +metric_stds: Dict~str, float~
        +grade_distribution: Dict~str, int~
        +__init__()
        +compute(results: List~ScoredResult~) None
        +to_dict() Dict
    }

    class EvalReporter {
        +formatter: ReportFormatter
        +exporters: Dict~str, Exporter~
        +__init__(output_dir: str)
        +generate_report(results: List~EvalResult~) Report
        +generate_trend_report(history: List~EvalResult~) TrendReport
        +generate_comparison_report(a: EvalResult, b: EvalResult) ComparisonReport
        +export(report: Report, format: str, path: str) str
        +register_exporter(format: str, exporter: Exporter) None
        +generate_charts(results: List~EvalResult~) Dict~str, str~
    }

    class RegressionDetector {
        +threshold: float
        +min_samples: int
        +significance_level: float
        +history: Dict~str, List~EvalResult~~
        +__init__(config: RegressionConfig)
        +detect(result: EvalResult, baseline: List~EvalResult~) RegressionReport
        +is_significant(change: float, values: List~float~) bool
        +calculate_trend(values: List~float~) TrendInfo
        +alert(report: RegressionReport) None
        +add_history(benchmark_id: str, result: EvalResult) None
        +get_trend(benchmark_id: str) TrendInfo
    }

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
        +__init__(config_path: Optional~str~)
        +load(path: str) EvalConfig
        +save(path: str) None
        +validate() List~str~
        +merge(other: EvalConfig) EvalConfig
    }

    class ModelConfig {
        +provider: str
        +model_name: str
        +temperature: float
        +max_tokens: int
        +top_p: float
        +frequency_penalty: float
        +presence_penalty: float
        +api_key: Optional~str~
        +base_url: Optional~str~
        +__init__(**kwargs)
        +to_dict() Dict
        +from_dict(data: Dict) ModelConfig
    }

    class ScoringConfig {
        +weights: Dict~str, float~
        +thresholds: ScoreThresholds
        +custom_metrics: List~str~
        +normalize_scores: bool
        +aggregation: str
        +__init__(**kwargs)
        +validate() bool
        +to_dict() Dict
    }

    class RegressionConfig {
        +enabled: bool
        +threshold: float
        +min_samples: int
        +significance_level: float
        +alert_channels: List~str~
        +cooldown_minutes: int
        +__init__(**kwargs)
        +to_dict() Dict
    }

    class ScoreThresholds {
        +excellent: float
        +good: float
        +acceptable: float
        +poor: float
        +__init__(**kwargs)
        +get_grade(score: float) str
        +to_dict() Dict
    }

    class TokenUsage {
        +prompt_tokens: int
        +completion_tokens: int
        +total_tokens: int
        +estimated_cost: float
        +__init__(prompt_tokens: int, completion_tokens: int)
        +to_dict() Dict
    }

    class Report {
        +title: str
        +summary: EvalSummary
        +results: List~EvalResult~
        +charts: Dict~str, str~
        +generated_at: datetime
        +metadata: Dict
        +__init__(title: str, summary: EvalSummary)
        +to_markdown() str
        +to_html() str
        +to_json() str
    }

    class ComparisonReport {
        +result_a: EvalResult
        +result_b: EvalResult
        +differences: Dict~str, float~
        +significance_tests: Dict~str, TestResult~
        +summary: str
        +__init__(a: EvalResult, b: EvalResult)
        +get_improvements() Dict~str, float~
        +get_regressions() Dict~str, float~
        +to_dict() Dict
    }

    class TrendReport {
        +benchmark_id: str
        +results: List~EvalResult~
        +trend: TrendInfo
        +forecasts: List~Forecast~
        +__init__(benchmark_id: str, results: List~EvalResult~)
        +to_dict() Dict
    }

    class BenchmarkResult {
        +benchmark: Benchmark
        +task_results: List~TaskResult~
        +scored_results: List~ScoredResult~
        +summary: EvalSummary
        +duration: float
        +__init__(benchmark: Benchmark)
        +compute_summary() EvalSummary
        +to_dict() Dict
    }

    class BatchResult {
        +results: List~TaskResult~
        +success_count: int
        +failure_count: int
        +total_duration: float
        +__init__()
        +add_result(result: TaskResult) None
        +get_successful() List~TaskResult~
        +get_failed() List~TaskResult~
        +to_dict() Dict
    }

    class ProgressInfo {
        +total: int
        +completed: int
        +failed: int
        +in_progress: int
        +percentage: float
        +elapsed_time: float
        +estimated_remaining: float
        +__init__()
        +update(completed: int, failed: int) None
        +to_dict() Dict
    }

    EvalPipeline --> EvalRunner
    EvalPipeline --> BenchmarkRegistry
    EvalPipeline --> EvalReporter
    EvalPipeline --> RegressionDetector
    EvalRunner --> ScoringEngine
    EvalRunner --> BatchResult
    EvalRunner --> ProgressInfo
    ScoringEngine --> ScoredResult
    BenchmarkRegistry --> Benchmark
    Benchmark --> EvalTask
    EvalTask --> TaskInput
    EvalTask --> ExpectedOutput
    EvalRunner ..> TaskResult
    EvalPipeline ..> EvalResult
    EvalResult --> EvalSummary
    EvalReporter --> Report
    EvalReporter --> ComparisonReport
    EvalReporter --> TrendReport
    RegressionDetector --> RegressionReport
    EvalConfig --> ModelConfig
    EvalConfig --> ScoringConfig
    EvalConfig --> RegressionConfig
    ScoringConfig --> ScoreThresholds
    TaskResult --> TokenUsage
```

## Method Signatures

### EvalPipeline

```python
class EvalPipeline:
    def __init__(self, config_path: Optional[str] = None) -> None:
        """Initialize eval pipeline with optional config file."""

    def run(self, benchmark_id: str, version: str = "latest") -> EvalResult:
        """Run evaluation on a specific benchmark."""

    def run_all(self, version: str = "latest") -> List[EvalResult]:
        """Run all registered benchmarks."""

    def compare(self, version_a: str, version_b: str) -> ComparisonReport:
        """Compare two evaluation versions."""

    def get_history(self, benchmark_id: str, limit: int = 50) -> List[EvalResult]:
        """Get evaluation history for a benchmark."""

    def add_benchmark(self, benchmark: Benchmark) -> None:
        """Register a new benchmark."""

    def get_benchmark(self, benchmark_id: str) -> Benchmark:
        """Retrieve a benchmark by ID."""

    def export_results(self, results: List[EvalResult], format: str = "json") -> str:
        """Export results to specified format."""
```

### Benchmark Configuration

```python
@dataclass
class EvalConfig:
    project_root: str
    output_dir: str = "./eval_output"
    log_level: str = "INFO"
    parallelism: int = 4
    timeout: float = 30.0
    max_retries: int = 3
    model_config: ModelConfig = field(default_factory=ModelConfig)
    scoring_config: ScoringConfig = field(default_factory=ScoringConfig)
    regression_config: RegressionConfig = field(default_factory=RegressionConfig)

    @classmethod
    def load(cls, path: str) -> "EvalConfig": ...
    def save(self, path: str) -> None: ...
    def validate(self) -> List[str]: ...
    def merge(self, other: "EvalConfig") -> "EvalConfig": ...
```

### Report Generation

```python
class EvalReporter:
    def generate_report(self, results: List[EvalResult]) -> Report:
        """Generate a comprehensive report from evaluation results."""

    def generate_trend_report(self, history: List[EvalResult]) -> TrendReport:
        """Generate trend analysis from historical results."""

    def generate_comparison_report(
        self, a: EvalResult, b: EvalResult
    ) -> ComparisonReport:
        """Generate comparison report between two results."""

    def export(self, report: Report, format: str, path: str) -> str:
        """Export report to file. Formats: markdown, html, json."""
```
