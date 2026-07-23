"""Tree-of-Thought agent implementation for the Multi-Agent Engineering System.

Implements a reasoning agent that explores multiple parallel reasoning branches,
evaluates them, selects the best path, and prunes inferior branches to find
optimal solutions.
"""

from __future__ import annotations

import abc
import json
import logging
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


class BranchStatus(Enum):
    """Status of a reasoning branch."""

    ACTIVE = auto()
    EVALUATED = auto()
    PRUNED = auto()
    SELECTED = auto()
    FAILED = auto()


@dataclass
class ThoughtBranch:
    """A single reasoning branch in the tree."""

    branch_id: str
    parent_id: Optional[str]
    depth: int
    thought: str
    content: str = ""
    score: float = 0.0
    status: BranchStatus = BranchStatus.ACTIVE
    children: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    evaluation: Optional[str] = None

    @property
    def is_leaf(self) -> bool:
        return len(self.children) == 0

    @property
    def is_active(self) -> bool:
        return self.status == BranchStatus.ACTIVE

    @property
    def path(self) -> str:
        return f"{self.parent_id}/{self.branch_id}" if self.parent_id else self.branch_id

    def to_dict(self) -> Dict[str, Any]:
        return {
            "branch_id": self.branch_id,
            "parent_id": self.parent_id,
            "depth": self.depth,
            "thought": self.thought,
            "content": self.content[:500],
            "score": self.score,
            "status": self.status.name,
            "children": self.children,
            "metadata": self.metadata,
        }


@dataclass
class ThoughtTree:
    """Tree structure holding all reasoning branches."""

    tree_id: str
    task: str
    branches: Dict[str, ThoughtBranch] = field(default_factory=dict)
    root_id: Optional[str] = None
    max_depth: int = 5
    selected_path: List[str] = field(default_factory=list)

    @property
    def active_branches(self) -> List[ThoughtBranch]:
        return [b for b in self.branches.values() if b.is_active]

    @property
    def evaluated_branches(self) -> List[ThoughtBranch]:
        return [b for b in self.branches.values() if b.status == BranchStatus.EVALUATED]

    @property
    def all_leaves(self) -> List[ThoughtBranch]:
        return [b for b in self.branches.values() if b.is_leaf]

    @property
    def best_branch(self) -> Optional[ThoughtBranch]:
        candidates = [b for b in self.branches.values() if b.status != BranchStatus.PRUNED]
        if not candidates:
            return None
        return max(candidates, key=lambda b: b.score)

    @property
    def depth(self) -> int:
        if not self.branches:
            return 0
        return max(b.depth for b in self.branches.values())

    def get_branch(self, branch_id: str) -> Optional[ThoughtBranch]:
        return self.branches.get(branch_id)

    def get_children(self, parent_id: str) -> List[ThoughtBranch]:
        parent = self.branches.get(parent_id)
        if parent is None:
            return []
        return [self.branches[cid] for cid in parent.children if cid in self.branches]

    def add_branch(self, branch: ThoughtBranch) -> None:
        self.branches[branch.branch_id] = branch
        if branch.parent_id and branch.parent_id in self.branches:
            parent = self.branches[branch.parent_id]
            if branch.branch_id not in parent.children:
                parent.children.append(branch.branch_id)

    def prune(self, branch_id: str) -> None:
        branch = self.branches.get(branch_id)
        if branch is None:
            return
        branch.status = BranchStatus.PRUNED
        for child_id in branch.children:
            self.prune(child_id)

    def select_best_path(self) -> List[ThoughtBranch]:
        if not self.branches:
            return []
        leaves = [b for b in self.branches.values() if b.is_leaf and b.status != BranchStatus.PRUNED]
        if not leaves:
            leaves = [b for b in self.branches.values() if b.status != BranchStatus.PRUNED]
        if not leaves:
            return []
        best = max(leaves, key=lambda b: b.score)
        path = []
        current = best
        while current is not None:
            path.append(current)
            current = self.branches.get(current.parent_id) if current.parent_id else None
        path.reverse()
        self.selected_path = [b.branch_id for b in path]
        best.status = BranchStatus.SELECTED
        return path

    def visualization(self) -> str:
        lines = [f"=== Thought Tree: {self.tree_id} ===", f"Task: {self.task}", ""]
        active = self.active_branches
        evaluated = self.evaluated_branches
        pruned = [b for b in self.branches.values() if b.status == BranchStatus.PRUNED]
        lines.append(f"Active: {len(active)} | Evaluated: {len(evaluated)} | Pruned: {len(pruned)}")

        if self.selected_path:
            lines.append(f"\nSelected path: {' -> '.join(self.selected_path)}")

        def render_branch(branch_id: str, indent: int = 0) -> None:
            b = self.branches.get(branch_id)
            if b is None:
                return
            prefix = "  " * indent
            status_icon = {
                BranchStatus.ACTIVE: "[A]",
                BranchStatus.EVALUATED: "[E]",
                BranchStatus.PRUNED: "[P]",
                BranchStatus.SELECTED: "[S]",
                BranchStatus.FAILED: "[F]",
            }.get(b.status, "[?]")
            lines.append(
                f"{prefix}{status_icon} {b.branch_id} (d={b.depth}, s={b.score:.3f}): "
                f"{b.thought[:60]}"
            )
            for child_id in b.children:
                render_branch(child_id, indent + 1)

        if self.root_id:
            render_branch(self.root_id)

        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tree_id": self.tree_id,
            "task": self.task,
            "branch_count": len(self.branches),
            "active_count": len(self.active_branches),
            "selected_path": self.selected_path,
            "best_score": self.best_branch.score if self.best_branch else 0,
            "branches": {bid: b.to_dict() for bid, b in self.branches.items()},
        }


