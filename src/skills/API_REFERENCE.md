# Skills API Reference

## Class Diagram

```mermaid
classDiagram
    class Skill {
        +id: str
        +name: str
        +description: str
        +version: str
        +triggers: list~Trigger~
        +instructions: str
        +metadata: dict
        +tags: list~str~
        +source: SkillSource
        +load(path: Path) Skill
        +to_dict() dict
        +from_dict(data: dict) Skill
    }

    class SkillDefinition {
        +name: str
        +description: str
        +version: str
        +triggers: dict
        +tags: list~str~
        +body: str
        +frontmatter: dict
        +validate() bool
    }

    class SkillTrigger {
        +type: TriggerType
        +pattern: str
        +weight: float
        +match(input: str) bool
        +score(input: str) float
    }

    class TriggerType {
        <<enum>>
        EXACT
        GLOB
        REGEX
        BM25
        TAG
    }

    class SkillSource {
        <<enum>>
        BUILTIN
        USER
        PROJECT
        REMOTE
    }

    class SkillRegistry {
        +skills: dict~str, Skill~
        +register(skill: Skill) None
        +unregister(skill_id: str) None
        +get(skill_id: str) Skill
        +list_all() list~Skill~
        +find_by_trigger(trigger: str) list~Skill~
        +find_by_tag(tag: str) list~Skill~
        +reload() None
        +count() int
    }

    class SkillLoader {
        +sources: list~Path~
        +scan() list~Path~
        +load_skill(path: Path) Skill
        +parse(raw: str) SkillDefinition
        +validate(defn: SkillDefinition) bool
        +load_all() list~Skill~
    }

    class SkillMatch {
        +skill: Skill
        +score: float
        +matched_triggers: list~SkillTrigger~
        +confidence: float
        +timestamp: float
    }

    class SkillMatcher {
        +match(query: str, context: dict) list~SkillMatch~
        +score(skill: Skill, query: str) float
        +rank(matches: list~SkillMatch~) list~SkillMatch~
        +filter_threshold(matches: list~SkillMatch~, threshold: float) list~SkillMatch~
    }

    class SkillComposer {
        +compose(skills: list~Skill~, strategy: str) ComposedSkill
        +merge_instructions(skills: list~Skill~) str
        +resolve_conflicts(skills: list~Skill~) list~Skill~
        +deduplicate(skills: list~Skill~) list~Skill~
    }

    class ComposedSkill {
        +skills: list~Skill~
        +instructions: str
        +strategy: str
        +skill_ids: list~str~
    }

    class SkillExecutor {
        +execute(skill: Skill, context: dict) ExecutionResult
        +execute_composed(skill: ComposedSkill, context: dict) ExecutionResult
        +validate_permissions(skill: Skill) bool
        +sandbox_run(fn: callable, context: dict) ExecutionResult
    }

    class ExecutionResult {
        +success: bool
        +output: str
        +error: str
        +duration_ms: float
        +metrics: dict
        +skill_id: str
    }

    Skill --> SkillTrigger
    Skill --> SkillSource
    SkillTrigger --> TriggerType
    SkillLoader --> SkillDefinition
    SkillRegistry --> Skill
    SkillMatcher --> SkillMatch
    SkillComposer --> ComposedSkill
    SkillExecutor --> ExecutionResult
```

## Skill Definition Format

A skill is defined as a markdown file with YAML frontmatter:

```markdown
---
name: example-skill
description: Brief description of what this skill does
version: "1.0.0"
tags:
  - category-tag
  - another-tag
triggers:
  exact:
    - "example-skill"
  glob:
    - "example-*"
  regex:
    - "/^example\\s+\\w+$/i"
  tags:
    - example-tag
permissions:
  - read
  - edit
  - bash
---

# Skill Instructions

These instructions are injected into the agent context when the skill activates.

## Usage

Describe how to use this skill.

## Examples

Provide example invocations.
```

## Method Signatures

### Skill

```python
class Skill:
    """Core skill model."""

    id: str                          # Unique identifier (slug of name)
    name: str                        # Display name
    description: str                 # Brief description
    version: str                     # Semver string
    triggers: list[SkillTrigger]     # Activation patterns
    instructions: str                # Markdown body (injected into context)
    metadata: dict                   # Arbitrary metadata
    tags: list[str]                  # Categorization tags
    source: SkillSource              # Where the skill came from
    path: Optional[Path]             # Filesystem path (if local)

    def to_dict(self) -> dict:
        """Serialize to dictionary."""

    @classmethod
    def from_dict(cls, data: dict) -> "Skill":
        """Deserialize from dictionary."""
```

### SkillRegistry

