"""
Rule evaluation engine for the Multi-Agent Engineering System.

Provides a comprehensive rule engine that evaluates rules against inputs and
outputs. Supports multiple rule types (validation, safety, policy, constraint),
chaining logic (AND/OR/NOT), result caching, and priority-based execution.

Usage:
    engine = RuleEngine()
    engine.add_rule(Rule(name="max_length", rule_type=RuleType.VALIDATION, ...))
    result = engine.evaluate(input_data={"prompt": "hello"})
"""

from __future__ import annotations

import abc
import asyncio
import hashlib
import json
import logging
import re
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

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums & Constants
# ---------------------------------------------------------------------------

class RuleType(Enum):
    """Classification of rule categories."""
    VALIDATION = "validation"
    SAFETY = "safety"
    POLICY = "policy"
    CONSTRAINT = "constraint"
    COMPLIANCE = "compliance"


class RuleSeverity(Enum):
    """Severity levels for rule violations."""
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class RuleStatus(Enum):
    """Lifecycle states of a rule."""
    ACTIVE = "active"
    INACTIVE = "inactive"
    DRAFT = "draft"
    DEPRECATED = "deprecated"


class Verdict(Enum):
    """Outcome of a single rule evaluation."""
    PASS = "pass"
    FAIL = "fail"
    SKIP = "skip"
    ERROR = "error"


class ChainOperator(Enum):
    """Logical operators for rule chaining."""
    AND = "and"
    OR = "or"
    NOT = "not"
    XOR = "xor"
    IMPLIES = "implies"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class RuleMetadata:
    """Metadata attached to every rule."""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    version: int = 1
    author: str = ""
    tags: Set[str] = field(default_factory=set)
    description: str = ""
    rationale: str = ""
    references: List[str] = field(default_factory=list)


@dataclass
class EvaluationContext:
    """Immutable snapshot of data passed to rule evaluation."""
    input_data: Dict[str, Any]
    output_data: Optional[Dict[str, Any]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    agent_id: Optional[str] = None
    session_id: Optional[str] = None
    timestamp: float = field(default_factory=time.time)

    def get(self, key: str, default: Any = None) -> Any:
        """Retrieve a value from input_data or metadata."""
        if key in self.input_data:
            return self.input_data[key]
        return self.metadata.get(key, default)


@dataclass
class RuleResult:
    """Result produced by evaluating a single rule."""
    rule_id: str
    rule_name: str
    verdict: Verdict
    severity: RuleSeverity
    reasons: List[str] = field(default_factory=list)
    details: Dict[str, Any] = field(default_factory=dict)
    duration_ms: float = 0.0
    timestamp: float = field(default_factory=time.time)
    cached: bool = False

    @property
    def passed(self) -> bool:
        return self.verdict == Verdict.PASS

    @property
    def failed(self) -> bool:
        return self.verdict == Verdict.FAIL

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "rule_name": self.rule_name,
            "verdict": self.verdict.value,
            "severity": self.severity.value,
            "reasons": self.reasons,
            "details": self.details,
            "duration_ms": round(self.duration_ms, 3),
            "timestamp": self.timestamp,
            "cached": self.cached,
        }


@dataclass
class ChainResult:
    """Aggregated result from evaluating a chain of rules."""
    chain_id: str
    operator: ChainOperator
    results: List[RuleResult] = field(default_factory=list)
    verdict: Verdict = Verdict.PASS
    passed_count: int = 0
    failed_count: int = 0
    skipped_count: int = 0
    total_duration_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chain_id": self.chain_id,
            "operator": self.operator.value,
            "verdict": self.verdict.value,
            "passed_count": self.passed_count,
            "failed_count": self.failed_count,
            "skipped_count": self.skipped_count,
            "total_duration_ms": round(self.total_duration_ms, 3),
            "results": [r.to_dict() for r in self.results],
        }


