"""
Error handling hooks for the Multi-Agent Engineering System.

Provides hooks that execute when errors occur: retry logic, fallback
strategies, alerting, error classification, and circuit breaking.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
import traceback
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Set,
    Tuple,
    Type,
    Union,
)

from .base import (
    AsyncBaseHook,
    BaseHook,
    HookContext,
    HookPriority,
    HookResult,
    LifecycleEvent,
)

logger = logging.getLogger(__name__)


class ErrorCategory(Enum):
    """Classification of error types."""

    NETWORK = "network"
    AUTH = "auth"
    RATE_LIMIT = "rate_limit"
    VALIDATION = "validation"
    QUOTA = "quota"
    MODEL = "model"
    INTERNAL = "internal"
    TIMEOUT = "timeout"
    UNKNOWN = "unknown"


class CircuitState(Enum):
    """States for the circuit breaker pattern."""

    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass
class ErrorInfo:
    """Structured information about an error."""

    error: Exception
    category: ErrorCategory
    message: str
    traceback_str: str = ""
    timestamp: float = field(default_factory=time.time)
    context: Dict[str, Any] = field(default_factory=dict)
    recoverable: bool = True
    retry_count: int = 0


@dataclass
class RetryConfig:
    """Configuration for retry behavior."""

    max_retries: int = 3
    base_delay: float = 1.0
    max_delay: float = 60.0
    backoff_factor: float = 2.0
    jitter: bool = True
    retryable_categories: Set[ErrorCategory] = field(
        default_factory=lambda: {
            ErrorCategory.NETWORK,
            ErrorCategory.TIMEOUT,
            ErrorCategory.RATE_LIMIT,
        }
    )


class ErrorClassificationHook(BaseHook[Dict[str, Any]]):
    """Classifies errors into categories for downstream handling.

    Analyzes error messages, types, and context to determine the
    appropriate error category and recovery strategy.
    """

    def __init__(
        self,
        custom_classifiers: Optional[List[Tuple[str, ErrorCategory]]] = None,
        priority: HookPriority = HookPriority.HIGH,
    ) -> None:
        super().__init__(name="ErrorClassification", priority=priority)
        self._custom_classifiers = custom_classifiers or []
        self._category_counts: Dict[ErrorCategory, int] = defaultdict(int)
        self._total_classifications: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_ERROR

    def _classify_by_type(self, error: Exception) -> ErrorCategory:
        """Classify error by its Python type."""
        type_map: Dict[Type[Exception], ErrorCategory] = {
            ConnectionError: ErrorCategory.NETWORK,
            TimeoutError: ErrorCategory.TIMEOUT,
            OSError: ErrorCategory.NETWORK,
            ValueError: ErrorCategory.VALIDATION,
            KeyError: ErrorCategory.VALIDATION,
            PermissionError: ErrorCategory.AUTH,
            MemoryError: ErrorCategory.INTERNAL,
        }
        for exc_type, category in type_map.items():
            if isinstance(error, exc_type):
                return category
        return ErrorCategory.UNKNOWN

    def _classify_by_message(self, error: Exception) -> ErrorCategory:
        """Classify error by analyzing its message content."""
        message = str(error).lower()
        patterns = [
            (r"rate\s*limit", ErrorCategory.RATE_LIMIT),
            (r"quota\s*exceeded", ErrorCategory.QUOTA),
            (r"invalid\s*api\s*key|unauthorized|authentication", ErrorCategory.AUTH),
            (r"timeout|timed?\s*out", ErrorCategory.TIMEOUT),
            (r"connection|network|dns|resolve", ErrorCategory.NETWORK),
            (r"model\s*not\s*found|model\s*unavailable", ErrorCategory.MODEL),
            (r"internal\s*server\s*error", ErrorCategory.INTERNAL),
            (r"validation|invalid\s*input|bad\s*request", ErrorCategory.VALIDATION),
        ]
        for pattern, category in patterns:
            if __import__("re").search(pattern, message):
                return category
        return ErrorCategory.UNKNOWN

    def _apply_custom_classifiers(self, error: Exception) -> Optional[ErrorCategory]:
        """Apply custom classification rules."""
        message = str(error).lower()
        for pattern, category in self._custom_classifiers:
            if pattern.lower() in message:
                return category
        return None

    def _determine_recoverability(self, category: ErrorCategory, error: Exception) -> bool:
        """Determine if the error is likely recoverable."""
        non_recoverable = {ErrorCategory.AUTH, ErrorCategory.VALIDATION}
        if category in non_recoverable:
            return False
        if category == ErrorCategory.QUOTA:
            return False
        if "permanent" in str(error).lower():
            return False
        return True

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Classify the error."""
        error = data.get("error")
        if not error:
            return HookResult.fail("No error to classify")

        exception = error if isinstance(error, Exception) else Exception(str(error))

        custom_category = self._apply_custom_classifiers(exception)
        if custom_category:
            category = custom_category
        else:
            category = self._classify_by_type(exception)
            if category == ErrorCategory.UNKNOWN:
                category = self._classify_by_message(exception)

        recoverable = self._determine_recoverability(category, exception)
        tb_str = "".join(traceback.format_exception(type(exception), exception, exception.__traceback__))

        error_info = ErrorInfo(
            error=exception,
            category=category,
            message=str(exception),
            traceback_str=tb_str,
            context=data.get("context", {}),
            recoverable=recoverable,
        )

        self._category_counts[category] += 1
        self._total_classifications += 1

        data["error_info"] = error_info
        data["error_category"] = category.value
        data["recoverable"] = recoverable

        self._logger.info(
            "Error classified: category=%s recoverable=%s message=%s",
            category.value,
            recoverable,
            str(exception)[:200],
        )

        return HookResult.ok(
            data=data,
            category=category.value,
            recoverable=recoverable,
            error_info=error_info.__dict__,
        )

    @property
    def classification_stats(self) -> Dict[str, Any]:
        """Classification statistics."""
        return {
            "total_classifications": self._total_classifications,
            "category_counts": dict(self._category_counts),
        }


