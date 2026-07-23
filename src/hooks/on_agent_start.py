"""
Agent start hooks for the Multi-Agent Engineering System.

Provides hooks that execute when an agent starts: context initialization,
memory loading, tool registration, budget setup, and session tracking.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Set,
    Tuple,
    Type,
    Union,
)

from .base import (
    AsyncBaseHook,
    BaseHook,
    HookContext,
    HookPriority,
    HookResult,
    LifecycleEvent,
)

logger = logging.getLogger(__name__)


@dataclass
class AgentContext:
    """Context information for an agent session."""

    agent_id: str
    session_id: str
    agent_type: str = "default"
    created_at: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)
    config: Dict[str, Any] = field(default_factory=dict)
    parent_agent_id: Optional[str] = None
    task_id: Optional[str] = None


@dataclass
class ToolRegistration:
    """Registered tool information."""

    tool_name: str
    tool_class: Type
    enabled: bool = True
    config: Dict[str, Any] = field(default_factory=dict)
    priority: int = 50
    tags: Set[str] = field(default_factory=set)


@dataclass
class BudgetConfig:
    """Budget configuration for an agent session."""

    max_tokens: int = 100000
    max_cost: float = 10.0
    max_api_calls: int = 1000
    max_tool_uses: int = 500
    alert_threshold: float = 0.8


@dataclass
class MemoryConfig:
    """Memory loading configuration."""

    load_short_term: bool = True
    load_long_term: bool = True
    max_short_term_items: int = 100
    max_long_term_items: int = 50
    memory_types: List[str] = field(default_factory=lambda: ["episodic", "semantic"])


class ContextInitializationHook(BaseHook[Dict[str, Any]]):
    """Initializes agent context with default and custom values.

    Sets up the execution environment with necessary context,
    configuration, and metadata for the agent session.
    """

    def __init__(
        self,
        default_config: Optional[Dict[str, Any]] = None,
        context_initializers: Optional[List[Callable[[AgentContext], AgentContext]]] = None,
        inject_environment: bool = True,
        inject_timestamps: bool = True,
        priority: HookPriority = HookPriority.CRITICAL,
    ) -> None:
        super().__init__(name="ContextInitialization", priority=priority)
        self._default_config = default_config or {}
        self._context_initializers = context_initializers or []
        self._inject_environment = inject_environment
        self._inject_timestamps = inject_timestamps
        self._initialized_sessions: Set[str] = set()
        self._initialization_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_AGENT_START

    def _create_agent_context(self, data: Dict[str, Any]) -> AgentContext:
        """Create an AgentContext from the provided data."""
        return AgentContext(
            agent_id=data.get("agent_id", str(uuid.uuid4())),
            session_id=data.get("session_id", str(uuid.uuid4())),
            agent_type=data.get("agent_type", "default"),
            metadata=data.get("metadata", {}),
            config=data.get("config", {}),
            parent_agent_id=data.get("parent_agent_id"),
            task_id=data.get("task_id"),
        )

    def _apply_default_config(self, context: AgentContext) -> AgentContext:
        """Apply default configuration to the context."""
        for key, value in self._default_config.items():
            if key not in context.config:
                context.config[key] = value
        return context

    def _inject_environment_context(self, context: AgentContext) -> AgentContext:
        """Inject environment information into the context."""
        if self._inject_environment:
            import os
            context.metadata["environment"] = {
                "python_version": os.sys.version,
                "platform": os.name,
                "cwd": os.getcwd(),
                "pid": os.getpid(),
            }
        return context

    def _inject_timestamps(self, context: AgentContext) -> AgentContext:
        """Inject timing information into the context."""
        if self._inject_timestamps:
            context.metadata["start_time"] = datetime.now(timezone.utc).isoformat()
            context.metadata["start_timestamp"] = time.time()
        return context

    def _run_custom_initializers(self, context: AgentContext) -> AgentContext:
        """Run custom initializer functions."""
        for initializer in self._context_initializers:
            try:
                context = initializer(context)
            except Exception as exc:
                self._logger.warning("Context initializer failed: %s", exc)
        return context

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Initialize agent context."""
        agent_context = self._create_agent_context(data)
        agent_context = self._apply_default_config(agent_context)
        agent_context = self._inject_environment_context(agent_context)
        agent_context = self._inject_timestamps(agent_context)
        agent_context = self._run_custom_initializers(agent_context)

        self._initialized_sessions.add(agent_context.session_id)
        self._initialization_count += 1

        data["agent_context"] = agent_context
        data["agent_id"] = agent_context.agent_id
        data["session_id"] = agent_context.session_id
        data["config"] = agent_context.config
        data["metadata"] = agent_context.metadata

        self._logger.info(
            "Agent initialized: id=%s session=%s type=%s",
            agent_context.agent_id,
            agent_context.session_id,
            agent_context.agent_type,
        )

        return HookResult.ok(
            data=data,
            agent_id=agent_context.agent_id,
            session_id=agent_context.session_id,
        )

    @property
    def initialization_stats(self) -> Dict[str, Any]:
        """Initialization statistics."""
        return {
            "total_initializations": self._initialization_count,
            "active_sessions": len(self._initialized_sessions),
        }