@dataclass
class EvaluationReport:
    """Top-level report produced by a full engine evaluation."""
    context: EvaluationContext
    chain_results: List[ChainResult] = field(default_factory=list)
    all_results: List[RuleResult] = field(default_factory=list)
    overall_verdict: Verdict = Verdict.PASS
    total_rules_evaluated: int = 0
    total_duration_ms: float = 0.0
    timestamp: float = field(default_factory=time.time)

    @property
    def failed_rules(self) -> List[RuleResult]:
        return [r for r in self.all_results if r.failed]

    @property
    def critical_failures(self) -> List[RuleResult]:
        return [
            r for r in self.all_results
            if r.failed and r.severity == RuleSeverity.CRITICAL
        ]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "overall_verdict": self.overall_verdict.value,
            "total_rules_evaluated": self.total_rules_evaluated,
            "total_duration_ms": round(self.total_duration_ms, 3),
            "timestamp": self.timestamp,
            "chain_results": [cr.to_dict() for cr in self.chain_results],
            "failed_rules": [r.to_dict() for r in self.failed_rules],
            "critical_failures": [r.to_dict() for r in self.critical_failures],
        }


# ---------------------------------------------------------------------------
# Rule base class
# ---------------------------------------------------------------------------

class Rule(abc.ABC):
    """Abstract base for all rule implementations."""

    def __init__(
        self,
        rule_id: str,
        name: str,
        rule_type: RuleType,
        severity: RuleSeverity = RuleSeverity.ERROR,
        status: RuleStatus = RuleStatus.ACTIVE,
        metadata: Optional[RuleMetadata] = None,
        enabled: bool = True,
    ) -> None:
        self.rule_id = rule_id
        self.name = name
        self.rule_type = rule_type
        self.severity = severity
        self.status = status
        self.metadata = metadata or RuleMetadata()
        self.enabled = enabled

    @abc.abstractmethod
    def evaluate(self, context: EvaluationContext) -> RuleResult:
        """Evaluate this rule against the given context."""
        ...

    def is_applicable(self, context: EvaluationContext) -> bool:
        """Override to conditionally skip evaluation."""
        return self.enabled and self.status == RuleStatus.ACTIVE

    def __repr__(self) -> str:
        return (
            f"<Rule id={self.rule_id!r} name={self.name!r} "
            f"type={self.rule_type.value} severity={self.severity.value}>"
        )


# ---------------------------------------------------------------------------
# Built-in concrete rules
# ---------------------------------------------------------------------------

class MaxLengthRule(Rule):
    """Enforces a maximum length on a named input field."""

    def __init__(
        self,
        rule_id: str,
        field_name: str,
        max_length: int,
        name: str = "max_length",
        severity: RuleSeverity = RuleSeverity.ERROR,
    ) -> None:
        super().__init__(rule_id=rule_id, name=name, rule_type=RuleType.VALIDATION, severity=severity)
        self.field_name = field_name
        self.max_length = max_length

    def evaluate(self, context: EvaluationContext) -> RuleResult:
        start = time.monotonic()
        value = context.get(self.field_name, "")
        length = len(str(value))
        passed = length <= self.max_length
        duration = (time.monotonic() - start) * 1000
        return RuleResult(
            rule_id=self.rule_id,
            rule_name=self.name,
            verdict=Verdict.PASS if passed else Verdict.FAIL,
            severity=self.severity,
            reasons=[] if passed else [f"Field '{self.field_name}' length {length} exceeds max {self.max_length}"],
            details={"field": self.field_name, "length": length, "max": self.max_length},
            duration_ms=duration,
        )


class MinLengthRule(Rule):
    """Enforces a minimum length on a named input field."""

    def __init__(
        self,
        rule_id: str,
        field_name: str,
        min_length: int,
        name: str = "min_length",
        severity: RuleSeverity = RuleSeverity.ERROR,
    ) -> None:
        super().__init__(rule_id=rule_id, name=name, rule_type=RuleType.VALIDATION, severity=severity)
        self.field_name = field_name
        self.min_length = min_length

    def evaluate(self, context: EvaluationContext) -> RuleResult:
        start = time.monotonic()
        value = context.get(self.field_name, "")
        length = len(str(value))
        passed = length >= self.min_length
        duration = (time.monotonic() - start) * 1000
        return RuleResult(
            rule_id=self.rule_id,
            rule_name=self.name,
            verdict=Verdict.PASS if passed else Verdict.FAIL,
            severity=self.severity,
            reasons=[] if passed else [f"Field '{self.field_name}' length {length} below min {self.min_length}"],
            details={"field": self.field_name, "length": length, "min": self.min_length},
            duration_ms=duration,
        )


