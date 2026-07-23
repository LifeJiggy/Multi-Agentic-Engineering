"""Registry for models, tools, agents, and other pluggable components."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Type


class Registry:
    """Generic registry for storing and retrieving named components."""

    def __init__(self, name: str = "default") -> None:
        self.name = name
        self._items: Dict[str, Any] = {}
        self._metadata: Dict[str, Dict[str, Any]] = {}

    def register(self, key: str, item: Any, **metadata: Any) -> None:
        """Register an item with a key."""
        self._items[key] = item
        self._metadata[key] = metadata

    def get(self, key: str) -> Optional[Any]:
        """Retrieve an item by key."""
        return self._items.get(key)

    def has(self, key: str) -> bool:
        """Check if a key is registered."""
        return key in self._items

    def list_keys(self) -> List[str]:
        """List all registered keys."""
        return list(self._items.keys())

    def list_items(self) -> Dict[str, Any]:
        """List all registered items."""
        return dict(self._items)

    def get_metadata(self, key: str) -> Dict[str, Any]:
        """Get metadata for a registered item."""
        return self._metadata.get(key, {})

    def unregister(self, key: str) -> bool:
        """Remove an item from the registry."""
        if key in self._items:
            del self._items[key]
            self._metadata.pop(key, None)
            return True
        return False

    def clear(self) -> None:
        """Clear all registered items."""
        self._items.clear()
        self._metadata.clear()

    def __len__(self) -> int:
        return len(self._items)

    def __contains__(self, key: str) -> bool:
        return key in self._items

    def __repr__(self) -> str:
        return f"Registry(name={self.name!r}, items={len(self._items)})"


# Global registries
model_registry = Registry(name="models")
tool_registry = Registry(name="tools")
agent_registry = Registry(name="agents")
graph_registry = Registry(name="graphs")
prompt_registry = Registry(name="prompts")
