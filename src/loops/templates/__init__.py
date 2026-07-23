"""Reusable loop templates for the Multi-Agent Engineering System.

Provides pre-built loop patterns for common tasks like research,
code review, and debugging.
"""

from .research import (
    ResearchLoop,
    ResearchConfig,
    ResearchState,
    ResearchPhase,
    ResearchSource,
    ResearchFinding,
    SourceQuality,
)
from .code_review import (
    CodeReviewLoop,
    ReviewConfig,
    ReviewState,
    ReviewPhase,
    ReviewIssue,
    FileReview,
    ReviewSeverity,
    ReviewCategory,
)
from .debug import (
    DebugLoop,
    DebugConfig,
    DebugState,
    DebugPhase,
    Observation,
    Hypothesis,
    Experiment,
    RootCause,
    HypothesisStatus,
    ExperimentResult,
)

__all__ = [
    # Research
    "ResearchLoop",
    "ResearchConfig",
    "ResearchState",
    "ResearchPhase",
    "ResearchSource",
    "ResearchFinding",
    "SourceQuality",
    # Code Review
    "CodeReviewLoop",
    "ReviewConfig",
    "ReviewState",
    "ReviewPhase",
    "ReviewIssue",
    "FileReview",
    "ReviewSeverity",
    "ReviewCategory",
    # Debug
    "DebugLoop",
    "DebugConfig",
    "DebugState",
    "DebugPhase",
    "Observation",
    "Hypothesis",
    "Experiment",
    "RootCause",
    "HypothesisStatus",
    "ExperimentResult",
]
