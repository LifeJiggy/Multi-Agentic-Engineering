"""
Agent finish hooks for the Multi-Agent Engineering System.

Provides hooks that execute when an agent finishes: memory persistence,
metrics recording, result validation, cleanup, and notifications.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Set,
    Tuple,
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


@dataclass
class AgentResult:
    """Result information from an agent execution."""

    success: bool
    output: Any = None
    error: Optional[str] = None
    duration_seconds: float = 0.0
    tokens_used: int = 0
    cost: float = 0.0
    api_calls: int = 0
    tool_uses: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SessionSummary:
    """Summary of a completed agent session."""

    session_id: str
    agent_id: str
    agent_type: str
    start_time: float
    end_time: float
    duration_seconds: float
    success: bool
    tokens_used: int
    cost: float
    api_calls: int
    tool_uses: int
    memory_items_persisted: int
    errors_encountered: int


class MemoryPersistenceHook(BaseHook[Dict[str, Any]]):
    """Persists agent memory to long-term storage.

    Saves session context, learned information, and important
    interactions for future reference.
    """

    def __init__(
        self,
        memory_store: Optional[Any] = None,
        persist_short_term: bool = True,
        persist_long_term: bool = True,
        extract_learnings: bool = True,
        learning_extractor: Optional[Callable[[Dict[str, Any]], List[Dict[str, Any]]]] = None,
        priority: HookPriority = HookPriority.HIGH,
    ) -> None:
        super().__init__(name="MemoryPersistence", priority=priority)
        self._memory_store = memory_store
        self._persist_short_term = persist_short_term
        self._persist_long_term = persist_long_term
        self._extract_learnings = extract_learnings
        self._learning_extractor = learning_extractor
        self._persisted_items: int = 0
        self._sessions_persisted: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_AGENT_FINISH

    def _persist_short_term_memory(
        self, session_id: str, data: Dict[str, Any]
    ) -> int:
        """Persist short-term memory items."""
        if not self._persist_short_term or not self._memory_store:
            return 0

        items = data.get("session_memories", [])
        if not items:
            return 0

        count = 0
        try:
            if hasattr(self._memory_store, "save_short_term"):
                for item in items:
                    self._memory_store.save_short_term(session_id, item)
                    count += 1
        except Exception as exc:
            self._logger.warning("Failed to persist short-term memory: %s", exc)
        return count

    def _persist_long_term_memory(
        self, agent_id: str, data: Dict[str, Any]
    ) -> int:
        """Persist long-term memory items."""
        if not self._persist_long_term or not self._memory_store:
            return 0

        items = data.get("long_term_memories", [])
        if not items:
            return 0

        count = 0
        try:
            if hasattr(self._memory_store, "save_long_term"):
                for item in items:
                    self._memory_store.save_long_term(agent_id, item)
                    count += 1
        except Exception as exc:
            self._logger.warning("Failed to persist long-term memory: %s", exc)
        return count

    def _extract_session_learnings(self, data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Extract learnings from the session."""
        if not self._extract_learnings:
            return []

        if self._learning_extractor:
            try:
                return self._learning_extractor(data)
            except Exception as exc:
                self._logger.warning("Learning extraction failed: %s", exc)

        learnings = []
        conversations = data.get("conversations", [])
        for conv in conversations:
            if isinstance(conv, dict) and conv.get("importance", 0) > 0.7:
                learnings.append({
                    "type": "conversation_insight",
                    "content": conv.get("content", ""),
                    "timestamp": time.time(),
                    "importance": conv.get("importance", 0.5),
                })

        return learnings

    def _persist_learnings(
        self, agent_id: str, learnings: List[Dict[str, Any]]
    ) -> int:
        """Persist extracted learnings."""
        if not learnings or not self._memory_store:
            return 0

        count = 0
        try:
            if hasattr(self._memory_store, "save_long_term"):
                for learning in learnings:
                    self._memory_store.save_long_term(agent_id, learning)
                    count += 1
        except Exception as exc:
            self._logger.warning("Failed to persist learnings: %s", exc)
        return count

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Persist agent memory."""
        session_id = context.session_id or data.get("session_id", "")
        agent_id = context.agent_id or data.get("agent_id", "")

        short_term_count = self._persist_short_term_memory(session_id, data)
        long_term_count = self._persist_long_term_memory(agent_id, data)

        learnings = self._extract_session_learnings(data)
        learnings_count = self._persist_learnings(agent_id, learnings)

        total_persisted = short_term_count + long_term_count + learnings_count
        self._persisted_items += total_persisted
        self._sessions_persisted += 1

        data["memory_persistence"] = {
            "short_term_persisted": short_term_count,
            "long_term_persisted": long_term_count,
            "learnings_persisted": learnings_count,
            "total_persisted": total_persisted,
        }

        self._logger.info(
            "Memory persisted: session=%s short=%d long=%d learnings=%d",
            session_id,
            short_term_count,
            long_term_count,
            learnings_count,
        )

        return HookResult.ok(
            data=data,
            items_persisted=total_persisted,
            learnings_count=learnings_count,
        )

    @property
    def persistence_stats(self) -> Dict[str, Any]:
        """Persistence statistics."""
        return {
            "total_persisted": self._persisted_items,
            "sessions_persisted": self._sessions_persisted,
        }


class MetricsRecordingHook(BaseHook[Dict[str, Any]]):
    """Records detailed metrics from the agent execution.

    Captures performance data, resource usage, and execution
    statistics for monitoring and optimization.
    """

    def __init__(
        self,
        metrics_store: Optional[Any] = None,
        record_token_usage: bool = True,
        record_timing: bool = True,
        record_tool_usage: bool = True,
        custom_metrics: Optional[List[Callable[[Dict[str, Any]], Dict[str, Any]]]] = None,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None:
        super().__init__(name="MetricsRecording", priority=priority)
        self._metrics_store = metrics_store
        self._record_token_usage = record_token_usage
        self._record_timing = record_timing
        self._record_tool_usage = record_tool_usage
        self._custom_metrics = custom_metrics or []
        self._total_sessions_recorded: int = 0
        self._total_metrics_points: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_AGENT_FINISH

    def _build_metrics(self, data: Dict[str, Any], context: HookContext) -> Dict[str, Any]:
        """Build metrics record from session data."""
        metrics = {
            "session_id": context.session_id,
            "agent_id": context.agent_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": "agent_finish",
        }

        if self._record_token_usage:
            metrics["tokens"] = {
                "input": data.get("input_tokens", 0),
                "output": data.get("output_tokens", 0),
                "total": data.get("total_tokens", 0),
            }

        if self._record_timing:
            start_time = data.get("start_time", time.time())
            end_time = time.time()
            metrics["timing"] = {
                "start_time": start_time,
                "end_time": end_time,
                "duration_seconds": end_time - start_time,
            }
            api_latencies = data.get("api_latencies", [])
            if api_latencies:
                metrics["timing"]["avg_api_latency_ms"] = (
                    sum(api_latencies) / len(api_latencies)
                )
                metrics["timing"]["max_api_latency_ms"] = max(api_latencies)
                metrics["timing"]["min_api_latency_ms"] = min(api_latencies)

        if self._record_tool_usage:
            tool_calls = data.get("tool_calls", [])
            tool_stats: Dict[str, int] = defaultdict(int)
            for call in tool_calls:
                tool_name = call.get("tool_name", "unknown") if isinstance(call, dict) else "unknown"
                tool_stats[tool_name] += 1
            metrics["tool_usage"] = dict(tool_stats)
            metrics["tool_count"] = len(tool_calls)

        metrics["success"] = data.get("success", True)
        metrics["error_count"] = len(data.get("errors", []))
        metrics["cost"] = data.get("cost", 0.0)

        return metrics

    def _apply_custom_metrics(
        self, metrics: Dict[str, Any], data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Apply custom metrics extractors."""
        for extractor in self._custom_metrics:
            try:
                custom = extractor(data)
                metrics["custom"] = metrics.get("custom", {})
                metrics["custom"].update(custom)
            except Exception as exc:
                self._logger.warning("Custom metrics extractor failed: %s", exc)
        return metrics

    def _store_metrics(self, metrics: Dict[str, Any]) -> None:
        """Store metrics to the configured store."""
        if not self._metrics_store:
            return
        try:
            if hasattr(self._metrics_store, "record"):
                self._metrics_store.record(metrics)
                self._total_metrics_points += 1
        except Exception as exc:
            self._logger.warning("Failed to store metrics: %s", exc)

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Record session metrics."""
        metrics = self._build_metrics(data, context)
        metrics = self._apply_custom_metrics(metrics, data)

        self._store_metrics(metrics)
        self._total_sessions_recorded += 1

        data["session_metrics"] = metrics

        self._logger.info(
            "Metrics recorded: session=%s duration=%.1fs tokens=%d cost=$%.4f",
            context.session_id,
            metrics.get("timing", {}).get("duration_seconds", 0),
            metrics.get("tokens", {}).get("total", 0),
            metrics.get("cost", 0),
        )

        return HookResult.ok(
            data=data,
            metrics_recorded=True,
            metrics_summary={
                "duration": metrics.get("timing", {}).get("duration_seconds", 0),
                "tokens": metrics.get("tokens", {}).get("total", 0),
                "tools": metrics.get("tool_count", 0),
            },
        )

    @property
    def recording_stats(self) -> Dict[str, Any]:
        """Recording statistics."""
        return {
            "total_sessions_recorded": self._total_sessions_recorded,
            "total_metrics_points": self._total_metrics_points,
        }


class ResultValidationHook(BaseHook[Dict[str, Any]]):
    """Validates the final result of an agent session.

    Checks result completeness, correctness, and quality before
    returning to the caller.
    """

    def __init__(
        self,
        required_fields: Optional[List[str]] = None,
        result_validators: Optional[List[Callable[[Dict[str, Any]], List[str]]]] = None,
        min_output_length: int = 1,
        max_output_length: int = 1000000,
        priority: HookPriority = HookPriority.HIGH,
    ) -> None:
        super().__init__(name="ResultValidation", priority=priority)
        self._required_fields = required_fields or []
        self._result_validators = result_validators or []
        self._min_output_length = min_output_length
        self._max_output_length = max_output_length
        self._validation_successes: int = 0
        self._validation_failures: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_AGENT_FINISH

    def _validate_required_fields(self, data: Dict[str, Any]) -> List[str]:
        """Check for required output fields."""
        errors = []
        for field_name in self._required_fields:
            if field_name not in data:
                errors.append(f"Missing required field: {field_name}")
        return errors

    def _validate_output_length(self, data: Dict[str, Any]) -> List[str]:
        """Validate output length constraints."""
        errors = []
        output = data.get("output", "")
        if isinstance(output, str):
            if len(output) < self._min_output_length:
                errors.append(
                    f"Output too short: {len(output)} < {self._min_output_length}"
                )
            if len(output) > self._max_output_length:
                errors.append(
                    f"Output too long: {len(output)} > {self._max_output_length}"
                )
        return errors

    def _run_custom_validators(self, data: Dict[str, Any]) -> List[str]:
        """Run custom validation functions."""
        errors = []
        for validator in self._result_validators:
            try:
                validator_errors = validator(data)
                errors.extend(validator_errors)
            except Exception as exc:
                errors.append(f"Validator error: {exc}")
        return errors

    def _check_success_consistency(self, data: Dict[str, Any]) -> List[str]:
        """Check that success flag is consistent with output/errors."""
        warnings = []
        success = data.get("success", True)
        has_error = bool(data.get("error"))
        has_output = bool(data.get("output"))

        if success and has_error:
            warnings.append("Success flag is True but error is present")
        if not success and not has_error:
            warnings.append("Success flag is False but no error provided")
        if not success and not has_output:
            warnings.append("Success flag is False and no output provided")

        return warnings

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Validate the agent result."""
        errors: List[str] = []
        warnings: List[str] = []

        errors.extend(self._validate_required_fields(data))
        errors.extend(self._validate_output_length(data))
        errors.extend(self._run_custom_validators(data))
        warnings.extend(self._check_success_consistency(data))

        if errors:
            self._validation_failures += 1
            self._logger.warning(
                "Result validation failed: %s", "; ".join(errors)
            )
            return HookResult.fail(
                f"Result validation failed: {'; '.join(errors)}",
                validation_errors=errors,
                validation_warnings=warnings,
            )

        self._validation_successes += 1
        data["validation_warnings"] = warnings
        data["result_validated"] = True

        return HookResult.ok(
            data=data,
            validated=True,
            warnings=warnings,
        )

    @property
    def validation_stats(self) -> Dict[str, Any]:
        """Validation statistics."""
        total = self._validation_successes + self._validation_failures
        return {
            "successes": self._validation_successes,
            "failures": self._validation_failures,
            "total": total,
            "success_rate": self._validation_successes / max(1, total),
        }


