"""Monte Carlo Tree Search agent implementation for the Multi-Agent Engineering System.

Implements an agent that uses MCTS with UCB1 exploration to search a reasoning
space, using simulate-evaluate-backprop cycles to find optimal solutions.
"""

from __future__ import annotations

import abc
import json
import logging
import math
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
import random

from src.agents.base import (
    AgentConfig,
    AgentResult,
    AgentState,
    BaseAgent,
    CheckpointData,
    EventPayload,
)

logger = logging.getLogger(__name__)


class NodeStatus(Enum):
    """Status of a MCTS node."""

    UNVISITED = auto()
    VISITED = auto()
    EXPANDED = auto()
    TERMINAL = auto()
    PRUNED = auto()


@dataclass
class MCTSNode:
    """A node in the MCTS search tree."""

    node_id: str
    state_description: str
    action: Optional[str] = None
    parent_id: Optional[str] = None
    depth: int = 0
    visits: int = 0
    total_value: float = 0.0
    q_value: float = 0.0
    prior: float = 0.0
    children_ids: List[str] = field(default_factory=list)
    status: NodeStatus = NodeStatus.UNVISITED
    metadata: Dict[str, Any] = field(default_factory=dict)
    is_terminal: bool = False
    terminal_value: Optional[float] = None

    @property
    def ucb_score(self) -> Optional[float]:
        if self.visits == 0:
            return float("inf")
        if self.parent_id is None:
            return self.q_value
        return self.q_value + self.prior

    @property
    def avg_value(self) -> float:
        if self.visits == 0:
            return 0.0
        return self.total_value / self.visits

    def update(self, value: float) -> None:
        self.visits += 1
        self.total_value += value
        self.q_value = self.total_value / self.visits

    def to_dict(self) -> Dict[str, Any]:
        return {
            "node_id": self.node_id,
            "state": self.state_description[:200],
            "action": self.action,
            "parent_id": self.parent_id,
            "depth": self.depth,
            "visits": self.visits,
            "q_value": round(self.q_value, 4),
            "total_value": round(self.total_value, 4),
            "children": len(self.children_ids),
            "status": self.status.name,
            "is_terminal": self.is_terminal,
        }


@dataclass
class MCTSStats:
    """Statistics for an MCTS run."""

    total_iterations: int = 0
    total_simulations: int = 0
    total_nodes_created: int = 0
    max_depth_reached: int = 0
    best_value: float = 0.0
    exploration_time: float = 0.0
    exploitation_ratio: float = 0.0
    node_visits: Dict[str, int] = field(default_factory=dict)

    @property
    def nodes_explored(self) -> int:
        return len(self.node_visits)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_iterations": self.total_iterations,
            "total_simulations": self.total_simulations,
            "total_nodes_created": self.total_nodes_created,
            "max_depth_reached": self.max_depth_reached,
            "best_value": round(self.best_value, 4),
            "exploration_time": round(self.exploration_time, 3),
            "exploitation_ratio": round(self.exploitation_ratio, 4),
            "nodes_explored": self.nodes_explored,
        }


class UCB1Explorer:
    """UCB1 exploration strategy for MCTS."""

    def __init__(self, exploration_constant: float = 1.414) -> None:
        self._c = exploration_constant

    def select(self, children: List[MCTSNode]) -> Optional[MCTSNode]:
        if not children:
            return None
        unvisited = [c for c in children if c.visits == 0]
        if unvisited:
            return random.choice(unvisited)

        def ucb1(node: MCTSNode) -> float:
            if node.visits == 0:
                return float("inf")
            exploitation = node.q_value
            exploration = self._c * math.sqrt(math.log(max(1, node.parent_visits)) / node.visits)
            return exploitation + exploration

        for node in children:
            node._parent_visits_cache = self._get_parent_visits(node)

        return max(children, key=lambda n: ucb1(n))

    def _get_parent_visits(self, node: MCTSNode) -> int:
        return node.metadata.get("parent_visits", 1)


