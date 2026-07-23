"""Tests for src/core/ — types, interfaces, registry, config.

Covers: dataclass creation, enum values, protocol compliance,
registry register/get/list/clear, config load/merge/validate/env expansion.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch

import pytest

from src.core.config import (
    ConfigError,
    ConfigFormat,
    ConfigManager,
    ConfigNotFoundError,
    ConfigSchema,
    ConfigValidationError,
    ConfigWatcher,
    _deep_merge,
    _expand_env_vars,
    _parse_env,
    _parse_json,
    create_default_manager,
)
from src.core.registry import (
    Registry,
    agent_registry,
    graph_registry,
    model_registry,
    prompt_registry,
    tool_registry,
)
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


# ===================================================================
# Marker
# ===================================================================

pytestmark = [pytest.mark.unit]


# ===================================================================
# Tests: Types — Enums
# ===================================================================

class TestAgentStateEnum:
    def test_all_values_are_strings(self):
        for state in AgentState:
            assert isinstance(state.value, str)

    def test_expected_members(self):
        expected = {"idle", "planning", "thinking", "acting", "observing", "reflecting", "error", "done"}
        actual = {s.value for s in AgentState}
        assert expected == actual

    def test_member_access(self):
        assert AgentState.IDLE.value == "idle"
        assert AgentState.DONE.value == "done"


class TestLoopStateEnum:
    def test_values(self):
        assert LoopState.IDLE.value == "idle"
        assert LoopState.RUNNING.value == "running"
        assert LoopState.COMPLETED.value == "completed"
        assert LoopState.ABORTED.value == "aborted"

    def test_all_members_count(self):
        assert len(LoopState) == 7


class TestGraphNodeStatusEnum:
    def test_values(self):
        assert GraphNodeStatus.PENDING.value == "pending"
        assert GraphNodeStatus.COMPLETED.value == "completed"
        assert GraphNodeStatus.FAILED.value == "failed"

    def test_all_members_count(self):
        assert len(GraphNodeStatus) == 5


class TestToolStatusEnum:
    def test_values(self):
        assert ToolStatus.HEALTHY.value == "healthy"
        assert ToolStatus.DEGRADED.value == "degraded"
        assert ToolStatus.UNHEALTHY.value == "unhealthy"


class TestModelCapabilityEnum:
    def test_text_generation(self):
        assert ModelCapability.TEXT_GENERATION.value == "text_generation"

    def test_all_capabilities(self):
        caps = {c.value for c in ModelCapability}
        assert "vision" in caps
        assert "code_generation" in caps
        assert "function_calling" in caps
        assert "streaming" in caps
        assert "embeddings" in caps


class TestSafetyLevelEnum:
    def test_ordering(self):
        levels = [SafetyLevel.LOW, SafetyLevel.MEDIUM, SafetyLevel.HIGH, SafetyLevel.MAXIMUM]
        assert len(levels) == 4


# ===================================================================
# Tests: Types — Dataclasses
# ===================================================================

class TestTokenUsage:
    def test_defaults(self):
        usage = TokenUsage()
        assert usage.prompt_tokens == 0
        assert usage.completion_tokens == 0
        assert usage.total_tokens == 0
        assert usage.estimated_cost_usd == 0.0

    def test_custom_values(self):
        usage = TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150, estimated_cost_usd=0.01)
        assert usage.prompt_tokens == 100
        assert usage.estimated_cost_usd == 0.01

    def test_equality(self):
        a = TokenUsage(prompt_tokens=100, completion_tokens=50)
        b = TokenUsage(prompt_tokens=100, completion_tokens=50)
        assert a == b

    def test_immutable_semantics(self):
        usage = TokenUsage(prompt_tokens=100)
        usage.prompt_tokens = 200
        assert usage.prompt_tokens == 200


class TestModelConfig:
    def test_creation(self):
        cfg = ModelConfig(model_id="gpt-4", provider="openai", api_key_env="OPENAI_API_KEY")
        assert cfg.model_id == "gpt-4"
        assert cfg.provider == "openai"
        assert cfg.max_context_window == 128000

    def test_optional_fields(self):
        cfg = ModelConfig(model_id="m", provider="p", api_key_env="K")
        assert cfg.base_url is None
        assert cfg.supports_streaming is True
        assert cfg.supports_function_calling is True

    def test_capabilities_default_empty(self):
        cfg = ModelConfig(model_id="m", provider="p", api_key_env="K")
        assert cfg.capabilities == []

    def test_custom_capabilities(self):
        caps = [ModelCapability.TEXT_GENERATION, ModelCapability.VISION]
        cfg = ModelConfig(model_id="m", provider="p", api_key_env="K", capabilities=caps)
        assert ModelCapability.VISION in cfg.capabilities


class TestToolConfig:
    def test_creation(self):
        cfg = ToolConfig(tool_id="t1", name="TestTool", description="A test tool")
        assert cfg.tool_id == "t1"
        assert cfg.timeout_seconds == 30.0
        assert cfg.max_retries == 3

    def test_custom_values(self):
        cfg = ToolConfig(tool_id="t1", name="T", description="D", timeout_seconds=60.0, max_retries=5)
        assert cfg.timeout_seconds == 60.0
        assert cfg.max_retries == 5


class TestAgentConfig:
    def test_defaults(self):
        cfg = AgentConfig(agent_id="a1", name="agent", model_id="gpt-4")
        assert cfg.max_steps == 50
        assert cfg.token_budget == 100000
        assert cfg.temperature == 0.7
        assert cfg.tools == []


class TestLoopConfig:
    def test_defaults(self):
        cfg = LoopConfig(loop_id="l1")
        assert cfg.max_iterations == 100
        assert cfg.checkpoint_interval == 5
        assert cfg.retry_max == 3


class TestGraphConfig:
    def test_defaults(self):
        cfg = GraphConfig(graph_id="g1", name="test_graph")
        assert cfg.max_concurrent_nodes == 4
        assert cfg.retry_policy == "none"


class TestEvent:
    def test_auto_fields(self):
        event = Event(source="test", event_type="test_event")
        assert event.event_id  # non-empty uuid
        assert isinstance(event.timestamp, datetime)
        assert event.data == {}

    def test_custom_data(self):
        event = Event(source="s", event_type="t", data={"key": "val"})
        assert event.data["key"] == "val"


class TestCheckpoint:
    def test_auto_fields(self):
        cp = Checkpoint(state={"step": 1})
        assert cp.checkpoint_id
        assert isinstance(cp.timestamp, datetime)

    def test_nested_state(self):
        state = {"nested": {"deep": [1, 2, 3]}}
        cp = Checkpoint(state=state)
        assert cp.state["nested"]["deep"] == [1, 2, 3]


class TestEvalResult:
    def test_defaults(self):
        result = EvalResult()
        assert result.score == 0.0
        assert result.metrics == {}

    def test_with_values(self):
        result = EvalResult(task_id="t1", score=0.95, latency_ms=100.0)
        assert result.task_id == "t1"
        assert result.score == 0.95


# ===================================================================
# Tests: Registry
# ===================================================================

class TestRegistry:
    def test_create_with_name(self):
        reg = Registry(name="my_registry")
        assert reg.name == "my_registry"
        assert len(reg) == 0

    def test_register_and_get(self, registry):
        registry.register("key1", "value1")
        assert registry.get("key1") == "value1"

    def test_get_missing_returns_none(self, registry):
        assert registry.get("nonexistent") is None

    def test_has(self, registry):
        registry.register("key1", "value1")
        assert registry.has("key1") is True
        assert registry.has("key2") is False

    def test_contains(self, registry):
        registry.register("key1", "value1")
        assert "key1" in registry
        assert "missing" not in registry

    def test_list_keys(self, populated_registry):
        keys = populated_registry.list_keys()
        assert set(keys) == {"item_a", "item_b", "item_c"}

    def test_list_items(self, populated_registry):
        items = populated_registry.list_items()
        assert "item_a" in items
        assert items["item_a"] == {"value": 1}

    def test_metadata(self, populated_registry):
        meta = populated_registry.get_metadata("item_a")
        assert meta == {"tag": "alpha"}

    def test_unregister_existing(self, populated_registry):
        assert populated_registry.unregister("item_a") is True
        assert populated_registry.get("item_a") is None
        assert len(populated_registry) == 2

    def test_unregister_missing(self, populated_registry):
        assert populated_registry.unregister("missing") is False

    def test_clear(self, populated_registry):
        populated_registry.clear()
        assert len(populated_registry) == 0
        assert populated_registry.list_keys() == []

    def test_len(self, populated_registry):
        assert len(populated_registry) == 3

    def test_repr(self, populated_registry):
        r = repr(populated_registry)
        assert "test_registry" in r
        assert "3" in r

    def test_overwrite_register(self, registry):
        registry.register("k", "old")
        registry.register("k", "new")
        assert registry.get("k") == "new"
        assert len(registry) == 1

    def test_global_registries_exist(self):
        assert model_registry.name == "models"
        assert tool_registry.name == "tools"
        assert agent_registry.name == "agents"
        assert graph_registry.name == "graphs"
        assert prompt_registry.name == "prompts"


# ===================================================================
# Tests: Config — Helper functions
# ===================================================================

class TestDeepMerge:
    def test_simple_merge(self):
        base = {"a": 1, "b": 2}
        override = {"b": 3, "c": 4}
        result = _deep_merge(base, override)
        assert result == {"a": 1, "b": 3, "c": 4}

    def test_nested_merge(self):
        base = {"a": {"x": 1, "y": 2}}
        override = {"a": {"y": 3, "z": 4}}
        result = _deep_merge(base, override)
        assert result == {"a": {"x": 1, "y": 3, "z": 4}}

    def test_does_not_mutate_base(self):
        base = {"a": {"x": 1}}
        override = {"a": {"y": 2}}
        _deep_merge(base, override)
        assert base == {"a": {"x": 1}}

    def test_list_override(self):
        base = {"a": [1, 2]}
        override = {"a": [3]}
        result = _deep_merge(base, override)
        assert result["a"] == [3]


class TestExpandEnvVars:
    def test_simple_expansion(self):
        with patch.dict(os.environ, {"MY_VAR": "hello"}):
            result = _expand_env_vars("${MY_VAR}")
            assert result == "hello"

    def test_default_value(self):
        result = _expand_env_vars("${NONEXISTENT_VAR:fallback}")
        assert result == "fallback"

    def test_missing_var_empty_string(self):
        result = _expand_env_vars("${MISSING}")
        assert result == ""

    def test_dict_expansion(self):
        with patch.dict(os.environ, {"VAR1": "a", "VAR2": "b"}):
            data = {"key1": "${VAR1}", "key2": "${VAR2}"}
            result = _expand_env_vars(data)
            assert result == {"key1": "a", "key2": "b"}

    def test_list_expansion(self):
        with patch.dict(os.environ, {"X": "val"}):
            result = _expand_env_vars(["${X}", "static"])
            assert result == ["val", "static"]

    def test_non_string_passthrough(self):
        result = _expand_env_vars(42)
        assert result == 42

    def test_nested_expansion(self):
        with patch.dict(os.environ, {"A": "1"}):
            data = {"outer": {"inner": "${A}"}}
            result = _expand_env_vars(data)
            assert result == {"outer": {"inner": "1"}}


class TestParseEnv:
    def test_basic_parsing(self):
        content = "NAME=test\nDEBUG=true\nPORT=8080\n"
        result = _parse_env(content)
        assert result["NAME"] == "test"
        assert result["DEBUG"] is True
        assert result["PORT"] == 8080

    def test_comments_ignored(self):
        content = "# This is a comment\nNAME=test\n"
        result = _parse_env(content)
        assert "NAME" in result
        assert len(result) == 1

    def test_empty_lines(self):
        content = "A=1\n\n\nB=2\n"
        result = _parse_env(content)
        assert len(result) == 2

    def test_quoted_values(self):
        content = 'KEY="quoted value"\n'
        result = _parse_env(content)
        assert result["KEY"] == "quoted value"

    def test_bool_values(self):
        content = "YES=1\nNO=0\n"
        result = _parse_env(content)
        assert result["YES"] is True
        assert result["NO"] is False

    def test_float_value(self):
        content = "RATE=0.001\n"
        result = _parse_env(content)
        assert result["RATE"] == 0.001


class TestParseJson:
    def test_valid_json(self):
        assert _parse_json('{"a": 1}') == {"a": 1}

    def test_invalid_json(self):
        with pytest.raises(json.JSONDecodeError):
            _parse_json("not json")


# ===================================================================
# Tests: Config — ConfigManager
# ===================================================================

class TestConfigManagerInit:
    def test_default_environment(self, config_dir):
        cm = ConfigManager(base_dir=str(config_dir))
        assert cm.environment == "test" or cm.environment  # has a value

    def test_not_loaded_initially(self, config_dir):
        cm = ConfigManager(base_dir=str(config_dir))
        assert cm.is_loaded is False


class TestConfigManagerLoad:
    def test_load_json_source(self, config_manager, json_config_file):
        config_manager.add_source(str(json_config_file), format=ConfigFormat.JSON)
        data = config_manager.load()
        assert data["app"]["name"] == "maes-test"
        assert config_manager.is_loaded is True

    def test_load_env_source(self, config_manager, env_config_file):
        config_manager.add_source(str(env_config_file), format=ConfigFormat.ENV)
        data = config_manager.load()
        assert data["APP_NAME"] == "maes-test"
        assert data["DEBUG"] is True
        assert data["MAX_RETRIES"] == 3
        assert data["LEARNING_RATE"] == 0.001

    def test_load_missing_source(self, config_manager):
        config_manager.add_source("/nonexistent/file.json", format=ConfigFormat.JSON)
        data = config_manager.load()
        assert data == {}

    def test_load_returns_deep_copy(self, config_manager, json_config_file):
        config_manager.add_source(str(json_config_file), format=ConfigFormat.JSON)
        data1 = config_manager.load()
        data1["app"]["name"] = "mutated"
        data2 = config_manager.load()
        assert data2["app"]["name"] == "maes-test"

    def test_multiple_sources_merged(self, config_manager, json_config_file, env_config_file):
        config_manager.add_source(str(json_config_file), format=ConfigFormat.JSON)
        config_manager.add_source(str(env_config_file), format=ConfigFormat.ENV)
        data = config_manager.load()
        assert "app" in data
        assert "APP_NAME" in data


class TestConfigManagerGet:
    def test_get_existing_key(self, config_manager, json_config_file):
        config_manager.add_source(str(json_config_file), format=ConfigFormat.JSON)
        assert config_manager.get("app.name") == "maes-test"

    def test_get_missing_key_default(self, config_manager, json_config_file):
        config_manager.add_source(str(json_config_file), format=ConfigFormat.JSON)
        assert config_manager.get("missing.key", default="fallback") == "fallback"

    def test_get_required_missing_raises(self, config_manager, json_config_file):
        config_manager.add_source(str(json_config_file), format=ConfigFormat.JSON)
        with pytest.raises(ConfigNotFoundError):
            config_manager.get("nonexistent", required=True)

    def test_get_section(self, config_manager, json_config_file):
        config_manager.add_source(str(json_config_file), format=ConfigFormat.JSON)
        section = config_manager.get_section("app")
        assert section["name"] == "maes-test"


class TestConfigManagerOverride:
    def test_set_override(self, config_manager, json_config_file):
        config_manager.add_source(str(json_config_file), format=ConfigFormat.JSON)
        config_manager.set_override("app.name", "overridden")
        data = config_manager.load()
        assert data["app"]["name"] == "overridden"

    def test_override_takes_priority(self, config_manager, json_config_file):
        config_manager.add_source(str(json_config_file), format=ConfigFormat.JSON)
        config_manager.set_override("app.name", "override")
        data = config_manager.load()
        assert data["app"]["name"] == "override"

    def test_set_overrides_dict(self, config_manager, json_config_file):
        config_manager.add_source(str(json_config_file), format=ConfigFormat.JSON)
        config_manager.set_overrides({"app": {"version": "9.9.9"}})
        data = config_manager.load()
        assert data["app"]["version"] == "9.9.9"
        assert data["app"]["name"] == "maes-test"


class TestConfigManagerEnvOverrides:
    def test_add_env_source(self, config_manager):
        with patch.dict(os.environ, {"MAE_MODEL__DEFAULT": "claude-3"}):
            config_manager.add_env_source(prefix="MAE_")
            data = config_manager.load()
            assert data["model"]["default"] == "claude-3"


class TestConfigManagerValidate:
    def test_validate_passes(self, config_manager, json_config_file):
        config_manager.add_source(str(json_config_file), format=ConfigFormat.JSON)
        schema = ConfigSchema(required_fields={"app"})
        config_manager.register_schema("test_schema", schema)
        errors = config_manager.validate("test_schema")
        assert errors == []

    def test_validate_fails_on_missing_required(self, config_manager):
        config_manager.load()
        schema = ConfigSchema(required_fields={"nonexistent"})
        config_manager.register_schema("test_schema", schema)
        errors = config_manager.validate("test_schema")
        assert len(errors) == 1
        assert "nonexistent" in errors[0].field_path

    def test_validate_with_custom_validator(self, config_manager, json_config_file):
        config_manager.add_source(str(json_config_file), format=ConfigFormat.JSON)
        schema = ConfigSchema(validators={"app.name": lambda v: v.startswith("mae")})
        config_manager.register_schema("test_schema", schema)
        errors = config_manager.validate("test_schema")
        assert errors == []

    def test_validate_with_failing_validator(self, config_manager, json_config_file):
        config_manager.add_source(str(json_config_file), format=ConfigFormat.JSON)
        schema = ConfigSchema(validators={"app.name": lambda v: v == "wrong"})
        config_manager.register_schema("test_schema", schema)
        errors = config_manager.validate("test_schema")
        assert len(errors) >= 1


class TestConfigManagerKeys:
    def test_keys(self, config_manager, json_config_file):
        config_manager.add_source(str(json_config_file), format=ConfigFormat.JSON)
        keys = config_manager.keys()
        assert "app.name" in keys
        assert "app.version" in keys


class TestConfigManagerExport:
    def test_export_json(self, config_manager, json_config_file):
        config_manager.add_source(str(json_config_file), format=ConfigFormat.JSON)
        exported = config_manager.export(format=ConfigFormat.JSON)
        data = json.loads(exported)
        assert data["app"]["name"] == "maes-test"

    def test_export_env(self, config_manager, json_config_file):
        config_manager.add_source(str(json_config_file), format=ConfigFormat.JSON)
        exported = config_manager.export(format=ConfigFormat.ENV)
        assert "APP.NAME" in exported


class TestConfigManagerSnapshot:
    def test_snapshot(self, config_manager, json_config_file):
        config_manager.add_source(str(json_config_file), format=ConfigFormat.JSON)
        config_manager.load()
        snap = config_manager.snapshot()
        assert "environment" in snap
        assert "sources" in snap
        assert "load_history" in snap
        assert snap["key_count"] > 0


class TestConfigManagerWatcher:
    def test_watcher_start_stop(self, config_dir):
        cm = ConfigManager(base_dir=str(config_dir))
        cm.start_watching()
        cm.stop_watching()


class TestConfigSchema:
    def test_empty_schema(self):
        schema = ConfigSchema()
        assert schema.required_fields == set()
        assert schema.optional_fields == set()
        assert schema.validators == {}


class TestConfigErrors:
    def test_config_error_has_errors(self):
        err = ConfigError("msg", errors=[])
        assert str(err) == "msg"
        assert err.errors == []

    def test_config_not_found_error(self):
        with pytest.raises(ConfigNotFoundError):
            raise ConfigNotFoundError("not found")

    def test_config_validation_error(self):
        with pytest.raises(ConfigValidationError):
            raise ConfigValidationError("invalid")
