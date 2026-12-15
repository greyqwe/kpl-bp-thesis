from __future__ import annotations

import json
import math
from dataclasses import dataclass
from itertools import combinations
from typing import Iterable

from .feature_store import FeatureStore


@dataclass(frozen=True)
class GameSample:
    blue_heroes: tuple[str, ...]
    red_heroes: tuple[str, ...]
    blue_won: int


class LogisticWinModel:
    """Small dependency-free logistic model for reproducible baseline ML."""

    feature_names = ("bias", "meta_diff", "synergy_diff", "counter_diff")

    def __init__(self, weights: Iterable[float] | None = None):
        self.weights = list(weights or [0.0] * len(self.feature_names))

    def fit(self, features: list[list[float]], labels: list[int], epochs: int = 300, learning_rate: float = 0.05) -> None:
        if not features or len(features) != len(labels):
            raise ValueError("features and labels must be non-empty and aligned")
        for _ in range(epochs):
            gradients = [0.0] * len(self.weights)
            for vector, label in zip(features, labels):
                error = self.predict_vector(vector) - label
                for index, value in enumerate(vector):
                    gradients[index] += error * value / len(features)
            for index in range(len(self.weights)):
                self.weights[index] -= learning_rate * gradients[index]

    def predict_vector(self, vector: list[float]) -> float:
        value = sum(weight * feature for weight, feature in zip(self.weights, vector))
        value = max(-30.0, min(30.0, value))
        return 1.0 / (1.0 + math.exp(-value))

    def predict_sample(self, store: FeatureStore, sample: GameSample) -> float:
        return self.predict_vector(extract_features(store, sample.blue_heroes, sample.red_heroes))

    def to_json(self) -> str:
        return json.dumps({"feature_names": self.feature_names, "weights": self.weights}, ensure_ascii=False, indent=2)


def extract_features(store: FeatureStore, blue: Iterable[str], red: Iterable[str]) -> list[float]:
    blue = tuple(dict.fromkeys(blue))
    red = tuple(dict.fromkeys(red))
    return [
        1.0,
        _average_meta(store, blue) - _average_meta(store, red),
        _average_synergy(store, blue) - _average_synergy(store, red),
        _average_counter(store, blue, red) - _average_counter(store, red, blue),
    ]


def _average_meta(store: FeatureStore, heroes: tuple[str, ...]) -> float:
    values = []
    for hero in heroes:
        row = store.hero.get(hero)
        if not row:
            values.append(0.5)
            continue
        count = float(row.get("pick_count", 0) or 0)
        rate = float(row.get("pick_win_rate", 0.5) or 0.5)
        values.append((count * rate + 5 * 0.5) / (count + 5))
    return sum(values) / len(values) if values else 0.5


def _average_synergy(store: FeatureStore, heroes: tuple[str, ...]) -> float:
    values = []
    for left, right in combinations(heroes, 2):
        row = store.pairs.get(tuple(sorted((left, right))))
        if not row:
            values.append(0.5)
            continue
        count = float(row.get("co_pick_count", 0) or 0)
        rate = float(row.get("co_pick_win_rate", 0.5) or 0.5)
        values.append((count * rate + 5 * 0.5) / (count + 5))
    return sum(values) / len(values) if values else 0.5


def _average_counter(store: FeatureStore, ours: tuple[str, ...], enemies: tuple[str, ...]) -> float:
    values = []
    for our in ours:
        for enemy in enemies:
            row = store.counters.get((our, enemy))
            if not row:
                values.append(0.5)
                continue
            count = float(row.get("encounter_count", 0) or 0)
            rate = float(row.get("our_win_rate", 0.5) or 0.5)
            values.append((count * rate + 5 * 0.5) / (count + 5))
    return sum(values) / len(values) if values else 0.5
