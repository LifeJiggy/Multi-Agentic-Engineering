# Self-Evolution API Reference

## Class Hierarchy

```mermaid
classDiagram
    class EvolutionEngine {
        +config: EvolutionConfig
        +run_cycle() EvolutionReport
        +apply_changes(changes: List~Change~) bool
        +rollback(version: str) bool
        +get_status() SystemStatus
    }

    class FeedbackSystem {
        +collect() FeedbackPool
        +analyze(feedback: Feedback) SentimentResult
        +store(insight: Insight) None
        +query(pattern: str) List~Insight~
    }

    class PatternExtractor {
        +extract(data: DataFrame) List~Pattern~
        +validate(pattern: Pattern) bool
        +cluster(patterns: List~Pattern~) List~Cluster~
        +store(pattern: Pattern) str
    }

    class PerformanceAnalyzer {
        +compute_metrics(events: List~Event~) Metrics
        +detect_trends(metrics: Metrics) List~Trend~
        +detect_anomalies(metrics: Metrics) List~Anomaly~
        +generate_report(range: TimeRange) Report
    }

    class EvolutionScheduler {
        +schedule(task: EvolutionTask) str
        +prioritize(tasks: List~EvolutionTask~) List~EvolutionTask~
        +execute_due() List~TaskResult~
        +estimate_resources(task: EvolutionTask) ResourceEstimate
    }

    class AdaptiveAgent {
        +agent_id: str
        +tune() TuningResult
        +learn(failure: Failure) None
        +get_config() AgentConfig
        +set_config(config: AgentConfig) None
    }

    class Pattern {
        +pattern_id: str
        +type: PatternType
        +confidence: float
        +evidence: List~Evidence~
        +created_at: datetime
    }

    class Metrics {
        +accuracy: float
        +latency_ms: float
        +error_rate: float
        +user_satisfaction: float
        +computed_at: datetime
    }

    EvolutionEngine *-- FeedbackSystem
    EvolutionEngine *-- PatternExtractor
    EvolutionEngine *-- PerformanceAnalyzer
    EvolutionEngine *-- EvolutionScheduler
    PatternExtractor ..> Pattern
    PerformanceAnalyzer ..> Metrics
```

## EvolutionEngine

The central coordinator for all evolution operations.

### Constructor

```python
EvolutionEngine(
    config: Optional[EvolutionConfig] = None,
    storage_path: Optional[Path] = None,
    logger: Optional[logging.Logger] = None
) -> EvolutionEngine
```

### Methods

#### `run_cycle() -> EvolutionReport`

Executes a complete evolution cycle: collect data, analyze, propose, validate, apply.

```python
# Example
engine = EvolutionEngine(config=EvolutionConfig(
    cycle_interval_minutes=30,
    max_changes_per_cycle=3
))
report = engine.run_cycle()
print(f"Applied {len(report.changes_applied)} changes")
```

#### `apply_changes(changes: List[Change]) -> bool`

Applies validated changes to the system.

```python
changes = [
    Change(type="prompt", target="main_agent", value="..."),
    Change(type="parameter", target="temperature", value=0.7)
]
success = engine.apply_changes(changes)
```

#### `rollback(version: str) -> bool`

Reverts the system to a previous version.

```python
rolled_back = engine.rollback("v2024.01.15-001")
```

#### `get_status() -> SystemStatus`

Returns current system status including pending changes and health metrics.

## FeedbackSystem

Collects and analyzes user and system feedback.

### Methods

#### `collect() -> FeedbackPool`

Gathers feedback from all configured sources.

```python
feedback_system = FeedbackSystem(
    sources=["logs", "user_ratings", "error_reports"]
)
pool = feedback_system.collect()
print(f"Collected {len(pool.items)} feedback items")
```

#### `analyze(feedback: Feedback) -> SentimentResult`

Analyzes sentiment of individual feedback.

```python
result = feedback_system.analyze(feedback)
print(f"Sentiment: {result.sentiment}, Confidence: {result.confidence}")
```

#### `store(insight: Insight) -> None`

Persists an insight for future reference.

#### `query(pattern: str) -> List[Insight]`

Queries stored insights matching a pattern.

## PatternExtractor

Identifies patterns from performance data and feedback.

### Methods

#### `extract(data: DataFrame) -> List[Pattern]`

Extracts patterns from input data.

```python
extractor = PatternExtractor(
    min_confidence=0.6,
    min_support=5
)
patterns = extractor.extract(performance_data)
for p in patterns:
    print(f"Pattern {p.pattern_id}: {p.description}")
```

#### `validate(pattern: Pattern) -> bool`

Validates a pattern against historical data.

#### `cluster(patterns: List[Pattern]) -> List[Cluster]`

