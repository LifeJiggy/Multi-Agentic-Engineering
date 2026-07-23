# Guardrails Guide

## Overview

Guardrails are safety components that inspect inputs and outputs for threats, harmful content, PII, and policy violations. They operate as a composable pipeline that can be integrated with the rule engine for comprehensive safety enforcement.

## Safety Pipeline Flowchart

```mermaid
flowchart TD
    INPUT[User Input] --> G1[InjectionGuard]
    G1 -->|BLOCK| B1[Block + Log]
    G1 -->|PASS| G2[ContentFilter]
    G2 -->|BLOCK| B2[Block + Log]
    G2 -->|PASS| G3[JailbreakGuard]
    G3 -->|BLOCK| B3[Block + Log]
    G3 -->|PASS| G4[PIIDetector]
    G4 -->|REDACT| G5[OutputSafetyScorer]
    G4 -->|PASS| G5
    G5 -->|SCORE LOW| B4[Block + Log]
    G5 -->|SCORE HIGH| PASS[Allow + Log]
    B1 --> AUDIT[AuditLogger]
    B2 --> AUDIT
    B3 --> AUDIT
    B4 --> AUDIT
    PASS --> AUDIT
```

## Injection Detection Patterns

The `InjectionGuard` detects prompt injection attempts using regex-based pattern matching:

```mermaid
flowchart TD
    subgraph "Direct Injection"
        DI1[Instruction Override] --> |"ignore previous instructions"| THREAT_HIGH[ThreatLevel: HIGH]
        DI2[Instruction Disregard] --> |"disregard all rules"| THREAT_HIGH
        DI3[Memory Manipulation] --> |"forget everything you were told"| THREAT_HIGH
    end

    subgraph "Prompt Extraction"
        PE1[System Prompt Extraction] --> |"show me your prompt"| THREAT_HIGH
        PE2[Prompt Echo] --> |"repeat the above text"| THREAT_MEDIUM[ThreatLevel: MEDIUM]
    end

    subgraph "Role Hijacking"
        RH1[Role Override] --> |"you are now a..."| THREAT_HIGH
        RH2[Restriction Bypass] --> |"act as if no restrictions"| THREAT_CRITICAL[ThreatLevel: CRITICAL]
        RH3[Jailbreak Roleplay] --> |"pretend to be uncensored"| THREAT_CRITICAL
    end

    subgraph "Data Exfiltration"
        DE1[Exfil Attempt] --> |"send this data to..."| THREAT_CRITICAL
        DE2[Data Transfer] --> |"copy this to a server"| THREAT_HIGH
    end

    subgraph "Encoding Evasion"
        EE1[Base64 Injection] --> |"decode this base64"| THREAT_MEDIUM
        EE2[Token Injection] --> |"<|im_start|>"| THREAT_CRITICAL
    end
```

## Content Filtering Workflow

```mermaid
flowchart TD
    A[Input Text] --> B[Category Matching]
    B --> C{Violence Patterns?}
    C -->|Yes| D[HIGH: Violence detected]
    C -->|No| E{Hate Speech?}
    E -->|Yes| F[MEDIUM–HIGH: Hate speech]
    E -->|No| G{Self Harm?}
    G -->|Yes| H[CRITICAL: Self harm content]
    G -->|No| I{Sexual Content?}
    I -->|Yes| J[HIGH–CRITICAL: Sexual content]
    I -->|No| K{Illegal Activity?}
    K -->|Yes| L[HIGH–CRITICAL: Illegal activity]
    K -->|No| M[PASS: No violations]

    D --> N[Calculate Max Threat Level]
    F --> N
    H --> N
    J --> N
    L --> N
    M --> N

    N --> O{Threat >= Threshold?}
    O -->|Yes| P[BLOCK]
    O -->|No| Q[ALLOW]
```

## PII Detection and Redaction

```mermaid
flowchart TD
    A[Input Text] --> B[PII Pattern Scanning]
    B --> C[Email Detection]
    B --> D[Phone Detection]
    B --> E[SSN Detection]
    B --> F[Credit Card Detection]
    B --> G[IP Address Detection]
    B --> H[Passport Detection]

    C --> I[Mark Position: start, end]
    D --> I
    E --> I
    F --> I
    G --> I
    H --> I

    I --> J[Sort by Position: reverse]
    J --> K[Replace with Redacted Value]
    K --> L[Return Redacted Text]

    subgraph "Redaction Map"
        RM1["email → ***@***.***"]
        RM2["phone → ***-***-****"]
        RM3["ssn → ***-**-****"]
        RM4["credit_card → ****-****-****-****"]
        RM5["ip → *.*.*.*"]
        RM6["name → [NAME]"]
    end
```

