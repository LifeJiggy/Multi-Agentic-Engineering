"""Skill composition for the Multi-Agent Engineering System.

This module provides skill composition functionality including skill chaining,
skill merging, conflict resolution, and composed skill caching.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .base import (
    SkillDefinition,
    SkillInputSchema,
    SkillMetadata,
    SkillOutputSchema,
    SkillSchemaField,
    SkillStatus,
    SkillTrigger,
    SchemaType,
    generate_skill_id,
)

logger = logging.getLogger(__name__)


# --- Composition Modes ---

class CompositionMode(Enum):
    """Modes for composing skills together."""
    CHAIN = "chain"
    MERGE = "merge"
    PARALLEL = "parallel"
    CONDITIONAL = "conditional"
    PIPELINE = "pipeline"


class ConflictStrategy(Enum):
    """Strategies for resolving conflicts between skills."""
    FIRST_WINS = "first_wins"
    LAST_WINS = "last_wins"
    MERGE = "merge"
    HIGHEST_PRIORITY = "highest_priority"
    FAIL = "fail"
    CUSTOM = "custom"


class DataFlow(Enum):
    """How data flows between composed skills."""
    SEQUENTIAL = "sequential"
    SHARED_CONTEXT = "shared_context"
    ISOLATED = "isolated"


# --- Composition Result ---

@dataclass
class CompositionResult:
    """Result of composing multiple skills."""
    composed_skill: SkillDefinition
    source_skills: List[str]
    mode: CompositionMode
    data_flow: DataFlow
    metadata: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize composition result to dictionary."""
        return {
            "composed_skill": self.composed_skill.to_dict(),
            "source_skills": self.source_skills,
            "mode": self.mode.value,
            "data_flow": self.data_flow.value,
            "metadata": self.metadata,
            "warnings": self.warnings,
            "created_at": self.created_at.isoformat(),
        }


# --- Conflict Resolver ---

