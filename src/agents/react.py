"""ReAct agent implementation for the Multi-Agent Engineering System.

Implements the Thought-Action-Observation reasoning loop pattern
introduced by Yao et al. (2022). The agent interleaves reasoning
(thoughts) with actions, observes results, and iterates until a
final answer is reached.
"""

from __future__ import annotations

import abc
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Protocol,
    Sequence,
    Tuple,
    Union,
)

from src.agents.base import (
    AgentConfig,
    AgentResult,
    AgentState,
    BaseAgent,
    CheckpointData,
    EventPayload,
)

logger = logging.getLogger(__name__)


class Tool(Protocol):
    """Protocol for tools callable by the ReAct agent."""

    @property
    def name(self) -> str: ...

    @property
    def description(self) -> str: ...

    def run(self, **kwargs: Any) -> str: ...

    def to_schema(self) -> Dict[str, Any]: ...


@dataclass
class ConcreteTool:
    """A concrete tool implementation wrapping a callable."""

    _name: str
    _description: str
    _func: Callable[..., str]
    _parameters: Dict[str, Any] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return self._description

    def run(self, **kwargs: Any) -> str:
        return self._func(**kwargs)

    def to_schema(self) -> Dict[str, Any]:
        return {
            "name": self._name,
            "description": self._description,
            "parameters": self._parameters,
        }


class ThoughtAction(Enum):
    """Parsed thought-action pair from LLM output."""

    THOUGHT = auto()
    ACTION = auto()
    FINAL_ANSWER = auto()
    OBSERVATION = auto()


@dataclass
class ParsedStep:
    """A parsed step from the ReAct reasoning trace."""

    thought: str
    action: Optional[str] = None
    action_input: Optional[Dict[str, Any]] = None
    final_answer: Optional[str] = None
    raw_text: str = ""
    step_number: int = 0
    timestamp: float = 0.0

    @property
    def is_final(self) -> bool:
        return self.final_answer is not None


@dataclass
class ReasoningTrace:
    """Complete reasoning trace for a ReAct execution."""

    steps: List[ParsedStep] = field(default_factory=list)
    total_thinking_tokens: int = 0
    total_action_tokens: int = 0
    total_observation_tokens: int = 0
    errors: List[str] = field(default_factory=list)

    @property
    def total_tokens(self) -> int:
        return (
            self.total_thinking_tokens
            + self.total_action_tokens
            + self.total_observation_tokens
        )

    @property
    def step_count(self) -> int:
        return len(self.steps)

    @property
    def has_final_answer(self) -> bool:
        return any(s.is_final for s in self.steps)

    @property
    def final_answer(self) -> Optional[str]:
        for step in reversed(self.steps):
            if step.is_final:
                return step.final_answer
        return None

    def to_list(self) -> List[Dict[str, Any]]:
        result = []
        for step in self.steps:
            entry: Dict[str, Any] = {"step": step.step_number, "thought": step.thought}
            if step.action:
                entry["action"] = step.action
                entry["action_input"] = step.action_input
            if step.final_answer:
                entry["final_answer"] = step.final_answer
            result.append(entry)
        return result

    def summary(self) -> str:
        parts = [f"ReAct trace: {self.step_count} steps"]
        if self.has_final_answer:
            parts.append(f"Final answer: {self.final_answer!r}")
        if self.errors:
            parts.append(f"{len(self.errors)} errors")
        return " | ".join(parts)


