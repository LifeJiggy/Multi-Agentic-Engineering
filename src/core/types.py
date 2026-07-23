"""Shared type definitions for the Multi-Agent Engineering System."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional, Protocol, Union
from dataclasses import dataclass, field
from datetime import datetime
import uuid


# --- Enums ---

class AgentState(Enum):
    IDLE = "idle"
    PLANNING = "planning"
    THINKING = "thinking"
    ACTING = "acting"
    OBSERVING = "observing"
    REFLECTING = "reflecting"
    ERROR = "error"
    DONE = "done"


class LoopState(Enum):
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"
    CHECKPOINTING = "checkpointing"
    ERROR = "error"
    COMPLETED = "completed"
    ABORTED = "aborted"


class GraphNodeStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class ToolStatus(Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


class ModelCapability(Enum):
    TEXT_GENERATION = "text_generation"
    VISION = "vision"
    CODE_GENERATION = "code_generation"
    FUNCTION_CALLING = "function_calling"
    STREAMING = "streaming"
    EMBEDDINGS = "embeddings"


class SafetyLevel(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    MAXIMUM = "maximum"


# --- Data Classes ---

@dataclass
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0


@dataclass
class ModelConfig:
    model_id: str
    provider: str
    api_key_env: str
    base_url: Optional[str] = None
    max_context_window: int = 128000
    supports_streaming: bool = True
    supports_function_calling: bool = True
    capabilities: List[ModelCapability] = field(default_factory=list)
    cost_per_1k_input: float = 0.0
    cost_per_1k_output: float = 0.0


@dataclass
class ToolConfig:
    tool_id: str
    name: str
    description: str
    capabilities: List[str] = field(default_factory=list)
    timeout_seconds: float = 30.0
    max_retries: int = 3


@dataclass
class AgentConfig:
    agent_id: str
    name: str
    model_id: str
    system_prompt: str = ""
    max_steps: int = 50
    token_budget: int = 100000
    time_budget_seconds: float = 300.0
    tools: List[str] = field(default_factory=list)
    temperature: float = 0.7


@dataclass
class LoopConfig:
    loop_id: str
    max_iterations: int = 100
    token_budget: int = 500000
    time_budget_seconds: float = 600.0
    checkpoint_interval: int = 5
    retry_max: int = 3
    circuit_breaker_threshold: int = 5


@dataclass
class GraphConfig:
    graph_id: str
    name: str
    description: str = ""
    max_concurrent_nodes: int = 4
    node_timeout_seconds: float = 120.0
    graph_timeout_seconds: float = 600.0
    retry_policy: str = "none"


@dataclass
class Event:
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: datetime = field(default_factory=datetime.utcnow)
    source: str = ""
    event_type: str = ""
    data: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Checkpoint:
    checkpoint_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: datetime = field(default_factory=datetime.utcnow)
    state: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class EvalResult:
    task_id: str = ""
    score: float = 0.0
    metrics: Dict[str, float] = field(default_factory=dict)
    latency_ms: float = 0.0
    token_usage: Optional[TokenUsage] = None
    timestamp: datetime = field(default_factory=datetime.utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)