class ConflictResolver:
    """Resolve conflicts between multiple skills."""

    def __init__(
        self,
        strategy: ConflictStrategy = ConflictStrategy.LAST_WINS,
        custom_resolver: Optional[Callable[[List[SkillDefinition], str], Any]] = None,
    ):
        """Initialize the conflict resolver."""
        self._strategy = strategy
        self._custom_resolver = custom_resolver

    def resolve_triggers(
        self,
        skills: List[SkillDefinition],
    ) -> List[SkillTrigger]:
        """Resolve conflicting triggers between skills."""
        trigger_map: Dict[str, List[Tuple[SkillDefinition, SkillTrigger]]] = {}

        for skill in skills:
            for trigger in skill.triggers:
                key = trigger.pattern.lower()
                if key not in trigger_map:
                    trigger_map[key] = []
                trigger_map[key].append((skill, trigger))

        resolved = []
        for pattern, trigger_list in trigger_map.items():
            if len(trigger_list) == 1:
                resolved.append(trigger_list[0][1])
            else:
                selected = self._select_from_conflicts(
                    [(s, t) for s, t in trigger_list],
                    "trigger"
                )
                if selected:
                    resolved.append(selected[1])

        return resolved

    def resolve_instructions(
        self,
        skills: List[SkillDefinition],
    ) -> str:
        """Resolve conflicting instructions between skills."""
        instructions = [(s, s.instructions) for s in skills if s.instructions]

        if not instructions:
            return ""
        if len(instructions) == 1:
            return instructions[0][1]

        if self._strategy == ConflictStrategy.FIRST_WINS:
            return instructions[0][1]
        elif self._strategy == ConflictStrategy.LAST_WINS:
            return instructions[-1][1]
        elif self._strategy == ConflictStrategy.MERGE:
            return self._merge_instructions(instructions)
        elif self._strategy == ConflictStrategy.HIGHEST_PRIORITY:
            sorted_skills = sorted(
                skills,
                key=lambda s: s.metadata.priority.value,
            )
            return sorted_skills[0].instructions if sorted_skills else ""
        elif self._strategy == ConflictStrategy.CUSTOM and self._custom_resolver:
            return self._custom_resolver(skills, "instructions")
        else:
            return "\n\n".join(f"## {s.metadata.name}\n{inst}" for s, inst in instructions)

    def _merge_instructions(
        self,
        instructions: List[Tuple[SkillDefinition, str]],
    ) -> str:
        """Merge instructions from multiple skills."""
        sections = []
        for skill, inst in instructions:
            sections.append(f"### {skill.metadata.name}\n\n{inst}")
        return "\n\n".join(sections)

    def resolve_input_schemas(
        self,
        skills: List[SkillDefinition],
    ) -> SkillInputSchema:
        """Resolve conflicting input schemas between skills."""
        all_fields: Dict[str, SkillSchemaField] = {}

        for skill in skills:
            for field in skill.input_schema.fields:
                if field.name in all_fields:
                    existing = all_fields[field.name]
                    if self._strategy == ConflictStrategy.LAST_WINS:
                        all_fields[field.name] = field
                    elif self._strategy == ConflictStrategy.MERGE:
                        merged = self._merge_fields(existing, field)
                        all_fields[field.name] = merged
                else:
                    all_fields[field.name] = field

        return SkillInputSchema(
            fields=list(all_fields.values()),
            description="Merged input schema from multiple skills",
        )

    def resolve_output_schemas(
        self,
        skills: List[SkillDefinition],
    ) -> SkillOutputSchema:
        """Resolve conflicting output schemas between skills."""
        all_fields: Dict[str, SkillSchemaField] = {}

        for skill in skills:
            for field in skill.output_schema.fields:
                if field.name in all_fields:
                    existing = all_fields[field.name]
                    if self._strategy == ConflictStrategy.LAST_WINS:
                        all_fields[field.name] = field
                    elif self._strategy == ConflictStrategy.MERGE:
                        merged = self._merge_fields(existing, field)
                        all_fields[field.name] = merged
                else:
                    all_fields[field.name] = field

        return SkillOutputSchema(
            fields=list(all_fields.values()),
            description="Merged output schema from multiple skills",
        )

    def _merge_fields(
        self,
        field1: SkillSchemaField,
        field2: SkillSchemaField,
    ) -> SkillSchemaField:
        """Merge two schema fields."""
        return SkillSchemaField(
            name=field1.name,
            schema_type=field1.schema_type if field1.schema_type != SchemaType.ANY else field2.schema_type,
            required=field1.required or field2.required,
            default=field1.default if field1.default is not None else field2.default,
            description=field1.description or field2.description,
            constraints={**field2.constraints, **field1.constraints},
            examples=field1.examples + field2.examples,
        )

    def _select_from_conflicts(
        self,
        conflicts: List[Tuple[SkillDefinition, Any]],
        conflict_type: str,
    ) -> Optional[Tuple[SkillDefinition, Any]]:
        """Select one item from a list of conflicts."""
        if not conflicts:
            return None

        if self._strategy == ConflictStrategy.FIRST_WINS:
            return conflicts[0]
        elif self._strategy == ConflictStrategy.LAST_WINS:
            return conflicts[-1]
        elif self._strategy == ConflictStrategy.HIGHEST_PRIORITY:
            return min(
                conflicts,
                key=lambda x: x[0].metadata.priority.value,
            )
        elif self._strategy == ConflictStrategy.MERGE:
            return conflicts[0]
        elif self._strategy == ConflictStrategy.CUSTOM and self._custom_resolver:
            return self._custom_resolver(conflicts, conflict_type)
        else:
            return conflicts[0]


# --- Skill Chain Builder ---

