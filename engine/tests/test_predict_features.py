"""Tests for the pure draft features and the raw counts behind them."""

import json
import random

import pytest

from engine.predict.features import (
    FEATURE_LABELS,
    FEATURE_NAMES,
    ROLES,
    Draft,
    StatsCounts,
    blue_win_rate_baseline,
    build_features,
)
from engine.stats.smoothing import PRIOR_GAMES_MATCHUP, PRIOR_GAMES_ROLE, PRIOR_GAMES_SYNERGY

BLUE = {"top": 1, "jungle": 2, "middle": 3, "bottom": 4, "support": 5}
RED = {"top": 11, "jungle": 12, "middle": 13, "bottom": 14, "support": 15}
DRAFT = Draft(blue=BLUE, red=RED)


def feature(values: list[float], name: str) -> float:
    return values[FEATURE_NAMES.index(name)]


def random_draft(rng: random.Random) -> Draft:
    # Few champions, so pairs repeat and the counts get interesting.
    pool = list(range(1, 9))
    blue = dict(zip(ROLES, rng.sample(pool, 5), strict=True))
    red = dict(zip(ROLES, rng.sample(pool, 5), strict=True))
    return Draft(blue=blue, red=red)


def random_matches(count: int, seed: int = 7) -> list[tuple[Draft, bool]]:
    rng = random.Random(seed)
    return [(random_draft(rng), rng.random() < 0.5) for _ in range(count)]


def counts_from(matches: list[tuple[Draft, bool]]) -> StatsCounts:
    stats = StatsCounts()
    for draft, blue_won in matches:
        stats.add_match(draft, blue_won)
    return stats


def test_feature_names_and_labels():
    assert len(FEATURE_NAMES) == 11
    assert FEATURE_NAMES[:5] == tuple(f"role_edge_{r}" for r in ROLES)
    assert FEATURE_NAMES[5:10] == tuple(f"matchup_edge_{r}" for r in ROLES)
    assert FEATURE_NAMES[10] == "synergy_edge"
    assert set(FEATURE_LABELS) == set(FEATURE_NAMES)
    assert FEATURE_LABELS["matchup_edge_middle"] == "Mid lane matchup"
    assert FEATURE_LABELS["synergy_edge"] == "Team synergy"


def test_draft_requires_all_five_lanes():
    with pytest.raises(ValueError):
        Draft(blue={"top": 1}, red=RED)
    with pytest.raises(ValueError):
        Draft(blue=BLUE, red={**RED, "extra": 9})


def test_no_data_gives_exactly_zero_features():
    values = build_features(DRAFT, StatsCounts())
    assert values == [0.0] * 11
    assert blue_win_rate_baseline(DRAFT, StatsCounts()) == 0.0


def test_hand_computed_features():
    stats = StatsCounts()
    # Top lane: blue champion 60/100, red champion 40/100.
    stats.champion_role[(1, "top")] = [100, 60]
    stats.champion_role[(11, "top")] = [100, 40]
    # Mid matchup: blue champion beat the red one 14 of 20 times.
    stats.matchup[("middle", 3, 13)] = [20, 14]
    # One blue teammate pair (top + jungle) went 14-6 together; nothing for red.
    stats.synergy[(1, "top", 2, "jungle")] = [20, 14]

    values = build_features(DRAFT, stats)

    blue_top = (60 + PRIOR_GAMES_ROLE * 0.5) / (100 + PRIOR_GAMES_ROLE)
    red_top = (40 + PRIOR_GAMES_ROLE * 0.5) / (100 + PRIOR_GAMES_ROLE)
    assert feature(values, "role_edge_top") == pytest.approx(blue_top - red_top)
    assert feature(values, "role_edge_top") == pytest.approx(20 / 130)

    mid = (14 + PRIOR_GAMES_MATCHUP * 0.5) / (20 + PRIOR_GAMES_MATCHUP) - 0.5
    assert feature(values, "matchup_edge_middle") == pytest.approx(mid)
    assert feature(values, "matchup_edge_middle") == pytest.approx(4 / 60)

    pair = (14 + PRIOR_GAMES_SYNERGY * 0.5) / (20 + PRIOR_GAMES_SYNERGY) - 0.5
    assert feature(values, "synergy_edge") == pytest.approx(pair / 10)  # mean over 10 pairs

    # Every other feature has no data behind it.
    untouched = {"role_edge_top", "matchup_edge_middle", "synergy_edge"}
    for name, value in zip(FEATURE_NAMES, values, strict=True):
        if name not in untouched:
            assert value == 0.0, name


def test_matchup_without_a_row_is_zero_not_missing_data_noise():
    stats = StatsCounts()
    stats.matchup[("top", 1, 99)] = [50, 40]  # a different opponent than in DRAFT
    assert feature(build_features(DRAFT, stats), "matchup_edge_top") == 0.0


