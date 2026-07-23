"""Circuit breaker policy for the loop module of the Multi-Agent Engineering System.

Provides CircuitBreakerPolicy with CLOSED/OPEN/HALF_OPEN states,
failure threshold tracking, recovery timeout, and configurable
fallback behavior. Integrates with the loop engine as a policy hook.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class CircuitState(Enum):
    """States of the circuit breaker."""
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitEvent(Enum):
    """Events that affect circuit breaker state."""
    SUCCESS = "success"
    FAILURE = "failure"
    TIMEOUT = "timeout"
    REJECTED = "rejected"
    STATE_CHANGE = "state_change"
    RESET = "reset"


@dataclass
class CircuitTransition:
    """Record of a circuit breaker state transition."""
    transition_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    from_state: CircuitState = CircuitState.CLOSED
    to_state: CircuitState = CircuitState.CLOSED
    timestamp: datetime = field(default_factory=datetime.utcnow)
    reason: str = ""
    failure_count: int = 0
    success_count: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "transition_id": self.transition_id,
            "from_state": self.from_state.value,
            "to_state": self.to_state.value,
            "timestamp": self.timestamp.isoformat(),
            "reason": self.reason,
            "failure_count": self.failure_count,
            "success_count": self.success_count,
        }


@dataclass
class CircuitMetrics:
    """Metrics collected by the circuit breaker."""
    total_requests: int = 0
    successful_requests: int = 0
    failed_requests: int = 0
    rejected_requests: int = 0
    total_failures: int = 0
    total_successes: int = 0
    consecutive_failures: int = 0
    consecutive_successes: int = 0
    avg_response_time_ms: float = 0.0
    last_failure_time: Optional[datetime] = None
    last_success_time: Optional[datetime] = None
    state_changes: int = 0
    response_times: deque = field(default_factory=lambda: deque(maxlen=100))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_requests": self.total_requests,
            "successful_requests": self.successful_requests,
            "failed_requests": self.failed_requests,
            "rejected_requests": self.rejected_requests,
            "total_failures": self.total_failures,
            "total_successes": self.total_successes,
            "consecutive_failures": self.consecutive_failures,
            "consecutive_successes": self.consecutive_successes,
            "avg_response_time_ms": round(self.avg_response_time_ms, 2),
            "state_changes": self.state_changes,
            "success_rate": round(
                self.successful_requests / max(self.total_requests, 1) * 100, 2
            ),
        }


class CircuitBreakerError(Exception):
    """Raised when circuit breaker rejects a request."""
    pass


class CircuitBreakerOpenError(CircuitBreakerError):
    """Raised when circuit is in OPEN state."""
    pass


class CircuitBreakerPolicy:
    """Circuit breaker policy for fault tolerance in loops.

    Manages request flow through CLOSED, OPEN, and HALF_OPEN states.
    In CLOSED state, requests pass through and failures are counted.
    When failures exceed the threshold, the circuit opens and rejects
    requests. After a recovery timeout, it enters HALF_OPEN where a
    limited number of test requests determine if the circuit closes
    or reopens.

    Usage::

        cb = CircuitBreakerPolicy(
            failure_threshold=5,
            recovery_timeout=30.0,
            half_open_max_calls=3,
        )
        engine = LoopEngine(policies=[cb])
    """

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: float = 30.0,
        half_open_max_calls: int = 3,
        success_threshold: int = 2,
        call_timeout: float = 10.0,
        expected_exceptions: Optional[List[type]] = None,
        on_state_change: Optional[Callable[[CircuitState, CircuitState], None]] = None,
        fallback_fn: Optional[Callable[..., Any]] = None,
        window_size: int = 10,
    ) -> None:
        self._failure_threshold = failure_threshold
        self._recovery_timeout = recovery_timeout
        self._half_open_max_calls = half_open_max_calls
        self._success_threshold = success_threshold
        self._call_timeout = call_timeout
        self._expected_exceptions = expected_exceptions or [Exception]
        self._on_state_change = on_state_change
        self._fallback_fn = fallback_fn
        self._window_size = window_size

        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._half_open_calls = 0
        self._last_failure_time: Optional[float] = None
        self._last_state_change_time = time.time()
        self._metrics = CircuitMetrics()
        self._transitions: List[CircuitTransition] = []
        self._recent_outcomes: deque = deque(maxlen=window_size)

    @property
    def state(self) -> CircuitState:
        if self._state == CircuitState.OPEN:
            elapsed = time.time() - self._last_state_change_time
            if elapsed >= self._recovery_timeout:
                self._transition_to(CircuitState.HALF_OPEN, "Recovery timeout elapsed")
        return self._state

    @property
    def metrics(self) -> CircuitMetrics:
        return self._metrics

    @property
    def failure_count(self) -> int:
        return self._failure_count

    def _transition_to(self, new_state: CircuitState, reason: str = "") -> None:
        old_state = self._state
        if old_state == new_state:
            return

        transition = CircuitTransition(
            from_state=old_state,
            to_state=new_state,
            reason=reason,
            failure_count=self._failure_count,
            success_count=self._success_count,
        )
        self._transitions.append(transition)
        self._state = new_state
        self._last_state_change_time = time.time()
        self._metrics.state_changes += 1

        logger.info(
            "Circuit breaker: %s -> %s (reason: %s, failures=%d)",
            old_state.value, new_state.value, reason, self._failure_count,
        )

        if self._on_state_change:
            try:
                self._on_state_change(old_state, new_state)
            except Exception as e:
                logger.error("State change callback error: %s", e)

    def record_success(self, response_time_ms: float = 0.0) -> None:
        """Record a successful call."""
        self._metrics.total_requests += 1
        self._metrics.successful_requests += 1
        self._metrics.total_successes += 1
        self._metrics.consecutive_successes += 1
        self._metrics.consecutive_failures = 0
        self._metrics.last_success_time = datetime.utcnow()
        self._metrics.response_times.append(response_time_ms)
        if self._metrics.response_times:
            self._metrics.avg_response_time_ms = (
                sum(self._metrics.response_times) / len(self._metrics.response_times)
            )
        self._recent_outcomes.append(True)

        if self._state == CircuitState.HALF_OPEN:
            self._success_count += 1
            if self._success_count >= self._success_threshold:
                self._failure_count = 0
                self._success_count = 0
                self._transition_to(CircuitState.CLOSED, "Half-open success threshold met")
        elif self._state == CircuitState.CLOSED:
            self._failure_count = 0

    def record_failure(self, error: Optional[Exception] = None) -> None:
        """Record a failed call."""
        self._metrics.total_requests += 1
        self._metrics.failed_requests += 1
        self._metrics.total_failures += 1
        self._metrics.consecutive_failures += 1
        self._metrics.consecutive_successes = 0
        self._metrics.last_failure_time = datetime.utcnow()
        self._recent_outcomes.append(False)
        self._failure_count += 1
        self._last_failure_time = time.time()

        if self._state == CircuitState.HALF_OPEN:
            self._transition_to(CircuitState.OPEN, f"Half-open failure: {error}")
        elif self._state == CircuitState.CLOSED:
            if self._failure_count >= self._failure_threshold:
                self._transition_to(CircuitState.OPEN, f"Failure threshold reached ({self._failure_count})")

    def record_rejection(self) -> None:
        """Record a rejected request."""
        self._metrics.rejected_requests += 1

    def allow_request(self) -> bool:
        """Check if a request is allowed through the circuit breaker.

        Returns:
            True if the request should proceed, False if it should be rejected.
        """
        current_state = self.state  # This checks recovery timeout

        if current_state == CircuitState.CLOSED:
            return True

        if current_state == CircuitState.OPEN:
            self.record_rejection()
            return False

        if current_state == CircuitState.HALF_OPEN:
            if self._half_open_calls < self._half_open_max_calls:
                self._half_open_calls += 1
                return True
            self.record_rejection()
            return False

        return False

    async def execute(
        self,
        func: Callable[..., Any],
        *args: Any,
        fallback: Optional[Callable[..., Any]] = None,
        **kwargs: Any,
    ) -> Any:
        """Execute a function through the circuit breaker.

        Args:
            func: The function to execute.
            *args: Positional arguments.
            fallback: Optional fallback function if circuit is open.
            **kwargs: Keyword arguments.

        Returns:
            The function result, or fallback result if circuit is open.

        Raises:
            CircuitBreakerOpenError: If circuit is open and no fallback.
        """
        if not self.allow_request():
            if fallback:
                return await fallback(*args, **kwargs) if asyncio.iscoroutinefunction(fallback) else fallback(*args, **kwargs)
            raise CircuitBreakerOpenError(
                f"Circuit breaker is {self._state.value}. "
                f"Failures: {self._failure_count}/{self._failure_threshold}"
            )

        start_time = time.time()
        try:
            if asyncio.iscoroutinefunction(func):
                result = await asyncio.wait_for(
                    func(*args, **kwargs),
                    timeout=self._call_timeout,
                )
            elif asyncio.iscoroutinefunction(lambda: func(*args, **kwargs)):
                result = await func(*args, **kwargs)
            else:
                loop = asyncio.get_event_loop()
                result = await asyncio.wait_for(
                    loop.run_in_executor(None, lambda: func(*args, **kwargs)),
                    timeout=self._call_timeout,
                )

            elapsed_ms = (time.time() - start_time) * 1000
            self.record_success(elapsed_ms)
            return result

        except asyncio.TimeoutError:
            self.record_failure(TimeoutError("Call timed out"))
            if fallback:
                return await fallback(*args, **kwargs) if asyncio.iscoroutinefunction(fallback) else fallback(*args, **kwargs)
            raise CircuitBreakerOpenError("Call timed out and circuit breaker recorded failure")
        except Exception as e:
            is_expected = any(isinstance(e, exc_type) for exc_type in self._expected_exceptions)
            if is_expected:
                self.record_failure(e)
            else:
                self.record_success((time.time() - start_time) * 1000)
            raise

    def reset(self) -> None:
        """Reset the circuit breaker to CLOSED state."""
        self._transition_to(CircuitState.CLOSED, "Manual reset")
        self._failure_count = 0
        self._success_count = 0
        self._half_open_calls = 0

    def force_open(self) -> None:
        """Force the circuit to OPEN state."""
        self._transition_to(CircuitState.OPEN, "Manual force open")

    def get_failure_rate(self) -> float:
        """Get the current failure rate over the window."""
        if not self._recent_outcomes:
            return 0.0
        failures = sum(1 for o in self._recent_outcomes if not o)
        return failures / len(self._recent_outcomes)

    def get_transitions(self, limit: int = 50) -> List[CircuitTransition]:
        """Get recent state transitions."""
        return self._transitions[-limit:]

    def get_transition_dicts(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Get transitions as dictionaries."""
        return [t.to_dict() for t in self.get_transitions(limit)]

    def get_status(self) -> Dict[str, Any]:
        """Get full circuit breaker status."""
        current_state = self.state  # Triggers recovery check
        return {
            "state": current_state.value,
            "failure_count": self._failure_count,
            "failure_threshold": self._failure_threshold,
            "recovery_timeout": self._recovery_timeout,
            "last_state_change": datetime.fromtimestamp(
                self._last_state_change_time
            ).isoformat(),
            "time_in_state": round(time.time() - self._last_state_change_time, 2),
            "failure_rate": round(self.get_failure_rate() * 100, 2),
            "metrics": self._metrics.to_dict(),
            "transitions_count": len(self._transitions),
        }

    def get_summary(self) -> Dict[str, Any]:
        """Get a summary of the circuit breaker."""
        return {
            "state": self.state.value,
            "failure_count": self._failure_count,
            "failure_rate": round(self.get_failure_rate() * 100, 2),
            "total_requests": self._metrics.total_requests,
            "success_rate": round(
                self._metrics.successful_requests /
                max(self._metrics.total_requests, 1) * 100, 2
            ),
            "state_changes": self._metrics.state_changes,
        }

    def to_dict(self) -> Dict[str, Any]:
        """Serialize circuit breaker state."""
        return {
            "config": {
                "failure_threshold": self._failure_threshold,
                "recovery_timeout": self._recovery_timeout,
                "half_open_max_calls": self._half_open_max_calls,
                "success_threshold": self._success_threshold,
            },
            "state": self.get_status(),
            "recent_transitions": self.get_transition_dicts(10),
        }

    def __repr__(self) -> str:
        return (
            f"CircuitBreakerPolicy(state={self.state.value}, "
            f"failures={self._failure_count}/{self._failure_threshold})"
        )


