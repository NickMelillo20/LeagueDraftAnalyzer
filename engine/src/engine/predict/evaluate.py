"""Honest model evaluation. Pure functions: numbers in, numbers or text out.

The point of this module is to make it hard to fool ourselves. A single accuracy figure
from a few hundred games is mostly noise, so every accuracy comes with a 95% interval
and is judged against two baselines: a coin flip, and "the team with the higher average
smoothed champion win rate wins". The verdict text only claims what the interval supports.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

TARGET_ACCURACY = 0.60
COIN_FLIP_ACCURACY = 0.5
_EPS = 1e-15


def accuracy(y_true: Sequence[int], p_blue: Sequence[float]) -> float:
    """Share of games where the side predicted at >= 50% actually won."""
    _check_lengths(y_true, p_blue)
    if not y_true:
        raise ValueError("cannot score an empty set of games")
    hits = sum(1 for y, p in zip(y_true, p_blue, strict=True) if (p >= 0.5) == bool(y))
    return hits / len(y_true)


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a proportion.

    Better than the textbook +/- formula for small samples and for rates near 0 or 1.
    """
    if n <= 0:
        raise ValueError("n must be positive")
    if not 0 <= successes <= n:
        raise ValueError(f"successes must be between 0 and n ({n}), got {successes}")
    phat = successes / n
    denom = 1 + z * z / n
    centre = (phat + z * z / (2 * n)) / denom
    margin = z * math.sqrt(phat * (1 - phat) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - margin), min(1.0, centre + margin)


def log_loss(y_true: Sequence[int], p_blue: Sequence[float]) -> float:
    """Average negative log-likelihood. Lower is better; always guessing 50% scores ln 2 = 0.693."""
    _check_lengths(y_true, p_blue)
    if not y_true:
        raise ValueError("cannot score an empty set of games")
    total = 0.0
    for y, p in zip(y_true, p_blue, strict=True):
        p = min(max(p, _EPS), 1 - _EPS)
        total += -math.log(p) if y else -math.log(1 - p)
    return total / len(y_true)


def brier_score(y_true: Sequence[int], p_blue: Sequence[float]) -> float:
    """Mean squared error of the probabilities. Lower is better; always guessing 50% scores 0.25."""
    _check_lengths(y_true, p_blue)
    if not y_true:
        raise ValueError("cannot score an empty set of games")
    return sum((p - y) ** 2 for y, p in zip(y_true, p_blue, strict=True)) / len(y_true)


def calibration_table(
    y_true: Sequence[int], p_blue: Sequence[float], bins: int = 10
) -> list[dict[str, float | int]]:
    """Predicted vs. observed blue win rate per probability bin.

    A well-calibrated model that says "60%" should see blue win about 60% of those games.
    Empty bins are left out.
    """
    _check_lengths(y_true, p_blue)
    if bins < 1:
        raise ValueError("bins must be >= 1")
    grouped: list[list[tuple[int, float]]] = [[] for _ in range(bins)]
    for y, p in zip(y_true, p_blue, strict=True):
        index = min(int(p * bins), bins - 1)
        grouped[max(index, 0)].append((int(y), p))
    table: list[dict[str, float | int]] = []
    for index, rows in enumerate(grouped):
        if not rows:
            continue
        table.append(
            {
                "bin_low": index / bins,
                "bin_high": (index + 1) / bins,
                "count": len(rows),
                "mean_predicted": sum(p for _, p in rows) / len(rows),
                "observed_rate": sum(y for y, _ in rows) / len(rows),
            }
        )
    return table


def score_predictions(
    y_true: Sequence[int],
    p_blue: Sequence[float],
    baseline_p_blue: Sequence[float],
) -> dict[str, Any]:
    """All headline numbers for one held-out set, in the shape stored in the model metadata."""
    n = len(y_true)
    hits = round(accuracy(y_true, p_blue) * n)
    low, high = wilson_interval(hits, n)
    return {
        "n": n,
        "accuracy": hits / n,
        "accuracy_ci_low": low,
        "accuracy_ci_high": high,
        "baseline_accuracy": accuracy(y_true, baseline_p_blue),
        "coin_flip_accuracy": COIN_FLIP_ACCURACY,
        "log_loss": log_loss(y_true, p_blue),
        "brier": brier_score(y_true, p_blue),
        "calibration": calibration_table(y_true, p_blue),
    }


