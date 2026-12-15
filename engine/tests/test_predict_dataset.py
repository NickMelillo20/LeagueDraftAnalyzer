"""Dataset loader tests (need Postgres), including agreement with the SQL stats aggregation."""

from datetime import timedelta

from sqlalchemy import delete, select

from engine.db.models import ChampionRoleStat, MatchParticipant, MatchupStat, SynergyStat
from engine.predict.dataset import load_matches
from engine.predict.features import ROLES, StatsCounts
from engine.stats.aggregate import rebuild_patch_stats
from tests.stats_helpers import START, add_match

A = [1, 2, 3, 4, 5]
B = [11, 12, 13, 14, 15]
C = [1, 22, 23, 4, 25]  # shares champions with A in some lanes
MIRROR = [11, 12, 3, 14, 15]  # champion 3 mid, same as A's mid: a mirror lane vs A


def test_matches_are_ordered_by_time_then_id(db_session):
    add_match(db_session, "late", "15.1", A, B, "blue", minutes=30)
    add_match(db_session, "b-same", "15.1", A, B, "red", minutes=10)
    add_match(db_session, "a-same", "15.1", A, B, "blue", minutes=10)
    add_match(db_session, "early", "15.1", A, B, "red", minutes=0)

    rows = load_matches(db_session)

    assert [row.match_id for row in rows] == ["NA1_early", "NA1_a-same", "NA1_b-same", "NA1_late"]
    assert [row.blue_won for row in rows] == [False, True, False, True]
    assert rows[0].draft.blue == dict(zip(ROLES, A, strict=True))
    assert rows[0].draft.red == dict(zip(ROLES, B, strict=True))
    assert rows[0].patch == "15.1"
    assert rows[0].game_creation == START


def test_incomplete_matches_are_skipped(db_session):
    add_match(db_session, "ok", "15.1", A, B, "blue", minutes=0)
    add_match(db_session, "broken", "15.1", A, B, "blue", minutes=1)
    db_session.execute(
        delete(MatchParticipant).where(
            MatchParticipant.match_id == "NA1_broken",
            MatchParticipant.team == "red",
            MatchParticipant.role == "support",
        )
    )
    db_session.flush()

    assert [row.match_id for row in load_matches(db_session)] == ["NA1_ok"]


def test_since_filters_by_game_creation(db_session):
    for i in range(4):
        add_match(db_session, f"m{i}", "15.1", A, B, "blue", minutes=i * 10)

    rows = load_matches(db_session, since=START + timedelta(minutes=15))

    assert [row.match_id for row in rows] == ["NA1_m2", "NA1_m3"]


def test_no_matches(db_session):
    assert load_matches(db_session) == []


def test_python_counts_agree_with_the_sql_aggregation(db_session):
    # A mix of repeats, a shared-champion team, a mirror lane and both outcomes.
    add_match(db_session, "g1", "15.1", A, B, "blue", minutes=0)
    add_match(db_session, "g2", "15.1", A, B, "red", minutes=1)
    add_match(db_session, "g3", "15.1", C, B, "blue", minutes=2)
    add_match(db_session, "g4", "15.1", B, A, "red", minutes=3)
    add_match(db_session, "g5", "15.1", A, MIRROR, "blue", minutes=4)
    add_match(db_session, "g6", "15.1", MIRROR, C, "red", minutes=5)
    add_match(db_session, "other-patch", "15.2", A, B, "blue", minutes=6)

    rebuild_patch_stats(db_session, "15.1")

    stats = StatsCounts()
    for row in load_matches(db_session):
        if row.patch == "15.1":
            stats.add_match(row.draft, row.blue_won)

    sql_roles = {
        (r.champion_id, r.role): [r.games, r.wins]
        for r in db_session.scalars(
            select(ChampionRoleStat).where(ChampionRoleStat.patch == "15.1")
        )
    }
    sql_matchups = {
        (r.role, r.champion_id, r.opponent_id): [r.games, r.wins]
        for r in db_session.scalars(select(MatchupStat).where(MatchupStat.patch == "15.1"))
    }
    sql_synergy = {
        (r.champion_id, r.role, r.ally_id, r.ally_role): [r.games, r.wins]
        for r in db_session.scalars(select(SynergyStat).where(SynergyStat.patch == "15.1"))
    }

    assert stats.champion_role == sql_roles
    assert stats.matchup == sql_matchups
    assert stats.synergy == sql_synergy
    assert sql_roles and sql_matchups and sql_synergy  # the comparison was not trivially empty


def test_other_queues_and_regions_are_never_loaded(db_session):
    from engine.db.models import Match

    add_match(db_session, "ok", "15.1", A, B, "blue", minutes=0)
    add_match(db_session, "aram", "15.1", A, B, "blue", minutes=1)
    add_match(db_session, "other", "15.1", A, B, "blue", minutes=2, region_prefix="BR1_")
    db_session.get(Match, "NA1_aram").queue_id = 450
    db_session.flush()

    assert [row.match_id for row in load_matches(db_session)] == ["NA1_ok"]
