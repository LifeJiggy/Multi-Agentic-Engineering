"""
Dynamic rule generation for the Multi-Agent Engineering System.

Provides DynamicRuleEngine that generates rules from observed patterns,
suggests new rules based on data analysis, validates generated rules,
and supports auto-deployment with rollback capabilities.

Usage:
    from src.rules.dynamic_rules import DynamicRuleEngine

    engine = DynamicRuleEngine(base_engine=rule_engine, min_observations=10)
    engine.observe({"field": "value", "verdict": "fail"})
    suggestions = engine.suggest_rules()
    engine.deploy_suggestion(suggestions[0])
"""

from __future__ import annotations

import abc
import hashlib
import json
import logging
import math
import re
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
    Pattern,
    Sequence,
    Set,
    Tuple,
    Type,
    Union,
)

from .engine import (
    AllowlistRule,
    EvaluationContext,
    MaxLengthRule,
    MinLengthRule,
    RegexMatchRule,
    Rule,
    RuleChain,
    RuleEngine,
    RuleMetadata,
    RuleResult,
    RuleSeverity,
    RuleStatus,
    RuleType,
    TypeCheckRule,
    Verdict,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class PatternType(Enum):
    """Types of patterns detected from observations."""
    VALUE_DISTRIBUTION = "value_distribution"
    LENGTH_PATTERN = "length_pattern"
    REGEX_PATTERN = "regex_pattern"
    TYPE_PATTERN = "type_pattern"
    ANOMALY = "anomaly"
    FREQUENCY = "frequency"
    CORRELATION = "correlation"


class SuggestionConfidence(Enum):
    """Confidence levels for rule suggestions."""
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    VERY_HIGH = "very_high"


class DeploymentStatus(Enum):
    """Status of a rule deployment."""
    PENDING = "pending"
    DEPLOYED = "deployed"
    ROLLED_BACK = "rolled_back"
    FAILED = "failed"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class ObservedPattern:
    """A pattern detected from observed data."""
    pattern_id: str
    pattern_type: PatternType
    field_name: str
    description: str
    evidence: Dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0
    observation_count: int = 0
    first_seen: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "pattern_id": self.pattern_id,
            "pattern_type": self.pattern_type.value,
            "field_name": self.field_name,
            "description": self.description,
            "confidence": round(self.confidence, 4),
            "observation_count": self.observation_count,
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "evidence": self.evidence,
        }


@dataclass
class RuleSuggestion:
    """A suggested rule based on observed patterns."""
    suggestion_id: str
    rule_type: RuleType
    field_name: str
    suggested_rule: Optional[Rule] = None
    description: str = ""
    confidence: SuggestionConfidence = SuggestionConfidence.LOW
    based_on_patterns: List[str] = field(default_factory=list)
    rationale: str = ""
    estimated_impact: float = 0.0
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "suggestion_id": self.suggestion_id,
            "rule_type": self.rule_type.value,
            "field_name": self.field_name,
            "description": self.description,
            "confidence": self.confidence.value,
            "based_on_patterns": self.based_on_patterns,
            "rationale": self.rationale,
            "estimated_impact": round(self.estimated_impact, 4),
            "created_at": self.created_at,
        }


@dataclass
class DeploymentRecord:
    """Record of a rule deployment."""
    deployment_id: str
    rule_id: str
    suggestion_id: str
    status: DeploymentStatus
    deployed_at: float = field(default_factory=time.time)
    rolled_back_at: Optional[float] = None
    evaluation_count: int = 0
    success_count: int = 0
    failure_count: int = 0

    @property
    def success_rate(self) -> float:
        total = self.success_count + self.failure_count
        return self.success_count / total if total > 0 else 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "deployment_id": self.deployment_id,
            "rule_id": self.rule_id,
            "suggestion_id": self.suggestion_id,
            "status": self.status.value,
            "deployed_at": self.deployed_at,
            "rolled_back_at": self.rolled_back_at,
            "evaluation_count": self.evaluation_count,
            "success_rate": round(self.success_rate, 4),
        }


