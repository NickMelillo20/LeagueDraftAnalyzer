"""Evaluation maths and the plain-language verdict. Pure functions, no database."""

import math

import pytest

from engine.predict import evaluate as ev


def _metadata(**overrides):
    base = {
        "trained_at": "2026-01-01T00:00:00+00:00",
        "train_matches": 700,
        "val_matches": 150,
        "test_matches": 150,
        "serving_matches": 1000,
        "patches": ["16.23", "16.24"],
        "test_accuracy": 0.53,
        "test_accuracy_ci_low": 0.45,
        "test_accuracy_ci_high": 0.61,
        "baseline_accuracy": 0.51,
        "coin_flip_accuracy": 0.5,
        "test_log_loss": 0.69,
        "test_brier": 0.25,
        "evaluation": {"calibration": []},
    }
    base.update(overrides)
    return base


class TestAccuracy:
    def test_counts_games_where_the_favoured_side_won(self):
        assert ev.accuracy([1, 0, 1, 0], [0.9, 0.2, 0.4, 0.6]) == 0.5

    def test_exactly_fifty_percent_counts_as_a_blue_prediction(self):
        assert ev.accuracy([1], [0.5]) == 1.0
        assert ev.accuracy([0], [0.5]) == 0.0

    def test_rejects_empty_and_mismatched_input(self):
        with pytest.raises(ValueError):
            ev.accuracy([], [])
        with pytest.raises(ValueError):
            ev.accuracy([1, 0], [0.5])


class TestWilsonInterval:
    def test_known_values_for_fifty_of_a_hundred(self):
        low, high = ev.wilson_interval(50, 100)
        assert low == pytest.approx(0.4038, abs=1e-3)
        assert high == pytest.approx(0.5962, abs=1e-3)

    def test_edges_stay_inside_zero_and_one(self):
        low, high = ev.wilson_interval(0, 10)
        assert low == 0.0
        assert high == pytest.approx(0.2775, abs=1e-3)
        low, high = ev.wilson_interval(10, 10)
        assert low == pytest.approx(0.7225, abs=1e-3)
        assert high == 1.0

    def test_more_games_make_a_narrower_interval(self):
        small = ev.wilson_interval(55, 100)
        large = ev.wilson_interval(5500, 10000)
        assert (large[1] - large[0]) < (small[1] - small[0])

    def test_validates_input(self):
        with pytest.raises(ValueError):
            ev.wilson_interval(1, 0)
        with pytest.raises(ValueError):
            ev.wilson_interval(11, 10)


class TestLossesAndCalibration:
    def test_log_loss_known_value(self):
        expected = (-math.log(0.8) - math.log(0.7)) / 2
        assert ev.log_loss([1, 0], [0.8, 0.3]) == pytest.approx(expected)

    def test_guessing_fifty_percent_scores_ln_two_and_a_quarter(self):
        assert ev.log_loss([1, 0, 1], [0.5, 0.5, 0.5]) == pytest.approx(math.log(2))
        assert ev.brier_score([1, 0, 1], [0.5, 0.5, 0.5]) == pytest.approx(0.25)

    def test_log_loss_survives_certain_wrong_answers(self):
        assert math.isfinite(ev.log_loss([1], [0.0]))

    def test_brier_known_value(self):
        assert ev.brier_score([1, 0], [0.8, 0.3]) == pytest.approx((0.2**2 + 0.3**2) / 2)

    def test_calibration_groups_by_probability_bin_and_skips_empty_bins(self):
        table = ev.calibration_table([0, 1, 0, 1, 1], [0.05, 0.15, 0.15, 0.95, 1.0], bins=10)
        assert [row["count"] for row in table] == [1, 2, 2]
        first, second, last = table
        assert (first["bin_low"], first["bin_high"]) == (0.0, 0.1)
        assert first["observed_rate"] == 0.0
        assert second["mean_predicted"] == pytest.approx(0.15)
        assert second["observed_rate"] == 0.5
        # A probability of exactly 1.0 lands in the top bin instead of falling off the end.
        assert last["bin_high"] == 1.0
        assert last["observed_rate"] == 1.0


