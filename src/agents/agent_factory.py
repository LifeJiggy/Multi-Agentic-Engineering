"""
Agent Factory Module

Provides factory pattern for creating, composing, and cloning agent instances.
Supports configuration-driven agent creation, template-based instantiation,
and agent composition for complex multi-agent systems.
"""

import logging
import uuid
import copy
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import (
    Any, Callable, Dict, List, Optional, Type, Union, Tuple
)
from datetime import datetime

logger = logging.getLogger(__name__)


class AgentType(Enum):
    """Supported agent types."""
    REACT = "react"
    PLAN_EXECUTE = "plan_execute"
    REFLECT = "reflect"
    TREE_OF_THOUGHT = "tree_of_thought"
    MCTS = "mcts"
    SUPERVISOR = "supervisor"
    CUSTOM = "custom"


class AgentStatus(Enum):
    """Agent lifecycle status."""
    IDLE = "idle"
    CREATING = "creating"
    READY = "ready"
    RUNNING = "running"
    ERROR = "error"
    DESTROYED = "destroyed"


@dataclass
class AgentConfig:
    """Configuration for agent creation."""
    agent_type: AgentType
    agent_id: Optional[str] = None
    model_name: str = "gpt-4"
    temperature: float = 0.7
    max_tokens: int = 4096
    max_steps: int = 20
    timeout_seconds: int = 300
    tools: List[str] = field(default_factory=list)
    memory_config: Dict[str, Any] = field(default_factory=dict)
    custom_params: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class AgentTemplate:
    """Reusable agent template."""
    template_id: str
    name: str
    description: str
    config: AgentConfig
    tags: List[str] = field(default_factory=list)
    usage_count: int = 0
    created_at: datetime = field(default_factory=datetime.now)
    last_used: Optional[datetime] = None


@dataclass
class AgentInfo:
    """Information about a created agent."""
    agent_id: str
    agent_type: AgentType
    status: AgentStatus
    config: AgentConfig
    created_at: datetime
    last_active: Optional[datetime] = None
    task_count: int = 0
    error_count: int = 0


class AgentFactoryError(Exception):
    """Base exception for agent factory errors."""
    pass


class AgentCreationError(AgentFactoryError):
    """Error during agent creation."""
    def __init__(self, agent_type: str, message: str):
        self.agent_type = agent_type
        super().__init__(f"Failed to create {agent_type} agent: {message}")


class TemplateError(AgentFactoryError):
    """Error with agent templates."""
    def __init__(self, template_id: str, message: str):
        self.template_id = template_id
        super().__init__(f"Template {template_id}: {message}")


class CompositionError(AgentFactoryError):
    """Error during agent composition."""
    def __init__(self, message: str):
        super().__init__(f"Composition error: {message}")


