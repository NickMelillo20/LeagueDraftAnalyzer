"""Collect ranked match data from the Riot API (M3).

Run it (from engine/):  uv run python -m engine.ingest.crawl <command>

Commands, in the order you normally use them:
  players   find Emerald+ players on the NA ladder and store them
  matches   look up each player's recent ranked match ids and queue the new ones
  fetch     download the queued matches, keep the usable ones, skip the rest
  run       players -> matches -> fetch in one go
  status    show how far the crawl is (needs no API key)

Why it is safe to stop and restart: every unit of work (one ladder page, one player,
one match) is committed on its own, and every write is idempotent. Press Ctrl+C at any
time, run the command again, and it carries on where it left off.

The jobs take the Riot client and a session factory as arguments instead of creating
them. Tests hand in a fake client, so no test ever touches the network.
"""

import argparse
import asyncio
import logging
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy.orm import Session

from engine.config import get_settings
from engine.db import repository
from engine.riot.errors import InvalidApiKey, NotFound, RiotError
from engine.riot.parse import SkipMatch, parse_match

log = logging.getLogger(__name__)

SessionFactory = Callable[[], Session]

# Best to worst. The apex tiers have a single ladder with no divisions.
TIERS = (
    "CHALLENGER",
    "GRANDMASTER",
    "MASTER",
    "DIAMOND",
    "EMERALD",
    "PLATINUM",
    "GOLD",
    "SILVER",
    "BRONZE",
    "IRON",
)
PRODUCTION_CONCURRENCY = 10
APEX_TIERS = ("CHALLENGER", "GRANDMASTER", "MASTER")
DIVISIONS = ("I", "II", "III", "IV")

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_NO_KEY = 2
EXIT_INTERRUPTED = 130

NO_KEY_MESSAGE = (
    "RIOT_API_KEY is not set. Get a development key at developer.riotgames.com "
    "(it expires every 24 hours) and put it in the .env file as RIOT_API_KEY=..."
)


class RiotLike(Protocol):
    """The part of RiotClient the crawl uses. Tests pass a fake with the same methods."""

    async def league_entries(
        self, tier: str, division: str, page: int = 1
    ) -> list[dict[str, Any]]: ...

    async def apex_league(self, tier: str) -> list[dict[str, Any]]: ...

    async def match_ids(
        self, puuid: str, *, start_time: int | None = None, count: int = 100, start: int = 0
    ) -> list[str]: ...

    async def match(self, match_id: str) -> dict[str, Any]: ...


# ---- Results ----------------------------------------------------------------------


@dataclass
class PlayersResult:
    players: int = 0
    aborted: str | None = None


@dataclass
class MatchDiscoveryResult:
    players_crawled: int = 0
    new_matches: int = 0
    errors: int = 0
    aborted: str | None = None


@dataclass
class FetchResult:
    saved: int = 0
    skipped: int = 0
    errors: int = 0
    aborted: str | None = None


# ---- Jobs -------------------------------------------------------------------------


def _check_tier(min_tier: str) -> str:
    tier = min_tier.upper()
    if tier not in TIERS:
        raise ValueError(f"min_tier must be one of {', '.join(TIERS)}, got {min_tier!r}")
    return tier


def _player_row(entry: dict[str, Any], tier: str, now: datetime) -> dict[str, Any] | None:
    puuid = entry.get("puuid")
    if not puuid:
        return None
    return {
        "puuid": puuid,
        "tier": tier,
        # Apex ladders have no divisions and report "I".
        "division": entry.get("rank") or "I",
        "league_points": entry.get("leaguePoints", 0),
        "wins": entry.get("wins", 0),
        "losses": entry.get("losses", 0),
        "updated_at": now,
    }


