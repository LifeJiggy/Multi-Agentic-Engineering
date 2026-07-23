"""Token usage profiler for the Multi-Agent Engineering System.

Provides detailed per-request token tracking, profiling reports,
bottleneck identification, and optimization suggestions.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class ComponentType(Enum):
    """Components that consume tokens in a request lifecycle."""

    SYSTEM_PROMPT = "system_prompt"
    USER_INPUT = "user_input"
    FEW_SHOT = "few_shot"
    CONTEXT = "context"
    COMPRESSION = "compression"
    CACHE_OVERHEAD = "cache_overhead"
    API_OVERHEAD = "api_overhead"
    COMPLETION = "completion"
    POST_PROCESSING = "post_processing"
    OTHER = "other"


class SeverityLevel(Enum):
    """Severity levels for profiling insights."""

    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class TokenSample:
    """A single token consumption sample."""

    component: ComponentType
    token_count: int
    timestamp: float = field(default_factory=time.monotonic)
    duration_ms: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RequestContext:
    """Context for a request being profiled."""

    request_id: str
    model: str
    start_time: float = field(default_factory=time.monotonic)
    samples: List[TokenSample] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    is_complete: bool = False

    @property
    def total_tokens(self) -> int:
        return sum(s.token_count for s in self.samples)

    @property
    def elapsed_ms(self) -> float:
        return (time.monotonic() - self.start_time) * 1000

    def tokens_by_component(self) -> Dict[str, int]:
        result: Dict[str, int] = defaultdict(int)
        for sample in self.samples:
            result[sample.component.value] += sample.token_count
        return dict(result)


@dataclass
class Bottleneck:
    """Identified performance or cost bottleneck."""

    component: ComponentType
    token_count: int
    percentage_of_total: float
    severity: SeverityLevel
    description: str
    suggestion: str
    estimated_savings_tokens: int = 0
    estimated_savings_pct: float = 0.0


@dataclass
class OptimizationSuggestion:
    """A concrete optimization suggestion from profiling."""

    category: str
    priority: SeverityLevel
    description: str
    estimated_savings_pct: float
    estimated_savings_tokens: int
    implementation_effort: str  # low, medium, high
    affected_components: List[str] = field(default_factory=list)


@dataclass
class ProfileReport:
    """Complete profiling report for a request."""

    request_id: str
    model: str
    total_tokens: int
    total_duration_ms: float
    tokens_by_component: Dict[str, int]
    component_percentages: Dict[str, float]
    bottlenecks: List[Bottleneck]
    suggestions: List[OptimizationSuggestion]
    cost_estimate_usd: float
    timestamp: datetime = field(default_factory=datetime.utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def efficiency_score(self) -> float:
        """Score 0-100 based on token distribution balance."""
        if not self.component_percentages:
            return 0.0
        # Ideal: completion takes 30-50%, context 20-40%, rest minimal
        completion_pct = self.component_percentages.get("completion", 0)
        context_pct = self.component_percentages.get("context", 0)
        overhead_pct = 100 - completion_pct - context_pct

        score = 100.0
        # Penalize excessive overhead
        if overhead_pct > 30:
            score -= (overhead_pct - 30) * 2
        # Penalize too little completion (unproductive tokens)
        if completion_pct < 20:
            score -= (20 - completion_pct) * 1.5
        # Penalize too much completion (possible waste)
        if completion_pct > 70:
            score -= (completion_pct - 70) * 1.0
        return max(0.0, min(100.0, score))


@dataclass
class ProfilerStats:
    """Aggregate profiler statistics."""

    total_requests: int = 0
    total_tokens_tracked: int = 0
    avg_tokens_per_request: float = 0.0
    avg_duration_ms: float = 0.0
    avg_cost_per_request: float = 0.0
    total_cost_usd: float = 0.0
    most_common_bottleneck: str = ""
    top_suggestion: str = ""
    model_usage: Dict[str, int] = field(default_factory=dict)


class TokenProfiler:
    """Detailed token usage profiler with bottleneck identification.

    Tracks token consumption per component across the request lifecycle,
    identifies bottlenecks, and generates optimization suggestions.

    Thread-safe: all operations are protected by a reentrant lock.
    """

    def __init__(
        self,
        max_profiles: int = 1000,
        enable_detailed_tracking: bool = True,
        cost_per_1k_input: float = 0.006,
        cost_per_1k_output: float = 0.02,
    ) -> None:
        self._max_profiles = max_profiles
        self._enable_detailed = enable_detailed_tracking
        self._cost_per_1k_input = cost_per_1k_input
        self._cost_per_1k_output = cost_per_1k_output

        self._lock = threading.RLock()
        self._active_requests: Dict[str, RequestContext] = {}
        self._completed_profiles: deque[ProfileReport] = deque(maxlen=max_profiles)
        self._stats = ProfilerStats()

        logger.info(
            "TokenProfiler initialized (max=%d, detailed=%s)",
            max_profiles,
            enable_detailed_tracking,
        )

    # ---- Request lifecycle ----

    def start_request(
        self,
        request_id: str,
        model: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> RequestContext:
        """Start profiling a new request.

        Returns a RequestContext that should be passed to subsequent
        record_tokens calls.
        """
        ctx = RequestContext(
            request_id=request_id,
            model=model,
            metadata=metadata or {},
        )
        with self._lock:
            self._active_requests[request_id] = ctx
        logger.debug("Started profiling request: %s (model=%s)", request_id, model)
        return ctx

    def record_tokens(
        self,
        request_id: str,
        token_count: int,
        component: ComponentType = ComponentType.OTHER,
        duration_ms: float = 0.0,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Record token consumption for a component within a request."""
        sample = TokenSample(
            component=component,
            token_count=token_count,
            duration_ms=duration_ms,
            metadata=metadata or {},
        )
        with self._lock:
            ctx = self._active_requests.get(request_id)
            if ctx is None:
                logger.warning(
                    "record_tokens called for unknown request: %s", request_id
                )
                return
            ctx.samples.append(sample)
        logger.debug(
            "Recorded tokens: request=%s component=%s tokens=%d",
            request_id,
            component.value,
            token_count,
        )

    def record_cost(
        self,
        request_id: str,
        cost_usd: float,
        model: str = "",
    ) -> None:
        """Record actual cost for a request."""
        with self._lock:
            ctx = self._active_requests.get(request_id)
            if ctx is not None:
                ctx.metadata["actual_cost_usd"] = cost_usd
                if model:
                    ctx.model = model

    def end_request(self, request_id: str) -> ProfileReport:
        """End profiling for a request and generate the report.

        Returns a ProfileReport with bottlenecks and suggestions.
        """
        with self._lock:
            ctx = self._active_requests.pop(request_id, None)

        if ctx is None:
            logger.warning("end_request called for unknown request: %s", request_id)
            return ProfileReport(
                request_id=request_id,
                model="unknown",
                total_tokens=0,
                total_duration_ms=0.0,
                tokens_by_component={},
                component_percentages={},
                bottlenecks=[],
                suggestions=[],
                cost_estimate_usd=0.0,
            )

        ctx.is_complete = True
        tokens_by_comp = ctx.tokens_by_component()
        total_tokens = ctx.total_tokens
        elapsed = ctx.elapsed_ms

        # Calculate percentages
        percentages: Dict[str, float] = {}
        for comp, tokens in tokens_by_comp.items():
            percentages[comp] = (tokens / total_tokens * 100) if total_tokens > 0 else 0.0

        # Identify bottlenecks
        bottlenecks = self._identify_bottlenecks(tokens_by_comp, total_tokens)

        # Generate suggestions
        suggestions = self._generate_suggestions(bottlenecks, tokens_by_comp, total_tokens)

        # Estimate cost
        cost = self._estimate_cost(ctx.model, tokens_by_comp)

        report = ProfileReport(
            request_id=request_id,
            model=ctx.model,
            total_tokens=total_tokens,
            total_duration_ms=elapsed,
            tokens_by_component=tokens_by_comp,
            component_percentages=percentages,
            bottlenecks=bottlenecks,
            suggestions=suggestions,
            cost_estimate_usd=cost,
            metadata=ctx.metadata,
        )

        with self._lock:
            self._completed_profiles.append(report)
            self._stats.total_requests += 1
            self._stats.total_tokens_tracked += total_tokens
            self._stats.total_cost_usd += cost
            self._stats.avg_tokens_per_request = (
                self._stats.total_tokens_tracked / self._stats.total_requests
            )
            self._stats.avg_cost_per_request = (
                self._stats.total_cost_usd / self._stats.total_requests
            )
            self._stats.avg_duration_ms = (
                (self._stats.avg_duration_ms * (self._stats.total_requests - 1) + elapsed)
                / self._stats.total_requests
            )
            self._stats.model_usage[ctx.model] = (
                self._stats.model_usage.get(ctx.model, 0) + total_tokens
            )

        logger.info(
            "Completed profiling: request=%s tokens=%d duration=%.1fms cost=$%.6f",
            request_id,
            total_tokens,
            elapsed,
            cost,
        )
        return report

    # ---- Analysis ----

    def get_bottlenecks(self, top_n: int = 5) -> List[Bottleneck]:
        """Identify the most common bottlenecks across all profiles."""
        with self._lock:
            comp_totals: Dict[str, int] = defaultdict(int)
            comp_counts: Dict[str, int] = defaultdict(int)
            total_tokens = 0

            for report in self._completed_profiles:
                for comp, tokens in report.tokens_by_component.items():
                    comp_totals[comp] += tokens
                    comp_counts[comp] += 1
                total_tokens += report.total_tokens

        bottlenecks: List[Bottleneck] = []
        for comp, tokens in comp_totals.items():
            pct = (tokens / total_tokens * 100) if total_tokens > 0 else 0.0
            if pct > 30:
                severity = SeverityLevel.HIGH if pct > 50 else SeverityLevel.MEDIUM
            elif pct > 20:
                severity = SeverityLevel.LOW
            else:
                severity = SeverityLevel.INFO

            avg_per_request = tokens / comp_counts[comp] if comp_counts[comp] > 0 else 0
            bottlenecks.append(
                Bottleneck(
                    component=ComponentType(comp) if comp in ComponentType.__members__.values() else ComponentType.OTHER,
                    token_count=tokens,
                    percentage_of_total=pct,
                    severity=severity,
                    description=f"{comp} consumes {pct:.1f}% of total tokens ({avg_per_request:.0f} avg/request)",
                    suggestion=self._bottleneck_suggestion(comp, pct),
                    estimated_savings_tokens=int(tokens * 0.2) if pct > 25 else 0,
                    estimated_savings_pct=20.0 if pct > 25 else 0.0,
                )
            )

        bottlenecks.sort(key=lambda b: b.percentage_of_total, reverse=True)
        return bottlenecks[:top_n]

    def get_optimization_suggestions(self) -> List[OptimizationSuggestion]:
        """Generate optimization suggestions based on historical profiles."""
        bottlenecks = self.get_bottlenecks(top_n=10)
        suggestions: List[OptimizationSuggestion] = []

        for bn in bottlenecks:
            if bn.percentage_of_total > 25:
                suggestions.append(
                    OptimizationSuggestion(
                        category="token_reduction",
                        priority=bn.severity,
                        description=bn.suggestion,
                        estimated_savings_pct=bn.estimated_savings_pct,
                        estimated_savings_tokens=bn.estimated_savings_tokens,
                        implementation_effort="medium",
                        affected_components=[bn.component.value],
                    )
                )

        # Check for high overhead
        with self._lock:
            for report in self._completed_profiles:
                overhead_keys = {"system_prompt", "api_overhead", "cache_overhead", "compression"}
                overhead = sum(
                    report.tokens_by_component.get(k, 0) for k in overhead_keys
                )
                if report.total_tokens > 0 and overhead / report.total_tokens > 0.4:
                    suggestions.append(
                        OptimizationSuggestion(
                            category="overhead_reduction",
                            priority=SeverityLevel.HIGH,
                            description=(
                                f"High overhead detected: {overhead/report.total_tokens*100:.0f}% of tokens "
                                f"spent on non-productive components. Consider prompt optimization "
                                f"or compression."
                            ),
                            estimated_savings_pct=25.0,
                            estimated_savings_tokens=int(overhead * 0.3),
                            implementation_effort="medium",
                            affected_components=list(overhead_keys),
                        )
                    )
                    break

        # Check for low completion ratio
        with self._lock:
            low_completion_count = 0
            for report in self._completed_profiles:
                comp_pct = report.component_percentages.get("completion", 0)
                if comp_pct < 15 and report.total_tokens > 500:
                    low_completion_count += 1

            if low_completion_count > len(self._completed_profiles) * 0.2:
                suggestions.append(
                    OptimizationSuggestion(
                        category="output_optimization",
                        priority=SeverityLevel.MEDIUM,
                        description=(
                            f"Low completion ratio detected in {low_completion_count} requests. "
                            f"Consider increasing max_tokens or adjusting prompts to get "
                            f"more productive output."
                        ),
                        estimated_savings_pct=15.0,
                        estimated_savings_tokens=0,
                        implementation_effort="low",
                        affected_components=["completion"],
                    )
                )

        suggestions.sort(key=lambda s: s.estimated_savings_pct, reverse=True)
        return suggestions

    def get_summary_stats(self) -> Dict[str, Any]:
        """Return comprehensive profiling summary statistics."""
        with self._lock:
            return {
                "total_requests": self._stats.total_requests,
                "total_tokens_tracked": self._stats.total_tokens_tracked,
                "avg_tokens_per_request": self._stats.avg_tokens_per_request,
                "avg_duration_ms": self._stats.avg_duration_ms,
                "avg_cost_per_request": self._stats.avg_cost_per_request,
                "total_cost_usd": self._stats.total_cost_usd,
                "model_usage": dict(self._stats.model_usage),
                "active_requests": len(self._active_requests),
                "completed_profiles": len(self._completed_profiles),
            }

    def get_profiles_by_model(
        self,
        model: str,
        limit: int = 50,
    ) -> List[ProfileReport]:
        """Return profiling reports filtered by model."""
        with self._lock:
            results: List[ProfileReport] = []
            for report in reversed(self._completed_profiles):
                if report.model == model:
                    results.append(report)
                    if len(results) >= limit:
                        break
            return results

    def export_profiles(self, format: str = "json") -> str:
        """Export profiling data in the specified format."""
        with self._lock:
            data = {
                "stats": self.get_summary_stats(),
                "profiles": [
                    {
                        "request_id": r.request_id,
                        "model": r.model,
                        "total_tokens": r.total_tokens,
                        "total_duration_ms": r.total_duration_ms,
                        "tokens_by_component": r.tokens_by_component,
                        "component_percentages": r.component_percentages,
                        "cost_estimate_usd": r.cost_estimate_usd,
                        "efficiency_score": r.efficiency_score,
                        "bottleneck_count": len(r.bottlenecks),
                        "suggestion_count": len(r.suggestions),
                        "timestamp": r.timestamp.isoformat(),
                    }
                    for r in self._completed_profiles
                ],
            }

        if format == "json":
            return json.dumps(data, indent=2, default=str)
        return str(data)

    def clear(self) -> int:
        """Clear all profiling data. Returns number of profiles removed."""
        with self._lock:
            count = len(self._completed_profiles)
            self._completed_profiles.clear()
            self._active_requests.clear()
            self._stats = ProfilerStats()
            return count

    # ---- Internal helpers ----

    def _identify_bottlenecks(
        self,
        tokens_by_component: Dict[str, int],
        total_tokens: int,
    ) -> List[Bottleneck]:
        """Identify bottlenecks from a single request's token distribution."""
        if total_tokens == 0:
            return []

        bottlenecks: List[Bottleneck] = []
        for comp, tokens in tokens_by_component.items():
            pct = tokens / total_tokens * 100

            if pct > 50:
                severity = SeverityLevel.CRITICAL
            elif pct > 35:
                severity = SeverityLevel.HIGH
            elif pct > 25:
                severity = SeverityLevel.MEDIUM
            elif pct > 15:
                severity = SeverityLevel.LOW
            else:
                severity = SeverityLevel.INFO

            if pct > 20:
                bottlenecks.append(
                    Bottleneck(
                        component=ComponentType(comp) if comp in [e.value for e in ComponentType] else ComponentType.OTHER,
                        token_count=tokens,
                        percentage_of_total=pct,
                        severity=severity,
                        description=f"{comp}: {tokens} tokens ({pct:.1f}%)",
                        suggestion=self._bottleneck_suggestion(comp, pct),
                        estimated_savings_tokens=int(tokens * 0.2) if pct > 25 else 0,
                        estimated_savings_pct=20.0 if pct > 25 else 0.0,
                    )
                )

        bottlenecks.sort(key=lambda b: b.percentage_of_total, reverse=True)
        return bottlenecks

    def _generate_suggestions(
        self,
        bottlenecks: List[Bottleneck],
        tokens_by_component: Dict[str, int],
        total_tokens: int,
    ) -> List[OptimizationSuggestion]:
        """Generate optimization suggestions from bottlenecks."""
        suggestions: List[OptimizationSuggestion] = []

        for bn in bottlenecks:
            if bn.severity in (SeverityLevel.HIGH, SeverityLevel.CRITICAL):
                suggestions.append(
                    OptimizationSuggestion(
                        category="bottleneck_mitigation",
                        priority=bn.severity,
                        description=bn.suggestion,
                        estimated_savings_pct=bn.estimated_savings_pct,
                        estimated_savings_tokens=bn.estimated_savings_tokens,
                        implementation_effort="medium",
                        affected_components=[bn.component.value],
                    )
                )

        # System prompt optimization
        sys_tokens = tokens_by_component.get("system_prompt", 0)
        if total_tokens > 0 and sys_tokens / total_tokens > 0.3:
            suggestions.append(
                OptimizationSuggestion(
                    category="system_prompt_optimization",
                    priority=SeverityLevel.MEDIUM,
                    description=(
                        f"System prompt consumes {sys_tokens} tokens ({sys_tokens/total_tokens*100:.0f}%). "
                        f"Consider condensing instructions or using structured format."
                    ),
                    estimated_savings_pct=15.0,
                    estimated_savings_tokens=int(sys_tokens * 0.3),
                    implementation_effort="low",
                    affected_components=["system_prompt"],
                )
            )

        # Few-shot optimization
        fewshot_tokens = tokens_by_component.get("few_shot", 0)
        if total_tokens > 0 and fewshot_tokens / total_tokens > 0.25:
            suggestions.append(
                OptimizationSuggestion(
                    category="few_shot_optimization",
                    priority=SeverityLevel.MEDIUM,
                    description=(
                        f"Few-shot examples consume {fewshot_tokens} tokens. "
                        f"Select fewer, more diverse examples."
                    ),
                    estimated_savings_pct=20.0,
                    estimated_savings_tokens=int(fewshot_tokens * 0.4),
                    implementation_effort="low",
                    affected_components=["few_shot"],
                )
            )

        suggestions.sort(key=lambda s: s.estimated_savings_pct, reverse=True)
        return suggestions

    def _estimate_cost(
        self,
        model: str,
        tokens_by_component: Dict[str, int],
    ) -> float:
        """Estimate cost for a request based on token distribution."""
        input_components = {
            "system_prompt", "user_input", "few_shot", "context",
            "compression", "cache_overhead", "api_overhead",
        }
        output_components = {"completion", "post_processing"}

        input_tokens = sum(
            tokens_by_component.get(c, 0) for c in input_components
        )
        output_tokens = sum(
            tokens_by_component.get(c, 0) for c in output_components
        )

        input_cost = (input_tokens / 1000.0) * self._cost_per_1k_input
        output_cost = (output_tokens / 1000.0) * self._cost_per_1k_output
        return input_cost + output_cost

    @staticmethod
    def _bottleneck_suggestion(component: str, percentage: float) -> str:
        """Generate a suggestion for a specific bottleneck."""
        suggestions = {
            "system_prompt": (
                f"System prompt is {percentage:.0f}% of tokens. "
                f"Condense instructions, use structured format, or extract "
                f"repeated patterns into rules."
            ),
            "user_input": (
                f"User input is {percentage:.0f}% of tokens. "
                f"Consider summarizing long user messages or extracting "
                f"key information."
            ),
            "few_shot": (
                f"Few-shot examples are {percentage:.0f}% of tokens. "
                f"Reduce to 2-3 most representative examples."
            ),
            "context": (
                f"Context is {percentage:.0f}% of tokens. "
                f"Use compression or sliding window to reduce context size."
            ),
            "completion": (
                f"Completion is {percentage:.0f}% of tokens. "
                f"Set max_tokens or use stop sequences to control output length."
            ),
            "compression": (
                f"Compression overhead is {percentage:.0f}% of tokens. "
                f"Compression may be counterproductive at this ratio."
            ),
            "cache_overhead": (
                f"Cache overhead is {percentage:.0f}% of tokens. "
                f"Review cache key generation efficiency."
            ),
        }
        return suggestions.get(
            component,
            f"{component} consumes {percentage:.0f}% of tokens. "
            f"Review if this component can be optimized.",
        )
