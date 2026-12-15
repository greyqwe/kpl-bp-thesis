from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence


@dataclass(frozen=True)
class CandidateScore:
    hero_id: str
    score: float
    reasons: tuple[str, ...]


def rank_picks(
    candidates: Sequence[str],
    hero_win_rates: Mapping[str, float],
    player_hero_fit: Mapping[str, float],
    synergy: Mapping[str, float] | None = None,
    counter: Mapping[str, float] | None = None,
) -> list[CandidateScore]:
    """Transparent baseline recommender; weights are deliberately explicit."""
    synergy = synergy or {}
    counter = counter or {}
    results = []
    for hero in candidates:
        meta = hero_win_rates.get(hero, 0.5)
        fit = player_hero_fit.get(hero, 0.5)
        syn = synergy.get(hero, 0.5)
        cnt = counter.get(hero, 0.5)
        score = 0.30 * meta + 0.35 * fit + 0.20 * syn + 0.15 * cnt
        reasons = (
            f"版本/历史强度={meta:.3f}",
            f"选手适配度={fit:.3f}",
            f"阵容协同={syn:.3f}",
            f"克制价值={cnt:.3f}",
        )
        results.append(CandidateScore(hero, score, reasons))
    return sorted(results, key=lambda item: (-item.score, item.hero_id))
