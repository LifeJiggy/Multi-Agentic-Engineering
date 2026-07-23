"""
Tool Caller Module

Provides structured tool invocation with parameter validation,
result parsing, error handling, and retry logic for agent systems.
"""

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import (
    Any, Callable, Dict, List, Optional, Set, Tuple, Type, Union
)

logger = logging.getLogger(__name__)


class ToolError(Exception):
    """Base tool error."""
    pass


class ToolNotFoundError(ToolError):
    """Tool not found in registry."""
    def __init__(self, tool_name: str):
        self.tool_name = tool_name
        super().__init__(f"Tool not found: {tool_name}")


class ParameterValidationError(ToolError):
    """Parameter validation failed."""
    def __init__(self, tool_name: str, errors: List[str]):
        self.tool_name = tool_name
        self.errors = errors
        super().__init__(
            f"Validation failed for {tool_name}: {'; '.join(errors)}"
        )


class ToolExecutionError(ToolError):
    """Tool execution failed."""
    def __init__(self, tool_name: str, message: str, cause: Optional[Exception] = None):
        self.tool_name = tool_name
        self.cause = cause
        super().__init__(f"Execution error in {tool_name}: {message}")


class ToolTimeoutError(ToolError):
    """Tool execution timed out."""
    def __init__(self, tool_name: str, timeout: float):
        self.tool_name = tool_name
        self.timeout = timeout
        super().__init__(f"Timeout ({timeout}s) for tool: {tool_name}")


class RetryExhaustedError(ToolError):
    """All retry attempts exhausted."""
    def __init__(self, tool_name: str, attempts: int, last_error: Exception):
        self.tool_name = tool_name
        self.attempts = attempts
        self.last_error = last_error
        super().__init__(
            f"Retry exhausted for {tool_name} after {attempts} attempts"
        )


class ParameterType(Enum):
    """Supported parameter types."""
    STRING = "string"
    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    ARRAY = "array"
    OBJECT = "object"
    FILE = "file"


@dataclass
class ParameterSchema:
    """Schema for a tool parameter."""
    name: str
    param_type: ParameterType
    description: str = ""
    required: bool = False
    default: Any = None
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    pattern: Optional[str] = None
    enum: Optional[List[Any]] = None
    items_type: Optional[ParameterType] = None


@dataclass
class ToolSchema:
    """Schema defining a tool's interface."""
    name: str
    description: str
    parameters: List[ParameterSchema]
    return_type: ParameterType = ParameterType.OBJECT
    timeout_seconds: float = 30.0
    max_retries: int = 3
    tags: List[str] = field(default_factory=list)


@dataclass
class ToolResult:
    """Result of a tool invocation."""
    tool_name: str
    success: bool
    result: Any = None
    error: Optional[str] = None
    duration_ms: float = 0.0
    retry_count: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=datetime.now)


@dataclass
class RetryConfig:
    """Configuration for retry behavior."""
    max_retries: int = 3
    base_delay: float = 1.0
    max_delay: float = 60.0
    backoff_factor: float = 2.0
    retry_on: Tuple[Type[Exception], ...] = (ToolTimeoutError, ConnectionError)


class Tool:
    """Wrapper for a callable tool."""
    
    def __init__(
        self,
        name: str,
        func: Callable,
        schema: ToolSchema,
        transform_input: Optional[Callable] = None,
        transform_output: Optional[Callable] = None
    ):
        self.name = name
        self.func = func
        self.schema = schema
        self.transform_input = transform_input
        self.transform_output = transform_output
        self.call_count = 0
        self.error_count = 0
        self.total_time_ms = 0.0


