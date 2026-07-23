"""
Execution policies for the Multi-Agent Engineering System.

Provides budget management, timeout enforcement, retry logic with backoff,
rate limiting, and fallback strategies for agent execution.

Usage:
    policy = PolicyEngine()
    policy.add(BudgetPolicy(max_tokens=100000, max_cost_usd=5.0))
    policy.add(TimeoutPolicy(max_seconds=30))
    policy.add(RetryPolicy(max_retries=3, backoff_factor=2.0))
    decision = policy.evaluate("agent_1", {"tokens": 5000})
"""

from __future__ import annotations

import abc
import asyncio
import collections
import logging
import math
import random
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Deque,
    Dict,
    FrozenSet,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
    Union,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class PolicyType(Enum):
    """Categories of execution policies."""
    BUDGET = "budget"
    TIMEOUT = "timeout"
    RETRY = "retry"
    RATE_LIMIT = "rate_limit"
    FALLBACK = "fallback"


class PolicyDecision(Enum):
    """Outcome of a policy evaluation."""
    ALLOW = "allow"
    DENY = "deny"
    THROTTLE = "throttle"
    RETRY = "retry"
    FALLBACK = "fallback"
    CIRCUIT_BREAK = "circuit_break"


class BackoffStrategy(Enum):
    """Backoff strategies for retry policies."""
    FIXED = "fixed"
    LINEAR = "linear"
    EXPONENTIAL = "exponential"
    EXPONENTIAL_JITTER = "exponential_jitter"


class CircuitState(Enum):
    """Circuit breaker states."""
    CLOSED = "closed"       # Normal operation
    OPEN = "open"           # Rejecting requests
    HALF_OPEN = "half_open" # Testing recovery


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class PolicyContext:
    """Context provided to policies for evaluation."""
    agent_id: str
    session_id: Optional[str] = None
    tokens_used: int = 0
    tokens_limit: int = 0
    cost_usd: float = 0.0
    cost_limit: float = 0.0
    elapsed_seconds: float = 0.0
    timeout_seconds: float = 0.0
    retry_count: int = 0
    request_count: int = 0
    timestamp: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PolicyResult:
    """Result from a policy evaluation."""
    policy_type: PolicyType
    decision: PolicyDecision
    reason: str = ""
    retry_after_seconds: Optional[float] = None
    fallback_action: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)
    duration_ms: float = 0.0

    @property
    def allowed(self) -> bool:
        return self.decision == PolicyDecision.ALLOW

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "policy_type": self.policy_type.value,
            "decision": self.decision.value,
            "reason": self.reason,
            "duration_ms": round(self.duration_ms, 3),
        }
        if self.retry_after_seconds is not None:
            d["retry_after_seconds"] = round(self.retry_after_seconds, 3)
        if self.fallback_action:
            d["fallback_action"] = self.fallback_action
        if self.details:
            d["details"] = self.details
        return d


@dataclass
class PolicyEvaluation:
    """Aggregated result from evaluating all policies."""
    decision: PolicyDecision = PolicyDecision.ALLOW
    results: List[PolicyResult] = field(default_factory=list)
    total_duration_ms: float = 0.0
    block_reasons: List[str] = field(default_factory=list)
    retry_after: Optional[float] = None
    fallback_action: Optional[str] = None

    def add_result(self, result: PolicyResult) -> None:
        self.results.append(result)
        if result.decision != PolicyDecision.ALLOW:
            self.decision = result.decision
            if result.reason:
                self.block_reasons.append(result.reason)
        if result.retry_after_seconds is not None:
            if self.retry_after is None or result.retry_after_seconds > self.retry_after:
                self.retry_after = result.retry_after_seconds
        if result.fallback_action:
            self.fallback_action = result.fallback_action

    @property
    def allowed(self) -> bool:
        return self.decision == PolicyDecision.ALLOW

    def to_dict(self) -> Dict[str, Any]:
        return {
            "decision": self.decision.value,
            "total_duration_ms": round(self.total_duration_ms, 3),
            "block_reasons": self.block_reasons,
            "retry_after": round(self.retry_after, 3) if self.retry_after is not None else None,
            "fallback_action": self.fallback_action,
            "results": [r.to_dict() for r in self.results],
        }


