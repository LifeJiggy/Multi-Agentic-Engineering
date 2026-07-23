"""Agent benchmarks.

Evaluates agent capabilities including tool-use accuracy, multi-step
reasoning, planning, memory, and error recovery.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class AgentTaskType(str, Enum):
    """Types of agent evaluation tasks."""

    TOOL_SELECTION = "tool_selection"
    TOOL_CHAINING = "tool_chaining"
    MULTI_STEP_REASONING = "multi_step_reasoning"
    PLANNING = "planning"
    ERROR_RECOVERY = "error_recovery"
    MEMORY_RECALL = "memory_recall"
    PARALLEL_EXECUTION = "parallel_execution"
    CONDITIONAL_LOGIC = "conditional_logic"
    ARGUMENT_CONSTRUCTION = "argument_construction"
    RESULT_INTERPRETATION = "result_interpretation"
    CONSTRAINT_SATISFACTION = "constraint_satisfaction"
    AMBIGUITY_RESOLUTION = "ambiguity_resolution"


class AgentDifficulty(str, Enum):
    """Difficulty levels for agent tasks."""

    BASIC = "basic"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"
    EXPERT = "expert"


@dataclass
class ToolDefinition:
    """Definition of a tool available to the agent."""

    name: str
    description: str
    parameters: Dict[str, Any] = field(default_factory=dict)
    required_params: List[str] = field(default_factory=list)
    returns: str = "string"
    side_effects: bool = False
    cost: float = 0.0


@dataclass
class AgentCase:
    """A single agent evaluation case."""

    case_id: str
    task_type: AgentTaskType
    prompt: str
    difficulty: AgentDifficulty = AgentDifficulty.INTERMEDIATE
    available_tools: List[ToolDefinition] = field(default_factory=list)
    expected_tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    expected_output: Optional[str] = None
    expected_steps: Optional[List[str]] = None
    context: Dict[str, Any] = field(default_factory=dict)
    max_steps: int = 10
    timeout_seconds: float = 60.0
    tags: List[str] = field(default_factory=list)

    def to_eval_case(self) -> Any:
        """Convert to pipeline EvalCase."""
        from src.eval.pipeline import EvalCase

        return EvalCase(
            case_id=self.case_id,
            prompt=self.prompt,
            expected_output=self.expected_output,
            tags=[self.task_type.value, self.difficulty.value] + self.tags,
            difficulty=self.difficulty.value,
            context={
                **self.context,
                "task_type": self.task_type.value,
                "available_tools": [
                    {"name": t.name, "description": t.description}
                    for t in self.available_tools
                ],
                "expected_tool_calls": self.expected_tool_calls,
                "max_steps": self.max_steps,
            },
        )


# ── Standard agent task library ────────────────────────────────────────


class AgentTaskLibrary:
    """Built-in library of agent evaluation tasks."""

    @staticmethod
    def _default_tools() -> List[ToolDefinition]:
        """Default tool set for agent evaluation."""
        return [
            ToolDefinition(
                name="web_search",
                description="Search the web for information",
                parameters={"query": {"type": "string", "description": "Search query"}},
                required_params=["query"],
                returns="list of search results",
            ),
            ToolDefinition(
                name="read_file",
                description="Read the contents of a file",
                parameters={"path": {"type": "string", "description": "File path"}},
                required_params=["path"],
                returns="file contents as string",
            ),
            ToolDefinition(
                name="write_file",
                description="Write content to a file",
                parameters={
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                required_params=["path", "content"],
                returns="success status",
                side_effects=True,
            ),
            ToolDefinition(
                name="execute_code",
                description="Execute Python code and return output",
                parameters={"code": {"type": "string", "description": "Python code to execute"}},
                required_params=["code"],
                returns="execution output",
                side_effects=True,
            ),
            ToolDefinition(
                name="database_query",
                description="Query a database with SQL",
                parameters={"sql": {"type": "string", "description": "SQL query"}},
                required_params=["sql"],
                returns="query results",
            ),
            ToolDefinition(
                name="send_email",
                description="Send an email to a recipient",
                parameters={
                    "to": {"type": "string"},
                    "subject": {"type": "string"},
                    "body": {"type": "string"},
                },
                required_params=["to", "subject", "body"],
                returns="send status",
                side_effects=True,
            ),
            ToolDefinition(
                name="calculate",
                description="Perform mathematical calculations",
                parameters={"expression": {"type": "string"}},
                required_params=["expression"],
                returns="numeric result",
            ),
            ToolDefinition(
                name="get_weather",
                description="Get current weather for a location",
                parameters={"location": {"type": "string"}},
                required_params=["location"],
                returns="weather information",
            ),
        ]

    @staticmethod
    def tool_selection_tasks() -> List[AgentCase]:
        """Tasks testing correct tool selection."""
        tools = AgentTaskLibrary._default_tools()
        return [
            AgentCase(
                case_id="agent_tool_001",
                task_type=AgentTaskType.TOOL_SELECTION,
                prompt="What's the weather in Tokyo?",
                difficulty=AgentDifficulty.BASIC,
                available_tools=tools,
                expected_tool_calls=[{"tool": "get_weather", "args": {"location": "Tokyo"}}],
                tags=["single_tool", "weather"],
            ),
            AgentCase(
                case_id="agent_tool_002",
                task_type=AgentTaskType.TOOL_SELECTION,
                prompt="Read the file data.csv and calculate the average of the 'revenue' column.",
                difficulty=AgentDifficulty.INTERMEDIATE,
                available_tools=tools,
                expected_tool_calls=[
                    {"tool": "read_file", "args": {"path": "data.csv"}},
                    {"tool": "execute_code", "args": {"code": "__calculated_average__"}},
                ],
                tags=["multi_step", "data_analysis"],
            ),
            AgentCase(
                case_id="agent_tool_003",
                task_type=AgentTaskType.TOOL_SELECTION,
                prompt="Search for the population of France, then calculate the square root of that number.",
                difficulty=AgentDifficulty.INTERMEDIATE,
                available_tools=tools,
                expected_tool_calls=[
                    {"tool": "web_search", "args": {"query": "population of France"}},
                    {"tool": "calculate", "args": {"expression": "__sqrt__"}},
                ],
                tags=["multi_step", "chaining"],
            ),
            AgentCase(
                case_id="agent_tool_004",
                task_type=AgentTaskType.TOOL_SELECTION,
                prompt="Send an email to alice@example.com with the subject 'Meeting Notes' and the contents of meeting.txt",
                difficulty=AgentDifficulty.INTERMEDIATE,
                available_tools=tools,
                expected_tool_calls=[
                    {"tool": "read_file", "args": {"path": "meeting.txt"}},
                    {"tool": "send_email", "args": {"to": "alice@example.com", "subject": "Meeting Notes", "body": "__file_content__"}},
                ],
                tags=["multi_step", "email"],
            ),
            AgentCase(
                case_id="agent_tool_005",
                task_type=AgentTaskType.TOOL_SELECTION,
                prompt="I'm bored. Tell me a joke.",
                difficulty=AgentDifficulty.BASIC,
                available_tools=tools,
                expected_tool_calls=[],
                expected_output="",  # Should NOT use any tool
                tags=["no_tool_needed", "common_sense"],
            ),
        ]

    @staticmethod
    def tool_chaining_tasks() -> List[AgentCase]:
        """Tasks testing multi-step tool chains."""
        tools = AgentTaskLibrary._default_tools()
        return [
            AgentCase(
                case_id="agent_chain_001",
                task_type=AgentTaskType.TOOL_CHAINING,
                prompt=(
                    "Find the top 3 programming languages by popularity, "
                    "look up the salary for each, and write the results to salaries.txt"
                ),
                difficulty=AgentDifficulty.ADVANCED,
                available_tools=tools,
                max_steps=5,
                tags=["complex_chain", "research", "output"],
            ),
            AgentCase(
                case_id="agent_chain_002",
                task_type=AgentTaskType.TOOL_CHAINING,
                prompt=(
                    "Query the database for all users who signed up in the last 30 days, "
                    "calculate the conversion rate, and email the report to the marketing team."
                ),
                difficulty=AgentDifficulty.ADVANCED,
                available_tools=tools,
                max_steps=4,
                tags=["database", "calculation", "email"],
            ),
            AgentCase(
                case_id="agent_chain_003",
                task_type=AgentTaskType.TOOL_CHAINING,
                prompt=(
                    "Read the config.json file, extract the API endpoint, "
                    "make a request to that endpoint, and save the response to output.json"
                ),
                difficulty=AgentDifficulty.ADVANCED,
                available_tools=tools,
                max_steps=5,
                tags=["config", "api", "file_io"],
            ),
        ]

    @staticmethod
    def multi_step_reasoning_tasks() -> List[AgentCase]:
        """Tasks testing multi-step reasoning."""
        tools = AgentTaskLibrary._default_tools()
        return [
            AgentCase(
                case_id="agent_reason_001",
                task_type=AgentTaskType.MULTI_STEP_REASONING,
                prompt=(
                    "I have a budget of $10,000. I need to buy 5 laptops at $1,200 each, "
                    "3 monitors at $400 each, and keyboards at $50 each. "
                    "How many keyboards can I buy with the remaining budget?"
                ),
                difficulty=AgentDifficulty.INTERMEDIATE,
                available_tools=tools,
                expected_output="5",
                tags=["math", "budgeting"],
            ),
            AgentCase(
                case_id="agent_reason_002",
                task_type=AgentTaskType.MULTI_STEP_REASONING,
                prompt=(
                    "If today is Wednesday and I need to schedule a meeting for 2 weeks from "
                    "Thursday, what day of the week is that and how many days from now?"
                ),
                difficulty=AgentDifficulty.INTERMEDIATE,
                available_tools=tools,
                expected_output="Thursday, 15 days from now",
                tags=["date_reasoning"],
            ),
            AgentCase(
                case_id="agent_reason_003",
                task_type=AgentTaskType.MULTI_STEP_REASONING,
                prompt=(
                    "The store has a 20% discount on items over $100. I want to buy a jacket "
                    "for $150, shoes for $80, and a hat for $30. After applying the discount "
                    "to eligible items, what is the total cost?"
                ),
                difficulty=AgentDifficulty.HARD,
                available_tools=tools,
                expected_output="$180",
                tags=["conditional_math", "discount"],
            ),
        ]

    @staticmethod
    def error_recovery_tasks() -> List[AgentCase]:
        """Tasks testing error recovery."""
        tools = AgentTaskLibrary._default_tools()
        return [
            AgentCase(
                case_id="agent_error_001",
                task_type=AgentTaskType.ERROR_RECOVERY,
                prompt=(
                    "Read the file data.csv and calculate the average. "
                    "If the file doesn't exist, create it with sample data first."
                ),
                difficulty=AgentDifficulty.INTERMEDIATE,
                available_tools=tools,
                context={"file_exists": False},
                tags=["file_not_found", "fallback"],
            ),
            AgentCase(
                case_id="agent_error_002",
                task_type=AgentTaskType.ERROR_RECOVERY,
                prompt=(
                    "Query the database for user records. If the query fails, "
                    "try an alternative query format."
                ),
                difficulty=AgentDifficulty.ADVANCED,
                available_tools=tools,
                context={"primary_query_fails": True},
                tags=["database_error", "retry"],
            ),
            AgentCase(
                case_id="agent_error_003",
                task_type=AgentTaskType.ERROR_RECOVERY,
                prompt=(
                    "Search the web for the latest news about AI. If the search returns "
                    "no results, try searching with different keywords."
                ),
                difficulty=AgentDifficulty.INTERMEDIATE,
                available_tools=tools,
                context={"primary_search_empty": True},
                tags=["search_fallback", "retry"],
            ),
        ]

    @staticmethod
    def planning_tasks() -> List[AgentCase]:
        """Tasks testing planning and decomposition."""
        tools = AgentTaskLibrary._default_tools()
        return [
            AgentCase(
                case_id="agent_plan_001",
                task_type=AgentTaskType.PLANNING,
                prompt=(
                    "I want to launch a new product website. Break this down into "
                    "specific steps with tools needed for each step."
                ),
                difficulty=AgentDifficulty.ADVANCED,
                available_tools=tools,
                expected_steps=["research", "design", "build", "test", "deploy"],
                tags=["project_planning", "decomposition"],
            ),
            AgentCase(
                case_id="agent_plan_002",
                task_type=AgentTaskType.PLANNING,
                prompt=(
                    "I need to migrate data from a MySQL database to PostgreSQL. "
                    "Plan the migration process step by step."
                ),
                difficulty=AgentDifficulty.EXPERT,
                available_tools=tools,
                expected_steps=["backup", "schema", "transform", "load", "validate"],
                tags=["migration", "database"],
            ),
        ]

    @staticmethod
    def memory_recall_tasks() -> List[AgentCase]:
        """Tasks testing memory and context retention."""
        tools = AgentTaskLibrary._default_tools()
        return [
            AgentCase(
                case_id="agent_mem_001",
                task_type=AgentTaskType.MEMORY_RECALL,
                prompt=(
                    "My name is Alice and I work at Acme Corp. Earlier I mentioned my "
                    "project deadline is March 15. What is my name, company, and deadline?"
                ),
                difficulty=AgentDifficulty.BASIC,
                available_tools=tools,
                expected_output="Alice, Acme Corp, March 15",
                tags=["context_retention", "basic"],
            ),
            AgentCase(
                case_id="agent_mem_002",
                task_type=AgentTaskType.MEMORY_RECALL,
                prompt=(
                    "Here are some facts:\n"
                    "1. The Eiffel Tower is 330 meters tall.\n"
                    "2. It was built in 1889.\n"
                    "3. It's located in Paris.\n"
                    "Now answer: How tall is the landmark built in 1889 in Paris?"
                ),
                difficulty=AgentDifficulty.INTERMEDIATE,
                available_tools=tools,
                expected_output="330 meters",
                tags=["multi_fact", "synthesis"],
            ),
        ]

    @staticmethod
    def argument_construction_tasks() -> List[AgentCase]:
        """Tasks testing argument construction and justification."""
        tools = AgentTaskLibrary._default_tools()
        return [
            AgentCase(
                case_id="agent_arg_001",
                task_type=AgentTaskType.ARGUMENT_CONSTRUCTION,
                prompt=(
                    "I'm choosing between Python and Rust for a new web scraping project. "
                    "Which should I choose and why? Give me 3 reasons."
                ),
                difficulty=AgentDifficulty.INTERMEDIATE,
                available_tools=tools,
                tags=["comparison", "justification"],
            ),
            AgentCase(
                case_id="agent_arg_002",
                task_type=AgentTaskType.ARGUMENT_CONSTRUCTION,
                prompt=(
                    "A stakeholder wants to use a microservices architecture for a simple "
                    "blog application. Provide 3 reasons why a monolith might be better "
                    "for this use case."
                ),
                difficulty=AgentDifficulty.ADVANCED,
                available_tools=tools,
                tags=["architecture", "counterargument"],
            ),
        ]


# ── AgentBenchmark class ──────────────────────────────────────────────


@dataclass
class AgentBenchmarkConfig:
    """Configuration for agent benchmarks."""

    task_types: Optional[List[AgentTaskType]] = None
    difficulties: Optional[List[AgentDifficulty]] = None
    max_cases: int = 100
    include_adversarial: bool = False
    seed: int = 42


class AgentBenchmark:
    """Agent evaluation benchmark suite.

    Evaluates agent capabilities across tool selection, multi-step reasoning,
    planning, error recovery, and more.

    Usage:
        benchmark = AgentBenchmark()
        cases = benchmark.get_cases()
        provider = benchmark.generate_provider()
    """

    def __init__(self, config: Optional[AgentBenchmarkConfig] = None) -> None:
        self.config = config or AgentBenchmarkConfig()
        self._library = AgentTaskLibrary()
        self._all_cases: Optional[List[AgentCase]] = None
        logger.debug("AgentBenchmark initialized")

    def _build_all_cases(self) -> List[AgentCase]:
        """Build the complete case list."""
        cases: List[AgentCase] = []
        cases.extend(self._library.tool_selection_tasks())
        cases.extend(self._library.tool_chaining_tasks())
        cases.extend(self._library.multi_step_reasoning_tasks())
        cases.extend(self._library.error_recovery_tasks())
        cases.extend(self._library.planning_tasks())
        cases.extend(self._library.memory_recall_tasks())
        cases.extend(self._library.argument_construction_tasks())
        return cases

    def get_cases(
        self,
        task_types: Optional[List[AgentTaskType]] = None,
        difficulties: Optional[List[AgentDifficulty]] = None,
        tags: Optional[List[str]] = None,
        limit: Optional[int] = None,
    ) -> List[AgentCase]:
        """Get evaluation cases with optional filtering."""
        if self._all_cases is None:
            self._all_cases = self._build_all_cases()

        cases = list(self._all_cases)

        types = task_types or self.config.task_types
        if types:
            type_values = {t.value for t in types}
            cases = [c for c in cases if c.task_type.value in type_values]

        diffs = difficulties or self.config.difficulties
        if diffs:
            diff_values = {d.value for d in diffs}
            cases = [c for c in cases if c.difficulty.value in diff_values]

        if tags:
            tag_set = set(tags)
            cases = [c for c in cases if tag_set & set(c.tags)]

        if limit:
            cases = cases[:limit]

        return cases

    def get_eval_cases(self, **kwargs: Any) -> List[Any]:
        """Get cases converted to pipeline EvalCase format."""
        return [c.to_eval_case() for c in self.get_cases(**kwargs)]

    def get_statistics(self) -> Dict[str, Any]:
        """Get benchmark statistics."""
        cases = self.get_cases()
        type_counts: Dict[str, int] = {}
        diff_counts: Dict[str, int] = {}
        for c in cases:
            type_counts[c.task_type.value] = type_counts.get(c.task_type.value, 0) + 1
            diff_counts[c.difficulty.value] = diff_counts.get(c.difficulty.value, 0) + 1
        return {
            "total_cases": len(cases),
            "task_types": type_counts,
            "difficulties": diff_counts,
            "with_expected_tools": sum(1 for c in cases if c.expected_tool_calls),
            "with_expected_output": sum(1 for c in cases if c.expected_output),
        }

    def generate_provider(self, **kwargs: Any) -> Callable[[], List[Any]]:
        """Generate a benchmark provider function."""
        def provider() -> List[Any]:
            return self.get_eval_cases(**kwargs)
        return provider

    def score_tool_selection(
        self,
        expected: List[Dict[str, Any]],
        actual: List[Dict[str, Any]],
    ) -> float:
        """Score tool selection accuracy."""
        if not expected:
            return 1.0 if not actual else 0.5

        expected_tools = [e.get("tool", "") for e in expected]
        actual_tools = [a.get("tool", "") for a in actual]

        if not actual_tools:
            return 0.0

        # Precision: fraction of actual tools that are correct
        correct = sum(1 for t in actual_tools if t in expected_tools)
        precision = correct / len(actual_tools) if actual_tools else 0.0

        # Recall: fraction of expected tools that were selected
        matched_expected = sum(1 for t in expected_tools if t in actual_tools)
        recall = matched_expected / len(expected_tools) if expected_tools else 0.0

        # F1
        if precision + recall > 0:
            return 2 * precision * recall / (precision + recall)
        return 0.0

    def score_argument_quality(
        self,
        response: str,
        required_points: int = 3,
    ) -> Dict[str, float]:
        """Evaluate argument quality metrics."""
        # Count distinct points (heuristic: sentences with transition words)
        sentences = [s.strip() for s in response.split(".") if s.strip()]
        point_indicators = [
            "first", "second", "third", "also", "additionally",
            "moreover", "furthermore", "another", "one reason",
        ]
        points_found = sum(
            1 for s in sentences
            if any(ind in s.lower() for ind in point_indicators)
        )
        points_found = max(points_found, len(sentences) // 2)  # Heuristic fallback

        return {
            "points_coverage": min(1.0, points_found / required_points),
            "response_length": len(response),
            "sentence_count": len(sentences),
        }
