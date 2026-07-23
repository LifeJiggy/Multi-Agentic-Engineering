"""
Composite rule definitions for the Multi-Agent Engineering System.

Provides CompositeRule combining multiple rules with AND/OR/NOT logic,
rule groups with priority ordering, conflict resolution strategies, and
nested rule composition for complex validation scenarios.

Usage:
    from src.rules.composite_rules import CompositeRule, RuleGroup, ConflictStrategy

    composite = CompositeRule(
        rule_id="safety_suite",
        name="Safety Validation Suite",
        operands=[rule_a, rule_b, rule_c],
        combinator=ChainOperator.AND,
        conflict_strategy=ConflictStrategy.HIGHEST_SEVERITY,
    )
    result = composite.evaluate(context)
"""

from __future__ import annotations

import abc
import logging
import time
from collections import defaultdict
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
    ChainOperator,
    EvaluationContext,
    EvaluationReport,
    Rule,
    RuleChain,
    RuleEngine,
    RuleMetadata,
    RuleResult,
    RuleSeverity,
    RuleStatus,
    RuleType,
    Verdict,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class ConflictStrategy(Enum):
    """Strategy for resolving conflicting results from composite operands."""
    FIRST_WINS = "first_wins"
    LAST_WINS = "last_wins"
    HIGHEST_SEVERITY = "highest_severity"
    LOWEST_SEVERITY = "lowest_severity"
    MERGE = "merge"
    MAJORITY_VOTE = "majority_vote"


class GroupMode(Enum):
    """How a RuleGroup evaluates its children."""
    SEQUENTIAL = "sequential"
    PARALLEL = "parallel"
    PRIORITY_ORDERED = "priority_ordered"


class CompositionMode(Enum):
    """Composition patterns for nested rules."""
    FLAT = "flat"
    NESTED = "nested"
    TREE = "tree"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class ConflictResolution:
    """Result of a conflict resolution pass."""
    strategy: ConflictStrategy
    original_results: List[RuleResult]
    resolved_results: List[RuleResult]
    conflicts_found: int = 0
    resolution_applied: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "strategy": self.strategy.value,
            "conflicts_found": self.conflicts_found,
            "resolution_applied": self.resolution_applied,
            "original_count": len(self.original_results),
            "resolved_count": len(self.resolved_results),
        }


@dataclass
class RuleGroupStats:
    """Statistics for a rule group evaluation."""
    group_id: str
    total_evaluations: int = 0
    total_pass: int = 0
    total_fail: int = 0
    total_skip: int = 0
    avg_duration_ms: float = 0.0
    total_duration_ms: float = 0.0

    @property
    def pass_rate(self) -> float:
        total = self.total_pass + self.total_fail
        return self.total_pass / total if total > 0 else 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "group_id": self.group_id,
            "total_evaluations": self.total_evaluations,
            "total_pass": self.total_pass,
            "total_fail": self.total_fail,
            "total_skip": self.total_skip,
            "pass_rate": round(self.pass_rate, 4),
            "avg_duration_ms": round(self.avg_duration_ms, 3),
            "total_duration_ms": round(self.total_duration_ms, 3),
        }


# ---------------------------------------------------------------------------
# Conflict resolver
# ---------------------------------------------------------------------------