class RegexMatchRule(Rule):
    """Validates a field against a regular expression pattern."""

    def __init__(
        self,
        rule_id: str,
        field_name: str,
        pattern: str,
        name: str = "regex_match",
        severity: RuleSeverity = RuleSeverity.ERROR,
        negate: bool = False,
    ) -> None:
        super().__init__(rule_id=rule_id, name=name, rule_type=RuleType.VALIDATION, severity=severity)
        self.field_name = field_name
        self.pattern = re.compile(pattern)
        self.pattern_str = pattern
        self.negate = negate

    def evaluate(self, context: EvaluationContext) -> RuleResult:
        start = time.monotonic()
        value = str(context.get(self.field_name, ""))
        matched = bool(self.pattern.search(value))
        if self.negate:
            passed = not matched
        else:
            passed = matched
        duration = (time.monotonic() - start) * 1000
        return RuleResult(
            rule_id=self.rule_id,
            rule_name=self.name,
            verdict=Verdict.PASS if passed else Verdict.FAIL,
            severity=self.severity,
            reasons=[] if passed else [f"Field '{self.field_name}' {'must not match' if self.negate else 'does not match'} pattern '{self.pattern_str}'"],
            details={"field": self.field_name, "matched": matched, "negate": self.negate},
            duration_ms=duration,
        )


class TypeCheckRule(Rule):
    """Validates that a field is of the expected Python type."""

    def __init__(
        self,
        rule_id: str,
        field_name: str,
        expected_type: Type,
        name: str = "type_check",
        severity: RuleSeverity = RuleSeverity.ERROR,
        nullable: bool = False,
    ) -> None:
        super().__init__(rule_id=rule_id, name=name, rule_type=RuleType.VALIDATION, severity=severity)
        self.field_name = field_name
        self.expected_type = expected_type
        self.nullable = nullable

    def evaluate(self, context: EvaluationContext) -> RuleResult:
        start = time.monotonic()
        value = context.get(self.field_name)
        if value is None and self.nullable:
            duration = (time.monotonic() - start) * 1000
            return RuleResult(
                rule_id=self.rule_id, rule_name=self.name, verdict=Verdict.PASS,
                severity=self.severity, duration_ms=duration,
            )
        passed = isinstance(value, self.expected_type)
        duration = (time.monotonic() - start) * 1000
        return RuleResult(
            rule_id=self.rule_id,
            rule_name=self.name,
            verdict=Verdict.PASS if passed else Verdict.FAIL,
            severity=self.severity,
            reasons=[] if passed else [
                f"Field '{self.field_name}' expected {self.expected_type.__name__}, "
                f"got {type(value).__name__}"
            ],
            details={"field": self.field_name, "expected": self.expected_type.__name__, "actual": type(value).__name__},
            duration_ms=duration,
        )


class AllowlistRule(Rule):
    """Ensures a field's value is within an allowed set."""

    def __init__(
        self,
        rule_id: str,
        field_name: str,
        allowed: Set[Any],
        name: str = "allowlist",
        severity: RuleSeverity = RuleSeverity.ERROR,
    ) -> None:
        super().__init__(rule_id=rule_id, name=name, rule_type=RuleType.CONSTRAINT, severity=severity)
        self.field_name = field_name
        self.allowed = allowed

    def evaluate(self, context: EvaluationContext) -> RuleResult:
        start = time.monotonic()
        value = context.get(self.field_name)
        passed = value in self.allowed
        duration = (time.monotonic() - start) * 1000
        return RuleResult(
            rule_id=self.rule_id,
            rule_name=self.name,
            verdict=Verdict.PASS if passed else Verdict.FAIL,
            severity=self.severity,
            reasons=[] if passed else [
                f"Field '{self.field_name}' value '{value}' not in allowlist"
            ],
            details={"field": self.field_name, "value": str(value), "allowed_count": len(self.allowed)},
            duration_ms=duration,
        )