# ---------------------------------------------------------------------------
# Abstract policy
# ---------------------------------------------------------------------------

class BasePolicy(abc.ABC):
    """Abstract base for all execution policies."""

    def __init__(self, policy_type: PolicyType, name: str = "") -> None:
        self.policy_type = policy_type
        self.name = name or policy_type.value
        self._enabled = True
        self._priority = 0  # Higher = evaluated first

    @abc.abstractmethod
    def evaluate(self, context: PolicyContext) -> PolicyResult:
        ...

    def enable(self) -> None:
        self._enabled = True

    def disable(self) -> None:
        self._enabled = False

    @property
    def enabled(self) -> bool:
        return self._enabled


# ---------------------------------------------------------------------------
# Budget Policy
# ---------------------------------------------------------------------------

@dataclass
class BudgetAlert:
    """Alert threshold for budget monitoring."""
    percentage: float  # e.g. 0.8 = 80%
    message: str = ""
    callback: Optional[Callable[[str, float], None]] = None


class BudgetPolicy(BasePolicy):
    """Enforces token and cost budgets per agent or session."""

    def __init__(
        self,
        max_tokens: Optional[int] = None,
        max_cost_usd: Optional[float] = None,
        max_requests: Optional[int] = None,
        alert_thresholds: Optional[List[BudgetAlert]] = None,
        name: str = "budget",
    ) -> None:
        super().__init__(PolicyType.BUDGET, name)
        self.max_tokens = max_tokens
        self.max_cost_usd = max_cost_usd
        self.max_requests = max_requests
        self.alert_thresholds = alert_thresholds or [
            BudgetAlert(0.5, "50% budget consumed"),
            BudgetAlert(0.8, "80% budget consumed"),
            BudgetAlert(0.95, "95% budget consumed - critical"),
        ]
        self._agent_usage: Dict[str, Dict[str, float]] = defaultdict(lambda: {
            "tokens": 0.0, "cost": 0.0, "requests": 0.0,
        })
        self._triggered_alerts: Set[str] = set()

    def evaluate(self, context: PolicyContext) -> PolicyResult:
        start = time.monotonic()
        agent_id = context.agent_id
        usage = self._agent_usage[agent_id]

        # Update cumulative usage
        usage["tokens"] += context.tokens_used
        usage["cost"] += context.cost_usd
        usage["requests"] += 1

        # Check limits
        if self.max_tokens and usage["tokens"] > self.max_tokens:
            return PolicyResult(
                policy_type=PolicyType.BUDGET,
                decision=PolicyDecision.DENY,
                reason=f"Token budget exceeded: {usage['tokens']:.0f}/{self.max_tokens}",
                details={"tokens_used": usage["tokens"], "limit": self.max_tokens},
                duration_ms=(time.monotonic() - start) * 1000,
            )

        if self.max_cost_usd and usage["cost"] > self.max_cost_usd:
            return PolicyResult(
                policy_type=PolicyType.BUDGET,
                decision=PolicyDecision.DENY,
                reason=f"Cost budget exceeded: ${usage['cost']:.4f}/${self.max_cost_usd:.4f}",
                details={"cost_used": usage["cost"], "limit": self.max_cost_usd},
                duration_ms=(time.monotonic() - start) * 1000,
            )

        if self.max_requests and usage["requests"] > self.max_requests:
            return PolicyResult(
                policy_type=PolicyType.BUDGET,
                decision=PolicyDecision.DENY,
                reason=f"Request limit exceeded: {usage['requests']:.0f}/{self.max_requests}",
                details={"requests": usage["requests"], "limit": self.max_requests},
                duration_ms=(time.monotonic() - start) * 1000,
            )

        # Check alert thresholds
        self._check_alerts(agent_id, usage)

        return PolicyResult(
            policy_type=PolicyType.BUDGET,
            decision=PolicyDecision.ALLOW,
            details={"current_usage": dict(usage)},
            duration_ms=(time.monotonic() - start) * 1000,
        )

    def _check_alerts(self, agent_id: str, usage: Dict[str, float]) -> None:
        limits = {
            "tokens": self.max_tokens,
            "cost": self.max_cost_usd,
            "requests": self.max_requests,
        }
        for alert in sorted(self.alert_thresholds, key=lambda a: a.percentage):
            for metric, limit in limits.items():
                if limit is None:
                    continue
                ratio = usage[metric] / limit
                alert_key = f"{agent_id}:{metric}:{alert.percentage}"
                if ratio >= alert.percentage and alert_key not in self._triggered_alerts:
                    self._triggered_alerts.add(alert_key)
                    msg = f"Budget alert [{agent_id}]: {alert.message} ({metric}: {ratio:.1%})"
                    logger.warning(msg)
                    if alert.callback:
                        try:
                            alert.callback(agent_id, ratio)
                        except Exception:
                            logger.exception("Budget alert callback failed")

    def get_usage(self, agent_id: str) -> Dict[str, float]:
        return dict(self._agent_usage.get(agent_id, {}))

    def reset_usage(self, agent_id: Optional[str] = None) -> None:
        if agent_id:
            self._agent_usage.pop(agent_id, None)
        else:
            self._agent_usage.clear()
        self._triggered_alerts.clear()

    def get_remaining(self, agent_id: str) -> Dict[str, Optional[float]]:
        usage = self._agent_usage.get(agent_id, {})
        return {
            "tokens": (self.max_tokens - usage["tokens"]) if self.max_tokens else None,
            "cost": (self.max_cost_usd - usage["cost"]) if self.max_cost_usd else None,
            "requests": (self.max_requests - usage["requests"]) if self.max_requests else None,
        }


