# Knowledge Types Documentation

## Overview

The knowledge module supports multiple knowledge types, each with specific storage patterns, retrieval strategies, and graph representations. Understanding these types is essential for effective knowledge management.

## Knowledge Type Comparison

```mermaid
graph TB
    subgraph "Knowledge Types Overview"
        KT1[CONCEPT]
        KT2[FACT]
        KT3[PROCEDURE]
        KT4[ENTITY]
        KT5[RELATION]
        KT6[RULE]
        KT7[PATTERN]
        KT8[EVENT]
    end

    subgraph "Storage Characteristics"
        S1[Hierarchical]
        S2[Flat Key-Value]
        S3[Sequential Steps]
        S4[Properties Map]
        S5[Edge List]
        S6[Conditional Logic]
        S7[Frequency Count]
        S8[Timeline]
    end

    KT1 --> S1
    KT2 --> S2
    KT3 --> S3
    KT4 --> S4
    KT5 --> S5
    KT6 --> S6
    KT7 --> S7
    KT8 --> S8

    subgraph "Retrieval Patterns"
        R1[Traversal]
        R2[Exact Match]
        R3[Step-by-Step]
        R4[Attribute Query]
        R5[Path Finding]
        R6[Condition Matching]
        R7[Similarity Search]
        R8[Temporal Query]
    end

    KT1 --> R1
    KT2 --> R2
    KT3 --> R3
    KT4 --> R4
    KT5 --> R5
    KT6 --> R6
    KT7 --> R7
    KT8 --> R8
```

## Type Details

### CONCEPT

Concepts represent abstract ideas, theories, or mental constructs. They form hierarchical taxonomies and support inheritance relationships.

```mermaid
classDiagram
    class ConceptKnowledge {
        +str id
        +str name
        +str definition
        +List~str~ aliases
        +List~str~ parent_concepts
        +List~str~ child_concepts
        +List~str~ related_concepts
        +dict properties
        +float abstraction_level
        +to_dict() dict
    }

    class ConceptHierarchy {
        +str root_concept
        +Dict~str, ConceptKnowledge~ concepts
        +add_concept(concept: ConceptKnowledge) str
        +get_children(concept_id: str) List~str~
        +get_parents(concept_id: str) List~str~
        +get_ancestors(concept_id: str) List~str~
        +get_descendants(concept_id: str) List~str~
        +find_common_ancestor(id1: str, id2: str) str
    }
```

**Storage Pattern:** Hierarchical tree structure with parent-child relationships. Each concept stores its definition, aliases, and bidirectional links to related concepts.

**Retrieval Pattern:** Tree traversal starting from root concepts. Supports upward (parent) and downward (child) navigation, plus lateral traversal to related concepts.

### FACT

Facts represent verified, discrete pieces of information with clear truth values and source attribution.

```mermaid
classDiagram
    class FactKnowledge {
        +str id
        +str statement
        +bool truth_value
        +str source
        +float confidence
        +datetime verified_at
        +datetime expires_at
        +List~Evidence~ evidence
        +List~str~ contradicts
        +List~str~ supports
        +validate() bool
    }

    class Evidence {
        +str source
        +str description
        +float reliability
        +datetime collected_at
    }
```

**Storage Pattern:** Flat key-value pairs with source metadata. Facts are immutable once verified; updates create new versions.

**Retrieval Pattern:** Exact match queries on statement content, with filtering by confidence threshold and temporal validity.

### PROCEDURE

Procedures represent ordered sequences of steps, workflows, or processes with conditional branching.

```mermaid
classDiagram
    class ProcedureKnowledge {
        +str id
        +str name
        +str description
        +List~ProcedureStep~ steps
        +List~str~ prerequisites
        +List~str~ outcomes
        +dict parameters
        +float success_rate
        +validate() bool
    }

    class ProcedureStep {
        +int order
        +str instruction
        +dict inputs
        +dict outputs
        +List~str~ conditions
        +List~str~ sub_steps
        +bool is_optional
    }
```

**Storage Pattern:** Sequential list of steps with input/output specifications. Supports conditional branching and nested sub-procedures.

**Retrieval Pattern:** Step-by-step traversal with parameter binding. Can retrieve entire procedures or specific steps based on context.

### ENTITY

Entities represent concrete, identifiable objects with attributes and relationships.

```mermaid
classDiagram
    class EntityKnowledge {
        +str id
        +str name
        +str entity_type
        +dict attributes
        +List~EntityRelation~ relations
        +List~str~ aliases
        +dict identifiers
        +float salience
        +to_dict() dict
    }

    class EntityRelation {
        +str target_entity_id
        +str relation_type
        +dict properties
        +float strength
    }
```

**Storage Pattern:** Properties map with named attributes. Entities can have multiple types and rich relationship metadata.

**Retrieval Pattern:** Attribute-based queries with relationship traversal. Supports fuzzy matching on names and aliases.

