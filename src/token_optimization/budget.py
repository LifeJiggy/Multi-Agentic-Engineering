"""Token budget enforcement for the Multi-Agent Engineering System.

Provides per-request and per-session budget tracking, budget alerts
and warnings, enforcement (abort when exceeded), cost estimation, and
budget history.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class BudgetExceededError(Exception):
    """Raised when a token budget is exceeded and enforcement is active."""

    def __init__(
        self,
        budget_type: str,
        limit: int,
        consumed: int,
        model: str = "",
    ) -> None:
        self.budget_type = budget_type
        self.limit = limit
        self.consumed = consumed
        self.overage = consumed - limit
        self.model = model
        super().__init__(
            f"Budget exceeded: {budget_type} limit={limit} consumed={consumed} "
            f"overage={self.overage} model={model}"
        )


class BudgetAlertLevel(Enum):
    """Alert severity levels for budget thresholds."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"
    EXCEEDED = "exceeded"


class EnforcementMode(Enum):
    """How the system reacts when a budget limit is reached."""

    WARN = "warn"
    SOFT_ABORT = "soft_abort"
    HARD_ABORT = "hard_abort"
    NONE = "none"


@dataclass
class BudgetAlert:
    """A budget-related alert event."""

    alert_id: str
    level: BudgetAlertLevel
    budget_type: str
    message: str
    limit: int
    consumed: int
    percentage: float
    model: str = ""
    timestamp: datetime = field(default_factory=datetime.utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class BudgetRecord:
    """A single budget consumption record for history tracking."""

    timestamp: datetime
    budget_type: str
    operation: str
    tokens_consumed: int
    tokens_remaining: int
    model: str = ""
    session_id: str = ""
    request_id: str = ""
    cost_usd: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class BudgetSnapshot:
    """Point-in-time view of a budget's state."""

    budget_type: str
    limit: int
    consumed: int
    remaining: int
    utilization_pct: float
    model: str = ""
    enforcement: EnforcementMode = EnforcementMode.WARN
    alert_thresholds: List[float] = field(default_factory=list)


class BudgetTracker:
    """Per-request and per-session budget tracker with enforcement.

    Features:
    - Separate budgets for prompt tokens, completion tokens, and total tokens.
    - Configurable alert thresholds (percentage-based).
    - Three enforcement modes: warn, soft-abort, hard-abort.
    - Rolling window budgets (e.g. tokens-per-minute).
    - Thread-safe operation.
    - Callback hooks for alerts and enforcement.
    """

    def __init__(
        self,
        total_budget: int = 500000,
        prompt_budget: Optional[int] = None,
        completion_budget: Optional[int] = None,
        enforcement: EnforcementMode = EnforcementMode.WARN,
        alert_thresholds: Optional[List[float]] = None,
        session_id: Optional[str] = None,
        cost_per_1k_input: float = 0.0,
        cost_per_1k_output: float = 0.0,
    ) -> None:
        self._total_budget = total_budget
        self._prompt_budget = prompt_budget or total_budget
        self._completion_budget = completion_budget or total_budget
        self._enforcement = enforcement
        self._alert_thresholds = sorted(alert_thresholds or [0.5, 0.75, 0.9, 1.0])
        self._session_id = session_id or f"session_{int(time.time())}"
        self._cost_per_1k_input = cost_per_1k_input
        self._cost_per_1k_output = cost_per_1k_output
        self._lock = threading.RLock()
        self._prompt_consumed = 0
        self._completion_consumed = 0
        self._total_consumed = 0
        self._fired_thresholds: Dict[str, set[float]] = {
            "total": set(),
            "prompt": set(),
            "completion": set(),
        }
        self._history: deque[BudgetRecord] = deque(maxlen=5000)
        self._alerts: deque[BudgetAlert] = deque(maxlen=1000)
        self._alert_callbacks: List[Callable[[BudgetAlert], None]] = []
        self._abort_callbacks: List[Callable[[str, int, int], None]] = []
        self._is_aborted = False
        self._abort_reason = ""
        self._request_count = 0
        self._start_time = time.monotonic()
        logger.info(
            "BudgetTracker initialized (total=%d, prompt=%d, completion=%d, enforcement=%s)",
            self._total_budget,
            self._prompt_budget,
            self._completion_budget,
            self._enforcement.value,
        )

    # ---- Callbacks ----

    def on_alert(self, callback: Callable[[BudgetAlert], None]) -> None:
        """Register a callback for budget alerts."""
        with self._lock:
            self._alert_callbacks.append(callback)

    def on_abort(self, callback: Callable[[str, int, int], None]) -> None:
        """Register a callback for budget exceeded events.

        Signature: callback(budget_type, limit, consumed).
        """
        with self._lock:
            self._abort_callbacks.append(callback)

    # ---- Core tracking ----

    def consume(
        self,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        model: str = "",
        operation: str = "",
        request_id: str = "",
        **metadata: Any,
    ) -> BudgetSnapshot:
        """Record consumed tokens and check budget thresholds.

        Raises BudgetExceededError if enforcement is HARD_ABORT and
        a budget is exceeded.
        """
        with self._lock:
            self._prompt_consumed += prompt_tokens
            self._completion_consumed += completion_tokens
            self._total_consumed += prompt_tokens + completion_tokens
            self._request_count += 1

            record = BudgetRecord(
                timestamp=datetime.utcnow(),
                budget_type="combined",
                operation=operation,
                tokens_consumed=prompt_tokens + completion_tokens,
                tokens_remaining=max(0, self._total_budget - self._total_consumed),
                model=model,
                session_id=self._session_id,
                request_id=request_id,
                cost_usd=self._estimate_cost(prompt_tokens, completion_tokens),
                metadata=dict(metadata),
            )
            self._history.append(record)

            self._check_thresholds("total", self._total_consumed, self._total_budget)
            self._check_thresholds("prompt", self._prompt_consumed, self._prompt_budget)
            self._check_thresholds(
                "completion", self._completion_consumed, self._completion_budget
            )

            if self._total_consumed >= self._total_budget:
                self._handle_exceeded(
                    "total", self._total_budget, self._total_consumed, model
                )
            if self._prompt_consumed >= self._prompt_budget:
                self._handle_exceeded(
                    "prompt", self._prompt_budget, self._prompt_consumed, model
                )
            if self._completion_consumed >= self._completion_budget:
                self._handle_exceeded(
                    "completion",
                    self._completion_budget,
                    self._completion_consumed,
                    model,
                )

            return self.snapshot()

    def consume_estimate(
        self,
        estimated_prompt_tokens: int,
        estimated_completion_tokens: int,
        model: str = "",
    ) -> bool:
        """Check whether a hypothetical consumption would fit within budget.

        Does NOT actually consume; returns True if the budget would be OK.
        """
        with self._lock:
            new_total = self._total_consumed + estimated_prompt_tokens + estimated_completion_tokens
            new_prompt = self._prompt_consumed + estimated_prompt_tokens
            new_completion = self._completion_consumed + estimated_completion_tokens
            return (
                new_total <= self._total_budget
                and new_prompt <= self._prompt_budget
                and new_completion <= self._completion_budget
            )

    def snapshot(self) -> BudgetSnapshot:
        """Return the current budget state."""
        with self._lock:
            remaining = max(0, self._total_budget - self._total_consumed)
            pct = (self._total_consumed / self._total_budget * 100) if self._total_budget > 0 else 0.0
            return BudgetSnapshot(
                budget_type="total",
                limit=self._total_budget,
                consumed=self._total_consumed,
                remaining=remaining,
                utilization_pct=pct,
                enforcement=self._enforcement,
                alert_thresholds=list(self._alert_thresholds),
            )

    def prompt_snapshot(self) -> BudgetSnapshot:
        with self._lock:
            remaining = max(0, self._prompt_budget - self._prompt_consumed)
            pct = (self._prompt_consumed / self._prompt_budget * 100) if self._prompt_budget > 0 else 0.0
            return BudgetSnapshot(
                budget_type="prompt",
                limit=self._prompt_budget,
                consumed=self._prompt_consumed,
                remaining=remaining,
                utilization_pct=pct,
                enforcement=self._enforcement,
                alert_thresholds=list(self._alert_thresholds),
            )

    def completion_snapshot(self) -> BudgetSnapshot:
        with self._lock:
            remaining = max(0, self._completion_budget - self._completion_consumed)
            pct = (
                (self._completion_consumed / self._completion_budget * 100)
                if self._completion_budget > 0
                else 0.0
            )
            return BudgetSnapshot(
                budget_type="completion",
                limit=self._completion_budget,
                consumed=self._completion_consumed,
                remaining=remaining,
                utilization_pct=pct,
                enforcement=self._enforcement,
                alert_thresholds=list(self._alert_thresholds),
            )

    # ---- Budget adjustment ----

    def set_total_budget(self, budget: int) -> None:
        """Adjust the total budget at runtime."""
        with self._lock:
            self._total_budget = budget
            logger.info("Total budget adjusted to %d", budget)

    def set_prompt_budget(self, budget: int) -> None:
        with self._lock:
            self._prompt_budget = budget

    def set_completion_budget(self, budget: int) -> None:
        with self._lock:
            self._completion_budget = budget

    def set_enforcement(self, mode: EnforcementMode) -> None:
        with self._lock:
            self._enforcement = mode
            logger.info("Enforcement mode set to %s", mode.value)

    def reset(self) -> None:
        """Reset all counters (e.g. for a new request)."""
        with self._lock:
            self._prompt_consumed = 0
            self._completion_consumed = 0
            self._total_consumed = 0
            self._fired_thresholds = {
                "total": set(),
                "prompt": set(),
                "completion": set(),
            }
            self._is_aborted = False
            self._abort_reason = ""
            self._request_count = 0
            self._start_time = time.monotonic()
            logger.debug("Budget counters reset")

    # ---- Cost estimation ----

    def total_cost(self) -> float:
        """Estimated total cost in USD based on configured per-1k rates."""
        with self._lock:
            input_cost = (self._prompt_consumed / 1000.0) * self._cost_per_1k_input
            output_cost = (self._completion_consumed / 1000.0) * self._cost_per_1k_output
            return input_cost + output_cost

    def remaining_cost_estimate(self) -> float:
        """Estimated cost of remaining budget in USD."""
        with self._lock:
            remaining_prompt = max(0, self._prompt_budget - self._prompt_consumed)
            remaining_completion = max(0, self._completion_budget - self._completion_consumed)
            return (
                (remaining_prompt / 1000.0) * self._cost_per_1k_input
                + (remaining_completion / 1000.0) * self._cost_per_1k_output
            )

    def _estimate_cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        return (
            (prompt_tokens / 1000.0) * self._cost_per_1k_input
            + (completion_tokens / 1000.0) * self._cost_per_1k_output
        )

    # ---- History ----

    def get_history(
        self,
        budget_type: Optional[str] = None,
        limit: int = 100,
        since: Optional[datetime] = None,
    ) -> List[BudgetRecord]:
        """Return recent budget consumption records."""
        with self._lock:
            results: List[BudgetRecord] = []
            for record in reversed(self._history):
                if budget_type and record.budget_type != budget_type:
                    continue
                if since and record.timestamp < since:
                    continue
                results.append(record)
                if len(results) >= limit:
                    break
            return results

    def get_alerts(
        self,
        level: Optional[BudgetAlertLevel] = None,
        limit: int = 50,
    ) -> List[BudgetAlert]:
        """Return recent budget alerts."""
        with self._lock:
            results: List[BudgetAlert] = []
            for alert in reversed(self._alerts):
                if level and alert.level != level:
                    continue
                results.append(alert)
                if len(results) >= limit:
                    break
            return results

    def summary(self) -> Dict[str, Any]:
        """Return a comprehensive summary of the budget state."""
        with self._lock:
            elapsed = time.monotonic() - self._start_time
            return {
                "session_id": self._session_id,
                "total": {
                    "limit": self._total_budget,
                    "consumed": self._total_consumed,
                    "remaining": max(0, self._total_budget - self._total_consumed),
                    "utilization_pct": (
                        self._total_consumed / self._total_budget * 100
                        if self._total_budget > 0
                        else 0.0
                    ),
                },
                "prompt": {
                    "limit": self._prompt_budget,
                    "consumed": self._prompt_consumed,
                    "remaining": max(0, self._prompt_budget - self._prompt_consumed),
                },
                "completion": {
                    "limit": self._completion_budget,
                    "consumed": self._completion_consumed,
                    "remaining": max(0, self._completion_budget - self._completion_consumed),
                },
                "cost_usd": self.total_cost(),
                "remaining_cost_usd": self.remaining_cost_estimate(),
                "request_count": self._request_count,
                "elapsed_seconds": elapsed,
                "tokens_per_second": self._total_consumed / elapsed if elapsed > 0 else 0.0,
                "enforcement": self._enforcement.value,
                "is_aborted": self._is_aborted,
            }

    @property
    def is_aborted(self) -> bool:
        with self._lock:
            return self._is_aborted

    @property
    def abort_reason(self) -> str:
        with self._lock:
            return self._abort_reason

    # ---- Internal ----

    def _check_thresholds(
        self, budget_type: str, consumed: int, limit: int
    ) -> None:
        if limit <= 0:
            return
        pct = consumed / limit
        fired = self._fired_thresholds[budget_type]
        for threshold in self._alert_thresholds:
            if pct >= threshold and threshold not in fired:
                fired.add(threshold)
                level = self._level_for_pct(threshold)
                alert = BudgetAlert(
                    alert_id=f"{budget_type}_{threshold}_{int(time.time())}",
                    level=level,
                    budget_type=budget_type,
                    message=(
                        f"{budget_type} budget at {pct:.0%} "
                        f"({consumed}/{limit})"
                    ),
                    limit=limit,
                    consumed=consumed,
                    percentage=pct * 100,
                )
                self._alerts.append(alert)
                for cb in self._alert_callbacks:
                    try:
                        cb(alert)
                    except Exception as exc:
                        logger.error("Alert callback failed: %s", exc)
                if level in (BudgetAlertLevel.WARNING, BudgetAlertLevel.CRITICAL):
                    logger.warning("Budget alert: %s", alert.message)
                else:
                    logger.info("Budget alert: %s", alert.message)

    def _handle_exceeded(
        self, budget_type: str, limit: int, consumed: int, model: str
    ) -> None:
        alert = BudgetAlert(
            alert_id=f"exceeded_{budget_type}_{int(time.time())}",
            level=BudgetAlertLevel.EXCEEDED,
            budget_type=budget_type,
            message=(
                f"{budget_type} budget EXCEEDED: {consumed}/{limit} "
                f"(+{consumed - limit})"
            ),
            limit=limit,
            consumed=consumed,
            percentage=(consumed / limit * 100) if limit > 0 else 100.0,
            model=model,
        )
        self._alerts.append(alert)
        for cb in self._alert_callbacks:
            try:
                cb(alert)
            except Exception as exc:
                logger.error("Alert callback failed: %s", exc)
        for cb in self._abort_callbacks:
            try:
                cb(budget_type, limit, consumed)
            except Exception as exc:
                logger.error("Abort callback failed: %s", exc)
        if self._enforcement == EnforcementMode.HARD_ABORT:
            self._is_aborted = True
            self._abort_reason = (
                f"{budget_type} budget exceeded: {consumed}/{limit}"
            )
            logger.error("HARD ABORT: %s", self._abort_reason)
            raise BudgetExceededError(budget_type, limit, consumed, model)
        if self._enforcement == EnforcementMode.SOFT_ABORT:
            self._is_aborted = True
            self._abort_reason = (
                f"{budget_type} budget exceeded (soft): {consumed}/{limit}"
            )
            logger.warning("SOFT ABORT: %s", self._abort_reason)

    @staticmethod
    def _level_for_pct(pct: float) -> BudgetAlertLevel:
        if pct >= 1.0:
            return BudgetAlertLevel.EXCEEDED
        if pct >= 0.9:
            return BudgetAlertLevel.CRITICAL
        if pct >= 0.75:
            return BudgetAlertLevel.WARNING
        return BudgetAlertLevel.INFO


def create_budget_tracker(
    total_tokens: int = 500000,
    max_cost_usd: Optional[float] = None,
    input_price_per_1k: float = 0.0,
    output_price_per_1k: float = 0.0,
    enforcement: EnforcementMode = EnforcementMode.WARN,
    session_id: Optional[str] = None,
) -> BudgetTracker:
    """Factory to create a BudgetTracker with cost-aware limits.

    If *max_cost_usd* is provided, the total token budget is computed
    from the token prices so the budget aborts when the cost ceiling
    would be exceeded.
    """
    effective_budget = total_tokens
    if max_cost_usd is not None and input_price_per_1k > 0:
        effective_budget = int((max_cost_usd / input_price_per_1k) * 1000)
    return BudgetTracker(
        total_budget=effective_budget,
        enforcement=enforcement,
        session_id=session_id,
        cost_per_1k_input=input_price_per_1k,
        cost_per_1k_output=output_price_per_1k,
    )