def verdict_lines(metadata: dict[str, Any]) -> list[str]:
    """Plain-language conclusions that only claim what the confidence interval supports."""
    n = int(metadata["test_matches"])
    acc = float(metadata["test_accuracy"])
    low = float(metadata["test_accuracy_ci_low"])
    high = float(metadata["test_accuracy_ci_high"])
    baseline = float(metadata["baseline_accuracy"])
    coin = float(metadata.get("coin_flip_accuracy", COIN_FLIP_ACCURACY))
    lines: list[str] = []

    if n <= 0:
        return ["There are no held-out games, so nothing can be said about accuracy."]

    if low <= coin <= high:
        lines.append(
            f"Only {n} held-out games: the 95% range ({_pct(low)} to {_pct(high)}) includes 50%, "
            "so this result cannot be told apart from guessing. More matches are needed."
        )
    elif low > coin:
        lines.append(
            f"Beats a coin flip: even the low end of the range ({_pct(low)}) is above 50%."
        )
    else:
        lines.append(
            f"Worse than a coin flip: even the high end of the range ({_pct(high)}) is below 50%."
        )

    if low > max(baseline, coin):
        lines.append(
            f"Beats the 'better champions win' baseline ({_pct(baseline)}) "
            "beyond the margin of error."
        )
    elif acc > baseline:
        lines.append(
            f"Ahead of the 'better champions win' baseline ({_pct(baseline)}) on paper, but the "
            "gap is within the margin of error, so it is not proven."
        )
    else:
        lines.append(
            f"Does not beat the 'better champions win' baseline ({_pct(baseline)}): the extra "
            "model adds nothing yet."
        )

    if low >= TARGET_ACCURACY:
        lines.append(f"The 60% target is supported: the low end of the range is {_pct(low)}.")
    elif acc >= TARGET_ACCURACY:
        lines.append(
            f"Reaches {_pct(acc)}, but the range ({_pct(low)} to {_pct(high)}) still includes "
            "values below 60%, so the target is not established."
        )
    else:
        gap = (TARGET_ACCURACY - acc) * 100
        lines.append(f"The 60% target is not reached: {gap:.1f} points short ({_pct(acc)}).")
    return lines


def format_evaluation(metadata: dict[str, Any]) -> str:
    """Terminal-friendly report from the metadata stored in the model artifact."""
    out: list[str] = ["=== Win prediction: evaluation on held-out games ==="]
    out.append(
        f"Trained {metadata.get('trained_at', 'unknown')} on {metadata['train_matches']} games "
        f"(validation {metadata['val_matches']}, test {metadata['test_matches']}, "
        f"serving model fitted on {metadata['serving_matches']})."
    )
    patches = metadata.get("patches") or []
    if patches:
        out.append(f"Patches: {', '.join(patches)}")
    out.append(
        "The test games are the newest ones; the model never saw them, and the statistics used "
        "as inputs were built from older games only."
    )
    out.append("")
    out.append(
        f"Accuracy on test games: {_pct(metadata['test_accuracy'])} "
        f"(95% range {_pct(metadata['test_accuracy_ci_low'])} to "
        f"{_pct(metadata['test_accuracy_ci_high'])})"
    )
    out.append(f"  coin flip:                      {_pct(metadata['coin_flip_accuracy'])}")
    out.append(f"  better-champions-win baseline:  {_pct(metadata['baseline_accuracy'])}")
    out.append(
        f"Log loss {metadata['test_log_loss']:.3f} (guessing 50%: 0.693), "
        f"Brier {metadata['test_brier']:.3f} (guessing 50%: 0.250)"
    )
    out.append("")
    out.extend(verdict_lines(metadata))

    evaluation = metadata.get("evaluation") or {}
    calibration = evaluation.get("calibration") or []
    if calibration:
        out.append("")
        out.append("Calibration (does '60%' really win 60% of the time?):")
        out.append("  predicted blue win chance   games   predicted   observed")
        for row in calibration:
            out.append(
                f"  {_pct(row['bin_low']):>6} to {_pct(row['bin_high']):<6}"
                f"        {row['count']:>6}   {_pct(row['mean_predicted']):>8}   "
                f"{_pct(row['observed_rate']):>8}"
            )
    note = metadata.get("evaluation_note")
    if note:
        out.append("")
        out.append(f"Note: {note}")
    return "\n".join(out)


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def _check_lengths(y_true: Sequence[Any], p: Sequence[Any]) -> None:
    if len(y_true) != len(p):
        raise ValueError(f"length mismatch: {len(y_true)} outcomes vs {len(p)} predictions")
