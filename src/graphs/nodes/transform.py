"""Data transform node for graph-based orchestration.

Provides data transformation capabilities between graph nodes,
including field mapping, filtering, aggregation, and custom transforms.
"""

from __future__ import annotations

import copy
import json
import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

logger = logging.getLogger(__name__)


class TransformOp(Enum):
    """Built-in transform operations."""

    MAP_FIELDS = "map_fields"
    FILTER = "filter"
    RENAME = "rename"
    PICK = "pick"
    OMIT = "omit"
    FLATTEN = "flatten"
    UNFLATTEN = "unflatten"
    GROUP = "group"
    SORT = "sort"
    AGGREGATE = "aggregate"
    CAST = "cast"
    DEFAULT = "default"
    SPLIT = "split"
    JOIN = "join"
    TEMPLATE = "template"
    CUSTOM = "custom"
    CHAIN = "chain"


@dataclass
class TransformStep:
    """A single transformation step."""

    operation: TransformOp
    params: Dict[str, Any] = field(default_factory=dict)
    condition: Optional[str] = None

    def apply(self, data: Any) -> Any:
        """Apply this transform step to data.

        Args:
            data: The data to transform.

        Returns:
            The transformed data.
        """
        if self.operation == TransformOp.MAP_FIELDS:
            return self._map_fields(data, self.params)
        elif self.operation == TransformOp.FILTER:
            return self._filter(data, self.params)
        elif self.operation == TransformOp.RENAME:
            return self._rename(data, self.params)
        elif self.operation == TransformOp.PICK:
            return self._pick(data, self.params)
        elif self.operation == TransformOp.OMIT:
            return self._omit(data, self.params)
        elif self.operation == TransformOp.FLATTEN:
            return self._flatten(data, self.params)
        elif self.operation == TransformOp.UNFLATTEN:
            return self._unflatten(data, self.params)
        elif self.operation == TransformOp.GROUP:
            return self._group(data, self.params)
        elif self.operation == TransformOp.SORT:
            return self._sort(data, self.params)
        elif self.operation == TransformOp.AGGREGATE:
            return self._aggregate(data, self.params)
        elif self.operation == TransformOp.CAST:
            return self._cast(data, self.params)
        elif self.operation == TransformOp.DEFAULT:
            return self._apply_default(data, self.params)
        elif self.operation == TransformOp.SPLIT:
            return self._split(data, self.params)
        elif self.operation == TransformOp.JOIN:
            return self._join(data, self.params)
        elif self.operation == TransformOp.TEMPLATE:
            return self._template(data, self.params)
        return data

    def _map_fields(self, data: Any, params: Dict[str, Any]) -> Any:
        """Map/transform specific fields."""
        if not isinstance(data, dict):
            return data
        result = dict(data)
        mappings = params.get("mappings", {})
        for target_key, source_expr in mappings.items():
            if isinstance(source_expr, str) and source_expr.startswith("$."):
                field_path = source_expr[2:]
                value = self._resolve_path(data, field_path)
                result[target_key] = value
            else:
                result[target_key] = source_expr
        return result

    def _filter(self, data: Any, params: Dict[str, Any]) -> Any:
        """Filter items in a list or dict."""
        key = params.get("key")
        op = params.get("operator", "eq")
        value = params.get("value")
        if isinstance(data, list):
            return [item for item in data if self._match_item(item, key, op, value)]
        if isinstance(data, dict):
            return {
                k: v for k, v in data.items()
                if self._match_item(v, key, op, value)
            }
        return data

    def _match_item(self, item: Any, key: Optional[str], op: str, value: Any) -> bool:
        """Check if an item matches a filter condition."""
        if key and isinstance(item, dict):
            actual = item.get(key)
        else:
            actual = item
        if op == "eq":
            return actual == value
        elif op == "ne":
            return actual != value
        elif op == "gt":
            return actual is not None and actual > value
        elif op == "gte":
            return actual is not None and actual >= value
        elif op == "lt":
            return actual is not None and actual < value
        elif op == "lte":
            return actual is not None and actual <= value
        elif op == "contains":
            return isinstance(actual, str) and isinstance(value, str) and value in actual
        elif op == "in":
            return actual in value if isinstance(value, (list, set)) else False
        elif op == "is_none":
            return actual is None
        elif op == "is_not_none":
            return actual is not None
        return True

    def _rename(self, data: Any, params: Dict[str, Any]) -> Any:
        """Rename keys in a dict."""
        if not isinstance(data, dict):
            return data
        renames = params.get("renames", {})
        result: Dict[str, Any] = {}
        for k, v in data.items():
            new_key = renames.get(k, k)
            result[new_key] = v
        return result

    def _pick(self, data: Any, params: Dict[str, Any]) -> Any:
        """Pick specific keys from a dict."""
        if not isinstance(data, dict):
            return data
        keys = params.get("keys", [])
        return {k: v for k, v in data.items() if k in keys}

    def _omit(self, data: Any, params: Dict[str, Any]) -> Any:
        """Omit specific keys from a dict."""
        if not isinstance(data, dict):
            return data
        keys = set(params.get("keys", []))
        return {k: v for k, v in data.items() if k not in keys}

    def _flatten(self, data: Any, params: Dict[str, Any]) -> Any:
        """Flatten nested dicts/lists."""
        separator = params.get("separator", ".")
        max_depth = params.get("max_depth", 10)

        def _flatten_recursive(obj: Any, prefix: str = "", depth: int = 0) -> Dict[str, Any]:
            result: Dict[str, Any] = {}
            if depth >= max_depth:
                return {"": obj}
            if isinstance(obj, dict):
                for k, v in obj.items():
                    new_key = f"{prefix}{separator}{k}" if prefix else k
                    if isinstance(v, dict) and v:
                        result.update(_flatten_recursive(v, new_key, depth + 1))
                    elif isinstance(v, list) and v:
                        result.update(_flatten_recursive(v, new_key, depth + 1))
                    else:
                        result[new_key] = v
            elif isinstance(obj, (list, tuple)):
                for i, item in enumerate(obj):
                    new_key = f"{prefix}{separator}{i}" if prefix else str(i)
                    if isinstance(item, (dict, list)):
                        result.update(_flatten_recursive(item, new_key, depth + 1))
                    else:
                        result[new_key] = item
            else:
                result[prefix or ""] = obj
            return result

        return _flatten_recursive(data)

    def _unflatten(self, data: Any, params: Dict[str, Any]) -> Any:
        """Unflatten a flat dict into nested structure."""
        separator = params.get("separator", ".")
        if not isinstance(data, dict):
            return data
        result: Dict[str, Any] = {}
        for key, value in data.items():
            parts = key.split(separator)
            current = result
            for i, part in enumerate(parts[:-1]):
                if part not in current:
                    current[part] = {}
                current = current[part]
            current[parts[-1]] = value
        return result

    def _group(self, data: Any, params: Dict[str, Any]) -> Any:
        """Group list items by a key."""
        if not isinstance(data, list):
            return data
        key = params.get("key", "type")
        groups: Dict[str, List[Any]] = defaultdict(list)
        for item in data:
            if isinstance(item, dict):
                group_key = str(item.get(key, "unknown"))
            else:
                group_key = "all"
            groups[group_key].append(item)
        return dict(groups)

    def _sort(self, data: Any, params: Dict[str, Any]) -> Any:
        """Sort a list."""
        if not isinstance(data, list):
            return data
        key = params.get("key")
        reverse = params.get("reverse", False)
        if key:
            return sorted(data, key=lambda x: x.get(key, 0) if isinstance(x, dict) else x, reverse=reverse)
        return sorted(data, reverse=reverse)

    def _aggregate(self, data: Any, params: Dict[str, Any]) -> Any:
        """Aggregate values."""
        if not isinstance(data, list):
            return data
        field_name = params.get("field")
        operation = params.get("operation", "sum")
        values = []
        for item in data:
            if isinstance(item, dict) and field_name:
                val = item.get(field_name)
            else:
                val = item
            if isinstance(val, (int, float)):
                values.append(val)
        if not values:
            return {"result": 0, "operation": operation}
        if operation == "sum":
            return {"result": sum(values), "count": len(values)}
        elif operation == "avg":
            return {"result": sum(values) / len(values), "count": len(values)}
        elif operation == "min":
            return {"result": min(values), "count": len(values)}
        elif operation == "max":
            return {"result": max(values), "count": len(values)}
        elif operation == "count":
            return {"result": len(values)}
        return {"result": values}

    def _cast(self, data: Any, params: Dict[str, Any]) -> Any:
        """Cast types."""
        target_type = params.get("type", "str")
        type_map = {"str": str, "int": int, "float": float, "bool": bool, "list": list}
        cast_fn = type_map.get(target_type)
        if cast_fn and isinstance(data, (str, int, float)):
            return cast_fn(data)
        return data

    def _apply_default(self, data: Any, params: Dict[str, Any]) -> Any:
        """Apply default values to missing fields."""
        defaults = params.get("defaults", {})
        if not isinstance(data, dict):
            return data
        result = dict(data)
        for key, default_val in defaults.items():
            if key not in result or result[key] is None:
                result[key] = default_val
        return result

    def _split(self, data: Any, params: Dict[str, Any]) -> Any:
        """Split a string into a list."""
        if not isinstance(data, str):
            return data
        separator = params.get("separator", ",")
        max_splits = params.get("max_splits")
        if max_splits:
            return data.split(separator, max_splits)
        return data.split(separator)

    def _join(self, data: Any, params: Dict[str, Any]) -> Any:
        """Join a list into a string."""
        if not isinstance(data, list):
            return data
        separator = params.get("separator", ", ")
        return separator.join(str(item) for item in data)

    def _template(self, data: Any, params: Dict[str, Any]) -> Any:
        """Apply string template to data."""
        template = params.get("template", "")
        if not template:
            return data
        try:
            return template.format(data) if isinstance(data, dict) else template.format(item=data)
        except (KeyError, IndexError):
            return template

    def _resolve_path(self, data: Any, path: str) -> Any:
        """Resolve a dot-notation path."""
        parts = path.split(".")
        current: Any = data
        for part in parts:
            if isinstance(current, dict):
                current = current.get(part)
            else:
                return None
        return current


