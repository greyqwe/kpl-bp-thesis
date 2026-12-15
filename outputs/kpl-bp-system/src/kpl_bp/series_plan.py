from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .feature_store import FeatureStore
from .lineup import LineupEvaluation, evaluate_lineup


@dataclass(frozen=True)
class SeriesPlan:
    lineups: tuple[LineupEvaluation, ...]
    score: float


def search_series_plans(
    store: FeatureStore,
    candidates: Iterable[str],
    team: str | None = None,
    games: int = 3,
    lineup_size: int = 5,
    beam_width: int = 50,
    enemy_lineups: tuple[tuple[str, ...], ...] = (),
) -> list[SeriesPlan]:
    """Search resource-aware multi-game lineup plans.

    Heroes are disjoint across planned games. This models a configurable
    team-scoped reuse policy; the official series format remains external.
    """
    pool = tuple(dict.fromkeys(candidates))
    if games < 1 or lineup_size < 1 or len(pool) < games * lineup_size:
        return []
    states: list[tuple[tuple[LineupEvaluation, ...], frozenset[str]]] = [((), frozenset())]
    for game_index in range(games):
        next_states = []
        remaining = [hero for hero in pool]
        for lineups, used in states:
            available = [hero for hero in remaining if hero not in used]
            # Keep this bounded: single-game combinations are ranked before
            # being added to the series beam.
            evaluations = _top_lineups(store, available, team, lineup_size, beam_width, enemy_lineups, game_index)
            for evaluation in evaluations:
                next_states.append((lineups + (evaluation,), used | frozenset(evaluation.heroes)))
        next_states.sort(key=lambda state: (-_series_score(state[0]), tuple(item.heroes for item in state[0])))
        states = next_states[:beam_width]
    return [SeriesPlan(lineups, _series_score(lineups)) for lineups, _ in states]


def _top_lineups(store, candidates, team, size, limit, enemy_lineups, game_index):
    if len(candidates) < size:
        return []
    # Greedy beam over combinations is sufficient for the baseline and keeps
    # the series search reproducible on a laptop.
    states = [()]
    for _ in range(size):
        expanded = {
            tuple(sorted(state + (hero,)))
            for state in states
            for hero in candidates
            if hero not in state
        }
        ranked = sorted(
            (evaluate_lineup(store, state, team, enemy_lineups[game_index] if game_index < len(enemy_lineups) else ()) for state in expanded),
            key=lambda item: (-item.score, item.heroes),
        )
        states = [item.heroes for item in ranked[:limit]]
    return sorted(
        (evaluate_lineup(store, state, team, enemy_lineups[game_index] if game_index < len(enemy_lineups) else ()) for state in states),
        key=lambda item: (-item.score, item.heroes),
    )[:limit]


def _series_score(lineups: tuple[LineupEvaluation, ...]) -> float:
    return sum(item.score for item in lineups) / len(lineups) if lineups else 0.0