# ---------------------------------------------------------------------------
# Timeout Policy
# ---------------------------------------------------------------------------

class TimeoutPolicy(BasePolicy):
    """Enforces execution time limits per agent or request."""

    def __init__(
        self,
        max_seconds: float = 30.0,
        warning_threshold: float = 0.8,
        hard_kill: bool = True,
        per_request_timeout: Optional[float] = None,
        name: str = "timeout",
    ) -> None:
        super().__init__(PolicyType.TIMEOUT, name)
        self.max_seconds = max_seconds
        self.warning_threshold = warning_threshold
        self.hard_kill = hard_kill
        self.per_request_timeout = per_request_timeout
        self._start_times: Dict[str, float] = {}
        self._warnings_fired: Set[str] = set()

    def start_timer(self, agent_id: str, request_id: Optional[str] = None) -> None:
        key = f"{agent_id}:{request_id}" if request_id else agent_id
        self._start_times[key] = time.monotonic()

    def stop_timer(self, agent_id: str, request_id: Optional[str] = None) -> float:
        key = f"{agent_id}:{request_id}" if request_id else agent_id
        start = self._start_times.pop(key, None)
        if start is not None:
            return time.monotonic() - start
        return 0.0

    def evaluate(self, context: PolicyContext) -> PolicyResult:
        start = time.monotonic()
        elapsed = context.elapsed_seconds

        timeout = self.per_request_timeout or self.max_seconds

        if elapsed >= timeout:
            return PolicyResult(
                policy_type=PolicyType.TIMEOUT,
                decision=PolicyDecision.DENY,
                reason=f"Timeout exceeded: {elapsed:.2f}s/{timeout:.2f}s",
                details={"elapsed": elapsed, "timeout": timeout},
                duration_ms=(time.monotonic() - start) * 1000,
            )

        # Warning check
        warning_time = timeout * self.warning_threshold
        if elapsed >= warning_time:
            warn_key = f"{context.agent_id}:warned"
            if warn_key not in self._warnings_fired:
                self._warnings_fired.add(warn_key)
                logger.warning(
                    "Timeout warning for %s: %.2fs/%.2fs",
                    context.agent_id, elapsed, timeout,
                )

        remaining = timeout - elapsed
        return PolicyResult(
            policy_type=PolicyType.TIMEOUT,
            decision=PolicyDecision.ALLOW,
            details={"elapsed": elapsed, "remaining": remaining, "timeout": timeout},
            duration_ms=(time.monotonic() - start) * 1000,
        )

    def reset(self, agent_id: Optional[str] = None) -> None:
        if agent_id:
            keys_to_remove = [k for k in self._start_times if k.startswith(agent_id)]
            for k in keys_to_remove:
                self._start_times.pop(k)
            self._warnings_fired = {w for w in self._warnings_fired if not w.startswith(agent_id)}
        else:
            self._start_times.clear()
            self._warnings_fired.clear()


