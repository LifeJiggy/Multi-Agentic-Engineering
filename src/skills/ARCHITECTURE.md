# Skills Architecture

## Overview

The Skills module is a plugin-based system that discovers, loads, matches, composes, and executes specialized instruction sets. Skills are markdown-defined instruction bundles that augment agent behavior for specific tasks.

## Component Diagram

```mermaid
classDiagram
    class SkillLoader {
        +scan_sources() list~Path~
        +load_skill(path: Path) Skill
        +parse_markdown(raw: str) SkillDefinition
        +validate(definition: SkillDefinition) bool
    }

    class SkillRegistry {
        +register(skill: Skill) None
        +unregister(skill_id: str) None
        +get(skill_id: str) Skill
        +list_all() list~Skill~
        +find_by_trigger(trigger: str) list~Skill~
        +reload() None
    }

    class SkillMatcher {
        +match(query: str, context: dict) list~SkillMatch~
        +score(skill: Skill, query: str) float
        +rank(candidates: list~SkillMatch~) list~SkillMatch~
    }

    class SkillComposer {
        +compose(skills: list~Skill], strategy: str) ComposedSkill
        +merge_instructions(skills: list~Skill~) str
        +resolve_conflicts(skills: list~Skill~) list~Skill~
    }

    class SkillExecutor {
        +execute(skill: Skill, context: dict) ExecutionResult
        +validate_permissions(skill: Skill) bool
        +sandbox_run(skill: Skill, context: dict) ExecutionResult
        +collect_metrics(result: ExecutionResult) None
    }

    class Skill {
        +id: str
        +name: str
        +description: str
        +triggers: list~str~
        +instructions: str
        +metadata: dict
        +version: str
    }

    class SkillMatch {
        +skill: Skill
        +score: float
        +matched_triggers: list~str~
        +confidence: float
    }

    class ComposedSkill {
        +skills: list~Skill~
        +merged_instructions: str
        +composition_strategy: str
    }

    class ExecutionResult {
        +success: bool
        +output: str
        +duration_ms: float
        +metrics: dict
    }

    SkillLoader --> Skill : produces
    SkillRegistry --> Skill : stores
    SkillMatcher --> SkillMatch : produces
    SkillMatcher --> Skill : reads
    SkillComposer --> ComposedSkill : produces
    SkillComposer --> Skill : reads
    SkillExecutor --> ExecutionResult : produces
    SkillExecutor --> Skill : runs
```

## Skill Lifecycle

```mermaid
flowchart TD
    A[Skill Discovery] --> B[Skill Loading]
    B --> C[Skill Registration]
    C --> D[Query Input]
    D --> E[Trigger Matching]
    E --> F{Matches Found?}
    F -- No --> G[Return No Match]
    F -- Yes --> H[Score & Rank]
    H --> I{Multiple Skills?}
    I -- No --> J[Single Skill Execution]
    I -- Yes --> K[Skill Composition]
    K --> L[Merge Instructions]
    L --> J
    J --> M[Permission Check]
    M --> N{Authorized?}
    N -- No --> O[Return Permission Error]
    N -- Yes --> P[Sandbox Execution]
    P --> Q[Collect Metrics]
    Q --> R[Return Result]

    style A fill:#e1f5fe
    style B fill:#e1f5fe
    style C fill:#e1f5fe
    style R fill:#c8e6c9
    style G fill:#ffcdd2
    style O fill:#ffcdd2
```

### Lifecycle Stages

1. **Discovery** — Scan filesystem paths, registry entries, and remote sources for SKILL.md files.
2. **Loading** — Parse markdown frontmatter and body into structured Skill objects.
3. **Registration** — Index skills by ID, triggers, tags, and metadata in the SkillRegistry.
4. **Matching** — Compare user queries against trigger patterns using BM25 and exact match.
5. **Composition** — When multiple skills match, merge their instructions following a strategy.
6. **Execution** — Run the composed skill within permission and sandbox boundaries.
7. **Metrics** — Track usage, effectiveness, latency, and match accuracy.

## Dependency Graph

```mermaid
flowchart LR
    subgraph Core
        SK[Skill]
        SR[SkillRegistry]
    end

    subgraph Discovery_Loading
        SL[SkillLoader]
        SD[SkillDiscovery]
        SV[SkillVersioner]
    end

    subgraph Matching
        SM[SkillMatcher]
    end

    subgraph Composition_Execution
        SC[SkillComposer]
        SE[SkillExecutor]
    end

    subgraph Cross_Cutting
        SA[SkillAnalytics]
        SS[SkillSecurity]
    end

    SL --> SK
    SL --> SR
    SD --> SL
    SV --> SK
    SM --> SR
    SM --> SK
    SC --> SM
    SC --> SK
    SE --> SC
    SE --> SS
    SA --> SR
    SA --> SE
    SS --> SE
    SS --> SK

    style Core fill:#fff3e0
    style Discovery_Loading fill:#e1f5fe
    style Matching fill:#f3e5f5
    style Composition_Execution fill:#e8f5e9
    style Cross_Cutting fill:#fce4ec
```

### Dependency Rules

- **SkillRegistry** is the central node — all components depend on it for skill lookup.
- **SkillLoader** produces Skill objects and pushes them into the Registry.
- **SkillMatcher** reads from the Registry and scores candidates.
- **SkillComposer** depends on the Matcher for ranked candidates.
- **SkillExecutor** depends on the Composer for merged instructions and on SkillSecurity for authorization.
- **SkillAnalytics** and **SkillSecurity** are cross-cutting concerns that observe execution without blocking the core path.

## Data Flow

```mermaid
sequenceDiagram
    participant User
    participant Matcher as SkillMatcher
    participant Registry as SkillRegistry
    participant Composer as SkillComposer
    participant Executor as SkillExecutor
    participant Security as SkillSecurity
    participant Analytics as SkillAnalytics

    User->>Matcher: query("deploy to production")
    Matcher->>Registry: find_by_trigger("deploy")
    Registry-->>Matcher: [deploy-skill, ci-skill]
    Matcher->>Matcher: score & rank
    Matcher-->>Composer: [SkillMatch(deploy, 0.95), SkillMatch(ci, 0.72)]
    Composer->>Composer: merge_instructions(strategy="primary")
    Composer-->>Executor: ComposedSkill
    Executor->>Security: validate_permissions(skill)
    Security-->>Executor: allowed
    Executor->>Executor: sandbox_run(context)
    Executor->>Analytics: collect_metrics(result)
    Executor-->>User: ExecutionResult
```

## File Layout

```
src/skills/
  __init__.py          # Package exports
  base.py              # Core Skill, SkillDefinition, SkillMatch models
  loader.py            # SkillLoader — parse SKILL.md, validate, produce Skill objects
  registry.py          # SkillRegistry — index, lookup, lifecycle management
  matcher.py           # SkillMatcher — trigger matching, scoring, ranking
  composer.py          # SkillComposer — merge strategies, conflict resolution
  executor.py          # SkillExecutor — permission checks, sandbox, execution
  skill_analytics.py   # Usage tracking, effectiveness metrics
  skill_discovery.py   # Multi-source discovery, recommendations
  skill_versioning.py  # Version management, migration, compatibility
  skill_security.py    # Permissions, sandboxing, audit logging
```
