"""
Adaptive Agent Module

Provides self-adjusting agent wrapper that learns from performance metrics,
auto-tunes parameters, and adapts to changing conditions.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple
from collections import deque
import statistics

logger = logging.getLogger(__name__)


class AdjustmentType(Enum):
    """Types of parameter adjustments."""
    TEMPERATURE = "temperature"
    TOP_P = "top_p"
    MAX_TOKENS = "max_tokens"
    RETRY_COUNT = "retry_count"
    CONTEXT_WINDOW = "context_window"
    TOOL_PRIORITY = "tool_priority"
    LEARNING_RATE = "learning_rate"


class PerformanceStatus(Enum):
    """Agent performance status levels."""
    EXCELLENT = "excellent"
    GOOD = "good"
    ACCEPTABLE = "acceptable"
    DEGRADED = "degraded"
    CRITICAL = "critical"


@dataclass
class AgentParameters:
    """Current agent parameters."""
    temperature: float = 0.7
    top_p: float = 0.9
    max_tokens: int = 4096
    retry_count: int = 3
    context_window: int = 8192
    tool_priority: Dict[str, int] = field(default_factory=dict)
    learning_rate: float = 0.01
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert parameters to dictionary."""
        return {
            "temperature": self.temperature,
            "top_p": self.top_p,
            "max_tokens": self.max_tokens,
            "retry_count": self.retry_count,
            "context_window": self.context_window,
            "tool_priority": self.tool_priority.copy(),
            "learning_rate": self.learning_rate,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> AgentParameters:
        """Create parameters from dictionary."""
        return cls(
            temperature=data.get("temperature", 0.7),
            top_p=data.get("top_p", 0.9),
            max_tokens=data.get("max_tokens", 4096),
            retry_count=data.get("retry_count", 3),
            context_window=data.get("context_window", 8192),
            tool_priority=data.get("tool_priority", {}),
            learning_rate=data.get("learning_rate", 0.01),
        )


@dataclass
class PerformanceEvent:
    """Records a single performance event."""
    timestamp: datetime
    task_type: str
    success: bool
    duration_ms: float
    tokens_used: int
    error_type: Optional[str] = None
    user_rating: Optional[float] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class TuningResult:
    """Result of a tuning operation."""
    changes: List[Dict[str, Any]]
    performance_before: Dict[str, float]
    performance_after: Optional[Dict[str, float]]
    timestamp: datetime
    reasoning: str


@dataclass
class FailureRecord:
    """Record of a failure for learning."""
    timestamp: datetime
    failure_type: str
    context: Dict[str, Any]
    error_message: str
    resolution: Optional[str] = None
    lessons_learned: List[str] = field(default_factory=list)


class PerformanceMetrics:
    """Tracks and computes performance metrics."""
    
    def __init__(self, window_size: int = 100):
        self.window_size = window_size
        self.events: deque[PerformanceEvent] = deque(maxlen=window_size)
        self._cache: Dict[str, float] = {}
        self._cache_valid: bool = False
    
    def add_event(self, event: PerformanceEvent) -> None:
        """Add a performance event."""
        self.events.append(event)
        self._cache_valid = False
    
    def compute(self) -> Dict[str, float]:
        """Compute aggregate metrics."""
        if not self.events:
            return {
                "accuracy": 0.0,
                "avg_latency_ms": 0.0,
                "error_rate": 0.0,
                "avg_tokens": 0.0,
                "satisfaction": 0.0,
            }
        
        if self._cache_valid:
            return self._cache.copy()
        
        successes = sum(1 for e in self.events if e.success)
        errors = sum(1 for e in self.events if e.error_type)
        latencies = [e.duration_ms for e in self.events]
        tokens = [e.tokens_used for e in self.events]
        ratings = [e.user_rating for e in self.events if e.user_rating is not None]
        
        self._cache = {
            "accuracy": successes / len(self.events),
            "avg_latency_ms": statistics.mean(latencies) if latencies else 0.0,
            "error_rate": errors / len(self.events),
            "avg_tokens": statistics.mean(tokens) if tokens else 0.0,
            "satisfaction": statistics.mean(ratings) if ratings else 0.5,
        }
        self._cache_valid = True
        return self._cache.copy()
    
    def get_trend(self, metric: str, periods: int = 10) -> float:
        """Calculate trend for a metric (positive = improving)."""
        if len(self.events) < periods * 2:
            return 0.0
        
        recent = list(self.events)[-periods:]
        older = list(self.events)[-periods * 2:-periods]
        
        recent_metric = self._compute_metric_subset(recent, metric)
        older_metric = self._compute_metric_subset(older, metric)
        
        if older_metric == 0:
            return 0.0
        
        return (recent_metric - older_metric) / older_metric
    
    def _compute_metric_subset(
        self, events: List[PerformanceEvent], metric: str
    ) -> float:
        """Compute a single metric from a subset of events."""
        if not events:
            return 0.0
        
        if metric == "accuracy":
            return sum(1 for e in events if e.success) / len(events)
        elif metric == "avg_latency_ms":
            return statistics.mean([e.duration_ms for e in events])
        elif metric == "error_rate":
            return sum(1 for e in events if e.error_type) / len(events)
        elif metric == "avg_tokens":
            return statistics.mean([e.tokens_used for e in events])
        elif metric == "satisfaction":
            ratings = [e.user_rating for e in events if e.user_rating is not None]
            return statistics.mean(ratings) if ratings else 0.5
        return 0.0


class AdaptiveAgent:
    """
    Self-adjusting agent wrapper that learns from performance metrics,
    auto-tunes parameters, and adapts to changing conditions.
    
    This agent monitors its own performance and makes incremental adjustments
    to optimize for accuracy, latency, and user satisfaction.
    """
    
    def __init__(
        self,
        agent_id: str,
        initial_params: Optional[AgentParameters] = None,
        performance_window: int = 100,
        learning_rate: float = 0.01,
        adjustment_threshold: float = 0.05,
        max_adjustment_per_cycle: float = 0.1,
    ):
        """
        Initialize the adaptive agent.
        
        Args:
            agent_id: Unique identifier for this agent
            initial_params: Starting parameters
            performance_window: Number of events to track
            learning_rate: Rate of parameter adjustment
            threshold: Minimum performance gap to trigger adjustment
            max_adjustment_per_cycle: Maximum parameter change per cycle
        """
        self.agent_id = agent_id
        self.params = initial_params or AgentParameters()
        self.performance = PerformanceMetrics(window_size=performance_window)
        self.learning_rate = learning_rate
        self.adjustment_threshold = adjustment_threshold
        self.max_adjustment_per_cycle = max_adjustment_per_cycle
        
        self._baseline_params = self.params.to_dict()
        self._tuning_history: List[TuningResult] = []
        self._failure_history: List[FailureRecord] = []
        self._param_constraints: Dict[str, Tuple[float, float]] = {
            "temperature": (0.0, 2.0),
            "top_p": (0.0, 1.0),
            "max_tokens": (256, 32768),
            "retry_count": (0, 10),
            "context_window": (1024, 128000),
            "learning_rate": (0.001, 0.5),
        }
        
        logger.info(f"AdaptiveAgent {agent_id} initialized")
    
    def record_event(self, event: PerformanceEvent) -> None:
        """
        Record a performance event.
        
        Args:
            event: The performance event to record
        """
        self.performance.add_event(event)
        logger.debug(
            f"Event recorded: success={event.success}, "
            f"duration={event.duration_ms:.1f}ms"
        )
    
    def get_performance_status(self) -> PerformanceStatus:
        """Determine current performance status."""
        metrics = self.performance.compute()
        
        accuracy = metrics["accuracy"]
        error_rate = metrics["error_rate"]
        satisfaction = metrics["satisfaction"]
        
        if accuracy >= 0.95 and error_rate < 0.02:
            return PerformanceStatus.EXCELLENT
        elif accuracy >= 0.85 and error_rate < 0.05:
            return PerformanceStatus.GOOD
        elif accuracy >= 0.70 and error_rate < 0.10:
            return PerformanceStatus.ACCEPTABLE
        elif accuracy >= 0.50:
            return PerformanceStatus.DEGRADED
        else:
            return PerformanceStatus.CRITICAL
    
    def should_tune(self) -> bool:
        """Determine if tuning is needed."""
        if len(self.performance.events) < 20:
            return False
        
        status = self.get_performance_status()
        if status in (PerformanceStatus.DEGRADED, PerformanceStatus.CRITICAL):
            return True
        
        metrics = self.performance.compute()
        if metrics["error_rate"] > 0.1:
            return True
        
        for metric in ["accuracy", "satisfaction"]:
            trend = self.performance.get_trend(metric)
            if trend < -self.adjustment_threshold:
                return True
        
        return False
    
    def tune(self) -> TuningResult:
        """
        Auto-tune agent parameters based on recent performance.
        
        Returns:
            TuningResult with the changes made
        """
        logger.info(f"Starting auto-tune for agent {self.agent_id}")
        
        metrics_before = self.performance.compute()
        changes = []
        reasoning_parts = []
        
        status = self.get_performance_status()
        
        if status == PerformanceStatus.CRITICAL:
            self._apply_critical_adjustments(changes, reasoning_parts)
        elif status == PerformanceStatus.DEGRADED:
            self._apply_degraded_adjustments(changes, reasoning_parts)
        else:
            self._apply_optimization_adjustments(changes, reasoning_parts)
        
        for change in changes:
            self._apply_change(change)
        
        result = TuningResult(
            changes=changes,
            performance_before=metrics_before,
            performance_after=None,
            timestamp=datetime.now(),
            reasoning="; ".join(reasoning_parts) if reasoning_parts else "No changes needed",
        )
        
        self._tuning_history.append(result)
        logger.info(f"Tuning complete: {len(changes)} changes applied")
        
        return result
    
    def _apply_critical_adjustments(
        self,
        changes: List[Dict[str, Any]],
        reasoning: List[str],
    ) -> None:
        """Apply aggressive adjustments for critical performance."""
        if self.params.temperature > 0.3:
            new_temp = max(0.1, self.params.temperature - 0.3)
            changes.append({
                "type": AdjustmentType.TEMPERATURE,
                "old": self.params.temperature,
                "new": new_temp,
            })
            reasoning.append("Reduced temperature for more deterministic output")
        
        if self.params.retry_count < 5:
            new_retry = min(5, self.params.retry_count + 2)
            changes.append({
                "type": AdjustmentType.RETRY_COUNT,
                "old": self.params.retry_count,
                "new": new_retry,
            })
            reasoning.append("Increased retry count for error recovery")
        
        if self.params.max_tokens < 8192:
            new_tokens = min(8192, self.params.max_tokens * 2)
            changes.append({
                "type": AdjustmentType.MAX_TOKENS,
                "old": self.params.max_tokens,
                "new": new_tokens,
            })
            reasoning.append("Doubled max tokens to prevent truncation")
    
    def _apply_degraded_adjustments(
        self,
        changes: List[Dict[str, Any]],
        reasoning: List[str],
    ) -> None:
        """Apply moderate adjustments for degraded performance."""
        accuracy_trend = self.performance.get_trend("accuracy")
        
        if accuracy_trend < -0.1:
            new_temp = max(0.2, self.params.temperature - 0.15)
            changes.append({
                "type": AdjustmentType.TEMPERATURE,
                "old": self.params.temperature,
                "new": new_temp,
            })
            reasoning.append("Reduced temperature to improve accuracy")
        
        latency_trend = self.performance.get_trend("avg_latency_ms")
        if latency_trend > 0.2:
            new_tokens = max(2048, int(self.params.max_tokens * 0.75))
            changes.append({
                "type": AdjustmentType.MAX_TOKENS,
                "old": self.params.max_tokens,
                "new": new_tokens,
            })
            reasoning.append("Reduced max tokens to improve latency")
        
        satisfaction_trend = self.performance.get_trend("satisfaction")
        if satisfaction_trend < -0.1:
            new_top_p = max(0.5, self.params.top_p - 0.1)
            changes.append({
                "type": AdjustmentType.TOP_P,
                "old": self.params.top_p,
                "new": new_top_p,
            })
            reasoning.append("Reduced top_p to improve output quality")
    
    def _apply_optimization_adjustments(
        self,
        changes: List[Dict[str, Any]],
        reasoning: List[str],
    ) -> None:
        """Apply fine-tuning adjustments for optimization."""
        metrics = self.performance.compute()
        
        if metrics["accuracy"] > 0.9 and metrics["avg_latency_ms"] > 5000:
            new_tokens = max(2048, int(self.params.max_tokens * 0.9))
            changes.append({
                "type": AdjustmentType.MAX_TOKENS,
                "old": self.params.max_tokens,
                "new": new_tokens,
            })
            reasoning.append("Optimized max tokens for latency")
        
        if metrics["accuracy"] > 0.95 and self.params.temperature < 0.8:
            new_temp = min(0.8, self.params.temperature + 0.05)
            changes.append({
                "type": AdjustmentType.TEMPERATURE,
                "old": self.params.temperature,
                "new": new_temp,
            })
            reasoning.append("Slightly increased temperature for creativity")
    
    def _apply_change(self, change: Dict[str, Any]) -> None:
        """Apply a single parameter change."""
        adj_type = change["type"]
        new_value = change["new"]
        
        if adj_type == AdjustmentType.TEMPERATURE:
            self.params.temperature = self._clamp(
                new_value, *self._param_constraints["temperature"]
            )
        elif adj_type == AdjustmentType.TOP_P:
            self.params.top_p = self._clamp(
                new_value, *self._param_constraints["top_p"]
            )
        elif adj_type == AdjustmentType.MAX_TOKENS:
            self.params.max_tokens = int(self._clamp(
                new_value, *self._param_constraints["max_tokens"]
            ))
        elif adj_type == AdjustmentType.RETRY_COUNT:
            self.params.retry_count = int(self._clamp(
                new_value, *self._param_constraints["retry_count"]
            ))
        elif adj_type == AdjustmentType.CONTEXT_WINDOW:
            self.params.context_window = int(self._clamp(
                new_value, *self._param_constraints["context_window"]
            ))
        elif adj_type == AdjustmentType.LEARNING_RATE:
            self.params.learning_rate = self._clamp(
                new_value, *self._param_constraints["learning_rate"]
            )
        
        logger.debug(f"Applied change: {adj_type.value} -> {new_value}")
    
    def _clamp(self, value: float, min_val: float, max_val: float) -> float:
        """Clamp a value within bounds."""
        return max(min_val, min(max_val, value))
    
    def learn_from_failure(self, failure: FailureRecord) -> None:
        """
        Learn from a failure to improve future performance.
        
        Args:
            failure: The failure record to learn from
        """
        self._failure_history.append(failure)
        
        if failure.failure_type == "timeout":
            self.params.max_tokens = max(
                2048, int(self.params.max_tokens * 0.8)
            )
            logger.info("Adjusted max_tokens after timeout failure")
        
        elif failure.failure_type == "hallucination":
            self.params.temperature = max(
                0.1, self.params.temperature - 0.1
            )
            logger.info("Reduced temperature after hallucination")
        
        elif failure.failure_type == "tool_misuse":
            if failure.failure_type not in self.params.tool_priority:
                self.params.tool_priority[failure.context.get("tool", "unknown")] = 0
            logger.info("Recorded tool misuse for priority adjustment")
        
        elif failure.failure_type == "context_overflow":
            self.params.context_window = max(
                1024, int(self.params.context_window * 0.75)
            )
            logger.info("Reduced context_window after overflow")
        
        self._failure_history.append(failure)
    
    def get_parameters(self) -> AgentParameters:
        """Get current agent parameters."""
        return self.params
    
    def set_parameters(self, params: AgentParameters) -> None:
        """Set agent parameters directly."""
        self.params = params
        logger.info("Parameters updated directly")
    
    def reset_to_baseline(self) -> None:
        """Reset parameters to initial baseline."""
        self.params = AgentParameters.from_dict(self._baseline_params)
        logger.info("Parameters reset to baseline")
    
    def get_tuning_history(self) -> List[TuningResult]:
        """Get history of tuning operations."""
        return self._tuning_history.copy()
    
    def get_failure_history(self) -> List[FailureRecord]:
        """Get history of failures."""
        return self._failure_history.copy()
    
    def compute_adjustment_score(self) -> float:
        """
        Compute a score indicating how much adjustment is needed.
        
        Returns:
            Score from 0.0 (no adjustment) to 1.0 (maximum adjustment)
        """
        if len(self.performance.events) < 10:
            return 0.0
        
        metrics = self.performance.compute()
        
        accuracy_score = 1.0 - metrics["accuracy"]
        error_score = metrics["error_rate"]
        latency_score = min(1.0, metrics["avg_latency_ms"] / 10000)
        satisfaction_score = 1.0 - metrics["satisfaction"]
        
        weights = [0.4, 0.3, 0.15, 0.15]
        scores = [accuracy_score, error_score, latency_score, satisfaction_score]
        
        return sum(w * s for w, s in zip(weights, scores))
    
    def get_status_summary(self) -> Dict[str, Any]:
        """Get a comprehensive status summary."""
        metrics = self.performance.compute()
        status = self.get_performance_status()
        
        return {
            "agent_id": self.agent_id,
            "status": status.value,
            "metrics": metrics,
            "adjustment_score": self.compute_adjustment_score(),
            "should_tune": self.should_tune(),
            "parameters": self.params.to_dict(),
            "tuning_count": len(self._tuning_history),
            "failure_count": len(self._failure_history),
            "events_tracked": len(self.performance.events),
        }
    
    def export_state(self) -> Dict[str, Any]:
        """Export agent state for persistence."""
        return {
            "agent_id": self.agent_id,
            "parameters": self.params.to_dict(),
            "baseline": self._baseline_params,
            "tuning_history": [
                {
                    "timestamp": t.timestamp.isoformat(),
                    "changes": t.changes,
                    "reasoning": t.reasoning,
                }
                for t in self._tuning_history
            ],
            "failure_count": len(self._failure_history),
        }
    
    def import_state(self, state: Dict[str, Any]) -> None:
        """Import agent state from persistence."""
        self.params = AgentParameters.from_dict(state.get("parameters", {}))
        self._baseline_params = state.get("baseline", self.params.to_dict())
        logger.info(f"State imported for agent {self.agent_id}")


def create_adaptive_agent(
    agent_id: str,
    config: Optional[Dict[str, Any]] = None,
) -> AdaptiveAgent:
    """
    Factory function to create an AdaptiveAgent with optional configuration.
    
    Args:
        agent_id: Unique identifier for the agent
        config: Optional configuration dictionary
        
    Returns:
        Configured AdaptiveAgent instance
    """
    config = config or {}
    
    params = AgentParameters(
        temperature=config.get("temperature", 0.7),
        top_p=config.get("top_p", 0.9),
        max_tokens=config.get("max_tokens", 4096),
        retry_count=config.get("retry_count", 3),
        context_window=config.get("context_window", 8192),
        learning_rate=config.get("learning_rate", 0.01),
    )
    
    return AdaptiveAgent(
        agent_id=agent_id,
        initial_params=params,
        performance_window=config.get("performance_window", 100),
        learning_rate=config.get("learning_rate", 0.01),
        adjustment_threshold=config.get("adjustment_threshold", 0.05),
        max_adjustment_per_cycle=config.get("max_adjustment_per_cycle", 0.1),
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    agent = AdaptiveAgent(agent_id="test_agent")
    
    for i in range(50):
        event = PerformanceEvent(
            timestamp=datetime.now(),
            task_type="test",
            success=i % 5 != 0,
            duration_ms=100 + (i * 10),
            tokens_used=500 + (i * 20),
            error_type="test_error" if i % 5 == 0 else None,
        )
        agent.record_event(event)
    
    if agent.should_tune():
        result = agent.tune()
        print(f"Tuning applied: {len(result.changes)} changes")
        print(f"Reasoning: {result.reasoning}")
    
    print(f"Status: {agent.get_status_summary()}")