# ---------------------------------------------------------------------------
# Retry Policy
# ---------------------------------------------------------------------------

class RetryPolicy(BasePolicy):
    """Manages retries with configurable backoff strategies."""

    def __init__(
        self,
        max_retries: int = 3,
        backoff_strategy: BackoffStrategy = BackoffStrategy.EXPONENTIAL,
        backoff_factor: float = 2.0,
        base_delay: float = 1.0,
        max_delay: float = 60.0,
        retryable_errors: Optional[Set[str]] = None,
        name: str = "retry",
    ) -> None:
        super().__init__(PolicyType.RETRY, name)
        self.max_retries = max_retries
        self.backoff_strategy = backoff_strategy
        self.backoff_factor = backoff_factor
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.retryable_errors = retryable_errors or {
            "timeout", "rate_limit", "server_error", "connection_error",
            "temporary_failure", "503", "429", "500", "502",
        }
        self._retry_counts: Dict[str, int] = defaultdict(int)
        self._retry_history: Dict[str, List[float]] = defaultdict(list)

    def calculate_delay(self, retry_count: int) -> float:
        """Calculate the delay before the next retry attempt."""
        if retry_count <= 0:
            return 0.0

        if self.backoff_strategy == BackoffStrategy.FIXED:
            delay = self.base_delay
        elif self.backoff_strategy == BackoffStrategy.LINEAR:
            delay = self.base_delay * retry_count
        elif self.backoff_strategy == BackoffStrategy.EXPONENTIAL:
            delay = self.base_delay * (self.backoff_factor ** (retry_count - 1))
        elif self.backoff_strategy == BackoffStrategy.EXPONENTIAL_JITTER:
            base = self.base_delay * (self.backoff_factor ** (retry_count - 1))
            jitter = random.uniform(0, base * 0.5)
            delay = base + jitter
        else:
            delay = self.base_delay

        return min(delay, self.max_delay)

    def evaluate(self, context: PolicyContext) -> PolicyResult:
        start = time.monotonic()
        agent_id = context.agent_id
        retry_count = context.retry_count or self._retry_counts[agent_id]

        if retry_count >= self.max_retries:
            self._retry_counts[agent_id] = 0
            return PolicyResult(
                policy_type=PolicyType.RETRY,
                decision=PolicyDecision.DENY,
                reason=f"Max retries ({self.max_retries}) exhausted for {agent_id}",
                details={"retry_count": retry_count, "max_retries": self.max_retries},
                duration_ms=(time.monotonic() - start) * 1000,
            )

        delay = self.calculate_delay(retry_count + 1)
        self._retry_history[agent_id].append(delay)

        return PolicyResult(
            policy_type=PolicyType.RETRY,
            decision=PolicyDecision.RETRY,
            retry_after_seconds=delay,
            reason=f"Retry {retry_count + 1}/{self.max_retries} with {delay:.2f}s delay",
            details={
                "retry_count": retry_count + 1,
                "max_retries": self.max_retries,
                "backoff_strategy": self.backoff_strategy.value,
                "delay": delay,
            },
            duration_ms=(time.monotonic() - start) * 1000,
        )

    def is_retryable(self, error_type: str) -> bool:
        return error_type.lower() in self.retryable_errors

    def record_attempt(self, agent_id: str) -> int:
        self._retry_counts[agent_id] += 1
        return self._retry_counts[agent_id]

    def reset_retries(self, agent_id: str) -> None:
        self._retry_counts[agent_id] = 0

    def get_retry_history(self, agent_id: str) -> List[float]:
        return list(self._retry_history.get(agent_id, []))


