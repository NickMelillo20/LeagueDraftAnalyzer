"""Recommender scoring: pure functions, hand-built stats, expected numbers worked out by hand."""

import pytest

from engine.recommend.score import (
    MIN_ROLE_GAMES,
    W_MATCHUP,
    W_ROLE,
    W_SYNERGY,
    StatsTable,
    recommend,
)

NAMES = {1: "Ahri", 2: "Zed", 3: "Lux", 20: "Yasuo", 30: "Sett", 31: "Ashe"}


def smooth(wins: int, games: int, prior: int) -> float:
    """The shrinkage formula written out again, so the tests don't just call the code under test."""
    return (wins + prior * 0.5) / (games + prior)


def table(
    champion_role: dict | None = None, matchup: dict | None = None, synergy: dict | None = None
) -> StatsTable:
    return StatsTable(champion_role or {}, matchup or {}, synergy or {})


def run(stats: StatsTable, **overrides):
    args = {
        "role": "middle",
        "ally_picks": [],
        "enemy_picks": [],
        "unavailable": set(),
        "names": NAMES,
        "limit": 5,
    }
    args.update(overrides)
    return recommend(stats, **args)


def test_role_only_score_is_the_smoothed_edge_in_percentage_points() -> None:
    stats = table({(1, "middle"): (100, 60)})

    [candidate] = run(stats).candidates

    expected_rate = smooth(60, 100, 30)  # 75 / 130
    assert candidate.win_rate == pytest.approx(expected_rate)
    assert candidate.score == pytest.approx(W_ROLE * (expected_rate - 0.5) * 100)
    assert candidate.games == 100
    assert [f.kind for f in candidate.factors] == ["role"]


def test_matchup_counts_double_and_only_uses_the_same_role_enemy() -> None:
    stats = table(
        {(1, "middle"): (100, 60)},
        matchup={("middle", 1, 20): (50, 30), ("middle", 1, 99): (50, 0)},
    )

    result = run(stats, enemy_picks=[(20, "middle"), (99, "top")])

    [candidate] = result.candidates
    role_edge = smooth(60, 100, 30) - 0.5
    matchup_edge = smooth(30, 50, 40) - 0.5
    assert W_MATCHUP == 2.0
    assert candidate.score == pytest.approx((W_ROLE * role_edge + W_MATCHUP * matchup_edge) * 100)
    matchup = next(f for f in candidate.factors if f.kind == "matchup")
    assert matchup.label == "vs Yasuo"
    assert matchup.games == 50
    assert matchup.edge == pytest.approx(matchup_edge)


def test_enemy_without_a_role_or_in_another_role_adds_no_matchup() -> None:
    stats = table({(1, "middle"): (100, 60)}, matchup={("middle", 1, 20): (50, 30)})

    for enemies in ([(20, None)], [(20, "top")], []):
        [candidate] = run(stats, enemy_picks=enemies).candidates
        assert [f.kind for f in candidate.factors] == ["role"]


def test_synergy_is_averaged_over_allies_but_each_ally_is_listed() -> None:
    stats = table(
        {(1, "middle"): (100, 50)},
        synergy={
            (1, "middle", 30, "top"): (40, 30),
            (1, "middle", 31, "bottom"): (40, 10),
        },
    )

    [candidate] = run(stats, ally_picks=[(30, "top"), (31, "bottom")]).candidates

    edges = [smooth(30, 40, 40) - 0.5, smooth(10, 40, 40) - 0.5]
    role_edge = smooth(50, 100, 30) - 0.5
    assert candidate.score == pytest.approx((role_edge + W_SYNERGY * sum(edges) / 2) * 100)
    assert [f.label for f in candidate.factors if f.kind == "synergy"] == [
        "with Sett",
        "with Ashe",
    ]


def test_missing_factors_contribute_nothing_and_are_not_listed() -> None:
    stats = table({(1, "middle"): (100, 50)})  # no matchup or synergy rows at all

    [candidate] = run(stats, ally_picks=[(30, "top")], enemy_picks=[(20, "middle")]).candidates

    assert [f.kind for f in candidate.factors] == ["role"]
    assert candidate.score == pytest.approx((smooth(50, 100, 30) - 0.5) * 100)


def test_low_data_is_flagged_and_named_in_the_summary() -> None:
    stats = table(
        {(1, "middle"): (100, 50)},
        matchup={("middle", 1, 20): (3, 3)},
    )

    [candidate] = run(stats, enemy_picks=[(20, "middle")]).candidates

    matchup = next(f for f in candidate.factors if f.kind == "matchup")
    role = next(f for f in candidate.factors if f.kind == "role")
    assert matchup.low_data is True
    assert role.low_data is False
    assert "Low data: vs Yasuo" in candidate.summary
    # A 3-0 record is shrunk hard, nowhere near 100%.
    assert matchup.value < 0.55


def test_champions_below_min_role_games_are_left_out_with_a_warning() -> None:
    stats = table(
        {
            (1, "middle"): (MIN_ROLE_GAMES, 10),
            (2, "middle"): (MIN_ROLE_GAMES - 1, 19),
            (3, "middle"): (5, 5),
        }
    )

    result = run(stats)

    assert [c.champion_id for c in result.candidates] == [1]
    assert result.avoid == []
    assert any("2 champions left out" in w for w in result.warnings)


def test_unavailable_and_other_role_champions_are_excluded() -> None:
    stats = table(
        {
            (1, "middle"): (100, 50),
            (2, "middle"): (100, 50),
            (3, "top"): (100, 90),
        }
    )

    result = run(stats, unavailable={2})

    assert [c.champion_id for c in result.candidates] == [1]


def test_ties_go_to_more_games_then_lower_id() -> None:
    # Identical win rates and identical smoothed scores would need identical games, so
    # build equal scores another way: all at exactly 50%, differing only in games.
    stats = table(
        {
            (5, "middle"): (100, 50),
            (4, "middle"): (200, 100),
            (3, "middle"): (200, 100),
        }
    )

    result = run(stats)

    assert [c.champion_id for c in result.candidates] == [3, 4, 5]


def test_limit_and_avoid_list_split_the_ranking() -> None:
    stats = table({(cid, "middle"): (100, 40 + cid) for cid in range(1, 9)})  # id 8 best

    result = run(stats, limit=2)

    assert [c.champion_id for c in result.candidates] == [8, 7]
    # Avoid = the three worst of the remaining, worst first.
    assert [c.champion_id for c in result.avoid] == [1, 2, 3]
    assert all(c.summary.startswith("Weak pick here") for c in result.avoid)


def test_summary_numbers_all_come_from_the_factors() -> None:
    stats = table({(1, "middle"): (100, 60)}, matchup={("middle", 1, 20): (50, 30)})

    [candidate] = run(stats, enemy_picks=[(20, "middle")]).candidates

    assert candidate.summary.startswith("Strong in lane: ")
    for factor in candidate.factors:
        assert f"{factor.value * 100:.1f}%" in candidate.summary
        assert f"{factor.games} games" in candidate.summary


def test_requested_role_already_taken_by_an_ally_warns() -> None:
    stats = table({(1, "middle"): (100, 50)})

    result = run(stats, ally_picks=[(2, "middle")])

    assert any("Mid is already taken by Zed" in w for w in result.warnings)
    assert [c.champion_id for c in result.candidates] == [1]


def test_no_stats_for_the_role_gives_a_warning_not_an_error() -> None:
    result = run(table({(3, "top"): (100, 50)}))

    assert result.candidates == [] and result.avoid == []
    assert any("No champion has enough games as Mid" in w for w in result.warnings)
