"""Configuration management for the Multi-Agent Engineering System.

Handles loading, validation, merging, and hot-reloading of configuration from
YAML files, environment variables, and programmatic overrides. Supports
hierarchical config with environment-specific overrides.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field, fields
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Type, TypeVar, Union, cast

logger = logging.getLogger(__name__)

T = TypeVar("T")

_ENV_PATTERN = re.compile(r"\$\{(\w+)(?::([^}]*))?\}")


class ConfigFormat(Enum):
    YAML = "yaml"
    JSON = "json"
    TOML = "toml"
    ENV = "env"


@dataclass
class ConfigSource:
    path: str
    format: ConfigFormat
    priority: int = 0
    watch: bool = False
    last_loaded: Optional[datetime] = None
    checksum: Optional[str] = None


@dataclass
class ConfigValidation:
    field_path: str
    rule: str
    message: str
    severity: str = "error"


@dataclass
class ConfigSchema:
    required_fields: Set[str] = field(default_factory=set)
    optional_fields: Set[str] = field(default_factory=set)
    nested_schemas: Dict[str, "ConfigSchema"] = field(default_factory=dict)
    validators: Dict[str, Callable[[Any], bool]] = field(default_factory=dict)
    defaults: Dict[str, Any] = field(default_factory=dict)


class ConfigError(Exception):
    def __init__(self, message: str, errors: Optional[List[ConfigValidation]] = None):
        super().__init__(message)
        self.errors = errors or []


class ConfigNotFoundError(ConfigError):
    pass


class ConfigValidationError(ConfigError):
    pass


class ConfigReloadError(ConfigError):
    pass


def _expand_env_vars(value: Any) -> Any:
    if isinstance(value, str):
        def _replace(match: re.Match) -> str:
            var_name = match.group(1)
            default = match.group(2)
            return os.environ.get(var_name, default if default is not None else "")
        return _ENV_PATTERN.sub(_replace, value)
    elif isinstance(value, dict):
        return {k: _expand_env_vars(v) for k, v in value.items()}
    elif isinstance(value, list):
        return [_expand_env_vars(item) for item in value]
    return value


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _compute_checksum(data: Dict[str, Any]) -> str:
    import hashlib
    content = json.dumps(data, sort_keys=True, default=str)
    return hashlib.sha256(content.encode()).hexdigest()[:16]


def _parse_yaml(content: str) -> Dict[str, Any]:
    try:
        import yaml
        return yaml.safe_load(content) or {}
    except ImportError:
        raise ConfigError("PyYAML is required for YAML config. Install with: pip install pyyaml")


def _parse_json(content: str) -> Dict[str, Any]:
    return json.loads(content)


def _parse_env(content: str) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip("\"'")
            if value.lower() in ("true", "yes", "1"):
                result[key] = True
            elif value.lower() in ("false", "no", "0"):
                result[key] = False
            else:
                try:
                    result[key] = int(value)
                except ValueError:
                    try:
                        result[key] = float(value)
                    except ValueError:
                        result[key] = value
    return result


def _parse_toml(content: str) -> Dict[str, Any]:
    try:
        import tomllib
        return tomllib.loads(content)
    except ImportError:
        try:
            import tomli
            return tomli.loads(content)
        except ImportError:
            raise ConfigError("tomli/tomllib is required for TOML config")


class ConfigWatcher:
    def __init__(self, interval_seconds: float = 5.0):
        self._interval = interval_seconds
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._callbacks: List[Callable[[str, Dict[str, Any]], None]] = []
        self._file_mtimes: Dict[str, float] = {}
        self._lock = threading.Lock()

    def watch(self, path: str, callback: Callable[[str, Dict[str, Any]], None]) -> None:
        with self._lock:
            self._callbacks.append(callback)
            try:
                self._file_mtimes[path] = os.path.getmtime(path)
            except OSError:
                pass

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=self._interval * 2)

    def _run(self) -> None:
        while self._running:
            time.sleep(self._interval)
            with self._lock:
                for path in list(self._file_mtimes.keys()):
                    try:
                        current_mtime = os.path.getmtime(path)
                        if current_mtime > self._file_mtimes[path]:
                            self._file_mtimes[path] = current_mtime
                            logger.info("Config file changed: %s", path)
                            for callback in self._callbacks:
                                try:
                                    callback(path, {})
                                except Exception as e:
                                    logger.error("Config watch callback error: %s", e)
                    except OSError:
                        pass


class ConfigManager:
    def __init__(
        self,
        base_dir: Optional[str] = None,
        environment: Optional[str] = None,
        auto_expand_env: bool = True,
    ):
        self._base_dir = Path(base_dir or os.getcwd())
        self._environment = environment or os.environ.get("APP_ENV", "development")
        self._auto_expand_env = auto_expand_env
        self._sources: List[ConfigSource] = []
        self._data: Dict[str, Any] = {}
        self._overrides: Dict[str, Any] = {}
        self._env_overrides: Dict[str, Any] = {}
        self._schemas: Dict[str, ConfigSchema] = {}
        self._watcher = ConfigWatcher()
        self._callbacks: List[Callable[[Dict[str, Any]], None]] = []
        self._lock = threading.RLock()
        self._loaded = False
        self._load_history: List[Dict[str, Any]] = []

    @property
    def environment(self) -> str:
        return self._environment

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    def add_source(
        self,
        path: str,
        format: Optional[ConfigFormat] = None,
        priority: int = 0,
        watch: bool = False,
    ) -> None:
        if format is None:
            ext = Path(path).suffix.lower()
            format_map = {
                ".yaml": ConfigFormat.YAML,
                ".yml": ConfigFormat.YAML,
                ".json": ConfigFormat.JSON,
                ".toml": ConfigFormat.TOML,
                ".env": ConfigFormat.ENV,
            }
            format = format_map.get(ext, ConfigFormat.YAML)
        source = ConfigSource(path=path, format=format, priority=priority, watch=watch)
        with self._lock:
            self._sources.append(source)
            self._sources.sort(key=lambda s: s.priority)
        if watch:
            self._watcher.watch(path, self._on_file_changed)

    def add_env_source(self, prefix: str = "MAE_") -> None:
        env_data: Dict[str, Any] = {}
        for key, value in os.environ.items():
            if key.startswith(prefix):
                config_key = key[len(prefix):].lower().replace("__", ".")
                parts = config_key.split(".")
                current = env_data
                for part in parts[:-1]:
                    current = current.setdefault(part, {})
                current[parts[-1]] = value
        with self._lock:
            self._env_overrides = _expand_env_vars(env_data)

    def set_override(self, key: str, value: Any) -> None:
        with self._lock:
            parts = key.split(".")
            current = self._overrides
            for part in parts[:-1]:
                current = current.setdefault(part, {})
            current[parts[-1]] = value
            self._loaded = False

    def set_overrides(self, data: Dict[str, Any]) -> None:
        with self._lock:
            self._overrides = _deep_merge(self._overrides, data)
            self._loaded = False

    def register_schema(self, name: str, schema: ConfigSchema) -> None:
        self._schemas[name] = schema

    def on_change(self, callback: Callable[[Dict[str, Any]], None]) -> None:
        self._callbacks.append(callback)

    def load(self) -> Dict[str, Any]:
        with self._lock:
            merged: Dict[str, Any] = {}
            for source in self._sources:
                try:
                    source_data = self._load_source(source)
                    merged = _deep_merge(merged, source_data)
                    source.last_loaded = datetime.utcnow()
                    source.checksum = _compute_checksum(source_data)
                    logger.debug("Loaded config from %s", source.path)
                except Exception as e:
                    logger.warning("Failed to load config from %s: %s", source.path, e)
            if self._auto_expand_env:
                merged = _expand_env_vars(merged)
            merged = _deep_merge(merged, self._env_overrides)
            merged = _deep_merge(merged, self._overrides)
            self._data = merged
            self._loaded = True
            self._load_history.append({
                "timestamp": datetime.utcnow().isoformat(),
                "sources": len(self._sources),
                "checksum": _compute_checksum(merged),
            })
            return copy.deepcopy(merged)

    def get(
        self,
        key: str,
        default: Any = None,
        required: bool = False,
    ) -> Any:
        if not self._loaded:
            self.load()
        parts = key.split(".")
        current = self._data
        for part in parts:
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                if required:
                    raise ConfigNotFoundError(f"Required config key not found: {key}")
                return default
        return copy.deepcopy(current)

    def get_typed(self, key: str, expected_type: Type[T], default: Optional[T] = None) -> T:
        value = self.get(key, default=default)
        if value is not None and not isinstance(value, expected_type):
            raise ConfigValidationError(
                f"Config key '{key}' expected {expected_type.__name__}, "
                f"got {type(value).__name__}"
            )
        return cast(T, value)

    def get_section(self, section: str) -> Dict[str, Any]:
        return self.get(section, default={})

    def has(self, key: str) -> bool:
        try:
            self.get(key)
            return True
        except ConfigNotFoundError:
            return False

    def keys(self) -> List[str]:
        if not self._loaded:
            self.load()
        return self._flatten_keys(self._data)

    def _flatten_keys(self, data: Dict[str, Any], prefix: str = "") -> List[str]:
        keys = []
        for key, value in data.items():
            full_key = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                keys.extend(self._flatten_keys(value, full_key))
            else:
                keys.append(full_key)
        return keys

    def validate(self, schema_name: Optional[str] = None) -> List[ConfigValidation]:
        if not self._loaded:
            self.load()
        errors: List[ConfigValidation] = []
        schemas = (
            [self._schemas[schema_name]]
            if schema_name and schema_name in self._schemas
            else self._schemas.values()
        )
        for schema in schemas:
            errors.extend(self._validate_schema(schema, self._data))
        return errors

    def _validate_schema(
        self, schema: ConfigSchema, data: Dict[str, Any], prefix: str = ""
    ) -> List[ConfigValidation]:
        errors = []
        for field_name in schema.required_fields:
            if field_name not in data:
                errors.append(ConfigValidation(
                    field_path=f"{prefix}.{field_name}" if prefix else field_name,
                    rule="required",
                    message=f"Required field '{field_name}' is missing",
                ))
        for field_name, validator in schema.validators.items():
            if field_name in data:
                try:
                    if not validator(data[field_name]):
                        errors.append(ConfigValidation(
                            field_path=f"{prefix}.{field_name}" if prefix else field_name,
                            rule="validator",
                            message=f"Validation failed for '{field_name}'",
                        ))
                except Exception as e:
                    errors.append(ConfigValidation(
                        field_path=f"{prefix}.{field_name}" if prefix else field_name,
                        rule="validator",
                        message=f"Validator error for '{field_name}': {e}",
                    ))
        for nested_name, nested_schema in schema.nested_schemas.items():
            if nested_name in data and isinstance(data[nested_name], dict):
                nested_prefix = f"{prefix}.{nested_name}" if prefix else nested_name
                errors.extend(self._validate_schema(nested_schema, data[nested_name], nested_prefix))
        return errors

    def export(self, format: ConfigFormat = ConfigFormat.YAML) -> str:
        if not self._loaded:
            self.load()
        if format == ConfigFormat.JSON:
            return json.dumps(self._data, indent=2, default=str)
        elif format == ConfigFormat.YAML:
            try:
                import yaml
                return yaml.dump(self._data, default_flow_style=False, sort_keys=False)
            except ImportError:
                raise ConfigError("PyYAML required for YAML export")
        elif format == ConfigFormat.ENV:
            flat = self._flatten_keys(self._data)
            lines = []
            for key in flat:
                value = self.get(key)
                if isinstance(value, bool):
                    lines.append(f"{key.upper()}={'true' if value else 'false'}")
                elif isinstance(value, (int, float)):
                    lines.append(f"{key.upper()}={value}")
                else:
                    lines.append(f"{key.upper()}=\"{value}\"")
            return "\n".join(lines)
        elif format == ConfigFormat.TOML:
            return json.dumps(self._data, indent=2, default=str)
        raise ConfigError(f"Unsupported export format: {format}")

    def snapshot(self) -> Dict[str, Any]:
        if not self._loaded:
            self.load()
        return {
            "environment": self._environment,
            "checksum": _compute_checksum(self._data),
            "sources": [
                {
                    "path": s.path,
                    "format": s.format.value,
                    "priority": s.priority,
                    "last_loaded": s.last_loaded.isoformat() if s.last_loaded else None,
                    "checksum": s.checksum,
                }
                for s in self._sources
            ],
            "load_history": self._load_history,
            "key_count": len(self.keys()),
        }

    def _load_source(self, source: ConfigSource) -> Dict[str, Any]:
        path = self._resolve_path(source.path)
        if not path.exists():
            logger.warning("Config source not found: %s", path)
            return {}
        content = path.read_text(encoding="utf-8")
        if source.format == ConfigFormat.YAML:
            return _parse_yaml(content)
        elif source.format == ConfigFormat.JSON:
            return _parse_json(content)
        elif source.format == ConfigFormat.ENV:
            return _parse_env(content)
        elif source.format == ConfigFormat.TOML:
            return _parse_toml(content)
        raise ConfigError(f"Unsupported config format: {source.format}")

    def _resolve_path(self, path: str) -> Path:
        p = Path(path)
        if not p.is_absolute():
            p = self._base_dir / p
        env_path = p.parent / f"{p.stem}.{self._environment}{p.suffix}"
        if env_path.exists():
            return env_path
        return p

    def _on_file_changed(self, path: str, data: Dict[str, Any]) -> None:
        try:
            with self._lock:
                old_data = copy.deepcopy(self._data)
            self.load()
            with self._lock:
                new_data = copy.deepcopy(self._data)
            for callback in self._callbacks:
                try:
                    callback(new_data)
                except Exception as e:
                    logger.error("Config change callback error: %s", e)
        except Exception as e:
            logger.error("Config reload error for %s: %s", path, e)

    def start_watching(self) -> None:
        self._watcher.start()

    def stop_watching(self) -> None:
        self._watcher.stop()

    def __repr__(self) -> str:
        return (
            f"ConfigManager(env={self._environment!r}, "
            f"sources={len(self._sources)}, loaded={self._loaded})"
        )


def create_default_manager(base_dir: Optional[str] = None) -> ConfigManager:
    env = os.environ.get("APP_ENV", "development")
    manager = ConfigManager(base_dir=base_dir, environment=env)
    config_dir = Path(base_dir or os.getcwd()) / "configs"
    for ext in ("yaml", "yml", "json"):
        for name in ("models", "agents", "prompts", "eval"):
            path = config_dir / f"{name}.{ext}"
            if path.exists():
                manager.add_source(str(path), priority=10)
    env_file = Path(base_dir or os.getcwd()) / ".env"
    if env_file.exists():
        manager.add_source(str(env_file), format=ConfigFormat.ENV, priority=0)
    manager.add_env_source(prefix="MAE_")
    return manager
