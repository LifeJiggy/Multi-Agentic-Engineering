"""
Skill Versioning — Version management, compatibility, and migration.

Provides SkillVersioner for semantic version tracking, backward compatibility
checking, version migration, and skill evolution across releases.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

SEMVER_PATTERN = re.compile(
    r"^(\d+)\.(\d+)\.(\d+)(?:-([\w.]+))?(?:\+([\w.]+))?$"
)


class CompatibilityLevel(Enum):
    """Level of compatibility between versions."""

    FULL = "full"
    PARTIAL = "partial"
    BREAKING = "breaking"
    UNKNOWN = "unknown"


class MigrationStatus(Enum):
    """Status of a version migration."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class SemVer:
    """Semantic version representation."""

    major: int = 0
    minor: int = 0
    patch: int = 0
    pre_release: str = ""
    build_meta: str = ""

    @classmethod
    def parse(cls, version_str: str) -> SemVer:
        """Parse a semver string into a SemVer object."""
        match = SEMVER_PATTERN.match(version_str.strip())
        if not match:
            parts = version_str.strip().split(".")
            try:
                nums = [int(p) for p in parts[:3]]
            except ValueError:
                return cls()
            return cls(
                major=nums[0] if len(nums) > 0 else 0,
                minor=nums[1] if len(nums) > 1 else 0,
                patch=nums[2] if len(nums) > 2 else 0,
            )
        return cls(
            major=int(match.group(1)),
            minor=int(match.group(2)),
            patch=int(match.group(3)),
            pre_release=match.group(4) or "",
            build_meta=match.group(5) or "",
        )

    def __str__(self) -> str:
        version = f"{self.major}.{self.minor}.{self.patch}"
        if self.pre_release:
            version += f"-{self.pre_release}"
        if self.build_meta:
            version += f"+{self.build_meta}"
        return version

    def __gt__(self, other: SemVer) -> bool:
        return self._cmp_tuple() > other._cmp_tuple()

    def __lt__(self, other: SemVer) -> bool:
        return self._cmp_tuple() < other._cmp_tuple()

    def __ge__(self, other: SemVer) -> bool:
        return self._cmp_tuple() >= other._cmp_tuple()

    def __le__(self, other: SemVer) -> bool:
        return self._cmp_tuple() <= other._cmp_tuple()

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SemVer):
            return NotImplemented
        return self._cmp_tuple() == other._cmp_tuple()

    def _cmp_tuple(self) -> tuple:
        pre = tuple(self.pre_release.split(".")) if self.pre_release else ()
        return (self.major, self.minor, self.patch, pre)

    @property
    def is_prerelease(self) -> bool:
        """True if this is a pre-release version."""
        return bool(self.pre_release)

    def bump_major(self) -> SemVer:
        """Return a new SemVer with major version bumped."""
        return SemVer(major=self.major + 1, minor=0, patch=0)

    def bump_minor(self) -> SemVer:
        """Return a new SemVer with minor version bumped."""
        return SemVer(major=self.major, minor=self.minor + 1, patch=0)

    def bump_patch(self) -> SemVer:
        """Return a new SemVer with patch version bumped."""
        return SemVer(
            major=self.major,
            minor=self.minor,
            patch=self.patch + 1,
        )


@dataclass
class VersionRange:
    """A range of compatible versions."""

    min_version: SemVer = field(default_factory=SemVer)
    max_version: Optional[SemVer] = None
    include_prerelease: bool = False

    def contains(self, version: SemVer) -> bool:
        """Check if a version falls within this range."""
        if not self.include_prerelease and version.is_prerelease:
            return False
        if version < self.min_version:
            return False
        if self.max_version and version > self.max_version:
            return False
        return True

    @classmethod
    def from_spec(cls, spec: str) -> VersionRange:
        """Parse a version range spec like '>=1.0.0 <2.0.0'."""
        parts = spec.strip().split()
        min_ver = SemVer()
        max_ver: Optional[SemVer] = None

        for part in parts:
            if part.startswith(">="):
                min_ver = SemVer.parse(part[2:])
            elif part.startswith(">"):
                min_ver = SemVer.parse(part[1:])
                min_ver = min_ver.bump_patch()
            elif part.startswith("<="):
                max_ver = SemVer.parse(part[2:])
            elif part.startswith("<"):
                ver = SemVer.parse(part[1:])
                max_ver = SemVer(
                    major=ver.major,
                    minor=ver.minor,
                    patch=max(ver.patch - 1, 0),
                )
            elif part.startswith("^"):
                ver = SemVer.parse(part[1:])
                min_ver = ver
                max_ver = SemVer(major=ver.major + 1)
            elif part.startswith("~"):
                ver = SemVer.parse(part[1:])
                min_ver = ver
                max_ver = SemVer(
                    major=ver.major,
                    minor=ver.minor + 1,
                )
            else:
                ver = SemVer.parse(part)
                min_ver = ver
                max_ver = ver

        return cls(min_version=min_ver, max_version=max_ver)