class CleanupHook(BaseHook[Dict[str, Any]]):
    """Performs cleanup when an agent finishes.

    Releases resources, clears temporary data, and performs
    housekeeping tasks.
    """

    def __init__(
        self,
        cleanup_callbacks: Optional[List[Callable[[str], None]]] = None,
        clear_temp_files: bool = True,
        release_locks: bool = True,
        flush_buffers: bool = True,
        priority: HookPriority = HookPriority.LOW,
    ) -> None:
        super().__init__(name="Cleanup", priority=priority)
        self._cleanup_callbacks = cleanup_callbacks or []
        self._clear_temp_files = clear_temp_files
        self._release_locks = release_locks
        self._flush_buffers = flush_buffers
        self._cleanup_count: int = 0
        self._cleanup_errors: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_AGENT_FINISH

    def _run_cleanup_callbacks(self, session_id: str) -> None:
        """Execute registered cleanup callbacks."""
        for callback in self._cleanup_callbacks:
            try:
                callback(session_id)
            except Exception as exc:
                self._cleanup_errors += 1
                self._logger.warning("Cleanup callback failed: %s", exc)

    def _clear_session_temp_files(self, data: Dict[str, Any]) -> int:
        """Clear temporary files created during the session."""
        if not self._clear_temp_files:
            return 0

        temp_files = data.get("temp_files", [])
        if not temp_files:
            return 0

        import os
        cleared = 0
        for file_path in temp_files:
            try:
                if os.path.exists(file_path):
                    os.remove(file_path)
                    cleared += 1
            except Exception as exc:
                self._logger.debug("Failed to remove temp file %s: %s", file_path, exc)
        return cleared

    def _release_session_locks(self, data: Dict[str, Any]) -> int:
        """Release locks held by the session."""
        if not self._release_locks:
            return 0

        locks = data.get("held_locks", [])
        if not locks:
            return 0

        released = 0
        for lock_info in locks:
            try:
                lock = lock_info.get("lock") if isinstance(lock_info, dict) else lock_info
                if hasattr(lock, "release"):
                    lock.release()
                    released += 1
            except Exception as exc:
                self._logger.debug("Failed to release lock: %s", exc)
        return released

    def _flush_session_buffers(self, data: Dict[str, Any]) -> int:
        """Flush any pending buffers."""
        if not self._flush_buffers:
            return 0

        buffers = data.get("buffers", [])
        flushed = 0
        for buffer in buffers:
            try:
                if hasattr(buffer, "flush"):
                    buffer.flush()
                    flushed += 1
            except Exception as exc:
                self._logger.debug("Failed to flush buffer: %s", exc)
        return flushed

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Perform session cleanup."""
        session_id = context.session_id or data.get("session_id", "")

        self._run_cleanup_callbacks(session_id)
        files_cleared = self._clear_session_temp_files(data)
        locks_released = self._release_session_locks(data)
        buffers_flushed = self._flush_session_buffers(data)

        self._cleanup_count += 1

        cleanup_summary = {
            "files_cleared": files_cleared,
            "locks_released": locks_released,
            "buffers_flushed": buffers_flushed,
        }

        data["cleanup_summary"] = cleanup_summary

        self._logger.info(
            "Cleanup completed: session=%s files=%d locks=%d buffers=%d",
            session_id,
            files_cleared,
            locks_released,
            buffers_flushed,
        )

        return HookResult.ok(
            data=data,
            cleanup_summary=cleanup_summary,
        )

    @property
    def cleanup_stats(self) -> Dict[str, Any]:
        """Cleanup statistics."""
        return {
            "total_cleanups": self._cleanup_count,
            "cleanup_errors": self._cleanup_errors,
        }


class NotificationHook(BaseHook[Dict[str, Any]]):
    """Sends notifications when an agent finishes.

    Notifies external systems, users, or parent agents about
    the agent's completion status.
    """

    def __init__(
        self,
        notification_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        notify_on_success: bool = True,
        notify_on_failure: bool = True,
        include_output_summary: bool = True,
        priority: HookPriority = HookPriority.LOW,
    ) -> None:
        super().__init__(name="Notification", priority=priority)
        self._notification_callback = notification_callback
        self._notify_on_success = notify_on_success
        self._notify_on_failure = notify_on_failure
        self._include_output_summary = include_output_summary
        self._notifications_sent: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_AGENT_FINISH

    def _should_notify(self, data: Dict[str, Any]) -> bool:
        """Determine if a notification should be sent."""
        success = data.get("success", True)
        if success and not self._notify_on_success:
            return False
        if not success and not self._notify_on_failure:
            return False
        return True

    def _build_notification(self, data: Dict[str, Any], context: HookContext) -> Dict[str, Any]:
        """Build the notification payload."""
        notification = {
            "type": "agent_finish",
            "session_id": context.session_id,
            "agent_id": context.agent_id,
            "success": data.get("success", True),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "duration_seconds": data.get("duration_seconds", 0),
            "tokens_used": data.get("total_tokens", 0),
            "cost": data.get("cost", 0),
        }

        if self._include_output_summary:
            output = data.get("output", "")
            if isinstance(output, str):
                notification["output_summary"] = output[:500]
            elif output is not None:
                notification["output_summary"] = str(output)[:500]

        if data.get("error"):
            notification["error"] = str(data["error"])[:500]

        return notification

    def _send_notification(self, notification: Dict[str, Any]) -> None:
        """Send the notification."""
        if self._notification_callback:
            try:
                self._notification_callback(notification)
                self._notifications_sent += 1
            except Exception as exc:
                self._logger.warning("Notification callback failed: %s", exc)

        self._logger.info(
            "Agent finished notification: session=%s success=%s duration=%.1fs",
            notification.get("session_id"),
            notification.get("success"),
            notification.get("duration_seconds", 0),
        )

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Send completion notification."""
        if not self._should_notify(data):
            return HookResult.ok(data=data, notification_skipped=True)

        notification = self._build_notification(data, context)
        self._send_notification(notification)

        data["notification_sent"] = True
        data["notification"] = notification

        return HookResult.ok(
            data=data,
            notification_sent=True,
        )

    @property
    def notification_stats(self) -> Dict[str, Any]:
        """Notification statistics."""
        return {
            "notifications_sent": self._notifications_sent,
        }


