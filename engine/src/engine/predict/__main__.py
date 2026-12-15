"""Command line for the win-prediction model.

    uv run python -m engine.predict train [--min-matches N]
    uv run python -m engine.predict report

Neither command needs a Riot API key. `train` reads the stored matches from the database.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from sqlalchemy.exc import OperationalError

from engine.db.session import get_session_factory
from engine.predict.artifact import default_model_path, load_artifact
from engine.predict.evaluate import format_evaluation
from engine.predict.train import DEFAULT_MIN_MATCHES, NotEnoughData, train


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m engine.predict", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    train_parser = commands.add_parser("train", help="train on stored matches and save the model")
    train_parser.add_argument(
        "--min-matches",
        type=int,
        default=DEFAULT_MIN_MATCHES,
        help=f"refuse to train with fewer matches than this (default {DEFAULT_MIN_MATCHES})",
    )
    commands.add_parser("report", help="show the saved model's evaluation")
    args = parser.parse_args(argv)

    if args.command == "train":
        return _train(args.min_matches)
    return _report()


def _train(min_matches: int) -> int:
    try:
        with get_session_factory()() as session:
            artifact = train(session, min_matches=min_matches)
    except NotEnoughData as exc:
        print(f"Not training: {exc}")
        return 1
    except OperationalError:
        print("Could not reach the database. Is it running? Start it with start.cmd.")
        return 1
    path = artifact.save()
    print(format_evaluation(artifact.metadata))
    print()
    print(f"Model saved to {path}")
    return 0


def _report() -> int:
    try:
        artifact = load_artifact()
    except ValueError as exc:
        print(exc)
        return 1
    if artifact is None:
        print(
            f"No model yet at {default_model_path()}. "
            "Collect matches, then run: uv run python -m engine.predict train"
        )
        return 1
    print(format_evaluation(artifact.metadata))
    return 0


if __name__ == "__main__":
    sys.exit(main())
