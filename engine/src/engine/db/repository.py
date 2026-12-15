"""Database reads and writes for the match crawl (M3).

Plain functions that take a SQLAlchemy Session. They never commit: the caller decides
where a transaction ends, so a crawl step can save a match and mark it done atomically.

Every write is idempotent (safe to repeat). That is what makes the crawl resumable:
after a crash or a Ctrl+C you just run it again and it carries on.
"""

from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from engine.db.models import Match, MatchBan, MatchParticipant, MatchQueue, Player

if TYPE_CHECKING:  # only needed for type hints, avoids a hard import cycle with riot/
    from engine.riot.parse import ParsedMatch

# ---- Players -----------------------------------------------------------------


def upsert_players(session: Session, rows: Sequence[Mapping[str, Any]]) -> None:
    """Insert ladder entries, or refresh tier/LP/record of players we already know.

    Each row needs: puuid, tier, division, league_points, wins, losses, updated_at.
    `matches_crawled_at` is deliberately not touched on update, so refreshing the
    ladder never makes us re-crawl a player we just finished.
    """
    if not rows:
        return
    # Postgres rejects an upsert that names the same key twice in one statement.
    # Keep the last entry per puuid (the ladder can list a player on two pages).
    unique = {row["puuid"]: dict(row) for row in rows}
    statement = insert(Player).values(list(unique.values()))
    statement = statement.on_conflict_do_update(
        index_elements=[Player.puuid],
        set_={
            "tier": statement.excluded.tier,
            "division": statement.excluded.division,
            "league_points": statement.excluded.league_points,
            "wins": statement.excluded.wins,
            "losses": statement.excluded.losses,
            "updated_at": statement.excluded.updated_at,
        },
    )
    session.execute(statement)


def players_to_crawl(session: Session, limit: int) -> list[str]:
    """puuids whose match list is due: never crawled first, then least recently crawled."""
    query = (
        select(Player.puuid)
        # Postgres sorts NULL last by default; NULLS FIRST puts never-crawled players first.
        .order_by(Player.matches_crawled_at.asc().nulls_first(), Player.puuid)
        .limit(limit)
    )
    return list(session.scalars(query))


def mark_player_crawled(session: Session, puuid: str, when: datetime) -> None:
    session.execute(update(Player).where(Player.puuid == puuid).values(matches_crawled_at=when))


# ---- Match queue ---------------------------------------------------------------


def enqueue_match_ids(session: Session, match_ids: Iterable[str]) -> int:
    """Remember match ids to download. Ids we already know (any state) are ignored.

    Returns how many were new.
    """
    unique = list(dict.fromkeys(match_ids))  # de-duplicate, keep order
    if not unique:
        return 0
    statement = (
        insert(MatchQueue)
        .values([{"match_id": match_id} for match_id in unique])
        .on_conflict_do_nothing(index_elements=[MatchQueue.match_id])
        .returning(MatchQueue.match_id)
    )
    return len(session.execute(statement).all())


def next_pending_matches(session: Session, limit: int) -> list[str]:
    """Oldest-discovered pending match ids first."""
    query = (
        select(MatchQueue.match_id)
        .where(MatchQueue.state == "pending")
        .order_by(MatchQueue.discovered_at, MatchQueue.match_id)
        .limit(limit)
    )
    return list(session.scalars(query))


def _set_queue_state(
    session: Session, match_id: str, state: str, skip_reason: str | None = None
) -> None:
    # Upsert, so saving a match we never enqueued (e.g. fetched by hand) still works.
    statement = insert(MatchQueue).values(match_id=match_id, state=state, skip_reason=skip_reason)
    statement = statement.on_conflict_do_update(
        index_elements=[MatchQueue.match_id],
        set_={"state": state, "skip_reason": skip_reason, "updated_at": func.now()},
    )
    session.execute(statement)


def mark_match_skipped(session: Session, match_id: str, reason: str) -> None:
    """Record that a match won't be stored (wrong queue, remake...) so it isn't retried."""
    _set_queue_state(session, match_id, "skipped", reason)


# ---- Matches ---------------------------------------------------------------------


def save_match(session: Session, parsed: "ParsedMatch") -> bool:
    """Store a parsed match with its participants and bans, and mark it done in the queue.

    Idempotent: saving the same match twice stores it once. Returns True if the match
    was new, False if it was already saved.
    """
    inserted = session.execute(
        insert(Match)
        .values(
            match_id=parsed.match_id,
            patch=parsed.patch,
            queue_id=parsed.queue_id,
            game_creation=parsed.game_creation,
            duration_seconds=parsed.duration_seconds,
            winning_team=parsed.winning_team,
        )
        .on_conflict_do_nothing(index_elements=[Match.match_id])
        .returning(Match.match_id)
    ).first()

    if inserted is not None:
        if parsed.participants:
            session.execute(
                insert(MatchParticipant).values(
                    [
                        {
                            "match_id": parsed.match_id,
                            "team": p.team,
                            "role": p.role,
                            "puuid": p.puuid,
                            "champion_id": p.champion_id,
                            "win": p.win,
                        }
                        for p in parsed.participants
                    ]
                )
            )
        if parsed.bans:
            session.execute(
                insert(MatchBan).values(
                    [
                        {
                            "match_id": parsed.match_id,
                            "pick_turn": b.pick_turn,
                            "team": b.team,
                            "champion_id": b.champion_id,
                        }
                        for b in parsed.bans
                    ]
                )
            )

    _set_queue_state(session, parsed.match_id, "done")
    return inserted is not None


# ---- Progress ----------------------------------------------------------------------


def crawl_progress(session: Session) -> dict[str, int]:
    """Counts for a progress line: how far along is the crawl?"""
    players_total = session.scalar(select(func.count()).select_from(Player)) or 0
    players_crawled = (
        session.scalar(
            select(func.count()).select_from(Player).where(Player.matches_crawled_at.is_not(None))
        )
        or 0
    )
    rows = session.execute(select(MatchQueue.state, func.count()).group_by(MatchQueue.state))
    by_state = {state: total for state, total in rows}
    matches = session.scalar(select(func.count()).select_from(Match)) or 0
    return {
        "players_total": players_total,
        "players_crawled": players_crawled,
        "queue_pending": by_state.get("pending", 0),
        "queue_done": by_state.get("done", 0),
        "queue_skipped": by_state.get("skipped", 0),
        "matches": matches,
    }