```python
class SkillRegistry:
    """Central index for all loaded skills."""

    def register(self, skill: Skill) -> None:
        """Add a skill to the registry. Overwrites if ID exists."""

    def unregister(self, skill_id: str) -> bool:
        """Remove a skill by ID. Returns True if found and removed."""

    def get(self, skill_id: str) -> Optional[Skill]:
        """Look up a skill by exact ID."""

    def list_all(self) -> list[Skill]:
        """Return all registered skills."""

    def find_by_trigger(self, trigger: str) -> list[Skill]:
        """Find skills whose triggers match the given string."""

    def find_by_tag(self, tag: str) -> list[Skill]:
        """Find skills with the given tag."""

    def reload(self) -> int:
        """Re-scan all sources and re-register. Returns count of loaded skills."""

    def count(self) -> int:
        """Return number of registered skills."""
```

### SkillMatcher

```python
class SkillMatcher:
    """Match user queries against skill triggers."""

    def match(
        self,
        query: str,
        context: Optional[dict] = None,
        threshold: float = 0.3,
        max_results: int = 10,
    ) -> list[SkillMatch]:
        """Match a query against all registered skills. Returns ranked matches."""

    def score(self, skill: Skill, query: str) -> float:
        """Score a single skill against a query (0.0 - 1.0)."""

    def rank(self, matches: list[SkillMatch]) -> list[SkillMatch]:
        """Sort matches by score descending."""

    def filter_threshold(
        self,
        matches: list[SkillMatch],
        threshold: float = 0.5,
    ) -> list[SkillMatch]:
        """Keep only matches above the threshold."""
```

### SkillComposer

```python
class SkillComposer:
    """Merge multiple matched skills into a single composed skill."""

    def compose(
        self,
        skills: list[Skill],
        strategy: str = "primary",
    ) -> ComposedSkill:
        """Compose multiple skills using the given strategy.
        Strategies: primary, merge, pipeline, override, selective."""

    def merge_instructions(self, skills: list[Skill]) -> str:
        """Concatenate instructions from multiple skills."""

    def resolve_conflicts(self, skills: list[Skill]) -> list[Skill]:
        """Remove conflicting instructions, keeping higher-priority ones."""

    def deduplicate(self, skills: list[Skill]) -> list[Skill]:
        """Remove duplicate skills by ID, keeping highest version."""
```

### SkillExecutor

```python
class SkillExecutor:
    """Execute skills within permission and sandbox boundaries."""

    def execute(
        self,
        skill: Skill,
        context: Optional[dict] = None,
    ) -> ExecutionResult:
        """Execute a single skill and return the result."""

    def execute_composed(
        self,
        skill: ComposedSkill,
        context: Optional[dict] = None,
    ) -> ExecutionResult:
        """Execute a composed (multi-skill) skill."""

    def validate_permissions(self, skill: Skill) -> bool:
        """Check if current session has permission to run this skill."""

    def sandbox_run(
        self,
        fn: Callable,
        context: dict,
        timeout: float = 30.0,
    ) -> ExecutionResult:
        """Run a function in a sandboxed environment with timeout."""
```

### SkillLoader

```python
class SkillLoader:
    """Discover and load skills from filesystem sources."""

    def __init__(self, sources: Optional[list[Path]] = None):
        """Initialize with optional source directories."""

    def scan(self) -> list[Path]:
        """Scan all sources for SKILL.md files."""

    def load_skill(self, path: Path) -> Skill:
        """Load a single skill from a SKILL.md file."""

    def parse(self, raw: str) -> SkillDefinition:
        """Parse raw markdown into a SkillDefinition."""

    def validate(self, definition: SkillDefinition) -> bool:
        """Validate a skill definition has required fields."""

    def load_all(self) -> list[Skill]:
        """Load all discovered skills."""
```

## Registry Operations

### Register Flow

```mermaid
flowchart TD
    A[SkillLoader.load_all] --> B[For each SKILL.md]
    B --> C[parse markdown]
    C --> D{valid definition?}
    D -- No --> E[Log warning, skip]
    D -- Yes --> F[Create Skill object]
    F --> G[Registry.register]
    G --> H{ID already exists?}
    H -- No --> I[Add to index]
    H -- Yes --> J{New version > old?}
    J -- Yes --> K[Replace old skill]
    J -- No --> L[Keep existing skill]
    I --> M[Update trigger index]
    K --> M
    L --> N[Log duplicate, skip]
    M --> O[Update tag index]
    O --> P[Skill ready]

    style A fill:#e1f5fe
    style P fill:#c8e6c9
    style E fill:#ffcdd2
    style N fill:#ffcdd2
```

### Lookup Flow

```mermaid
flowchart TD
    Q[Query Input] --> F1{Lookup Type}
    F1 -- "by ID" --> L1[Direct dict lookup]
    F1 -- "by trigger" --> L2[Scan trigger index]
    F1 -- "by tag" --> L3[Scan tag index]
    F1 -- "by name" --> L4[Scan name index]
    L1 --> R[Return Skill or None]
    L2 --> S[Return list of Skills]
    L3 --> S
    L4 --> S
```