class ConflictResolver:
    """Resolves conflicting verdicts from composite rule operands."""

    def __init__(self, strategy: ConflictStrategy = ConflictStrategy.FIRST_WINS) -> None:
        self._strategy = strategy
        self._resolution_history: List[ConflictResolution] = []

    @property
    def strategy(self) -> ConflictStrategy:
        return self._strategy

    @strategy.setter
    def strategy(self, value: ConflictStrategy) -> None:
        self._strategy = value

    def resolve(self, results: List[RuleResult]) -> ConflictResolution:
        """Resolve conflicts in a list of rule results."""
        if not results:
            return ConflictResolution(
                strategy=self._strategy,
                original_results=[],
                resolved_results=[],
            )

        conflicts = self._find_conflicts(results)
        resolved = self._apply_strategy(results, conflicts)

        resolution = ConflictResolution(
            strategy=self._strategy,
            original_results=list(results),
            resolved_results=resolved,
            conflicts_found=len(conflicts),
            resolution_applied=self._strategy.value,
        )
        self._resolution_history.append(resolution)
        return resolution

    def _find_conflicts(self, results: List[RuleResult]) -> List[Tuple[int, int]]:
        """Find pairs of results with conflicting verdicts."""
        conflicts: List[Tuple[int, int]] = []
        active = [r for r in results if r.verdict not in (Verdict.SKIP, Verdict.ERROR)]
        for i in range(len(active)):
            for j in range(i + 1, len(active)):
                if active[i].verdict != active[j].verdict:
                    conflicts.append((i, j))
        return conflicts

    def _apply_strategy(
        self,
        results: List[RuleResult],
        conflicts: List[Tuple[int, int]],
    ) -> List[RuleResult]:
        """Apply the conflict resolution strategy."""
        if not conflicts:
            return list(results)

        if self._strategy == ConflictStrategy.FIRST_WINS:
            return self._resolve_first_wins(results)
        if self._strategy == ConflictStrategy.LAST_WINS:
            return self._resolve_last_wins(results)
        if self._strategy == ConflictStrategy.HIGHEST_SEVERITY:
            return self._resolve_highest_severity(results)
        if self._strategy == ConflictStrategy.LOWEST_SEVERITY:
            return self._resolve_lowest_severity(results)
        if self._strategy == ConflictStrategy.MERGE:
            return self._resolve_merge(results)
        if self._strategy == ConflictStrategy.MAJORITY_VOTE:
            return self._resolve_majority_vote(results)
        return list(results)

    def _resolve_first_wins(self, results: List[RuleResult]) -> List[RuleResult]:
        """Keep only the first result; discard subsequent conflicting results."""
        if not results:
            return []
        first = results[0]
        kept: List[RuleResult] = [first]
        for r in results[1:]:
            if r.verdict == first.verdict:
                kept.append(r)
        return kept

    def _resolve_last_wins(self, results: List[RuleResult]) -> List[RuleResult]:
        """Keep only the last result for each conflict group."""
        if not results:
            return []
        last = results[-1]
        kept: List[RuleResult] = []
        for r in results[:-1]:
            if r.verdict == last.verdict:
                kept.append(r)
        kept.append(last)
        return kept

    def _resolve_highest_severity(self, results: List[RuleResult]) -> List[RuleResult]:
        """Keep results with the highest severity level."""
        if not results:
            return []
        severity_order = {
            RuleSeverity.CRITICAL: 4,
            RuleSeverity.ERROR: 3,
            RuleSeverity.WARNING: 2,
            RuleSeverity.INFO: 1,
        }
        max_sev = max(severity_order.get(r.severity, 0) for r in results)
        return [r for r in results if severity_order.get(r.severity, 0) == max_sev]

    def _resolve_lowest_severity(self, results: List[RuleResult]) -> List[RuleResult]:
        """Keep results with the lowest severity level."""
        if not results:
            return []
        severity_order = {
            RuleSeverity.CRITICAL: 4,
            RuleSeverity.ERROR: 3,
            RuleSeverity.WARNING: 2,
            RuleSeverity.INFO: 1,
        }
        min_sev = min(severity_order.get(r.severity, 0) for r in results)
        return [r for r in results if severity_order.get(r.severity, 0) == min_sev]

    def _resolve_merge(self, results: List[RuleResult]) -> List[RuleResult]:
        """Merge all results into a single aggregated result."""
        if not results:
            return []
        merged_reasons: List[str] = []
        merged_details: Dict[str, Any] = {}
        for r in results:
            merged_reasons.extend(r.reasons)
            merged_details.update(r.details)

        all_passed = all(r.passed for r in results if r.verdict != Verdict.SKIP)
        worst_verdict = Verdict.PASS
        for r in results:
            if r.verdict == Verdict.FAIL:
                worst_verdict = Verdict.FAIL
                break
            if r.verdict == Verdict.ERROR:
                worst_verdict = Verdict.ERROR

        severity_order = {
            RuleSeverity.CRITICAL: 4,
            RuleSeverity.ERROR: 3,
            RuleSeverity.WARNING: 2,
            RuleSeverity.INFO: 1,
        }
        worst_severity = max(results, key=lambda r: severity_order.get(r.severity, 0)).severity

        merged = RuleResult(
            rule_id=results[0].rule_id,
            rule_name=f"merged_{results[0].rule_name}",
            verdict=worst_verdict,
            severity=worst_severity,
            reasons=merged_reasons,
            details=merged_details,
            duration_ms=sum(r.duration_ms for r in results),
        )
        return [merged]

    def _resolve_majority_vote(self, results: List[RuleResult]) -> List[RuleResult]:
        """Keep the verdict that appears most frequently."""
        if not results:
            return []
        active = [r for r in results if r.verdict not in (Verdict.SKIP, Verdict.ERROR)]
        if not active:
            return list(results)

        pass_count = sum(1 for r in active if r.passed)
        fail_count = len(active) - pass_count
        majority = Verdict.PASS if pass_count >= fail_count else Verdict.FAIL
        return [r for r in results if r.verdict == majority]

    @property
    def history(self) -> List[ConflictResolution]:
        return list(self._resolution_history)

    def reset_history(self) -> None:
        self._resolution_history.clear()


