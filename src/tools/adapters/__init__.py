"""
Third-party tool adapters.

Each adapter wraps an external coding agent or IDE integration and exposes
it through the :class:`~tools.base.BaseTool` interface so the executor and
registry can manage it uniformly.
"""

from .claude_code import ClaudeCodeAdapter
from .codex import CodexAdapter
from .opencode import OpenCodeAdapter
from .cursor import CursorAdapter
from .copilot import CopilotAdapter
from .aider import AiderAdapter
from .cline import ClineAdapter
from .continue_dev import ContinueAdapter
from .windsurf import WindsurfAdapter
from .sourcegraph import SourcegraphAdapter
from .devin import DevinAdapter
from .swe_agent import SWEAgentAdapter
from .auto_coder import AutoCodeRoverAdapter
from .openhands import OpenHandsAdapter
from .agentless import AgentlessAdapter

__all__ = [
    "ClaudeCodeAdapter",
    "CodexAdapter",
    "OpenCodeAdapter",
    "CursorAdapter",
    "CopilotAdapter",
    "AiderAdapter",
    "ClineAdapter",
    "ContinueAdapter",
    "WindsurfAdapter",
    "SourcegraphAdapter",
    "DevinAdapter",
    "SWEAgentAdapter",
    "AutoCodeRoverAdapter",
    "OpenHandsAdapter",
    "AgentlessAdapter",
]
