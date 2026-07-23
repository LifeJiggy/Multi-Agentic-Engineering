"""Tool node for graph-based orchestration.

Wraps a tool instance as a graph node, handling parameter resolution,
input/output transformation, timeout enforcement, and error recovery.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Protocol, runtime_checkable

logger = logging.getLogger(__name__)


@runtime_checkable
class ToolLike(Protocol):
    """Protocol defining the minimum interface for a tool."""

    @property
    def tool_id(self) -> str: ...

    @property
    def name(self) -> str: ...

    async def execute(self, input_data: Dict[str, Any]) -> Dict[str, Any]: ...

    async def validate_input(self, input_data: Dict[str, Any]) -> bool: ...


@dataclass
class ToolNodeConfig:
    """Configuration for a ToolNode."""

    node_id: str
    tool_id: str = ""
    input_mapping: Optional[Dict[str, str]] = None
    output_mapping: Optional[Dict[str, str]] = None
    static_params: Dict[str, Any] = field(default_factory=dict)
    timeout_seconds: float = 30.0
    max_retries: int = 3
    retry_delay: float = 0.5
    validate_input: bool = True
    on_error: Optional[Callable[[Exception, Dict[str, Any]], Optional[Dict[str, Any]]]] = None
    preprocess: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None
    postprocess: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None


@dataclass
class ToolNodeResult:
    """Result from a tool node execution."""

    node_id: str = ""
    tool_id: str = ""
    success: bool = False
    output: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    duration_ms: float = 0.0
    retry_count: int = 0
    input_params: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the result."""
        return {
            "node_id": self.node_id,
            "tool_id": self._config.tool_id if hasattr(self, "_config") else "",
            "success": self.success,
            "output_keys": list(self.output.keys()),
            "error": self.error,
            "duration_ms": self.duration_ms,
            "retry_count": self.retry_count,
        }


