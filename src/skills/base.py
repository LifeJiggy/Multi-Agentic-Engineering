"""Base skill interface and core data structures for the Multi-Agent Engineering System.

This module defines the foundational types, dataclasses, and protocols that all
skill-related components depend on. It includes skill definitions, triggers,
input/output schemas, and metadata.
"""

from __future__ import annotations

import re
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Protocol, Set, Union


# --- Enums ---

class SkillStatus(Enum):
    """Lifecycle status of a skill."""
    DRAFT = "draft"
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    DISABLED = "disabled"
    LOADING = "loading"
    ERROR = "error"


class TriggerType(Enum):
    """Types of skill triggers."""
    KEYWORD = "keyword"
    PATTERN = "pattern"
    REGEX = "regex"
    SEMANTIC = "semantic"
    EXACT = "exact"
    GLOB = "glob"


class SchemaType(Enum):
    """Supported schema types for inputs/outputs."""
    STRING = "string"
    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    OBJECT = "object"
    ARRAY = "array"
    ANY = "any"


class MatchMode(Enum):
    """How multiple triggers are combined."""
    ANY = "any"
    ALL = "all"
    FIRST = "first"


class SkillPriority(Enum):
    """Priority levels for skill matching."""
    CRITICAL = 0
    HIGH = 1
    MEDIUM = 2
    LOW = 3
    BACKGROUND = 4


# --- Data Classes ---

