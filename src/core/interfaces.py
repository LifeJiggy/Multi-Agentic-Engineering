"""Core interfaces for the Multi-Agent Engineering System.

Every major component (Model, Agent, Tool, Loop, Graph) is defined as a Protocol
so implementations can vary without coupling to the core.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Protocol, runtime_checkable

from .types import (
    AgentConfig,
    AgentState,
    Checkpoint,
    Event,
    GraphConfig,
    GraphNodeStatus,
    LoopConfig,
    LoopState,
    ModelConfig,
    TokenUsage,
    ToolConfig,
    ToolStatus,
)


# --- Model Provider Interface ---

class ModelProvider(Protocol):
    """Interface for invoking LLM models."""

    @property
    def model_id(self) -> str: ...

    @property
    def config(self) -> ModelConfig: ...

    async def generate(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> str:
        """Generate a completion from the model."""
        ...

    async def generate_stream(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        """Stream a completion from the model."""
        ...

    async def count_tokens(self, text: str) -> int:
        """Count tokens in the given text."""
        ...

    def estimate_cost(self, usage: TokenUsage) -> float:
        """Estimate cost in USD for the given token usage."""
        ...

    async def health_check(self) -> bool:
        """Check if the model provider is available."""
        ...


# --- Agent Interface ---

class Agent(Protocol):
    """Interface for AI agents with lifecycle hooks."""

    @property
    def agent_id(self) -> str: ...

    @property
    def state(self) -> AgentState: ...

    @property
    def config(self) -> AgentConfig: ...

    async def init(self, context: Dict[str, Any]) -> None:
        """Initialize the agent with context."""
        ...

    async def think(self, observation: Dict[str, Any]) -> Dict[str, Any]:
        """Process observation and decide next action."""
        ...

    async def act(self, plan: Dict[str, Any]) -> Dict[str, Any]:
        """Execute an action based on the plan."""
        ...

    async def observe(self, action_result: Dict[str, Any]) -> Dict[str, Any]:
        """Observe the result of an action."""
        ...

    async def finish(self) -> Dict[str, Any]:
        """Finalize the agent and return final output."""
        ...

    async def run(self, task: str, **kwargs: Any) -> Dict[str, Any]:
        """Run the agent on a task (default lifecycle)."""
        ...

    def on_event(self, handler: Callable[[Event], None]) -> None:
        """Register an event handler."""
        ...


# --- Tool Interface ---

class Tool(Protocol):
    """Interface for tools that agents can use."""

    @property
    def tool_id(self) -> str: ...

    @property
    def name(self) -> str: ...

    @property
    def description(self) -> str: ...

    @property
    def status(self) -> ToolStatus: ...

    async def execute(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute the tool with the given input."""
        ...

    async def validate_input(self, input_data: Dict[str, Any]) -> bool:
        """Validate input data before execution."""
        ...

    def get_schema(self) -> Dict[str, Any]:
        """Return the tool's input/output schema."""
        ...

    async def health_check(self) -> bool:
        """Check if the tool is available."""
        ...


# --- Loop Interface ---

class Loop(Protocol):
    """Interface for deterministic agent loops."""

    @property
    def loop_id(self) -> str: ...

    @property
    def state(self) -> LoopState: ...

    @property
    def config(self) -> LoopConfig: ...

    async def step(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """Execute one step of the loop. Returns new state."""
        ...

    def should_continue(self, state: Dict[str, Any]) -> bool:
        """Determine if the loop should continue."""
        ...

    async def checkpoint(self) -> Checkpoint:
        """Save current loop state as a checkpoint."""
        ...

    async def resume(self, checkpoint: Checkpoint) -> None:
        """Resume the loop from a checkpoint."""
        ...

    def on_event(self, handler: Callable[[Event], None]) -> None:
        """Register an event handler for loop events."""
        ...


# --- Graph Interface ---

class GraphNode(Protocol):
    """Interface for a node in a workflow graph."""

    @property
    def node_id(self) -> str: ...

    @property
    def status(self) -> GraphNodeStatus: ...

    async def execute(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute this node with the given input."""
        ...

    async def validate(self) -> bool:
        """Validate this node is ready to execute."""
        ...


class Graph(Protocol):
    """Interface for workflow graphs."""

    @property
    def graph_id(self) -> str: ...

    @property
    def config(self) -> GraphConfig: ...

    async def validate(self) -> bool:
        """Validate the entire graph structure (DAG, cycles, etc.)."""
        ...

    async def execute(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute the entire graph."""
        ...

    async def get_node(self, node_id: str) -> GraphNode:
        """Get a specific node by ID."""
        ...

    def get_execution_trace(self) -> List[Dict[str, Any]]:
        """Get the execution trace of the graph."""
        ...


# --- Memory Interface ---

class Memory(Protocol):
    """Interface for agent memory systems."""

    async def store(self, key: str, value: Any, metadata: Optional[Dict[str, Any]] = None) -> None:
        """Store a value in memory."""
        ...

    async def retrieve(self, key: str) -> Optional[Any]:
        """Retrieve a value from memory."""
        ...

    async def search(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        """Search memory by semantic similarity or keywords."""
        ...

    async def consolidate(self) -> None:
        """Consolidate and compress memory."""
        ...


# --- Evaluator Interface ---

class Evaluator(Protocol):
    """Interface for evaluation metrics."""

    @property
    def metric_name(self) -> str: ...

    async def score(
        self,
        prediction: str,
        reference: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> float:
        """Score a prediction against a reference."""
        ...

    async def batch_score(
        self,
        predictions: List[str],
        references: List[str],
        contexts: Optional[List[Dict[str, Any]]] = None,
    ) -> List[float]:
        """Score a batch of predictions."""
        ...
