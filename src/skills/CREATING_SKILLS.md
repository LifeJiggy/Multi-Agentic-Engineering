# Creating Skills

## Skill Creation Process

```mermaid
flowchart TD
    START[Start] --> PLAN[Plan Skill Purpose]
    PLAN --> STRUCT[Define Structure]
    STRUCT --> WRITE[Write SKILL.md]
    WRITE --> FRONT[Add Frontmatter]
    FRONT --> BODY[Write Instructions]
    BODY --> TEST[Test Skill]
    TEST --> MATCH{Trigger Match?}
    MATCH -- No --> ADJ[Adjust Triggers]
    ADJ --> MATCH
    MATCH -- Yes --> EXEC{Instructions Useful?}
    EXEC -- No --> REV[Revise Instructions]
    REV --> EXEC
    EXEC -- Yes --> VALID[Validate Skill]
    VALID --> COMPAT{Compatible?}
    COMPAT -- No --> FIX[Fix Issues]
    FIX --> VALID
    COMPAT -- Yes --> INSTALL[Install Skill]
    INSTALL --> DONE[Done]

    style START fill:#e1f5fe
    style DONE fill:#c8e6c9
    style PLAN fill:#fff3e0
    style WRITE fill:#f3e5f5
    style TEST fill:#e8f5e9
```

## SKILL.md Format

Every skill is a single markdown file named `SKILL.md` with two sections:

### 1. Frontmatter (YAML)

```yaml
---
# Required fields
name: my-new-skill
description: >
  One or two sentences describing what this skill does and when to use it.
  This text is shown in skill search results.

# Optional fields
version: "1.0.0"
tags:
  - web
  - api
triggers:
  exact:
    - "my-new-skill"
  glob:
    - "my-*"
  regex:
    - "/^my\\s+new/i"
  tags:
    - my-tag
permissions:
  - read
  - edit
---
```

### 2. Body (Markdown Instructions)

```markdown
# My New Skill

## When to Use

Describe the situations where this skill should activate.

## Instructions

Step-by-step guidance for the agent when this skill is loaded.

## Examples

### Example 1: Basic Usage

Describe a typical invocation and expected behavior.

### Example 2: Advanced Usage

Cover edge cases or complex scenarios.
```

## Trigger Definition

Triggers determine when a skill activates. Define them in the frontmatter:

### Exact Triggers

Best for slash-command style activation:

```yaml
triggers:
  exact:
    - "my-skill"          # Matches "/my-skill" or "use my-skill"
    - "special-command"    # Matches "special-command"
```

### Glob Triggers

Best for prefix/category matching:

```yaml
triggers:
  glob:
    - "hunt-*"            # Matches "hunt-xss", "hunt-sqli", etc.
    - "*.pdf"             # Matches filenames ending in .pdf
    - "deploy-*-prod"     # Matches "deploy-aws-prod", etc.
```

### Regex Triggers

Best for pattern-based matching:

```yaml
triggers:
  regex:
    - "/^analyze\\s+.*\\.csv$/i"   # "analyze data.csv"
    - "/(fix|patch)\\s+bug/"        # "fix bug #123" or "patch bug"
```

### Tag Triggers

Best for broad category matching:

```yaml
triggers:
  tags:
    - security
    - penetration-testing
    - recon
```

## Writing Effective Instructions

### Do

- Start with a clear "When to Use" section
- Provide concrete step-by-step instructions
- Include examples of expected input and output
- Specify which tools the skill should use
- Keep instructions focused on one task

### Don't

- Write vague or overly broad instructions
- Duplicate instructions from other skills
- Include hardcoded URLs or credentials
- Write multi-paragraph docstrings
- Add comments explaining obvious code

### Example Instructions

```markdown
# Bug Bounty Skill

## When to Use

Use this skill when the user is performing bug bounty hunting, vulnerability
research, or security testing on authorized targets.

## Instructions

1. First, identify the target scope from the user's description
2. Run subdomain enumeration using the tools available
3. Identify live hosts and fingerprint technologies
4. Map the attack surface based on discovered assets
5. Prioritize targets by potential impact

## Scope Validation

Before any testing, confirm:
- Target is in-scope per the bug bounty program
- Testing follows responsible disclosure guidelines
- No destructive actions are taken against production systems
```

## Testing Skills

### Local Testing

1. Place your SKILL.md in `~/.claude/skills/` (user) or `.claude/skills/` (project)
2. Start a new session
3. Type your trigger phrase
4. Verify the skill loads and instructions are injected

### Validation Checklist

```mermaid
flowchart TD
    A[Skill Created] --> B{Frontmatter valid?}
    B -- No --> B1[Fix YAML syntax]
    B -- Yes --> C{Name is unique?}
    C -- No --> C1[Choose different name]
    C -- Yes --> D{Triggers defined?}
    D -- No --> D1[Add at least one trigger]
    D -- Yes --> E{Description present?}
    E -- No --> E1[Add description]
    E -- Yes --> F{Instructions non-empty?}
    F -- No --> F1[Write instructions]
    F -- Yes --> G{Trigger tested?}
    G -- No --> G1[Test with sample queries]
    G -- Yes --> H{No conflicts?}
    H -- No --> H1[Resolve naming conflicts]
    H -- Yes --> I[Skill Ready]

    style A fill:#e1f5fe
    style I fill:#c8e6c9
    style B1 fill:#ffcdd2
    style C1 fill:#ffcdd2
    style D1 fill:#ffcdd2
    style E1 fill:#ffcdd2
    style F1 fill:#ffcdd2
    style G1 fill:#ffcdd2
    style H1 fill:#ffcdd2
```

### Test Queries

Try these categories of test queries:

| Category | Example | Expected |
|---|---|---|
| Exact match | `/my-skill` | Skill loads |
| Natural language | "use my-skill to do X" | Skill loads |
| Partial trigger | "my-skill something" | Skill loads |
| No match | "random unrelated query" | No skill loads |
| Multiple match | "security test" (if multiple security skills) | Ranked results |

## Skill Naming Conventions

- Use lowercase kebab-case: `my-skill-name`
- Be descriptive but concise
- Avoid generic names that might conflict
- Prefix with category for related skills: `hunt-xss`, `hunt-sqli`

## Version Management

Use semantic versioning in frontmatter:

```yaml
version: "1.2.3"
```

- **Major** (X.0.0): Breaking changes to instructions or triggers
- **Minor** (0.X.0): New features, additional triggers
- **Patch** (0.0.X): Typo fixes, clarification improvements