# ---------------------------------------------------------------------------
# Field observer — tracks per-field statistics
# ---------------------------------------------------------------------------

@dataclass
class FieldObservation:
    """Aggregated observations for a single field."""
    field_name: str
    value_counts: Counter = field(default_factory=Counter)
    type_counts: Counter = field(default_factory=Counter)
    lengths: List[int] = field(default_factory=list)
    total_observations: int = 0
    fail_count: int = 0
    pass_count: int = 0
    min_value: Any = None
    max_value: Any = None
    unique_values: Set[Any] = field(default_factory=set)

    def record(self, value: Any, verdict: str = "") -> None:
        self.total_observations += 1
        self.value_counts[str(value)] += 1
        self.type_counts[type(value).__name__] += 1
        self.unique_values.add(str(value))

        if isinstance(value, (str, list, dict)):
            self.lengths.append(len(value))
        elif isinstance(value, (int, float)):
            if self.min_value is None or value < self.min_value:
                self.min_value = value
            if self.max_value is None or value > self.max_value:
                self.max_value = value

        if verdict == "pass":
            self.pass_count += 1
        elif verdict == "fail":
            self.fail_count += 1

    @property
    def fail_rate(self) -> float:
        total = self.pass_count + self.fail_count
        return self.fail_count / total if total > 0 else 0.0

    @property
    def avg_length(self) -> float:
        return sum(self.lengths) / len(self.lengths) if self.lengths else 0.0

    @property
    def max_observed_length(self) -> int:
        return max(self.lengths) if self.lengths else 0

    @property
    def most_common_type(self) -> str:
        if not self.type_counts:
            return "unknown"
        return self.type_counts.most_common(1)[0][0]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "field_name": self.field_name,
            "total_observations": self.total_observations,
            "unique_values": len(self.unique_values),
            "fail_rate": round(self.fail_rate, 4),
            "avg_length": round(self.avg_length, 2),
            "most_common_type": self.most_common_type,
            "top_values": self.value_counts.most_common(10),
        }


# ---------------------------------------------------------------------------
# Pattern detector
# ---------------------------------------------------------------------------

