"""
Rule loading from YAML, JSON, and in-memory dictionaries.

Supports loading rule definitions from files and dicts, hot-reloading via
filesystem watchers, inheritance/composition of rule sets, and validation
of rule definitions on load.

Usage:
    loader = RuleLoader()
    rules = loader.load_from_file("rules.yaml")
    loader.enable_hot_reload("rules.yaml", callback=on_change)
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
    Type,
    Union,
)

from .engine import (
    AllowlistRule,
    ChainOperator,
    CustomRule,
    DenylistRule,
    MaxLengthRule,
    MinLengthRule,
    RegexMatchRule,
    Rule,
    RuleChain,
    RuleMetadata,
    RuleSeverity,
    RuleStatus,
    RuleType,
    TypeCheckRule,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Supported file types
# ---------------------------------------------------------------------------

SUPPORTED_EXTENSIONS = {".yaml", ".yml", ".json"}

# ---------------------------------------------------------------------------
# Validation errors
# ---------------------------------------------------------------------------


class RuleLoadError(Exception):
    """Raised when a rule definition cannot be loaded or validated."""

    def __init__(self, message: str, source: str = "", line: Optional[int] = None) -> None:
        self.source = source
        self.line = line
        detail = f"[{source}]" if source else ""
        if line is not None:
            detail += f" (line {line})"
        super().__init__(f"{detail} {message}".strip())


class RuleValidationError(RuleLoadError):
    """Raised when a rule definition fails schema validation."""
    pass


# ---------------------------------------------------------------------------
# Rule definition schema (dict-based)
# ---------------------------------------------------------------------------

REQUIRED_FIELDS = {"rule_id", "name", "rule_type"}

VALID_RULE_TYPES = {t.value for t in RuleType}
VALID_SEVERITIES = {s.value for s in RuleSeverity}
VALID_STATUSES = {s.value for s in RuleStatus}
VALID_CHAIN_OPERATORS = {c.value for c in ChainOperator}

RULE_TYPE_MAP: Dict[str, Type[Rule]] = {
    "max_length": MaxLengthRule,
    "min_length": MinLengthRule,
    "regex_match": RegexMatchRule,
    "type_check": TypeCheckRule,
    "allowlist": AllowlistRule,
    "denylist": DenylistRule,
}


def _validate_rule_dict(data: Dict[str, Any], source: str = "") -> List[str]:
    """Validate a rule dictionary, returning a list of error messages."""
    errors: List[str] = []

    for field_name in REQUIRED_FIELDS:
        if field_name not in data:
            errors.append(f"Missing required field '{field_name}'")

    if "rule_type" in data and data["rule_type"] not in VALID_RULE_TYPES:
        errors.append(f"Invalid rule_type '{data['rule_type']}'; valid: {VALID_RULE_TYPES}")

    if "severity" in data and data["severity"] not in VALID_SEVERITIES:
        errors.append(f"Invalid severity '{data['severity']}'; valid: {VALID_SEVERITIES}")

    if "status" in data and data["status"] not in VALID_STATUSES:
        errors.append(f"Invalid status '{data['status']}'; valid: {VALID_STATUSES}")

    kind = data.get("kind", "")
    if kind and kind not in RULE_TYPE_MAP and kind not in ("custom", "chain"):
        errors.append(f"Invalid kind '{kind}'; valid: {set(RULE_TYPE_MAP.keys()) | {'custom', 'chain'}}")

    if kind == "chain":
        if "operator" in data and data["operator"] not in VALID_CHAIN_OPERATORS:
            errors.append(f"Invalid chain operator '{data['operator']}'")
        if "rules" not in data:
            errors.append("Chain definition must include 'rules' list")

    return errors


# ---------------------------------------------------------------------------
# Rule dict → Rule object builder
# ---------------------------------------------------------------------------

def _build_type_value(type_name: str) -> Any:
    """Map a string type name to a Python type for TypeCheckRule."""
    mapping: Dict[str, Type] = {
        "str": str, "int": int, "float": float, "bool": bool,
        "list": list, "dict": dict, "set": set, "tuple": tuple,
    }
    return mapping.get(type_name, str)


def _build_rule_from_dict(data: Dict[str, Any], source: str = "") -> Rule:
    """Instantiate a Rule object from a validated dictionary."""
    kind = data.get("kind", "custom")
    rule_id = data["rule_id"]
    name = data.get("name", rule_id)
    rule_type = RuleType(data.get("rule_type", "constraint"))
    severity = RuleSeverity(data.get("severity", "error"))
    status = RuleStatus(data.get("status", "active"))
    enabled = data.get("enabled", True)

    meta = RuleMetadata(
        description=data.get("description", ""),
        author=data.get("author", ""),
        tags=set(data.get("tags", [])),
        version=data.get("version", 1),
        rationale=data.get("rationale", ""),
        references=data.get("references", []),
    )

    if kind == "max_length":
        return MaxLengthRule(
            rule_id=rule_id, name=name,
            field_name=data["field_name"],
            max_length=data["max_length"],
            severity=severity,
        )
    if kind == "min_length":
        return MinLengthRule(
            rule_id=rule_id, name=name,
            field_name=data["field_name"],
            min_length=data["min_length"],
            severity=severity,
        )
    if kind == "regex_match":
        return RegexMatchRule(
            rule_id=rule_id, name=name,
            field_name=data["field_name"],
            pattern=data["pattern"],
            severity=severity,
            negate=data.get("negate", False),
        )
    if kind == "type_check":
        return TypeCheckRule(
            rule_id=rule_id, name=name,
            field_name=data["field_name"],
            expected_type=_build_type_value(data.get("expected_type", "str")),
            severity=severity,
            nullable=data.get("nullable", False),
        )
    if kind == "allowlist":
        return AllowlistRule(
            rule_id=rule_id, name=name,
            field_name=data["field_name"],
            allowed=set(data.get("allowed", [])),
            severity=severity,
        )
    if kind == "denylist":
        return DenylistRule(
            rule_id=rule_id, name=name,
            field_name=data["field_name"],
            denied=set(data.get("denied", [])),
            severity=severity,
        )
    if kind == "custom":
        # For custom rules loaded from files, we store a lambda that checks
        # a condition expression. This is a simplified evaluator.
        condition = data.get("condition", "True")
        def _make_predicate(cond: str) -> Callable:
            def _pred(ctx):  # type: ignore[no-untyped-def]
                try:
                    result = eval(cond, {"__builtins__": {}}, {"ctx": ctx, "input": ctx.input_data, "output": ctx.output_data or {}})  # noqa: S307
                    return bool(result), [] if result else [f"Custom condition failed: {cond}"]
                except Exception as exc:
                    return False, [f"Custom condition error: {exc}"]
            return _pred
        return CustomRule(
            rule_id=rule_id, name=name,
            predicate=_make_predicate(condition),
            rule_type=rule_type,
            severity=severity,
        )

    # Fallback: generic CustomRule
    def _always_pass(ctx: EvaluationContext) -> Tuple[bool, List[str]]:
        return True, []

    from .engine import EvaluationContext
    return CustomRule(
        rule_id=rule_id, name=name,
        predicate=_always_pass,
        rule_type=rule_type,
        severity=severity,
    )


# ---------------------------------------------------------------------------
# Hot-reload watcher
# ---------------------------------------------------------------------------

@dataclass
class _WatchState:
    """Internal state for a hot-reload watcher."""
    path: Path
    last_mtime: float
    last_hash: str
    callback: Optional[Callable[[Path, List[Rule]], None]] = None
    poll_interval: float = 2.0
    active: bool = False
    thread: Optional[threading.Thread] = None
    stop_event: threading.Event = field(default_factory=threading.Event)


class RuleLoader:
    """Loads rule definitions from files, dicts, and directories."""

    def __init__(
        self,
        base_path: Optional[Union[str, Path]] = None,
        strict: bool = True,
        inherit_defaults: bool = True,
    ) -> None:
        self._base_path = Path(base_path) if base_path else Path.cwd()
        self._strict = strict
        self._inherit_defaults = inherit_defaults
        self._loaded_rules: Dict[str, Rule] = {}
        self._loaded_chains: Dict[str, RuleChain] = {}
        self._file_hashes: Dict[str, str] = {}
        self._watches: Dict[str, _WatchState] = {}
        self._defaults: Dict[str, Any] = {
            "rule_type": "constraint",
            "severity": "error",
            "status": "active",
            "enabled": True,
        }
        self._inheritance_map: Dict[str, List[str]] = {}
        logger.info("RuleLoader initialized (base_path=%s, strict=%s)", self._base_path, self._strict)

    # -- Default configuration -----------------------------------------------

    def set_defaults(self, defaults: Dict[str, Any]) -> None:
        """Override default values applied to every rule definition."""
        self._defaults.update(defaults)

    def get_defaults(self) -> Dict[str, Any]:
        return copy.deepcopy(self._defaults)

    # -- Loading from dict ---------------------------------------------------

    def load_from_dict(
        self,
        data: Dict[str, Any],
        source: str = "<dict>",
    ) -> List[Rule]:
        """Load rules from a dictionary definition."""
        definitions = data.get("rules", [])
        chain_defs = data.get("chains", [])
        inherit_from = data.get("inherit", [])

        # Resolve inheritance
        if inherit_from and self._inherit_defaults:
            definitions = self._resolve_inheritance(definitions, inherit_from)

        # Apply defaults
        for defn in definitions:
            for key, value in self._defaults.items():
                defn.setdefault(key, value)

        rules: List[Rule] = []
        errors: List[str] = []

        for idx, defn in enumerate(definitions):
            try:
                errs = _validate_rule_dict(defn, source)
                if errs:
                    for e in errs:
                        errors.append(f"Rule [{idx}] {defn.get('rule_id', '?')}: {e}")
                    continue
                rule = _build_rule_from_dict(defn, source)
                self._loaded_rules[rule.rule_id] = rule
                rules.append(rule)
            except Exception as exc:
                errors.append(f"Rule [{idx}] build failed: {exc}")

        # Load chains
        for chain_def in chain_defs:
            try:
                chain = self._build_chain_from_dict(chain_def, source)
                self._loaded_chains[chain.chain_id] = chain
            except Exception as exc:
                errors.append(f"Chain build failed: {exc}")

        if errors and self._strict:
            raise RuleLoadError(
                f"Loaded with {len(errors)} errors:\n" + "\n".join(errors),
                source=source,
            )
        elif errors:
            for e in errors:
                logger.warning("Rule load warning: %s", e)

        logger.info("Loaded %d rules, %d chains from %s", len(rules), len(chain_defs), source)
        return rules

    def _build_chain_from_dict(self, data: Dict[str, Any], source: str) -> RuleChain:
        """Build a RuleChain from a dictionary."""
        chain_id = data.get("chain_id", data.get("id", ""))
        operator = ChainOperator(data.get("operator", "and"))
        rule_ids = data.get("rules", [])
        rules = [self._loaded_rules[rid] for rid in rule_ids if rid in self._loaded_rules]

        if not rules and self._strict:
            raise RuleLoadError(f"Chain '{chain_id}' resolved to zero rules", source=source)

        return RuleChain(
            chain_id=chain_id,
            rules=rules,
            operator=operator,
            description=data.get("description", ""),
            stop_on_first_fail=data.get("stop_on_first_fail", False),
        )

    def _resolve_inheritance(
        self,
        definitions: List[Dict[str, Any]],
        inherit_from: List[str],
    ) -> List[Dict[str, Any]]:
        """Merge parent definitions with child overrides."""
        merged: List[Dict[str, Any]] = []
        parent_map: Dict[str, Dict[str, Any]] = {}
        for defn in definitions:
            pid = defn.get("inherits_from") or defn.get("parent")
            if pid:
                parent_map.setdefault(pid, defn)

        for defn in definitions:
            parent_id = defn.get("inherits_from") or defn.get("parent")
            if parent_id and parent_id in self._loaded_rules:
                parent_rule = self._loaded_rules[parent_id]
                base: Dict[str, Any] = {
                    "rule_id": parent_rule.rule_id,
                    "name": parent_rule.name,
                    "rule_type": parent_rule.rule_type.value,
                    "severity": parent_rule.severity.value,
                }
                base.update(defn)
                merged.append(base)
            else:
                merged.append(defn)
        return merged

    # -- Loading from file ---------------------------------------------------

    def load_from_file(self, file_path: Union[str, Path]) -> List[Rule]:
        """Load rules from a YAML or JSON file."""
        path = self._resolve_path(file_path)
        if not path.exists():
            raise RuleLoadError(f"File not found: {path}", source=str(path))

        ext = path.suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            raise RuleLoadError(
                f"Unsupported file extension '{ext}'; supported: {SUPPORTED_EXTENSIONS}",
                source=str(path),
            )

        content = path.read_text(encoding="utf-8")
        file_hash = hashlib.sha256(content.encode()).hexdigest()
        self._file_hashes[str(path)] = file_hash

        data = self._parse_content(content, ext, source=str(path))
        rules = self.load_from_dict(data, source=str(path))

        logger.info("Loaded %d rules from file %s", len(rules), path)
        return rules

    def load_from_string(self, content: str, format: str = "json") -> List[Rule]:
        """Load rules from a string in JSON or YAML format."""
        ext = f".{format.lower().lstrip('.')}"
        if ext not in SUPPORTED_EXTENSIONS:
            raise RuleLoadError(f"Unsupported format '{format}'")
        data = self._parse_content(content, ext, source="<string>")
        return self.load_from_dict(data, source="<string>")

    def load_from_directory(
        self,
        dir_path: Optional[Union[str, Path]] = None,
        recursive: bool = True,
        pattern: str = "*",
    ) -> List[Rule]:
        """Load all rule files from a directory."""
        directory = self._resolve_path(dir_path) if dir_path else self._base_path
        if not directory.is_dir():
            raise RuleLoadError(f"Not a directory: {directory}")

        all_rules: List[Rule] = []
        glob_pattern = f"**/{pattern}" if recursive else pattern

        for file_path in sorted(directory.glob(glob_pattern)):
            if file_path.suffix.lower() in SUPPORTED_EXTENSIONS:
                try:
                    rules = self.load_from_file(file_path)
                    all_rules.extend(rules)
                except RuleLoadError as exc:
                    if self._strict:
                        raise
                    logger.warning("Skipping %s: %s", file_path, exc)

        logger.info("Loaded %d total rules from directory %s", len(all_rules), directory)
        return all_rules

    # -- Parsing helpers -----------------------------------------------------

    def _parse_content(self, content: str, ext: str, source: str = "") -> Dict[str, Any]:
        """Parse file content into a dictionary."""
        try:
            if ext in (".json",):
                return json.loads(content)
            if ext in (".yaml", ".yml"):
                return self._parse_yaml(content, source)
        except json.JSONDecodeError as exc:
            raise RuleLoadError(f"Invalid JSON: {exc}", source=source) from exc
        except Exception as exc:
            raise RuleLoadError(f"Parse error: {exc}", source=source) from exc
        raise RuleLoadError(f"Unsupported extension {ext}", source=source)

    def _parse_yaml(self, content: str, source: str = "") -> Dict[str, Any]:
        """Minimal YAML parser (avoids PyYAML dependency for simple cases)."""
        try:
            import yaml
            return yaml.safe_load(content)  # type: ignore[no-any-return]
        except ImportError:
            logger.debug("PyYAML not available, using built-in YAML parser")
            return self._builtin_yaml_parse(content, source)

    def _builtin_yaml_parse(self, content: str, source: str = "") -> Dict[str, Any]:
        """Fallback YAML parser for simple key-value structures."""
        result: Dict[str, Any] = {}
        current_key = None
        current_list: Optional[List[Any]] = None

        for line_num, raw_line in enumerate(content.splitlines(), 1):
            line = raw_line.rstrip()
            if not line or line.strip().startswith("#"):
                continue

            indent = len(raw_line) - len(raw_line.lstrip())

            if indent == 0 and ":" in line:
                key, _, val = line.partition(":")
                key = key.strip()
                val = val.strip()
                if val:
                    result[key] = self._yaml_coerce(val)
                else:
                    current_key = key
                    current_list = None
                    result[key] = []
            elif indent > 0 and current_key is not None:
                stripped = line.strip()
                if stripped.startswith("- "):
                    item = stripped[2:].strip()
                    if current_list is None:
                        current_list = []
                        result[current_key] = current_list
                    if isinstance(current_list, list):
                        current_list.append(self._yaml_coerce(item))
                elif ":" in stripped:
                    k, _, v = stripped.partition(":")
                    if current_list is None:
                        if not isinstance(result.get(current_key), dict):
                            result[current_key] = {}
                        result[current_key][k.strip()] = self._yaml_coerce(v.strip())

        return result

    @staticmethod
    def _yaml_coerce(value: str) -> Any:
        """Coerce a YAML scalar string to Python type."""
        if value.lower() in ("true", "yes", "on"):
            return True
        if value.lower() in ("false", "no", "off"):
            return False
        if value.lower() in ("null", "~", "none"):
            return None
        try:
            return int(value)
        except ValueError:
            pass
        try:
            return float(value)
        except ValueError:
            pass
        if (value.startswith('"') and value.endswith('"')) or (value.startswith("'") and value.endswith("'")):
            return value[1:-1]
        return value

    # -- Path resolution -----------------------------------------------------

    def _resolve_path(self, file_path: Union[str, Path]) -> Path:
        path = Path(file_path)
        if not path.is_absolute():
            path = self._base_path / path
        return path.resolve()

    # -- Hot-reload ----------------------------------------------------------

    def enable_hot_reload(
        self,
        file_path: Union[str, Path],
        callback: Optional[Callable[[Path, List[Rule]], None]] = None,
        poll_interval: float = 2.0,
    ) -> None:
        """Start watching a file for changes and reload rules on modification."""
        path = self._resolve_path(file_path)
        if not path.exists():
            raise RuleLoadError(f"Cannot watch nonexistent file: {path}")

        if str(path) in self._watches:
            logger.warning("Already watching %s; ignoring duplicate", path)
            return

        state = _WatchState(
            path=path,
            last_mtime=path.stat().st_mtime,
            last_hash=self._file_hashes.get(str(path), ""),
            callback=callback,
            poll_interval=poll_interval,
            active=True,
        )

        thread = threading.Thread(
            target=self._watch_loop,
            args=(state,),
            daemon=True,
            name=f"rule-watcher-{path.name}",
        )
        state.thread = thread
        self._watches[str(path)] = state
        thread.start()
        logger.info("Hot-reload watching started for %s (interval=%.1fs)", path, poll_interval)

    def disable_hot_reload(self, file_path: Union[str, Path]) -> None:
        """Stop watching a file for changes."""
        path = str(self._resolve_path(file_path))
        state = self._watches.pop(path, None)
        if state:
            state.stop_event.set()
            state.active = False
            logger.info("Hot-reload watching stopped for %s", state.path)

    def disable_all_hot_reloads(self) -> None:
        for state in self._watches.values():
            state.stop_event.set()
            state.active = False
        self._watches.clear()

    def _watch_loop(self, state: _WatchState) -> None:
        """Background loop that polls a file for changes."""
        while state.active and not state.stop_event.is_set():
            state.stop_event.wait(timeout=state.poll_interval)
            if state.stop_event.is_set():
                break

            try:
                if not state.path.exists():
                    continue
                current_mtime = state.path.stat().st_mtime
                if current_mtime <= state.last_mtime:
                    continue

                content = state.path.read_text(encoding="utf-8")
                current_hash = hashlib.sha256(content.encode()).hexdigest()
                if current_hash == state.last_hash:
                    state.last_mtime = current_mtime
                    continue

                logger.info("Detected change in %s; reloading", state.path)
                state.last_mtime = current_mtime
                state.last_hash = current_hash

                ext = state.path.suffix.lower()
                data = self._parse_content(content, ext, source=str(state.path))

                # Remove old rules from this file
                old_ids = set(self._loaded_rules.keys())
                rules = self.load_from_dict(data, source=str(state.path))
                new_ids = {r.rule_id for r in rules}

                for rid in old_ids - new_ids:
                    self._loaded_rules.pop(rid, None)

                if state.callback:
                    state.callback(state.path, rules)

            except Exception as exc:
                logger.exception("Hot-reload error for %s: %s", state.path, exc)

    # -- Query / introspection -----------------------------------------------

    @property
    def loaded_rules(self) -> Dict[str, Rule]:
        return dict(self._loaded_rules)

    @property
    def loaded_chains(self) -> Dict[str, RuleChain]:
        return dict(self._loaded_chains)

    def get_loaded_rule(self, rule_id: str) -> Optional[Rule]:
        return self._loaded_rules.get(rule_id)

    def get_loaded_chain(self, chain_id: str) -> Optional[RuleChain]:
        return self._loaded_chains.get(chain_id)

    def clear(self) -> None:
        """Remove all loaded rules and chains."""
        self._loaded_rules.clear()
        self._loaded_chains.clear()
        self._file_hashes.clear()
        logger.debug("RuleLoader cleared")

    def rule_count(self) -> int:
        return len(self._loaded_rules)

    def chain_count(self) -> int:
        return len(self._loaded_chains)

    # -- Serialization -------------------------------------------------------

    def export_to_dict(self) -> Dict[str, Any]:
        """Serialize loaded rules and chains to a dictionary."""
        rules_list = []
        for rule in self._loaded_rules.values():
            entry: Dict[str, Any] = {
                "rule_id": rule.rule_id,
                "name": rule.name,
                "rule_type": rule.rule_type.value,
                "severity": rule.severity.value,
                "status": rule.status.value,
                "enabled": rule.enabled,
                "description": rule.metadata.description,
                "author": rule.metadata.author,
                "tags": list(rule.metadata.tags),
                "version": rule.metadata.version,
            }
            if isinstance(rule, MaxLengthRule):
                entry.update({"kind": "max_length", "field_name": rule.field_name, "max_length": rule.max_length})
            elif isinstance(rule, MinLengthRule):
                entry.update({"kind": "min_length", "field_name": rule.field_name, "min_length": rule.min_length})
            elif isinstance(rule, RegexMatchRule):
                entry.update({"kind": "regex_match", "field_name": rule.field_name, "pattern": rule.pattern_str})
            elif isinstance(rule, TypeCheckRule):
                entry.update({"kind": "type_check", "field_name": rule.field_name, "expected_type": rule.expected_type.__name__})
            elif isinstance(rule, AllowlistRule):
                entry.update({"kind": "allowlist", "field_name": rule.field_name, "allowed": list(rule.allowed)})
            elif isinstance(rule, DenylistRule):
                entry.update({"kind": "denylist", "field_name": rule.field_name, "denied": list(rule.denied)})
            rules_list.append(entry)

        chains_list = []
        for chain in self._loaded_chains.values():
            chains_list.append({
                "chain_id": chain.chain_id,
                "operator": chain.operator.value,
                "rules": [r.rule_id for r in chain.rules],
                "description": chain.description,
            })

        return {"rules": rules_list, "chains": chains_list}

    def export_to_json(self, indent: int = 2) -> str:
        return json.dumps(self.export_to_dict(), indent=indent, default=str)

    def save_rules(
        self,
        file_path: Union[str, Path],
        format: str = "json",
    ) -> Path:
        """Persist loaded rules to a file."""
        path = self._resolve_path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)

        data = self.export_to_dict()
        ext = f".{format.lower().lstrip('.')}"

        if ext == ".json":
            path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        elif ext in (".yaml", ".yml"):
            content = self._dict_to_yaml(data)
            path.write_text(content, encoding="utf-8")
        else:
            raise RuleLoadError(f"Unsupported export format: {format}")

        logger.info("Saved %d rules to %s", len(data.get("rules", [])), path)
        return path

    def _dict_to_yaml(self, data: Dict[str, Any], indent: int = 0) -> str:
        """Simple dict-to-YAML serializer."""
        lines: List[str] = []
        prefix = "  " * indent

        for key, value in data.items():
            if isinstance(value, dict):
                lines.append(f"{prefix}{key}:")
                lines.append(self._dict_to_yaml(value, indent + 1))
            elif isinstance(value, list):
                lines.append(f"{prefix}{key}:")
                for item in value:
                    if isinstance(item, dict):
                        first = True
                        for k, v in item.items():
                            if first:
                                lines.append(f"{prefix}  - {k}: {self._yaml_dump(v)}")
                                first = False
                            else:
                                lines.append(f"{prefix}    {k}: {self._yaml_dump(v)}")
                    else:
                        lines.append(f"{prefix}  - {self._yaml_dump(item)}")
            else:
                lines.append(f"{prefix}{key}: {self._yaml_dump(value)}")

        return "\n".join(lines)

    @staticmethod
    def _yaml_dump(value: Any) -> str:
        if isinstance(value, str):
            return f'"{value}"'
        if isinstance(value, bool):
            return "true" if value else "false"
        if value is None:
            return "null"
        return str(value)

    # -- Validation ----------------------------------------------------------

    def validate_file(self, file_path: Union[str, Path]) -> List[str]:
        """Validate a rule file without loading the rules."""
        path = self._resolve_path(file_path)
        if not path.exists():
            return [f"File not found: {path}"]

        ext = path.suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            return [f"Unsupported extension '{ext}'"]

        try:
            content = path.read_text(encoding="utf-8")
            data = self._parse_content(content, ext, source=str(path))
        except RuleLoadError as exc:
            return [str(exc)]

        errors: List[str] = []
        for idx, defn in enumerate(data.get("rules", [])):
            errs = _validate_rule_dict(defn, source=str(path))
            for e in errs:
                errors.append(f"Rule [{idx}]: {e}")

        return errors

    def validate_dict(self, data: Dict[str, Any]) -> List[str]:
        """Validate a rule definition dictionary."""
        errors: List[str] = []
        for idx, defn in enumerate(data.get("rules", [])):
            errs = _validate_rule_dict(defn)
            for e in errs:
                errors.append(f"Rule [{idx}]: {e}")
        return errors

    # -- Reload ---------------------------------------------------------------

    def reload_file(self, file_path: Union[str, Path]) -> List[Rule]:
        """Force-reload a file, replacing any previously loaded rules from it."""
        path = self._resolve_path(file_path)
        self.disable_hot_reload(path)

        # Remove old rules
        old_ids = set(self._loaded_rules.keys())
        rules = self.load_from_file(path)
        new_ids = {r.rule_id for r in rules}

        for rid in old_ids - new_ids:
            self._loaded_rules.pop(rid, None)

        logger.info("Reloaded %d rules from %s", len(rules), path)
        return rules
