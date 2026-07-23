"""
Rule audit trail for the Multi-Agent Engineering System.

Provides audit logging, query/search, compliance reporting, retention/cleanup,
and visualization export for all rule evaluations and guardrail decisions.

Usage:
    logger = AuditLogger()
    logger.log_evaluation(report)
    results = logger.search(agent_id="agent_1", since=time.time() - 3600)
    report = logger.compliance_report(start_time=..., end_time=...)
"""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import shutil
import threading
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from pathlib import Path
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    IO,
    Iterator,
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

class AuditEventType(Enum):
    """Types of audit events."""
    RULE_EVALUATION = "rule_evaluation"
    RULE_PASS = "rule_pass"
    RULE_FAIL = "rule_fail"
    GUARDRAIL_CHECK = "guardrail_check"
    GUARDRAIL_BLOCK = "guardrail_block"
    POLICY_DECISION = "policy_decision"
    POLICY_DENY = "policy_deny"
    PII_DETECTED = "pii_detected"
    INJECTION_DETECTED = "injection_detected"
    COMPLIANCE_VIOLATION = "compliance_violation"
    SYSTEM_ERROR = "system_error"
    CONFIG_CHANGE = "config_change"


class Severity(Enum):
    """Severity of audit events."""
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class RetentionAction(Enum):
    """Actions to take when retention expires."""
    DELETE = "delete"
    ARCHIVE = "archive"
    COMPRESS = "compress"
    ANONYMIZE = "anonymize"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class AuditEvent:
    """Single audit event."""
    event_id: str
    event_type: AuditEventType
    timestamp: float
    agent_id: str = ""
    session_id: str = ""
    rule_id: str = ""
    rule_name: str = ""
    verdict: str = ""
    severity: Severity = Severity.INFO
    details: Dict[str, Any] = field(default_factory=dict)
    duration_ms: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "event_type": self.event_type.value,
            "timestamp": self.timestamp,
            "datetime": datetime.fromtimestamp(self.timestamp, tz=timezone.utc).isoformat(),
            "agent_id": self.agent_id,
            "session_id": self.session_id,
            "rule_id": self.rule_id,
            "rule_name": self.rule_name,
            "verdict": self.verdict,
            "severity": self.severity.value,
            "details": self.details,
            "duration_ms": round(self.duration_ms, 3),
            "metadata": self.metadata,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), default=str)


@dataclass
class AuditQuery:
    """Parameters for querying audit events."""
    event_types: Optional[List[AuditEventType]] = None
    agent_id: Optional[str] = None
    session_id: Optional[str] = None
    rule_id: Optional[str] = None
    severity: Optional[Severity] = None
    verdict: Optional[str] = None
    since: Optional[float] = None
    until: Optional[float] = None
    limit: int = 1000
    offset: int = 0
    order_by: str = "timestamp"
    ascending: bool = False


@dataclass
class ComplianceReport:
    """Generated compliance report."""
    report_id: str
    generated_at: float
    start_time: float
    end_time: float
    total_events: int = 0
    events_by_type: Dict[str, int] = field(default_factory=dict)
    events_by_severity: Dict[str, int] = field(default_factory=dict)
    events_by_agent: Dict[str, int] = field(default_factory=dict)
    pass_rate: float = 0.0
    fail_rate: float = 0.0
    violation_count: int = 0
    critical_count: int = 0
    avg_duration_ms: float = 0.0
    top_violations: List[Dict[str, Any]] = field(default_factory=list)
    timeline: List[Dict[str, Any]] = field(default_factory=list)
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "report_id": self.report_id,
            "generated_at": datetime.fromtimestamp(self.generated_at, tz=timezone.utc).isoformat(),
            "period": {
                "start": datetime.fromtimestamp(self.start_time, tz=timezone.utc).isoformat(),
                "end": datetime.fromtimestamp(self.end_time, tz=timezone.utc).isoformat(),
            },
            "total_events": self.total_events,
            "events_by_type": self.events_by_type,
            "events_by_severity": self.events_by_severity,
            "events_by_agent": self.events_by_agent,
            "pass_rate": round(self.pass_rate, 4),
            "fail_rate": round(self.fail_rate, 4),
            "violation_count": self.violation_count,
            "critical_count": self.critical_count,
            "avg_duration_ms": round(self.avg_duration_ms, 3),
            "top_violations": self.top_violations,
            "timeline": self.timeline,
        }