@dataclass
class BranchEvaluation:
    """Evaluation result for a branch."""

    branch_id: str
    score: float
    reasoning: str
    criteria_scores: Dict[str, float] = field(default_factory=dict)
    recommendation: str = "continue"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "branch_id": self.branch_id,
            "score": self.score,
            "reasoning": self.reasoning,
            "criteria_scores": self.criteria_scores,
            "recommendation": self.recommendation,
        }


class BranchGenerator:
    """Generates new reasoning branches from existing ones."""

    def __init__(
        self,
        llm_fn: Optional[Callable[[str], str]] = None,
        branches_per_step: int = 3,
    ) -> None:
        self._llm_fn = llm_fn
        self._branches_per_step = branches_per_step

    def generate(
        self,
        parent: ThoughtBranch,
        task: str,
        max_branches: Optional[int] = None,
    ) -> List[ThoughtBranch]:
        count = max_branches or self._branches_per_step
        prompt = (
            f"Task: {task}\n"
            f"Current reasoning (depth {parent.depth}):\n{parent.thought}\n\n"
            f"Generate {count} different next reasoning steps. Each should be a "
            f"distinct approach.\n\n"
            "Respond with JSON array:\n"
            '[{"thought": "<reasoning step>", "content": "<detailed content>"}]'
        )

        if self._llm_fn:
            try:
                raw = self._llm_fn(prompt)
                parsed = json.loads(raw)
                branches = []
                for i, item in enumerate(parsed if isinstance(parsed, list) else []):
                    branch = ThoughtBranch(
                        branch_id=f"{parent.branch_id}_c{i}",
                        parent_id=parent.branch_id,
                        depth=parent.depth + 1,
                        thought=item.get("thought", f"Extension {i}"),
                        content=item.get("content", ""),
                    )
                    branches.append(branch)
                return branches[:count]
            except Exception as exc:
                logger.warning("LLM branch generation failed: %s", exc)

        branches = []
        for i in range(count):
            branch = ThoughtBranch(
                branch_id=f"{parent.branch_id}_c{i}",
                parent_id=parent.branch_id,
                depth=parent.depth + 1,
                thought=f"Approach {i + 1}: Alternative reasoning path",
                content=f"Detailed reasoning for approach {i + 1}",
            )
            branches.append(branch)
        return branches


