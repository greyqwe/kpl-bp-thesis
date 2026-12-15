from __future__ import annotations

from dataclasses import dataclass

from .engine import RuleEngine
from .models import Action, DraftState, Team


@dataclass(frozen=True)
class SeriesState:
    """Cross-game wrapper around the configurable single-game RuleEngine."""

    engine: RuleEngine
    game_number: int = 1
    current_game: DraftState | None = None
    completed_winners: tuple[Team, ...] = ()

    @classmethod
    def initial(cls, engine: RuleEngine) -> "SeriesState":
        return cls(engine=engine, current_game=engine.initial_state())

    @property
    def game_over(self) -> bool:
        return bool(self.current_game and self.current_game.is_terminal)

    @property
    def series_over(self) -> bool:
        return self.current_game is None

    @property
    def score(self) -> dict[Team, int]:
        return {"blue": self.completed_winners.count("blue"), "red": self.completed_winners.count("red")}

    def legal_actions(self) -> list[Action]:
        if self.current_game is None:
            return []
        return self.engine.legal_actions(self.current_game)

    def apply(self, action: Action) -> "SeriesState":
        if self.current_game is None:
            raise ValueError("series is already over")
        return SeriesState(
            engine=self.engine,
            game_number=self.game_number,
            current_game=self.engine.apply(self.current_game, action),
            completed_winners=self.completed_winners,
        )

    def complete_game(self, winner: Team) -> "SeriesState":
        if self.current_game is None or not self.current_game.is_terminal:
            raise ValueError("current game is not terminal")
        if winner not in ("blue", "red"):
            raise ValueError("winner must be blue or red")
        winners = self.completed_winners + (winner,)
        target = self.engine.ruleset.win_target
        max_games = self.engine.ruleset.max_games
        finished = (target is not None and winners.count(winner) >= target) or (max_games is not None and len(winners) >= max_games)
        if finished:
            return SeriesState(engine=self.engine, game_number=self.game_number, current_game=None, completed_winners=winners)
        next_game = DraftState(
            ruleset=self.current_game.ruleset,
            blue_used_across_series=self.current_game.blue_used_across_series,
            red_used_across_series=self.current_game.red_used_across_series,
        )
        return SeriesState(
            engine=self.engine,
            game_number=self.game_number + 1,
            current_game=next_game,
            completed_winners=winners,
        )
