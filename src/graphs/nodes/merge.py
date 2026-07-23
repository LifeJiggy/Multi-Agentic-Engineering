"""Merge/sync node for graph-based orchestration.

Synchronizes parallel branches by collecting outputs from multiple
upstream nodes and combining them into a single output.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set

logger = logging.getLogger(__name__)


class MergeStrategy(Enum):
    """Strategies for merging multiple inputs."""

    CONCAT = "concat"
    MERGE_DICT = "merge_dict"
    INTERSECT = "intersect"
    UNION = "union"
    FIRST = "first"
    LAST = "last"
    CUSTOM = "custom"
    ZIP = "zip"
    CHAIN = "chain"
    GROUP_BY = "group_by"


@dataclass
class MergeNodeConfig:
    """Configuration for a MergeNode."""

    node_id: str
    strategy: MergeStrategy = MergeStrategy.MERGE_DICT
    expected_inputs: Optional[int] = None
    timeout_seconds: float = 60.0
    wait_for_all: bool = True
    allow_partial: bool = False
    partial_threshold: float = 0.5
    key_prefix: bool = True
    custom_merger: Optional[Callable[[List[Dict[str, Any]]], Dict[str, Any]]] = None
    filter_none: bool = True
    deduplicate: bool = False
    sort_keys: bool = False


@dataclass
class MergeResult:
    """Result from a merge operation."""

    node_id: str = ""
    strategy: str = ""
    merged_data: Dict[str, Any] = field(default_factory=dict)
    input_count: int = 0
    success: bool = False
    duration_ms: float = 0.0
    errors: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the result."""
        return {
            "node_id": self.node_id,
            "strategy": self.strategy,
            "merged_keys": list(self.merged_data.keys()),
            "input_count": self.input_count,
            "success": self.success,
            "duration_ms": self.duration_ms,
            "error_count": len(self.errors),
        }


