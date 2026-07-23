"""Graph state management for the Multi-Agent Engineering System.

Provides scoped state (node-local vs shared), state transformations,
state snapshots, and state diffing for graph execution tracking.
"""

from __future__ import annotations

import copy
import json
import logging
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, Iterator, List, Optional, Set, Tuple, Union

logger = logging.getLogger(__name__)


class StateScope(Enum):
    """Scopes for state access in a graph."""

    GLOBAL = "global"
    NODE = "node"
    EDGE = "edge"
    SESSION = "session"


class StateChangeType(Enum):
    """Types of state changes for tracking."""

    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    REPLACE = "replace"


@dataclass
class StateChange:
    """Records a single state mutation."""

    change_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    timestamp: float = field(default_factory=time.monotonic)
    change_type: StateChangeType = StateChangeType.UPDATE
    scope: StateScope = StateScope.GLOBAL
    node_id: Optional[str] = None
    key: str = ""
    old_value: Any = None
    new_value: Any = None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the change record."""
        return {
            "change_id": self.change_id,
            "timestamp": self.timestamp,
            "change_type": self.change_type.value,
            "scope": self.scope.value,
            "node_id": self.node_id,
            "key": self.key,
            "old_value": self.old_value,
            "new_value": self.new_value,
        }


@dataclass
class StateSnapshot:
    """A point-in-time snapshot of graph state."""

    snapshot_id: str = field(default_factory=lambda: str(uuid.uuid4())[:12])
    timestamp: float = field(default_factory=time.monotonic)
    global_state: Dict[str, Any] = field(default_factory=dict)
    node_states: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the snapshot."""
        return {
            "snapshot_id": self.snapshot_id,
            "timestamp": self.timestamp,
            "global_state": copy.deepcopy(self.global_state),
            "node_states": copy.deepcopy(self.node_states),
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "StateSnapshot":
        """Deserialize a snapshot from a dictionary."""
        return cls(
            snapshot_id=data.get("snapshot_id", ""),
            timestamp=data.get("timestamp", 0.0),
            global_state=data.get("global_state", {}),
            node_states=data.get("node_states", {}),
            metadata=data.get("metadata", {}),
        )


class StateTransformer:
    """Transforms state values during transitions between nodes.

    Transformers are registered per key and are applied whenever
    that key is written to a new scope.
    """

    def __init__(self) -> None:
        self._transformers: Dict[str, Callable[[Any, Dict[str, Any]], Any]] = {}

    def register(
        self,
        key: str,
        transformer: Callable[[Any, Dict[str, Any]], Any],
    ) -> None:
        """Register a transformer for a state key.

        Args:
            key: The state key to transform.
            transformer: Function(old_value, context) -> new_value.
        """
        self._transformers[key] = transformer

    def unregister(self, key: str) -> bool:
        """Remove a transformer for a key."""
        if key in self._transformers:
            del self._transformers[key]
            return True
        return False

    def transform(
        self,
        key: str,
        value: Any,
        context: Optional[Dict[str, Any]] = None,
    ) -> Any:
        """Apply the registered transformer for a key.

        Args:
            key: The state key.
            value: The value to transform.
            context: Optional context for the transformer.

        Returns:
            The transformed value, or the original if no transformer registered.
        """
        if key in self._transformers:
            try:
                return self._transformers[key](value, context or {})
            except Exception as exc:
                logger.warning("Transformer for key '%s' failed: %s", key, exc)
        return value

    def has_transformer(self, key: str) -> bool:
        """Check if a transformer is registered for a key."""
        return key in self._transformers


class StateScope_:
    """Manages state within a specific scope."""

    def __init__(self, scope: StateScope, node_id: Optional[str] = None) -> None:
        self._scope = scope
        self._node_id = node_id
        self._data: Dict[str, Any] = {}
        self._locks: Set[str] = set()
        self._read_history: List[Tuple[str, float]] = []

    @property
    def scope(self) -> StateScope:
        """Return the scope type."""
        return self._scope

    @property
    def node_id(self) -> Optional[str]:
        """Return the associated node ID."""
        return self._node_id

    @property
    def keys(self) -> Set[str]:
        """Return all keys in this scope."""
        return set(self._data.keys())

    @property
    def size(self) -> int:
        """Return the number of entries."""
        return len(self._data)

    def get(self, key: str, default: Any = None) -> Any:
        """Get a value from the scope."""
        self._read_history.append((key, time.monotonic()))
        return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        """Set a value in the scope."""
        self._data[key] = value

    def delete(self, key: str) -> bool:
        """Delete a key from the scope."""
        if key in self._data:
            del self._data[key]
            return True
        return False

    def has(self, key: str) -> bool:
        """Check if a key exists."""
        return key in self._data

    def lock(self, key: str) -> bool:
        """Lock a key to prevent modification."""
        if key not in self._data:
            return False
        self._locks.add(key)
        return True

    def unlock(self, key: str) -> None:
        """Unlock a key."""
        self._locks.discard(key)

    def is_locked(self, key: str) -> bool:
        """Check if a key is locked."""
        return key in self._locks

    def update(self, data: Dict[str, Any]) -> None:
        """Bulk update values."""
        self._data.update(data)

    def clear(self) -> None:
        """Clear all values."""
        self._data.clear()
        self._locks.clear()

    def to_dict(self) -> Dict[str, Any]:
        """Return a copy of all data."""
        return copy.deepcopy(self._data)

    def get_read_history(self) -> List[Tuple[str, float]]:
        """Return the read history."""
        return list(self._read_history)

    def __contains__(self, key: str) -> bool:
        return key in self._data

    def __len__(self) -> int:
        return len(self._data)

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self._data[key] = value


class GraphState:
    """Manages all state for a graph execution.

    Provides:
        - Global shared state accessible by all nodes
        - Node-local state isolated per node
        - Edge state for passing data between connected nodes
        - State snapshots for rollback and debugging
        - Change tracking for observability
        - State transformations during transitions
        - Key locking to prevent accidental overwrites

    Example:
        >>> state = GraphState()
        >>> state.set_global("config", {"batch_size": 100})
        >>> state.set_node("fetch", "data", [1, 2, 3])
        >>> state.get_node("process", "data", default=[])
    """

    def __init__(
        self,
        *,
        transformer: Optional[StateTransformer] = None,
        max_snapshots: int = 50,
        max_history: int = 500,
    ) -> None:
        self._global_scope = StateScope_(StateScope.GLOBAL)
        self._node_scopes: Dict[str, StateScope_] = {}
        self._edge_states: Dict[str, Dict[str, Any]] = {}
        self._session_state: StateScope_ = StateScope_(StateScope.SESSION)
        self._transformer = transformer or StateTransformer()
        self._snapshots: List[StateSnapshot] = []
        self._max_snapshots = max_snapshots
        self._change_log: List[StateChange] = []
        self._max_history = max_history
        self._initialized = False

    @property
    def initialized(self) -> bool:
        """Return whether the state has been initialized."""
        return self._initialized

    @property
    def global_keys(self) -> Set[str]:
        """Return all global state keys."""
        return self._global_scope.keys

    @property
    def node_ids(self) -> Set[str]:
        """Return all node IDs with local state."""
        return set(self._node_scopes.keys())

    @property
    def change_count(self) -> int:
        """Return the number of recorded changes."""
        return len(self._change_log)

    @property
    def snapshot_count(self) -> int:
        """Return the number of stored snapshots."""
        return len(self._snapshots)

    def initialize(self, initial_state: Optional[Dict[str, Any]] = None) -> None:
        """Initialize the global state.

        Args:
            initial_state: Optional initial global state dictionary.
        """
        if initial_state:
            self._global_scope.update(initial_state)
        self._initialized = True
        logger.debug("GraphState initialized with %d global keys", self._global_scope.size)

    def register_node(self, node_id: str) -> None:
        """Register a node so it gets its own isolated scope.

        Args:
            node_id: The unique node identifier.
        """
        if node_id not in self._node_scopes:
            self._node_scopes[node_id] = StateScope_(StateScope.NODE, node_id)

    def unregister_node(self, node_id: str) -> None:
        """Remove a node's local scope."""
        self._node_scopes.pop(node_id, None)

    def _record_change(
        self,
        change_type: StateChangeType,
        scope: StateScope,
        key: str,
        old_value: Any,
        new_value: Any,
        node_id: Optional[str] = None,
    ) -> None:
        """Record a state change."""
        change = StateChange(
            change_type=change_type,
            scope=scope,
            node_id=node_id,
            key=key,
            old_value=old_value,
            new_value=new_value,
        )
        self._change_log.append(change)
        if len(self._change_log) > self._max_history:
            self._change_log = self._change_log[-self._max_history:]

    # --- Global state ---

    def get_global(self, key: str, default: Any = None) -> Any:
        """Get a value from global state."""
        return self._global_scope.get(key, default)

    def set_global(self, key: str, value: Any) -> None:
        """Set a value in global state."""
        old = self._global_scope.get(key)
        transformed = self._transformer.transform(key, value, {"scope": "global"})
        self._global_scope.set(key, transformed)
        change_type = StateChangeType.CREATE if old is None else StateChangeType.UPDATE
        self._record_change(change_type, StateScope.GLOBAL, key, old, transformed)

    def delete_global(self, key: str) -> bool:
        """Delete a key from global state."""
        if self._global_scope.is_locked(key):
            logger.warning("Cannot delete locked global key '%s'", key)
            return False
        old = self._global_scope.get(key)
        result = self._global_scope.delete(key)
        if result:
            self._record_change(StateChangeType.DELETE, StateScope.GLOBAL, key, old, None)
        return result

    def has_global(self, key: str) -> bool:
        """Check if a key exists in global state."""
        return self._global_scope.has(key)

    def lock_global(self, key: str) -> bool:
        """Lock a global key to prevent modification."""
        return self._global_scope.lock(key)

    def get_all_global(self) -> Dict[str, Any]:
        """Return a copy of all global state."""
        return self._global_scope.to_dict()

    # --- Node state ---

    def get_node(
        self, node_id: str, key: str, default: Any = None
    ) -> Any:
        """Get a value from a node's local state."""
        scope = self._node_scopes.get(node_id)
        if scope is None:
            return default
        return scope.get(key, default)

    def set_node(self, node_id: str, key: str, value: Any) -> None:
        """Set a value in a node's local state."""
        if node_id not in self._node_scopes:
            self.register_node(node_id)
        scope = self._node_scopes[node_id]
        old = scope.get(key)
        transformed = self._transformer.transform(
            key, value, {"scope": "node", "node_id": node_id}
        )
        scope.set(key, transformed)
        change_type = StateChangeType.CREATE if old is None else StateChangeType.UPDATE
        self._record_change(
            change_type, StateScope.NODE, key, old, transformed, node_id=node_id
        )

    def delete_node(self, node_id: str, key: str) -> bool:
        """Delete a key from a node's local state."""
        scope = self._node_scopes.get(node_id)
        if scope is None:
            return False
        old = scope.get(key)
        result = scope.delete(key)
        if result:
            self._record_change(
                StateChangeType.DELETE, StateScope.NODE, key, old, None, node_id=node_id
            )
        return result

    def has_node(self, node_id: str, key: str) -> bool:
        """Check if a key exists in a node's local state."""
        scope = self._node_scopes.get(node_id)
        return scope.has(key) if scope else False

    def get_all_node(self, node_id: str) -> Dict[str, Any]:
        """Return all state for a specific node."""
        scope = self._node_scopes.get(node_id)
        return scope.to_dict() if scope else {}

    def clear_node(self, node_id: str) -> None:
        """Clear all state for a specific node."""
        scope = self._node_scopes.get(node_id)
        if scope:
            scope.clear()

    # --- Edge state ---

    def get_edge(self, source: str, target: str, key: str, default: Any = None) -> Any:
        """Get a value from edge state."""
        edge_key = f"{source}->{target}"
        edge_data = self._edge_states.get(edge_key, {})
        return edge_data.get(key, default)

    def set_edge(self, source: str, target: str, key: str, value: Any) -> None:
        """Set a value in edge state."""
        edge_key = f"{source}->{target}"
        if edge_key not in self._edge_states:
            self._edge_states[edge_key] = {}
        self._edge_states[edge_key][key] = value

    def get_all_edge(self, source: str, target: str) -> Dict[str, Any]:
        """Return all state for a specific edge."""
        edge_key = f"{source}->{target}"
        return dict(self._edge_states.get(edge_key, {}))

    # --- Session state ---

    def get_session(self, key: str, default: Any = None) -> Any:
        """Get a value from session state."""
        return self._session_state.get(key, default)

    def set_session(self, key: str, value: Any) -> None:
        """Set a value in session state."""
        self._session_state.set(key, value)

    def get_all_session(self) -> Dict[str, Any]:
        """Return all session state."""
        return self._session_state.to_dict()

    # --- Unified access ---

    def get(
        self,
        key: str,
        *,
        scope: StateScope = StateScope.GLOBAL,
        node_id: Optional[str] = None,
        default: Any = None,
    ) -> Any:
        """Get a value with explicit scope.

        Args:
            key: The state key.
            scope: The scope to read from.
            node_id: Required for NODE scope.
            default: Default value if key not found.

        Returns:
            The value or default.
        """
        if scope == StateScope.GLOBAL:
            return self.get_global(key, default)
        elif scope == StateScope.NODE:
            if node_id is None:
                raise ValueError("node_id required for NODE scope")
            return self.get_node(node_id, key, default)
        elif scope == StateScope.SESSION:
            return self.get_session(key, default)
        return default

    def set(
        self,
        key: str,
        value: Any,
        *,
        scope: StateScope = StateScope.GLOBAL,
        node_id: Optional[str] = None,
    ) -> None:
        """Set a value with explicit scope.

        Args:
            key: The state key.
            value: The value to store.
            scope: The scope to write to.
            node_id: Required for NODE scope.
        """
        if scope == StateScope.GLOBAL:
            self.set_global(key, value)
        elif scope == StateScope.NODE:
            if node_id is None:
                raise ValueError("node_id required for NODE scope")
            self.set_node(node_id, key, value)
        elif scope == StateScope.SESSION:
            self.set_session(key, value)

    # --- Snapshots ---

    def create_snapshot(self, label: Optional[str] = None) -> StateSnapshot:
        """Create a point-in-time snapshot of all state.

        Args:
            label: Optional human-readable label.

        Returns:
            The created StateSnapshot.
        """
        snapshot = StateSnapshot(
            global_state=self._global_scope.to_dict(),
            node_states={
                nid: scope.to_dict()
                for nid, scope in self._node_scopes.items()
            },
            metadata={"label": label} if label else {},
        )
        self._snapshots.append(snapshot)
        if len(self._snapshots) > self._max_snapshots:
            self._snapshots = self._snapshots[-self._max_snapshots:]
        logger.debug("Created snapshot '%s'", snapshot.snapshot_id)
        return snapshot

    def restore_snapshot(self, snapshot: StateSnapshot) -> None:
        """Restore state from a snapshot.

        Args:
            snapshot: The snapshot to restore from.
        """
        self._global_scope.clear()
        self._global_scope.update(snapshot.global_state)
        self._node_scopes.clear()
        for nid, node_data in snapshot.node_states.items():
            scope = StateScope_(StateScope.NODE, nid)
            scope.update(node_data)
            self._node_scopes[nid] = scope
        logger.debug("Restored from snapshot '%s'", snapshot.snapshot_id)

    def get_snapshot(self, snapshot_id: str) -> Optional[StateSnapshot]:
        """Retrieve a snapshot by ID."""
        for snap in self._snapshots:
            if snap.snapshot_id == snapshot_id:
                return snap
        return None

    def list_snapshots(self) -> List[StateSnapshot]:
        """Return all stored snapshots."""
        return list(self._snapshots)

    def diff_snapshots(
        self,
        snap_a: StateSnapshot,
        snap_b: StateSnapshot,
    ) -> Dict[str, Any]:
        """Compute the difference between two snapshots.

        Args:
            snap_a: The earlier snapshot.
            snap_b: The later snapshot.

        Returns:
            Dictionary with keys: added, removed, modified.
        """
        result: Dict[str, Any] = {"added": {}, "removed": {}, "modified": {}}
        all_keys_a = set(snap_a.global_state.keys())
        all_keys_b = set(snap_b.global_state.keys())
        for key in all_keys_b - all_keys_a:
            result["added"][key] = snap_b.global_state[key]
        for key in all_keys_a - all_keys_b:
            result["removed"][key] = snap_a.global_state[key]
        for key in all_keys_a & all_keys_b:
            if snap_a.global_state[key] != snap_b.global_state[key]:
                result["modified"][key] = {
                    "old": snap_a.global_state[key],
                    "new": snap_b.global_state[key],
                }
        return result

    # --- Change log ---

    def get_change_log(
        self,
        *,
        scope: Optional[StateScope] = None,
        node_id: Optional[str] = None,
        limit: int = 50,
    ) -> List[StateChange]:
        """Get the change log with optional filters.

        Args:
            scope: Filter by scope.
            node_id: Filter by node ID.
            limit: Maximum number of changes to return.

        Returns:
            List of StateChange records.
        """
        changes = self._change_log
        if scope is not None:
            changes = [c for c in changes if c.scope == scope]
        if node_id is not None:
            changes = [c for c in changes if c.node_id == node_id]
        return changes[-limit:]

    def clear_change_log(self) -> None:
        """Clear the change log."""
        self._change_log.clear()

    # --- Reset ---

    def reset(self) -> None:
        """Reset all state to initial conditions."""
        self._global_scope.clear()
        self._node_scopes.clear()
        self._edge_states.clear()
        self._session_state.clear()
        self._snapshots.clear()
        self._change_log.clear()
        self._initialized = False
        logger.debug("GraphState reset")

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the complete state."""
        return {
            "global": self._global_scope.to_dict(),
            "nodes": {
                nid: scope.to_dict()
                for nid, scope in self._node_scopes.items()
            },
            "edges": dict(self._edge_states),
            "session": self._session_state.to_dict(),
            "snapshot_count": len(self._snapshots),
            "change_count": len(self._change_log),
        }

    def __repr__(self) -> str:
        return (
            f"GraphState(global={self._global_scope.size}, "
            f"nodes={len(self._node_scopes)}, "
            f"changes={len(self._change_log)})"
        )
