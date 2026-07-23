"""
API route modules for the Multi-Agent Engineering System server.

Each module defines an APIRouter with endpoint handlers for a specific domain.
"""

from .prompts import router as prompts_router
from .agents import router as agents_router
from .graphs import router as graphs_router
from .eval import router as eval_router

__all__ = ["prompts_router", "agents_router", "graphs_router", "eval_router"]
