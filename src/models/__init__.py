"""Models module — LLM provider implementations and routing infrastructure.

Provides adapters for 15+ LLM providers (Claude, OpenAI, Gemini, Mistral,
Llama, DeepSeek, Qwen, Cohere, Grok, Together, Ollama), a central model
registry, an intelligent routing layer, and a fallback chain with automatic
retry and provider failover.

Usage::

    from src.models import ClaudeProvider, OpenAIProvider, ModelRouter

    provider = ClaudeProvider(model="claude-3-5-sonnet-20241022")
    response = await provider.generate([Message.user("Hello")])
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

# Re-export base abstractions
from .base import (
    BaseModelProvider,
    CircuitBreaker,
    ContentPart,
    ContentType,
    CostInfo,
    FinishReason,
    HealthStatus,
    Message,
    MessageList,
    ModelInfo,
    ModelResponse,
    ProviderStatus,
    RateLimitError,
    StreamChunk,
    TokenBucket,
    ToolDefinition,
    ToolList,
    Usage,
    # Error hierarchy
    AuthenticationError,
    ContentPolicyError,
    InvalidRequestError,
    ModelError,
    ProviderUnavailableError,
    TimeoutError,
    TokenLimitError,
    ToolExecutionError,
)

# Provider adapters
from .claude import ClaudeProvider, list_claude_models, get_claude_model_info
from .openai import OpenAIProvider, list_openai_models, get_openai_model_info
from .gemini import GeminiProvider, list_gemini_models, get_gemini_model_info
from .mistral import MistralProvider, list_mistral_models, get_mistral_model_info
from .llama import LlamaProvider, list_llama_models, get_llama_model_info
from .deepseek import DeepSeekProvider, list_deepseek_models, get_deepseek_model_info
from .qwen import QwenProvider, list_qwen_models, get_qwen_model_info
from .cohere import CohereProvider, list_cohere_models, get_cohere_model_info
from .grok import GrokProvider, list_grok_models, get_grok_model_info
from .together import TogetherProvider, list_together_models, get_together_model_info
from .ollama import OllamaProvider, list_ollama_models

# Infrastructure
from .registry import (
    ModelRegistry,
    ModelPricing,
    ModelConstraints,
    ModelHealth,
    RegisteredModel,
    Capability,
    HealthState,
    create_default_registry,
)
from .router import (
    ModelRouter,
    LoadBalancer,
    RouteRule,
    RouteDecision,
    TaskType,
    RoutingStrategy,
    LoadBalanceAlgorithm,
    create_balanced_router,
    create_cost_optimized_router,
    create_quality_router,
)
from .fallback import (
    FallbackChain,
    RateLimitDetector,
    FallbackResult,
    FallbackStrategy,
    RetryPolicy,
    create_fallback_chain,
)

logger = logging.getLogger(__name__)

__all__ = [
    # Base
    "BaseModelProvider",
    "Message",
    "MessageList",
    "ToolDefinition",
    "ToolList",
    "ModelResponse",
    "ModelInfo",
    "StreamChunk",
    "HealthStatus",
    "Usage",
    "CostInfo",
    "ContentPart",
    "ContentType",
    "FinishReason",
    "ProviderStatus",
    "CircuitBreaker",
    "TokenBucket",
    # Errors
    "ModelError",
    "AuthenticationError",
    "RateLimitError",
    "TokenLimitError",
    "ContentPolicyError",
    "ProviderUnavailableError",
    "TimeoutError",
    "InvalidRequestError",
    "ToolExecutionError",
    # Providers
    "ClaudeProvider",
    "OpenAIProvider",
    "GeminiProvider",
    "MistralProvider",
    "LlamaProvider",
    "DeepSeekProvider",
    "QwenProvider",
    "CohereProvider",
    "GrokProvider",
    "TogetherProvider",
    "OllamaProvider",
    # Model lists
    "list_claude_models",
    "list_openai_models",
    "list_gemini_models",
    "list_mistral_models",
    "list_llama_models",
    "list_deepseek_models",
    "list_qwen_models",
    "list_cohere_models",
    "list_grok_models",
    "list_together_models",
    "list_ollama_models",
    # Registry
    "ModelRegistry",
    "RegisteredModel",
    "ModelPricing",
    "ModelConstraints",
    "ModelHealth",
    "Capability",
    "HealthState",
    "create_default_registry",
    # Router
    "ModelRouter",
    "LoadBalancer",
    "RouteRule",
    "RouteDecision",
    "TaskType",
    "RoutingStrategy",
    "LoadBalanceAlgorithm",
    "create_balanced_router",
    "create_cost_optimized_router",
    "create_quality_router",
    # Fallback
    "FallbackChain",
    "RateLimitDetector",
    "FallbackResult",
    "FallbackStrategy",
    "RetryPolicy",
    "create_fallback_chain",
]

# Provider class registry for dynamic lookup
PROVIDER_CLASSES: Dict[str, type] = {
    "anthropic": ClaudeProvider,
    "openai": OpenAIProvider,
    "google": GeminiProvider,
    "mistral": MistralProvider,
    "meta": LlamaProvider,
    "deepseek": DeepSeekProvider,
    "alibaba": QwenProvider,
    "cohere": CohereProvider,
    "xai": GrokProvider,
    "together": TogetherProvider,
    "ollama": OllamaProvider,
}

PROVIDER_MODEL_LISTERS = {
    "anthropic": list_claude_models,
    "openai": list_openai_models,
    "google": list_gemini_models,
    "mistral": list_mistral_models,
    "meta": list_llama_models,
    "deepseek": list_deepseek_models,
    "alibaba": list_qwen_models,
    "cohere": list_cohere_models,
    "xai": list_grok_models,
    "together": list_together_models,
    "ollama": list_ollama_models,
}


def get_provider_class(name: str) -> Optional[type]:
    """Look up a provider class by name."""
    return PROVIDER_CLASSES.get(name)


def list_all_providers() -> List[str]:
    """Return names of all registered providers."""
    return list(PROVIDER_CLASSES.keys())


def list_all_models() -> List[ModelInfo]:
    """Return model info for all providers."""
    models: List[ModelInfo] = []
    for lister in PROVIDER_MODEL_LISTERS.values():
        try:
            models.extend(lister())
        except Exception:
            pass
    return models


def create_provider(
    provider_name: str,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    **kwargs: Any,
) -> BaseModelProvider:
    """Factory to create a provider by name."""
    cls = PROVIDER_CLASSES.get(provider_name)
    if cls is None:
        raise ValueError(
            f"Unknown provider: {provider_name}. "
            f"Available: {', '.join(PROVIDER_CLASSES.keys())}"
        )
    return cls(api_key=api_key, model=model, **kwargs)  # type: ignore


logger.info(
    "Models module loaded: %d providers, %d total models",
    len(PROVIDER_CLASSES),
    len(list_all_models()),
)
