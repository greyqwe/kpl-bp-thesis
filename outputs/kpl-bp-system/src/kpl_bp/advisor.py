from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from .ban import BanRecommendation, rank_bans
from .engine import RuleEngine
from .feature_store import FeatureStore, Recommendation
from .models import Action, DraftState, Team


@dataclass(frozen=True)
class LegalRecommendation:
    action_type: str
    team: Team
    hero_id: str
    score: float
    reasons: tuple[str, ...]


def recommend_legal_actions(
    engine: RuleEngine,
    state: DraftState,
    store: FeatureStore,
    team_names: Mapping[Team, str] | None = None,
) -> list[LegalRecommendation]:
    """Filter through RuleEngine first, then rank only legal actions."""
    legal = engine.legal_actions(state)
    if not legal:
        return []
    team_names = team_names or {"blue": "blue", "red": "red"}
    action_type, acting_team = engine.ruleset.sequence[state.next_slot]
    enemy_team: Team = "red" if acting_team == "blue" else "blue"
    current_picks = tuple(action.hero_id for action in state.actions if action.action_type == "pick")
    enemy_picks = tuple(
        action.hero_id for action in state.actions
        if action.action_type == "pick" and action.team == enemy_team
    )
    our_picks = tuple(
        action.hero_id for action in state.actions
        if action.action_type == "pick" and action.team == acting_team
    )
    candidates = [action.hero_id for action in legal]
    if action_type == "pick":
        ranked = store.rank_picks(
            candidates,
            team=team_names.get(acting_team),
            current_picks=our_picks,
        )
        return [_to_pick(item, acting_team) for item in ranked]

    ranked_bans = rank_bans(
        store,
        candidates,
        opponent_team=team_names.get(enemy_team),
        opponent_picks=enemy_picks,
        our_picks=our_picks,
    )
    return [_to_ban(item, acting_team) for item in ranked_bans]


def _to_pick(item: Recommendation, team: Team) -> LegalRecommendation:
    return LegalRecommendation("pick", team, item.hero_id, item.score, item.reasons)


def _to_ban(item: BanRecommendation, team: Team) -> LegalRecommendation:
    return LegalRecommendation("ban", team, item.hero_id, item.score, item.reasons)
