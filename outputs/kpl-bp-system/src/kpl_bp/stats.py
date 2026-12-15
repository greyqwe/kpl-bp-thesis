from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Mapping

from .data import PlayerGameRecord


@dataclass(frozen=True)
class HeroStat:
    hero_id: str
    games: int
    wins: int
    win_rate: float
    pick_rate: float


@dataclass(frozen=True)
class PlayerHeroStat:
    player_id: str
    hero_id: str
    games: int
    wins: int
    win_rate: float
    kda: float
    kill_participation: float | None
    damage_share: float | None
    gold_share: float | None


def hero_stats(records: Iterable[PlayerGameRecord]) -> list[HeroStat]:
    rows = list(records)
    by_hero: dict[str, list[PlayerGameRecord]] = defaultdict(list)
    for row in rows:
        by_hero[row.hero_id].append(row)
    total_games = len({row.game_id for row in rows}) or 1
    result = []
    for hero_id, group in by_hero.items():
        games = len(group)
        wins = sum(row.won for row in group)
        result.append(HeroStat(hero_id, games, wins, wins / games, games / total_games))
    return sorted(result, key=lambda item: (-item.win_rate, -item.games, item.hero_id))


def player_hero_stats(records: Iterable[PlayerGameRecord]) -> list[PlayerHeroStat]:
    groups: dict[tuple[str, str], list[PlayerGameRecord]] = defaultdict(list)
    for row in records:
        groups[(row.player_id, row.hero_id)].append(row)
    result = []
    for (player_id, hero_id), group in groups.items():
        games = len(group)
        wins = sum(row.won for row in group)
        deaths = sum(row.deaths for row in group)
        kda = (sum(row.kills for row in group) + sum(row.assists for row in group)) / max(deaths, 1.0)
        result.append(
            PlayerHeroStat(
                player_id=player_id,
                hero_id=hero_id,
                games=games,
                wins=wins,
                win_rate=wins / games,
                kda=kda,
                kill_participation=_mean(row.kill_participation for row in group),
                damage_share=_mean(row.damage_share for row in group),
                gold_share=_mean(row.gold_share for row in group),
            )
        )
    return sorted(result, key=lambda item: (-item.win_rate, -item.games, item.player_id, item.hero_id))


def _mean(values: Iterable[float | None]) -> float | None:
    available = [value for value in values if value is not None]
    return sum(available) / len(available) if available else None
