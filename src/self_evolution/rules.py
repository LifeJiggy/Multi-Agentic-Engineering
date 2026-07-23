"""
Rule generation from feedback patterns.

Discovers recurring patterns, synthesises actionable rules, validates them
for conflicts, versions them through the ArtifactVersioner, and tracks
effectiveness over time.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


class RuleScope(Enum):
    GLOBAL = "global"
    TARGET = "target"
    CONTEXT = "context"
    AGENT = "agent"


class RulePriority(Enum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4


class RuleStatus(Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    CONFLICT = "conflict"
    DISABLED = "disabled"


@dataclass
class RuleCondition:
    """Condition that must be met for a rule to apply."""

    field: str
    operator: str  # eq, neq, contains, gt, lt, gte, lte, regex
    value: Any

    def evaluate(self, context: Dict[str, Any]) -> bool:
        actual = context.get(self.field)
        if actual is None:
            return False
        try:
            if self.operator == "eq":
                return actual == self.value
            if self.operator == "neq":
                return actual != self.value
            if self.operator == "contains":
                return str(self.value) in str(actual)
            if self.operator == "gt":
                return float(actual) > float(self.value)
            if self.operator == "lt":
                return float(actual) < float(self.value)
            if self.operator == "gte":
                return float(actual) >= float(self.value)
            if self.operator == "lte":
                return float(actual) <= float(self.value)
            if self.operator == "regex":
                import re
                return bool(re.search(str(self.value), str(actual)))
        except (ValueError, TypeError):
            return False
        return False

    def to_dict(self) -> Dict[str, Any]:
        return {"field": self.field, "operator": self.operator, "value": self.value}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "RuleCondition":
        return cls(field=d["field"], operator=d["operator"], value=d["value"])


@dataclass
class Rule:
    """An actionable rule derived from patterns."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    name: str = ""
    description: str = ""
    scope: RuleScope = RuleScope.GLOBAL
    priority: RulePriority = RulePriority.MEDIUM
    status: RuleStatus = RuleStatus.DRAFT
    conditions: List[RuleCondition] = field(default_factory=list)
    action: Dict[str, Any] = field(default_factory=dict)
    source_pattern_ids: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    version: int = 1
    effectiveness_score: float = 0.0
    application_count: int = 0
    success_count: int = 0

    def applies_to(self, context: Dict[str, Any]) -> bool:
        return all(cond.evaluate(context) for cond in self.conditions)

    def record_application(self, success: bool) -> None:
        self.application_count += 1
        if success:
            self.success_count += 1
        if self.application_count > 0:
            self.effectiveness_score = (
                self.success_count / self.application_count
            )
        self.updated_at = time.time()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "scope": self.scope.value,
            "priority": self.priority.value,
            "status": self.status.value,
            "conditions": [c.to_dict() for c in self.conditions],
            "action": self.action,
            "source_pattern_ids": list(self.source_pattern_ids),
            "metadata": dict(self.metadata),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "version": self.version,
            "effectiveness_score": round(self.effectiveness_score, 4),
            "application_count": self.application_count,
            "success_count": self.success_count,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Rule":
        return cls(
            id=d.get("id", uuid.uuid4().hex[:10]),
            name=d.get("name", ""),
            description=d.get("description", ""),
            scope=RuleScope(d.get("scope", "global")),
            priority=RulePriority(d.get("priority", 2)),
            status=RuleStatus(d.get("status", "draft")),
            conditions=[RuleCondition.from_dict(c) for c in d.get("conditions", [])],
            action=d.get("action", {}),
            source_pattern_ids=d.get("source_pattern_ids", []),
            metadata=d.get("metadata", {}),
            created_at=d.get("created_at", 0.0),
            updated_at=d.get("updated_at", 0.0),
            version=d.get("version", 1),
            effectiveness_score=d.get("effectiveness_score", 0.0),
            application_count=d.get("application_count", 0),
            success_count=d.get("success_count", 0),
        )


@dataclass
class ConflictInfo:
    """Details of a conflict between two rules."""

    rule_a_id: str
    rule_b_id: str
    conflict_type: str = ""
    description: str = ""
    severity: str = "warning"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rule_a_id": self.rule_a_id,
            "rule_b_id": self.rule_b_id,
            "conflict_type": self.conflict_type,
            "description": self.description,
            "severity": self.severity,
        }