async def discover_players(
    client: RiotLike,
    session_factory: SessionFactory,
    *,
    min_tier: str,
    max_players: int,
) -> PlayersResult:
    """Store ladder players from Challenger down to min_tier, sharing max_players across tiers.

    Walking strictly top-down would spend the whole budget on the apex tiers (Master alone
    holds thousands of players), so a small crawl would be Masters+ only. Instead each tier
    gets an equal share of what is left; a tier with fewer players than its share hands the
    rest to the tiers below it.
    """
    lowest = TIERS.index(_check_tier(min_tier))
    tiers = TIERS[: lowest + 1]
    result = PlayersResult()

    def store(entries: list[dict[str, Any]], tier: str, room: int) -> int:
        now = datetime.now(UTC)
        rows = [row for entry in entries if (row := _player_row(entry, tier, now))]
        rows = rows[:room]
        with session_factory() as session:
            repository.upsert_players(session, rows)
            session.commit()
        result.players += len(rows)
        return len(rows)

    try:
        for index, tier in enumerate(tiers):
            remaining = max_players - result.players
            if remaining <= 0:
                break
            share = -(-remaining // (len(tiers) - index))  # ceil: later tiers get the leftovers
            stored = 0
            if tier in APEX_TIERS:
                stored = store(await client.apex_league(tier), tier, share)
                continue
            for division in DIVISIONS:
                page = 1
                while stored < share:
                    entries = await client.league_entries(tier, division, page)
                    if not entries:
                        break
                    stored += store(entries, tier, share - stored)
                    page += 1
    except RiotError as error:
        # The ladder walk can't continue past a failed page (bad key, network down, ...).
        # What was stored so far is already committed.
        result.aborted = str(error)

    log.info("Players: stored %d ladder players", result.players)
    return result


async def discover_matches(
    client: RiotLike,
    session_factory: SessionFactory,
    *,
    max_players: int,
    per_player: int = 20,
    since: datetime | None = None,
    concurrency: int = 1,
) -> MatchDiscoveryResult:
    """Queue the recent ranked match ids of players whose list is due."""
    result = MatchDiscoveryResult()
    start_time = int(since.timestamp()) if since else None

    with session_factory() as session:
        puuids = repository.players_to_crawl(session, max_players)

    async def lookup(puuid: str) -> tuple[list[str], Exception | None]:
        try:
            return await client.match_ids(puuid, start_time=start_time, count=per_player), None
        except (InvalidApiKey, NotFound, RiotError) as error:
            return [], error

    step = max(1, concurrency)
    for begin in range(0, len(puuids), step):
        chunk = puuids[begin : begin + step]
        outcomes = await asyncio.gather(*(lookup(puuid) for puuid in chunk))
        for puuid, (ids, error) in zip(chunk, outcomes, strict=True):
            if isinstance(error, InvalidApiKey):
                result.aborted = str(error)
                break
            if isinstance(error, RiotError) and not isinstance(error, NotFound):
                # Leave the player due: the next run tries again.
                log.warning("Could not list matches for a player: %s", error)
                result.errors += 1
                continue
            # NotFound means nothing to find; still mark the player so we move on.
            with session_factory() as session:
                result.new_matches += repository.enqueue_match_ids(session, ids)
                repository.mark_player_crawled(session, puuid, datetime.now(UTC))
                session.commit()
            result.players_crawled += 1
        if result.aborted:
            break

    log.info(
        "Matches: looked up %d players, queued %d new matches (%d errors)",
        result.players_crawled,
        result.new_matches,
        result.errors,
    )
    return result


async def fetch_matches(
    client: RiotLike,
    session_factory: SessionFactory,
    *,
    max_matches: int,
    concurrency: int = 1,
) -> FetchResult:
    """Download queued matches. Usable ones are saved, the rest are marked skipped.

    `concurrency` downloads that many matches at once (the client's rate limiter still
    keeps the request rate legal). Saving to the database stays one at a time.
    """
    result = FetchResult()

    with session_factory() as session:
        match_ids = repository.next_pending_matches(session, max_matches)

    async def download(match_id: str) -> tuple[Any, Exception | None]:
        try:
            return parse_match(await client.match(match_id)), None
        except (InvalidApiKey, NotFound, SkipMatch, RiotError) as error:
            return None, error

    step = max(1, concurrency)
    for start in range(0, len(match_ids), step):
        chunk = match_ids[start : start + step]
        outcomes = await asyncio.gather(*(download(match_id) for match_id in chunk))
        for match_id, (parsed, error) in zip(chunk, outcomes, strict=True):
            if isinstance(error, InvalidApiKey):
                result.aborted = str(error)
            elif isinstance(error, NotFound):
                _skip(session_factory, match_id, "not_found")
                result.skipped += 1
            elif isinstance(error, SkipMatch):
                _skip(session_factory, match_id, error.reason)
                result.skipped += 1
            elif error is not None:
                # Leave it pending: the next run tries again.
                log.warning("Could not download %s: %s", match_id, error)
                result.errors += 1
            else:
                with session_factory() as session:
                    repository.save_match(session, parsed)
                    session.commit()
                result.saved += 1
        if result.aborted:
            break

    log.info(
        "Fetch: saved %d matches, skipped %d, %d errors",
        result.saved,
        result.skipped,
        result.errors,
    )
    return result


def _skip(session_factory: SessionFactory, match_id: str, reason: str) -> None:
    with session_factory() as session:
        repository.mark_match_skipped(session, match_id, reason)
        session.commit()


# ---- Command line -------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m engine.ingest.crawl",
        description="Collect ranked match data from the Riot API. Safe to stop and re-run.",
    )
    parser.add_argument(
        "command",
        choices=["players", "matches", "fetch", "status", "run"],
        help="players: find ladder players | matches: queue their match ids | "
        "fetch: download queued matches | run: all three | status: show progress",
    )
    parser.add_argument(
        "--max-players",
        type=_positive_int,
        default=500,
        help="players to store (players) or to look up (matches). Default 500.",
    )
    parser.add_argument(
        "--max-matches",
        type=_positive_int,
        default=1000,
        help="matches to download in this run (fetch). Default 1000.",
    )
    parser.add_argument(
        "--per-player",
        type=_positive_int,
        default=20,
        help="recent ranked matches to look up per player (matches). Default 20.",
    )
    parser.add_argument(
        "--concurrency",
        type=_positive_int,
        default=None,
        help="requests in flight at once. Default: 1 for a development key, "
        f"{PRODUCTION_CONCURRENCY} when RIOT_KEY_TYPE=production.",
    )
    return parser


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def print_status(session_factory: SessionFactory) -> None:
    with session_factory() as session:
        progress = repository.crawl_progress(session)
    print(
        f"Players:  {progress['players_total']} stored, "
        f"{progress['players_crawled']} with match ids looked up\n"
        f"Queue:    {progress['queue_pending']} pending, {progress['queue_done']} done, "
        f"{progress['queue_skipped']} skipped\n"
        f"Matches:  {progress['matches']} saved"
    )


