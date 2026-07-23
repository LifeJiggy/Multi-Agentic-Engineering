"""Shared fixtures for the Multi-Agent Engineering System test suite.

Provides reusable test infrastructure: ConfigManager, MemoryManager,
StorageFactory, mock model provider, mock tool, sample data generators,
and temp directory cleanup.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Project imports
# ---------------------------------------------------------------------------
from src.core.config import ConfigManager, ConfigFormat, ConfigSchema
from src.core.registry import Registry
from src.core.types import (
    AgentConfig,
    AgentState,
    Checkpoint,
    Event,
    EvalResult,
    GraphConfig,
    GraphNodeStatus,
    LoopConfig,
    LoopState,
    ModelCapability,
    ModelConfig,
    SafetyLevel,
    TokenUsage,
    ToolConfig,
    ToolStatus,
)
from src.agents.base import (
    AgentConfig as BaseAgentConfig,
    AgentResult,
    AgentState as BaseAgentState,
    BaseAgent,
    BudgetEnforcer,
    CheckpointData,
    EventBus,
    EventPayload,
)
from src.memory.manager import MemoryManager


# ---------------------------------------------------------------------------
# Temp directory fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def tmp_dir():
    """Create a temporary directory and clean up after the test."""
    path = Path(tempfile.mkdtemp(prefix="maes_test_"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def checkpoint_dir(tmp_dir):
    """A dedicated temporary directory for checkpoint files."""
    cp_dir = tmp_dir / "checkpoints"
    cp_dir.mkdir()
    return cp_dir


@pytest.fixture
def config_dir(tmp_dir):
    """A temporary directory for config files."""
    cfg_dir = tmp_dir / "configs"
    cfg_dir.mkdir()
    return cfg_dir


# ---------------------------------------------------------------------------
# Config fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def config_manager(config_dir):
    """A fresh ConfigManager with a temp base directory."""
    return ConfigManager(base_dir=str(config_dir), environment="test")


@pytest.fixture
def sample_config_data():
    """Sample configuration dictionary for tests."""
    return {
        "app": {
            "name": "maes-test",
            "version": "0.1.0",
        },
        "models": {
            "default": "gpt-4o",
            "providers": {
                "openai": {
                    "api_key_env": "OPENAI_API_KEY",
                    "base_url": "https://api.openai.com/v1",
                },
            },
        },
        "agents": {
            "max_steps": 50,
            "token_budget": 100000,
        },
        "loop": {
            "max_iterations": 100,
            "checkpoint_interval": 5,
        },
    }


@pytest.fixture
def json_config_file(config_dir, sample_config_data):
    """Write a JSON config file and return its path."""
    path = config_dir / "test_config.json"
    path.write_text(json.dumps(sample_config_data, indent=2), encoding="utf-8")
    return path


@pytest.fixture
def env_config_file(config_dir):
    """Write an .env-style config file."""
    path = config_dir / "test.env"
    content = (
        "APP_NAME=maes-test\n"
        "DEBUG=true\n"
        "MAX_RETRIES=3\n"
        "LEARNING_RATE=0.001\n"
        "EMPTY_VAR=\n"
    )
    path.write_text(content, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Registry fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def registry():
    """A fresh, empty Registry instance."""
    return Registry(name="test_registry")


@pytest.fixture
def populated_registry(registry):
    """A Registry pre-populated with sample items."""
    registry.register("item_a", {"value": 1}, tag="alpha")
    registry.register("item_b", {"value": 2}, tag="beta")
    registry.register("item_c", {"value": 3}, tag="gamma")
    return registry


# ---------------------------------------------------------------------------
# Memory fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def memory_manager():
    """A fresh MemoryManager instance."""
    return MemoryManager()


# ---------------------------------------------------------------------------
# Mock model provider
# ---------------------------------------------------------------------------

class MockModelProvider:
    """A mock LLM provider for testing."""

    def __init__(
        self,
        responses: Optional[List[str]] = None,
        model_id: str = "mock-model",
        fail_after: int = 0,
    ):
        self._responses = responses or ["Mock response"]
        self._call_index = 0
        self._model_id = model_id
        self._fail_after = fail_after
        self._call_count = 0

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def call_count(self) -> int:
        return self._call_count

    def get_response(self) -> str:
        if self._fail_after and self._call_count >= self._fail_after:
            raise RuntimeError(f"Mock provider failing after {self._fail_after} calls")
        resp = self._responses[self._call_index % len(self._responses)]
        self._call_index += 1
        self._call_count += 1
        return resp

    def reset(self) -> None:
        self._call_index = 0
        self._call_count = 0


@pytest.fixture
def mock_model_provider():
    """A basic mock model provider."""
    return MockModelProvider(responses=["Hello from mock", "Second response"])


@pytest.fixture
def mock_model_provider_with_failures():
    """A mock provider that fails after 2 calls."""
    return MockModelProvider(responses=["ok", "ok"], fail_after=2)


# ---------------------------------------------------------------------------
# Mock tool
# ---------------------------------------------------------------------------

class MockTool:
    """A mock tool for testing agent-tool interactions."""

    def __init__(
        self,
        name: str = "mock_tool",
        description: str = "A mock tool for testing",
        return_value: str = "mock_result",
        fail: bool = False,
        delay: float = 0.0,
    ):
        self._name = name
        self._description = description
        self._return_value = return_value
        self._fail = fail
        self._delay = delay
        self._call_count = 0
        self._call_args: List[Dict[str, Any]] = []

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return self._description

    @property
    def call_count(self) -> int:
        return self._call_count

    def run(self, **kwargs: Any) -> str:
        self._call_count += 1
        self._call_args.append(kwargs)
        if self._delay > 0:
            time.sleep(self._delay)
        if self._fail:
            raise RuntimeError(f"MockTool '{self._name}' deliberately failed")
        return self._return_value

    def to_schema(self) -> Dict[str, Any]:
        return {
            "name": self._name,
            "description": self._description,
            "parameters": {},
        }

    def reset(self) -> None:
        self._call_count = 0
        self._call_args.clear()


@pytest.fixture
def mock_tool():
    """A basic mock tool."""
    return MockTool()


@pytest.fixture
def failing_mock_tool():
    """A mock tool that always raises an error."""
    return MockTool(name="failing_tool", fail=True)


@pytest.fixture
def mock_tools():
    """A list of mock tools with different names."""
    return [
        MockTool(name="search", return_value="search_results"),
        MockTool(name="calculator", return_value="42"),
        MockTool(name="file_reader", return_value="file_contents"),
    ]


# ---------------------------------------------------------------------------
# Sample data generators
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_token_usage():
    """Generate a sample TokenUsage."""
    return TokenUsage(
        prompt_tokens=500,
        completion_tokens=200,
        total_tokens=700,
        estimated_cost_usd=0.021,
    )


@pytest.fixture
def sample_model_config():
    """Generate a sample ModelConfig."""
    return ModelConfig(
        model_id="gpt-4o",
        provider="openai",
        api_key_env="OPENAI_API_KEY",
        base_url="https://api.openai.com/v1",
        max_context_window=128000,
        supports_streaming=True,
        supports_function_calling=True,
        capabilities=[ModelCapability.TEXT_GENERATION, ModelCapability.CODE_GENERATION],
        cost_per_1k_input=0.005,
        cost_per_1k_output=0.015,
    )


@pytest.fixture
def sample_tool_config():
    """Generate a sample ToolConfig."""
    return ToolConfig(
        tool_id="web_search",
        name="WebSearch",
        description="Search the web for information",
        capabilities=["search", "url_fetch"],
        timeout_seconds=30.0,
        max_retries=3,
    )


@pytest.fixture
def sample_agent_config():
    """Generate a sample AgentConfig."""
    return AgentConfig(
        agent_id="agent_001",
        name="research_agent",
        model_id="gpt-4o",
        system_prompt="You are a research assistant.",
        max_steps=50,
        token_budget=100000,
        time_budget_seconds=300.0,
        tools=["web_search", "calculator"],
        temperature=0.7,
    )


@pytest.fixture
def sample_loop_config():
    """Generate a sample LoopConfig."""
    return LoopConfig(
        loop_id="loop_001",
        max_iterations=100,
        token_budget=500000,
        time_budget_seconds=600.0,
        checkpoint_interval=5,
        retry_max=3,
        circuit_breaker_threshold=5,
    )


@pytest.fixture
def sample_graph_config():
    """Generate a sample GraphConfig."""
    return GraphConfig(
        graph_id="graph_001",
        name="research_pipeline",
        description="Multi-step research workflow",
        max_concurrent_nodes=4,
        node_timeout_seconds=120.0,
        graph_timeout_seconds=600.0,
        retry_policy="exponential",
    )


@pytest.fixture
def sample_event():
    """Generate a sample Event."""
    return Event(
        event_id=str(uuid.uuid4()),
        source="test_source",
        event_type="test_event",
        data={"key": "value"},
    )


@pytest.fixture
def sample_checkpoint():
    """Generate a sample Checkpoint."""
    return Checkpoint(
        checkpoint_id=str(uuid.uuid4()),
        state={"step": 5, "result": "partial"},
        metadata={"agent": "test_agent"},
    )


@pytest.fixture
def sample_eval_result():
    """Generate a sample EvalResult."""
    return EvalResult(
        task_id="task_001",
        score=0.85,
        metrics={"relevance": 0.9, "accuracy": 0.8},
        latency_ms=150.0,
        token_usage=TokenUsage(prompt_tokens=500, completion_tokens=200, total_tokens=700),
    )


@pytest.fixture
def sample_conversation():
    """Generate a sample conversation history."""
    return [
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "What is Python?"},
        {"role": "assistant", "content": "Python is a programming language."},
        {"role": "user", "content": "What are its main features?"},
        {"role": "assistant", "content": "Python features include simplicity, readability, and a vast ecosystem."},
    ]


# ---------------------------------------------------------------------------
# Agent fixtures
# ---------------------------------------------------------------------------

class SimpleTestAgent(BaseAgent):
    """Minimal concrete agent for testing BaseAgent lifecycle."""

    def __init__(self, config=None, max_run_steps=3, response_fn=None):
        super().__init__(config)
        self._max_run_steps = max_run_steps
        self._response_fn = response_fn or (lambda obs: f"thought about: {obs}")
        self._action_results: List[str] = []

    def think(self, observation: str) -> str:
        return self._response_fn(observation)

    def act(self, thought: str) -> str:
        result = f"action({thought})"
        self._action_results.append(result)
        return result

    def should_continue(self) -> bool:
        if super().should_continue() is False:
            return False
        return self._step < self._max_run_steps


@pytest.fixture
def simple_agent():
    """A SimpleTestAgent configured for short runs."""
    config = BaseAgentConfig(name="test_agent", max_steps=10, max_tokens=50000)
    return SimpleTestAgent(config=config, max_run_steps=3)


@pytest.fixture
def agent_event_bus():
    """A fresh EventBus for agent event tests."""
    return EventBus(max_history=1000)


@pytest.fixture
def budget_enforcer():
    """A BudgetEnforcer with moderate limits."""
    return BudgetEnforcer(max_tokens=10000, max_time_seconds=60.0, agent_id="test")


# ---------------------------------------------------------------------------
# Async mock helpers
# ---------------------------------------------------------------------------

@pytest.fixture
def async_mock_model():
    """An async mock model provider."""
    mock = AsyncMock()
    mock.generate = AsyncMock(return_value="async mock response")
    mock.count_tokens = AsyncMock(return_value=100)
    mock.health_check = AsyncMock(return_value=True)
    return mock


# ---------------------------------------------------------------------------
# Path fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_file(tmp_dir):
    """Create a sample text file for file operations tests."""
    file_path = tmp_dir / "sample.txt"
    file_path.write_text("Hello, World!\nThis is a test file.\nLine three.", encoding="utf-8")
    return file_path


@pytest.fixture
def sample_json_file(tmp_dir):
    """Create a sample JSON file."""
    file_path = tmp_dir / "data.json"
    data = {"users": [{"id": 1, "name": "Alice"}, {"id": 2, "name": "Bob"}]}
    file_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return file_path


# ---------------------------------------------------------------------------
# Marker configuration
# ---------------------------------------------------------------------------

def pytest_configure(config):
    """Register custom markers."""
    config.addinivalue_line("markers", "unit: Unit tests (fast, no external deps)")
    config.addinivalue_line("markers", "integration: Integration tests (may use filesystem)")
    config.addinivalue_line("markers", "e2e: End-to-end tests (full pipeline)")
    config.addinivalue_line("markers", "slow: Tests that take more than a few seconds")