Groups similar patterns into clusters.

#### `store(pattern: Pattern) -> str`

Stores a pattern and returns its ID.

## PerformanceAnalyzer

Analyzes system performance metrics.

### Methods

#### `compute_metrics(events: List[Event]) -> Metrics`

Computes aggregate metrics from events.

```python
analyzer = PerformanceAnalyzer(
    window_size=100,
    anomaly_threshold=2.0
)
metrics = analyzer.compute_metrics(events)
print(f"Accuracy: {metrics.accuracy:.2%}")
```

#### `detect_trends(metrics: Metrics) -> List[Trend]`

Identifies performance trends over time.

#### `detect_anomalies(metrics: Metrics) -> List[Anomaly]`

Detects statistical anomalies in metrics.

#### `generate_report(range: TimeRange) -> Report`

Generates a comprehensive performance report.

## EvolutionScheduler

Manages evolution task scheduling and resource allocation.

### Methods

#### `schedule(task: EvolutionTask) -> str`

Schedules an evolution task for execution.

```python
scheduler = EvolutionScheduler(
    max_concurrent=3,
    resource_limit=ResourceLimit(cpu_percent=50)
)
task_id = scheduler.schedule(EvolutionTask(
    type="prompt_optimization",
    priority=Priority.HIGH,
    target="main_agent"
))
```

#### `prioritize(tasks: List[EvolutionTask]) -> List[EvolutionTask]`

Orders tasks by priority and estimated impact.

#### `execute_due() -> List[TaskResult]`

Executes all tasks that are due.

#### `estimate_resources(task: EvolutionTask) -> ResourceEstimate`

Estimates resource requirements for a task.

## AdaptiveAgent

Agent wrapper that self-adjusts based on performance.

### Methods

#### `tune() -> TuningResult`

Auto-tunes agent parameters based on recent performance.

```python
agent = AdaptiveAgent(
    agent_id="main",
    performance_window=100,
    learning_rate=0.05
)
result = agent.tune()
print(f"Adjusted {len(result.changes)} parameters")
```

#### `learn(failure: Failure) -> None`

Records a failure for future improvement.

#### `get_config() -> AgentConfig`

Returns current agent configuration.

#### `set_config(config: AgentConfig) -> None`

Updates agent configuration.

## Configuration

### EvolutionConfig

```python
EvolutionConfig(
    cycle_interval_minutes: int = 60,
    max_changes_per_cycle: int = 5,
    validation_threshold: float = 0.7,
    rollback_on_regression: bool = True,
    learning_rate: float = 0.1,
    memory_retention_days: int = 90,
    resource_limit: ResourceLimit = ResourceLimit(),
    strategies: List[StrategyType] = None
)
```

### ResourceLimit

```python
ResourceLimit(
    cpu_percent: float = 80.0,
    memory_mb: int = 1024,
    max_concurrent_tasks: int = 3,
    timeout_seconds: int = 300
)
```

## Integration Examples

### Basic Integration

```python
from self_evolution import EvolutionEngine, EvolutionConfig

# Initialize engine
engine = EvolutionEngine(config=EvolutionConfig(
    cycle_interval_minutes=30,
    max_changes_per_cycle=2,
    validation_threshold=0.8
))

# Run evolution cycle
report = engine.run_cycle()
print(f"Cycle complete: {report.summary}")
```

### With Custom Agent

```python
from self_evolution import AdaptiveAgent, PerformanceAnalyzer

# Create adaptive agent
agent = AdaptiveAgent(agent_id="coding_agent")

# Monitor performance
analyzer = PerformanceAnalyzer()
metrics = analyzer.compute_metrics(agent.get_recent_events())

# Auto-tune if needed
if metrics.accuracy < 0.85:
    result = agent.tune()
    print(f"Tuning applied: {result.changes}")
```

### Feedback Integration

```python
from self_evolution import FeedbackSystem

# Set up feedback collection
feedback = FeedbackSystem(
    sources=["user_ratings", "error_logs", "task_outcomes"]
)

# Process feedback
pool = feedback.collect()
insights = feedback.aggregate_insights(pool)

# Store for future evolution cycles
for insight in insights:
    feedback.store(insight)
```

### Scheduled Evolution

```python
from self_evolution import EvolutionScheduler, EvolutionTask, Priority

# Configure scheduler
scheduler = EvolutionScheduler(max_concurrent=2)

# Schedule tasks
scheduler.schedule(EvolutionTask(
    type="prompt_optimization",
    priority=Priority.HIGH,
    target="main_agent",
    deadline=datetime.now() + timedelta(hours=1)
))

# Execute due tasks
results = scheduler.execute_due()
```