class PatternDetector:
    """Detects patterns from field observations."""

    def __init__(self, min_observations: int = 10) -> None:
        self._min_observations = min_observations
        self._patterns: Dict[str, ObservedPattern] = {}
        self._pattern_counter = 0

    def _next_pattern_id(self) -> str:
        self._pattern_counter += 1
        return f"pattern_{self._pattern_counter:06d}"

    def detect_patterns(self, observations: Dict[str, FieldObservation]) -> List[ObservedPattern]:
        """Detect patterns across all field observations."""
        detected: List[ObservedPattern] = []

        for field_name, obs in observations.items():
            if obs.total_observations < self._min_observations:
                continue

            # Length pattern
            if obs.lengths:
                length_pattern = self._detect_length_pattern(field_name, obs)
                if length_pattern:
                    detected.append(length_pattern)

            # Type consistency
            type_pattern = self._detect_type_pattern(field_name, obs)
            if type_pattern:
                detected.append(type_pattern)

            # Value distribution
            dist_pattern = self._detect_value_distribution(field_name, obs)
            if dist_pattern:
                detected.append(dist_pattern)

            # Regex pattern
            regex_pattern = self._detect_regex_pattern(field_name, obs)
            if regex_pattern:
                detected.append(regex_pattern)

            # Anomaly detection
            anomaly = self._detect_anomaly(field_name, obs)
            if anomaly:
                detected.append(anomaly)

        for pattern in detected:
            self._patterns[pattern.pattern_id] = pattern

        return detected

    def _detect_length_pattern(self, field_name: str, obs: FieldObservation) -> Optional[ObservedPattern]:
        if len(obs.lengths) < self._min_observations:
            return None

        avg = obs.avg_length
        max_len = obs.max_observed_length
        if max_len <= 0:
            return None

        # Suggest MaxLength if we see consistent upper bound
        if max_len > avg * 2 and max_len > 100:
            suggested_max = int(max_len * 1.2)  # 20% headroom
            confidence = min(0.9, obs.total_observations / 100.0)
            return ObservedPattern(
                pattern_id=self._next_pattern_id(),
                pattern_type=PatternType.LENGTH_PATTERN,
                field_name=field_name,
                description=f"Field '{field_name}' has max length {max_len}, suggest MaxLength({suggested_max})",
                evidence={"avg_length": avg, "max_length": max_len, "suggested_max": suggested_max},
                confidence=confidence,
                observation_count=obs.total_observations,
            )
        return None

    def _detect_type_pattern(self, field_name: str, obs: FieldObservation) -> Optional[ObservedPattern]:
        if obs.total_observations < self._min_observations:
            return None

        most_common_type, count = obs.type_counts.most_common(1)[0]
        consistency = count / obs.total_observations

        if consistency >= 0.95 and most_common_type != "NoneType":
            return ObservedPattern(
                pattern_id=self._next_pattern_id(),
                pattern_type=PatternType.TYPE_PATTERN,
                field_name=field_name,
                description=f"Field '{field_name}' is consistently {most_common_type} ({consistency:.1%})",
                evidence={"type": most_common_type, "consistency": consistency},
                confidence=consistency,
                observation_count=obs.total_observations,
            )
        return None

    def _detect_value_distribution(self, field_name: str, obs: FieldObservation) -> Optional[ObservedPattern]:
        if obs.total_observations < self._min_observations:
            return None

        unique_count = len(obs.unique_values)
        total = obs.total_observations

        # Low cardinality suggests allowlist potential
        if unique_count <= 20 and unique_count < total * 0.3:
            top_values = [v for v, _ in obs.value_counts.most_common(unique_count)]
            confidence = min(0.85, unique_count / 10.0)
            return ObservedPattern(
                pattern_id=self._next_pattern_id(),
                pattern_type=PatternType.VALUE_DISTRIBUTION,
                field_name=field_name,
                description=f"Field '{field_name}' has {unique_count} unique values, suggest Allowlist",
                evidence={"unique_count": unique_count, "top_values": top_values[:20]},
                confidence=confidence,
                observation_count=obs.total_observations,
            )
        return None

    def _detect_regex_pattern(self, field_name: str, obs: FieldObservation) -> Optional[ObservedPattern]:
        if obs.most_common_type != "str":
            return None
        if obs.total_observations < self._min_observations:
            return None

        # Check if values follow a common pattern
        sample_values = [v for v, _ in obs.value_counts.most_common(50)]
        if len(sample_values) < 5:
            return None

        # Simple heuristic: if all values match a common prefix/suffix
        if all(isinstance(v, str) for v in sample_values):
            # Check for email-like pattern
            email_count = sum(1 for v in sample_values if "@" in str(v))
            if email_count > len(sample_values) * 0.8:
                return ObservedPattern(
                    pattern_id=self._next_pattern_id(),
                    pattern_type=PatternType.REGEX_PATTERN,
                    field_name=field_name,
                    description=f"Field '{field_name}' contains email-like values, suggest email format check",
                    evidence={"email_ratio": email_count / len(sample_values)},
                    confidence=0.7,
                    observation_count=obs.total_observations,
                )

            # Check for URL-like pattern
            url_count = sum(1 for v in sample_values if str(v).startswith(("http://", "https://")))
            if url_count > len(sample_values) * 0.8:
                return ObservedPattern(
                    pattern_id=self._next_pattern_id(),
                    pattern_type=PatternType.REGEX_PATTERN,
                    field_name=field_name,
                    description=f"Field '{field_name}' contains URL-like values, suggest URL format check",
                    evidence={"url_ratio": url_count / len(sample_values)},
                    confidence=0.7,
                    observation_count=obs.total_observations,
                )

        return None

    def _detect_anomaly(self, field_name: str, obs: FieldObservation) -> Optional[ObservedPattern]:
        if obs.total_observations < self._min_observations:
            return None

        # High fail rate is anomalous
        if obs.fail_rate > 0.5:
            return ObservedPattern(
                pattern_id=self._next_pattern_id(),
                pattern_type=PatternType.ANOMALY,
                field_name=field_name,
                description=f"Field '{field_name}' has high fail rate: {obs.fail_rate:.1%}",
                evidence={"fail_rate": obs.fail_rate, "fail_count": obs.fail_count},
                confidence=min(0.9, obs.fail_rate),
                observation_count=obs.total_observations,
            )
        return None

    @property
    def patterns(self) -> List[ObservedPattern]:
        return list(self._patterns.values())

    def get_patterns_for_field(self, field_name: str) -> List[ObservedPattern]:
        return [p for p in self._patterns.values() if p.field_name == field_name]


