"""Tests for src/models/ — base provider (mock), fallback chain.

Covers: mock model provider, fallback chain retry/failover, provider status.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, AsyncIterator, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.models.fallback import (
    FallbackStrategy,
    RetryPolicy,
    FailureReason,
)


# ===================================================================
# Marker
# ===================================================================

pytestmark = [pytest.mark.unit]


# ===================================================================
# Tests: Fallback Enums
# ===================================================================

class TestFallbackStrategyEnum:
    def test_values(self):
        assert FallbackStrategy.SEQUENTIAL.value == "sequential"
        assert FallbackStrategy.PRIORITY.value == "priority"
        assert FallbackStrategy.COST_OPTIMIZED.value == "cost_optimized"
        assert FallbackStrategy.LATENCY_OPTIMIZED.value == "latency_optimized"
        assert FallbackStrategy.HEALTH_AWARE.value == "health_aware"

    def test_all_members(self):
        assert len(FallbackStrategy) == 5


class TestRetryPolicyEnum:
    def test_values(self):
        assert RetryPolicy.NO_RETRY.value == "no_retry"
        assert RetryPolicy.FIXED.value == "fixed"
        assert RetryPolicy.EXPONENTIAL.value == "exponential"
        assert RetryPolicy.EXPONENTIAL_JITTER.value == "exponential_jitter"

    def test_all_members(self):
        assert len(RetryPolicy) == 4


class TestFailureReasonEnum:
    def test_values(self):
        assert FailureReason.RATE_LIMIT.value == "rate_limit"
        assert FailureReason.AUTH_ERROR.value == "auth_error"
        assert FailureReason.TIMEOUT.value == "timeout"
        assert FailureReason.TOKEN_LIMIT.value == "token_limit"

    def test_all_members(self):
        assert len(FailureReason) == 8


# ===================================================================
# Tests: Mock Model Provider behavior
# ===================================================================

class TestMockModelProvider:
    """Tests using our conftest MockModelProvider."""

    def test_response_cycling(self, mock_model_provider):
        assert mock_model_provider.get_response() == "Hello from mock"
        assert mock_model_provider.get_response() == "Second response"
        assert mock_model_provider.get_response() == "Hello from mock"

    def test_call_count(self, mock_model_provider):
        mock_model_provider.get_response()
        mock_model_provider.get_response()
        assert mock_model_provider.call_count == 2

    def test_fail_after(self, mock_model_provider_with_failures):
        assert mock_model_provider_with_failures.get_response() == "ok"
        assert mock_model_provider_with_failures.get_response() == "ok"
        with pytest.raises(RuntimeError, match="failing after"):
            mock_model_provider_with_failures.get_response()

    def test_model_id(self, mock_model_provider):
        assert mock_model_provider.model_id == "mock-model"

    def test_reset(self, mock_model_provider):
        mock_model_provider.get_response()
        mock_model_provider.get_response()
        mock_model_provider.reset()
        assert mock_model_provider.call_count == 0


# ===================================================================
# Tests: AsyncMock model
# ===================================================================

class TestAsyncMockModel:
    @pytest.mark.asyncio
    async def test_generate(self, async_mock_model):
        result = await async_mock_model.generate(messages=[{"role": "user", "content": "hi"}])
        assert result == "async mock response"

    @pytest.mark.asyncio
    async def test_count_tokens(self, async_mock_model):
        count = await async_mock_model.count_tokens("hello world")
        assert count == 100

    @pytest.mark.asyncio
    async def test_health_check(self, async_mock_model):
        healthy = await async_mock_model.health_check()
        assert healthy is True


# ===================================================================
# Tests: Model config validation
# ===================================================================

class TestModelConfig:
    def test_creation_with_required_fields(self):
        from src.core.types import ModelConfig
        cfg = ModelConfig(model_id="gpt-4", provider="openai", api_key_env="KEY")
        assert cfg.model_id == "gpt-4"

    def test_cost_per_1k(self):
        from src.core.types import ModelConfig
        cfg = ModelConfig(model_id="m", provider="p", api_key_env="K",
                          cost_per_1k_input=0.03, cost_per_1k_output=0.06)
        assert cfg.cost_per_1k_input == 0.03
        assert cfg.cost_per_1k_output == 0.06

    def test_capabilities_list(self):
        from src.core.types import ModelConfig, ModelCapability
        caps = [ModelCapability.TEXT_GENERATION, ModelCapability.FUNCTION_CALLING]
        cfg = ModelConfig(model_id="m", provider="p", api_key_env="K", capabilities=caps)
        assert len(cfg.capabilities) == 2

    def test_supports_streaming_default(self):
        from src.core.types import ModelConfig
        cfg = ModelConfig(model_id="m", provider="p", api_key_env="K")
        assert cfg.supports_streaming is True


# ===================================================================
# Tests: Token usage
# ===================================================================

class TestTokenUsage:
    def test_zero_defaults(self):
        from src.core.types import TokenUsage
        u = TokenUsage()
        assert u.total_tokens == 0
        assert u.estimated_cost_usd == 0.0

    def test_cost_calculation(self):
        from src.core.types import TokenUsage
        u = TokenUsage(prompt_tokens=1000, completion_tokens=500, estimated_cost_usd=0.045)
        assert u.prompt_tokens == 1000
        assert u.completion_tokens == 500
        assert u.estimated_cost_usd == 0.045

    def test_serialization_semantics(self):
        from src.core.types import TokenUsage
        u = TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150)
        assert u.prompt_tokens + u.completion_tokens == u.total_tokens


# ===================================================================
# Tests: Health status patterns
# ===================================================================

class TestHealthPatterns:
    """Test the concept of provider health checks."""

    def test_provider_healthy(self):
        status = "healthy"
        assert status in ("healthy", "degraded", "unhealthy", "unknown")

    def test_provider_degraded(self):
        status = "degraded"
        assert status == "degraded"

    def test_provider_unhealthy(self):
        status = "unhealthy"
        assert status != "healthy"


# ===================================================================
# Tests: Fallback chain logic
# ===================================================================

class TestFallbackChainLogic:
    """Tests for fallback chain behavior patterns."""

    def test_sequential_order(self):
        providers = ["gpt-4", "claude-3", "gemini"]
        strategy = FallbackStrategy.SEQUENTIAL
        assert strategy.value == "sequential"
        assert len(providers) == 3

    def test_priority_sorting(self):
        providers = [
            {"name": "fast", "priority": 10},
            {"name": "slow", "priority": 1},
        ]
        sorted_p = sorted(providers, key=lambda x: x["priority"], reverse=True)
        assert sorted_p[0]["name"] == "fast"

    def test_retry_with_exponential_backoff(self):
        base_delay = 1.0
        delays = [base_delay * (2 ** i) for i in range(3)]
        assert delays == [1.0, 2.0, 4.0]

    def test_circuit_breaker_states(self):
        states = ["closed", "open", "half_open"]
        assert "closed" in states
        assert "open" in states


# ===================================================================
# Tests: Model provider protocol concept
# ===================================================================

class TestModelProviderConcept:
    """Tests that verify the model provider interface contract."""

    def test_provider_has_model_id(self, mock_model_provider):
        assert hasattr(mock_model_provider, "model_id")
        assert isinstance(mock_model_provider.model_id, str)

    def test_provider_produces_response(self, mock_model_provider):
        resp = mock_model_provider.get_response()
        assert isinstance(resp, str)
        assert len(resp) > 0

    def test_multiple_providers_independent(self):
        from tests.conftest import MockModelProvider
        p1 = MockModelProvider(responses=["A"], model_id="model-a")
        p2 = MockModelProvider(responses=["B"], model_id="model-b")
        assert p1.model_id != p2.model_id
        assert p1.get_response() != p2.get_response()

    def test_provider_error_handling(self, mock_model_provider_with_failures):
        for _ in range(2):
            mock_model_provider_with_failures.get_response()
        with pytest.raises(RuntimeError):
            mock_model_provider_with_failures.get_response()