class MergeNode:
    """Graph node that synchronizes and merges parallel branch outputs.

    Collects outputs from multiple upstream nodes and combines them
    using configurable merge strategies.

    Example:
        >>> config = MergeNodeConfig(node_id="merge", strategy=MergeStrategy.MERGE_DICT)
        >>> node = MergeNode(config)
        >>> inputs = {"branch_a.output": [1,2], "branch_b.output": [3,4]}
        >>> result = node.execute(inputs)
        >>> print(result["merged"])
        [1, 2, 3, 4]
    """

    def __init__(self, config: MergeNodeConfig) -> None:
        self._config = config
        self._received_inputs: Dict[str, Dict[str, Any]] = {}
        self._execution_count = 0
        self._total_duration_ms = 0.0
        self._last_result: Optional[MergeResult] = None

    @property
    def node_id(self) -> str:
        """Return the node identifier."""
        return self._config.node_id

    @property
    def strategy(self) -> MergeStrategy:
        """Return the merge strategy."""
        return self._config.strategy

    @property
    def received_count(self) -> int:
        """Return the number of received inputs."""
        return len(self._received_inputs)

    def record_input(self, source_node_id: str, data: Dict[str, Any]) -> None:
        """Record input from an upstream node before execution."""
        self._received_inputs[source_node_id] = data

    def clear_inputs(self) -> None:
        """Clear all recorded inputs."""
        self._received_inputs.clear()

    def _extract_values(self, input_data: Dict[str, Any]) -> List[Any]:
        """Extract meaningful values from the merged input data."""
        values: List[Any] = []
        for key, value in input_data.items():
            if key.startswith("_"):
                continue
            if self._config.filter_none and value is None:
                continue
            values.append(value)
        return values

    def _merge_concat(self, values: List[Any]) -> List[Any]:
        """Concatenate all values into a single list."""
        result: List[Any] = []
        for v in values:
            if isinstance(v, (list, tuple)):
                result.extend(v)
            else:
                result.append(v)
        return result

    def _merge_dict(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Merge all dictionaries, later values override earlier ones."""
        result: Dict[str, Any] = {}
        for key, value in input_data.items():
            if key.startswith("_"):
                continue
            if self._config.filter_none and value is None:
                continue
            result[key] = value
        return result

    def _merge_intersect(self, values: List[Any]) -> List[Any]:
        """Find the intersection of all list-like values."""
        sets: List[Set[Any]] = []
        for v in values:
            if isinstance(v, (list, tuple, set)):
                sets.append(set(v))
            else:
                sets.append({v})
        if not sets:
            return []
        result = sets[0]
        for s in sets[1:]:
            result = result & s
        return sorted(result)

    def _merge_union(self, values: List[Any]) -> List[Any]:
        """Find the union of all list-like values."""
        result: Set[Any] = set()
        for v in values:
            if isinstance(v, (list, tuple, set)):
                result.update(v)
            else:
                result.add(v)
        return sorted(result)

    def _merge_first(self, values: List[Any]) -> Any:
        """Return the first non-None value."""
        for v in values:
            if v is not None:
                return v
        return None

    def _merge_last(self, values: List[Any]) -> Any:
        """Return the last non-None value."""
        for v in reversed(values):
            if v is not None:
                return v
        return None

    def _merge_zip(self, values: List[Any]) -> List[List[Any]]:
        """Zip list values together."""
        lists = [v if isinstance(v, (list, tuple)) else [v] for v in values]
        max_len = max((len(lst) for lst in lists), default=0)
        result: List[List[Any]] = []
        for i in range(max_len):
            row = [lst[i] if i < len(lst) else None for lst in lists]
            result.append(row)
        return result

    def _merge_chain(self, values: List[Any]) -> List[Any]:
        """Chain values preserving order from input sources."""
        return list(values)

    def _merge_group_by(self, values: List[Any]) -> Dict[str, List[Any]]:
        """Group values by their type."""
        groups: Dict[str, List[Any]] = {}
        for v in values:
            type_name = type(v).__name__
            if type_name not in groups:
                groups[type_name] = []
            groups[type_name].append(v)
        return groups

    def execute(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute the merge operation.

        Args:
            input_data: Combined input from upstream nodes.

        Returns:
            Dictionary with the merged result.
        """
        start_time = time.monotonic()
        result = MergeResult(node_id=self._config.node_id, strategy=self._config.strategy.value)

        merged = dict(input_data) if self._config.strategy == MergeStrategy.MERGE_DICT else {}
        values = self._extract_values(input_data)
        result.input_count = len(values)

        try:
            if self._config.strategy == MergeStrategy.CONCAT:
                merged_data = self._merge_concat(values)
                merged = {"merged": merged_data, "count": len(merged_data)}
            elif self._config.strategy == MergeStrategy.MERGE_DICT:
                merged = self._merge_dict(input_data)
                merged["merged"] = merged
            elif self._config.strategy == MergeStrategy.INTERSECT:
                merged_data = self._merge_intersect(values)
                merged = {"merged": merged_data, "count": len(merged_data)}
            elif self._config.strategy == MergeStrategy.UNION:
                merged_data = self._merge_union(values)
                merged = {"merged": merged_data, "count": len(merged_data)}
            elif self._config.strategy == MergeStrategy.FIRST:
                merged_data = self._merge_first(values)
                merged = {"merged": merged_data}
            elif self._config.strategy == MergeStrategy.LAST:
                merged_data = self._merge_last(values)
                merged = {"merged": merged_data}
            elif self._config.strategy == MergeStrategy.ZIP:
                merged_data = self._merge_zip(values)
                merged = {"merged": merged_data, "count": len(merged_data)}
            elif self._config.strategy == MergeStrategy.CHAIN:
                merged_data = self._merge_chain(values)
                merged = {"merged": merged_data, "count": len(merged_data)}
            elif self._config.strategy == MergeStrategy.GROUP_BY:
                merged_data = self._merge_group_by(values)
                merged = {"merged": merged_data, "groups": list(merged_data.keys())}
            elif self._config.strategy == MergeStrategy.CUSTOM:
                if self._config.custom_merger:
                    merged = self._config.custom_merger(values)  # type: ignore[arg-type]
                    if not isinstance(merged, dict):
                        merged = {"merged": merged}
                else:
                    merged = {"merged": values}
            else:
                merged = {"merged": values}

            if self._config.deduplicate and "merged" in merged:
                if isinstance(merged["merged"], list):
                    seen: Set[int] = set()
                    unique: List[Any] = []
                    for item in merged["merged"]:
                        item_id = id(item)
                        if item_id not in seen:
                            seen.add(item_id)
                            unique.append(item)
                    merged["merged"] = unique
                    merged["count"] = len(unique)

            if self._config.sort_keys:
                merged = dict(sorted(merged.items()))

            result.merged_data = merged
            result.success = True

        except Exception as exc:
            result.errors.append(str(exc))
            logger.exception("Merge failed for node '%s'", self._config.node_id)

        result.duration_ms = (time.monotonic() - start_time) * 1000
        self._execution_count += 1
        self._total_duration_ms += result.duration_ms
        self._last_result = result

        logger.debug(
            "MergeNode '%s' completed: success=%s, inputs=%d (%.1fms)",
            self._config.node_id, result.success, result.input_count, result.duration_ms,
        )
        return merged

    def get_stats(self) -> Dict[str, Any]:
        """Return execution statistics."""
        return {
            "node_id": self._config.node_id,
            "strategy": self._config.strategy.value,
            "execution_count": self._execution_count,
            "total_duration_ms": self._total_duration_ms,
            "avg_duration_ms": (
                self._total_duration_ms / self._execution_count
                if self._execution_count > 0 else 0.0
            ),
        }

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the node configuration."""
        return {
            "node_id": self._config.node_id,
            "strategy": self._config.strategy.value,
            "expected_inputs": self._config.expected_inputs,
            "wait_for_all": self._config.wait_for_all,
            "allow_partial": self._config.allow_partial,
        }

    def __repr__(self) -> str:
        return (
            f"MergeNode(id={self._config.node_id!r}, strategy={self._config.strategy.value}, "
            f"executions={self._execution_count})"
        )

    @classmethod
    def create(
        cls,
        node_id: str,
        strategy: MergeStrategy = MergeStrategy.MERGE_DICT,
        **kwargs: Any,
    ) -> "MergeNode":
        """Factory method to create a MergeNode."""
        config = MergeNodeConfig(node_id=node_id, strategy=strategy, **kwargs)
        return cls(config)