class DenylistRule(Rule):
    """Ensures a field's value is NOT in a denied set."""

    def __init__(
        self,
        rule_id: str,
        field_name: str,
        denied: Set[Any],
        name: str = "denylist",
        severity: RuleSeverity = RuleSeverity.ERROR,
    ) -> None:
        super().__init__(rule_id=rule_id, name=name, rule_type=RuleType.SAFETY, severity=severity)
        self.field_name = field_name
        self.denied = denied

    def evaluate(self, context: EvaluationContext) -> RuleResult:
        start = time.monotonic()
        value = context.get(self.field_name)
        passed = value not in self.denied
        duration = (time.monotonic() - start) * 1000
        return RuleResult(
            rule_id=self.rule_id,
            rule_name=self.name,
            verdict=Verdict.PASS if passed else Verdict.FAIL,
            severity=self.severity,
            reasons=[] if passed else [
                f"Field '{self.field_name}' value '{value}' is in denylist"
            ],
            details={"field": self.field_name, "value": str(value)},
            duration_ms=duration,
        )


class CustomRule(Rule):
    """Rule backed by a user-supplied callable predicate."""

    def __init__(
        self,
        rule_id: str,
        name: str,
        predicate: Callable[[EvaluationContext], Tuple[bool, List[str]]],
        rule_type: RuleType = RuleType.CONSTRAINT,
        severity: RuleSeverity = RuleSeverity.ERROR,
    ) -> None:
        super().__init__(rule_id=rule_id, name=name, rule_type=rule_type, severity=severity)
        self._predicate = predicate

    def evaluate(self, context: EvaluationContext) -> RuleResult:
        start = time.monotonic()
        try:
            passed, reasons = self._predicate(context)
        except Exception as exc:
            duration = (time.monotonic() - start) * 1000
            return RuleResult(
                rule_id=self.rule_id, rule_name=self.name, verdict=Verdict.ERROR,
                severity=self.severity, reasons=[f"Predicate raised {type(exc).__name__}: {exc}"],
                duration_ms=duration,
            )
        duration = (time.monotonic() - start) * 1000
        return RuleResult(
            rule_id=self.rule_id,
            rule_name=self.name,
            verdict=Verdict.PASS if passed else Verdict.FAIL,
            severity=self.severity,
            reasons=reasons,
            duration_ms=duration,
        )


# ---------------------------------------------------------------------------
# Rule chain
# ---------------------------------------------------------------------------

@dataclass
class RuleChain:
    """Groups rules with a logical operator for combined evaluation."""
    chain_id: str
    rules: List[Rule]
    operator: ChainOperator = ChainOperator.AND
    description: str = ""
    stop_on_first_fail: bool = False

    def __repr__(self) -> str:
        return f"<RuleChain id={self.chain_id!r} op={self.operator.value} rules={len(self.rules)}>"


# ---------------------------------------------------------------------------
# Result cache
# ---------------------------------------------------------------------------

