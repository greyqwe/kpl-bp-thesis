from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Callable

from .engine import RuleEngine
from .models import Action, DraftState


ValueFunction = Callable[[DraftState], float]


@dataclass
class _Node:
    state: DraftState
    parent: "_Node | None" = None
    action: Action | None = None
    children: list["_Node"] = field(default_factory=list)
    visits: int = 0
    value: float = 0.0


@dataclass(frozen=True)
class MCTSRecommendation:
    action: Action
    visits: int
    mean_value: float


class MCTSSearcher:
    """UCT with a value function returning BLUE's value in [0, 1].

    Selection uses the acting team's perspective, not alternating ply parity:
    consecutive red/red or blue/blue actions belong to the same player.
    """

    def __init__(self, engine: RuleEngine, value_function: ValueFunction, seed: int = 7):
        self.engine = engine
        self.value_function = value_function
        self.random = random.Random(seed)

    def search(self, state: DraftState, simulations: int = 100, rollout_depth: int = 12) -> list[MCTSRecommendation]:
        root = _Node(state)
        for _ in range(simulations):
            node = self._select_and_expand(root)
            value = self._rollout(node.state, rollout_depth)
            self._backpropagate(node, value)
        root_team = state.next_action_spec[1] if state.next_action_spec else "blue"
        results = [
            MCTSRecommendation(child.action, child.visits,
                               (child.value / child.visits if root_team == "blue" else 1 - child.value / child.visits) if child.visits else 0.5)
            for child in root.children if child.action is not None
        ]
        return sorted(results, key=lambda item: (-item.visits, -item.mean_value, item.action.hero_id))

    def _select_and_expand(self, root: _Node) -> _Node:
        node = root
        while not node.state.is_terminal:
            legal = self.engine.legal_actions(node.state)
            expanded = {child.action for child in node.children}
            unexpanded = [action for action in legal if action not in expanded]
            if unexpanded:
                action = self.random.choice(unexpanded)
                child = _Node(self.engine.apply(node.state, action), node, action)
                node.children.append(child)
                return child
            if not node.children:
                return node
            team = node.state.next_action_spec[1]
            node = max(node.children, key=lambda child: self._uct(child, node.visits, team=team))
        return node

    def _rollout(self, state: DraftState, depth: int) -> float:
        current = state
        for _ in range(depth):
            if current.is_terminal:
                break
            actions = self.engine.legal_actions(current)
            if not actions:
                break
            current = self.engine.apply(current, self.random.choice(actions))
        return self.value_function(current)

    @staticmethod
    def _uct(child: _Node, parent_visits: int, exploration: float = 1.414, team: str = "blue") -> float:
        if child.visits == 0:
            return float("inf")
        mean = child.value / child.visits
        exploitation = mean if team == "blue" else 1 - mean
        return exploitation + exploration * math.sqrt(math.log(max(parent_visits, 1)) / child.visits)

    @staticmethod
    def _backpropagate(node: _Node, value: float) -> None:
        while node is not None:
            node.visits += 1
            node.value += value
            node = node.parent