class SkillChainBuilder:
    """Build skill chains where output of one feeds input of next."""

    def __init__(self):
        """Initialize the chain builder."""
        self._chains: Dict[str, List[str]] = {}
        self._chain_metadata: Dict[str, Dict[str, Any]] = {}

    def build_chain(
        self,
        skills: List[SkillDefinition],
        chain_id: Optional[str] = None,
    ) -> List[SkillDefinition]:
        """Build a chain of skills in dependency order."""
        if not skills:
            return []

        chain_id = chain_id or generate_skill_id()
        ordered = self._topological_sort(skills)

        self._chains[chain_id] = [s.skill_id for s in ordered]
        self._chain_metadata[chain_id] = {
            "created_at": datetime.utcnow().isoformat(),
            "skill_count": len(ordered),
            "skill_names": [s.metadata.name for s in ordered],
        }

        return ordered

    def _topological_sort(self, skills: List[SkillDefinition]) -> List[SkillDefinition]:
        """Sort skills in topological order based on dependencies."""
        skill_map = {s.skill_id: s for s in skills}
        in_degree: Dict[str, int] = {s.skill_id: 0 for s in skills}
        adjacency: Dict[str, List[str]] = {s.skill_id: [] for s in skills}

        for skill in skills:
            for dep in skill.metadata.dependencies:
                if dep in skill_map:
                    adjacency[dep].append(skill.skill_id)
                    in_degree[skill.skill_id] += 1

        queue = [sid for sid, deg in in_degree.items() if deg == 0]
        result: List[SkillDefinition] = []

        while queue:
            current = queue.pop(0)
            result.append(skill_map[current])

            for neighbor in adjacency[current]:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

        if len(result) != len(skills):
            remaining = set(skill_map.keys()) - {s.skill_id for s in result}
            logger.warning(f"Circular dependency detected, adding remaining skills: {remaining}")
            for sid in remaining:
                result.append(skill_map[sid])

        return result

    def validate_chain(self, chain: List[SkillDefinition]) -> Tuple[bool, List[str]]:
        """Validate that a chain is properly connected."""
        errors = []

        for i, skill in enumerate(chain):
            for dep in skill.metadata.dependencies:
                dep_found = False
                for j, other in enumerate(chain):
                    if other.skill_id == dep and j < i:
                        dep_found = True
                        break
                if not dep_found and i > 0:
                    errors.append(
                        f"Skill '{skill.metadata.name}' depends on '{dep}' "
                        f"which is not in the chain before it"
                    )

        return len(errors) == 0, errors

    def get_chain(self, chain_id: str) -> Optional[List[str]]:
        """Get a chain by ID."""
        return self._chains.get(chain_id)

    def get_chain_metadata(self, chain_id: str) -> Optional[Dict[str, Any]]:
        """Get chain metadata."""
        return self._chain_metadata.get(chain_id)

    def list_chains(self) -> Dict[str, Dict[str, Any]]:
        """List all chains."""
        return dict(self._chain_metadata)


# --- Skill Merger ---

class SkillMerger:
    """Merge multiple skills into a single combined skill."""

    def __init__(self, conflict_resolver: Optional[ConflictResolver] = None):
        """Initialize the merger."""
        self._conflict_resolver = conflict_resolver or ConflictResolver()

    def merge(
        self,
        skills: List[SkillDefinition],
        name: Optional[str] = None,
        description: Optional[str] = None,
    ) -> SkillDefinition:
        """Merge multiple skills into one."""
        if not skills:
            raise ValueError("No skills to merge")

        if len(skills) == 1:
            return skills[0]

        merged_name = name or self._generate_merged_name(skills)
        merged_description = description or self._generate_merged_description(skills)

        metadata = SkillMetadata(
            skill_id=generate_skill_id(),
            name=merged_name,
            description=merged_description,
            version="1.0.0",
            author=self._merge_authors(skills),
            tags=list(set().union(*(s.tags for s in skills))),
            status=SkillStatus.ACTIVE,
            dependencies=self._collect_dependencies(skills),
            custom={
                "merged_from": [s.skill_id for s in skills],
                "merge_strategy": self._conflict_resolver._strategy.value,
            },
        )

        triggers = self._conflict_resolver.resolve_triggers(skills)
        instructions = self._conflict_resolver.resolve_instructions(skills)
        input_schema = self._conflict_resolver.resolve_input_schemas(skills)
        output_schema = self._conflict_resolver.resolve_output_schemas(skills)

        all_examples = []
        for skill in skills:
            all_examples.extend(skill.examples)

        return SkillDefinition(
            metadata=metadata,
            triggers=triggers,
            instructions=instructions,
            input_schema=input_schema,
            output_schema=output_schema,
            examples=all_examples,
            tags=set(metadata.tags),
        )

    def _generate_merged_name(self, skills: List[SkillDefinition]) -> str:
        """Generate a name for the merged skill."""
        names = [s.metadata.name for s in skills[:3]]
        return " + ".join(names)

    def _generate_merged_description(self, skills: List[SkillDefinition]) -> str:
        """Generate a description for the merged skill."""
        descriptions = [s.metadata.description for s in skills if s.metadata.description]
        if descriptions:
            return "Combined skill: " + "; ".join(descriptions[:3])
        return "Merged skill combining multiple capabilities"

    def _merge_authors(self, skills: List[SkillDefinition]) -> str:
        """Merge author information from skills."""
        authors = list(set(
            s.metadata.author for s in skills if s.metadata.author
        ))
        return ", ".join(authors) if authors else "Multiple authors"

    def _collect_dependencies(self, skills: List[SkillDefinition]) -> List[str]:
        """Collect all dependencies from skills."""
        all_deps = set()
        skill_ids = {s.skill_id for s in skills}
        for skill in skills:
            for dep in skill.metadata.dependencies:
                if dep not in skill_ids:
                    all_deps.add(dep)
        return list(all_deps)


