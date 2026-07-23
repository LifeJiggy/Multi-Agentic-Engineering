# Rule Type Documentation

## Overview

The rules engine supports multiple rule types, each designed for a specific category of evaluation. This document details each rule type, its evaluation flow, composition patterns, and use cases.

## Rule Type Comparison

| Feature | VALIDATION | SAFETY | POLICY | CONSTRAINT | COMPLIANCE |
|---------|-----------|--------|--------|------------|------------|
| Purpose | Input/output format checks | Harmful content detection | Execution limits | Business rules | Regulatory enforcement |
| Severity Range | ERROR–CRITICAL | WARNING–CRITICAL | INFO–ERROR | WARNING–ERROR | ERROR–CRITICAL |
| Typical Rules | MaxLength, TypeCheck, Regex | Denylist, InjectionGuard | Budget, Timeout | Allowlist, Custom | GDPR, HIPAA |
| Evaluation Speed | Fast (O(1)) | Medium (regex scan) | Fast (counter) | Varies | Slow (cross-ref) |
| Caching | Recommended | Not recommended | Not recommended | Case-by-case | Not recommended |

```mermaid
flowchart LR
    subgraph "Rule Type Taxonomy"
        V[VALIDATION] --> V1[Type Checking]
        V --> V2[Range Validation]
        V --> V3[Pattern Matching]
        V --> V4[Length Constraints]

        S[SAFETY] --> S1[Content Filtering]
        S --> S2[Injection Detection]
        S --> S3[PII Detection]
        S --> S4[Jailbreak Prevention]

        P[POLICY] --> P1[Budget Enforcement]
        P --> P2[Rate Limiting]
        P --> P3[Timeout Management]
        P --> P4[Fallback Strategy]

        C[CONSTRAINT] --> C1[Allowlist/Denylist]
        C --> C2[Enum Validation]
        C --> C3[Format Validation]
        C --> C4[Custom Predicates]

        CO[COMPLIANCE] --> CO1[GDPR Rules]
        CO --> CO2[HIPAA Rules]
        CO --> CO3[SOX Rules]
        CO --> CO4[Custom Policy]
    end
```

## Per-Type Evaluation Flowcharts

### MaxLengthRule

```mermaid
flowchart TD
    A[MaxLengthRule.evaluate] --> B[Extract field value]
    B --> C{Value exists?}
    C -->|No| D[PASS - Empty/missing OK]
    C -->|Yes| E[Calculate length]
    E --> F{Length <= max_length?}
    F -->|Yes| G[PASS]
    F -->|No| H[FAIL: Length exceeds max]
    G --> I[Return RuleResult]
    H --> I
```

### MinLengthRule

```mermaid
flowchart TD
    A[MinLengthRule.evaluate] --> B[Extract field value]
    B --> C{Value exists?}
    C -->|No| D[FAIL: Missing required value]
    C -->|Yes| E[Calculate length]
    E --> F{Length >= min_length?}
    F -->|Yes| G[PASS]
    F -->|No| H[FAIL: Length below min]
    G --> I[Return RuleResult]
    H --> I
```

### RegexMatchRule

```mermaid
flowchart TD
    A[RegexMatchRule.evaluate] --> B[Extract field value]
    B --> C[Compile pattern if needed]
    C --> D{negate = True?}
    D -->|No| E[Search pattern in value]
    D -->|Yes| F[Search pattern in value]
    E --> G{Match found?}
    F --> H{Match found?}
    G -->|Yes| I[PASS]
    G -->|No| J[FAIL: No match]
    H -->|Yes| K[FAIL: Forbidden pattern found]
    H -->|No| L[PASS: Pattern correctly absent]
    I --> M[Return RuleResult]
    J --> M
    K --> M
    L --> M
```

### TypeCheckRule

```mermaid
flowchart TD
    A[TypeCheckRule.evaluate] --> B[Extract field value]
    B --> C{Value is None?}
    C -->|Yes| D{nullable = True?}
    D -->|Yes| E[PASS: Null allowed]
    D -->|No| F[FAIL: Unexpected null]
    C -->|No| G{isinstance check}
    G -->|Pass| H[PASS: Correct type]
    G -->|Fail| I[FAIL: Type mismatch]
    E --> J[Return RuleResult]
    F --> J
    H --> J
    I --> J
```

