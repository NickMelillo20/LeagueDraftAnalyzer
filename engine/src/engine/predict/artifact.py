"""The trained win-prediction model, saved as plain JSON.

Why JSON and not pickle: a pickle file runs code when loaded, so loading a tampered model
file could run anything on your machine. This model is only a handful of numbers (a logistic
regression is `weights . features + intercept`), so JSON holds all of it and predicting needs
no machine-learning library at all.

The artifact also carries the statistics (win-rate counts) the model's inputs were built
from. Features are computed from those, so a prediction at serving time uses exactly the same
numbers the weights were fitted with.
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from engine.predict import features as feat
from engine.predict.features import Draft, StatsCounts, build_features

SCHEMA_VERSION = 1
MODEL_PATH_ENV = "LDA_MODEL_PATH"

# artifact.py -> predict -> engine (package) -> src -> engine (project folder) / models
_DEFAULT_MODEL_PATH = Path(__file__).resolve().parents[3] / "models" / "win_model.json"


def default_model_path() -> Path:
    """Where the model lives: engine/models/win_model.json unless LDA_MODEL_PATH says otherwise."""
    override = os.environ.get(MODEL_PATH_ENV)
    return Path(override) if override else _DEFAULT_MODEL_PATH


@dataclass(frozen=True)
class Contribution:
    """How much one input pushed the prediction toward blue (positive) or red (negative)."""

    feature: str
    label: str
    log_odds: float  # weight * standardized value: the feature's share of the total log-odds
    points: float  # the same push as a percentage-point change in blue's win chance
    favors: Literal["blue", "red"]


@dataclass(frozen=True)
class Prediction:
    p_blue: float
    contributions: list[Contribution]


@dataclass
class ModelArtifact:
    feature_names: list[str]
    weights: list[float]
    intercept: float
    means: list[float]
    scales: list[float]
    stats: StatsCounts
    metadata: dict[str, Any] = field(default_factory=dict)

    # ---- Predicting ----------------------------------------------------------

    def predict(self, draft: Draft) -> Prediction:
        if list(self.feature_names) != list(feat.FEATURE_NAMES):
            raise ValueError(
                "This model was trained with different inputs than the current code uses. "
                "Run `python -m engine.predict train` again."
            )
        values = build_features(draft, self.stats)
        standardized = self.standardize(values)
        parts = [w * x for w, x in zip(self.weights, standardized, strict=True)]
        z = self.intercept + sum(parts)
        p_blue = _sigmoid(z)

        contributions = [
            Contribution(
                feature=name,
                label=_label(name, index),
                log_odds=part,
                # How far blue's chance moves because of this input alone: the chance with
                # it, minus the chance if this input were neutral (its standardized value 0).
                points=(_sigmoid(z) - _sigmoid(z - part)) * 100,
                favors="blue" if part >= 0 else "red",
            )
            for index, (name, part) in enumerate(zip(self.feature_names, parts, strict=True))
        ]
        contributions.sort(key=lambda c: abs(c.log_odds), reverse=True)
        return Prediction(p_blue=p_blue, contributions=contributions)

    def standardize(self, values: Sequence[float]) -> list[float]:
        """(value - mean) / scale, with a zero scale treated as 1 so it never divides by zero."""
        return [
            (v - m) / (s if s else 1.0)
            for v, m, s in zip(values, self.means, self.scales, strict=True)
        ]

    # ---- Saving and loading ----------------------------------------------------

    def to_json(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "feature_names": list(self.feature_names),
            "weights": list(self.weights),
            "intercept": self.intercept,
            "means": list(self.means),
            "scales": list(self.scales),
            "stats": self.stats.to_json(),
            "metadata": self.metadata,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> ModelArtifact:
        if data.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(f"Unsupported model file version: {data.get('schema_version')!r}")
        return cls(
            feature_names=list(data["feature_names"]),
            weights=[float(w) for w in data["weights"]],
            intercept=float(data["intercept"]),
            means=[float(m) for m in data["means"]],
            scales=[float(s) for s in data["scales"]],
            stats=StatsCounts.from_json(data["stats"]),
            metadata=dict(data.get("metadata") or {}),
        )

    def save(self, path: Path | str | None = None) -> Path:
        """Write the model as JSON, via a temp file so a crash never leaves half a model."""
        target = Path(path) if path is not None else default_model_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(target.name + ".tmp")
        temp.write_text(json.dumps(self.to_json(), indent=1, sort_keys=True), encoding="utf-8")
        temp.replace(target)
        return target


def load_artifact(path: Path | str | None = None) -> ModelArtifact | None:
    """The saved model, or None if no model has been trained yet."""
    target = Path(path) if path is not None else default_model_path()
    if not target.exists():
        return None
    try:
        return ModelArtifact.from_json(json.loads(target.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(
            f"The model file {target} could not be read ({type(exc).__name__}). "
            "Run `python -m engine.predict train` to create a new one."
        ) from None


def _sigmoid(z: float) -> float:
    # Split by sign so very large |z| cannot overflow exp().
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def _label(name: str, index: int) -> str:
    """Human-readable name for a feature. features.FEATURE_LABELS may be a dict or a sequence."""
    labels = getattr(feat, "FEATURE_LABELS", None)
    if isinstance(labels, dict):
        return str(labels.get(name, name))
    if labels is not None:
        try:
            return str(labels[index])
        except (IndexError, TypeError):
            return name
    return name
