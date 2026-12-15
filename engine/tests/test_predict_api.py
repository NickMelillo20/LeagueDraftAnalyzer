"""Tests for POST /predict.

They never need a trained model, scikit-learn or a database. A tiny stand-in for the
model package (engine.predict) is swapped in with monkeypatch, so these tests pin down
what the *endpoint* does: validation, response shape, honesty warnings and file caching.
"""

import json
import math
import os
import sys
import types
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from engine.api import predict as predict_api
from engine.api.main import app

LANES = ("top", "jungle", "middle", "bottom", "support")
NO_MODEL_MESSAGE = (
    "No prediction model yet. Collect matches, run `python -m engine.stats rebuild`, "
    "then `python -m engine.predict train`."
)

STRONG_METADATA: dict[str, Any] = {
    "trained_at": "2026-12-14T19:00:00+00:00",
    "serving_matches": 6000,
    "train_matches": 4200,
    "test_matches": 900,
    "test_accuracy": 0.56,
    "test_accuracy_ci_low": 0.527,
    "test_accuracy_ci_high": 0.592,
    "baseline_accuracy": 0.52,
    "patches": ["16.23", "16.24"],
}


def sigmoid(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-z))


@dataclass(frozen=True)
class FakeContribution:
    feature: str
    label: str
    log_odds: float
    points: float
    favors: str


@dataclass
class FakePrediction:
    p_blue: float
    contributions: list[FakeContribution]


@dataclass(frozen=True)
class FakeDraft:
    blue: dict[str, int]
    red: dict[str, int]


@dataclass
class FakeModel:
    z: float
    metadata: dict[str, Any]
    contributions: list[FakeContribution] = field(default_factory=list)
    seen_drafts: list[FakeDraft] = field(default_factory=list)

    def predict(self, draft: FakeDraft) -> FakePrediction:
        self.seen_drafts.append(draft)
        return FakePrediction(p_blue=sigmoid(self.z), contributions=list(self.contributions))


def make_contributions() -> list[FakeContribution]:
    """Eight contributions in scrambled order, to prove the endpoint sorts and trims to six."""
    rows = [
        ("synergy_edge", "Team synergy", 0.02, 0.5),
        ("matchup_edge_middle", "Mid lane matchup", 0.21, 5.2),
        ("role_edge_top", "Top lane champion win rates", -0.09, -2.1),
        ("role_edge_jungle", "Jungle champion win rates", 0.04, 1.0),
        ("matchup_edge_top", "Top lane matchup", -0.16, -3.9),
        ("role_edge_support", "Support champion win rates", 0.01, 0.2),
        ("matchup_edge_bottom", "Bottom lane matchup", 0.07, 1.7),
        ("role_edge_middle", "Mid lane champion win rates", -0.03, -0.7),
    ]
    return [
        FakeContribution(feature, label, log_odds, points, "blue" if points >= 0 else "red")
        for feature, label, log_odds, points in rows
    ]