# ---------------------------------------------------------------------------
# CompositeRule
# ---------------------------------------------------------------------------

class CompositeRule(Rule):
    """Combines multiple sub-rules with a logical operator.

    Supports AND, OR, NOT, XOR, and IMPLIES composition. Conflicting results
    from sub-rules are resolved using the configured ConflictStrategy.
    """

    def __init__(
        self,
        rule_id: str,
        name: str,
        operands: List[Rule],
        combinator: ChainOperator = ChainOperator.AND,
        priority: int = 0,
        conflict_strategy: ConflictStrategy = ConflictStrategy.FIRST_WINS,
        rule_type: RuleType = RuleType.CONSTRAINT,
        severity: RuleSeverity = RuleSeverity.ERROR,
        status: RuleStatus = RuleStatus.ACTIVE,
        metadata: Optional[RuleMetadata] = None,
        enabled: bool = True,
    ) -> None:
        super().__init__(
            rule_id=rule_id,
            name=name,
            rule_type=rule_type,
            severity=severity,
            status=status,
            metadata=metadata,
            enabled=enabled,
        )
        self.operands = list(operands)
        self.combinator = combinator
        self.priority = priority
        self.conflict_strategy = conflict_strategy
        self._conflict_resolver = ConflictResolver(conflict_strategy)
        self._eval_count = 0
        self._total_duration_ms = 0.0
        logger.debug(
            "CompositeRule %s created with %d operands, combinator=%s",
            rule_id, len(operands), combinator.value,
        )

    def add_operand(self, rule: Rule) -> None:
        """Add a sub-rule operand."""
        self.operands.append(rule)
        logger.debug("Added operand %s to composite %s", rule.rule_id, self.rule_id)

    def remove_operand(self, rule_id: str) -> bool:
        """Remove a sub-rule operand by ID."""
        before = len(self.operands)
        self.operands = [r for r in self.operands if r.rule_id != rule_id]
        removed = len(self.operands) < before
        if removed:
            logger.debug("Removed operand %s from composite %s", rule_id, self.rule_id)
        return removed

    def get_operand(self, rule_id: str) -> Optional[Rule]:
        """Retrieve a sub-rule operand by ID."""
        for rule in self.operands:
            if rule.rule_id == rule_id:
                return rule
        return None

    def evaluate(self, context: EvaluationContext) -> RuleResult:
        """Evaluate all operands and combine results."""
        start = time.monotonic()

        applicable = [r for r in self.operands if r.is_applicable(context)]
        if not applicable:
            duration = (time.monotonic() - start) * 1000
            self._eval_count += 1
            self._total_duration_ms += duration
            return RuleResult(
                rule_id=self.rule_id,
                rule_name=self.name,
                verdict=Verdict.SKIP,
                severity=self.severity,
                reasons=["No applicable operands"],
                duration_ms=duration,
            )

        results: List[RuleResult] = []
        for operand in applicable:
            try:
                result = operand.evaluate(context)
                results.append(result)
            except Exception as exc:
                logger.exception("Operand %s raised exception", operand.rule_id)
                results.append(RuleResult(
                    rule_id=operand.rule_id,
                    rule_name=operand.name,
                    verdict=Verdict.ERROR,
                    severity=operand.severity,
                    reasons=[f"Exception: {type(exc).__name__}: {exc}"],
                ))

        # Resolve conflicts
        resolution = self._conflict_resolver.resolve(results)
        resolved = resolution.resolved_results

        # Combine verdicts
        verdict = self._combine_verdicts(resolved)
        duration = (time.monotonic() - start) * 1000

        reasons: List[str] = []
        if verdict == Verdict.FAIL:
            failed = [r for r in resolved if r.failed]
            for r in failed:
                reasons.extend(r.reasons)

        rule_result = RuleResult(
            rule_id=self.rule_id,
            rule_name=self.name,
            verdict=verdict,
            severity=self.severity,
            reasons=reasons,
            details={
                "combinator": self.combinator.value,
                "operand_count": len(applicable),
                "conflicts_resolved": resolution.conflicts_found,
                "strategy": self.conflict_strategy.value,
            },
            duration_ms=duration,
        )

        self._eval_count += 1
        self._total_duration_ms += duration
        return rule_result

    def _combine_verdicts(self, results: List[RuleResult]) -> Verdict:
        """Combine individual verdicts according to the combinator."""
        active = [r for r in results if r.verdict not in (Verdict.SKIP,)]
        if not active:
            return Verdict.SKIP

        if self.combinator == ChainOperator.AND:
            return Verdict.PASS if all(r.passed for r in active) else Verdict.FAIL

        if self.combinator == ChainOperator.OR:
            return Verdict.PASS if any(r.passed for r in active) else Verdict.FAIL

        if self.combinator == ChainOperator.NOT:
            return Verdict.PASS if all(r.failed for r in active) else Verdict.FAIL

        if self.combinator == ChainOperator.XOR:
            pass_count = sum(1 for r in active if r.passed)
            return Verdict.PASS if pass_count == 1 else Verdict.FAIL

        return Verdict.FAIL

    def resolve_conflicts(self, results: List[RuleResult]) -> List[RuleResult]:
        """Public API for conflict resolution."""
        resolution = self._conflict_resolver.resolve(results)
        return resolution.resolved_results

    @property
    def stats(self) -> Dict[str, Any]:
        """Return evaluation statistics."""
        return {
            "rule_id": self.rule_id,
            "operand_count": len(self.operands),
            "combinator": self.combinator.value,
            "evaluations": self._eval_count,
            "avg_duration_ms": (
                round(self._total_duration_ms / self._eval_count, 3)
                if self._eval_count > 0 else 0.0
            ),
        }

    def reset_stats(self) -> None:
        """Reset evaluation statistics."""
        self._eval_count = 0
        self._total_duration_ms = 0.0


