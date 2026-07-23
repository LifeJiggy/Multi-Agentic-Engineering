# Rules Engine Architecture

## Overview

The rules engine provides a modular, extensible framework for evaluating rules against inputs and outputs in the Multi-Agent Engineering System. It supports multiple rule types, chaining logic, caching, priority-based execution, and integrated safety guardrails.

## Core Components

The architecture follows a layered design with clear separation of concerns:

- **Rule Layer** — Individual rule implementations (`Rule` subclasses)
- **Chain Layer** — Logical composition of rules (`RuleChain`)
- **Engine Layer** — Evaluation orchestration (`RuleEngine`)
- **Guardrail Layer** — Safety pipeline (`GuardrailPipeline`)
- **Policy Layer** — Execution constraints (`PolicyEngine`)
- **Loader Layer** — External definition ingestion (`RuleLoader`)
- **Validator Layer** — Input/output schema enforcement (`InputValidator`/`OutputValidator`)
- **Audit Layer** — Event logging and compliance reporting (`AuditLogger`)

## Class Diagram

```mermaid
classDiagram
    class Rule {
        <<abstract>>
        +str rule_id
        +str name
        +RuleType rule_type
        +RuleSeverity severity
        +RuleStatus status
        +bool enabled
        +evaluate(context) RuleResult
        +is_applicable(context) bool
    }

    class MaxLengthRule {
        +str field_name
        +int max_length
        +evaluate(context) RuleResult
    }

    class MinLengthRule {
        +str field_name
        +int min_length
        +evaluate(context) RuleResult
    }

    class RegexMatchRule {
        +str field_name
        +Pattern pattern
        +bool negate
        +evaluate(context) RuleResult
    }

    class TypeCheckRule {
        +str field_name
        +Type expected_type
        +bool nullable
        +evaluate(context) RuleResult
    }

    class AllowlistRule {
        +str field_name
        +Set allowed
        +evaluate(context) RuleResult
    }

    class DenylistRule {
        +str field_name
        +Set denied
        +evaluate(context) RuleResult
    }

    class CustomRule {
        +Callable predicate
        +evaluate(context) RuleResult
    }

    class CompositeRule {
        +List~Rule~ rules
        +LogicalOperator operator
        +int priority
        +evaluate(context) RuleResult
        +conflict_strategy ConflictStrategy
    }

    class RuleChain {
        +str chain_id
        +List~Rule~ rules
        +ChainOperator operator
        +bool stop_on_first_fail
    }

    class RuleEngine {
        -Dict rules
        -Dict chains
        -ResultCache cache
        +add_rule(rule)
        +evaluate(context) EvaluationReport
        +add_chain(chain)
        +clear_cache()
    }

    class DynamicRuleEngine {
        -PatternStore patterns
        -List~Rule~ generated_rules
        +observe(data) None
        +suggest_rules() List~Rule~
        +auto_deploy(threshold)
    }

    class CompositeRule {
        +List~Rule~ operands
        +ChainOperator combinator
        +int priority
        +ConflictStrategy conflict_strategy
        +evaluate(context) RuleResult
        +resolve_conflicts(results) RuleResult
    }

    Rule <|-- MaxLengthRule
    Rule <|-- MinLengthRule
    Rule <|-- RegexMatchRule
    Rule <|-- TypeCheckRule
    Rule <|-- AllowlistRule
    Rule <|-- DenylistRule
    Rule <|-- CustomRule
    Rule <|-- CompositeRule
    Rule <|-- CompositeRule
    RuleChain o-- Rule : contains
    RuleEngine o-- Rule : registers
    RuleEngine o-- RuleChain : registers
    DynamicRuleEngine --|> RuleEngine
```

## Rule Type Enumeration

```mermaid
flowchart LR
    subgraph RuleType
        VALIDATION[VALIDATION]
        SAFETY[SAFETY]
        POLICY[POLICY]
        CONSTRAINT[CONSTRAINT]
        COMPLIANCE[COMPLIANCE]
    end

    subgraph RuleSeverity
        INFO[INFO]
        WARNING[WARNING]
        ERROR[ERROR]
        CRITICAL[CRITICAL]
    end

    subgraph RuleStatus
        ACTIVE[ACTIVE]
        INACTIVE[INACTIVE]
        DRAFT[DRAFT]
        DEPRECATED[DEPRECATED]
    end
```

## Data Flow — Rule Evaluation Pipeline

The evaluation pipeline processes input data through a sequence of stages:

