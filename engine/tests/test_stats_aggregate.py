"""Aggregation of matches into per-patch counts, checked against a hand-counted dataset.

Patch 15.24 has three matches (the champion ids below are made up):

  match  winner  blue lineup (top jg mid bot sup)   red lineup (top jg mid bot sup)
  M1     blue    1  2  3  4  5                      11 12 13 14 15
  M2     red     1  2  3  4  5                      11 12 13 14 15
  M3     blue    1  2  3  4  5                      11 12  3 14 15     <- mirror mid lane (3 vs 3)

Patch 15.25 has one match, M4 (blue wins), with the same lineups as M1.
"""

from datetime import UTC, datetime

from sqlalchemy import func, select

from engine.db.models import (
    ChampionRoleStat,
    Match,
    MatchParticipant,
    MatchupStat,
    SynergyStat,
)
from engine.stats.aggregate import patches_in_matches, rebuild_all, rebuild_patch_stats

ROLES = ["top", "jungle", "middle", "bottom", "support"]
BLUE = [1, 2, 3, 4, 5]
RED = [11, 12, 13, 14, 15]
RED_MIRROR_MID = [11, 12, 3, 14, 15]
T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def add_match(session, match_id, patch, blue, red, winner, region="NA1_"):
    match_id = f"{region}{match_id}"  # only North America matches are counted
    session.add(
        Match(
            match_id=match_id,
            patch=patch,
            queue_id=420,
            game_creation=T0,
            duration_seconds=1800,
            winning_team=winner,
        )
    )
    session.flush()
    for team, lineup in (("blue", blue), ("red", red)):
        for role, champion in zip(ROLES, lineup, strict=True):
            session.add(
                MatchParticipant(
                    match_id=match_id,
                    team=team,
                    role=role,
                    puuid=f"{match_id}-{team}-{role}",
                    champion_id=champion,
                    win=team == winner,
                )
            )
    session.flush()


def seed(session):
    add_match(session, "M1", "15.24", BLUE, RED, "blue")
    add_match(session, "M2", "15.24", BLUE, RED, "red")
    add_match(session, "M3", "15.24", BLUE, RED_MIRROR_MID, "blue")
    add_match(session, "M4", "15.25", BLUE, RED, "blue")


def role_stats(session, patch):
    rows = session.scalars(select(ChampionRoleStat).where(ChampionRoleStat.patch == patch))
    return {(r.champion_id, r.role): (r.games, r.wins) for r in rows}


def matchups(session, patch):
    rows = session.scalars(select(MatchupStat).where(MatchupStat.patch == patch))
    return {(r.role, r.champion_id, r.opponent_id): (r.games, r.wins) for r in rows}


def synergies(session, patch):
    rows = session.scalars(select(SynergyStat).where(SynergyStat.patch == patch))
    return {(r.champion_id, r.role, r.ally_id, r.ally_role): (r.games, r.wins) for r in rows}


def snapshot(session):
    """Every stats row of every table, for comparing two rebuilds."""
    out = []
    for model in (ChampionRoleStat, MatchupStat, SynergyStat):
        rows = session.scalars(select(model)).all()
        out.append(sorted(tuple(getattr(r, c.name) for c in model.__table__.columns) for r in rows))
    return out


# ---- champion_role_stats --------------------------------------------------------------


def test_role_stats_match_the_hand_count(db_session):
    seed(db_session)
    counts = rebuild_patch_stats(db_session, "15.24")

    assert role_stats(db_session, "15.24") == {
        # blue lineup: in all three matches, wins M1 and M3
        (1, "top"): (3, 2),
        (2, "jungle"): (3, 2),
        (4, "bottom"): (3, 2),
        (5, "support"): (3, 2),
        # champion 3 played blue mid (3 games, 2 wins) and red mid in M3 (a loss)
        (3, "middle"): (4, 2),
        # red lineup: wins only M2
        (11, "top"): (3, 1),
        (12, "jungle"): (3, 1),
        (14, "bottom"): (3, 1),
        (15, "support"): (3, 1),
        (13, "middle"): (2, 1),  # not played in M3
    }
    assert counts["champion_role_stats"] == 10


# ---- matchup_stats --------------------------------------------------------------------


def test_matchups_are_stored_in_both_directions_with_complementary_wins(db_session):
    seed(db_session)
    rebuild_patch_stats(db_session, "15.24")
    rows = matchups(db_session, "15.24")

    assert rows == {
        ("top", 1, 11): (3, 2),
        ("top", 11, 1): (3, 1),
        ("jungle", 2, 12): (3, 2),
        ("jungle", 12, 2): (3, 1),
        ("middle", 3, 13): (2, 1),  # M3's mid lane is a mirror and is not counted
        ("middle", 13, 3): (2, 1),
        ("bottom", 4, 14): (3, 2),
        ("bottom", 14, 4): (3, 1),
        ("support", 5, 15): (3, 2),
        ("support", 15, 5): (3, 1),
    }
    for (role, champion, opponent), (games, wins) in rows.items():
        reverse_games, reverse_wins = rows[(role, opponent, champion)]
        assert reverse_games == games
        assert wins + reverse_wins == games


def test_mirror_matchups_are_not_counted(db_session):
    seed(db_session)
    rebuild_patch_stats(db_session, "15.24")

    assert ("middle", 3, 3) not in matchups(db_session, "15.24")


# ---- synergy_stats --------------------------------------------------------------------