# ---------------------------------------------------------------------------
# RuleGroup
# ---------------------------------------------------------------------------

class RuleGroup:
    """Groups related rules with shared evaluation behavior.

    A RuleGroup manages a set of rules that share a common mode (sequential,
    parallel, or priority-ordered) and collects group-level statistics.
    """

    def __init__(
        self,
        group_id: str,
        name: str,
        mode: GroupMode = GroupMode.SEQUENTIAL,
        operator: ChainOperator = ChainOperator.AND,
        stop_on_first_fail: bool = False,
        description: str = "",
    ) -> None:
        self.group_id = group_id
        self.name = name
        self.mode = mode
        self.operator = operator
        self.stop_on_first_fail = stop_on_first_fail
        self.description = description
        self._rules: List[Rule] = []
        self._stats = RuleGroupStats(group_id=group_id)
        logger.debug("RuleGroup '%s' created (mode=%s)", name, mode.value)

    def add_rule(self, rule: Rule) -> None:
        """Add a rule to the group."""
        self._rules.append(rule)
        self._rules.sort(key=lambda r: getattr(r, 'priority', 0), reverse=True)
        logger.debug("Added rule %s to group %s", rule.rule_id, self.group_id)

    def add_rules(self, rules: Sequence[Rule]) -> None:
        """Add multiple rules to the group."""
        for rule in rules:
            self.add_rule(rule)

    def remove_rule(self, rule_id: str) -> bool:
        """Remove a rule from the group by ID."""
        before = len(self._rules)
        self._rules = [r for r in self._rules if r.rule_id != rule_id]
        removed = len(self._rules) < before
        if removed:
            logger.debug("Removed rule %s from group %s", rule_id, self.group_id)
        return removed

    def get_rule(self, rule_id: str) -> Optional[Rule]:
        """Retrieve a rule by ID."""
        for rule in self._rules:
            if rule.rule_id == rule_id:
                return rule
        return None

    def evaluate(self, context: EvaluationContext) -> List[RuleResult]:
        """Evaluate all rules in the group."""
        start = time.monotonic()
        results: List[RuleResult] = []

        if self.mode == GroupMode.SEQUENTIAL:
            results = self._evaluate_sequential(context)
        elif self.mode == GroupMode.PRIORITY_ORDERED:
            results = self._evaluate_priority(context)
        else:
            results = self._evaluate_sequential(context)

        # Update stats
        self._stats.total_evaluations += 1
        duration = (time.monotonic() - start) * 1000
        self._stats.total_duration_ms += duration
        self._stats.avg_duration_ms = (
            self._stats.total_duration_ms / self._stats.total_evaluations
        )

        for r in results:
            if r.passed:
                self._stats.total_pass += 1
            elif r.failed:
                self._stats.total_fail += 1
            else:
                self._stats.total_skip += 1

        return results

    def _evaluate_sequential(self, context: EvaluationContext) -> List[RuleResult]:
        """Evaluate rules in their current order."""
        results: List[RuleResult] = []
        for rule in self._rules:
            if not rule.is_applicable(context):
                results.append(RuleResult(
                    rule_id=rule.rule_id,
                    rule_name=rule.name,
                    verdict=Verdict.SKIP,
                    severity=rule.severity,
                ))
                continue
            try:
                result = rule.evaluate(context)
                results.append(result)
            except Exception as exc:
                logger.exception("Rule %s raised exception", rule.rule_id)
                results.append(RuleResult(
                    rule_id=rule.rule_id,
                    rule_name=rule.name,
                    verdict=Verdict.ERROR,
                    severity=rule.severity,
                    reasons=[f"Exception: {type(exc).__name__}: {exc}"],
                ))

            if self.stop_on_first_fail and results[-1].failed:
                break

        return results

    def _evaluate_priority(self, context: EvaluationContext) -> List[RuleResult]:
        """Evaluate rules in priority order (highest first)."""
        sorted_rules = sorted(
            self._rules,
            key=lambda r: getattr(r, 'priority', 0),
            reverse=True,
        )
        results: List[RuleResult] = []
        for rule in sorted_rules:
            if not rule.is_applicable(context):
                continue
            try:
                result = rule.evaluate(context)
                results.append(result)
            except Exception as exc:
                logger.exception("Rule %s raised exception", rule.rule_id)
                results.append(RuleResult(
                    rule_id=rule.rule_id,
                    rule_name=rule.name,
                    verdict=Verdict.ERROR,
                    severity=rule.severity,
                    reasons=[f"Exception: {type(exc).__name__}: {exc}"],
                ))

            if self.stop_on_first_fail and results[-1].failed:
                break

        return results

    @property
    def rules(self) -> List[Rule]:
        return list(self._rules)

    @property
    def stats(self) -> Dict[str, Any]:
        return self._stats.to_dict()

    def reset_stats(self) -> None:
        self._stats = RuleGroupStats(group_id=self.group_id)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "group_id": self.group_id,
            "name": self.name,
            "mode": self.mode.value,
            "operator": self.operator.value,
            "rule_count": len(self._rules),
            "rule_ids": [r.rule_id for r in self._rules],
            "description": self.description,
        }