@dataclass
class RuleEffectivenessReport:
    """Effectiveness report for a single rule or rule set."""

    rule_id: str
    rule_name: str
    total_applications: int = 0
    success_count: int = 0
    effectiveness: float = 0.0
    trend: str = "stable"
    recommendation: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "rule_name": self.rule_name,
            "total_applications": self.total_applications,
            "success_count": self.success_count,
            "effectiveness": round(self.effectiveness, 4),
            "trend": self.trend,
            "recommendation": self.recommendation,
        }


# ---------------------------------------------------------------------------
# ConflictDetector
# ---------------------------------------------------------------------------

class ConflictDetector:
    """Detects conflicts between rules."""

    def detect(self, rules: List[Rule]) -> List[ConflictInfo]:
        conflicts: List[ConflictInfo] = []
        active = [r for r in rules if r.status == RuleStatus.ACTIVE]
        for i, ra in enumerate(active):
            for rb in active[i + 1:]:
                c = self._check_pair(ra, rb)
                if c:
                    conflicts.append(c)
        return conflicts

    def _check_pair(self, a: Rule, b: Rule) -> Optional[ConflictInfo]:
        if a.scope != b.scope and a.scope != RuleScope.GLOBAL and b.scope != RuleScope.GLOBAL:
            return None
        if self._conditions_contradict(a, b):
            return ConflictInfo(
                rule_a_id=a.id,
                rule_b_id=b.id,
                conflict_type="contradicting_conditions",
                description=(
                    f"Rules '{a.name}' and '{b.name}' have overlapping but "
                    f"contradicting conditions for the same context."
                ),
                severity="warning",
            )
        if self._actions_contradict(a, b):
            return ConflictInfo(
                rule_a_id=a.id,
                rule_b_id=b.id,
                conflict_type="contradicting_actions",
                description=(
                    f"Rules '{a.name}' and '{b.name}' prescribe different "
                    f"actions for the same situation."
                ),
                severity="error",
            )
        return None

    @staticmethod
    def _conditions_contradict(a: Rule, b: Rule) -> bool:
        a_fields = {c.field for c in a.conditions}
        b_fields = {c.field for c in b.conditions}
        common = a_fields & b_fields
        if not common:
            return False
        for field_name in common:
            a_conds = [c for c in a.conditions if c.field == field_name]
            b_conds = [c for c in b.conditions if c.field == field_name]
            for ac in a_conds:
                for bc in b_conds:
                    if ac.operator == "eq" and bc.operator == "eq":
                        if ac.value != bc.value:
                            return True
                    if ac.operator == "neq" and bc.operator == "neq":
                        if ac.value == bc.value:
                            return True
                    if ac.operator == "gt" and bc.operator == "lt":
                        if float(ac.value) >= float(bc.value):
                            return True
                    if ac.operator == "lt" and bc.operator == "gt":
                        if float(ac.value) <= float(bc.value):
                            return True
        return False

    @staticmethod
    def _actions_contradict(a: Rule, b: Rule) -> bool:
        a_action = a.action.get("type", "")
        b_action = b.action.get("type", "")
        if a_action and b_action and a_action != b_action:
            return True
        return False


# ---------------------------------------------------------------------------
# RuleSynthesiser – generates rules from feedback patterns
# ---------------------------------------------------------------------------

