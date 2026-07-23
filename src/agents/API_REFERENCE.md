# Agents API Reference

This document provides the complete API reference for the agent system, including class definitions, method signatures, and configuration options.

## Class Hierarchy

```mermaid
classDiagram
    class BaseAgent {
        +str agent_id
        +str agent_type
        +AgentState state
        +MemorySystem memory
        +ToolRegistry tools
        +AgentConfig config
        +execute(task: str) AgentResult
        +think(observation: str) Thought
        +act(thought: Thought) Action
        +reflect(outcome: Outcome) Reflection
        +get_state() AgentState
        +reset() None
        +get_history() List~Message~
    }

    class AgentResult {
        +str answer
        +List~Step~ steps
        +float confidence
        +Dict metadata
        +bool success
        +str error
    }

    class AgentState {
        +str status
        +int step_count
        +float total_cost
        +List~Message~ messages
        +Dict context
    }

    class AgentConfig {
        +str model_name
        +float temperature
        +int max_tokens
        +int max_steps
        +float confidence_threshold
        +Dict tool_config
    }

    class Thought {
        +str content
        +float confidence
        +List~str~ reasoning
        +Dict metadata
    }

    class Action {
        +str tool_name
        +Dict parameters
        +str description
        +int priority
    }

    class Reflection {
        +str assessment
        +List~str~ issues
        +List~str~ suggestions
        +float quality_score
    }

    class Message {
        +str role
        +str content
        +str timestamp
        +Dict metadata
    }

    BaseAgent --> AgentResult
    BaseAgent --> AgentState
    BaseAgent --> AgentConfig
    BaseAgent --> Thought
    BaseAgent --> Action
    BaseAgent --> Reflection
    BaseAgent --> Message
```

## BaseAgent

The abstract base class for all agent implementations.

### Constructor

```python
class BaseAgent(ABC):
    def __init__(
        self,
        agent_id: str,
        agent_type: str,
        config: Optional[AgentConfig] = None,
        tools: Optional[ToolRegistry] = None,
        memory: Optional[MemorySystem] = None
    ) -> None:
        """
        Initialize the base agent.

        Args:
            agent_id: Unique identifier for this agent instance
            agent_type: Type of agent (react, plan_execute, reflect, etc.)
            config: Configuration for the agent's behavior
            tools: Registry of tools available to this agent
            memory: Memory system for storing/retrieving information

        Raises:
            ValueError: If agent_id is empty or agent_type is invalid
        """
```

### Core Methods

```python
@abstractmethod
async def execute(self, task: str) -> AgentResult:
    """
    Execute a task and return the result.

    Args:
        task: The task description to execute

    Returns:
        AgentResult containing the answer, steps taken, and metadata

    Raises:
        AgentError: If execution fails
        TimeoutError: If execution exceeds timeout
    """

@abstractmethod
async def think(self, observation: str) -> Thought:
    """
    Process an observation and generate a thought.

    Args:
        observation: The observation to process

    Returns:
        Thought containing the reasoning and decision
    """

@abstractmethod
async def act(self, thought: Thought) -> Action:
    """
    Convert a thought into an actionable step.

    Args:
        thought: The thought to convert to action

    Returns:
        Action containing the tool call and parameters
    """

@abstractmethod
async def reflect(self, outcome: Outcome) -> Reflection:
    """
    Reflect on an outcome and generate insights.

    Args:
        outcome: The outcome to reflect on

    Returns:
        Reflection containing assessment and suggestions
    """
```

### State Management

```python
def get_state(self) -> AgentState:
    """
    Get the current state of the agent.

    Returns:
        AgentState with current status, step count, and context
    """

def reset(self) -> None:
    """
    Reset the agent to its initial state.

    Clears conversation history, resets step counter, and
    prepares the agent for a new task.
    """

def get_history(self) -> List[Message]:
    """
    Get the conversation history.

    Returns:
        List of Message objects representing the conversation
    """
```

## ReActAgent

Thought-Observation-Action loop implementation.

```python
class ReActAgent(BaseAgent):
    def __init__(
        self,
        agent_id: str,
        config: Optional[AgentConfig] = None,
        tools: Optional[ToolRegistry] = None,
        memory: Optional[MemorySystem] = None,
        max_iterations: int = 10,
        confidence_threshold: float = 0.8
    ) -> None:
        """
        Initialize a ReAct agent.

        Args:
            agent_id: Unique identifier
            config: Agent configuration
            tools: Available tools
            memory: Memory system
            max_iterations: Maximum thought-action cycles
            confidence_threshold: Threshold to stop iterating
        """

    async def execute(self, task: str) -> AgentResult:
        """
        Execute task using ReAct loop.

        The agent will iterate through thought-action cycles
        until the confidence threshold is met or max iterations
        is reached.
        """

    async def _reason_cycle(self, observation: str) -> Action:
        """
        Single reasoning cycle.

        Args:
            observation: Current observation

        Returns:
            Action to take next
        """

    def _should_stop(self, thoughts: List[Thought]) -> bool:
        """
        Determine if the agent should stop iterating.

        Args:
            thoughts: List of thoughts generated so far

        Returns:
            True if agent should stop
        """
```

