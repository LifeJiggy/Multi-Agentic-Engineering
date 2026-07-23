"""Budget enforcement policy for the loop module of the Multi-Agent Engineering System.

Provides BudgetPolicy with token/time/iteration budgets, enforcement
actions (pause, abort, checkpoint), budget alerts, and configurable
threshold callbacks. Integrates with the loop engine as a policy hook.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class BudgetType(Enum):
    """Types of budgets that can be enforced."""
    TOKEN = "token"
    COST = "cost"
    TIME = "time"
    ITERATION = "iteration"
    STEP_DURATION = "step_duration"


class EnforcementAction(Enum):
    """Actions taken when budget thresholds are breached."""
    LOG = "log"
    ALERT = "alert"
    PAUSE = "pause"
    CHECKPOINT = "checkpoint"
    REDUCE_SCOPE = "reduce_scope"
    ABORT = "abort"


class BudgetPhase(Enum):
    """Phases of budget enforcement."""
    PRE_STEP = "pre_step"
    POST_STEP = "post_step"
    ON_ERROR = "on_error"


@dataclass
class BudgetThreshold:
    """A threshold within a budget."""
    threshold_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    budget_type: BudgetType = BudgetType.TOKEN
    limit: float = 0.0
    warning_percent: float = 75.0
    critical_percent: float = 90.0
    enforcement_actions: List[EnforcementAction] = field(
        default_factory=lambda: [EnforcementAction.LOG, EnforcementAction.ALERT]
    )
    description: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "threshold_id": self.threshold_id,
            "budget_type": self.budget_type.value,
            "limit": self.limit,
            "warning_percent": self.warning_percent,
            "critical_percent": self.critical_percent,
            "enforcement_actions": [a.value for a in self.enforcement_actions],
            "description": self.description,
        }


@dataclass
class BudgetViolation:
    """Record of a budget violation."""
    violation_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    budget_type: BudgetType = BudgetType.TOKEN
    threshold: float = 0.0
    current: float = 0.0
    percent_used: float = 0.0
    action_taken: EnforcementAction = EnforcementAction.LOG
    timestamp: datetime = field(default_factory=datetime.utcnow)
    iteration: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "violation_id": self.violation_id,
            "budget_type": self.budget_type.value,
            "threshold": self.threshold,
            "current": round(self.current, 4),
            "percent_used": round(self.percent_used, 2),
            "action_taken": self.action_taken.value,
            "timestamp": self.timestamp.isoformat(),
            "iteration": self.iteration,
        }


@dataclass
class BudgetUsage:
    """Current budget usage snapshot."""
    tokens_used: int = 0
    tokens_budget: int = 0
    cost_used: float = 0.0
    cost_budget: float = 0.0
    time_used_seconds: float = 0.0
    time_budget: float = 0.0
    iterations_used: int = 0
    iterations_budget: int = 0
    step_duration_ms: float = 0.0
    step_duration_budget: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tokens": {
                "used": self.tokens_used,
                "budget": self.tokens_budget,
                "percent": round(
                    self.tokens_used / max(self.tokens_budget, 1) * 100, 2
                ),
            },
            "cost": {
                "used": round(self.cost_used, 6),
                "budget": self.cost_budget,
                "percent": round(
                    self.cost_used / max(self.cost_budget, 0.001) * 100, 2
                ),
            },
            "time": {
                "used": round(self.time_used_seconds, 2),
                "budget": self.time_budget,
                "percent": round(
                    self.time_used_seconds / max(self.time_budget, 0.001) * 100, 2
                ),
            },
            "iterations": {
                "used": self.iterations_used,
                "budget": self.iterations_budget,
                "percent": round(
                    self.iterations_used / max(self.iterations_budget, 1) * 100, 2
                ),
            },
        }


class BudgetAlert:
    """Alert emitted when a budget threshold is breached."""
    def __init__(
        self,
        budget_type: BudgetType,
        level: str,
        message: str,
        percent_used: float,
        current: float,
        limit: float,
    ):
        self.alert_id = uuid.uuid4().hex[:12]
        self.budget_type = budget_type
        self.level = level
        self.message = message
        self.percent_used = percent_used
        self.current = current
        self.limit = limit
        self.timestamp = datetime.utcnow()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "alert_id": self.alert_id,
            "budget_type": self.budget_type.value,
            "level": self.level,
            "message": self.message,
            "percent_used": round(self.percent_used, 2),
            "current": round(self.current, 4),
            "limit": self.limit,
            "timestamp": self.timestamp.isoformat(),
        }


class BudgetExceededError(Exception):
    """Raised when a hard budget limit is exceeded."""
    def __init__(self, budget_type: BudgetType, current: float, limit: float):
        self.budget_type = budget_type
        self.current = current
        self.limit = limit
        super().__init__(
            f"Budget exceeded: {budget_type.value} = {current}/{limit}"
        )


class BudgetPolicy:
    """Budget enforcement policy for loop steps.

    Monitors token usage, cost, time, and iteration budgets. Fires
    alerts at configurable thresholds and takes enforcement actions
    (log, alert, pause, checkpoint, abort) when limits are reached.

    Usage::

        policy = BudgetPolicy(
            token_budget=100000,
            cost_budget=5.0,
            time_budget=300.0,
            iteration_budget=50,
        )
        engine = LoopEngine(policies=[policy])
    """

    def __init__(
        self,
        token_budget: int = 500000,
        cost_budget: float = 10.0,
        time_budget: float = 600.0,
        iteration_budget: int = 100,
        step_duration_budget: float = 60.0,
        warning_threshold: float = 75.0,
        critical_threshold: float = 90.0,
        hard_enforcement: bool = True,
        on_alert: Optional[Callable[[BudgetAlert], None]] = None,
        on_violation: Optional[Callable[[BudgetViolation], None]] = None,
    ) -> None:
        self._token_budget = token_budget
        self._cost_budget = cost_budget
        self._time_budget = time_budget
        self._iteration_budget = iteration_budget
        self._step_duration_budget = step_duration_budget
        self._warning_threshold = warning_threshold
        self._critical_threshold = critical_threshold
        self._hard_enforcement = hard_enforcement
        self._on_alert = on_alert
        self._on_violation = on_violation

        self._tokens_used = 0
        self._cost_used = 0.0
        self._start_time: Optional[float] = None
        self._iterations_used = 0
        self._step_durations: deque = deque(maxlen=100)
        self._violations: List[BudgetViolation] = []
        self._alerts: List[BudgetAlert] = []
        self._enforcement_log: List[Dict[str, Any]] = []
        self._paused = False
        self._abort_requested = False
        self._thresholds: List[BudgetThreshold] = []
        self._custom_trackers: Dict[str, Tuple[float, float]] = {}

    @property
    def is_over_budget(self) -> bool:
        return (
            self._tokens_used >= self._token_budget or
            self._cost_used >= self._cost_budget or
            self._check_time_exceeded() or
            self._iterations_used >= self._iteration_budget
        )

    @property
    def is_paused(self) -> bool:
        return self._paused

    @property
    def is_abort_requested(self) -> bool:
        return self._abort_requested

    def _check_time_exceeded(self) -> bool:
        if self._start_time is None:
            return False
        return (time.time() - self._start_time) >= self._time_budget

    def start(self) -> None:
        """Start the budget tracker."""
        self._start_time = time.time()

    def stop(self) -> None:
        """Stop the budget tracker."""
        pass

    def record_tokens(self, input_tokens: int = 0, output_tokens: int = 0) -> None:
        """Record token usage."""
        total = input_tokens + output_tokens
        self._tokens_used += total
        self._check_threshold(BudgetType.TOKEN, self._tokens_used, self._token_budget)

    def record_cost(self, cost: float) -> None:
        """Record cost usage."""
        self._cost_used += cost
        self._check_threshold(BudgetType.COST, self._cost_used, self._cost_budget)

    def record_iteration(self) -> None:
        """Record an iteration."""
        self._iterations_used += 1
        self._check_threshold(
            BudgetType.ITERATION, self._iterations_used, self._iteration_budget
        )

    def record_step_duration(self, duration_ms: float) -> None:
        """Record step duration."""
        self._step_durations.append(duration_ms)
        if duration_ms > self._step_duration_budget:
            self._check_threshold(
                BudgetType.STEP_DURATION, duration_ms, self._step_duration_budget
            )

    def _check_threshold(self, budget_type: BudgetType, current: float, limit: float) -> None:
        """Check if a threshold has been breached."""
        if limit <= 0:
            return

        percent = (current / limit) * 100

        if percent >= self._critical_threshold:
            level = "critical"
        elif percent >= self._warning_threshold:
            level = "warning"
        else:
            return

        alert = BudgetAlert(
            budget_type=budget_type,
            level=level,
            message=f"{budget_type.value} budget {level}: {percent:.1f}% used ({current}/{limit})",
            percent_used=percent,
            current=current,
            limit=limit,
        )
        self._alerts.append(alert)

        if self._on_alert:
            try:
                self._on_alert(alert)
            except Exception as e:
                logger.error("Alert callback error: %s", e)

        logger.warning("Budget %s %s: %.1f%% used", budget_type.value, level, percent)

    def _take_enforcement_action(
        self,
        action: EnforcementAction,
        budget_type: BudgetType,
        iteration: int,
        current: float,
        limit: float,
    ) -> None:
        """Take an enforcement action."""
        entry = {
            "action": action.value,
            "budget_type": budget_type.value,
            "iteration": iteration,
            "current": current,
            "limit": limit,
            "timestamp": datetime.utcnow().isoformat(),
        }
        self._enforcement_log.append(entry)

        if action == EnforcementAction.LOG:
            logger.warning("Budget enforcement: %s at iteration %d (%.1f%%)",
                          budget_type.value, iteration, (current / max(limit, 0.001)) * 100)
        elif action == EnforcementAction.PAUSE:
            self._paused = True
            logger.warning("Loop paused due to %s budget", budget_type.value)
        elif action == EnforcementAction.ABORT:
            self._abort_requested = True
            logger.warning("Loop abort requested due to %s budget", budget_type.value)
        elif action == EnforcementAction.CHECKPOINT:
            logger.info("Checkpoint requested due to %s budget", budget_type.value)

        violation = BudgetViolation(
            budget_type=budget_type,
            threshold=limit,
            current=current,
            percent_used=(current / max(limit, 0.001)) * 100,
            action_taken=action,
            iteration=iteration,
        )
        self._violations.append(violation)

        if self._on_violation:
            try:
                self._on_violation(violation)
            except Exception as e:
                logger.error("Violation callback error: %s", e)

    def on_step_pre(self, state: Dict[str, Any], iteration: int) -> Dict[str, Any]:
        """Policy hook: called before each step."""
        self.record_iteration()

        if self._abort_requested:
            raise BudgetExceededError(BudgetType.ITERATION, self._iterations_used, self._iteration_budget)

        if self._paused:
            logger.info("Loop paused, waiting...")
            state["_budget_paused"] = True

        return {"state": state}

    def on_step_post(self, state: Dict[str, Any], iteration: int, **kwargs: Any) -> Dict[str, Any]:
        """Policy hook: called after each step."""
        tokens = state.get("_step_tokens", 0)
        if tokens > 0:
            self.record_tokens(input_tokens=tokens)
        cost = state.get("_step_cost", 0.0)
        if cost > 0:
            self.record_cost(cost)
        duration = state.get("_step_duration_ms", 0.0)
        if duration > 0:
            self.record_step_duration(duration)
        return {"state": state}

    def on_error(self, state: Dict[str, Any], iteration: int, error: Exception) -> Dict[str, Any]:
        """Policy hook: called on step error."""
        return {"state": state, "retry": False}

    def check_budget(self) -> bool:
        """Check if any budget is exceeded. Returns True if over budget."""
        if self._tokens_used >= self._token_budget:
            self._take_enforcement_action(
                EnforcementAction.ABORT, BudgetType.TOKEN,
                self._iterations_used, self._tokens_used, self._token_budget,
            )
            return True
        if self._cost_used >= self._cost_budget:
            self._take_enforcement_action(
                EnforcementAction.ABORT, BudgetType.COST,
                self._iterations_used, self._cost_used, self._cost_budget,
            )
            return True
        if self._check_time_exceeded():
            elapsed = time.time() - self._start_time if self._start_time else 0
            self._take_enforcement_action(
                EnforcementAction.ABORT, BudgetType.TIME,
                self._iterations_used, elapsed, self._time_budget,
            )
            return True
        if self._iterations_used >= self._iteration_budget:
            self._take_enforcement_action(
                EnforcementAction.ABORT, BudgetType.ITERATION,
                self._iterations_used, self._iterations_used, self._iteration_budget,
            )
            return True
        return False

    def resume(self) -> None:
        """Resume a paused budget."""
        self._paused = False
        logger.info("Budget policy resumed")

    def get_usage(self) -> BudgetUsage:
        """Get current budget usage."""
        elapsed = time.time() - self._start_time if self._start_time else 0.0
        avg_step = (
            sum(self._step_durations) / len(self._step_durations)
            if self._step_durations else 0.0
        )
        return BudgetUsage(
            tokens_used=self._tokens_used,
            tokens_budget=self._token_budget,
            cost_used=self._cost_used,
            cost_budget=self._cost_budget,
            time_used_seconds=elapsed,
            time_budget=self._time_budget,
            iterations_used=self._iterations_used,
            iterations_budget=self._iteration_budget,
            step_duration_ms=avg_step,
            step_duration_budget=self._step_duration_budget,
        )

    def get_remaining(self) -> Dict[str, float]:
        """Get remaining budget in each category."""
        elapsed = time.time() - self._start_time if self._start_time else 0.0
        return {
            "tokens": max(0, self._token_budget - self._tokens_used),
            "cost": max(0, self._cost_budget - self._cost_used),
            "time": max(0, self._time_budget - elapsed),
            "iterations": max(0, self._iteration_budget - self._iterations_used),
        }

    def get_alerts(self, level: Optional[str] = None) -> List[BudgetAlert]:
        """Get budget alerts."""
        if level:
            return [a for a in self._alerts if a.level == level]
        return list(self._alerts)

    def get_violations(self) -> List[BudgetViolation]:
        """Get budget violations."""
        return list(self._violations)

    def get_enforcement_log(self) -> List[Dict[str, Any]]:
        """Get enforcement action log."""
        return list(self._enforcement_log)

    def get_usage_dict(self) -> Dict[str, Any]:
        """Get usage as a dictionary."""
        return self.get_usage().to_dict()

    def get_summary(self) -> Dict[str, Any]:
        """Get a summary of the budget policy."""
        return {
            "budgets": self.get_usage_dict(),
            "remaining": self.get_remaining(),
            "alerts_count": len(self._alerts),
            "violations_count": len(self._violations),
            "is_over_budget": self.is_over_budget,
            "is_paused": self._paused,
            "abort_requested": self._abort_requested,
        }

    def reset(self) -> None:
        """Reset all tracking data."""
        self._tokens_used = 0
        self._cost_used = 0.0
        self._start_time = None
        self._iterations_used = 0
        self._step_durations.clear()
        self._violations.clear()
        self._alerts.clear()
        self._enforcement_log.clear()
        self._paused = False
        self._abort_requested = False

    def to_dict(self) -> Dict[str, Any]:
        """Serialize policy state."""
        return {
            "config": {
                "token_budget": self._token_budget,
                "cost_budget": self._cost_budget,
                "time_budget": self._time_budget,
                "iteration_budget": self._iteration_budget,
                "warning_threshold": self._warning_threshold,
                "critical_threshold": self._critical_threshold,
            },
            "usage": self.get_usage_dict(),
            "summary": self.get_summary(),
        }

    def __repr__(self) -> str:
        usage = self.get_usage()
        return (
            f"BudgetPolicy(tokens={usage.tokens_used}/{usage.tokens_budget}, "
            f"cost=${usage.cost_used:.4f}/{usage.cost_budget}, "
            f"iterations={usage.iterations_used}/{usage.iterations_budget})"
        )