async def _run_command(args: argparse.Namespace, client: RiotLike, factory: SessionFactory) -> int:
    settings = get_settings()
    command = args.command
    aborted: str | None = None
    concurrency = args.concurrency or (
        PRODUCTION_CONCURRENCY if settings.riot_key_type == "production" else 1
    )

    if command in ("players", "run"):
        result = await discover_players(
            client, factory, min_tier=settings.min_tier, max_players=args.max_players
        )
        aborted = result.aborted
    if command in ("matches", "run") and not aborted:
        match_result = await discover_matches(
            client,
            factory,
            max_players=args.max_players,
            per_player=args.per_player,
            concurrency=concurrency,
        )
        aborted = match_result.aborted
    if command in ("fetch", "run") and not aborted:
        fetch_result = await fetch_matches(
            client, factory, max_matches=args.max_matches, concurrency=concurrency
        )
        aborted = fetch_result.aborted

    if aborted:
        print(f"Stopped: {aborted}\nProgress is saved; fix the problem and run again.")
        return EXIT_FAILED
    return EXIT_OK


def main(
    argv: Sequence[str] | None = None,
    *,
    client_factory: Callable[[], Any] | None = None,
    session_factory: SessionFactory | None = None,
) -> int:
    """Run one command. `client_factory` and `session_factory` exist for tests."""
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if session_factory is None:
        from engine.db.session import get_session_factory

        session_factory = get_session_factory()

    if args.command == "status":
        print_status(session_factory)
        return EXIT_OK

    make_client = client_factory
    if make_client is None:
        settings = get_settings()
        if settings.riot_api_key is None or not settings.riot_api_key.get_secret_value().strip():
            print(NO_KEY_MESSAGE)
            return EXIT_NO_KEY
        api_key = settings.riot_api_key

        def make_client() -> Any:
            from engine.riot.client import RiotClient
            from engine.riot.limiter import PRODUCTION_LIMITS, RateLimiter

            limiter = (
                RateLimiter(PRODUCTION_LIMITS) if settings.riot_key_type == "production" else None
            )
            return RiotClient(
                api_key, settings.riot_platform, settings.riot_region, limiter=limiter
            )

    async def runner() -> int:
        client = make_client()
        try:
            return await _run_command(args, client, session_factory)
        finally:
            close = getattr(client, "aclose", None)
            if close is not None:
                await close()

    try:
        return asyncio.run(runner())
    except KeyboardInterrupt:
        print("\nStopped. Progress is saved; run again to continue.")
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    sys.exit(main())
