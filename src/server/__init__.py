"""
Multi-Agent Engineering System Server.

A production-grade FastAPI server providing APIs for prompt management,
agent orchestration, graph workflows, and evaluation pipelines.
"""

from .app import app, create_app

__all__ = ["app", "create_app"]
__version__ = "1.0.0"
