"""Serialization utilities for the Multi-Agent Engineering System.

Provides JSON serialization with custom encoders for dataclasses, enums,
datetimes, UUIDs, and other Python types. Includes schema validation and
recursive transformation for complex nested structures.
"""

from __future__ import annotations

import base64
import copy
import datetime
import json
import logging
import uuid
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from enum import Enum
from pathlib import Path
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Set,
    Tuple,
    Type,
    TypeVar,
    Union,
    get_type_hints,
)

from .types import (
    AgentConfig,
    AgentState,
    Checkpoint,
    Event,
    EvalResult,
    GraphConfig,
    GraphNodeStatus,
    LoopConfig,
    LoopState,
    ModelCapability,
    ModelConfig,
    SafetyLevel,
    TokenUsage,
    ToolConfig,
    ToolStatus,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")


# --- Custom JSON Encoder ---

class MAEJSONEncoder(json.JSONEncoder):
    """Extended JSON encoder handling MAE-specific types.

    Handles: dataclasses, enums, datetime, date, time, UUID, bytes,
    sets, frozensets, tuples, Path, and nested structures.

    Example::

        import json
        data = {"config": ModelConfig(model_id="gpt-4", provider="openai", api_key_env="OPENAI_KEY")}
        print(json.dumps(data, cls=MAEJSONEncoder, indent=2))
    """

    def default(self, obj: Any) -> Any:
        if is_dataclass(obj) and not isinstance(obj, type):
            return self._encode_dataclass(obj)
        if isinstance(obj, Enum):
            return obj.value
        if isinstance(obj, datetime.datetime):
            return obj.isoformat()
        if isinstance(obj, datetime.date):
            return obj.isoformat()
        if isinstance(obj, datetime.time):
            return obj.isoformat()
        if isinstance(obj, uuid.UUID):
            return str(obj)
        if isinstance(obj, bytes):
            return {"__type__": "bytes", "data": base64.b64encode(obj).decode("ascii")}
        if isinstance(obj, set):
            return {"__type__": "set", "items": sorted(list(obj), key=str)}
        if isinstance(obj, frozenset):
            return {"__type__": "frozenset", "items": sorted(list(obj), key=str)}
        if isinstance(obj, tuple):
            return {"__type__": "tuple", "items": list(obj)}
        if isinstance(obj, Path):
            return {"__type__": "path", "path": str(obj)}
        if isinstance(obj, slice):
            return {"__type__": "slice", "start": obj.start, "stop": obj.stop, "step": obj.step}
        return super().default(obj)

    def _encode_dataclass(self, obj: Any) -> Dict[str, Any]:
        result = asdict(obj)
        result["__type__"] = type(obj).__name__
        return result


class MAEJSONDecoder(json.JSONDecoder):
    """Extended JSON decoder that reconstructs MAE types.

    Reverse of MAEJSONEncoder — reconstructs dataclasses, sets, tuples,
    bytes, and Path objects from their encoded forms.

    Example::

        decoded = json.loads(json_str, cls=MAEJSONDecoder)
    """

    _TYPE_REGISTRY: Dict[str, Type] = {}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(object_hook=self._object_hook, *args, **kwargs)
        if not self._TYPE_REGISTRY:
            self._register_types()

    @classmethod
    def _register_types(cls) -> None:
        """Register known MAE types for reconstruction."""
        known_types = [
            TokenUsage,
            ModelConfig,
            ToolConfig,
            AgentConfig,
            LoopConfig,
            GraphConfig,
            Event,
            Checkpoint,
            EvalResult,
        ]
        for t in known_types:
            cls._TYPE_REGISTRY[t.__name__] = t

    def _object_hook(self, obj: Dict[str, Any]) -> Any:
        type_name = obj.get("__type__")
        if type_name is None:
            return obj

        if type_name == "bytes":
            return base64.b64decode(obj["data"])
        if type_name == "set":
            return set(obj["items"])
        if type_name == "frozenset":
            return frozenset(obj["items"])
        if type_name == "tuple":
            return tuple(obj["items"])
        if type_name == "path":
            return Path(obj["path"])
        if type_name == "slice":
            return slice(obj.get("start"), obj.get("stop"), obj.get("step"))

        target_type = self._TYPE_REGISTRY.get(type_name)
        if target_type is not None:
            return self._reconstruct_dataclass(target_type, obj)

        return obj

    def _reconstruct_dataclass(self, cls: Type, data: Dict[str, Any]) -> Any:
        """Reconstruct a dataclass from a dict, ignoring extra keys."""
        clean = {k: v for k, v in data.items() if k != "__type__"}
        try:
            return cls(**{
                k: v for k, v in clean.items()
                if k in {f.name for f in fields(cls)}
            })
        except TypeError as e:
            logger.warning("Failed to reconstruct %s: %s", cls.__name__, e)
            return clean


# --- Dataclass Serialization ---

def serialize_dataclass(obj: Any, exclude_none: bool = False) -> Dict[str, Any]:
    """Serialize a dataclass to a dictionary.

    Args:
        obj: The dataclass instance.
        exclude_none: If True, omit fields with None values.

    Returns:
        Dictionary representation.
    """
    if not is_dataclass(obj):
        raise TypeError(f"Expected dataclass, got {type(obj).__name__}")
    result = asdict(obj)
    if exclude_none:
        result = {k: v for k, v in result.items() if v is not None}
    return result


def deserialize_dataclass(data: Dict[str, Any], cls: Type[T]) -> T:
    """Deserialize a dictionary into a dataclass instance.

    Args:
        data: Source dictionary.
        cls: Target dataclass type.

    Returns:
        An instance of cls populated from data.
    """
    if not is_dataclass(cls):
        raise TypeError(f"Expected dataclass type, got {cls.__name__}")
    valid_fields = {f.name for f in fields(cls)}
    filtered = {k: v for k, v in data.items() if k in valid_fields}
    return cls(**filtered)


def serialize_dataclass_list(objects: List[Any], exclude_none: bool = False) -> List[Dict[str, Any]]:
    """Serialize a list of dataclass instances.

    Args:
        objects: List of dataclass instances.
        exclude_none: If True, omit None values.

    Returns:
        List of dictionaries.
    """
    return [serialize_dataclass(obj, exclude_none=exclude_none) for obj in objects]


def deserialize_dataclass_list(data: List[Dict[str, Any]], cls: Type[T]) -> List[T]:
    """Deserialize a list of dictionaries into dataclass instances.

    Args:
        data: List of source dictionaries.
        cls: Target dataclass type.

    Returns:
        List of cls instances.
    """
    return [deserialize_dataclass(item, cls) for item in data]


# --- Enum Handling ---

def serialize_enum(obj: Enum) -> str:
    """Serialize an enum to its value string.

    Args:
        obj: The enum instance.

    Returns:
        The enum's value as a string.
    """
    return obj.value


def deserialize_enum(value: str, enum_cls: Type[T]) -> T:
    """Deserialize a string value to an enum instance.

    Args:
        value: The string value.
        enum_cls: The target enum class.

    Returns:
        The matching enum member.

    Raises:
        ValueError: If value is not a valid enum member.
    """
    try:
        return enum_cls(value)
    except ValueError:
        valid = [e.value for e in enum_cls]
        raise ValueError(f"Invalid value '{value}' for {enum_cls.__name__}. Valid: {valid}")


def serialize_enum_dict(data: Dict[str, Any], enum_fields: Set[str]) -> Dict[str, Any]:
    """Serialize dict values that are enums to their string values.

    Args:
        data: Source dictionary.
        enum_fields: Set of keys whose values are enums.

    Returns:
        New dict with enum values serialized.
    """
    result = {}
    for key, value in data.items():
        if key in enum_fields and isinstance(value, Enum):
            result[key] = value.value
        else:
            result[key] = value
    return result


# --- DateTime Handling ---

def serialize_datetime(obj: datetime.datetime) -> str:
    """Serialize a datetime to ISO 8601 string.

    Args:
        obj: The datetime instance.

    Returns:
        ISO 8601 formatted string.
    """
    if obj.tzinfo is None:
        return obj.isoformat() + "Z"
    return obj.isoformat()


def deserialize_datetime(value: str) -> datetime.datetime:
    """Deserialize an ISO 8601 string to a datetime.

    Handles both 'Z' suffix and '+00:00' offset.

    Args:
        value: ISO 8601 formatted string.

    Returns:
        datetime instance.
    """
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    return datetime.datetime.fromisoformat(value)


def serialize_optional_datetime(obj: Optional[datetime.datetime]) -> Optional[str]:
    """Serialize an optional datetime to string or None."""
    if obj is None:
        return None
    return serialize_datetime(obj)


# --- Recursive Serialization ---

def deep_serialize(obj: Any, exclude_none: bool = False) -> Any:
    """Recursively serialize a value, handling all MAE types.

    Traverses dicts, lists, tuples, dataclasses, enums, datetimes,
    and other supported types.

    Args:
        obj: The value to serialize.
        exclude_none: If True, omit None values in dicts.

    Returns:
        JSON-serializable version of the value.
    """
    if is_dataclass(obj) and not isinstance(obj, type):
        result = {}
        for f in fields(obj):
            value = getattr(obj, f.name)
            if exclude_none and value is None:
                continue
            result[f.name] = deep_serialize(value, exclude_none=exclude_none)
        return result
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, datetime.datetime):
        return serialize_datetime(obj)
    if isinstance(obj, datetime.date):
        return obj.isoformat()
    if isinstance(obj, datetime.time):
        return obj.isoformat()
    if isinstance(obj, uuid.UUID):
        return str(obj)
    if isinstance(obj, bytes):
        return base64.b64encode(obj).decode("ascii")
    if isinstance(obj, set):
        return sorted([deep_serialize(i, exclude_none=exclude_none) for i in obj], key=str)
    if isinstance(obj, frozenset):
        return sorted([deep_serialize(i, exclude_none=exclude_none) for i in obj], key=str)
    if isinstance(obj, tuple):
        return [deep_serialize(i, exclude_none=exclude_none) for i in obj]
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, dict):
        result = {}
        for k, v in obj.items():
            if exclude_none and v is None:
                continue
            result[str(k)] = deep_serialize(v, exclude_none=exclude_none)
        return result
    if isinstance(obj, (list,)):
        return [deep_serialize(i, exclude_none=exclude_none) for i in obj]
    return obj


