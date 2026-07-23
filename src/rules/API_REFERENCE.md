# Rules API Reference

## Overview

This document provides the complete API reference for the rules module, including class signatures, method documentation, rule definition syntax, and configuration examples.

## Class Diagram

```mermaid
classDiagram
    class RuleEngine {
        +add_rule(rule: Rule) void
        +add_rules(rules: List~Rule~) void
        +remove_rule(rule_id: str) bool
        +get_rule(rule_id: str) Rule
        +list_rules(rule_type?, status?) List~Rule~
        +add_chain(chain: RuleChain) void
        +remove_chain(chain_id: str) bool
        +get_chain(chain_id: str) RuleChain
        +evaluate(context, rule_ids?, chain_ids?) EvaluationReport
        +clear_cache() void
        +export_rules() List~Dict~
        +enable_rule(rule_id: str) bool
        +disable_rule(rule_id: str) bool
        +deprecate_rule(rule_id: str) bool
        +stats Dict
    }

    class Rule {
        <<abstract>>
        +str rule_id
        +str name
        +RuleType rule_type
        +RuleSeverity severity
        +RuleStatus status
        +bool enabled
        +evaluate(context: EvaluationContext) RuleResult
        +is_applicable(context: EvaluationContext) bool
    }

    class EvaluationContext {
        +Dict input_data
        +Dict output_data
        +Dict metadata
        +str agent_id
        +str session_id
        +float timestamp
        +get(key: str, default?) Any
    }

    class RuleResult {
        +str rule_id
        +str rule_name
        +Verdict verdict
        +RuleSeverity severity
        +List~str~ reasons
        +float duration_ms
        +bool passed
        +bool failed
        +to_dict() Dict
    }

    class EvaluationReport {
        +EvaluationContext context
        +List~ChainResult~ chain_results
        +List~RuleResult~ all_results
        +Verdict overall_verdict
        +int total_rules_evaluated
        +float total_duration_ms
        +failed_rules List
        +critical_failures List
        +to_dict() Dict
    }

    class RuleChain {
        +str chain_id
        +List~Rule~ rules
        +ChainOperator operator
        +bool stop_on_first_fail
    }

    class ResultCache {
        +get(rule_id, context) RuleResult
        +put(rule_id, context, result) void
        +clear() void
        +size int
    }

    RuleEngine o-- Rule
    RuleEngine o-- RuleChain
    RuleEngine o-- ResultCache
    Rule --> EvaluationContext : uses
    Rule --> RuleResult : produces
    EvaluationReport o-- RuleResult
    RuleChain o-- Rule
```

## Rule Definition Syntax

### YAML Format

```yaml
rules:
  - rule_id: "max_prompt_length"
    name: "Prompt Max Length"
    kind: max_length
    rule_type: validation
    severity: error
    field_name: "prompt"
    max_length: 8192
    description: "Limits prompt length to 8192 characters"
    tags: ["input", "length"]
    enabled: true

  - rule_id: "email_format"
    name: "Email Format Check"
    kind: regex_match
    rule_type: validation
    severity: error
    field_name: "email"
    pattern: "^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\\.[a-zA-Z]{2,}$"
    negate: false

  - rule_id: "role_allowlist"
    name: "Agent Role Allowlist"
    kind: allowlist
    rule_type: constraint
    severity: critical
    field_name: "role"
    allowed: ["researcher", "coder", "reviewer", "planner"]

chains:
  - chain_id: "input_validation"
    operator: and
    rules: ["max_prompt_length", "email_format"]
    description: "All input validation must pass"
    stop_on_first_fail: true
```

### JSON Format

```json
{
  "rules": [
    {
      "rule_id": "max_prompt_length",
      "name": "Prompt Max Length",
      "kind": "max_length",
      "rule_type": "validation",
      "severity": "error",
      "field_name": "prompt",
      "max_length": 8192,
      "description": "Limits prompt length",
      "tags": ["input", "length"]
    }
  ],
  "chains": [
    {
      "chain_id": "input_validation",
      "operator": "and",
      "rules": ["max_prompt_length"]
    }
  ]
}
```

## Method Signatures

### RuleEngine

```python
class RuleEngine:
    def __init__(
        self,
        cache_enabled: bool = True,
        cache_max_size: int = 1024,
        cache_ttl: float = 60.0,
        fail_fast: bool = False,
        max_chain_depth: int = 10,
    ) -> None: ...

    def add_rule(self, rule: Rule) -> None: ...
    def add_rules(self, rules: Sequence[Rule]) -> None: ...
    def remove_rule(self, rule_id: str) -> bool: ...
    def get_rule(self, rule_id: str) -> Optional[Rule]: ...
    def list_rules(
        self,
        rule_type: Optional[RuleType] = None,
        status: Optional[RuleStatus] = None,
    ) -> List[Rule]: ...
    def add_chain(self, chain: RuleChain) -> None: ...
    def remove_chain(self, chain_id: str) -> bool: ...
    def get_chain(self, chain_id: str) -> Optional[RuleChain]: ...
    def evaluate(
        self,
        context: EvaluationContext,
        rule_ids: Optional[List[str]] = None,
        chain_ids: Optional[List[str]] = None,
        include_all_rules: bool = False,
    ) -> EvaluationReport: ...
    def clear_cache(self) -> None: ...
    def export_rules(self) -> List[Dict[str, Any]]: ...
    def enable_rule(self, rule_id: str) -> bool: ...
    def disable_rule(self, rule_id: str) -> bool: ...
    def deprecate_rule(self, rule_id: str) -> bool: ...
```

