"""Command line for statistics.

    uv run python -m engine.stats rebuild [--patch 15.24]   recompute stats from stored matches
    uv run python -m engine.stats report  [--patch 15.24]   print the data-quality report

Neither command needs a Riot API key; they only read and write the local database.
"""

import argparse
from collections.abc import Callable, Sequence

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from engine.stats.aggregate import rebuild_all, rebuild_patch_stats
from engine.stats.report import build_report, format_report

EXIT_OK = 0
EXIT_FAILED = 1

SessionFactory = Callable[[], Session]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m engine.stats", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("rebuild", "recompute the stats tables from stored matches"),
        ("report", "print the data-quality report"),
    ):
        command = sub.add_parser(name, help=help_text)
        command.add_argument("--patch", help='only this patch, e.g. "15.24" (default: all)')
    return parser


def _rebuild(session: Session, patch: str | None) -> None:
    if patch is None:
        results = rebuild_all(session)
    else:
        results = {patch: rebuild_patch_stats(session, patch)}
    session.commit()
    if not results:
        print("No matches stored yet: run the crawl first.")
        return
    for name, counts in results.items():
        detail = ", ".join(f"{table} {rows}" for table, rows in counts.items())
        print(f"Patch {name}: {detail}")


def main(
    argv: Sequence[str] | None = None, *, session_factory: SessionFactory | None = None
) -> int:
    """Run one command. `session_factory` exists so tests can use their own database."""
    args = build_parser().parse_args(argv)
    if session_factory is None:
        from engine.db.session import get_session_factory

        session_factory = get_session_factory()

    try:
        with session_factory() as session:
            if args.command == "rebuild":
                _rebuild(session, args.patch)
            else:
                print(format_report(build_report(session, args.patch)))
    except OperationalError:
        print(
            "Could not reach the database. Is it running? "
            "Start it with start.cmd (or: docker compose up -d)."
        )
        return EXIT_FAILED
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