def deep_deserialize(obj: Any) -> Any:
    """Recursively deserialize a JSON-parsed value back to Python types.

    Reconstructs sets, tuples, bytes, and Path objects from their
    encoded forms.

    Args:
        obj: The JSON-parsed value.

    Returns:
        Python value with reconstructed types.
    """
    if isinstance(obj, dict):
        type_name = obj.get("__type__")
        if type_name == "bytes":
            return base64.b64decode(obj["data"])
        if type_name == "set":
            return set(obj["items"])
        if type_name == "frozenset":
            return frozenset(obj["items"])
        if type_name == "tuple":
            return tuple(obj["items"])
        if type_name == "path":
            return Path(obj["path"])
        return {k: deep_deserialize(v) for k, v in obj.items() if k != "__type__"}
    if isinstance(obj, list):
        return [deep_deserialize(i) for i in obj]
    return obj


# --- JSON Convenience Functions ---

def to_json(
    obj: Any,
    indent: int = 2,
    exclude_none: bool = False,
    ensure_ascii: bool = False,
) -> str:
    """Serialize any MAE-compatible object to a JSON string.

    Args:
        obj: The object to serialize.
        indent: JSON indentation level.
        exclude_none: Omit None values.
        ensure_ascii: Escape non-ASCII characters.

    Returns:
        JSON string.
    """
    serialized = deep_serialize(obj, exclude_none=exclude_none)
    return json.dumps(
        serialized,
        cls=MAEJSONEncoder,
        indent=indent,
        ensure_ascii=ensure_ascii,
        default=str,
    )