### RELATION

Relations represent connections between knowledge elements with specific semantics and weights.

```mermaid
classDiagram
    class RelationKnowledge {
        +str id
        +str source_id
        +str target_id
        +str relation_type
        +float weight
        +dict properties
        +bool bidirectional
        +str inverse_relation
        +validate() bool
    }
```

**Storage Pattern:** Edge list with source, target, and typed relationships. Supports weighted and directed/undirected edges.

**Retrieval Pattern:** Path finding and graph traversal. Can query by relation type, weight threshold, or directional constraints.

### RULE

Rules represent conditional logic, constraints, or inference patterns.

```mermaid
classDiagram
    class RuleKnowledge {
        +str id
        +str name
        +str description
        +List~Condition~ conditions
        +List~Action~ actions
        +float priority
        +bool enabled
        +datetime effective_from
        +datetime effective_until
        +evaluate(context: dict) bool
    }

    class Condition {
        +str attribute
        +str operator
        +str value
        +str logical_connective
    }

    class Action {
        +str action_type
        +dict parameters
        +int order
    }
```

**Storage Pattern:** Conditional logic with IF-THEN structure. Rules have effective periods and priority ordering.

**Retrieval Pattern:** Condition matching against query context. Rules are evaluated in priority order with conflict resolution.

### PATTERN

Patterns represent recurring structures, templates, or behavioral regularities.

```mermaid
classDiagram
    class PatternKnowledge {
        +str id
        +str name
        +str description
        +dict structure
        +List~str~ examples
        +int frequency
        +float confidence
        +List~str~ variations
        +dict metadata
    }
```

**Storage Pattern:** Frequency-counted structures with example tracking. Patterns include variations and confidence scores.

**Retrieval Pattern:** Similarity search against pattern structures. Supports matching with tolerance for variations.

### EVENT

Events represent occurrences with temporal and causal properties.

```mermaid
classDiagram
    class EventKnowledge {
        +str id
        +str name
        +str description
        +datetime timestamp
        +datetime duration
        +dict participants
        +List~str~ causes
        +List~str~ effects
        +str location
        +float significance
    }
```

**Storage Pattern:** Timeline-ordered with temporal properties. Events track causal chains and participant relationships.

**Retrieval Pattern:** Temporal queries with range filters. Supports causal chain traversal and significance ranking.

## Knowledge Type Graph

```mermaid
graph TD
    subgraph "Type Relationships"
        KT1[CONCEPT] -->|DEFINES| KT2[FACT]
        KT1 -->|GOVERNS| KT3[PROCEDURE]
        KT2 -->|DESCRIBES| KT4[ENTITY]
        KT4 -->|HAS| KT5[RELATION]
        KT5 -->|FOLLOWS| KT6[RULE]
        KT6 -->|EXHIBITS| KT7[PATTERN]
        KT7 -->|OCCURS_IN| KT8[EVENT]
    end

    subgraph "Cross-Type Queries"
        Q1[Find facts about an entity]
        Q2[Find procedures for a concept]
        Q3[Find patterns in events]
        Q4[Find rules governing relations]
    end

    Q1 --> KT2
    Q1 --> KT4
    Q2 --> KT3
    Q2 --> KT1
    Q3 --> KT7
    Q3 --> KT8
    Q4 --> KT6
    Q4 --> KT5
```

## Type Conversion Matrix

```mermaid
flowchart LR
    subgraph "Supported Conversions"
        C1[CONCEPT → ENTITY]
        C2[FACT → RULE]
        C3[PROCEDURE → PATTERN]
        C4[ENTITY → CONCEPT]
        C5[EVENT → FACT]
        C6[PATTERN → RULE]
    end

    subgraph "Conversion Rules"
        R1[Extract attributes as entity properties]
        R2[Generalize fact into conditional rule]
        R3[Identify recurring procedural patterns]
        R4[Abstract entity into conceptual class]
        R5[Summarize event into factual statement]
        R6[Formalize pattern into inference rule]
    end

    C1 --> R1
    C2 --> R2
    C3 --> R3
    C4 --> R4
    C5 --> R5
    C6 --> R6
```

## Storage Patterns Comparison

| Type | Primary Storage | Secondary Storage | Index Strategy |
|------|-----------------|-------------------|----------------|
| CONCEPT | Tree Structure | Adjacency List | Hierarchical Index |
| FACT | Key-Value | Source Index | Full-Text Search |
| PROCEDURE | Ordered List | Step Index | Sequential Scan |
| ENTITY | Properties Map | Relation Index | Attribute Hash |
| RELATION | Edge List | Type Index | Graph Adjacency |
| RULE | Condition Tree | Priority Index | Condition Match |
| PATTERN | Structure Dict | Frequency Index | Similarity Search |
| EVENT | Timeline List | Causal Index | Temporal Range |