class RuleSynthesiser:
    """Synthesises rules from extracted feedback patterns."""

    def __init__(
        self,
        min_pattern_confidence: float = 0.4,
        min_pattern_frequency: int = 3,
    ) -> None:
        self.min_pattern_confidence = min_pattern_confidence
        self.min_pattern_frequency = min_pattern_frequency

    def synthesise(
        self,
        patterns: List[Dict[str, Any]],
        *,
        existing_rules: Optional[List[Rule]] = None,
    ) -> List[Rule]:
        existing_names = {r.name for r in (existing_rules or [])}
        rules: List[Rule] = []
        for pattern in patterns:
            conf = pattern.get("confidence", 0)
            freq = pattern.get("frequency", 0)
            if conf < self.min_pattern_confidence:
                continue
            if freq < self.min_pattern_frequency:
                continue
            rule = self._pattern_to_rule(pattern)
            if rule.name not in existing_names:
                rules.append(rule)
                existing_names.add(rule.name)
        return rules

    def _pattern_to_rule(self, pattern: Dict[str, Any]) -> Rule:
        desc = pattern.get("description", "")
        targets = pattern.get("targets", [])
        scope = RuleScope.TARGET if targets else RuleScope.GLOBAL

        conditions: List[RuleCondition] = []
        if targets:
            conditions.append(
                RuleCondition(
                    field="target_id",
                    operator="eq",
                    value=targets[0],
                )
            )

        action = {
            "type": "modify_prompt",
            "instruction": f"Apply pattern: {desc}",
        }
        if pattern.get("pattern_type") == "correction":
            action = {
                "type": "correct_output",
                "correction": desc,
            }
        elif pattern.get("pattern_type") == "bigram":
            action = {
                "type": "strengthen_language",
                "phrase": desc,
            }

        name = self._generate_name(desc)
        return Rule(
            name=name,
            description=desc,
            scope=scope,
            priority=RulePriority.MEDIUM,
            status=RuleStatus.DRAFT,
            conditions=conditions,
            action=action,
            source_pattern_ids=[pattern.get("id", "")],
            metadata={
                "confidence": pattern.get("confidence", 0),
                "frequency": pattern.get("frequency", 0),
            },
        )

    @staticmethod
    def _generate_name(description: str) -> str:
        slug = "".join(
            c if c.isalnum() or c == " " else ""
            for c in description.lower()
        ).strip()
        words = slug.split()[:6]
        return "-".join(words) if words else f"rule-{uuid.uuid4().hex[:6]}"


# ---------------------------------------------------------------------------
# RuleEffectivenessTracker
# ---------------------------------------------------------------------------

class RuleEffectivenessTracker:
    """Tracks rule effectiveness over time and generates recommendations."""

    def __init__(self) -> None:
        self._history: Dict[str, List[Tuple[float, bool]]] = defaultdict(list)

    def record_application(
        self, rule_id: str, success: bool, *, timestamp: Optional[float] = None
    ) -> None:
        self._history[rule_id].append((timestamp or time.time(), success))

    def report(self, rule: Rule) -> RuleEffectivenessReport:
        history = self._history.get(rule.id, [])
        total = len(history)
        successes = sum(1 for _, s in history if s)
        eff = successes / total if total > 0 else 0.0
        trend = self._compute_trend(history)
        rec = self._recommendation(eff, trend, total)
        return RuleEffectivenessReport(
            rule_id=rule.id,
            rule_name=rule.name,
            total_applications=total,
            success_count=successes,
            effectiveness=eff,
            trend=trend,
            recommendation=rec,
        )

    def reports(
        self, rules: List[Rule]
    ) -> List[RuleEffectivenessReport]:
        return [self.report(r) for r in rules]

    @staticmethod
    def _compute_trend(
        history: List[Tuple[float, bool]],
    ) -> str:
        if len(history) < 4:
            return "insufficient_data"
        mid = len(history) // 2
        first = sum(1 for _, s in history[:mid] if s) / mid
        second = sum(1 for _, s in history[mid:] if s) / (len(history) - mid)
        diff = second - first
        if diff > 0.1:
            return "improving"
        if diff < -0.1:
            return "declining"
        return "stable"

    @staticmethod
    def _recommendation(
        effectiveness: float, trend: str, sample_size: int
    ) -> str:
        if sample_size < 10:
            return "Insufficient data — continue collecting."
        if effectiveness >= 0.8 and trend == "stable":
            return "Rule is performing well — consider promoting."
        if trend == "declining":
            return "Effectiveness declining — review and potentially update."
        if effectiveness < 0.3:
            return "Low effectiveness — candidate for deprecation."
        return "Rule is performing adequately."


# ---------------------------------------------------------------------------
# RuleGenerator – main façade
# ---------------------------------------------------------------------------

