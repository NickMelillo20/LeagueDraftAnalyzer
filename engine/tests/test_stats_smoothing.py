import pytest

from engine.stats.smoothing import (
    LOW_DATA_GAMES,
    PRIOR_GAMES_MATCHUP,
    PRIOR_GAMES_ROLE,
    PRIOR_GAMES_SYNERGY,
    confidence,
    smoothed_win_rate,
)


def test_no_games_returns_exactly_the_prior_rate():
    assert smoothed_win_rate(0, 0, PRIOR_GAMES_ROLE) == 0.5
    assert smoothed_win_rate(0, 0, PRIOR_GAMES_ROLE, prior_rate=0.52) == 0.52


def test_no_games_and_no_prior_does_not_divide_by_zero():
    assert smoothed_win_rate(0, 0, 0, prior_rate=0.4) == 0.4


def test_six_and_one_is_pulled_far_below_the_raw_rate():
    raw = 6 / 7
    smoothed = smoothed_win_rate(6, 7, PRIOR_GAMES_ROLE)
    assert raw > 0.85
    assert 0.5 < smoothed < 0.6  # (6 + 15) / 37 = 0.567


def test_exact_formula():
    assert smoothed_win_rate(6, 7, 30) == pytest.approx((6 + 15) / 37)
    assert smoothed_win_rate(60, 100, 40) == pytest.approx((60 + 20) / 140)


def test_huge_samples_are_close_to_the_raw_rate():
    smoothed = smoothed_win_rate(55_000, 100_000, PRIOR_GAMES_ROLE)
    assert smoothed == pytest.approx(0.55, abs=0.001)


def test_more_wins_never_lowers_the_rate():
    rates = [smoothed_win_rate(w, 20, PRIOR_GAMES_MATCHUP) for w in range(21)]
    assert rates == sorted(rates)
    assert rates[0] < rates[-1]


def test_symmetric_around_the_prior():
    for wins in range(0, 31, 5):
        win_side = smoothed_win_rate(wins, 30, PRIOR_GAMES_SYNERGY)
        loss_side = smoothed_win_rate(30 - wins, 30, PRIOR_GAMES_SYNERGY)
        assert win_side + loss_side == pytest.approx(1.0)


def test_always_between_zero_and_one():
    assert 0 < smoothed_win_rate(0, 10, 30) < 0.5
    assert 0.5 < smoothed_win_rate(10, 10, 30) < 1


@pytest.mark.parametrize(
    ("wins", "games", "prior"),
    [(-1, 5, 30), (6, 5, 30), (0, -1, 30), (1, 5, -1)],
)
def test_invalid_inputs_raise(wins, games, prior):
    with pytest.raises(ValueError):
        smoothed_win_rate(wins, games, prior)


def test_invalid_prior_rate_raises():
    with pytest.raises(ValueError):
        smoothed_win_rate(1, 2, 30, prior_rate=1.5)


def test_confidence_threshold():
    assert confidence(LOW_DATA_GAMES - 1) == "low"
    assert confidence(LOW_DATA_GAMES) == "ok"
    assert confidence(0) == "low"
    assert confidence(19, threshold=20) == "low"
    assert confidence(20, threshold=20) == "ok"


def test_confidence_rejects_negative_games():
    with pytest.raises(ValueError):
        confidence(-1)
