"""
Memory module for Multi-Agent Engineering System.

Provides memory storage, vector backends, and consolidation capabilities.
"""

from .store import (
    HybridMemoryStore,
    MemoryEntry,
    MemoryQuery,
    MemoryStore,
    MemoryType,
    SearchResult as MemorySearchResult,
)
from .sqlite_backend import SQLiteMemoryStore
from .vector import VectorMemoryStore
from .consolidation import (
    ConsolidationConfig,
    ConsolidationResult,
    MemoryConsolidator,
    MergeStrategy,
)

__all__ = [
    "MemoryStore",
    "MemoryEntry",
    "MemoryQuery",
    "MemoryType",
    "MemorySearchResult",
    "HybridMemoryStore",
    "SQLiteMemoryStore",
    "VectorMemoryStore",
    "MemoryConsolidator",
    "ConsolidationConfig",
    "ConsolidationResult",
    "MergeStrategy",
]