class OutputParser:
    """Parses LLM output into structured Thought-Action-Observation steps."""

    THOUGHT_PATTERN = re.compile(
        r"Thought\s*[:\s]*(.*?)(?=Action\s*[:\s]|Final Answer\s*[:\s]|$)",
        re.DOTALL | re.IGNORECASE,
    )
    ACTION_PATTERN = re.compile(
        r"Action\s*[:\s]*(.*?)(?=Action Input\s*[:\s]|$)", re.DOTALL | re.IGNORECASE
    )
    ACTION_INPUT_PATTERN = re.compile(
        r"Action Input\s*[:\s]*(.*?)(?=Observation\s*[:\s]|Action\s*[:\s]|Final Answer\s*[:\s]|$)",
        re.DOTALL | re.IGNORECASE,
    )
    FINAL_ANSWER_PATTERN = re.compile(
        r"Final Answer\s*[:\s]*(.*)", re.DOTALL | re.IGNORECASE
    )
    OBSERVATION_PATTERN = re.compile(
        r"Observation\s*[:\s]*(.*?)(?=Thought\s*[:\s]|$)", re.DOTALL | re.IGNORECASE
    )

    def __init__(self, available_tools: Optional[List[str]] = None) -> None:
        self._available_tools = set(available_tools or [])

    def parse(self, text: str, step_number: int = 0) -> ParsedStep:
        raw = text.strip()
        thought_match = self.THOUGHT_PATTERN.search(raw)
        thought = thought_match.group(1).strip() if thought_match else raw

        final_match = self.FINAL_ANSWER_PATTERN.search(raw)
        if final_match:
            return ParsedStep(
                thought=thought,
                final_answer=final_match.group(1).strip(),
                raw_text=raw,
                step_number=step_number,
                timestamp=time.time(),
            )

        action_match = self.ACTION_PATTERN.search(raw)
        action_name = action_match.group(1).strip() if action_match else None

        input_match = self.ACTION_INPUT_PATTERN.search(raw)
        action_input = None
        if input_match:
            raw_input = input_match.group(1).strip()
            action_input = self._parse_action_input(raw_input)

        return ParsedStep(
            thought=thought,
            action=action_name,
            action_input=action_input,
            raw_text=raw,
            step_number=step_number,
            timestamp=time.time(),
        )

    def _parse_action_input(self, raw: str) -> Dict[str, Any]:
        raw = raw.strip()
        if not raw:
            return {}

        if raw.startswith("{"):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    return parsed
                return {"input": parsed}
            except json.JSONDecodeError:
                pass

        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                return {"items": parsed}
            except json.JSONDecodeError:
                pass

        return {"input": raw}

    def validate_action(self, action: Optional[str]) -> bool:
        if action is None:
            return False
        if self._available_tools and action not in self._available_tools:
            logger.warning("Unknown action: %s (available: %s)", action, self._available_tools)
            return False
        return True


class ReActPromptBuilder:
    """Builds prompts for the ReAct agent loop."""

    SYSTEM_TEMPLATE = (
        "You are a helpful assistant that uses a Thought-Action-Observation loop.\n"
        "At each step, you must:\n"
        "1. Think: reason about what you need to do\n"
        "2. Action: choose a tool to use\n"
        "3. Action Input: provide input for the tool\n"
        "4. Receive Observation: the tool's result\n\n"
        "When you have enough information, output:\n"
        "Final Answer: <your final response>\n\n"
        "Available tools:\n{tools_description}\n\n"
        "Always use this exact format:"
    )

    STEP_TEMPLATE = (
        "Thought: {thought}\n"
        "Action: {action}\n"
        "Action Input: {action_input}\n"
    )

    FINAL_TEMPLATE = "Thought: {thought}\nFinal Answer: {answer}\n"

    OBSERVATION_TEMPLATE = "Observation: {observation}\n"

    def __init__(self, tools: List[Tool]) -> None:
        self._tools = tools

    def build_system_prompt(self) -> str:
        tool_descriptions = []
        for tool in self._tools:
            schema = tool.to_schema()
            tool_descriptions.append(
                f"- {schema['name']}: {schema['description']}"
                + (
                    f"\n  Parameters: {json.dumps(schema['parameters'], indent=2)}"
                    if schema.get("parameters")
                    else ""
                )
            )
        return self.SYSTEM_TEMPLATE.format(
            tools_description="\n".join(tool_descriptions)
        )

    def build_step_prompt(
        self,
        history: List[Dict[str, str]],
        current_observation: str,
    ) -> str:
        parts = []
        for entry in history:
            role = entry.get("role", "")
            content = entry.get("content", "")
            if role == "assistant":
                parts.append(content)
            elif role == "observation":
                parts.append(self.OBSERVATION_TEMPLATE.format(observation=content))
            elif role == "user":
                parts.append(f"User: {content}")

        if current_observation:
            parts.append(
                self.OBSERVATION_TEMPLATE.format(observation=current_observation)
            )

        return "\n".join(parts)

    def build_initial_prompt(self, task: str) -> str:
        return f"Task: {task}\n\n"