## PlanExecuteAgent

Plan creation and execution implementation.

```python
class PlanExecuteAgent(BaseAgent):
    def __init__(
        self,
        agent_id: str,
        config: Optional[AgentConfig] = None,
        tools: Optional[ToolRegistry] = None,
        memory: Optional[MemorySystem] = None,
        max_replans: int = 3
    ) -> None:
        """
        Initialize a Plan-Execute agent.

        Args:
            agent_id: Unique identifier
            config: Agent configuration
            tools: Available tools
            memory: Memory system
            max_replans: Maximum number of replanning attempts
        """

    async def execute(self, task: str) -> AgentResult:
        """
        Execute task by creating and following a plan.

        Creates an execution plan, follows it step by step,
        and replans if necessary.
        """

    async def _create_plan(self, task: str) -> Plan:
        """
        Create an execution plan for the task.

        Args:
            task: Task to plan for

        Returns:
            Plan with ordered steps
        """

    async def _execute_step(self, step: PlanStep) -> StepResult:
        """
        Execute a single plan step.

        Args:
            step: Step to execute

        Returns:
            StepResult with outcome
        """

    async def _replan(self, plan: Plan, result: StepResult) -> Plan:
        """
        Create a new plan based on execution results.

        Args:
            plan: Current plan
            result: Result of failed step

        Returns:
            Updated plan
        """
```

## ReflectAgent

Generate-critique-revise implementation.

```python
class ReflectAgent(BaseAgent):
    def __init__(
        self,
        agent_id: str,
        config: Optional[AgentConfig] = None,
        tools: Optional[ToolRegistry] = None,
        memory: Optional[MemorySystem] = None,
        max_reflections: int = 3,
        quality_threshold: float = 0.9
    ) -> None:
        """
        Initialize a Reflect agent.

        Args:
            agent_id: Unique identifier
            config: Agent configuration
            tools: Available tools
            memory: Memory system
            max_reflections: Maximum revision cycles
            quality_threshold: Target quality score
        """

    async def execute(self, task: str) -> AgentResult:
        """
        Execute task with self-reflection.

        Generates initial response, critiques it, and revises
        until quality threshold is met.
        """

    async def _initial_response(self, task: str) -> Response:
        """
        Generate initial response.

        Args:
            task: Task to respond to

        Returns:
            Initial Response
        """

    async def _self_critique(self, response: Response) -> Critique:
        """
        Critique the current response.

        Args:
            response: Response to critique

        Returns:
            Critique with issues and suggestions
        """

    async def _revise(
        self,
        response: Response,
        critique: Critique
    ) -> Response:
        """
        Revise response based on critique.

        Args:
            response: Current response
            critique: Critique to address

        Returns:
            Revised Response
        """
```

## TreeOfThoughtAgent

Multiple reasoning path exploration.

```python
class TreeOfThoughtAgent(BaseAgent):
    def __init__(
        self,
        agent_id: str,
        config: Optional[AgentConfig] = None,
        tools: Optional[ToolRegistry] = None,
        memory: Optional[MemorySystem] = None,
        branch_factor: int = 3,
        max_depth: int = 5,
        evaluator: Optional[Callable] = None
    ) -> None:
        """
        Initialize a Tree of Thoughts agent.

        Args:
            agent_id: Unique identifier
            config: Agent configuration
            tools: Available tools
            memory: Memory system
            branch_factor: Number of thoughts to generate per node
            max_depth: Maximum search depth
            evaluator: Custom evaluation function
        """

    async def execute(self, task: str) -> AgentResult:
        """
        Execute task using tree search.

        Explores multiple reasoning paths and selects the best.
        """

    async def _generate_thoughts(
        self,
        state: SearchState
    ) -> List[Thought]:
        """
        Generate candidate thoughts.

        Args:
            state: Current search state

        Returns:
            List of candidate thoughts
        """

    async def _evaluate_thoughts(
        self,
        thoughts: List[Thought]
    ) -> List[float]:
        """
        Evaluate thoughts.

        Args:
            thoughts: Thoughts to evaluate

        Returns:
            List of scores (0-1)
        """

    def _select_best(
        self,
        thoughts: List[Thought],
        scores: List[float]
    ) -> Thought:
        """
        Select the best thought.

        Args:
            thoughts: Candidate thoughts
            scores: Corresponding scores

        Returns:
            Best thought
        """
```

## MCTSAgent

Monte Carlo Tree Search implementation.