class BranchEvaluator:
    """Evaluates and scores reasoning branches."""

    DEFAULT_CRITERIA = [
        "relevance",
        "feasibility",
        "completeness",
        "novelty",
        "coherence",
    ]

    def __init__(
        self,
        llm_fn: Optional[Callable[[str], str]] = None,
        criteria: Optional[List[str]] = None,
    ) -> None:
        self._llm_fn = llm_fn
        self._criteria = criteria or self.DEFAULT_CRITERIA

    def evaluate(
        self,
        branch: ThoughtBranch,
        task: str,
        sibling_thoughts: Optional[List[str]] = None,
    ) -> BranchEvaluation:
        if self._llm_fn:
            return self._llm_evaluate(branch, task, sibling_thoughts)
        return self._heuristic_evaluate(branch)

    def _llm_evaluate(
        self,
        branch: ThoughtBranch,
        task: str,
        sibling_thoughts: Optional[List[str]] = None,
    ) -> BranchEvaluation:
        siblings_context = ""
        if sibling_thoughts:
            siblings_context = "Other approaches being considered:\n"
            for i, s in enumerate(sibling_thoughts[:5]):
                siblings_context += f"  {i + 1}. {s[:100]}\n"

        prompt = (
            f"Evaluate the following reasoning branch for the task.\n\n"
            f"Task: {task}\n"
            f"Reasoning: {branch.thought}\n"
            f"Content: {branch.content[:1000]}\n\n"
            f"{siblings_context}\n"
            f"Score each criterion from 0.0 to 1.0: {', '.join(self._criteria)}\n\n"
            "Respond with JSON:\n"
            '{"score": <overall 0.0-1.0>, "reasoning": "<text>",'
            ' "criteria_scores": {"<criterion>": <score>},'
            ' "recommendation": "<continue|prune|select>"}'
        )

        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            return BranchEvaluation(
                branch_id=branch.branch_id,
                score=float(parsed.get("score", 0.5)),
                reasoning=parsed.get("reasoning", ""),
                criteria_scores=parsed.get("criteria_scores", {}),
                recommendation=parsed.get("recommendation", "continue"),
            )
        except Exception as exc:
            logger.warning("LLM evaluation failed: %s", exc)
            return self._heuristic_evaluate(branch)

    def _heuristic_evaluate(self, branch: ThoughtBranch) -> BranchEvaluation:
        criteria_scores = {}
        content_len = len(branch.content)
        thought_len = len(branch.thought)

        criteria_scores["relevance"] = min(1.0, 0.5 + (thought_len / 200) * 0.5)
        criteria_scores["feasibility"] = min(1.0, 0.6 + (content_len / 500) * 0.4)
        criteria_scores["completeness"] = min(1.0, 0.4 + (content_len / 1000) * 0.6)
        criteria_scores["novelty"] = 0.5 + (hash(branch.branch_id) % 50) / 100.0
        criteria_scores["coherence"] = min(1.0, 0.5 + (thought_len / 300) * 0.5)

        scores = list(criteria_scores.values())
        overall = sum(scores) / max(1, len(scores))

        recommendation = "continue"
        if overall > 0.8:
            recommendation = "select"
        elif overall < 0.3:
            recommendation = "prune"

        return BranchEvaluation(
            branch_id=branch.branch_id,
            score=overall,
            reasoning=f"Heuristic evaluation: avg={overall:.3f}",
            criteria_scores=criteria_scores,
            recommendation=recommendation,
        )