### AllowlistRule

```mermaid
flowchart TD
    A[AllowlistRule.evaluate] --> B[Extract field value]
    B --> C{value in allowed set?}
    C -->|Yes| D[PASS: Value allowed]
    C -->|No| E[FAIL: Value not in allowlist]
    D --> F[Return RuleResult]
    E --> F
```

### DenylistRule

```mermaid
flowchart TD
    A[DenylistRule.evaluate] --> B[Extract field value]
    B --> C{value in denied set?}
    C -->|Yes| D[FAIL: Value is denied]
    C -->|No| E[PASS: Value not in denylist]
    D --> F[Return RuleResult]
    E --> F
```

### CustomRule

```mermaid
flowchart TD
    A[CustomRule.evaluate] --> B[Call predicate function]
    B --> C{Predicate raised exception?}
    C -->|Yes| D[ERROR: Predicate failed]
    C -->|No| E{(passed, reasons) = predicate result}
    E --> F{passed = True?}
    F -->|Yes| G[PASS]
    F -->|No| H[FAIL: Custom condition failed]
    D --> I[Return RuleResult]
    G --> I
    H --> I
```

### CompositeRule

```mermaid
flowchart TD
    A[CompositeRule.evaluate] --> B[Filter applicable sub-rules]
    B --> C[Sort by priority]
    C --> D[Evaluate each sub-rule]
    D --> E{Combination operator}
    E -->|AND| F[All results must PASS]
    E -->|OR| G[Any result must PASS]
    E -->|NOT| H[All results must FAIL]
    E -->|XOR| I[Exactly one must PASS]
    F --> J{Conflicts detected?}
    G --> J
    H --> J
    I --> J
    J -->|Yes| K[Apply ConflictStrategy]
    J -->|No| L[Build RuleResult]
    K --> L
    L --> M[Return RuleResult]
```

## Rule Composition Patterns

### Pattern 1: Sequential Validation

```mermaid
flowchart LR
    A[Input] --> B[TypeCheck]
    B --> C[MinLength]
    C --> D[MaxLength]
    D --> E[RegexMatch]
    E --> F[Allowlist]
    F --> G[Output]
```

### Pattern 2: Parallel Guard Checks

```mermaid
flowchart TD
    A[Input] --> B[InjectionGuard]
    A --> C[ContentFilter]
    A --> D[PIIDetector]
    B --> E{All PASS?}
    C --> E
    D --> E
    E -->|Yes| F[Continue]
    E -->|No| G[Block]
```

### Pattern 3: Nested Composite Rules

```mermaid
flowchart TD
    ROOT[Root CompositeRule] --> G1[Group 1: Safety Checks]
    ROOT --> G2[Group 2: Validation Checks]
    ROOT --> G3[Group 3: Policy Checks]

    G1 --> IR[InjectionRule]
    G1 --> CF[ContentFilterRule]
    G1 --> JR[JailbreakRule]

    G2 --> TC[TypeCheck]
    G2 --> ML[MaxLength]
    G2 --> RG[Regex]

    G3 --> BP[BudgetCheck]
    G3 --> RL[RateLimit]
    G3 --> TO[TimeoutCheck]
```

### Pattern 4: Conditional Rule Activation

```mermaid
flowchart TD
    A[Context] --> B{Agent Type?}
    B -->|Research| C[Apply Research Rules]
    B -->|Coding| D[Apply Coding Rules]
    B -->|General| E[Apply General Rules]
    C --> F[Evaluate Selected Rules]
    D --> F
    E --> F
```

## Rule Severity Matrix

```mermaid
flowchart TD
    subgraph "Severity → Action Mapping"
        CR[CRITICAL] --> BLOCK[Immediate Block + Alert]
        ERR[ERROR] --> REJECT[Reject Request]
        WARN[WARNING] --> LOG[Log + Continue]
        INFO_I[INFO] --> TRACK[Track + Continue]
    end
```

## Status Lifecycle

```mermaid
stateDiagram-v2
    [*] --> DRAFT
    DRAFT --> ACTIVE : review & approve
    ACTIVE --> INACTIVE : disable
    INACTIVE --> ACTIVE : re-enable
    ACTIVE --> DEPRECATED : phase out
    INACTIVE --> DEPRECATED : phase out
    DEPRECATED --> [*]
```
