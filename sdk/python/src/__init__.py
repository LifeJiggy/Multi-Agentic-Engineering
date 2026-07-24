"""Multi-Agent Engineering System Python SDK.

This SDK provides a typed, production-ready client for interacting with the
Multi-Agent Engineering System API. It supports both synchronous and
asynchronous usage, automatic retries, streaming, and comprehensive error handling.

Covers all 20 modules: core, memory, storage, token_optimization, hooks,
self_evolution, rules, knowledge, tasks, skills, models, prompts, agents,
loops, graphs, tools, context, eval, server, utils.

Basic usage::

    from multi_agent import MultiAgentClient, PromptCreate, ExecuteRequest

    client = MultiAgentClient(base_url="http://localhost:8000", api_key="sk-...")

    # Create a prompt
    prompt = client.prompts.create(PromptCreate(
        name="code-review",
        template="Review the following code: {{code}}",
        variables=["code"],
    ))

    # Execute an agent
    result = client.agents.execute(ExecuteRequest(
        agent_id="reviewer-01",
        inputs={"code": "def foo(): pass"},
    ))

    # Store memory
    client.memory.store("default", "user_pref", {"theme": "dark"})

    # Run a task
    client.tasks.create(TaskCreate(name="deploy", priority="high"))
"""

from __future__ import annotations

# --- Clients ---
from multi_agent.client import AsyncMultiAgentClient, MultiAgentClient

# --- Core models ---
from multi_agent.models import (
    AgentConfig,
    AgentStatus,
    Checkpoint,
    CreateEvalRequest,
    CreateGraphRequest,
    EvalMetric,
    EvalResult,
    EvalStatus,
    ExecuteRequest,
    ExecuteResponse,
    ExecutionStatus,
    Graph,
    GraphEdge,
    GraphNode,
    GraphStatus,
    LoopConfig,
    LoopIteration,
    LoopResult,
    LoopState,
    Message,
    MessageRole,
    PaginatedResponse,
    PaginationMeta,
    Prompt,
    PromptCreate,
    PromptUpdate,
    PromptVersion,
    StreamChunk,
    ToolCall,
    TokenUsage,
    UpdateGraphRequest,
    ListParams,
    SortOrder,
    Conversation,
    ConversationMessage,
)

# --- Memory models ---
from multi_agent.models import (
    MemoryEntry,
    MemoryNamespace,
    MemorySearchRequest,
    MemorySearchResult,
    MemoryStoreRequest,
)

# --- Storage models ---
from multi_agent.models import (
    StorageEntry,
    StorageListRequest,
    StorageUploadRequest,
)

# --- Token optimization models ---
from multi_agent.models import (
    TokenBudget,
    TokenOptimizeRequest,
    TokenOptimizationResult,
    TokenUsageRecord,
)

# --- Hooks models ---
from multi_agent.models import (
    Hook,
    HookCreate,
    HookEvent,
    HookTrigger,
)

# --- Self-evolution models ---
from multi_agent.models import (
    EvolutionEntry,
    EvolutionRequest,
    EvolutionStrategy,
    EvolutionSuggestion,
)

# --- Rules models ---
from multi_agent.models import (
    AuditEntry,
    Rule,
    RuleCreate,
    RuleResult,
)

# --- Knowledge models ---
from multi_agent.models import (
    KnowledgeGraph,
    KnowledgeGraphEdge,
    KnowledgeGraphNode,
    KnowledgeIndexRequest,
    KnowledgeItem,
    KnowledgeQuery,
)

# --- Tasks models ---
from multi_agent.models import (
    Task,
    TaskCreate,
    TaskPriority,
    TaskResult,
    TaskSchedule,
    TaskStatus,
)

# --- Skills models ---
from multi_agent.models import (
    Skill,
    SkillComposeRequest,
    SkillCreate,
    SkillExecution,
    SkillMatch,
)

# --- Models module (LLM) ---
from multi_agent.models import (
    ModelBenchmark,
    ModelConfig,
    ModelInfo,
    ModelListRequest,
)