class ReActAgent(BaseAgent):
    """ReAct agent implementing Thought-Action-Observation reasoning loop.

    The agent alternates between thinking (reasoning), acting (calling tools),
    and observing results until it reaches a final answer or exhausts its
    step/token budget.
    """

    DEFAULT_CONFIG = AgentConfig(
        name="react_agent",
        max_steps=25,
        max_tokens=50000,
        max_time_seconds=300.0,
        temperature=0.7,
    )

    def __init__(
        self,
        config: Optional[AgentConfig] = None,
        tools: Optional[List[Tool]] = None,
        llm_fn: Optional[Callable[[str], str]] = None,
        tool_executor: Optional[Callable[[str, Dict[str, Any]], str]] = None,
    ) -> None:
        super().__init__(config or self.DEFAULT_CONFIG)
        self._tools: List[Tool] = tools or []
        self._tool_map: Dict[str, Tool] = {t.name: t for t in self._tools}
        self._llm_fn = llm_fn or self._default_llm_fn
        self._tool_executor = tool_executor or self._default_tool_executor
        self._parser = OutputParser(available_tools=list(self._tool_map.keys()))
        self._prompt_builder = ReActPromptBuilder(self._tools)
        self._trace = ReasoningTrace()
        self._max_retries = self._config.retry_attempts

    def add_tool(self, tool: Tool) -> None:
        self._tools.append(tool)
        self._tool_map[tool.name] = tool
        self._parser = OutputParser(available_tools=list(self._tool_map.keys()))

    def add_concrete_tool(
        self,
        name: str,
        description: str,
        func: Callable[..., str],
        parameters: Optional[Dict[str, Any]] = None,
    ) -> None:
        tool = ConcreteTool(
            _name=name, _description=description, _func=func, _parameters=parameters or {}
        )
        self.add_tool(tool)

    @property
    def trace(self) -> ReasoningTrace:
        return self._trace

    def on_init(self) -> None:
        self._trace = ReasoningTrace()
        self._emit_event("react_init", {"tools": list(self._tool_map.keys())})

    def think(self, observation: str) -> str:
        system_prompt = self._prompt_builder.build_system_prompt()
        step_prompt = self._prompt_builder.build_initial_prompt(observation)
        if self._conversation_history:
            step_prompt = self._prompt_builder.build_step_prompt(
                self._conversation_history, observation
            )

        full_prompt = f"{system_prompt}\n\n{step_prompt}"

        for attempt in range(self._max_retries):
            try:
                raw_output = self._llm_fn(full_prompt)
                token_count = self._estimate_tokens(raw_output)
                self._budget.record_tokens(token_count)
                self._trace.total_thinking_tokens += token_count
                return raw_output
            except Exception as exc:
                logger.warning("LLM call failed (attempt %d): %s", attempt + 1, exc)
                if attempt == self._max_retries - 1:
                    raise

        raise RuntimeError("LLM call failed after all retries")

    def act(self, thought: str) -> str:
        parsed = self._parser.parse(thought, step_number=self._step)
        self._trace.steps.append(parsed)

        if parsed.is_final:
            self._emit_event(
                "react_final_answer",
                {"answer": parsed.final_answer},
            )
            return parsed.final_answer or ""

        if parsed.action is None or not self._parser.validate_action(parsed.action):
            error_msg = (
                f"No valid action found in step {self._step}. "
                f"Expected Action: <tool_name> and Action Input: <input>"
            )
            self._trace.errors.append(error_msg)
            return error_msg

        action_input = parsed.action_input or {}
        self._emit_event(
            "react_action",
            {"action": parsed.action, "input": action_input},
        )

        for attempt in range(self._max_retries):
            try:
                result = self._execute_tool(parsed.action, action_input)
                token_count = self._estimate_tokens(result)
                self._budget.record_tokens(token_count)
                self._trace.total_action_tokens += token_count
                self._working_memory[f"action_result_step_{self._step}"] = result[:1000]
                return result
            except Exception as exc:
                logger.warning(
                    "Tool execution failed (attempt %d): %s", attempt + 1, exc
                )
                if attempt == self._max_retries - 1:
                    error_msg = f"Tool '{parsed.action}' failed: {exc}"
                    self._trace.errors.append(error_msg)
                    return error_msg

        return "Tool execution failed after all retries"

    def observe(self, action_result: str) -> str:
        token_count = self._estimate_tokens(action_result)
        self._budget.record_tokens(token_count)
        self._trace.total_observation_tokens += token_count

        self._emit_event(
            "react_observation",
            {"observation": action_result[:500]},
        )

        if action_result.startswith("No valid action found"):
            return (
                f"Previous action was invalid. Please respond with:\n"
                f"Thought: <your reasoning>\n"
                f"Action: <one of: {', '.join(self._tool_map.keys())}>\n"
                f"Action Input: <input>\n"
                f"Or: Final Answer: <your answer>"
            )

        return action_result

    def _execute_tool(self, action_name: str, action_input: Dict[str, Any]) -> str:
        tool = self._tool_map.get(action_name)
        if tool is None:
            return f"Tool '{action_name}' not found. Available: {list(self._tool_map.keys())}"
        return self._tool_executor(action_name, action_input)

    def _default_llm_fn(self, prompt: str) -> str:
        raise NotImplementedError(
            "No LLM function provided. Pass llm_fn to ReActAgent constructor."
        )

    def _default_tool_executor(self, action: str, input_data: Dict[str, Any]) -> str:
        tool = self._tool_map.get(action)
        if tool is None:
            return f"Unknown tool: {action}"
        try:
            return tool.run(**input_data)
        except Exception as exc:
            return f"Tool error: {exc}"

    def _estimate_tokens(self, text: str) -> int:
        return max(1, len(text) // 4)

    def should_continue(self) -> bool:
        if super().should_continue() is False:
            return False
        if self._trace.has_final_answer:
            return False
        return True

    def run(self, initial_input: str, context: Optional[Dict[str, Any]] = None) -> AgentResult:
        result = super().run(initial_input, context)
        result.metadata["reasoning_trace"] = self._trace.to_list()
        result.metadata["trace_summary"] = self._trace.summary()
        return result

    def get_final_answer(self) -> Optional[str]:
        return self._trace.final_answer

    def format_trace(self, verbose: bool = False) -> str:
        lines = [f"=== ReAct Trace ({self._trace.step_count} steps) ==="]
        for step in self._trace.steps:
            lines.append(f"\n--- Step {step.step_number} ---")
            lines.append(f"Thought: {step.thought}")
            if step.action:
                lines.append(f"Action: {step.action}")
                if step.action_input:
                    lines.append(f"Action Input: {json.dumps(step.action_input, indent=2)}")
            if step.final_answer:
                lines.append(f"Final Answer: {step.final_answer}")
            if verbose and step.raw_text:
                lines.append(f"Raw: {step.raw_text[:200]}")

        if self._trace.errors:
            lines.append(f"\n--- Errors ({len(self._trace.errors)}) ---")
            for err in self._trace.errors:
                lines.append(f"  - {err}")

        return "\n".join(lines)

    def get_tool_names(self) -> List[str]:
        """Return the names of all registered tools."""
        return list(self._tool_map.keys())

    def get_tool_schemas(self) -> List[Dict[str, Any]]:
        """Return the schemas of all registered tools."""
        return [t.to_schema() for t in self._tools]

    def get_trace_stats(self) -> Dict[str, Any]:
        """Return statistics about the reasoning trace."""
        return {
            "total_steps": self._trace.step_count,
            "thinking_tokens": self._trace.total_thinking_tokens,
            "action_tokens": self._trace.total_action_tokens,
            "observation_tokens": self._trace.total_observation_tokens,
            "total_tokens": self._trace.total_tokens,
            "errors": len(self._trace.errors),
            "has_final_answer": self._trace.has_final_answer,
        }

    def get_step_details(self, step_number: int) -> Optional[Dict[str, Any]]:
        """Get details of a specific step by number."""
        for step in self._trace.steps:
            if step.step_number == step_number:
                return {
                    "thought": step.thought,
                    "action": step.action,
                    "action_input": step.action_input,
                    "final_answer": step.final_answer,
                }
        return None

    def get_thought_history(self) -> List[str]:
        """Return the list of all thoughts from the trace."""
        return [step.thought for step in self._trace.steps]

    def get_action_history(self) -> List[Tuple[str, Dict[str, Any]]]:
        """Return the list of all (action, input) pairs from the trace."""
        return [
            (step.action, step.action_input or {})
            for step in self._trace.steps
            if step.action is not None
        ]

    def has_tool(self, tool_name: str) -> bool:
        """Check if a tool is registered."""
        return tool_name in self._tool_map

    def get_tool(self, tool_name: str) -> Optional[Tool]:
        """Get a tool by name."""
        return self._tool_map.get(tool_name)

    def remove_tool(self, tool_name: str) -> bool:
        """Remove a tool by name."""
        if tool_name in self._tool_map:
            del self._tool_map[tool_name]
            self._tools = [t for t in self._tools if t.name != tool_name]
            return True
        return False

    def reset_trace(self) -> None:
        """Reset the reasoning trace for a fresh run."""
        self._trace = ReasoningTrace()
        self._step = 0
        self._conversation_history.clear()

    def export_trace(self) -> Dict[str, Any]:
        """Export the full reasoning trace as a dictionary."""
        return {
            "trace": self._trace.to_list(),
            "stats": self.get_trace_stats(),
            "tools": self.get_tool_names(),
            "errors": self._trace.errors,
        }

    def __repr__(self) -> str:
        return (
            f"ReActAgent(id={self._config.agent_id!r}, "
            f"tools={list(self._tool_map.keys())}, "
            f"steps={self._step}, state={self._state.name})"
        )