# ---------------------------------------------------------------------------
# Rate Limit Policy
# ---------------------------------------------------------------------------

class RateLimitPolicy(BasePolicy):
    """Enforces request rate limits using a sliding window algorithm."""

    def __init__(
        self,
        max_requests: int = 60,
        window_seconds: float = 60.0,
        burst_size: Optional[int] = None,
        per_agent: bool = False,
        name: str = "rate_limit",
    ) -> None:
        super().__init__(PolicyType.RATE_LIMIT, name)
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.burst_size = burst_size or max_requests
        self.per_agent = per_agent
        self._windows: Dict[str, Deque[float]] = defaultdict(collections.deque)
        self._burst_tokens: Dict[str, float] = {}
        self._last_refill: Dict[str, float] = {}

    def _clean_window(self, key: str, now: float) -> None:
        window = self._windows[key]
        cutoff = now - self.window_seconds
        while window and window[0] < cutoff:
            window.popleft()

    def _get_key(self, agent_id: str) -> str:
        return agent_id if self.per_agent else "__global__"

    def evaluate(self, context: PolicyContext) -> PolicyResult:
        start = time.monotonic()
        now = time.time()
        key = self._get_key(context.agent_id)

        self._clean_window(key, now)
        current_count = len(self._windows[key])

        if current_count >= self.max_requests:
            oldest = self._windows[key][0] if self._windows[key] else now
            wait_time = self.window_seconds - (now - oldest)
            return PolicyResult(
                policy_type=PolicyType.RATE_LIMIT,
                decision=PolicyDecision.THROTTLE,
                retry_after_seconds=max(wait_time, 0.1),
                reason=f"Rate limit reached: {current_count}/{self.max_requests} in {self.window_seconds}s",
                details={"current": current_count, "limit": self.max_requests, "window": self.window_seconds},
                duration_ms=(time.monotonic() - start) * 1000,
            )

        # Record this request
        self._windows[key].append(now)

        # Check burst
        recent_cutoff = now - 1.0
        burst_count = sum(1 for t in self._windows[key] if t >= recent_cutoff)
        if burst_count > self.burst_size:
            return PolicyResult(
                policy_type=PolicyType.RATE_LIMIT,
                decision=PolicyDecision.THROTTLE,
                retry_after_seconds=1.0,
                reason=f"Burst limit exceeded: {burst_count}/{self.burst_size} per second",
                details={"burst_count": burst_count, "burst_size": self.burst_size},
                duration_ms=(time.monotonic() - start) * 1000,
            )

        return PolicyResult(
            policy_type=PolicyType.RATE_LIMIT,
            decision=PolicyDecision.ALLOW,
            details={"current": len(self._windows[key]), "limit": self.max_requests},
            duration_ms=(time.monotonic() - start) * 1000,
        )

    def get_current_rate(self, agent_id: str = "__global__") -> int:
        now = time.time()
        self._clean_window(agent_id, now)
        return len(self._windows[agent_id])

    def reset(self, agent_id: Optional[str] = None) -> None:
        if agent_id:
            key = self._get_key(agent_id)
            self._windows.pop(key, None)
        else:
            self._windows.clear()


# ---------------------------------------------------------------------------
# Circuit Breaker (used by Fallback Policy)
# ---------------------------------------------------------------------------

