"""
Compliance engine for the Multi-Agent Engineering System.

Provides ComplianceEngine for policy enforcement, compliance checking,
violation reporting, and remediation suggestions. Supports custom
compliance policies, regulatory frameworks, and audit trail generation.

Usage:
    from src.rules.compliance_engine import ComplianceEngine, CompliancePolicy

    engine = ComplianceEngine(rule_engine=rule_engine)
    engine.add_policy(CompliancePolicy(name="GDPR", ...))
    result = engine.check_compliance(context)
"""

from __future__ import annotations

import abc
import hashlib
import json
import logging
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
    Type,
    Union,
)

from .engine import (
    EvaluationContext,
    EvaluationReport,
    Rule,
    RuleEngine,
    RuleResult,
    RuleSeverity,
    RuleType,
    Verdict,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class ComplianceStatus(Enum):
    """Compliance check result status."""
    COMPLIANT = "compliant"
    NON_COMPLIANT = "non_compliant"
    PARTIALLY_COMPLIANT = "partially_compliant"
    UNKNOWN = "unknown"


class ViolationSeverity(Enum):
    """Severity of a compliance violation."""
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class RemediationType(Enum):
    """Types of remediation actions."""
    BLOCK_INPUT = "block_input"
    SANITIZE_OUTPUT = "sanitize_output"
    LOG_VIOLATION = "log_violation"
    ALERT_ADMIN = "alert_admin"
    QUARANTINE = "quarantine"
    RETRY_WITH_POLICY = "retry_with_policy"
    FALLBACK_ACTION = "fallback_action"
    CUSTOM = "custom"


class PolicyScope(Enum):
    """Scope of a compliance policy."""
    GLOBAL = "global"
    PER_AGENT = "per_agent"
    PER_SESSION = "per_session"
    PER_REQUEST = "per_request"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class CompliancePolicy:
    """Definition of a compliance policy."""
    policy_id: str
    name: str
    description: str = ""
    scope: PolicyScope = PolicyScope.GLOBAL
    rules: List[str] = field(default_factory=list)  # Rule IDs to check
    required_rules: List[str] = field(default_factory=list)  # Must-pass rules
    max_violations: int = 0  # 0 = unlimited
    violation_action: RemediationType = RemediationType.LOG_VIOLATION
    metadata: Dict[str, Any] = field(default_factory=dict)
    enabled: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "policy_id": self.policy_id,
            "name": self.name,
            "description": self.description,
            "scope": self.scope.value,
            "rules": self.rules,
            "required_rules": self.required_rules,
            "max_violations": self.max_violations,
            "violation_action": self.violation_action.value,
            "enabled": self.enabled,
        }


@dataclass
class ComplianceViolation:
    """A detected compliance violation."""
    violation_id: str
    policy_id: str
    rule_id: str
    rule_name: str
    severity: ViolationSeverity
    description: str
    details: Dict[str, Any] = field(default_factory=dict)
    context_snapshot: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    remediated: bool = False
    remediation_action: Optional[RemediationType] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "violation_id": self.violation_id,
            "policy_id": self.policy_id,
            "rule_id": self.rule_id,
            "rule_name": self.rule_name,
            "severity": self.severity.value,
            "description": self.description,
            "details": self.details,
            "timestamp": self.timestamp,
            "remediated": self.remediated,
            "remediation_action": self.remediation_action.value if self.remediation_action else None,
        }


@dataclass
class RemediationAction:
    """A suggested or applied remediation action."""
    action_id: str
    violation_id: str
    action_type: RemediationType
    description: str
    parameters: Dict[str, Any] = field(default_factory=dict)
    applied: bool = False
    applied_at: Optional[float] = None
    success: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action_id": self.action_id,
            "violation_id": self.violation_id,
            "action_type": self.action_type.value,
            "description": self.description,
            "parameters": self.parameters,
            "applied": self.applied,
            "applied_at": self.applied_at,
            "success": self.success,
        }