class RetryWithBackoffHook(BaseHook[Dict[str, Any]]):
    """Implements retry logic with exponential backoff.

    Automatically retries failed operations with configurable
    delay and jitter.
    """

    def __init__(
        self,
        config: Optional[RetryConfig] = None,
        retry_callback: Optional[Callable[[int, ErrorInfo], None]] = None,
        priority: HookPriority = HookPriority.HIGH,
    ) -> None:
        super().__init__(name="RetryWithBackoff", priority=priority)
        self._config = config or RetryConfig()
        self._retry_callback = retry_callback
        self._retry_counts: Dict[str, int] = defaultdict(int)
        self._total_retries: int = 0
        self._successful_retries: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_ERROR

    def _calculate_delay(self, attempt: int) -> float:
        """Calculate delay for the given retry attempt."""
        delay = self._config.base_delay * (self._config.backoff_factor ** attempt)
        delay = min(delay, self._config.max_delay)
        if self._config.jitter:
            delay = delay * (0.5 + random.random() * 0.5)
        return delay

    def _should_retry(self, error_info: ErrorInfo, current_retry: int) -> bool:
        """Determine if the operation should be retried."""
        if current_retry >= self._config.max_retries:
            return False
        if not error_info.recoverable:
            return False
        if error_info.category not in self._config.retryable_categories:
            return False
        return True

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Execute retry logic."""
        error_info = data.get("error_info")
        if not error_info or not isinstance(error_info, ErrorInfo):
            return HookResult.ok(data=data)

        hook_id = context.hook_id
        current_retry = self._retry_counts.get(hook_id, 0)

        if not self._should_retry(error_info, current_retry):
            if current_retry >= self._config.max_retries:
                self._logger.warning(
                    "Max retries (%d) exhausted for hook %s",
                    self._config.max_retries,
                    hook_id,
                )
            return HookResult.ok(data=data, retries_exhausted=True)

        delay = self._calculate_delay(current_retry)
        self._retry_counts[hook_id] = current_retry + 1
        self._total_retries += 1

        self._logger.info(
            "Retrying (attempt %d/%d) after %.1fs delay: %s",
            current_retry + 1,
            self._config.max_retries,
            delay,
            error_info.message[:100],
        )

        if self._retry_callback:
            try:
                self._retry_callback(current_retry + 1, error_info)
            except Exception as exc:
                self._logger.warning("Retry callback failed: %s", exc)

        time.sleep(delay)

        data["retry_attempt"] = current_retry + 1
        data["retry_delay"] = delay
        data["should_retry"] = True

        return HookResult.ok(
            data=data,
            retry_attempt=current_retry + 1,
            retry_delay=delay,
        )

    def reset_retries(self, hook_id: str) -> None:
        """Reset retry count for a specific hook invocation."""
        self._retry_counts.pop(hook_id, None)

    @property
    def retry_stats(self) -> Dict[str, Any]:
        """Retry statistics."""
        return {
            "total_retries": self._total_retries,
            "successful_retries": self._successful_retries,
            "active_retries": len(self._retry_counts),
            "config": {
                "max_retries": self._config.max_retries,
                "base_delay": self._config.base_delay,
                "backoff_factor": self._config.backoff_factor,
            },
        }


class FallbackHook(BaseHook[Dict[str, Any]]):
    """Implements fallback strategies when primary operations fail.

    Supports model fallback, tool fallback, and custom fallback handlers.
    """

    def __init__(
        self,
        model_fallbacks: Optional[List[str]] = None,
        tool_fallbacks: Optional[Dict[str, str]] = None,
        fallback_handler: Optional[Callable[[ErrorInfo, Dict[str, Any]], Dict[str, Any]]] = None,
        max_fallbacks: int = 3,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None:
        super().__init__(name="Fallback", priority=priority)
        self._model_fallbacks = model_fallbacks or []
        self._tool_fallbacks = tool_fallbacks or {}
        self._fallback_handler = fallback_handler
        self._max_fallbacks = max_fallbacks
        self._fallback_index: Dict[str, int] = defaultdict(int)
        self._total_fallbacks: int = 0
        self._successful_fallbacks: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_ERROR

    def _get_next_model(self, current_model: str) -> Optional[str]:
        """Get the next fallback model."""
        if current_model in self._model_fallbacks:
            idx = self._model_fallbacks.index(current_model)
            if idx + 1 < len(self._model_fallbacks):
                return self._model_fallbacks[idx + 1]
        elif self._model_fallbacks:
            return self._model_fallbacks[0]
        return None

    def _get_fallback_tool(self, tool_name: str) -> Optional[str]:
        """Get the fallback tool for a given tool."""
        return self._tool_fallbacks.get(tool_name)

    def _apply_custom_fallback(
        self, error_info: ErrorInfo, data: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """Apply custom fallback handler."""
        if self._fallback_handler:
            try:
                return self._fallback_handler(error_info, data)
            except Exception as exc:
                self._logger.error("Custom fallback handler failed: %s", exc)
        return None

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Apply fallback strategy."""
        error_info = data.get("error_info")
        if not error_info or not isinstance(error_info, ErrorInfo):
            return HookResult.ok(data=data)

        if not error_info.recoverable:
            return HookResult.ok(data=data, fallback_applied=False)

        hook_id = context.hook_id
        fallback_count = self._fallback_index.get(hook_id, 0)

        if fallback_count >= self._max_fallbacks:
            self._logger.warning(
                "Max fallbacks (%d) reached for %s",
                self._max_fallbacks,
                hook_id,
            )
            return HookResult.ok(data=data, fallbacks_exhausted=True)

        custom_result = self._apply_custom_fallback(error_info, data)
        if custom_result:
            self._fallback_index[hook_id] = fallback_count + 1
            self._total_fallbacks += 1
            self._successful_fallbacks += 1
            return HookResult.ok(
                data=custom_result,
                modified=True,
                fallback_type="custom",
                fallback_count=fallback_count + 1,
            )

        current_model = data.get("model", "")
        next_model = self._get_next_model(current_model)
        if next_model:
            self._fallback_index[hook_id] = fallback_count + 1
            self._total_fallbacks += 1
            data["model"] = next_model
            data["fallback_from"] = current_model
            data["fallback_to"] = next_model
            self._logger.info(
                "Fallback: model %s -> %s (attempt %d)",
                current_model,
                next_model,
                fallback_count + 1,
            )
            return HookResult.ok(
                data=data,
                modified=True,
                fallback_type="model",
                fallback_count=fallback_count + 1,
            )

        tool_name = data.get("tool_name")
        if tool_name:
            fallback_tool = self._get_fallback_tool(tool_name)
            if fallback_tool:
                self._fallback_index[hook_id] = fallback_count + 1
                self._total_fallbacks += 1
                data["tool_name"] = fallback_tool
                data["fallback_from_tool"] = tool_name
                data["fallback_to_tool"] = fallback_tool
                return HookResult.ok(
                    data=data,
                    modified=True,
                    fallback_type="tool",
                    fallback_count=fallback_count + 1,
                )

        return HookResult.ok(data=data, fallback_applied=False)

    @property
    def fallback_stats(self) -> Dict[str, Any]:
        """Fallback statistics."""
        return {
            "total_fallbacks": self._total_fallbacks,
            "successful_fallbacks": self._successful_fallbacks,
            "model_fallbacks_available": len(self._model_fallbacks),
            "tool_fallbacks_available": len(self._tool_fallbacks),
        }