class CircuitBreaker:
    """Circuit breaker pattern for detecting cascading failures."""

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: float = 30.0,
        half_open_max: int = 3,
    ) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.half_open_max = half_open_max
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time = 0.0
        self._half_open_attempts = 0

    @property
    def state(self) -> CircuitState:
        if self._state == CircuitState.OPEN:
            if time.time() - self._last_failure_time >= self.recovery_timeout:
                self._state = CircuitState.HALF_OPEN
                self._half_open_attempts = 0
        return self._state

    def record_success(self) -> None:
        if self._state == CircuitState.HALF_OPEN:
            self._success_count += 1
            if self._success_count >= self.half_open_max:
                self._state = CircuitState.CLOSED
                self._failure_count = 0
                self._success_count = 0
                logger.info("Circuit breaker: CLOSED (recovered)")
        elif self._state == CircuitState.CLOSED:
            self._failure_count = max(0, self._failure_count - 1)

    def record_failure(self) -> None:
        self._failure_count += 1
        self._last_failure_time = time.time()
        if self._state == CircuitState.HALF_OPEN:
            self._state = CircuitState.OPEN
            logger.warning("Circuit breaker: OPEN (failed during half-open)")
        elif self._failure_count >= self.failure_threshold:
            self._state = CircuitState.OPEN
            logger.warning(
                "Circuit breaker: OPEN (%d consecutive failures)",
                self._failure_count,
            )

    def allow_request(self) -> bool:
        state = self.state
        if state == CircuitState.CLOSED:
            return True
        if state == CircuitState.HALF_OPEN:
            self._half_open_attempts += 1
            return self._half_open_attempts <= self.half_open_max
        return False

    def reset(self) -> None:
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._half_open_attempts = 0


# ---------------------------------------------------------------------------
# Fallback Policy
# ---------------------------------------------------------------------------

@dataclass
class FallbackAction:
    """Definition of a fallback action."""
    name: str
    action_type: str  # "retry", "alternate_model", "cached_response", "degraded", "abort"
    parameters: Dict[str, Any] = field(default_factory=dict)
    priority: int = 0  # Higher = tried first


class FallbackPolicy(BasePolicy):
    """Manages fallback strategies when primary execution fails."""

    def __init__(
        self,
        actions: Optional[List[FallbackAction]] = None,
        circuit_breaker: Optional[CircuitBreaker] = None,
        name: str = "fallback",
    ) -> None:
        super().__init__(PolicyType.FALLBACK, name)
        self._actions = sorted(actions or [], key=lambda a: -a.priority)
        self._circuit_breaker = circuit_breaker or CircuitBreaker()
        self._current_action_index: Dict[str, int] = defaultdict(int)
        self._action_history: Dict[str, List[str]] = defaultdict(list)

    def add_action(self, action: FallbackAction) -> None:
        self._actions.append(action)
        self._actions.sort(key=lambda a: -a.priority)

    def remove_action(self, name: str) -> bool:
        before = len(self._actions)
        self._actions = [a for a in self._actions if a.name != name]
        return len(self._actions) < before

    def record_success(self, agent_id: str) -> None:
        self._circuit_breaker.record_success()
        self._current_action_index[agent_id] = 0

    def record_failure(self, agent_id: str) -> None:
        self._circuit_breaker.record_failure()
        self._current_action_index[agent_id] += 1

    def evaluate(self, context: PolicyContext) -> PolicyResult:
        start = time.monotonic()

        if not self._circuit_breaker.allow_request():
            return PolicyResult(
                policy_type=PolicyType.FALLBACK,
                decision=PolicyDecision.CIRCUIT_BREAK,
                reason="Circuit breaker is OPEN; requests rejected",
                details={"circuit_state": self._circuit_breaker.state.value},
                duration_ms=(time.monotonic() - start) * 1000,
            )

        idx = self._current_action_index[context.agent_id]
        if idx >= len(self._actions):
            return PolicyResult(
                policy_type=PolicyType.FALLBACK,
                decision=PolicyDecision.DENY,
                reason="No more fallback actions available",
                details={"attempted": idx, "total_actions": len(self._actions)},
                duration_ms=(time.monotonic() - start) * 1000,
            )

        action = self._actions[idx]
        self._action_history[context.agent_id].append(action.name)

        return PolicyResult(
            policy_type=PolicyType.FALLBACK,
            decision=PolicyDecision.FALLBACK,
            fallback_action=action.name,
            reason=f"Fallback action: {action.name} ({action.action_type})",
            details={
                "action_name": action.name,
                "action_type": action.action_type,
                "parameters": action.parameters,
            },
            duration_ms=(time.monotonic() - start) * 1000,
        )

    def get_action_history(self, agent_id: str) -> List[str]:
        return list(self._action_history.get(agent_id, []))

    def reset(self, agent_id: Optional[str] = None) -> None:
        if agent_id:
            self._current_action_index.pop(agent_id, None)
            self._action_history.pop(agent_id, None)
        else:
            self._current_action_index.clear()
            self._action_history.clear()
            self._circuit_breaker.reset()