# ---------------------------------------------------------------------------
# CompositeRuleBuilder — fluent API for building composite rules
# ---------------------------------------------------------------------------

class CompositeRuleBuilder:
    """Fluent builder for constructing CompositeRule instances."""

    def __init__(self, rule_id: str, name: str) -> None:
        self._rule_id = rule_id
        self._name = name
        self._operands: List[Rule] = []
        self._combinator = ChainOperator.AND
        self._priority = 0
        self._conflict_strategy = ConflictStrategy.FIRST_WINS
        self._rule_type = RuleType.CONSTRAINT
        self._severity = RuleSeverity.ERROR
        self._metadata = RuleMetadata()

    def with_operand(self, rule: Rule) -> "CompositeRuleBuilder":
        self._operands.append(rule)
        return self

    def with_operands(self, rules: List[Rule]) -> "CompositeRuleBuilder":
        self._operands.extend(rules)
        return self

    def with_combinator(self, op: ChainOperator) -> "CompositeRuleBuilder":
        self._combinator = op
        return self

    def with_priority(self, priority: int) -> "CompositeRuleBuilder":
        self._priority = priority
        return self

    def with_conflict_strategy(self, strategy: ConflictStrategy) -> "CompositeRuleBuilder":
        self._conflict_strategy = strategy
        return self

    def with_rule_type(self, rule_type: RuleType) -> "CompositeRuleBuilder":
        self._rule_type = rule_type
        return self

    def with_severity(self, severity: RuleSeverity) -> "CompositeRuleBuilder":
        self._severity = severity
        return self

    def with_description(self, desc: str) -> "CompositeRuleBuilder":
        self._metadata.description = desc
        return self

    def with_tags(self, tags: Set[str]) -> "CompositeRuleBuilder":
        self._metadata.tags = tags
        return self

    def build(self) -> CompositeRule:
        """Build and return the CompositeRule."""
        return CompositeRule(
            rule_id=self._rule_id,
            name=self._name,
            operands=self._operands,
            combinator=self._combinator,
            priority=self._priority,
            conflict_strategy=self._conflict_strategy,
            rule_type=self._rule_type,
            severity=self._severity,
            metadata=self._metadata,
        )