class ToolNode:
    """Graph node that delegates execution to a tool instance.

    Handles parameter mapping from graph state to tool input,
    output transformation, and error recovery with retries.

    Example:
        >>> config = ToolNodeConfig(node_id="fetch", tool_id="http_fetch")
        >>> node = ToolNode(config, tool=my_tool)
        >>> result = await node.execute({"url": "https://example.com"})
    """

    def __init__(
        self,
        config: ToolNodeConfig,
        *,
        tool: Optional[Any] = None,
        tool_factory: Optional[Callable[[str], Any]] = None,
    ) -> None:
        self._config = config
        self._tool = tool
        self._tool_factory = tool_factory
        self._execution_count = 0
        self._total_duration_ms = 0.0
        self._last_result: Optional[ToolNodeResult] = None
        self._error_count = 0

    @property
    def node_id(self) -> str:
        """Return the node identifier."""
        return self._config.node_id

    @property
    def tool_id(self) -> str:
        """Return the tool identifier."""
        return self._config.tool_id

    @property
    def tool(self) -> Optional[Any]:
        """Return the underlying tool instance."""
        return self._tool

    @property
    def execution_count(self) -> int:
        """Return the number of executions."""
        return self._execution_count

    @property
    def error_rate(self) -> float:
        """Return the error rate as a fraction."""
        if self._execution_count == 0:
            return 0.0
        return self._error_count / self._execution_count

    @property
    def avg_duration_ms(self) -> float:
        """Return the average execution duration."""
        if self._execution_count == 0:
            return 0.0
        return self._total_duration_ms / self._execution_count

    def set_tool(self, tool: Any) -> None:
        """Set or replace the tool instance."""
        self._tool = tool

    async def _ensure_tool(self) -> Any:
        """Ensure a tool is available."""
        if self._tool is not None:
            return self._tool
        if self._tool_factory is not None:
            self._tool = self._tool_factory(self._config.tool_id)
            return self._tool
        raise RuntimeError(
            f"No tool available for node '{self.node_id}'. "
            "Provide a tool or tool_factory."
        )

    def _map_input(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Map graph state to tool input parameters."""
        params = dict(self._config.static_params)
        mapping = self._config.input_mapping
        if mapping:
            for graph_key, tool_key in mapping.items():
                if graph_key in input_data:
                    params[tool_key] = input_data[graph_key]
        else:
            for key, value in input_data.items():
                if not key.startswith("_"):
                    params[key] = value
        return params

    def _map_output(self, tool_output: Dict[str, Any]) -> Dict[str, Any]:
        """Map tool output to graph state."""
        mapping = self._config.output_mapping
        if mapping:
            result: Dict[str, Any] = {}
            for tool_key, graph_key in mapping.items():
                if tool_key in tool_output:
                    result[graph_key] = tool_output[tool_key]
            return result
        return tool_output

    async def execute(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute the tool with the given input.

        Args:
            input_data: Input data from the graph.

        Returns:
            Output dictionary from the tool.
        """
        start_time = time.monotonic()
        result = ToolNodeResult(node_id=self.node_id, tool_id=self._config.tool_id)

        tool = await self._ensure_tool()
        params = self._map_input(input_data)

        if self._config.preprocess:
            try:
                params = self._config.preprocess(params)
            except Exception as exc:
                logger.warning("Preprocess failed for node '%s': %s", self.node_id, exc)

        result.input_params = dict(params)

        if self._config.validate_input and hasattr(tool, "validate_input"):
            try:
                is_valid = await tool.validate_input(params)
                if not is_valid:
                    result.error = "Input validation failed"
                    result.duration_ms = (time.monotonic() - start_time) * 1000
                    self._execution_count += 1
                    self._error_count += 1
                    self._last_result = result
                    return result.output
            except Exception as exc:
                logger.warning("Input validation error: %s", exc)

        last_error: Optional[Exception] = None
        for attempt in range(self._config.max_retries + 1):
            result.retry_count = attempt
            try:
                timeout = self._config.timeout_seconds
                output = await asyncio.wait_for(
                    tool.execute(params), timeout=timeout
                )
                if not isinstance(output, dict):
                    output = {"result": output}

                mapped_output = self._map_output(output)

                if self._config.postprocess:
                    try:
                        mapped_output = self._config.postprocess(mapped_output)
                    except Exception as exc:
                        logger.warning("Postprocess failed: %s", exc)

                result.success = True
                result.output = mapped_output
                break
            except asyncio.TimeoutError:
                last_error = TimeoutError(f"Tool timed out after {timeout}s")
                logger.warning(
                    "Node '%s' tool timed out (attempt %d/%d)",
                    self.node_id, attempt + 1, self._config.max_retries + 1,
                )
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "Node '%s' tool error (attempt %d/%d): %s",
                    self.node_id, attempt + 1, self._config.max_retries + 1, exc,
                )

            if attempt < self._config.max_retries and self._config.retry_delay > 0:
                delay = self._config.retry_delay * (2 ** attempt)
                await asyncio.sleep(delay)

        if not result.success:
            result.error = str(last_error) if last_error else "Unknown error"
            self._error_count += 1
            if self._config.on_error:
                try:
                    recovery = self._config.on_error(last_error, input_data)
                    if asyncio.iscoroutine(recovery):
                        recovery = await recovery
                    if recovery is not None:
                        result.success = True
                        result.output = recovery
                        result.error = None
                        self._error_count -= 1
                except Exception as handler_exc:
                    logger.error("Error handler failed: %s", handler_exc)

        result.duration_ms = (time.monotonic() - start_time) * 1000
        self._execution_count += 1
        self._total_duration_ms += result.duration_ms
        self._last_result = result

        logger.debug(
            "ToolNode '%s' completed: success=%s (%.1fms)",
            self.node_id, result.success, result.duration_ms,
        )
        return result.output

    def get_stats(self) -> Dict[str, Any]:
        """Return execution statistics."""
        return {
            "node_id": self.node_id,
            "tool_id": self._config.tool_id,
            "execution_count": self._execution_count,
            "error_count": self._error_count,
            "error_rate": self.error_rate,
            "total_duration_ms": self._total_duration_ms,
            "avg_duration_ms": self.avg_duration_ms,
        }

    async def validate(self) -> bool:
        """Validate the node is ready to execute."""
        try:
            await self._ensure_tool()
            return True
        except RuntimeError:
            return False

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the node configuration."""
        return {
            "node_id": self.node_id,
            "tool_id": self._config.tool_id,
            "timeout_seconds": self._config.timeout_seconds,
            "max_retries": self._config.max_retries,
            "static_params": self._config.static_params,
            "input_mapping": self._config.input_mapping,
            "output_mapping": self._config.output_mapping,
        }

    def __repr__(self) -> str:
        return (
            f"ToolNode(id={self.node_id!r}, tool={self._config.tool_id!r}, "
            f"executions={self._execution_count})"
        )

    @classmethod
    def create(
        cls,
        node_id: str,
        tool: Any,
        *,
        timeout_seconds: float = 30.0,
        **kwargs: Any,
    ) -> "ToolNode":
        """Factory method to create a ToolNode from a tool instance."""
        tool_id = getattr(tool, "tool_id", getattr(tool, "name", node_id))
        config = ToolNodeConfig(
            node_id=node_id,
            tool_id=tool_id,
            timeout_seconds=timeout_seconds,
            **kwargs,
        )
        return cls(config, tool=tool)