# --- Composed Skill Cache ---

class ComposedSkillCache:
    """Cache for composed skills to avoid redundant composition."""

    def __init__(self, max_size: int = 100, ttl_seconds: float = 3600.0):
        """Initialize the cache."""
        self._max_size = max_size
        self._ttl_seconds = ttl_seconds
        self._cache: Dict[str, CompositionResult] = {}
        self._access_times: Dict[str, float] = {}
        self._hit_count = 0
        self._miss_count = 0

    def get(
        self,
        skill_ids: Tuple[str, ...],
        mode: CompositionMode,
    ) -> Optional[CompositionResult]:
        """Get a cached composition result."""
        key = self._make_key(skill_ids, mode)

        if key in self._cache:
            if self._is_valid(key):
                self._access_times[key] = time.time()
                self._hit_count += 1
                return self._cache[key]
            else:
                self._evict(key)

        self._miss_count += 1
        return None

    def put(
        self,
        skill_ids: Tuple[str, ...],
        mode: CompositionMode,
        result: CompositionResult,
    ) -> None:
        """Store a composition result in the cache."""
        if len(self._cache) >= self._max_size:
            self._evict_lru()

        key = self._make_key(skill_ids, mode)
        self._cache[key] = result
        self._access_times[key] = time.time()

    def invalidate(self, skill_ids: Tuple[str, ...]) -> int:
        """Invalidate cache entries containing any of the skill IDs."""
        skill_set = set(skill_ids)
        keys_to_remove = []

        for key, result in self._cache.items():
            if any(sid in skill_set for sid in result.source_skills):
                keys_to_remove.append(key)

        for key in keys_to_remove:
            self._evict(key)

        return len(keys_to_remove)

    def clear(self) -> None:
        """Clear the entire cache."""
        self._cache.clear()
        self._access_times.clear()
        self._hit_count = 0
        self._miss_count = 0

    def _make_key(
        self,
        skill_ids: Tuple[str, ...],
        mode: CompositionMode,
    ) -> str:
        """Generate a cache key."""
        sorted_ids = tuple(sorted(skill_ids))
        raw = f"{sorted_ids}:{mode.value}"
        return hashlib.md5(raw.encode()).hexdigest()

    def _is_valid(self, key: str) -> bool:
        """Check if a cache entry is still valid."""
        if key not in self._access_times:
            return False
        age = time.time() - self._access_times[key]
        return age < self._ttl_seconds

    def _evict(self, key: str) -> None:
        """Evict a single cache entry."""
        self._cache.pop(key, None)
        self._access_times.pop(key, None)

    def _evict_lru(self) -> None:
        """Evict the least recently used cache entry."""
        if not self._access_times:
            return
        lru_key = min(self._access_times, key=self._access_times.get)
        self._evict(lru_key)

    def get_stats(self) -> Dict[str, Any]:
        """Get cache statistics."""
        total = self._hit_count + self._miss_count
        hit_rate = self._hit_count / total if total > 0 else 0.0
        return {
            "size": len(self._cache),
            "max_size": self._max_size,
            "hits": self._hit_count,
            "misses": self._miss_count,
            "hit_rate": hit_rate,
            "ttl_seconds": self._ttl_seconds,
        }


# --- Skill Composer ---