# ---------------------------------------------------------------------------
# Rule generator — converts patterns to Rule suggestions
# ---------------------------------------------------------------------------

class RuleGenerator:
    """Generates rule suggestions from detected patterns."""

    _suggestion_counter = 0

    def _next_suggestion_id(self) -> str:
        RuleGenerator._suggestion_counter += 1
        return f"suggestion_{RuleGenerator._suggestion_counter:06d}"

    def generate_suggestions(self, patterns: List[ObservedPattern]) -> List[RuleSuggestion]:
        """Generate rule suggestions from detected patterns."""
        suggestions: List[RuleSuggestion] = []

        for pattern in patterns:
            suggestion = self._pattern_to_suggestion(pattern)
            if suggestion:
                suggestions.append(suggestion)

        return suggestions

    def _pattern_to_suggestion(self, pattern: ObservedPattern) -> Optional[RuleSuggestion]:
        if pattern.pattern_type == PatternType.LENGTH_PATTERN:
            return self._suggest_length_rule(pattern)
        if pattern.pattern_type == PatternType.TYPE_PATTERN:
            return self._suggest_type_rule(pattern)
        if pattern.pattern_type == PatternType.VALUE_DISTRIBUTION:
            return self._suggest_allowlist_rule(pattern)
        if pattern.pattern_type == PatternType.REGEX_PATTERN:
            return self._suggest_regex_rule(pattern)
        if pattern.pattern_type == PatternType.ANOMALY:
            return self._suggest_anomaly_rule(pattern)
        return None

    def _suggest_length_rule(self, pattern: ObservedPattern) -> RuleSuggestion:
        suggested_max = pattern.evidence.get("suggested_max", 1000)
        rule = MaxLengthRule(
            rule_id=f"auto_maxlen_{pattern.field_name}",
            field_name=pattern.field_name,
            max_length=suggested_max,
            severity=RuleSeverity.WARNING,
        )
        return RuleSuggestion(
            suggestion_id=self._next_suggestion_id(),
            rule_type=RuleType.VALIDATION,
            field_name=pattern.field_name,
            suggested_rule=rule,
            description=f"Auto-generated MaxLength({suggested_max}) for '{pattern.field_name}'",
            confidence=SuggestionConfidence.MEDIUM,
            based_on_patterns=[pattern.pattern_id],
            rationale=f"Observed max length {pattern.evidence.get('max_length', 0)} across {pattern.observation_count} observations",
            estimated_impact=pattern.confidence * 0.3,
        )

    def _suggest_type_rule(self, pattern: ObservedPattern) -> RuleSuggestion:
        type_name = pattern.evidence.get("type", "str")
        type_mapping = {
            "str": str, "int": int, "float": float, "bool": bool,
            "list": list, "dict": dict,
        }
        expected_type = type_mapping.get(type_name, str)
        rule = TypeCheckRule(
            rule_id=f"auto_type_{pattern.field_name}",
            field_name=pattern.field_name,
            expected_type=expected_type,
            severity=RuleSeverity.WARNING,
        )
        return RuleSuggestion(
            suggestion_id=self._next_suggestion_id(),
            rule_type=RuleType.VALIDATION,
            field_name=pattern.field_name,
            suggested_rule=rule,
            description=f"Auto-generated TypeCheck({type_name}) for '{pattern.field_name}'",
            confidence=SuggestionConfidence.HIGH,
            based_on_patterns=[pattern.pattern_id],
            rationale=f"Field consistently {type_name} ({pattern.confidence:.1%})",
            estimated_impact=pattern.confidence * 0.4,
        )

    def _suggest_allowlist_rule(self, pattern: ObservedPattern) -> RuleSuggestion:
        allowed_values = pattern.evidence.get("top_values", [])
        rule = AllowlistRule(
            rule_id=f"auto_allow_{pattern.field_name}",
            field_name=pattern.field_name,
            allowed=set(allowed_values),
            severity=RuleSeverity.WARNING,
        )
        return RuleSuggestion(
            suggestion_id=self._next_suggestion_id(),
            rule_type=RuleType.CONSTRAINT,
            field_name=pattern.field_name,
            suggested_rule=rule,
            description=f"Auto-generated Allowlist({len(allowed_values)} values) for '{pattern.field_name}'",
            confidence=SuggestionConfidence.MEDIUM,
            based_on_patterns=[pattern.pattern_id],
            rationale=f"Low cardinality: {len(allowed_values)} unique values across {pattern.observation_count} observations",
            estimated_impact=pattern.confidence * 0.2,
        )

    def _suggest_regex_rule(self, pattern: ObservedPattern) -> RuleSuggestion:
        field = pattern.field_name
        if "email" in pattern.description.lower():
            regex = r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$"
            desc = f"Auto-generated email format check for '{field}'"
        elif "url" in pattern.description.lower():
            regex = r"^https?://[^\s]+$"
            desc = f"Auto-generated URL format check for '{field}'"
        else:
            return None

        rule = RegexMatchRule(
            rule_id=f"auto_regex_{field}",
            field_name=field,
            pattern=regex,
            severity=RuleSeverity.WARNING,
        )
        return RuleSuggestion(
            suggestion_id=self._next_suggestion_id(),
            rule_type=RuleType.VALIDATION,
            field_name=field,
            suggested_rule=rule,
            description=desc,
            confidence=SuggestionConfidence.MEDIUM,
            based_on_patterns=[pattern.pattern_id],
            rationale=pattern.description,
            estimated_impact=pattern.confidence * 0.3,
        )

    def _suggest_anomaly_rule(self, pattern: ObservedPattern) -> RuleSuggestion:
        return RuleSuggestion(
            suggestion_id=self._next_suggestion_id(),
            rule_type=RuleType.SAFETY,
            field_name=pattern.field_name,
            suggested_rule=None,
            description=f"Investigate high failure rate on '{pattern.field_name}'",
            confidence=SuggestionConfidence.LOW,
            based_on_patterns=[pattern.pattern_id],
            rationale=f"Fail rate {pattern.evidence.get('fail_rate', 0):.1%} is anomalous",
            estimated_impact=pattern.confidence * 0.5,
        )


