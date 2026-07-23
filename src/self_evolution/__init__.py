"""
Self-evolution module for the Multi-Agent Engineering System.

Provides self-improving capabilities through feedback collection,
auto-optimisation, knowledge accumulation, performance tracking,
rule generation, and version management.
"""

from .engine import EvolutionConfig, EvolutionEngine, EvolutionPhase, EvolutionStrategy
from .feedback import (
    FeedbackCollector,
    FeedbackItem,
    FeedbackPattern,
    FeedbackType,
    SentimentAnalyser,
    SentimentLabel,
)
from .knowledge import KnowledgeAccumulator, KnowledgeItem, KnowledgeType
from .metrics import PerformanceTracker, TrendDirection, TrendResult
from .optimizer import AutoOptimizer, ABTest, OptimisationResult, Strategy
from .rules import Rule, RuleGenerator, RuleScope, RuleStatus
from .versioning import ArtifactVersioner, ArtifactVersion, DiffResult, Stage

__all__ = [
    # engine
    "EvolutionEngine",
    "EvolutionConfig",
    "EvolutionPhase",
    "EvolutionStrategy",
    # feedback
    "FeedbackCollector",
    "FeedbackItem",
    "FeedbackPattern",
    "FeedbackType",
    "SentimentAnalyser",
    "SentimentLabel",
    # knowledge
    "KnowledgeAccumulator",
    "KnowledgeItem",
    "KnowledgeType",
    # metrics
    "PerformanceTracker",
    "TrendDirection",
    "TrendResult",
    # optimizer
    "AutoOptimizer",
    "ABTest",
    "OptimisationResult",
    "Strategy",
    # rules
    "Rule",
    "RuleGenerator",
    "RuleScope",
    "RuleStatus",
    # versioning
    "ArtifactVersioner",
    "ArtifactVersion",
    "DiffResult",
    "Stage",
]
