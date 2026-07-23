"""Eval pipeline orchestrator.

Runs benchmarks against targets with parallel execution and result aggregation.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path
from typing import (
    Any,
    Callable,
    Coroutine,
    Dict,
    List,
    Optional,
    Sequence,
    Tuple,
    Union,
)

logger = logging.getLogger(__name__)


class PipelineStatus(str, Enum):
    """Status of a pipeline run."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    PARTIAL = "partial"


class ExecutionMode(str, Enum):
    """Execution mode for pipeline runs."""

    SEQUENTIAL = "sequential"
    PARALLEL = "parallel"
    DISTRIBUTED = "distributed"


@dataclass
class PipelineConfig:
    """Configuration for an evaluation pipeline run."""

    name: str = "default"
    max_workers: int = 4
    timeout_seconds: float = 300.0
    retry_count: int = 2
    retry_delay: float = 1.0
    execution_mode: ExecutionMode = ExecutionMode.PARALLEL
    output_dir: str = "./eval_results"
    enable_logging: bool = True
    metric_weights: Dict[str, float] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def validate(self) -> List[str]:
        """Validate configuration and return list of errors."""
        errors: List[str] = []
        if self.max_workers < 1:
            errors.append("max_workers must be >= 1")
        if self.timeout_seconds <= 0:
            errors.append("timeout_seconds must be > 0")
        if self.retry_count < 0:
            errors.append("retry_count must be >= 0")
        if not self.name.strip():
            errors.append("name must not be empty")
        total_weight = sum(self.metric_weights.values()) if self.metric_weights else 0
        if self.metric_weights and abs(total_weight - 1.0) > 0.01:
            errors.append(f"metric_weights must sum to 1.0, got {total_weight:.3f}")
        return errors


@dataclass
class EvalCase:
    """A single evaluation case."""

    case_id: str
    prompt: str
    expected_output: Optional[str] = None
    expected_metadata: Optional[Dict[str, Any]] = None
    tags: List[str] = field(default_factory=list)
    difficulty: str = "medium"
    context: Dict[str, Any] = field(default_factory=dict)
    timeout_override: Optional[float] = None

    def fingerprint(self) -> str:
        """Generate a stable fingerprint for this case."""
        raw = json.dumps(
            {"prompt": self.prompt, "expected": self.expected_output},
            sort_keys=True,
        )
        return hashlib.sha256(raw.encode()).hexdigest()[:16]


@dataclass
class EvalCaseResult:
    """Result of a single eval case execution."""

    case_id: str
    actual_output: Optional[str] = None
    scores: Dict[str, float] = field(default_factory=dict)
    latency_ms: float = 0.0
    success: bool = True
    error: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    @property
    def weighted_score(self) -> Optional[float]:
        """Compute weighted score if scores are present."""
        if not self.scores:
            return None
        return sum(self.scores.values()) / len(self.scores)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dictionary."""
        return {
            "case_id": self.case_id,
            "actual_output": self.actual_output,
            "scores": self.scores,
            "latency_ms": self.latency_ms,
            "success": self.success,
            "error": self.error,
            "metadata": self.metadata,
            "timestamp": self.timestamp,
            "weighted_score": self.weighted_score,
        }


@dataclass
class BenchmarkResult:
    """Aggregated results for a single benchmark."""

    benchmark_name: str
    case_results: List[EvalCaseResult] = field(default_factory=list)
    total_cases: int = 0
    passed_cases: int = 0
    failed_cases: int = 0
    avg_scores: Dict[str, float] = field(default_factory=dict)
    total_latency_ms: float = 0.0
    start_time: float = 0.0
    end_time: float = 0.0

    @property
    def pass_rate(self) -> float:
        """Fraction of cases that passed."""
        return self.passed_cases / self.total_cases if self.total_cases else 0.0

    @property
    def avg_latency_ms(self) -> float:
        """Average latency across cases."""
        return self.total_latency_ms / self.total_cases if self.total_cases else 0.0

    @property
    def duration_seconds(self) -> float:
        """Wall-clock duration of the benchmark run."""
        return self.end_time - self.start_time

    def compute_averages(self) -> None:
        """Recompute aggregated average scores from case results."""
        if not self.case_results:
            self.avg_scores = {}
            return
        score_keys: Dict[str, List[float]] = {}
        for cr in self.case_results:
            for k, v in cr.scores.items():
                score_keys.setdefault(k, []).append(v)
        self.avg_scores = {
            k: sum(v) / len(v) for k, v in score_keys.items() if v
        }

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dictionary."""
        return {
            "benchmark_name": self.benchmark_name,
            "total_cases": self.total_cases,
            "passed_cases": self.passed_cases,
            "failed_cases": self.failed_cases,
            "pass_rate": self.pass_rate,
            "avg_scores": self.avg_scores,
            "avg_latency_ms": self.avg_latency_ms,
            "duration_seconds": self.duration_seconds,
            "case_results": [cr.to_dict() for cr in self.case_results],
        }


