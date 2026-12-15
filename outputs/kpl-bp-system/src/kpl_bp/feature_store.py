from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping


@dataclass(frozen=True)
class Recommendation:
    hero_id: str
    score: float
    reasons: tuple[str, ...]


class FeatureStore:
    """Read derived CSV features and provide a transparent recommendation baseline."""

    def __init__(self):
        self.hero: dict[str, dict[str, str]] = {}
        self.team_hero: dict[tuple[str, str], dict[str, str]] = {}
        self.pairs: dict[tuple[str, str], dict[str, str]] = {}
        self.counters: dict[tuple[str, str], dict[str, str]] = {}
        self.player_hero: dict[tuple[str, str], dict[str, str]] = {}
        self.player_pairs: dict[tuple[str, str, str], dict[str, str]] = {}
        self.team_players: dict[str, dict[str, int]] = {}

    @classmethod
    def from_directory(cls, directory: str | Path, pair_directory: str | Path | None = None) -> "FeatureStore":
        store = cls()
        directory = Path(directory)
        store.hero = _read_keyed(directory / "hero_stats.csv", "hero_id")
        # The source table is role-granular. Aggregate first so that a team's
        # overall hero fit is not determined by whichever role row is read last.
        store.team_hero = _read_team_hero_aggregated(directory / "team_hero_role_stats.csv")
        store.pairs = _read_keyed(directory / "hero_pair_synergy.csv", "hero_a", "hero_b", composite=True)
        store.counters = _read_keyed(directory / "hero_counter_stats.csv", "our_hero_id", "enemy_hero_id", composite=True)
        profile_path = directory / "player_hero_profiles.csv"
        if not profile_path.exists():
            profile_path = directory / "player_hero_profiles_official.csv"
        if profile_path.exists():
            with profile_path.open("r", encoding="utf-8-sig", newline="") as handle:
                fields = set(next(csv.reader(handle), []))
            player_key = "player_id" if "player_id" in fields else "player_name"
            store.player_hero = _read_keyed(profile_path, player_key, "hero_id", composite=True)
            store.team_players = _read_team_players(profile_path)
        pair_root = Path(pair_directory) if pair_directory else directory
        pair_path = pair_root / "player_pair_synergy.csv"
        if pair_path.exists():
            store.player_pairs = _read_player_pairs(pair_path)
        return store

    def rank_picks(
        self,
        candidates: Iterable[str],
        team: str | None = None,
        current_picks: Iterable[str] = (),
        player_id: str | None = None,
    ) -> list[Recommendation]:
        current = tuple(current_picks)
        recommendations = []
        for hero in candidates:
            meta = _smoothed_rate(self.hero.get(hero), "pick_win_rate", "pick_count")
            team_fit = _rate(self.team_hero.get((team, hero)), "win_rate") if team else 0.5
            player_fit = _rate(self.player_hero.get((player_id, hero)), "proficiency_baseline") if player_id else 0.5
            synergy_values = [
                _rate(self.pairs.get(tuple(sorted((hero, picked)))), "co_pick_win_rate")
                for picked in current
                if tuple(sorted((hero, picked))) in self.pairs
            ]
            synergy = sum(synergy_values) / len(synergy_values) if synergy_values else 0.5
            score = 0.35 * meta + 0.25 * team_fit + 0.25 * player_fit + 0.15 * synergy
            recommendations.append(Recommendation(
                hero_id=hero,
                score=score,
                reasons=(
                    f"英雄历史Pick胜率={meta:.3f}",
                    f"战队适配度={team_fit:.3f}",
                    f"选手适配度={player_fit:.3f}",
                    f"当前组合协同={synergy:.3f}",
                ),
            ))
        return sorted(recommendations, key=lambda item: (-item.score, item.hero_id))


def _read_keyed(path: Path, *keys: str, composite: bool = False):
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if composite:
        return {tuple(row[key] for key in keys): row for row in rows}
    return {row[keys[0]]: row for row in rows}


def _read_team_hero_aggregated(path: Path) -> dict[tuple[str, str], dict[str, str]]:
    if not path.exists():
        return {}
    aggregates: dict[tuple[str, str], list[int]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            hero_key = "hero" if "hero" in row else "hero_id"
            key = (row["team"], row[hero_key])
            games = int(float(row.get("games", 0) or 0))
            wins = int(float(row.get("wins", 0) or 0))
            bucket = aggregates.setdefault(key, [0, 0])
            bucket[0] += games
            bucket[1] += wins
    return {
        key: {"games": str(games), "wins": str(wins), "win_rate": str(wins / games if games else 0.5)}
        for key, (games, wins) in aggregates.items()
    }


def _read_player_pairs(path: Path) -> dict[tuple[str, str, str], dict[str, str]]:
    result = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            team = row.get("team_name", "")
            left = row.get("player_a", "")
            right = row.get("player_b", "")
            if team and left and right:
                result[(team, *sorted((left, right)))] = row
    return result


def _read_team_players(path: Path) -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            team = row.get("primary_team", "")
            player = row.get("player_name", "")
            if not team or not player:
                continue
            result.setdefault(team, {})[player] = result.setdefault(team, {}).get(player, 0) + int(float(row.get("games", 0) or 0))
    return result


def _rate(row: Mapping[str, str] | None, field: str) -> float:
    if not row or row.get(field, "") in {None, ""}:
        return 0.5
    return float(row[field])


def _smoothed_rate(row: Mapping[str, str] | None, rate_field: str, count_field: str, prior: float = 5.0) -> float:
    if not row:
        return 0.5
    count = float(row.get(count_field, 0) or 0)
    rate = _rate(row, rate_field)
    return (count * rate + prior * 0.5) / (count + prior)