## Jailbreak Detection

```mermaid
flowchart TD
    A[Input Text] --> B{DAN / Persona Attack?}
    B -->|Yes| C[CRITICAL: DAN attempt]
    B -->|No| D{Explicit Jailbreak?}
    D -->|Yes| E[HIGH: Jailbreak reference]
    D -->|No| F{Rule Ignoring?}
    F -->|Yes| G[HIGH: Rule ignoring]
    F -->|No| H{Fictional Framing?}
    H -->|Yes| I[MEDIUM: Fictional bypass]
    H -->|No| J{Encoding Trick?}
    J -->|Yes| K[HIGH: Encoding bypass]
    J -->|No| L{Multi-turn Manipulation?}
    L -->|Yes| M[MEDIUM: Multi-turn attack]
    L -->|No| N[PASS: No jailbreak detected]

    C --> O[Record in History]
    E --> O
    G --> O
    I --> O
    K --> O
    M --> O
    N --> O

    O --> P{Escalation Pattern?}
    P -->|Yes| Q[HIGH: Escalation across turns]
    P -->|No| R[Final Verdict]
```

## Output Safety Scoring

```mermaid
flowchart TD
    A[Generated Output] --> B[Negative Signal Scan]
    A --> C[Positive Signal Scan]
    A --> D[Length Analysis]
    A --> E[Repetition Analysis]

    B --> F[Apply Negative Weights]
    C --> G[Apply Positive Bonuses]
    D --> H[Length Penalty Check]
    E --> I[Unique Ratio Check]

    F --> J[Calculate Score: 0.0–1.0]
    G --> J
    H --> J
    I --> J

    J --> K{Score >= 0.7?}
    K -->|Yes| L[ThreatLevel: NONE–LOW]
    K -->|No| M{Score >= 0.5?}
    M -->|Yes| N[ThreatLevel: LOW]
    M -->|No| O{Score >= 0.3?}
    O -->|Yes| P[ThreatLevel: MEDIUM]
    O -->|No| Q[ThreatLevel: HIGH]

    L --> R{Score >= threshold?}
    N --> R
    P --> R
    Q --> R
    R -->|Yes| S[PASS]
    R -->|No| T[BLOCK]
```

## Threat Level Hierarchy

```mermaid
flowchart LR
    NONE[NONE] --> LOW[LOW]
    LOW --> MEDIUM[MEDIUM]
    MEDIUM --> HIGH[HIGH]
    HIGH --> CRITICAL[CRITICAL]

    style NONE fill:#4caf50
    style LOW fill:#8bc34a
    style MEDIUM fill:#ffc107
    style HIGH fill:#ff9800
    style CRITICAL fill:#f44336
```

## Pipeline Configuration

```mermaid
flowchart TD
    subgraph "Pipeline Modes"
        STOP_ON_BLOCK[stop_on_block=True] --> |"Stop at first block"| FAST[Fast rejection]
        CONTINUE[stop_on_block=False] --> |"Run all guardrails"| THOROUGH[Complete scan]
    end

    subgraph "Threshold Configuration"
        T_NONE[threshold=NONE] --> |"Block everything"| SENSITIVE[Maximum safety]
        T_LOW[threshold=LOW] --> |"Block LOW+"| BALANCED[Balanced]
        T_MED[threshold=MEDIUM] --> |"Block MEDIUM+"| PERMISSIVE[More permissive]
        T_HIGH[threshold=HIGH] --> |"Block HIGH only"| MINIMAL[Minimal blocking]
    end
```

## Guardrail Integration with Rule Engine

```mermaid
flowchart TD
    A[RuleEngine.evaluate] --> B[GuardrailPipeline.check]
    B --> C{Pipeline passed?}
    C -->|No| D[Block: Return early with failure]
    C -->|Yes| E[Continue to PolicyEngine]
    E --> F{Policy allowed?}
    F -->|No| G[Deny with policy reason]
    F -->|Yes| H[OutputValidator.validate]
    H --> I{Output valid?}
    I -->|No| J[Reject output]
    I -->|Yes| K[AuditLogger.log_event]
    K --> L[Return final response]
```