def test_swapping_teams_flips_every_feature():
    stats = counts_from(random_matches(60))
    rng = random.Random(3)
    for _ in range(10):
        draft = random_draft(rng)
        swapped = Draft(blue=draft.red, red=draft.blue)
        forward = build_features(draft, stats)
        backward = build_features(swapped, stats)
        assert backward == pytest.approx([-v for v in forward], abs=1e-12)


def test_baseline_is_difference_of_average_role_rates():
    stats = StatsCounts()
    stats.champion_role[(1, "top")] = [100, 60]
    stats.champion_role[(11, "top")] = [100, 40]
    expected = (20 / 130) / 5  # only the top lane differs; the other four lanes are 0.5 vs 0.5
    assert blue_win_rate_baseline(DRAFT, stats) == pytest.approx(expected)
    swapped = Draft(blue=RED, red=BLUE)
    assert blue_win_rate_baseline(swapped, stats) == pytest.approx(-expected)


def test_add_match_counts_both_directions():
    stats = StatsCounts()
    stats.add_match(DRAFT, blue_won=True)

    assert stats.champion_role[(1, "top")] == [1, 1]
    assert stats.champion_role[(11, "top")] == [1, 0]
    assert len(stats.champion_role) == 10

    assert stats.matchup[("middle", 3, 13)] == [1, 1]
    assert stats.matchup[("middle", 13, 3)] == [1, 0]
    assert len(stats.matchup) == 10  # 5 lanes x 2 directions

    # 10 unordered pairs per team, stored in both directions, for two teams.
    assert stats.synergy[(1, "top", 2, "jungle")] == [1, 1]
    assert stats.synergy[(2, "jungle", 1, "top")] == [1, 1]
    assert stats.synergy[(11, "top", 12, "jungle")] == [1, 0]
    assert len(stats.synergy) == 40


def test_red_win_counts_for_red():
    stats = StatsCounts()
    stats.add_match(DRAFT, blue_won=False)
    assert stats.champion_role[(1, "top")] == [1, 0]
    assert stats.champion_role[(11, "top")] == [1, 1]
    assert stats.matchup[("top", 11, 1)] == [1, 1]


def test_mirror_matchups_are_skipped():
    draft = Draft(blue={**BLUE, "middle": 50}, red={**RED, "middle": 50})
    stats = StatsCounts()
    stats.add_match(draft, blue_won=True)
    assert not any(key[0] == "middle" for key in stats.matchup)
    assert len(stats.matchup) == 8
    # The champion-role rows still count both sides, like the SQL aggregation does.
    assert stats.champion_role[(50, "middle")] == [2, 1]


def test_add_then_remove_returns_to_empty():
    stats = StatsCounts()
    for draft, blue_won in random_matches(25):
        stats.add_match(draft, blue_won)
    for draft, blue_won in random_matches(25):
        stats.add_match(draft, blue_won, sign=-1)
    assert stats == StatsCounts()


def test_leave_one_out_equals_counts_built_without_that_match():
    matches = random_matches(30)
    for removed in (0, 11, 29):
        everything = counts_from(matches)
        draft, blue_won = matches[removed]
        everything.add_match(draft, blue_won, sign=-1)
        without = counts_from(matches[:removed] + matches[removed + 1 :])
        assert everything == without


def test_leave_one_out_features_do_not_see_the_match_own_result():
    matches = random_matches(40)
    draft, blue_won = matches[5]
    stats = counts_from(matches)
    stats.add_match(draft, blue_won, sign=-1)
    loo = build_features(draft, stats)
    stats.add_match(draft, blue_won)
    with_leak = build_features(draft, stats)
    assert loo != with_leak


def test_removing_an_uncounted_match_raises_and_changes_nothing():
    stats = counts_from(random_matches(5))
    before = stats.to_json()
    with pytest.raises(ValueError):
        stats.add_match(Draft(blue=BLUE, red=RED), blue_won=True, sign=-1)
    assert stats.to_json() == before
    assert all(games >= 0 and wins >= 0 for games, wins in stats.champion_role.values())


def test_removing_with_the_wrong_result_raises():
    stats = StatsCounts()
    stats.add_match(DRAFT, blue_won=True)
    with pytest.raises(ValueError):
        stats.add_match(DRAFT, blue_won=False, sign=-1)  # blue's win was never counted as a loss


def test_invalid_sign():
    with pytest.raises(ValueError):
        StatsCounts().add_match(DRAFT, True, sign=2)


def test_json_round_trip_is_lossless_and_json_safe():
    stats = counts_from(random_matches(30))
    text = json.dumps(stats.to_json())  # must not raise: string keys, plain lists
    restored = StatsCounts.from_json(json.loads(text))
    assert restored == stats
    draft = random_matches(1, seed=99)[0][0]
    assert build_features(draft, restored) == build_features(draft, stats)


def test_json_round_trip_of_empty_counts():
    assert StatsCounts.from_json(StatsCounts().to_json()) == StatsCounts()
    assert StatsCounts.from_json({}) == StatsCounts()
