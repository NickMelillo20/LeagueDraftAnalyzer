"""The saved model: JSON round trip, safe loading and explainable predictions."""

import json
import math

import pytest

from engine.predict import artifact as art
from engine.predict.artifact import ModelArtifact, load_artifact
from engine.predict.features import FEATURE_LABELS, FEATURE_NAMES, ROLES, Draft, StatsCounts


def draft(blue: list[int], red: list[int]) -> Draft:
    return Draft(blue=dict(zip(ROLES, blue, strict=True)), red=dict(zip(ROLES, red, strict=True)))


BLUE = [1, 2, 3, 4, 5]
RED = [11, 12, 13, 14, 15]


def make_artifact(**overrides) -> ModelArtifact:
    stats = StatsCounts()
    # Blue's champions have won a lot; red's have lost a lot.
    for _ in range(40):
        stats.add_match(draft(BLUE, RED), blue_won=True)
    for _ in range(10):
        stats.add_match(draft(BLUE, RED), blue_won=False)
    n = len(FEATURE_NAMES)
    values = {
        "feature_names": list(FEATURE_NAMES),
        "weights": [0.2 * (i + 1) * (-1) ** i for i in range(n)],
        "intercept": 0.05,
        "means": [0.0] * n,
        "scales": [0.05] * n,
        "stats": stats,
        "metadata": {"test_accuracy": 0.55, "patches": ["16.24"]},
    }
    values.update(overrides)
    return ModelArtifact(**values)


def sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-z))


class TestPredict:
    def test_contributions_add_up_to_the_prediction(self):
        model = make_artifact()
        prediction = model.predict(draft(BLUE, RED))
        z = model.intercept + sum(c.log_odds for c in prediction.contributions)
        assert prediction.p_blue == pytest.approx(sigmoid(z))
        assert len(prediction.contributions) == len(FEATURE_NAMES)

    def test_contributions_are_sorted_by_strength_and_labelled(self):
        prediction = make_artifact().predict(draft(BLUE, RED))
        strengths = [abs(c.log_odds) for c in prediction.contributions]
        assert strengths == sorted(strengths, reverse=True)
        for c in prediction.contributions:
            assert c.label == FEATURE_LABELS[c.feature]
            assert c.feature in FEATURE_NAMES

    def test_favors_and_points_follow_the_sign_of_the_push(self):
        prediction = make_artifact().predict(draft(BLUE, RED))
        for c in prediction.contributions:
            if c.log_odds > 0:
                assert c.favors == "blue"
                assert c.points > 0
            elif c.log_odds < 0:
                assert c.favors == "red"
                assert c.points < 0

    def test_a_team_with_better_numbers_is_favoured_and_swapping_sides_flips_it(self):
        # Positive weights on every feature so "blue looks better" must mean "blue favoured".
        n = len(FEATURE_NAMES)
        model = make_artifact(weights=[0.5] * n, intercept=0.0)
        forward = model.predict(draft(BLUE, RED)).p_blue
        swapped = model.predict(draft(RED, BLUE)).p_blue
        assert forward > 0.5 > swapped
        assert forward + swapped == pytest.approx(1.0)

    def test_unknown_champions_give_a_neutral_prediction_from_the_intercept(self):
        model = make_artifact()
        unknown = model.predict(draft([901, 902, 903, 904, 905], [911, 912, 913, 914, 915]))
        assert unknown.p_blue == pytest.approx(sigmoid(model.intercept))
        assert all(c.log_odds == 0 for c in unknown.contributions)

    def test_a_zero_scale_never_divides_by_zero(self):
        n = len(FEATURE_NAMES)
        model = make_artifact(scales=[0.0] * n)
        assert 0.0 < model.predict(draft(BLUE, RED)).p_blue < 1.0

    def test_refuses_a_model_built_for_different_inputs(self):
        names = list(FEATURE_NAMES)
        names[0] = "something_else"
        with pytest.raises(ValueError, match="train"):
            make_artifact(feature_names=names).predict(draft(BLUE, RED))


class TestSaveAndLoad:
    def test_round_trip_gives_identical_predictions(self, tmp_path):
        model = make_artifact()
        path = model.save(tmp_path / "models" / "model.json")
        loaded = load_artifact(path)
        assert loaded is not None
        before = model.predict(draft(BLUE, RED))
        after = loaded.predict(draft(BLUE, RED))
        assert after.p_blue == pytest.approx(before.p_blue)
        assert [c.feature for c in after.contributions] == [c.feature for c in before.contributions]
        assert loaded.metadata == model.metadata
        assert loaded.stats.to_json() == model.stats.to_json()

    def test_file_is_plain_json_not_a_pickle(self, tmp_path):
        path = make_artifact().save(tmp_path / "model.json")
        raw = path.read_bytes()
        assert raw.lstrip().startswith(b"{")
        data = json.loads(raw)
        assert data["feature_names"] == list(FEATURE_NAMES)
        assert data["schema_version"] == art.SCHEMA_VERSION
        # No leftover temp file from the atomic write.
        assert [p.name for p in tmp_path.iterdir()] == ["model.json"]

    def test_missing_file_returns_none(self, tmp_path):
        assert load_artifact(tmp_path / "nope.json") is None

    def test_unreadable_file_raises_a_helpful_error(self, tmp_path):
        bad = tmp_path / "bad.json"
        bad.write_text("not json at all", encoding="utf-8")
        with pytest.raises(ValueError, match="train"):
            load_artifact(bad)

    def test_wrong_schema_version_is_rejected(self, tmp_path):
        path = make_artifact().save(tmp_path / "model.json")
        data = json.loads(path.read_text(encoding="utf-8"))
        data["schema_version"] = 999
        path.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(ValueError, match="train"):
            load_artifact(path)

    def test_default_path_follows_the_environment_variable(self, tmp_path, monkeypatch):
        target = tmp_path / "custom.json"
        monkeypatch.setenv(art.MODEL_PATH_ENV, str(target))
        assert art.default_model_path() == target
        make_artifact().save()
        assert load_artifact() is not None

    def test_default_path_is_the_models_folder_next_to_the_package(self, monkeypatch):
        monkeypatch.delenv(art.MODEL_PATH_ENV, raising=False)
        path = art.default_model_path()
        assert path.name == "win_model.json"
        assert path.parent.name == "models"
        assert path.parent.parent.name == "engine"