@dataclass
class RetentionPolicy:
    """Configuration for audit log retention."""
    max_age_days: int = 90
    max_events: int = 100_000
    action: RetentionAction = RetentionAction.ARCHIVE
    archive_path: Optional[str] = None
    compress_after_days: int = 30
    anonymize_after_days: int = 60


# ---------------------------------------------------------------------------
# Event counter & statistics
# ---------------------------------------------------------------------------

class AuditStats:
    """Thread-safe audit statistics tracker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._total_events = 0
        self._events_by_type: Counter = Counter()
        self._events_by_severity: Counter = Counter()
        self._events_by_agent: Counter = Counter()
        self._events_by_verdict: Counter = Counter()
        self._total_duration_ms = 0.0
        self._hourly_counts: Dict[str, int] = Counter()

    def record(self, event: AuditEvent) -> None:
        hour_key = datetime.fromtimestamp(event.timestamp, tz=timezone.utc).strftime("%Y-%m-%dT%H:00")
        with self._lock:
            self._total_events += 1
            self._events_by_type[event.event_type.value] += 1
            self._events_by_severity[event.severity.value] += 1
            if event.agent_id:
                self._events_by_agent[event.agent_id] += 1
            if event.verdict:
                self._events_by_verdict[event.verdict] += 1
            self._total_duration_ms += event.duration_ms
            self._hourly_counts[hour_key] += 1

    @property
    def total_events(self) -> int:
        with self._lock:
            return self._total_events

    def get_summary(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "total_events": self._total_events,
                "by_type": dict(self._events_by_type),
                "by_severity": dict(self._events_by_severity),
                "by_agent": dict(self._events_by_agent),
                "by_verdict": dict(self._events_by_verdict),
                "avg_duration_ms": (
                    round(self._total_duration_ms / self._total_events, 3)
                    if self._total_events > 0 else 0.0
                ),
            }

    def get_hourly_counts(self, hours: int = 24) -> List[Dict[str, Any]]:
        with self._lock:
            items = sorted(self._hourly_counts.items())[-hours:]
            return [{"hour": h, "count": c} for h, c in items]

    def reset(self) -> None:
        with self._lock:
            self._total_events = 0
            self._events_by_type.clear()
            self._events_by_severity.clear()
            self._events_by_agent.clear()
            self._events_by_verdict.clear()
            self._total_duration_ms = 0.0
            self._hourly_counts.clear()


# ---------------------------------------------------------------------------
# Audit Logger
# ---------------------------------------------------------------------------

class AuditLogger:
    """Central audit logging system with persistence, search, and reporting."""

    def __init__(
        self,
        log_dir: Optional[Union[str, Path]] = None,
        retention: Optional[RetentionPolicy] = None,
        max_memory_events: int = 10_000,
        enable_console: bool = False,
    ) -> None:
        self._log_dir = Path(log_dir) if log_dir else None
        self._retention = retention or RetentionPolicy()
        self._max_memory = max_memory_events
        self._enable_console = enable_console
        self._events: List[AuditEvent] = []
        self._stats = AuditStats()
        self._lock = threading.Lock()
        self._event_counter = 0
        self._file_handles: Dict[str, IO] = {}
        self._callbacks: List[Callable[[AuditEvent], None]] = []

        if self._log_dir:
            self._log_dir.mkdir(parents=True, exist_ok=True)

        logger.info("AuditLogger initialized (log_dir=%s)", self._log_dir)

    # -- Event creation helpers ----------------------------------------------

    def _next_event_id(self) -> str:
        self._event_counter += 1
        return f"audit_{self._event_counter:012d}"

    def _create_event(
        self,
        event_type: AuditEventType,
        agent_id: str = "",
        session_id: str = "",
        rule_id: str = "",
        rule_name: str = "",
        verdict: str = "",
        severity: Severity = Severity.INFO,
        details: Optional[Dict[str, Any]] = None,
        duration_ms: float = 0.0,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> AuditEvent:
        return AuditEvent(
            event_id=self._next_event_id(),
            event_type=event_type,
            timestamp=time.time(),
            agent_id=agent_id,
            session_id=session_id,
            rule_id=rule_id,
            rule_name=rule_name,
            verdict=verdict,
            severity=severity,
            details=details or {},
            duration_ms=duration_ms,
            metadata=metadata or {},
        )

    # -- Logging -------------------------------------------------------------

    def log_event(self, event: AuditEvent) -> None:
        with self._lock:
            self._events.append(event)
            self._stats.record(event)

        # Trim memory buffer
        if len(self._events) > self._max_memory:
            with self._lock:
                overflow = len(self._events) - self._max_memory
                self._events = self._events[overflow:]

        # Write to file
        if self._log_dir:
            self._write_to_file(event)

        # Console output
        if self._enable_console:
            level_map = {
                Severity.INFO: logging.INFO,
                Severity.WARNING: logging.WARNING,
                Severity.ERROR: logging.ERROR,
                Severity.CRITICAL: logging.CRITICAL,
            }
            logger.log(
                level_map.get(event.severity, logging.INFO),
                "AUDIT [%s] %s: %s (%s)",
                event.event_type.value, event.agent_id, event.rule_name or event.verdict,
                event.severity.value,
            )

        # Callbacks
        for callback in self._callbacks:
            try:
                callback(event)
            except Exception:
                logger.exception("Audit callback failed")

    def log_evaluation(self, report: Any, agent_id: str = "", session_id: str = "") -> None:
        """Log an evaluation report (from RuleEngine or GuardrailPipeline)."""
        if hasattr(report, "to_dict"):
            report_dict = report.to_dict()
        else:
            report_dict = {"raw": str(report)}

        event_type = AuditEventType.RULE_EVALUATION
        severity = Severity.INFO

        verdict_val = report_dict.get("overall_verdict", report_dict.get("verdict", ""))
        if verdict_val == "fail":
            severity = Severity.WARNING

        event = self._create_event(
            event_type=event_type,
            agent_id=agent_id or report_dict.get("agent_id", ""),
            session_id=session_id,
            verdict=verdict_val,
            severity=severity,
            details=report_dict,
            duration_ms=report_dict.get("total_duration_ms", 0),
        )
        self.log_event(event)

    def log_rule_result(self, result: Any, agent_id: str = "") -> None:
        """Log a single rule result."""
        if hasattr(result, "to_dict"):
            d = result.to_dict()
        else:
            d = {"raw": str(result)}

        verdict = d.get("verdict", "")
        event_type = AuditEventType.RULE_PASS if verdict == "pass" else AuditEventType.RULE_FAIL
        severity = Severity.WARNING if verdict == "fail" else Severity.INFO

        event = self._create_event(
            event_type=event_type,
            agent_id=agent_id,
            rule_id=d.get("rule_id", ""),
            rule_name=d.get("rule_name", ""),
            verdict=verdict,
            severity=severity,
            details=d,
            duration_ms=d.get("duration_ms", 0),
        )
        self.log_event(event)

    def log_guardrail_block(self, result: Any, agent_id: str = "") -> None:
        """Log a guardrail block event."""
        if hasattr(result, "to_dict"):
            d = result.to_dict()
        else:
            d = {"raw": str(result)}

        event = self._create_event(
            event_type=AuditEventType.GUARDRAIL_BLOCK,
            agent_id=agent_id,
            severity=Severity.WARNING,
            details=d,
            duration_ms=d.get("duration_ms", 0),
        )
        self.log_event(event)

    def log_injection(self, text_preview: str, threats: List[Any], agent_id: str = "") -> None:
        event = self._create_event(
            event_type=AuditEventType.INJECTION_DETECTED,
            agent_id=agent_id,
            severity=Severity.CRITICAL,
            details={
                "text_preview": text_preview[:200],
                "threat_count": len(threats),
                "threats": [
                    t.to_dict() if hasattr(t, "to_dict") else str(t)
                    for t in threats[:10]
                ],
            },
        )
        self.log_event(event)

    def log_pii(self, detections: List[Any], agent_id: str = "") -> None:
        event = self._create_event(
            event_type=AuditEventType.PII_DETECTED,
            agent_id=agent_id,
            severity=Severity.WARNING,
            details={
                "detection_count": len(detections),
                "types": [d.pii_type.value if hasattr(d, "pii_type") else str(d) for d in detections],
            },
        )
        self.log_event(event)

    def log_policy_decision(self, result: Any, agent_id: str = "") -> None:
        if hasattr(result, "to_dict"):
            d = result.to_dict()
        else:
            d = {"raw": str(result)}

        decision = d.get("decision", "")
        event_type = AuditEventType.POLICY_DENY if decision != "allow" else AuditEventType.POLICY_DECISION
        severity = Severity.WARNING if decision == "deny" else Severity.INFO

        event = self._create_event(
            event_type=event_type,
            agent_id=agent_id,
            verdict=decision,
            severity=severity,
            details=d,
            duration_ms=d.get("total_duration_ms", 0),
        )
        self.log_event(event)

    def log_config_change(self, change_type: str, details: Dict[str, Any], agent_id: str = "") -> None:
        event = self._create_event(
            event_type=AuditEventType.CONFIG_CHANGE,
            agent_id=agent_id,
            severity=Severity.INFO,
            details={"change_type": change_type, **details},
        )
        self.log_event(event)

    # -- File persistence ----------------------------------------------------

    def _write_to_file(self, event: AuditEvent) -> None:
        if not self._log_dir:
            return
        try:
            date_str = datetime.fromtimestamp(event.timestamp, tz=timezone.utc).strftime("%Y-%m-%d")
            filename = f"audit_{date_str}.jsonl"
            filepath = self._log_dir / filename
            with open(filepath, "a", encoding="utf-8") as f:
                f.write(event.to_json() + "\n")
        except Exception:
            logger.exception("Failed to write audit event to file")

    def _get_file_for_date(self, date_str: str) -> Path:
        if not self._log_dir:
            raise RuntimeError("No log directory configured")
        return self._log_dir / f"audit_{date_str}.jsonl"

    # -- Query / Search ------------------------------------------------------

    def search(self, query: Optional[AuditQuery] = None) -> List[AuditEvent]:
        """Search audit events with optional filters."""
        if query is None:
            query = AuditQuery()

        with self._lock:
            events = list(self._events)

        results = events

        if query.event_types:
            type_values = {et.value for et in query.event_types}
            results = [e for e in results if e.event_type.value in type_values]

        if query.agent_id:
            results = [e for e in results if e.agent_id == query.agent_id]

        if query.session_id:
            results = [e for e in results if e.session_id == query.session_id]

        if query.rule_id:
            results = [e for e in results if e.rule_id == query.rule_id]

        if query.severity:
            results = [e for e in results if e.severity == query.severity]

        if query.verdict:
            results = [e for e in results if e.verdict == query.verdict]

        if query.since is not None:
            results = [e for e in results if e.timestamp >= query.since]

        if query.until is not None:
            results = [e for e in results if e.timestamp <= query.until]

        # Sort
        reverse = not query.ascending
        if query.order_by == "timestamp":
            results.sort(key=lambda e: e.timestamp, reverse=reverse)
        elif query.order_by == "severity":
            severity_order = {Severity.CRITICAL: 4, Severity.ERROR: 3, Severity.WARNING: 2, Severity.INFO: 1}
            results.sort(key=lambda e: severity_order.get(e.severity, 0), reverse=reverse)

        # Paginate
        return results[query.offset:query.offset + query.limit]

    def search_json(self, query_params: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Search using dict parameters and return dicts."""
        event_types = None
        if "event_types" in query_params:
            event_types = [AuditEventType(et) for et in query_params["event_types"]]

        severity = None
        if "severity" in query_params:
            severity = Severity(query_params["severity"])

        query = AuditQuery(
            event_types=event_types,
            agent_id=query_params.get("agent_id"),
            session_id=query_params.get("session_id"),
            rule_id=query_params.get("rule_id"),
            severity=severity,
            verdict=query_params.get("verdict"),
            since=query_params.get("since"),
            until=query_params.get("until"),
            limit=query_params.get("limit", 1000),
            offset=query_params.get("offset", 0),
        )
        return [e.to_dict() for e in self.search(query)]

    def count(self, query: Optional[AuditQuery] = None) -> int:
        return len(self.search(query))

    def get_event(self, event_id: str) -> Optional[AuditEvent]:
        with self._lock:
            for event in self._events:
                if event.event_id == event_id:
                    return event
        return None

    # -- Compliance reporting ------------------------------------------------

    def compliance_report(
        self,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        agent_id: Optional[str] = None,
    ) -> ComplianceReport:
        """Generate a compliance report for the specified time range."""
        start = start_time or 0.0
        end = end_time or time.time()

        query = AuditQuery(since=start, until=end, limit=100000)
        if agent_id:
            query.agent_id = agent_id
        events = self.search(query)

        type_counter: Counter = Counter()
        severity_counter: Counter = Counter()
        agent_counter: Counter = Counter()
        verdict_counter: Counter = Counter()
        violations: List[Dict[str, Any]] = []
        total_duration = 0.0

        for event in events:
            type_counter[event.event_type.value] += 1
            severity_counter[event.severity.value] += 1
            if event.agent_id:
                agent_counter[event.agent_id] += 1
            if event.verdict:
                verdict_counter[event.verdict] += 1
            total_duration += event.duration_ms

            if event.severity in (Severity.WARNING, Severity.ERROR, Severity.CRITICAL):
                violations.append({
                    "event_id": event.event_id,
                    "event_type": event.event_type.value,
                    "severity": event.severity.value,
                    "rule_name": event.rule_name,
                    "details": event.details,
                    "timestamp": event.timestamp,
                })

        total = len(events)
        pass_count = verdict_counter.get("pass", 0)
        fail_count = verdict_counter.get("fail", 0)
        critical_count = severity_counter.get("critical", 0)

        # Top violations
        violation_types: Counter = Counter()
        for v in violations:
            violation_types[v["event_type"]] += 1
        top_violations = [
            {"type": t, "count": c}
            for t, c in violation_types.most_common(10)
        ]

        # Timeline (hourly)
        timeline: Dict[str, int] = Counter()
        for event in events:
            hour_key = datetime.fromtimestamp(event.timestamp, tz=timezone.utc).strftime("%Y-%m-%dT%H:00")
            timeline[hour_key] += 1

        report = ComplianceReport(
            report_id=f"compliance_{int(time.time())}",
            generated_at=time.time(),
            start_time=start,
            end_time=end,
            total_events=total,
            events_by_type=dict(type_counter),
            events_by_severity=dict(severity_counter),
            events_by_agent=dict(agent_counter),
            pass_rate=pass_count / total if total > 0 else 0.0,
            fail_rate=fail_count / total if total > 0 else 0.0,
            violation_count=len(violations),
            critical_count=critical_count,
            avg_duration_ms=total_duration / total if total > 0 else 0.0,
            top_violations=top_violations,
            timeline=[{"hour": h, "count": c} for h, c in sorted(timeline.items())],
        )

        # Persist report
        if self._log_dir:
            report_path = self._log_dir / f"compliance_{report.report_id}.json"
            report_path.write_text(json.dumps(report.to_dict(), indent=2, default=str), encoding="utf-8")

        return report

    # -- Statistics ----------------------------------------------------------

    @property
    def stats(self) -> Dict[str, Any]:
        return self._stats.get_summary()

    def hourly_stats(self, hours: int = 24) -> List[Dict[str, Any]]:
        return self._stats.get_hourly_counts(hours)

    def get_events_by_agent(self) -> Dict[str, int]:
        with self._lock:
            counter: Counter = Counter()
            for event in self._events:
                if event.agent_id:
                    counter[event.agent_id] += 1
            return dict(counter)

    def get_failure_rate(self, agent_id: Optional[str] = None) -> float:
        query = AuditQuery(agent_id=agent_id, limit=100000)
        events = self.search(query)
        if not events:
            return 0.0
        failed = sum(1 for e in events if e.verdict == "fail")
        return failed / len(events)

    # -- Retention / cleanup -------------------------------------------------

    def cleanup(self) -> Dict[str, int]:
        """Apply retention policy — returns counts of affected events."""
        results = {"deleted": 0, "archived": 0, "anonymized": 0}

        if not self._log_dir or not self._log_dir.exists():
            return results

        cutoff_age = time.time() - (self._retention.max_age_days * 86400)
        archive_cutoff = time.time() - (self._retention.compress_after_days * 86400)
        anon_cutoff = time.time() - (self._retention.anonymize_after_days * 86400)

        for filepath in sorted(self._log_dir.glob("audit_*.jsonl")):
            try:
                date_str = filepath.stem.replace("audit_", "")
                file_date = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                file_timestamp = file_date.timestamp()

                if file_timestamp < cutoff_age:
                    if self._retention.action == RetentionAction.DELETE:
                        filepath.unlink()
                        results["deleted"] += 1
                    elif self._retention.action == RetentionAction.ARCHIVE and self._retention.archive_path:
                        archive_dir = Path(self._retention.archive_path)
                        archive_dir.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(filepath), str(archive_dir / filepath.name))
                        results["archived"] += 1
                    elif self._retention.action == RetentionAction.COMPRESS:
                        compressed = filepath.with_suffix(".jsonl.gz")
                        import gzip
                        with open(filepath, "rb") as f_in:
                            with gzip.open(compressed, "wb") as f_out:
                                shutil.copyfileobj(f_in, f_out)
                        filepath.unlink()
                        results["archived"] += 1
                elif file_timestamp < anon_cutoff:
                    self._anonymize_file(filepath)
                    results["anonymized"] += 1

            except Exception:
                logger.exception("Retention cleanup failed for %s", filepath)

        # Trim in-memory buffer
        with self._lock:
            if len(self._events) > self._max_memory:
                overflow = len(self._events) - self._max_memory
                self._events = self._events[overflow:]
                results["deleted"] += overflow

        logger.info("Audit cleanup: %s", results)
        return results

    def _anonymize_file(self, filepath: Path) -> None:
        """Anonymize PII-like fields in audit log files."""
        try:
            lines = filepath.read_text(encoding="utf-8").splitlines()
            anonymized = []
            for line in lines:
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                    event = self._anonymize_event(event)
                    anonymized.append(json.dumps(event, default=str))
                except json.JSONDecodeError:
                    anonymized.append(line)
            filepath.write_text("\n".join(anonymized) + "\n", encoding="utf-8")
        except Exception:
            logger.exception("Anonymization failed for %s", filepath)

    def _anonymize_event(self, event: Dict[str, Any]) -> Dict[str, Any]:
        """Remove or hash PII fields from an event dictionary."""
        if "details" in event and isinstance(event["details"], dict):
            details = event["details"]
            for key in ("text_preview", "evidence", "input", "output"):
                if key in details and isinstance(details[key], str):
                    details[key] = self._hash_value(details[key])
            # Mask email-like values
            for k, v in details.items():
                if isinstance(v, str) and "@" in v:
                    details[k] = "[REDACTED]"
        if "agent_id" in event and event["agent_id"]:
            event["agent_id"] = self._hash_value(event["agent_id"])
        return event

    @staticmethod
    def _hash_value(value: str) -> str:
        return f"anon_{hashlib.sha256(value.encode()).hexdigest()[:12]}"

    # -- Visualization export ------------------------------------------------

    def export_csv(self, filepath: Union[str, Path], query: Optional[AuditQuery] = None) -> Path:
        """Export audit events to a CSV file."""
        events = self.search(query or AuditQuery(limit=100000))
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)

        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "event_id", "event_type", "timestamp", "datetime",
                "agent_id", "session_id", "rule_id", "rule_name",
                "verdict", "severity", "duration_ms",
            ])
            for event in events:
                writer.writerow([
                    event.event_id,
                    event.event_type.value,
                    event.timestamp,
                    datetime.fromtimestamp(event.timestamp, tz=timezone.utc).isoformat(),
                    event.agent_id,
                    event.session_id,
                    event.rule_id,
                    event.rule_name,
                    event.verdict,
                    event.severity.value,
                    round(event.duration_ms, 3),
                ])

        logger.info("Exported %d events to %s", len(events), path)
        return path

    def export_json(self, filepath: Union[str, Path], query: Optional[AuditQuery] = None) -> Path:
        """Export audit events to a JSON file."""
        events = self.search(query or AuditQuery(limit=100000))
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)

        data = [e.to_dict() for e in events]
        path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")

        logger.info("Exported %d events to %s", len(events), path)
        return path

    def export_html_report(self, filepath: Union[str, Path], query: Optional[AuditQuery] = None) -> Path:
        """Export an HTML summary report."""
        events = self.search(query or AuditQuery(limit=100000))
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)

        type_counts = Counter(e.event_type.value for e in events)
        severity_counts = Counter(e.severity.value for e in events)
        agent_counts = Counter(e.agent_id for e in events if e.agent_id)

        html = f"""<!DOCTYPE html>
<html><head><title>Audit Report</title>
<style>
body {{ font-family: sans-serif; margin: 20px; }}
table {{ border-collapse: collapse; width: 100%; margin: 10px 0; }}
th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; }}
th {{ background: #f5f5f5; }}
.critical {{ color: #d32f2f; font-weight: bold; }}
.warning {{ color: #f57c00; }}
.info {{ color: #1976d2; }}
h2 {{ color: #333; }}
.summary {{ background: #f9f9f9; padding: 15px; border-radius: 5px; }}
</style></head><body>
<h1>Audit Trail Report</h1>
<div class="summary">
<p>Total Events: <strong>{len(events)}</strong></p>
<p>Critical: <strong class="critical">{severity_counts.get('critical', 0)}</strong> |
Warnings: <strong class="warning">{severity_counts.get('warning', 0)}</strong> |
Info: <strong class="info">{severity_counts.get('info', 0)}</strong></p>
</div>
<h2>Events by Type</h2>
<table><tr><th>Type</th><th>Count</th></tr>"""

        for etype, count in type_counts.most_common():
            html += f"<tr><td>{etype}</td><td>{count}</td></tr>"
        html += "</table>"

        html += "<h2>Events by Severity</h2><table><tr><th>Severity</th><th>Count</th></tr>"
        for sev, count in severity_counts.most_common():
            html += f'<tr><td class="{sev}">{sev}</td><td>{count}</td></tr>'
        html += "</table>"

        html += "<h2>Events by Agent</h2><table><tr><th>Agent</th><th>Count</th></tr>"
        for agent, count in agent_counts.most_common(20):
            html += f"<tr><td>{agent}</td><td>{count}</td></tr>"
        html += "</table>"

        html += "<h2>Recent Events</h2><table><tr><th>Time</th><th>Type</th><th>Agent</th><th>Rule</th><th>Verdict</th><th>Severity</th></tr>"
        for event in events[-50:]:
            dt = datetime.fromtimestamp(event.timestamp, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            html += f'<tr><td>{dt}</td><td>{event.event_type.value}</td><td>{event.agent_id}</td><td>{event.rule_name}</td><td>{event.verdict}</td><td class="{event.severity.value}">{event.severity.value}</td></tr>'
        html += "</table>"

        html += "</body></html>"
        path.write_text(html, encoding="utf-8")

        logger.info("Exported HTML report to %s (%d events)", path, len(events))
        return path

    def export_summary(self) -> Dict[str, Any]:
        """Export a summary dictionary for dashboard consumption."""
        stats = self._stats.get_summary()
        recent = self.search(AuditQuery(limit=100))

        return {
            "statistics": stats,
            "recent_events": [e.to_dict() for e in recent],
            "hourly_trend": self.hourly_stats(24),
            "top_agents": self.get_events_by_agent(),
        }

    # -- Callbacks -----------------------------------------------------------

    def add_callback(self, callback: Callable[[AuditEvent], None]) -> None:
        self._callbacks.append(callback)

    def remove_callback(self, callback: Callable[[AuditEvent], None]) -> None:
        self._callbacks = [c for c in self._callbacks if c is not callback]

    # -- Bulk operations -----------------------------------------------------

    def clear(self) -> int:
        """Clear all in-memory events. Returns count of cleared events."""
        with self._lock:
            count = len(self._events)
            self._events.clear()
        self._stats.reset()
        logger.info("Audit log cleared (%d events removed)", count)
        return count

    def get_event_count(self) -> int:
        with self._lock:
            return len(self._events)

    def get_agents(self) -> List[str]:
        with self._lock:
            return list({e.agent_id for e in self._events if e.agent_id})