# ---------------------------------------------------------------------------
# Policy Engine
# ---------------------------------------------------------------------------

class PolicyEngine:
    """Evaluates multiple policies against a request context."""

    def __init__(self, stop_on_deny: bool = True) -> None:
        self._policies: List[BasePolicy] = []
        self._stop_on_deny = stop_on_deny
        self._total_evaluations = 0
        self._total_denials = 0
        logger.info("PolicyEngine initialized (stop_on_deny=%s)", stop_on_deny)

    def add(self, policy: BasePolicy) -> None:
        self._policies.append(policy)
        self._policies.sort(key=lambda p: -p._priority)
        logger.debug("Added policy: %s", policy.name)

    def remove(self, name: str) -> bool:
        before = len(self._policies)
        self._policies = [p for p in self._policies if p.name != name]
        return len(self._policies) < before

    def enable(self, name: str) -> None:
        for p in self._policies:
            if p.name == name:
                p.enable()

    def disable(self, name: str) -> None:
        for p in self._policies:
            if p.name == name:
                p.disable()

    def evaluate(self, context: PolicyContext) -> PolicyEvaluation:
        start = time.monotonic()
        evaluation = PolicyEvaluation()

        for policy in self._policies:
            if not policy.enabled:
                continue
            try:
                result = policy.evaluate(context)
                evaluation.add_result(result)
                if self._stop_on_deny and result.decision in (
                    PolicyDecision.DENY,
                    PolicyDecision.CIRCUIT_BREAK,
                ):
                    break
            except Exception as exc:
                logger.exception("Policy %s raised exception: %s", policy.name, exc)

        evaluation.total_duration_ms = (time.monotonic() - start) * 1000
        self._total_evaluations += 1
        if not evaluation.allowed:
            self._total_denials += 1

        return evaluation

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "total_evaluations": self._total_evaluations,
            "total_denials": self._total_denials,
            "denial_rate": (
                self._total_denials / self._total_evaluations
                if self._total_evaluations > 0 else 0.0
            ),
            "active_policies": sum(1 for p in self._policies if p.enabled),
            "total_policies": len(self._policies),
        }

    def reset_stats(self) -> None:
        self._total_evaluations = 0
        self._total_denials = 0


# ---------------------------------------------------------------------------
# Convenience factory
# ---------------------------------------------------------------------------

def create_default_policies() -> PolicyEngine:
    """Create a PolicyEngine with sensible default policies."""
    engine = PolicyEngine()
    engine.add(BudgetPolicy(max_tokens=100_000, max_cost_usd=10.0))
    engine.add(TimeoutPolicy(max_seconds=60.0))
    engine.add(RetryPolicy(max_retries=3, backoff_strategy=BackoffStrategy.EXPONENTIAL))
    engine.add(RateLimitPolicy(max_requests=60, window_seconds=60.0))
    engine.add(FallbackPolicy(actions=[
        FallbackAction(name="retry_same", action_type="retry", priority=3),
        FallbackAction(name="degraded_mode", action_type="degraded", priority=2),
        FallbackAction(name="abort", action_type="abort", priority=1),
    ]))
    return engine