class RuleGenerator:
    """
    Generates, validates, and manages rules from feedback patterns.

    Coordinates the synthesiser, conflict detector, effectiveness tracker,
    and a rule store.
    """

    def __init__(
        self,
        storage_path: Optional[str] = None,
        min_pattern_confidence: float = 0.4,
        min_pattern_frequency: int = 3,
        on_rule_created: Optional[Callable[[Rule], None]] = None,
    ) -> None:
        self._synthesiser = RuleSynthesiser(
            min_pattern_confidence=min_pattern_confidence,
            min_pattern_frequency=min_pattern_frequency,
        )
        self._conflict_detector = ConflictDetector()
        self._effectiveness_tracker = RuleEffectivenessTracker()
        self._rules: Dict[str, Rule] = {}
        self._rule_history: Dict[str, List[Rule]] = defaultdict(list)
        self._on_rule_created = on_rule_created
        self._storage_path = storage_path
        if storage_path:
            self._load()
        logger.info("RuleGenerator initialised")

    # -- rule CRUD --

    def create_rule(
        self,
        name: str,
        description: str = "",
        *,
        scope: RuleScope = RuleScope.GLOBAL,
        priority: RulePriority = RulePriority.MEDIUM,
        conditions: Optional[List[RuleCondition]] = None,
        action: Optional[Dict[str, Any]] = None,
        source_pattern_ids: Optional[List[str]] = None,
    ) -> Rule:
        rule = Rule(
            name=name,
            description=description,
            scope=scope,
            priority=priority,
            conditions=conditions or [],
            action=action or {},
            source_pattern_ids=source_pattern_ids or [],
        )
        conflicts = self._validate(rule)
        if conflicts:
            rule.status = RuleStatus.CONFLICT
            rule.metadata["conflicts"] = [c.to_dict() for c in conflicts]

        self._rules[rule.id] = rule
        self._rule_history[rule.id].append(rule)
        if self._on_rule_created:
            try:
                self._on_rule_created(rule)
            except Exception:
                logger.exception("on_rule_created callback error")
        logger.info("Created rule '%s' (%s)", name, rule.id)
        return rule

    def update_rule(
        self,
        rule_id: str,
        *,
        name: Optional[str] = None,
        description: Optional[str] = None,
        scope: Optional[RuleScope] = None,
        priority: Optional[RulePriority] = None,
        conditions: Optional[List[RuleCondition]] = None,
        action: Optional[Dict[str, Any]] = None,
    ) -> Optional[Rule]:
        rule = self._rules.get(rule_id)
        if rule is None:
            return None
        if name is not None:
            rule.name = name
        if description is not None:
            rule.description = description
        if scope is not None:
            rule.scope = scope
        if priority is not None:
            rule.priority = priority
        if conditions is not None:
            rule.conditions = conditions
        if action is not None:
            rule.action = action
        rule.version += 1
        rule.updated_at = time.time()

        conflicts = self._validate(rule)
        if conflicts:
            rule.status = RuleStatus.CONFLICT
            rule.metadata["conflicts"] = [c.to_dict() for c in conflicts]
        elif rule.status == RuleStatus.CONFLICT:
            rule.status = RuleStatus.ACTIVE

        self._rule_history[rule_id].append(rule)
        return rule

    def activate_rule(self, rule_id: str) -> bool:
        rule = self._rules.get(rule_id)
        if rule is None:
            return False
        rule.status = RuleStatus.ACTIVE
        rule.updated_at = time.time()
        return True

    def deactivate_rule(self, rule_id: str) -> bool:
        rule = self._rules.get(rule_id)
        if rule is None:
            return False
        rule.status = RuleStatus.DISABLED
        rule.updated_at = time.time()
        return True

    def deprecate_rule(self, rule_id: str) -> bool:
        rule = self._rules.get(rule_id)
        if rule is None:
            return False
        rule.status = RuleStatus.DEPRECATED
        rule.updated_at = time.time()
        return True

    def delete_rule(self, rule_id: str) -> bool:
        if rule_id in self._rules:
            del self._rules[rule_id]
            self._rule_history.pop(rule_id, None)
            return True
        return False

    def get_rule(self, rule_id: str) -> Optional[Rule]:
        return self._rules.get(rule_id)

    def list_rules(
        self,
        *,
        status: Optional[RuleStatus] = None,
        scope: Optional[RuleScope] = None,
    ) -> List[Rule]:
        rules = list(self._rules.values())
        if status is not None:
            rules = [r for r in rules if r.status == status]
        if scope is not None:
            rules = [r for r in rules if r.scope == scope]
        return sorted(rules, key=lambda r: r.priority.value, reverse=True)

    def rule_history(self, rule_id: str) -> List[Rule]:
        return list(self._rule_history.get(rule_id, []))

    # -- synthesis from patterns --

    def generate_from_patterns(
        self,
        patterns: List[Dict[str, Any]],
    ) -> List[Rule]:
        existing = list(self._rules.values())
        new_rules = self._synthesiser.synthesise(patterns, existing_rules=existing)
        created: List[Rule] = []
        for rule in new_rules:
            conflicts = self._validate(rule)
            if conflicts:
                rule.status = RuleStatus.CONFLICT
            self._rules[rule.id] = rule
            self._rule_history[rule.id].append(rule)
            created.append(rule)
            if self._on_rule_created:
                try:
                    self._on_rule_created(rule)
                except Exception:
                    logger.exception("on_rule_created callback error")
        logger.info("Generated %d rules from %d patterns", len(created), len(patterns))
        return created

    # -- evaluation --

    def evaluate(
        self, context: Dict[str, Any]
    ) -> List[Rule]:
        active = [r for r in self._rules.values() if r.status == RuleStatus.ACTIVE]
        matching = [r for r in active if r.applies_to(context)]
        return sorted(matching, key=lambda r: r.priority.value, reverse=True)

    def apply_rules(
        self,
        context: Dict[str, Any],
        *,
        record: bool = True,
    ) -> List[Dict[str, Any]]:
        matching = self.evaluate(context)
        results: List[Dict[str, Any]] = []
        for rule in matching:
            results.append({
                "rule_id": rule.id,
                "rule_name": rule.name,
                "action": rule.action,
                "priority": rule.priority.value,
            })
            if record:
                rule.record_application(success=True)
                self._effectiveness_tracker.record_application(rule.id, True)
        return results

    # -- validation --

    def _validate(self, rule: Rule) -> List[ConflictInfo]:
        all_rules = list(self._rules.values())
        all_rules.append(rule)
        return self._conflict_detector.detect(all_rules)

    def validate_all(self) -> List[ConflictInfo]:
        return self._conflict_detector.detect(list(self._rules.values()))

    # -- effectiveness --

    def effectiveness_report(self, rule_id: str) -> Optional[RuleEffectivenessReport]:
        rule = self._rules.get(rule_id)
        if rule is None:
            return None
        return self._effectiveness_tracker.report(rule)

    def effectiveness_reports(self) -> List[RuleEffectivenessReport]:
        return [
            self._effectiveness_tracker.report(r)
            for r in self._rules.values()
        ]

    def record_application(
        self, rule_id: str, success: bool
    ) -> None:
        rule = self._rules.get(rule_id)
        if rule:
            rule.record_application(success)
            self._effectiveness_tracker.record_application(rule_id, success)

    # -- persistence --

    def _load(self) -> None:
        if not self._storage_path:
            return
        from pathlib import Path
        p = Path(self._storage_path)
        if not p.exists():
            return
        try:
            with open(p, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            for rd in raw.get("rules", []):
                rule = Rule.from_dict(rd)
                self._rules[rule.id] = rule
            logger.info("Loaded %d rules from %s", len(self._rules), self._storage_path)
        except Exception:
            logger.exception("Failed to load rules")

    def persist(self) -> None:
        if not self._storage_path:
            return
        from pathlib import Path
        p = Path(self._storage_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        data = {"rules": [r.to_dict() for r in self._rules.values()]}
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
        logger.debug("Persisted %d rules", len(self._rules))

    # -- statistics --

    def stats(self) -> Dict[str, Any]:
        by_status: Dict[str, int] = defaultdict(int)
        by_scope: Dict[str, int] = defaultdict(int)
        by_priority: Dict[str, int] = defaultdict(int)
        for r in self._rules.values():
            by_status[r.status.value] += 1
            by_scope[r.scope.value] += 1
            by_priority[r.priority.name] += 1
        avg_eff = 0.0
        if self._rules.values():
            effs = [r.effectiveness_score for r in self._rules.values()]
            avg_eff = sum(effs) / len(effs)
        return {
            "total_rules": len(self._rules),
            "by_status": dict(by_status),
            "by_scope": dict(by_scope),
            "by_priority": dict(by_priority),
            "average_effectiveness": round(avg_eff, 4),
        }
