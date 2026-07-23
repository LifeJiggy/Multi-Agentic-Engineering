"""Agent node for graph-based orchestration.

Wraps an agent instance as a graph node, handling lifecycle management,
input/output mapping, error handling, and state propagation.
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
class AgentLike(Protocol):
    """Protocol defining the minimum interface for an agent."""

    @property
    def agent_id(self) -> str: ...

    async def run(self, task: str, **kwargs: Any) -> Dict[str, Any]: ...

    async def init(self, context: Dict[str, Any]) -> None: ...

    async def finish(self) -> Dict[str, Any]: ...


@dataclass
class AgentNodeConfig:
    """Configuration for an AgentNode."""

    node_id: str
    agent_id: str = ""
    task_template: str = "{input}"
    input_key: str = "input"
    output_key: str = "output"
    timeout_seconds: float = 120.0
    max_retries: int = 2
    retry_delay: float = 1.0
    pass_full_context: bool = False
    context_keys: Optional[List[str]] = None
    preprocess: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None
    postprocess: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None
    on_error: Optional[Callable[[Exception, Dict[str, Any]], Optional[Dict[str, Any]]]] = None


@dataclass
class AgentNodeResult:
    """Result from an agent node execution."""

    node_id: str = ""
    agent_id: str = ""
    success: bool = False
    output: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    duration_ms: float = 0.0
    retry_count: int = 0
    token_usage: Optional[Dict[str, int]] = None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the result."""
        return {
            "node_id": self.node_id,
            "agent_id": self.agent_id,
            "success": self.success,
            "output": self.output,
            "error": self.error,
            "duration_ms": self.duration_ms,
            "retry_count": self.retry_count,
            "token_usage": self.token_usage,
        }