# ---------------------------------------------------------------------------
# Rule validator — validates generated rules before deployment
# ---------------------------------------------------------------------------

class RuleValidator:
    """Validates generated rules for safety and correctness."""

    def __init__(self, base_engine: RuleEngine) -> None:
        self._engine = base_engine
        self._validation_errors: List[str] = []

    def validate(self, rule: Rule) -> Tuple[bool, List[str]]:
        """Validate a rule before deployment."""
        errors: List[str] = []

        # Check for duplicate IDs
        existing = self._engine.get_rule(rule.rule_id)
        if existing:
            errors.append(f"Rule ID '{rule.rule_id}' already exists")

        # Check rule type
        if not isinstance(rule, Rule):
            errors.append("Rule must be an instance of Rule")

        # Validate MaxLengthRule specifics
        if isinstance(rule, MaxLengthRule):
            if rule.max_length <= 0:
                errors.append("MaxLength must be positive")
            if not rule.field_name:
                errors.append("field_name is required")

        # Validate MinLengthRule specifics
        if isinstance(rule, MinLengthRule):
            if rule.min_length < 0:
                errors.append("MinLength must be non-negative")

        # Validate RegexMatchRule specifics
        if isinstance(rule, RegexMatchRule):
            try:
                re.compile(rule.pattern_str)
            except re.error as e:
                errors.append(f"Invalid regex pattern: {e}")

        # Validate TypeCheckRule specifics
        if isinstance(rule, TypeCheckRule):
            if rule.expected_type is None:
                errors.append("expected_type is required")

        # Validate AllowlistRule
        if isinstance(rule, AllowlistRule):
            if not rule.allowed:
                errors.append("Allowlist cannot be empty")

        self._validation_errors = errors
        return len(errors) == 0, errors

    @property
    def last_errors(self) -> List[str]:
        return list(self._validation_errors)


