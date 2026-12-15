"""POST /predict: win probability for a finished draft (10 champions, one per lane).

Read-only: it loads a trained model file and does a little arithmetic. It never calls Riot
and never touches the database. The model itself lives in engine.predict.artifact; this
file only validates the request, shapes the response and adds honest warnings.

The model file is cached by its modification time, so retraining (which rewrites the
file) is picked up on the next request without restarting the server.
"""

import os
from pathlib import Path
from threading import Lock
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, model_validator

router = APIRouter()

Side = Literal["blue", "red"]

NO_MODEL_MESSAGE = (
    "No prediction model yet. Collect matches, run `python -m engine.stats rebuild`, "
    "then `python -m engine.predict train`."
)
UNREADABLE_MODEL_MESSAGE = (
    "The prediction model file could not be read. "
    "Run `python -m engine.predict train` to create a new one."
)
FEW_TEST_MATCHES = 300
MAX_FACTORS = 6

# Default location of the model file: engine/models/win_model.json (git-ignored).
DEFAULT_MODEL_PATH = Path(__file__).resolve().parents[3] / "models" / "win_model.json"


class LaneChampions(BaseModel):
    """One champion id per lane for one team."""

    top: int
    jungle: int
    middle: int
    bottom: int
    support: int

    def ids(self) -> list[int]:
        return [self.top, self.jungle, self.middle, self.bottom, self.support]


class PredictRequest(BaseModel):
    blue: LaneChampions
    red: LaneChampions

    @model_validator(mode="after")
    def all_champions_distinct(self) -> "PredictRequest":
        ids = self.blue.ids() + self.red.ids()
        if len(set(ids)) != len(ids):
            raise ValueError("every champion in the draft must be different")
        return self


class ModelInfo(BaseModel):
    trained_at: str
    serving_matches: int
    train_matches: int
    test_matches: int
    test_accuracy: float
    test_accuracy_ci_low: float
    test_accuracy_ci_high: float
    baseline_accuracy: float
    patches: list[str]


class PredictFactor(BaseModel):
    feature: str
    label: str
    # Signed shift of BLUE's win chance, in percentage points (positive favors blue).
    points: float
    favors: Side
    detail: str


class PredictResponse(BaseModel):
    available: bool
    message: str | None
    blue_win_probability: float | None
    red_win_probability: float | None
    model: ModelInfo | None
    factors: list[PredictFactor]
    warnings: list[str]


# ---- Model loading (cached by file modification time) ------------------------------------


def model_path() -> Path:
    """Where the model file is. LDA_MODEL_PATH overrides the default (used by tests)."""
    override = os.environ.get("LDA_MODEL_PATH")
    return Path(override) if override else DEFAULT_MODEL_PATH


_cache_lock = Lock()
_cache: dict[str, Any] = {"key": None, "artifact": None, "unreadable": False}


def get_model() -> tuple[Any | None, bool]:
    """(model, unreadable). The model is None when there is no file, or it can't be read.

    `unreadable` is True only for a file that exists but is damaged or outdated, so the
    caller can say something more useful than "no model yet". Reloads if the file changed.
    """
    # Imported here so the API starts even before the prediction package is built.
    from engine.predict.artifact import load_artifact

    path = model_path()
    try:
        stat = path.stat()
    except OSError:
        return None, False
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    with _cache_lock:
        if _cache["key"] != key:
            try:
                _cache["artifact"] = load_artifact(path)
                _cache["unreadable"] = False
            except ValueError:
                # Keep the failure in the cache too, so a bad file isn't re-read on every call.
                _cache["artifact"] = None
                _cache["unreadable"] = True
            _cache["key"] = key
        return _cache["artifact"], bool(_cache["unreadable"])


# ---- Response building -------------------------------------------------------------------


def _model_info(metadata: dict[str, Any]) -> ModelInfo:
    return ModelInfo(
        trained_at=str(metadata.get("trained_at", "unknown")),
        serving_matches=int(metadata.get("serving_matches", 0)),
        train_matches=int(metadata.get("train_matches", 0)),
        test_matches=int(metadata.get("test_matches", 0)),
        test_accuracy=float(metadata.get("test_accuracy", 0.0)),
        test_accuracy_ci_low=float(metadata.get("test_accuracy_ci_low", 0.0)),
        test_accuracy_ci_high=float(metadata.get("test_accuracy_ci_high", 1.0)),
        baseline_accuracy=float(metadata.get("baseline_accuracy", 0.5)),
        patches=[str(p) for p in metadata.get("patches", [])],
    )


def honesty_warnings(info: ModelInfo) -> list[str]:
    """Plain-language caveats that depend on how well the model did on games it never saw."""
    warnings: list[str] = []
    if info.test_matches < FEW_TEST_MATCHES:
        warnings.append(
            f"The model was tested on only {info.test_matches} games, "
            "so its accuracy estimate is rough."
        )
    if info.test_accuracy_ci_low <= 0.5:
        warnings.append("On unseen games the model is not yet clearly better than a coin flip.")
    if info.test_accuracy <= info.baseline_accuracy:
        warnings.append("It does not yet beat the simple win-rate baseline.")
    return warnings


def _factor(contribution: Any) -> PredictFactor:
    points = float(contribution.points)
    favors: Side = "blue" if points >= 0 else "red"
    side_name = favors.capitalize()
    detail = f"{contribution.label} favors {side_name} ({abs(points):.1f} points for {side_name})."
    return PredictFactor(
        feature=str(contribution.feature),
        label=str(contribution.label),
        points=points,
        favors=favors,
        detail=detail,
    )


@router.post("/predict", response_model=PredictResponse)
def predict(request: PredictRequest) -> PredictResponse:
    """Win probability for a completed draft, with the factors that moved it most."""
    model, unreadable = get_model()
    if model is None:
        return _unavailable(UNREADABLE_MODEL_MESSAGE if unreadable else NO_MODEL_MESSAGE)

    from engine.predict.features import Draft

    draft = Draft(
        blue=request.blue.model_dump(),
        red=request.red.model_dump(),
    )
    try:
        prediction = model.predict(draft)
    except ValueError as exc:
        # An out-of-date model (trained with different inputs than the current code uses).
        return _unavailable(str(exc))
    info = _model_info(model.metadata)
    biggest = sorted(prediction.contributions, key=lambda c: abs(c.points), reverse=True)
    p_blue = float(prediction.p_blue)
    return PredictResponse(
        available=True,
        message=None,
        blue_win_probability=p_blue,
        red_win_probability=1.0 - p_blue,
        model=info,
        factors=[_factor(c) for c in biggest[:MAX_FACTORS]],
        warnings=honesty_warnings(info),
    )


def _unavailable(message: str) -> PredictResponse:
    return PredictResponse(
        available=False,
        message=message,
        blue_win_probability=None,
        red_win_probability=None,
        model=None,
        factors=[],
        warnings=[],
    )
