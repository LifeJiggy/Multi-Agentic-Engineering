"""
Summarization module for Multi-Agent Engineering System.

Provides conversation and document summarization capabilities.
"""

from .conversation import (
    ConversationSummarizer,
    SummaryConfig,
    SummaryResult,
    SummaryStrategy,
)
from .document import (
    DocumentSummarizer,
    DocumentSummaryConfig,
    DocumentSummaryResult,
    SummaryMethod,
    KeyPoint,
)

__all__ = [
    "ConversationSummarizer",
    "SummaryConfig",
    "SummaryResult",
    "SummaryStrategy",
    "DocumentSummarizer",
    "DocumentSummaryConfig",
    "DocumentSummaryResult",
    "SummaryMethod",
    "KeyPoint",
]
