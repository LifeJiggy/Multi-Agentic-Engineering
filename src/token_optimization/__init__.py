"""Token optimization module for the Multi-Agent Engineering System.

Provides token counting, context compression, response caching,
budget enforcement, cost estimation, and prompt optimization.
"""

from src.token_optimization.counter import (
    ModelTokenizer,
    ModelFamily,
    TokenCount,
    BatchTokenCount,
    TokenStats,
    count_tokens_simple,
    estimate_prompt_tokens,
    MODEL_FAMILY_MAP,
    CONTEXT_WINDOW_MAP,
)
from src.token_optimization.compressor import (
    TextCompressor,
    CompressionStrategy,
    CompressionResult,
    CompressionStats,
    auto_compress,
    compress_conversation,
)
from src.token_optimization.cache import (
    ExactMatchCache,
    SemanticCache,
    ResponseCache,
    CacheEntry,
    CacheStats,
    SemanticSimilarity,
    InvalidationPolicy,
    create_response_cache,
)
from src.token_optimization.budget import (
    BudgetTracker,
    BudgetExceededError,
    BudgetAlert,
    BudgetAlertLevel,
    BudgetRecord,
    BudgetSnapshot,
    EnforcementMode,
    create_budget_tracker,
)
from src.token_optimization.estimator import (
    ModelCostEstimator,
    ModelPricing,
    CostEstimate,
    CostComparison,
    ComparisonRow,
    BudgetImpact,
    OptimizationRecommendation,
    CostTier,
    quick_estimate,
    find_cheapest_model,
    DEFAULT_MODEL_PRICING,
)
from src.token_optimization.optimizer import (
    PromptOptimizer,
    OptimizationStrategy,
    OptimizationResult,
    RedundancyReport,
    FewShotCandidate,
    EfficiencyScore,
    optimize_prompt,
    detect_and_report,
    score_prompt,
)

__all__ = [
    # counter
    "ModelTokenizer",
    "ModelFamily",
    "TokenCount",
    "BatchTokenCount",
    "TokenStats",
    "count_tokens_simple",
    "estimate_prompt_tokens",
    "MODEL_FAMILY_MAP",
    "CONTEXT_WINDOW_MAP",
    # compressor
    "TextCompressor",
    "CompressionStrategy",
    "CompressionResult",
    "CompressionStats",
    "auto_compress",
    "compress_conversation",
    # cache
    "ExactMatchCache",
    "SemanticCache",
    "ResponseCache",
    "CacheEntry",
    "CacheStats",
    "SemanticSimilarity",
    "InvalidationPolicy",
    "create_response_cache",
    # budget
    "BudgetTracker",
    "BudgetExceededError",
    "BudgetAlert",
    "BudgetAlertLevel",
    "BudgetRecord",
    "BudgetSnapshot",
    "EnforcementMode",
    "create_budget_tracker",
    # estimator
    "ModelCostEstimator",
    "ModelPricing",
    "CostEstimate",
    "CostComparison",
    "ComparisonRow",
    "BudgetImpact",
    "OptimizationRecommendation",
    "CostTier",
    "quick_estimate",
    "find_cheapest_model",
    "DEFAULT_MODEL_PRICING",
    # optimizer
    "PromptOptimizer",
    "OptimizationStrategy",
    "OptimizationResult",
    "RedundancyReport",
    "FewShotCandidate",
    "EfficiencyScore",
    "optimize_prompt",
    "detect_and_report",
    "score_prompt",
]