```python
class MCTSAgent(BaseAgent):
    def __init__(
        self,
        agent_id: str,
        config: Optional[AgentConfig] = None,
        tools: Optional[ToolRegistry] = None,
        memory: Optional[MemorySystem] = None,
        num_simulations: int = 100,
        exploration_weight: float = 1.414
    ) -> None:
        """
        Initialize an MCTS agent.

        Args:
            agent_id: Unique identifier
            config: Agent configuration
            tools: Available tools
            memory: Memory system
            num_simulations: Number of simulations to run
            exploration_weight: UCB1 exploration parameter
        """

    async def execute(self, task: str) -> AgentResult:
        """
        Execute task using MCTS.

        Runs multiple simulations to find optimal solution.
        """

    async def _select(self, node: MCTSNode) -> MCTSNode:
        """
        Select a node for expansion using UCB1.

        Args:
            node: Starting node

        Returns:
            Node to expand
        """

    async def _expand(self, node: MCTSNode) -> MCTSNode:
        """
        Expand a node with new children.

        Args:
            node: Node to expand

        Returns:
            New child node
        """

    async def _simulate(self, node: MCTSNode) -> float:
        """
        Simulate from a node to get reward.

        Args:
            node: Node to simulate from

        Returns:
            Reward value (0-1)
        """

    def _backpropagate(
        self,
        node: MCTSNode,
        reward: float
    ) -> None:
        """
        Backpropagate reward up the tree.

        Args:
            node: Leaf node
            reward: Reward value
        """
```

## SupervisorAgent

Multi-agent orchestration.

```python
class SupervisorAgent(BaseAgent):
    def __init__(
        self,
        agent_id: str,
        config: Optional[AgentConfig] = None,
        tools: Optional[ToolRegistry] = None,
        memory: Optional[MemorySystem] = None,
        workers: Optional[List[BaseAgent]] = None,
        strategy: DelegationStrategy = DelegationStrategy.ROUND_ROBIN
    ) -> None:
        """
        Initialize a Supervisor agent.

        Args:
            agent_id: Unique identifier
            config: Agent configuration
            tools: Available tools
            memory: Memory system
            workers: List of worker agents
            strategy: Task delegation strategy
        """

    async def execute(self, task: str) -> AgentResult:
        """
        Execute task by delegating to workers.

        Analyzes task, decomposes into subtasks, delegates
        to appropriate workers, and aggregates results.
        """

    async def _analyze_task(self, task: str) -> TaskAnalysis:
        """
        Analyze task for decomposition.

        Args:
            task: Task to analyze

        Returns:
            TaskAnalysis with subtasks and requirements
        """

    async def _delegate(
        self,
        subtask: Subtask,
        worker: BaseAgent
    ) -> SubtaskResult:
        """
        Delegate subtask to a worker.

        Args:
            subtask: Subtask to execute
            worker: Worker agent

        Returns:
            SubtaskResult
        """

    async def _aggregate(
        self,
        results: List[SubtaskResult]
    ) -> AgentResult:
        """
        Aggregate worker results.

        Args:
            results: Results from workers

        Returns:
            Combined AgentResult
        """
```

## Configuration Options

### AgentConfig

```python
@dataclass
class AgentConfig:
    model_name: str = "gpt-4"
    temperature: float = 0.7
    max_tokens: int = 4096
    max_steps: int = 20
    confidence_threshold: float = 0.8
    timeout_seconds: int = 300
    retry_attempts: int = 3
    tool_config: Dict[str, Any] = field(default_factory=dict)
    memory_config: Dict[str, Any] = field(default_factory=dict)
    custom_instructions: Optional[str] = None
```

### ToolRegistry

```python
class ToolRegistry:
    def register(
        self,
        name: str,
        func: Callable,
        schema: Dict[str, Any],
        description: str
    ) -> None:
        """Register a new tool."""

    def unregister(self, name: str) -> None:
        """Remove a tool."""

    def get(self, name: str) -> Optional[Tool]:
        """Get a tool by name."""

    def list_tools(self) -> List[ToolInfo]:
        """List all available tools."""

    def validate_params(
        self,
        name: str,
        params: Dict[str, Any]
    ) -> bool:
        """Validate parameters against schema."""
```

## Error Types

```python
class AgentError(Exception):
    """Base agent error."""
    pass

class ToolError(AgentError):
    """Tool execution error."""
    def __init__(self, tool_name: str, message: str):
        self.tool_name = tool_name
        super().__init__(f"Tool {tool_name}: {message}")

class ValidationError(AgentError):
    """Parameter validation error."""
    def __init__(self, field: str, message: str):
        self.field = field
        super().__init__(f"Validation {field}: {message}")

class TimeoutError(AgentError):
    """Execution timeout error."""
    pass

class MaxIterationsError(AgentError):
    """Maximum iterations exceeded."""
    def __init__(self, max_iter: int):
        self.max_iterations = max_iter
        super().__init__(f"Max iterations ({max_iter}) exceeded")
```

## Enums

```python
class AgentType(Enum):
    REACT = "react"
    PLAN_EXECUTE = "plan_execute"
    REFLECT = "reflect"
    TREE_OF_THOUGHT = "tree_of_thought"
    MCTS = "mcts"
    SUPERVISOR = "supervisor"

class DelegationStrategy(Enum):
    ROUND_ROBIN = "round_robin"
    LOAD_BALANCED = "load_balanced"
    SKILL_BASED = "skill_based"
    COST_OPTIMIZED = "cost_optimized"

class AgentStatus(Enum):
    IDLE = "idle"
    PLANNING = "planning"
    EXECUTING = "executing"
    THINKING = "thinking"
    REFLECTING = "reflecting"
    COMPLETED = "completed"
    FAILED = "failed"
    ERROR = "error"
```