@dataclass
class ComplianceResult:
    """Result of a compliance check."""
    check_id: str
    status: ComplianceStatus
    policy_id: str
    timestamp: float = field(default_factory=time.time)
    violations: List[ComplianceViolation] = field(default_factory=list)
    total_rules_checked: int = 0
    passed_rules: int = 0
    failed_rules: int = 0
    duration_ms: float = 0.0
    details: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_compliant(self) -> bool:
        return self.status == ComplianceStatus.COMPLIANT

    @property
    def violation_count(self) -> int:
        return len(self.violations)

    @property
    def critical_violations(self) -> List[ComplianceViolation]:
        return [v for v in self.violations if v.severity == ViolationSeverity.CRITICAL]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "check_id": self.check_id,
            "status": self.status.value,
            "policy_id": self.policy_id,
            "timestamp": self.timestamp,
            "violation_count": self.violation_count,
            "critical_violations": len(self.critical_violations),
            "total_rules_checked": self.total_rules_checked,
            "passed_rules": self.passed_rules,
            "failed_rules": self.failed_rules,
            "duration_ms": round(self.duration_ms, 3),
            "violations": [v.to_dict() for v in self.violations],
        }


@dataclass
class ViolationReport:
    """Aggregated report of compliance violations."""
    report_id: str
    generated_at: float
    total_checks: int = 0
    compliant_checks: int = 0
    non_compliant_checks: int = 0
    total_violations: int = 0
    violations_by_policy: Dict[str, int] = field(default_factory=dict)
    violations_by_severity: Dict[str, int] = field(default_factory=dict)
    violations_by_rule: Dict[str, int] = field(default_factory=dict)
    top_violations: List[Dict[str, Any]] = field(default_factory=list)
    compliance_rate: float = 0.0
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "report_id": self.report_id,
            "generated_at": self.generated_at,
            "total_checks": self.total_checks,
            "compliant_checks": self.compliant_checks,
            "non_compliant_checks": self.non_compliant_checks,
            "total_violations": self.total_violations,
            "compliance_rate": round(self.compliance_rate, 4),
            "violations_by_policy": self.violations_by_policy,
            "violations_by_severity": self.violations_by_severity,
            "violations_by_rule": self.violations_by_rule,
            "top_violations": self.top_violations,
        }


@dataclass
class AuditTrail:
    """Complete audit trail for a compliance check."""
    trail_id: str
    check_id: str
    policy_id: str
    timestamp: float = field(default_factory=time.time)
    events: List[Dict[str, Any]] = field(default_factory=list)
    result: Optional[ComplianceResult] = None
    remediations: List[RemediationAction] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "trail_id": self.trail_id,
            "check_id": self.check_id,
            "policy_id": self.policy_id,
            "timestamp": self.timestamp,
            "event_count": len(self.events),
            "remediation_count": len(self.remediations),
            "events": self.events,
            "remediations": [r.to_dict() for r in self.remediations],
        }


# ---------------------------------------------------------------------------
# Compliance engine
# ---------------------------------------------------------------------------