def test_synergy_counts_both_directions(db_session):
    seed(db_session)
    counts = rebuild_patch_stats(db_session, "15.24")
    rows = synergies(db_session, "15.24")

    # blue: 20 ordered pairs. red: 12 pairs without the mid laner, 8 with champion 13 (M1, M2)
    # and 8 with champion 3 as red mid (M3) = 28. Total 48.
    assert counts["synergy_stats"] == 48
    assert len(rows) == 48
    assert rows[(1, "top", 2, "jungle")] == (3, 2)
    assert rows[(2, "jungle", 1, "top")] == (3, 2)
    assert rows[(11, "top", 12, "jungle")] == (3, 1)
    assert rows[(11, "top", 13, "middle")] == (2, 1)
    assert rows[(13, "middle", 11, "top")] == (2, 1)
    assert rows[(11, "top", 3, "middle")] == (1, 0)  # red 3 in M3, which red lost
    assert rows[(3, "middle", 11, "top")] == (1, 0)
    # Champion 3 with blue allies is a different set of rows from champion 3 with red allies.
    assert rows[(3, "middle", 1, "top")] == (3, 2)

    for (champion, role, ally, ally_role), value in rows.items():
        assert rows[(ally, ally_role, champion, role)] == value
        assert role != ally_role


def test_every_match_adds_forty_ordered_synergy_games(db_session):
    seed(db_session)
    rebuild_patch_stats(db_session, "15.24")

    total = db_session.scalar(
        select(func.sum(SynergyStat.games)).where(SynergyStat.patch == "15.24")
    )
    assert total == 3 * 40  # 2 teams x 5 players x 4 teammates, for each of 3 matches


# ---- patches, idempotence, changes ------------------------------------------------------


def test_patches_are_isolated(db_session):
    seed(db_session)
    result = rebuild_all(db_session)

    assert set(result) == {"15.24", "15.25"}
    # 15.25 only knows about M4
    assert role_stats(db_session, "15.25")[(1, "top")] == (1, 1)
    assert role_stats(db_session, "15.25")[(11, "top")] == (1, 0)
    assert matchups(db_session, "15.25")[("top", 1, 11)] == (1, 1)
    assert len(synergies(db_session, "15.25")) == 40
    # and 15.24 is unchanged by it
    assert role_stats(db_session, "15.24")[(1, "top")] == (3, 2)


def test_rebuilding_twice_gives_identical_rows(db_session):
    seed(db_session)
    rebuild_all(db_session)
    first = snapshot(db_session)

    again = rebuild_all(db_session)
    assert snapshot(db_session) == first
    assert again["15.24"] == {
        "champion_role_stats": 10,
        "matchup_stats": 10,
        "synergy_stats": 48,
    }


def test_a_patch_without_matches_has_no_rows(db_session):
    seed(db_session)

    counts = rebuild_patch_stats(db_session, "99.99")

    assert counts == {"champion_role_stats": 0, "matchup_stats": 0, "synergy_stats": 0}
    assert role_stats(db_session, "99.99") == {}


def test_a_deleted_match_is_no_longer_counted(db_session):
    seed(db_session)
    rebuild_patch_stats(db_session, "15.24")
    assert role_stats(db_session, "15.24")[(1, "top")] == (3, 2)

    db_session.delete(db_session.get(Match, "NA1_M2"))  # the one blue lost
    db_session.flush()
    rebuild_patch_stats(db_session, "15.24")

    assert role_stats(db_session, "15.24")[(1, "top")] == (2, 2)
    assert matchups(db_session, "15.24")[("top", 1, 11)] == (2, 2)
    assert synergies(db_session, "15.24")[(1, "top", 2, "jungle")] == (2, 2)


def test_a_changed_result_is_reflected(db_session):
    seed(db_session)
    rebuild_patch_stats(db_session, "15.24")

    # Pretend M1 was recorded wrongly and red actually won.
    for participant in db_session.scalars(
        select(MatchParticipant).where(MatchParticipant.match_id == "NA1_M1")
    ):
        participant.win = participant.team == "red"
    db_session.flush()
    rebuild_patch_stats(db_session, "15.24")

    assert role_stats(db_session, "15.24")[(1, "top")] == (3, 1)
    assert role_stats(db_session, "15.24")[(11, "top")] == (3, 2)


def test_stats_of_a_patch_with_no_matches_left_are_removed(db_session):
    seed(db_session)
    rebuild_all(db_session)
    assert role_stats(db_session, "15.25")

    db_session.delete(db_session.get(Match, "NA1_M4"))
    db_session.flush()
    result = rebuild_all(db_session)

    assert set(result) == {"15.24"}
    assert role_stats(db_session, "15.25") == {}
    assert matchups(db_session, "15.25") == {}
    assert synergies(db_session, "15.25") == {}


def test_patches_are_listed_in_numeric_order(db_session):
    add_match(db_session, "A", "15.24", BLUE, RED, "blue")
    add_match(db_session, "B", "15.9", BLUE, RED, "blue")
    add_match(db_session, "C", "15.10", BLUE, RED, "blue")

    # Plain string sorting would put "15.10" and "15.24" before "15.9".
    assert patches_in_matches(db_session) == ["15.9", "15.10", "15.24"]


def test_other_queues_and_regions_are_not_counted(db_session):
    add_match(db_session, "ranked", "15.24", BLUE, RED, "blue")
    add_match(db_session, "aram", "15.24", BLUE, RED, "blue")
    add_match(db_session, "other", "15.24", BLUE, RED, "blue", region="BR1_")
    db_session.get(Match, "NA1_aram").queue_id = 450
    db_session.flush()

    rebuild_patch_stats(db_session, "15.24")
    games = db_session.scalar(
        select(func.sum(ChampionRoleStat.games)).where(ChampionRoleStat.patch == "15.24")
    )

    assert games == 10  # one match, ten participants