# ---------------------------------------------------------------------------
# DynamicRuleEngine — main orchestrator
# ---------------------------------------------------------------------------

class DynamicRuleEngine:
    """Generates and deploys rules from observed data patterns.

    Tracks field-level observations, detects patterns, generates rule
    suggestions, validates them, and optionally auto-deploys with rollback.
    """

    def __init__(
        self,
        base_engine: RuleEngine,
        min_observations: int = 10,
        confidence_threshold: float = 0.8,
        auto_deploy: bool = False,
        max_deployments: int = 50,
    ) -> None:
        self._base_engine = base_engine
        self._min_observations = min_observations
        self._confidence_threshold = confidence_threshold
        self._auto_deploy = auto_deploy
        self._max_deployments = max_deployments

        self._observations: Dict[str, FieldObservation] = defaultdict(
            lambda: FieldObservation(field_name="")
        )
        self._pattern_detector = PatternDetector(min_observations)
        self._rule_generator = RuleGenerator()
        self._rule_validator = RuleValidator(base_engine)

        self._suggestions: List[RuleSuggestion] = []
        self._deployments: Dict[str, DeploymentRecord] = {}
        self._deployment_counter = 0
        self._total_observations = 0

        logger.info(
            "DynamicRuleEngine initialized (min_obs=%d, threshold=%.2f, auto_deploy=%s)",
            min_observations, confidence_threshold, auto_deploy,
        )

    def observe(self, data: Dict[str, Any], verdict: str = "") -> None:
        """Record an observation from input or output data."""
        self._total_observations += 1
        for field_name, value in data.items():
            obs = self._observations[field_name]
            obs.field_name = field_name
            obs.record(value, verdict)

    def observe_batch(self, records: List[Dict[str, Any]]) -> None:
        """Record a batch of observations."""
        for record in records:
            data = record.get("data", record)
            verdict = record.get("verdict", "")
            self.observe(data, verdict)

    def detect_patterns(self) -> List[ObservedPattern]:
        """Detect patterns from accumulated observations."""
        return self._pattern_detector.detect_patterns(self._observations)

    def suggest_rules(self) -> List[RuleSuggestion]:
        """Generate rule suggestions from detected patterns."""
        patterns = self.detect_patterns()
        self._suggestions = self._rule_generator.generate_suggestions(patterns)

        # Filter by confidence threshold
        confidence_map = {
            SuggestionConfidence.LOW: 0.3,
            SuggestionConfidence.MEDIUM: 0.6,
            SuggestionConfidence.HIGH: 0.8,
            SuggestionConfidence.VERY_HIGH: 0.95,
        }
        self._suggestions = [
            s for s in self._suggestions
            if confidence_map.get(s.confidence, 0) >= self._confidence_threshold
        ]

        if self._auto_deploy:
            for suggestion in self._suggestions:
                self.deploy_suggestion(suggestion)

        return self._suggestions

    def deploy_suggestion(self, suggestion: RuleSuggestion) -> Optional[DeploymentRecord]:
        """Deploy a suggested rule to the base engine."""
        if suggestion.suggested_rule is None:
            logger.warning("Suggestion %s has no rule to deploy", suggestion.suggestion_id)
            return None

        if len(self._deployments) >= self._max_deployments:
            logger.warning("Max deployments reached (%d)", self._max_deployments)
            return None

        # Validate
        valid, errors = self._rule_validator.validate(suggestion.suggested_rule)
        if not valid:
            logger.warning("Rule validation failed: %s", errors)
            return None

        # Deploy
        self._deployment_counter += 1
        deployment_id = f"deploy_{self._deployment_counter:06d}"

        try:
            self._base_engine.add_rule(suggestion.suggested_rule)
            record = DeploymentRecord(
                deployment_id=deployment_id,
                rule_id=suggestion.suggested_rule.rule_id,
                suggestion_id=suggestion.suggestion_id,
                status=DeploymentStatus.DEPLOYED,
            )
            self._deployments[deployment_id] = record
            logger.info("Deployed rule %s (deployment %s)", suggestion.suggested_rule.rule_id, deployment_id)
            return record
        except Exception as exc:
            logger.exception("Deployment failed for %s", suggestion.suggestion_id)
            record = DeploymentRecord(
                deployment_id=deployment_id,
                rule_id=suggestion.suggested_rule.rule_id,
                suggestion_id=suggestion.suggestion_id,
                status=DeploymentStatus.FAILED,
            )
            self._deployments[deployment_id] = record
            return record

    def rollback_deployment(self, deployment_id: str) -> bool:
        """Rollback a deployed rule."""
        record = self._deployments.get(deployment_id)
        if not record:
            logger.warning("Deployment %s not found", deployment_id)
            return False

        if record.status != DeploymentStatus.DEPLOYED:
            logger.warning("Deployment %s is not in deployed state", deployment_id)
            return False

        try:
            self._base_engine.remove_rule(record.rule_id)
            record.status = DeploymentStatus.ROLLED_BACK
            record.rolled_back_at = time.time()
            logger.info("Rolled back deployment %s (rule %s)", deployment_id, record.rule_id)
            return True
        except Exception as exc:
            logger.exception("Rollback failed for deployment %s", deployment_id)
            return False

    def rollback_all(self) -> int:
        """Rollback all active deployments."""
        count = 0
        for deployment_id, record in self._deployments.items():
            if record.status == DeploymentStatus.DEPLOYED:
                if self.rollback_deployment(deployment_id):
                    count += 1
        return count

    def get_patterns(self) -> List[ObservedPattern]:
        return self._pattern_detector.patterns

    def get_statistics(self) -> Dict[str, Any]:
        """Return engine statistics."""
        deployed = sum(1 for d in self._deployments.values() if d.status == DeploymentStatus.DEPLOYED)
        rolled_back = sum(1 for d in self._deployments.values() if d.status == DeploymentStatus.ROLLED_BACK)
        failed = sum(1 for d in self._deployments.values() if d.status == DeploymentStatus.FAILED)

        return {
            "total_observations": self._total_observations,
            "fields_tracked": len(self._observations),
            "patterns_detected": len(self._pattern_detector.patterns),
            "suggestions_generated": len(self._suggestions),
            "deployments": {
                "total": len(self._deployments),
                "active": deployed,
                "rolled_back": rolled_back,
                "failed": failed,
            },
            "config": {
                "min_observations": self._min_observations,
                "confidence_threshold": self._confidence_threshold,
                "auto_deploy": self._auto_deploy,
            },
        }

    def get_field_summary(self) -> Dict[str, Dict[str, Any]]:
        """Return a summary of all tracked fields."""
        return {name: obs.to_dict() for name, obs in self._observations.items()}

    def export_suggestions(self) -> List[Dict[str, Any]]:
        """Export all suggestions as dictionaries."""
        return [s.to_dict() for s in self._suggestions]

    def export_deployments(self) -> List[Dict[str, Any]]:
        """Export all deployment records as dictionaries."""
        return [d.to_dict() for d in self._deployments.values()]

    def reset(self) -> None:
        """Reset all observations and state."""
        self._observations.clear()
        self._pattern_detector = PatternDetector(self._min_observations)
        self._suggestions.clear()
        self._total_observations = 0
        logger.info("DynamicRuleEngine reset")