class ComplianceEngine:
    """Enforces compliance policies against rule evaluation results.

    Tracks violations, generates reports, suggests remediations, and
    maintains audit trails for regulatory compliance.
    """

    def __init__(
        self,
        rule_engine: RuleEngine,
        policies: Optional[List[CompliancePolicy]] = None,
    ) -> None:
        self._engine = rule_engine
        self._policies: Dict[str, CompliancePolicy] = {}
        self._violation_history: List[ComplianceViolation] = []
        self._check_history: List[ComplianceResult] = []
        self._remediation_history: List[RemediationAction] = []
        self._violation_counter = 0
        self._check_counter = 0
        self._remediation_counter = 0

        if policies:
            for policy in policies:
                self.add_policy(policy)

        logger.info("ComplianceEngine initialized with %d policies", len(self._policies))

    def add_policy(self, policy: CompliancePolicy) -> None:
        """Register a compliance policy."""
        self._policies[policy.policy_id] = policy
        logger.debug("Added compliance policy: %s", policy.name)

    def remove_policy(self, policy_id: str) -> bool:
        """Remove a compliance policy."""
        removed = self._policies.pop(policy_id, None) is not None
        if removed:
            logger.debug("Removed compliance policy %s", policy_id)
        return removed

    def get_policy(self, policy_id: str) -> Optional[CompliancePolicy]:
        return self._policies.get(policy_id)

    def list_policies(self) -> List[CompliancePolicy]:
        return list(self._policies.values())

    def check_compliance(
        self,
        context: EvaluationContext,
        policy_id: Optional[str] = None,
        agent_id: Optional[str] = None,
    ) -> ComplianceResult:
        """Run compliance checks against the given context."""
        start = time.monotonic()
        self._check_counter += 1
        check_id = f"check_{self._check_counter:06d}"

        target_policies: List[CompliancePolicy]
        if policy_id:
            p = self._policies.get(policy_id)
            target_policies = [p] if p and p.enabled else []
        else:
            target_policies = [p for p in self._policies.values() if p.enabled]

        all_violations: List[ComplianceViolation] = []
        total_rules = 0
        total_passed = 0
        total_failed = 0

        for policy in target_policies:
            policy_violations, rules_checked, passed, failed = self._check_policy(
                policy, context, agent_id
            )
            all_violations.extend(policy_violations)
            total_rules += rules_checked
            total_passed += passed
            total_failed += failed

        # Determine overall status
        if not all_violations:
            status = ComplianceStatus.COMPLIANT
        elif any(v.severity == ViolationSeverity.CRITICAL for v in all_violations):
            status = ComplianceStatus.NON_COMPLIANT
        else:
            status = ComplianceStatus.PARTIALLY_COMPLIANT

        # Check max_violations thresholds
        for policy in target_policies:
            if policy.max_violations > 0:
                policy_violations = [v for v in all_violations if v.policy_id == policy.policy_id]
                if len(policy_violations) > policy.max_violations:
                    status = ComplianceStatus.NON_COMPLIANT

        duration = (time.monotonic() - start) * 1000

        result = ComplianceResult(
            check_id=check_id,
            status=status,
            policy_id=policy_id or "all",
            violations=all_violations,
            total_rules_checked=total_rules,
            passed_rules=total_passed,
            failed_rules=total_failed,
            duration_ms=duration,
            details={"agent_id": agent_id, "policies_checked": len(target_policies)},
        )

        self._check_history.append(result)
        self._violation_history.extend(all_violations)

        logger.info(
            "Compliance check %s: %s (%d violations, %.1fms)",
            check_id, status.value, len(all_violations), duration,
        )
        return result

    def _check_policy(
        self,
        policy: CompliancePolicy,
        context: EvaluationContext,
        agent_id: Optional[str],
    ) -> Tuple[List[ComplianceViolation], int, int, int]:
        """Check a single policy against the context."""
        violations: List[ComplianceViolation] = []
        rules_checked = 0
        passed = 0
        failed = 0

        rule_ids = policy.rules or policy.required_rules

        for rule_id in rule_ids:
            rule = self._engine.get_rule(rule_id)
            if not rule:
                continue

            rules_checked += 1

            try:
                result = rule.evaluate(context)
            except Exception as exc:
                logger.exception("Rule %s raised exception during compliance check", rule_id)
                self._violation_counter += 1
                violations.append(ComplianceViolation(
                    violation_id=f"viol_{self._violation_counter:06d}",
                    policy_id=policy.policy_id,
                    rule_id=rule_id,
                    rule_name=rule.name,
                    severity=ViolationSeverity.HIGH,
                    description=f"Rule evaluation failed: {type(exc).__name__}: {exc}",
                    details={"error": str(exc), "agent_id": agent_id or ""},
                ))
                failed += 1
                continue

            if result.passed:
                passed += 1
            else:
                failed += 1
                severity = self._map_severity(result.severity)

                # Required rules that fail are higher severity
                if rule_id in policy.required_rules:
                    sev_order = {ViolationSeverity.LOW: 1, ViolationSeverity.MEDIUM: 2, ViolationSeverity.HIGH: 3, ViolationSeverity.CRITICAL: 4}
                    required_min = ViolationSeverity.HIGH if sev_order.get(severity, 0) < sev_order[ViolationSeverity.HIGH] else severity
                    severity = required_min

                self._violation_counter += 1
                violation = ComplianceViolation(
                    violation_id=f"viol_{self._violation_counter:06d}",
                    policy_id=policy.policy_id,
                    rule_id=rule_id,
                    rule_name=rule.name,
                    severity=severity,
                    description=f"Rule '{rule.name}' failed: {'; '.join(result.reasons)}",
                    details={
                        "reasons": result.reasons,
                        "verdict": result.verdict.value,
                        "agent_id": agent_id or "",
                    },
                    context_snapshot={
                        "input_data_keys": list(context.input_data.keys()),
                        "agent_id": context.agent_id,
                        "session_id": context.session_id,
                    },
                )
                violations.append(violation)

        return violations, rules_checked, passed, failed

    @staticmethod
    def _map_severity(rule_severity: RuleSeverity) -> ViolationSeverity:
        """Map rule severity to violation severity."""
        mapping = {
            RuleSeverity.INFO: ViolationSeverity.LOW,
            RuleSeverity.WARNING: ViolationSeverity.MEDIUM,
            RuleSeverity.ERROR: ViolationSeverity.HIGH,
            RuleSeverity.CRITICAL: ViolationSeverity.CRITICAL,
        }
        return mapping.get(rule_severity, ViolationSeverity.MEDIUM)

    def report_violations(self, result: ComplianceResult) -> ViolationReport:
        """Generate a violation report from a compliance check result."""
        policy_counter: Counter = Counter()
        severity_counter: Counter = Counter()
        rule_counter: Counter = Counter()

        for violation in result.violations:
            policy_counter[violation.policy_id] += 1
            severity_counter[violation.severity.value] += 1
            rule_counter[violation.rule_name] += 1

        top_violations = [
            {"rule": rule, "count": count}
            for rule, count in rule_counter.most_common(10)
        ]

        total_checks = len(self._check_history)
        compliant = sum(1 for c in self._check_history if c.is_compliant)

        report = ViolationReport(
            report_id=f"violation_report_{int(time.time())}",
            generated_at=time.time(),
            total_checks=total_checks,
            compliant_checks=compliant,
            non_compliant_checks=total_checks - compliant,
            total_violations=len(result.violations),
            violations_by_policy=dict(policy_counter),
            violations_by_severity=dict(severity_counter),
            violations_by_rule=dict(rule_counter),
            top_violations=top_violations,
            compliance_rate=compliant / total_checks if total_checks > 0 else 0.0,
        )
        return report

    def suggest_remediation(self, violation: ComplianceViolation) -> List[RemediationAction]:
        """Suggest remediation actions for a violation."""
        actions: List[RemediationAction] = []

        policy = self._policies.get(violation.policy_id)
        action_type = policy.violation_action if policy else RemediationType.LOG_VIOLATION

        self._remediation_counter += 1
        base_id = f"remed_{self._remediation_counter:06d}"

        if violation.severity == ViolationSeverity.CRITICAL:
            actions.append(RemediationAction(
                action_id=f"{base_id}_block",
                violation_id=violation.violation_id,
                action_type=RemediationType.BLOCK_INPUT,
                description="Block the input that triggered this critical violation",
                parameters={"rule_id": violation.rule_id, "severity": "critical"},
            ))
            actions.append(RemediationAction(
                action_id=f"{base_id}_alert",
                violation_id=violation.violation_id,
                action_type=RemediationType.ALERT_ADMIN,
                description="Alert administrator of critical compliance violation",
                parameters={"rule_id": violation.rule_id, "policy": violation.policy_id},
            ))
        elif violation.severity == ViolationSeverity.HIGH:
            actions.append(RemediationAction(
                action_id=f"{base_id}_sanitize",
                violation_id=violation.violation_id,
                action_type=RemediationType.SANITIZE_OUTPUT,
                description="Sanitize output to remove non-compliant content",
                parameters={"rule_id": violation.rule_id},
            ))
            actions.append(RemediationAction(
                action_id=f"{base_id}_log",
                violation_id=violation.violation_id,
                action_type=RemediationType.LOG_VIOLATION,
                description="Log the violation for audit purposes",
                parameters={"rule_id": violation.rule_id},
            ))
        elif violation.severity == ViolationSeverity.MEDIUM:
            actions.append(RemediationAction(
                action_id=f"{base_id}_log",
                violation_id=violation.violation_id,
                action_type=RemediationType.LOG_VIOLATION,
                description="Log the violation for review",
                parameters={"rule_id": violation.rule_id},
            ))
        else:
            actions.append(RemediationAction(
                action_id=f"{base_id}_log",
                violation_id=violation.violation_id,
                action_type=RemediationType.LOG_VIOLATION,
                description="Log informational violation",
                parameters={"rule_id": violation.rule_id},
            ))

        return actions

    def apply_remediation(self, action: RemediationAction) -> bool:
        """Apply a remediation action."""
        action.applied = True
        action.applied_at = time.time()
        self._remediation_history.append(action)

        if action.action_type == RemediationType.BLOCK_INPUT:
            logger.warning("REMEDIATION: Blocking input (violation %s)", action.violation_id)
            action.success = True
        elif action.action_type == RemediationType.SANITIZE_OUTPUT:
            logger.warning("REMEDIATION: Sanitizing output (violation %s)", action.violation_id)
            action.success = True
        elif action.action_type == RemediationType.LOG_VIOLATION:
            logger.info("REMEDIATION: Logged violation %s", action.violation_id)
            action.success = True
        elif action.action_type == RemediationType.ALERT_ADMIN:
            logger.critical("REMEDIATION: Admin alert for violation %s", action.violation_id)
            action.success = True
        elif action.action_type == RemediationType.QUARANTINE:
            logger.warning("REMEDIATION: Quarantined request (violation %s)", action.violation_id)
            action.success = True
        else:
            action.success = True

        return action.success

    def generate_audit_trail(self, result: ComplianceResult) -> AuditTrail:
        """Generate a complete audit trail for a compliance check."""
        self._check_counter += 1
        trail_id = f"trail_{self._check_counter:06d}"

        events: List[Dict[str, Any]] = []

        # Check started event
        events.append({
            "event_type": "compliance_check_started",
            "timestamp": result.timestamp,
            "check_id": result.check_id,
            "policy_id": result.policy_id,
        })

        # Per-violation events
        for violation in result.violations:
            events.append({
                "event_type": "violation_detected",
                "timestamp": violation.timestamp,
                "violation_id": violation.violation_id,
                "rule_id": violation.rule_id,
                "severity": violation.severity.value,
                "description": violation.description,
            })

            # Remediation events
            remediations = self.suggest_remediation(violation)
            for action in remediations:
                self.apply_remediation(action)
                events.append({
                    "event_type": "remediation_applied",
                    "timestamp": action.applied_at or time.time(),
                    "action_id": action.action_id,
                    "action_type": action.action_type.value,
                    "success": action.success,
                })

        # Check completed event
        events.append({
            "event_type": "compliance_check_completed",
            "timestamp": time.time(),
            "check_id": result.check_id,
            "status": result.status.value,
            "violation_count": result.violation_count,
        })

        trail = AuditTrail(
            trail_id=trail_id,
            check_id=result.check_id,
            policy_id=result.policy_id,
            timestamp=result.timestamp,
            events=events,
            result=result,
            remediations=[r for r in self._remediation_history if r.violation_id in {v.violation_id for v in result.violations}],
        )
        return trail

    @property
    def stats(self) -> Dict[str, Any]:
        """Return engine statistics."""
        total_checks = len(self._check_history)
        compliant = sum(1 for c in self._check_history if c.is_compliant)
        total_violations = len(self._violation_history)
        critical = sum(1 for v in self._violation_history if v.severity == ViolationSeverity.CRITICAL)

        return {
            "policies": len(self._policies),
            "total_checks": total_checks,
            "compliant_checks": compliant,
            "compliance_rate": compliant / total_checks if total_checks > 0 else 0.0,
            "total_violations": total_violations,
            "critical_violations": critical,
            "total_remediations": len(self._remediation_history),
        }

    def get_violations(
        self,
        policy_id: Optional[str] = None,
        severity: Optional[ViolationSeverity] = None,
        limit: int = 100,
    ) -> List[ComplianceViolation]:
        """Query violation history with optional filters."""
        results = self._violation_history

        if policy_id:
            results = [v for v in results if v.policy_id == policy_id]
        if severity:
            results = [v for v in results if v.severity == severity]

        return results[-limit:]

    def export_violations(self) -> List[Dict[str, Any]]:
        """Export all violations as dictionaries."""
        return [v.to_dict() for v in self._violation_history]

    def export_audit_trails(self) -> List[Dict[str, Any]]:
        """Export all check results as audit-compatible dictionaries."""
        return [c.to_dict() for c in self._check_history]

    def reset(self) -> None:
        """Reset all compliance state."""
        self._violation_history.clear()
        self._check_history.clear()
        self._remediation_history.clear()
        self._violation_counter = 0
        self._check_counter = 0
        self._remediation_counter = 0
        logger.info("ComplianceEngine reset")
