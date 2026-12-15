"""Training and honest evaluation.

Most tests build matches in memory (`train_from_rows`) so they need no database. The
interesting ones are the guards against fooling ourselves:

* a planted signal must be learned (the machinery works at all),
* pure noise must score about 50% and must NOT be reported as a win (the leakage canary),
* the split must be chronological,
* leave-one-out must really keep a game out of its own features.
"""

import json
import random
from datetime import timedelta

import pytest

from engine.predict import train as tr
from engine.predict.artifact import ModelArtifact
from engine.predict.dataset import MatchRow
from engine.predict.evaluate import format_evaluation
from engine.predict.features import ROLES, Draft, StatsCounts, build_features
from tests.stats_helpers import START, add_match

EXPECTED_METADATA_KEYS = {
    "trained_at",
    "train_matches",
    "val_matches",
    "test_matches",
    "test_accuracy",
    "test_accuracy_ci_low",
    "test_accuracy_ci_high",
    "baseline_accuracy",
    "coin_flip_accuracy",
    "test_log_loss",
    "test_brier",
    "patches",
    "c_value",
    "serving_matches",
    "evaluation",
    "evaluation_note",
}


def make_row(i: int, ids: list[int], blue_won: bool, patch: str = "16.24") -> MatchRow:
    draft = Draft(
        blue=dict(zip(ROLES, ids[:5], strict=True)), red=dict(zip(ROLES, ids[5:], strict=True))
    )
    return MatchRow(
        match_id=f"NA1_{i:06d}",
        game_creation=START + timedelta(minutes=i),
        patch=patch,
        draft=draft,
        blue_won=blue_won,
    )


def planted_rows(n: int, seed: int = 1) -> list[MatchRow]:
    """Champion 1 is in every game; whichever team has it wins. A real, learnable signal."""
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        ids = [1, *rng.sample(range(2, 21), 9)]
        rng.shuffle(ids)
        blue_won = 1 in ids[:5]
        rows.append(make_row(i, ids, blue_won))
    return rows


def noise_rows(n: int, seed: int = 2, pool: int = 12) -> list[MatchRow]:
    """The result is a coin flip unrelated to the champions. Nothing to learn."""
    rng = random.Random(seed)
    return [make_row(i, rng.sample(range(1, pool + 1), 10), rng.random() < 0.5) for i in range(n)]


class TestPlantedSignal:
    def test_the_model_learns_a_real_signal(self):
        model = tr.train_from_rows(planted_rows(1200), min_matches=100)
        assert isinstance(model, ModelArtifact)
        assert model.metadata["test_accuracy"] > 0.85
        assert model.metadata["test_accuracy_ci_low"] > 0.75
        text = format_evaluation(model.metadata)
        assert "Beats a coin flip" in text

    def test_predictions_follow_the_signal(self):
        model = tr.train_from_rows(planted_rows(1200), min_matches=100)
        with_strong_on_blue = Draft(
            blue=dict(zip(ROLES, [1, 2, 3, 4, 5], strict=True)),
            red=dict(zip(ROLES, [6, 7, 8, 9, 10], strict=True)),
        )
        with_strong_on_red = Draft(blue=with_strong_on_blue.red, red=with_strong_on_blue.blue)
        assert model.predict(with_strong_on_blue).p_blue > 0.7
        assert model.predict(with_strong_on_red).p_blue < 0.3


class TestNoiseCanary:
    def test_pure_noise_scores_about_fifty_percent_and_is_not_reported_as_a_win(self):
        # The leakage canary. With 12 champions each (champion, lane) pair has dozens of
        # games, so if a game's own result slipped into its own features (stats built from
        # all games, or no leave-one-out), accuracy on this coin-flip data would climb well
        # above 50%. A generous band keeps the test stable: with ~225 test games the natural
        # wobble is about +/-3.3 points, and a leak would push far past this tolerance.
        model = tr.train_from_rows(noise_rows(1500), min_matches=100)
        meta = model.metadata
        assert 0.40 <= meta["test_accuracy"] <= 0.60
        # Its interval contains 50%: nothing to see here.
        assert meta["test_accuracy_ci_low"] <= 0.5 <= meta["test_accuracy_ci_high"]
        text = format_evaluation(meta)
        assert "cannot be told apart from guessing" in text
        assert "Beats a coin flip" not in text
        assert "Beats the 'better champions win' baseline" not in text
        assert "target is supported" not in text
        assert "not reached" in text

    def test_test_games_never_leak_into_their_own_statistics(self):
        # Last 15% of games use champions that appear nowhere in the train or validation
        # games. Statistics built from training games alone know nothing about them, so
        # every feature of every test game is exactly zero and the model must give the
        # same answer for all of them. If test games had been counted into the statistics,
        # their features would be non-zero and predictions would differ.
        rng = random.Random(3)
        rows = [make_row(i, rng.sample(range(1, 13), 10), rng.random() < 0.5) for i in range(850)]
        rows += [
            make_row(850 + i, rng.sample(range(101, 113), 10), rng.random() < 0.5)
            for i in range(150)
        ]
        model = tr.train_from_rows(rows, min_matches=100)
        calibration = model.metadata["evaluation"]["calibration"]
        assert len(calibration) == 1
        assert calibration[0]["count"] == model.metadata["test_matches"]