### CompositeRule

```python
class CompositeRule(Rule):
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
    ) -> None: ...

    def evaluate(self, context: EvaluationContext) -> RuleResult: ...
    def add_operand(self, rule: Rule) -> None: ...
    def remove_operand(self, rule_id: str) -> bool: ...
    def resolve_conflicts(
        self, results: List[RuleResult]
    ) -> List[RuleResult]: ...
```

### DynamicRuleEngine

```python
class DynamicRuleEngine:
    def __init__(
        self,
        base_engine: RuleEngine,
        min_observations: int = 10,
        confidence_threshold: float = 0.8,
        auto_deploy: bool = False,
    ) -> None: ...

    def observe(self, data: Dict[str, Any]) -> None: ...
    def suggest_rules(self) -> List[RuleSuggestion]: ...
    def deploy_suggestion(
        self, suggestion: RuleSuggestion
    ) -> Optional[Rule]: ...
    def get_patterns(self) -> List[ObservedPattern]: ...
    def get_statistics(self) -> Dict[str, Any]: ...
```

### RuleAnalytics

```python
class RuleAnalytics:
    def __init__(
        self,
        rule_engine: RuleEngine,
        window_size: int = 1000,
        enable_real_time: bool = True,
    ) -> None: ...

    def record_result(self, result: RuleResult) -> None: ...
    def get_effectiveness(self, rule_id: str) -> RuleEffectiveness: ...
    def get_false_positive_rate(self, rule_id: str) -> float: ...
    def get_trigger_frequency(self, rule_id: str) -> float: ...
    def suggest_optimizations(self) -> List[OptimizationSuggestion]: ...
    def get_report(self) -> AnalyticsReport: ...
```

### ComplianceEngine

```python
class ComplianceEngine:
    def __init__(
        self,
        rule_engine: RuleEngine,
        policies: Optional[List[CompliancePolicy]] = None,
    ) -> None: ...

    def add_policy(self, policy: CompliancePolicy) -> None: ...
    def check_compliance(
        self, context: EvaluationContext
    ) -> ComplianceResult: ...
    def report_violations(
        self, result: ComplianceResult
    ) -> ViolationReport: ...
    def suggest_remediation(
        self, violation: ComplianceViolation
    ) -> List[RemediationAction]: ...
    def generate_audit_trail(
        self, result: ComplianceResult
    ) -> AuditTrail: ...
```

## Configuration Examples

### Basic Rule Engine Setup

```python
from src.rules import RuleEngine, Rule, RuleChain, RuleType, RuleSeverity

engine = RuleEngine(
    cache_enabled=True,
    cache_max_size=2048,
    cache_ttl=120.0,
    fail_fast=True,
)

# Add individual rules
from src.rules import MaxLengthRule, RegexMatchRule, TypeCheckRule

engine.add_rule(MaxLengthRule(
    rule_id="max_prompt",
    field_name="prompt",
    max_length=8192,
    severity=RuleSeverity.ERROR,
))

engine.add_rule(RegexMatchRule(
    rule_id="email_check",
    field_name="email",
    pattern=r"^[^@]+@[^@]+\.[^@]+$",
    severity=RuleSeverity.WARNING,
))

# Create a chain
chain = RuleChain(
    chain_id="input_validation",
    rules=[
        engine.get_rule("max_prompt"),
        engine.get_rule("email_check"),
    ],
    operator="and",
    stop_on_first_fail=True,
)
engine.add_chain(chain)

# Evaluate
from src.rules import EvaluationContext

report = engine.evaluate(
    context=EvaluationContext(
        input_data={"prompt": "Hello world", "email": "test@example.com"},
        agent_id="agent_1",
    )
)
print(report.overall_verdict)  # "pass"
```

### Guardrail Pipeline Setup

```python
from src.rules import (
    GuardrailPipeline, InjectionGuard, ContentFilter,
    JailbreakGuard, PIIDetector, OutputSafetyScorer,
)

pipeline = GuardrailPipeline(stop_on_block=True)
pipeline.add(InjectionGuard())
pipeline.add(ContentFilter())
pipeline.add(JailbreakGuard())
pipeline.add(PIIDetector(redact=True))
pipeline.add(OutputSafetyScorer(threshold=0.5))

result = pipeline.check("Hello, can you help me?")
print(result.passed)  # True
print(result.overall_safety_score)  # ~0.95
```

### Composite Rule Setup

```python
from src.rules.composite_rules import CompositeRule, ConflictStrategy
from src.rules.engine import ChainOperator

composite = CompositeRule(
    rule_id="safety_suite",
    name="Safety Validation Suite",
    operands=[injection_rule, content_rule, pii_rule],
    combinator=ChainOperator.AND,
    priority=100,
    conflict_strategy=ConflictStrategy.HIGHEST_SEVERITY,
)

result = composite.evaluate(context)
```

### Dynamic Rule Generation

```python
from src.rules.dynamic_rules import DynamicRuleEngine

dyn_engine = DynamicRuleEngine(
    base_engine=engine,
    min_observations=50,
    confidence_threshold=0.9,
    auto_deploy=False,
)

# Feed observed data
for event in audit_events:
    dyn_engine.observe(event)

# Get suggestions
suggestions = dyn_engine.suggest_rules()
for s in suggestions:
    print(f"Suggested: {s.description} (confidence: {s.confidence})")

# Deploy
dyn_engine.deploy_suggestion(suggestions[0])
```
