"""Repository functions: idempotent writes, ordering and progress counts."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from engine.db import repository
from engine.db.models import Match, MatchBan, MatchParticipant, MatchQueue, Player
from engine.riot.parse import ParsedBan, ParsedMatch, ParsedParticipant

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
ROLES = ["top", "jungle", "middle", "bottom", "support"]


def player_row(puuid: str, **overrides) -> dict:
    row = {
        "puuid": puuid,
        "tier": "EMERALD",
        "division": "IV",
        "league_points": 10,
        "wins": 5,
        "losses": 4,
        "updated_at": T0,
    }
    row.update(overrides)
    return row


def parsed_match(match_id: str = "NA1_1") -> ParsedMatch:
    participants = [
        ParsedParticipant(
            puuid=f"{team}-{role}",
            team=team,
            champion_id=100 + i + (0 if team == "blue" else 10),
            role=role,
            win=team == "blue",
        )
        for team in ("blue", "red")
        for i, role in enumerate(ROLES)
    ]
    bans = [
        ParsedBan(team="blue" if turn % 2 else "red", pick_turn=turn, champion_id=200 + turn)
        for turn in range(1, 11)
    ]
    return ParsedMatch(
        match_id=match_id,
        patch="15.24",
        queue_id=420,
        game_creation=T0,
        duration_seconds=1750,
        winning_team="blue",
        participants=participants,
        bans=bans,
    )


def count(session, model) -> int:
    return session.scalar(select(func.count()).select_from(model))


# ---- players ----------------------------------------------------------------------


def test_upsert_players_inserts_then_updates_without_losing_crawl_time(db_session):
    repository.upsert_players(db_session, [player_row("a"), player_row("b")])
    repository.mark_player_crawled(db_session, "a", T0)

    later = T0 + timedelta(days=1)
    repository.upsert_players(
        db_session,
        [player_row("a", tier="DIAMOND", league_points=55, wins=9, updated_at=later)],
    )

    a = db_session.get(Player, "a")
    db_session.refresh(a)
    assert (a.tier, a.league_points, a.wins, a.updated_at) == ("DIAMOND", 55, 9, later)
    assert a.matches_crawled_at == T0  # untouched by the ladder refresh
    assert count(db_session, Player) == 2


def test_upsert_players_handles_empty_and_duplicate_rows(db_session):
    repository.upsert_players(db_session, [])
    repository.upsert_players(
        db_session, [player_row("a", league_points=1), player_row("a", league_points=2)]
    )
    assert db_session.get(Player, "a").league_points == 2  # last one wins
    assert count(db_session, Player) == 1


def test_players_to_crawl_orders_never_crawled_then_oldest(db_session):
    repository.upsert_players(db_session, [player_row(p) for p in ("a", "b", "c", "d")])
    repository.mark_player_crawled(db_session, "a", T0 + timedelta(hours=2))
    repository.mark_player_crawled(db_session, "b", T0)

    assert repository.players_to_crawl(db_session, 10) == ["c", "d", "b", "a"]
    assert repository.players_to_crawl(db_session, 2) == ["c", "d"]
    assert repository.players_to_crawl(db_session, 0) == []


# ---- queue ------------------------------------------------------------------------------


def test_enqueue_counts_only_new_ids_and_ignores_known_ones(db_session):
    assert repository.enqueue_match_ids(db_session, ["m1", "m2", "m2"]) == 2
    assert repository.enqueue_match_ids(db_session, ["m2", "m3"]) == 1
    assert repository.enqueue_match_ids(db_session, []) == 0

    # A finished match is not re-queued.
    repository.mark_match_skipped(db_session, "m1", "remake")
    assert repository.enqueue_match_ids(db_session, ["m1"]) == 0
    assert db_session.get(MatchQueue, "m1").state == "skipped"


def test_next_pending_matches_skips_finished_and_respects_limit(db_session):
    repository.enqueue_match_ids(db_session, ["m1", "m2", "m3"])
    repository.mark_match_skipped(db_session, "m2", "wrong queue")
    pending = repository.next_pending_matches(db_session, 10)
    assert sorted(pending) == ["m1", "m3"]
    assert len(repository.next_pending_matches(db_session, 1)) == 1


def test_mark_match_skipped_records_reason(db_session):
    repository.mark_match_skipped(db_session, "never-queued", "remake")
    entry = db_session.get(MatchQueue, "never-queued")
    assert (entry.state, entry.skip_reason) == ("skipped", "remake")


# ---- matches ----------------------------------------------------------------------------


def test_save_match_stores_everything_and_marks_queue_done(db_session):
    repository.enqueue_match_ids(db_session, ["NA1_1"])

    assert repository.save_match(db_session, parsed_match()) is True

    assert count(db_session, Match) == 1
    assert count(db_session, MatchParticipant) == 10
    assert count(db_session, MatchBan) == 10
    queue = db_session.get(MatchQueue, "NA1_1")
    db_session.refresh(queue)
    assert queue.state == "done"
    assert repository.next_pending_matches(db_session, 10) == []

    top_blue = db_session.get(MatchParticipant, ("NA1_1", "blue", "top"))
    assert (top_blue.puuid, top_blue.champion_id, top_blue.win) == ("blue-top", 100, True)
    ban = db_session.get(MatchBan, ("NA1_1", 2))
    assert (ban.team, ban.champion_id) == ("red", 202)


def test_save_match_is_idempotent(db_session):
    assert repository.save_match(db_session, parsed_match()) is True
    assert repository.save_match(db_session, parsed_match()) is False
    assert count(db_session, Match) == 1
    assert count(db_session, MatchParticipant) == 10
    assert count(db_session, MatchBan) == 10


def test_save_match_works_for_a_match_that_was_never_queued(db_session):
    repository.save_match(db_session, parsed_match("NA1_9"))
    assert db_session.get(MatchQueue, "NA1_9").state == "done"


# ---- progress -----------------------------------------------------------------------------


def test_crawl_progress_counts_everything(db_session):
    assert repository.crawl_progress(db_session) == {
        "players_total": 0,
        "players_crawled": 0,
        "queue_pending": 0,
        "queue_done": 0,
        "queue_skipped": 0,
        "matches": 0,
    }

    repository.upsert_players(db_session, [player_row("a"), player_row("b")])
    repository.mark_player_crawled(db_session, "a", T0)
    repository.enqueue_match_ids(db_session, ["NA1_1", "m2", "m3"])
    repository.save_match(db_session, parsed_match("NA1_1"))
    repository.mark_match_skipped(db_session, "m2", "remake")

    assert repository.crawl_progress(db_session) == {
        "players_total": 2,
        "players_crawled": 1,
        "queue_pending": 1,
        "queue_done": 1,
        "queue_skipped": 1,
        "matches": 1,
    }