@dataclass
class VersionRecord:
    """Record of a specific skill version."""

    version: SemVer = field(default_factory=SemVer)
    skill_id: str = ""
    released_at: float = field(default_factory=time.time)
    checksum: str = ""
    changelog: str = ""
    compatible_with: list[str] = field(default_factory=list)
    dependencies: dict[str, str] = field(default_factory=dict)
    metadata: dict = field(default_factory=dict)


@dataclass
class MigrationStep:
    """A single step in a version migration."""

    from_version: SemVer = field(default_factory=SemVer)
    to_version: SemVer = field(default_factory=SemVer)
    description: str = ""
    action: str = ""  # "rename_field", "transform", "delete", "custom"
    config: dict = field(default_factory=dict)
    status: MigrationStatus = MigrationStatus.PENDING
    error: Optional[str] = None


@dataclass
class MigrationPlan:
    """A complete migration plan between two versions."""

    skill_id: str = ""
    from_version: SemVer = field(default_factory=SemVer)
    to_version: SemVer = field(default_factory=SemVer)
    steps: list[MigrationStep] = field(default_factory=list)
    auto_migrate: bool = True
    status: MigrationStatus = MigrationStatus.PENDING


class SkillVersioner:
    """Manage skill versions, compatibility, and migrations."""

    def __init__(self, storage_path: Optional[Path] = None) -> None:
        """Initialize version manager.

        Args:
            storage_path: Path to persist version data.
        """
        self._storage_path = storage_path
        self._version_history: dict[str, list[VersionRecord]] = {}
        self._migration_plans: dict[str, MigrationPlan] = {}
        self._migration_hooks: dict[str, Callable] = {}
        self._compatibility_cache: dict[str, CompatibilityLevel] = {}
        logger.info("SkillVersioner initialized")

    def register_version(
        self,
        skill_id: str,
        version: str,
        checksum: str = "",
        changelog: str = "",
        compatible_with: Optional[list[str]] = None,
        dependencies: Optional[dict[str, str]] = None,
        metadata: Optional[dict] = None,
    ) -> VersionRecord:
        """Register a new version for a skill.

        Args:
            skill_id: Unique skill identifier.
            version: Semver version string.
            checksum: Content checksum for integrity.
            changelog: Description of changes.
            compatible_with: List of version ranges this is compatible with.
            dependencies: Required dependencies and their version ranges.
            metadata: Additional version metadata.

        Returns:
            The created VersionRecord.
        """
        semver = SemVer.parse(version)
        record = VersionRecord(
            version=semver,
            skill_id=skill_id,
            checksum=checksum,
            changelog=changelog,
            compatible_with=compatible_with or [],
            dependencies=dependencies or {},
            metadata=metadata or {},
        )

        if skill_id not in self._version_history:
            self._version_history[skill_id] = []
        self._version_history[skill_id].append(record)

        self._compatibility_cache.clear()
        logger.info(
            "Registered version %s for skill %s", version, skill_id
        )
        return record

    def get_versions(self, skill_id: str) -> list[VersionRecord]:
        """Get all registered versions for a skill."""
        return list(self._version_history.get(skill_id, []))

    def get_latest_version(self, skill_id: str) -> Optional[VersionRecord]:
        """Get the latest version record for a skill."""
        versions = self._version_history.get(skill_id, [])
        if not versions:
            return None
        return max(versions, key=lambda v: v.version)

    def get_version(
        self, skill_id: str, version: str
    ) -> Optional[VersionRecord]:
        """Get a specific version record."""
        semver = SemVer.parse(version)
        for record in self._version_history.get(skill_id, []):
            if record.version == semver:
                return record
        return None

    def check_compatibility(
        self,
        skill_id: str,
        from_version: str,
        to_version: str,
    ) -> CompatibilityLevel:
        """Check compatibility between two versions.

        Args:
            skill_id: The skill to check.
            from_version: Current version.
            to_version: Target version.

        Returns:
            CompatibilityLevel indicating the level of compatibility.
        """
        cache_key = f"{skill_id}:{from_version}:{to_version}"
        if cache_key in self._compatibility_cache:
            return self._compatibility_cache[cache_key]

        from_ver = SemVer.parse(from_version)
        to_ver = SemVer.parse(to_version)

        if from_ver == to_ver:
            level = CompatibilityLevel.FULL
        elif from_ver.major == to_ver.major:
            level = CompatibilityLevel.FULL
        elif from_ver.major == 0 or to_ver.major == 0:
            level = CompatibilityLevel.BREAKING
        elif from_ver.major == to_ver.major:
            level = CompatibilityLevel.PARTIAL
        else:
            level = CompatibilityLevel.BREAKING

        from_record = self.get_version(skill_id, from_version)
        to_record = self.get_version(skill_id, to_version)

        if from_record and to_record:
            if to_version in from_record.compatible_with:
                level = CompatibilityLevel.FULL
            for compat_range in from_record.compatible_with:
                vr = VersionRange.from_spec(compat_range)
                if vr.contains(to_ver):
                    level = CompatibilityLevel.FULL
                    break

        self._compatibility_cache[cache_key] = level
        logger.debug(
            "Compatibility %s %s -> %s: %s",
            skill_id,
            from_version,
            to_version,
            level.value,
        )
        return level

    def check_dependencies(
        self,
        skill_id: str,
        version: str,
        installed: dict[str, str],
    ) -> list[str]:
        """Check if all dependencies are satisfied.

        Args:
            skill_id: The skill to check.
            version: The version to check.
            installed: Map of dependency names to installed versions.

        Returns:
            List of unmet dependency descriptions.
        """
        record = self.get_version(skill_id, version)
        if not record:
            return [f"Version {version} not found for {skill_id}"]

        unmet: list[str] = []
        for dep_name, dep_range_str in record.dependencies.items():
            installed_ver = installed.get(dep_name)
            if not installed_ver:
                unmet.append(f"Missing dependency: {dep_name} {dep_range_str}")
                continue

            dep_ver = SemVer.parse(installed_ver)
            vr = VersionRange.from_spec(dep_range_str)
            if not vr.contains(dep_ver):
                unmet.append(
                    f"{dep_name}: need {dep_range_str}, "
                    f"have {installed_ver}"
                )

        return unmet

    def create_migration_plan(
        self,
        skill_id: str,
        from_version: str,
        to_version: str,
        steps: Optional[list[dict]] = None,
    ) -> MigrationPlan:
        """Create a migration plan between versions.

        Args:
            skill_id: The skill to migrate.
            from_version: Current version.
            to_version: Target version.
            steps: Optional explicit migration steps.

        Returns:
            MigrationPlan with ordered steps.
        """
        from_ver = SemVer.parse(from_version)
        to_ver = SemVer.parse(to_version)

        plan = MigrationPlan(
            skill_id=skill_id,
            from_version=from_ver,
            to_version=to_ver,
        )

        if steps:
            for step_data in steps:
                plan.steps.append(
                    MigrationStep(
                        from_version=from_ver,
                        to_version=to_ver,
                        description=step_data.get("description", ""),
                        action=step_data.get("action", "custom"),
                        config=step_data.get("config", {}),
                    )
                )
        else:
            plan.steps = self._auto_generate_steps(
                skill_id, from_ver, to_ver
            )

        self._migration_plans[f"{skill_id}:{from_version}"] = plan
        logger.info(
            "Created migration plan: %s %s -> %s (%d steps)",
            skill_id,
            from_version,
            to_version,
            len(plan.steps),
        )
        return plan

    def execute_migration(
        self,
        plan: MigrationPlan,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute a migration plan on skill data.

        Args:
            plan: The migration plan to execute.
            data: The skill data to migrate.

        Returns:
            Migrated data.
        """
        plan.status = MigrationStatus.IN_PROGRESS
        migrated = dict(data)

        for step in plan.steps:
            step.status = MigrationStatus.IN_PROGRESS
            try:
                migrated = self._execute_step(step, migrated)
                step.status = MigrationStatus.COMPLETED
            except Exception as exc:
                step.status = MigrationStatus.FAILED
                step.error = str(exc)
                plan.status = MigrationStatus.FAILED
                logger.error(
                    "Migration step failed: %s -> %s: %s",
                    step.from_version,
                    step.to_version,
                    exc,
                )
                return data

        plan.status = MigrationStatus.COMPLETED
        logger.info(
            "Migration completed: %s %s -> %s",
            plan.skill_id,
            plan.from_version,
            plan.to_version,
        )
        return migrated

    def register_migration_hook(
        self,
        skill_id: str,
        hook: Callable[[dict, MigrationStep], dict],
    ) -> None:
        """Register a custom migration hook for a skill.

        Args:
            skill_id: The skill this hook applies to.
            hook: Callable that takes (data, step) and returns migrated data.
        """
        self._migration_hooks[skill_id] = hook
        logger.debug("Registered migration hook for %s", skill_id)

    def get_migration_status(
        self, skill_id: str, from_version: str
    ) -> Optional[MigrationPlan]:
        """Get the status of a migration plan."""
        return self._migration_plans.get(f"{skill_id}:{from_version}")

    def suggest_next_version(
        self,
        skill_id: str,
        change_type: str = "patch",
    ) -> str:
        """Suggest the next version based on the latest and change type.

        Args:
            skill_id: The skill to version.
            change_type: One of 'major', 'minor', 'patch'.

        Returns:
            Suggested version string.
        """
        latest = self.get_latest_version(skill_id)
        if not latest:
            return "1.0.0"

        if change_type == "major":
            return str(latest.version.bump_major())
        elif change_type == "minor":
            return str(latest.version.bump_minor())
        else:
            return str(latest.version.bump_patch())

    def get_version_timeline(self, skill_id: str) -> list[dict]:
        """Get a timeline of versions for a skill.

        Returns:
            List of version entries sorted chronologically.
        """
        versions = self.get_versions(skill_id)
        versions.sort(key=lambda v: v.released_at)
        return [
            {
                "version": str(v.version),
                "released_at": v.released_at,
                "changelog": v.changelog,
                "checksum": v.checksum,
                "dependencies": v.dependencies,
            }
            for v in versions
        ]

    def export_version_data(self) -> str:
        """Export all version data as JSON."""
        data = {}
        for skill_id, records in self._version_history.items():
            data[skill_id] = [
                {
                    "version": str(r.version),
                    "released_at": r.released_at,
                    "checksum": r.checksum,
                    "changelog": r.changelog,
                    "compatible_with": r.compatible_with,
                    "dependencies": r.dependencies,
                    "metadata": r.metadata,
                }
                for r in records
            ]
        return json.dumps(data, indent=2, default=str)

    def save(self) -> None:
        """Persist version data to storage path."""
        if not self._storage_path:
            return
        try:
            self._storage_path.parent.mkdir(parents=True, exist_ok=True)
            self._storage_path.write_text(
                self.export_version_data(), encoding="utf-8"
            )
            logger.info("Version data saved to %s", self._storage_path)
        except OSError as exc:
            logger.error("Failed to save version data: %s", exc)

    def load(self) -> bool:
        """Load version data from storage path."""
        if not self._storage_path or not self._storage_path.exists():
            return False
        try:
            raw = self._storage_path.read_text(encoding="utf-8")
            data = json.loads(raw)
            for skill_id, records in data.items():
                self._version_history[skill_id] = []
                for rdata in records:
                    record = VersionRecord(
                        version=SemVer.parse(rdata["version"]),
                        skill_id=skill_id,
                        released_at=rdata.get("released_at", 0),
                        checksum=rdata.get("checksum", ""),
                        changelog=rdata.get("changelog", ""),
                        compatible_with=rdata.get("compatible_with", []),
                        dependencies=rdata.get("dependencies", {}),
                        metadata=rdata.get("metadata", {}),
                    )
                    self._version_history[skill_id].append(record)
            logger.info("Version data loaded from %s", self._storage_path)
            return True
        except (json.JSONDecodeError, OSError) as exc:
            logger.error("Failed to load version data: %s", exc)
            return False

    def _auto_generate_steps(
        self,
        skill_id: str,
        from_ver: SemVer,
        to_ver: SemVer,
    ) -> list[MigrationStep]:
        """Auto-generate migration steps based on version difference."""
        steps: list[MigrationStep] = []

        if from_ver.major != to_ver.major:
            steps.append(
                MigrationStep(
                    from_version=from_ver,
                    to_version=to_ver,
                    description="Major version change — review all breaking changes",
                    action="custom",
                    config={"breaking": True},
                )
            )
        if from_ver.minor != to_ver.minor:
            steps.append(
                MigrationStep(
                    from_version=from_ver,
                    to_version=to_ver,
                    description="Minor version change — new features added",
                    action="transform",
                    config={"update_metadata": True},
                )
            )
        if from_ver.patch != to_ver.patch:
            steps.append(
                MigrationStep(
                    from_version=from_ver,
                    to_version=to_ver,
                    description="Patch version change — bug fixes",
                    action="rename_field",
                    config={"field": "version", "new_value": str(to_ver)},
                )
            )

        return steps

    def _execute_step(
        self, step: MigrationStep, data: dict[str, Any]
    ) -> dict[str, Any]:
        """Execute a single migration step."""
        skill_id = ""
        for sid in self._version_history:
            for record in self._version_history[sid]:
                if record.version == step.from_version:
                    skill_id = sid
                    break

        if skill_id in self._migration_hooks:
            return self._migration_hooks[skill_id](data, step)

        if step.action == "rename_field":
            field_name = step.config.get("field", "")
            new_value = step.config.get("new_value", "")
            if field_name in data:
                data[field_name] = new_value
        elif step.action == "transform":
            if step.config.get("update_metadata"):
                data["version"] = str(step.to_version)
        elif step.action == "delete":
            field_name = step.config.get("field", "")
            data.pop(field_name, None)
        elif step.action == "custom":
            pass

        return data