@dataclass
class PipelineResult:
    """Full result of a pipeline run."""

    pipeline_name: str
    status: PipelineStatus = PipelineStatus.PENDING
    benchmark_results: List[BenchmarkResult] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    start_time: float = 0.0
    end_time: float = 0.0
    errors: List[str] = field(default_factory=list)

    @property
    def duration_seconds(self) -> float:
        return self.end_time - self.start_time

    @property
    def total_cases(self) -> int:
        return sum(b.total_cases for b in self.benchmark_results)

    @property
    def total_passed(self) -> int:
        return sum(b.passed_cases for b in self.benchmark_results)

    @property
    def overall_pass_rate(self) -> float:
        return self.total_passed / self.total_cases if self.total_cases else 0.0

    def compute_overall_scores(self) -> Dict[str, float]:
        """Compute weighted overall scores across all benchmarks."""
        all_scores: Dict[str, List[float]] = {}
        for br in self.benchmark_results:
            for cr in br.case_results:
                for k, v in cr.scores.items():
                    all_scores.setdefault(k, []).append(v)
        return {k: sum(v) / len(v) for k, v in all_scores.items() if v}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "pipeline_name": self.pipeline_name,
            "status": self.status.value,
            "total_cases": self.total_cases,
            "total_passed": self.total_passed,
            "overall_pass_rate": self.overall_pass_rate,
            "overall_scores": self.compute_overall_scores(),
            "duration_seconds": self.duration_seconds,
            "benchmark_results": [br.to_dict() for br in self.benchmark_results],
            "metadata": self.metadata,
            "errors": self.errors,
        }

    def to_json(self, indent: int = 2) -> str:
        """Serialize to JSON string."""
        return json.dumps(self.to_dict(), indent=indent, default=str)


# Type alias for target functions that process a prompt and return output
TargetFunc = Callable[[str, Dict[str, Any]], str]
AsyncTargetFunc = Callable[[str, Dict[str, Any]], Coroutine[Any, Any, str]]
# Type alias for metric functions: (expected, actual, context) -> score
MetricFunc = Callable[[Optional[str], str, Dict[str, Any]], float]
# Type alias for benchmark: list of eval cases
BenchmarkProvider = Callable[[], List[EvalCase]]


