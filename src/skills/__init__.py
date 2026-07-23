"""Skills module for the Multi-Agent Engineering System.

This module provides skill definition, loading, registry, matching,
composition, and execution capabilities.
"""

from .base import (
    MatchMode,
    SchemaType,
    SkillBuilder,
    SkillDefinition,
    SkillInputSchema,
    SkillMetadata,
    SkillOutputSchema,
    SkillPriority,
    SkillSchemaField,
    SkillStatus,
    SkillTrigger,
    TriggerType,
    compare_versions,
    compute_checksum,
    generate_skill_id,
    is_version_compatible,
    parse_version,
)

from .loader import (
    MarkdownFrontmatter,
    SkillDirectoryScanner,
    SkillFileLoader,
    SkillHotReloader,
    SkillMarkdownParser,
    SkillValidator,
)

from .registry import (
    DependencyResolver,
    SkillRegistry,
    SkillStatistics,
    SkillVersionManager,
    get_global_registry,
    set_global_registry,
)

from .matcher import (
    KeywordExtractor,
    MatchResult,
    MultiSkillRecommender,
    SemanticSimilarity,
    SkillMatcher,
    SkillScorer,
    TFIDFScorer,
    TriggerMatcher,
)

from .composer import (
    CompositionMode,
    CompositionResult,
    ConflictResolver,
    ConflictStrategy,
    DataFlow,
    SkillChainBuilder,
    SkillComposer,
    SkillMerger,
)

from .executor import (
    ExecutionHistory,
    ExecutionMiddleware,
    ExecutionRecord,
    ExecutionStatus,
    OutputValidator,
    ParameterSubstitutor,
    RetryHandler,
    RetryStrategy,
    SkillContext,
    SkillExecutor,
)

__all__ = [
    # Base types
    "MatchMode",
    "SchemaType",
    "SkillBuilder",
    "SkillDefinition",
    "SkillInputSchema",
    "SkillMetadata",
    "SkillOutputSchema",
    "SkillPriority",
    "SkillSchemaField",
    "SkillStatus",
    "SkillTrigger",
    "TriggerType",
    "compare_versions",
    "compute_checksum",
    "generate_skill_id",
    "is_version_compatible",
    "parse_version",
    
    # Loader
    "MarkdownFrontmatter",
    "SkillDirectoryScanner",
    "SkillFileLoader",
    "SkillHotReloader",
    "SkillMarkdownParser",
    "SkillValidator",
    
    # Registry
    "DependencyResolver",
    "SkillRegistry",
    "SkillStatistics",
    "SkillVersionManager",
    "get_global_registry",
    "set_global_registry",
    
    # Matcher
    "KeywordExtractor",
    "MatchResult",
    "MultiSkillRecommender",
    "SemanticSimilarity",
    "SkillMatcher",
    "SkillScorer",
    "TFIDFScorer",
    "TriggerMatcher",
    
    # Composer
    "CompositionMode",
    "CompositionResult",
    "ConflictResolver",
    "ConflictStrategy",
    "DataFlow",
    "SkillChainBuilder",
    "SkillComposer",
    "SkillMerger",
    
    # Executor
    "ExecutionHistory",
    "ExecutionMiddleware",
    "ExecutionRecord",
    "ExecutionStatus",
    "OutputValidator",
    "ParameterSubstitutor",
    "RetryHandler",
    "RetryStrategy",
    "SkillContext",
    "SkillExecutor",
]
