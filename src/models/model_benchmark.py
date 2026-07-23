"""
Model Benchmark - Compare model performance, latency testing, throughput measurement, cost analysis.

This module provides the ModelBenchmark class for systematically evaluating and comparing
LLM provider performance across multiple dimensions including latency, throughput, cost,
quality, and reliability.
"""

from __future__ import annotations

import asyncio
import json
import logging
import statistics
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class BenchmarkStatus(Enum):
    """Status of a benchmark run."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class LatencyResult:
    """Latency measurement results for a single request."""

    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    time_to_first_token_ms: float
    total_latency_ms: float
    tokens_per_second: float
    success: bool
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "time_to_first_token_ms": round(self.time_to_first_token_ms, 2),
            "total_latency_ms": round(self.total_latency_ms, 2),
            "tokens_per_second": round(self.tokens_per_second, 2),
            "success": self.success,
            "error": self.error,
        }


@dataclass
class ThroughputResult:
    """Throughput measurement results."""

    provider: str
    model: str
    requests_per_second: float
    tokens_per_second: float
    total_requests: int
    total_tokens: int
    duration_seconds: float
    concurrent_requests: int
    success_rate: float
    avg_latency_ms: float
    p50_latency_ms: float
    p95_latency_ms: float
    p99_latency_ms: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "requests_per_second": round(self.requests_per_second, 4),
            "tokens_per_second": round(self.tokens_per_second, 2),
            "total_requests": self.total_requests,
            "total_tokens": self.total_tokens,
            "duration_seconds": round(self.duration_seconds, 2),
            "concurrent_requests": self.concurrent_requests,
            "success_rate": round(self.success_rate, 4),
            "avg_latency_ms": round(self.avg_latency_ms, 2),
            "p50_latency_ms": round(self.p50_latency_ms, 2),
            "p95_latency_ms": round(self.p95_latency_ms, 2),
            "p99_latency_ms": round(self.p99_latency_ms, 2),
        }


@dataclass
class CostAnalysis:
    """Cost analysis for a provider/model combination."""

    provider: str
    model: str
    input_cost_per_1k: float
    output_cost_per_1k: float
    estimated_total_cost: float
    cost_efficiency_score: float
    tokens_per_dollar: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "input_cost_per_1k": self.input_cost_per_1k,
            "output_cost_per_1k": self.output_cost_per_1k,
            "estimated_total_cost": round(self.estimated_total_cost, 6),
            "cost_efficiency_score": round(self.cost_efficiency_score, 4),
            "tokens_per_dollar": round(self.tokens_per_dollar, 2),
        }


@dataclass
class BenchmarkResult:
    """Complete benchmark result for a provider/model."""

    provider: str
    model: str
    status: BenchmarkStatus
    latency: Optional[LatencyResult] = None
    throughput: Optional[ThroughputResult] = None
    cost: Optional[CostAnalysis] = None
    quality_score: Optional[float] = None
    reliability_score: Optional[float] = None
    errors: List[str] = field(default_factory=list)
    duration_seconds: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "status": self.status.value,
            "latency": self.latency.to_dict() if self.latency else None,
            "throughput": self.throughput.to_dict() if self.throughput else None,
            "cost": self.cost.to_dict() if self.cost else None,
            "quality_score": self.quality_score,
            "reliability_score": self.reliability_score,
            "errors": self.errors,
            "duration_seconds": round(self.duration_seconds, 2),
        }


@dataclass
class ComparisonReport:
    """Comparison report across multiple providers/models."""

    results: List[BenchmarkResult]
    timestamp: float = field(default_factory=time.time)
    best_latency: Optional[str] = None
    best_throughput: Optional[str] = None
    best_cost: Optional[str] = None
    best_quality: Optional[str] = None
    best_overall: Optional[str] = None
    rankings: Dict[str, List[str]] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "results": [r.to_dict() for r in self.results],
            "timestamp": self.timestamp,
            "best_latency": self.best_latency,
            "best_throughput": self.best_throughput,
            "best_cost": self.best_cost,
            "best_quality": self.best_quality,
            "best_overall": self.best_overall,
            "rankings": self.rankings,
        }


class ModelBenchmark:
    """
    Benchmark LLM providers and models.

    Provides systematic evaluation of latency, throughput, cost,
    and quality across multiple providers and configurations.
    """

    COST_TABLE: Dict[str, Dict[str, Dict[str, float]]] = {
        "openai": {
            "gpt-4-turbo": {"input": 0.03, "output": 0.06},
            "gpt-4o": {"input": 0.005, "output": 0.015},
            "gpt-4o-mini": {"input": 0.00015, "output": 0.0006},
            "gpt-3.5-turbo": {"input": 0.0005, "output": 0.0015},
        },
        "anthropic": {
            "claude-3-5-sonnet": {"input": 0.003, "output": 0.015},
            "claude-3-haiku": {"input": 0.00025, "output": 0.00125},
            "claude-3-opus": {"input": 0.015, "output": 0.075},
        },
        "gemini": {
            "gemini-1.5-pro": {"input": 0.00125, "output": 0.005},
            "gemini-1.5-flash": {"input": 0.000075, "output": 0.0003},
            "gemini-pro": {"input": 0.0005, "output": 0.0015},
        },
        "mistral": {
            "mistral-large": {"input": 0.002, "output": 0.006},
            "mistral-medium": {"input": 0.0027, "output": 0.0081},
            "mistral-small": {"input": 0.001, "output": 0.003},
        },
        "deepseek": {
            "deepseek-chat": {"input": 0.00014, "output": 0.00028},
            "deepseek-coder": {"input": 0.00014, "output": 0.00028},
        },
        "qwen": {
            "qwen-turbo": {"input": 0.000002, "output": 0.000006},
            "qwen-plus": {"input": 0.000004, "output": 0.000012},
            "qwen-max": {"input": 0.00004, "output": 0.00012},
        },
        "cohere": {
            "command-r-plus": {"input": 0.003, "output": 0.015},
            "command-r": {"input": 0.00015, "output": 0.0006},
        },
        "together": {
            "meta-llama/Llama-3-70b": {"input": 0.0009, "output": 0.0009},
            "mistralai/Mixtral-8x7B": {"input": 0.0006, "output": 0.0006},
        },
        "grok": {
            "grok-2": {"input": 0.003, "output": 0.015},
            "grok-2-mini": {"input": 0.0003, "output": 0.0015},
        },
        "ollama": {
            "llama3": {"input": 0.0, "output": 0.0},
            "mistral": {"input": 0.0, "output": 0.0},
            "codellama": {"input": 0.0, "output": 0.0},
        },
    }

    def __init__(
        self,
        manager: Any = None,
        config: Optional[Dict[str, Any]] = None,
    ):
        self.manager = manager
        self.config = config or {}
        self._results: List[BenchmarkResult] = []
        self._running = False
        self._cancel_event = asyncio.Event()
        logger.info("ModelBenchmark initialized")

    def calculate_cost(
        self,
        provider: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
    ) -> float:
        rates = self.COST_TABLE.get(provider, {}).get(model, {})
        if not rates:
            return 0.0

        input_cost = (prompt_tokens / 1000) * rates.get("input", 0)
        output_cost = (completion_tokens / 1000) * rates.get("output", 0)
        return input_cost + output_cost

    def analyze_cost(
        self,
        provider: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
    ) -> CostAnalysis:
        rates = self.COST_TABLE.get(provider, {}).get(model, {"input": 0, "output": 0})
        input_rate = rates.get("input", 0)
        output_rate = rates.get("output", 0)

        total_cost = self.calculate_cost(
            provider, model, prompt_tokens, completion_tokens
        )

        total_tokens = prompt_tokens + completion_tokens
        tokens_per_dollar = total_tokens / total_cost if total_cost > 0 else float("inf")

        cost_efficiency = 1.0 / (total_cost * 1000) if total_cost > 0 else float("inf")

        return CostAnalysis(
            provider=provider,
            model=model,
            input_cost_per_1k=input_rate,
            output_cost_per_1k=output_rate,
            estimated_total_cost=total_cost,
            cost_efficiency_score=cost_efficiency,
            tokens_per_dollar=tokens_per_dollar,
        )

    async def measure_latency(
        self,
        provider: str,
        prompt: str,
        model: Optional[str] = None,
        iterations: int = 5,
        **kwargs,
    ) -> LatencyResult:
        if not self.manager:
            raise ValueError("ModelManager required for latency measurement")

        latencies: List[float] = []
        ttfts: List[float] = []
        total_tokens = 0
        prompt_tokens = 0
        completion_tokens = 0
        errors: List[str] = []

        for i in range(iterations):
            start_time = time.time()
            ttft = 0.0

            try:
                if hasattr(self.manager, "stream"):
                    stream = await self.manager.stream(
                        provider=provider,
                        prompt=prompt,
                        model=model,
                        **kwargs,
                    )
                    first_chunk = True
                    async for chunk in stream:
                        if first_chunk:
                            ttft = (time.time() - start_time) * 1000
                            first_chunk = False

                    total_ms = (time.time() - start_time) * 1000
                    latencies.append(total_ms)
                    ttfts.append(ttft)
                else:
                    response = await self.manager.generate(
                        provider=provider,
                        prompt=prompt,
                        model=model,
                        **kwargs,
                    )
                    total_ms = (time.time() - start_time) * 1000
                    latencies.append(total_ms)
                    ttfts.append(total_ms)

                    if hasattr(response, "usage"):
                        usage = response.usage
                        prompt_tokens = usage.get("prompt_tokens", 0)
                        completion_tokens = usage.get("completion_tokens", 0)
                        total_tokens = usage.get("total_tokens", 0)

            except Exception as e:
                errors.append(str(e))
                logger.warning(
                    "Latency measurement iteration %d failed: %s", i, str(e)
                )

        if not latencies:
            return LatencyResult(
                provider=provider,
                model=model or "unknown",
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                time_to_first_token_ms=0,
                total_latency_ms=0,
                tokens_per_second=0,
                success=False,
                error="All iterations failed",
            )

        avg_latency = statistics.mean(latencies)
        avg_ttft = statistics.mean(ttfts) if ttfts else 0
        tps = (completion_tokens / (avg_latency / 1000)) if avg_latency > 0 else 0

        return LatencyResult(
            provider=provider,
            model=model or "unknown",
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            time_to_first_token_ms=avg_ttft,
            total_latency_ms=avg_latency,
            tokens_per_second=tps,
            success=True,
            error="; ".join(errors) if errors else None,
        )

    async def measure_throughput(
        self,
        provider: str,
        prompt: str,
        model: Optional[str] = None,
        num_requests: int = 10,
        concurrent: int = 5,
        **kwargs,
    ) -> ThroughputResult:
        if not self.manager:
            raise ValueError("ModelManager required for throughput measurement")

        start_time = time.time()
        latencies: List[float] = []
        total_tokens = 0
        successes = 0
        failures = 0

        semaphore = asyncio.Semaphore(concurrent)

        async def _single_request(idx: int) -> Tuple[bool, float, int]:
            async with semaphore:
                req_start = time.time()
                try:
                    response = await self.manager.generate(
                        provider=provider,
                        prompt=prompt,
                        model=model,
                        **kwargs,
                    )
                    latency = (time.time() - req_start) * 1000
                    tokens = getattr(response, "usage", {}).get("total_tokens", 0)
                    return True, latency, tokens
                except Exception as e:
                    latency = (time.time() - req_start) * 1000
                    logger.warning("Throughput request %d failed: %s", idx, str(e))
                    return False, latency, 0

        tasks = [_single_request(i) for i in range(num_requests)]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        for result in results:
            if isinstance(result, tuple):
                success, latency, tokens = result
                latencies.append(latency)
                total_tokens += tokens
                if success:
                    successes += 1
                else:
                    failures += 1

        duration = time.time() - start_time
        rps = num_requests / duration if duration > 0 else 0
        tps = total_tokens / duration if duration > 0 else 0

        sorted_latencies = sorted(latencies)
        n = len(sorted_latencies)

        return ThroughputResult(
            provider=provider,
            model=model or "unknown",
            requests_per_second=rps,
            tokens_per_second=tps,
            total_requests=num_requests,
            total_tokens=total_tokens,
            duration_seconds=duration,
            concurrent_requests=concurrent,
            success_rate=successes / num_requests if num_requests > 0 else 0,
            avg_latency_ms=statistics.mean(latencies) if latencies else 0,
            p50_latency_ms=sorted_latencies[n // 2] if n > 0 else 0,
            p95_latency_ms=sorted_latencies[int(n * 0.95)] if n > 0 else 0,
            p99_latency_ms=sorted_latencies[int(n * 0.99)] if n > 0 else 0,
        )

    async def run_single_benchmark(
        self,
        provider: str,
        model: str,
        prompt: str,
        iterations: int = 5,
        measure_throughput: bool = True,
        **kwargs,
    ) -> BenchmarkResult:
        start_time = time.time()
        result = BenchmarkResult(
            provider=provider,
            model=model,
            status=BenchmarkStatus.RUNNING,
        )

        try:
            latency_result = await self.measure_latency(
                provider=provider,
                prompt=prompt,
                model=model,
                iterations=iterations,
                **kwargs,
            )
            result.latency = latency_result

            if measure_throughput:
                throughput_result = await self.measure_throughput(
                    provider=provider,
                    prompt=prompt,
                    model=model,
                    num_requests=5,
                    concurrent=2,
                    **kwargs,
                )
                result.throughput = throughput_result

            if latency_result.success and latency_result.total_tokens > 0:
                result.cost = self.analyze_cost(
                    provider=provider,
                    model=model,
                    prompt_tokens=latency_result.prompt_tokens,
                    completion_tokens=latency_result.completion_tokens,
                )

            result.status = BenchmarkStatus.COMPLETED
            result.reliability_score = latency_result.success

        except Exception as e:
            result.status = BenchmarkStatus.FAILED
            result.errors.append(str(e))
            logger.error(
                "Benchmark failed for %s/%s: %s", provider, model, str(e)
            )

        result.duration_seconds = time.time() - start_time
        self._results.append(result)
        return result

    async def run_benchmark(
        self,
        providers: List[str],
        models: List[str],
        prompt: str,
        iterations: int = 5,
        **kwargs,
    ) -> List[BenchmarkResult]:
        self._running = True
        self._cancel_event.clear()
        results: List[BenchmarkResult] = []

        for provider in providers:
            for model in models:
                if self._cancel_event.is_set():
                    logger.info("Benchmark cancelled")
                    break

                logger.info("Running benchmark: %s/%s", provider, model)
                result = await self.run_single_benchmark(
                    provider=provider,
                    model=model,
                    prompt=prompt,
                    iterations=iterations,
                    **kwargs,
                )
                results.append(result)

        self._running = False
        return results

    def compare(self, results: Optional[List[BenchmarkResult]] = None) -> ComparisonReport:
        results = results or self._results
        report = ComparisonReport(results=results)

        valid_results = [r for r in results if r.status == BenchmarkStatus.COMPLETED]
        if not valid_results:
            return report

        latency_results = [r for r in valid_results if r.latency]
        if latency_results:
            best = min(latency_results, key=lambda r: r.latency.total_latency_ms)
            report.best_latency = f"{best.provider}/{best.model}"

        throughput_results = [r for r in valid_results if r.throughput]
        if throughput_results:
            best = max(throughput_results, key=lambda r: r.throughput.tokens_per_second)
            report.best_throughput = f"{best.provider}/{best.model}"

        cost_results = [r for r in valid_results if r.cost]
        if cost_results:
            best = max(cost_results, key=lambda r: r.cost.tokens_per_dollar)
            report.best_cost = f"{best.provider}/{best.model}"

        scores: Dict[str, float] = {}
        for r in valid_results:
            key = f"{r.provider}/{r.model}"
            score = 0.0
            weights = {"latency": 0.3, "throughput": 0.3, "cost": 0.4}

            if r.latency:
                max_latency = max(
                    lr.latency.total_latency_ms
                    for lr in latency_results
                )
                latency_score = 1 - (r.latency.total_latency_ms / max_latency) if max_latency > 0 else 1
                score += latency_score * weights["latency"]

            if r.throughput:
                max_tps = max(
                    tr.throughput.tokens_per_second
                    for tr in throughput_results
                )
                throughput_score = r.throughput.tokens_per_second / max_tps if max_tps > 0 else 0
                score += throughput_score * weights["throughput"]

            if r.cost:
                max_tpd = max(
                    cr.cost.tokens_per_dollar
                    for cr in cost_results
                )
                cost_score = r.cost.tokens_per_dollar / max_tpd if max_tpd > 0 else 0
                score += cost_score * weights["cost"]

            scores[key] = score

        if scores:
            report.best_overall = max(scores, key=scores.get)
            sorted_providers = sorted(scores.keys(), key=lambda k: scores[k], reverse=True)
            report.rankings["overall"] = sorted_providers

        return report

    def get_results(self) -> List[BenchmarkResult]:
        return list(self._results)

    def clear_results(self) -> None:
        self._results.clear()
        logger.info("Benchmark results cleared")

    def export_results(self, filepath: str) -> None:
        data = {
            "results": [r.to_dict() for r in self._results],
            "comparison": self.compare().to_dict(),
        }
        with open(filepath, "w") as f:
            json.dump(data, f, indent=2)
        logger.info("Benchmark results exported to %s", filepath)

    def cancel(self) -> None:
        self._cancel_event.set()
        self._running = False
        logger.info("Benchmark cancellation requested")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_benchmarks": len(self._results),
            "running": self._running,
            "completed": sum(
                1 for r in self._results
                if r.status == BenchmarkStatus.COMPLETED
            ),
            "failed": sum(
                1 for r in self._results
                if r.status == BenchmarkStatus.FAILED
            ),
        }