def from_json(json_str: str) -> Any:
    """Deserialize a JSON string back to Python objects.

    Reconstructs MAE types (dataclasses, sets, bytes, etc.) when
    their __type__ marker is present.

    Args:
        json_str: The JSON string.

    Returns:
        Deserialized Python object.
    """
    return json.loads(json_str, cls=MAEJSONDecoder)


def to_json_file(obj: Any, path: str, indent: int = 2, exclude_none: bool = False) -> None:
    """Serialize an object and write it to a JSON file.

    Args:
        obj: The object to serialize.
        path: Output file path.
        indent: JSON indentation level.
        exclude_none: Omit None values.
    """
    content = to_json(obj, indent=indent, exclude_none=exclude_none)
    Path(path).write_text(content, encoding="utf-8")
    logger.debug("Wrote JSON to %s (%d bytes)", path, len(content))


def from_json_file(path: str) -> Any:
    """Read a JSON file and deserialize its contents.

    Args:
        path: Input file path.

    Returns:
        Deserialized Python object.
    """
    content = Path(path).read_text(encoding="utf-8")
    return from_json(content)


# --- Schema Validation ---

@dataclass
class SchemaField:
    """Definition of a single field in a schema."""

    name: str
    type_name: str
    required: bool = True
    default: Any = None
    description: str = ""