class AlertHook(BaseHook[Dict[str, Any]]):
    """Sends alerts when critical errors occur.

    Supports multiple alert channels: logging, callbacks, webhooks,
    and custom alert handlers.
    """

    def __init__(
        self,
        alert_callback: Optional[Callable[[ErrorInfo, Dict[str, Any]], None]] = None,
        critical_categories: Optional[Set[ErrorCategory]] = None,
        alert_cooldown: float = 60.0,
        max_alerts_per_minute: int = 10,
        priority: HookPriority = HookPriority.LOW,
    ) -> None:
        super().__init__(name="Alert", priority=priority)
        self._alert_callback = alert_callback
        self._critical_categories = critical_categories or {
            ErrorCategory.INTERNAL,
            ErrorCategory.AUTH,
            ErrorCategory.QUOTA,
        }
        self._alert_cooldown = alert_cooldown
        self._max_alerts_per_minute = max_alerts_per_minute
        self._last_alerts: Dict[str, float] = {}
        self._alert_history: deque = deque(maxlen=1000)
        self._total_alerts: int = 0
        self._suppressed_alerts: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_ERROR

    def _should_alert(self, error_info: ErrorInfo) -> bool:
        """Determine if an alert should be sent."""
        if error_info.category not in self._critical_categories:
            return False

        now = time.time()
        alert_key = f"{error_info.category.value}:{error_info.message[:50]}"

        if alert_key in self._last_alerts:
            if now - self._last_alerts[alert_key] < self._alert_cooldown:
                self._suppressed_alerts += 1
                return False

        recent_alerts = sum(
            1 for t in self._alert_history if now - t < 60.0
        )
        if recent_alerts >= self._max_alerts_per_minute:
            self._suppressed_alerts += 1
            return False

        return True

    def _send_alert(self, error_info: ErrorInfo, data: Dict[str, Any]) -> None:
        """Send alert through configured channels."""
        now = time.time()
        alert_key = f"{error_info.category.value}:{error_info.message[:50]}"
        self._last_alerts[alert_key] = now
        self._alert_history.append(now)
        self._total_alerts += 1

        self._logger.error(
            "ALERT [%s]: %s\nTraceback: %s",
            error_info.category.value,
            error_info.message[:500],
            error_info.traceback_str[:500] if error_info.traceback_str else "N/A",
        )

        if self._alert_callback:
            try:
                self._alert_callback(error_info, data)
            except Exception as exc:
                self._logger.error("Alert callback failed: %s", exc)

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Process error alert."""
        error_info = data.get("error_info")
        if not error_info or not isinstance(error_info, ErrorInfo):
            return HookResult.ok(data=data)

        if self._should_alert(error_info):
            self._send_alert(error_info, data)
            data["alert_sent"] = True
        else:
            data["alert_suppressed"] = True

        return HookResult.ok(data=data)

    @property
    def alert_stats(self) -> Dict[str, Any]:
        """Alert statistics."""
        return {
            "total_alerts": self._total_alerts,
            "suppressed_alerts": self._suppressed_alerts,
            "recent_alerts_1m": sum(
                1 for t in self._alert_history if time.time() - t < 60.0
            ),
        }


class CircuitBreakerHook(BaseHook[Dict[str, Any]]):
    """Implements the circuit breaker pattern for error handling.

    Prevents cascading failures by temporarily disabling operations
    when error rates exceed thresholds.
    """

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: float = 60.0,
        half_open_max_calls: int = 3,
        success_threshold: int = 2,
        monitored_categories: Optional[Set[ErrorCategory]] = None,
        priority: HookPriority = HookPriority.CRITICAL,
    ) -> None:
        super().__init__(name="CircuitBreaker", priority=priority)
        self._failure_threshold = failure_threshold
        self._recovery_timeout = recovery_timeout
        self._half_open_max_calls = half_open_max_calls
        self._success_threshold = success_threshold
        self._monitored_categories = monitored_categories or {
            ErrorCategory.NETWORK,
            ErrorCategory.INTERNAL,
            ErrorCategory.TIMEOUT,
        }
        self._state: CircuitState = CircuitState.CLOSED
        self._failure_count: int = 0
        self._success_count: int = 0
        self._last_failure_time: float = 0.0
        self._half_open_calls: int = 0
        self._state_changes: List[Tuple[float, str, str]] = []
        self._total_trips: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_ERROR

    @property
    def state(self) -> CircuitState:
        """Current circuit breaker state."""
        if self._state == CircuitState.OPEN:
            if time.time() - self._last_failure_time >= self._recovery_timeout:
                self._transition_to(CircuitState.HALF_OPEN)
        return self._state

    def _transition_to(self, new_state: CircuitState) -> None:
        """Transition to a new state."""
        old_state = self._state
        self._state = new_state
        self._state_changes.append((time.time(), old_state.value, new_state.value))
        self._logger.info(
            "Circuit breaker: %s -> %s",
            old_state.value,
            new_state.value,
        )

    def _should_block(self) -> bool:
        """Check if the operation should be blocked."""
        current_state = self.state
        if current_state == CircuitState.OPEN:
            return True
        if current_state == CircuitState.HALF_OPEN:
            if self._half_open_calls >= self._half_open_max_calls:
                return True
        return False

    def _record_failure(self, error_info: ErrorInfo) -> None:
        """Record a failure."""
        if error_info.category not in self._monitored_categories:
            return

        self._failure_count += 1
        self._last_failure_time = time.time()

        if self._state == CircuitState.HALF_OPEN:
            self._transition_to(CircuitState.OPEN)
            self._failure_count = 0
            self._total_trips += 1
        elif self._failure_count >= self._failure_threshold:
            self._transition_to(CircuitState.OPEN)
            self._failure_count = 0
            self._total_trips += 1

    def _record_success(self) -> None:
        """Record a success."""
        if self._state == CircuitState.HALF_OPEN:
            self._success_count += 1
            if self._success_count >= self._success_threshold:
                self._transition_to(CircuitState.CLOSED)
                self._failure_count = 0
                self._success_count = 0
                self._half_open_calls = 0
        elif self._state == CircuitState.CLOSED:
            self._failure_count = max(0, self._failure_count - 1)

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Apply circuit breaker logic."""
        if self._should_block():
            data["circuit_breaker_blocked"] = True
            data["circuit_breaker_state"] = self._state.value
            return HookResult.fail(
                f"Circuit breaker is {self._state.value}. "
                f"Retry after {self._recovery_timeout}s",
                circuit_state=self._state.value,
                recovery_timeout=self._recovery_timeout,
            )

        error_info = data.get("error_info")
        if error_info and isinstance(error_info, ErrorInfo):
            self._record_failure(error_info)
        else:
            self._record_success()

        data["circuit_breaker_state"] = self._state.value
        return HookResult.ok(data=data, circuit_state=self._state.value)

    def record_success(self) -> None:
        """Manually record a successful operation."""
        self._record_success()

    def force_open(self) -> None:
        """Force the circuit breaker to open."""
        self._transition_to(CircuitState.OPEN)
        self._last_failure_time = time.time()
        self._total_trips += 1

    def force_close(self) -> None:
        """Force the circuit breaker to close."""
        self._transition_to(CircuitState.CLOSED)
        self._failure_count = 0
        self._success_count = 0

    @property
    def circuit_stats(self) -> Dict[str, Any]:
        """Circuit breaker statistics."""
        return {
            "state": self.state.value,
            "failure_count": self._failure_count,
            "success_count": self._success_count,
            "total_trips": self._total_trips,
            "last_failure_time": self._last_failure_time,
            "state_changes": len(self._state_changes),
        }