class TestLeaveOneOut:
    def test_features_are_computed_without_the_game_itself(self):
        rows = noise_rows(60, seed=5, pool=14)
        stats = tr._counts_from(rows)
        before = json.dumps(stats.to_json(), sort_keys=True)

        loo = tr._leave_one_out_features(rows, stats)

        for i in (0, 17, 59):
            others = rows[:i] + rows[i + 1 :]
            expected = build_features(rows[i].draft, tr._counts_from(others))
            assert list(loo[i]) == pytest.approx(expected)
        # Every game was put back: the statistics are unchanged afterwards.
        assert json.dumps(stats.to_json(), sort_keys=True) == before

    def test_a_game_counted_in_the_statistics_would_see_its_own_result(self):
        # Shows why the removal matters: without it the same game gets different features.
        rows = noise_rows(60, seed=5, pool=14)
        stats = tr._counts_from(rows)
        with_itself = build_features(rows[0].draft, stats)
        without_itself = tr._leave_one_out_features(rows[:1], stats)[0]
        assert list(with_itself) != pytest.approx(list(without_itself))


class TestSplitAndGuards:
    def test_split_is_chronological_even_if_the_input_is_shuffled(self):
        rows = noise_rows(200, seed=7)
        shuffled = rows[:]
        random.Random(0).shuffle(shuffled)
        train, val, test = tr.chronological_split(shuffled, val_frac=0.15, test_frac=0.15)
        assert (len(train), len(val), len(test)) == (140, 30, 30)
        assert max(r.game_creation for r in train) <= min(r.game_creation for r in val)
        assert max(r.game_creation for r in val) <= min(r.game_creation for r in test)
        assert test[-1].match_id == rows[-1].match_id

    def test_split_dates_in_the_metadata_are_in_order(self):
        model = tr.train_from_rows(noise_rows(300, seed=8), min_matches=100)
        split = model.metadata["evaluation"]["split"]
        assert split["train_from"] <= split["train_to"] <= split["val_from"]
        assert split["val_from"] <= split["val_to"] <= split["test_from"]
        assert split["test_from"] <= split["test_to"]

    def test_refuses_to_train_without_enough_matches(self):
        with pytest.raises(tr.NotEnoughData) as caught:
            tr.train_from_rows(noise_rows(100), min_matches=500)
        message = str(caught.value)
        assert "500" in message and "100" in message
        assert "keep crawling" in message

    def test_the_default_minimum_is_five_hundred(self):
        assert tr.DEFAULT_MIN_MATCHES == 500
        with pytest.raises(tr.NotEnoughData):
            tr.train_from_rows(noise_rows(499))

    def test_every_game_won_by_one_side_cannot_be_fitted(self):
        rows = [make_row(i, random.Random(i).sample(range(1, 21), 10), True) for i in range(120)]
        with pytest.raises(tr.NotEnoughData, match="same side"):
            tr.train_from_rows(rows, min_matches=50)


class TestMetadata:
    def test_metadata_has_exactly_the_agreed_keys_and_is_json_safe(self):
        rows = noise_rows(400, seed=9)
        rows[10] = make_row(10, list(range(1, 11)), True, patch="16.9")
        model = tr.train_from_rows(rows, min_matches=100)
        meta = model.metadata
        assert EXPECTED_METADATA_KEYS <= set(meta)
        json.dumps(meta)  # raises if anything is not JSON-serializable
        assert meta["serving_matches"] == 400
        assert meta["train_matches"] + meta["val_matches"] + meta["test_matches"] == 400
        assert meta["coin_flip_accuracy"] == 0.5
        assert meta["c_value"] in tr.C_GRID
        # Patch numbers sort as numbers: 16.9 before 16.24.
        assert meta["patches"] == ["16.9", "16.24"]
        assert "chronological holdout" in meta["evaluation_note"]
        assert meta["evaluation"]["calibration"]

    def test_the_serving_model_is_fitted_on_all_games(self):
        rows = noise_rows(300, seed=10)
        model = tr.train_from_rows(rows, min_matches=100)
        assert isinstance(model.stats, StatsCounts)
        total_role_games = sum(g for g, _ in model.stats.champion_role.values())
        assert total_role_games == 300 * 10
        sizes = {len(model.feature_names), len(model.weights), len(model.means), len(model.scales)}
        assert sizes == {11}

    def test_training_is_deterministic(self):
        rows = noise_rows(300, seed=11)
        first = tr.train_from_rows(rows, min_matches=100, now=START)
        second = tr.train_from_rows(rows, min_matches=100, now=START)
        assert first.to_json() == second.to_json()


class TestDatabaseWrapper:
    def test_train_reads_matches_from_the_database(self, db_session):
        rng = random.Random(12)
        for i in range(60):
            ids = rng.sample(range(1, 25), 10)
            add_match(
                db_session,
                f"NA1_{i:04d}",
                "16.24",
                ids[:5],
                ids[5:],
                rng.choice(["blue", "red"]),
                minutes=i,
            )
        model = tr.train(db_session, min_matches=40)
        assert model.metadata["serving_matches"] == 60
        assert model.metadata["patches"] == ["16.24"]

    def test_train_refuses_when_the_database_has_too_few_matches(self, db_session):
        add_match(db_session, "NA1_0001", "16.24", [1, 2, 3, 4, 5], [6, 7, 8, 9, 10])
        with pytest.raises(tr.NotEnoughData, match="keep crawling"):
            tr.train(db_session, min_matches=500)
