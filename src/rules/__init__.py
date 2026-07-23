"""
Rules module for the Multi-Agent Engineering System.

Provides a comprehensive rule engine with:
- Rule evaluation (engine.py)
- Rule loading from YAML/JSON (loader.py)
- Input/output validation (validator.py)
- Safety guardrails (guardrails.py)
- Execution policies (policies.py)
- Audit trail (audit.py)
- Composite rules (composite_rules.py)
- Dynamic rule generation (dynamic_rules.py)
- Rule analytics (rule_analytics.py)
- Compliance engine (compliance_engine.py)

Usage:
    from src.rules import RuleEngine, RuleLoader, GuardrailPipeline

    engine = RuleEngine()
    loader = RuleLoader()
    pipeline = GuardrailPipeline()
"""

from .audit import AuditLogger, AuditQuery, ComplianceReport, RetentionPolicy
from .engine import (
    AllowlistRule,
    ChainOperator,
    ChainResult,
    CustomRule,
    DenylistRule,
    EvaluationContext,
    EvaluationReport,
    MaxLengthRule,
    MinLengthRule,
    RegexMatchRule,
    ResultCache,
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
from .guardrails import (
    BaseGuardrail,
    ContentFilter,
    GuardrailPipeline,
    GuardrailResult,
    InjectionGuard,
    JailbreakGuard,
    OutputSafetyScorer,
    PIIDetector,
    ThreatLevel,
)
from .loader import RuleLoader
from .policies import (
    BackoffStrategy,
    BudgetPolicy,
    CircuitBreaker,
    CircuitState,
    FallbackAction,
    FallbackPolicy,
    PolicyContext,
    PolicyDecision,
    PolicyEngine,
    PolicyResult,
    RateLimitPolicy,
    RetryPolicy,
    TimeoutPolicy,
)
from .validator import (
    BaseValidator,
    EnumValidator,
    FormatValidator,
    InputValidator,
    LengthValidator,
    OutputValidator,
    PatternValidator,
    RangeValidator,
    TypeValidator,
    ValidationError,
    ValidationErrorType,
    ValidationResult,
    ValidationException,
)
from .composite_rules import (
    CompositeRule,
    CompositeRuleBuilder,
    CompositeRuleEngine,
    ConflictResolution,
    ConflictResolver,
    ConflictStrategy,
    GroupMode,
    RuleGroup,
    RuleGroupStats,
)
from .dynamic_rules import (
    DeploymentRecord,
    DeploymentStatus,
    DynamicRuleEngine,
    FieldObservation,
    ObservedPattern,
    PatternDetector,
    PatternType,
    RuleGenerator,
    RuleSuggestion,
    RuleValidator,
    SuggestionConfidence,
)
from .rule_analytics import (
    AnalyticsReport,
    MetricType,
    OptimizationSuggestion,
    OptimizationType,
    RuleAnalytics,
    RuleMetrics,
    TimeWindow,
    TrendData,
)
from .compliance_engine import (
    AuditTrail,
    ComplianceEngine,
    CompliancePolicy,
    ComplianceResult,
    ComplianceStatus,
    RemediationAction,
    RemediationType,
    ViolationReport,
    ViolationSeverity,
)

__all__ = [
    # Engine
    "RuleEngine", "Rule", "RuleChain", "RuleResult", "ChainResult",
    "EvaluationContext", "EvaluationReport", "RuleMetadata",
    "RuleType", "RuleSeverity", "RuleStatus", "Verdict", "ChainOperator",
    "ResultCache", "MaxLengthRule", "MinLengthRule", "RegexMatchRule",
    "TypeCheckRule", "AllowlistRule", "DenylistRule", "CustomRule",
    # Loader
    "RuleLoader",
    # Validator
    "InputValidator", "OutputValidator", "ValidationError", "ValidationResult",
    "ValidationException", "ValidationErrorType",
    "BaseValidator", "TypeValidator", "RangeValidator", "LengthValidator",
    "PatternValidator", "EnumValidator", "FormatValidator",
    # Guardrails
    "GuardrailPipeline", "BaseGuardrail", "InjectionGuard", "ContentFilter",
    "JailbreakGuard", "PIIDetector", "OutputSafetyScorer",
    "GuardrailResult", "ThreatLevel",
    # Policies
    "PolicyEngine", "BudgetPolicy", "TimeoutPolicy", "RetryPolicy",
    "RateLimitPolicy", "FallbackPolicy", "CircuitBreaker",
    "PolicyContext", "PolicyResult", "PolicyDecision", "BackoffStrategy",
    "CircuitState", "FallbackAction",
    # Audit
    "AuditLogger", "AuditQuery", "ComplianceReport", "RetentionPolicy",
    # Composite Rules
    "CompositeRule", "CompositeRuleBuilder", "CompositeRuleEngine",
    "ConflictResolver", "ConflictResolution", "ConflictStrategy",
    "RuleGroup", "RuleGroupStats", "GroupMode",
    # Dynamic Rules
    "DynamicRuleEngine", "PatternDetector", "RuleGenerator", "RuleValidator",
    "ObservedPattern", "RuleSuggestion", "DeploymentRecord",
    "FieldObservation", "PatternType", "SuggestionConfidence", "DeploymentStatus",
    # Analytics
    "RuleAnalytics", "RuleMetrics", "AnalyticsReport", "OptimizationSuggestion",
    "OptimizationType", "MetricType", "TimeWindow", "TrendData",
    # Compliance
    "ComplianceEngine", "CompliancePolicy", "ComplianceResult", "ComplianceStatus",
    "ComplianceViolation", "ViolationReport", "ViolationSeverity",
    "RemediationAction", "RemediationType", "AuditTrail",
]