# ---------------------------------------------------------------------------
# CompositeRuleEngine — engine with composite rule support
# ---------------------------------------------------------------------------

class CompositeRuleEngine:
    """Extended rule engine with support for composite rules and groups."""

    def __init__(
        self,
        base_engine: Optional[RuleEngine] = None,
        default_conflict_strategy: ConflictStrategy = ConflictStrategy.FIRST_WINS,
    ) -> None:
        self._engine = base_engine or RuleEngine()
        self._composites: Dict[str, CompositeRule] = {}
        self._groups: Dict[str, RuleGroup] = {}
        self._default_conflict_strategy = default_conflict_strategy
        self._total_evaluations = 0
        logger.info("CompositeRuleEngine initialized")

    def add_composite(self, composite: CompositeRule) -> None:
        """Register a composite rule."""
        self._composites[composite.rule_id] = composite
        # Also register operands with the base engine
        for operand in composite.operands:
            self._engine.add_rule(operand)
        logger.debug("Registered composite %s with %d operands", composite.rule_id, len(composite.operands))

    def remove_composite(self, rule_id: str) -> bool:
        """Remove a composite rule."""
        removed = self._composites.pop(rule_id, None) is not None
        if removed:
            logger.debug("Removed composite %s", rule_id)
        return removed

    def get_composite(self, rule_id: str) -> Optional[CompositeRule]:
        return self._composites.get(rule_id)

    def add_group(self, group: RuleGroup) -> None:
        """Register a rule group."""
        self._groups[group.group_id] = group
        for rule in group.rules:
            self._engine.add_rule(rule)
        logger.debug("Registered group %s with %d rules", group.group_id, len(group.rules))

    def remove_group(self, group_id: str) -> bool:
        removed = self._groups.pop(group_id, None) is not None
        if removed:
            logger.debug("Removed group %s", group_id)
        return removed

    def get_group(self, group_id: str) -> Optional[RuleGroup]:
        return self._groups.get(group_id)

    def evaluate(
        self,
        context: EvaluationContext,
        composite_ids: Optional[List[str]] = None,
        group_ids: Optional[List[str]] = None,
    ) -> EvaluationReport:
        """Evaluate composites, groups, and standalone rules."""
        start = time.monotonic()
        report = EvaluationReport(context=context)
        all_results: List[RuleResult] = []

        # Evaluate composites
        target_composites: List[CompositeRule]
        if composite_ids:
            target_composites = [self._composites[cid] for cid in composite_ids if cid in self._composites]
        else:
            target_composites = list(self._composites.values())

        for composite in target_composites:
            result = composite.evaluate(context)
            all_results.append(result)

        # Evaluate groups
        target_groups: List[RuleGroup]
        if group_ids:
            target_groups = [self._groups[gid] for gid in group_ids if gid in self._groups]
        else:
            target_groups = list(self._groups.values())

        for group in target_groups:
            group_results = group.evaluate(context)
            all_results.extend(group_results)

        # Aggregate
        report.all_results = all_results
        report.total_rules_evaluated = len(all_results)
        failed = [r for r in all_results if r.failed]
        critical = [r for r in failed if r.severity == RuleSeverity.CRITICAL]

        if not failed:
            report.overall_verdict = Verdict.PASS
        elif critical:
            report.overall_verdict = Verdict.FAIL
        else:
            report.overall_verdict = Verdict.FAIL

        report.total_duration_ms = (time.monotonic() - start) * 1000
        self._total_evaluations += 1

        logger.info(
            "CompositeRuleEngine evaluation #%d: %d results, verdict=%s",
            self._total_evaluations, len(all_results), report.overall_verdict.value,
        )
        return report

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "composites": len(self._composites),
            "groups": len(self._groups),
            "total_evaluations": self._total_evaluations,
            "base_engine": self._engine.stats,
        }

    def export_composites(self) -> List[Dict[str, Any]]:
        """Serialize composite rules to dictionaries."""
        exported = []
        for composite in self._composites.values():
            exported.append({
                "rule_id": composite.rule_id,
                "name": composite.name,
                "combinator": composite.combinator.value,
                "priority": composite.priority,
                "conflict_strategy": composite.conflict_strategy.value,
                "operands": [r.rule_id for r in composite.operands],
                "stats": composite.stats,
            })
        return exported

    def export_groups(self) -> List[Dict[str, Any]]:
        """Serialize rule groups to dictionaries."""
        return [g.to_dict() for g in self._groups.values()]
