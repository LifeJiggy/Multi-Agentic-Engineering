# Skill Types

## Skill Type Taxonomy

```mermaid
flowchart TD
    SK[Skill] --> BUILTIN[Builtin Skill]
    SK --> USER[User Skill]
    SK --> PROJECT[Project Skill]
    SK --> COMPOSED[Composed Skill]
    SK --> REMOTE[Remote Skill]

    BUILTIN --> BI1[Shipped with MiMoCode]
    BUILTIN --> BI2[Read-only, versioned]
    USER --> U1[User ~/.claude/skills/]
    USER --> U2[User-defined triggers]
    PROJECT --> P1[Project .claude/skills/]
    PROJECT --> P2[Team-shared]
    COMPOSED --> C1[Merge of multiple skills]
    COMPOSED --> C2[Strategy-driven]
    REMOTE --> R1[Fetched from registry]
    REMOTE --> R2[Cached locally]

    style SK fill:#fff3e0
    style BUILTIN fill:#e3f2fd
    style USER fill:#f3e5f5
    style PROJECT fill:#e8f5e9
    style COMPOSED fill:#fff8e1
    style REMOTE fill:#fce4ec
```

## Comparison Matrix

| Property | Builtin | User | Project | Composed | Remote |
|---|---|---|---|---|---|
| **Source** | Package install | `~/.claude/skills/` | `.claude/skills/` | Runtime merge | Registry / URL |
| **Scope** | Global | Per-user | Per-project | Transient | Per-session |
| **Editable** | No | Yes | Yes | No (derived) | No (fetched) |
| **Versioned** | Yes (package) | Optional | Optional | Inherits | Yes (semver) |
| **Priority** | Lowest | Medium | Highest | Sum of parts | Medium |
| **Persistence** | Package lifetime | Filesystem | Git-tracked | Session only | Cache TTL |
| **Conflict Resolution** | N/A | Project wins | User wins | Strategy-driven | Local wins |

## Trigger Matching Patterns

Skills declare triggers — patterns that activate them when matched against user input.

### Trigger Types

```mermaid
flowchart LR
    T[Trigger] --> EXACT[Exact Match]
    T --> GLOB[Wildcard / Glob]
    T --> REGEX[Regex Pattern]
    T --> BM25[BM25 Fuzzy]
    T --> TAG[Tag-based]

    EXACT --> EX1["'arxiv'"]
    EXACT --> EX2["'pdf-official'"]
    GLOB --> GL1["'hunt-*'"]
    GLOB --> GL2["'*.pdf'"]
    REGEX --> RX1["/^deploy.*prod$/i"]
    REGEX --> RX2["/error.*(fix|patch)/"]
    BM25 --> BM1[semantic similarity]
    TAG --> TG1["tags: security, recon"]

    style T fill:#fff3e0
    style EXACT fill:#e3f2fd
    style GLOB fill:#f3e5f5
    style REGEX fill:#e8f5e9
    style BM25 fill:#fff8e1
    style TAG fill:#fce4ec
```

### Trigger Resolution Order

```mermaid
flowchart TD
    Q[User Query] --> P1{Exact match found?}
    P1 -- Yes --> R1[Return exact match]
    P1 -- No --> P2{Glob match found?}
    P2 -- Yes --> R2[Return glob matches]
    P2 -- No --> P3{Regex match found?}
    P3 -- Yes --> R3[Return regex matches]
    P3 -- No --> P4{Tag overlap > threshold?}
    P4 -- Yes --> R4[Return tag matches]
    P4 -- No --> P5[BM25 fuzzy search]
    P5 --> R5[Return ranked results]
```

### Trigger Definition Format

In SKILL.md frontmatter:

```yaml
---
name: my-skill
triggers:
  exact:
    - "my-skill"
    - "special-command"
  glob:
    - "deploy-*"
  regex:
    - "/^analyze\\s+.*\\.csv$/i"
  tags:
    - data-analysis
    - csv
---
```

## Skill Composition Modes

When multiple skills match, composition determines how they merge.

### Composition Strategies

```mermaid
flowchart TD
    MS[Matched Skills] --> STR{Strategy}

    STR --> PRIMARY[Primary]
    STR --> MERGE[Merge All]
    STR --> PIPELINE[Pipeline]
    STR --> OVERRIDE[Override]
    STR --> SELECT[Selective]

    PRIMARY --> P1[Use highest-scored skill only]
    MERGE --> M1[Concatenate all instructions]
    PIPELINE --> PL1[Execute skills in sequence]
    OVERRIDE --> O1[Higher priority overrides lower]
    SELECT --> S1[User picks from candidates]

    style MS fill:#fff3e0
    style PRIMARY fill:#e3f2fd
    style MERGE fill:#f3e5f5
    style PIPELINE fill:#e8f5e9
    style OVERRIDE fill:#fff8e1
    style SELECT fill:#fce4ec
```

### Strategy Details

| Strategy | Behavior | Conflict Resolution | Best For |
|---|---|---|---|
| **Primary** | Single highest-scored skill | Score wins | Clear single-skill tasks |
| **Merge All** | Concatenate instructions | Append in score order | Complementary skills |
| **Pipeline** | Sequential execution | Dependency order | Multi-step workflows |
| **Override** | Higher priority replaces lower | Priority number wins | Version/authority conflicts |
| **Selective** | Present candidates to user | User decides | Ambiguous matches |

### Composition Conflict Resolution

```mermaid
flowchart TD
    C[Conflict Detected] --> CT{Conflict Type}
    CT -- "Overlapping instructions" --> D1[Deduplicate shared sections]
    CT -- "Contradictory instructions" --> D2[Higher priority wins]
    CT -- "Missing dependencies" --> D3[Flag and skip dependent sections]
    CT -- "Resource contention" --> D4[Allocate by priority]

    D1 --> M[Merged Output]
    D2 --> M
    D3 --> M
    D4 --> M

    style C fill:#ffcdd2
    style M fill:#c8e6c9
```

## Skill Categories

Skills fall into functional categories that determine their typical trigger patterns and execution model.

```mermaid
mindmap
  root((Skill Categories))
    Research
      arxiv
      deep-research
      super-research
    Development
      claude-code
      codex
      modern-python-toolchain
    Security
      bug-bounty
      hunt-*
      offensive-osint
    Documentation
      pdf-official
      docx-official
      pptx-official
    Data
      data-analytics
      xlsx-official
    Design
      frontend-design
      product-design
      design-blueprint
    AI/ML
      imagegen
      learn-everything
    Operations
      loop
      evolve
      mimocode-docs
```
