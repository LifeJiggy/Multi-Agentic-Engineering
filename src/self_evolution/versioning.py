"""
Version management for self-evolution artefacts.

Tracks immutable versions of prompts, agents, rules, and other artefacts.
Supports diff, tagging, promotion between stages, and rollback.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class ArtifactKind(Enum):
    PROMPT = "prompt"
    AGENT = "agent"
    RULE = "rule"
    CONFIG = "config"
    CUSTOM = "custom"


class Stage(Enum):
    DRAFT = "draft"
    STAGING = "staging"
    PRODUCTION = "production"
    ARCHIVED = "archived"


class DiffKind(Enum):
    ADDED = "added"
    REMOVED = "removed"
    MODIFIED = "modified"
    UNCHANGED = "unchanged"


@dataclass
class ArtifactVersion:
    """Immutable snapshot of an artefact at a point in time."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    artifact_id: str = ""
    kind: ArtifactKind = ArtifactKind.CUSTOM
    version_number: int = 0
    content: Any = None
    content_hash: str = ""
    stage: Stage = Stage.DRAFT
    tags: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    author: str = ""
    commit_message: str = ""
    parent_version_id: Optional[str] = None

    def __post_init__(self) -> None:
        if not self.content_hash and self.content is not None:
            self.content_hash = self._hash_content(self.content)

    @staticmethod
    def _hash_content(content: Any) -> str:
        serialised = json.dumps(content, sort_keys=True, default=str)
        return hashlib.sha256(serialised.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "artifact_id": self.artifact_id,
            "kind": self.kind.value,
            "version_number": self.version_number,
            "content": self.content,
            "content_hash": self.content_hash,
            "stage": self.stage.value,
            "tags": list(self.tags),
            "metadata": dict(self.metadata),
            "created_at": self.created_at,
            "author": self.author,
            "commit_message": self.commit_message,
            "parent_version_id": self.parent_version_id,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ArtifactVersion":
        return cls(
            id=d.get("id", uuid.uuid4().hex[:12]),
            artifact_id=d.get("artifact_id", ""),
            kind=ArtifactKind(d.get("kind", "custom")),
            version_number=d.get("version_number", 0),
            content=d.get("content"),
            content_hash=d.get("content_hash", ""),
            stage=Stage(d.get("stage", "draft")),
            tags=d.get("tags", []),
            metadata=d.get("metadata", {}),
            created_at=d.get("created_at", 0.0),
            author=d.get("author", ""),
            commit_message=d.get("commit_message", ""),
            parent_version_id=d.get("parent_version_id"),
        )


@dataclass
class DiffEntry:
    """A single field-level diff between two versions."""

    field: str
    kind: DiffKind
    old_value: Any = None
    new_value: Any = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "field": self.field,
            "kind": self.kind.value,
            "old_value": self.old_value,
            "new_value": self.new_value,
        }


@dataclass
class DiffResult:
    """Full diff between two versions."""

    version_a_id: str
    version_b_id: str
    identical: bool = True
    entries: List[DiffEntry] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version_a_id": self.version_a_id,
            "version_b_id": self.version_b_id,
            "identical": self.identical,
            "entries": [e.to_dict() for e in self.entries],
        }

    def summary(self) -> str:
        if self.identical:
            return "No differences."
        parts: List[str] = []
        for e in self.entries:
            if e.kind == DiffKind.ADDED:
                parts.append(f"+ {e.field}: {e.new_value}")
            elif e.kind == DiffKind.REMOVED:
                parts.append(f"- {e.field}: {e.old_value}")
            elif e.kind == DiffKind.MODIFIED:
                parts.append(f"~ {e.field}: {e.old_value} -> {e.new_value}")
        return "\n".join(parts)


# ---------------------------------------------------------------------------
# ArtifactManager – core artefact + version storage
# ---------------------------------------------------------------------------