class ErrorAggregationHook(BaseHook[Dict[str, Any]]):
    """Aggregates error statistics for monitoring and analysis.

    Tracks error patterns, frequencies, and trends over time.
    """

    def __init__(
        self,
        window_size: int = 1000,
        track_patterns: bool = True,
        priority: HookPriority = HookPriority.BACKGROUND,
    ) -> None:
        super().__init__(name="ErrorAggregation", priority=priority)
        self._window_size = window_size
        self._track_patterns = track_patterns
        self._errors: deque = deque(maxlen=window_size)
        self._category_counts: Dict[ErrorCategory, int] = defaultdict(int)
        self._error_patterns: Dict[str, int] = defaultdict(int)
        self._total_errors: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_ERROR

    def _extract_pattern(self, message: str) -> str:
        """Extract a pattern from the error message."""
        import re
        normalized = re.sub(r"\d+", "N", message)
        normalized = re.sub(r"0x[0-9a-fA-F]+", "HEX", normalized)
        normalized = re.sub(r"[a-f0-9]{8}-[a-f0-9]{4}", "UUID", normalized)
        return normalized[:200]

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Aggregate error information."""
        error_info = data.get("error_info")
        if not error_info or not isinstance(error_info, ErrorInfo):
            return HookResult.ok(data=data)

        entry = {
            "timestamp": time.time(),
            "category": error_info.category.value,
            "message": error_info.message[:200],
            "session_id": context.session_id,
            "agent_id": context.agent_id,
        }
        self._errors.append(entry)
        self._category_counts[error_info.category] += 1
        self._total_errors += 1

        if self._track_patterns:
            pattern = self._extract_pattern(error_info.message)
            self._error_patterns[pattern] += 1

        return HookResult.ok(data=data)

    def get_error_rate(self, window_seconds: float = 60.0) -> float:
        """Get error rate within the time window."""
        now = time.time()
        recent = sum(1 for e in self._errors if now - e["timestamp"] < window_seconds)
        return recent / window_seconds if window_seconds > 0 else 0.0

    def get_top_errors(self, limit: int = 10) -> List[Tuple[str, int]]:
        """Get the most frequent error patterns."""
        sorted_patterns = sorted(
            self._error_patterns.items(), key=lambda x: x[1], reverse=True
        )
        return sorted_patterns[:limit]

    @property
    def aggregation_stats(self) -> Dict[str, Any]:
        """Aggregation statistics."""
        return {
            "total_errors": self._total_errors,
            "category_counts": dict(self._category_counts),
            "unique_patterns": len(self._error_patterns),
            "window_size": self._window_size,
            "error_rate_1m": self.get_error_rate(60.0),
            "error_rate_5m": self.get_error_rate(300.0),
        }


class ErrorRecoveryHook(BaseHook[Dict[str, Any]]):
    """Implements automatic error recovery strategies.

    Attempts to recover from errors by applying corrective actions
    based on the error type and context.
    """

    def __init__(
        self,
        recovery_strategies: Optional[Dict[ErrorCategory, Callable[[Dict[str, Any]], Dict[str, Any]]]] = None,
        max_recovery_attempts: int = 3,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None:
        super().__init__(name="ErrorRecovery", priority=priority)
        self._recovery_strategies = recovery_strategies or {}
        self._max_recovery_attempts = max_recovery_attempts
        self._recovery_attempts: Dict[str, int] = defaultdict(int)
        self._total_recoveries: int = 0
        self._successful_recoveries: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_ERROR

    def _get_recovery_strategy(
        self, category: ErrorCategory
    ) -> Optional[Callable[[Dict[str, Any]], Dict[str, Any]]]:
        """Get the recovery strategy for an error category."""
        return self._recovery_strategies.get(category)

    def _apply_rate_limit_recovery(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Apply recovery for rate limit errors."""
        retry_after = data.get("retry_after", 60.0)
        time.sleep(min(retry_after, 5.0))
        return data

    def _apply_network_recovery(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Apply recovery for network errors."""
        time.sleep(1.0)
        return data

    def _apply_auth_recovery(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Apply recovery for auth errors by refreshing credentials."""
        if "token_provider" in data:
            try:
                data["headers"] = data.get("headers", {})
                data["headers"]["Authorization"] = f"Bearer {data['token_provider']()}"
            except Exception:
                pass
        return data

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Attempt error recovery."""
        error_info = data.get("error_info")
        if not error_info or not isinstance(error_info, ErrorInfo):
            return HookResult.ok(data=data)

        if not error_info.recoverable:
            return HookResult.ok(data=data, recovery_skipped=True)

        hook_id = context.hook_id
        attempts = self._recovery_attempts[hook_id]

        if attempts >= self._max_recovery_attempts:
            return HookResult.ok(data=data, recovery_exhausted=True)

        self._recovery_attempts[hook_id] = attempts + 1
        self._total_recoveries += 1

        strategy = self._get_recovery_strategy(error_info.category)
        if strategy:
            try:
                recovered_data = strategy(data)
                self._successful_recoveries += 1
                return HookResult.ok(
                    data=recovered_data,
                    modified=True,
                    recovery_strategy=error_info.category.value,
                    recovery_attempt=attempts + 1,
                )
            except Exception as exc:
                self._logger.warning("Recovery strategy failed: %s", exc)

        builtin_strategies = {
            ErrorCategory.RATE_LIMIT: self._apply_rate_limit_recovery,
            ErrorCategory.NETWORK: self._apply_network_recovery,
            ErrorCategory.AUTH: self._apply_auth_recovery,
        }
        builtin = builtin_strategies.get(error_info.category)
        if builtin:
            try:
                recovered_data = builtin(data)
                self._successful_recoveries += 1
                return HookResult.ok(
                    data=recovered_data,
                    modified=True,
                    recovery_strategy=f"builtin_{error_info.category.value}",
                )
            except Exception as exc:
                self._logger.warning("Builtin recovery failed: %s", exc)

        return HookResult.ok(data=data, recovery_applied=False)

    @property
    def recovery_stats(self) -> Dict[str, Any]:
        """Recovery statistics."""
        return {
            "total_recoveries": self._total_recoveries,
            "successful_recoveries": self._successful_recoveries,
            "success_rate": (
                self._successful_recoveries / max(1, self._total_recoveries)
            ),
            "active_recoveries": len(self._recovery_attempts),
        }


class ErrorNotificationHook(BaseHook[Dict[str, Any]]):
    """Sends notifications about errors to external systems.

    Supports logging, callbacks, and configurable notification routing.
    """

    def __init__(
        self,
        notification_callback: Optional[Callable[[ErrorInfo, Dict[str, Any]], None]] = None,
        severity_threshold: ErrorCategory = ErrorCategory.INTERNAL,
        include_traceback: bool = False,
        notification_cooldown: float = 30.0,
        priority: HookPriority = HookPriority.LOW,
    ) -> None:
        super().__init__(name="ErrorNotification", priority=priority)
        self._notification_callback = notification_callback
        self._severity_threshold = severity_threshold
        self._include_traceback = include_traceback
        self._notification_cooldown = notification_cooldown
        self._last_notifications: Dict[str, float] = {}
        self._total_notifications: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_ERROR

    def _get_severity_level(self, category: ErrorCategory) -> int:
        """Get numeric severity level for comparison."""
        levels = {
            ErrorCategory.UNKNOWN: 0,
            ErrorCategory.VALIDATION: 1,
            ErrorCategory.NETWORK: 2,
            ErrorCategory.TIMEOUT: 3,
            ErrorCategory.RATE_LIMIT: 4,
            ErrorCategory.MODEL: 5,
            ErrorCategory.AUTH: 6,
            ErrorCategory.QUOTA: 7,
            ErrorCategory.INTERNAL: 8,
        }
        return levels.get(category, 0)

    def _should_notify(self, error_info: ErrorInfo) -> bool:
        """Determine if a notification should be sent."""
        if self._get_severity_level(error_info.category) < self._get_severity_level(
            self._severity_threshold
        ):
            return False

        now = time.time()
        notif_key = f"{error_info.category.value}:{hash(error_info.message[:100])}"
        if notif_key in self._last_notifications:
            if now - self._last_notifications[notif_key] < self._notification_cooldown:
                return False

        return True

    def _send_notification(self, error_info: ErrorInfo, data: Dict[str, Any]) -> None:
        """Send the notification."""
        now = time.time()
        notif_key = f"{error_info.category.value}:{hash(error_info.message[:100])}"
        self._last_notifications[notif_key] = now
        self._total_notifications += 1

        notification = {
            "severity": error_info.category.value,
            "message": error_info.message,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "session_id": data.get("session_id", ""),
            "agent_id": data.get("agent_id", ""),
        }

        if self._include_traceback:
            notification["traceback"] = error_info.traceback_str

        self._logger.warning(
            "Error notification [%s]: %s",
            error_info.category.value,
            error_info.message[:200],
        )

        if self._notification_callback:
            try:
                self._notification_callback(error_info, data)
            except Exception as exc:
                self._logger.error("Notification callback failed: %s", exc)

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Process error notification."""
        error_info = data.get("error_info")
        if not error_info or not isinstance(error_info, ErrorInfo):
            return HookResult.ok(data=data)

        if self._should_notify(error_info):
            self._send_notification(error_info, data)
            data["notification_sent"] = True
        else:
            data["notification_suppressed"] = True

        return HookResult.ok(data=data)

    @property
    def notification_stats(self) -> Dict[str, Any]:
        """Notification statistics."""
        return {
            "total_notifications": self._total_notifications,
            "recent_notifications": sum(
                1
                for t in self._last_notifications.values()
                if time.time() - t < 300.0
            ),
        }