@dataclass
class TransformConfig:
    """Configuration for a TransformNode."""

    node_id: str
    steps: List[TransformStep] = field(default_factory=list)
    input_key: Optional[str] = None
    output_key: str = "result"
    on_error: str = "passthrough"
    custom_function: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None


class TransformNode:
    """Graph node for data transformation between nodes.

    Provides a pipeline of transformation steps that can be applied
    to data flowing between nodes in the graph.

    Example:
        >>> steps = [
        ...     TransformStep(TransformOp.PICK, {"keys": ["name", "value"]}),
        ...     TransformStep(TransformOp.RENAME, {"renames": {"value": "result"}}),
        ...     TransformStep(TransformOp.SORT, {"key": "name"}),
        ... ]
        >>> node = TransformNode(TransformConfig(node_id="clean", steps=steps))
        >>> result = node.execute({"name": "x", "value": 42, "extra": True})
    """

    def __init__(self, config: TransformConfig) -> None:
        self._config = config
        self._execution_count = 0
        self._total_duration_ms = 0.0

    @property
    def node_id(self) -> str:
        """Return the node identifier."""
        return self._config.node_id

    @property
    def step_count(self) -> int:
        """Return the number of transformation steps."""
        return len(self._config.steps)

    def add_step(self, step: TransformStep) -> None:
        """Add a transformation step to the pipeline."""
        self._config.steps.append(step)

    def remove_step(self, index: int) -> bool:
        """Remove a step by index."""
        if 0 <= index < len(self._config.steps):
            self._config.steps.pop(index)
            return True
        return False

    def execute(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute all transformation steps.

        Args:
            input_data: Input data to transform.

        Returns:
            Transformed data dictionary.
        """
        start_time = time.monotonic()
        data: Any = input_data

        if self._config.input_key and self._config.input_key in input_data:
            data = input_data[self._config.input_key]

        try:
            for step in self._config.steps:
                data = step.apply(data)
        except Exception as exc:
            logger.warning("Transform failed at step: %s", exc)
            if self._config.on_error == "passthrough":
                pass
            elif self._config.on_error == "empty":
                data = {}
            elif self._config.on_error == "raise":
                raise

        if self._config.custom_function:
            try:
                if isinstance(data, dict):
                    data = self._config.custom_function(data)
            except Exception as exc:
                logger.warning("Custom transform failed: %s", exc)

        result: Dict[str, Any] = {}
        if self._config.output_key:
            result[self._config.output_key] = data
        if isinstance(data, dict):
            result.update(data)
        else:
            result["result"] = data

        duration = (time.monotonic() - start_time) * 1000
        self._execution_count += 1
        self._total_duration_ms += duration

        return result

    def get_stats(self) -> Dict[str, Any]:
        """Return execution statistics."""
        return {
            "node_id": self._config.node_id,
            "step_count": self.step_count,
            "execution_count": self._execution_count,
            "total_duration_ms": self._total_duration_ms,
        }

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the node configuration."""
        return {
            "node_id": self._config.node_id,
            "steps": [
                {"operation": s.operation.value, "params": s.params}
                for s in self._config.steps
            ],
            "input_key": self._config.input_key,
            "output_key": self._config.output_key,
        }

    def __repr__(self) -> str:
        return (
            f"TransformNode(id={self._config.node_id!r}, steps={self.step_count})"
        )

    @classmethod
    def from_dict(cls, node_id: str, transform_spec: Dict[str, Any]) -> "TransformNode":
        """Create a TransformNode from a specification dictionary."""
        steps: List[TransformStep] = []
        for step_spec in transform_spec.get("steps", []):
            op = TransformOp(step_spec.get("operation", "map_fields"))
            steps.append(TransformStep(operation=op, params=step_spec.get("params", {})))
        config = TransformConfig(
            node_id=node_id,
            steps=steps,
            input_key=transform_spec.get("input_key"),
            output_key=transform_spec.get("output_key", "result"),
        )
        return cls(config)