class MCTSConfig:
    """Configuration for MCTS parameters."""

    def __init__(
        self,
        exploration_constant: float = 1.414,
        max_iterations: int = 100,
        max_depth: int = 10,
        simulation_count: int = 50,
        simulation_depth: int = 5,
        discount_factor: float = 0.95,
        exploration_budget: float = 300.0,
        value_threshold: float = 0.8,
        virtual_loss: float = 3.0,
    ) -> None:
        self.exploration_constant = exploration_constant
        self.max_iterations = max_iterations
        self.max_depth = max_depth
        self.simulation_count = simulation_count
        self.simulation_depth = simulation_depth
        self.discount_factor = discount_factor
        self.exploration_budget = exploration_budget
        self.value_threshold = value_threshold
        self.virtual_loss = virtual_loss


class ActionGenerator:
    """Generates possible actions/states from a given state."""

    def __init__(
        self,
        llm_fn: Optional[Callable[[str], str]] = None,
        max_actions: int = 5,
    ) -> None:
        self._llm_fn = llm_fn
        self._max_actions = max_actions

    def generate(self, state: MCTSNode, task: str) -> List[Dict[str, str]]:
        if self._llm_fn:
            return self._llm_generate(state, task)
        return self._heuristic_generate(state)

    def _llm_generate(self, state: MCTSNode, task: str) -> List[Dict[str, str]]:
        prompt = (
            f"Task: {task}\n"
            f"Current state: {state.state_description}\n"
            f"Depth: {state.depth}\n\n"
            f"Generate up to {self._max_actions} possible next actions.\n"
            "Respond with JSON array:\n"
            '[{"action": "<action name>", "description": "<next state description>"}]'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            results = []
            for item in parsed if isinstance(parsed, list) else []:
                results.append({
                    "action": item.get("action", ""),
                    "description": item.get("description", ""),
                })
            return results[:self._max_actions]
        except Exception as exc:
            logger.warning("LLM action generation failed: %s", exc)
            return self._heuristic_generate(state)

    def _heuristic_generate(self, state: MCTSNode) -> List[Dict[str, str]]:
        actions = []
        for i in range(min(3, self._max_actions)):
            actions.append({
                "action": f"action_{state.depth}_{i}",
                "description": f"Step {state.depth + 1}, option {i + 1}: extend reasoning",
            })
        return actions


class Simulator:
    """Simulates rollouts from a given state to estimate value."""

    def __init__(
        self,
        llm_fn: Optional[Callable[[str], str]] = None,
        evaluator_fn: Optional[Callable[[str], float]] = None,
    ) -> None:
        self._llm_fn = llm_fn
        self._evaluator_fn = evaluator_fn

    def simulate(
        self,
        root: MCTSNode,
        task: str,
        max_depth: int = 5,
        discount: float = 0.95,
    ) -> float:
        if self._llm_fn:
            return self._llm_simulate(root, task, max_depth, discount)
        return self._heuristic_simulate(root, max_depth, discount)

    def _llm_simulate(
        self,
        root: MCTSNode,
        task: str,
        max_depth: int,
        discount: float,
    ) -> float:
        prompt = (
            f"Simulate a reasoning rollout from this state.\n"
            f"Task: {task}\n"
            f"Current state: {root.state_description}\n"
            f"Depth: {root.depth}/{max_depth}\n\n"
            "Provide a value estimate from 0.0 to 1.0.\n"
            'Respond with JSON: {"value": <float>, "reasoning": "<text>"}'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            value = float(parsed.get("value", 0.5))
            depth_discount = discount ** max(0, max_depth - root.depth)
            return value * depth_discount
        except Exception as exc:
            logger.warning("LLM simulation failed: %s", exc)
            return self._heuristic_simulate(root, max_depth, discount)

    def _heuristic_simulate(
        self,
        root: MCTSNode,
        max_depth: int,
        discount: float,
    ) -> float:
        remaining_depth = max(0, max_depth - root.depth)
        base_value = 0.5 + random.uniform(-0.2, 0.2)
        depth_bonus = 0.1 * min(root.depth, 5)
        noise = random.uniform(-0.1, 0.1)
        value = min(1.0, max(0.0, base_value + depth_bonus + noise))
        return value * (discount ** remaining_depth)


class ValueEvaluator:
    """Evaluates the quality of a state/solution."""

    def __init__(
        self,
        llm_fn: Optional[Callable[[str], str]] = None,
        criteria: Optional[List[str]] = None,
    ) -> None:
        self._llm_fn = llm_fn
        self._criteria = criteria or ["quality", "relevance", "completeness"]

    def evaluate(self, state: MCTSNode, task: str) -> float:
        if self._llm_fn:
            return self._llm_evaluate(state, task)
        return self._heuristic_evaluate(state)

    def _llm_evaluate(self, state: MCTSNode, task: str) -> float:
        prompt = (
            f"Evaluate this state for the task.\n"
            f"Task: {task}\n"
            f"State: {state.state_description}\n"
            f"Criteria: {', '.join(self._criteria)}\n\n"
            'Respond with JSON: {"value": <0.0-1.0>, "reasoning": "<text>"}'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            return float(parsed.get("value", 0.5))
        except Exception:
            return 0.5

    def _heuristic_evaluate(self, state: MCTSNode) -> float:
        if state.is_terminal:
            return state.terminal_value or 0.5
        depth_score = min(1.0, state.depth / 10.0)
        visit_score = min(1.0, state.visits / 20.0)
        return (depth_score + visit_score) / 2.0


class MCTS:
    """Core MCTS algorithm implementation."""

    def __init__(
        self,
        config: MCTSConfig,
        action_generator: ActionGenerator,
        simulator: Simulator,
        evaluator: ValueEvaluator,
    ) -> None:
        self._config = config
        self._action_gen = action_generator
        self._simulator = simulator
        self._evaluator = evaluator
        self._nodes: Dict[str, MCTSNode] = {}
        self._root_id: Optional[str] = None
        self._stats = MCTSStats()
        self._explorer = UCB1Explorer(config.exploration_constant)

    @property
    def stats(self) -> MCTSStats:
        return self._stats

    @property
    def root(self) -> Optional[MCTSNode]:
        if self._root_id:
            return self._nodes.get(self._root_id)
        return None

    @property
    def best_node(self) -> Optional[MCTSNode]:
        if not self._nodes:
            return None
        candidates = [n for n in self._nodes.values() if n.visits > 0]
        if not candidates:
            return None
        return max(candidates, key=lambda n: n.q_value)

    def _create_node(
        self,
        state_description: str,
        parent_id: Optional[str] = None,
        action: Optional[str] = None,
    ) -> MCTSNode:
        node_id = str(uuid.uuid4())[:10]
        depth = 0
        if parent_id and parent_id in self._nodes:
            depth = self._nodes[parent_id].depth + 1

        node = MCTSNode(
            node_id=node_id,
            state_description=state_description,
            parent_id=parent_id,
            action=action,
            depth=depth,
        )
        self._nodes[node_id] = node
        self._stats.total_nodes_created += 1
        self._stats.max_depth_reached = max(self._stats.max_depth_reached, depth)

        if parent_id and parent_id in self._nodes:
            self._nodes[parent_id].children_ids.append(node_id)

        return node

    def search(self, task: str, initial_state: str) -> MCTSNode:
        start_time = time.time()
        self._root_id = str(uuid.uuid4())[:10]
        root = MCTSNode(
            node_id=self._root_id,
            state_description=initial_state,
            depth=0,
        )
        self._nodes[self._root_id] = root
        self._stats.total_nodes_created = 1

        for iteration in range(self._config.max_iterations):
            elapsed = time.time() - start_time
            if elapsed > self._config.exploration_budget:
                logger.info("MCTS budget exhausted at iteration %d", iteration)
                break

            self._stats.total_iterations += 1

            selected = self._select(root)
            if selected is None:
                selected = root

            if selected.status == NodeStatus.UNVISITED:
                self._expand(selected, task)
            elif not selected.is_terminal and selected.depth < self._config.max_depth:
                children = self._expand(selected, task)
                if children:
                    selected = random.choice(children)

            value = self._simulate(selected, task)
            self._backpropagate(selected, value)

            self._stats.total_simulations += 1
            self._stats.best_value = max(self._stats.best_value, value)
            self._stats.node_visits[selected.node_id] = self._stats.node_visits.get(selected.node_id, 0) + 1

        self._stats.exploration_time = time.time() - start_time
        best = self.best_node
        if best:
            best.status = NodeStatus.TERMINAL
        return best or root

    def _select(self, root: MCTSNode) -> MCTSNode:
        current = root
        while current.children_ids and current.status != NodeStatus.UNVISITED:
            children = [
                self._nodes[cid]
                for cid in current.children_ids
                if cid in self._nodes
            ]
            if not children:
                break
            for child in children:
                child.metadata["parent_visits"] = current.visits
            selected = self._explorer.select(children)
            if selected is None:
                break
            current = selected
        return current

    def _expand(self, node: MCTSNode, task: str) -> List[MCTSNode]:
        if node.is_terminal or node.depth >= self._config.max_depth:
            return []

        actions = self._action_gen.generate(node, task)
        children = []
        for action_data in actions:
            child = self._create_node(
                state_description=action_data["description"],
                parent_id=node.node_id,
                action=action_data.get("action"),
            )
            children.append(child)

        node.status = NodeStatus.EXPANDED
        return children

    def _simulate(self, node: MCTSNode, task: str) -> float:
        value = self._simulator.simulate(
            node, task,
            max_depth=self._config.simulation_depth,
            discount=self._config.discount_factor,
        )
        node.status = NodeStatus.VISITED
        return value

    def _backpropagate(self, node: MCTSNode, value: float) -> None:
        current = node
        discount = self._config.discount_factor
        depth = 0
        while current is not None:
            discounted_value = value * (discount ** depth)
            current.update(discounted_value)
            if current.parent_id and current.parent_id in self._nodes:
                current = self._nodes[current.parent_id]
            else:
                break
            depth += 1

    def get_path(self, node: MCTSNode) -> List[MCTSNode]:
        path = []
        current = node
        while current is not None:
            path.append(current)
            if current.parent_id and current.parent_id in self._nodes:
                current = self._nodes[current.parent_id]
            else:
                break
        path.reverse()
        return path

    def visualization(self) -> str:
        lines = [
            "=== MCTS Search Tree ===",
            f"Stats: {self._stats.total_iterations} iterations, "
            f"{self._stats.total_simulations} simulations, "
            f"{self._stats.total_nodes_created} nodes",
            f"Best value: {self._stats.best_value:.4f}",
            f"Time: {self._stats.exploration_time:.2f}s",
            "",
        ]

        def render(node_id: str, indent: int = 0) -> None:
            node = self._nodes.get(node_id)
            if node is None:
                return
            prefix = "  " * indent
            bar_len = min(20, int(node.q_value * 20))
            bar = "#" * bar_len + "." * (20 - bar_len)
            lines.append(
                f"{prefix}{node.node_id} [{bar}] "
                f"q={node.q_value:.3f} v={node.visits} "
                f"d={node.depth} {node.state_description[:40]}"
            )
            for child_id in node.children_ids[:5]:
                render(child_id, indent + 1)

        if self._root_id:
            render(self._root_id)

        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "stats": self._stats.to_dict(),
            "node_count": len(self._nodes),
            "root_id": self._root_id,
            "best_node": self.best_node.to_dict() if self.best_node else None,
            "top_nodes": sorted(
                [n.to_dict() for n in self._nodes.values() if n.visits > 0],
                key=lambda x: x["q_value"],
                reverse=True,
            )[:10],
        }


class MCTSAgent(BaseAgent):
    """Monte Carlo Tree Search agent with UCB exploration.

    Uses MCTS to search a reasoning space, performing simulate-evaluate-backprop
    cycles to find optimal solutions.
    """

    DEFAULT_CONFIG = AgentConfig(
        name="mcts_agent",
        max_steps=100,
        max_tokens=100000,
        max_time_seconds=600.0,
        temperature=0.7,
        checkpoint_interval=20,
    )

    def __init__(
        self,
        config: Optional[AgentConfig] = None,
        llm_fn: Optional[Callable[[str], str]] = None,
        mcts_config: Optional[MCTSConfig] = None,
        max_iterations: int = 100,
        exploration_constant: float = 1.414,
    ) -> None:
        super().__init__(config or self.DEFAULT_CONFIG)
        self._llm_fn = llm_fn
        mcts_config = mcts_config or MCTSConfig(
            exploration_constant=exploration_constant,
            max_iterations=max_iterations,
        )
        self._action_gen = ActionGenerator(llm_fn=llm_fn)
        self._simulator = Simulator(llm_fn=llm_fn)
        self._evaluator = ValueEvaluator(llm_fn=llm_fn)
        self._mcts = MCTS(mcts_config, self._action_gen, self._simulator, self._evaluator)
        self._phase: str = "search"
        self._best_node: Optional[MCTSNode] = None

    @property
    def mcts_stats(self) -> MCTSStats:
        return self._mcts.stats

    @property
    def best_solution(self) -> Optional[MCTSNode]:
        return self._best_node

    def on_init(self) -> None:
        self._phase = "search"
        self._best_node = None
        self._emit_event("mcts_init", {"iterations": self._mcts._config.max_iterations})

    def think(self, observation: str) -> str:
        if self._phase == "search":
            return f"Running MCTS search for: {observation}"
        return f"Best solution found: q={self._best_node.q_value:.3f if self._best_node else 0}"

    def act(self, thought: str) -> str:
        if self._phase == "search":
            task = self._conversation_history[0]["content"] if self._conversation_history else thought
            self._best_node = self._mcts.search(task, thought)
            self._phase = "done"
            path = self._mcts.get_path(self._best_node) if self._best_node else []
            return json.dumps(
                {
                    "best_value": self._best_node.q_value if self._best_node else 0,
                    "path_length": len(path),
                    "stats": self._mcts.stats.to_dict(),
                },
                indent=2,
            )
        return thought

    def observe(self, action_result: str) -> str:
        if self._phase == "done" and self._best_node:
            return f"MCTS complete. Best value: {self._best_node.q_value:.4f}"
        return action_result

    def should_continue(self) -> bool:
        if super().should_continue() is False:
            return False
        return self._phase != "done"

    def run(self, initial_input: str, context: Optional[Dict[str, Any]] = None) -> AgentResult:
        result = super().run(initial_input, context)
        if self._best_node:
            path = self._mcts.get_path(self._best_node)
            result.output = {
                "best_value": self._best_node.q_value,
                "solution_path": [n.state_description for n in path],
            }
        result.metadata["mcts_stats"] = self._mcts.stats.to_dict()
        result.metadata["mcts_tree"] = self._mcts.to_dict()
        result.metadata["mcts_visualization"] = self._mcts.visualization()
        return result

    def _default_llm_fn(self, prompt: str) -> str:
        raise NotImplementedError("No LLM function provided.")

    def format_search_tree(self) -> str:
        return self._mcts.visualization()

    def __repr__(self) -> str:
        stats = self._mcts.stats
        return (
            f"MCTSAgent(id={self._config.agent_id!r}, "
            f"iterations={stats.total_iterations}, "
            f"nodes={stats.total_nodes_created}, "
            f"best={stats.best_value:.3f})"
        )
