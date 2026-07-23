"""Retry policy with backoff for the loop module of the Multi-Agent Engineering System.

Provides RetryPolicy with exponential backoff, jitter, max retries,
retry-aware state management, and configurable retry strategies.
Integrates with the loop engine as a policy hook.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple, Type

logger = logging.getLogger(__name__)


class BackoffStrategy(Enum):
    """Backoff strategies for retries."""
    FIXED = "fixed"
    LINEAR = "linear"
    EXPONENTIAL = "exponential"
    EXPONENTIAL_WITH_JITTER = "exponential_with_jitter"


class RetryDecision(Enum):
    """Decision made by the retry policy."""
    RETRY = "retry"
    ABORT = "abort"
    SKIP = "skip"
    FALLBACK = "fallback"


class RetryTrigger(Enum):
    """What triggered the retry."""
    EXCEPTION = "exception"
    TIMEOUT = "timeout"
    RATE_LIMIT = "rate_limit"
    CUSTOM = "custom"


@dataclass
class RetryAttempt:
    """Record of a single retry attempt."""
    attempt_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    iteration: int = 0
    attempt_number: int = 0
    trigger: RetryTrigger = RetryTrigger.EXCEPTION
    error: Optional[str] = None
    error_type: Optional[str] = None
    delay_seconds: float = 0.0
    timestamp: datetime = field(default_factory=datetime.utcnow)
    state_snapshot: Optional[Dict[str, Any]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "attempt_id": self.attempt_id,
            "iteration": self.iteration,
            "attempt_number": self.attempt_number,
            "trigger": self.trigger.value,
            "error": self.error,
            "error_type": self.error_type,
            "delay_seconds": round(self.delay_seconds, 4),
            "timestamp": self.timestamp.isoformat(),
            "metadata": self.metadata,
        }


@dataclass
class RetryStats:
    """Statistics about retry behavior."""
    total_retries: int = 0
    successful_retries: int = 0
    failed_retries: int = 0
    total_delay_seconds: float = 0.0
    avg_delay_seconds: float = 0.0
    max_delay_seconds: float = 0.0
    retries_by_error: Dict[str, int] = field(default_factory=dict)
    retries_by_iteration: Dict[int, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_retries": self.total_retries,
            "successful_retries": self.successful_retries,
            "failed_retries": self.failed_retries,
            "total_delay_seconds": round(self.total_delay_seconds, 4),
            "avg_delay_seconds": round(self.avg_delay_seconds, 4),
            "max_delay_seconds": round(self.max_delay_seconds, 4),
            "retries_by_error": dict(self.retries_by_error),
        }


class RetryPolicy:
    """Retry policy with configurable backoff and jitter.

    Manages retry attempts for loop steps with exponential backoff,
    configurable jitter, max retry limits, and retry-aware state
    management. Integrates with the loop engine through policy hooks.

    Usage::

        policy = RetryPolicy(
            max_retries=3,
            backoff_strategy=BackoffStrategy.EXPONENTIAL_WITH_JITTER,
            base_delay=1.0,
            max_delay=30.0,
        )
        engine = LoopEngine(policies=[policy])
    """

    def __init__(
        self,
        max_retries: int = 3,
        backoff_strategy: BackoffStrategy = BackoffStrategy.EXPONENTIAL_WITH_JITTER,
        base_delay: float = 1.0,
        max_delay: float = 60.0,
        retryable_exceptions: Optional[List[Type[Exception]]] = None,
        non_retryable_exceptions: Optional[List[Type[Exception]]] = None,
        retryable_error_codes: Optional[List[str]] = None,
        jitter_range: Tuple[float, float] = (0.5, 1.5),
        on_retry_callback: Optional[Callable[[RetryAttempt], None]] = None,
        state_snapshot_fn: Optional[Callable[[], Dict[str, Any]]] = None,
        reset_on_success: bool = True,
    ) -> None:
        self._max_retries = max_retries
        self._backoff_strategy = backoff_strategy
        self._base_delay = base_delay
        self._max_delay = max_delay
        self._retryable_exceptions = retryable_exceptions or [Exception]
        self._non_retryable_exceptions = non_retryable_exceptions or []
        self._retryable_error_codes = retryable_error_codes or []
        self._jitter_range = jitter_range
        self._on_retry_callback = on_retry_callback
        self._state_snapshot_fn = state_snapshot_fn
        self._reset_on_success = reset_on_success

        self._attempts: List[RetryAttempt] = []
        self._current_consecutive_retries: int = 0
        self._total_retries: int = 0
        self._stats = RetryStats()
        self._per_iteration_retries: Dict[int, int] = {}

    @property
    def max_retries(self) -> int:
        return self._max_retries

    @property
    def stats(self) -> RetryStats:
        return self._stats

    @property
    def current_consecutive_retries(self) -> int:
        return self._current_consecutive_retries

    def _is_retryable(self, error: Exception, error_code: Optional[str] = None) -> bool:
        """Check if an error is retryable."""
        for non_retryable in self._non_retryable_exceptions:
            if isinstance(error, non_retryable):
                return False
        if error_code and self._retryable_error_codes:
            return error_code in self._retryable_error_codes
        for retryable in self._retryable_exceptions:
            if isinstance(error, retryable):
                return True
        return False

    def _calculate_delay(self, attempt: int) -> float:
        """Calculate delay for a given attempt number (0-indexed)."""
        if self._backoff_strategy == BackoffStrategy.FIXED:
            delay = self._base_delay
        elif self._backoff_strategy == BackoffStrategy.LINEAR:
            delay = self._base_delay * (attempt + 1)
        elif self._backoff_strategy == BackoffStrategy.EXPONENTIAL:
            delay = self._base_delay * (2 ** attempt)
        elif self._backoff_strategy == BackoffStrategy.EXPONENTIAL_WITH_JITTER:
            delay = self._base_delay * (2 ** attempt)
            jitter_min = delay * self._jitter_range[0]
            jitter_max = delay * self._jitter_range[1]
            delay = random.uniform(jitter_min, jitter_max)
        else:
            delay = self._base_delay

        return min(delay, self._max_delay)

    def _detect_trigger(self, error: Exception) -> RetryTrigger:
        """Detect the retry trigger from the error."""
        error_name = type(error).__name__.lower()
        if "timeout" in error_name:
            return RetryTrigger.TIMEOUT
        if "rate" in error_name or "429" in str(error):
            return RetryTrigger.RATE_LIMIT
        return RetryTrigger.EXCEPTION

    def should_retry(
        self,
        iteration: int,
        error: Exception,
        error_code: Optional[str] = None,
    ) -> RetryDecision:
        """Decide whether to retry based on the error and current state.

        Args:
            iteration: Current loop iteration.
            error: The exception that occurred.
            error_code: Optional error code for API errors.

        Returns:
            RetryDecision indicating what to do.
        """
        if not self._is_retryable(error, error_code):
            logger.debug("Error not retryable: %s", type(error).__name__)
            return RetryDecision.ABORT

        if self._current_consecutive_retries >= self._max_retries:
            logger.info("Max retries (%d) reached", self._max_retries)
            return RetryDecision.ABORT

        return RetryDecision.RETRY

    def record_attempt(
        self,
        iteration: int,
        error: Exception,
        error_code: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> RetryAttempt:
        """Record a retry attempt and calculate the delay.

        Args:
            iteration: Current loop iteration.
            error: The exception that occurred.
            error_code: Optional error code.
            metadata: Additional metadata.

        Returns:
            RetryAttempt with delay and metadata.
        """
        attempt_number = self._current_consecutive_retries
        delay = self._calculate_delay(attempt_number)
        trigger = self._detect_trigger(error)

        state_snapshot = None
        if self._state_snapshot_fn:
            try:
                state_snapshot = self._state_snapshot_fn()
            except Exception:
                pass

        attempt = RetryAttempt(
            iteration=iteration,
            attempt_number=attempt_number,
            trigger=trigger,
            error=str(error),
            error_type=type(error).__name__,
            delay_seconds=delay,
            state_snapshot=state_snapshot,
            metadata=metadata or {},
        )

        self._attempts.append(attempt)
        self._current_consecutive_retries += 1
        self._total_retries += 1
        self._per_iteration_retries[iteration] = (
            self._per_iteration_retries.get(iteration, 0) + 1
        )

        self._stats.total_retries = self._total_retries
        self._stats.total_delay_seconds += delay
        self._stats.avg_delay_seconds = (
            self._stats.total_delay_seconds / self._stats.total_retries
        )
        self._stats.max_delay_seconds = max(self._stats.max_delay_seconds, delay)
        error_key = type(error).__name__
        self._stats.retries_by_error[error_key] = (
            self._stats.retries_by_error.get(error_key, 0) + 1
        )
        self._stats.retries_by_iteration[iteration] = self._per_iteration_retries[iteration]

        if self._on_retry_callback:
            try:
                self._on_retry_callback(attempt)
            except Exception as e:
                logger.error("Retry callback error: %s", e)

        logger.info(
            "Retry %d/%d for iteration %d (delay=%.2fs, trigger=%s): %s",
            attempt_number + 1, self._max_retries, iteration,
            delay, trigger.value, type(error).__name__,
        )

        return attempt

    def record_success(self, iteration: int) -> None:
        """Record a successful step (resets consecutive retry count)."""
        if self._current_consecutive_retries > 0:
            self._stats.successful_retries += 1
        if self._reset_on_success:
            self._current_consecutive_retries = 0

    def record_failure(self, iteration: int) -> None:
        """Record a permanent failure (max retries exceeded)."""
        self._stats.failed_retries += 1
        self._current_consecutive_retries = 0

    async def execute_with_retry(
        self,
        func: Callable[..., Any],
        *args: Any,
        iteration: int = 0,
        _is_async: bool = True,
        **kwargs: Any,
    ) -> Any:
        """Execute a function with automatic retry logic.

        Args:
            func: The function to execute.
            *args: Positional arguments.
            iteration: Current iteration.
            _is_async: Whether func is async.
            **kwargs: Keyword arguments.

        Returns:
            The function result.

        Raises:
            The last exception if all retries fail.
        """
        last_error: Optional[Exception] = None

        for attempt in range(self._max_retries + 1):
            try:
                if _is_async and asyncio.iscoroutinefunction(func):
                    result = await func(*args, **kwargs)
                elif _is_async:
                    result = await asyncio.get_event_loop().run_in_executor(
                        None, lambda: func(*args, **kwargs)
                    )
                else:
                    result = func(*args, **kwargs)

                self.record_success(iteration)
                return result

            except Exception as e:
                last_error = e
                decision = self.should_retry(iteration, e)

                if decision == RetryDecision.ABORT:
                    self.record_failure(iteration)
                    raise

                if decision == RetryDecision.RETRY:
                    attempt_record = self.record_attempt(iteration, e)
                    await asyncio.sleep(attempt_record.delay_seconds)
                elif decision == RetryDecision.SKIP:
                    logger.info("Skipping retry for iteration %d", iteration)
                    break
                elif decision == RetryDecision.FALLBACK:
                    logger.info("Falling back for iteration %d", iteration)
                    break

        if last_error:
            self.record_failure(iteration)
            raise last_error

    def reset(self) -> None:
        """Reset all retry state."""
        self._current_consecutive_retries = 0
        self._attempts.clear()
        self._per_iteration_retries.clear()
        self._total_retries = 0
        self._stats = RetryStats()

    def get_attempts_for_iteration(self, iteration: int) -> List[RetryAttempt]:
        """Get all retry attempts for a specific iteration."""
        return [a for a in self._attempts if a.iteration == iteration]

    def get_attempts_by_error(self, error_type: str) -> List[RetryAttempt]:
        """Get retry attempts filtered by error type."""
        return [a for a in self._attempts if a.error_type == error_type]

    def get_all_attempts(self) -> List[RetryAttempt]:
        """Get all recorded retry attempts."""
        return list(self._attempts)

    def get_summary(self) -> Dict[str, Any]:
        """Get a summary of retry policy state."""
        return {
            "max_retries": self._max_retries,
            "backoff_strategy": self._backoff_strategy.value,
            "base_delay": self._base_delay,
            "max_delay": self._max_delay,
            "current_consecutive": self._current_consecutive_retries,
            "stats": self._stats.to_dict(),
            "total_attempts": len(self._attempts),
        }

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the policy state."""
        return {
            "config": {
                "max_retries": self._max_retries,
                "backoff_strategy": self._backoff_strategy.value,
                "base_delay": self._base_delay,
                "max_delay": self._max_delay,
            },
            "state": {
                "current_consecutive_retries": self._current_consecutive_retries,
                "total_retries": self._total_retries,
            },
            "stats": self._stats.to_dict(),
            "attempts": [a.to_dict() for a in self._attempts[-20:]],
        }

    def __repr__(self) -> str:
        return (
            f"RetryPolicy(max={self._max_retries}, "
            f"strategy={self._backoff_strategy.value}, "
            f"retries={self._total_retries})"
        )


