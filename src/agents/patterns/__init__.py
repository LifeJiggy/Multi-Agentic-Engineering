"""Agent patterns package for the Multi-Agent Engineering System.

Provides reusable agent patterns for common workflows: research,
code generation, code review, and debugging.
"""

from src.agents.patterns.researcher import ResearchPattern
from src.agents.patterns.coder import CoderPattern
from src.agents.patterns.reviewer import ReviewerPattern
from src.agents.patterns.debugger import DebugPattern

__all__ = [
    "ResearchPattern",
    "CoderPattern",
    "ReviewerPattern",
    "DebugPattern",
]
