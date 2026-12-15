from __future__ import annotations

from typing import Iterable, List

from .models import Action, DraftState, Ruleset, Team


class RuleEngine:
    """Generate legal BP actions from a configured ruleset.

    This engine only implements mechanics represented by `Ruleset`. It does
    not claim that an unverified sequence is the official 2025 KPL sequence.
    """

    def __init__(self, ruleset: Ruleset, hero_pool: Iterable[str]):
        self.ruleset = ruleset
        self.hero_pool = tuple(dict.fromkeys(hero_pool))

    def legal_actions(self, state: DraftState) -> List[Action]:
        if state.ruleset != self.ruleset:
            raise ValueError("state was created with a different ruleset")
        if state.is_terminal:
            return []

        action_type, team = self.ruleset.sequence[state.next_slot]
        already_in_game = {action.hero_id for action in state.actions}
        blocked = set(already_in_game)

        if self.ruleset.hero_reuse_policy == "team_scoped":
            own_used = state.blue_used_across_series if team == "blue" else state.red_used_across_series
            opponent_used = state.red_used_across_series if team == "blue" else state.blue_used_across_series
            # A team cannot use its own previously used hero again. The
            # opponent's previously used hero is also absent from this team's
            # remaining ban pool under global BP.
            blocked.update(own_used if action_type == "pick" else opponent_used)

        return [
            Action(action_type=action_type, team=team, hero_id=hero)
            for hero in self.hero_pool
            if hero not in blocked
        ]

    def apply(self, state: DraftState, action: Action) -> DraftState:
        if action not in self.legal_actions(state):
            raise ValueError(f"illegal action: {action}")

        blue_used = set(state.blue_used_across_series)
        red_used = set(state.red_used_across_series)
        if action.action_type == "pick":
            (blue_used if action.team == "blue" else red_used).add(action.hero_id)

        return DraftState(
            ruleset=state.ruleset,
            actions=state.actions + (action,),
            blue_used_across_series=frozenset(blue_used),
            red_used_across_series=frozenset(red_used),
            game_number=state.game_number,
            blue_series_wins=state.blue_series_wins,
            red_series_wins=state.red_series_wins,
        )

    def initial_state(self) -> DraftState:
        return DraftState(ruleset=self.ruleset)