class ToolCaller:
    """
    Manages tool invocation with validation, error handling, and retry logic.
    
    Features:
    - Tool registration with schema validation
    - Parameter type checking and coercion
    - Automatic retry with exponential backoff
    - Result caching
    - Execution history and statistics
    """
    
    def __init__(
        self,
        default_retry_config: Optional[RetryConfig] = None,
        enable_caching: bool = True,
        cache_ttl_seconds: int = 300
    ):
        """
        Initialize the tool caller.
        
        Args:
            default_retry_config: Default retry configuration
            enable_caching: Whether to cache results
            cache_ttl_seconds: Cache time-to-live
        """
        self._tools: Dict[str, Tool] = {}
        self._retry_config = default_retry_config or RetryConfig()
        self._enable_caching = enable_caching
        self._cache_ttl = cache_ttl_seconds
        self._cache: Dict[str, Tuple[Any, float]] = {}
        self._history: List[ToolResult] = []
        self._validators: Dict[str, Callable] = {}
        
        logger.info("ToolCaller initialized")
    
    def register_tool(
        self,
        name: str,
        func: Callable,
        schema: Optional[ToolSchema] = None,
        transform_input: Optional[Callable] = None,
        transform_output: Optional[Callable] = None
    ) -> None:
        """
        Register a tool.
        
        Args:
            name: Tool name
            func: Tool function
            schema: Tool schema
            transform_input: Input transformation function
            transform_output: Output transformation function
        """
        if schema is None:
            schema = ToolSchema(name=name, description="", parameters=[])
        
        tool = Tool(
            name=name,
            func=func,
            schema=schema,
            transform_input=transform_input,
            transform_output=transform_output
        )
        
        self._tools[name] = tool
        logger.info(f"Registered tool: {name}")
    
    def unregister_tool(self, name: str) -> bool:
        """Unregister a tool."""
        if name in self._tools:
            del self._tools[name]
            logger.info(f"Unregistered tool: {name}")
            return True
        return False
    
    def get_tool(self, name: str) -> Optional[Tool]:
        """Get a tool by name."""
        return self._tools.get(name)
    
    def list_tools(self) -> List[ToolSchema]:
        """List all registered tool schemas."""
        return [tool.schema for tool in self._tools.values()]
    
    def validate_parameters(
        self,
        tool_name: str,
        params: Dict[str, Any]
    ) -> Tuple[bool, List[str]]:
        """
        Validate parameters against tool schema.
        
        Args:
            tool_name: Tool name
            params: Parameters to validate
            
        Returns:
            Tuple of (is_valid, error_messages)
        """
        tool = self._tools.get(tool_name)
        if tool is None:
            return False, [f"Tool not found: {tool_name}"]
        
        errors = []
        schema = tool.schema
        
        schema_params = {p.name: p for p in schema.parameters}
        
        for param_name, param_schema in schema_params.items():
            value = params.get(param_name)
            
            if value is None:
                if param_schema.required:
                    if param_schema.default is None:
                        errors.append(f"Missing required parameter: {param_name}")
                continue
            
            type_valid = self._validate_type(value, param_schema)
            if not type_valid:
                errors.append(
                    f"Invalid type for {param_name}: "
                    f"expected {param_schema.param_type.value}"
                )
                continue
            
            constraint_errors = self._validate_constraints(value, param_schema)
            errors.extend(constraint_errors)
        
        for param_name in params:
            if param_name not in schema_params:
                errors.append(f"Unknown parameter: {param_name}")
        
        custom_validator = self._validators.get(tool_name)
        if custom_validator:
            try:
                custom_valid = custom_validator(params)
                if not custom_valid:
                    errors.append("Custom validation failed")
            except Exception as e:
                errors.append(f"Validator error: {e}")
        
        return len(errors) == 0, errors
    
    def _validate_type(self, value: Any, schema: ParameterSchema) -> bool:
        """Validate parameter type."""
        type_map = {
            ParameterType.STRING: str,
            ParameterType.INTEGER: int,
            ParameterType.FLOAT: (int, float),
            ParameterType.BOOLEAN: bool,
            ParameterType.ARRAY: list,
            ParameterType.OBJECT: dict,
        }
        
        expected_type = type_map.get(schema.param_type)
        if expected_type is None:
            return True
        
        return isinstance(value, expected_type)
    
    def _validate_constraints(
        self,
        value: Any,
        schema: ParameterSchema
    ) -> List[str]:
        """Validate parameter constraints."""
        errors = []
        
        if schema.min_value is not None and isinstance(value, (int, float)):
            if value < schema.min_value:
                errors.append(
                    f"{schema.name} must be >= {schema.min_value}"
                )
        
        if schema.max_value is not None and isinstance(value, (int, float)):
            if value > schema.max_value:
                errors.append(
                    f"{schema.name} must be <= {schema.max_value}"
                )
        
        if schema.pattern and isinstance(value, str):
            if not re.match(schema.pattern, value):
                errors.append(
                    f"{schema.name} doesn't match pattern: {schema.pattern}"
                )
        
        if schema.enum and value not in schema.enum:
            errors.append(
                f"{schema.name} must be one of: {schema.enum}"
            )
        
        return errors
    
    def register_validator(
        self,
        tool_name: str,
        validator: Callable[[Dict[str, Any]], bool]
    ) -> None:
        """Register a custom validator for a tool."""
        self._validators[tool_name] = validator
    
    async def call_tool(
        self,
        tool_name: str,
        params: Optional[Dict[str, Any]] = None,
        retry_config: Optional[RetryConfig] = None,
        timeout: Optional[float] = None
    ) -> ToolResult:
        """
        Call a tool with validation and retry logic.
        
        Args:
            tool_name: Tool to call
            params: Tool parameters
            retry_config: Override retry configuration
            timeout: Override timeout
            
        Returns:
            ToolResult
        """
        params = params or {}
        retry_config = retry_config or self._retry_config
        
        tool = self._tools.get(tool_name)
        if tool is None:
            return ToolResult(
                tool_name=tool_name,
                success=False,
                error=f"Tool not found: {tool_name}"
            )
        
        is_valid, errors = self.validate_parameters(tool_name, params)
        if not is_valid:
            return ToolResult(
                tool_name=tool_name,
                success=False,
                error=f"Validation failed: {'; '.join(errors)}"
            )
        
        cache_key = self._get_cache_key(tool_name, params)
        if self._enable_caching:
            cached = self._get_cached(cache_key)
            if cached is not None:
                logger.debug(f"Cache hit for {tool_name}")
                return ToolResult(
                    tool_name=tool_name,
                    success=True,
                    result=cached,
                    metadata={"cached": True}
                )
        
        if tool.transform_input:
            params = tool.transform_input(params)
        
        effective_timeout = timeout or tool.schema.timeout_seconds
        effective_retries = retry_config.max_retries or tool.schema.max_retries
        
        result = await self._execute_with_retry(
            tool, params, effective_timeout, effective_retries, retry_config
        )
        
        if result.success and self._enable_caching:
            self._set_cache(cache_key, result.result)
        
        self._history.append(result)
        tool.call_count += 1
        if not result.success:
            tool.error_count += 1
        
        return result
    
    async def _execute_with_retry(
        self,
        tool: Tool,
        params: Dict[str, Any],
        timeout: float,
        max_retries: int,
        retry_config: RetryConfig
    ) -> ToolResult:
        """Execute tool with retry logic."""
        last_error = None
        
        for attempt in range(max_retries + 1):
            start_time = time.time()
            
            try:
                if asyncio.iscoroutinefunction(tool.func):
                    result = await asyncio.wait_for(
                        tool.func(**params),
                        timeout=timeout
                    )
                else:
                    result = await asyncio.get_event_loop().run_in_executor(
                        None, lambda: tool.func(**params)
                    )
                
                if tool.transform_output:
                    result = tool.transform_output(result)
                
                duration_ms = (time.time() - start_time) * 1000
                tool.total_time_ms += duration_ms
                
                return ToolResult(
                    tool_name=tool.name,
                    success=True,
                    result=result,
                    duration_ms=duration_ms,
                    retry_count=attempt
                )
                
            except asyncio.TimeoutError:
                last_error = ToolTimeoutError(tool.name, timeout)
                logger.warning(
                    f"Tool {tool.name} timed out (attempt {attempt + 1})"
                )
                
            except retry_config.retry_on as e:
                last_error = e
                logger.warning(
                    f"Tool {tool.name} error (attempt {attempt + 1}): {e}"
                )
                
            except Exception as e:
                last_error = ToolExecutionError(tool.name, str(e), e)
                logger.error(
                    f"Tool {tool.name} failed (attempt {attempt + 1}): {e}"
                )
                break
            
            if attempt < max_retries:
                delay = min(
                    retry_config.base_delay * (retry_config.backoff_factor ** attempt),
                    retry_config.max_delay
                )
                logger.debug(f"Retrying {tool.name} in {delay}s")
                await asyncio.sleep(delay)
        
        duration_ms = (time.time() - start_time) * 1000 if 'start_time' in locals() else 0
        
        return ToolResult(
            tool_name=tool.name,
            success=False,
            error=str(last_error),
            duration_ms=duration_ms,
            retry_count=max_retries
        )
    
    def _get_cache_key(
        self,
        tool_name: str,
        params: Dict[str, Any]
    ) -> str:
        """Generate cache key."""
        param_str = json.dumps(params, sort_keys=True, default=str)
        return f"{tool_name}:{hash(param_str)}"
    
    def _get_cached(self, key: str) -> Optional[Any]:
        """Get cached result if valid."""
        if key in self._cache:
            value, timestamp = self._cache[key]
            if time.time() - timestamp < self._cache_ttl:
                return value
            del self._cache[key]
        return None
    
    def _set_cache(self, key: str, value: Any) -> None:
        """Set cached result."""
        self._cache[key] = (value, time.time())
    
    def clear_cache(self) -> int:
        """Clear cache. Returns number of entries cleared."""
        count = len(self._cache)
        self._cache.clear()
        return count
    
    def get_history(
        self,
        tool_name: Optional[str] = None,
        limit: int = 100
    ) -> List[ToolResult]:
        """Get execution history."""
        history = self._history
        if tool_name:
            history = [r for r in history if r.tool_name == tool_name]
        return history[-limit:]
    
    def get_stats(self, tool_name: Optional[str] = None) -> Dict[str, Any]:
        """Get execution statistics."""
        tools = (
            [self._tools[tool_name]]
            if tool_name and tool_name in self._tools
            else self._tools.values()
        )
        
        stats = {}
        for tool in tools:
            avg_time = (
                tool.total_time_ms / tool.call_count
                if tool.call_count > 0
                else 0
            )
            stats[tool.name] = {
                "call_count": tool.call_count,
                "error_count": tool.error_count,
                "success_rate": (
                    (tool.call_count - tool.error_count) / tool.call_count
                    if tool.call_count > 0
                    else 0
                ),
                "avg_time_ms": avg_time
            }
        
        return stats
    
    def reset_stats(self) -> None:
        """Reset all statistics."""
        for tool in self._tools.values():
            tool.call_count = 0
            tool.error_count = 0
            tool.total_time_ms = 0.0
        self._history.clear()
    
    def build_params_from_dict(
        self,
        tool_name: str,
        raw_params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Build validated parameters from raw dictionary.
        
        Applies type coercion and defaults.
        """
        tool = self._tools.get(tool_name)
        if tool is None:
            return raw_params
        
        result = {}
        schema_params = {p.name: p for p in tool.schema.parameters}
        
        for param_name, param_schema in schema_params.items():
            value = raw_params.get(param_name)
            
            if value is None:
                if param_schema.default is not None:
                    result[param_name] = param_schema.default
                elif param_schema.required:
                    continue
            else:
                result[param_name] = self._coerce_type(
                    value, param_schema.param_type
                )
        
        for key, value in raw_params.items():
            if key not in schema_params:
                result[key] = value
        
        return result
    
    def _coerce_type(self, value: Any, target_type: ParameterType) -> Any:
        """Coerce value to target type."""
        try:
            if target_type == ParameterType.STRING:
                return str(value)
            elif target_type == ParameterType.INTEGER:
                return int(value)
            elif target_type == ParameterType.FLOAT:
                return float(value)
            elif target_type == ParameterType.BOOLEAN:
                if isinstance(value, str):
                    return value.lower() in ("true", "1", "yes")
                return bool(value)
            elif target_type == ParameterType.ARRAY:
                if isinstance(value, str):
                    return json.loads(value)
                return list(value)
            elif target_type == ParameterType.OBJECT:
                if isinstance(value, str):
                    return json.loads(value)
                return dict(value)
        except (ValueError, TypeError, json.JSONDecodeError):
            pass
        
        return value
