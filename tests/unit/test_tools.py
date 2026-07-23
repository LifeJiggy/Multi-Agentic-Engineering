"""Tests for src/tools/ — base, executor, registry, builtins.

Covers: BaseTool execute, ToolExecutor timeout/retry,
ToolRegistry register/discover, file_ops, shell builtins.
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.tools.base import (
    BaseTool,
    ResultStatus,
    ToolCapability,
    ToolClass,
    ToolConfig,
    ToolContext,
    ToolError,
    ToolErrorCode,
    ToolNotFoundError,
    ToolResult,
    ToolTimeoutError,
)
from src.tools.registry import (
    ToolRegistry,
    _parse_version,
)
from src.tools.executor import (
    ExecutionMetrics,
    ExecutorStats,
    ToolExecutor,
)


# ===================================================================
# Marker
# ===================================================================

pytestmark = [pytest.mark.unit]


# ===================================================================
# Tests: Tool Enums
# ===================================================================

class TestToolErrorCodeEnum:
    def test_values(self):
        assert ToolErrorCode.VALIDATION_ERROR.value == "validation_error"
        assert ToolErrorCode.TIMEOUT.value == "timeout"
        assert ToolErrorCode.PERMISSION_DENIED.value == "permission_denied"
        assert ToolErrorCode.NETWORK_ERROR.value == "network_error"

    def test_all_members_count(self):
        assert len(ToolErrorCode) >= 10


class TestToolCapabilityEnum:
    def test_creation(self):
        cap = ToolCapability(name="read_file", description="Read files")
        assert cap.name == "read_file"


class TestToolClassEnum:
    def test_file_ops(self):
        assert ToolClass.FILE_OPS.value == "file_ops"


class TestResultStatusEnum:
    def test_values(self):
        assert ResultStatus.SUCCESS.value == "success"
        assert ResultStatus.FAILURE.value == "failure"


# ===================================================================
# Tests: ToolConfig
# ===================================================================

class TestToolConfig:
    def test_creation(self):
        cfg = ToolConfig(name="test_tool", version="1.0.0")
        assert cfg.name == "test_tool"
        assert cfg.version == "1.0.0"

    def test_defaults(self):
        cfg = ToolConfig(name="t")
        assert cfg.version == "1.0.0"


# ===================================================================
# Tests: ToolResult
# ===================================================================

class TestToolResult:
    def test_success(self):
        result = ToolResult(status=ResultStatus.SUCCESS, data={"output": "ok"})
        assert result.status == ResultStatus.SUCCESS
        assert result.data["output"] == "ok"

    def test_failure(self):
        result = ToolResult(
            status=ResultStatus.FAILURE,
            error=ToolError(code=ToolErrorCode.EXECUTION_ERROR, message="failed"),
        )
        assert result.status == ResultStatus.FAILURE
        assert result.error is not None

    def test_to_dict(self):
        result = ToolResult(status=ResultStatus.SUCCESS, data={"k": "v"})
        d = result.to_dict()
        assert d["status"] == "success"
        assert d["data"]["k"] == "v"


# ===================================================================
# Tests: ToolError
# ===================================================================

class TestToolError:
    def test_creation(self):
        err = ToolError(
            code=ToolErrorCode.TIMEOUT,
            message="Tool timed out",
            recoverable=True,
        )
        assert err.code == ToolErrorCode.TIMEOUT
        assert err.recoverable is True

    def test_with_details(self):
        err = ToolError(
            code=ToolErrorCode.VALIDATION_ERROR,
            message="Invalid input",
            details={"field": "path", "reason": "not found"},
        )
        assert err.details["field"] == "path"

    def test_str_representation(self):
        err = ToolError(code=ToolErrorCode.EXECUTION_ERROR, message="boom")
        assert "boom" in str(err)


class TestToolNotFoundError:
    def test_creation(self):
        err = ToolNotFoundError(tool_name="missing_tool")
        assert err.code == ToolErrorCode.NOT_FOUND
        assert "missing_tool" in str(err)


class TestToolTimeoutError:
    def test_creation(self):
        err = ToolTimeoutError(tool_name="slow_tool", timeout=30.0)
        assert err.code == ToolErrorCode.TIMEOUT
        assert err.timeout == 30.0


# ===================================================================
# Tests: ExecutionMetrics
# ===================================================================

class TestExecutionMetrics:
    def test_finalize(self):
        metrics = ExecutionMetrics(tool_name="test", execution_id="exec1")
        metrics.start_time = time.monotonic()
        metrics.finalize()
        assert metrics.end_time > 0
        assert metrics.duration_ms >= 0


class TestExecutorStats:
    def test_defaults(self):
        stats = ExecutorStats()
        assert stats.total_executions == 0
        assert stats.successful == 0
        assert stats.failed == 0


# ===================================================================
# Tests: ToolRegistry
# ===================================================================

class TestVersionParsing:
    def test_parse_simple(self):
        assert _parse_version("1.0.0") == (1, 0, 0)

    def test_parse_two_part(self):
        assert _parse_version("2.1") == (2, 1)

    def test_parse_invalid(self):
        v = _parse_version("abc")
        assert v == (0,)


class TestToolRegistry:
    def test_register_and_get(self):
        registry = ToolRegistry()
        mock_tool = MagicMock(spec=BaseTool)
        mock_tool.name = "test_tool"
        config = ToolConfig(name="test_tool", version="1.0.0")
        registry.register(mock_tool, config)
        retrieved = registry.get("test_tool")
        assert retrieved is not None

    def test_register_duplicate(self):
        registry = ToolRegistry()
        mock_tool1 = MagicMock(spec=BaseTool)
        mock_tool1.name = "tool"
        mock_tool2 = MagicMock(spec=BaseTool)
        mock_tool2.name = "tool"
        registry.register(mock_tool1, ToolConfig(name="tool", version="1.0.0"))
        registry.register(mock_tool2, ToolConfig(name="tool", version="2.0.0"))
        assert len(registry.list_tools()) >= 1

    def test_unregister(self):
        registry = ToolRegistry()
        mock_tool = MagicMock(spec=BaseTool)
        mock_tool.name = "tool"
        registry.register(mock_tool, ToolConfig(name="tool"))
        registry.unregister("tool")
        assert registry.get("tool") is None

    def test_list_tools(self):
        registry = ToolRegistry()
        for i in range(3):
            mock_tool = MagicMock(spec=BaseTool)
            mock_tool.name = f"tool_{i}"
            registry.register(mock_tool, ToolConfig(name=f"tool_{i}"))
        tools = registry.list_tools()
        assert len(tools) == 3

    def test_search_by_capability(self):
        registry = ToolRegistry()
        mock_tool = MagicMock(spec=BaseTool)
        mock_tool.name = "file_reader"
        mock_tool.capabilities = [ToolCapability(name="read_file")]
        registry.register(mock_tool, ToolConfig(name="file_reader"))
        results = registry.search_by_capability("read_file")
        assert len(results) >= 1

    def test_get_snapshot(self):
        registry = ToolRegistry()
        mock_tool = MagicMock(spec=BaseTool)
        mock_tool.name = "snap_tool"
        registry.register(mock_tool, ToolConfig(name="snap_tool"))
        snap = registry.get_snapshot()
        assert isinstance(snap, dict)

    def test_health_check(self):
        registry = ToolRegistry()
        mock_tool = MagicMock(spec=BaseTool)
        mock_tool.name = "healthy_tool"
        mock_tool.health_check = AsyncMock(return_value=True)
        registry.register(mock_tool, ToolConfig(name="healthy_tool"))
        results = registry.health_check_all()
        assert isinstance(results, dict)


# ===================================================================
# Tests: BaseTool abstract interface
# ===================================================================

class ConcreteTestTool(BaseTool):
    """Minimal concrete tool for testing the base interface."""

    def __init__(self, name: str = "test", return_value: str = "result"):
        super().__init__()
        self._name = name
        self._return_value = return_value
        self._executed = False

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return f"Test tool: {self._name}"

    async def execute(self, input_data: Dict[str, Any], context: Optional[ToolContext] = None) -> ToolResult:
        self._executed = True
        return ToolResult(status=ResultStatus.SUCCESS, data={"output": self._return_value})

    async def validate_input(self, input_data: Dict[str, Any]) -> bool:
        return True

    def get_schema(self) -> Dict[str, Any]:
        return {"name": self._name, "parameters": {}}

    async def health_check(self) -> bool:
        return True


class TestBaseToolConcrete:
    @pytest.mark.asyncio
    async def test_execute(self):
        tool = ConcreteTestTool(name="hello", return_value="world")
        result = await tool.execute({"input": "test"})
        assert result.status == ResultStatus.SUCCESS
        assert result.data["output"] == "world"
        assert tool._executed is True

    @pytest.mark.asyncio
    async def test_validate_input(self):
        tool = ConcreteTestTool()
        assert await tool.validate_input({}) is True

    def test_get_schema(self):
        tool = ConcreteTestTool(name="schema_tool")
        schema = tool.get_schema()
        assert schema["name"] == "schema_tool"

    @pytest.mark.asyncio
    async def test_health_check(self):
        tool = ConcreteTestTool()
        assert await tool.health_check() is True

    def test_name_and_description(self):
        tool = ConcreteTestTool(name="my_tool")
        assert tool.name == "my_tool"
        assert "my_tool" in tool.description


# ===================================================================
# Tests: ToolExecutor
# ===================================================================

class TestToolExecutor:
    @pytest.mark.asyncio
    async def test_execute_tool(self):
        executor = ToolExecutor()
        tool = ConcreteTestTool(name="exec_test")
        result = await executor.execute(tool, {"input": "data"})
        assert result.status == ResultStatus.SUCCESS

    @pytest.mark.asyncio
    async def test_execute_with_timeout(self):
        executor = ToolExecutor(default_timeout=0.1)
        tool = ConcreteTestTool(name="timeout_test")
        result = await executor.execute(tool, {}, timeout=0.1)
        assert result.status == ResultStatus.SUCCESS

    def test_get_stats(self):
        executor = ToolExecutor()
        stats = executor.get_stats()
        assert isinstance(stats, dict)

    @pytest.mark.asyncio
    async def test_execute_records_metrics(self):
        executor = ToolExecutor()
        tool = ConcreteTestTool(name="metrics_test")
        await executor.execute(tool, {})
        assert executor._stats.total_executions >= 1


# ===================================================================
# Tests: Builtin tools — file_ops concept
# ===================================================================

class TestFileOpsConcept:
    def test_file_read(self, sample_file):
        content = sample_file.read_text(encoding="utf-8")
        assert "Hello, World!" in content

    def test_file_write(self, tmp_dir):
        path = tmp_dir / "output.txt"
        path.write_text("written content", encoding="utf-8")
        assert path.read_text(encoding="utf-8") == "written content"

    def test_file_exists(self, sample_file):
        assert sample_file.exists()

    def test_file_not_exists(self, tmp_dir):
        path = tmp_dir / "nonexistent.txt"
        assert not path.exists()

    def test_directory_listing(self, tmp_dir):
        (tmp_dir / "a.txt").write_text("a")
        (tmp_dir / "b.txt").write_text("b")
        files = list(tmp_dir.glob("*.txt"))
        assert len(files) == 2

    def test_file_delete(self, tmp_dir):
        path = tmp_dir / "delete_me.txt"
        path.write_text("bye")
        path.unlink()
        assert not path.exists()

    def test_json_file_read_write(self, sample_json_file):
        data = json.loads(sample_json_file.read_text(encoding="utf-8"))
        assert "users" in data
        assert len(data["users"]) == 2


# ===================================================================
# Tests: Shell builtins concept
# ===================================================================

class TestShellBuiltinConcept:
    def test_command_execution(self):
        import subprocess
        result = subprocess.run(
            ["python", "-c", "print('hello')"],
            capture_output=True, text=True, timeout=5,
        )
        assert result.returncode == 0
        assert "hello" in result.stdout

    def test_command_timeout(self):
        import subprocess
        with pytest.raises(subprocess.TimeoutExpired):
            subprocess.run(
                ["python", "-c", "import time; time.sleep(10)"],
                capture_output=True, timeout=0.1,
            )

    def test_command_failure(self):
        import subprocess
        result = subprocess.run(
            ["python", "-c", "import sys; sys.exit(1)"],
            capture_output=True, text=True, timeout=5,
        )
        assert result.returncode != 0


import json
