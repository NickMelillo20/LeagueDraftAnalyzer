"""The match tables enforce their own rules (constraints), not just the Python code."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from engine.db.models import Match, MatchBan, MatchParticipant, MatchQueue, Player

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def make_match(match_id: str = "NA1_1", **overrides) -> Match:
    values = {
        "match_id": match_id,
        "patch": "15.24",
        "queue_id": 420,
        "game_creation": NOW,
        "duration_seconds": 1800,
        "winning_team": "blue",
    }
    values.update(overrides)
    return Match(**values)


def make_participant(**overrides) -> MatchParticipant:
    values = {
        "match_id": "NA1_1",
        "team": "blue",
        "role": "top",
        "puuid": "p1",
        "champion_id": 266,
        "win": True,
    }
    values.update(overrides)
    return MatchParticipant(**values)


def test_match_round_trip_with_server_defaults(db_session):
    db_session.add(make_match())
    db_session.flush()
    match = db_session.get(Match, "NA1_1")
    assert match.created_at is not None
    assert match.game_creation == NOW


def test_match_rejects_unknown_winning_team(db_session):
    db_session.add(make_match(winning_team="green"))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_participant_rejects_unknown_role_and_team(db_session):
    db_session.add(make_match())
    db_session.flush()
    db_session.add(make_participant(role="adc"))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    db_session.add(make_match())
    db_session.flush()
    db_session.add(make_participant(team="purple"))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_participant_needs_an_existing_match(db_session):
    db_session.add(make_participant(match_id="NA1_missing"))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_one_participant_per_team_and_role(db_session):
    db_session.add(make_match())
    db_session.add(make_participant())
    db_session.flush()
    db_session.add(make_participant(puuid="p2", champion_id=1))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_participant_champion_does_not_need_a_champions_row(db_session):
    # A champion released on a new patch may not be synced from Data Dragon yet.
    db_session.add(make_match())
    db_session.add(make_participant(champion_id=999_999))
    db_session.flush()


def test_ban_primary_key_and_team_check(db_session):
    db_session.add(make_match())
    db_session.add(MatchBan(match_id="NA1_1", pick_turn=1, team="blue", champion_id=1))
    db_session.flush()
    db_session.add(MatchBan(match_id="NA1_1", pick_turn=1, team="red", champion_id=2))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    db_session.add(make_match())
    db_session.add(MatchBan(match_id="NA1_1", pick_turn=2, team="green", champion_id=2))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_deleting_a_match_deletes_its_participants_and_bans(db_session):
    db_session.add(make_match())
    db_session.add(make_participant())
    db_session.add(MatchBan(match_id="NA1_1", pick_turn=1, team="blue", champion_id=1))
    db_session.flush()
    db_session.execute(Match.__table__.delete().where(Match.match_id == "NA1_1"))
    assert db_session.scalars(select(MatchParticipant)).all() == []
    assert db_session.scalars(select(MatchBan)).all() == []


def test_queue_defaults_to_pending_and_rejects_unknown_state(db_session):
    db_session.add(MatchQueue(match_id="NA1_1"))
    db_session.flush()
    db_session.refresh(entry := db_session.get(MatchQueue, "NA1_1"))
    assert entry.state == "pending"
    assert entry.skip_reason is None

    db_session.add(MatchQueue(match_id="NA1_2", state="weird"))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_player_crawled_at_is_optional(db_session):
    db_session.add(
        Player(
            puuid="p1",
            tier="EMERALD",
            division="IV",
            league_points=10,
            wins=5,
            losses=4,
            updated_at=NOW,
        )
    )
    db_session.flush()
    assert db_session.get(Player, "p1").matches_crawled_at is None
