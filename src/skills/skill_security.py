"""
Skill Security — Permission checking, sandbox execution, and audit logging.

Provides SkillSecurity for controlling what skills can do, restricting
capabilities, sandboxing execution, and maintaining audit trails.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)


class Permission(Enum):
    """Capabilities that can be granted to skills."""

    READ = "read"
    WRITE = "write"
    EDIT = "edit"
    BASH = "bash"
    NETWORK = "network"
    FILESYSTEM = "filesystem"
    EXECUTE = "execute"
    ADMIN = "admin"
    MEMORY = "memory"
    SKILL_INSTALL = "skill_install"


class AccessLevel(Enum):
    """Access levels for permission checks."""

    ALLOW = "allow"
    DENY = "deny"
    ASK = "ask"


class AuditAction(Enum):
    """Actions recorded in the audit log."""

    PERMISSION_CHECK = "permission_check"
    PERMISSION_GRANTED = "permission_granted"
    PERMISSION_DENIED = "permission_denied"
    EXECUTION_START = "execution_start"
    EXECUTION_END = "execution_end"
    EXECUTION_ERROR = "execution_error"
    SANDBOX_VIOLATION = "sandbox_violation"
    CAPABILITY_REQUEST = "capability_request"
    SKILL_LOADED = "skill_loaded"
    SECURITY_EVENT = "security_event"


@dataclass
class AuditEntry:
    """A single audit log entry."""

    entry_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    timestamp: float = field(default_factory=time.time)
    action: AuditAction = AuditAction.SECURITY_EVENT
    skill_id: str = ""
    permission: Optional[Permission] = None
    access_level: AccessLevel = AccessLevel.ALLOW
    details: str = ""
    context: dict = field(default_factory=dict)
    session_id: str = ""
    allowed: bool = True


@dataclass
class PermissionRule:
    """A rule that grants or denies a permission."""

    permission: Permission = Permission.READ
    level: AccessLevel = AccessLevel.ALLOW
    conditions: dict = field(default_factory=dict)
    priority: int = 0
    description: str = ""


@dataclass
class CapabilitySet:
    """Set of capabilities allowed for a skill execution."""

    permissions: set[Permission] = field(default_factory=set)
    max_file_size: int = 10 * 1024 * 1024  # 10MB
    max_execution_time: float = 30.0  # seconds
    allowed_paths: list[str] = field(default_factory=list)
    blocked_paths: list[str] = field(default_factory=list)
    allowed_domains: list[str] = field(default_factory=list)
    blocked_domains: list[str] = field(default_factory=list)
    max_output_size: int = 1024 * 1024  # 1MB

    def has(self, permission: Permission) -> bool:
        """Check if a permission is in this set."""
        return permission in self.permissions

    def grant(self, permission: Permission) -> None:
        """Grant a permission."""
        self.permissions.add(permission)

    def revoke(self, permission: Permission) -> None:
        """Revoke a permission."""
        self.permissions.discard(permission)


@dataclass
class SecurityPolicy:
    """Security policy applied to skill execution."""

    name: str = "default"
    capabilities: CapabilitySet = field(default_factory=CapabilitySet)
    rules: list[PermissionRule] = field(default_factory=list)
    sandbox_enabled: bool = True
    audit_enabled: bool = True
    max_concurrent_executions: int = 5
    cooldown_seconds: float = 0.0
    description: str = ""


@dataclass
class SandboxConfig:
    """Configuration for sandboxed execution."""

    enabled: bool = True
    timeout: float = 30.0
    max_memory: int = 256 * 1024 * 1024  # 256MB
    max_cpu_time: float = 10.0
    restricted_imports: list[str] = field(default_factory=list)
    allowed_imports: Optional[list[str]] = None
    network_allowed: bool = False
    filesystem_roots: list[str] = field(default_factory=list)


class SkillSecurity:
    """Manage skill permissions, sandboxing, and audit logging."""

    def __init__(
        self,
        policy: Optional[SecurityPolicy] = None,
        audit_path: Optional[Path] = None,
    ) -> None:
        """Initialize security manager.

        Args:
            policy: Security policy to enforce. Uses default if None.
            audit_path: Path to persist audit logs.
        """
        self._policy = policy or SecurityPolicy()
        self._audit_path = audit_path
        self._audit_log: list[AuditEntry] = []
        self._skill_permissions: dict[str, CapabilitySet] = {}
        self._denied_permissions: dict[str, set[Permission]] = defaultdict(set)
        self._execution_counts: dict[str, int] = defaultdict(int)
        self._last_execution: dict[str, float] = {}
        self._max_audit_entries = 50000
        self._sandbox_config = SandboxConfig()
        logger.info(
            "SkillSecurity initialized (policy=%s, sandbox=%s)",
            self._policy.name,
            self._policy.sandbox_enabled,
        )

    def check_permission(
        self,
        skill_id: str,
        permission: Permission,
        context: Optional[dict] = None,
    ) -> AccessLevel:
        """Check if a skill has a specific permission.

        Args:
            skill_id: The skill requesting permission.
            permission: The permission being checked.
            context: Additional context for the check.

        Returns:
            AccessLevel indicating if the permission is allowed, denied, or
            needs user confirmation.
        """
        ctx = context or {}

        for rule in sorted(
            self._policy.rules, key=lambda r: r.priority, reverse=True
        ):
            if rule.permission == permission:
                if self._rule_matches(rule, skill_id, ctx):
                    level = rule.level
                    self._audit(
                        AuditAction.PERMISSION_CHECK,
                        skill_id,
                        permission,
                        level,
                        f"Rule matched: {rule.description}",
                    )
                    return level

        if skill_id in self._denied_permissions:
            if permission in self._denied_permissions[skill_id]:
                self._audit(
                    AuditAction.PERMISSION_DENIED,
                    skill_id,
                    permission,
                    AccessLevel.DENY,
                    "Skill-specific denial",
                )
                return AccessLevel.DENY

        caps = self._skill_permissions.get(
            skill_id, self._policy.capabilities
        )
        if caps.has(permission):
            self._audit(
                AuditAction.PERMISSION_GRANTED,
                skill_id,
                permission,
                AccessLevel.ALLOW,
                "Capability set allows",
            )
            return AccessLevel.ALLOW

        if permission in self._policy.capabilities.permissions:
            self._audit(
                AuditAction.PERMISSION_GRANTED,
                skill_id,
                permission,
                AccessLevel.ALLOW,
                "Policy allows",
            )
            return AccessLevel.ALLOW

        self._audit(
            AuditAction.PERMISSION_DENIED,
            skill_id,
            permission,
            AccessLevel.DENY,
            "No matching rule or capability",
        )
        return AccessLevel.DENY

    def check_all_permissions(
        self,
        skill_id: str,
        permissions: list[Permission],
        context: Optional[dict] = None,
    ) -> dict[Permission, AccessLevel]:
        """Check multiple permissions at once."""
        return {
            p: self.check_permission(skill_id, p, context) for p in permissions
        }

    def set_skill_permissions(
        self,
        skill_id: str,
        permissions: set[Permission],
    ) -> None:
        """Set specific permissions for a skill.

        Args:
            skill_id: The skill to configure.
            permissions: Set of permissions to grant.
        """
        caps = CapabilitySet(permissions=permissions)
        self._skill_permissions[skill_id] = caps
        logger.info(
            "Set permissions for %s: %s",
            skill_id,
            [p.value for p in permissions],
        )

    def deny_skill_permission(
        self, skill_id: str, permission: Permission
    ) -> None:
        """Explicitly deny a permission for a skill."""
        self._denied_permissions[skill_id].add(permission)
        logger.info(
            "Denied %s for %s", permission.value, skill_id
        )

    def get_skill_permissions(self, skill_id: str) -> CapabilitySet:
        """Get the capability set for a skill."""
        return self._skill_permissions.get(
            skill_id, self._policy.capabilities
        )

    def set_policy(self, policy: SecurityPolicy) -> None:
        """Replace the current security policy."""
        self._policy = policy
        logger.info("Security policy changed to: %s", policy.name)

    def get_policy(self) -> SecurityPolicy:
        """Get the current security policy."""
        return self._policy

    def validate_sandbox(
        self,
        skill_id: str,
        operation: str,
        target: str,
        context: Optional[dict] = None,
    ) -> bool:
        """Validate an operation within sandbox constraints.

        Args:
            skill_id: The skill performing the operation.
            operation: Type of operation (read, write, execute, network).
            target: Target resource (path, URL, command).
            context: Additional context.

        Returns:
            True if the operation is allowed within sandbox.
        """
        ctx = context or {}

        if not self._policy.sandbox_enabled:
            return True

        config = self._sandbox_config

        if operation in ("read", "write", "edit", "execute"):
            if config.filesystem_roots:
                allowed = any(
                    target.startswith(root)
                    for root in config.filesystem_roots
                )
                if not allowed:
                    self._audit(
                        AuditAction.SANDBOX_VIOLATION,
                        skill_id,
                        None,
                        AccessLevel.DENY,
                        f"Filesystem access outside roots: {target}",
                    )
                    return False

            for blocked in config.restricted_imports:
                if blocked in target:
                    self._audit(
                        AuditAction.SANDBOX_VIOLATION,
                        skill_id,
                        None,
                        AccessLevel.DENY,
                        f"Restricted import: {target}",
                    )
                    return False

        if operation == "network":
            if not config.network_allowed:
                self._audit(
                    AuditAction.SANDBOX_VIOLATION,
                    skill_id,
                    None,
                    AccessLevel.DENY,
                    f"Network access denied: {target}",
                )
                return False

            if self._policy.capabilities.blocked_domains:
                for domain in self._policy.capabilities.blocked_domains:
                    if domain in target:
                        self._audit(
                            AuditAction.SANDBOX_VIOLATION,
                            skill_id,
                            None,
                            AccessLevel.DENY,
                            f"Blocked domain: {target}",
                        )
                        return False

        return True

    def check_rate_limit(
        self,
        skill_id: str,
        max_per_minute: int = 60,
    ) -> bool:
        """Check if a skill has exceeded its rate limit.

        Args:
            skill_id: The skill to check.
            max_per_minute: Maximum operations per minute.

        Returns:
            True if within limits, False if rate limited.
        """
        now = time.time()
        self._execution_counts[skill_id] = self._execution_counts.get(
            skill_id, 0
        ) + 1

        last = self._last_execution.get(skill_id, 0)
        if now - last > 60:
            self._execution_counts[skill_id] = 1
            self._last_execution[skill_id] = now
            return True

        self._last_execution[skill_id] = now
        count = self._execution_counts[skill_id]
        if count > max_per_minute:
            self._audit(
                AuditAction.SECURITY_EVENT,
                skill_id,
                None,
                AccessLevel.DENY,
                f"Rate limit exceeded: {count}/{max_per_minute} per minute",
            )
            return False

        return True

    def check_cooldown(self, skill_id: str) -> bool:
        """Check if a skill is in cooldown period."""
        if self._policy.cooldown_seconds <= 0:
            return True
        last = self._last_execution.get(skill_id, 0)
        elapsed = time.time() - last
        return elapsed >= self._policy.cooldown_seconds

    def create_sandbox_context(
        self,
        skill_id: str,
        context: Optional[dict] = None,
    ) -> dict[str, Any]:
        """Create a sandboxed execution context.

        Args:
            skill_id: The skill to sandbox.
            context: Base context to extend.

        Returns:
            Sandbox context with restricted capabilities.
        """
        ctx = dict(context or {})
        caps = self.get_skill_permissions(skill_id)

        ctx["_sandbox"] = {
            "enabled": self._policy.sandbox_enabled,
            "timeout": self._sandbox_config.timeout,
            "max_memory": self._sandbox_config.max_memory,
            "network_allowed": self._sandbox_config.network_allowed,
            "allowed_paths": caps.allowed_paths,
            "blocked_paths": caps.blocked_paths,
            "max_output_size": caps.max_output_size,
        }
        ctx["_permissions"] = [p.value for p in caps.permissions]
        ctx["_skill_id"] = skill_id

        return ctx

    def audit(
        self,
        action: AuditAction,
        skill_id: str,
        details: str = "",
        context: Optional[dict] = None,
    ) -> AuditEntry:
        """Record an explicit audit entry."""
        entry = AuditEntry(
            action=action,
            skill_id=skill_id,
            details=details,
            context=context or {},
        )
        self._audit_log.append(entry)
        self._trim_audit_log()
        return entry

    def get_audit_log(
        self,
        skill_id: Optional[str] = None,
        action: Optional[AuditAction] = None,
        limit: int = 100,
    ) -> list[AuditEntry]:
        """Query the audit log.

        Args:
            skill_id: Filter by skill.
            action: Filter by action type.
            limit: Maximum entries to return.

        Returns:
            Matching audit entries, most recent first.
        """
        entries = self._audit_log
        if skill_id:
            entries = [e for e in entries if e.skill_id == skill_id]
        if action:
            entries = [e for e in entries if e.action == action]
        return entries[-limit:][::-1]

    def get_audit_summary(self) -> dict[str, Any]:
        """Get a summary of audit activity."""
        action_counts: dict[str, int] = defaultdict(int)
        skill_counts: dict[str, int] = defaultdict(int)
        denied_count = 0

        for entry in self._audit_log:
            action_counts[entry.action.value] += 1
            if entry.skill_id:
                skill_counts[entry.skill_id] += 1
            if not entry.allowed:
                denied_count += 1

        return {
            "total_entries": len(self._audit_log),
            "by_action": dict(action_counts),
            "by_skill": dict(skill_counts),
            "denied_count": denied_count,
            "allowed_count": len(self._audit_log) - denied_count,
        }

    def export_audit_log(self) -> str:
        """Export the audit log as JSON."""
        entries = [
            {
                "entry_id": e.entry_id,
                "timestamp": e.timestamp,
                "action": e.action.value,
                "skill_id": e.skill_id,
                "permission": e.permission.value if e.permission else None,
                "access_level": e.access_level.value,
                "details": e.details,
                "context": e.context,
                "allowed": e.allowed,
            }
            for e in self._audit_log
        ]
        return json.dumps(entries, indent=2, default=str)

    def save_audit_log(self) -> None:
        """Persist audit log to storage path."""
        if not self._audit_path:
            return
        try:
            self._audit_path.parent.mkdir(parents=True, exist_ok=True)
            self._audit_path.write_text(
                self.export_audit_log(), encoding="utf-8"
            )
            logger.info("Audit log saved to %s", self._audit_path)
        except OSError as exc:
            logger.error("Failed to save audit log: %s", exc)

    def load_audit_log(self) -> bool:
        """Load audit log from storage path."""
        if not self._audit_path or not self._audit_path.exists():
            return False
        try:
            raw = self._audit_path.read_text(encoding="utf-8")
            entries = json.loads(raw)
            for edata in entries:
                perm = None
                if edata.get("permission"):
                    try:
                        perm = Permission(edata["permission"])
                    except ValueError:
                        pass
                entry = AuditEntry(
                    entry_id=edata.get("entry_id", ""),
                    timestamp=edata.get("timestamp", 0),
                    action=AuditAction(edata.get("action", "security_event")),
                    skill_id=edata.get("skill_id", ""),
                    permission=perm,
                    access_level=AccessLevel(
                        edata.get("access_level", "allow")
                    ),
                    details=edata.get("details", ""),
                    context=edata.get("context", {}),
                    allowed=edata.get("allowed", True),
                )
                self._audit_log.append(entry)
            logger.info("Audit log loaded from %s", self._audit_path)
            return True
        except (json.JSONDecodeError, OSError) as exc:
            logger.error("Failed to load audit log: %s", exc)
            return False

    def reset(self) -> None:
        """Clear all security state."""
        self._audit_log.clear()
        self._skill_permissions.clear()
        self._denied_permissions.clear()
        self._execution_counts.clear()
        self._last_execution.clear()
        logger.info("Security state reset")

    def _audit(
        self,
        action: AuditAction,
        skill_id: str,
        permission: Optional[Permission],
        access_level: AccessLevel,
        details: str,
    ) -> None:
        """Internal method to record an audit entry."""
        if not self._policy.audit_enabled:
            return

        entry = AuditEntry(
            action=action,
            skill_id=skill_id,
            permission=permission,
            access_level=access_level,
            details=details,
            allowed=access_level != AccessLevel.DENY,
        )
        self._audit_log.append(entry)
        self._trim_audit_log()

    def _rule_matches(
        self,
        rule: PermissionRule,
        skill_id: str,
        context: dict,
    ) -> bool:
        """Check if a permission rule matches the given context."""
        conditions = rule.conditions
        if not conditions:
            return True

        if "skill_id" in conditions:
            if conditions["skill_id"] != skill_id:
                return False

        for key, value in conditions.items():
            if key == "skill_id":
                continue
            if context.get(key) != value:
                return False

        return True

    def _trim_audit_log(self) -> None:
        """Trim audit log to maximum size."""
        if len(self._audit_log) > self._max_audit_entries:
            excess = len(self._audit_log) - self._max_audit_entries
            del self._audit_log[:excess]
