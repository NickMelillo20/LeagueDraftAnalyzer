"""Train the win-prediction model and evaluate it honestly.

The two ways a project like this fools itself, and how this file avoids them:

1. Testing on the past. If test games were shuffled in with training games, the model would
   be graded on matches from the same patch and period it learned from. Here the split is
   chronological: train on the oldest games, validate on the next, test on the newest, the
   way the model will actually be used (predicting games it has not seen yet).

2. Leaking the answer into the inputs. The model's inputs are win rates built from past
   matches. If a match's own result is inside the win rates fed to the model for that same
   match, the model is partly handed the answer. So:
   - the statistics for validation and test games come from TRAIN games only, and
   - for each TRAIN game the statistics are "leave one out": that game is taken out of the
     counts before its features are computed, then put back.

Why no mirrored samples: a common trick is to add every game twice (blue/red swapped, result
flipped) so the model cannot favour a side. That forces the intercept to exactly 0, which also
throws away the real, small advantage one side has in the data. We keep the intercept so the
model can learn it.

The model that is saved for serving is refitted on ALL games (more data is better for the
actual product), but the accuracy numbers stored with it come from the chronological holdout.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import numpy as np
from sklearn.linear_model import LogisticRegression
from sqlalchemy.orm import Session

from engine.predict.artifact import ModelArtifact
from engine.predict.dataset import MatchRow, load_matches
from engine.predict.evaluate import COIN_FLIP_ACCURACY, log_loss, score_predictions
from engine.predict.features import (
    FEATURE_NAMES,
    StatsCounts,
    blue_win_rate_baseline,
    build_features,
)

DEFAULT_MIN_MATCHES = 500
# Regularization strengths to try. Smaller C = stronger pull of the weights toward zero.
C_GRID = (0.01, 0.03, 0.1, 0.3, 1.0, 3.0)

EVALUATION_NOTE = (
    "Accuracy numbers come from a chronological holdout: the model was fitted on the oldest "
    "games and scored on the newest games it never saw, with statistics built from the older "
    "games only. The saved model used for predictions is refitted on all games, so it has "
    "no separate score of its own."
)


class NotEnoughData(ValueError):
    """Raised when there are too few matches to train or evaluate anything meaningful."""


def chronological_split(
    rows: Sequence[MatchRow], *, val_frac: float, test_frac: float
) -> tuple[list[MatchRow], list[MatchRow], list[MatchRow]]:
    """(train, validation, test): oldest first. Never shuffled."""
    ordered = sorted(rows, key=lambda r: (r.game_creation, r.match_id))
    n = len(ordered)
    n_test = max(1, round(n * test_frac))
    n_val = max(1, round(n * val_frac))
    n_train = n - n_val - n_test
    if n_train < 2:
        raise NotEnoughData(f"{n} matches are too few to split into train, validation and test.")
    return ordered[:n_train], ordered[n_train : n_train + n_val], ordered[n_train + n_val :]


def train(
    session: Session,
    *,
    min_matches: int = DEFAULT_MIN_MATCHES,
    test_frac: float = 0.15,
    val_frac: float = 0.15,
) -> ModelArtifact:
    """Load all stored matches and train. A thin wrapper so the real logic needs no database."""
    return train_from_rows(
        load_matches(session), min_matches=min_matches, test_frac=test_frac, val_frac=val_frac
    )


def train_from_rows(
    rows: Sequence[MatchRow],
    *,
    min_matches: int = DEFAULT_MIN_MATCHES,
    test_frac: float = 0.15,
    val_frac: float = 0.15,
    c_grid: Sequence[float] = C_GRID,
    now: datetime | None = None,
) -> ModelArtifact:
    n = len(rows)
    if n < min_matches:
        raise NotEnoughData(
            f"Need at least {min_matches} matches to train, have {n}; keep crawling."
        )
    train_rows, val_rows, test_rows = chronological_split(
        rows, val_frac=val_frac, test_frac=test_frac
    )

    # ---- Honest evaluation: statistics from TRAIN games only ------------------------------
    train_stats = _counts_from(train_rows)
    x_train = _leave_one_out_features(train_rows, train_stats)
    y_train = _labels(train_rows)
    if len(set(y_train)) < 2:
        raise NotEnoughData("Every training game was won by the same side; cannot fit a model.")
    means, scales = _standardizer(x_train)

    x_val = _plain_features(val_rows, train_stats)
    y_val = _labels(val_rows)
    searched: dict[str, float] = {}
    best_c = c_grid[0]
    best_loss = math.inf
    for c in c_grid:
        model = _fit(x_train, y_train, c, means, scales)
        loss = log_loss(y_val, _predict(model, x_val, means, scales))
        searched[str(c)] = loss
        if loss < best_loss:
            best_c, best_loss = c, loss

    # Test games are scored exactly once, with the settings chosen on validation.
    model = _fit(x_train, y_train, best_c, means, scales)
    x_test = _plain_features(test_rows, train_stats)
    y_test = _labels(test_rows)
    p_test = _predict(model, x_test, means, scales)
    baseline_p = [0.5 + blue_win_rate_baseline(r.draft, train_stats) for r in test_rows]
    scored = score_predictions(y_test, p_test, baseline_p)

    # ---- Serving model: refit on ALL games ------------------------------------------------
    ordered = sorted(rows, key=lambda r: (r.game_creation, r.match_id))
    all_stats = _counts_from(ordered)
    x_all = _leave_one_out_features(ordered, all_stats)
    y_all = _labels(ordered)
    all_means, all_scales = _standardizer(x_all)
    serving = _fit(x_all, y_all, best_c, all_means, all_scales)

    stamp = (now or datetime.now(UTC)).astimezone(UTC)
    metadata: dict[str, Any] = {
        "trained_at": stamp.isoformat(),
        "train_matches": len(train_rows),
        "val_matches": len(val_rows),
        "test_matches": len(test_rows),
        "test_accuracy": scored["accuracy"],
        "test_accuracy_ci_low": scored["accuracy_ci_low"],
        "test_accuracy_ci_high": scored["accuracy_ci_high"],
        "baseline_accuracy": scored["baseline_accuracy"],
        "coin_flip_accuracy": COIN_FLIP_ACCURACY,
        "test_log_loss": scored["log_loss"],
        "test_brier": scored["brier"],
        "patches": _patches(ordered),
        "c_value": best_c,
        "serving_matches": len(ordered),
        "evaluation": {
            **scored,
            "validation_log_loss_by_c": searched,
            "split": {
                "train_from": train_rows[0].game_creation.isoformat(),
                "train_to": train_rows[-1].game_creation.isoformat(),
                "val_from": val_rows[0].game_creation.isoformat(),
                "val_to": val_rows[-1].game_creation.isoformat(),
                "test_from": test_rows[0].game_creation.isoformat(),
                "test_to": test_rows[-1].game_creation.isoformat(),
            },
        },
        "evaluation_note": EVALUATION_NOTE,
    }
    return ModelArtifact(
        feature_names=list(FEATURE_NAMES),
        weights=[float(w) for w in serving.coef_[0]],
        intercept=float(serving.intercept_[0]),
        means=[float(m) for m in all_means],
        scales=[float(s) for s in all_scales],
        stats=all_stats,
        metadata=metadata,
    )


# ---- Helpers -------------------------------------------------------------------------------


def _counts_from(rows: Sequence[MatchRow]) -> StatsCounts:
    stats = StatsCounts()
    for row in rows:
        stats.add_match(row.draft, row.blue_won)
    return stats


def _leave_one_out_features(rows: Sequence[MatchRow], stats: StatsCounts) -> np.ndarray:
    """Features for games that are INSIDE `stats`: each game is removed while its row is built."""
    out = []
    for row in rows:
        stats.add_match(row.draft, row.blue_won, sign=-1)
        try:
            out.append(build_features(row.draft, stats))
        finally:
            stats.add_match(row.draft, row.blue_won, sign=1)
    return np.asarray(out, dtype=float)


def _plain_features(rows: Sequence[MatchRow], stats: StatsCounts) -> np.ndarray:
    """Features for games that are NOT in `stats` (validation and test games)."""
    return np.asarray([build_features(r.draft, stats) for r in rows], dtype=float)


def _labels(rows: Sequence[MatchRow]) -> list[int]:
    return [int(r.blue_won) for r in rows]


def _standardizer(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    means = x.mean(axis=0)
    scales = x.std(axis=0)
    scales = np.where(scales > 0, scales, 1.0)  # a constant column must not divide by zero
    return means, scales


def _fit(
    x: np.ndarray, y: Sequence[int], c: float, means: np.ndarray, scales: np.ndarray
) -> LogisticRegression:
    # scikit-learn 1.10 renamed the penalty strength: alpha = 1 / C gives identical results.
    # We keep talking about C (the textbook name) everywhere else.
    model = LogisticRegression(alpha=1.0 / c, max_iter=1000)
    model.fit((x - means) / scales, np.asarray(y))
    return model


def _predict(
    model: LogisticRegression, x: np.ndarray, means: np.ndarray, scales: np.ndarray
) -> list[float]:
    return [float(p) for p in model.predict_proba((x - means) / scales)[:, 1]]


def _patches(rows: Sequence[MatchRow]) -> list[str]:
    def key(patch: str) -> tuple[int, ...]:
        return tuple(int(part) for part in patch.split(".") if part.isdigit())

    return sorted({r.patch for r in rows}, key=key)
