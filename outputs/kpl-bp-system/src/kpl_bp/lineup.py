from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import Iterable

from .feature_store import FeatureStore


@dataclass(frozen=True)
class LineupEvaluation:
    heroes: tuple[str, ...]
    score: float
    meta_score: float
    team_fit: float
    synergy: float
    counter_advantage: float = 0.5
    player_proficiency: float = 0.5
    player_synergy: float = 0.5


def evaluate_lineup(
    store: FeatureStore,
    heroes: Iterable[str],
    team: str | None = None,
    enemy_heroes: Iterable[str] = (),
    players: Iterable[str] = (),
) -> LineupEvaluation:
    lineup = tuple(dict.fromkeys(heroes))
    if not lineup:
        return LineupEvaluation((), 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5)

    meta_values = [_hero_meta(store, hero) for hero in lineup]
    team_values = [
        _team_fit(store, team, hero) if team else 0.5
        for hero in lineup
    ]
    pair_values = [
        _pair_fit(store, left, right)
        for left, right in combinations(lineup, 2)
    ]
    meta = sum(meta_values) / len(meta_values)
    team_fit = sum(team_values) / len(team_values)
    synergy = sum(pair_values) / len(pair_values) if pair_values else 0.5
    enemy = tuple(dict.fromkeys(enemy_heroes))
    counter = _counter_advantage(store, lineup, enemy)
    player_tuple = tuple(players)
    proficiency = _player_proficiency(store, player_tuple, lineup)
    player_synergy = _player_synergy(store, team, player_tuple)
    if enemy:
        score = (0.30 * meta + 0.20 * synergy + 0.20 * counter +
                 0.15 * proficiency + 0.10 * player_synergy + 0.05 * team_fit) if player_tuple else (0.30 * meta + 0.30 * team_fit + 0.20 * synergy + 0.20 * counter)
    else:
        score = (0.30 * meta + 0.20 * synergy + 0.15 * counter +
                 0.15 * proficiency + 0.10 * player_synergy + 0.10 * team_fit) if player_tuple else (0.40 * meta + 0.35 * team_fit + 0.25 * synergy)
    return LineupEvaluation(lineup, score, meta, team_fit, synergy, counter, proficiency, player_synergy)


def search_lineups(
    store: FeatureStore,
    candidates: Iterable[str],
    team: str | None = None,
    size: int = 5,
    locked: Iterable[str] = (),
    beam_width: int = 100,
    enemy_heroes: Iterable[str] = (),
) -> list[LineupEvaluation]:
    """Beam-search high-scoring lineups; rules and role constraints are external."""
    pool = tuple(dict.fromkeys(candidates))
    locked_tuple = tuple(dict.fromkeys(locked))
    if len(locked_tuple) > size or any(hero not in pool for hero in locked_tuple):
        return []

    states = [locked_tuple]
    while states and len(states[0]) < size:
        expanded = {
            tuple(sorted(state + (hero,)))
            for state in states
            for hero in pool
            if hero not in state
        }
        ranked = sorted(
            (evaluate_lineup(store, state, team, enemy_heroes) for state in expanded),
            key=lambda item: (-item.score, item.heroes),
        )
        states = [item.heroes for item in ranked[:beam_width]]
    return sorted(
        (evaluate_lineup(store, state, team, enemy_heroes) for state in states),
        key=lambda item: (-item.score, item.heroes),
    )


def _hero_meta(store: FeatureStore, hero: str) -> float:
    row = store.hero.get(hero)
    if not row:
        return 0.5
    count = float(row.get("pick_count", 0) or 0)
    rate = float(row.get("pick_win_rate", 0.5) or 0.5)
    return (count * rate + 5 * 0.5) / (count + 5)


def _team_fit(store: FeatureStore, team: str | None, hero: str) -> float:
    if not team:
        return 0.5
    row = store.team_hero.get((team, hero))
    return float(row.get("win_rate", 0.5)) if row else 0.5


def _pair_fit(store: FeatureStore, left: str, right: str) -> float:
    row = store.pairs.get(tuple(sorted((left, right))))
    if not row:
        return 0.5
    count = float(row.get("co_pick_count", 0) or 0)
    rate = float(row.get("co_pick_win_rate", 0.5) or 0.5)
    return (count * rate + 5 * 0.5) / (count + 5)


def _counter_advantage(store: FeatureStore, ours: tuple[str, ...], enemies: tuple[str, ...]) -> float:
    values = []
    for our_hero in ours:
        for enemy_hero in enemies:
            row = store.counters.get((our_hero, enemy_hero))
            if not row:
                values.append(0.5)
                continue
            count = float(row.get("encounter_count", 0) or 0)
            rate = float(row.get("our_win_rate", 0.5) or 0.5)
            values.append((count * rate + 5 * 0.5) / (count + 5))
    return sum(values) / len(values) if values else 0.5


def _player_proficiency(store: FeatureStore, players: tuple[str, ...], heroes: tuple[str, ...]) -> float:
    values = []
    for player, hero in zip(players, heroes):
        row = store.player_hero.get((player, hero))
        if not row:
            values.append(0.5)
            continue
        games = float(row.get("games", 0) or 0)
        rate = float(row.get("raw_win_rate", 0.5) or 0.5)
        values.append((games * rate + 5 * 0.5) / (games + 5))
    return sum(values) / len(values) if values else 0.5


def _player_synergy(store: FeatureStore, team: str | None, players: tuple[str, ...]) -> float:
    if not team or len(players) < 2:
        return 0.5
    values = []
    for left, right in combinations(players, 2):
        row = store.player_pairs.get((team, *sorted((left, right))))
        if row:
            values.append(float(row.get("synergy_score", 50) or 50) / 100)
    return sum(values) / len(values) if values else 0.5