class SkillComposer:
    """Main skill composition engine."""

    def __init__(
        self,
        conflict_strategy: ConflictStrategy = ConflictStrategy.LAST_WINS,
        cache_max_size: int = 100,
        cache_ttl: float = 3600.0,
    ):
        """Initialize the skill composer."""
        self._conflict_resolver = ConflictResolver(strategy=conflict_strategy)
        self._chain_builder = SkillChainBuilder()
        self._merger = SkillMerger(self._conflict_resolver)
        self._cache = ComposedSkillCache(max_size=cache_max_size, ttl_seconds=cache_ttl)
        self._composed_skills: Dict[str, SkillDefinition] = {}
        self._composition_history: List[CompositionResult] = []

    async def compose(
        self,
        skills: List[SkillDefinition],
        mode: CompositionMode = CompositionMode.MERGE,
        name: Optional[str] = None,
        description: Optional[str] = None,
        use_cache: bool = True,
    ) -> CompositionResult:
        """Compose multiple skills into a single skill."""
        if not skills:
            raise ValueError("No skills to compose")

        skill_ids = tuple(sorted(s.skill_id for s in skills))

        if use_cache:
            cached = self._cache.get(skill_ids, mode)
            if cached:
                logger.debug(f"Using cached composition for {skill_ids}")
                return cached

        if len(skills) == 1:
            result = CompositionResult(
                composed_skill=skills[0],
                source_skills=list(skill_ids),
                mode=mode,
                data_flow=DataFlow.SEQUENTIAL,
                metadata={"single_skill": True},
            )
        elif mode == CompositionMode.CHAIN:
            result = await self._compose_chain(skills, name, description)
        elif mode == CompositionMode.MERGE:
            result = await self._compose_merge(skills, name, description)
        elif mode == CompositionMode.PARALLEL:
            result = await self._compose_parallel(skills, name, description)
        elif mode == CompositionMode.CONDITIONAL:
            result = await self._compose_conditional(skills, name, description)
        elif mode == CompositionMode.PIPELINE:
            result = await self._compose_pipeline(skills, name, description)
        else:
            raise ValueError(f"Unsupported composition mode: {mode}")

        if use_cache:
            self._cache.put(skill_ids, mode, result)

        self._composed_skills[result.composed_skill.skill_id] = result.composed_skill
        self._composition_history.append(result)

        logger.info(
            f"Composed {len(skills)} skills using {mode.value} mode: "
            f"{result.composed_skill.metadata.name}"
        )
        return result

    async def _compose_chain(
        self,
        skills: List[SkillDefinition],
        name: Optional[str],
        description: Optional[str],
    ) -> CompositionResult:
        """Compose skills in a chain (sequential execution)."""
        ordered = self._chain_builder.build_chain(skills)

        warnings = []
        is_valid, errors = self._chain_builder.validate_chain(ordered)
        if not is_valid:
            warnings.extend(errors)

        merged = self._merger.merge(ordered, name, description)
        merged.metadata.custom["composition_mode"] = "chain"
        merged.metadata.custom["chain_order"] = [s.metadata.name for s in ordered]

        return CompositionResult(
            composed_skill=merged,
            source_skills=[s.skill_id for s in skills],
            mode=CompositionMode.CHAIN,
            data_flow=DataFlow.SEQUENTIAL,
            metadata={"chain_length": len(ordered)},
            warnings=warnings,
        )

    async def _compose_merge(
        self,
        skills: List[SkillDefinition],
        name: Optional[str],
        description: Optional[str],
    ) -> CompositionResult:
        """Compose skills by merging them."""
        merged = self._merger.merge(skills, name, description)
        merged.metadata.custom["composition_mode"] = "merge"

        return CompositionResult(
            composed_skill=merged,
            source_skills=[s.skill_id for s in skills],
            mode=CompositionMode.MERGE,
            data_flow=DataFlow.SHARED_CONTEXT,
        )

    async def _compose_parallel(
        self,
        skills: List[SkillDefinition],
        name: Optional[str],
        description: Optional[str],
    ) -> CompositionResult:
        """Compose skills for parallel execution."""
        merged = self._merger.merge(skills, name, description)
        merged.metadata.custom["composition_mode"] = "parallel"
        merged.metadata.custom["execution_type"] = "parallel"

        all_outputs = []
        for skill in skills:
            for field in skill.output_schema.fields:
                all_outputs.append(field)

        merged.output_schema = SkillOutputSchema(
            fields=all_outputs,
            description="Combined outputs from parallel skill execution",
        )

        return CompositionResult(
            composed_skill=merged,
            source_skills=[s.skill_id for s in skills],
            mode=CompositionMode.PARALLEL,
            data_flow=DataFlow.ISOLATED,
            metadata={"parallel_skills": len(skills)},
        )

    async def _compose_conditional(
        self,
        skills: List[SkillDefinition],
        name: Optional[str],
        description: Optional[str],
    ) -> CompositionResult:
        """Compose skills with conditional execution."""
        merged = self._merger.merge(skills, name, description)
        merged.metadata.custom["composition_mode"] = "conditional"
        merged.metadata.custom["conditions"] = [
            {
                "skill_id": s.skill_id,
                "skill_name": s.metadata.name,
                "triggers": [t.to_dict() for t in s.triggers],
            }
            for s in skills
        ]

        return CompositionResult(
            composed_skill=merged,
            source_skills=[s.skill_id for s in skills],
            mode=CompositionMode.CONDITIONAL,
            data_flow=DataFlow.SEQUENTIAL,
            metadata={"conditional_skills": len(skills)},
        )

    async def _compose_pipeline(
        self,
        skills: List[SkillDefinition],
        name: Optional[str],
        description: Optional[str],
    ) -> CompositionResult:
        """Compose skills as a pipeline with data transformation."""
        ordered = self._chain_builder.build_chain(skills)

        pipeline_stages = []
        for i, skill in enumerate(ordered):
            stage = {
                "stage": i,
                "skill_id": skill.skill_id,
                "skill_name": skill.metadata.name,
                "input_fields": [f.to_dict() for f in skill.input_schema.fields],
                "output_fields": [f.to_dict() for f in skill.output_schema.fields],
            }
            pipeline_stages.append(stage)

        merged = self._merger.merge(ordered, name, description)
        merged.metadata.custom["composition_mode"] = "pipeline"
        merged.metadata.custom["pipeline_stages"] = pipeline_stages

        return CompositionResult(
            composed_skill=merged,
            source_skills=[s.skill_id for s in skills],
            mode=CompositionMode.PIPELINE,
            data_flow=DataFlow.SEQUENTIAL,
            metadata={"pipeline_stages": len(ordered)},
        )

    async def decompose(
        self,
        composed_skill: SkillDefinition,
    ) -> List[SkillDefinition]:
        """Decompose a composed skill into its original components."""
        source_ids = composed_skill.metadata.custom.get("merged_from", [])
        if not source_ids:
            logger.warning("No source skill IDs found in composed skill metadata")
            return []

        return [
            self._composed_skills[sid]
            for sid in source_ids
            if sid in self._composed_skills
        ]

    def get_composed_skill(self, skill_id: str) -> Optional[SkillDefinition]:
        """Get a composed skill by ID."""
        return self._composed_skills.get(skill_id)

    def list_composed_skills(self) -> List[SkillDefinition]:
        """List all composed skills."""
        return list(self._composed_skills.values())

    def get_composition_history(self) -> List[CompositionResult]:
        """Get the history of compositions."""
        return list(self._composition_history)

    def get_cache_stats(self) -> Dict[str, Any]:
        """Get composition cache statistics."""
        return self._cache.get_stats()

    def invalidate_cache(self, skill_ids: List[str]) -> int:
        """Invalidate cache entries for the given skill IDs."""
        return self._cache.invalidate(tuple(skill_ids))

    def clear(self) -> None:
        """Clear all composed skills and history."""
        self._composed_skills.clear()
        self._composition_history.clear()
        self._cache.clear()
        logger.info("Composer cleared")


# --- Module Exports ---

__all__ = [
    "CompositionMode",
    "ConflictStrategy",
    "DataFlow",
    "CompositionResult",
    "ConflictResolver",
    "SkillChainBuilder",
    "SkillMerger",
    "ComposedSkillCache",
    "SkillComposer",
]