class ResultCache:
    """LRU-style cache keyed by (rule_id + context hash) with TTL."""

    def __init__(self, max_size: int = 1024, ttl_seconds: float = 60.0) -> None:
        self._max_size = max_size
        self._ttl = ttl_seconds
        self._store: Dict[str, Tuple[RuleResult, float]] = {}
        self._access_order: List[str] = []

    @staticmethod
    def _make_key(rule_id: str, context: EvaluationContext) -> str:
        raw = json.dumps({
            "rule_id": rule_id,
            "input": context.input_data,
            "output": context.output_data,
        }, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode()).hexdigest()

    def get(self, rule_id: str, context: EvaluationContext) -> Optional[RuleResult]:
        key = self._make_key(rule_id, context)
        entry = self._store.get(key)
        if entry is None:
            return None
        result, stored_at = entry
        if (time.time() - stored_at) > self._ttl:
            self._evict(key)
            return None
        self._touch(key)
        result.cached = True
        return result

    def put(self, rule_id: str, context: EvaluationContext, result: RuleResult) -> None:
        key = self._make_key(rule_id, context)
        if key in self._store:
            self._touch(key)
            self._store[key] = (result, time.time())
            return
        if len(self._store) >= self._max_size:
            oldest = self._access_order.pop(0)
            self._store.pop(oldest, None)
        self._store[key] = (result, time.time())
        self._access_order.append(key)

    def _touch(self, key: str) -> None:
        if key in self._access_order:
            self._access_order.remove(key)
        self._access_order.append(key)

    def _evict(self, key: str) -> None:
        self._store.pop(key, None)
        if key in self._access_order:
            self._access_order.remove(key)

    def clear(self) -> None:
        self._store.clear()
        self._access_order.clear()

    @property
    def size(self) -> int:
        return len(self._store)


# ---------------------------------------------------------------------------
# Rule engine
# ---------------------------------------------------------------------------