@dataclass
class SkillSchemaField:
    """Definition of a single field in a skill's input or output schema."""
    name: str
    schema_type: SchemaType = SchemaType.ANY
    required: bool = True
    default: Any = None
    description: str = ""
    constraints: Dict[str, Any] = field(default_factory=dict)
    examples: List[Any] = field(default_factory=list)

    def validate(self, value: Any) -> bool:
        """Validate a value against this field's schema."""
        if value is None:
            return not self.required or self.default is not None

        type_map = {
            SchemaType.STRING: str,
            SchemaType.INTEGER: int,
            SchemaType.FLOAT: (int, float),
            SchemaType.BOOLEAN: bool,
            SchemaType.OBJECT: dict,
            SchemaType.ARRAY: list,
            SchemaType.ANY: object,
        }
        expected = type_map.get(self.schema_type, object)
        if not isinstance(value, expected):
            return False

        if "min_length" in self.constraints and isinstance(value, str):
            if len(value) < self.constraints["min_length"]:
                return False
        if "max_length" in self.constraints and isinstance(value, str):
            if len(value) > self.constraints["max_length"]:
                return False
        if "min_value" in self.constraints and isinstance(value, (int, float)):
            if value < self.constraints["min_value"]:
                return False
        if "max_value" in self.constraints and isinstance(value, (int, float)):
            if value > self.constraints["max_value"]:
                return False
        if "pattern" in self.constraints and isinstance(value, str):
            if not re.match(self.constraints["pattern"], value):
                return False
        if "enum" in self.constraints:
            if value not in self.constraints["enum"]:
                return False

        return True

    def to_dict(self) -> Dict[str, Any]:
        """Serialize field to dictionary."""
        return {
            "name": self.name,
            "type": self.schema_type.value,
            "required": self.required,
            "default": self.default,
            "description": self.description,
            "constraints": self.constraints,
            "examples": self.examples,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> SkillSchemaField:
        """Deserialize field from dictionary."""
        return cls(
            name=data["name"],
            schema_type=SchemaType(data.get("type", "any")),
            required=data.get("required", True),
            default=data.get("default"),
            description=data.get("description", ""),
            constraints=data.get("constraints", {}),
            examples=data.get("examples", []),
        )


@dataclass
class SkillInputSchema:
    """Input schema definition for a skill."""
    fields: List[SkillSchemaField] = field(default_factory=list)
    description: str = ""

    def validate(self, data: Dict[str, Any]) -> tuple[bool, List[str]]:
        """Validate input data against this schema. Returns (is_valid, errors)."""
        errors = []
        field_map = {f.name: f for f in self.fields}

        provided_keys = set(data.keys())
        required_keys = {f.name for f in self.fields if f.required}
        optional_keys = {f.name for f in self.fields if not f.required}

        missing = required_keys - provided_keys
        if missing:
            errors.append(f"Missing required fields: {', '.join(sorted(missing))}")

        unexpected = provided_keys - required_keys - optional_keys
        if unexpected:
            errors.append(f"Unexpected fields: {', '.join(sorted(unexpected))}")

        for key, value in data.items():
            if key in field_map:
                if not field_map[key].validate(value):
                    errors.append(f"Invalid value for field '{key}': {value}")

        return len(errors) == 0, errors

    def get_defaults(self) -> Dict[str, Any]:
        """Get default values for all optional fields."""
        return {
            f.name: f.default
            for f in self.fields
            if not f.required and f.default is not None
        }

    def to_dict(self) -> Dict[str, Any]:
        """Serialize schema to dictionary."""
        return {
            "fields": [f.to_dict() for f in self.fields],
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> SkillInputSchema:
        """Deserialize schema from dictionary."""
        return cls(
            fields=[SkillSchemaField.from_dict(f) for f in data.get("fields", [])],
            description=data.get("description", ""),
        )


@dataclass
class SkillOutputSchema:
    """Output schema definition for a skill."""
    fields: List[SkillSchemaField] = field(default_factory=list)
    description: str = ""

    def validate(self, data: Dict[str, Any]) -> tuple[bool, List[str]]:
        """Validate output data against this schema."""
        errors = []
        field_map = {f.name: f for f in self.fields}

        for key, value in data.items():
            if key in field_map:
                if not field_map[key].validate(value):
                    errors.append(f"Invalid output for field '{key}': {value}")

        return len(errors) == 0, errors

    def to_dict(self) -> Dict[str, Any]:
        """Serialize schema to dictionary."""
        return {
            "fields": [f.to_dict() for f in self.fields],
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> SkillOutputSchema:
        """Deserialize schema from dictionary."""
        return cls(
            fields=[SkillSchemaField.from_dict(f) for f in data.get("fields", [])],
            description=data.get("description", ""),
        )


@dataclass
class SkillTrigger:
    """Defines a trigger pattern that can activate a skill."""
    trigger_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    trigger_type: TriggerType = TriggerType.KEYWORD
    pattern: str = ""
    case_sensitive: bool = False
    priority: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)
    _compiled_pattern: Optional[re.Pattern] = field(default=None, repr=False)

    def __post_init__(self):
        """Compile regex patterns after initialization."""
        if self.trigger_type == TriggerType.REGEX and self.pattern:
            flags = 0 if self.case_sensitive else re.IGNORECASE
            try:
                self._compiled_pattern = re.compile(self.pattern, flags)
            except re.error:
                self._compiled_pattern = None

    def matches(self, text: str) -> bool:
        """Check if the given text matches this trigger pattern."""
        if not self.pattern:
            return False

        check_text = text if self.case_sensitive else text.lower()
        pattern = self.pattern if self.case_sensitive else self.pattern.lower()

        if self.trigger_type == TriggerType.KEYWORD:
            return pattern in check_text
        elif self.trigger_type == TriggerType.EXACT:
            return check_text.strip() == pattern.strip()
        elif self.trigger_type == TriggerType.PATTERN:
            return pattern in check_text
        elif self.trigger_type == TriggerType.REGEX:
            if self._compiled_pattern is None:
                return False
            search_text = text if self.case_sensitive else text
            return bool(self._compiled_pattern.search(search_text))
        elif self.trigger_type == TriggerType.GLOB:
            import fnmatch
            return fnmatch.fnmatch(check_text, pattern)
        return False

    def to_dict(self) -> Dict[str, Any]:
        """Serialize trigger to dictionary."""
        return {
            "trigger_id": self.trigger_id,
            "type": self.trigger_type.value,
            "pattern": self.pattern,
            "case_sensitive": self.case_sensitive,
            "priority": self.priority,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> SkillTrigger:
        """Deserialize trigger from dictionary."""
        return cls(
            trigger_id=data.get("trigger_id", str(uuid.uuid4())),
            trigger_type=TriggerType(data.get("type", "keyword")),
            pattern=data.get("pattern", ""),
            case_sensitive=data.get("case_sensitive", False),
            priority=data.get("priority", 0),
            metadata=data.get("metadata", {}),
        )


@dataclass
class SkillMetadata:
    """Metadata associated with a skill definition."""
    skill_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    description: str = ""
    version: str = "1.0.0"
    author: str = ""
    tags: List[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)
    status: SkillStatus = SkillStatus.DRAFT
    priority: SkillPriority = SkillPriority.MEDIUM
    source_file: Optional[str] = None
    checksum: Optional[str] = None
    dependencies: List[str] = field(default_factory=list)
    examples: List[Dict[str, Any]] = field(default_factory=list)
    license: str = ""
    repository: str = ""
    documentation_url: str = ""
    custom: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize metadata to dictionary."""
        return {
            "skill_id": self.skill_id,
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "author": self.author,
            "tags": self.tags,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "status": self.status.value,
            "priority": self.priority.value,
            "source_file": self.source_file,
            "checksum": self.checksum,
            "dependencies": self.dependencies,
            "examples": self.examples,
            "license": self.license,
            "repository": self.repository,
            "documentation_url": self.documentation_url,
            "custom": self.custom,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> SkillMetadata:
        """Deserialize metadata from dictionary."""
        created = data.get("created_at")
        updated = data.get("updated_at")
        return cls(
            skill_id=data.get("skill_id", str(uuid.uuid4())),
            name=data.get("name", ""),
            description=data.get("description", ""),
            version=data.get("version", "1.0.0"),
            author=data.get("author", ""),
            tags=data.get("tags", []),
            created_at=datetime.fromisoformat(created) if created else datetime.utcnow(),
            updated_at=datetime.fromisoformat(updated) if updated else datetime.utcnow(),
            status=SkillStatus(data.get("status", "draft")),
            priority=SkillPriority(data.get("priority", 2)),
            source_file=data.get("source_file"),
            checksum=data.get("checksum"),
            dependencies=data.get("dependencies", []),
            examples=data.get("examples", []),
            license=data.get("license", ""),
            repository=data.get("repository", ""),
            documentation_url=data.get("documentation_url", ""),
            custom=data.get("custom", {}),
        )


@dataclass
class SkillDefinition:
    """Complete skill definition combining all components."""
    metadata: SkillMetadata = field(default_factory=SkillMetadata)
    triggers: List[SkillTrigger] = field(default_factory=list)
    instructions: str = ""
    input_schema: SkillInputSchema = field(default_factory=SkillInputSchema)
    output_schema: SkillOutputSchema = field(default_factory=SkillOutputSchema)
    execute_fn: Optional[Callable] = None
    examples: List[Dict[str, Any]] = field(default_factory=list)
    tags: Set[str] = field(default_factory=set)
    aliases: List[str] = field(default_factory=list)

    @property
    def skill_id(self) -> str:
        """Get skill ID."""
        return self.metadata.skill_id

    @property
    def name(self) -> str:
        """Get skill name."""
        return self.metadata.name

    @property
    def version(self) -> str:
        """Get skill version."""
        return self.metadata.version

    @property
    def status(self) -> SkillStatus:
        """Get skill status."""
        return self.metadata.status

    @property
    def is_active(self) -> bool:
        """Check if skill is active and ready for use."""
        return self.metadata.status == SkillStatus.ACTIVE

    def add_trigger(self, trigger: SkillTrigger) -> None:
        """Add a trigger to this skill."""
        self.triggers.append(trigger)

    def remove_trigger(self, trigger_id: str) -> bool:
        """Remove a trigger by ID. Returns True if found and removed."""
        original_len = len(self.triggers)
        self.triggers = [t for t in self.triggers if t.trigger_id != trigger_id]
        return len(self.triggers) < original_len

    def match_triggers(self, text: str, mode: MatchMode = MatchMode.ANY) -> bool:
        """Check if text matches this skill's triggers."""
        if not self.triggers:
            return False

        results = [t.matches(text) for t in self.triggers]

        if mode == MatchMode.ANY:
            return any(results)
        elif mode == MatchMode.ALL:
            return all(results)
        elif mode == MatchMode.FIRST:
            return results[0] if results else False
        return False

    def validate_input(self, data: Dict[str, Any]) -> tuple[bool, List[str]]:
        """Validate input data against this skill's input schema."""
        return self.input_schema.validate(data)

    def validate_output(self, data: Dict[str, Any]) -> tuple[bool, List[str]]:
        """Validate output data against this skill's output schema."""
        return self.output_schema.validate(data)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize complete skill definition to dictionary."""
        return {
            "metadata": self.metadata.to_dict(),
            "triggers": [t.to_dict() for t in self.triggers],
            "instructions": self.instructions,
            "input_schema": self.input_schema.to_dict(),
            "output_schema": self.output_schema.to_dict(),
            "examples": self.examples,
            "tags": list(self.tags),
            "aliases": self.aliases,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> SkillDefinition:
        """Deserialize skill definition from dictionary."""
        return cls(
            metadata=SkillMetadata.from_dict(data.get("metadata", {})),
            triggers=[SkillTrigger.from_dict(t) for t in data.get("triggers", [])],
            instructions=data.get("instructions", ""),
            input_schema=SkillInputSchema.from_dict(data.get("input_schema", {})),
            output_schema=SkillOutputSchema.from_dict(data.get("output_schema", {})),
            examples=data.get("examples", []),
            tags=set(data.get("tags", [])),
            aliases=data.get("aliases", []),
        )

    def clone(self, new_id: Optional[str] = None, new_version: Optional[str] = None) -> SkillDefinition:
        """Create a deep copy of this skill definition."""
        import copy
        cloned = copy.deepcopy(self)
        if new_id:
            cloned.metadata.skill_id = new_id
        if new_version:
            cloned.metadata.version = new_version
        cloned.metadata.updated_at = datetime.utcnow()
        return cloned


# --- Protocols ---

class SkillExecutor(Protocol):
    """Protocol for skill execution backends."""

    async def execute(
        self,
        skill: SkillDefinition,
        inputs: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Execute a skill with the given inputs and context."""
        ...

    async def validate_execution(
        self,
        skill: SkillDefinition,
        inputs: Dict[str, Any],
    ) -> bool:
        """Validate that a skill can be executed with the given inputs."""
        ...


class SkillLoader(Protocol):
    """Protocol for skill loading backends."""

    async def load_from_file(self, file_path: str) -> Optional[SkillDefinition]:
        """Load a skill definition from a file."""
        ...

    async def load_from_directory(self, dir_path: str) -> List[SkillDefinition]:
        """Load all skill definitions from a directory."""
        ...

    async def load_from_string(self, content: str, format: str = "yaml") -> Optional[SkillDefinition]:
        """Load a skill definition from a string."""
        ...


class SkillRegistry(Protocol):
    """Protocol for skill registry backends."""

    async def register(self, skill: SkillDefinition) -> bool:
        """Register a skill. Returns True if successful."""
        ...

    async def unregister(self, skill_id: str) -> bool:
        """Unregister a skill. Returns True if successful."""
        ...

    async def get(self, skill_id: str) -> Optional[SkillDefinition]:
        """Get a skill by ID."""
        ...

    async def find_by_name(self, name: str) -> Optional[SkillDefinition]:
        """Find a skill by name."""
        ...

    async def find_by_trigger(self, text: str) -> List[SkillDefinition]:
        """Find skills matching the given trigger text."""
        ...

    async def list_all(self) -> List[SkillDefinition]:
        """List all registered skills."""
        ...


class SkillMatcher(Protocol):
    """Protocol for skill matching backends."""

    async def find_matching_skills(
        self,
        task: str,
        context: Optional[Dict[str, Any]] = None,
        limit: int = 5,
    ) -> List[tuple[SkillDefinition, float]]:
        """Find skills matching the task, returning (skill, score) pairs."""
        ...

    async def score_skill(
        self,
        skill: SkillDefinition,
        task: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> float:
        """Score a skill against a task. Returns score between 0 and 1."""
        ...


class SkillComposer(Protocol):
    """Protocol for skill composition backends."""

    async def compose(
        self,
        skills: List[SkillDefinition],
        mode: str = "chain",
    ) -> SkillDefinition:
        """Compose multiple skills into a single skill."""
        ...

    async def resolve_conflicts(
        self,
        skills: List[SkillDefinition],
    ) -> List[SkillDefinition]:
        """Resolve conflicts between multiple skills."""
        ...


# --- Utility Functions ---

def generate_skill_id() -> str:
    """Generate a unique skill ID."""
    return str(uuid.uuid4())


def parse_version(version_str: str) -> tuple[int, int, int]:
    """Parse a semantic version string into (major, minor, patch)."""
    parts = version_str.strip().split(".")
    if len(parts) != 3:
        raise ValueError(f"Invalid version format: {version_str}. Expected MAJOR.MINOR.PATCH")
    return tuple(int(p) for p in parts)


def compare_versions(v1: str, v2: str) -> int:
    """Compare two semantic version strings.

    Returns:
        -1 if v1 < v2, 0 if v1 == v2, 1 if v1 > v2
    """
    parsed1 = parse_version(v1)
    parsed2 = parse_version(v2)
    if parsed1 < parsed2:
        return -1
    elif parsed1 > parsed2:
        return 1
    return 0


def is_version_compatible(required: str, available: str) -> bool:
    """Check if available version satisfies the required version constraint.

    Supports: exact match, >=, <=, ~>, ^ prefixes.
    """
    required = required.strip()
    available = available.strip()

    if required.startswith(">="):
        return compare_versions(available, required[2:].strip()) >= 0
    elif required.startswith("<="):
        return compare_versions(available, required[2:].strip()) <= 0
    elif required.startswith("~>"):
        base = required[2:].strip()
        base_parts = parse_version(base)
        avail_parts = parse_version(available)
        return avail_parts[:2] == base_parts[:2] and avail_parts >= base_parts
    elif required.startswith("^"):
        base = required[1:].strip()
        base_parts = parse_version(base)
        avail_parts = parse_version(available)
        if base_parts[0] != avail_parts[0]:
            return False
        return avail_parts >= base_parts
    else:
        return compare_versions(available, required) == 0


def compute_checksum(content: Union[str, bytes]) -> str:
    """Compute a SHA-256 checksum of the given content."""
    import hashlib
    if isinstance(content, str):
        content = content.encode("utf-8")
    return hashlib.sha256(content).hexdigest()


# --- Skill Builder (Fluent API) ---

class SkillBuilder:
    """Fluent builder for creating SkillDefinition instances."""

    def __init__(self, skill_id: Optional[str] = None, name: str = ""):
        self._definition = SkillDefinition(
            metadata=SkillMetadata(
                skill_id=skill_id or generate_skill_id(),
                name=name,
            )
        )

    def name(self, name: str) -> SkillBuilder:
        """Set skill name."""
        self._definition.metadata.name = name
        return self

    def description(self, description: str) -> SkillBuilder:
        """Set skill description."""
        self._definition.metadata.description = description
        return self

    def version(self, version: str) -> SkillBuilder:
        """Set skill version."""
        self._definition.metadata.version = version
        return self

    def author(self, author: str) -> SkillBuilder:
        """Set skill author."""
        self._definition.metadata.author = author
        return self

    def tags(self, *tags: str) -> SkillBuilder:
        """Add tags to the skill."""
        self._definition.tags.update(tags)
        self._definition.metadata.tags.extend(tags)
        return self

    def status(self, status: SkillStatus) -> SkillBuilder:
        """Set skill status."""
        self._definition.metadata.status = status
        return self

    def priority(self, priority: SkillPriority) -> SkillBuilder:
        """Set skill priority."""
        self._definition.metadata.priority = priority
        return self

    def instructions(self, instructions: str) -> SkillBuilder:
        """Set skill instructions."""
        self._definition.instructions = instructions
        return self

    def trigger(
        self,
        pattern: str,
        trigger_type: TriggerType = TriggerType.KEYWORD,
        **kwargs: Any,
    ) -> SkillBuilder:
        """Add a trigger to the skill."""
        trigger = SkillTrigger(
            pattern=pattern,
            trigger_type=trigger_type,
            **kwargs,
        )
        self._definition.triggers.append(trigger)
        return self

    def input_field(
        self,
        name: str,
        schema_type: SchemaType = SchemaType.ANY,
        required: bool = True,
        **kwargs: Any,
    ) -> SkillBuilder:
        """Add an input field to the skill."""
        field = SkillSchemaField(
            name=name,
            schema_type=schema_type,
            required=required,
            **kwargs,
        )
        self._definition.input_schema.fields.append(field)
        return self

    def output_field(
        self,
        name: str,
        schema_type: SchemaType = SchemaType.ANY,
        required: bool = True,
        **kwargs: Any,
    ) -> SkillBuilder:
        """Add an output field to the skill."""
        field = SkillSchemaField(
            name=name,
            schema_type=schema_type,
            required=required,
            **kwargs,
        )
        self._definition.output_schema.fields.append(field)
        return self

    def example(self, input_data: Dict[str, Any], output_data: Dict[str, Any]) -> SkillBuilder:
        """Add an example to the skill."""
        self._definition.examples.append({
            "input": input_data,
            "output": output_data,
        })
        return self

    def execute_fn(self, fn: Callable) -> SkillBuilder:
        """Set the execution function for the skill."""
        self._definition.execute_fn = fn
        return self

    def dependency(self, skill_id: str) -> SkillBuilder:
        """Add a dependency on another skill."""
        self._definition.metadata.dependencies.append(skill_id)
        return self

    def alias(self, alias: str) -> SkillBuilder:
        """Add an alias for the skill."""
        self._definition.aliases.append(alias)
        return self

    def build(self) -> SkillDefinition:
        """Build and return the skill definition."""
        if not self._definition.metadata.name:
            raise ValueError("Skill name is required")
        self._definition.metadata.updated_at = datetime.utcnow()
        return self._definition
