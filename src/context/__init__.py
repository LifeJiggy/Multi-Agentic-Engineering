"""
Context module for Multi-Agent Engineering System.

Provides context window management, assembly, eviction, RAG pipelines,
summarization, and memory backends.
"""

from .manager import (
    AssemblyResult,
    ContextBudget,
    ContextItem,
    ContextWindowManager,
    ContentPriority,
    SourceType,
    TokenCounter,
)
from .assembly import (
    AssemblyConfig,
    AssemblyOutput,
    AssemblyStrategy,
    ContextAssembler,
    ContentDeduplicator,
    SlotAllocation,
    SlotType,
    TokenEstimator,
)
from .eviction import (
    EvictableItem,
    EvictionPolicies,
    EvictionPolicy,
    EvictionReason,
    EvictionResult,
    EvictionStrategy,
    HybridEvictor,
    TokenAwareEvictor,
)

__all__ = [
    "AssemblyResult",
    "ContextBudget",
    "ContextItem",
    "ContextWindowManager",
    "ContentPriority",
    "SourceType",
    "TokenCounter",
    "AssemblyConfig",
    "AssemblyOutput",
    "AssemblyStrategy",
    "ContextAssembler",
    "ContentDeduplicator",
    "SlotAllocation",
    "SlotType",
    "TokenEstimator",
    "EvictableItem",
    "EvictionPolicies",
    "EvictionPolicy",
    "EvictionReason",
    "EvictionResult",
    "EvictionStrategy",
    "HybridEvictor",
    "TokenAwareEvictor",
]