```mermaid
flowchart TD
    A[Input Data] --> B[InputValidator]
    B -->|valid| C[RuleEngine.evaluate]
    B -->|invalid| Z1[Return Validation Errors]

    C --> D[Load Rule Chains]
    D --> E{For Each Chain}
    E --> F[Evaluate Chain Rules]
    F --> G{Chain Operator}
    G -->|AND| H[All must pass]
    G -->|OR| I[Any must pass]
    G -->|NOT| J[All must fail]
    G -->|XOR| K[Exactly one passes]

    H --> L[ChainResult]
    I --> L
    J --> L
    K --> L

    L --> M[Evaluate Standalone Rules]
    M --> N[Aggregate Results]
    N --> O{Has Failures?}
    O -->|No| P[PASS]
    O -->|Yes| Q{Has Critical?}
    Q -->|Yes| R[FAIL - Critical]
    Q -->|No| S[FAIL - Non-Critical]

    P --> T[EvaluationReport]
    R --> T
    S --> T

    T --> U[GuardrailPipeline]
    U --> V[PolicyEngine]
    V --> W[OutputValidator]
    W --> X[AuditLogger]
    X --> Y[Final Response]
```

## Rule Chaining Diagram

```mermaid
flowchart TD
    subgraph "AND Chain (all must pass)"
        A1[Rule A] -->|PASS| A2[Rule B]
        A2 -->|PASS| A3[Rule C]
        A3 -->|PASS| AO[Chain PASS]
        A2 -->|FAIL| AF1[Chain FAIL]
    end

    subgraph "OR Chain (any must pass)"
        B1[Rule A] -->|FAIL| B2[Rule B]
        B2 -->|PASS| BO[Chain PASS]
        B2 -->|FAIL| B3[Rule C]
        B3 -->|FAIL| BF1[Chain FAIL]
        B1 -->|PASS| BO2[Chain PASS]
    end

    subgraph "NOT Chain (all must fail)"
        C1[Rule A] -->|FAIL| C2[Rule B]
        C2 -->|FAIL| C3[Rule C]
        C3 -->|FAIL| CO[Chain PASS]
        C2 -->|PASS| CF1[Chain FAIL]
    end
```

## Composite Rule Pattern

Composite rules extend the base `Rule` class by combining multiple sub-rules with logical operators:

```mermaid
flowchart TD
    CR[CompositeRule] --> OP{Logical Operator}
    OP -->|AND| AND_RULES[All sub-rules must PASS]
    OP -->|OR| OR_RULES[At least one must PASS]
    OP -->|NOT| NOT_RULES[All sub-rules must FAIL]
    OP -->|XOR| XOR_RULES[Exactly one must PASS]

    AND_RULES --> PR1[Prioritized Evaluation]
    OR_RULES --> PR1
    NOT_RULES --> PR1
    XOR_RULES --> PR1

    PR1 --> CR2{Conflict Detected?}
    CR2 -->|Yes| RESOLVE[Resolve via ConflictStrategy]
    CR2 -->|No| RESULT[Return RuleResult]
    RESOLVE --> RESULT

    subgraph "ConflictStrategy"
        FIRST_WINS[FIRST_WINS]
        HIGHEST_SEVERITY[HIGHEST_SEVERITY]
        LAST_WINS[LAST_WINS]
        MERGE[MERGE]
    end
```

## Caching Layer

The `ResultCache` implements an LRU-style cache with TTL-based expiration:

```mermaid
flowchart LR
    E[Rule Evaluation] --> CK{Cache Hit?}
    CK -->|Yes| CR[Return Cached Result]
    CK -->|No| EX[Execute Rule]
    EX --> WR[Write to Cache]
    WR --> CR2[Return Result]
    CR2 --> TTL{TTL Expired?}
    TTL -->|Yes| EV[Evict Entry]
    TTL -->|No| KEEP[Keep Entry]
```

## Module Dependency Graph

```mermaid
flowchart TD
    ENGINE[engine.py] --> GUARDRAILS[guardrails.py]
    ENGINE --> VALIDATOR[validator.py]
    ENGINE --> POLICIES[policies.py]
    ENGINE --> AUDIT[audit.py]
    LOADER[loader.py] --> ENGINE
    COMPOSITE[composite_rules.py] --> ENGINE
    DYNAMIC[dynamic_rules.py] --> ENGINE
    ANALYTICS[rule_analytics.py] --> ENGINE
    ANALYTICS --> AUDIT
    COMPLIANCE[compliance_engine.py] --> ENGINE
    COMPLIANCE --> GUARDRAILS
    COMPLIANCE --> AUDIT
```

## Thread Safety

The `RuleEngine` and `AuditLogger` are thread-safe:
- `AuditLogger` uses a `threading.Lock` to protect its in-memory event buffer.
- `ResultCache` is not inherently thread-safe — external locking is recommended for concurrent access.
- `RuleLoader` hot-reload watchers run on daemon threads with stop events.

## Performance Characteristics

| Component | Time Complexity | Space Complexity |
|-----------|----------------|-----------------|
| Single rule evaluation | O(1) per rule | O(1) |
| Chain evaluation | O(n) where n = rules | O(n) |
| Cache lookup | O(1) amortized | O(max_size) |
| Full engine evaluation | O(c * n + m) | O(c * n + m) |

Where `c` = number of chains, `n` = rules per chain, `m` = standalone rules.