# --- Tools models ---
from multi_agent.models import (
    Tool,
    ToolCreate,
    ToolMonitorEntry,
    ToolResult,
    ToolSchema,
)

# --- Context models ---
from multi_agent.models import (
    ContextEntry,
    ContextGetRequest,
    ContextSetRequest,
    ContextWindow,
)

# --- Server models ---
from multi_agent.models import (
    HealthCheck,
    ServerConfig,
    ServerMetrics,
    ServerStatus,
)

# --- Utils models ---
from multi_agent.models import (
    CacheConfig,
    LogConfig,
    RateLimitConfig,
    RetryConfig,
    SDKInfo,
)

# --- Error hierarchy ---
from multi_agent.errors import (
    AgentError,
    AuthenticationError,
    CircuitBreakerError,
    ConflictError,
    ErrorCode,
    GraphError,
    InternalError,
    LoopError,
    ModelError,
    MultiAgentError,
    NotFoundError,
    RateLimitError,
    ServerError,
    TimeoutError,
    ToolError,
    ValidationError,
)

# --- Auth ---
from multi_agent.auth import (
    APIKeyAuth,
    AuthMiddleware,
    AuthProvider,
    JWTAuth,
    OAuth2Auth,
)

# --- Streaming ---
from multi_agent.streaming import (
    AsyncStreamManager,
    ReconnectionPolicy,
    StreamBuffer,
    StreamCallbacks,
    StreamChunk as StreamEventChunk,
    StreamEvent,
    StreamFilter,
    StreamManager,
)

# --- Pagination ---
from multi_agent.pagination import (
    AsyncPaginator,
    AutoPaginator,
    CursorPaginator,
    PagePaginator,
    Paginator,
)

# --- Webhooks ---
from multi_agent.webhooks import (
    RetryPolicy,
    WebhookConfig,
    WebhookDelivery,
    WebhookEntry,
    WebhookEvent,
    WebhookFilter,
    WebhookManager,
    WebhookVerifier,
)

# --- Batch ---
from multi_agent.batch import (
    AsyncBatchRunner,
    BatchConfig,
    BatchItem,
    BatchJob,
    BatchProgress,
    BatchResult,
    BatchRunner,
    ParallelExecutor,
    ResultAggregator,
)

# --- Config ---
from multi_agent.config import (
    ConfigBuilder,
    ConfigLoader,
    ConfigValidator,
    Environment,
    SDKConfig,
)

# Legacy error aliases from models.py
from multi_agent.models import SDKError, APIError

__version__ = "0.2.0"