class TreeOfThoughtAgent(BaseAgent):
    """Tree-of-Thought agent with parallel reasoning branches.

    Explores multiple reasoning paths simultaneously, evaluates branches,
    prunes inferior paths, and selects the best solution.
    """

    DEFAULT_CONFIG = AgentConfig(
        name="tree_of_thought_agent",
        max_steps=40,
        max_tokens=80000,
        max_time_seconds=600.0,
        temperature=0.8,
        checkpoint_interval=5,
    )

    def __init__(
        self,
        config: Optional[AgentConfig] = None,
        llm_fn: Optional[Callable[[str], str]] = None,
        branches_per_step: int = 3,
        max_depth: int = 5,
        pruning_threshold: float = 0.3,
        selection_threshold: float = 0.7,
    ) -> None:
        super().__init__(config or self.DEFAULT_CONFIG)
        self._llm_fn = llm_fn
        self._branches_per_step = branches_per_step
        self._max_depth = max_depth
        self._pruning_threshold = pruning_threshold
        self._selection_threshold = selection_threshold

        self._generator = BranchGenerator(llm_fn=llm_fn, branches_per_step=branches_per_step)
        self._evaluator = BranchEvaluator(llm_fn=llm_fn)

        self._tree: Optional[ThoughtTree] = None
        self._evaluations: List[BranchEvaluation] = []
        self._phase: str = "init"  # init | generate | evaluate | select
        self._generation_round: int = 0

    @property
    def tree(self) -> Optional[ThoughtTree]:
        return self._tree

    @property
    def evaluations(self) -> List[BranchEvaluation]:
        return list(self._evaluations)

    def on_init(self) -> None:
        self._tree = ThoughtTree(
            tree_id=str(uuid.uuid4())[:8],
            task="",
            max_depth=self._max_depth,
        )
        self._evaluations = []
        self._phase = "init"
        self._generation_round = 0
        self._emit_event("tot_init", {"max_depth": self._max_depth})

    def think(self, observation: str) -> str:
        if self._phase == "init":
            self._tree.task = observation
            self._phase = "generate"
            return f"Starting Tree-of-Thought for: {observation}"

        if self._phase == "generate":
            return self._think_generate(observation)

        if self._phase == "evaluate":
            return self._think_evaluate(observation)

        if self._phase == "select":
            return self._think_select(observation)

        return observation

    def _think_generate(self, observation: str) -> str:
        active = self._tree.active_branches
        if not active:
            return "No active branches to expand."

        branch = active[0]
        return (
            f"Generate {self._branches_per_step} new reasoning branches "
            f"from branch {branch.branch_id} (depth {branch.depth})"
        )

    def _think_evaluate(self, observation: str) -> str:
        unEvaluated = [b for b in self._tree.active_branches if b.evaluation is None]
        return f"Evaluate {len(unEvaluated)} un-evaluated active branches."

    def _think_select(self, observation: str) -> str:
        best = self._tree.best_branch
        if best:
            return f"Best branch: {best.branch_id} (score={best.score:.3f}). Select or continue."
        return "No viable branches found."

    def act(self, thought: str) -> str:
        if self._phase == "generate":
            return self._act_generate(thought)
        if self._phase == "evaluate":
            return self._act_evaluate(thought)
        if self._phase == "select":
            return self._act_select(thought)
        return thought

    def _act_generate(self, thought: str) -> str:
        active = self._tree.active_branches
        if not active:
            self._phase = "select"
            return "No active branches."

        parent = active[0]
        if parent.depth >= self._max_depth:
            self._phase = "evaluate"
            return f"Max depth ({self._max_depth}) reached."

        new_branches = self._generator.generate(
            parent, self._tree.task, self._branches_per_step
        )
        for branch in new_branches:
            self._tree.add_branch(branch)

        self._generation_round += 1
        self._emit_event(
            "branches_generated",
            {
                "parent": parent.branch_id,
                "count": len(new_branches),
                "total": len(self._tree.branches),
            },
        )

        self._phase = "evaluate"
        return f"Generated {len(new_branches)} branches from {parent.branch_id}"

    def _act_evaluate(self, thought: str) -> str:
        to_evaluate = [
            b for b in self._tree.active_branches if b.evaluation is None
        ]
        if not to_evaluate:
            self._phase = "select"
            return "All branches evaluated."

        sibling_thoughts = [b.thought for b in to_evaluate]
        evaluated_count = 0

        for branch in to_evaluate:
            eval_result = self._evaluator.evaluate(
                branch, self._tree.task, sibling_thoughts
            )
            self._evaluations.append(eval_result)
            branch.score = eval_result.score
            branch.evaluation = eval_result.reasoning
            branch.status = BranchStatus.EVALUATED
            evaluated_count += 1

            if eval_result.recommendation == "prune" or eval_result.score < self._pruning_threshold:
                self._tree.prune(branch.branch_id)
                self._emit_event("branch_pruned", {"branch_id": branch.branch_id, "score": eval_result.score})
            elif eval_result.score >= self._selection_threshold:
                branch.status = BranchStatus.SELECTED
                self._emit_event(
                    "branch_selected",
                    {"branch_id": branch.branch_id, "score": eval_result.score},
                )

        self._phase = "select" if evaluated_count > 0 else "generate"
        return f"Evaluated {evaluated_count} branches."

    def _act_select(self, thought: str) -> str:
        best = self._tree.best_branch
        if best is None:
            return "No branches to select."

        path = self._tree.select_best_path()
        if path:
            self._emit_event(
                "best_path_selected",
                {
                    "path": [b.branch_id for b in path],
                    "score": best.score,
                },
            )

        if best.score >= self._selection_threshold and self._generation_round > 0:
            return f"Selected best path with score {best.score:.3f}"

        if self._generation_round < self._max_depth and self._tree.active_branches:
            self._phase = "generate"
            return f"Score {best.score:.3f} below threshold {self._selection_threshold}. Expanding more."

        return f"Final selection: {best.branch_id} (score={best.score:.3f})"

    def observe(self, action_result: str) -> str:
        if self._phase == "select" and self._tree.best_branch:
            best = self._tree.best_branch
            if best.score >= self._selection_threshold:
                return f"Final output: {best.content or best.thought}"
        return action_result

    def should_continue(self) -> bool:
        if super().should_continue() is False:
            return False
        if self._phase == "select" and self._tree and self._tree.best_branch:
            best = self._tree.best_branch
            if best.score >= self._selection_threshold:
                return False
            if self._generation_round >= self._max_depth:
                return False
        if self._generation_round >= self._max_depth and self._phase == "select":
            return False
        return True

    def run(self, initial_input: str, context: Optional[Dict[str, Any]] = None) -> AgentResult:
        result = super().run(initial_input, context)
        if self._tree:
            best = self._tree.best_branch
            result.output = best.content or best.thought if best else None
            result.metadata["tree"] = self._tree.to_dict()
            result.metadata["evaluations"] = [e.to_dict() for e in self._evaluations]
            result.metadata["tree_visualization"] = self._tree.visualization()
        return result

    def get_best_thought(self) -> Optional[str]:
        if self._tree and self._tree.best_branch:
            return self._tree.best_branch.thought
        return None

    def get_best_content(self) -> Optional[str]:
        if self._tree and self._tree.best_branch:
            return self._tree.best_branch.content
        return None

    def get_all_scores(self) -> Dict[str, float]:
        if self._tree is None:
            return {}
        return {bid: b.score for bid, b in self._tree.branches.items() if b.score > 0}

    def format_tree(self) -> str:
        if self._tree is None:
            return "No tree created."
        return self._tree.visualization()

    def _default_llm_fn(self, prompt: str) -> str:
        raise NotImplementedError("No LLM function provided.")

    def __repr__(self) -> str:
        branch_count = len(self._tree.branches) if self._tree else 0
        return (
            f"TreeOfThoughtAgent(id={self._config.agent_id!r}, "
            f"branches={branch_count}, depth={self._generation_round})"
        )
