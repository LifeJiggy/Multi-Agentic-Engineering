"""
Template sub-package for system prompts, few-shot examples, CoT, and persona configs.
"""

from src.prompts.templates.system import SystemPromptManager
from src.prompts.templates.few_shot import FewShotManager
from src.prompts.templates.cot import CoTTemplates
from src.prompts.templates.persona import PersonaManager

__all__ = [
    "SystemPromptManager",
    "FewShotManager",
    "CoTTemplates",
    "PersonaManager",
]
