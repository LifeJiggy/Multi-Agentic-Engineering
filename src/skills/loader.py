"""Skill loading from markdown, YAML, and JSON files.

This module handles parsing SKILL.md files, YAML/JSON skill definitions,
directory scanning, skill validation on load, and hot-reloading of skills.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

from .base import (
    SkillDefinition,
    SkillInputSchema,
    SkillMetadata,
    SkillOutputSchema,
    SkillStatus,
    SkillTrigger,
    SkillSchemaField,
    SchemaType,
    TriggerType,
    compute_checksum,
)

logger = logging.getLogger(__name__)


# --- Markdown Parsing ---

class MarkdownFrontmatter:
    """Parser for YAML frontmatter in markdown files."""

    FRONTMATTER_PATTERN = re.compile(
        r"^---\s*\n(.*?)\n---\s*\n",
        re.DOTALL,
    )

    @staticmethod
    def parse(content: str) -> Tuple[Dict[str, Any], str]:
        """Parse YAML frontmatter and return (metadata_dict, body_content)."""
        match = MarkdownFrontmatter.FRONTMATTER_PATTERN.match(content)
        if not match:
            return {}, content

        yaml_str = match.group(1)
        body = content[match.end():]

        try:
            import yaml
            metadata = yaml.safe_load(yaml_str) or {}
        except ImportError:
            metadata = MarkdownFrontmatter._parse_simple_yaml(yaml_str)
        except Exception as e:
            logger.warning(f"Failed to parse frontmatter YAML: {e}")
            metadata = {}

        return metadata, body

    @staticmethod
    def _parse_simple_yaml(yaml_str: str) -> Dict[str, Any]:
        """Simple YAML parser for basic key-value pairs without PyYAML."""
        result = {}
        current_key = None
        current_value_lines: List[str] = []
        in_multiline = False

        for line in yaml_str.split("\n"):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue

            if in_multiline:
                if stripped.endswith("|") or stripped.endswith(">"):
                    in_multiline = False
                    if current_key:
                        result[current_key] = "\n".join(current_value_lines).strip()
                    current_value_lines = []
                    continue
                current_value_lines.append(line)
                continue

            if ":" in stripped:
                key, _, value = stripped.partition(":")
                key = key.strip()
                value = value.strip()

                if not value:
                    current_key = key
                    in_multiline = True
                    current_value_lines = []
                elif value.startswith("["):
                    result[key] = MarkdownFrontmatter._parse_simple_list(value)
                elif value.startswith('"') or value.startswith("'"):
                    result[key] = value.strip("\"'")
                elif value.lower() in ("true", "yes"):
                    result[key] = True
                elif value.lower() in ("false", "no"):
                    result[key] = False
                elif value.replace(".", "").replace("-", "").isdigit():
                    result[key] = int(value) if "." not in value else float(value)
                else:
                    result[key] = value

        if current_key and current_value_lines:
            result[current_key] = "\n".join(current_value_lines).strip()

        return result

    @staticmethod
    def _parse_simple_list(value_str: str) -> List[str]:
        """Parse a simple YAML inline list."""
        value_str = value_str.strip("[]")
        if not value_str:
            return []
        items = []
        for item in value_str.split(","):
            item = item.strip().strip("\"'")
            if item:
                items.append(item)
        return items


class SkillMarkdownParser:
    """Parse SKILL.md files into SkillDefinition objects."""

    SECTION_PATTERNS = {
        "instructions": re.compile(r"^##\s+Instructions?\s*\n(.*?)(?=\n##\s|\Z)", re.DOTALL | re.MULTILINE),
        "input": re.compile(r"^##\s+Input\s*\n(.*?)(?=\n##\s|\Z)", re.DOTALL | re.MULTILINE),
        "output": re.compile(r"^##\s+Output\s*\n(.*?)(?=\n##\s|\Z)", re.DOTALL | re.MULTILINE),
        "examples": re.compile(r"^##\s+Examples?\s*\n(.*?)(?=\n##\s|\Z)", re.DOTALL | re.MULTILINE),
        "triggers": re.compile(r"^##\s+Triggers?\s*\n(.*?)(?=\n##\s|\Z)", re.DOTALL | re.MULTILINE),
    }

    @classmethod
    def parse(cls, content: str) -> Optional[SkillDefinition]:
        """Parse a complete SKILL.md file into a SkillDefinition."""
        try:
            frontmatter, body = MarkdownFrontmatter.parse(content)
            sections = cls._extract_sections(body)
            metadata = cls._build_metadata(frontmatter)
            triggers = cls._parse_triggers(sections.get("triggers", ""), frontmatter)
            instructions = sections.get("instructions", "").strip()
            input_schema = cls._parse_schema(sections.get("input", ""), "input")
            output_schema = cls._parse_schema(sections.get("output", ""), "output")
            examples = cls._parse_examples(sections.get("examples", ""))

            definition = SkillDefinition(
                metadata=metadata,
                triggers=triggers,
                instructions=instructions,
                input_schema=input_schema,
                output_schema=output_schema,
                examples=examples,
                tags=set(frontmatter.get("tags", [])),
                aliases=frontmatter.get("aliases", []),
            )

            definition.metadata.status = SkillStatus.ACTIVE
            return definition

        except Exception as e:
            logger.error(f"Failed to parse SKILL.md content: {e}")
            return None

    @classmethod
    def _extract_sections(cls, body: str) -> Dict[str, str]:
        """Extract named sections from markdown body."""
        sections = {}
        for name, pattern in cls.SECTION_PATTERNS.items():
            match = pattern.search(body)
            if match:
                sections[name] = match.group(1).strip()
        return sections

    @classmethod
    def _build_metadata(cls, frontmatter: Dict[str, Any]) -> SkillMetadata:
        """Build SkillMetadata from frontmatter data."""
        now = datetime.utcnow()
        return SkillMetadata(
            skill_id=frontmatter.get("id", frontmatter.get("skill_id", "")),
            name=frontmatter.get("name", ""),
            description=frontmatter.get("description", ""),
            version=frontmatter.get("version", "1.0.0"),
            author=frontmatter.get("author", ""),
            tags=frontmatter.get("tags", []),
            created_at=now,
            updated_at=now,
            status=SkillStatus.DRAFT,
            dependencies=frontmatter.get("dependencies", []),
            license=frontmatter.get("license", ""),
            repository=frontmatter.get("repository", ""),
        )

    @classmethod
    def _parse_triggers(
        cls, trigger_text: str, frontmatter: Dict[str, Any]
    ) -> List[SkillTrigger]:
        """Parse trigger patterns from section text and frontmatter."""
        triggers = []

        for trigger_str in frontmatter.get("triggers", []):
            if isinstance(trigger_str, str):
                triggers.append(SkillTrigger(
                    pattern=trigger_str,
                    trigger_type=TriggerType.KEYWORD,
                ))

        if trigger_text:
            for line in trigger_text.strip().split("\n"):
                line = line.strip().lstrip("- ")
                if not line or line.startswith("#"):
                    continue

                trigger_type = TriggerType.KEYWORD
                pattern = line

                if line.startswith("regex:"):
                    trigger_type = TriggerType.REGEX
                    pattern = line[6:].strip()
                elif line.startswith("exact:"):
                    trigger_type = TriggerType.EXACT
                    pattern = line[6:].strip()
                elif line.startswith("glob:"):
                    trigger_type = TriggerType.GLOB
                    pattern = line[5:].strip()
                elif line.startswith("pattern:"):
                    trigger_type = TriggerType.PATTERN
                    pattern = line[8:].strip()

                if pattern:
                    triggers.append(SkillTrigger(
                        pattern=pattern,
                        trigger_type=trigger_type,
                    ))

        return triggers

    @classmethod
    def _parse_schema(cls, schema_text: str, schema_type: str) -> Union[SkillInputSchema, SkillOutputSchema]:
        """Parse an input or output schema section."""
        fields = []
        if not schema_text:
            if schema_type == "input":
                return SkillInputSchema()
            return SkillOutputSchema()

        for line in schema_text.strip().split("\n"):
            line = line.strip().lstrip("- ")
            if not line or line.startswith("#"):
                continue

            field_match = re.match(
                r"`?(\w+)`?\s*[:\-]\s*(\w+)\s*(\(.*?\))?\s*[-–]\s*(.*)",
                line,
            )
            if field_match:
                name = field_match.group(1)
                type_str = field_match.group(2)
                constraints_str = field_match.group(3) or ""
                description = field_match.group(4) or ""

                schema_type_enum = cls._map_type(type_str)
                required = "required" not in constraints_str.lower()

                constraints = {}
                if "(" in constraints_str:
                    constraints_str = constraints_str.strip("()")
                    for part in constraints_str.split(","):
                        part = part.strip()
                        if "=" in part:
                            k, v = part.split("=", 1)
                            constraints[k.strip()] = v.strip()

                fields.append(SkillSchemaField(
                    name=name,
                    schema_type=schema_type_enum,
                    required=required,
                    description=description.strip(),
                    constraints=constraints,
                ))

        if schema_type == "input":
            return SkillInputSchema(fields=fields)
        return SkillOutputSchema(fields=fields)

    @staticmethod
    def _map_type(type_str: str) -> SchemaType:
        """Map a string type name to SchemaType enum."""
        type_map = {
            "string": SchemaType.STRING,
            "str": SchemaType.STRING,
            "text": SchemaType.STRING,
            "integer": SchemaType.INTEGER,
            "int": SchemaType.INTEGER,
            "float": SchemaType.FLOAT,
            "number": SchemaType.FLOAT,
            "boolean": SchemaType.BOOLEAN,
            "bool": SchemaType.BOOLEAN,
            "object": SchemaType.OBJECT,
            "dict": SchemaType.OBJECT,
            "array": SchemaType.ARRAY,
            "list": SchemaType.ARRAY,
        }
        return type_map.get(type_str.lower(), SchemaType.ANY)

    @classmethod
    def _parse_examples(cls, examples_text: str) -> List[Dict[str, Any]]:
        """Parse examples from section text."""
        examples = []
        if not examples_text:
            return examples

        current_example: Dict[str, Any] = {}
        current_section = None

        for line in examples_text.strip().split("\n"):
            stripped = line.strip()
            if stripped.lower().startswith("**input**") or stripped.lower().startswith("input:"):
                if current_example:
                    examples.append(current_example)
                current_example = {"input": {}, "output": {}}
                current_section = "input"
            elif stripped.lower().startswith("**output**") or stripped.lower().startswith("output:"):
                current_section = "output"
            elif stripped.startswith("```json"):
                continue
            elif stripped == "```":
                continue
            elif current_section and stripped:
                try:
                    data = json.loads(stripped)
                    if current_example is not None:
                        current_example[current_section] = data
                except json.JSONDecodeError:
                    pass

        if current_example:
            examples.append(current_example)

        return examples


# --- Skill File Loader ---

class SkillFileLoader:
    """Load skill definitions from various file formats."""

    SUPPORTED_EXTENSIONS = {".md", ".yaml", ".yml", ".json"}

    def __init__(self, watch_directories: Optional[List[str]] = None):
        """Initialize the file loader."""
        self._watch_directories = watch_directories or []
        self._file_checksums: Dict[str, str] = {}
        self._loaded_skills: Dict[str, SkillDefinition] = {}
        self._watch_tasks: List[asyncio.Task] = []
        self._watching = False

    async def load_from_file(self, file_path: str) -> Optional[SkillDefinition]:
        """Load a skill definition from a single file."""
        path = Path(file_path)
        if not path.exists():
            logger.error(f"File not found: {file_path}")
            return None

        if path.suffix.lower() not in self.SUPPORTED_EXTENSIONS:
            logger.error(f"Unsupported file extension: {path.suffix}")
            return None

        try:
            content = path.read_text(encoding="utf-8")
            checksum = compute_checksum(content)
            self._file_checksums[str(path)] = checksum

            skill = await self._parse_file(path, content)
            if skill:
                skill.metadata.source_file = str(path)
                skill.metadata.checksum = checksum
                self._loaded_skills[skill.skill_id] = skill
                logger.info(f"Loaded skill '{skill.name}' from {file_path}")

            return skill

        except Exception as e:
            logger.error(f"Failed to load skill from {file_path}: {e}")
            return None

    async def _parse_file(self, path: Path, content: str) -> Optional[SkillDefinition]:
        """Parse a file based on its extension."""
        ext = path.suffix.lower()

        if ext == ".md":
            return SkillMarkdownParser.parse(content)
        elif ext in (".yaml", ".yml"):
            return await self._parse_yaml(content)
        elif ext == ".json":
            return await self._parse_json(content)
        return None

    async def _parse_yaml(self, content: str) -> Optional[SkillDefinition]:
        """Parse a YAML skill definition."""
        try:
            import yaml
            data = yaml.safe_load(content)
            if not data:
                return None
            return SkillDefinition.from_dict(data)
        except ImportError:
            logger.warning("PyYAML not available, using simple parser")
            return self._parse_simple_yaml_content(content)
        except Exception as e:
            logger.error(f"Failed to parse YAML: {e}")
            return None

    def _parse_simple_yaml_content(self, content: str) -> Optional[SkillDefinition]:
        """Parse YAML content using the simple parser."""
        try:
            metadata_dict = MarkdownFrontmatter._parse_simple_yaml(content)
            return SkillDefinition(
                metadata=SkillMetadata.from_dict(metadata_dict),
                instructions=metadata_dict.get("instructions", ""),
                tags=set(metadata_dict.get("tags", [])),
            )
        except Exception as e:
            logger.error(f"Failed to parse YAML content: {e}")
            return None

    async def _parse_json(self, content: str) -> Optional[SkillDefinition]:
        """Parse a JSON skill definition."""
        try:
            data = json.loads(content)
            if not isinstance(data, dict):
                logger.error("JSON root must be an object")
                return None
            return SkillDefinition.from_dict(data)
        except json.JSONDecodeError as e:
            logger.error(f"Invalid JSON: {e}")
            return None
        except Exception as e:
            logger.error(f"Failed to parse JSON skill: {e}")
            return None

    async def load_from_directory(
        self,
        dir_path: str,
        recursive: bool = True,
        validate: bool = True,
    ) -> List[SkillDefinition]:
        """Load all skill definitions from a directory."""
        path = Path(dir_path)
        if not path.exists():
            logger.error(f"Directory not found: {dir_path}")
            return []

        if not path.is_dir():
            logger.error(f"Not a directory: {dir_path}")
            return []

        skills = []
        pattern = "**/*" if recursive else "*"

        for file_path in sorted(path.glob(pattern)):
            if not file_path.is_file():
                continue
            if file_path.suffix.lower() not in self.SUPPORTED_EXTENSIONS:
                continue

            skill = await self.load_from_file(str(file_path))
            if skill is None:
                continue

            if validate:
                is_valid, errors = self._validate_skill(skill)
                if not is_valid:
                    logger.warning(
                        f"Skill '{skill.name}' from {file_path} has validation errors: {errors}"
                    )
                    skill.metadata.status = SkillStatus.ERROR
                    skill.metadata.custom["validation_errors"] = errors

            skills.append(skill)

        logger.info(f"Loaded {len(skills)} skills from {dir_path}")
        return skills

    async def load_from_string(
        self,
        content: str,
        format: str = "yaml",
    ) -> Optional[SkillDefinition]:
        """Load a skill definition from a string."""
        if format == "markdown" or format == "md":
            return SkillMarkdownParser.parse(content)
        elif format == "yaml" or format == "yml":
            return await self._parse_yaml(content)
        elif format == "json":
            return await self._parse_json(content)
        else:
            logger.error(f"Unsupported format: {format}")
            return None

    def _validate_skill(self, skill: SkillDefinition) -> Tuple[bool, List[str]]:
        """Validate a skill definition. Returns (is_valid, errors)."""
        errors = []

        if not skill.metadata.name:
            errors.append("Skill name is required")

        if not skill.instructions and not skill.execute_fn:
            errors.append("Skill must have instructions or an execute function")

        if skill.metadata.version:
            from .base import parse_version
            try:
                parse_version(skill.metadata.version)
            except ValueError as e:
                errors.append(f"Invalid version: {e}")

        if skill.triggers:
            for trigger in skill.triggers:
                if trigger.trigger_type == TriggerType.REGEX:
                    import re
                    try:
                        re.compile(trigger.pattern)
                    except re.error as e:
                        errors.append(f"Invalid regex pattern '{trigger.pattern}': {e}")

        return len(errors) == 0, errors

    def get_loaded_skills(self) -> Dict[str, SkillDefinition]:
        """Get all loaded skills."""
        return dict(self._loaded_skills)

    def clear_cache(self) -> None:
        """Clear the loaded skills cache."""
        self._loaded_skills.clear()
        self._file_checksums.clear()


# --- Hot-Reloader ---

class SkillHotReloader:
    """Watch directories for skill file changes and reload automatically."""

    def __init__(
        self,
        loader: SkillFileLoader,
        on_change: Optional[Callable[[str, SkillDefinition], None]] = None,
        poll_interval: float = 2.0,
    ):
        """Initialize the hot-reloader."""
        self._loader = loader
        self._on_change = on_change
        self._poll_interval = poll_interval
        self._watched_paths: Dict[str, float] = {}
        self._running = False
        self._watch_task: Optional[asyncio.Task] = None
        self._file_mtimes: Dict[str, float] = {}
        logger.info(f"SkillHotReloader initialized with poll interval {poll_interval}s")

    async def start(self, directories: List[str]) -> None:
        """Start watching directories for changes."""
        if self._running:
            logger.warning("Hot-reloader is already running")
            return

        for dir_path in directories:
            path = Path(dir_path)
            if path.exists() and path.is_dir():
                self._scan_directory(path)

        self._running = True
        self._watch_task = asyncio.create_task(self._watch_loop())
        logger.info(f"Started watching {len(self._watched_paths)} skill files")

    async def stop(self) -> None:
        """Stop the hot-reloader."""
        self._running = False
        if self._watch_task:
            self._watch_task.cancel()
            try:
                await self._watch_task
            except asyncio.CancelledError:
                pass
        logger.info("Hot-reloader stopped")

    def _scan_directory(self, path: Path) -> None:
        """Scan a directory for skill files and record their mtimes."""
        for file_path in path.rglob("*"):
            if file_path.is_file() and file_path.suffix.lower() in SkillFileLoader.SUPPORTED_EXTENSIONS:
                try:
                    mtime = file_path.stat().st_mtime
                    self._file_mtimes[str(file_path)] = mtime
                except OSError:
                    continue

    async def _watch_loop(self) -> None:
        """Main watch loop that polls for file changes."""
        while self._running:
            try:
                await asyncio.sleep(self._poll_interval)
                await self._check_for_changes()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in watch loop: {e}")
                await asyncio.sleep(self._poll_interval * 2)

    async def _check_for_changes(self) -> None:
        """Check for file changes and reload modified skills."""
        for file_path, old_mtime in list(self._file_mtimes.items()):
            try:
                path = Path(file_path)
                if not path.exists():
                    logger.info(f"Skill file deleted: {file_path}")
                    del self._file_mtimes[file_path]
                    continue

                current_mtime = path.stat().st_mtime
                if current_mtime > old_mtime:
                    logger.info(f"Detected change in skill file: {file_path}")
                    self._file_mtimes[file_path] = current_mtime

                    skill = await self._loader.load_from_file(file_path)
                    if skill and self._on_change:
                        self._on_change(file_path, skill)

            except OSError as e:
                logger.error(f"Error checking file {file_path}: {e}")

    def add_watch(self, file_path: str) -> None:
        """Add a single file to watch."""
        path = Path(file_path)
        if path.exists():
            try:
                self._file_mtimes[str(path)] = path.stat().st_mtime
            except OSError:
                pass

    def remove_watch(self, file_path: str) -> None:
        """Remove a file from watching."""
        self._file_mtimes.pop(file_path, None)


# --- Skill Directory Scanner ---

class SkillDirectoryScanner:
    """Scan directories for skills and manage the scanning process."""

    DEFAULT_SKILL_DIRS = [
        ".claude/skills",
        ".agents/skills",
        ".codex/skills",
        ".opencode/skills",
        "skills",
    ]

    def __init__(self, base_paths: Optional[List[str]] = None):
        """Initialize the scanner."""
        self._base_paths = base_paths or []
        self._scanned_paths: Set[str] = set()

    def discover_skill_directories(self) -> List[str]:
        """Discover all skill directories from base paths."""
        directories = []

        for base_path in self._base_paths:
            base = Path(base_path)
            if not base.exists():
                continue

            for skill_dir_name in self.DEFAULT_SKILL_DIRS:
                skill_dir = base / skill_dir_name
                if skill_dir.exists() and skill_dir.is_dir():
                    directories.append(str(skill_dir))

        return directories

    async def scan_all(self, loader: SkillFileLoader) -> Dict[str, SkillDefinition]:
        """Scan all discovered directories and return loaded skills."""
        all_skills = {}
        directories = self.discover_skill_directories()

        for dir_path in directories:
            if dir_path in self._scanned_paths:
                continue

            skills = await loader.load_from_directory(dir_path)
            for skill in skills:
                all_skills[skill.skill_id] = skill

            self._scanned_paths.add(dir_path)
            logger.info(f"Scanned {dir_path}: found {len(skills)} skills")

        return all_skills

    def get_scanned_paths(self) -> Set[str]:
        """Get the set of already scanned paths."""
        return set(self._scanned_paths)

    def reset(self) -> None:
        """Reset the scanner state."""
        self._scanned_paths.clear()


# --- Skill Validator ---

class SkillValidator:
    """Validate skill definitions against a set of rules."""

    def __init__(self, strict: bool = False):
        """Initialize the validator."""
        self._strict = strict
        self._rules: List[Callable[[SkillDefinition], List[str]]] = [
            self._validate_metadata,
            self._validate_triggers,
            self._validate_instructions,
            self._validate_schemas,
            self._validate_version,
        ]

    def validate(self, skill: SkillDefinition) -> Tuple[bool, List[str]]:
        """Validate a skill definition against all rules."""
        all_errors = []
        for rule in self._rules:
            errors = rule(skill)
            all_errors.extend(errors)

        is_valid = len(all_errors) == 0
        return is_valid, all_errors

    def _validate_metadata(self, skill: SkillDefinition) -> List[str]:
        """Validate skill metadata."""
        errors = []
        if not skill.metadata.name:
            errors.append("Skill name is required")
        elif len(skill.metadata.name) < 2:
            errors.append("Skill name must be at least 2 characters")
        elif len(skill.metadata.name) > 100:
            errors.append("Skill name must be at most 100 characters")

        if not skill.metadata.description and self._strict:
            errors.append("Skill description is required in strict mode")

        if not skill.metadata.version:
            errors.append("Skill version is required")

        return errors

    def _validate_triggers(self, skill: SkillDefinition) -> List[str]:
        """Validate skill triggers."""
        errors = []
        if not skill.triggers and self._strict:
            errors.append("At least one trigger is required in strict mode")

        patterns_seen = set()
        for trigger in skill.triggers:
            if not trigger.pattern:
                errors.append(f"Trigger {trigger.trigger_id} has empty pattern")

            if trigger.pattern in patterns_seen:
                errors.append(f"Duplicate trigger pattern: {trigger.pattern}")
            patterns_seen.add(trigger.pattern)

            if trigger.trigger_type == TriggerType.REGEX:
                import re
                try:
                    re.compile(trigger.pattern)
                except re.error as e:
                    errors.append(f"Invalid regex in trigger: {e}")

        return errors

    def _validate_instructions(self, skill: SkillDefinition) -> List[str]:
        """Validate skill instructions."""
        errors = []
        if not skill.instructions and not skill.execute_fn:
            errors.append("Skill must have instructions or an execute function")
        elif skill.instructions and len(skill.instructions) < 10:
            if self._strict:
                errors.append("Instructions must be at least 10 characters in strict mode")
        return errors

    def _validate_schemas(self, skill: SkillDefinition) -> List[str]:
        """Validate input and output schemas."""
        errors = []
        field_names = set()

        for field in skill.input_schema.fields:
            if field.name in field_names:
                errors.append(f"Duplicate input field name: {field.name}")
            field_names.add(field.name)

        field_names.clear()
        for field in skill.output_schema.fields:
            if field.name in field_names:
                errors.append(f"Duplicate output field name: {field.name}")
            field_names.add(field.name)

        return errors

    def _validate_version(self, skill: SkillDefinition) -> List[str]:
        """Validate skill version format."""
        errors = []
        if skill.metadata.version:
            from .base import parse_version
            try:
                parse_version(skill.metadata.version)
            except ValueError:
                errors.append(f"Invalid version format: {skill.metadata.version}")
        return errors

    def add_rule(self, rule: Callable[[SkillDefinition], List[str]]) -> None:
        """Add a custom validation rule."""
        self._rules.append(rule)


# --- Module Exports ---

__all__ = [
    "MarkdownFrontmatter",
    "SkillMarkdownParser",
    "SkillFileLoader",
    "SkillHotReloader",
    "SkillDirectoryScanner",
    "SkillValidator",
]
