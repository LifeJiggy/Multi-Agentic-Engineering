"""Graph orchestration module for the Multi-Agent Engineering System.

Provides DAG-based graph execution, DSL parsing, validation, parallel
execution, conditional routing, state management, visualization, and
debugging capabilities.
"""

from .engine import (
    GraphEngine,
    GraphNode,
    ExecutionMode,
    RetryPolicy,
    GraphExecutionResult,
    NodeExecutionRecord,
    DAGValidationError,
    NodeTimeoutError,
    GraphTimeoutError,
)
from .dsl import (
    GraphDSLParser,
    DSLGraphDefinition,
    DSLNodeDefinition,
    DSLEdgeDefinition,
    VariableInterpolator,
    ImportResolver,
    DSLParseError,
    DSLValidationError,
    DSLImportError,
)
from .validator import (
    GraphValidator,
    ValidationResult,
    ValidationIssue,
    Severity,
    ValidationCategory,
    ValidationRule,
    RequiredFieldRule,
    TypeCheckRule,
    EdgeValidationRule,
    ConfigValidationRule,
    PerformanceRule,
    SecurityRule,
)
from .executor import (
    ParallelExecutor,
    SynchronizationBarrier,
    TaskDefinition,
    TaskResult,
    TaskState,
    BatchResult,
    ExecutorState,
)
from .router import (
    ConditionalRouter,
    RouteRule,
    RouteCondition,
    RoutingResult,
    RouteAction,
    ComparisonOp,
    LogicalOp,
    ExpressionEvaluator,
)
from .state import (
    GraphState,
    StateScope,
    StateSnapshot,
    StateTransformer,
    StateChange,
    StateChangeType,
)
from .visualizer import (
    GraphVisualizer,
    RenderFormat,
    NodeVisualConfig,
    EdgeVisualConfig,
    ExecutionTrace,
    PerformanceData,
    NodeStyle,
)
from .debugger import (
    GraphDebugger,
    DebugState,
    DebugEvent,
    DebugSession,
    Breakpoint,
    BreakpointType,
    StateInspection,
)
from .nodes import (
    AgentNode,
    AgentNodeConfig,
    AgentNodeResult,
    ToolNode,
    ToolNodeConfig,
    ToolNodeResult,
    ConditionNode,
    ConditionBranch,
    ConditionClause,
    ConditionEvaluator,
    ConditionResult,
    ConditionOperator,
    MergeNode,
    MergeNodeConfig,
    MergeResult,
    MergeStrategy,
    TransformNode,
    TransformConfig,
    TransformStep,
    TransformOp,
)
from .templates import (
    LinearPipeline,
    PipelineStep,
    PipelineConfig,
    PipelineResult,
    MapReduceGraph,
    MapReduceConfig,
    MapReduceResult,
    MapTaskResult,
    SupervisorGraph,
    SupervisorConfig,
    SupervisorResult,
    WorkerConfig,
    WorkerStatus,
)

__all__ = [
    # Engine
    "GraphEngine", "GraphNode", "ExecutionMode", "RetryPolicy",
    "GraphExecutionResult", "NodeExecutionRecord",
    "DAGValidationError", "NodeTimeoutError", "GraphTimeoutError",
    # DSL
    "GraphDSLParser", "DSLGraphDefinition", "DSLNodeDefinition", "DSLEdgeDefinition",
    "VariableInterpolator", "ImportResolver",
    "DSLParseError", "DSLValidationError", "DSLImportError",
    # Validator
    "GraphValidator", "ValidationResult", "ValidationIssue",
    "Severity", "ValidationCategory", "ValidationRule",
    "RequiredFieldRule", "TypeCheckRule", "EdgeValidationRule",
    "ConfigValidationRule", "PerformanceRule", "SecurityRule",
    # Executor
    "ParallelExecutor", "SynchronizationBarrier", "TaskDefinition",
    "TaskResult", "TaskState", "BatchResult", "ExecutorState",
    # Router
    "ConditionalRouter", "RouteRule", "RouteCondition", "RoutingResult",
    "RouteAction", "ComparisonOp", "LogicalOp", "ExpressionEvaluator",
    # State
    "GraphState", "StateScope", "StateSnapshot", "StateTransformer",
    "StateChange", "StateChangeType",
    # Visualizer
    "GraphVisualizer", "RenderFormat", "NodeVisualConfig", "EdgeVisualConfig",
    "ExecutionTrace", "PerformanceData", "NodeStyle",
    # Debugger
    "GraphDebugger", "DebugState", "DebugEvent", "DebugSession",
    "Breakpoint", "BreakpointType", "StateInspection",
    # Nodes
    "AgentNode", "AgentNodeConfig", "AgentNodeResult",
    "ToolNode", "ToolNodeConfig", "ToolNodeResult",
    "ConditionNode", "ConditionBranch", "ConditionClause",
    "ConditionEvaluator", "ConditionResult", "ConditionOperator",
    "MergeNode", "MergeNodeConfig", "MergeResult", "MergeStrategy",
    "TransformNode", "TransformConfig", "TransformStep", "TransformOp",
    # Templates
    "LinearPipeline", "PipelineStep", "PipelineConfig", "PipelineResult",
    "MapReduceGraph", "MapReduceConfig", "MapReduceResult", "MapTaskResult",
    "SupervisorGraph", "SupervisorConfig", "SupervisorResult",
    "WorkerConfig", "WorkerStatus",
]