__all__ = [
    # =====================
    # Clients
    # =====================
    "MultiAgentClient",
    "AsyncMultiAgentClient",
    # =====================
    # Core / Prompt models
    # =====================
    "Prompt",
    "PromptCreate",
    "PromptUpdate",
    "PromptVersion",
    "Message",
    "MessageRole",
    "Conversation",
    "ConversationMessage",
    # =====================
    # Agent models
    # =====================
    "AgentConfig",
    "AgentStatus",
    "ExecuteRequest",
    "ExecuteResponse",
    "ExecutionStatus",
    "ToolCall",
    "TokenUsage",
    # =====================
    # Graph models
    # =====================
    "Graph",
    "GraphNode",
    "GraphEdge",
    "GraphStatus",
    "CreateGraphRequest",
    "UpdateGraphRequest",
    # =====================
    # Eval models
    # =====================
    "EvalResult",
    "EvalMetric",
    "EvalStatus",
    "CreateEvalRequest",
    # =====================
    # Memory models
    # =====================
    "MemoryEntry",
    "MemoryNamespace",
    "MemorySearchRequest",
    "MemorySearchResult",
    "MemoryStoreRequest",
    # =====================
    # Storage models
    # =====================
    "StorageEntry",
    "StorageUploadRequest",
    "StorageListRequest",
    # =====================
    # Token Optimization models
    # =====================
    "TokenBudget",
    "TokenUsageRecord",
    "TokenOptimizationResult",
    "TokenOptimizeRequest",
    # =====================
    # Hooks models
    # =====================
    "Hook",
    "HookCreate",
    "HookEvent",
    "HookTrigger",
    # =====================
    # Self-Evolution models
    # =====================
    "EvolutionEntry",
    "EvolutionStrategy",
    "EvolutionSuggestion",
    "EvolutionRequest",
    # =====================
    # Rules models
    # =====================
    "Rule",
    "RuleCreate",
    "RuleResult",
    "AuditEntry",
    # =====================
    # Knowledge models
    # =====================
    "KnowledgeItem",
    "KnowledgeGraph",
    "KnowledgeGraphNode",
    "KnowledgeGraphEdge",
    "KnowledgeQuery",
    "KnowledgeIndexRequest",
    # =====================
    # Tasks models
    # =====================
    "Task",
    "TaskCreate",
    "TaskResult",
    "TaskSchedule",
    "TaskStatus",
    "TaskPriority",
    # =====================
    # Skills models
    # =====================
    "Skill",
    "SkillCreate",
    "SkillMatch",
    "SkillExecution",
    "SkillComposeRequest",
    # =====================
    # Models module (LLM management)
    # =====================
    "ModelInfo",
    "ModelConfig",
    "ModelBenchmark",
    "ModelListRequest",
    # =====================
    # Loops models
    # =====================
    "LoopConfig",
    "LoopState",
    "LoopIteration",
    "Checkpoint",
    "LoopResult",
    # =====================
    # Tools models
    # =====================
    "Tool",
    "ToolCreate",
    "ToolResult",
    "ToolSchema",
    "ToolMonitorEntry",
    # =====================
    # Context models
    # =====================
    "ContextEntry",
    "ContextWindow",
    "ContextSetRequest",
    "ContextGetRequest",
    # =====================
    # Streaming models
    # =====================
    "StreamChunk",
    "StreamEvent",
    "StreamEventChunk",
    "StreamManager",
    "AsyncStreamManager",
    "StreamFilter",
    "StreamBuffer",
    "ReconnectionPolicy",
    "StreamCallbacks",
    # =====================
    # Pagination
    # =====================
    "Paginator",
    "CursorPaginator",
    "PagePaginator",
    "AsyncPaginator",
    "AutoPaginator",
    # =====================
    # Server models
    # =====================
    "ServerStatus",
    "ServerConfig",
    "HealthCheck",
    "ServerMetrics",
    # =====================
    # Utils models
    # =====================
    "RetryConfig",
    "RateLimitConfig",
    "CacheConfig",
    "LogConfig",
    "SDKInfo",
    # =====================
    # Common models
    # =====================
    "PaginatedResponse",
    "PaginationMeta",
    "ListParams",
    "SortOrder",
    # =====================
    # Error hierarchy
    # =====================
    "MultiAgentError",
    "SDKError",
    "APIError",
    "AuthenticationError",
    "NotFoundError",
    "RateLimitError",
    "ValidationError",
    "ConflictError",
    "InternalError",
    "ServerError",
    "TimeoutError",
    "CircuitBreakerError",
    "ModelError",
    "AgentError",
    "ToolError",
    "GraphError",
    "LoopError",
    "ErrorCode",
    # =====================
    # Authentication
    # =====================
    "AuthProvider",
    "APIKeyAuth",
    "JWTAuth",
    "OAuth2Auth",
    "AuthMiddleware",
    # =====================
    # Webhooks
    # =====================
    "WebhookEvent",
    "WebhookConfig",
    "WebhookEntry",
    "WebhookDelivery",
    "WebhookManager",
    "WebhookVerifier",
    "WebhookFilter",
    "RetryPolicy",
    # =====================
    # Batch operations
    # =====================
    "BatchRunner",
    "AsyncBatchRunner",
    "BatchJob",
    "BatchItem",
    "BatchResult",
    "BatchProgress",
    "BatchConfig",
    "ParallelExecutor",
    "ResultAggregator",
    # =====================
    # Configuration
    # =====================
    "SDKConfig",
    "ConfigLoader",
    "ConfigValidator",
    "ConfigBuilder",
    "Environment",
]
