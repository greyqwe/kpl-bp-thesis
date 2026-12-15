from __future__ import annotations

from dataclasses import dataclass, field
from typing import FrozenSet, Literal, Tuple

Team = Literal["blue", "red"]
ActionType = Literal["ban", "pick"]


@dataclass(frozen=True)
class Action:
    """One BP action in a configured ruleset."""

    action_type: ActionType
    team: Team
    hero_id: str


@dataclass(frozen=True)
class Ruleset:
    """Rules needed by the state machine.

    `sequence` is intentionally supplied by configuration. The engine does
    not invent a KPL sequence when the official source has not been verified.
    """

    ruleset_id: str
    mode: Literal["global_bp"]
    sequence: Tuple[Tuple[ActionType, Team], ...]
    hero_reuse_policy: Literal["none", "team_scoped", "unconfirmed"] = "unconfirmed"
    # Optional series limits. Keep None until the official competition format
    # has been verified and supplied by configuration.
    max_games: int | None = None
    win_target: int | None = None


@dataclass(frozen=True)
class DraftState:
    """Immutable state, suitable for search and reproducible tests."""

    ruleset: Ruleset
    actions: Tuple[Action, ...] = ()
    blue_used_across_series: FrozenSet[str] = frozenset()
    red_used_across_series: FrozenSet[str] = frozenset()
    game_number: int = 1
    blue_series_wins: int = 0
    red_series_wins: int = 0

    @property
    def next_slot(self) -> int:
        return len(self.actions)

    @property
    def current_step(self) -> int:
        """One-based BP step for display and recommendation output."""
        return self.next_slot + 1

    @property
    def used_heroes_this_game(self) -> FrozenSet[str]:
        return frozenset(action.hero_id for action in self.actions)

    @property
    def next_action_spec(self) -> tuple[ActionType, Team] | None:
        if self.is_terminal:
            return None
        return self.ruleset.sequence[self.next_slot]

    @property
    def is_terminal(self) -> bool:
        return self.next_slot >= len(self.ruleset.sequence)


# Public name used by the recommendation and dashboard layers. Keep the
# existing DraftState name for backward compatibility with the first tests.
BPState = DraftState