class RuleEngine:
    """Central rule engine that registers rules, chains, and evaluates them."""

    def __init__(
        self,
        cache_enabled: bool = True,
        cache_max_size: int = 1024,
        cache_ttl: float = 60.0,
        fail_fast: bool = False,
        max_chain_depth: int = 10,
    ) -> None:
        self._rules: Dict[str, Rule] = {}
        self._chains: Dict[str, RuleChain] = {}
        self._cache: Optional[ResultCache] = ResultCache(cache_max_size, cache_ttl) if cache_enabled else None
        self._fail_fast = fail_fast
        self._max_chain_depth = max_chain_depth
        self._evaluation_count = 0
        self._total_duration_ms = 0.0
        logger.info("RuleEngine initialized (cache=%s, fail_fast=%s)", cache_enabled, fail_fast)

    # -- Registration -------------------------------------------------------

    def add_rule(self, rule: Rule) -> None:
        if rule.rule_id in self._rules:
            logger.warning("Overwriting existing rule %s", rule.rule_id)
        self._rules[rule.rule_id] = rule
        logger.debug("Registered rule %s (%s)", rule.rule_id, rule.name)

    def add_rules(self, rules: Sequence[Rule]) -> None:
        for rule in rules:
            self.add_rule(rule)

    def remove_rule(self, rule_id: str) -> bool:
        removed = self._rules.pop(rule_id, None) is not None
        if removed:
            logger.debug("Removed rule %s", rule_id)
        return removed

    def get_rule(self, rule_id: str) -> Optional[Rule]:
        return self._rules.get(rule_id)

    def list_rules(
        self,
        rule_type: Optional[RuleType] = None,
        status: Optional[RuleStatus] = None,
    ) -> List[Rule]:
        rules = list(self._rules.values())
        if rule_type is not None:
            rules = [r for r in rules if r.rule_type == rule_type]
        if status is not None:
            rules = [r for r in rules if r.status == status]
        return rules

    def add_chain(self, chain: RuleChain) -> None:
        if chain.chain_id in self._chains:
            logger.warning("Overwriting existing chain %s", chain.chain_id)
        self._chains[chain.chain_id] = chain
        logger.debug("Registered chain %s with %d rules", chain.chain_id, len(chain.rules))

    def remove_chain(self, chain_id: str) -> bool:
        return self._chains.pop(chain_id, None) is not None

    def get_chain(self, chain_id: str) -> Optional[RuleChain]:
        return self._chains.get(chain_id)

    # -- Cache ---------------------------------------------------------------

    def clear_cache(self) -> None:
        if self._cache is not None:
            self._cache.clear()
            logger.debug("Rule cache cleared")

    @property
    def cache_size(self) -> int:
        return self._cache.size if self._cache else 0

    # -- Single rule evaluation ----------------------------------------------

    def _evaluate_single(self, rule: Rule, context: EvaluationContext) -> RuleResult:
        if not rule.is_applicable(context):
            return RuleResult(
                rule_id=rule.rule_id, rule_name=rule.name,
                verdict=Verdict.SKIP, severity=rule.severity,
                reasons=["Rule not applicable or inactive"],
            )

        if self._cache is not None:
            cached = self._cache.get(rule.rule_id, context)
            if cached is not None:
                return cached

        start = time.monotonic()
        try:
            result = rule.evaluate(context)
        except Exception as exc:
            duration = (time.monotonic() - start) * 1000
            result = RuleResult(
                rule_id=rule.rule_id, rule_name=rule.name,
                verdict=Verdict.ERROR, severity=rule.severity,
                reasons=[f"Unhandled exception: {type(exc).__name__}: {exc}"],
                duration_ms=duration,
            )
            logger.exception("Rule %s raised unhandled exception", rule.rule_id)

        if self._cache is not None and result.verdict != Verdict.ERROR:
            self._cache.put(rule.rule_id, context, result)
        return result

    # -- Chain evaluation ----------------------------------------------------

    def _evaluate_chain(self, chain: RuleChain, context: EvaluationContext) -> ChainResult:
        chain_result = ChainResult(chain_id=chain.chain_id, operator=chain.operator)
        start = time.monotonic()

        for rule in chain.rules:
            result = self._evaluate_single(rule, context)
            chain_result.results.append(result)

            if result.passed:
                chain_result.passed_count += 1
            elif result.failed:
                chain_result.failed_count += 1
            else:
                chain_result.skipped_count += 1

            if chain.stop_on_first_fail and result.failed:
                break

        chain_result.verdict = self._resolve_chain_verdict(chain.operator, chain_result.results)
        chain_result.total_duration_ms = (time.monotonic() - start) * 1000
        return chain_result

    @staticmethod
    def _resolve_chain_verdict(operator: ChainOperator, results: List[RuleResult]) -> Verdict:
        active = [r for r in results if r.verdict != Verdict.SKIP]
        if not active:
            return Verdict.SKIP

        if operator == ChainOperator.AND:
            return Verdict.PASS if all(r.passed for r in active) else Verdict.FAIL
        if operator == ChainOperator.OR:
            return Verdict.PASS if any(r.passed for r in active) else Verdict.FAIL
        if operator == ChainOperator.NOT:
            failed = sum(1 for r in active if r.failed)
            return Verdict.PASS if failed == len(active) else Verdict.FAIL
        if operator == ChainOperator.XOR:
            passed_count = sum(1 for r in active if r.passed)
            return Verdict.PASS if passed_count == 1 else Verdict.FAIL
        if operator == ChainOperator.IMPLIES:
            # A → B  equivalent to (NOT A) OR B
            for r in active:
                if r.failed:
                    # Find the "then" clause — assume last rule
                    pass
            return Verdict.PASS if all(r.passed for r in active) else Verdict.FAIL
        return Verdict.FAIL

    # -- Full evaluation -----------------------------------------------------

    def evaluate(
        self,
        context: EvaluationContext,
        rule_ids: Optional[List[str]] = None,
        chain_ids: Optional[List[str]] = None,
        include_all_rules: bool = False,
    ) -> EvaluationReport:
        """Run evaluation across selected rules and chains."""
        start = time.monotonic()
        report = EvaluationReport(context=context)

        # Evaluate chains
        target_chains: List[RuleChain]
        if chain_ids:
            target_chains = [self._chains[cid] for cid in chain_ids if cid in self._chains]
        else:
            target_chains = list(self._chains.values())

        evaluated_rule_ids: Set[str] = set()

        for chain in target_chains:
            chain_result = self._evaluate_chain(chain, context)
            report.chain_results.append(chain_result)
            for r in chain_result.results:
                report.all_results.append(r)
                evaluated_rule_ids.add(r.rule_id)

        # Evaluate standalone rules (not already covered by chains)
        if include_all_rules or rule_ids:
            target_rules: List[Rule]
            if rule_ids:
                target_rules = [self._rules[rid] for rid in rule_ids if rid in self._rules]
            else:
                target_rules = [r for r in self._rules.values() if r.rule_id not in evaluated_rule_ids]

            for rule in target_rules:
                result = self._evaluate_single(rule, context)
                report.all_results.append(result)
                evaluated_rule_ids.add(rule.rule_id)

        # Aggregate
        report.total_rules_evaluated = len(report.all_results)
        failed = report.failed_rules
        if not failed:
            report.overall_verdict = Verdict.PASS
        elif any(r.severity == RuleSeverity.CRITICAL for r in failed):
            report.overall_verdict = Verdict.FAIL
        else:
            report.overall_verdict = Verdict.FAIL

        report.total_duration_ms = (time.monotonic() - start) * 1000
        self._evaluation_count += 1
        self._total_duration_ms += report.total_duration_ms

        logger.info(
            "Evaluation #%d complete: %d rules, verdict=%s, %.1fms",
            self._evaluation_count, report.total_rules_evaluated,
            report.overall_verdict.value, report.total_duration_ms,
        )
        return report

    def evaluate_async(
        self,
        context: EvaluationContext,
        rule_ids: Optional[List[str]] = None,
        chain_ids: Optional[List[str]] = None,
    ) -> asyncio.coroutine:
        """Async wrapper around evaluate for integration with async workflows."""
        loop = asyncio.get_event_loop()
        return loop.run_in_executor(
            None, lambda: self.evaluate(context, rule_ids, chain_ids)
        )

    # -- Stats ---------------------------------------------------------------

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "total_rules": len(self._rules),
            "total_chains": len(self._chains),
            "evaluation_count": self._evaluation_count,
            "total_duration_ms": round(self._total_duration_ms, 3),
            "avg_duration_ms": (
                round(self._total_duration_ms / self._evaluation_count, 3)
                if self._evaluation_count > 0 else 0.0
            ),
            "cache_size": self.cache_size,
        }

    def reset_stats(self) -> None:
        self._evaluation_count = 0
        self._total_duration_ms = 0.0

    # -- Bulk operations -----------------------------------------------------

    def enable_rule(self, rule_id: str) -> bool:
        rule = self._rules.get(rule_id)
        if rule:
            rule.enabled = True
            return True
        return False

    def disable_rule(self, rule_id: str) -> bool:
        rule = self._rules.get(rule_id)
        if rule:
            rule.enabled = False
            return True
        return False

    def enable_rules_by_type(self, rule_type: RuleType) -> int:
        count = 0
        for rule in self._rules.values():
            if rule.rule_type == rule_type:
                rule.enabled = True
                count += 1
        return count

    def disable_rules_by_type(self, rule_type: RuleType) -> int:
        count = 0
        for rule in self._rules.values():
            if rule.rule_type == rule_type:
                rule.enabled = False
                count += 1
        return count

    def deprecate_rule(self, rule_id: str) -> bool:
        rule = self._rules.get(rule_id)
        if rule:
            rule.status = RuleStatus.DEPRECATED
            rule.enabled = False
            return True
        return False

    def export_rules(self) -> List[Dict[str, Any]]:
        """Serialize all rules to dictionaries for persistence."""
        exported = []
        for rule in self._rules.values():
            exported.append({
                "rule_id": rule.rule_id,
                "name": rule.name,
                "rule_type": rule.rule_type.value,
                "severity": rule.severity.value,
                "status": rule.status.value,
                "enabled": rule.enabled,
                "metadata": {
                    "description": rule.metadata.description,
                    "author": rule.metadata.author,
                    "tags": list(rule.metadata.tags),
                    "version": rule.metadata.version,
                },
            })
        return exported

    def get_rules_by_severity(self, severity: RuleSeverity) -> List[Rule]:
        return [r for r in self._rules.values() if r.severity == severity]

    def get_active_rules(self) -> List[Rule]:
        return [r for r in self._rules.values() if r.is_applicable(EvaluationContext(input_data={}))]