class MetricScorer:
    """Wraps a metric function with name and weight."""

    __slots__ = ("name", "func", "weight")

    def __init__(self, name: str, func: MetricFunc, weight: float = 1.0) -> None:
        self.name = name
        self.func = func
        self.weight = weight

    def score(
        self,
        expected: Optional[str],
        actual: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> float:
        """Run the metric and return normalized score in [0, 1]."""
        try:
            raw = self.func(expected, actual, context or {})
            return max(0.0, min(1.0, float(raw)))
        except Exception as exc:
            logger.warning("Metric '%s' failed for case: %s", self.name, exc)
            return 0.0


class EvalPipeline:
    """Orchestrates evaluation runs across benchmarks, targets, and metrics.

    Supports both sync and async target functions, parallel execution via
    thread or process pools, retry logic, and structured result aggregation.
    """

    def __init__(self, config: Optional[PipelineConfig] = None) -> None:
        self.config = config or PipelineConfig()
        errors = self.config.validate()
        if errors:
            raise ValueError(f"Invalid pipeline config: {'; '.join(errors)}")
        self._metrics: List[MetricScorer] = []
        self._benchmarks: Dict[str, BenchmarkProvider] = {}
        self._targets: Dict[str, Union[TargetFunc, AsyncTargetFunc]] = {}
        self._hooks: Dict[str, List[Callable[..., Any]]] = {
            "before_run": [],
            "after_case": [],
            "after_benchmark": [],
            "after_run": [],
        }
        logger.info("EvalPipeline '%s' initialized", self.config.name)

    # ── Registration ────────────────────────────────────────────────────

    def register_metric(
        self, name: str, func: MetricFunc, weight: float = 1.0
    ) -> EvalPipeline:
        """Register a scoring metric. Returns self for chaining."""
        self._metrics.append(MetricScorer(name, func, weight))
        logger.debug("Registered metric '%s' (weight=%.2f)", name, weight)
        return self

    def register_benchmark(
        self, name: str, provider: BenchmarkProvider
    ) -> EvalPipeline:
        """Register a benchmark provider. Returns self for chaining."""
        self._benchmarks[name] = provider
        logger.debug("Registered benchmark '%s'", name)
        return self

    def register_target(
        self, name: str, target: Union[TargetFunc, AsyncTargetFunc]
    ) -> EvalPipeline:
        """Register a target function to evaluate. Returns self for chaining."""
        self._targets[name] = target
        logger.debug("Registered target '%s'", name)
        return self

    def add_hook(self, event: str, callback: Callable[..., Any]) -> EvalPipeline:
        """Add a lifecycle hook. Events: before_run, after_case, after_benchmark, after_run."""
        if event not in self._hooks:
            raise ValueError(f"Unknown hook event: {event}")
        self._hooks[event].append(callback)
        return self

    # ── Execution ───────────────────────────────────────────────────────

    def _fire_hooks(self, event: str, **kwargs: Any) -> None:
        """Fire all hooks for a given event."""
        for cb in self._hooks.get(event, []):
            try:
                cb(**kwargs)
            except Exception as exc:
                logger.warning("Hook '%s' error: %s", event, exc)

    def _execute_case(
        self,
        target: Union[TargetFunc, AsyncTargetFunc],
        metric_scorers: List[MetricScorer],
        eval_case: EvalCase,
        target_context: Dict[str, Any],
    ) -> EvalCaseResult:
        """Execute a single eval case synchronously with retry."""
        timeout = eval_case.timeout_override or self.config.timeout_seconds
        last_error: Optional[str] = None
        for attempt in range(1 + self.config.retry_count):
            start = time.monotonic()
            try:
                if asyncio.iscoroutinefunction(target):
                    raise RuntimeError("Use run_async for async targets")
                actual = target(eval_case.prompt, target_context)
                elapsed_ms = (time.monotonic() - start) * 1000

                scores: Dict[str, float] = {}
                for ms in metric_scorers:
                    scores[ms.name] = ms.score(
                        eval_case.expected_output, actual, eval_case.context
                    )

                result = EvalCaseResult(
                    case_id=eval_case.case_id,
                    actual_output=actual,
                    scores=scores,
                    latency_ms=elapsed_ms,
                    success=True,
                    metadata={"attempt": attempt + 1},
                )
                self._fire_hooks(
                    "after_case", eval_case=eval_case, result=result
                )
                return result

            except Exception as exc:
                elapsed_ms = (time.monotonic() - start) * 1000
                last_error = str(exc)
                logger.warning(
                    "Case '%s' attempt %d failed: %s",
                    eval_case.case_id,
                    attempt + 1,
                    exc,
                )
                if attempt < self.config.retry_count:
                    time.sleep(self.config.retry_delay)

        return EvalCaseResult(
            case_id=eval_case.case_id,
            latency_ms=elapsed_ms,
            success=False,
            error=last_error,
        )

    async def _execute_case_async(
        self,
        target: AsyncTargetFunc,
        metric_scorers: List[MetricScorer],
        eval_case: EvalCase,
        target_context: Dict[str, Any],
    ) -> EvalCaseResult:
        """Execute a single eval case asynchronously with retry."""
        last_error: Optional[str] = None
        for attempt in range(1 + self.config.retry_count):
            start = time.monotonic()
            try:
                actual = await asyncio.wait_for(
                    target(eval_case.prompt, target_context),
                    timeout=eval_case.timeout_override or self.config.timeout_seconds,
                )
                elapsed_ms = (time.monotonic() - start) * 1000

                scores: Dict[str, float] = {}
                for ms in metric_scorers:
                    scores[ms.name] = ms.score(
                        eval_case.expected_output, actual, eval_case.context
                    )

                return EvalCaseResult(
                    case_id=eval_case.case_id,
                    actual_output=actual,
                    scores=scores,
                    latency_ms=elapsed_ms,
                    success=True,
                    metadata={"attempt": attempt + 1},
                )

            except Exception as exc:
                elapsed_ms = (time.monotonic() - start) * 1000
                last_error = str(exc)
                logger.warning(
                    "Async case '%s' attempt %d failed: %s",
                    eval_case.case_id,
                    attempt + 1,
                    exc,
                )
                if attempt < self.config.retry_count:
                    await asyncio.sleep(self.config.retry_delay)

        return EvalCaseResult(
            case_id=eval_case.case_id,
            latency_ms=elapsed_ms,
            success=False,
            error=last_error,
        )

    def _run_benchmark_sequential(
        self,
        benchmark_name: str,
        cases: List[EvalCase],
        target: Union[TargetFunc, AsyncTargetFunc],
        metric_scorers: List[MetricScorer],
    ) -> BenchmarkResult:
        """Run all cases for a benchmark sequentially."""
        result = BenchmarkResult(
            benchmark_name=benchmark_name,
            total_cases=len(cases),
            start_time=time.time(),
        )
        for ec in cases:
            cr = self._execute_case(target, metric_scorers, ec, {})
            result.case_results.append(cr)
            if cr.success:
                result.passed_cases += 1
            else:
                result.failed_cases += 1
            result.total_latency_ms += cr.latency_ms

        result.end_time = time.time()
        result.compute_averages()
        return result

    def _run_benchmark_parallel(
        self,
        benchmark_name: str,
        cases: List[EvalCase],
        target: Union[TargetFunc, AsyncTargetFunc],
        metric_scorers: List[MetricScorer],
    ) -> BenchmarkResult:
        """Run all cases for a benchmark in parallel using ThreadPoolExecutor."""
        result = BenchmarkResult(
            benchmark_name=benchmark_name,
            total_cases=len(cases),
            start_time=time.time(),
        )
        with ThreadPoolExecutor(max_workers=self.config.max_workers) as executor:
            future_to_case = {
                executor.submit(
                    self._execute_case, target, metric_scorers, ec, {}
                ): ec
                for ec in cases
            }
            for future in as_completed(
                future_to_case,
                timeout=self.config.timeout_seconds * len(cases),
            ):
                ec = future_to_case[future]
                try:
                    cr = future.result(timeout=self.config.timeout_seconds)
                except Exception as exc:
                    cr = EvalCaseResult(
                        case_id=ec.case_id,
                        success=False,
                        error=str(exc),
                    )
                result.case_results.append(cr)
                if cr.success:
                    result.passed_cases += 1
                else:
                    result.failed_cases += 1
                result.total_latency_ms += cr.latency_ms

        result.end_time = time.time()
        result.compute_averages()
        return result

    def run(self) -> PipelineResult:
        """Run the full evaluation pipeline synchronously."""
        if not self._targets:
            raise RuntimeError("No targets registered")
        if not self._benchmarks:
            raise RuntimeError("No benchmarks registered")

        pipeline_result = PipelineResult(
            pipeline_name=self.config.name,
            status=PipelineStatus.RUNNING,
            start_time=time.time(),
            metadata=self.config.metadata,
        )

        self._fire_hooks("before_run", pipeline_result=pipeline_result)

        try:
            for target_name, target_fn in self._targets.items():
                logger.info("Running target '%s'", target_name)
                for bench_name, provider in self._benchmarks.items():
                    cases = provider()
                    if not cases:
                        logger.warning(
                            "Benchmark '%s' returned 0 cases, skipping", bench_name
                        )
                        continue

                    full_name = f"{target_name}/{bench_name}"
                    logger.info(
                        "  Benchmark '%s': %d cases", full_name, len(cases)
                    )

                    if self.config.execution_mode == ExecutionMode.PARALLEL:
                        br = self._run_benchmark_parallel(
                            full_name, cases, target_fn, self._metrics
                        )
                    else:
                        br = self._run_benchmark_sequential(
                            full_name, cases, target_fn, self._metrics
                        )

                    pipeline_result.benchmark_results.append(br)
                    self._fire_hooks(
                        "after_benchmark",
                        benchmark_name=full_name,
                        result=br,
                    )

            pipeline_result.status = PipelineStatus.COMPLETED
            pipeline_result.end_time = time.time()

        except Exception as exc:
            pipeline_result.status = PipelineStatus.FAILED
            pipeline_result.errors.append(str(exc))
            pipeline_result.end_time = time.time()
            logger.error("Pipeline failed: %s", exc)

        self._fire_hooks("after_run", pipeline_result=pipeline_result)

        if self.config.enable_logging:
            self._persist_result(pipeline_result)

        return pipeline_result

    async def run_async(self) -> PipelineResult:
        """Run the full evaluation pipeline asynchronously."""
        if not self._targets:
            raise RuntimeError("No targets registered")
        if not self._benchmarks:
            raise RuntimeError("No benchmarks registered")

        pipeline_result = PipelineResult(
            pipeline_name=self.config.name,
            status=PipelineStatus.RUNNING,
            start_time=time.time(),
            metadata=self.config.metadata,
        )

        self._fire_hooks("before_run", pipeline_result=pipeline_result)

        try:
            for target_name, target_fn in self._targets.items():
                logger.info("Running async target '%s'", target_name)
                for bench_name, provider in self._benchmarks.items():
                    cases = provider()
                    if not cases:
                        continue

                    full_name = f"{target_name}/{bench_name}"
                    br = BenchmarkResult(
                        benchmark_name=full_name,
                        total_cases=len(cases),
                        start_time=time.time(),
                    )

                    semaphore = asyncio.Semaphore(self.config.max_workers)

                    async def _sem_exec(
                        ec: EvalCase,
                        sem: asyncio.Semaphore,
                    ) -> EvalCaseResult:
                        async with sem:
                            return await self._execute_case_async(
                                target_fn, self._metrics, ec, {}
                            )

                    tasks = [_sem_exec(ec, semaphore) for ec in cases]
                    results = await asyncio.gather(*tasks, return_exceptions=True)

                    for i, res in enumerate(results):
                        if isinstance(res, Exception):
                            cr = EvalCaseResult(
                                case_id=cases[i].case_id,
                                success=False,
                                error=str(res),
                            )
                        else:
                            cr = res
                        br.case_results.append(cr)
                        if cr.success:
                            br.passed_cases += 1
                        else:
                            br.failed_cases += 1
                        br.total_latency_ms += cr.latency_ms

                    br.end_time = time.time()
                    br.compute_averages()
                    pipeline_result.benchmark_results.append(br)

            pipeline_result.status = PipelineStatus.COMPLETED
            pipeline_result.end_time = time.time()

        except Exception as exc:
            pipeline_result.status = PipelineStatus.FAILED
            pipeline_result.errors.append(str(exc))
            pipeline_result.end_time = time.time()
            logger.error("Async pipeline failed: %s", exc)

        self._fire_hooks("after_run", pipeline_result=pipeline_result)

        if self.config.enable_logging:
            self._persist_result(pipeline_result)

        return pipeline_result

    # ── Persistence ─────────────────────────────────────────────────────

    def _persist_result(self, result: PipelineResult) -> None:
        """Write pipeline result to disk."""
        output_dir = Path(self.config.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        filename = f"{self.config.name}_{timestamp}.json"
        filepath = output_dir / filename
        try:
            filepath.write_text(result.to_json(), encoding="utf-8")
            logger.info("Pipeline result written to %s", filepath)
        except Exception as exc:
            logger.error("Failed to persist result: %s", exc)


# ── Utility: quick-run helper ──────────────────────────────────────────


def quick_eval(
    name: str,
    target: TargetFunc,
    cases: List[EvalCase],
    metrics: Dict[str, MetricFunc],
    **config_kwargs: Any,
) -> PipelineResult:
    """Convenience function: register everything and run once."""
    config = PipelineConfig(name=name, **config_kwargs)
    pipeline = EvalPipeline(config)
    pipeline.register_target(name, target)
    pipeline.register_benchmark(name, lambda: cases)
    for metric_name, metric_fn in metrics.items():
        pipeline.register_metric(metric_name, metric_fn)
    return pipeline.run()


def compare_results(
    base: PipelineResult, candidate: PipelineResult
) -> Dict[str, Any]:
    """Compare two pipeline results and return diffs per metric."""
    base_scores = base.compute_overall_scores()
    cand_scores = candidate.compute_overall_scores()
    all_keys = set(base_scores) | set(cand_scores)
    diffs: Dict[str, Any] = {}
    for k in sorted(all_keys):
        b = base_scores.get(k, 0.0)
        c = cand_scores.get(k, 0.0)
        diffs[k] = {
            "base": round(b, 4),
            "candidate": round(c, 4),
            "delta": round(c - b, 4),
            "improved": c > b,
        }
    diffs["base_pass_rate"] = base.overall_pass_rate
    diffs["candidate_pass_rate"] = candidate.overall_pass_rate
    diffs["pass_rate_delta"] = candidate.overall_pass_rate - base.overall_pass_rate
    return diffs


def merge_results(results: List[PipelineResult]) -> PipelineResult:
    """Merge multiple pipeline results into one aggregate."""
    if not results:
        raise ValueError("No results to merge")

    merged = PipelineResult(
        pipeline_name="merged",
        status=PipelineStatus.COMPLETED,
        start_time=min(r.start_time for r in results if r.start_time),
        end_time=max(r.end_time for r in results if r.end_time),
    )
    for r in results:
        merged.benchmark_results.extend(r.benchmark_results)
        merged.errors.extend(r.errors)
        merged.metadata.update(r.metadata)

    merged.status = (
        PipelineStatus.COMPLETED
        if all(r.status == PipelineStatus.COMPLETED for r in results)
        else PipelineStatus.PARTIAL
    )
    return merged
