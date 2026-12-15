from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from typing import Iterable

from .feature_store import FeatureStore


@dataclass(frozen=True)
class BanRecommendation:
    hero_id: str
    score: float
    reasons: tuple[str, ...]


def rank_bans(
    store: FeatureStore,
    candidates: Iterable[str],
    opponent_team: str | None = None,
    opponent_picks: Iterable[str] = (),
    our_picks: Iterable[str] = (),
) -> list[BanRecommendation]:
    """Rank bans with transparent, historical features.

    This is a baseline value model. It does not replace legal-action filtering
    by RuleEngine or claim that historical correlation proves causation.
    """
    opponent_picks = tuple(dict.fromkeys(opponent_picks))
    our_picks = tuple(dict.fromkeys(our_picks))
    results = []
    for hero in dict.fromkeys(candidates):
        meta = _meta(store, hero)
        opponent_fit = _team_fit(store, opponent_team, hero)
        disruption = _disruption(store, hero, opponent_picks)
        counter_risk = _counter_risk(store, hero, our_picks)
        score = 0.30 * opponent_fit + 0.25 * meta + 0.25 * disruption + 0.20 * counter_risk
        results.append(BanRecommendation(
            hero,
            score,
            (
                f"对手战队适配度={opponent_fit:.3f}",
                f"英雄历史强度={meta:.3f}",
                f"拆解对手组合价值={disruption:.3f}",
                f"对我方克制风险={counter_risk:.3f}",
            ),
        ))
    return sorted(results, key=lambda item: (-item.score, item.hero_id))


def _meta(store: FeatureStore, hero: str) -> float:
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


def _disruption(store: FeatureStore, hero: str, opponent_picks: tuple[str, ...]) -> float:
    values = []
    for picked in opponent_picks:
        row = store.pairs.get(tuple(sorted((hero, picked))))
        values.append(_smoothed(row, "co_pick_win_rate", "co_pick_count"))
    return sum(values) / len(values) if values else 0.5


def _counter_risk(store: FeatureStore, hero: str, our_picks: tuple[str, ...]) -> float:
    values = []
    for our_hero in our_picks:
        row = store.counters.get((hero, our_hero))
        values.append(_smoothed(row, "our_win_rate", "encounter_count"))
    return sum(values) / len(values) if values else 0.5


def _smoothed(row: dict[str, str] | None, rate_field: str, count_field: str) -> float:
    if not row:
        return 0.5
    count = float(row.get(count_field, 0) or 0)
    rate = float(row.get(rate_field, 0.5) or 0.5)
    return (count * rate + 5 * 0.5) / (count + 5)