class ModelFile:
    """A pretend model file: JSON with z and metadata. The stand-in loader reads it."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.load_calls = 0
        self.last_model: FakeModel | None = None

    def write(self, z: float, metadata: dict[str, Any], *, mtime: float | None = None) -> None:
        self.path.write_text(json.dumps({"z": z, "metadata": metadata}), encoding="utf-8")
        if mtime is not None:
            os.utime(self.path, (mtime, mtime))

    def load(self, path: Path | None = None) -> FakeModel | None:
        self.load_calls += 1
        data = json.loads(Path(path or self.path).read_text(encoding="utf-8"))
        self.last_model = FakeModel(
            z=data["z"], metadata=data["metadata"], contributions=make_contributions()
        )
        return self.last_model


@pytest.fixture
def model_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModelFile:
    """Point the endpoint at a temp model path and swap in the stand-in model package."""
    path = tmp_path / "win_model.json"
    holder = ModelFile(path)

    package = types.ModuleType("engine.predict")
    package.__path__ = []  # marks it as a package so submodule imports resolve
    artifact = types.ModuleType("engine.predict.artifact")
    artifact.load_artifact = holder.load  # type: ignore[attr-defined]
    features = types.ModuleType("engine.predict.features")
    features.Draft = FakeDraft  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "engine.predict", package)
    monkeypatch.setitem(sys.modules, "engine.predict.artifact", artifact)
    monkeypatch.setitem(sys.modules, "engine.predict.features", features)

    monkeypatch.setenv("LDA_MODEL_PATH", str(path))
    monkeypatch.setitem(predict_api._cache, "key", None)
    monkeypatch.setitem(predict_api._cache, "artifact", None)
    monkeypatch.setitem(predict_api._cache, "unreadable", False)
    return holder


@pytest.fixture
def client() -> Iterator[TestClient]:
    yield TestClient(app)


def draft_body(blue_start: int = 1, red_start: int = 101) -> dict[str, Any]:
    return {
        "blue": {lane: blue_start + i for i, lane in enumerate(LANES)},
        "red": {lane: red_start + i for i, lane in enumerate(LANES)},
    }


# ---- Happy path ---------------------------------------------------------------------------


def test_probability_comes_straight_from_the_model(
    client: TestClient, model_file: ModelFile
) -> None:
    model_file.write(0.4, STRONG_METADATA)

    response = client.post("/predict", json=draft_body())

    assert response.status_code == 200
    body = response.json()
    assert body["available"] is True
    assert body["message"] is None
    assert body["blue_win_probability"] == pytest.approx(sigmoid(0.4))
    assert body["red_win_probability"] == pytest.approx(1 - sigmoid(0.4))


def test_probabilities_always_sum_to_one(client: TestClient, model_file: ModelFile) -> None:
    for z in (-3.0, -0.25, 0.0, 1.7, 4.0):
        model_file.write(z, STRONG_METADATA, mtime=1_700_000_000 + int(z * 100) + 1000)
        body = client.post("/predict", json=draft_body()).json()
        assert body["blue_win_probability"] + body["red_win_probability"] == pytest.approx(1.0)
        assert 0.0 < body["blue_win_probability"] < 1.0


def test_model_info_is_passed_through(client: TestClient, model_file: ModelFile) -> None:
    model_file.write(0.0, STRONG_METADATA)

    info = client.post("/predict", json=draft_body()).json()["model"]

    assert info == STRONG_METADATA


def test_the_draft_reaches_the_model_with_each_champion_in_its_lane(
    client: TestClient, model_file: ModelFile
) -> None:
    model_file.write(0.0, STRONG_METADATA)
    body = {
        "blue": {"top": 10, "jungle": 20, "middle": 30, "bottom": 40, "support": 50},
        "red": {"top": 11, "jungle": 21, "middle": 31, "bottom": 41, "support": 51},
    }

    client.post("/predict", json=body)

    assert model_file.last_model is not None
    seen = model_file.last_model.seen_drafts[0]
    assert seen.blue == body["blue"]
    assert seen.red == body["red"]


# ---- Factors ------------------------------------------------------------------------------


def test_factors_are_the_six_biggest_sorted_by_size(
    client: TestClient, model_file: ModelFile
) -> None:
    model_file.write(0.0, STRONG_METADATA)

    factors = client.post("/predict", json=draft_body()).json()["factors"]

    assert [f["feature"] for f in factors] == [
        "matchup_edge_middle",
        "matchup_edge_top",
        "role_edge_top",
        "matchup_edge_bottom",
        "role_edge_jungle",
        "role_edge_middle",
    ]
    sizes = [abs(f["points"]) for f in factors]
    assert sizes == sorted(sizes, reverse=True)


def test_each_factor_says_which_side_it_favors_and_quotes_its_own_number(
    client: TestClient, model_file: ModelFile
) -> None:
    model_file.write(0.0, STRONG_METADATA)

    factors = {
        f["feature"]: f for f in client.post("/predict", json=draft_body()).json()["factors"]
    }

    mid = factors["matchup_edge_middle"]
    assert mid["favors"] == "blue"
    assert mid["points"] == pytest.approx(5.2)
    assert mid["label"] == "Mid lane matchup"
    assert mid["detail"] == "Mid lane matchup favors Blue (5.2 points for Blue)."

    top = factors["matchup_edge_top"]
    assert top["favors"] == "red"
    assert top["points"] == pytest.approx(-3.9)
    assert top["detail"] == "Top lane matchup favors Red (3.9 points for Red)."


# ---- Validation ---------------------------------------------------------------------------


def test_the_same_champion_on_both_teams_is_rejected(
    client: TestClient, model_file: ModelFile
) -> None:
    model_file.write(0.0, STRONG_METADATA)
    body = draft_body()
    body["red"]["top"] = body["blue"]["support"]

    assert client.post("/predict", json=body).status_code == 422


def test_the_same_champion_twice_on_one_team_is_rejected(
    client: TestClient, model_file: ModelFile
) -> None:
    model_file.write(0.0, STRONG_METADATA)
    body = draft_body()
    body["blue"]["jungle"] = body["blue"]["top"]

    assert client.post("/predict", json=body).status_code == 422


def test_a_missing_lane_is_rejected(client: TestClient, model_file: ModelFile) -> None:
    body = draft_body()
    del body["red"]["support"]

    assert client.post("/predict", json=body).status_code == 422


def test_a_missing_team_is_rejected(client: TestClient, model_file: ModelFile) -> None:
    body = draft_body()
    del body["red"]

    assert client.post("/predict", json=body).status_code == 422


def test_a_champion_id_that_is_not_a_number_is_rejected(
    client: TestClient, model_file: ModelFile
) -> None:
    body: dict[str, Any] = draft_body()
    body["blue"]["top"] = "Ahri"

    assert client.post("/predict", json=body).status_code == 422


# ---- No model -----------------------------------------------------------------------------


def test_without_a_model_file_the_answer_says_so_and_is_not_an_error(
    client: TestClient, model_file: ModelFile
) -> None:
    assert not model_file.path.exists()

    response = client.post("/predict", json=draft_body())

    assert response.status_code == 200
    assert response.json() == {
        "available": False,
        "message": NO_MODEL_MESSAGE,
        "blue_win_probability": None,
        "red_win_probability": None,
        "model": None,
        "factors": [],
        "warnings": [],
    }
    assert model_file.load_calls == 0


def test_a_damaged_model_file_gets_its_own_message_and_is_not_an_error(
    client: TestClient, model_file: ModelFile, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_file.write(0.0, STRONG_METADATA)
    calls: list[Path] = []

    def broken_loader(path: Path) -> None:
        calls.append(path)
        raise ValueError("The model file could not be read")

    monkeypatch.setattr(sys.modules["engine.predict.artifact"], "load_artifact", broken_loader)

    for _ in range(3):
        response = client.post("/predict", json=draft_body())
        assert response.status_code == 200
        body = response.json()
        assert body["available"] is False
        assert body["message"] == predict_api.UNREADABLE_MODEL_MESSAGE
        assert body["blue_win_probability"] is None

    # The bad file is remembered, not re-read on every request.
    assert len(calls) == 1


def test_a_repaired_model_file_is_picked_up_after_a_damaged_one(
    client: TestClient, model_file: ModelFile, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_file.write(0.0, STRONG_METADATA, mtime=1_700_000_000)
    artifact = sys.modules["engine.predict.artifact"]
    monkeypatch.setattr(artifact, "load_artifact", lambda path: (_ for _ in ()).throw(ValueError))
    assert client.post("/predict", json=draft_body()).json()["available"] is False

    monkeypatch.setattr(artifact, "load_artifact", model_file.load)
    model_file.write(0.0, STRONG_METADATA, mtime=1_700_000_500)

    assert client.post("/predict", json=draft_body()).json()["available"] is True


def test_a_loader_that_finds_nothing_counts_as_no_model(
    client: TestClient, model_file: ModelFile, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_file.write(0.0, STRONG_METADATA)
    monkeypatch.setattr(sys.modules["engine.predict.artifact"], "load_artifact", lambda path: None)

    body = client.post("/predict", json=draft_body()).json()

    assert body["available"] is False
    assert body["message"] == NO_MODEL_MESSAGE


def test_an_outdated_model_is_reported_not_crashed(
    client: TestClient, model_file: ModelFile, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_file.write(0.0, STRONG_METADATA)
    stale_message = "This model was trained with different inputs. Run train again."

    def stale_predict(self: FakeModel, draft: FakeDraft) -> FakePrediction:
        raise ValueError(stale_message)

    monkeypatch.setattr(FakeModel, "predict", stale_predict)

    response = client.post("/predict", json=draft_body())

    assert response.status_code == 200
    body = response.json()
    assert body["available"] is False
    assert body["message"] == stale_message


# ---- Honesty warnings ---------------------------------------------------------------------


def predict_with(client: TestClient, model_file: ModelFile, **overrides: Any) -> list[str]:
    model_file.write(0.0, {**STRONG_METADATA, **overrides})
    return client.post("/predict", json=draft_body()).json()["warnings"]


def test_a_well_tested_model_that_beats_the_baseline_has_no_warnings(
    client: TestClient, model_file: ModelFile
) -> None:
    assert predict_with(client, model_file) == []


def test_few_test_games_trigger_a_rough_estimate_warning(
    client: TestClient, model_file: ModelFile
) -> None:
    warnings = predict_with(client, model_file, test_matches=120)

    assert warnings == [
        "The model was tested on only 120 games, so its accuracy estimate is rough."
    ]


def test_exactly_the_threshold_of_test_games_is_enough(
    client: TestClient, model_file: ModelFile
) -> None:
    assert predict_with(client, model_file, test_matches=300) == []
    assert predict_with(client, model_file, test_matches=299, test_accuracy=0.56) == [
        "The model was tested on only 299 games, so its accuracy estimate is rough."
    ]


def test_a_confidence_interval_touching_a_coin_flip_triggers_a_warning(
    client: TestClient, model_file: ModelFile
) -> None:
    for low in (0.5, 0.47):
        warnings = predict_with(client, model_file, test_accuracy_ci_low=low)
        assert warnings == ["On unseen games the model is not yet clearly better than a coin flip."]


def test_not_beating_the_baseline_triggers_a_warning(
    client: TestClient, model_file: ModelFile
) -> None:
    for accuracy in (0.52, 0.51):
        warnings = predict_with(client, model_file, test_accuracy=accuracy)
        assert warnings == ["It does not yet beat the simple win-rate baseline."]


def test_a_weak_model_collects_every_warning_in_order(
    client: TestClient, model_file: ModelFile
) -> None:
    warnings = predict_with(
        client,
        model_file,
        test_matches=80,
        test_accuracy=0.49,
        test_accuracy_ci_low=0.38,
        test_accuracy_ci_high=0.6,
        baseline_accuracy=0.51,
    )

    assert warnings == [
        "The model was tested on only 80 games, so its accuracy estimate is rough.",
        "On unseen games the model is not yet clearly better than a coin flip.",
        "It does not yet beat the simple win-rate baseline.",
    ]


# ---- File caching -------------------------------------------------------------------------


def test_the_model_file_is_loaded_once_while_it_does_not_change(
    client: TestClient, model_file: ModelFile
) -> None:
    model_file.write(0.0, STRONG_METADATA)

    for _ in range(3):
        assert client.post("/predict", json=draft_body()).status_code == 200

    assert model_file.load_calls == 1


def test_a_rewritten_model_file_is_picked_up_without_a_restart(
    client: TestClient, model_file: ModelFile
) -> None:
    model_file.write(0.0, STRONG_METADATA, mtime=1_700_000_000)
    first = client.post("/predict", json=draft_body()).json()
    assert first["blue_win_probability"] == pytest.approx(0.5)

    model_file.write(2.0, {**STRONG_METADATA, "serving_matches": 9000}, mtime=1_700_000_100)
    second = client.post("/predict", json=draft_body()).json()

    assert second["blue_win_probability"] == pytest.approx(sigmoid(2.0))
    assert second["model"]["serving_matches"] == 9000
    assert model_file.load_calls == 2


def test_a_model_that_appears_later_is_found(client: TestClient, model_file: ModelFile) -> None:
    assert client.post("/predict", json=draft_body()).json()["available"] is False

    model_file.write(0.0, STRONG_METADATA)

    assert client.post("/predict", json=draft_body()).json()["available"] is True


def test_a_deleted_model_file_goes_back_to_no_model(
    client: TestClient, model_file: ModelFile
) -> None:
    model_file.write(0.0, STRONG_METADATA)
    assert client.post("/predict", json=draft_body()).json()["available"] is True

    model_file.path.unlink()

    assert client.post("/predict", json=draft_body()).json()["available"] is False


# ---- Contract -----------------------------------------------------------------------------


def test_the_openapi_schema_publishes_the_agreed_contract() -> None:
    schema = app.openapi()

    assert "/predict" in schema["paths"]
    assert "post" in schema["paths"]["/predict"]
    models = schema["components"]["schemas"]
    for name in (
        "PredictRequest",
        "PredictResponse",
        "ModelInfo",
        "PredictFactor",
        "LaneChampions",
    ):
        assert name in models, name
    assert set(models["LaneChampions"]["properties"]) == set(LANES)
    assert set(models["PredictResponse"]["properties"]) == {
        "available",
        "message",
        "blue_win_probability",
        "red_win_probability",
        "model",
        "factors",
        "warnings",
    }
    assert set(models["PredictFactor"]["properties"]) == {
        "feature",
        "label",
        "points",
        "favors",
        "detail",
    }


# ---- With the real model class ------------------------------------------------------------
# No stand-ins here: a real ModelArtifact with hand-set weights, saved and loaded from disk.
# It needs no training and no scikit-learn.


@pytest.fixture
def real_model_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "real_model.json"
    monkeypatch.setenv("LDA_MODEL_PATH", str(path))
    monkeypatch.setitem(predict_api._cache, "key", None)
    monkeypatch.setitem(predict_api._cache, "artifact", None)
    monkeypatch.setitem(predict_api._cache, "unreadable", False)
    return path


def save_real_model(path: Path, intercept: float) -> None:
    from engine.predict.artifact import ModelArtifact
    from engine.predict.features import FEATURE_NAMES, StatsCounts

    count = len(FEATURE_NAMES)
    ModelArtifact(
        feature_names=list(FEATURE_NAMES),
        weights=[0.0] * count,
        intercept=intercept,
        means=[0.0] * count,
        scales=[1.0] * count,
        stats=StatsCounts(),
        metadata=dict(STRONG_METADATA),
    ).save(path)


def test_real_artifact_end_to_end(client: TestClient, real_model_path: Path) -> None:
    # All weights are zero, so only the intercept matters: p(blue) = sigmoid(intercept).
    save_real_model(real_model_path, intercept=0.8)

    body = client.post("/predict", json=draft_body()).json()

    assert body["available"] is True
    assert body["blue_win_probability"] == pytest.approx(sigmoid(0.8))
    assert body["red_win_probability"] == pytest.approx(1 - sigmoid(0.8))
    assert body["model"]["train_matches"] == STRONG_METADATA["train_matches"]
    assert body["warnings"] == []
    assert len(body["factors"]) == 6
    assert all(f["points"] == pytest.approx(0.0) for f in body["factors"])


def test_real_artifact_garbage_file_is_reported_as_unreadable(
    client: TestClient, real_model_path: Path
) -> None:
    real_model_path.write_text("{ this is not json", encoding="utf-8")

    body = client.post("/predict", json=draft_body()).json()

    assert body["available"] is False
    assert body["message"] == predict_api.UNREADABLE_MODEL_MESSAGE


def test_real_artifact_retraining_is_picked_up_without_a_restart(
    client: TestClient, real_model_path: Path
) -> None:
    save_real_model(real_model_path, intercept=0.0)
    os.utime(real_model_path, (1_700_000_000, 1_700_000_000))
    assert client.post("/predict", json=draft_body()).json()[
        "blue_win_probability"
    ] == pytest.approx(0.5)

    save_real_model(real_model_path, intercept=-1.5)
    os.utime(real_model_path, (1_700_000_900, 1_700_000_900))

    assert client.post("/predict", json=draft_body()).json()[
        "blue_win_probability"
    ] == pytest.approx(sigmoid(-1.5))