class ArtifactManager:
    """Manages artefact definitions and their version history."""

    def __init__(self, storage_path: Optional[str | Path] = None) -> None:
        self._versions: Dict[str, List[ArtifactVersion]] = defaultdict(list)
        self._current: Dict[str, ArtifactVersion] = {}
        self._stage_index: Dict[str, Dict[str, ArtifactVersion]] = defaultdict(dict)
        self._storage_path = Path(storage_path) if storage_path else None
        if self._storage_path:
            self._storage_path.parent.mkdir(parents=True, exist_ok=True)
            self._load()
        logger.info("ArtifactManager initialised")

    # -- version CRUD --

    def create_artifact(
        self,
        artifact_id: str,
        kind: ArtifactKind,
        content: Any,
        *,
        tags: Optional[List[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        author: str = "",
        commit_message: str = "",
    ) -> ArtifactVersion:
        version_num = len(self._versions[artifact_id]) + 1
        parent_id = None
        if self._current.get(artifact_id):
            parent_id = self._current[artifact_id].id

        ver = ArtifactVersion(
            artifact_id=artifact_id,
            kind=kind,
            version_number=version_num,
            content=copy.deepcopy(content),
            stage=Stage.DRAFT,
            tags=tags or [],
            metadata=metadata or {},
            author=author,
            commit_message=commit_message,
            parent_version_id=parent_id,
        )
        self._versions[artifact_id].append(ver)
        self._current[artifact_id] = ver
        self._stage_index[artifact_id][Stage.DRAFT.value] = ver
        logger.info(
            "Created v%d for artifact %s", version_num, artifact_id
        )
        return ver

    def update_artifact(
        self,
        artifact_id: str,
        content: Any,
        *,
        tags: Optional[List[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        author: str = "",
        commit_message: str = "",
    ) -> ArtifactVersion:
        current = self._current.get(artifact_id)
        parent_id = current.id if current else None
        version_num = (current.version_number + 1) if current else 1

        ver = ArtifactVersion(
            artifact_id=artifact_id,
            kind=current.kind if current else ArtifactKind.CUSTOM,
            version_number=version_num,
            content=copy.deepcopy(content),
            stage=Stage.DRAFT,
            tags=tags if tags is not None else (current.tags if current else []),
            metadata=metadata if metadata is not None else (current.metadata if current else {}),
            author=author or (current.author if current else ""),
            commit_message=commit_message,
            parent_version_id=parent_id,
        )
        self._versions[artifact_id].append(ver)
        self._current[artifact_id] = ver
        self._stage_index[artifact_id][Stage.DRAFT.value] = ver
        logger.info("Updated artifact %s to v%d", artifact_id, version_num)
        return ver

    def get_version(self, artifact_id: str, version_id: str) -> Optional[ArtifactVersion]:
        for v in self._versions.get(artifact_id, []):
            if v.id == version_id:
                return v
        return None

    def get_version_by_number(
        self, artifact_id: str, version_number: int
    ) -> Optional[ArtifactVersion]:
        versions = self._versions.get(artifact_id, [])
        if 0 < version_number <= len(versions):
            return versions[version_number - 1]
        return None

    def get_current(self, artifact_id: str) -> Optional[ArtifactVersion]:
        return self._current.get(artifact_id)

    def list_artifacts(
        self, *, kind: Optional[ArtifactKind] = None
    ) -> List[str]:
        ids = list(self._versions.keys())
        if kind:
            ids = [
                aid for aid in ids
                if self._versions[aid] and self._versions[aid][-1].kind == kind
            ]
        return sorted(ids)

    def list_versions(self, artifact_id: str) -> List[ArtifactVersion]:
        return list(self._versions.get(artifact_id, []))

    def version_count(self, artifact_id: str) -> int:
        return len(self._versions.get(artifact_id, []))

    # -- tagging --

    def add_tag(self, artifact_id: str, version_id: str, tag: str) -> bool:
        ver = self.get_version(artifact_id, version_id)
        if ver is None:
            return False
        if tag not in ver.tags:
            ver.tags.append(tag)
        return True

    def remove_tag(self, artifact_id: str, version_id: str, tag: str) -> bool:
        ver = self.get_version(artifact_id, version_id)
        if ver is None:
            return False
        ver.tags = [t for t in ver.tags if t != tag]
        return True

    def find_by_tag(self, tag: str) -> List[Tuple[str, ArtifactVersion]]:
        results: List[Tuple[str, ArtifactVersion]] = []
        for aid, versions in self._versions.items():
            for v in versions:
                if tag in v.tags:
                    results.append((aid, v))
        return results

    # -- promotion --

    def promote(
        self,
        artifact_id: str,
        version_id: str,
        target_stage: Stage,
    ) -> Optional[ArtifactVersion]:
        ver = self.get_version(artifact_id, version_id)
        if ver is None:
            logger.warning(
                "Cannot promote: version %s not found for %s",
                version_id, artifact_id,
            )
            return None

        valid_transitions = {
            Stage.DRAFT: {Stage.STAGING, Stage.ARCHIVED},
            Stage.STAGING: {Stage.PRODUCTION, Stage.ARCHIVED},
            Stage.PRODUCTION: {Stage.ARCHIVED},
            Stage.ARCHIVED: set(),
        }
        if target_stage not in valid_transitions.get(ver.stage, set()):
            logger.warning(
                "Invalid promotion %s -> %s for %s",
                ver.stage.value, target_stage.value, artifact_id,
            )
            return None

        ver.stage = target_stage
        self._stage_index[artifact_id][target_stage.value] = ver
        if target_stage != Stage.ARCHIVED:
            self._current[artifact_id] = ver

        logger.info(
            "Promoted %s v%d to %s",
            artifact_id, ver.version_number, target_stage.value,
        )
        return ver

    def get_by_stage(
        self, artifact_id: str, stage: Stage
    ) -> Optional[ArtifactVersion]:
        return self._stage_index.get(artifact_id, {}).get(stage.value)

    # -- rollback --

    def rollback(
        self, artifact_id: str, to_version_id: Optional[str] = None
    ) -> Optional[ArtifactVersion]:
        versions = self._versions.get(artifact_id, [])
        if not versions:
            return None

        if to_version_id:
            target = self.get_version(artifact_id, to_version_id)
            if target is None:
                return None
        else:
            if len(versions) < 2:
                return versions[0]
            target = versions[-2]

        new_ver = ArtifactVersion(
            artifact_id=artifact_id,
            kind=target.kind,
            version_number=len(versions) + 1,
            content=copy.deepcopy(target.content),
            stage=Stage.DRAFT,
            tags=list(target.tags),
            metadata={
                **target.metadata,
                "rollback_from": versions[-1].id,
                "rollback_to": target.id,
            },
            author=target.author,
            commit_message=f"Rollback to v{target.version_number}",
            parent_version_id=versions[-1].id,
        )
        self._versions[artifact_id].append(new_ver)
        self._current[artifact_id] = new_ver
        self._stage_index[artifact_id][Stage.DRAFT.value] = new_ver
        logger.info(
            "Rolled back %s to v%d (new v%d)",
            artifact_id, target.version_number, new_ver.version_number,
        )
        return new_ver

    # -- diff --

    def diff(
        self, artifact_id: str, version_a_id: str, version_b_id: str
    ) -> DiffResult:
        va = self.get_version(artifact_id, version_a_id)
        vb = self.get_version(artifact_id, version_b_id)
        if va is None or vb is None:
            return DiffResult(
                version_a_id=version_a_id,
                version_b_id=version_b_id,
                identical=False,
            )
        return self._diff_contents(va, vb)

    def diff_latest(self, artifact_id: str) -> Optional[DiffResult]:
        versions = self._versions.get(artifact_id, [])
        if len(versions) < 2:
            return None
        return self._diff_contents(versions[-2], versions[-1])

    @staticmethod
    def _diff_contents(va: ArtifactVersion, vb: ArtifactVersion) -> DiffResult:
        result = DiffResult(version_a_id=va.id, version_b_id=vb.id)
        all_keys = set()
        if isinstance(va.content, dict):
            all_keys |= set(va.content.keys())
        if isinstance(vb.content, dict):
            all_keys |= set(vb.content.keys())

        if not all_keys:
            if va.content != vb.content:
                result.identical = False
                result.entries.append(
                    DiffEntry(
                        field="<root>",
                        kind=DiffKind.MODIFIED,
                        old_value=va.content,
                        new_value=vb.content,
                    )
                )
            return result

        result.identical = True
        for key in sorted(all_keys):
            old = va.content.get(key) if isinstance(va.content, dict) else None
            new = vb.content.get(key) if isinstance(vb.content, dict) else None
            if key not in (va.content or {}):
                result.entries.append(
                    DiffEntry(field=key, kind=DiffKind.ADDED, new_value=new)
                )
                result.identical = False
            elif key not in (vb.content or {}):
                result.entries.append(
                    DiffEntry(field=key, kind=DiffKind.REMOVED, old_value=old)
                )
                result.identical = False
            elif old != new:
                result.entries.append(
                    DiffEntry(
                        field=key, kind=DiffKind.MODIFIED,
                        old_value=old, new_value=new,
                    )
                )
                result.identical = False
        return result

    # -- persistence --

    def _load(self) -> None:
        if self._storage_path is None or not self._storage_path.exists():
            return
        try:
            with open(self._storage_path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            for aid, vlist in raw.get("versions", {}).items():
                for vd in vlist:
                    ver = ArtifactVersion.from_dict(vd)
                    self._versions[aid].append(ver)
                if self._versions[aid]:
                    self._current[aid] = self._versions[aid][-1]
                    for v in self._versions[aid]:
                        self._stage_index[aid][v.stage.value] = v
            logger.info("Loaded version store from %s", self._storage_path)
        except Exception:
            logger.exception("Failed to load version store")

    def persist(self) -> None:
        if self._storage_path is None:
            return
        data: Dict[str, Any] = {"versions": {}}
        for aid, vlist in self._versions.items():
            data["versions"][aid] = [v.to_dict() for v in vlist]
        with open(self._storage_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
        logger.debug("Persisted version store")

    # -- deletion --

    def archive_version(self, artifact_id: str, version_id: str) -> bool:
        ver = self.get_version(artifact_id, version_id)
        if ver is None:
            return False
        ver.stage = Stage.ARCHIVED
        return True

    def remove_artifact(self, artifact_id: str) -> int:
        versions = self._versions.pop(artifact_id, [])
        self._current.pop(artifact_id, None)
        self._stage_index.pop(artifact_id, None)
        return len(versions)

    # -- statistics --

    def stats(self) -> Dict[str, Any]:
        total_artifacts = len(self._versions)
        total_versions = sum(len(v) for v in self._versions.values())
        stage_counts: Dict[str, int] = defaultdict(int)
        for aid_versions in self._versions.values():
            for v in aid_versions:
                stage_counts[v.stage.value] += 1
        return {
            "total_artifacts": total_artifacts,
            "total_versions": total_versions,
            "stage_distribution": dict(stage_counts),
        }


# ---------------------------------------------------------------------------
# ArtifactVersioner – high-level façade
# ---------------------------------------------------------------------------

class ArtifactVersioner:
    """
    High-level version management façade.

    Provides a simplified interface over ArtifactManager for
    common operations: save, restore, diff, promote, rollback.
    """

    def __init__(
        self,
        storage_path: Optional[str | Path] = None,
        on_version_created: Optional[Callable[[ArtifactVersion], None]] = None,
        on_promotion: Optional[Callable[[ArtifactVersion, Stage], None]] = None,
    ) -> None:
        self._manager = ArtifactManager(storage_path)
        self._on_version_created = on_version_created
        self._on_promotion = on_promotion
        logger.info("ArtifactVersioner initialised")

    # -- convenience save --

    def save_prompt(
        self,
        prompt_id: str,
        content: Any,
        *,
        author: str = "",
        message: str = "",
        tags: Optional[List[str]] = None,
    ) -> ArtifactVersion:
        existing = self._manager.get_current(prompt_id)
        if existing and existing.kind == ArtifactKind.PROMPT:
            ver = self._manager.update_artifact(
                prompt_id, content,
                author=author, commit_message=message, tags=tags,
            )
        else:
            ver = self._manager.create_artifact(
                prompt_id, ArtifactKind.PROMPT, content,
                author=author, commit_message=message, tags=tags,
            )
        if self._on_version_created:
            try:
                self._on_version_created(ver)
            except Exception:
                logger.exception("on_version_created callback error")
        return ver

    def save_agent(
        self,
        agent_id: str,
        content: Any,
        *,
        author: str = "",
        message: str = "",
        tags: Optional[List[str]] = None,
    ) -> ArtifactVersion:
        existing = self._manager.get_current(agent_id)
        if existing and existing.kind == ArtifactKind.AGENT:
            ver = self._manager.update_artifact(
                agent_id, content,
                author=author, commit_message=message, tags=tags,
            )
        else:
            ver = self._manager.create_artifact(
                agent_id, ArtifactKind.AGENT, content,
                author=author, commit_message=message, tags=tags,
            )
        if self._on_version_created:
            try:
                self._on_version_created(ver)
            except Exception:
                logger.exception("on_version_created callback error")
        return ver

    def save_rule(
        self,
        rule_id: str,
        content: Any,
        *,
        author: str = "",
        message: str = "",
        tags: Optional[List[str]] = None,
    ) -> ArtifactVersion:
        existing = self._manager.get_current(rule_id)
        if existing and existing.kind == ArtifactKind.RULE:
            ver = self._manager.update_artifact(
                rule_id, content,
                author=author, commit_message=message, tags=tags,
            )
        else:
            ver = self._manager.create_artifact(
                rule_id, ArtifactKind.RULE, content,
                author=author, commit_message=message, tags=tags,
            )
        if self._on_version_created:
            try:
                self._on_version_created(ver)
            except Exception:
                logger.exception("on_version_created callback error")
        return ver

    def save_any(
        self,
        artifact_id: str,
        kind: ArtifactKind,
        content: Any,
        **kwargs: Any,
    ) -> ArtifactVersion:
        existing = self._manager.get_current(artifact_id)
        if existing:
            ver = self._manager.update_artifact(
                artifact_id, content, **kwargs
            )
        else:
            ver = self._manager.create_artifact(
                artifact_id, kind, content, **kwargs
            )
        if self._on_version_created:
            try:
                self._on_version_created(ver)
            except Exception:
                logger.exception("on_version_created callback error")
        return ver

    # -- retrieval --

    def get(self, artifact_id: str) -> Optional[ArtifactVersion]:
        return self._manager.get_current(artifact_id)

    def get_version(self, artifact_id: str, version_id: str) -> Optional[ArtifactVersion]:
        return self._manager.get_version(artifact_id, version_id)

    def get_by_number(
        self, artifact_id: str, version_number: int
    ) -> Optional[ArtifactVersion]:
        return self._manager.get_version_by_number(artifact_id, version_number)

    def list_artifacts(self, **kwargs: Any) -> List[str]:
        return self._manager.list_artifacts(**kwargs)

    def history(self, artifact_id: str) -> List[ArtifactVersion]:
        return self._manager.list_versions(artifact_id)

    def content_at(
        self, artifact_id: str, version_id: str
    ) -> Optional[Any]:
        ver = self._manager.get_version(artifact_id, version_id)
        return ver.content if ver else None

    # -- diff --

    def diff(
        self, artifact_id: str, version_a: str, version_b: str
    ) -> DiffResult:
        return self._manager.diff(artifact_id, version_a, version_b)

    def diff_latest(self, artifact_id: str) -> Optional[DiffResult]:
        return self._manager.diff_latest(artifact_id)

    def diff_by_number(
        self, artifact_id: str, number_a: int, number_b: int
    ) -> Optional[DiffResult]:
        va = self._manager.get_version_by_number(artifact_id, number_a)
        vb = self._manager.get_version_by_number(artifact_id, number_b)
        if va is None or vb is None:
            return None
        return self._manager._diff_contents(va, vb)

    # -- promotion --

    def promote(
        self, artifact_id: str, version_id: str, target_stage: Stage
    ) -> Optional[ArtifactVersion]:
        ver = self._manager.promote(artifact_id, version_id, target_stage)
        if ver and self._on_promotion:
            try:
                self._on_promotion(ver, target_stage)
            except Exception:
                logger.exception("on_promotion callback error")
        return ver

    def promote_to_staging(
        self, artifact_id: str, version_id: str
    ) -> Optional[ArtifactVersion]:
        return self.promote(artifact_id, version_id, Stage.STAGING)

    def promote_to_production(
        self, artifact_id: str, version_id: str
    ) -> Optional[ArtifactVersion]:
        return self.promote(artifact_id, version_id, Stage.PRODUCTION)

    def get_production(self, artifact_id: str) -> Optional[ArtifactVersion]:
        return self._manager.get_by_stage(artifact_id, Stage.PRODUCTION)

    def get_staging(self, artifact_id: str) -> Optional[ArtifactVersion]:
        return self._manager.get_by_stage(artifact_id, Stage.STAGING)

    # -- rollback --

    def rollback(
        self, artifact_id: str, to_version_id: Optional[str] = None
    ) -> Optional[ArtifactVersion]:
        return self._manager.rollback(artifact_id, to_version_id)

    # -- tagging --

    def tag(
        self, artifact_id: str, version_id: str, tag: str
    ) -> bool:
        return self._manager.add_tag(artifact_id, version_id, tag)

    def untag(
        self, artifact_id: str, version_id: str, tag: str
    ) -> bool:
        return self._manager.remove_tag(artifact_id, version_id, tag)

    def find_by_tag(self, tag: str) -> List[Tuple[str, ArtifactVersion]]:
        return self._manager.find_by_tag(tag)

    # -- persistence --

    def persist(self) -> None:
        self._manager.persist()

    def stats(self) -> Dict[str, Any]:
        return self._manager.stats()