class MultiEndpointCircuitBreaker:
    """Circuit breakers for multiple endpoints/services."""

    def __init__(self, **kwargs: Any) -> None:
        self._breakers: Dict[str, CircuitBreakerPolicy] = {}
        self._default_kwargs = kwargs

    def get_breaker(self, endpoint: str) -> CircuitBreakerPolicy:
        """Get or create a circuit breaker for an endpoint."""
        if endpoint not in self._breakers:
            self._breakers[endpoint] = CircuitBreakerPolicy(
                **self._default_kwargs
            )
        return self._breakers[endpoint]

    def allow_request(self, endpoint: str) -> bool:
        return self.get_breaker(endpoint).allow_request()

    def record_success(self, endpoint: str, response_time_ms: float = 0.0) -> None:
        self.get_breaker(endpoint).record_success(response_time_ms)

    def record_failure(self, endpoint: str, error: Optional[Exception] = None) -> None:
        self.get_breaker(endpoint).record_failure(error)

    def get_all_status(self) -> Dict[str, Dict[str, Any]]:
        return {
            endpoint: breaker.get_status()
            for endpoint, breaker in self._breakers.items()
        }

    def reset_all(self) -> None:
        for breaker in self._breakers.values():
            breaker.reset()

    def reset_endpoint(self, endpoint: str) -> bool:
        if endpoint in self._breakers:
            self._breakers[endpoint].reset()
            return True
        return False