class CircuitAwareRetryPolicy(RetryPolicy):
    """Retry policy that integrates with circuit breaker state."""

    def __init__(
        self,
        circuit_breaker: Any,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._circuit_breaker = circuit_breaker

    def should_retry(
        self,
        iteration: int,
        error: Exception,
        error_code: Optional[str] = None,
    ) -> RetryDecision:
        if self._circuit_breaker and hasattr(self._circuit_breaker, "state"):
            from .circuit import CircuitState
            if self._circuit_breaker.state == CircuitState.OPEN:
                logger.info("Circuit breaker is OPEN, aborting retry")
                return RetryDecision.ABORT
        return super().should_retry(iteration, error, error_code)


def create_retry_policy_for_api(
    max_retries: int = 3,
    base_delay: float = 1.0,
) -> RetryPolicy:
    """Create a retry policy optimized for API calls."""
    return RetryPolicy(
        max_retries=max_retries,
        backoff_strategy=BackoffStrategy.EXPONENTIAL_WITH_JITTER,
        base_delay=base_delay,
        max_delay=30.0,
        retryable_exceptions=[TimeoutError, ConnectionError, OSError],
        non_retryable_exceptions=[ValueError, TypeError, KeyError],
        retryable_error_codes=["429", "500", "502", "503", "504"],
    )