class MemoryLoadingHook(BaseHook[Dict[str, Any]]):
    """Loads agent memory from persistent storage.

    Retrieves relevant context from short-term and long-term memory
    to provide the agent with historical knowledge.
    """

    def __init__(
        self,
        memory_store: Optional[Any] = None,
        config: Optional[MemoryConfig] = None,
        memory_transformers: Optional[List[Callable[[List[Dict[str, Any]]], List[Dict[str, Any]]]]] = None,
        relevance_filter: Optional[Callable[[Dict[str, Any], Dict[str, Any]], bool]] = None,
        priority: HookPriority = HookPriority.HIGH,
    ) -> None:
        super().__init__(name="MemoryLoading", priority=priority)
        self._memory_store = memory_store
        self._config = config or MemoryConfig()
        self._memory_transformers = memory_transformers or []
        self._relevance_filter = relevance_filter
        self._loaded_sessions: Dict[str, Dict[str, int]] = defaultdict(lambda: {"short_term": 0, "long_term": 0})
        self._total_loaded: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_AGENT_START

    def _load_short_term_memory(self, session_id: str) -> List[Dict[str, Any]]:
        """Load short-term (session) memory."""
        if not self._config.load_short_term:
            return []
        if not self._memory_store:
            return []

        try:
            if hasattr(self._memory_store, "get_short_term"):
                items = self._memory_store.get_short_term(
                    session_id, limit=self._config.max_short_term_items
                )
                return items if isinstance(items, list) else []
        except Exception as exc:
            self._logger.warning("Failed to load short-term memory: %s", exc)
        return []

    def _load_long_term_memory(
        self, session_id: str, agent_id: str
    ) -> List[Dict[str, Any]]:
        """Load long-term (persistent) memory."""
        if not self._config.load_long_term:
            return []
        if not self._memory_store:
            return []

        try:
            if hasattr(self._memory_store, "get_long_term"):
                items = self._memory_store.get_long_term(
                    agent_id, limit=self._config.max_long_term_items
                )
                return items if isinstance(items, list) else []
        except Exception as exc:
            self._logger.warning("Failed to load long-term memory: %s", exc)
        return []

    def _filter_by_relevance(
        self, memories: List[Dict[str, Any]], context: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """Filter memories by relevance to the current context."""
        if not self._relevance_filter:
            return memories
        return [m for m in memories if self._relevance_filter(m, context)]

    def _apply_transformers(
        self, memories: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Apply transformers to the loaded memories."""
        result = memories
        for transformer in self._memory_transformers:
            try:
                result = transformer(result)
            except Exception as exc:
                self._logger.warning("Memory transformer failed: %s", exc)
        return result

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Load agent memory."""
        session_id = context.session_id or data.get("session_id", "")
        agent_id = context.agent_id or data.get("agent_id", "")

        short_term = self._load_short_term_memory(session_id)
        long_term = self._load_long_term_memory(session_id, agent_id)

        all_memories = short_term + long_term
        filtered = self._filter_by_relevance(all_memories, data)
        transformed = self._apply_transformers(filtered)

        self._loaded_sessions[session_id]["short_term"] = len(short_term)
        self._loaded_sessions[session_id]["long_term"] = len(long_term)
        self._total_loaded += len(transformed)

        data["loaded_memories"] = transformed
        data["memory_stats"] = {
            "short_term_loaded": len(short_term),
            "long_term_loaded": len(long_term),
            "total_filtered": len(transformed),
        }

        self._logger.info(
            "Memory loaded: session=%s short=%d long=%d filtered=%d",
            session_id,
            len(short_term),
            len(long_term),
            len(transformed),
        )

        return HookResult.ok(
            data=data,
            memories_loaded=len(transformed),
            short_term_count=len(short_term),
            long_term_count=len(long_term),
        )

    @property
    def loading_stats(self) -> Dict[str, Any]:
        """Memory loading statistics."""
        return {
            "total_loaded": self._total_loaded,
            "sessions_loaded": len(self._loaded_sessions),
            "config": {
                "load_short_term": self._config.load_short_term,
                "load_long_term": self._config.load_long_term,
                "max_short_term": self._config.max_short_term_items,
                "max_long_term": self._config.max_long_term_items,
            },
        }


class ToolRegistrationHook(BaseHook[Dict[str, Any]]):
    """Registers available tools for the agent.

    Discovers, validates, and registers tools that the agent can use
    during its execution.
    """

    def __init__(
        self,
        tool_registry: Optional[Any] = None,
        auto_discover: bool = True,
        tool_configs: Optional[Dict[str, Dict[str, Any]]] = None,
        excluded_tools: Optional[Set[str]] = None,
        priority: HookPriority = HookPriority.HIGH,
    ) -> None:
        super().__init__(name="ToolRegistration", priority=priority)
        self._tool_registry = tool_registry
        self._auto_discover = auto_discover
        self._tool_configs = tool_configs or {}
        self._excluded_tools = excluded_tools or set()
        self._registered_tools: Dict[str, ToolRegistration] = {}
        self._registration_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_AGENT_START

    def _discover_tools(self) -> List[ToolRegistration]:
        """Auto-discover available tools."""
        if not self._auto_discover or not self._tool_registry:
            return []

        tools = []
        try:
            if hasattr(self._tool_registry, "list_tools"):
                tool_list = self._tool_registry.list_tools()
                for tool_info in tool_list:
                    name = tool_info.get("name", "") if isinstance(tool_info, dict) else str(tool_info)
                    if name and name not in self._excluded_tools:
                        tools.append(ToolRegistration(
                            tool_name=name,
                            tool_class=tool_info.get("class", object) if isinstance(tool_info, dict) else object,
                            config=self._tool_configs.get(name, {}),
                        ))
        except Exception as exc:
            self._logger.warning("Tool discovery failed: %s", exc)
        return tools

    def _validate_tool(self, registration: ToolRegistration) -> bool:
        """Validate a tool registration."""
        if not registration.tool_name:
            return False
        if registration.tool_name in self._excluded_tools:
            return False
        return True

    def _apply_tool_config(self, registration: ToolRegistration) -> ToolRegistration:
        """Apply configuration to a tool registration."""
        if registration.tool_name in self._tool_configs:
            registration.config.update(self._tool_configs[registration.tool_name])
        return registration

    def _register_with_registry(self, registration: ToolRegistration) -> bool:
        """Register tool with the external registry."""
        if not self._tool_registry:
            return True
        try:
            if hasattr(self._tool_registry, "register"):
                self._tool_registry.register(
                    registration.tool_name,
                    registration.tool_class,
                    config=registration.config,
                )
                return True
        except Exception as exc:
            self._logger.warning(
                "Failed to register tool '%s': %s",
                registration.tool_name,
                exc,
            )
        return False

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Register tools for the agent."""
        discovered = self._discover_tools()

        manual_tools = data.get("tools", [])
        for tool_info in manual_tools:
            name = tool_info.get("name", "") if isinstance(tool_info, dict) else str(tool_info)
            if name and name not in self._excluded_tools:
                discovered.append(ToolRegistration(
                    tool_name=name,
                    tool_class=tool_info.get("class", object) if isinstance(tool_info, dict) else object,
                    config=self._tool_configs.get(name, {}),
                ))

        registered = []
        for registration in discovered:
            if self._validate_tool(registration):
                registration = self._apply_tool_config(registration)
                if self._register_with_registry(registration):
                    self._registered_tools[registration.tool_name] = registration
                    registered.append(registration)
                    self._registration_count += 1

        data["registered_tools"] = [
            {
                "name": t.tool_name,
                "enabled": t.enabled,
                "config": t.config,
            }
            for t in registered
        ]
        data["tool_count"] = len(registered)

        self._logger.info(
            "Tools registered: %d tools for session %s",
            len(registered),
            context.session_id,
        )

        return HookResult.ok(
            data=data,
            tools_registered=len(registered),
            tool_names=[t.tool_name for t in registered],
        )

    def get_registered_tools(self) -> Dict[str, ToolRegistration]:
        """Get all registered tools."""
        return dict(self._registered_tools)

    @property
    def registration_stats(self) -> Dict[str, Any]:
        """Registration statistics."""
        return {
            "total_registrations": self._registration_count,
            "currently_registered": len(self._registered_tools),
            "excluded_count": len(self._excluded_tools),
        }


class BudgetInitializationHook(BaseHook[Dict[str, Any]]):
    """Initializes budget tracking for agent sessions.

    Sets up token, cost, and API call budgets with monitoring.
    """

    def __init__(
        self,
        default_budget: Optional[BudgetConfig] = None,
        budget_overrides: Optional[Dict[str, BudgetConfig]] = None,
        inherit_parent_budget: bool = True,
        priority: HookPriority = HookPriority.HIGH,
    ) -> None:
        super().__init__(name="BudgetInitialization", priority=priority)
        self._default_budget = default_budget or BudgetConfig()
        self._budget_overrides = budget_overrides or {}
        self._inherit_parent_budget = inherit_parent_budget
        self._session_budgets: Dict[str, BudgetConfig] = {}
        self._session_usage: Dict[str, Dict[str, float]] = defaultdict(
            lambda: {"tokens": 0, "cost": 0, "api_calls": 0, "tool_uses": 0}
        )

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_AGENT_START

    def _resolve_budget(self, data: Dict[str, Any]) -> BudgetConfig:
        """Resolve the budget configuration for this session."""
        agent_type = data.get("agent_type", "default")
        if agent_type in self._budget_overrides:
            return self._budget_overrides[agent_type]

        if self._inherit_parent_budget and "parent_budget" in data:
            parent = data["parent_budget"]
            if isinstance(parent, BudgetConfig):
                return BudgetConfig(
                    max_tokens=parent.max_tokens,
                    max_cost=parent.max_cost * 0.5,
                    max_api_calls=parent.max_api_calls,
                    max_tool_uses=parent.max_tool_uses,
                    alert_threshold=parent.alert_threshold,
                )

        custom_budget = data.get("budget")
        if isinstance(custom_budget, BudgetConfig):
            return custom_budget
        if isinstance(custom_budget, dict):
            return BudgetConfig(
                max_tokens=custom_budget.get("max_tokens", self._default_budget.max_tokens),
                max_cost=custom_budget.get("max_cost", self._default_budget.max_cost),
                max_api_calls=custom_budget.get("max_api_calls", self._default_budget.max_api_calls),
                max_tool_uses=custom_budget.get("max_tool_uses", self._default_budget.max_tool_uses),
                alert_threshold=custom_budget.get("alert_threshold", self._default_budget.alert_threshold),
            )

        return BudgetConfig(
            max_tokens=self._default_budget.max_tokens,
            max_cost=self._default_budget.max_cost,
            max_api_calls=self._default_budget.max_api_calls,
            max_tool_uses=self._default_budget.max_tool_uses,
            alert_threshold=self._default_budget.alert_threshold,
        )

    def _check_budget_health(self, budget: BudgetConfig) -> List[str]:
        """Check for potential budget issues."""
        warnings = []
        if budget.max_tokens < 1000:
            warnings.append("Very low token budget")
        if budget.max_cost < 0.01:
            warnings.append("Very low cost budget")
        if budget.alert_threshold > 0.95:
            warnings.append("Alert threshold very high")
        return warnings

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Initialize budget tracking."""
        session_id = context.session_id or data.get("session_id", "")
        budget = self._resolve_budget(data)
        warnings = self._check_budget_health(budget)

        self._session_budgets[session_id] = budget

        data["budget"] = {
            "max_tokens": budget.max_tokens,
            "max_cost": budget.max_cost,
            "max_api_calls": budget.max_api_calls,
            "max_tool_uses": budget.max_tool_uses,
            "alert_threshold": budget.alert_threshold,
        }
        data["budget_warnings"] = warnings

        self._logger.info(
            "Budget initialized: session=%s tokens=%d cost=$%.2f api_calls=%d",
            session_id,
            budget.max_tokens,
            budget.max_cost,
            budget.max_api_calls,
        )

        return HookResult.ok(
            data=data,
            budget=budget.__dict__,
            warnings=warnings,
        )

    def get_session_budget(self, session_id: str) -> Optional[BudgetConfig]:
        """Get budget for a session."""
        return self._session_budgets.get(session_id)

    def get_session_usage(self, session_id: str) -> Dict[str, float]:
        """Get current usage for a session."""
        return dict(self._session_usage.get(session_id, {}))

    @property
    def budget_stats(self) -> Dict[str, Any]:
        """Budget initialization statistics."""
        return {
            "active_budgets": len(self._session_budgets),
            "default_budget": self._default_budget.__dict__,
        }


class SessionTrackingHook(BaseHook[Dict[str, Any]]):
    """Tracks agent session lifecycle and metadata.

    Records session start, maintains session state, and provides
    session management capabilities.
    """

    def __init__(
        self,
        session_store: Optional[Any] = None,
        track_parent_child: bool = True,
        max_active_sessions: int = 100,
        session_timeout: float = 3600.0,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None:
        super().__init__(name="SessionTracking", priority=priority)
        self._session_store = session_store
        self._track_parent_child = track_parent_child
        self._max_active_sessions = max_active_sessions
        self._session_timeout = session_timeout
        self._active_sessions: Dict[str, Dict[str, Any]] = {}
        self._session_history: List[Dict[str, Any]] = []
        self._total_sessions: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_AGENT_START

    def _cleanup_expired_sessions(self) -> None:
        """Remove expired sessions."""
        now = time.time()
        expired = [
            sid
            for sid, info in self._active_sessions.items()
            if now - info.get("start_time", 0) > self._session_timeout
        ]
        for sid in expired:
            session_info = self._active_sessions.pop(sid)
            session_info["end_reason"] = "timeout"
            self._session_history.append(session_info)

    def _enforce_session_limit(self) -> None:
        """Enforce maximum active sessions limit."""
        if len(self._active_sessions) >= self._max_active_sessions:
            oldest = min(
                self._active_sessions,
                key=lambda s: self._active_sessions[s].get("start_time", 0),
            )
            session_info = self._active_sessions.pop(oldest)
            session_info["end_reason"] = "evicted"
            self._session_history.append(session_info)

    def _create_session_record(self, data: Dict[str, Any], context: HookContext) -> Dict[str, Any]:
        """Create a session record."""
        return {
            "session_id": context.session_id or str(uuid.uuid4()),
            "agent_id": context.agent_id or data.get("agent_id", ""),
            "agent_type": data.get("agent_type", "default"),
            "parent_session_id": data.get("parent_session_id"),
            "task_id": data.get("task_id"),
            "start_time": time.time(),
            "start_timestamp": datetime.now(timezone.utc).isoformat(),
            "metadata": data.get("metadata", {}),
            "status": "active",
        }

    def _link_parent_child(self, session_record: Dict[str, Any]) -> None:
        """Link child session to parent."""
        if not self._track_parent_child:
            return
        parent_id = session_record.get("parent_session_id")
        if parent_id and parent_id in self._active_sessions:
            parent = self._active_sessions[parent_id]
            children = parent.setdefault("child_sessions", [])
            children.append(session_record["session_id"])

    def _persist_session(self, session_record: Dict[str, Any]) -> None:
        """Persist session record to storage."""
        if not self._session_store:
            return
        try:
            if hasattr(self._session_store, "save_session"):
                self._session_store.save_session(session_record)
        except Exception as exc:
            self._logger.warning("Failed to persist session: %s", exc)

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Track session start."""
        self._cleanup_expired_sessions()
        self._enforce_session_limit()

        session_record = self._create_session_record(data, context)
        self._link_parent_child(session_record)

        self._active_sessions[session_record["session_id"]] = session_record
        self._total_sessions += 1

        self._persist_session(session_record)

        data["session_record"] = session_record
        data["session_id"] = session_record["session_id"]

        self._logger.info(
            "Session started: %s (agent=%s type=%s)",
            session_record["session_id"],
            session_record["agent_id"],
            session_record["agent_type"],
        )

        return HookResult.ok(
            data=data,
            session_id=session_record["session_id"],
            active_sessions=len(self._active_sessions),
        )

    def end_session(self, session_id: str, reason: str = "completed") -> None:
        """Mark a session as ended."""
        if session_id in self._active_sessions:
            session_info = self._active_sessions.pop(session_id)
            session_info["end_time"] = time.time()
            session_info["end_reason"] = reason
            session_info["status"] = "ended"
            session_info["duration"] = session_info["end_time"] - session_info["start_time"]
            self._session_history.append(session_info)

    def get_active_sessions(self) -> Dict[str, Dict[str, Any]]:
        """Get all active sessions."""
        return dict(self._active_sessions)

    def get_session_history(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Get session history."""
        return self._session_history[-limit:]

    @property
    def tracking_stats(self) -> Dict[str, Any]:
        """Session tracking statistics."""
        return {
            "total_sessions": self._total_sessions,
            "active_sessions": len(self._active_sessions),
            "history_size": len(self._session_history),
            "max_active": self._max_active_sessions,
        }


class ModelWarmupHook(BaseHook[Dict[str, Any]]):
    """Performs model warmup during agent start.

    Sends lightweight requests to prime the model cache and reduce
    cold-start latency for subsequent calls.
    """

    def __init__(
        self,
        warmup_models: Optional[List[str]] = None,
        warmup_prompt: str = "Hello",
        warmup_max_tokens: int = 1,
        skip_if_warm: bool = True,
        priority: HookPriority = HookPriority.LOW,
    ) -> None:
        super().__init__(name="ModelWarmup", priority=priority)
        self._warmup_models = warmup_models or []
        self._warmup_prompt = warmup_prompt
        self._warmup_max_tokens = warmup_max_tokens
        self._skip_if_warm = skip_if_warm
        self._warmed_models: Set[str] = set()
        self._warmup_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_AGENT_START

    def _is_model_warm(self, model: str) -> bool:
        """Check if a model has already been warmed up."""
        return self._skip_if_warm and model in self._warmed_models

    def _perform_warmup(self, model: str, data: Dict[str, Any]) -> bool:
        """Perform warmup for a model."""
        try:
            api_caller = data.get("api_caller")
            if api_caller and hasattr(api_caller, "call"):
                api_caller.call(
                    model=model,
                    prompt=self._warmup_prompt,
                    max_tokens=self._warmup_max_tokens,
                )
                self._warmed_models.add(model)
                return True
        except Exception as exc:
            self._logger.debug("Warmup for %s failed: %s", model, exc)
        return False

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Perform model warmup."""
        models_to_warm = self._warmup_models or [data.get("model", "")]
        warmed = []

        for model in models_to_warm:
            if model and not self._is_model_warm(model):
                if self._perform_warmup(model, data):
                    warmed.append(model)
                    self._warmup_count += 1

        data["warmup_models"] = warmed
        data["warmup_count"] = len(warmed)

        if warmed:
            self._logger.info("Model warmup: %s", ", ".join(warmed))

        return HookResult.ok(
            data=data,
            warmed_models=warmed,
            warmup_count=len(warmed),
        )

    @property
    def warmup_stats(self) -> Dict[str, Any]:
        """Warmup statistics."""
        return {
            "total_warmups": self._warmup_count,
            "warmed_models": list(self._warmed_models),
        }


class ConfigLoadingHook(BaseHook[Dict[str, Any]]):
    """Loads agent configuration from various sources.

    Merges configuration from defaults, environment, files, and
    runtime parameters.
    """

    def __init__(
        self,
        config_sources: Optional[List[Callable[[], Dict[str, Any]]]] = None,
        config_validators: Optional[List[Callable[[Dict[str, Any]], List[str]]]] = None,
        environment_prefix: str = "AGENT_",
        priority: HookPriority = HookPriority.HIGH,
    ) -> None:
        super().__init__(name="ConfigLoading", priority=priority)
        self._config_sources = config_sources or []
        self._config_validators = config_validators or []
        self._environment_prefix = environment_prefix
        self._loaded_configs: Dict[str, Dict[str, Any]] = {}
        self._load_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.ON_AGENT_START

    def _load_from_sources(self) -> Dict[str, Any]:
        """Load configuration from configured sources."""
        config = {}
        for source in self._config_sources:
            try:
                source_config = source()
                if isinstance(source_config, dict):
                    config.update(source_config)
            except Exception as exc:
                self._logger.warning("Config source failed: %s", exc)
        return config

    def _load_from_environment(self) -> Dict[str, Any]:
        """Load configuration from environment variables."""
        import os
        config = {}
        for key, value in os.environ.items():
            if key.startswith(self._environment_prefix):
                config_key = key[len(self._environment_prefix) :].lower()
                try:
                    config[config_key] = int(value)
                except ValueError:
                    try:
                        config[config_key] = float(value)
                    except ValueError:
                        if value.lower() in ("true", "yes", "1"):
                            config[config_key] = True
                        elif value.lower() in ("false", "no", "0"):
                            config[config_key] = False
                        else:
                            config[config_key] = value
        return config

    def _validate_config(self, config: Dict[str, Any]) -> List[str]:
        """Validate the merged configuration."""
        errors = []
        for validator in self._config_validators:
            try:
                validator_errors = validator(config)
                errors.extend(validator_errors)
            except Exception as exc:
                errors.append(f"Validator failed: {exc}")
        return errors

    def _merge_configs(
        self, base: Dict[str, Any], override: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Deep merge two configuration dictionaries."""
        result = dict(base)
        for key, value in override.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = self._merge_configs(result[key], value)
            else:
                result[key] = value
        return result

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Load and merge configuration."""
        config = self._load_from_sources()
        env_config = self._load_from_environment()
        config = self._merge_configs(config, env_config)

        runtime_config = data.get("config", {})
        config = self._merge_configs(config, runtime_config)

        errors = self._validate_config(config)
        if errors:
            self._logger.warning("Config validation warnings: %s", errors)

        self._loaded_configs[context.session_id] = config
        self._load_count += 1

        data["loaded_config"] = config
        data["config_errors"] = errors

        self._logger.info(
            "Config loaded: %d keys for session %s",
            len(config),
            context.session_id,
        )

        return HookResult.ok(
            data=data,
            config_keys=list(config.keys()),
            validation_errors=errors,
        )

    @property
    def loading_stats(self) -> Dict[str, Any]:
        """Configuration loading statistics."""
        return {
            "total_loads": self._load_count,
            "active_configs": len(self._loaded_configs),
            "source_count": len(self._config_sources),
        }