@dataclass
class SchemaDefinition:
    """A simple schema definition for validating dicts."""

    name: str
    fields: List[SchemaField] = field(default_factory=list)

    def validate(self, data: Dict[str, Any]) -> List[str]:
        """Validate a dict against this schema.

        Args:
            data: The dictionary to validate.

        Returns:
            List of error messages (empty if valid).
        """
        errors: List[str] = []
        for schema_field in self.fields:
            if schema_field.required and schema_field.name not in data:
                errors.append(f"Missing required field: '{schema_field.name}'")
            elif schema_field.name in data:
                value = data[schema_field.name]
                if schema_field.type_name == "str" and not isinstance(value, str):
                    errors.append(
                        f"Field '{schema_field.name}' expected str, got {type(value).__name__}"
                    )
                elif schema_field.type_name == "int" and not isinstance(value, int):
                    errors.append(
                        f"Field '{schema_field.name}' expected int, got {type(value).__name__}"
                    )
                elif schema_field.type_name == "float" and not isinstance(value, (int, float)):
                    errors.append(
                        f"Field '{schema_field.name}' expected float, got {type(value).__name__}"
                    )
                elif schema_field.type_name == "bool" and not isinstance(value, bool):
                    errors.append(
                        f"Field '{schema_field.name}' expected bool, got {type(value).__name__}"
                    )
                elif schema_field.type_name == "list" and not isinstance(value, list):
                    errors.append(
                        f"Field '{schema_field.name}' expected list, got {type(value).__name__}"
                    )
                elif schema_field.type_name == "dict" and not isinstance(value, dict):
                    errors.append(
                        f"Field '{schema_field.name}' expected dict, got {type(value).__name__}"
                    )
        return errors


def validate_against_schema(data: Dict[str, Any], schema: SchemaDefinition) -> bool:
    """Validate data against a schema, logging errors.

    Args:
        data: The dictionary to validate.
        schema: The schema definition.

    Returns:
        True if valid, False otherwise.
    """
    errors = schema.validate(data)
    if errors:
        for error in errors:
            logger.warning("Schema validation [%s]: %s", schema.name, error)
        return False
    return True


def dataclass_to_schema(cls: Type) -> SchemaDefinition:
    """Generate a SchemaDefinition from a dataclass type.

    Args:
        cls: The dataclass type.

    Returns:
        SchemaDefinition with fields derived from the dataclass.
    """
    if not is_dataclass(cls):
        raise TypeError(f"Expected dataclass, got {cls.__name__}")

    schema_fields = []
    hints = get_type_hints(cls)
    for f in fields(cls):
        type_name = "Any"
        if f.type in ("str", "int", "float", "bool", "list", "dict"):
            type_name = f.type
        elif "Optional" in str(hints.get(f.name, "")):
            schema_fields.append(
                SchemaField(
                    name=f.name,
                    type_name=type_name,
                    required=False,
                    default=f.default if f.default is not f.default_factory else None,
                )
            )
            continue
        schema_fields.append(
            SchemaField(
                name=f.name,
                type_name=type_name,
                required=f.default is f.default_factory,
                default=f.default if f.default is not f.default_factory else None,
            )
        )
    return SchemaDefinition(name=cls.__name__, fields=schema_fields)


# --- Merge utilities ---

def merge_configs(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Deep-merge two config dictionaries.

    Override values take precedence. Nested dicts are merged recursively.

    Args:
        base: The base configuration.
        override: The override configuration.

    Returns:
        New merged dictionary.
    """
    result = copy.deepcopy(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = merge_configs(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def flatten_dict(data: Dict[str, Any], separator: str = ".") -> Dict[str, Any]:
    """Flatten a nested dict into dot-separated keys.

    Args:
        data: Nested dictionary.
        separator: Key separator (default '.').

    Returns:
        Flattened dictionary.

    Example::

        >>> flatten_dict({"a": {"b": 1, "c": 2}})
        {"a.b": 1, "a.c": 2}
    """
    result: Dict[str, Any] = {}
    for key, value in data.items():
        if isinstance(value, dict):
            nested = flatten_dict(value, separator)
            for nested_key, nested_value in nested.items():
                result[f"{key}{separator}{nested_key}"] = nested_value
        else:
            result[key] = value
    return result


def unflatten_dict(data: Dict[str, Any], separator: str = ".") -> Dict[str, Any]:
    """Unflatten a dot-separated dict back to nested structure.

    Args:
        data: Flattened dictionary with dot-separated keys.
        separator: Key separator (default '.').

    Returns:
        Nested dictionary.
    """
    result: Dict[str, Any] = {}
    for key, value in data.items():
        parts = key.split(separator)
        current = result
        for part in parts[:-1]:
            current = current.setdefault(part, {})
        current[parts[-1]] = value
    return result