class TestScorePredictions:
    def test_collects_headline_numbers(self):
        y = [1, 1, 0, 0]
        scored = ev.score_predictions(y, [0.9, 0.6, 0.4, 0.7], [0.6, 0.4, 0.4, 0.4])
        assert scored["n"] == 4
        assert scored["accuracy"] == 0.75
        assert scored["baseline_accuracy"] == 0.75
        assert scored["coin_flip_accuracy"] == 0.5
        assert scored["accuracy_ci_low"] < 0.75 < scored["accuracy_ci_high"]
        assert scored["calibration"]


class TestVerdict:
    def text(self, **overrides):
        return "\n".join(ev.verdict_lines(_metadata(**overrides)))

    def test_interval_that_straddles_fifty_says_it_cannot_beat_guessing(self):
        text = self.text()
        assert "cannot be told apart from guessing" in text
        assert "150 held-out games" in text

    def test_target_not_reached_states_the_gap(self):
        assert "7.0 points short" in self.text()  # 60% target minus 53%

    def test_clear_win_over_both_baselines(self):
        text = self.text(
            test_matches=5000,
            test_accuracy=0.58,
            test_accuracy_ci_low=0.565,
            test_accuracy_ci_high=0.595,
            baseline_accuracy=0.54,
        )
        assert "Beats a coin flip" in text
        assert "Beats the 'better champions win' baseline" in text
        assert "beyond the margin of error" in text

    def test_ahead_on_paper_but_inside_the_margin_is_not_called_proven(self):
        text = self.text(
            test_accuracy=0.56,
            test_accuracy_ci_low=0.52,
            test_accuracy_ci_high=0.60,
            baseline_accuracy=0.55,
        )
        assert "Beats a coin flip" in text
        assert "not proven" in text
        assert "Beats the 'better champions win' baseline" not in text

    def test_model_that_loses_to_the_baseline_is_called_out(self):
        text = self.text(test_accuracy=0.51, baseline_accuracy=0.54)
        assert "Does not beat the 'better champions win' baseline" in text

    def test_worse_than_a_coin_flip(self):
        text = self.text(test_accuracy=0.44, test_accuracy_ci_low=0.40, test_accuracy_ci_high=0.48)
        assert "Worse than a coin flip" in text

    def test_sixty_percent_is_only_claimed_when_the_low_end_supports_it(self):
        supported = self.text(
            test_matches=8000,
            test_accuracy=0.62,
            test_accuracy_ci_low=0.61,
            test_accuracy_ci_high=0.63,
        )
        assert "The 60% target is supported" in supported

        point_only = self.text(
            test_accuracy=0.61, test_accuracy_ci_low=0.53, test_accuracy_ci_high=0.69
        )
        assert "target is not established" in point_only
        assert "target is supported" not in point_only

    def test_no_test_games_says_nothing(self):
        assert "no held-out games" in self.text(test_matches=0)


class TestFormatEvaluation:
    def test_report_contains_the_key_numbers_and_the_note(self):
        calibration = ev.calibration_table([1, 0, 1, 0], [0.7, 0.3, 0.6, 0.4])
        text = ev.format_evaluation(
            _metadata(
                evaluation={"calibration": calibration},
                evaluation_note="Metrics are from a chronological holdout.",
            )
        )
        assert "Accuracy on test games: 53.0%" in text
        assert "coin flip" in text
        assert "better-champions-win baseline" in text
        assert "Calibration" in text
        assert "Note: Metrics are from a chronological holdout." in text
        assert "16.23, 16.24" in text

    def test_report_never_claims_the_target_when_it_is_missed(self):
        text = ev.format_evaluation(_metadata())
        assert "target is supported" not in text
        assert "not reached" in text
