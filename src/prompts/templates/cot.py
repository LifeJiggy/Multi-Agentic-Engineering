"""
Chain-of-Thought (CoT) Templates for the Multi-Agent Engineering System.

Provides step-by-step reasoning prompts, self-consistency verification,
task decomposition templates, and model-specific CoT format adapters.

Example usage::

    cot = CoTTemplates()
    prompt = cot.render_reasoning(
        question="What is 23 * 47?",
        strategy="step_by_step",
    )
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
    Union,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums & Constants
# ---------------------------------------------------------------------------


class ReasoningStrategy(Enum):
    """Strategies for chain-of-thought reasoning."""

    STEP_BY_STEP = "step_by_step"
    SELF_CONSISTENCY = "self_consistency"
    TREE_OF_THOUGHT = "tree_of_thought"
    DECOMPOSITION = "decomposition"
    ANALOGICAL = "analogical"
    COUNTERFACTUAL = "counterfactual"
    ELIMINATION = "elimination"
    FIRST_PRINCIPLES = "first_principles"
    RETROSPECTIVE = "retrospective"
    MULTI_PERSPECTIVE = "multi_perspective"


class CoTFormat(Enum):
    """Model-specific CoT output formats."""

    NUMBERED_STEPS = "numbered_steps"
    BULLET_POINTS = "bullet_points"
    THOUGHT_TREE = "thought_tree"
    MARKDOWN = "markdown"
    XML_TAGS = "xml_tags"
    JSON = "json"
    FREEFORM = "freeform"


class ComplexityLevel(Enum):
    """Complexity level of the reasoning task."""

    SIMPLE = "simple"
    MODERATE = "moderate"
    COMPLEX = "complex"
    EXPERT = "expert"


class VerificationMode(Enum):
    """Mode for self-consistency verification."""

    MAJORITY_VOTE = "majority_vote"
    WEIGHTED_VOTE = "weighted_vote"
    CONFIDENCE_BASED = "confidence_based"
    CROSS_CHECK = "cross_check"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class ReasoningStep:
    """A single step in a chain-of-thought reasoning trace."""

    step_number: int
    thought: str
    conclusion: Optional[str] = None
    confidence: float = 0.8
    dependencies: List[int] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_text(self, fmt: CoTFormat = CoTFormat.NUMBERED_STEPS) -> str:
        if fmt == CoTFormat.NUMBERED_STEPS:
            line = f"Step {self.step_number}: {self.thought}"
            if self.conclusion:
                line += f"\n  → {self.conclusion}"
            return line
        if fmt == CoTFormat.BULLET_POINTS:
            line = f"- {self.thought}"
            if self.conclusion:
                line += f" ({self.conclusion})"
            return line
        if fmt == CoTFormat.MARKDOWN:
            line = f"### Step {self.step_number}\n\n{self.thought}"
            if self.conclusion:
                line += f"\n\n**Conclusion:** {self.conclusion}"
            return line
        if fmt == CoTFormat.XML_TAGS:
            parts = [f"<step number=\"{self.step_number}\">"]
            parts.append(f"  <thought>{self.thought}</thought>")
            if self.conclusion:
                parts.append(f"  <conclusion>{self.conclusion}</conclusion>")
            parts.append(f"  <confidence>{self.confidence}</confidence>")
            parts.append("</step>")
            return "\n".join(parts)
        return f"{self.thought} {self.conclusion or ''}"


@dataclass
class ReasoningTrace:
    """A complete chain-of-thought reasoning trace."""

    id: str
    question: str
    strategy: ReasoningStrategy
    steps: List[ReasoningStep] = field(default_factory=list)
    final_answer: Optional[str] = None
    confidence: float = 0.0
    complexity: ComplexityLevel = ComplexityLevel.MODERATE
    model: str = ""
    format: CoTFormat = CoTFormat.NUMBERED_STEPS
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    @property
    def step_count(self) -> int:
        return len(self.steps)

    @property
    def avg_confidence(self) -> float:
        if not self.steps:
            return 0.0
        return sum(s.confidence for s in self.steps) / len(self.steps)

    def to_text(self) -> str:
        parts = [f"Question: {self.question}", f"Strategy: {self.strategy.value}", ""]
        for step in self.steps:
            parts.append(step.to_text(self.format))
        if self.final_answer:
            parts.append(f"\nFinal Answer: {self.final_answer}")
        parts.append(f"Overall Confidence: {self.confidence:.2f}")
        return "\n".join(parts)


@dataclass
class DecompositionTask:
    """A decomposed sub-task from a complex question."""

    task_id: str
    description: str
    parent_id: Optional[str] = None
    subtasks: List[DecompositionTask] = field(default_factory=list)
    answer: Optional[str] = None
    status: str = "pending"
    dependencies: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def flatten(self) -> List[DecompositionTask]:
        result = [self]
        for sub in self.subtasks:
            result.extend(sub.flatten())
        return result

    def to_text(self, indent: int = 0) -> str:
        prefix = "  " * indent
        lines = [f"{prefix}- {self.description}"]
        for sub in self.subtasks:
            lines.append(sub.to_text(indent + 1))
        return "\n".join(lines)


@dataclass
class ConsistencyResult:
    """Result of self-consistency verification."""

    traces: List[ReasoningTrace]
    majority_answer: Optional[str] = None
    agreement_score: float = 0.0
    confidence: float = 0.0
    all_answers: List[str] = field(default_factory=list)
    answer_distribution: Dict[str, int] = field(default_factory=dict)

    @property
    def is_consistent(self) -> bool:
        return self.agreement_score >= 0.6

    def to_text(self) -> str:
        lines = [
            f"Consistency Analysis ({len(self.traces)} traces)",
            f"Agreement Score: {self.agreement_score:.2f}",
            f"Majority Answer: {self.majority_answer}",
            f"Confidence: {self.confidence:.2f}",
            "",
            "Answer Distribution:",
        ]
        for answer, count in sorted(self.answer_distribution.items(), key=lambda x: -x[1]):
            lines.append(f"  {answer}: {count}")
        return "\n".join(lines)


@dataclass
class CoTTemplate:
    """A stored CoT template definition."""

    name: str
    strategy: ReasoningStrategy
    template_text: str
    format: CoTFormat = CoTFormat.NUMBERED_STEPS
    complexity: ComplexityLevel = ComplexityLevel.MODERATE
    version: int = 1
    description: str = ""
    tags: Set[str] = field(default_factory=set)
    variables: List[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    checksum: str = ""

    def __post_init__(self) -> None:
        if not self.checksum:
            self.checksum = hashlib.sha256(self.template_text.encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Default CoT Template Strings
# ---------------------------------------------------------------------------


_COT_TEMPLATES: Dict[str, str] = {
    ReasoningStrategy.STEP_BY_STEP.value: (
        "Let me think through this step by step.\n\n"
        "Question: {question}\n\n"
        "Step 1: First, I need to identify the key components of this problem.\n"
        "[Identify key components here]\n\n"
        "Step 2: Next, I'll establish the relationships between these components.\n"
        "[Establish relationships]\n\n"
        "Step 3: Now I'll work through the logical implications.\n"
        "[Work through implications]\n\n"
        "Step 4: Finally, I'll synthesise these into a conclusion.\n"
        "[Synthesise conclusion]\n\n"
        "Therefore, the answer is:"
    ),
    ReasoningStrategy.SELF_CONSISTENCY.value: (
        "I will solve this problem using multiple independent reasoning paths "
        "and then verify consistency.\n\n"
        "Question: {question}\n\n"
        "=== Reasoning Path 1 ===\n"
        "[Solve from approach A]\n\n"
        "=== Reasoning Path 2 ===\n"
        "[Solve from approach B]\n\n"
        "=== Reasoning Path 3 ===\n"
        "[Solve from approach C]\n\n"
        "=== Consistency Check ===\n"
        "Comparing the three paths, the consistent answer is:"
    ),
    ReasoningStrategy.DECOMPOSITION.value: (
        "I'll break this complex problem into manageable sub-problems.\n\n"
        "Question: {question}\n\n"
        "=== Decomposition ===\n"
        "Sub-problem 1: [first sub-problem]\n"
        "Sub-problem 2: [second sub-problem]\n"
        "Sub-problem 3: [third sub-problem]\n\n"
        "=== Solving Sub-problem 1 ===\n"
        "[solution]\n\n"
        "=== Solving Sub-problem 2 ===\n"
        "[solution]\n\n"
        "=== Solving Sub-problem 3 ===\n"
        "[solution]\n\n"
        "=== Integration ===\n"
        "Combining the solutions:"
    ),
    ReasoningStrategy.FIRST_PRINCIPLES.value: (
        "I'll reason from fundamental principles rather than analogies.\n\n"
        "Question: {question}\n\n"
        "=== Fundamental Principles ===\n"
        "1. [core principle 1]\n"
        "2. [core principle 2]\n"
        "3. [core principle 3]\n\n"
        "=== Derivation ===\n"
        "From these principles, we can deduce that:\n"
        "[step-by-step derivation]\n\n"
        "=== Conclusion ===\n"
        "Based on first principles:"
    ),
    ReasoningStrategy.COUNTERFACTUAL.value: (
        "Let me explore this by considering what would change under different conditions.\n\n"
        "Question: {question}\n\n"
        "=== Baseline Reality ===\n"
        "[describe current state]\n\n"
        "=== Counterfactual Scenario ===\n"
        "If [condition X] were different, then:\n"
        "[analysis of changed outcome]\n\n"
        "=== Comparison ===\n"
        "Comparing the baseline and counterfactual scenarios:\n"
        "[insight from comparison]"
    ),
    ReasoningStrategy.ELIMINATION.value: (
        "I'll systematically eliminate incorrect possibilities.\n\n"
        "Question: {question}\n\n"
        "=== Possible Answers ===\n"
        "A) [option A]\n"
        "B) [option B]\n"
        "C) [option C]\n"
        "D) [option D]\n\n"
        "=== Elimination Process ===\n"
        "Eliminating A because [reason]...\n"
        "Eliminating B because [reason]...\n"
        "Cannot eliminate C because [reason]...\n"
        "Eliminating D because [reason]...\n\n"
        "The remaining answer is:"
    ),
    ReasoningStrategy.MULTI_PERSPECTIVE.value: (
        "I'll examine this from multiple expert perspectives.\n\n"
        "Question: {question}\n\n"
        "=== Perspective: Domain Expert ===\n"
        "[analysis from domain expertise]\n\n"
        "=== Perspective: Skeptic ===\n"
        "[critical analysis]\n\n"
        "=== Perspective: Creative Thinker ===\n"
        "[novel angle]\n\n"
        "=== Synthesis ===\n"
        "Combining these perspectives:"
    ),
}


# ---------------------------------------------------------------------------
# CoT Format Adapters
# ---------------------------------------------------------------------------


class _CoTFormatAdapter:
    """Adapts CoT output format for different model families."""

    @staticmethod
    def wrap_reasoning(text: str, fmt: CoTFormat) -> str:
        if fmt == CoTFormat.XML_TAGS:
            if "<reasoning>" not in text:
                return f"<reasoning>\n{text}\n</reasoning>"
            return text
        if fmt == CoTFormat.MARKDOWN:
            return text
        if fmt == CoTFormat.NUMBERED_STEPS:
            return text
        return text

    @staticmethod
    def parse_steps(text: str) -> List[ReasoningStep]:
        steps: List[ReasoningStep] = []
        pattern = re.compile(r"(?:Step\s+(\d+)|###\s+Step\s+(\d+))[:\s]+(.+?)(?=Step\s+\d+|###\s+Step|\Z)", re.DOTALL)
        matches = pattern.findall(text)
        for match in matches:
            num = int(match[0] or match[1])
            content = match[2].strip()
            conclusion = None
            if "→" in content:
                parts = content.split("→", 1)
                content = parts[0].strip()
                conclusion = parts[1].strip()
            elif "**Conclusion:**" in content:
                parts = content.split("**Conclusion:**", 1)
                content = parts[0].strip()
                conclusion = parts[1].strip()
            steps.append(ReasoningStep(step_number=num, thought=content, conclusion=conclusion))
        return steps

    @staticmethod
    def parse_final_answer(text: str) -> Optional[str]:
        patterns = [
            r"(?:Final Answer|Therefore|Thus|Consequently)[:\s]+(.+?)(?:\n|$)",
            r"the answer is[:\s]+(.+?)(?:\n|$)",
        ]
        for pat in patterns:
            match = re.search(pat, text, re.IGNORECASE)
            if match:
                return match.group(1).strip()
        return None


# ---------------------------------------------------------------------------
# CoTTemplates
# ---------------------------------------------------------------------------


class CoTTemplates:
    """Manages chain-of-thought templates, reasoning traces, and verification.

    Args:
        default_format: Default output format for CoT.
        default_complexity: Default complexity level.
        num_consistency_paths: Number of independent paths for self-consistency.
    """

    def __init__(
        self,
        default_format: CoTFormat = CoTFormat.NUMBERED_STEPS,
        default_complexity: ComplexityLevel = ComplexityLevel.MODERATE,
        num_consistency_paths: int = 3,
    ) -> None:
        self._templates: Dict[str, CoTTemplate] = {}
        self._default_format = default_format
        self._default_complexity = default_complexity
        self._num_consistency_paths = num_consistency_paths
        self._traces: Dict[str, ReasoningTrace] = {}
        self._lock = threading.Lock()
        self._load_defaults()
        logger.info(
            "CoTTemplates initialised (format=%s, complexity=%s, paths=%d)",
            default_format.value,
            default_complexity.value,
            num_consistency_paths,
        )

    def _load_defaults(self) -> None:
        for strategy_val, template_text in _COT_TEMPLATES.items():
            strategy = ReasoningStrategy(strategy_val)
            self._templates[strategy_val] = CoTTemplate(
                name=strategy_val,
                strategy=strategy,
                template_text=template_text,
                variables=["question"],
            )

    # -- Template management ------------------------------------------------

    def register_template(
        self,
        name: str,
        strategy: ReasoningStrategy,
        template_text: str,
        *,
        format: CoTFormat = CoTFormat.NUMBERED_STEPS,
        complexity: ComplexityLevel = ComplexityLevel.MODERATE,
        description: str = "",
        tags: Optional[Set[str]] = None,
        variables: Optional[List[str]] = None,
    ) -> CoTTemplate:
        with self._lock:
            existing = self._templates.get(name)
            if existing:
                existing.template_text = template_text
                existing.strategy = strategy
                existing.format = format
                existing.complexity = complexity
                existing.version += 1
                existing.description = description or existing.description
                if tags:
                    existing.tags.update(tags)
                if variables:
                    existing.variables = variables
                existing.checksum = hashlib.sha256(template_text.encode()).hexdigest()[:16]
                return existing

            tpl = CoTTemplate(
                name=name,
                strategy=strategy,
                template_text=template_text,
                format=format,
                complexity=complexity,
                description=description,
                tags=tags or set(),
                variables=variables or ["question"],
            )
            self._templates[name] = tpl
            logger.info("CoT template '%s' registered", name)
            return tpl

    def get_template(self, name: str) -> Optional[CoTTemplate]:
        return self._templates.get(name)

    def list_templates(
        self,
        strategy: Optional[ReasoningStrategy] = None,
    ) -> List[str]:
        if strategy:
            return [
                n for n, t in self._templates.items() if t.strategy == strategy
            ]
        return list(self._templates.keys())

    def delete_template(self, name: str) -> bool:
        return self._templates.pop(name, None) is not None

    # -- Rendering ----------------------------------------------------------

    def render_reasoning(
        self,
        question: str,
        *,
        strategy: Union[str, ReasoningStrategy] = ReasoningStrategy.STEP_BY_STEP,
        format: Optional[CoTFormat] = None,
        complexity: Optional[ComplexityLevel] = None,
        context: Optional[Dict[str, str]] = None,
        template_name: Optional[str] = None,
    ) -> str:
        """Render a CoT reasoning prompt for a given question."""
        if isinstance(strategy, str):
            strategy = ReasoningStrategy(strategy)

        fmt = format or self._default_format
        compl = complexity or self._default_complexity

        if template_name:
            tpl = self._templates.get(template_name)
        else:
            tpl = self._templates.get(strategy.value)

        if tpl is None:
            tpl_text = self._generic_template(strategy, question)
        else:
            tpl_text = tpl.template_text

        result = tpl_text.replace("{question}", question)
        if context:
            for key, value in context.items():
                result = result.replace("{" + key + "}", value)

        return _CoTFormatAdapter.wrap_reasoning(result, fmt)

    def render_step_prompt(
        self,
        question: str,
        step_number: int,
        prior_steps: Optional[List[str]] = None,
    ) -> str:
        """Render a prompt for a single reasoning step."""
        lines = [f"Question: {question}", ""]
        if prior_steps:
            lines.append("Previous reasoning steps:")
            for i, ps in enumerate(prior_steps, 1):
                lines.append(f"  Step {i}: {ps}")
            lines.append("")
        lines.append(f"Now provide Step {step_number} of your reasoning:")
        return "\n".join(lines)

    def render_verification_prompt(
        self,
        question: str,
        proposed_answer: str,
        reasoning: str,
    ) -> str:
        """Render a prompt that asks the model to verify its own answer."""
        return (
            f"Question: {question}\n\n"
            f"Proposed Answer: {proposed_answer}\n\n"
            f"My Reasoning:\n{reasoning}\n\n"
            f"Please verify this answer by:\n"
            f"1. Checking each step of the reasoning for logical errors\n"
            f"2. Trying an alternative approach to solve the same problem\n"
            f"3. Checking whether the answer is consistent with the reasoning\n\n"
            f"If you find errors, provide the corrected answer. Otherwise, confirm the answer."
        )

    def render_decomposition_prompt(
        self,
        question: str,
        *,
        max_subtasks: int = 5,
        domain: Optional[str] = None,
    ) -> str:
        """Render a prompt for decomposing a complex question into sub-tasks."""
        domain_context = f" in the domain of {domain}" if domain else ""
        return (
            f"Decompose the following complex question{domain_context} into "
            f"at most {max_subtasks} manageable sub-problems.\n\n"
            f"Question: {question}\n\n"
            f"For each sub-problem:\n"
            f"1. State the sub-problem clearly\n"
            f"2. Identify which other sub-problems it depends on\n"
            f"3. Describe the approach to solve it\n\n"
            f"Return the decomposition as a numbered list."
        )

    # -- Self-consistency verification --------------------------------------

    def verify_consistency(
        self,
        traces: List[ReasoningTrace],
        mode: VerificationMode = VerificationMode.MAJORITY_VOTE,
    ) -> ConsistencyResult:
        """Verify consistency across multiple reasoning traces."""
        if not traces:
            return ConsistencyResult(traces=[])

        answers = [t.final_answer for t in traces if t.final_answer]
        if not answers:
            return ConsistencyResult(traces=traces)

        distribution: Dict[str, int] = {}
        for ans in answers:
            normalised = ans.strip().lower()
            distribution[normalised] = distribution.get(normalised, 0) + 1

        total = len(answers)
        if mode == VerificationMode.MAJORITY_VOTE:
            majority_answer = max(distribution, key=distribution.get)  # type: ignore
            agreement = distribution[majority_answer] / total
        elif mode == VerificationMode.WEIGHTED_VOTE:
            weighted: Dict[str, float] = {}
            for trace in traces:
                if trace.final_answer:
                    key = trace.final_answer.strip().lower()
                    weighted[key] = weighted.get(key, 0) + trace.confidence
            majority_answer = max(weighted, key=weighted.get)  # type: ignore
            agreement = weighted[majority_answer] / sum(weighted.values()) if weighted else 0.0
        else:
            majority_answer = max(distribution, key=distribution.get)  # type: ignore
            agreement = distribution[majority_answer] / total

        avg_confidence = sum(t.confidence for t in traces) / len(traces) if traces else 0.0
        confidence = agreement * avg_confidence

        return ConsistencyResult(
            traces=traces,
            majority_answer=majority_answer,
            agreement_score=agreement,
            confidence=confidence,
            all_answers=answers,
            answer_distribution=distribution,
        )

    # -- Reasoning trace management -----------------------------------------

    def create_trace(
        self,
        question: str,
        strategy: ReasoningStrategy = ReasoningStrategy.STEP_BY_STEP,
        model: str = "",
    ) -> ReasoningTrace:
        trace_id = hashlib.sha256(f"{question}:{time.time()}".encode()).hexdigest()[:12]
        trace = ReasoningTrace(
            id=trace_id,
            question=question,
            strategy=strategy,
            model=model,
            format=self._default_format,
            complexity=self._default_complexity,
        )
        self._traces[trace_id] = trace
        return trace

    def add_step(self, trace_id: str, thought: str, conclusion: Optional[str] = None, confidence: float = 0.8) -> Optional[ReasoningStep]:
        trace = self._traces.get(trace_id)
        if trace is None:
            return None
        step_num = len(trace.steps) + 1
        step = ReasoningStep(step_number=step_num, thought=thought, conclusion=conclusion, confidence=confidence)
        trace.steps.append(step)
        return step

    def finalise_trace(self, trace_id: str, answer: str, confidence: float = 0.8) -> Optional[ReasoningTrace]:
        trace = self._traces.get(trace_id)
        if trace is None:
            return None
        trace.final_answer = answer
        trace.confidence = confidence
        return trace

    def get_trace(self, trace_id: str) -> Optional[ReasoningTrace]:
        return self._traces.get(trace_id)

    def list_traces(self, strategy: Optional[ReasoningStrategy] = None) -> List[str]:
        if strategy:
            return [tid for tid, t in self._traces.items() if t.strategy == strategy]
        return list(self._traces.keys())

    # -- Format adapters ----------------------------------------------------

    def adapt_for_model(
        self,
        prompt: str,
        model_family: str,
    ) -> str:
        """Adapt a CoT prompt for a specific model family."""
        family = model_family.lower()
        if "claude" in family:
            return prompt
        if "gpt" in family:
            return prompt
        if "gemini" in family:
            return prompt
        if "mistral" in family:
            return prompt
        if "llama" in family:
            return prompt
        return prompt

    # -- Utilities ----------------------------------------------------------

    def parse_reasoning_trace(self, text: str) -> Tuple[List[ReasoningStep], Optional[str]]:
        steps = _CoTFormatAdapter.parse_steps(text)
        answer = _CoTFormatAdapter.parse_final_answer(text)
        return steps, answer

    def estimate_tokens(self, text: str) -> int:
        return max(1, len(text) // 4)

    def get_stats(self) -> Dict[str, Any]:
        return {
            "templates_registered": len(self._templates),
            "traces_stored": len(self._traces),
            "default_format": self._default_format.value,
            "default_complexity": self._default_complexity.value,
            "consistency_paths": self._num_consistency_paths,
        }

    def _generic_template(self, strategy: ReasoningStrategy, question: str) -> str:
        templates = {
            ReasoningStrategy.STEP_BY_STEP: (
                f"Let me think step by step.\n\nQuestion: {question}\n\n"
                "Step 1: [Identify key information]\n"
                "Step 2: [Apply relevant knowledge]\n"
                "Step 3: [Work through the problem]\n"
                "Step 4: [Conclude]\n\nThe answer is:"
            ),
            ReasoningStrategy.ANALOGICAL: (
                f"I will solve this by analogy to a similar problem.\n\n"
                f"Question: {question}\n\n"
                "Similar problem and its solution:\n"
                "[describe analogous problem]\n\n"
                "Applying the same approach:\n"
                "[adapt solution]\n\nThe answer is:"
            ),
            ReasoningStrategy.RETROSPECTIVE: (
                f"I'll start with the answer and verify backward.\n\n"
                f"Question: {question}\n\n"
                "Hypothesis: [proposed answer]\n"
                "Checking step 1: [verify]\n"
                "Checking step 2: [verify]\n"
                "Checking step 3: [verify]\n\n"
                "Since the hypothesis checks out, the answer is:"
            ),
        }
        return templates.get(strategy, f"Thinking about: {question}\n\nAnswer:")