class SessionSummaryHook(BaseHook[Dict[str, Any]]):
    """Generates a comprehensive summary of the agent session.

    Compiles all session data into a structured summary for
    reporting and analysis.
    """

    def __init__(
        self,
        include_memory_stats: bool = True,
        include_tool_stats: bool = True,
        include_error_stats: bool = True,
        summary_store: Optional[Any] = None,
        priority: HookPriority = HookPriority.BACKGROUND,
    ) -> None:
        super().__init__(name="SessionSummary", priority=priority)
        self._include_memory_stats = include_memory_stats
        self._include_tool_stats = include_tool_stats
        self._include_error_stats = include_error_stats
        self._summary_store = summary_store
        self._summaries_generated: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_AGENT_FINISH

    def _build_summary(self, data: Dict[str, Any], context: HookContext) -> SessionSummary:
        """Build a session summary."""
        start_time = data.get("start_time", time.time())
        end_time = time.time()

        return SessionSummary(
            session_id=context.session_id or data.get("session_id", ""),
            agent_id=context.agent_id or data.get("agent_id", ""),
            agent_type=data.get("agent_type", "default"),
            start_time=start_time,
            end_time=end_time,
            duration_seconds=end_time - start_time,
            success=data.get("success", True),
            tokens_used=data.get("total_tokens", 0),
            cost=data.get("cost", 0),
            api_calls=data.get("api_calls", 0),
            tool_uses=len(data.get("tool_calls", [])),
            memory_items_persisted=data.get("memory_persistence", {}).get("total_persisted", 0),
            errors_encountered=len(data.get("errors", [])),
        )

    def _build_detailed_stats(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Build detailed statistics."""
        stats: Dict[str, Any] = {}

        if self._include_memory_stats:
            memory = data.get("memory_persistence", {})
            stats["memory"] = {
                "short_term_persisted": memory.get("short_term_persisted", 0),
                "long_term_persisted": memory.get("long_term_persisted", 0),
                "learnings_persisted": memory.get("learnings_persisted", 0),
            }

        if self._include_tool_stats:
            tool_calls = data.get("tool_calls", [])
            tool_counts: Dict[str, int] = defaultdict(int)
            for call in tool_calls:
                name = call.get("tool_name", "unknown") if isinstance(call, dict) else "unknown"
                tool_counts[name] += 1
            stats["tools"] = {
                "total_calls": len(tool_calls),
                "unique_tools": len(tool_counts),
                "calls_by_tool": dict(tool_counts),
            }

        if self._include_error_stats:
            errors = data.get("errors", [])
            stats["errors"] = {
                "total": len(errors),
                "by_category": dict(defaultdict(
                    int, **{e.get("category", "unknown"): 1 for e in errors if isinstance(e, dict)}
                )),
            }

        return stats

    def _store_summary(self, summary: SessionSummary) -> None:
        """Store the summary if a store is configured."""
        if not self._summary_store:
            return
        try:
            if hasattr(self._summary_store, "save_summary"):
                self._summary_store.save_summary(summary.__dict__)
        except Exception as exc:
            self._logger.warning("Failed to store summary: %s", exc)

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Generate and store session summary."""
        summary = self._build_summary(data, context)
        detailed_stats = self._build_detailed_stats(data)

        summary_dict = summary.__dict__
        summary_dict["detailed_stats"] = detailed_stats

        self._store_summary(summary)
        self._summaries_generated += 1

        data["session_summary"] = summary_dict

        self._logger.info(
            "Session summary: id=%s success=%s duration=%.1fs tokens=%d cost=$%.4f tools=%d errors=%d",
            summary.session_id,
            summary.success,
            summary.duration_seconds,
            summary.tokens_used,
            summary.cost,
            summary.tool_uses,
            summary.errors_encountered,
        )

        return HookResult.ok(
            data=data,
            summary=summary_dict,
        )

    @property
    def summary_stats(self) -> Dict[str, Any]:
        """Summary generation statistics."""
        return {
            "summaries_generated": self._summaries_generated,
        }


class ResultTransformHook(BaseHook[Dict[str, Any]]):
    """Transforms the final result before returning to the caller.

    Applies post-processing, formatting, and enrichment to the
    agent's output.
    """

    def __init__(
        self,
        transformers: Optional[List[Callable[[Dict[str, Any]], Dict[str, Any]]]] = None,
        format_output: bool = False,
        include_metadata: bool = True,
        strip_empty_fields: bool = True,
        priority: HookPriority = HookPriority.LOW,
    ) -> None:
        super().__init__(name="ResultTransform", priority=priority)
        self._transformers = transformers or []
        self._format_output = format_output
        self._include_metadata = include_metadata
        self._strip_empty_fields = strip_empty_fields
        self._transformation_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_AGENT_FINISH

    def _format_output_text(self, text: str) -> str:
        """Format the output text."""
        if not self._format_output:
            return text
        import re
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = text.strip()
        return text

    def _strip_empty(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Remove empty fields from the result."""
        if not self._strip_empty_fields:
            return data
        return {k: v for k, v in data.items() if v is not None and v != "" and v != []}

    def _add_metadata(self, data: Dict[str, Any], context: HookContext) -> Dict[str, Any]:
        """Add metadata to the result."""
        if not self._include_metadata:
            return data
        data["result_metadata"] = {
            "processed_at": datetime.now(timezone.utc).isoformat(),
            "hook_id": context.hook_id,
            "session_id": context.session_id,
        }
        return data

    def _apply_transformers(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Apply custom transformers."""
        result = data
        for transformer in self._transformers:
            try:
                transformed = transformer(result)
                if transformed is not None:
                    result = transformed
            except Exception as exc:
                self._logger.warning("Result transformer failed: %s", exc)
        return result

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Transform the final result."""
        result = dict(data)

        if "output" in result and isinstance(result["output"], str):
            result["output"] = self._format_output_text(result["output"])

        result = self._apply_transformers(result)
        result = self._strip_empty(result)
        result = self._add_metadata(result, context)

        self._transformation_count += 1
        data.update(result)

        return HookResult.ok(
            data=data,
            modified=True,
            transformation_count=self._transformation_count,
        )

    @property
    def transform_stats(self) -> Dict[str, Any]:
        """Transformation statistics."""
        return {
            "total_transformations": self._transformation_count,
        }
