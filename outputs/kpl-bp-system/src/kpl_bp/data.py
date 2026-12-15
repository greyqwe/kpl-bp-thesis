from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List


@dataclass(frozen=True)
class PlayerGameRecord:
    game_id: str
    team: str
    player_id: str
    hero_id: str
    role: str
    won: bool
    kills: float
    deaths: float
    assists: float
    kill_participation: float | None = None
    damage_share: float | None = None
    gold_share: float | None = None


def _number(value: str, field: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid {field}: {value!r}") from exc


def load_player_game_csv(path: str | Path) -> List[PlayerGameRecord]:
    """Load a validated player-game CSV without silently filling missing data."""
    required = {
        "game_id", "team", "player_id", "hero_id", "role", "won",
        "kills", "deaths", "assists",
    }
    records: List[PlayerGameRecord] = []
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            missing = sorted(required - set(reader.fieldnames or []))
            raise ValueError(f"missing required columns: {missing}")
        for row_number, row in enumerate(reader, start=2):
            try:
                records.append(
                    PlayerGameRecord(
                        game_id=row["game_id"],
                        team=row["team"],
                        player_id=row["player_id"],
                        hero_id=row["hero_id"],
                        role=row["role"],
                        won=row["won"].strip().lower() in {"1", "true", "yes", "win"},
                        kills=_number(row["kills"], "kills"),
                        deaths=_number(row["deaths"], "deaths"),
                        assists=_number(row["assists"], "assists"),
                        kill_participation=_optional_number(row.get("kill_participation")),
                        damage_share=_optional_number(row.get("damage_share")),
                        gold_share=_optional_number(row.get("gold_share")),
                    )
                )
            except KeyError as exc:
                raise ValueError(f"row {row_number}: missing column {exc}") from exc
    return records


def _optional_number(value: str | None) -> float | None:
    if value is None or value.strip() == "":
        return None
    return _number(value, "optional metric")
