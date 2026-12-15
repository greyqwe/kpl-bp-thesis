"""Transparent strategic context for KPL BO-N BP recommendations.

This layer deliberately sits above the rule engine and below the UI/MCTS
adapter.  It does not invent actions or bypass legality; it explains why a
legal action is valuable in the current series context.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Literal, Mapping, Sequence

Team = Literal["blue", "red"]
ActionType = Literal["ban", "pick"]


@dataclass(frozen=True)
class StrategyWeights:
    version_priority: float = 0.20
    player_proficiency: float = 0.18
    team_synergy: float = 0.16
    counter_value: float = 0.16
    opponent_threat: float = 0.12
    win_condition_fit: float = 0.10
    flexibility: float = 0.08

    def as_dict(self) -> dict[str, float]:
        return {
            "version_priority": self.version_priority,
            "player_proficiency": self.player_proficiency,
            "team_synergy": self.team_synergy,
            "counter_value": self.counter_value,
            "opponent_threat": self.opponent_threat,
            "win_condition_fit": self.win_condition_fit,
            "flexibility": self.flexibility,
        }


@dataclass(frozen=True)
class BPStrategyContext:
    """Series-aware inputs used for recommendation explanations.

    Scores are normalized to 0..100.  The context is intentionally optional:
    missing scouting data falls back to neutral scores rather than blocking a
    legal recommendation.
    """

    bo: int = 5
    game_number: int = 1
    action_step: int = 1
    acting_team: Team = "blue"
    action_type: ActionType = "pick"
    side_first_pick: Team = "blue"
    own_picks: tuple[str, ...] = ()
    enemy_picks: tuple[str, ...] = ()
    own_used_across_series: frozenset[str] = frozenset()
    enemy_used_across_series: frozenset[str] = frozenset()
    win_condition: str = "未设定"
    version_priority: Mapping[str, float] = field(default_factory=dict)
    player_proficiency: Mapping[str, float] = field(default_factory=dict)
    team_synergy: Mapping[str, float] = field(default_factory=dict)
    counter_value: Mapping[str, float] = field(default_factory=dict)
    opponent_threat: Mapping[str, float] = field(default_factory=dict)
    win_condition_fit: Mapping[str, float] = field(default_factory=dict)
    flexibility: Mapping[str, float] = field(default_factory=dict)
    weights: StrategyWeights = field(default_factory=StrategyWeights)

    @property
    def is_late_series(self) -> bool:
        return self.game_number >= max(2, self.bo - 1)

    @property
    def phase_hint(self) -> str:
        if self.action_type == "ban":
            return "针对性禁用"
        if self.action_step <= 8:
            return "第一轮选人：保留摇摆位与体系信息"
        return "第二轮选人：完成阵容闭环与最后 counter"


def _value(values: Mapping[str, float], hero: str, default: float = 50.0) -> float:
    value = values.get(hero, default)
    return max(0.0, min(100.0, float(value)))


def _score(hero: str, context: BPStrategyContext) -> dict[str, float]:
    return {
        "version_priority": _value(context.version_priority, hero),
        "player_proficiency": _value(context.player_proficiency, hero),
        "team_synergy": _value(context.team_synergy, hero),
        "counter_value": _value(context.counter_value, hero),
        "opponent_threat": _value(context.opponent_threat, hero),
        "win_condition_fit": _value(context.win_condition_fit, hero),
        "flexibility": _value(context.flexibility, hero),
    }


def _reason(action_type: ActionType, scores: Mapping[str, float], context: BPStrategyContext) -> tuple[str, ...]:
    labels = {
        "version_priority": "版本优先级",
        "player_proficiency": "选手熟练度",
        "team_synergy": "队伍协同",
        "counter_value": "阵容克制",
        "opponent_threat": "对手威胁",
        "win_condition_fit": "胜利条件",
        "flexibility": "摇摆价值",
    }
    strongest = sorted(scores, key=scores.get, reverse=True)[:3]
    reasons = [f"{labels[key]} {scores[key]:.1f}" for key in strongest]
    if action_type == "ban":
        reasons.insert(0, "禁用建议：优先处理对手高威胁或体系核心")
    else:
        reasons.insert(0, f"选人建议：{context.phase_hint}")
    if context.is_late_series:
        reasons.append(f"BO{context.bo} 第{context.game_number}局：考虑系列赛资源消耗")
    if context.win_condition != "未设定":
        reasons.append(f"胜利条件：{context.win_condition}")
    return tuple(reasons)


def rank_strategic_candidates(
    candidates: Iterable[str],
    context: BPStrategyContext,
    *,
    limit: int = 10,
) -> list[dict]:
    """Rank candidates using explainable strategic factors.

    Legality must be enforced by :class:`RuleEngine` before this function is
    called. The function only ranks the supplied candidates.
    """

    weights = context.weights.as_dict()
    rows = []
    for hero in dict.fromkeys(candidates):
        scores = _score(hero, context)
        total = sum(scores[name] * weights[name] for name in weights)
        rows.append({
            "hero": hero,
            "score": round(total, 4),
            "components": scores,
            "reasons": _reason(context.action_type, scores, context),
            "context": {
                "bo": context.bo,
                "game_number": context.game_number,
                "action_step": context.action_step,
                "acting_team": context.acting_team,
                "action_type": context.action_type,
                "phase_hint": context.phase_hint,
            },
        })
    rows.sort(key=lambda row: (-row["score"], row["hero"]))
    return rows[:limit]