class AgentNode:
    """Graph node that delegates execution to an agent instance.

    Manages the agent lifecycle, transforms input/output data,
    and handles errors with configurable retry behavior.

    Example:
        >>> node = AgentNode(config, agent=my_agent)
        >>> result = await node.execute({"query": "Analyze this code"})
    """

    def __init__(
        self,
        config: AgentNodeConfig,
        *,
        agent: Optional[Any] = None,
        agent_factory: Optional[Callable[[str], Any]] = None,
    ) -> None:
        self._config = config
        self._agent = agent
        self._agent_factory = agent_factory
        self._initialized = False
        self._execution_count = 0
        self._total_duration_ms = 0.0
        self._last_result: Optional[AgentNodeResult] = None

    @property
    def node_id(self) -> str:
        """Return the node identifier."""
        return self._config.node_id

    @property
    def agent_id(self) -> str:
        """Return the agent identifier."""
        return self._config.agent_id

    @property
    def agent(self) -> Optional[Any]:
        """Return the underlying agent instance."""
        return self._agent

    @property
    def execution_count(self) -> int:
        """Return the number of times this node has executed."""
        return self._execution_count

    @property
    def avg_duration_ms(self) -> float:
        """Return the average execution duration."""
        if self._execution_count == 0:
            return 0.0
        return self._total_duration_ms / self._execution_count

    def set_agent(self, agent: Any) -> None:
        """Set or replace the agent instance."""
        self._agent = agent
        self._initialized = False

    async def _ensure_agent(self) -> Any:
        """Ensure an agent is available, creating one if needed."""
        if self._agent is not None:
            return self._agent
        if self._agent_factory is not None:
            self._agent = self._agent_factory(self._config.agent_id)
            return self._agent
        raise RuntimeError(
            f"No agent available for node '{self.node_id}'. "
            "Provide an agent or agent_factory."
        )

    async def _initialize_agent(self, context: Dict[str, Any]) -> None:
        """Initialize the agent if not already done."""
        if self._initialized:
            return
        agent = await self._ensure_agent()
        if hasattr(agent, "init"):
            await agent.init(context)
        self._initialized = True
        logger.debug("Agent '%s' initialized for node '%s'", self._config.agent_id, self.node_id)

    def _build_task(self, input_data: Dict[str, Any]) -> str:
        """Build the task string from input data using the template."""
        template = self._config.task_template
        try:
            return template.format(**input_data)
        except KeyError:
            flat = str(input_data.get(self._config.input_key, input_data))
            return template.replace("{input}", flat)

    def _build_context(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Build the context dict for the agent."""
        if self._config.pass_full_context:
            return dict(input_data)
        context_keys = self._config.context_keys or []
        return {k: input_data[k] for k in context_keys if k in input_data}

    def _map_output(self, agent_output: Dict[str, Any], input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Map agent output to node output."""
        output_key = self._config.output_key
        if output_key in agent_output:
            return agent_output
        result: Dict[str, Any] = {output_key: agent_output}
        for key, value in agent_output.items():
            if key not in result:
                result[key] = value
        return result

    async def execute(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute the agent with the given input.

        Args:
            input_data: Input data for the agent.

        Returns:
            Output dictionary from the agent.
        """
        start_time = time.monotonic()
        result = AgentNodeResult(node_id=self.node_id, agent_id=self._config.agent_id)

        context = self._build_context(input_data)
        await self._initialize_agent(context)

        if self._config.preprocess:
            try:
                input_data = self._config.preprocess(input_data)
            except Exception as exc:
                logger.warning("Preprocess failed for node '%s': %s", self.node_id, exc)

        task = self._build_task(input_data)
        agent = await self._ensure_agent()
        last_error: Optional[Exception] = None

        for attempt in range(self._config.max_retries + 1):
            result.retry_count = attempt
            try:
                timeout = self._config.timeout_seconds
                output = await asyncio.wait_for(
                    agent.run(task, **context),
                    timeout=timeout,
                )
                if not isinstance(output, dict):
                    output = {"result": output}
                mapped_output = self._map_output(output, input_data)

                if self._config.postprocess:
                    try:
                        mapped_output = self._config.postprocess(mapped_output)
                    except Exception as exc:
                        logger.warning("Postprocess failed for node '%s': %s", self.node_id, exc)

                result.success = True
                result.output = mapped_output
                result.token_usage = output.get("token_usage")
                break
            except asyncio.TimeoutError:
                last_error = TimeoutError(f"Agent timed out after {timeout}s")
                logger.warning(
                    "Node '%s' agent timed out (attempt %d/%d)",
                    self.node_id, attempt + 1, self._config.max_retries + 1,
                )
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "Node '%s' agent error (attempt %d/%d): %s",
                    self.node_id, attempt + 1, self._config.max_retries + 1, exc,
                )

            if attempt < self._config.max_retries and self._config.retry_delay > 0:
                await asyncio.sleep(self._config.retry_delay * (attempt + 1))

        if not result.success:
            result.error = str(last_error) if last_error else "Unknown error"
            if self._config.on_error:
                try:
                    recovery = self._config.on_error(last_error, input_data)
                    if asyncio.iscoroutine(recovery):
                        recovery = await recovery
                    if recovery is not None:
                        result.success = True
                        result.output = recovery
                        result.error = None
                except Exception as handler_exc:
                    logger.error("Error handler failed: %s", handler_exc)

        result.duration_ms = (time.monotonic() - start_time) * 1000
        self._execution_count += 1
        self._total_duration_ms += result.duration_ms
        self._last_result = result

        logger.debug(
            "AgentNode '%s' completed: success=%s (%.1fms)",
            self.node_id, result.success, result.duration_ms,
        )
        return result.output

    def get_stats(self) -> Dict[str, Any]:
        """Return execution statistics for this node."""
        return {
            "node_id": self.node_id,
            "agent_id": self._config.agent_id,
            "execution_count": self._execution_count,
            "total_duration_ms": self._total_duration_ms,
            "avg_duration_ms": self.avg_duration_ms,
            "last_result": self._last_result.to_dict() if self._last_result else None,
        }

    async def validate(self) -> bool:
        """Validate the node is ready to execute."""
        try:
            await self._ensure_agent()
            return True
        except RuntimeError:
            return False

    async def cleanup(self) -> None:
        """Clean up agent resources."""
        agent = await self._ensure_agent()
        if hasattr(agent, "finish"):
            try:
                await agent.finish()
            except Exception:
                logger.exception("Error finishing agent '%s'", self._config.agent_id)
        self._initialized = False

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the node configuration."""
        return {
            "node_id": self.node_id,
            "agent_id": self._config.agent_id,
            "task_template": self._config.task_template,
            "timeout_seconds": self._config.timeout_seconds,
            "max_retries": self._config.max_retries,
            "execution_count": self._execution_count,
        }

    def __repr__(self) -> str:
        return (
            f"AgentNode(id={self.node_id!r}, agent={self._config.agent_id!r}, "
            f"executions={self._execution_count})"
        )

    @classmethod
    def create(
        cls,
        node_id: str,
        agent: Any,
        *,
        task_template: str = "{input}",
        timeout_seconds: float = 120.0,
        **kwargs: Any,
    ) -> "AgentNode":
        """Factory method to create an AgentNode from an agent instance.

        Args:
            node_id: The node identifier.
            agent: The agent instance.
            task_template: Template for building the task string.
            timeout_seconds: Execution timeout.
            **kwargs: Additional config parameters.

        Returns:
            A configured AgentNode.
        """
        agent_id = getattr(agent, "agent_id", node_id)
        config = AgentNodeConfig(
            node_id=node_id,
            agent_id=agent_id,
            task_template=task_template,
            timeout_seconds=timeout_seconds,
            **kwargs,
        )
        return cls(config, agent=agent)
