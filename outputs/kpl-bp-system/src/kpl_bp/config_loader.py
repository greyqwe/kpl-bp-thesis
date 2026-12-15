"""Load a verified or explicitly marked BP rules configuration."""

from __future__ import annotations

import json
from pathlib import Path

from .models import Ruleset


def load_ruleset(path: str | Path, mode: str = "global_bp", format_key: str = "playoffs") -> Ruleset:
    if mode != "global_bp":
        raise ValueError("仅支持常规全局BP")
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    action_data = data.get("action_sequence", {})
    process_steps = action_data.get("process_steps", [])
    if process_steps:
        sequence_data = [
            action
            for process_step in process_steps
            for action in process_step.get("actions", [])
            if action.get("action") in {"ban", "pick"}
        ]
    else:
        sequence_data = action_data.get("single_game_sequence", [])
    if not sequence_data:
        raise ValueError("规则配置没有可执行的单局 BP 顺序")
    sequence = tuple((item["action"], item["team"]) for item in sequence_data)
    global_bp = data.get("global_bp", {})
    policy = "team_scoped" if global_bp.get("hero_reuse_policy") == "team_scoped_across_series" else "unconfirmed"
    format_data = data.get("regular_season", {}) if format_key == "regular_season" else data.get("position_matches", {})
    return Ruleset(
        ruleset_id=data["ruleset_id"],
        mode=mode,
        sequence=sequence,
        hero_reuse_policy=policy,
        max_games=format_data.get("win_target"),
        win_target=format_data.get("win_target"),
    )