class AgentFactory:
    """
    Factory for creating and managing agent instances.
    
    Supports:
    - Configuration-driven agent creation
    - Template-based instantiation
    - Agent composition for multi-agent systems
    - Agent cloning with modifications
    - Agent lifecycle management
    """
    
    def __init__(self):
        """Initialize the agent factory."""
        self._templates: Dict[str, AgentTemplate] = {}
        self._agents: Dict[str, AgentInfo] = {}
        self._agent_classes: Dict[AgentType, Type] = {}
        self._custom_creators: Dict[str, Callable] = {}
        self._composition_rules: Dict[str, Callable] = {}
        
        self._register_default_types()
        logger.info("AgentFactory initialized")
    
    def _register_default_types(self) -> None:
        """Register default agent types."""
        self._agent_classes = {
            AgentType.REACT: None,
            AgentType.PLAN_EXECUTE: None,
            AgentType.REFLECT: None,
            AgentType.TREE_OF_THOUGHT: None,
            AgentType.MCTS: None,
            AgentType.SUPERVISOR: None,
        }
    
    def register_agent_class(
        self,
        agent_type: AgentType,
        agent_class: Type
    ) -> None:
        """
        Register an agent class for a type.
        
        Args:
            agent_type: The agent type identifier
            agent_class: The class to instantiate
            
        Raises:
            ValueError: If agent_class is not a valid type
        """
        if not isinstance(agent_class, type):
            raise ValueError("agent_class must be a type")
        
        self._agent_classes[agent_type] = agent_class
        logger.info(f"Registered agent class for {agent_type.value}")
    
    def register_custom_creator(
        self,
        name: str,
        creator: Callable[[AgentConfig], Any]
    ) -> None:
        """
        Register a custom agent creator function.
        
        Args:
            name: Creator name identifier
            creator: Function that creates an agent from config
        """
        self._custom_creators[name] = creator
        logger.info(f"Registered custom creator: {name}")
    
    def register_composition_rule(
        self,
        name: str,
        rule: Callable[[List[Any]], Any]
    ) -> None:
        """
        Register a composition rule for combining agents.
        
        Args:
            name: Rule name identifier
            rule: Function that composes multiple agents
        """
        self._composition_rules[name] = rule
        logger.info(f"Registered composition rule: {name}")
    
    def create_agent(
        self,
        config: Union[AgentConfig, Dict[str, Any]]
    ) -> Any:
        """
        Create an agent from configuration.
        
        Args:
            config: Agent configuration (AgentConfig or dict)
            
        Returns:
            Created agent instance
            
        Raises:
            AgentCreationError: If creation fails
        """
        if isinstance(config, dict):
            config = self._dict_to_config(config)
        
        agent_id = config.agent_id or str(uuid.uuid4())
        config.agent_id = agent_id
        
        logger.info(
            f"Creating agent {agent_id} of type {config.agent_type.value}"
        )
        
        try:
            agent = self._instantiate_agent(config)
            
            info = AgentInfo(
                agent_id=agent_id,
                agent_type=config.agent_type,
                status=AgentStatus.READY,
                config=config,
                created_at=datetime.now()
            )
            self._agents[agent_id] = info
            
            logger.info(f"Agent {agent_id} created successfully")
            return agent
            
        except Exception as e:
            logger.error(f"Failed to create agent: {e}")
            raise AgentCreationError(
                config.agent_type.value, str(e)
            )
    
    def _instantiate_agent(self, config: AgentConfig) -> Any:
        """Instantiate agent based on configuration."""
        agent_class = self._agent_classes.get(config.agent_type)
        
        if agent_class is None:
            raise AgentCreationError(
                config.agent_type.value,
                "No class registered for this type"
            )
        
        kwargs = {
            "agent_id": config.agent_id,
            "config": config,
        }
        kwargs.update(config.custom_params)
        
        return agent_class(**kwargs)
    
    def _dict_to_config(self, data: Dict[str, Any]) -> AgentConfig:
        """Convert dictionary to AgentConfig."""
        agent_type_str = data.get("agent_type", "react")
        try:
            agent_type = AgentType(agent_type_str)
        except ValueError:
            agent_type = AgentType.CUSTOM
        
        return AgentConfig(
            agent_type=agent_type,
            agent_id=data.get("agent_id"),
            model_name=data.get("model_name", "gpt-4"),
            temperature=data.get("temperature", 0.7),
            max_tokens=data.get("max_tokens", 4096),
            max_steps=data.get("max_steps", 20),
            timeout_seconds=data.get("timeout_seconds", 300),
            tools=data.get("tools", []),
            memory_config=data.get("memory_config", {}),
            custom_params=data.get("custom_params", {}),
            metadata=data.get("metadata", {})
        )
    
    def create_from_template(
        self,
        template_id: str,
        overrides: Optional[Dict[str, Any]] = None
    ) -> Any:
        """
        Create an agent from a template.
        
        Args:
            template_id: Template identifier
            overrides: Optional configuration overrides
            
        Returns:
            Created agent instance
            
        Raises:
            TemplateError: If template not found or invalid
        """
        template = self._templates.get(template_id)
        if template is None:
            raise TemplateError(template_id, "Template not found")
        
        config = copy.deepcopy(template.config)
        
        if overrides:
            config = self._apply_overrides(config, overrides)
        
        template.usage_count += 1
        template.last_used = datetime.now()
        
        logger.info(
            f"Creating agent from template {template_id} "
            f"(usage: {template.usage_count})"
        )
        
        return self.create_agent(config)
    
    def _apply_overrides(
        self,
        config: AgentConfig,
        overrides: Dict[str, Any]
    ) -> AgentConfig:
        """Apply overrides to configuration."""
        for key, value in overrides.items():
            if hasattr(config, key):
                setattr(config, key, value)
            else:
                config.custom_params[key] = value
        return config
    
    def create_template(
        self,
        template_id: str,
        name: str,
        description: str,
        config: Union[AgentConfig, Dict[str, Any]],
        tags: Optional[List[str]] = None
    ) -> AgentTemplate:
        """
        Create a reusable agent template.
        
        Args:
            template_id: Unique template identifier
            name: Human-readable name
            description: Template description
            config: Agent configuration
            tags: Optional tags for categorization
            
        Returns:
            Created template
            
        Raises:
            TemplateError: If template_id already exists
        """
        if template_id in self._templates:
            raise TemplateError(template_id, "Template already exists")
        
        if isinstance(config, dict):
            config = self._dict_to_config(config)
        
        template = AgentTemplate(
            template_id=template_id,
            name=name,
            description=description,
            config=config,
            tags=tags or []
        )
        
        self._templates[template_id] = template
        logger.info(f"Created template: {template_id}")
        
        return template
    
    def get_template(self, template_id: str) -> Optional[AgentTemplate]:
        """Get a template by ID."""
        return self._templates.get(template_id)
    
    def list_templates(
        self,
        tags: Optional[List[str]] = None
    ) -> List[AgentTemplate]:
        """
        List available templates.
        
        Args:
            tags: Optional tag filter
            
        Returns:
            List of matching templates
        """
        templates = list(self._templates.values())
        
        if tags:
            templates = [
                t for t in templates
                if any(tag in t.tags for tag in tags)
            ]
        
        return templates
    
    def delete_template(self, template_id: str) -> bool:
        """
        Delete a template.
        
        Args:
            template_id: Template to delete
            
        Returns:
            True if deleted, False if not found
        """
        if template_id in self._templates:
            del self._templates[template_id]
            logger.info(f"Deleted template: {template_id}")
            return True
        return False
    
    def clone_agent(
        self,
        source_agent_id: str,
        overrides: Optional[Dict[str, Any]] = None,
        new_agent_id: Optional[str] = None
    ) -> Any:
        """
        Clone an existing agent with optional modifications.
        
        Args:
            source_agent_id: ID of agent to clone
            overrides: Optional configuration overrides
            new_agent_id: Optional new agent ID
            
        Returns:
            Cloned agent instance
            
        Raises:
            AgentCreationError: If source agent not found
        """
        source_info = self._agents.get(source_agent_id)
        if source_info is None:
            raise AgentCreationError(
                "unknown",
                f"Source agent {source_agent_id} not found"
            )
        
        config = copy.deepcopy(source_info.config)
        
        if new_agent_id:
            config.agent_id = new_agent_id
        else:
            config.agent_id = f"{source_agent_id}_clone_{uuid.uuid4().hex[:8]}"
        
        if overrides:
            config = self._apply_overrides(config, overrides)
        
        logger.info(
            f"Cloning agent {source_agent_id} to {config.agent_id}"
        )
        
        return self.create_agent(config)
    
    def compose_agents(
        self,
        agent_configs: List[Union[AgentConfig, Dict[str, Any]]],
        composition_rule: str = "supervisor"
    ) -> Any:
        """
        Compose multiple agents into a multi-agent system.
        
        Args:
            agent_configs: List of agent configurations
            composition_rule: Composition rule name
            
        Returns:
            Composed multi-agent system
            
        Raises:
            CompositionError: If composition fails
        """
        if not agent_configs:
            raise CompositionError("No agent configurations provided")
        
        agents = []
        for config in agent_configs:
            agent = self.create_agent(config)
            agents.append(agent)
        
        rule = self._composition_rules.get(composition_rule)
        if rule is None:
            logger.warning(
                f"No composition rule '{composition_rule}', "
                "using default supervisor"
            )
            return self._default_supervisor_composition(agents)
        
        logger.info(
            f"Composing {len(agents)} agents with rule: {composition_rule}"
        )
        
        return rule(agents)
    
    def _default_supervisor_composition(
        self,
        agents: List[Any]
    ) -> Dict[str, Any]:
        """Default supervisor composition."""
        return {
            "type": "supervisor",
            "workers": agents,
            "strategy": "round_robin",
            "created_at": datetime.now()
        }
    
    def get_agent_info(self, agent_id: str) -> Optional[AgentInfo]:
        """Get information about an agent."""
        return self._agents.get(agent_id)
    
    def list_agents(
        self,
        agent_type: Optional[AgentType] = None,
        status: Optional[AgentStatus] = None
    ) -> List[AgentInfo]:
        """
        List created agents.
        
        Args:
            agent_type: Optional type filter
            status: Optional status filter
            
        Returns:
            List of agent information
        """
        agents = list(self._agents.values())
        
        if agent_type:
            agents = [a for a in agents if a.agent_type == agent_type]
        
        if status:
            agents = [a for a in agents if a.status == status]
        
        return agents
    
    def update_agent_status(
        self,
        agent_id: str,
        status: AgentStatus
    ) -> bool:
        """
        Update agent status.
        
        Args:
            agent_id: Agent to update
            status: New status
            
        Returns:
            True if updated, False if not found
        """
        info = self._agents.get(agent_id)
        if info is None:
            return False
        
        info.status = status
        info.last_active = datetime.now()
        
        logger.debug(f"Agent {agent_id} status: {status.value}")
        return True
    
    def increment_task_count(self, agent_id: str) -> None:
        """Increment agent task count."""
        info = self._agents.get(agent_id)
        if info:
            info.task_count += 1
    
    def increment_error_count(self, agent_id: str) -> None:
        """Increment agent error count."""
        info = self._agents.get(agent_id)
        if info:
            info.error_count += 1
    
    def destroy_agent(self, agent_id: str) -> bool:
        """
        Destroy an agent and remove from tracking.
        
        Args:
            agent_id: Agent to destroy
            
        Returns:
            True if destroyed, False if not found
        """
        if agent_id in self._agents:
            self._agents[agent_id].status = AgentStatus.DESTROYED
            del self._agents[agent_id]
            logger.info(f"Destroyed agent: {agent_id}")
            return True
        return False
    
    def get_factory_stats(self) -> Dict[str, Any]:
        """Get factory statistics."""
        type_counts = {}
        status_counts = {}
        
        for info in self._agents.values():
            type_counts[info.agent_type.value] = (
                type_counts.get(info.agent_type.value, 0) + 1
            )
            status_counts[info.status.value] = (
                status_counts.get(info.status.value, 0) + 1
            )
        
        total_tasks = sum(a.task_count for a in self._agents.values())
        total_errors = sum(a.error_count for a in self._agents.values())
        
        return {
            "total_agents": len(self._agents),
            "total_templates": len(self._templates),
            "agents_by_type": type_counts,
            "agents_by_status": status_counts,
            "total_tasks_executed": total_tasks,
            "total_errors": total_errors,
            "error_rate": total_errors / max(total_tasks, 1)
        }
    
    def export_config(self, agent_id: str) -> Optional[Dict[str, Any]]:
        """
        Export agent configuration for recreation.
        
        Args:
            agent_id: Agent to export
            
        Returns:
            Configuration dictionary or None
        """
        info = self._agents.get(agent_id)
        if info is None:
            return None
        
        return {
            "agent_type": info.config.agent_type.value,
            "model_name": info.config.model_name,
            "temperature": info.config.temperature,
            "max_tokens": info.config.max_tokens,
            "max_steps": info.config.max_steps,
            "timeout_seconds": info.config.timeout_seconds,
            "tools": info.config.tools,
            "memory_config": info.config.memory_config,
            "custom_params": info.config.custom_params,
            "metadata": info.config.metadata
        }
    
    def create_batch(
        self,
        configs: List[Union[AgentConfig, Dict[str, Any]]]
    ) -> List[Any]:
        """
        Create multiple agents in batch.
        
        Args:
            configs: List of configurations
            
        Returns:
            List of created agents
        """
        agents = []
        for config in configs:
            try:
                agent = self.create_agent(config)
                agents.append(agent)
            except AgentCreationError as e:
                logger.error(f"Batch creation failed for one agent: {e}")
        
        logger.info(f"Batch created {len(agents)}/{len(configs)} agents")
        return agents
    
    def clear_all(self) -> Tuple[int, int]:
        """
        Clear all agents and templates.
        
        Returns:
            Tuple of (agents_cleared, templates_cleared)
        """
        agent_count = len(self._agents)
        template_count = len(self._templates)
        
        self._agents.clear()
        self._templates.clear()
        
        logger.info(
            f"Cleared {agent_count} agents and {template_count} templates"
        )
        
        return agent_count, template_count
